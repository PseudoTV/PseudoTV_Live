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

"""IPTV Simple PVR multi-instance integration & stale-PVR guard for PseudoTV Live."""

from __future__ import annotations

import glob
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from typing import Any

from .constants import ADDON_NAME, GENREFLE, IPTV_SIMPLE_ID, M3UFLE, XMLTVFLE
from .kodi_compat import IN_KODI, detect_friendly_name, execute_builtin, get_info_bool, get_monitor, get_setting_bool, log, notify, translate_path
from .kodi_rpc import KodiRPC
from .mem_store import MemStore

try:
    import xbmcaddon
except ImportError:
    xbmcaddon = None


def _desired_iptv_settings(base_url: str) -> dict[str, str]:
    return {
        "kodi_addon_instance_name": ADDON_NAME,
        "kodi_addon_instance_enabled": "true",
        "m3uPathType": "1",
        "m3uUrl": f"{base_url}/{M3UFLE}",
        "m3uCache": "false",
        "m3uRefreshMode": "1",
        "m3uRefreshIntervalMins": "15",
        "epgPathType": "1",
        "epgUrl": f"{base_url}/{XMLTVFLE}",
        "epgCache": "false",
        "genresPathType": "1",
        "genresUrl": f"{base_url}/{GENREFLE}",
        "useEpgGenreText": "false",
        "epgIgnoreCaseForChannelIds": "true",
        "tvGroupMode": "0",
        "tvChannelGroupsOnly": "false",
        "radioGroupMode": "0",
        "radioChannelGroupsOnly": "false",
        "catchupEnabled": "true",
        "allChannelsCatchupMode": "0",
        "catchupPlayEpgAsLive": "false",
        "catchupOnlyOnFinishedProgrammes": "false",
        "mediaEnabled": "true",
        "mediaVODAsRecordings": "true",
        "defaultProviderName": detect_friendly_name(),
        "enableProviderMappings": "true",
    }


def _find_ptvl_instance_xml(pvr_dir: str) -> str:
    """Locate an existing PseudoTV Live instance-settings-N.xml or pick next free slot."""
    os.makedirs(pvr_dir, exist_ok=True)
    files = sorted(glob.glob(os.path.join(pvr_dir, "instance-settings-*.xml")))
    max_idx = 0
    for fpath in files:
        base = os.path.basename(fpath)
        num_part = base.replace("instance-settings-", "").replace(".xml", "")
        if num_part.isdigit():
            max_idx = max(max_idx, int(num_part))
        try:
            tree = ET.parse(fpath)
            for el in tree.getroot().findall("setting"):
                sid = el.attrib.get("id", "")
                txt = (el.text or "").strip()
                if sid == "kodi_addon_instance_name" and ADDON_NAME.lower() in txt.lower():
                    return fpath
                if sid == "m3uUrl" and M3UFLE in txt:
                    return fpath
        except Exception:
            continue
    next_idx = 1 if max_idx == 0 else (max_idx + 1)
    return os.path.join(pvr_dir, f"instance-settings-{next_idx}.xml")


def configure_iptv_simple(base_url: str) -> bool:
    """Point pvr.iptvsimple at the in-memory HTTP proxy URLs without clobbering other instances."""
    desired = _desired_iptv_settings(base_url)
    changed = False

    if IN_KODI and xbmcaddon is not None:
        try:
            iptv = xbmcaddon.Addon(IPTV_SIMPLE_ID)
            for k, v in desired.items():
                if k.startswith("kodi_addon_instance_"):
                    continue
                if iptv.getSetting(k) != v:
                    iptv.setSetting(k, v)
                    changed = True
        except Exception as exc:
            log(f"Direct {IPTV_SIMPLE_ID} API update skipped: {exc}", -1)

    pvr_dir = translate_path(f"special://profile/addon_data/{IPTV_SIMPLE_ID}")
    if os.path.isdir(pvr_dir):
        cfg_path = _find_ptvl_instance_xml(pvr_dir)
        try:
            if os.path.isfile(cfg_path):
                tree = ET.parse(cfg_path)
                root = tree.getroot()
            else:
                root = ET.Element("settings", {"version": "2"})
                tree = ET.ElementTree(root)

            existing = {el.attrib.get("id"): el for el in root.findall("setting")}
            for k, v in desired.items():
                el = existing.get(k)
                if el is None:
                    el = ET.SubElement(root, "setting", {"id": k, "default": "true"})
                    el.text = v
                    changed = True
                elif (el.text or "").strip() != v:
                    el.text = v
                    changed = True

            if changed:
                tree.write(cfg_path, encoding="utf-8", xml_declaration=True)
                log(f"Wrote IPTV Simple instance config: {cfg_path}")
        except Exception as exc:
            log(f"Failed to update {cfg_path}: {exc}", 1)

    if IN_KODI and get_setting_bool("Enable_Grouping", True):
        try:
            pvr_sets = (
                KodiRPC.call(
                    "Settings.GetSettings",
                    {"level": "expert", "filter": {"section": "pvr", "category": "pvrmanager"}},
                ).get("settings")
                or []
            )
            if any(s.get("id") == "pvrmanager.syncchannelgroups" and s.get("value") is False for s in pvr_sets):
                KodiRPC.call(
                    "Settings.SetSettingValue",
                    {"setting": "pvrmanager.syncchannelgroups", "value": True},
                )
                changed = True
                log("Enabled Kodi pvrmanager.syncchannelgroups for EPG group filtering")
        except Exception as exc:
            log(f"Could not verify pvrmanager.syncchannelgroups: {exc}", -1)

    return changed


def sync_provider_mappings(providers_gz_bytes: bytes) -> bool:
    """Write merged providers.xml to pvr.iptvsimple's providerMappingFile path if addon_data exists."""
    import gzip

    prov_dir = translate_path(f"special://userdata/addon_data/{IPTV_SIMPLE_ID}/providers")
    parent_dir = os.path.dirname(prov_dir)
    if not os.path.isdir(parent_dir):
        return False
    try:
        raw = gzip.decompress(providers_gz_bytes) if providers_gz_bytes[:2] == b"\x1f\x8b" else providers_gz_bytes
        os.makedirs(prov_dir, exist_ok=True)
        out_path = os.path.join(prov_dir, "providerMappings.xml")
        with open(out_path, "wb") as fh:
            fh.write(raw)
        return True
    except Exception:
        return False


def check_stale_pvr_guard(store_channel_count: int) -> bool:
    """Detect if Kodi PVR UI holds stale channels when MEM store is empty, and trigger reset."""
    if store_channel_count == 0 and get_info_bool("Pvr.HasTVChannels"):
        log("Stale PVR channels detected with empty MemStore; triggering PVR refresh")
        reload_iptv_simple()
        return True
    return False


_RELOAD_LOCK = threading.Lock()


_EPG_PREVENT_CACHE: tuple[float, bool] = (0.0, False)


def _is_kodi_playing() -> bool:
    """Return True if Kodi's player currently has active media playback."""
    if not IN_KODI:
        return False
    try:
        import xbmc  # type: ignore

        player = xbmc.Player()
        return bool(player.isPlaying() or player.isPlayingVideo())
    except Exception:
        return False


def is_epg_prevent_updates_while_playing(cache_ttl: float = 30.0) -> bool:
    """Return Kodi's epg.preventupdateswhileplayingtv setting (cached briefly)."""
    global _EPG_PREVENT_CACHE
    if not IN_KODI:
        return False
    now = time.monotonic()
    cached_ts, cached_val = _EPG_PREVENT_CACHE
    if (now - cached_ts) < max(1.0, float(cache_ttl)):
        return cached_val
    val = cached_val
    try:
        res = KodiRPC.call("Settings.GetSettingValue", {"setting": "epg.preventupdateswhileplayingtv"})
        if isinstance(res, dict) and "value" in res:
            val = bool(res["value"])
    except Exception:
        pass
    _EPG_PREVENT_CACHE = (now, val)
    return val


_LIGHT_RELOAD_ACTIVE = threading.Event()


def light_reload_iptv_simple(key: str = "useEpgGenreText", wait_sec: float = 20.0) -> bool:
    """Light PVR reload (nightly pattern): flip an instance setting and restore in background."""
    if not IN_KODI or xbmcaddon is None:
        return False
    if _LIGHT_RELOAD_ACTIVE.is_set():
        return True
    try:
        iptv = xbmcaddon.Addon(IPTV_SIMPLE_ID)
        if not hasattr(iptv, "supportsInstanceSettings") or not iptv.supportsInstanceSettings():
            return False
        pvr_dir = translate_path(f"special://profile/addon_data/{IPTV_SIMPLE_ID}")
        cfg_path = _find_ptvl_instance_xml(pvr_dir) if os.path.isdir(pvr_dir) else ""
        base = os.path.basename(cfg_path).replace("instance-settings-", "").replace(".xml", "")
        if not base.isdigit():
            return False
        inst_settings = iptv.getSettings(int(base))

        if hasattr(inst_settings, "getBool") and hasattr(inst_settings, "setBool"):
            orig_val: Any = bool(inst_settings.getBool(key))
            inst_settings.setBool(key, not orig_val)
            setter = inst_settings.setBool
        elif hasattr(inst_settings, "getString") and hasattr(inst_settings, "setString"):
            orig_str = str(inst_settings.getString(key) or "false")
            flipped = "false" if orig_str.lower() == "true" else "true"
            orig_val = orig_str
            inst_settings.setString(key, flipped)
            setter = inst_settings.setString
        else:
            return False

        _LIGHT_RELOAD_ACTIVE.set()
        delay = max(1.0, float(wait_sec))

        def _restore() -> None:
            try:
                get_monitor().waitForAbort(delay)
                setter(key, orig_val)
                KodiRPC.clear_cache()
            except Exception as exc:
                log(f"Light IPTV Simple restore error: {exc}", -1)
            finally:
                _LIGHT_RELOAD_ACTIVE.clear()

        threading.Thread(target=_restore, name="ptvl-light-pvr-reload", daemon=True).start()
        log(f"Triggered light IPTV Simple reload via {key} on instance {base} (restore in {delay:.0f}s)", -1)
        return True
    except Exception as exc:
        _LIGHT_RELOAD_ACTIVE.clear()
        log(f"Light IPTV Simple reload skipped: {exc}", -1)
    return False


def reload_iptv_simple(force_backend: bool = True) -> None:
    """Toggle pvr.iptvsimple with clean 3s teardown delay so Kodi re-reads M3U/EPG/Recordings."""
    if not IN_KODI:
        log("Triggered IPTV Simple reload", -1)
        return
    with _RELOAD_LOCK:
        if not force_backend and light_reload_iptv_simple():
            return
        if _is_kodi_playing():
            # Primary gate (in stone): never toggle pvr.iptvsimple enabled while playing.
            log("Skipped IPTV Simple backend reload while Kodi is playing", -1)
            return
        KodiRPC.call("Addons.SetAddonEnabled", {"addonid": IPTV_SIMPLE_ID, "enabled": False})
        time.sleep(3.0)
        KodiRPC.call("Addons.SetAddonEnabled", {"addonid": IPTV_SIMPLE_ID, "enabled": True})
        time.sleep(1.0)
        execute_builtin("StartPVRManager")
        KodiRPC.clear_cache()
        log("Triggered IPTV Simple backend reload", -1)


_PVR_ERR_RE = re.compile(r"<pvr\.iptvsimple>:.*(?:unable to connect|Unable to load|Failed|error)", re.I)
_PVR_GENRE_RE = re.compile(r"LoadGenres\s*-\s*Loaded\s+(\d+)\s+genres", re.I)


def scan_pvr_log_tail(max_tail_bytes: int = 65536) -> dict[str, Any]:
    """Read only the tail of kodi.log (<=64KB) for pvr.iptvsimple errors and genre count."""
    log_path = translate_path("special://logpath/kodi.log")
    if not os.path.isfile(log_path):
        return {"errors": [], "genres_loaded": None}
    try:
        size = os.path.getsize(log_path)
        with open(log_path, "rb") as fh:
            if size > max_tail_bytes:
                fh.seek(size - max_tail_bytes)
            tail = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return {"errors": [], "genres_loaded": None}

    errors: list[str] = []
    genres_loaded: int | None = None
    for line in tail.splitlines():
        if "pvr.iptvsimple" not in line:
            continue
        if _PVR_ERR_RE.search(line):
            errors.append(line[-180:].strip())
        gm = _PVR_GENRE_RE.search(line)
        if gm:
            genres_loaded = int(gm.group(1))
    return {"errors": errors[-5:], "genres_loaded": genres_loaded}


class PVRSyncMonitor:
    """Verifies Kodi PVR & EPG state against MemStore + HTTP proxy telemetry."""

    def __init__(self, reload_cooldown_sec: int = 120, defer_toast_cooldown_sec: int = 7200) -> None:
        self.reload_cooldown_sec = reload_cooldown_sec
        self.defer_toast_cooldown_sec = defer_toast_cooldown_sec
        self._last_reload_ts: float = 0.0
        self._last_defer_toast_ts: float = 0.0
        self.pending_epg_refresh: bool = False
        self.last_report: dict[str, Any] = {"state": "starting", "in_sync": False}

    def mark_deferred_refresh(self) -> None:
        """Record a pending EPG/PVR refresh and show a 2hr-cooldown toast while media plays."""
        self.pending_epg_refresh = True
        now = time.monotonic()
        if self._last_defer_toast_ts <= 0.0 or (now - self._last_defer_toast_ts) >= self.defer_toast_cooldown_sec:
            self._last_defer_toast_ts = now
            notify(
                ADDON_NAME,
                "EPG refresh is pending and will run after playback.",
                time_ms=4500,
            )

    def flush_pending_refresh(self) -> bool:
        """Run a deferred EPG/PVR reload once playback has stopped."""
        if not self.pending_epg_refresh:
            return False
        self.pending_epg_refresh = False
        self._last_reload_ts = time.monotonic()
        reload_iptv_simple()
        return True

    @staticmethod
    def get_kodi_pvr_state(store: MemStore) -> dict[str, Any]:
        if not IN_KODI:
            return {
                "has_tv": False,
                "kodi_channels": 0,
                "sample_epg_match": False,
                "kodi_now_title": "",
            }
        has_tv = get_info_bool("Pvr.HasTVChannels")
        has_radio = get_info_bool("Pvr.HasRadioChannels")
        tv_res = (
            KodiRPC.call(
                "PVR.GetChannels",
                {"channelgroupid": "alltv", "properties": ["channel", "channelnumber"], "limits": {"start": 0, "end": 500}},
            )
            if has_tv
            else {}
        )
        radio_res = (
            KodiRPC.call(
                "PVR.GetChannels",
                {"channelgroupid": "allradio", "properties": ["channel", "channelnumber"], "limits": {"start": 0, "end": 500}},
            )
            if has_radio
            else {}
        )
        tv_chans = tv_res.get("channels") or []
        radio_chans = radio_res.get("channels") or []
        pvr_chans = tv_chans + radio_chans
        sample_match = False
        kodi_now_title = ""

        if tv_chans:
            first_pvr = tv_chans[0]
            b_res = KodiRPC.call(
                "PVR.GetBroadcasts",
                {
                    "channelid": int(first_pvr["channelid"]),
                    "properties": ["title", "starttime", "endtime"],
                    "limits": {"start": 0, "end": 3},
                },
            )
            bcasts = b_res.get("broadcasts") or []
            if bcasts:
                kodi_now_title = str(bcasts[0].get("title", ""))
                # Match against MemStore channel by name or number
                f_name = str(first_pvr.get("label") or first_pvr.get("channel") or "").lower()
                for cfg in store.list_channels(enabled_only=True):
                    if cfg.name.lower() == f_name or int(cfg.number) == int(first_pvr.get("channelnumber", -1)):
                        np = store.get_now_playing(cfg.id)
                        if np and np.get("title") and np["title"].lower() == kodi_now_title.lower():
                            sample_match = True
                        break

        return {
            "has_tv": has_tv,
            "kodi_channels": len(pvr_chans),
            "sample_epg_match": sample_match,
            "kodi_now_title": kodi_now_title,
        }

    def evaluate(
        self,
        store: MemStore,
        telemetry: dict[str, Any],
        base_url: str,
        kodi_state: dict[str, Any] | None = None,
        log_scan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Compare MemStore + proxy ETag telemetry + Kodi PVR state."""
        enabled = [
            c
            for c in store.list_channels(enabled_only=True)
            if not c.rules.get("hide_channel") and not c.rules.get("exclude_from_m3u") and not c.rules.get("media_vod")
        ]
        expected_count = len(enabled)

        _, cur_m3u_etag = store.get_m3u(base_url=base_url)
        _, cur_xml_etag = store.get_xmltv(base_url=base_url)
        m3u_etag_match = bool(telemetry.get("m3u_last_etag")) and telemetry.get("m3u_last_etag") == cur_m3u_etag
        xml_etag_match = bool(telemetry.get("xmltv_last_etag")) and telemetry.get("xmltv_last_etag") == cur_xml_etag

        kstate = kodi_state if kodi_state is not None else self.get_kodi_pvr_state(store)
        lscan = log_scan if log_scan is not None else scan_pvr_log_tail()
        errs = lscan.get("errors") or []

        if expected_count == 0 and kstate.get("has_tv"):
            state = "stale_pvr"
            in_sync = False
        elif expected_count == 0:
            state = "empty"
            in_sync = True
        elif errs and not m3u_etag_match and kstate.get("kodi_channels", 0) == 0:
            state = "connection_error"
            in_sync = False
        elif IN_KODI and kstate["kodi_channels"] < expected_count and (not m3u_etag_match or kstate["kodi_channels"] == 0):
            state = "m3u_mismatch"
            in_sync = False
        elif not xml_etag_match:
            state = "epg_pending"
            in_sync = False
        elif IN_KODI and kstate["kodi_channels"] > 0 and not kstate["kodi_now_title"]:
            state = "epg_pending"
            in_sync = False
        else:
            state = "synced"
            in_sync = True

        report = {
            "state": state,
            "in_sync": in_sync,
            "store_channels": expected_count,
            "kodi_channels": kstate.get("kodi_channels", 0),
            "m3u_etag_match": m3u_etag_match,
            "xmltv_etag_match": xml_etag_match,
            "sample_epg_match": kstate.get("sample_epg_match", False),
            "m3u_last_fetch": telemetry.get("m3u_last_fetch", 0),
            "xmltv_last_fetch": telemetry.get("xmltv_last_fetch", 0),
            "genres_loaded": lscan.get("genres_loaded"),
            "recent_errors": errs,
            "checked_at": int(time.time()),
        }
        self.last_report = report
        return report

    def reconcile(
        self,
        store: MemStore,
        telemetry: dict[str, Any],
        base_url: str,
        auto_reload: bool = True,
    ) -> dict[str, Any]:
        """Evaluate sync and trigger cooldown-guarded IPTV Simple reload if out of sync."""
        report = self.evaluate(store, telemetry, base_url)
        if not auto_reload or report["in_sync"]:
            return report

        is_playing = _is_kodi_playing()
        state = report["state"]
        now = time.monotonic()

        if state in ("stale_pvr", "m3u_mismatch", "connection_error"):
            # Primary gate: never toggle addon enabled while media is playing.
            if is_playing:
                self.mark_deferred_refresh()
                return report
            if (now - self._last_reload_ts) >= self.reload_cooldown_sec:
                self._last_reload_ts = now
                log(f"PVRSyncMonitor triggering reload (state={state}, kodi={report['kodi_channels']}, store={report['store_channels']})")
                reload_iptv_simple(force_backend=True)
        elif state == "epg_pending":
            # Secondary gate: Kodi's epg.preventupdateswhileplayingtv gates non-disruptive EPG refreshes.
            if is_playing and is_epg_prevent_updates_while_playing():
                self.mark_deferred_refresh()
                return report
            if (now - self._last_reload_ts) >= self.reload_cooldown_sec:
                self._last_reload_ts = now
                log(f"PVRSyncMonitor triggering light EPG reload (state={state}, playing={is_playing})")
                reload_iptv_simple(force_backend=False)
        return report
