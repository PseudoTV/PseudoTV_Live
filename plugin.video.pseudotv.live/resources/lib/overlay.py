#   Copyright (C) 2026 Lunatixz
#
#
# This file is part of PseudoTV Live.
#
# PseudoTV Live is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# PseudoTV Live is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with PseudoTV Live.  If not, see <http://www.gnu.org/licenses/>.
# -*- coding: utf-8 -*-

"""Non-intrusive Fullscreen Video (Window 12005) Channel Bug & OnNext overlay for PseudoTV Live.

Attaches ControlImage / ControlLabel directly onto Kodi's fullscreenvideo window (12005)
instead of opening a modal WindowXMLDialog — so remote/keyboard navigation, PVR channel
surfing, and OSD controls are never intercepted or blocked.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any, Callable
from urllib.parse import quote

from .constants import (
    DEFAULT_PROXY_HOST,
    DEFAULT_PROXY_PORT,
    PROP_ACTIVE_CHANNEL,
    PROP_LIVE_DIRECT_CHAIN,
    PROP_LIVE_MODE,
    PROP_LIVE_PROG_START,
    PROP_LIVE_SEEK_TARGET,
)
from .edl import get_edl_intro_skip_target
from .sources import get_unified_thumb
from .kodi_compat import (
    IN_KODI,
    clear_property,
    get_addon_path,
    get_info_bool,
    get_info_label,
    get_property,
    get_setting,
    get_setting_bool,
    get_setting_int,
    log,
    set_property,
)
from .kodi_rpc import KodiRPC

try:
    import xbmc
    import xbmcgui
except ImportError:
    xbmc = None
    xbmcgui = None

_BasePlayer = xbmc.Player if (IN_KODI and xbmc is not None) else object
_POS_RE = re.compile(r"(-?\d+)\s*,\s*(-?\d+)")


def _scale_pos(raw_x: int, raw_y: int, w: int, h: int, win_w: int, win_h: int) -> tuple[int, int]:
    """Scale 1080p coordinates down when needed and clamp inside win_w x win_h."""
    x = int(round(raw_x * win_w / 1920.0)) if raw_x > max(0, win_w - w) else raw_x
    y = int(round(raw_y * win_h / 1080.0)) if raw_y > max(0, win_h - h) else raw_y
    return max(0, min(x, max(0, win_w - w))), max(0, min(y, max(0, win_h - h)))


def _parse_xy(raw: str, default_xy: tuple[int, int]) -> tuple[int, int]:
    if raw:
        m = _POS_RE.search(raw)
        if m:
            return int(m.group(1)), int(m.group(2))
    return default_xy


def _bug_diffuse_hex() -> str:
    color = (get_setting("ChannelBug_Color", "FFFFFFFF") or "FFFFFFFF").lstrip("0x").lstrip("#")
    if len(color) == 6:
        color = "FF" + color
    if len(color) != 8:
        color = "66FFFFFF"
    trans_pct = get_setting_int("ChannelBug_Transparency", 60)
    if not get_setting_bool("Force_Diffuse", False):
        effective_trans = max(50, min(90, trans_pct))
        alpha = max(25, min(140, int(255 * (100 - effective_trans) / 100)))
        color = f"{alpha:02X}{color[2:]}"
    return f"0x{color}"


class OverlayController:
    """Manages non-modal Channel Bug & OnNext controls on Kodi Window(12005)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.active = False
        self._bug_ctrl = None
        self._vignette_ctrl = None
        self._mst3k_ctrl = None
        self._mst3k_idx: int = 0
        self._mst3k_next_flip: float = 0.0
        self._next_bg_ctrl = None
        self._next_accent_ctrl = None
        self._next_thumb_ctrl = None
        self._next_kicker_ctrl = None
        self._next_label_ctrl = None
        self._next_sub_ctrl = None
        self._onnext_until: float = 0.0
        self._onnext_seq: int = 0
        self._shown_for_file: str = ""

    @property
    def enabled(self) -> bool:
        return get_setting_bool("Overlay_Enable", True)

    @property
    def channel_bug_enabled(self) -> bool:
        return get_setting_bool("Enable_ChannelBug", True)

    def _proxy_base(self) -> str:
        p = get_property("proxy_port")
        port = int(p) if p.isdigit() else DEFAULT_PROXY_PORT
        return f"http://{DEFAULT_PROXY_HOST}:{port}"

    def _remove_ctrl(self, win: Any, ctrl: Any) -> None:
        if ctrl is None:
            return
        try:
            ctrl.setVisible(False)
            if hasattr(ctrl, "setImage"):
                ctrl.setImage("", False)
            elif hasattr(ctrl, "setLabel"):
                ctrl.setLabel("")
        except Exception:
            pass
        try:
            win.removeControl(ctrl)
        except Exception:
            pass

    def _record_cid(self, prop_name: str, ctrl: Any) -> None:
        try:
            cid = str(ctrl.getId())
            existing = [x for x in (get_property(prop_name) or "").split(",") if x]
            if cid not in existing:
                existing.append(cid)
                set_property(prop_name, ",".join(existing))
        except Exception:
            pass

    def _purge_prop_cids(self, win: Any, prop_name: str) -> None:
        raw = get_property(prop_name) or ""
        if not raw:
            return
        for part in raw.split(","):
            part = part.strip()
            if not part.isdigit():
                continue
            try:
                c = win.getControl(int(part))
                self._remove_ctrl(win, c)
            except Exception:
                pass
        clear_property(prop_name)

    def _remove_bug_ctrl(self, win: Any = None) -> None:
        if IN_KODI and xbmcgui is not None:
            w = win or xbmcgui.Window(12005)
            self._remove_ctrl(w, self._bug_ctrl)
            self._purge_prop_cids(w, "overlay_bug_cids")
        self._bug_ctrl = None

    def show(
        self,
        channel_name: str = "",
        logo_url: str = "",
        rules: dict[str, Any] | None = None,
    ) -> None:
        rules = rules or {}
        with self._lock:
            self._hide_onnext_controls()
            self._remove_vignette()
            self._remove_bug_ctrl()
            if not self.enabled or rules.get("disable_overlay"):
                self.hide()
                return
            self.active = True
            set_property("OVERLAY.Running", "true")
            set_property("overlay.channel", channel_name)

            if not (IN_KODI and xbmcgui is not None):
                return

            try:
                win = xbmcgui.Window(12005)
                win_w = win.getWidth() or 1920
                win_h = win.getHeight() or 1080

                # Optional CRT Scanlines / Vignette / MST3K rule
                vig_mode = str(rules.get("vignette", "")).lower()
                if vig_mode in ("scanlines", "vignette", "crt"):
                    tex_name = "scanlines.png" if vig_mode in ("scanlines", "crt") else "vignette.png"
                    tex_path = f"{get_addon_path()}/resources/skins/default/media/overlays/{tex_name}"
                    v_ctrl = xbmcgui.ControlImage(0, 0, win_w, win_h, tex_path, aspectRatio=0)
                    win.addControl(v_ctrl)
                    self._record_cid("overlay_vig_cids", v_ctrl)
                    v_ctrl.setVisibleCondition("[Player.Playing + !Window.IsVisible(fullscreeninfo)]")
                    self._vignette_ctrl = v_ctrl
                if rules.get("mst3k") or vig_mode == "mst3k":
                    mst_h = int(win_h * 0.28)
                    mst_path = f"{get_addon_path()}/resources/skins/default/media/overlays/MST3K_1.gif"
                    m_ctrl = xbmcgui.ControlImage(0, win_h - mst_h, win_w, mst_h, mst_path, aspectRatio=2)
                    win.addControl(m_ctrl)
                    self._record_cid("overlay_vig_cids", m_ctrl)
                    m_ctrl.setVisibleCondition("[Player.Playing + !Window.IsVisible(fullscreeninfo)]")
                    self._mst3k_ctrl = m_ctrl
                    self._mst3k_idx = 0
                    self._mst3k_next_flip = time.monotonic() + 5.0

                if not self.channel_bug_enabled or rules.get("show_channel_bug") is False:
                    return

                img = (
                    logo_url
                    or get_info_label("VideoPlayer.ChannelLogo")
                    or f"{self._proxy_base()}/logos/{quote(channel_name or 'PseudoTV')}.png?v=2"
                )
                diffuse = _bug_diffuse_hex()

                bug_w = max(64, int(round(136 * win_w / 1920.0)))
                bug_h = max(45, int(round(96 * win_h / 1080.0)))
                margin_x = max(16, int(round(64 * win_w / 1920.0)))
                margin_y = max(16, int(round(54 * win_h / 1080.0)))
                raw_bx, raw_by = _parse_xy(
                    get_setting("Channel_Bug_Position_XY", ""),
                    (max(0, win_w - bug_w - margin_x), max(0, win_h - bug_h - margin_y)),
                )
                bx, by = _scale_pos(raw_bx, raw_by, bug_w, bug_h, win_w, win_h)
                ctrl = xbmcgui.ControlImage(
                    bx,
                    by,
                    bug_w,
                    bug_h,
                    img,
                    aspectRatio=2,
                    colorDiffuse=diffuse,
                )
                win.addControl(ctrl)
                self._record_cid("overlay_bug_cids", ctrl)
                cid = ctrl.getId()
                trans_pct = max(50, min(90, get_setting_int("ChannelBug_Transparency", 60)))
                fade_peak = max(20, min(55, 100 - trans_pct))
                fade_low = max(12, fade_peak - 15)
                ctrl.setVisibleCondition("[Player.Playing + !Window.IsVisible(fullscreeninfo)]")
                ctrl.setAnimations(
                    [
                        ("Conditional", f"effect=fade start=0 end={fade_peak} time=600 delay=250 condition=Control.IsVisible({cid}) reversible=false"),
                        ("Conditional", f"effect=fade start={fade_peak} end={fade_low} time=1000 delay=2800 condition=Control.IsVisible({cid}) reversible=false"),
                        ("Visible", f"effect=fade start={fade_low} end={fade_peak} time=2400 delay=5000 tween=sine loop=true condition=Control.IsVisible({cid}) reversible=false"),
                        ("Hidden", "effect=fade start=100 end=0 time=300 reversible=false"),
                    ]
                )
                self._bug_ctrl = ctrl
                log(f"Channel bug attached on Window(12005): {channel_name} -> {img}", -1)
            except Exception as exc:
                log(f"Channel bug attach failed: {exc}", 1)
                self._bug_ctrl = None

    def _remove_vignette(self) -> None:
        if IN_KODI and xbmcgui is not None:
            win = xbmcgui.Window(12005)
            for attr in ("_vignette_ctrl", "_mst3k_ctrl"):
                ctrl = getattr(self, attr, None)
                if ctrl is not None:
                    self._remove_ctrl(win, ctrl)
                    setattr(self, attr, None)
            self._purge_prop_cids(win, "overlay_vig_cids")
        self._mst3k_next_flip = 0.0

    def show_onnext(
        self,
        next_prog: dict[str, Any],
        channel_name: str = "",
        duration_sec: int | None = None,
    ) -> None:
        if not self.enabled or not next_prog:
            return
        if get_setting_int("OnNext_Mode", 1) == 0:
            return
        if duration_sec is None:
            duration_sec = min(10, max(5, get_setting_int("OSD_Timer", 8)))

        next_title = str(next_prog.get("title") or "").strip()
        next_sub = str(next_prog.get("subtitle") or "").strip()
        meta = next_prog.get("meta") or {}
        s_num = next_prog.get("season") if next_prog.get("season") is not None else meta.get("season")
        e_num = next_prog.get("episode") if next_prog.get("episode") is not None else meta.get("episode")
        ep_tag = ""
        if s_num is not None and e_num is not None:
            try:
                si, ei = int(s_num), int(e_num)
                if si >= 0 and ei > 0:
                    ep_tag = f"S{si:02d}E{ei:02d}"
            except (TypeError, ValueError):
                pass
        sub_line = f"{ep_tag}  •  {next_sub}" if (ep_tag and next_sub) else (ep_tag or next_sub or channel_name)
        start_ts = int(next_prog.get("start") or 0)
        air_str = ""
        if start_ts > 0:
            try:
                air_str = time.strftime("%I:%M %p", time.localtime(start_ts)).lstrip("0")
            except Exception:
                air_str = ""
        kicker_txt = f"COMING UP NEXT  •  {air_str}" if air_str else "COMING UP NEXT"
        if channel_name and not air_str:
            kicker_txt = f"COMING UP NEXT  •  {channel_name}"
        label_txt = f"Up Next on {channel_name}: {next_title}" if channel_name else f"Up Next: {next_title}"
        if ep_tag:
            label_txt = f"{label_txt} ({ep_tag})"
        if next_sub:
            label_txt = f"{label_txt} — {next_sub}"

        with self._lock:
            set_property("onnext.title", label_txt)
            if not (IN_KODI and xbmcgui is not None):
                return

            try:
                win = xbmcgui.Window(12005)
                win_w = win.getWidth() or 1920
                win_h = win.getHeight() or 1080
                sx = win_w / 1920.0
                sy = win_h / 1080.0
                thumb_w = max(96, int(round(224 * sx)))
                thumb_h = max(54, int(round(126 * sy)))
                gap = max(8, int(round(16 * sx)))
                pad_r = max(12, int(round(24 * sx)))
                def_nx = max(12, int(round(72 * sx)))
                def_ny = max(20, win_h - thumb_h - max(24, int(round(90 * sy))))
                raw_nx, raw_ny = _parse_xy(get_setting("OnNext_Position_XY", ""), (def_nx, def_ny))
                nx, ny = _scale_pos(raw_nx, raw_ny, min(win_w, thumb_w + gap + 180), thumb_h, win_w, win_h)
                text_x = nx + thumb_w + gap
                text_w = max(160, min(int(round(520 * max(sx, 0.72))), win_w - text_x - pad_r))
                art = {**(meta.get("art") or {}), **(next_prog.get("art") or {})}
                thumb = (
                    str(next_prog.get("icon") or "").strip()
                    or get_unified_thumb({**meta, **next_prog, "art": art})
                    or f"{self._proxy_base()}/logos/{quote(channel_name or next_title)}.png?v=2"
                )
                cond = "[Player.Playing + !Window.IsVisible(fullscreeninfo)]"
                anims = [
                    ("Visible", "effect=slide start=-40,0 end=0,0 time=320 tween=cubic reversible=false"),
                    ("Visible", "effect=fade start=0 end=100 time=280 reversible=false"),
                    ("Hidden", "effect=fade start=100 end=0 time=240 reversible=false"),
                ]

                self._hide_onnext_controls()
                row1_h = max(18, int(round(28 * sy)))
                row2_y = ny + max(20, int(round(40 * sy)))
                row2_h = max(24, int(round(42 * sy)))
                row3_y = ny + max(44, int(round(84 * sy)))
                row3_h = max(18, int(round(32 * sy)))

                t_ctrl = xbmcgui.ControlImage(nx, ny, thumb_w, thumb_h, thumb, aspectRatio=2)
                k_ctrl = xbmcgui.ControlLabel(text_x, ny + max(4, int(round(8 * sy))), text_w, row1_h, kicker_txt, font="font12", textColor="0xFF5DADE2")
                l_ctrl = xbmcgui.ControlLabel(text_x, row2_y, text_w, row2_h, next_title or channel_name, font="font14", textColor="0xFFFFFFFF")
                s_ctrl = xbmcgui.ControlLabel(text_x, row3_y, text_w, row3_h, sub_line, font="font12", textColor="0xFFB0C4D8")

                for ctrl in (t_ctrl, k_ctrl, l_ctrl, s_ctrl):
                    win.addControl(ctrl)
                    self._record_cid("overlay_next_cids", ctrl)
                    ctrl.setVisibleCondition(cond)
                    ctrl.setAnimations(anims)

                self._next_bg_ctrl = None
                self._next_accent_ctrl = None
                self._next_thumb_ctrl = t_ctrl
                self._next_kicker_ctrl = k_ctrl
                self._next_label_ctrl = l_ctrl
                self._next_sub_ctrl = s_ctrl
                show_secs = max(5, min(12, duration_sec))
                self._onnext_until = time.monotonic() + show_secs
                self._onnext_seq += 1
                seq = self._onnext_seq
                t = threading.Timer(show_secs, self._auto_hide_onnext, args=(seq,))
                t.daemon = True
                t.start()
            except Exception as exc:
                log(f"OnNext attach failed: {exc}", 1)

    def _auto_hide_onnext(self, seq: int) -> None:
        with self._lock:
            if self._onnext_seq == seq and self._onnext_until > 0:
                self._hide_onnext_controls()
                self._onnext_until = 0.0

    def tick(self) -> None:
        """Called periodically by service loop to auto-hide expired OnNext banner and cycle MST3K."""
        with self._lock:
            now_m = time.monotonic()
            if self._onnext_until > 0 and now_m >= self._onnext_until:
                self._hide_onnext_controls()
                self._onnext_until = 0.0
            if (
                self._mst3k_ctrl is not None
                and self._mst3k_next_flip > 0
                and now_m >= self._mst3k_next_flip
                and IN_KODI
            ):
                self._mst3k_idx = 1 - self._mst3k_idx
                tex_name = "MST3K_2.gif" if self._mst3k_idx else "MST3K_1.gif"
                try:
                    self._mst3k_ctrl.setImage(
                        f"{get_addon_path()}/resources/skins/default/media/overlays/{tex_name}"
                    )
                except Exception:
                    pass
                self._mst3k_next_flip = now_m + 5.0

    def _hide_onnext_controls(self) -> None:
        if IN_KODI and xbmcgui is not None:
            win = xbmcgui.Window(12005)
            for attr in ("_next_thumb_ctrl", "_next_label_ctrl", "_next_bg_ctrl", "_next_accent_ctrl", "_next_kicker_ctrl", "_next_sub_ctrl"):
                c = getattr(self, attr, None)
                if c is not None:
                    self._remove_ctrl(win, c)
                    setattr(self, attr, None)
            self._purge_prop_cids(win, "overlay_next_cids")
        clear_property("onnext.title")

    def hide(self) -> None:
        with self._lock:
            self._hide_onnext_controls()
            self._remove_vignette()
            self._remove_bug_ctrl()
            self.active = False
            self._shown_for_file = ""
            set_property("OVERLAY.Running", "false")
            clear_property("overlay.channel")
            clear_property("overlay.title")


def is_autonext_eligible(ctx: dict[str, Any]) -> bool:
    """Return True if ended playback belongs to an active live PseudoTV channel."""
    if not ctx or not ctx.get("chid"):
        return False
    if ctx.get("is_epg") or ctx.get("is_rec"):
        return False
    live_mode = str(ctx.get("live_mode") or "")
    if live_mode in ("vod", "dvr", "playlist"):
        return False
    if ctx.get("direct_chain"):
        return True
    return live_mode == "live" and bool(ctx.get("is_tv") or ctx.get("is_radio"))


class MemPlayer(_BasePlayer):
    """Tracks PseudoTV Live playback for Trakt exclusion, bookmarks, Channel Bug, and OnNext."""

    def __init__(
        self,
        overlay: OverlayController | None = None,
        on_bookmark: Callable[[str, str, int], None] | None = None,
        resolve_channel: Callable[[str], tuple[str, str, str, dict[str, Any]]] | None = None,
        on_playback_ended: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        if IN_KODI and xbmc is not None:
            super().__init__()
        self.overlay = overlay or OverlayController()
        self.on_bookmark = on_bookmark
        self.resolve_channel = resolve_channel
        self.on_playback_ended = on_playback_ended
        self._last_file: str = ""
        self._last_pos: int = 0
        self._active_rules: dict[str, Any] = {}
        self._orig_playcount: tuple[str, int, int] | None = None
        self._onnext_shown_file: str = ""
        self._intro_skipped_file: str = ""
        self.play_gen: int = 0
        self._ctx: dict[str, Any] = {}
        self._ctx_started_at: float = 0.0

    def _snapshot_watched_state(self, file_path: str) -> None:
        self._orig_playcount = None
        if not file_path or not IN_KODI:
            return
        if not (self._active_rules.get("rollback_watched") or get_setting_bool("Rollback_Watched", False)):
            return
        for media_type, method, list_key, id_key in (
            ("movie", "VideoLibrary.GetMovies", "movies", "movieid"),
            ("episode", "VideoLibrary.GetEpisodes", "episodes", "episodeid"),
        ):
            res = KodiRPC.call(
                method,
                {
                    "filter": {"field": "path", "operator": "contains", "value": file_path[-40:]},
                    "properties": ["file", "playcount"],
                    "limits": {"start": 0, "end": 10},
                },
            )
            for item in res.get(list_key, []):
                if item.get("file") == file_path:
                    self._orig_playcount = (media_type, int(item[id_key]), int(item.get("playcount", 0)))
                    return

    def _restore_watched_state(self) -> None:
        if not self._orig_playcount or not IN_KODI:
            return
        mtype, dbid, pcount = self._orig_playcount
        self._orig_playcount = None
        method = "VideoLibrary.SetMovieDetails" if mtype == "movie" else "VideoLibrary.SetEpisodeDetails"
        id_key = "movieid" if mtype == "movie" else "episodeid"
        KodiRPC.call(method, {id_key: dbid, "playcount": pcount, "resume": {"position": 0, "total": 0}})

    def _refresh_pvr_kind(self) -> None:
        if not self._ctx or not IN_KODI:
            return
        is_tv = get_info_bool("Pvr.IsPlayingTV")
        is_radio = get_info_bool("Pvr.IsPlayingRadio")
        is_epg = get_info_bool("Pvr.IsPlayingEpgTag")
        is_rec = get_info_bool("Pvr.IsPlayingRecording")
        self._ctx["is_tv"] = is_tv
        self._ctx["is_radio"] = is_radio
        self._ctx["is_epg"] = is_epg
        self._ctx["is_rec"] = is_rec
        self._ctx["pvr_seen"] = is_tv or is_radio or is_epg or is_rec

    def onAVStarted(self) -> None:
        self.play_gen += 1
        self._ctx = {}
        self._ctx_started_at = time.monotonic()
        chid = get_property(PROP_ACTIVE_CHANNEL)
        pvr_ch_name = get_info_label("VideoPlayer.ChannelName")
        if not chid and not pvr_ch_name:
            return

        live_mode = get_property(PROP_LIVE_MODE)
        raw_prog_start = get_property(PROP_LIVE_PROG_START)
        direct_chain = get_property(PROP_LIVE_DIRECT_CHAIN) == "1"

        ch_name = pvr_ch_name or chid
        logo_url = ""
        rules: dict[str, Any] = {}
        if self.resolve_channel:
            resolved_id, resolved_name, resolved_logo, rules = self.resolve_channel(chid or pvr_ch_name)
            if resolved_id:
                chid = resolved_id
                set_property(PROP_ACTIVE_CHANNEL, chid)
            if resolved_name:
                ch_name = resolved_name
            logo_url = resolved_logo

        if not chid and not pvr_ch_name:
            return

        self._active_rules = rules
        restart_pct = int(
            rules.get("restart_percentage")
            or get_setting_int("Replay_Percentage", 0)
            or get_setting_int("Restart_Percentage", 85)
        )
        set_property("restart_percentage", str(max(1, min(99, restart_pct))))
        if (rules.get("disable_trakt") or get_setting_bool("Disable_Trakt", True)) and IN_KODI and xbmcgui is not None:
            xbmcgui.Window(10000).setProperty("script.trakt.exclude", "1")
        if rules.get("force_subtitles") and IN_KODI:
            try:
                self.showSubtitles(True)
            except Exception:
                pass
        try:
            self._last_file = self.getPlayingFile() if IN_KODI else ""
        except Exception:
            self._last_file = ""
        self._onnext_shown_file = ""
        self._intro_skipped_file = ""
        self._ctx = {
            "gen": self.play_gen,
            "chid": chid,
            "ch_name": ch_name,
            "file": self._last_file,
            "prog_start": int(raw_prog_start) if raw_prog_start.isdigit() else 0,
            "live_mode": live_mode,
            "direct_chain": direct_chain,
            "is_tv": False,
            "is_radio": False,
            "is_epg": False,
            "is_rec": False,
            "pvr_seen": False,
        }
        self._refresh_pvr_kind()
        raw_seek = get_property(PROP_LIVE_SEEK_TARGET)
        clear_property(PROP_LIVE_SEEK_TARGET)
        if raw_seek.isdigit() and int(raw_seek) > 0 and IN_KODI:
            target_sec = float(int(raw_seek))
            try:
                if self.getTime() < max(5.0, target_sec - 10.0):
                    self.seekTime(target_sec)
                    log(f"Realtime PVR seek applied on {ch_name}: {int(target_sec)}s", -1)
            except Exception:
                pass
        self.overlay.show(channel_name=ch_name, logo_url=logo_url, rules=rules)
        show_info = rules.get("info_on_change")
        if show_info is None:
            show_info = get_setting_bool("Enable_OnInfo", False)
        if show_info and IN_KODI:
            now_title = get_info_label("VideoPlayer.Title") or ch_name
            self.overlay.show_onnext(
                {"title": now_title, "icon": logo_url},
                channel_name=ch_name,
                duration_sec=max(3, get_setting_int("OSD_Timer", 5)),
            )
        self._snapshot_watched_state(self._last_file)

    def check_progress(self, get_upnext_fn: Callable[[str], tuple[Any, list[dict[str, Any]]]]) -> None:
        """Called every ~2s from MemService loop to trigger OnNext near programme end."""
        self.overlay.tick()
        if not IN_KODI:
            return
        if self._ctx and not self._ctx.get("pvr_seen") and (time.monotonic() - self._ctx_started_at) <= 8.0:
            self._refresh_pvr_kind()
        chid = get_property(PROP_ACTIVE_CHANNEL)
        if not chid:
            return
        try:
            if not self.isPlayingVideo():
                return
            total = float(self.getTotalTime())
            pos = float(self.getTime())
        except Exception:
            return

        if total <= 60:
            return
        if (
            self._last_file
            and self._intro_skipped_file != self._last_file
            and (self._active_rules.get("skip_intro") or get_setting_bool("Enable_Skip_Intro", False))
        ):
            max_win = int(self._active_rules.get("skip_intro_max") or 300)
            target = get_edl_intro_skip_target(self._last_file, pos, max_window=max_win)
            if target > pos + 1:
                self._intro_skipped_file = self._last_file
                try:
                    self.seekTime(target)
                    log(f"EDL SkipIntro: jumped to {target:.1f}s in {self._last_file}", -1)
                except Exception:
                    pass
        rem = total - pos
        if 12 <= rem <= 45 and self._onnext_shown_file != self._last_file:
            self._onnext_shown_file = self._last_file
            if self._active_rules.get("show_onnext") is False:
                return
            _curr, upnext = get_upnext_fn(chid)
            if upnext:
                ch_name = get_info_label("VideoPlayer.ChannelName") or chid
                self.overlay.show_onnext(upnext[0], channel_name=ch_name)

    def onPlayBackPaused(self) -> None:
        self._record_bookmark()

    def onPlayBackStopped(self) -> None:
        self.play_gen += 1
        self._ctx = {}
        self._record_bookmark()
        self._cleanup()

    def onPlayBackEnded(self) -> None:
        ctx = dict(self._ctx)
        self._ctx = {}
        eligible = is_autonext_eligible(ctx)
        self._cleanup()
        if eligible and self.on_playback_ended:
            self.on_playback_ended(ctx)

    def _record_bookmark(self) -> None:
        chid = get_property("active_channel")
        if not chid or not self.on_bookmark:
            return
        if IN_KODI:
            try:
                self._last_pos = int(self.getTime())
            except Exception:
                pass
        if self._last_file and self._last_pos > 0:
            self.on_bookmark(chid, self._last_file, self._last_pos)

    def _cleanup(self) -> None:
        self._restore_watched_state()
        self._active_rules = {}
        self.overlay.hide()
        clear_property(PROP_ACTIVE_CHANNEL)
        clear_property(PROP_LIVE_MODE)
        clear_property(PROP_LIVE_PROG_START)
        clear_property(PROP_LIVE_DIRECT_CHAIN)
        if IN_KODI and xbmcgui is not None:
            xbmcgui.Window(10000).clearProperty("script.trakt.exclude")
