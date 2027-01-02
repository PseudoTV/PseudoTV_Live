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

"""Background service coordinator for PseudoTV Live."""

from __future__ import annotations

import gc
import gzip
import hashlib
import json
import os
import threading
import time
import urllib.request
from typing import Any
from urllib.parse import quote

from .autonext import (
    AUTONEXT_DELAY_SEC,
    PVRChannelMapper,
    build_override_payload,
    compute_next_seek,
    resolve_next_programme,
    write_override,
)
from .autotune import run_autotune
from .builder import ChannelBuilder
from .constants import (
    ADDON_ID,
    DEFAULT_ENABLE_AUTO_NEXT,
    DEFAULT_PROXY_BIND,
    DEFAULT_PROXY_PORT,
    DEFAULT_SEEK_THRESHOLD,
    DEFAULT_SEEK_TOLERANCE,
    FLUSH_INTERVAL_SEC,
    GENREFLE,
    M3UFLE,
    XMLTVFLE,
)
from .db import MemDatabase
from .duration_parser import set_duration_db
from .fillers import FillerPool
from .iptv_simple import (
    PVRSyncMonitor,
    check_stale_pvr_guard,
    configure_iptv_simple,
    is_epg_prevent_updates_while_playing,
    reload_iptv_simple,
)
from .kodi_compat import (
    IN_KODI,
    BackgroundProgress,
    get_addon_data_dir,
    get_monitor,
    get_setting,
    get_setting_bool,
    get_setting_int,
    log,
    notify,
    set_property,
    set_setting,
)
from .kodi_rpc import KodiRPC
from .mem_store import MemStore, _is_low_ram_soc
from .multiroom import (
    MultiroomSync,
    detect_lan_ip,
    probe_peer_status,
    publish_remote_feed_settings,
)
from .overlay import MemPlayer, OverlayController
from .playback import fetch_upnext_from_proxy
from .proxy import MemProxyServer
from .seasonal import set_seasonal_db
from .trakt import set_trakt_db

try:
    import xbmc
except ImportError:
    xbmc = None


def _read_mem_available_kb() -> int | None:
    try:
        with open("/proc/meminfo", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return None


class MemService:
    """Lifecycle manager for MemStore, SQLite WAL, Proxy, Fillers, Timers, Multiroom & Builder."""

    def __init__(self, db_path: str | None = None, proxy_port: int | None = None) -> None:
        self.store = MemStore()
        self.db = MemDatabase(db_path=db_path)
        self.store.attach_db(self.db)
        set_duration_db(self.db)
        set_seasonal_db(self.db)
        set_trakt_db(self.db)
        self.fillers = FillerPool(db=self.db)
        self.builder = ChannelBuilder(self.store, self.db, filler_pool=self.fillers)
        self.overlay = OverlayController()
        self._pvr_mapper = PVRChannelMapper()
        self._autonext_lock = threading.Lock()
        self._autonext_timer: threading.Timer | None = None
        self.player = MemPlayer(
            overlay=self.overlay,
            on_bookmark=self._on_bookmark,
            resolve_channel=self._resolve_channel_meta,
            on_playback_ended=self._handle_playback_ended,
            on_dead_paths=self.db.mark_dead_paths,
            on_alive_path=self.db.unmark_dead_path,
        )
        if proxy_port is not None:
            port = proxy_port
        else:
            port = (
                get_setting_int("TCP_PORT", 0)
                or get_setting_int("Proxy_Port", 0)
                or DEFAULT_PROXY_PORT
            )
        self.multiroom = MultiroomSync(proxy_port=port, db=self.db, on_lineup_pull=self._on_peer_lineup_pull)
        self.multiroom.filler_pool = self.fillers
        self.pvr_monitor = PVRSyncMonitor()
        self.proxy = MemProxyServer(
            self.store,
            host=DEFAULT_PROXY_BIND,
            port=port,
            on_rebuild=self._handle_rebuild,
            on_autotune=self._handle_autotune,
            on_flush=lambda: self.db.flush(self.store),
            on_pvr_reload=reload_iptv_simple,
            on_reset=self._handle_clean_start,
            multiroom=self.multiroom,
            db=self.db,
            filler_pool=self.fillers,
        )
        self.proxy.pvr_monitor = self.pvr_monitor
        self._pvr_ready_notified = False
        self._last_pvr_notify_check = 0.0
        self._stopping = False
        self._bg_threads: list[threading.Thread] = []
        self._bg_build_lock = threading.Lock()
        self._bg_build_running = False

    def _maybe_notify_pvr_ready(self) -> bool:
        """Toast channel count only once Kodi PVR has actually loaded the channels."""
        if self._pvr_ready_notified or not IN_KODI:
            return self._pvr_ready_notified
        kstate = self.pvr_monitor.get_kodi_pvr_state(self.store)
        k_cnt = int(kstate.get("kodi_channels") or 0)
        if k_cnt > 0 and kstate.get("has_tv"):
            expected = len([
                c for c in self.store.list_channels(enabled_only=True)
                if not c.rules.get("hide_channel") and not c.rules.get("exclude_from_m3u")
            ])
            if expected == 0 or k_cnt >= expected:
                self._pvr_ready_notified = True
                notify("PseudoTV Live", f"Ready — {k_cnt} channels online in PVR")
                return True
        return False

    def _resolve_channel_meta(self, key: str) -> tuple[str, str, str, dict[str, Any]]:
        """Resolve (channel_id, channel_name, logo_url, rules) by ID or PVR channel name."""
        if not key:
            return "", "", "", {}
        cfg = self.store.get_channel(key)
        if cfg is None:
            k_low = key.lower()
            for cand in self.store.list_channels():
                if cand.name.lower() == k_low:
                    cfg = cand
                    break
        if cfg is not None:
            logo = (
                cfg.rules.get("logo_override")
                or cfg.logo
                or f"{self.proxy.base_url()}/logos/{quote(cfg.name)}.png?v=2"
            )
            return cfg.id, cfg.name, logo, dict(cfg.rules or {})
        if get_setting_bool("Enable_Client", False):
            return self._resolve_remote_channel_meta(key)
        return "", key, "", {}

    def _resolve_remote_channel_meta(self, key: str) -> tuple[str, str, str, dict[str, Any]]:
        """Resolve channel metadata from Remote_Server_URL when running in Multiroom client mode."""
        cache = getattr(self, "_remote_ch_cache", None)
        if cache is None:
            cache = {}
            self._remote_ch_cache = cache
        now_m = time.monotonic()
        cached = cache.get(key)
        if cached and (now_m - cached[0]) < 60.0:
            return cached[1]
        from .playback import get_active_proxy_base_url

        base = get_active_proxy_base_url().rstrip("/")
        ch_data: dict[str, Any] | None = None
        if base.startswith(("http://", "https://")):
            try:
                with urllib.request.urlopen(f"{base}/api/channels/{quote(key, safe='')}", timeout=2.5) as resp:
                    ch_data = json.loads(resp.read().decode("utf-8"))
            except Exception:
                ch_data = None
            if not isinstance(ch_data, dict) or not ch_data.get("id"):
                try:
                    with urllib.request.urlopen(f"{base}/api/channels", timeout=3.0) as resp:
                        payload = json.loads(resp.read().decode("utf-8")) or {}
                    k_low = key.lower()
                    for cand in payload.get("channels") or []:
                        if not isinstance(cand, dict):
                            continue
                        if str(cand.get("id") or "") == key or str(cand.get("name") or "").lower() == k_low:
                            ch_data = cand
                            break
                except Exception:
                    ch_data = None
        if isinstance(ch_data, dict) and ch_data.get("id"):
            cid = str(ch_data.get("id") or key)
            cname = str(ch_data.get("name") or key)
            crules = dict(ch_data.get("rules") or {})
            logo = str(crules.get("logo_override") or ch_data.get("logo") or f"{base}/logos/{quote(cname)}.png?v=2")
            if logo.startswith("/"):
                logo = f"{base}{logo}"
            elif logo.startswith(("http://127.0.0.1:", "http://localhost:")):
                slash = logo.find("/", logo.find("://") + 3)
                logo = f"{base}{logo[slash:]}" if slash != -1 else base
            res = (cid, cname, logo, crules)
            cache[key] = (now_m, res)
            cache[cid] = (now_m, res)
            return res
        return "", key, "", {}

    def _export_feeds_if_enabled(self) -> None:
        if not get_setting_bool("Enable_File_Export", False):
            return
        export_dir = os.path.join(get_addon_data_dir(), "export")
        os.makedirs(export_dir, exist_ok=True)
        base = self.proxy.base_url()
        for fname, gz_bytes in (
            (M3UFLE, self.store.get_m3u(base_url=base)[0]),
            (XMLTVFLE, self.store.get_xmltv(base_url=base)[0]),
            (GENREFLE, self.store.get_genres()[0]),
        ):
            try:
                with open(os.path.join(export_dir, fname), "wb") as fh:
                    fh.write(gzip.decompress(gz_bytes))
            except OSError as exc:
                log(f"Export {fname} failed: {exc}", 1)

    def _update_status_settings(self) -> None:
        ch_cnt = len(self.store.channels)
        has_pins = any(str((ch.rules or {}).get("pin_lock", "")).strip() for ch in self.store.channels.values())
        set_property("has.PinLocks", "true" if has_pins else "false")
        sync_state = self.pvr_monitor.last_report.get("state", "starting")
        set_setting("Update_Status", f"Active ({ch_cnt} ch · PVR: {sync_state})")
        zc_on = get_setting_bool("Enable_ZeroConf", True)
        if IN_KODI:
            if zc_on and self.multiroom._thread is None:
                self.multiroom.start_beacon()
            elif not zc_on and self.multiroom._thread is not None:
                self.multiroom.stop()
        peer_cnt = len(self.multiroom.peers)
        set_setting("ZeroConf_Status", f"{'Active' if zc_on else 'Off'} ({peer_cnt} peers)")

    def _handle_rebuild(self, channel_id: str | None = None) -> None:
        if channel_id:
            cfg = self.store.get_channel(channel_id)
            if cfg:
                with BackgroundProgress("PseudoTV Live", f"Rebuilding {cfg.name}...", delay_sec=0.0) as prog:
                    prog.update(35, message=f"Rebuilding {cfg.name}...")
                    self.builder.build_channel(cfg, force_refresh=True)
                    prog.update(100, message=f"{cfg.name} rebuilt")
        else:
            self.builder.build_all(force_refresh=True, flush=False)
        self._export_feeds_if_enabled()
        self._update_status_settings()
        if get_setting_bool("Enable_PVR_RELOAD", True):
            reload_iptv_simple()
        notify("PseudoTV Live", f"Guide rebuilt ({len(self.store.channels)} channels)")

    def _on_bookmark(self, channel_id: str, media_path: str, position_sec: int) -> None:
        self.db.save_bookmark(channel_id, media_path, position_sec)
        if get_setting_bool("Enable_Peer_Lineup_Sync", False) and get_setting_bool("Enable_ZeroConf", True):
            from .multiroom import MultiroomSync, set_ledger_updated_at

            l_ts = set_ledger_updated_at(self.db)
            MultiroomSync.push_ledger_to_peers(
                self.multiroom.list_peers(),
                {channel_id: {"media_path": media_path, "position_sec": max(0, int(position_sec)), "updated_at": l_ts}},
                updated_at=l_ts,
            )

    def _on_peer_lineup_pull(self, peer_url: str) -> None:
        from .multiroom import MultiroomSync

        MultiroomSync.pull_channels_from_peer(
            peer_url,
            self.store,
            db=self.db,
            on_rebuild=self._handle_rebuild,
            on_flush=lambda: self.db.flush(self.store),
            on_pvr_reload=reload_iptv_simple,
            publish_event=self.proxy.publish_event if self.proxy is not None else None,
        )

    def _on_multiroom_event(self, peer_url: str, ev: dict[str, Any]) -> None:
        if ev.get("type") == "seasonal_updated":
            from .multiroom import MultiroomSync

            MultiroomSync.sync_seasonal_from_peer(peer_url, self.db)
            return
        if ev.get("type") == "fillers_updated":
            from .multiroom import MultiroomSync

            MultiroomSync.sync_fillers_from_peer(peer_url, self.db, filler_pool=self.fillers)
            return
        if ev.get("type") in ("cache_updated", "guide_rebuilt"):
            from .multiroom import MultiroomSync

            MultiroomSync.sync_media_caches_from_peer(peer_url, self.db)
        reload_iptv_simple()

    def _handle_autotune(self) -> None:
        run_autotune(self.store)
        self.builder.build_all(force_refresh=True, flush=False)
        if get_setting_bool("Enable_PVR_RELOAD", True):
            reload_iptv_simple()
        notify("PseudoTV Live", f"Autotune complete ({len(self.store.channels)} channels)")

    def _handle_clean_start(self) -> None:
        import shutil

        from .kodi_compat import get_addon_data_dir, set_setting

        self.multiroom.stop_sse_follower()
        self.store.clear_all()
        self.db.wipe_all()
        data_dir = get_addon_data_dir()
        for sub in ("ai_logos", "export"):
            target = os.path.join(data_dir, sub)
            if os.path.isdir(target):
                shutil.rmtree(target, ignore_errors=True)
        set_property("has.Channels", "false")
        set_property("remote_server_url", "")
        set_setting("Enable_Client", False)
        set_setting("Remote_Server_URL", "")
        configure_iptv_simple(self.proxy.base_url())
        reload_iptv_simple()
        self._update_status_settings()

    def _process_due_timers(self) -> None:
        due = self.store.pop_due_timers()
        if not due:
            return
        added_rec = False
        for tmr in due:
            ttype = tmr.get("type", "watch")
            title = tmr.get("title", "Program")
            chid = tmr.get("channel_id", "")
            ch_name = tmr.get("channel_name") or chid
            if ttype == "record":
                rid = "rec_" + hashlib.md5(f"{title}:{tmr.get('path','')}".encode()).hexdigest()[:12]
                self.store.add_recording(
                    rid,
                    {
                        "id": rid,
                        "title": title,
                        "path": tmr.get("path", ""),
                        "duration": int(tmr.get("duration", 1800)),
                        "added_at": int(time.time()),
                    },
                )
                added_rec = True
                notify("PseudoTV Live", f"Recorded to DVR: {title}")
            else:
                notify("PseudoTV Live", f"Starting Now on {ch_name}: {title}")
                if IN_KODI and xbmc is not None and chid:
                    xbmc.Player().play(f"plugin://{ADDON_ID}/?mode=live&chid={quote(chid)}")

        self.db.flush(self.store)
        if added_rec:
            reload_iptv_simple()

    def _handle_playback_ended(self, ctx: dict[str, Any]) -> None:
        if not get_setting_bool("Enable_Auto_Next", DEFAULT_ENABLE_AUTO_NEXT):
            return
        with self._autonext_lock:
            if self._autonext_timer is not None:
                self._autonext_timer.cancel()
            t = threading.Timer(AUTONEXT_DELAY_SEC, self._advance_after_playback, args=(ctx,))
            t.daemon = True
            self._autonext_timer = t
            t.start()

    def _advance_after_playback(self, ctx: dict[str, Any]) -> None:
        if self.player is None or self.player.play_gen != ctx.get("gen"):
            return
        if IN_KODI and xbmc is not None:
            try:
                if xbmc.Player().isPlaying():
                    return
            except Exception:
                pass
        chid = str(ctx.get("chid") or "")
        if not chid:
            return

        prog_start = int(ctx.get("prog_start") or 0)
        now_ts = int(time.time())
        if get_setting_bool("Enable_Client", False):
            curr_start, up_start = (
                fetch_upnext_from_proxy(chid, at_ts=prog_start, max_next=3) if prog_start > 0 else (None, [])
            )
            curr_now, up_now = fetch_upnext_from_proxy(chid, at_ts=now_ts, max_next=3)
        else:
            curr_start, up_start = (
                self.store.get_playing_and_upnext(chid, now_ts=prog_start, max_next=3) if prog_start > 0 else (None, [])
            )
            curr_now, up_now = self.store.get_playing_and_upnext(chid, now_ts=now_ts, max_next=3)

        next_prog = resolve_next_programme(
            curr_start,
            up_start,
            curr_now,
            up_now,
            played_file=str(ctx.get("file") or ""),
            prog_start=prog_start,
        )
        if not next_prog:
            log(f"AutoNext: no playable successor scheduled for {chid}", -1)
            return

        tol = get_setting_int("Seek_Tolerance", DEFAULT_SEEK_TOLERANCE)
        thresh = get_setting_int("Seek_Threshold", DEFAULT_SEEK_THRESHOLD)
        seek_sec = compute_next_seek(next_prog, now_ts=now_ts, tolerance_sec=tol, threshold_pct=thresh)

        # Fast-path: for same-channel bumper/filler/episode transitions with a direct media URL,
        # skip the full pvr.iptvsimple channelid teardown + GetChannelStreamProperties roundtrip (~3.5s on Shield).
        next_file = str(next_prog.get("file") or "").strip()
        if next_file and not next_file.startswith("plugin://") and (ctx.get("is_filler") or next_prog.get("is_filler") or ctx.get("direct_chain")):
            write_override(build_override_payload(chid, next_prog, seek_seconds=seek_sec, direct=True))
            if IN_KODI and xbmc is not None:
                xbmc.Player().play(next_file)
                log(f"AutoNext: fast direct play {chid} -> {next_prog.get('title', '')}", -1)
                return

        if not ctx.get("direct_chain"):
            pvr_id = self._pvr_mapper.resolve(
                chid,
                str(ctx.get("ch_name") or ""),
                self.store,
                is_radio=bool(ctx.get("is_radio")),
            )
            if pvr_id is not None:
                write_override(build_override_payload(chid, next_prog, seek_seconds=seek_sec, direct=False))
                res = KodiRPC.call("Player.Open", {"item": {"channelid": pvr_id}})
                if res:
                    log(f"AutoNext: retuned PVR channel {pvr_id} ({chid}) -> {next_prog.get('title', '')}", -1)
                    return

        write_override(build_override_payload(chid, next_prog, seek_seconds=seek_sec, direct=True))
        if IN_KODI and xbmc is not None:
            xbmc.Player().play(f"plugin://{ADDON_ID}/?mode=live&chid={quote(chid)}")
            log(f"AutoNext: direct chain {chid} -> {next_prog.get('title', '')}", -1)

    def start(self) -> int:
        t0 = time.monotonic()
        with BackgroundProgress("PseudoTV Live", "Starting service...", delay_sec=0.0) as prog:
            prog.update(10, message="Loading channels from database...")
            loaded = self.db.hydrate(self.store)
            if loaded > 0 and _is_low_ram_soc():
                self.store.evict_cold_blobs(
                    max_ram_bytes=512 * 1024,
                    cold_age_sec=0.0,
                    evict_lineups_after_sec=0.0,
                )
                self.store.strings.drop_index()
            if get_setting_bool("Clean_Recordings", False) and self.store.recordings:
                cutoff = int(time.time()) - 14 * 86400
                for rid, rec in list(self.store.recordings.items()):
                    if int(rec.get("added_at", 0)) < cutoff:
                        self.store.remove_recording(rid)

            # Warm cached trailers & custom shared fillers from SQLite immediately (<5ms)
            try:
                cached_tr = self.db.list_trailers()
                if cached_tr:
                    from .fillers import FILLER_TRAILER

                    self.fillers.add_items(FILLER_TRAILER, cached_tr, persist=False)
                self.fillers.load_custom_fillers()
                self.fillers.load_cached_remote_fillers()
            except Exception as exc:
                log(f"Initial filler cache load error: {exc}", 1)

            prog.update(30, message=f"Loaded {loaded} channels; starting proxy...")
            port = self.proxy.start()
            self.multiroom.proxy_port = port
            set_property("proxy_port", str(port))
            set_property("has.Channels", "true" if loaded > 0 else "false")

            lan_url = f"http://{detect_lan_ip()}:{port}"
            is_client = get_setting_bool("Enable_Client", False)
            remote_url = get_setting("Remote_Server_URL", "").strip().rstrip("/")

            if is_client and remote_url.startswith(("http://", "https://")):
                r_st, _r_det = probe_peer_status({"url": remote_url}, timeout_sec=1.5)
                if r_st != "online" and loaded > 0:
                    log(f"Remote Multiroom server {remote_url} unreachable at startup; falling back to local ({loaded} channels)", 1)
                    notify("PseudoTV Live", "Remote server unreachable — using local channels")
                    set_property("remote_server_url", "")
                    is_client = False
            if is_client and remote_url.startswith(("http://", "https://")):
                # Multiroom Client Mode: point IPTV Simple & playback directly at primary proxy!
                prog.update(70, message=f"Linking to remote server {remote_url}...")
                set_property("remote_server_url", remote_url)
                publish_remote_feed_settings(
                    remote_url,
                    status_label="Multiroom Client",
                    instance_name=self.multiroom.instance_name,
                )
                if configure_iptv_simple(remote_url):
                    reload_iptv_simple()
                self.multiroom.start_beacon()
                Remote_url_active = remote_url
                self.multiroom.start_sse_follower(
                    remote_url,
                    on_remote_update=lambda ev: self._on_multiroom_event(Remote_url_active, ev),
                )
                prog.update(100, message="Multiroom client ready")
                elapsed_ms = int((time.monotonic() - t0) * 1000)
                notify("PseudoTV Live", f"Linked to Multiroom server ({remote_url})")
                log(f"MemService started in Multiroom Client mode -> {remote_url} ({elapsed_ms}ms)")
                return port

            # Standalone / Primary Host Mode
            publish_remote_feed_settings(
                lan_url,
                status_label="Online",
                instance_name=self.multiroom.instance_name,
            )
            base_url = self.proxy.base_url()
            pvr_changed = configure_iptv_simple(base_url)

            if loaded == 0 and get_setting_bool("Enable_Autotune", True):
                prog.update(45, message="Running Autotune library scan...")
                run_autotune(self.store)
                self.db.flush(self.store)
                self.builder.build_all(force_refresh=True, flush=True, days=1)
                set_property("has.Channels", "true" if len(self.store.channels) > 0 else "false")
                pvr_changed = True
                t_fil = threading.Thread(
                    target=self.fillers.populate_from_kodi,
                    name="ptvl-fillers",
                    daemon=True,
                )
                self._bg_threads.append(t_fil)
                t_fil.start()
            elif loaded > 0:
                def _bg_fillers() -> None:
                    try:
                        self.fillers.populate_from_kodi()
                    except Exception as exc:
                        log(f"Startup filler scan error: {exc}", 1)

                t_fil = threading.Thread(target=_bg_fillers, name="ptvl-fillers", daemon=True)
                self._bg_threads.append(t_fil)
                t_fil.start()

                def _deferred_verify() -> None:
                    delay = 45.0 if _is_low_ram_soc() else 15.0
                    if self._stopping or get_monitor().waitForAbort(delay) or self._stopping:
                        return
                    if IN_KODI and xbmc is not None and (
                        not get_setting_bool("Run_While_Playing", True) or _is_low_ram_soc()
                    ) and (xbmc.Player().isPlayingVideo() or xbmc.Player().isPlaying()):
                        self.pvr_monitor.mark_deferred_refresh()
                        return
                    if self._stopping or get_monitor().abortRequested():
                        return
                    try:
                        self.builder.build_all(force_refresh=False, flush=True)
                    except Exception as exc:
                        log(f"Deferred schedule verify error: {exc}", 1)
                    if self._stopping or get_monitor().abortRequested():
                        return
                    if IN_KODI and xbmc is not None and (
                        not get_setting_bool("Run_While_Playing", True) or _is_low_ram_soc()
                    ):
                        while xbmc.Player().isPlayingVideo() or xbmc.Player().isPlaying():
                            if self._stopping or get_monitor().waitForAbort(5.0) or self._stopping:
                                return
                        if get_monitor().waitForAbort(90.0) or self._stopping:
                            return

                t_ver = threading.Thread(
                    target=_deferred_verify,
                    name="ptvl-verify",
                    daemon=True,
                )
                self._bg_threads.append(t_ver)
                t_ver.start()

            if pvr_changed and get_setting_bool("Enable_PVR_RELOAD", True):
                prog.update(85, message="Syncing channels with Kodi PVR...")
                reload_iptv_simple()
            else:
                check_stale_pvr_guard(len(self.store.channels))

            if IN_KODI and get_setting_bool("Enable_ZeroConf", True):
                self.multiroom.start_beacon()

                def _startup_peer_sync() -> None:
                    peers = self.multiroom.list_peers()
                    MultiroomSync.push_media_caches_to_peers(peers, self.db)
                    MultiroomSync.catchup_seasonal_from_peers(peers, self.db)
                    MultiroomSync.catchup_fillers_from_peers(peers, self.db, filler_pool=self.fillers)
                    MultiroomSync.catchup_ledger_from_peers(peers, self.db)
                    MultiroomSync.catchup_lineup_from_peers(
                        peers,
                        self.store,
                        db=self.db,
                        on_rebuild=self._handle_rebuild,
                        on_flush=lambda: self.db.flush(self.store),
                        on_pvr_reload=reload_iptv_simple,
                        publish_event=self.proxy.publish_event if self.proxy is not None else None,
                    )
                    if IN_KODI and self.proxy is not None:
                        try:
                            self.proxy._build_library_catalog()
                        except Exception:
                            pass

                t_ps = threading.Thread(
                    target=_startup_peer_sync,
                    name="ptvl-peer-sync",
                    daemon=True,
                )
                self._bg_threads.append(t_ps)
                t_ps.start()

            self._export_feeds_if_enabled()
            self._update_status_settings()
            ch_count = len(self.store.channels)
            prog.update(100, message=f"Proxy ready ({ch_count} channels; waiting for PVR)")
            self._maybe_notify_pvr_ready()

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        log(f"MemService started in {elapsed_ms}ms (channels={len(self.store.channels)}, port={port})")
        return port

    def handle_kodi_notification(self, method: str) -> bool:
        """Schedule a deferred EPG rebuild when Kodi finishes a video or audio library scan."""
        if method in ("VideoLibrary.OnScanFinished", "AudioLibrary.OnScanFinished"):
            if hasattr(self, "proxy") and self.proxy is not None:
                self.proxy._kodi_lib_idx_cache = None
            if not get_setting_bool("Enable_Client", False):
                self.pvr_monitor.mark_deferred_refresh()
                log(f"Library scan finished ({method}); scheduled deferred guide refresh")
                return True
        return False

    def run_forever(self) -> None:
        self.start()
        svc_ref = self
        if IN_KODI and xbmc is not None:
            class _ScanAwareMonitor(xbmc.Monitor):  # type: ignore[misc]
                def onNotification(self, sender: str, method: str, data: str) -> None:
                    svc_ref.handle_kodi_notification(method)

            monitor = _ScanAwareMonitor()
        else:
            monitor = get_monitor()
        last_flush = time.monotonic()
        last_topup = time.monotonic()
        last_mem_chk = time.monotonic()
        last_gc = time.monotonic()
        last_logo_clear = time.monotonic()
        last_playing_at = 0.0
        last_sleep_prompt_at = 0.0
        post_play_cooldown = 90.0
        low_ram = _is_low_ram_soc()
        low_kb = 400_000 if low_ram else 280_000
        idle_timer_secs = {1: 3 * 3600, 2: 6 * 3600, 3: 12 * 3600, 4: 24 * 3600}

        def _launch_bg_build(kind: str, clear_pending: bool = False) -> None:
            with self._bg_build_lock:
                if self._bg_build_running or self._stopping:
                    return
                self._bg_build_running = True

            def _run() -> None:
                try:
                    if not self._stopping and not monitor.abortRequested():
                        self.builder.build_all(force_refresh=False, flush=True)
                    if clear_pending:
                        self.pvr_monitor.flush_pending_refresh()
                        self._pvr_mapper.clear()
                except Exception as exc:
                    log(f"{kind} error: {exc}", 1)
                finally:
                    with self._bg_build_lock:
                        self._bg_build_running = False

            t = threading.Thread(target=_run, name=f"ptvl-{kind}", daemon=True)
            self._bg_threads.append(t)
            t.start()

        while not monitor.abortRequested():
            wait_sec = 2.0
            if IN_KODI and xbmc is not None and bool(getattr(self.player, "_ctx", None)):
                try:
                    pl = xbmc.Player()
                    if pl.isPlayingVideo() or pl.isPlaying():
                        rem = float(pl.getTotalTime()) - float(pl.getTime())
                        if 0.0 < rem <= 8.0:
                            wait_sec = 0.5
                except Exception:
                    pass
            if monitor.waitForAbort(wait_sec):
                break
            self.player.check_progress(self.store.get_playing_and_upnext)
            self._process_due_timers()
            now = time.monotonic()
            asleep = bool(
                IN_KODI
                and xbmc is not None
                and xbmc.getCondVisibility("System.ScreenSaverActive | System.DPMSActive")
            )
            if asleep and self.player and self.player.overlay:
                try:
                    self.player.overlay.hide()
                except Exception:
                    pass
            is_playing = bool(IN_KODI and xbmc is not None and (xbmc.Player().isPlayingVideo() or xbmc.Player().isPlaying()))
            if is_playing:
                last_playing_at = now
                idle_limit = idle_timer_secs.get(get_setting_int("Idle_Timer", 0), 0)
                if (
                    idle_limit > 0
                    and bool(getattr(self.player, "_ctx", None))
                    and (now - last_sleep_prompt_at) >= 60.0
                ):
                    try:
                        if xbmc.getGlobalIdleTime() >= idle_limit:
                            last_sleep_prompt_at = now
                            if self._prompt_idle_sleep(monitor) and (xbmc.Player().isPlayingVideo() or xbmc.Player().isPlaying()):
                                log(f"Idle sleep timer triggered after {idle_limit}s; stopping playback")
                                xbmc.Player().stop()
                    except Exception as exc:
                        log(f"Idle sleep check error: {exc}", 1)
            if not self._pvr_ready_notified and (now - self._last_pvr_notify_check >= 3.0):
                self._last_pvr_notify_check = now
                try:
                    self._maybe_notify_pvr_ready()
                except Exception:
                    pass
            mem_due = now - last_mem_chk >= 10.0
            flush_due = now - last_flush >= FLUSH_INTERVAL_SEC
            topup_due = now - last_topup >= 900
            if not (mem_due or flush_due or topup_due):
                continue

            run_while_playing = get_setting_bool("Run_While_Playing", True)
            idle_after_play = (not is_playing) and (last_playing_at <= 0.0 or (now - last_playing_at) >= post_play_cooldown)
            if not asleep and idle_after_play and self.pvr_monitor.pending_epg_refresh:
                if not get_setting_bool("Enable_Client", False):
                    _launch_bg_build("deferred-refresh", clear_pending=True)
                else:
                    self.pvr_monitor.flush_pending_refresh()
                    self._pvr_mapper.clear()
            if mem_due and (not (low_ram and is_playing) or now - last_mem_chk >= 15.0):
                last_mem_chk = now
                avail_kb = _read_mem_available_kb()
                if avail_kb is not None and avail_kb < low_kb:
                    self.store.evict_cold_blobs(
                        max_ram_bytes=512 * 1024,
                        cold_age_sec=0.0,
                        evict_lineups_after_sec=0.0,
                    )
                    if now - last_logo_clear >= 60.0 and not (low_ram and is_playing):
                        last_logo_clear = now
                        self.proxy.logos.clear_cache()
                    # Avoid gen-2 GC hitches during active playback on SoCs;
                    # only force full collect in critical low-memory emergencies.
                    if now - last_gc >= 30.0:
                        last_gc = now
                        if avail_kb < (120_000 if (low_ram and is_playing) else 150_000):
                            gc.collect()
                        elif not (low_ram and is_playing):
                            gc.collect(1)
            if flush_due:
                try:
                    if not (low_ram and is_playing):
                        self.store.compact_strings()
                    flushed = self.db.flush(self.store)
                    if flushed:
                        log(f"Periodic WAL flush: {flushed} channels", -1)
                    self.store.evict_cold_blobs()
                    if not asleep and (idle_after_play or (run_while_playing and not low_ram and not is_playing)) and not get_setting_bool("Enable_Client", False):
                        self.pvr_monitor.reconcile(
                            self.store,
                            self.proxy.pvr_telemetry,
                            self.proxy.base_url(),
                            auto_reload=get_setting_bool("Enable_PVR_RELOAD", True),
                        )
                        self._update_status_settings()
                except Exception as exc:
                    log(f"Periodic WAL flush error: {exc}", 1)
                last_flush = now

            if topup_due and not get_setting_bool("Enable_Client", False):
                prevent_while_playing = is_playing and is_epg_prevent_updates_while_playing()
                can_run_topup = (not asleep) and (
                    idle_after_play or (is_playing and run_while_playing and not low_ram and not prevent_while_playing)
                )
                if can_run_topup:
                    _launch_bg_build("topup", clear_pending=False)
                else:
                    self.pvr_monitor.mark_deferred_refresh()
                last_topup = now

        self.stop()

    def _prompt_idle_sleep(self, monitor: Any) -> bool:
        """Show a 15-second 'Are You Still Watching?' countdown; returns True if not cancelled."""
        if not IN_KODI or xbmc is None:
            return False
        try:
            import xbmcaddon  # type: ignore
            import xbmcgui  # type: ignore

            addon = xbmcaddon.Addon(ADDON_ID)
            title = addon.getLocalizedString(30078) or "Idle Timer"
            hdr = addon.getLocalizedString(32039) or "Are You Still Watching?"
            tpl = addon.getLocalizedString(32040) or "Stopping Playback in [B]{seconds}[/B] seconds. [B]Cancel[/B] to continue watching."
            dia = xbmcgui.DialogProgress()
            dia.create(title, hdr)
            try:
                for sec in range(15):
                    if monitor.abortRequested() or self._stopping or dia.iscanceled():
                        return False
                    if not (xbmc.Player().isPlayingVideo() or xbmc.Player().isPlaying()):
                        return False
                    pct = int(((sec + 1) * 100) / 15)
                    dia.update(pct, f"{hdr}\n{tpl.format(seconds=15 - sec)}")
                    if monitor.waitForAbort(1.0):
                        return False
                return not dia.iscanceled()
            finally:
                try:
                    dia.close()
                except Exception:
                    pass
        except Exception as exc:
            log(f"Idle sleep prompt error: {exc}", 1)
            return False

    def stop(self) -> None:
        self._stopping = True
        with self._autonext_lock:
            if self._autonext_timer is not None:
                self._autonext_timer.cancel()
                self._autonext_timer = None
        # Release the HTTP port first so addon updates/restarts don't hit EADDRINUSE
        try:
            self.proxy.stop()
        except Exception as exc:
            log(f"Proxy stop error: {exc}", 1)
        try:
            self.overlay.hide()
        except Exception:
            pass
        try:
            self.multiroom.stop()
        except Exception:
            pass
        if getattr(self, "pvr_monitor", None) is not None:
            try:
                self.pvr_monitor.stop()
            except Exception:
                pass
        for t in list(getattr(self, "_bg_threads", [])):
            if t.is_alive() and t is not threading.current_thread():
                t.join(timeout=1.5)
        self._bg_threads = []
        if self.player is not None:
            try:
                self.player.stop_radio_pruner()
            except Exception:
                pass
        self.player = None
        try:
            self.db.flush(self.store)
        except Exception as exc:
            log(f"Shutdown flush error: {exc}", 1)
        self.db.close()
        gc.collect()
        log("MemService stopped cleanly")
