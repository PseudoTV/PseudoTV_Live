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

import os
import random
import re
import struct
import threading
import time
import zlib
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from .constants import (
    ADDON_ID,
    DEFAULT_PROXY_HOST,
    DEFAULT_PROXY_PORT,
    FLAG_FILLER,
    PROP_ACTIVE_CHANNEL,
    PROP_LIVE_DIRECT_CHAIN,
    PROP_LIVE_MODE,
    PROP_LIVE_PROG_START,
    PROP_LIVE_SEEK_TARGET,
)
from .edl import get_edl_intro_skip_target
from .kodi_compat import (
    IN_KODI,
    clear_property,
    execute_builtin,
    get_addon_path,
    get_info_bool,
    get_info_label,
    get_monitor,
    get_property,
    get_setting,
    get_setting_bool,
    get_setting_int,
    log,
    set_property,
    translate_path,
)
from .kodi_rpc import KodiRPC
from .sources import get_unified_thumb

try:
    import xbmc
    import xbmcgui
    import xbmcvfs
except ImportError:
    xbmc = None
    xbmcgui = None
    xbmcvfs = None

_BasePlayer = xbmc.Player if (IN_KODI and xbmc is not None) else object
_BaseWindow = xbmcgui.WindowXML if (IN_KODI and xbmcgui is not None) else object
_BaseDialog = xbmcgui.WindowXMLDialog if (IN_KODI and xbmcgui is not None) else object
_POS_RE = re.compile(r"(-?\d+)\s*,\s*(-?\d+)")
_DAY_RE = re.compile(r"_Day(?=\.[^.]+$)", re.IGNORECASE)
_NIGHT_RE = re.compile(r"_Night(?=\.[^.]+$)", re.IGNORECASE)
_OVERLAY_IMG_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp")
_OVERLAY_BOX_CACHE: dict[str, tuple[float, float, float, float] | None] = {}
_OVERLAY_VISIBLE_COND = "[Player.Playing + !Window.IsVisible(fullscreeninfo) + !Window.IsVisible(videoosd) + !Window.IsVisible(seekbar)]"
_OVERLAY_FADE_ANIMS = [
    ("Visible", "effect=fade start=0 end=100 time=400 tween=sine reversible=false"),
    ("Hidden", "effect=fade start=100 end=0 time=350 tween=sine reversible=false"),
]
_MINI_OSD_ANIMS_XML = (
    '\t\t\t<animation effect="fade" start="0" end="100" time="220" tween="sine" reversible="false">Visible</animation>\n'
    '\t\t\t<animation effect="slide" start="0,12" end="0,0" time="220" tween="cubic" reversible="false">Visible</animation>\n'
    '\t\t\t<animation effect="fade" start="100" end="0" time="180" tween="sine" reversible="false">Hidden</animation>\n'
)
_ONNEXT_ANIMS_XML = (
    '\t\t\t<animation effect="slide" start="-24,0" end="0,0" time="260" tween="cubic" reversible="false">Visible</animation>\n'
    '\t\t\t<animation effect="fade" start="0" end="100" time="240" tween="sine" reversible="false">Visible</animation>\n'
    '\t\t\t<animation effect="fade" start="100" end="0" time="220" tween="sine" reversible="false">Hidden</animation>\n'
)


def _channel_bug_anims(cid: int, fade_peak: int, fade_low: int) -> list[tuple[str, str]]:
    """Smooth zero-flash Channel Bug fade-in, pulse breathing, and fade-out."""
    return [
        ("Visible", f"effect=fade start=0 end={fade_peak} time=1400 tween=sine reversible=false"),
        ("Conditional", f"effect=fade start={fade_peak} end={fade_low} time=2800 delay=1800 tween=sine pulse=true condition=Control.IsVisible({cid}) reversible=false"),
        ("Hidden", f"effect=fade start={fade_peak} end=0 time=400 tween=sine reversible=false"),
    ]


def _attach_animated_ctrl(win: Any, ctrl: Any, visible_cond: str, anims: list[tuple[str, str]]) -> None:
    """Attach a dynamic control with animations/visibility bound before showing (prevents 1-frame flash)."""
    if hasattr(ctrl, "setVisible"):
        ctrl.setVisible(False)
    win.addControl(ctrl)
    if hasattr(ctrl, "setVisibleCondition"):
        ctrl.setVisibleCondition(visible_cond)
    if hasattr(ctrl, "setAnimations"):
        ctrl.setAnimations(anims)
    if hasattr(ctrl, "setVisible"):
        ctrl.setVisible(True)
_BURN_IN_SHIFT_SEC = 45.0
_BURN_IN_OFFSETS = ((0, 0), (8, 4), (16, 0), (8, -6), (0, -12), (-8, -6), (-16, 0), (-8, 4))


def _overlay_brightness_diffuse(override_pct: Any = None) -> str:
    """Return AAFFFFFF hex diffuse for Overlay_Brightness (30-100%), or '' at 100%."""
    if override_pct is not None and str(override_pct).strip() != "":
        raw = int(override_pct)
    else:
        raw = get_setting_int("Overlay_Brightness", 100)
    pct = max(30, min(100, raw))
    if pct >= 100:
        return ""
    v = int(round(255 * pct / 100.0))
    return f"FF{v:02X}{v:02X}{v:02X}"


def _overlay_addon_resources_dir(addon_id: str) -> str:
    """Return the local ``resources/`` directory for an overlay image resource addon."""
    clean_id = os.path.basename(str(addon_id or "").strip())
    if not clean_id:
        return ""
    base_parent = os.path.dirname(get_addon_path().rstrip("/\\"))
    cand = os.path.join(base_parent, clean_id, "resources")
    if os.path.isdir(cand):
        return cand
    if IN_KODI:
        try:
            import xbmcvfs

            k_cand = xbmcvfs.translatePath(f"special://home/addons/{clean_id}/resources").rstrip("/\\")
            if os.path.isdir(k_cand):
                return k_cand
        except Exception:
            pass
    return ""


def resolve_overlay_addon_file(addon_id: str, filename: str) -> str:
    """Resolve an image filename inside a configured overlay resource addon."""
    res_dir = _overlay_addon_resources_dir(addon_id)
    fname = os.path.basename(str(filename or "").strip())
    if not res_dir or not fname:
        return ""
    cand = os.path.join(res_dir, fname)
    return cand if os.path.isfile(cand) else ""


def _parse_hhmm_minutes(raw: str) -> int | None:
    """Parse '6:42 AM' or '18:30' into minutes since midnight, or None."""
    s = str(raw or "").strip().upper()
    if not s:
        return None
    m = re.match(r"^(\d{1,2}):(\d{2})(?:\s*(AM|PM))?", s)
    if not m:
        return None
    hr, mn = int(m.group(1)), int(m.group(2))
    ampm = m.group(3)
    if ampm == "PM" and hr < 12:
        hr += 12
    elif ampm == "AM" and hr == 12:
        hr = 0
    if 0 <= hr <= 23 and 0 <= mn <= 59:
        return hr * 60 + mn
    return None


def _is_night_time(now_hour: int | None = None) -> bool:
    """Return True between sunset and sunrise (uses Kodi Weather sunrise/sunset when available)."""
    if now_hour is not None:
        hr = int(now_hour)
        return hr < 6 or hr > 18
    lt = time.localtime()
    now_mins = lt.tm_hour * 60 + lt.tm_min
    if IN_KODI:
        sr = _parse_hhmm_minutes(get_info_label("Window(Weather).Property(Today.Sunrise)"))
        ss = _parse_hhmm_minutes(get_info_label("Window(Weather).Property(Today.Sunset)"))
        if sr is not None and ss is not None and sr < ss:
            return now_mins < sr or now_mins >= ss
    return lt.tm_hour < 6 or lt.tm_hour > 18


def resolve_vignette_path(vig_val: str, now_hour: int | None = None) -> str:
    """Resolve a vignette path (including ``resource://<addon>/<file>``) and swap _Day/_Night by sunrise/sunset."""
    raw = str(vig_val or "").strip()
    if not raw:
        return ""
    if raw.startswith("resource://"):
        rest = raw[len("resource://") :].lstrip("/")
        if "/" not in rest:
            return ""
        addon_id, fname = rest.split("/", 1)
        path = resolve_overlay_addon_file(addon_id, fname)
    else:
        path = translate_path(raw) if raw.startswith("special://") else raw
    if not path:
        return ""
    if _is_night_time(now_hour):
        m = _DAY_RE.search(path)
        if m:
            alt = path[: m.start()] + "_Night" + path[m.end() :]
            if os.path.isfile(alt):
                return alt
    else:
        m = _NIGHT_RE.search(path)
        if m:
            alt = path[: m.start()] + "_Day" + path[m.end() :]
            if os.path.isfile(alt):
                return alt
    return path


def list_overlay_vignettes(resource_addons_str: str | None = None) -> list[dict[str, str]]:
    """List overlay images from configured ``Resource_Overlays`` addons, pairing _Day/_Night into one entry."""
    raw_setting = get_setting("Resource_Overlays", "resource.images.overlays.crttv") if resource_addons_str is None else resource_addons_str
    addon_ids: list[str] = []
    for part in re.split(r"[|,]", str(raw_setting or "")):
        aid = part.strip()
        if aid and aid not in addon_ids:
            addon_ids.append(aid)

    entries: list[dict[str, str]] = []
    for aid in addon_ids:
        res_dir = _overlay_addon_resources_dir(aid)
        if not res_dir:
            continue
        try:
            files = sorted(f for f in os.listdir(res_dir) if f.lower().endswith(_OVERLAY_IMG_EXTS) and os.path.isfile(os.path.join(res_dir, f)))
        except OSError:
            continue
        groups: dict[tuple[str, str], dict[str, str]] = {}
        order: list[tuple[str, str]] = []
        for fname in files:
            stem, ext = os.path.splitext(fname)
            m_day = _DAY_RE.search(fname)
            m_night = _NIGHT_RE.search(fname)
            if m_day:
                base_stem = stem[: len(stem) - len(m_day.group(0))]
                role = "day"
            elif m_night:
                base_stem = stem[: len(stem) - len(m_night.group(0))]
                role = "night"
            else:
                base_stem = stem
                role = "single"
            key = (base_stem.lower(), ext.lower())
            if key not in groups:
                groups[key] = {"base_stem": base_stem}
                order.append(key)
            groups[key][role] = fname

        for key in order:
            grp = groups[key]
            day_f = grp.get("day", "")
            night_f = grp.get("night", "")
            single_f = grp.get("single", "")
            primary = day_f or single_f or night_f
            if not primary:
                continue
            pretty = grp["base_stem"].replace("_", " ").replace("-", " ").strip()
            has_pair = bool(day_f and night_f)
            entries.append(
                {
                    "value": f"resource://{aid}/{primary}",
                    "label": f"{pretty} (Day/Night)" if has_pair else pretty,
                    "preview_url": f"/media/addon-overlay/{quote(aid)}/{quote(primary)}",
                    "night_url": f"/media/addon-overlay/{quote(aid)}/{quote(night_f)}" if has_pair else "",
                    "addon_id": aid,
                }
            )
    return entries


def _read_png_alpha_rows(path: str) -> tuple[int, int, list[bytes]] | None:
    """Pure-Python stdlib PNG alpha extractor (RGBA/GA/indexed+tRNS) for environments without PIL."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos = 8
    w = h = bit_depth = color_type = interlace = 0
    idat = bytearray()
    trns = b""
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(chunk) >= 13:
            w, h, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", chunk[:13])
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if w <= 0 or h <= 0 or bit_depth != 8 or interlace != 0 or color_type not in (3, 4, 6):
        return None
    bpp = {3: 1, 4: 2, 6: 4}[color_type]
    stride = w * bpp
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error:
        return None
    if len(raw) < h * (stride + 1):
        return None
    prev = bytearray(stride)
    alpha_rows: list[bytes] = []
    idx = 0
    for _ in range(h):
        flt = raw[idx]
        idx += 1
        row = bytearray(raw[idx : idx + stride])
        idx += stride
        if flt == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif flt == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif flt == 3:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif flt == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        prev = row
        if color_type == 6:
            alpha_rows.append(bytes(row[3::4]))
        elif color_type == 4:
            alpha_rows.append(bytes(row[1::2]))
        else:
            alpha_rows.append(bytes(trns[px] if px < len(trns) else 255 for px in row))
    return w, h, alpha_rows


def _box_from_alpha_grid(w: int, h: int, is_trans_fn: Callable[[int, int], bool]) -> tuple[float, float, float, float] | None:
    step = max(1, min(4, min(w, h) // 64 or 1))
    min_x, min_y, max_x, max_y = w, h, -1, -1
    trans_cnt = 0
    total_cnt = 0
    for y in range(0, h, step):
        for x in range(0, w, step):
            total_cnt += 1
            if is_trans_fn(x, y):
                trans_cnt += 1
                min_x = min(min_x, x)
                max_x = max(max_x, x)
                min_y = min(min_y, y)
                max_y = max(max_y, y)
    if max_x < min_x or max_y < min_y or total_cnt <= 0:
        return None
    cov_w = (max_x - min_x) / float(w)
    cov_h = (max_y - min_y) / float(h)
    trans_ratio = trans_cnt / float(total_cnt)
    if (cov_w >= 0.90 and cov_h >= 0.90) or trans_ratio >= 0.85:
        return None
    return (
        round(min_x / float(w), 4),
        round(min_y / float(h), 4),
        round(min(1.0, (max_x + step) / float(w)), 4),
        round(min(1.0, (max_y + step) / float(h)), 4),
    )


def compute_overlay_transparent_box(image_path: str) -> tuple[float, float, float, float] | None:
    """Return normalized (x0, y0, x1, y1) of an overlay's transparent opening, or None if fullscreen."""
    key = str(image_path or "")
    if not key:
        return None
    if key in _OVERLAY_BOX_CACHE:
        return _OVERLAY_BOX_CACHE[key]
    res: tuple[float, float, float, float] | None = None
    try:
        from PIL import Image
    except ImportError:
        Image = None  # type: ignore[assignment]
    if Image is not None and os.path.isfile(key):
        try:
            with Image.open(key) as im:
                rgba = im.convert("RGBA")
                w, h = rgba.size
                if w > 0 and h > 0:
                    px = rgba.split()[3].load()
                    res = _box_from_alpha_grid(w, h, lambda x, y: px[x, y] < 128)
        except Exception:
            res = None
    elif os.path.isfile(key) and key.lower().endswith(".png"):
        parsed = _read_png_alpha_rows(key)
        if parsed is not None:
            w, h, rows = parsed
            res = _box_from_alpha_grid(w, h, lambda x, y: rows[y][x] < 128)
    if len(_OVERLAY_BOX_CACHE) >= 64:
        _OVERLAY_BOX_CACHE.clear()
    _OVERLAY_BOX_CACHE[key] = res
    return res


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


_CONFIRM_SWITCH_CACHE: tuple[float, bool] | None = None


def _kodi_confirm_channel_switch() -> bool:
    """Return Kodi's pvrplayback.confirmchannelswitch setting (defaults True)."""
    global _CONFIRM_SWITCH_CACHE
    now_m = time.monotonic()
    if _CONFIRM_SWITCH_CACHE is not None and (now_m - _CONFIRM_SWITCH_CACHE[0]) < 5.0:
        return _CONFIRM_SWITCH_CACHE[1]
    val = True
    if IN_KODI:
        try:
            res = KodiRPC.call("Settings.GetSettingValue", {"setting": "pvrplayback.confirmchannelswitch"})
            if isinstance(res, dict) and "value" in res:
                val = bool(res["value"])
                _CONFIRM_SWITCH_CACHE = (now_m, val)
                return val
        except Exception:
            pass
    _CONFIRM_SWITCH_CACHE = (now_m, val)
    return val


def _forward_pvr_step_action(delta: int) -> None:
    """Return to FullscreenVideo and dispatch Up/Down (confirm mode) or ChannelUp/Down."""
    if xbmc is None:
        return
    confirm = _kodi_confirm_channel_switch()
    act_name = ("Up" if delta > 0 else "Down") if confirm else ("ChannelUp" if delta > 0 else "ChannelDown")

    def _dispatch() -> None:
        try:
            deadline = time.monotonic() + 0.45
            activated = False
            while not xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)"):
                if not activated:
                    xbmc.executebuiltin("ActivateWindow(12005)")
                    activated = True
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.03)
            time.sleep(0.04)
            xbmc.executebuiltin(f"Action({act_name})")
        except Exception:
            pass

    threading.Thread(target=_dispatch, daemon=True).start()


def _read_screen_aspect() -> float:
    """Return current Kodi viewport aspect ratio (defaults to 16:9 when unavailable)."""
    try:
        w = float(str(get_info_label("System.ScreenWidth") or "").strip() or 0)
        h = float(str(get_info_label("System.ScreenHeight") or "").strip() or 0)
        if w > 0 and h > 0:
            ar = w / h
            if 0.8 <= ar <= 3.5:
                return ar
    except (TypeError, ValueError):
        pass
    return 16.0 / 9.0


def _is_kodi_osd_visible() -> bool:
    """Return True if any Kodi playback OSD, info bar, seekbar, or PVR OSD dialog is currently visible."""
    if not IN_KODI or xbmc is None:
        return False
    try:
        return bool(
            xbmc.getCondVisibility(
                "Window.IsVisible(videoosd) | Window.IsVisible(fullscreeninfo) | "
                "Window.IsVisible(seekbar) | Window.IsVisible(playerprocessinfo) | "
                "Window.IsVisible(pvrosdchannels) | Window.IsVisible(pvrosdguide) | "
                "Player.DisplayAfterSeek"
            )
        )
    except Exception:
        return False


def _read_video_aspect() -> float:
    """Return active Kodi video aspect ratio (e.g. 1.33, 1.78, 2.35) or 0.0 if unavailable."""
    raw = str(get_info_label("VideoPlayer.VideoAspect") or "").strip()
    if not raw:
        return 0.0
    try:
        val = float(raw)
        return val if 0.5 <= val <= 4.0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def detect_active_aspect_from_bgra(
    bgra: bytes,
    width: int,
    height: int,
    luma_thresh: int = 18,
    frame_aspect: float = 0.0,
) -> float | None:
    """Detect active content aspect ratio by trimming black bars from a BGRA/RGBA frame.

    Returns None when the frame is all-black (or <20% active) so callers can capture another frame.
    """
    if width < 10 or height < 10 or len(bgra) < width * height * 4:
        return None
    min_row_hits = max(2, int(width * 0.05))
    min_col_hits = max(2, int(height * 0.05))
    stride = width * 4

    top = -1
    for y in range(height):
        row_off = y * stride
        hits = 0
        for x in range(0, stride, 4):
            p = row_off + x
            if bgra[p] > luma_thresh or bgra[p + 1] > luma_thresh or bgra[p + 2] > luma_thresh:
                hits += 1
                if hits >= min_row_hits:
                    top = y
                    break
        if top >= 0:
            break
    if top < 0:
        return None

    bottom = top
    for y in range(height - 1, top - 1, -1):
        row_off = y * stride
        hits = 0
        for x in range(0, stride, 4):
            p = row_off + x
            if bgra[p] > luma_thresh or bgra[p + 1] > luma_thresh or bgra[p + 2] > luma_thresh:
                hits += 1
                if hits >= min_row_hits:
                    bottom = y
                    break
        if bottom == y and y > top:
            break

    left = width
    right = -1
    for x in range(width):
        hits = 0
        x4 = x * 4
        for y in range(top, bottom + 1):
            p = y * stride + x4
            if bgra[p] > luma_thresh or bgra[p + 1] > luma_thresh or bgra[p + 2] > luma_thresh:
                hits += 1
                if hits >= min_col_hits:
                    left = x
                    break
        if left == x:
            break
    if left >= width:
        return None

    for x in range(width - 1, left - 1, -1):
        hits = 0
        x4 = x * 4
        for y in range(top, bottom + 1):
            p = y * stride + x4
            if bgra[p] > luma_thresh or bgra[p + 1] > luma_thresh or bgra[p + 2] > luma_thresh:
                hits += 1
                if hits >= min_col_hits:
                    right = x
                    break
        if right == x:
            break

    active_w = right - left + 1
    active_h = bottom - top + 1
    if active_w < width * 0.2 or active_h < height * 0.2:
        return None
    if 0.5 <= frame_aspect <= 4.0:
        ratio = frame_aspect * (active_w / float(width)) / (active_h / float(height))
    else:
        ratio = active_w / float(active_h)
    if not (0.5 <= ratio <= 4.0):
        return None
    return round(ratio, 2)


def _capture_frame_aspect_kodi(frame_aspect: float = 0.0) -> float | None:
    """Capture current video frame via Kodi xbmc.RenderCapture and detect non-black aspect ratio."""
    if not (IN_KODI and xbmc is not None and hasattr(xbmc, "RenderCapture")):
        return None
    try:
        cap = xbmc.RenderCapture()
        cap.capture(160, 90)
        try:
            raw_img = cap.getImage(1000)
        except TypeError:
            time.sleep(0.15)
            raw_img = cap.getImage()
        img_bytes = bytes(raw_img or b"")
        cw = int(cap.getWidth() or 160)
        ch = int(cap.getHeight() or 90)
        ar = detect_active_aspect_from_bgra(img_bytes, cw, ch, frame_aspect=frame_aspect)
        log(f"RenderCapture {cw}x{ch} bytes={len(img_bytes)} -> aspect={ar}", -1)
        return ar
    except Exception as exc:
        log(f"RenderCapture error: {exc}", 1)
        return None


def compute_black_bar_view_zoom(
    meta_aspect: float,
    active_aspect: float,
    target_box_ar: float = 0.0,
) -> float:
    """Compute Kodi Player.SetViewMode zoom to crop baked-in letterbox/pillarbox black bars."""
    if 0.5 <= meta_aspect <= 4.0 and 0.5 <= active_aspect <= 4.0 and abs(meta_aspect - active_aspect) > 0.04:
        zoom = max(meta_aspect / active_aspect, active_aspect / meta_aspect)
        return round(max(1.0, min(2.0, zoom)), 3)
    return 1.0


def compute_bezel_scaled_rects(
    box: tuple[float, float, float, float],
    content_aspect: float = 0.0,
    screen_aspect: float = 16.0 / 9.0,
) -> dict[str, tuple[int, int, int, int]]:
    """Compute 1080p rects for videowindow, channel bug, mini-OSD, and OnNext scaled inside bezel box."""
    x0, y0, x1, y1 = box
    bx0 = int(round(x0 * 1920))
    by0 = int(round(y0 * 1080))
    bw0 = max(160, int(round((x1 - x0) * 1920)))
    bh0 = max(90, int(round((y1 - y0) * 1080)))
    vx, vy, vw, vh = bx0, by0, bw0, bh0
    ux, uy, uw, uh = bx0, by0, bw0, bh0
    if 0.5 <= content_aspect <= 4.0:
        scr_ar = screen_aspect if 0.8 <= screen_aspect <= 3.5 else (16.0 / 9.0)
        phys_box_ar = ((x1 - x0) / max(0.05, y1 - y0)) * scr_ar
        diff = content_aspect - phys_box_ar
        if abs(diff) <= 0.40:
            # Real CRT overscan: expand videowindow behind the opaque bezel mask so the picture fills the glass
            if diff > 0.02:
                vw = min(1920, max(bw0, int(round(bw0 * (content_aspect / phys_box_ar)))))
                vx = bx0 - (vw - bw0) // 2
            elif diff < -0.02:
                vh = min(1080, max(bh0, int(round(bh0 * (phys_box_ar / content_aspect)))))
                vy = by0 - (vh - bh0) // 2
        else:
            # Wide/tall mismatch (e.g. 16:9 or 2.35:1 inside 4:3 CRT): letterbox/pillarbox inside visible glass
            if diff > 0.02:
                vh = max(90, int(round(bh0 * (phys_box_ar / content_aspect))))
                vy = by0 + (bh0 - vh) // 2
            elif diff < -0.02:
                vw = max(160, int(round(bw0 * (content_aspect / phys_box_ar))))
                vx = bx0 + (bw0 - vw) // 2
            ux, uy, uw, uh = vx, vy, vw, vh
    sx = uw / 1920.0
    sy = uh / 1080.0
    bug_w = max(48, int(round(136 * sx)))
    bug_h = max(32, int(round(96 * sy)))
    bug_mx = max(10, int(round(48 * sx)))
    bug_my = max(10, int(round(40 * sy)))
    bug_rect = (ux + uw - bug_w - bug_mx, uy + uh - bug_h - bug_my, bug_w, bug_h)
    osd_h = min(max(64, uh - 16), max(136, int(round(172 * sy))))
    osd_pad = max(12, int(round(28 * sx)))
    osd_rect = (ux + osd_pad, uy + uh - osd_h - max(10, int(round(24 * sy))), max(120, uw - osd_pad * 2), osd_h)
    gap_to_bug = max(12, int(round(24 * sx)))
    next_w = max(200, (bug_rect[0] - gap_to_bug) - (ux + osd_pad))
    next_h = max(60, int(round(108 * sy)))
    next_rect = (ux + osd_pad, uy + uh - next_h - max(12, int(round(32 * sy))), next_w, next_h)
    return {
        "video": (vx, vy, vw, vh),
        "bug": bug_rect,
        "osd": osd_rect,
        "onnext": next_rect,
    }


def _compute_osd_button_rects(ox: int, oy: int, ow: int, oh: int) -> list[tuple[int, int, int, int, int]]:
    """Return 6 mini-OSD button rects (cid, x, y, w, h) for Pause/Play, Stop, Ch -, Ch +, Mute, Restart."""
    pad_x = 14
    gap = 8
    bottom_pad = 8
    min_btn_y = oy + 92
    btn_h = max(26, min(36, int(round(oh * 0.25))))
    btn_y = max(min_btn_y, oy + oh - btn_h - bottom_pad)
    if btn_y + btn_h > oy + oh - 4:
        btn_h = max(24, (oy + oh - 4) - btn_y)
    avail_w = max(120, ow - pad_x * 2 - gap * 5)
    btn_w = max(44, min(124, avail_w // 6))
    cids = (510, 511, 512, 513, 514, 515)
    out: list[tuple[int, int, int, int, int]] = []
    cur_x = ox + pad_x
    for cid in cids:
        out.append((cid, cur_x, btn_y, btn_w, btn_h))
        cur_x += btn_w + gap
    return out


def format_programme_display(prog: dict[str, Any], channel_name: str = "") -> tuple[str, str, str]:
    """Return (display_title, short_ep_tag, sub_line) with 1x01 for episodes and (YYYY) for movies."""
    title = str(prog.get("title") or "").strip()
    subtitle = str(prog.get("subtitle") or "").strip()
    meta = prog.get("meta") or {}
    s_num = prog.get("season") if prog.get("season") is not None else meta.get("season")
    e_num = prog.get("episode") if prog.get("episode") is not None else meta.get("episode")
    ep_tag = ""
    if s_num is not None and e_num is not None:
        try:
            si, ei = int(s_num), int(e_num)
            if si >= 0 and ei > 0:
                ep_tag = f"{si}x{ei:02d}"
        except (TypeError, ValueError):
            pass
    if not ep_tag and title:
        raw_year = prog.get("year") if prog.get("year") is not None else meta.get("year")
        try:
            yr = int(raw_year) if raw_year not in (None, "") else 0
        except (TypeError, ValueError):
            yr = 0
        if 1850 <= yr <= 2100 and not re.search(r"\b(?:18|19|20)\d{2}\b", title):
            title = f"{title} ({yr})"
    sub_line = f"{ep_tag}  •  {subtitle}" if (ep_tag and subtitle) else (ep_tag or subtitle or channel_name)
    return title, ep_tag, sub_line


class TransitionBackgroundDialog(_BaseDialog):  # type: ignore[misc]
    """Nightly-style WindowXMLDialog backdrop shown between auto-next items (non-CRT)."""

    def __init__(
        self,
        xmlFilename: str,
        scriptPath: str,
        defaultSkin: str = "default",
        defaultRes: str = "1080i",
        tex_path: str = "",
        diffuse: str = "",
        show_gif: bool = True,
        onnext_title: str = "",
        onnext_icon: str = "",
        status_text: str = "",
    ) -> None:
        self.tex_path = tex_path
        self.diffuse = diffuse
        self.show_gif = show_gif
        self.onnext_title = onnext_title
        self.onnext_icon = onnext_icon
        self.status_text = status_text
        if IN_KODI and xbmcgui is not None:
            try:
                super().__init__(xmlFilename, scriptPath, defaultSkin, defaultRes)
            except Exception:
                pass

    def update_content(
        self,
        tex_path: str = "",
        diffuse: str = "",
        show_gif: bool = True,
        onnext_title: str = "",
        onnext_icon: str = "",
        status_text: str = "",
    ) -> None:
        self.tex_path = tex_path
        self.diffuse = diffuse
        self.show_gif = show_gif
        self.onnext_title = onnext_title
        self.onnext_icon = onnext_icon
        self.status_text = status_text
        self.onInit()

    def onInit(self) -> None:
        try:
            bg = self.getControl(40000)
            if self.tex_path:
                bg.setImage(self.tex_path)
            if self.diffuse and hasattr(bg, "setColorDiffuse"):
                bg.setColorDiffuse(self.diffuse)
        except Exception:
            pass
        try:
            self.getControl(40006).setVisible(bool(self.show_gif))
        except Exception:
            pass
        try:
            grp = self.getControl(40001)
            if self.onnext_title or self.onnext_icon:
                grp.setVisible(True)
                try:
                    img = self.getControl(40004)
                    if self.onnext_icon:
                        img.setImage(self.onnext_icon)
                        img.setVisible(True)
                    else:
                        img.setVisible(False)
                except Exception:
                    pass
                try:
                    self.getControl(40003).setText(self.onnext_title)
                except Exception:
                    pass
            else:
                grp.setVisible(False)
        except Exception:
            pass
        try:
            sb = self.getControl(40005)
            if self.status_text:
                sb.setText(self.status_text)
                sb.setVisible(True)
            else:
                sb.setVisible(False)
        except Exception:
            pass


class CRTBezelWindow(_BaseWindow):  # type: ignore[misc]
    """Custom WindowXML hosting a resized videowindow and scaled in-bezel overlays."""

    _OSD_CIDS = (500, 501, 502, 503, 504, 510, 511, 512, 513, 514, 515)

    def __init__(
        self,
        xmlFilename: str,
        scriptPath: str,
        defaultSkin: str = "default",
        defaultRes: str = "1080i",
        tex_path: str = "",
        box: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
        channel_name: str = "",
        on_step: Callable[[int], None] | None = None,
        on_close: Callable[[], None] | None = None,
        on_background: Callable[[], None] | None = None,
        on_restart: Callable[[], None] | None = None,
        get_upnext: Callable[[], str] | None = None,
    ) -> None:
        self.tex_path = tex_path
        self.box = box
        self.channel_name = channel_name
        self._on_step = on_step
        self._on_close = on_close
        self._on_background = on_background
        self._on_restart = on_restart
        self._get_upnext = get_upnext
        self._osd_until = 0.0
        self._onnext_until = 0.0
        self._upnext_text = ""
        self._has_bug = False
        self._closing = False
        if IN_KODI and xbmcgui is not None:
            try:
                super().__init__(xmlFilename, scriptPath, defaultSkin, defaultRes)
            except Exception:
                pass

    def onInit(self) -> None:
        try:
            self.setFocusId(999)
        except Exception:
            pass
        for cid in self._OSD_CIDS:
            self._set_ctrl_visible(cid, False)
        for cid in (600, 601, 602, 603):
            self._set_ctrl_visible(cid, False)

    def _set_ctrl_visible(self, cid: int, vis: bool) -> None:
        try:
            self.getControl(cid).setVisible(vis)
        except Exception:
            pass

    def _hide_mini_osd(self) -> None:
        self._osd_until = 0.0
        for cid in self._OSD_CIDS:
            self._set_ctrl_visible(cid, False)
        if getattr(self, "_has_bug", False):
            self._set_ctrl_visible(400, True)
        if self._onnext_until > time.monotonic():
            self._position_onnext(above_osd=False)
        try:
            self.setFocusId(999)
        except Exception:
            pass

    def _position_onnext(self, above_osd: bool) -> None:
        try:
            rects = compute_bezel_scaled_rects(self.box)
            nx, ny, nw, nh = rects["onnext"]
            if above_osd:
                _ox, oy, _ow, _oh = rects["osd"]
                ny = max(12, oy - nh - 8)
            next_tw = min(max(44, int(nh * 1.25)), max(44, nw // 3))
            next_tx = nx + next_tw + 16
            next_lw = max(100, nw - next_tw - 24)
            row1_h = min(28, max(20, nh // 3))
            row2_y = ny + row1_h + 10
            row2_h = min(24, max(18, nh - row1_h - 14))
            self.getControl(600).setPosition(nx, ny)
            c601 = self.getControl(601)
            c601.setPosition(nx + 8, ny + 8)
            c601.setWidth(next_tw)
            c601.setHeight(max(34, nh - 16))
            c602 = self.getControl(602)
            c602.setPosition(next_tx, ny + 8)
            c602.setWidth(next_lw)
            c602.setHeight(row1_h)
            c603 = self.getControl(603)
            c603.setPosition(next_tx, row2_y)
            c603.setWidth(next_lw)
            c603.setHeight(row2_h)
        except Exception:
            pass

    def _stop_playback(self) -> None:
        self._closing = True
        self.close()
        if self._on_close:
            self._on_close()
        if xbmc is not None:
            try:
                xbmc.Player().stop()
            except Exception:
                pass

    def _step_channel(self, delta: int) -> None:
        if _kodi_confirm_channel_switch():
            self._closing = True
            self.close()
            if self._on_background:
                self._on_background()
            elif self._on_close:
                self._on_close()
            _forward_pvr_step_action(delta)
        elif self._on_step:
            threading.Thread(target=self._on_step, args=(delta,), daemon=True).start()

    def toggle_mini_osd(self, duration: float = 8.0) -> None:
        if self._osd_until > time.monotonic():
            self._hide_mini_osd()
            return
        title = get_info_label("VideoPlayer.Title") or self.channel_name or "Live TV"
        sub = f"{self.channel_name}  •  {get_info_label('VideoPlayer.Time')}/{get_info_label('VideoPlayer.Duration')}".strip(" •/")
        thumb = (
            get_info_label("VideoPlayer.Art(thumb)")
            or get_info_label("Player.Art(thumb)")
            or get_info_label("VideoPlayer.Art(landscape)")
            or get_info_label("VideoPlayer.Cover")
        )
        raw_next = (
            self._upnext_text
            or get_info_label("VideoPlayer.NextTitle")
            or get_property("onnext.title")
            or ""
        ).strip()
        if raw_next and not raw_next.lower().startswith(("up next", "watching now", "now on")):
            upnext_txt = f"Up Next: {raw_next}"
        else:
            upnext_txt = raw_next
        try:
            self.getControl(501).setLabel(title)
            self.getControl(502).setLabel(sub)
            self.getControl(503).setImage(thumb or "")
            self.getControl(504).setLabel(upnext_txt)
        except Exception:
            pass
        try:
            self.getControl(510).setLabel("Play" if get_info_bool("Player.Paused") else "Pause")
        except Exception:
            pass
        try:
            self.getControl(514).setLabel("Unmute" if get_info_bool("Player.Muted") else "Mute")
        except Exception:
            pass
        for cid in self._OSD_CIDS:
            if cid == 503:
                self._set_ctrl_visible(cid, bool(thumb))
            elif cid == 504:
                self._set_ctrl_visible(cid, bool(upnext_txt))
            else:
                self._set_ctrl_visible(cid, True)
        self._set_ctrl_visible(400, False)
        if not upnext_txt and self._get_upnext:
            def _load_upnext() -> None:
                try:
                    lbl = self._get_upnext() if self._get_upnext else ""
                    if lbl and not self._closing and self._osd_until > time.monotonic():
                        self._upnext_text = lbl
                        self.getControl(504).setLabel(lbl)
                        self._set_ctrl_visible(504, True)
                except Exception:
                    pass

            threading.Thread(target=_load_upnext, daemon=True).start()
        try:
            self.setFocusId(510)
        except Exception:
            pass
        self._osd_until = time.monotonic() + duration
        if self._onnext_until > time.monotonic():
            self._position_onnext(above_osd=True)

    def show_scaled_onnext(self, kicker: str, title: str, sub: str, thumb: str, duration: float = 8.0) -> None:
        if (kicker or "").strip().upper() != "WATCHING NOW":
            self._upnext_text = f"Up Next: {title} ({sub})" if sub else f"Up Next: {title}"
        self._position_onnext(above_osd=(self._osd_until > time.monotonic()))
        try:
            self.getControl(601).setImage(thumb)
            self.getControl(602).setLabel(f"{kicker}  •  {title}" if kicker else title)
            self.getControl(603).setLabel(sub)
        except Exception:
            pass
        for cid in (600, 601, 602, 603):
            self._set_ctrl_visible(cid, True)
        self._onnext_until = time.monotonic() + duration

    def tick_timers(self, now_m: float) -> None:
        if self._osd_until > 0 and now_m >= self._osd_until:
            self._hide_mini_osd()
        if self._onnext_until > 0 and now_m >= self._onnext_until:
            self._onnext_until = 0.0
            for cid in (600, 601, 602, 603):
                self._set_ctrl_visible(cid, False)

    def onClick(self, controlId: int) -> None:
        if getattr(self, "_closing", False):
            return
        if controlId == 510:  # Pause / Play
            if xbmc is not None:
                xbmc.executebuiltin("Action(PlayPause)")
            try:
                btn = self.getControl(510)
                cur = str(btn.getLabel() or "")
                btn.setLabel("Play" if cur == "Pause" else "Pause")
            except Exception:
                pass
            self._osd_until = time.monotonic() + 8.0
        elif controlId == 515:  # Restart programme from 0:00
            self._hide_mini_osd()
            if self._on_restart:
                threading.Thread(target=self._on_restart, daemon=True).start()
        elif controlId == 511:  # Stop
            self._stop_playback()
        elif controlId == 512:  # Ch -
            self._hide_mini_osd()
            self._step_channel(-1)
        elif controlId == 513:  # Ch +
            self._hide_mini_osd()
            self._step_channel(1)
        elif controlId == 514:  # Mute / Unmute
            if xbmc is not None:
                xbmc.executebuiltin("Action(Mute)")
            try:
                btn = self.getControl(514)
                cur = str(btn.getLabel() or "")
                btn.setLabel("Unmute" if cur == "Mute" else "Mute")
            except Exception:
                pass
            self._osd_until = time.monotonic() + 8.0
        elif controlId == 515:  # Restart programme from 0:00
            self._hide_mini_osd()
            if self._on_restart:
                threading.Thread(target=self._on_restart, daemon=True).start()

    def onAction(self, action: Any) -> None:
        if getattr(self, "_closing", False):
            return
        try:
            aid = int(action.getId()) if hasattr(action, "getId") else int(action)
        except Exception:
            aid = 0
        osd_open = self._osd_until > time.monotonic()
        if aid in (10, 92):  # BACK / PREVIOUS_MENU -> dismiss mini-OSD first, else background overlay
            if osd_open:
                self._hide_mini_osd()
                return
            self._closing = True
            self.close()
            if self._on_background:
                self._on_background()
            elif self._on_close:
                self._on_close()
            if xbmc is not None and xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)"):
                xbmc.executebuiltin("Action(Back)")
        elif aid in (1, 2):  # LEFT / RIGHT
            if osd_open:
                self._osd_until = time.monotonic() + 8.0
        elif aid == 7:  # SELECT / OK -> open mini-OSD if hidden (otherwise let Kodi fire onClick)
            if not osd_open:
                self.toggle_mini_osd()
        elif aid == 13:  # STOP
            self._stop_playback()
        elif aid in (11, 24):  # INFO / OSD -> scaled mini-OSD, bezel stays open
            self.toggle_mini_osd()
        elif aid in (3, 4, 5, 6):  # UP / DOWN / PAGE_UP / PAGE_DOWN
            if osd_open:
                self._hide_mini_osd()
            self._step_channel(1 if aid in (3, 5) else -1)
        elif aid == 184:  # CHANNEL_UP
            if self._on_step:
                threading.Thread(target=self._on_step, args=(1,), daemon=True).start()
        elif aid == 185:  # CHANNEL_DOWN
            if self._on_step:
                threading.Thread(target=self._on_step, args=(-1,), daemon=True).start()
        elif aid in (12, 79, 229) and xbmc is not None:
            xbmc.executebuiltin("Action(PlayPause)")
        elif aid == 88 and xbmc is not None:
            xbmc.executebuiltin("Action(VolumeUp)")
        elif aid == 89 and xbmc is not None:
            xbmc.executebuiltin("Action(VolumeDown)")
        elif aid == 91 and xbmc is not None:
            xbmc.executebuiltin("Action(Mute)")


def _collect_radio_slideshow_images(artist_name: str = "") -> list[str]:
    """Collect deduplicated fanart/backdrop URLs for fullscreen radio visualisation fallback."""
    keys = (
        "MusicPlayer.Property(Fanart_Image)",
        "Player.Art(fanart)",
        "Player.Art(artist.fanart)",
        *(f"Player.Art(artist.fanart{i})" for i in range(1, 9)),
        "Player.Art(albumartist.fanart)",
        *(f"Player.Art(albumartist.fanart{i})" for i in range(1, 5)),
    )
    imgs: list[str] = []
    seen: set[str] = set()
    for k in keys:
        u = str(get_info_label(k) or "").strip()
        if u and u not in seen:
            seen.add(u)
            imgs.append(u)
    if artist_name:
        try:
            for u in KodiRPC.get_artist_art(artist_name):
                su = str(u or "").strip()
                if su and su not in seen:
                    seen.add(su)
                    imgs.append(su)
        except Exception:
            pass
    if not imgs:
        for k in ("Player.Art(album.thumb)", "Player.Art(thumb)"):
            u = str(get_info_label(k) or "").strip()
            if u and u not in seen:
                seen.add(u)
                imgs.append(u)
    return imgs


class OverlayController:
    """Manages non-modal Channel Bug & OnNext controls on Kodi Window(12005)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.active = False
        self._bug_ctrl = None
        self._vignette_ctrl = None
        self._crt_win: CRTBezelWindow | None = None
        self._crt_tex_path = ""
        self._crt_box: tuple[float, float, float, float] | None = None
        self._crt_file_path = ""
        self._crt_last_open_args: tuple[Any, ...] | None = None
        self._crt_bg_restore: tuple[Any, ...] | None = None
        self._crt_bg_cooldown_until: float = 0.0
        self._aspect_verify_gen: int = 0
        self._transition_win: Any = None
        self._transition_timer: threading.Timer | None = None
        self._saved_view_mode: dict[str, Any] | None = None
        self._mst3k_ctrl = None
        self._mst3k_idx: int = 0
        self._mst3k_next_flip: float = 0.0
        self._shift_idx: int = 0
        self._shift_next: float = 0.0
        self._bug_base_pos: tuple[int, int] | None = None
        self._crt_bug_base_pos: tuple[int, int] | None = None
        self._next_bg_ctrl = None
        self._next_accent_ctrl = None
        self._next_thumb_ctrl = None
        self._next_kicker_ctrl = None
        self._next_label_ctrl = None
        self._next_sub_ctrl = None
        self._onnext_until: float = 0.0
        self._onnext_seq: int = 0
        self._shown_for_file: str = ""
        self._radio_art_ctrl = None
        self._radio_art_list: list[str] = []
        self._radio_art_idx: int = 0
        self._radio_art_next: float = 0.0

    @property
    def enabled(self) -> bool:
        return get_setting_bool("Overlay_Enable", True)

    @property
    def channel_bug_enabled(self) -> bool:
        return get_setting_bool("Enable_ChannelBug", True)

    def _proxy_base(self) -> str:
        if get_setting_bool("Enable_Client", False):
            rem = (get_property("remote_server_url") or get_setting("Remote_Server_URL", "")).strip().rstrip("/")
            if rem.startswith(("http://", "https://")):
                return rem
        p = get_property("proxy_port")
        port = int(p) if p.isdigit() else DEFAULT_PROXY_PORT
        return f"http://{DEFAULT_PROXY_HOST}:{port}"

    def _remove_ctrl(self, win: Any, ctrl: Any) -> None:
        if ctrl is None:
            return
        try:
            if hasattr(ctrl, "setAnimations"):
                ctrl.setAnimations([("Conditional", "effect=fade start=0 end=0 time=0 condition=true")])
            if hasattr(ctrl, "setVisibleCondition"):
                ctrl.setVisibleCondition("false")
            ctrl.setVisible(False)
            if hasattr(ctrl, "setImage"):
                ctrl.setImage("", False)
            elif hasattr(ctrl, "setLabel"):
                ctrl.setLabel("")
        except Exception:
            pass
        try:
            win.removeControl(ctrl)
        except Exception as exc:
            if "does not exist" not in str(exc).lower():
                log(f"removeControl failed: {exc}", 1)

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
        file_path: str = "",
    ) -> None:
        rules = rules or {}
        with self._lock:
            self.stop_radio_slideshow()
            self._crt_bg_restore = None
            self._hide_onnext_controls()
            self._remove_vignette(close_crt=False)
            self._remove_bug_ctrl()
            if not self.enabled or rules.get("disable_overlay"):
                self.hide()
                return
            self.active = True
            self._shift_idx = 0
            self._shift_next = time.monotonic() + _BURN_IN_SHIFT_SEC
            self._bug_base_pos = None
            self._crt_bug_base_pos = None
            set_property("OVERLAY.Running", "true")
            set_property("overlay.channel", channel_name)

            if not (IN_KODI and xbmcgui is not None):
                return

            try:
                win = xbmcgui.Window(12005)
                win_w = win.getWidth() or 1920
                win_h = win.getHeight() or 1080

                # Optional CRT Scanlines / Vignette / Resource Overlay / Global Default / MST3K rule
                vig_raw = str(rules.get("vignette", "") or "").strip()
                if not vig_raw and not rules.get("mst3k"):
                    vig_raw = get_setting("Default_Overlay", "").strip()
                    if vig_raw.lower() == "custom":
                        vig_raw = get_setting("Default_Overlay_Custom", "").strip()
                vig_mode = vig_raw.lower()
                tex_path = ""
                if vig_mode in ("scanlines", "vignette", "crt"):
                    tex_name = "scanlines.png" if vig_mode in ("scanlines", "crt") else "vignette.png"
                    tex_path = f"{get_addon_path()}/resources/skins/default/media/overlays/{tex_name}"
                elif vig_raw and vig_mode not in ("off", "mst3k"):
                    tex_path = resolve_vignette_path(vig_raw)
                if tex_path:
                    box = compute_overlay_transparent_box(tex_path)
                    if box is not None:
                        img = (
                            logo_url
                            or get_info_label("VideoPlayer.ChannelLogo")
                            or f"{self._proxy_base()}/logos/{quote(channel_name or 'PseudoTV')}.png?v=2"
                        )
                        idle_bg = str(rules.get("overlay_idle_bg", "") or "").strip().lower()
                        idle_bg_custom = str(rules.get("overlay_idle_bg_custom", "") or "").strip()
                        self._open_crt_bezel_window(
                            tex_path,
                            box,
                            channel_name,
                            img if (self.channel_bug_enabled and rules.get("show_channel_bug") is not False) else "",
                            idle_bg=idle_bg,
                            idle_bg_custom=idle_bg_custom,
                            file_path=file_path,
                        )
                        return
                    self._close_crt_window()
                    self._restore_overlay_view_box()
                    v_ctrl = xbmcgui.ControlImage(-16, -16, win_w + 32, win_h + 32, tex_path, aspectRatio=0)
                    ov_diff = _overlay_brightness_diffuse(rules.get("overlay_brightness"))
                    if ov_diff and hasattr(v_ctrl, "setColorDiffuse"):
                        v_ctrl.setColorDiffuse(ov_diff)
                    _attach_animated_ctrl(win, v_ctrl, _OVERLAY_VISIBLE_COND, _OVERLAY_FADE_ANIMS)
                    self._record_cid("overlay_vig_cids", v_ctrl)
                    self._vignette_ctrl = v_ctrl
                if not tex_path:
                    self._close_crt_window()
                    self._restore_overlay_view_box()
                    if (
                        xbmc is not None
                        and xbmc.Player().isPlayingVideo()
                        and not xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)")
                    ):
                        xbmc.executebuiltin("ActivateWindow(12005)")
                if rules.get("mst3k") or vig_mode == "mst3k":
                    mst_path = f"{get_addon_path()}/resources/skins/default/media/overlays/MST3K_1.gif"
                    m_ctrl = xbmcgui.ControlImage(-16, -16, win_w + 32, win_h + 32, mst_path, aspectRatio=0)
                    ov_diff = _overlay_brightness_diffuse(rules.get("overlay_brightness"))
                    if ov_diff and hasattr(m_ctrl, "setColorDiffuse"):
                        m_ctrl.setColorDiffuse(ov_diff)
                    _attach_animated_ctrl(win, m_ctrl, _OVERLAY_VISIBLE_COND, _OVERLAY_FADE_ANIMS)
                    self._record_cid("overlay_vig_cids", m_ctrl)
                    self._mst3k_ctrl = m_ctrl
                    self._mst3k_idx = 0
                    self._mst3k_next_flip = time.monotonic() + 29.5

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
                trans_pct = max(50, min(90, get_setting_int("ChannelBug_Transparency", 60)))
                fade_peak = max(20, min(55, 100 - trans_pct))
                fade_low = max(12, fade_peak - 15)
                if hasattr(ctrl, "setVisible"):
                    ctrl.setVisible(False)
                win.addControl(ctrl)
                self._record_cid("overlay_bug_cids", ctrl)
                cid = ctrl.getId()
                if hasattr(ctrl, "setVisibleCondition"):
                    ctrl.setVisibleCondition(_OVERLAY_VISIBLE_COND)
                if hasattr(ctrl, "setAnimations"):
                    ctrl.setAnimations(_channel_bug_anims(cid, fade_peak, fade_low))
                if hasattr(ctrl, "setVisible"):
                    ctrl.setVisible(True)
                self._bug_base_pos = (bx, by)
                self._bug_ctrl = ctrl
                log(f"Channel bug attached on Window(12005): {channel_name} -> {img}", -1)
            except Exception as exc:
                log(f"Channel bug attach failed: {exc}", 1)
                self._bug_ctrl = None

    def _restore_overlay_view_box(self) -> None:
        if self._saved_view_mode is None or not IN_KODI:
            self._saved_view_mode = None
            return
        saved = dict(self._saved_view_mode)
        self._saved_view_mode = None
        if xbmc is None or not xbmc.Player().isPlayingVideo():
            return
        try:
            if saved:
                vm = saved.get("viewmode")
                if isinstance(vm, str) and vm and vm != "custom":
                    KodiRPC.call("Player.SetViewMode", {"viewmode": vm})
                else:
                    obj = {
                        k: saved[k]
                        for k in ("zoom", "verticalshift", "pixelratio", "nonlinearstretch")
                        if k in saved
                    }
                    if obj:
                        KodiRPC.call("Player.SetViewMode", {"viewmode": obj})
        except Exception:
            pass

    @staticmethod
    def _resolve_idle_bg_spec(idle_bg: str = "", idle_bg_custom: str = "") -> tuple[str, str]:
        """Return (texture_path, colorDiffuse) for the configured idle/transition background."""
        mode = (idle_bg or get_setting("Overlay_Idle_BG", "black") or "black").strip().lower()
        custom_bg = (idle_bg_custom or get_setting("Overlay_Idle_BG_Custom", "") or "").strip()
        if custom_bg.startswith("special://"):
            custom_bg = translate_path(custom_bg)
        if mode == "static":
            return ("backgrounds/static.gif", "")
        if mode == "green":
            return ("backgrounds/digital_static.gif", "")
        if mode == "custom" and custom_bg:
            return (custom_bg, "")
        return ("colors/black.png", "FF000000")

    def _write_crt_bezel_xml(
        self,
        addon_root: str,
        tex_path: str,
        box: tuple[float, float, float, float],
        bug_img: str = "",
        idle_bg: str = "",
        idle_bg_custom: str = "",
        content_aspect: float = 0.0,
        screen_aspect: float = 16.0 / 9.0,
    ) -> None:
        from xml.sax.saxutils import escape as xml_escape

        rects = compute_bezel_scaled_rects(box, content_aspect=content_aspect, screen_aspect=screen_aspect)
        bx0 = int(round(box[0] * 1920))
        by0 = int(round(box[1] * 1080))
        bw0 = max(160, int(round((box[2] - box[0]) * 1920)))
        bh0 = max(90, int(round((box[3] - box[1]) * 1080)))
        vx, vy, vw, vh = rects["video"]
        bx, by, bw, bh = rects["bug"]
        ox, oy, ow, oh = rects["osd"]
        nx, ny, nw, nh = rects["onnext"]
        bug_vis = "true" if bug_img else "false"
        bug_diffuse = _bug_diffuse_hex()
        trans_pct = max(50, min(90, get_setting_int("ChannelBug_Transparency", 60)))
        fade_peak = max(20, min(55, 100 - trans_pct))
        fade_low = max(12, fade_peak - 15)
        next_tw = min(max(44, int(nh * 1.25)), max(44, nw // 3))
        next_tx = nx + next_tw + 16
        next_lw = max(100, nw - next_tw - 24)
        next_r1_h = min(28, max(20, nh // 3))
        next_r2_y = ny + next_r1_h + 10
        next_r2_h = min(24, max(18, nh - next_r1_h - 14))
        tex_val, diffuse_val = self._resolve_idle_bg_spec(idle_bg, idle_bg_custom)
        if diffuse_val:
            idle_tex = f'<texture colordiffuse="{diffuse_val}">{xml_escape(tex_val)}</texture>'
        else:
            idle_tex = f"<texture>{xml_escape(tex_val)}</texture>"
        ov_diffuse = _overlay_brightness_diffuse(self._active_rules.get("overlay_brightness") if hasattr(self, "_active_rules") else None)
        ov_diffuse_xml = f"\t\t\t<colordiffuse>{ov_diffuse}</colordiffuse>\n" if ov_diffuse else ""
        osd_btn_labels = {510: "Pause", 511: "Stop", 512: "Ch -", 513: "Ch +", 514: "Mute", 515: "Restart"}
        osd_btn_rects = _compute_osd_button_rects(ox, oy, ow, oh)
        osd_btn_cids = [r[0] for r in osd_btn_rects]
        osd_btns_xml = ""
        for idx, (cid, bx_i, by_i, bw_i, bh_i) in enumerate(osd_btn_rects):
            left_id = osd_btn_cids[(idx - 1) % len(osd_btn_cids)]
            right_id = osd_btn_cids[(idx + 1) % len(osd_btn_cids)]
            osd_btns_xml += (
                f'\t\t<control type="button" id="{cid}">\n'
                f"\t\t\t<posx>{bx_i}</posx><posy>{by_i}</posy><width>{bw_i}</width><height>{bh_i}</height>\n"
                f"\t\t\t<label>{osd_btn_labels[cid]}</label>\n"
                f"\t\t\t<onleft>{left_id}</onleft><onright>{right_id}</onright>\n"
                "\t\t\t<onup>noop</onup><ondown>noop</ondown>\n"
                "\t\t\t<texturefocus colordiffuse=\"FF2E86C1\">colors/white.png</texturefocus>\n"
                "\t\t\t<texturenofocus colordiffuse=\"552A3B4C\">colors/white.png</texturenofocus>\n"
                "\t\t\t<font>font10</font><textcolor>FFD0DCE8</textcolor><focusedcolor>FFFFFFFF</focusedcolor>\n"
                "\t\t\t<align>center</align><aligny>center</aligny>\n"
                f"{_MINI_OSD_ANIMS_XML}"
                "\t\t</control>\n"
            )
        xml_path = os.path.join(addon_root, "resources", "skins", "default", "1080i", "plugin.video.pseudotv.live.crtbezel.xml")
        xml_body = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            "<window>\n"
            "\t<defaultcontrol always=\"true\">999</defaultcontrol>\n"
            "\t<coordinates>\n"
            "\t\t<system>1</system>\n"
            "\t\t<posx>0</posx>\n"
            "\t\t<posy>0</posy>\n"
            "\t</coordinates>\n"
            "\t<controls>\n"
            '\t\t<control type="button" id="999">\n'
            "\t\t\t<posx>-10</posx><posy>-10</posy><width>1</width><height>1</height>\n"
            "\t\t\t<onup>noop</onup><ondown>noop</ondown>\n"
            "\t\t</control>\n"
            '\t\t<control type="image" id="100">\n'
            "\t\t\t<posx>0</posx><posy>0</posy><width>1920</width><height>1080</height>\n"
            '\t\t\t<texture colordiffuse="FF000000">colors/black.png</texture>\n'
            "\t\t\t<aspectratio>stretch</aspectratio>\n"
            "\t\t</control>\n"
            '\t\t<control type="image" id="101">\n'
            f"\t\t\t<posx>{bx0}</posx><posy>{by0}</posy><width>{bw0}</width><height>{bh0}</height>\n"
            f"\t\t\t{idle_tex}\n"
            "\t\t\t<aspectratio>stretch</aspectratio>\n"
            "\t\t\t<visible>!Player.HasVideo</visible>\n"
            "\t\t</control>\n"
            '\t\t<control type="videowindow" id="200">\n'
            f"\t\t\t<posx>{vx}</posx><posy>{vy}</posy><width>{vw}</width><height>{vh}</height>\n"
            "\t\t</control>\n"
            '\t\t<control type="image" id="300">\n'
            "\t\t\t<posx>-16</posx><posy>-16</posy><width>1952</width><height>1112</height>\n"
            f"{ov_diffuse_xml}"
            f"\t\t\t<texture>{xml_escape(tex_path)}</texture>\n"
            "\t\t\t<aspectratio>stretch</aspectratio>\n"
            "\t\t\t<fadetime>350</fadetime>\n"
            '\t\t\t<animation effect="fade" start="0" end="100" time="350" tween="sine" reversible="false">WindowOpen</animation>\n'
            '\t\t\t<animation effect="fade" start="100" end="0" time="250" tween="sine" reversible="false">WindowClose</animation>\n'
            "\t\t</control>\n"
            '\t\t<control type="image" id="400">\n'
            f"\t\t\t<posx>{bx}</posx><posy>{by}</posy><width>{bw}</width><height>{bh}</height>\n"
            f"\t\t\t<colordiffuse>{bug_diffuse}</colordiffuse>\n"
            f"\t\t\t<texture>{xml_escape(bug_img)}</texture>\n"
            "\t\t\t<aspectratio>keep</aspectratio>\n"
            f"\t\t\t<visible>{bug_vis}</visible>\n"
            f'\t\t\t<animation effect="fade" start="0" end="{fade_peak}" time="1400" tween="sine" reversible="false">Visible</animation>\n'
            f'\t\t\t<animation effect="fade" start="{fade_peak}" end="{fade_low}" time="2800" delay="1800" tween="sine" pulse="true" condition="Control.IsVisible(400)" reversible="false">Conditional</animation>\n'
            f'\t\t\t<animation effect="fade" start="{fade_peak}" end="0" time="400" tween="sine" reversible="false">Hidden</animation>\n'
            "\t\t</control>\n"
            '\t\t<control type="image" id="500">\n'
            f"\t\t\t<posx>{ox}</posx><posy>{oy}</posy><width>{ow}</width><height>{oh}</height>\n"
            '\t\t\t<texture colordiffuse="E00B1420">colors/white.png</texture>\n'
            "\t\t\t<aspectratio>stretch</aspectratio>\n"
            f"{_MINI_OSD_ANIMS_XML}"
            "\t\t</control>\n"
            '\t\t<control type="label" id="501">\n'
            f"\t\t\t<posx>{ox + 16}</posx><posy>{oy + 8}</posy><width>{max(80, ow - 156)}</width><height>32</height>\n"
            "\t\t\t<font>font13</font><textcolor>FFFFFFFF</textcolor>\n"
            f"{_MINI_OSD_ANIMS_XML}"
            "\t\t</control>\n"
            '\t\t<control type="label" id="502">\n'
            f"\t\t\t<posx>{ox + 16}</posx><posy>{oy + 42}</posy><width>{max(80, ow - 156)}</width><height>26</height>\n"
            "\t\t\t<font>font12</font><textcolor>FF5DADE2</textcolor>\n"
            f"{_MINI_OSD_ANIMS_XML}"
            "\t\t</control>\n"
            '\t\t<control type="image" id="503">\n'
            f"\t\t\t<posx>{ox + ow - 130}</posx><posy>{oy + 8}</posy><width>114</width><height>72</height>\n"
            "\t\t\t<aspectratio align=\"right\" aligny=\"center\">keep</aspectratio>\n"
            f"{_MINI_OSD_ANIMS_XML}"
            "\t\t</control>\n"
            '\t\t<control type="label" id="504">\n'
            f"\t\t\t<posx>{ox + 16}</posx><posy>{oy + 66}</posy><width>{max(80, ow - 156)}</width><height>22</height>\n"
            "\t\t\t<font>font10</font><textcolor>FF9BB8D3</textcolor><scroll>true</scroll>\n"
            f"{_MINI_OSD_ANIMS_XML}"
            "\t\t</control>\n"
            f"{osd_btns_xml}"
            '\t\t<control type="image" id="600">\n'
            f"\t\t\t<posx>{nx}</posx><posy>{ny}</posy><width>{nw}</width><height>{nh}</height>\n"
            '\t\t\t<texture colordiffuse="CC0B1420">overlays/vignette.png</texture>\n'
            "\t\t\t<aspectratio>stretch</aspectratio>\n"
            "\t\t\t<visible>false</visible>\n"
            f"{_ONNEXT_ANIMS_XML}"
            "\t\t</control>\n"
            '\t\t<control type="image" id="601">\n'
            f"\t\t\t<posx>{nx + 8}</posx><posy>{ny + 8}</posy><width>{next_tw}</width><height>{max(34, nh - 16)}</height>\n"
            "\t\t\t<aspectratio>keep</aspectratio>\n"
            f"{_ONNEXT_ANIMS_XML}"
            "\t\t</control>\n"
            '\t\t<control type="label" id="602">\n'
            f"\t\t\t<posx>{next_tx}</posx><posy>{ny + 8}</posy><width>{next_lw}</width><height>{next_r1_h}</height>\n"
            "\t\t\t<font>font10</font><textcolor>FFFFFFFF</textcolor><scroll>true</scroll>\n"
            f"{_ONNEXT_ANIMS_XML}"
            "\t\t</control>\n"
            '\t\t<control type="label" id="603">\n'
            f"\t\t\t<posx>{next_tx}</posx><posy>{next_r2_y}</posy><width>{next_lw}</width><height>{next_r2_h}</height>\n"
            "\t\t\t<font>font10</font><textcolor>FFB0C4D8</textcolor><scroll>true</scroll>\n"
            f"{_ONNEXT_ANIMS_XML}"
            "\t\t</control>\n"
            "\t</controls>\n"
            "</window>\n"
        )
        os.makedirs(os.path.dirname(xml_path), exist_ok=True)
        try:
            if os.path.isfile(xml_path):
                with open(xml_path, "r", encoding="utf-8") as fh_r:
                    if fh_r.read() == xml_body:
                        return
        except OSError:
            pass
        with open(xml_path, "w", encoding="utf-8") as fh:
            fh.write(xml_body)

    def _open_crt_bezel_window(
        self,
        tex_path: str,
        box: tuple[float, float, float, float],
        channel_name: str,
        bug_img: str,
        idle_bg: str = "",
        idle_bg_custom: str = "",
        file_path: str = "",
        content_aspect_override: float = 0.0,
    ) -> None:
        if not (IN_KODI and xbmcgui is not None):
            return
        from .duration_parser import get_cached_aspect

        addon_root = get_addon_path().rstrip("/\\")
        resolved_idle = (idle_bg or get_setting("Overlay_Idle_BG", "black") or "black").strip().lower()
        resolved_custom = (idle_bg_custom or get_setting("Overlay_Idle_BG_Custom", "") or "").strip()
        verify_enabled = get_setting_bool("Verify_Aspect_Ratio", True)
        meta_ar = _read_video_aspect()
        cached_ar = (
            get_cached_aspect(file_path, overlay_path=tex_path, meta_aspect=meta_ar)
            if (verify_enabled and file_path and content_aspect_override <= 0)
            else 0.0
        )
        aspect = content_aspect_override or cached_ar or meta_ar
        scr_ar = _read_screen_aspect()
        phys_box_ar = ((box[2] - box[0]) / max(0.05, box[3] - box[1])) * scr_ar
        zoom = compute_black_bar_view_zoom(meta_ar, aspect, target_box_ar=phys_box_ar)
        log(
            f"CRT fit: scr_ar={scr_ar:.3f} phys_box_ar={phys_box_ar:.3f} meta={meta_ar:.2f} aspect={aspect:.2f} zoom={zoom:.3f}",
            -1,
        )
        ov_diffuse = _overlay_brightness_diffuse(self._active_rules.get("overlay_brightness") if hasattr(self, "_active_rules") else None)
        idle_key = f"{resolved_idle}|{resolved_custom}|{aspect:.2f}|{zoom:.3f}|{scr_ar:.2f}|{ov_diffuse}"
        if (
            self._crt_win is not None
            and not (xbmc is not None and xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)"))
        ):
            try:
                rects = compute_bezel_scaled_rects(box, content_aspect=aspect, screen_aspect=scr_ar)
                bx0 = int(round(box[0] * 1920))
                by0 = int(round(box[1] * 1080))
                bw0 = max(160, int(round((box[2] - box[0]) * 1920)))
                bh0 = max(90, int(round((box[3] - box[1]) * 1080)))
                vx, vy, vw, vh = rects["video"]
                bx, by, bw, bh = rects["bug"]
                c300 = self._crt_win.getControl(300)
                if self._crt_tex_path != tex_path:
                    c300.setImage(tex_path)
                if hasattr(c300, "setColorDiffuse"):
                    c300.setColorDiffuse(ov_diffuse or "FFFFFFFF")
                if self._crt_box != box or getattr(self, "_crt_idle_bg", "") != idle_key:
                    c200 = self._crt_win.getControl(200)
                    c200.setPosition(vx, vy)
                    c200.setWidth(vw)
                    c200.setHeight(vh)
                    c101 = self._crt_win.getControl(101)
                    c101.setPosition(bx0, by0)
                    c101.setWidth(bw0)
                    c101.setHeight(bh0)
                    tex_val, diffuse_val = self._resolve_idle_bg_spec(resolved_idle, resolved_custom)
                    c101.setImage(tex_val)
                    if diffuse_val and hasattr(c101, "setColorDiffuse"):
                        c101.setColorDiffuse(diffuse_val)
                    try:
                        ox, oy, ow, oh = rects["osd"]
                        c500 = self._crt_win.getControl(500)
                        c500.setPosition(ox, oy)
                        c500.setWidth(ow)
                        c500.setHeight(oh)
                        c501 = self._crt_win.getControl(501)
                        c501.setPosition(ox + 16, oy + 10)
                        c501.setWidth(max(80, ow - 156))
                        c502 = self._crt_win.getControl(502)
                        c502.setPosition(ox + 16, oy + 46)
                        c502.setWidth(max(80, ow - 156))
                        c503 = self._crt_win.getControl(503)
                        c503.setPosition(ox + ow - 130, oy + 8)
                        c503.setWidth(114)
                        c503.setHeight(72)
                        c504 = self._crt_win.getControl(504)
                        c504.setPosition(ox + 16, oy + 66)
                        c504.setWidth(max(80, ow - 156))
                        for cid, bx_i, by_i, bw_i, bh_i in _compute_osd_button_rects(ox, oy, ow, oh):
                            btn = self._crt_win.getControl(cid)
                            btn.setPosition(bx_i, by_i)
                            btn.setWidth(bw_i)
                            btn.setHeight(bh_i)
                    except Exception:
                        pass
                c400 = self._crt_win.getControl(400)
                c400.setPosition(bx, by)
                c400.setWidth(bw)
                c400.setHeight(bh)
                c400.setImage(bug_img)
                c400.setVisible(bool(bug_img))
                self._crt_win._has_bug = bool(bug_img)
                self._crt_win.channel_name = channel_name
                self._crt_tex_path = tex_path
                self._crt_box = box
                self._crt_file_path = file_path
                self._crt_idle_bg = idle_key
                self._crt_bug_base_pos = (bx, by)
                self._crt_last_open_args = (tex_path, box, channel_name, bug_img, resolved_idle, resolved_custom, file_path)
                self._crt_bg_restore = None
                if verify_enabled and file_path and content_aspect_override <= 0 and cached_ar <= 0:
                    self._schedule_aspect_verify(
                        file_path, tex_path, box, channel_name, bug_img, resolved_idle, resolved_custom, aspect
                    )
                return
            except Exception:
                pass
        if zoom > 1.01 and IN_KODI:
            prev_zt = getattr(self, "_zoom_timer", None)
            if prev_zt is not None:
                try:
                    prev_zt.cancel()
                except Exception:
                    pass

            def _apply_zoom() -> None:
                if not get_property(PROP_ACTIVE_CHANNEL) or self._crt_win is None:
                    return
                try:
                    if self._saved_view_mode is None:
                        cur = KodiRPC.call("Player.GetViewMode") or {}
                        if isinstance(cur, dict) and cur:
                            self._saved_view_mode = {
                                k: cur[k]
                                for k in ("viewmode", "zoom", "verticalshift", "pixelratio", "nonlinearstretch")
                                if k in cur
                            }
                    if not get_property(PROP_ACTIVE_CHANNEL) or self._crt_win is None:
                        return
                    KodiRPC.call(
                        "Player.SetViewMode",
                        {
                            "viewmode": {
                                "zoom": float(zoom),
                                "verticalshift": 0.0,
                                "pixelratio": 1.0,
                                "nonlinearstretch": False,
                            }
                        },
                    )
                except Exception as exc:
                    log(f"Player.SetViewMode black-bar zoom failed: {exc}", 1)

            t_z = threading.Timer(0.25, _apply_zoom)
            t_z.daemon = True
            self._zoom_timer = t_z
            t_z.start()
        elif self._saved_view_mode is not None:
            self._restore_overlay_view_box()
        self._close_crt_window()
        try:
            self._write_crt_bezel_xml(
                addon_root,
                tex_path,
                box,
                bug_img,
                idle_bg=resolved_idle,
                idle_bg_custom=resolved_custom,
                content_aspect=aspect,
                screen_aspect=scr_ar,
            )
            win = CRTBezelWindow(
                "plugin.video.pseudotv.live.crtbezel.xml",
                addon_root,
                "default",
                "1080i",
                tex_path=tex_path,
                box=box,
                channel_name=channel_name,
                on_step=self._step_channel,
                on_close=self._on_crt_window_closed,
                on_background=self._on_crt_window_backgrounded,
                on_restart=self._restart_playback,
                get_upnext=self._fetch_upnext_label,
            )
            win._has_bug = bool(bug_img)
            win.show()
            if xbmc is not None and xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)"):
                xbmc.executebuiltin("Action(Fullscreen)")
            self._crt_win = win
            self._crt_tex_path = tex_path
            self._crt_box = box
            self._crt_file_path = file_path
            self._crt_idle_bg = idle_key
            self._crt_last_open_args = (tex_path, box, channel_name, bug_img, resolved_idle, resolved_custom, file_path)
            self._crt_bg_restore = None
            self._crt_bug_base_pos = compute_bezel_scaled_rects(box, content_aspect=aspect)["bug"][:2]
            if verify_enabled and file_path and content_aspect_override <= 0 and cached_ar <= 0:
                self._schedule_aspect_verify(
                    file_path, tex_path, box, channel_name, bug_img, resolved_idle, resolved_custom, aspect
                )
        except Exception as exc:
            log(f"CRTBezelWindow open failed: {exc}", 1)

    def _verify_aspect_and_refit(
        self,
        file_path: str,
        tex_path: str,
        box: tuple[float, float, float, float],
        channel_name: str,
        bug_img: str,
        idle_bg: str,
        idle_bg_custom: str,
        initial_aspect: float,
        gen: int,
        capture_fn: Callable[[float], float | None] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> float | None:
        from .duration_parser import enqueue_kodi_aspect_write, save_cached_aspect

        cap = capture_fn or _capture_frame_aspect_kodi
        detected: float | None = None
        for attempt in range(4):
            if gen != self._aspect_verify_gen or self._crt_file_path != file_path or (IN_KODI and not get_property(PROP_ACTIVE_CHANNEL)):
                return None
            sleep_fn(0.8 if attempt == 0 else random.uniform(1.2, 2.5))
            if gen != self._aspect_verify_gen or self._crt_file_path != file_path or (IN_KODI and not get_property(PROP_ACTIVE_CHANNEL)):
                return None
            detected = cap(initial_aspect or _read_video_aspect())
            if detected is not None:
                break
        if detected is None:
            return None
        log(f"Aspect verify: file={file_path} meta={initial_aspect} detected={detected}", -1)
        if get_setting_int("Store_Aspect_Mode", 0) in (0, 2):
            save_cached_aspect(file_path, detected, overlay_path=tex_path, meta_aspect=initial_aspect)
        enqueue_kodi_aspect_write(file_path, detected)
        if abs(detected - float(initial_aspect or 0.0)) > 0.04 and gen == self._aspect_verify_gen:
            self._open_crt_bezel_window(
                tex_path,
                box,
                channel_name,
                bug_img,
                idle_bg=idle_bg,
                idle_bg_custom=idle_bg_custom,
                file_path=file_path,
                content_aspect_override=detected,
            )
        return detected

    def _schedule_aspect_verify(
        self,
        file_path: str,
        tex_path: str,
        box: tuple[float, float, float, float],
        channel_name: str,
        bug_img: str,
        idle_bg: str,
        idle_bg_custom: str,
        initial_aspect: float,
    ) -> None:
        self._aspect_verify_gen += 1
        gen = self._aspect_verify_gen
        t = threading.Thread(
            target=self._verify_aspect_and_refit,
            args=(file_path, tex_path, box, channel_name, bug_img, idle_bg, idle_bg_custom, initial_aspect, gen),
            name="ptvl-aspect-verify",
            daemon=True,
        )
        t.start()

    def _on_crt_window_closed(self) -> None:
        self._crt_win = None
        self._crt_tex_path = ""
        self._crt_box = None
        self._crt_file_path = ""
        self._crt_idle_bg = ""
        self._crt_bug_base_pos = None
        self._aspect_verify_gen += 1
        self._restore_overlay_view_box()

    def _on_crt_window_backgrounded(self) -> None:
        restore = getattr(self, "_crt_last_open_args", None)
        self._on_crt_window_closed()
        self._crt_bg_restore = restore
        self._crt_bg_cooldown_until = time.monotonic() + 1.5

    def _fetch_upnext_label(self) -> str:
        chid = get_property(PROP_ACTIVE_CHANNEL)
        if not chid:
            return ""
        try:
            import json
            from urllib.request import urlopen

            with urlopen(f"{self._proxy_base()}/api/upnext?chid={quote(chid)}", timeout=1.5) as resp:
                nxt = (json.loads(resp.read().decode("utf-8")) or {}).get("next") or {}
            if nxt:
                ntitle, ep_tag, _sub = format_programme_display(nxt)
                if ntitle:
                    return f"Up Next: {ntitle} ({ep_tag})" if ep_tag else f"Up Next: {ntitle}"
        except Exception:
            pass
        return ""

    def _restart_playback(self) -> None:
        if not (IN_KODI and xbmc is not None):
            return
        try:
            player = xbmc.Player()
            if not player.isPlayingVideo():
                return
            cur_file = player.getPlayingFile() or self._crt_file_path
            chid = get_property(PROP_ACTIVE_CHANNEL)
            title = get_info_label("VideoPlayer.Title") or (self._crt_win.channel_name if self._crt_win else "")
            if chid and cur_file:
                vod_url = (
                    f"plugin://{ADDON_ID}/?mode=vod&chid={quote(chid)}"
                    f"&vid={quote(cur_file)}&title={quote(title)}"
                )
                player.play(vod_url)
            else:
                player.seekTime(0.0)
        except Exception:
            pass

    def _close_crt_window(self) -> None:
        zt = getattr(self, "_zoom_timer", None)
        if zt is not None:
            try:
                zt.cancel()
            except Exception:
                pass
            self._zoom_timer = None
        if self._crt_win is not None:
            try:
                self._crt_win.close()
            except Exception:
                pass
            self._on_crt_window_closed()
            if (
                IN_KODI
                and xbmc is not None
                and xbmc.Player().isPlayingVideo()
                and not xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)")
            ):
                xbmc.executebuiltin("ActivateWindow(12005)")

    def _step_channel(self, delta: int) -> None:
        """Tune next/prev channel from CRTBezelWindow: keep/resize if bezel, else close & play fullscreen."""
        import json
        from urllib.request import urlopen

        try:
            with urlopen(f"{self._proxy_base()}/api/channels", timeout=3.0) as resp:
                channels = [c for c in (json.loads(resp.read().decode("utf-8")).get("channels") or []) if c.get("enabled", True)]
        except Exception:
            return
        if not channels or xbmc is None or xbmcgui is None:
            return
        cur_chid = get_property(PROP_ACTIVE_CHANNEL)
        idx = next((i for i, c in enumerate(channels) if c.get("id") == cur_chid), 0)
        nxt = channels[(idx + delta) % len(channels)]
        rules = nxt.get("rules") or {}
        if rules.get("disable_overlay"):
            vig_raw = "off"
        else:
            vig_raw = str(rules.get("vignette", "") or "").strip()
            if not vig_raw and not rules.get("mst3k"):
                vig_raw = get_setting("Default_Overlay", "").strip()
                if vig_raw.lower() == "custom":
                    vig_raw = get_setting("Default_Overlay_Custom", "").strip()
        nxt_box = None
        if vig_raw and vig_raw.lower() not in ("off", "mst3k", "scanlines", "vignette", "crt"):
            nxt_tex = resolve_vignette_path(vig_raw)
            if nxt_tex:
                nxt_box = compute_overlay_transparent_box(nxt_tex)
        set_property(PROP_ACTIVE_CHANNEL, str(nxt.get("id") or ""))
        if nxt_box is None:
            self._close_crt_window()
        try:
            pvr_res = KodiRPC.call("PVR.GetChannels", {"channelgroupid": "alltv", "properties": ["channelnumber", "channel"]}) or {}
            pvr_chs = pvr_res.get("channels") or []
            nxt_num = int(float(nxt.get("number") or 0))
            nxt_name = str(nxt.get("name") or "").strip().lower()
            pvr_cid = None
            for pc in pvr_chs:
                if nxt_num and int(pc.get("channelnumber") or 0) == nxt_num:
                    pvr_cid = pc.get("channelid")
                    break
                if nxt_name and str(pc.get("channel") or pc.get("label") or "").strip().lower() == nxt_name:
                    pvr_cid = pc.get("channelid")
                    break
            if pvr_cid is not None:
                KodiRPC.call("Player.Open", {"item": {"channelid": int(pvr_cid)}})
                return
        except Exception:
            pass
        if nxt_box is None:
            xbmc.executebuiltin("Action(ChannelUp)" if delta > 0 else "Action(ChannelDown)")
            return
        url = f"plugin://{ADDON_ID}/?mode=live&chid={quote(str(nxt.get('id') or ''))}&name={quote(str(nxt.get('name') or ''))}"
        li = xbmcgui.ListItem(label=str(nxt.get("name") or ""))
        li.setProperty("pseudotv_active", "1")
        set_property("pseudotv_expected_paths", f'["{url}"]')
        xbmc.Player().play(url, li, windowed=True)

    def _remove_vignette(self, close_crt: bool = True) -> None:
        if close_crt:
            self._close_crt_window()
            self._restore_overlay_view_box()
        if IN_KODI and xbmcgui is not None:
            win = xbmcgui.Window(12005)
            for attr in ("_vignette_ctrl", "_mst3k_ctrl"):
                ctrl = getattr(self, attr, None)
                if ctrl is not None:
                    self._remove_ctrl(win, ctrl)
                    setattr(self, attr, None)
            self._purge_prop_cids(win, "overlay_vig_cids")
        self._mst3k_next_flip = 0.0
        self._shift_idx = 0
        self._shift_next = 0.0
        self._bug_base_pos: tuple[int, int] | None = None
        self._crt_bug_base_pos: tuple[int, int] | None = None

    def show_onnext(
        self,
        next_prog: dict[str, Any],
        channel_name: str = "",
        duration_sec: int | None = None,
        kicker: str | None = None,
    ) -> None:
        if not self.enabled or not next_prog:
            return
        if get_setting_int("OnNext_Mode", 1) == 0:
            return
        if IN_KODI and xbmc is not None and _is_kodi_osd_visible():
            return
        if duration_sec is None:
            duration_sec = min(10, max(5, get_setting_int("OSD_Timer", 8)))
        next_title, ep_tag, sub_line = format_programme_display(next_prog, channel_name)
        next_sub = str(next_prog.get("subtitle") or "").strip()
        meta = next_prog.get("meta") or {}
        if self._crt_win is not None:
            art = {**(meta.get("art") or {}), **(next_prog.get("art") or {})}
            thumb = (
                str(next_prog.get("icon") or "").strip()
                or get_unified_thumb({**meta, **next_prog, "art": art})
                or f"{self._proxy_base()}/logos/{quote(channel_name or next_title)}.png?v=2"
            )
            self._crt_win.show_scaled_onnext(kicker or "UP NEXT", next_title or channel_name, sub_line, thumb, float(duration_sec))
            return

        start_ts = int(next_prog.get("start") or 0)
        air_str = ""
        if start_ts > 0:
            try:
                air_str = time.strftime("%I:%M %p", time.localtime(start_ts)).lstrip("0")
            except Exception:
                air_str = ""
        kicker_base = (kicker or "COMING UP NEXT").strip()
        if kicker:
            kicker_txt = f"{kicker_base}  •  {channel_name}" if channel_name else kicker_base
            label_txt = f"Now on {channel_name}: {next_title}" if channel_name else f"Now: {next_title}"
        else:
            kicker_txt = f"{kicker_base}  •  {air_str}" if air_str else kicker_base
            if channel_name and not air_str:
                kicker_txt = f"{kicker_base}  •  {channel_name}"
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
                bug_w = max(64, int(round(136 * sx)))
                bug_h = max(45, int(round(96 * sy)))
                margin_x = max(16, int(round(64 * sx)))
                margin_y = max(16, int(round(54 * sy)))
                raw_bx, raw_by = _parse_xy(
                    get_setting("Channel_Bug_Position_XY", ""),
                    (max(0, win_w - bug_w - margin_x), max(0, win_h - bug_h - margin_y)),
                )
                bug_x, bug_y = _scale_pos(raw_bx, raw_by, bug_w, bug_h, win_w, win_h)
                gap_to_bug = max(16, int(round(28 * sx)))
                bug_vert_overlap = (bug_y < ny + thumb_h) and ((bug_y + bug_h) > ny)
                max_right = (bug_x - gap_to_bug) if (bug_vert_overlap and bug_x > (text_x + 160)) else (win_w - pad_r)
                text_w = max(160, max_right - text_x)
                if bug_vert_overlap and bug_x <= (text_x + 160) and (bug_x + bug_w) > nx and self._bug_ctrl is not None:
                    try:
                        self._bug_ctrl.setVisible(False)
                    except Exception:
                        pass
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
                    _attach_animated_ctrl(win, ctrl, cond, anims)
                    self._record_cid("overlay_next_cids", ctrl)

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
            if IN_KODI and xbmc is not None and xbmc.getCondVisibility("System.ScreenSaverActive | System.DPMSActive"):
                if self._crt_win is not None or self._transition_win is not None:
                    self.hide()
                return
            now_m = time.monotonic()
            if (
                self._crt_win is not None
                and IN_KODI
                and xbmc is not None
                and xbmc.Player().isPlayingVideo()
                and xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)")
            ):
                # Kodi deactivated CRTBezelWindow externally (e.g. mouse click / VideoOSD).
                self._crt_win = None
                if getattr(self, "_crt_bg_restore", None) is None:
                    last_args = getattr(self, "_crt_last_open_args", None)
                    if last_args is not None:
                        self._crt_bg_restore = last_args
            bg_spec = getattr(self, "_crt_bg_restore", None)
            if (
                bg_spec is not None
                and self._crt_win is None
                and now_m >= getattr(self, "_crt_bg_cooldown_until", 0.0)
                and IN_KODI
                and xbmc is not None
            ):
                try:
                    if not xbmc.Player().isPlayingVideo():
                        self._crt_bg_restore = None
                    elif (
                        xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)")
                        and not xbmc.getCondVisibility("Window.IsVisible(videoosd)")
                        and not xbmc.getCondVisibility("Window.IsVisible(fullscreeninfo)")
                        and not xbmc.getCondVisibility("Window.IsVisible(seekbar)")
                        and not xbmc.getCondVisibility("Window.IsVisible(pvrosdchannels)")
                        and not xbmc.getCondVisibility("Window.IsVisible(pvrosdguide)")
                    ):
                        self._crt_bg_restore = None
                        self._open_crt_bezel_window(
                            bg_spec[0],
                            bg_spec[1],
                            bg_spec[2],
                            bg_spec[3],
                            idle_bg=bg_spec[4],
                            idle_bg_custom=bg_spec[5],
                            file_path=bg_spec[6],
                        )
                        if self._shift_next <= 0:
                            self._shift_next = now_m + _BURN_IN_SHIFT_SEC
                except Exception:
                    pass
            if self._crt_win is not None:
                self._crt_win.tick_timers(now_m)
            if self._onnext_until > 0 and now_m >= self._onnext_until:
                self._hide_onnext_controls()
                self._onnext_until = 0.0
            if self._shift_next > 0 and now_m >= self._shift_next and IN_KODI:
                self._shift_idx = (self._shift_idx + 1) % len(_BURN_IN_OFFSETS)
                dx, dy = _BURN_IN_OFFSETS[self._shift_idx]
                self._shift_next = now_m + _BURN_IN_SHIFT_SEC
                try:
                    if self._bug_ctrl is not None and self._bug_base_pos is not None:
                        self._bug_ctrl.setPosition(self._bug_base_pos[0] + dx, self._bug_base_pos[1] + dy)
                    for ctrl in (self._vignette_ctrl, self._mst3k_ctrl):
                        if ctrl is not None:
                            ctrl.setPosition(-16 + dx, -16 + dy)
                    if self._crt_win is not None and getattr(self._crt_win, "_closing", False) is not True:
                        try:
                            self._crt_win.getControl(300).setPosition(-16 + dx, -16 + dy)
                        except Exception:
                            pass
                        if self._crt_bug_base_pos is not None:
                            try:
                                self._crt_win.getControl(400).setPosition(
                                    self._crt_bug_base_pos[0] + dx, self._crt_bug_base_pos[1] + dy
                                )
                            except Exception:
                                pass
                except Exception:
                    pass
            if (
                self._radio_art_ctrl is not None
                and len(self._radio_art_list) > 1
                and self._radio_art_next > 0
                and now_m >= self._radio_art_next
                and IN_KODI
            ):
                self._radio_art_idx = (self._radio_art_idx + 1) % len(self._radio_art_list)
                try:
                    self._radio_art_ctrl.setImage(self._radio_art_list[self._radio_art_idx], False)
                except Exception:
                    pass
                self._radio_art_next = now_m + 12.0
            if (
                self._mst3k_ctrl is not None
                and self._mst3k_next_flip > 0
                and now_m >= self._mst3k_next_flip
                and IN_KODI
                and xbmcgui is not None
            ):
                self._mst3k_idx = 1
                try:
                    mst2_path = f"{get_addon_path()}/resources/skins/default/media/overlays/MST3K_2.gif"
                    self._mst3k_ctrl.setImage(mst2_path, False)
                    log("MST3K switched to MST3K_2.gif (in-place setImage)", -1)
                except Exception as exc:
                    log(f"MST3K switch failed: {exc}", 1)
                self._mst3k_next_flip = 0.0

    def _hide_onnext_controls(self) -> None:
        if IN_KODI and xbmcgui is not None:
            win = xbmcgui.Window(12005)
            for attr in ("_next_thumb_ctrl", "_next_label_ctrl", "_next_bg_ctrl", "_next_accent_ctrl", "_next_kicker_ctrl", "_next_sub_ctrl"):
                c = getattr(self, attr, None)
                if c is not None:
                    self._remove_ctrl(win, c)
                    setattr(self, attr, None)
            self._purge_prop_cids(win, "overlay_next_cids")
        if self._bug_ctrl is not None:
            try:
                self._bug_ctrl.setVisible(True)
            except Exception:
                pass
        clear_property("onnext.title")

    def _show_transition_backdrop(
        self,
        idle_bg: str = "",
        idle_bg_custom: str = "",
        next_info: dict[str, Any] | None = None,
    ) -> None:
        """Keep a fullscreen backdrop up between auto-next items so Kodi UI doesn't flash."""
        if not (IN_KODI and xbmcgui is not None):
            return
        if self._transition_timer is not None:
            try:
                self._transition_timer.cancel()
            except Exception:
                pass
            self._transition_timer = None
        if self._crt_win is None and self._transition_win is None:
            try:
                mode = (idle_bg or get_setting("Overlay_Idle_BG", "black") or "black").strip().lower()
                tex_val, diffuse_val = self._resolve_idle_bg_spec(idle_bg, idle_bg_custom)
                if not (tex_val.startswith("/") or "://" in tex_val or (len(tex_val) > 1 and tex_val[1] == ":")):
                    tex_val = os.path.join(
                        get_addon_path().rstrip("/\\"),
                        "resources",
                        "skins",
                        "default",
                        "media",
                        tex_val.replace("/", os.sep),
                    )
                info = next_info or {}
                nxt_title = str(info.get("title") or "").strip()
                nxt_sub = str(info.get("subtitle") or "").strip()
                if nxt_title and nxt_sub:
                    nxt_label = f"[B]Up Next:[/B] {nxt_title} — {nxt_sub}"
                elif nxt_title:
                    nxt_label = f"[B]Up Next:[/B] {nxt_title}"
                else:
                    nxt_label = ""
                ch_label = str(info.get("channel_name") or "").strip()
                status_txt = f"{ch_label}  •  Loading next program..." if ch_label else ""
                cached_dlg = getattr(self, "_cached_transition_win", None)
                if cached_dlg is not None and hasattr(cached_dlg, "update_content"):
                    cached_dlg.update_content(
                        tex_path=tex_val,
                        diffuse=diffuse_val,
                        show_gif=(mode == "black"),
                        onnext_title=nxt_label,
                        onnext_icon=str(info.get("icon") or ""),
                        status_text=status_txt,
                    )
                    dlg = cached_dlg
                else:
                    dlg = TransitionBackgroundDialog(
                        "plugin.video.pseudotv.live.background.xml",
                        get_addon_path(),
                        "default",
                        "1080i",
                        tex_path=tex_val,
                        diffuse=diffuse_val,
                        show_gif=(mode == "black"),
                        onnext_title=nxt_label,
                        onnext_icon=str(info.get("icon") or ""),
                        status_text=status_txt,
                    )
                    self._cached_transition_win = dlg
                dlg.show()
                self._transition_win = dlg
            except Exception as exc:
                log(f"Transition backdrop open failed: {exc}", 1)
                return
        t = threading.Timer(12.0, self._transition_timeout_cleanup)
        t.daemon = True
        t.start()
        self._transition_timer = t

    def _transition_timeout_cleanup(self) -> None:
        with self._lock:
            self._close_transition_backdrop()
            if self._crt_win is not None and not self.active:
                self._close_crt_window()
                self._restore_overlay_view_box()

    def _close_transition_backdrop(self) -> None:
        if self._transition_timer is not None:
            try:
                self._transition_timer.cancel()
            except Exception:
                pass
            self._transition_timer = None
        if self._transition_win is not None:
            try:
                self._transition_win.close()
            except Exception:
                pass
            self._transition_win = None

    def start_radio_slideshow(self, artist_name: str = "", interval_sec: float = 12.0) -> None:
        """Attach a fullscreen fanart slideshow on Window(12006) when script.artistslideshow isn't active."""
        with self._lock:
            self.stop_radio_slideshow()
            if not (IN_KODI and xbmcgui is not None):
                return
            if get_info_bool("System.HasAddon(script.artistslideshow)") and get_info_bool(
                "System.AddonIsEnabled(script.artistslideshow)"
            ):
                return
            imgs = _collect_radio_slideshow_images(artist_name)
            if not imgs:
                return
            try:
                win = xbmcgui.Window(12006)
                win_w = win.getWidth() or 1920
                win_h = win.getHeight() or 1080
                ctrl = xbmcgui.ControlImage(0, 0, win_w, win_h, imgs[0], aspectRatio=0)
                _attach_animated_ctrl(win, ctrl, "[Player.HasAudio + Window.IsVisible(visualisation) + !Window.IsVisible(musicosd)]", _OVERLAY_FADE_ANIMS)
                self._record_cid("overlay_radio_cids", ctrl)
                self._radio_art_ctrl = ctrl
                self._radio_art_list = imgs
                self._radio_art_idx = 0
                self._radio_art_next = (time.monotonic() + interval_sec) if len(imgs) > 1 else 0.0
            except Exception as exc:
                log(f"Radio slideshow attach failed: {exc}", 1)
                self._radio_art_ctrl = None

    def stop_radio_slideshow(self) -> None:
        with self._lock:
            if IN_KODI and xbmcgui is not None:
                win = xbmcgui.Window(12006)
                removed_cid = ""
                if self._radio_art_ctrl is not None:
                    try:
                        removed_cid = str(self._radio_art_ctrl.getId())
                    except Exception:
                        removed_cid = ""
                    self._remove_ctrl(win, self._radio_art_ctrl)
                if removed_cid:
                    remaining = [
                        x
                        for x in (get_property("overlay_radio_cids") or "").split(",")
                        if x and x != removed_cid
                    ]
                    set_property("overlay_radio_cids", ",".join(remaining))
                self._purge_prop_cids(win, "overlay_radio_cids")
            self._radio_art_ctrl = None
            self._radio_art_list = []
            self._radio_art_idx = 0
            self._radio_art_next = 0.0

    def hide(
        self,
        keep_crt: bool = False,
        idle_bg: str = "",
        idle_bg_custom: str = "",
        next_info: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self.stop_radio_slideshow()
            self._crt_bg_restore = None
            self._hide_onnext_controls()
            self._remove_vignette(close_crt=not keep_crt)
            self._remove_bug_ctrl()
            if keep_crt:
                self._show_transition_backdrop(
                    idle_bg=idle_bg,
                    idle_bg_custom=idle_bg_custom,
                    next_info=next_info,
                )
            else:
                self._crt_bg_restore = None
                self._close_transition_backdrop()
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
        on_dead_paths: Callable[[list[str]], Any] | None = None,
        on_alive_path: Callable[[str], Any] | None = None,
    ) -> None:
        if IN_KODI and xbmc is not None:
            super().__init__()
        self.overlay = overlay or OverlayController()
        self.on_bookmark = on_bookmark
        self.resolve_channel = resolve_channel
        self.on_playback_ended = on_playback_ended
        self.on_dead_paths = on_dead_paths
        self.on_alive_path = on_alive_path
        self._pruner_lock = threading.Lock()
        self._pruner_stop = threading.Event()
        self._pruner_thread: threading.Thread | None = None
        self._verified_audio_paths: set[str] = set()
        self._last_file: str = ""
        self._last_pos: int = 0
        self._active_rules: dict[str, Any] = {}
        self._orig_playcount: tuple[str, int, int] | None = None
        self._onnext_shown_file: str = ""
        self._intro_skipped_file: str = ""
        self._replay_prompted_file: str = ""
        self._pre_transition_file: str = ""
        self._pre_transition_timer: threading.Timer | None = None
        self.play_gen: int = 0
        self._ctx: dict[str, Any] = {}
        self._ctx_started_at: float = 0.0

    def _snapshot_watched_state(self, file_path: str) -> None:
        self._orig_playcount = None
        if not file_path or not IN_KODI:
            return
        rb = self._active_rules.get("rollback_watched")
        if not (bool(rb) if rb is not None else get_setting_bool("Rollback_Watched", False)):
            return
        fname = os.path.basename(file_path.replace("\\", "/")) or file_path[-40:]
        for media_type, method, list_key, id_key in (
            ("movie", "VideoLibrary.GetMovies", "movies", "movieid"),
            ("episode", "VideoLibrary.GetEpisodes", "episodes", "episodeid"),
        ):
            res = KodiRPC.call(
                method,
                {
                    "filter": {"field": "filename", "operator": "is", "value": fname},
                    "properties": ["file", "playcount", "resume"],
                    "limits": {"start": 0, "end": 10},
                },
            )
            for item in res.get(list_key, []):
                if item.get("file") == file_path:
                    raw_res = item.get("resume") or {}
                    orig_res = {
                        "position": float(raw_res.get("position") or 0),
                        "total": float(raw_res.get("total") or 0),
                    }
                    self._orig_playcount = (media_type, int(item[id_key]), int(item.get("playcount", 0)), orig_res)
                    return

    def _restore_watched_state(self) -> None:
        if not self._orig_playcount or not IN_KODI:
            return
        mtype, dbid, pcount, orig_res = self._orig_playcount
        self._orig_playcount = None
        method = "VideoLibrary.SetMovieDetails" if mtype == "movie" else "VideoLibrary.SetEpisodeDetails"
        id_key = "movieid" if mtype == "movie" else "episodeid"
        KodiRPC.call(method, {id_key: dbid, "playcount": pcount, "resume": orig_res})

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

    def _cancel_pre_transition(self) -> None:
        t = getattr(self, "_pre_transition_timer", None)
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass
            self._pre_transition_timer = None

    def stop_radio_pruner(self) -> None:
        """Signal and briefly join any running radio look-ahead pruner thread."""
        with self._pruner_lock:
            self._pruner_stop.set()
            t = self._pruner_thread
            self._pruner_thread = None
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.0)

    def _start_radio_queue_pruner(self, chid: str, current_file: str = "") -> None:
        """Start a gentle, abort-aware background sweep over upcoming radio queue items."""
        if not (IN_KODI and xbmc is not None and xbmcvfs is not None and chid):
            return
        with self._pruner_lock:
            self._pruner_stop.set()
            stop_ev = threading.Event()
            self._pruner_stop = stop_ev
            t = threading.Thread(
                target=self._prune_radio_queue,
                args=(chid, current_file, stop_ev),
                name="ptvl-radio-pruner",
                daemon=True,
            )
            self._pruner_thread = t
            t.start()

    def _prune_radio_queue(self, chid: str, current_file: str, stop_ev: threading.Event) -> None:
        """Check up to 40 upcoming radio tracks and prune missing ones on confirmed-alive hosts."""
        if not (IN_KODI and xbmc is not None and xbmcvfs is not None):
            return
        from .playback import is_probeable_media_path, media_path_host_key

        try:
            pos_res = KodiRPC.call("Player.GetProperties", {"playerid": 0, "properties": ["position"]}) or {}
            pos = int(pos_res.get("position", 0))
            if pos < 0:
                pos = 0
            items_res = KodiRPC.call("Playlist.GetItems", {"playlistid": 0, "properties": ["file"]}) or {}
            raw_items = items_res.get("items") or []
        except Exception:
            return
        if not raw_items or stop_ev.is_set():
            return

        candidates = [
            str(it.get("file") or "")
            for it in raw_items[pos + 1 :]
            if it and it.get("file")
        ]
        confirmed_hosts: set[str] = set()
        if current_file and is_probeable_media_path(current_file):
            confirmed_hosts.add(media_path_host_key(current_file))

        consec_fail = 0
        dead_batch: list[str] = []
        checked = 0
        pl = xbmc.PlayList(xbmc.PLAYLIST_MUSIC)

        for path in candidates:
            if checked >= 40 or stop_ev.is_set():
                break
            try:
                if not self.isPlayingAudio() or get_property(PROP_ACTIVE_CHANNEL) != chid:
                    break
            except Exception:
                break
            if not is_probeable_media_path(path) or path in self._verified_audio_paths:
                continue
            delay = 0.12 if checked < 6 else 0.25
            if stop_ev.wait(delay):
                break
            try:
                exists = bool(xbmcvfs.exists(path))
            except Exception:
                continue
            checked += 1
            hkey = media_path_host_key(path)
            if exists:
                consec_fail = 0
                confirmed_hosts.add(hkey)
                if len(self._verified_audio_paths) >= 1000:
                    self._verified_audio_paths.clear()
                self._verified_audio_paths.add(path)
            else:
                consec_fail += 1
                if consec_fail >= 5 and hkey not in confirmed_hosts:
                    break
                if hkey in confirmed_hosts:
                    try:
                        cur_now = self.getPlayingFile()
                    except Exception:
                        cur_now = ""
                    if cur_now != path:
                        try:
                            pl.remove(path)
                        except Exception:
                            pass
                        dead_batch.append(path)
                        if len(dead_batch) >= 5 and self.on_dead_paths:
                            try:
                                self.on_dead_paths(dead_batch)
                            except Exception:
                                pass
                            dead_batch = []

        if dead_batch and self.on_dead_paths:
            try:
                self.on_dead_paths(dead_batch)
            except Exception:
                pass

    def onAVStarted(self) -> None:
        self._cancel_pre_transition()
        self.overlay._close_transition_backdrop()
        self.play_gen += 1
        self._ctx = {}
        self._ctx_started_at = time.monotonic()
        if IN_KODI:
            try:
                is_audio_only = bool(self.isPlayingAudio() and not self.isPlayingVideo())
            except Exception:
                is_audio_only = False
            if is_audio_only:
                if get_property("radio_activate_vis") == "1":
                    clear_property("radio_activate_vis")
                    self.overlay._close_crt_window()
                    if not get_info_bool("Window.IsVisible(visualisation)"):
                        execute_builtin("ActivateWindow(visualisation)")
                chid_audio = get_property(PROP_ACTIVE_CHANNEL)
                if chid_audio:
                    try:
                        cur_audio = self.getPlayingFile()
                    except Exception:
                        cur_audio = ""
                    if cur_audio and self.on_alive_path:
                        try:
                            self.on_alive_path(cur_audio)
                        except Exception:
                            pass
                    self._start_radio_queue_pruner(chid_audio, current_file=cur_audio)

                    def _start_radio_art() -> None:
                        time.sleep(0.35)
                        artist_name = get_info_label("MusicPlayer.Artist") or get_info_label("MusicPlayer.AlbumArtist")
                        self.overlay.start_radio_slideshow(artist_name=artist_name)

                    threading.Thread(target=_start_radio_art, daemon=True).start()
                else:
                    self._cleanup()
                return
        chid = get_property(PROP_ACTIVE_CHANNEL)
        pvr_ch_name = get_info_label("VideoPlayer.ChannelName")
        if not chid and not pvr_ch_name:
            self._cleanup()
            return

        if IN_KODI and not pvr_ch_name:
            try:
                cur_file = str(self.getPlayingFile() or "").strip()
            except Exception:
                cur_file = ""
            is_ptvl_url = cur_file.startswith(("pvr://", f"plugin://{ADDON_ID}"))
            is_ptvl_li = (
                get_info_label("ListItem.Property(pseudotv_active)") == "1"
                or get_info_label("VideoPlayer.Property(pseudotv_active)") == "1"
            )
            raw_exp = get_property("pseudotv_expected_paths")
            exp_paths: set[str] = set()
            if raw_exp:
                try:
                    import json as _json
                    exp_paths = {str(x).strip() for x in _json.loads(raw_exp) if str(x or "").strip()}
                except Exception:
                    exp_paths = set()
            if exp_paths and cur_file and not is_ptvl_url and not is_ptvl_li and cur_file not in exp_paths:
                self._cleanup()
                return

        live_mode = get_property(PROP_LIVE_MODE)
        raw_prog_start = get_property(PROP_LIVE_PROG_START)
        direct_chain = get_property(PROP_LIVE_DIRECT_CHAIN) == "1"

        ch_name = pvr_ch_name or chid
        logo_url = ""
        rules: dict[str, Any] = {}
        if self.resolve_channel and not (live_mode == "dvr" and not chid):
            resolved_id, resolved_name, resolved_logo, rules = self.resolve_channel(pvr_ch_name or chid)
            if pvr_ch_name and not resolved_id:
                self._cleanup()
                return
            if resolved_id:
                chid = resolved_id
                set_property(PROP_ACTIVE_CHANNEL, chid)
            if resolved_name:
                ch_name = resolved_name
            logo_url = resolved_logo

        if not chid:
            self._cleanup()
            return

        self._active_rules = rules
        raw_rule_pct = rules.get("restart_percentage")
        if raw_rule_pct is not None and str(raw_rule_pct).strip() != "":
            restart_pct = int(raw_rule_pct)
        else:
            restart_pct = int(get_setting_int("Replay_Percentage", 0))
        restart_pct = max(0, min(99, restart_pct))
        set_property("restart_percentage", str(restart_pct))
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
        self._replay_prompted_file = ""
        self._pre_transition_file = ""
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
            self._maybe_prompt_replay(ch_name, target_sec, restart_pct, live_mode)
        self.overlay.show(channel_name=ch_name, logo_url=logo_url, rules=rules, file_path=self._last_file)
        show_info = rules.get("info_on_change")
        if show_info is None:
            show_info = get_setting_bool("Enable_OnInfo", False)
        if show_info and IN_KODI:
            now_title = get_info_label("VideoPlayer.TVShowTitle") or get_info_label("VideoPlayer.Title") or ch_name
            now_sub = get_info_label("VideoPlayer.Title") if get_info_label("VideoPlayer.TVShowTitle") else ""
            now_season = get_info_label("VideoPlayer.Season")
            now_ep = get_info_label("VideoPlayer.Episode")
            now_year = get_info_label("VideoPlayer.Year")
            now_thumb = (
                get_info_label("VideoPlayer.Art(landscape)")
                or get_info_label("VideoPlayer.Art(thumb)")
                or get_info_label("VideoPlayer.Cover")
                or logo_url
            )
            cur_f = self._last_file
            info_dur = max(3, get_setting_int("OSD_Timer", 5))

            def _show_now() -> None:
                if not self._wait_for_osd_clear(cur_f):
                    return
                prog_payload: dict[str, Any] = {
                    "title": now_title,
                    "subtitle": now_sub,
                    "season": now_season if str(now_season).isdigit() else None,
                    "episode": now_ep if str(now_ep).isdigit() else None,
                    "year": now_year if str(now_year).isdigit() else None,
                    "icon": now_thumb,
                }
                if chid and not (prog_payload["season"] and prog_payload["episode"]) and not prog_payload["year"]:
                    try:
                        import json
                        from urllib.request import urlopen

                        with urlopen(f"{self.overlay._proxy_base()}/api/upnext?chid={quote(chid)}", timeout=2.0) as resp:
                            cur_epg = (json.loads(resp.read().decode("utf-8")) or {}).get("current") or {}
                        if cur_epg:
                            prog_payload = {**cur_epg, "icon": cur_epg.get("icon") or now_thumb}
                    except Exception:
                        pass
                self.overlay.show_onnext(
                    prog_payload,
                    channel_name=ch_name,
                    duration_sec=info_dur,
                    kicker="WATCHING NOW",
                )

            threading.Thread(target=_show_now, daemon=True).start()
        self._snapshot_watched_state(self._last_file)

    def _wait_for_osd_clear(self, cur_file: str, initial_delay: float = 1.5, max_wait: float = 12.0) -> bool:
        """Wait until Kodi's tune-in OSD/seekbar/info banner hides, or abort if playback changed."""
        if initial_delay > 0:
            time.sleep(initial_delay)
        if xbmc is not None:
            deadline = time.monotonic() + max_wait
            while time.monotonic() < deadline:
                if not (self.isPlayingVideo() and self.getPlayingFile() == cur_file):
                    return False
                if not _is_kodi_osd_visible():
                    return True
                time.sleep(0.5)
            return False
        return bool(self.isPlayingVideo() and self.getPlayingFile() == cur_file)

    def _maybe_prompt_replay(self, ch_name: str, target_sec: float, restart_pct: int, live_mode: str) -> None:
        """Offer to restart from 0:00 as VOD if live tune-in is past Replay_Percentage."""
        if not IN_KODI or xbmcgui is None or live_mode != "live" or restart_pct <= 0 or target_sec <= 0:
            return
        cur_file = self._last_file
        if not cur_file or self._replay_prompted_file == cur_file:
            return
        try:
            total = float(self.getTotalTime())
        except Exception:
            total = 0.0
        if total <= 60.0:
            return
        pct = (target_sec / total) * 100.0
        if pct < restart_pct:
            return
        self._replay_prompted_file = cur_file
        title = get_info_label("VideoPlayer.Title") or ch_name
        chid = str((self._ctx or {}).get("chid") or get_property(PROP_ACTIVE_CHANNEL) or "")

        def _ask() -> None:
            try:
                if not self._wait_for_osd_clear(cur_file):
                    return
                bezel_box = self.overlay._crt_box
                if bezel_box is not None:
                    if self.overlay._crt_win is None:
                        return
                elif xbmc is not None and not xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)"):
                    return
                timeout_sec = max(15, min(30, get_setting_int("OSD_Timer", 15)))
                restarted = _show_replay_overlay(title, int(pct), timeout_sec, bezel_box=bezel_box, cur_file=cur_file)
                if restarted and self.isPlayingVideo() and self.getPlayingFile() == cur_file:
                    if xbmc is not None and chid:
                        vod_url = (
                            f"plugin://{ADDON_ID}/?mode=vod&chid={quote(chid)}"
                            f"&vid={quote(cur_file)}&title={quote(title)}&replay=1"
                        )
                        xbmc.Player().play(vod_url)
                    else:
                        self.seekTime(0.0)
            except Exception:
                pass

        threading.Thread(target=_ask, daemon=True).start()

    def check_progress(self, get_upnext_fn: Callable[[str], tuple[Any, list[dict[str, Any]]]]) -> None:
        """Called every ~2s from MemService loop to trigger OnNext near programme end."""
        self.overlay.tick()
        if not IN_KODI:
            return
        if self._ctx and not self._ctx.get("pvr_seen") and (time.monotonic() - self._ctx_started_at) <= 8.0:
            self._refresh_pvr_kind()
        chid = get_property(PROP_ACTIVE_CHANNEL)
        if not chid or (not self._ctx and not self._last_file):
            return
        try:
            if not self.isPlayingVideo():
                return
            total = float(self.getTotalTime())
            pos = float(self.getTime())
        except Exception:
            return

        if pos > 0:
            self._last_pos = int(pos)
        rem = total - pos
        if (
            total > 5
            and 0 < rem <= 3.5
            and self._last_file
            and self._pre_transition_file != self._last_file
            and self.overlay._crt_win is None
            and is_autonext_eligible(self._ctx)
            and self.on_playback_ended
            and get_setting_bool("Enable_Auto_Next", True)
        ):
            self._pre_transition_file = self._last_file
            gen = self.play_gen
            ch_name = str(self._ctx.get("ch_name") or "")
            rules = dict(self._active_rules)
            next_info: dict[str, Any] = {"channel_name": ch_name} if ch_name else {}
            try:
                try:
                    _c, up_pre = get_upnext_fn(chid, max_next=1)
                except TypeError:
                    _c, up_pre = get_upnext_fn(chid)
                if up_pre:
                    nxt = up_pre[0]
                    next_info.update(
                        {
                            "title": str(nxt.get("title") or ""),
                            "subtitle": str(nxt.get("subtitle") or ""),
                            "icon": str(nxt.get("icon") or ""),
                        }
                    )
            except Exception:
                pass

            def _open_pre() -> None:
                if self.play_gen != gen:
                    return
                self.overlay._show_transition_backdrop(
                    idle_bg=str(rules.get("overlay_idle_bg", "") or ""),
                    idle_bg_custom=str(rules.get("overlay_idle_bg_custom", "") or ""),
                    next_info=next_info,
                )

            delay = max(0.0, rem - 1.2)
            self._cancel_pre_transition()
            if delay <= 0.15:
                _open_pre()
            else:
                t = threading.Timer(delay, _open_pre)
                t.daemon = True
                self._pre_transition_timer = t
                t.start()

        if total <= 60:
            return
        live_mode = str((getattr(self, "_ctx", None) or {}).get("live_mode") or "")
        allow_timeline_shift = live_mode in ("vod", "dvr", "playlist") or bool(self._active_rules.get("media_vod"))
        if (
            allow_timeline_shift
            and self._last_file
            and self._intro_skipped_file != self._last_file
            and (bool(self._active_rules.get("skip_intro")) if self._active_rules.get("skip_intro") is not None else get_setting_bool("Enable_Skip_Intro", False))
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
        if pos > 0:
            self._last_pos = int(pos)
        rem = total - pos
        if 12 <= rem <= 45 and self._onnext_shown_file != self._last_file:
            if IN_KODI and xbmc is not None and _is_kodi_osd_visible():
                return
            self._onnext_shown_file = self._last_file
            if self._active_rules.get("show_onnext") is False:
                return
            try:
                _curr, upnext = get_upnext_fn(chid, max_next=8)
            except TypeError:
                _curr, upnext = get_upnext_fn(chid)
            if upnext:
                next_prog = next(
                    (u for u in upnext if not (int(u.get("flags") or 0) & FLAG_FILLER)),
                    upnext[0],
                )
                ch_name = get_info_label("VideoPlayer.ChannelName") or chid
                self.overlay.show_onnext(next_prog, channel_name=ch_name)

    def onPlayBackPaused(self) -> None:
        self._record_bookmark()

    def onPlayBackError(self) -> None:
        self._cancel_pre_transition()
        ev = getattr(self, "_pruner_stop", None)
        if ev is not None:
            ev.set()
        self.play_gen += 1
        self._ctx = {}
        self._cleanup()

    def onPlayBackStopped(self) -> None:
        self._cancel_pre_transition()
        ev = getattr(self, "_pruner_stop", None)
        if ev is not None:
            try:
                if not (IN_KODI and self.isPlayingAudio()):
                    ev.set()
            except Exception:
                ev.set()
        self.play_gen += 1
        self._ctx = {}
        self._record_bookmark(allow_query=False)
        self._cleanup()

    def onPlayBackEnded(self) -> None:
        self._cancel_pre_transition()
        ev = getattr(self, "_pruner_stop", None)
        if ev is not None:
            try:
                if not (IN_KODI and self.isPlayingAudio()):
                    ev.set()
            except Exception:
                ev.set()
        ctx = dict(self._ctx)
        self._ctx = {}
        eligible = is_autonext_eligible(ctx)
        keep_transition = bool(
            eligible and self.on_playback_ended and get_setting_bool("Enable_Auto_Next", True)
        )
        next_info: dict[str, Any] | None = None
        if keep_transition and self.overlay._crt_win is None:
            chid = str(ctx.get("chid") or "")
            ch_name = str(ctx.get("ch_name") or "")
            next_info = {"channel_name": ch_label} if (ch_label := ch_name) else {}
            if chid:
                try:
                    from .playback import fetch_upnext_from_proxy

                    _curr, up = fetch_upnext_from_proxy(chid, max_next=1)
                    if up:
                        nxt = up[0]
                        next_info.update(
                            {
                                "title": str(nxt.get("title") or ""),
                                "subtitle": str(nxt.get("subtitle") or ""),
                                "icon": str(nxt.get("icon") or ""),
                            }
                        )
                except Exception:
                    pass
        self._cleanup(keep_crt=keep_transition, transition_info=next_info)
        if keep_transition and self.on_playback_ended:
            self.on_playback_ended(ctx)

    def _record_bookmark(self, allow_query: bool = True) -> None:
        chid = get_property("active_channel")
        if not chid or not self.on_bookmark:
            return
        if allow_query and IN_KODI and self.isPlaying():
            try:
                self._last_pos = int(self.getTime())
            except Exception:
                pass
        if self._last_file and self._last_pos > 0:
            self.on_bookmark(chid, self._last_file, self._last_pos)

    def _cleanup(
        self,
        keep_crt: bool = False,
        transition_info: dict[str, Any] | None = None,
    ) -> None:
        self._restore_watched_state()
        self._last_file = ""
        rules = dict(self._active_rules)
        self._active_rules = {}
        self.overlay.hide(
            keep_crt=keep_crt,
            idle_bg=str(rules.get("overlay_idle_bg", "") or ""),
            idle_bg_custom=str(rules.get("overlay_idle_bg_custom", "") or ""),
            next_info=transition_info,
        )
        clear_property(PROP_ACTIVE_CHANNEL)
        clear_property(PROP_LIVE_MODE)
        clear_property(PROP_LIVE_PROG_START)
        clear_property(PROP_LIVE_DIRECT_CHAIN)
        clear_property("pseudotv_expected_paths")
        clear_property("radio_activate_vis")
        if IN_KODI and xbmcgui is not None:
            xbmcgui.Window(10000).clearProperty("script.trakt.exclude")


def _show_replay_overlay(
    title: str,
    pct: int,
    timeout_sec: int = 8,
    bezel_box: tuple[float, float, float, float] | None = None,
    cur_file: str = "",
) -> bool:
    """Show a non-blocking corner replay overlay that auto-closes after timeout_sec."""
    if not IN_KODI or xbmcgui is None:
        return False
    import os
    import threading

    media_dir = os.path.join(get_addon_path(), "resources", "skins", "default", "media")
    card_tex = os.path.join(media_dir, "overlays", "vignette.png")
    bg_tex = os.path.join(media_dir, "colors", "white.png")
    if not os.path.isfile(bg_tex):
        bg_tex = os.path.join(media_dir, "colors", "black.png")
    if not os.path.isfile(card_tex):
        card_tex = bg_tex
    fo_tex = os.path.join(media_dir, "colors", "blue.png")
    if not os.path.isfile(fo_tex):
        fo_tex = bg_tex
    nofo_tex = os.path.join(media_dir, "colors", "grey.png")

    class _ReplayWindow(xbmcgui.WindowDialog):
        def __init__(self) -> None:
            super().__init__()
            self.restarted = False
            self._closed = threading.Event()
            self._opened = threading.Event()
            win_w = self.getWidth() or 1920
            win_h = self.getHeight() or 1080
            self.lbl_timer = None
            self._bar_ctrl = None

            if bezel_box is not None:
                rects = compute_bezel_scaled_rects(bezel_box)
                _vx, vy, vw, vh = rects["video"]
                onx, ony, onw, _onh = rects["onnext"]
                sx = vw / 1920.0
                sy = vh / 1080.0
                sc = min(sx, sy)
                box_w = onw
                box_h = max(38, int(round(48 * sy)))
                nx = onx
                ny = max(vy + 8, ony - box_h - 2)
                pad = max(8, int(round(12 * sc)))
                btn_w = max(86, int(round(118 * sc)))
                btn_h = max(24, int(round(32 * sy)))
                btn_font = "font10" if sc < 0.78 else "font12"
            else:
                sx = win_w / 1920.0
                sy = win_h / 1080.0
                sc = min(sx, sy)
                thumb_w = max(96, int(round(224 * sx)))
                thumb_h = max(54, int(round(126 * sy)))
                gap = max(8, int(round(16 * sx)))
                pad_r = max(12, int(round(24 * sx)))
                def_nx = max(12, int(round(72 * sx)))
                def_ny = max(20, win_h - thumb_h - max(24, int(round(90 * sy))))
                raw_nx, raw_ny = _parse_xy(get_setting("OnNext_Position_XY", ""), (def_nx, def_ny))
                onx, ony = _scale_pos(raw_nx, raw_ny, min(win_w, thumb_w + gap + 180), thumb_h, win_w, win_h)
                text_w = max(160, min(int(round(520 * max(sx, 0.72))), win_w - (onx + thumb_w + gap) - pad_r))
                box_w = min(win_w - onx - pad_r, thumb_w + gap + text_w)
                box_h = max(44, int(round(52 * sy)))
                nx = onx
                ny = max(16, ony - box_h - 2)
                pad = max(10, int(round(14 * sx)))
                btn_w = max(110, int(round(132 * max(sx, 0.75))))
                btn_h = max(28, int(round(34 * max(sy, 0.75))))
                btn_font = "font12"
            bar_h = max(2, int(round(3 * sy)))

            btn_y = ny + max(4, (box_h - bar_h - btn_h) // 2)
            self.btn_restart = xbmcgui.ControlButton(
                nx + pad,
                btn_y,
                btn_w,
                btn_h,
                "Restart",
                focusTexture=fo_tex if os.path.isfile(fo_tex) else "",
                noFocusTexture=nofo_tex if os.path.isfile(nofo_tex) else "",
                alignment=6,
                font=btn_font,
                textColor="FFE0E6ED",
                focusedColor="FFFFFFFF",
            )
            replay_anims = [
                ("WindowOpen", "effect=slide start=0,14 end=0,0 time=220 tween=cubic reversible=false"),
                ("WindowOpen", "effect=fade start=0 end=100 time=200 tween=sine reversible=false"),
                ("WindowClose", "effect=fade start=100 end=0 time=180 tween=sine reversible=false"),
            ]
            self.addControl(self.btn_restart)
            self.btn_restart.setAnimations(replay_anims)
            timer_x = nx + pad + btn_w + max(10, int(round(14 * sc)))
            self.lbl_timer = xbmcgui.ControlLabel(
                timer_x,
                btn_y + max(3, int(round(5 * sy))),
                max(100, box_w - (timer_x - nx) - pad),
                btn_h,
                f"Live in {timeout_sec}s",
                font="font10",
                textColor="FFB0C4D8",
            )
            self.addControl(self.lbl_timer)
            self.lbl_timer.setAnimations(replay_anims)
            self._bar_w = box_w
            self._bar_h = bar_h
            if os.path.isfile(bg_tex):
                bar_bg = xbmcgui.ControlImage(nx, ny + box_h - bar_h, box_w, bar_h, bg_tex, colorDiffuse="265DADE2")
                self.addControl(bar_bg)
                bar_bg.setAnimations(replay_anims)
                self._bar_ctrl = xbmcgui.ControlImage(nx, ny + box_h - bar_h, box_w, bar_h, bg_tex, colorDiffuse="CC5DADE2")
                self.addControl(self._bar_ctrl)
                self._bar_ctrl.setAnimations(replay_anims)
            self.setFocus(self.btn_restart)
            self._btn_id = self.btn_restart.getId()

        def onInit(self) -> None:
            self._opened.set()

        def _trigger_restart(self) -> None:
            self.restarted = True
            self._closed.set()
            self.close()

        def onClick(self, controlId: int) -> None:
            if controlId == self._btn_id:
                self._trigger_restart()

        def onControl(self, control: Any) -> None:
            ctrl_id = getattr(control, "getId", lambda: -1)()
            if control == self.btn_restart or ctrl_id == self._btn_id:
                self._trigger_restart()

        def onAction(self, action: Any) -> None:
            try:
                aid = action.getId()
            except Exception:
                aid = 0
            if aid in (9, 10, 92, 110):
                self._closed.set()
                self.close()
            elif aid in (3, 4, 5, 6):  # MOVE_UP, MOVE_DOWN, PAGE_UP, PAGE_DOWN
                self._closed.set()
                self.close()
                _forward_pvr_step_action(1 if aid in (3, 5) else -1)
            elif aid == 184:  # CHANNEL_UP
                self._closed.set()
                self.close()
                if xbmc is not None:
                    xbmc.executebuiltin("Action(ChannelUp)")
            elif aid == 185:  # CHANNEL_DOWN
                self._closed.set()
                self.close()
                if xbmc is not None:
                    xbmc.executebuiltin("Action(ChannelDown)")

    dlg = _ReplayWindow()

    def _countdown() -> None:
        dlg._opened.wait(1.5)
        total_t = float(max(1, int(timeout_sec)))
        deadline = time.monotonic() + total_t
        while not dlg._closed.is_set():
            if get_monitor().abortRequested() or (
                xbmc is not None and xbmc.getCondVisibility("System.ScreenSaverActive | System.DPMSActive")
            ):
                break
            if cur_file and xbmc is not None:
                try:
                    pl = xbmc.Player()
                    if not pl.isPlayingVideo() or pl.getPlayingFile() != cur_file:
                        break
                except Exception:
                    pass
            rem_f = deadline - time.monotonic()
            if rem_f <= 0:
                break
            rem = max(1, int(rem_f + 0.999))
            try:
                if dlg.lbl_timer is not None:
                    dlg.lbl_timer.setLabel(f"Live in {rem}s")
                if dlg._bar_ctrl is not None:
                    dlg._bar_ctrl.setWidth(max(1, int(round(dlg._bar_w * (rem_f / total_t)))))
            except Exception:
                pass
            if dlg._closed.wait(min(1.0, max(0.1, rem_f))):
                return
        if not dlg._closed.is_set():
            dlg._closed.set()
            for _ in range(3):
                try:
                    dlg.close()
                except Exception:
                    pass
                time.sleep(0.05)

    threading.Thread(target=_countdown, daemon=True).start()
    try:
        dlg.doModal()
    finally:
        dlg._closed.set()
    return bool(dlg.restarted)
