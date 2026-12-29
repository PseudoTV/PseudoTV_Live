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

"""Multiroom LAN Discovery, Direct Proxy M3U/XMLTV/Genre Sharing, & SSE Follower for PseudoTV Live.

Architecture:
- Primary MEM Server exposes /pseudotv.m3u, /pseudotv.xml, /genres.xml, /logos/*, /now/*,
  /upnext/*, and /events directly from RAM on 0.0.0.0:<TCP_PORT>.
- Client Kodi boxes link directly to http://<PRIMARY_IP>:<PORT> — pointing their local
  pvr.iptvsimple at the primary proxy URLs and subscribing to /events (SSE) for live
  updates, with ZERO local channel building or XMLTV parsing!
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import timezone
from typing import Any

if not __package__:
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from resources.lib.constants import (
        DEFAULT_PROXY_PORT,
        DISCOVERY_MAGIC,
        DISCOVERY_PORT,
        GENREFLE,
        M3UFLE,
        XMLTVFLE,
    )
    from resources.lib.iptv_simple import configure_iptv_simple, reload_iptv_simple
    from resources.lib.kodi_compat import (
        IN_KODI,
        detect_friendly_name,
        detect_lan_ip,
        get_property,
        get_setting,
        get_setting_bool,
        log,
        notify,
        set_property,
        set_setting,
        translate_path,
    )
    from resources.lib.mem_store import ChannelConfig, MemStore, _is_low_ram_soc
else:
    from .constants import (
        DEFAULT_PROXY_PORT,
        DISCOVERY_MAGIC,
        DISCOVERY_PORT,
        GENREFLE,
        M3UFLE,
        XMLTVFLE,
    )
    from .iptv_simple import configure_iptv_simple, reload_iptv_simple
    from .kodi_compat import (
        IN_KODI,
        detect_friendly_name,
        detect_lan_ip,
        get_property,
        get_setting,
        get_setting_bool,
        log,
        notify,
        set_property,
        set_setting,
        translate_path,
    )
    from .mem_store import ChannelConfig, MemStore, _is_low_ram_soc

try:
    import xbmcgui
except ImportError:
    xbmcgui = None


def publish_remote_feed_settings(
    base_lan_url: str,
    status_label: str = "Online",
    instance_name: str = "",
) -> None:
    """Populate settings.xml Remote_NAME, Remote_Status, Remote_M3U, Remote_XMLTV, Remote_GENRE."""
    base = base_lan_url.rstrip("/")
    name = detect_friendly_name(instance_name)
    set_setting("Remote_NAME", name)
    set_setting("Remote_Status", f"{status_label} ({base})")
    set_setting("Remote_M3U", f"{base}/{M3UFLE}")
    set_setting("Remote_XMLTV", f"{base}/{XMLTVFLE}")
    set_setting("Remote_GENRE", f"{base}/{GENREFLE}")


_NETWORK_PROTOCOLS = ("smb://", "nfs://", "http://", "https://", "ftp://", "ftps://", "upnp://", "dav://", "davs://", "ssh://", "sftp://")
_LOCAL_PROFILE_CACHE: dict[str, Any] | None = None


def get_local_library_profile(force: bool = False) -> dict[str, Any]:
    """Inspect Kodi advancedsettings.xml (MySQL/MariaDB) and sources.xml (network paths)."""
    global _LOCAL_PROFILE_CACHE
    if _LOCAL_PROFILE_CACHE is not None and not force:
        return _LOCAL_PROFILE_CACHE

    central_db = False
    mysql_host = ""
    protocols: set[str] = set()
    adv_path = translate_path("special://profile/advancedsettings.xml")
    if adv_path and os.path.isfile(adv_path):
        try:
            root = ET.parse(adv_path).getroot()
            vdb = root.find("videodatabase")
            if vdb is not None:
                db_type = (vdb.findtext("type") or "").strip().lower()
                db_host = (vdb.findtext("host") or "").strip().lower()
                if db_type in ("mysql", "mariadb") and db_host:
                    central_db = True
                    mysql_host = db_host
            for to_el in root.findall(".//pathsubstitution/substitute/to"):
                raw_to = (to_el.text or "").strip().lower()
                for proto in _NETWORK_PROTOCOLS:
                    if raw_to.startswith(proto):
                        protocols.add(proto.rstrip(":/"))
                        break
        except Exception:
            pass

    src_path = translate_path("special://profile/sources.xml")
    if src_path and os.path.isfile(src_path):
        try:
            root = ET.parse(src_path).getroot()
            for p_el in root.iter("path"):
                raw = (p_el.text or "").strip().lower()
                for proto in _NETWORK_PROTOCOLS:
                    if raw.startswith(proto):
                        protocols.add(proto.rstrip(":/"))
                        break
        except Exception:
            pass

    prof = {
        "central_db": central_db,
        "mysql_host": mysql_host,
        "has_network_sources": bool(protocols),
        "net_protocols": sorted(protocols),
    }
    _LOCAL_PROFILE_CACHE = prof
    return prof


def _get_kv_ts(db: Any, key: str) -> int:
    if db is None or not hasattr(db, "get_kv"):
        return 0
    try:
        return int(db.get_kv(key, 0) or 0)
    except Exception:
        return 0


def _set_kv_ts(db: Any, key: str, ts: int | None = None) -> int:
    cur = _get_kv_ts(db, key)
    val = int(ts) if ts is not None else max(int(time.time()), cur + 1)
    if db is not None and hasattr(db, "set_kv") and val > 0:
        try:
            db.set_kv(key, val)
        except Exception:
            pass
    return val


def get_lineup_updated_at(db: Any) -> int:
    """Return local channel lineup revision timestamp (epoch seconds) from MemDatabase."""
    return _get_kv_ts(db, "lineup_updated_at")


def set_lineup_updated_at(db: Any, ts: int | None = None) -> int:
    """Persist channel lineup revision timestamp in MemDatabase and return it."""
    return _set_kv_ts(db, "lineup_updated_at", ts)


def get_seasonal_updated_at(db: Any) -> int:
    """Return local custom seasonal revision timestamp (epoch seconds) from MemDatabase."""
    return _get_kv_ts(db, "seasonal_updated_at")


def set_seasonal_updated_at(db: Any, ts: int | None = None) -> int:
    """Persist custom seasonal revision timestamp in MemDatabase and return it."""
    return _set_kv_ts(db, "seasonal_updated_at", ts)


def get_fillers_updated_at(db: Any) -> int:
    """Return local custom fillers revision timestamp (epoch seconds) from MemDatabase."""
    return _get_kv_ts(db, "fillers_updated_at")


def set_fillers_updated_at(db: Any, ts: int | None = None) -> int:
    """Persist custom fillers revision timestamp in MemDatabase and return it."""
    return _set_kv_ts(db, "fillers_updated_at", ts)


def get_ledger_updated_at(db: Any) -> int:
    """Return local play_ledger revision timestamp (epoch seconds) from MemDatabase."""
    return _get_kv_ts(db, "ledger_updated_at")


def set_ledger_updated_at(db: Any, ts: int | None = None) -> int:
    """Persist play_ledger revision timestamp in MemDatabase and return it."""
    return _set_kv_ts(db, "ledger_updated_at", ts)


def get_channel_sync_meta(db: Any) -> dict[str, dict[str, int]]:
    """Return per-channel updated_at and deletion tombstone maps from MemDatabase."""
    if db is None or not hasattr(db, "get_kv"):
        return {"ch_ts": {}, "tombstones": {}}
    try:
        raw = db.get_kv("lineup_sync_meta", {})
        if isinstance(raw, dict):
            return {
                "ch_ts": {str(k): int(v) for k, v in (raw.get("ch_ts") or {}).items()},
                "tombstones": {str(k): int(v) for k, v in (raw.get("tombstones") or {}).items()},
            }
    except Exception:
        pass
    return {"ch_ts": {}, "tombstones": {}}


def record_channel_sync_op(db: Any, cids: list[str], deleted: bool = False, ts: int | None = None) -> dict[str, dict[str, int]]:
    """Record per-channel upsert or deletion tombstone timestamp for CRDT lineup merging."""
    meta = get_channel_sync_meta(db)
    val = int(ts) if ts is not None else int(time.time())
    for cid in cids:
        k = str(cid or "").strip()
        if not k:
            continue
        if deleted:
            prev = max(meta["tombstones"].get(k, 0), meta["ch_ts"].get(k, 0))
            meta["tombstones"][k] = max(val, prev + 1) if ts is None else val
            meta["ch_ts"].pop(k, None)
        else:
            prev = max(meta["ch_ts"].get(k, 0), meta["tombstones"].get(k, 0))
            meta["ch_ts"][k] = max(val, prev + 1) if ts is None else val
            meta["tombstones"].pop(k, None)
    if db is not None and hasattr(db, "set_kv"):
        try:
            db.set_kv("lineup_sync_meta", meta)
        except Exception:
            pass
    return meta


def merge_lineup_crdt(
    store: MemStore,
    db: Any,
    incoming_chs: list[dict[str, Any]],
    incoming_ch_ts: dict[str, int] | None = None,
    incoming_tombstones: dict[str, int] | None = None,
    force_replace: bool = False,
    deletes: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Merge peer channels into store per channel ID using timestamps & tombstones."""
    meta = get_channel_sync_meta(db)
    local_ch_ts = meta["ch_ts"]
    local_tombs = meta["tombstones"]
    in_ts_map = {str(k): int(v) for k, v in (incoming_ch_ts or {}).items()}
    in_tomb_map = {str(k): int(v) for k, v in (incoming_tombstones or {}).items()}
    updated_ids: list[str] = []
    deleted_ids: list[str] = []

    if force_replace:
        in_ids = {str(c.get("id") or "") for c in incoming_chs if c.get("id")}
        to_del = list(deletes or [lc.id for lc in store.list_channels() if lc.id and lc.id not in in_ids])
        for cid in to_del:
            if store.remove_channel(cid):
                deleted_ids.append(cid)
        if deleted_ids:
            record_channel_sync_op(db, deleted_ids, deleted=True)
        for item in incoming_chs:
            cfg = ChannelConfig.from_dict(item)
            store.upsert_channel(cfg, mark_dirty=True)
            updated_ids.append(cfg.id)
            record_channel_sync_op(db, [cfg.id], deleted=False, ts=in_ts_map.get(cfg.id))
        return updated_ids, deleted_ids

    # CRDT merge: apply incoming tombstones newer than local channel timestamp
    for cid, d_ts in in_tomb_map.items():
        if d_ts > local_ch_ts.get(cid, 0) and d_ts > local_tombs.get(cid, 0):
            if store.remove_channel(cid):
                deleted_ids.append(cid)
            record_channel_sync_op(db, [cid], deleted=True, ts=d_ts)

    local_ids = {lc.id for lc in store.list_channels() if lc.id}
    for item in incoming_chs:
        cfg = ChannelConfig.from_dict(item)
        cid = cfg.id
        if not cid:
            continue
        r_ts = in_ts_map.get(cid, 0)
        if local_tombs.get(cid, 0) > r_ts:
            continue
        if cid not in local_ids or r_ts >= local_ch_ts.get(cid, 0):
            store.upsert_channel(cfg, mark_dirty=True)
            updated_ids.append(cid)
            record_channel_sync_op(db, [cid], deleted=False, ts=r_ts or None)
    return updated_ids, deleted_ids


def probe_peer_details(peer: dict[str, Any], timeout_sec: float = 1.0) -> tuple[str, str, dict[str, Any] | None]:
    """Return ('online'|'offline'|'error', detail, peer_stats_or_None) for a peer instance."""
    url = str(peer.get("url") or "").strip().rstrip("/")
    if not url:
        return "error", "Missing peer URL", None
    try:
        with urllib.request.urlopen(f"{url}/api/status", timeout=timeout_sec) as resp:
            if getattr(resp, "status", 200) >= 400:
                return "error", f"HTTP {resp.status}", None
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and ("memory" in data or "uptime_sec" in data or data.get("ok") is not False):
                mem = data.get("memory") or {}
                sys_i = data.get("system") or {}
                pvr = data.get("pvr_sync") or {}
                ch_tot = int(mem.get("channels") or 0)
                vod_ch = int(mem.get("vod_channels") or 0)
                live_ch = int(mem.get("live_channels") if mem.get("live_channels") is not None else max(0, ch_tot - vod_ch))
                stats = {
                    "channels": ch_tot,
                    "live_channels": live_ch,
                    "vod_channels": vod_ch,
                    "recordings": int(mem.get("recordings") or 0),
                    "timers": int(mem.get("timers") or 0),
                    "programmes": int(mem.get("programmes") or 0),
                    "ram_kb": round(float(mem.get("total_payload_bytes") or 0) / 1024.0, 1),
                    "db_kb": round(float(sys_i.get("db_bytes") or 0) / 1024.0, 1),
                    "uptime_min": int((data.get("uptime_sec") or 0) // 60),
                    "pvr_state": str(pvr.get("state") or "unknown"),
                    "kodi_channels": int(pvr.get("kodi_channels") or 0),
                    "multiroom_client": bool(data.get("multiroom_client")),
                    "peer_lineup_sync": bool(data.get("peer_lineup_sync")),
                    "lineup_updated_at": int(data.get("lineup_updated_at") or 0),
                    "seasonal_updated_at": int(data.get("seasonal_updated_at") or 0),
                    "fillers_updated_at": int(data.get("fillers_updated_at") or 0),
                    "ledger_updated_at": int(data.get("ledger_updated_at") or 0),
                    "hostname": str(sys_i.get("hostname") or ""),
                    "friendly_name": str(sys_i.get("friendly_name") or ""),
                }
                return "online", "Online", stats
            return "error", "Unexpected status payload", None
    except urllib.error.HTTPError as exc:
        return "error", f"HTTP {exc.code}", None
    except Exception as exc:
        last_seen = int(peer.get("last_seen") or 0)
        if last_seen > 0:
            return "offline", "Offline", None
        return "error", f"Unreachable ({exc})", None


def probe_peer_status(peer: dict[str, Any], timeout_sec: float = 1.0) -> tuple[str, str]:
    """Return ('online'|'offline'|'error', detail) for a peer instance."""
    st, det, _stats = probe_peer_details(peer, timeout_sec=timeout_sec)
    return st, det


def is_peer_share_verified(peer: dict[str, Any]) -> tuple[bool, str]:
    """Verify local + peer both use the same central Kodi MySQL DB (and network sources)."""
    local = get_local_library_profile()
    if not local["central_db"]:
        return False, "local_no_mysql_db"
    if not peer.get("central_db"):
        return False, "peer_no_mysql_db"
    p_host = str(peer.get("mysql_host") or "").strip().lower()
    if p_host and local["mysql_host"] and p_host != local["mysql_host"]:
        return False, "mysql_host_mismatch"
    if not (p_host and local["mysql_host"] and p_host == local["mysql_host"]):
        if not local["has_network_sources"]:
            return False, "local_no_network_sources"
        if not peer.get("has_network_sources"):
            return False, "peer_no_network_sources"
    return True, "verified"


class MultiroomSync:
    """UDP LAN peer discovery + Direct Proxy client linking + SSE event follower."""

    def __init__(
        self,
        proxy_port: int,
        instance_name: str = "",
        db: Any = None,
        on_lineup_pull: Callable[[str], None] | None = None,
    ) -> None:
        self.proxy_port = proxy_port
        self.instance_name = detect_friendly_name(instance_name)
        self.db = db
        self.on_lineup_pull = on_lineup_pull
        self._lineup_pull_seen: dict[str, int] = {}
        self._seasonal_pull_seen: dict[str, int] = {}
        self._seasonal_push_seen: dict[str, int] = {}
        self._fillers_pull_seen: dict[str, int] = {}
        self._fillers_push_seen: dict[str, int] = {}
        self._ledger_pull_seen: dict[str, int] = {}
        self._ledger_push_seen: dict[str, int] = {}
        self.filler_pool: Any = None
        self.peers: dict[str, dict[str, Any]] = {}
        self._known_peer_names: dict[str, str] = {}
        self._peer_states: dict[str, str] = {}
        self._peer_toast_ts: dict[str, float] = {}
        self.peer_toast_cooldown_sec: float = 300.0
        self._peer_feed_cache: dict[str, tuple[float, str]] = {}
        self._peer_dead_until: dict[str, float] = {}
        self._peer_now_mem: dict[str, tuple[int, str]] = {}
        self._merged_cache: dict[str, tuple[str, bytes]] = {}
        self._peer_sync_ts: dict[str, float] = {}
        self._syncing_peers: set[str] = set()
        self._sync_lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._sse_stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._sse_thread: threading.Thread | None = None

    def _notify_peer_state(self, peer_url: str, peer_name: str, new_state: str, peer_ip: str = "") -> bool:
        """Emit a cooldown-guarded Kodi toast with colored dot, friendly name, and IP on line 2."""
        if self._peer_states.get(peer_url) == new_state:
            return False
        self._peer_states[peer_url] = new_state
        now_m = time.monotonic()
        last = self._peer_toast_ts.get(peer_url, -1e9)
        if (now_m - last) < self.peer_toast_cooldown_sec:
            return False
        self._peer_toast_ts[peer_url] = now_m
        ip_line = (peer_ip or peer_url.split("://")[-1].split(":")[0].split("/")[0]).strip()
        fname = (peer_name or "").strip()
        if not fname or fname == peer_url:
            fname = self._known_peer_names.get(peer_url) or ip_line
        lvl = "success" if new_state == "online" else ("error" if new_state == "offline" else "unknown")
        notify("PseudoTV Live", f"{fname} {new_state}", time_ms=4000, level=lvl)
        return True

    def check_stale_peers(self, stale_sec: float = 60.0, prune_after_sec: float = 1800.0) -> None:
        """Mark peers offline if beacons stop, and prune peers offline longer than prune_after_sec."""
        now_epoch = int(time.time())
        for purl, rec in list(self.peers.items()):
            last_seen = int(rec.get("last_seen") or 0)
            age = now_epoch - last_seen
            if age <= stale_sec:
                continue
            if self._peer_states.get(purl) == "online":
                st, _det = probe_peer_status(rec, timeout_sec=1.0)
                if st == "online":
                    rec["last_seen"] = now_epoch
                    continue
                self._notify_peer_state(purl, str(rec.get("name") or purl), "offline", peer_ip=str(rec.get("ip") or ""))
            if prune_after_sec > 0 and last_seen > 0 and age > prune_after_sec:
                self.peers.pop(purl, None)
                self._peer_states.pop(purl, None)

    def start_beacon(self) -> None:
        if self._thread is not None:
            return
        self._stop_evt.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="ptvl-multiroom", daemon=True
        )
        self._thread.start()

    def stop_sse_follower(self) -> None:
        """Stop only the SSE follower thread without stopping the UDP discovery beacon."""
        self._sse_stop_evt.set()
        t = self._sse_thread
        self._sse_thread = None
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.2)

    def start_sse_follower(
        self,
        peer_url: str,
        on_remote_update: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        """Subscribe to primary server's /events SSE stream to auto-reload PVR on changes."""
        if self._sse_thread is not None:
            self.stop_sse_follower()
        self._sse_stop_evt = threading.Event()
        stop_evt = self._sse_stop_evt

        def _follow() -> None:
            events_url = f"{peer_url.rstrip('/')}/events"
            while not self._stop_evt.is_set() and not stop_evt.is_set():
                try:
                    with urllib.request.urlopen(events_url, timeout=5) as resp:
                        try:
                            raw_sock = getattr(getattr(resp, "fp", None), "raw", None)
                            if raw_sock is not None and hasattr(raw_sock, "_sock") and raw_sock._sock is not None:
                                raw_sock._sock.settimeout(2.0)
                        except Exception:
                            pass
                        while not self._stop_evt.is_set() and not stop_evt.is_set():
                            try:
                                raw_line = resp.readline()
                            except (socket.timeout, TimeoutError):
                                continue
                            if not raw_line:
                                break
                            line = raw_line.decode("utf-8", errors="replace").strip()
                            if line.startswith("data:"):
                                ev = json.loads(line[5:].strip())
                                ev_type = ev.get("type", "")
                                if ev_type in (
                                    "batch_updated",
                                    "channel_updated",
                                    "channel_deleted",
                                    "rebuilt",
                                    "autotuned",
                                    "recording_added",
                                    "recording_deleted",
                                    "seasonal_updated",
                                ):
                                    if on_remote_update:
                                        on_remote_update(ev)
                except Exception:
                    if self._stop_evt.wait(10.0) or stop_evt.is_set():
                        break

        self._sse_thread = threading.Thread(
            target=_follow, name="ptvl-multiroom-sse", daemon=True
        )
        self._sse_thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        self._sse_stop_evt.set()
        t_udp = self._thread
        t_sse = self._sse_thread
        self._thread = None
        self._sse_thread = None
        for t in (t_udp, t_sse):
            if t is not None and t.is_alive() and t is not threading.current_thread():
                t.join(timeout=1.5)

    def list_peers(self) -> list[dict[str, Any]]:
        return sorted(self.peers.values(), key=lambda p: p.get("name", ""))

    def _run_loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(1.0)
        try:
            sock.bind(("", DISCOVERY_PORT))
        except OSError as exc:
            log(f"Multiroom UDP bind failed: {exc}", 1)
            sock.close()
            return

        my_ip = detect_lan_ip()
        last_bcast = 0.0
        local_prof = get_local_library_profile()

        while not self._stop_evt.is_set():
            if not get_setting_bool("Enable_ZeroConf", True):
                if self.peers:
                    self.peers.clear()
                self._stop_evt.wait(1.0)
                continue
            now = time.time()
            if now - last_bcast >= 15.0:
                payload = json.dumps(
                    {
                        "magic": DISCOVERY_MAGIC.decode("ascii"),
                        "name": self.instance_name,
                        "host": my_ip,
                        "port": self.proxy_port,
                        "central_db": local_prof["central_db"],
                        "mysql_host": local_prof["mysql_host"],
                        "has_network_sources": local_prof["has_network_sources"],
                        "peer_lineup_sync": get_setting_bool("Enable_Peer_Lineup_Sync", False),
                        "lineup_updated_at": get_lineup_updated_at(self.db),
                        "seasonal_updated_at": get_seasonal_updated_at(self.db),
                        "fillers_updated_at": get_fillers_updated_at(self.db),
                        "ledger_updated_at": get_ledger_updated_at(self.db),
                    }
                ).encode("utf-8")
                try:
                    sock.sendto(payload, ("255.255.255.255", DISCOVERY_PORT))
                except OSError:
                    pass
                last_bcast = now

            try:
                data, addr = sock.recvfrom(1024)
                info = json.loads(data.decode("utf-8"))
                if info.get("magic") == DISCOVERY_MAGIC.decode("ascii"):
                    p_ip = str(info.get("host") or addr[0])
                    p_port = int(info["port"])
                    if p_ip == my_ip and p_port == self.proxy_port:
                        continue
                    peer_url = f"http://{p_ip}:{p_port}"
                    peer_rec = {
                        "name": str(info.get("name", p_ip)),
                        "ip": p_ip,
                        "port": p_port,
                        "url": peer_url,
                        "m3u": f"{peer_url}/{M3UFLE}",
                        "xmltv": f"{peer_url}/{XMLTVFLE}",
                        "genres": f"{peer_url}/{GENREFLE}",
                        "central_db": bool(info.get("central_db")),
                        "mysql_host": str(info.get("mysql_host") or ""),
                        "has_network_sources": bool(info.get("has_network_sources")),
                        "peer_lineup_sync": bool(info.get("peer_lineup_sync")),
                        "lineup_updated_at": int(info.get("lineup_updated_at") or 0),
                        "seasonal_updated_at": int(info.get("seasonal_updated_at") or 0),
                        "fillers_updated_at": int(info.get("fillers_updated_at") or 0),
                        "ledger_updated_at": int(info.get("ledger_updated_at") or 0),
                        "last_seen": int(now),
                    }
                    self.peers[peer_url] = peer_rec
                    self._peer_dead_until.pop(peer_url, None)
                    if peer_rec["name"] and peer_rec["name"] != peer_url:
                        self._known_peer_names[peer_url] = peer_rec["name"]
                    self._notify_peer_state(peer_url, peer_rec["name"], "online", peer_ip=p_ip)
                    self._maybe_schedule_peer_sync(peer_rec)
                    p_rev = int(peer_rec.get("lineup_updated_at") or 0)
                    if (
                        self.on_lineup_pull is not None
                        and peer_rec.get("peer_lineup_sync")
                        and get_setting_bool("Enable_Peer_Lineup_Sync", False)
                        and not get_setting_bool("Enable_Client", False)
                        and self.is_peer_enabled_for_lineup(peer_url)
                        and p_rev > get_lineup_updated_at(self.db)
                        and p_rev > self._lineup_pull_seen.get(peer_url, 0)
                    ):
                        self._lineup_pull_seen[peer_url] = p_rev
                        threading.Thread(
                            target=self.on_lineup_pull,
                            args=(peer_url,),
                            name="ptvl-lineup-pull",
                            daemon=True,
                        ).start()
                    s_rev = int(peer_rec.get("seasonal_updated_at") or 0)
                    local_s_rev = get_seasonal_updated_at(self.db)
                    if self.db is not None and s_rev > local_s_rev and s_rev > self._seasonal_pull_seen.get(peer_url, 0):
                        self._seasonal_pull_seen[peer_url] = s_rev
                        threading.Thread(
                            target=MultiroomSync.sync_seasonal_from_peer,
                            args=(peer_url, self.db),
                            name="ptvl-seasonal-pull",
                            daemon=True,
                        ).start()
                    elif (
                        self.db is not None
                        and local_s_rev > s_rev
                        and local_s_rev > self._seasonal_push_seen.get(peer_url, 0)
                        and hasattr(self.db, "get_custom_seasons")
                    ):
                        self._seasonal_push_seen[peer_url] = local_s_rev
                        MultiroomSync.push_seasonal_to_peers(
                            [peer_rec],
                            self.db.get_custom_seasons(),
                            updated_at=local_s_rev,
                        )
                    f_rev = int(peer_rec.get("fillers_updated_at") or 0)
                    local_f_rev = get_fillers_updated_at(self.db)
                    if self.db is not None and f_rev > local_f_rev and f_rev > self._fillers_pull_seen.get(peer_url, 0):
                        self._fillers_pull_seen[peer_url] = f_rev
                        threading.Thread(
                            target=MultiroomSync.sync_fillers_from_peer,
                            args=(peer_url, self.db, self.filler_pool),
                            name="ptvl-fillers-pull",
                            daemon=True,
                        ).start()
                    elif (
                        self.db is not None
                        and local_f_rev > f_rev
                        and local_f_rev > self._fillers_push_seen.get(peer_url, 0)
                        and hasattr(self.db, "get_kv")
                    ):
                        self._fillers_push_seen[peer_url] = local_f_rev
                        from .fillers import get_custom_fillers

                        MultiroomSync.push_fillers_to_peers(
                            [peer_rec],
                            get_custom_fillers(self.db),
                            updated_at=local_f_rev,
                        )
                    l_rev = int(peer_rec.get("ledger_updated_at") or 0)
                    local_l_rev = get_ledger_updated_at(self.db)
                    if (
                        self.db is not None
                        and peer_rec.get("peer_lineup_sync")
                        and get_setting_bool("Enable_Peer_Lineup_Sync", False)
                        and l_rev > local_l_rev
                        and l_rev > self._ledger_pull_seen.get(peer_url, 0)
                    ):
                        self._ledger_pull_seen[peer_url] = l_rev
                        threading.Thread(
                            target=MultiroomSync.sync_ledger_from_peer,
                            args=(peer_url, self.db),
                            name="ptvl-ledger-pull",
                            daemon=True,
                        ).start()
                    elif (
                        self.db is not None
                        and peer_rec.get("peer_lineup_sync")
                        and get_setting_bool("Enable_Peer_Lineup_Sync", False)
                        and local_l_rev > l_rev
                        and local_l_rev > self._ledger_push_seen.get(peer_url, 0)
                        and hasattr(self.db, "dump_bookmarks")
                    ):
                        self._ledger_push_seen[peer_url] = local_l_rev
                        MultiroomSync.push_ledger_to_peers(
                            [peer_rec],
                            self.db.dump_bookmarks(),
                            updated_at=local_l_rev,
                        )
            except (TimeoutError, ValueError, KeyError, OSError):
                pass
            if (now - getattr(self, "_last_stale_chk", 0.0)) >= 20.0:
                self._last_stale_chk = now
                self.check_stale_peers()

        sock.close()

    @staticmethod
    def discover_once(timeout_sec: float = 2.0) -> list[dict[str, Any]]:
        """Query running local proxy for live LAN peers, falling back to UDP scan."""
        found: dict[str, dict[str, Any]] = {}
        my_ip = detect_lan_ip()
        my_port_s = get_property("proxy_port")
        my_port = int(my_port_s) if my_port_s.isdigit() else DEFAULT_PROXY_PORT

        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{my_port}/api/peers?probe=0", timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                for p in data.get("peers", []):
                    if p.get("url"):
                        found[p["url"]] = p
                return list(found.values())
        except Exception:
            pass

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(0.5)
        try:
            sock.bind(("", DISCOVERY_PORT))
            deadline = time.monotonic() + timeout_sec
            while time.monotonic() < deadline:
                try:
                    data, addr = sock.recvfrom(1024)
                    info = json.loads(data.decode("utf-8"))
                    if info.get("magic") == DISCOVERY_MAGIC.decode("ascii"):
                        p_ip = str(info.get("host") or addr[0])
                        p_port = int(info["port"])
                        if p_ip == my_ip and p_port == my_port:
                            continue
                        peer_url = f"http://{p_ip}:{p_port}"
                        found[peer_url] = {
                            "name": str(info.get("name", p_ip)),
                            "url": peer_url,
                            "m3u": f"{peer_url}/{M3UFLE}",
                            "xmltv": f"{peer_url}/{XMLTVFLE}",
                            "genres": f"{peer_url}/{GENREFLE}",
                        }
                except (TimeoutError, ValueError, KeyError, OSError):
                    continue
        except OSError:
            pass
        finally:
            sock.close()
        return list(found.values())

    @staticmethod
    def link_client_to_peer(peer_url: str, peer_name: str = "Remote Server") -> bool:
        """Point local IPTV Simple & Playback directly at a primary MEM peer's RAM proxy."""
        clean_url = peer_url.strip().rstrip("/")
        set_setting("Enable_Client", True)
        set_setting("Remote_Server_URL", clean_url)
        set_setting("Select_server", f"{peer_name} ({clean_url})")
        set_property("remote_server_url", clean_url)
        publish_remote_feed_settings(clean_url, status_label=f"Client -> {peer_name}")
        changed = configure_iptv_simple(clean_url)
        reload_iptv_simple()
        log(f"Multiroom linked directly to primary proxy: {clean_url}")
        return changed

    @staticmethod
    def unlink_client_to_local(local_port: int) -> None:
        """Switch back from Multiroom client mode to standalone local 127.0.0.1 MEM proxy."""
        local_url = f"http://127.0.0.1:{local_port}"
        lan_url = f"http://{detect_lan_ip()}:{local_port}"
        set_setting("Enable_Client", False)
        set_setting("Remote_Server_URL", "")
        set_setting("Select_server", "Local Standalone")
        set_property("remote_server_url", "")
        publish_remote_feed_settings(lan_url, status_label="Standalone Host")
        configure_iptv_simple(local_url)
        reload_iptv_simple()

    @staticmethod
    def pull_from_peer(peer_url: str, store: MemStore) -> int:
        """Clone channel definitions from a primary MEM peer via /api/export."""
        url = f"{peer_url.rstrip('/')}/api/export"
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        count = 0
        for item in data.get("channels", []):
            store.upsert_channel(ChannelConfig.from_dict(item), mark_dirty=True)
            count += 1
        return count

    @staticmethod
    def sync_seasonal_from_peer(peer_url: str, db: Any) -> int:
        """Pull custom_seasons from a peer and CRDT-merge per date_key into local MemDatabase."""
        if db is None or not peer_url:
            return 0
        try:
            from .seasonal import get_raw_custom_seasons, merge_custom_seasons

            url = f"{peer_url.rstrip('/')}/api/seasonal/custom"
            with urllib.request.urlopen(url, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            incoming = data.get("raw_custom_seasons") or data.get("custom_seasons")
            peer_ts = int(data.get("seasonal_updated_at") or 0)
            if isinstance(incoming, dict):
                merged, changed = merge_custom_seasons(get_raw_custom_seasons(db), incoming, fallback_ts=peer_ts)
                if changed:
                    db.save_custom_seasons(merged)
                if peer_ts > get_seasonal_updated_at(db):
                    set_seasonal_updated_at(db, peer_ts)
                return len(merged)
        except Exception as exc:
            log(f"Seasonal peer sync failed ({peer_url}): {exc}", -1)
        return 0

    @staticmethod
    def push_seasonal_to_peers(
        peers: list[dict[str, Any]],
        custom_seasons: dict[str, Any],
        updated_at: int = 0,
    ) -> None:
        """Best-effort async push of custom_seasons to enabled LAN peers."""
        if not peers:
            return
        body = json.dumps(
            {
                "custom_seasons": custom_seasons,
                "seasonal_updated_at": int(updated_at or 0),
            }
        ).encode("utf-8")

        def _push() -> None:
            for p in peers:
                purl = str(p.get("url") or "").rstrip("/")
                if not purl:
                    continue
                try:
                    req = urllib.request.Request(
                        f"{purl}/api/seasonal/sync",
                        data=body,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    urllib.request.urlopen(req, timeout=3).close()
                except Exception:
                    pass

        threading.Thread(target=_push, name="ptvl-seasonal-sync", daemon=True).start()

    @staticmethod
    def catchup_seasonal_from_peers(peers: list[dict[str, Any]], db: Any) -> int:
        """On startup/discovery, pull newer seasonal edits or push pending local edits to out-of-date peers."""
        if db is None or not peers:
            return 0
        local_ts = get_seasonal_updated_at(db)
        best_url = ""
        best_ts = local_ts
        behind_peers: list[dict[str, Any]] = []
        for p in peers:
            st, _det, stats = probe_peer_details(p, timeout_sec=1.2)
            if st != "online" or not stats:
                continue
            pts = int(stats.get("seasonal_updated_at") or 0)
            if pts > best_ts:
                best_ts = pts
                best_url = str(p.get("url") or "").rstrip("/")
            elif local_ts > pts:
                behind_peers.append(p)
        synced = 0
        if best_url and best_ts > local_ts:
            synced = MultiroomSync.sync_seasonal_from_peer(best_url, db)
            local_ts = get_seasonal_updated_at(db)
        if behind_peers and local_ts > 0 and hasattr(db, "get_custom_seasons"):
            MultiroomSync.push_seasonal_to_peers(
                behind_peers,
                db.get_custom_seasons(),
                updated_at=local_ts,
            )
        return synced

    @staticmethod
    def sync_fillers_from_peer(peer_url: str, db: Any, filler_pool: Any = None) -> int:
        """Pull custom_fillers from a peer (last-writer-wins) and reload live FillerPool."""
        if db is None or not peer_url:
            return 0
        try:
            from .fillers import save_custom_fillers

            url = f"{peer_url.rstrip('/')}/api/fillers/custom"
            with urllib.request.urlopen(url, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            peer_ts = int(data.get("fillers_updated_at") or 0)
            local_ts = get_fillers_updated_at(db)
            if peer_ts > 0 and local_ts > peer_ts:
                return 0
            cf = data.get("custom_fillers")
            if isinstance(cf, dict):
                saved, _rej = save_custom_fillers(db, cf, merge=False)
                if peer_ts > 0:
                    set_fillers_updated_at(db, peer_ts)
                if filler_pool is not None and hasattr(filler_pool, "load_custom_fillers"):
                    filler_pool.load_custom_fillers()
                return sum(len(v) for v in saved.values())
        except Exception as exc:
            log(f"Fillers peer sync failed ({peer_url}): {exc}", -1)
        return 0

    @staticmethod
    def push_fillers_to_peers(
        peers: list[dict[str, Any]],
        custom_fillers: dict[str, Any],
        updated_at: int = 0,
    ) -> None:
        """Best-effort async push of custom_fillers to enabled LAN peers."""
        if not peers:
            return
        body = json.dumps(
            {
                "custom_fillers": custom_fillers,
                "fillers_updated_at": int(updated_at or 0),
            }
        ).encode("utf-8")

        def _push() -> None:
            for p in peers:
                purl = str(p.get("url") or "").rstrip("/")
                if not purl:
                    continue
                try:
                    req = urllib.request.Request(
                        f"{purl}/api/fillers/sync",
                        data=body,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    urllib.request.urlopen(req, timeout=3).close()
                except Exception:
                    pass

        threading.Thread(target=_push, name="ptvl-fillers-sync", daemon=True).start()

    @staticmethod
    def catchup_fillers_from_peers(peers: list[dict[str, Any]], db: Any, filler_pool: Any = None) -> int:
        """On startup/discovery, pull newer custom_fillers or push pending local edits to behind peers."""
        if db is None or not peers:
            return 0
        from .fillers import get_custom_fillers

        local_ts = get_fillers_updated_at(db)
        best_url = ""
        best_ts = local_ts
        behind_peers: list[dict[str, Any]] = []
        for p in peers:
            st, _det, stats = probe_peer_details(p, timeout_sec=1.2)
            if st != "online" or not stats:
                continue
            pts = int(stats.get("fillers_updated_at") or 0)
            if pts > best_ts:
                best_ts = pts
                best_url = str(p.get("url") or "").rstrip("/")
            elif local_ts > pts:
                behind_peers.append(p)
        synced = 0
        if best_url and best_ts > local_ts:
            synced = MultiroomSync.sync_fillers_from_peer(best_url, db, filler_pool=filler_pool)
            local_ts = get_fillers_updated_at(db)
        if behind_peers and local_ts > 0:
            MultiroomSync.push_fillers_to_peers(behind_peers, get_custom_fillers(db), updated_at=local_ts)
        return synced

    @staticmethod
    def sync_ledger_from_peer(peer_url: str, db: Any) -> int:
        """Pull play_ledger bookmarks from an opted-in peer and merge newest per channel_id."""
        if db is None or not peer_url or not hasattr(db, "merge_bookmarks"):
            return 0
        try:
            with urllib.request.urlopen(f"{peer_url.rstrip('/')}/api/ledger", timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            peer_ts = int(data.get("ledger_updated_at") or 0)
            bm = data.get("bookmarks")
            merged = db.merge_bookmarks(bm) if isinstance(bm, dict) else 0
            if peer_ts > get_ledger_updated_at(db):
                set_ledger_updated_at(db, peer_ts)
            return merged
        except Exception as exc:
            log(f"Ledger peer sync failed ({peer_url}): {exc}", -1)
        return 0

    @staticmethod
    def push_ledger_to_peers(
        peers: list[dict[str, Any]],
        bookmarks: dict[str, Any],
        updated_at: int = 0,
    ) -> None:
        """Best-effort async push of play_ledger bookmarks to opted-in LAN peers."""
        if not peers or not bookmarks or not get_setting_bool("Enable_Peer_Lineup_Sync", False):
            return
        body = json.dumps({"bookmarks": bookmarks, "ledger_updated_at": int(updated_at or 0)}).encode("utf-8")

        def _push() -> None:
            for p in peers:
                purl = str(p.get("url") or "").rstrip("/")
                if not purl:
                    continue
                try:
                    req = urllib.request.Request(
                        f"{purl}/api/ledger/sync",
                        data=body,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    urllib.request.urlopen(req, timeout=3).close()
                except Exception:
                    pass

        threading.Thread(target=_push, name="ptvl-ledger-sync", daemon=True).start()

    @staticmethod
    def catchup_ledger_from_peers(peers: list[dict[str, Any]], db: Any) -> int:
        """On startup, merge newer play_ledger bookmarks from online opted-in peers."""
        if db is None or not peers or not get_setting_bool("Enable_Peer_Lineup_Sync", False):
            return 0
        local_ts = get_ledger_updated_at(db)
        best_url = ""
        best_ts = local_ts
        behind_peers: list[dict[str, Any]] = []
        for p in peers:
            st, _det, stats = probe_peer_details(p, timeout_sec=1.2)
            if st != "online" or not stats or not stats.get("peer_lineup_sync"):
                continue
            pts = int(stats.get("ledger_updated_at") or 0)
            if pts > best_ts:
                best_ts = pts
                best_url = str(p.get("url") or "").rstrip("/")
            elif local_ts > pts:
                behind_peers.append(p)
        synced = 0
        if best_url and best_ts > local_ts:
            synced = MultiroomSync.sync_ledger_from_peer(best_url, db)
            local_ts = get_ledger_updated_at(db)
        if behind_peers and local_ts > 0 and hasattr(db, "dump_bookmarks"):
            MultiroomSync.push_ledger_to_peers(behind_peers, db.dump_bookmarks(), updated_at=local_ts)
        return synced

    @staticmethod
    def clone_channels_to_peers(
        peers: list[dict[str, Any]],
        channels: list[dict[str, Any]],
        lineup_updated_at: int = 0,
        db: Any = None,
        force_replace: bool = True,
    ) -> list[dict[str, Any]]:
        """Synchronize the full channel lineup (IDs, numbers, sources, rules) to online LAN peers."""
        results: list[dict[str, Any]] = []
        local_ids = {str(c.get("id") or "") for c in channels if c.get("id")}
        meta = get_channel_sync_meta(db)
        for p in peers:
            purl = str(p.get("url") or "").rstrip("/")
            if not purl:
                continue
            pname = str(p.get("name") or purl)
            try:
                deletes: list[str] = []
                if force_replace:
                    with urllib.request.urlopen(f"{purl}/api/channels", timeout=5) as resp:
                        peer_data = json.loads(resp.read().decode("utf-8"))
                    peer_chs = peer_data.get("channels") or []
                    deletes = [str(pc.get("id")) for pc in peer_chs if pc.get("id") and str(pc.get("id")) not in local_ids]
                payload = json.dumps(
                    {
                        "upserts": channels,
                        "deletes": deletes,
                        "peer_clone": True,
                        "force_replace": bool(force_replace),
                        "ch_ts": meta["ch_ts"],
                        "tombstones": meta["tombstones"],
                        "lineup_updated_at": int(lineup_updated_at or 0),
                    }
                ).encode("utf-8")
                req = urllib.request.Request(
                    f"{purl}/api/channels/batch",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp2:
                    res2 = json.loads(resp2.read().decode("utf-8"))
                results.append({"name": pname, "url": purl, "ok": bool(res2.get("ok", True)), "channels": len(channels)})
            except urllib.error.HTTPError as exc:
                if exc.code == 403:
                    results.append({"name": pname, "url": purl, "ok": False, "skipped": True, "error": "Lineup Sync disabled (outlier)"})
                else:
                    results.append({"name": pname, "url": purl, "ok": False, "error": str(exc)})
            except Exception as exc:
                results.append({"name": pname, "url": purl, "ok": False, "error": str(exc)})
        return results

    @staticmethod
    def pull_channels_from_peer(
        peer_url: str,
        store: MemStore,
        db: Any = None,
        on_rebuild: Callable[[str | None], Any] | None = None,
        on_flush: Callable[[], Any] | None = None,
        on_pvr_reload: Callable[[], Any] | None = None,
        publish_event: Callable[[str, dict[str, Any]], Any] | None = None,
        force_replace: bool = False,
    ) -> dict[str, Any]:
        """Pull channel lineup from an opted-in peer and CRDT-merge per channel ID."""
        purl = str(peer_url or "").strip().rstrip("/")
        if not purl:
            return {"ok": False, "error": "Missing peer URL"}
        try:
            with urllib.request.urlopen(f"{purl}/api/channels", timeout=5) as resp:
                peer_data = json.loads(resp.read().decode("utf-8"))
            peer_chs = peer_data.get("channels") or []
            peer_meta = peer_data.get("channel_sync_meta") or {}
            peer_ts = int(peer_data.get("lineup_updated_at") or 0)
            if not peer_ts:
                try:
                    with urllib.request.urlopen(f"{purl}/api/status", timeout=3) as sresp:
                        sdata = json.loads(sresp.read().decode("utf-8"))
                    peer_ts = int(sdata.get("lineup_updated_at") or 0)
                except Exception:
                    pass
            updated_ids, deleted_ids = merge_lineup_crdt(
                store,
                db,
                peer_chs,
                incoming_ch_ts=peer_meta.get("ch_ts"),
                incoming_tombstones=peer_meta.get("tombstones"),
                force_replace=force_replace,
            )
            updated = len(updated_ids)
            deleted = len(deleted_ids)
            if peer_ts > 0:
                set_lineup_updated_at(db, peer_ts)
            if on_flush:
                on_flush()
            if on_rebuild and updated:
                threading.Thread(target=lambda: on_rebuild(None), name="ptvl-pull-rebuild", daemon=True).start()
            elif on_pvr_reload and (deleted or updated):
                threading.Thread(target=on_pvr_reload, name="ptvl-pull-reload", daemon=True).start()
            if publish_event:
                publish_event("batch_updated", {"updated": updated, "deleted": deleted, "peer_clone": True})
            return {"ok": True, "updated": updated, "deleted": deleted, "lineup_updated_at": peer_ts}
        except Exception as exc:
            log(f"Peer lineup pull failed ({purl}): {exc}", 1)
            return {"ok": False, "error": str(exc)}

    @staticmethod
    def push_lineup_to_peers_async(
        multiroom: "MultiroomSync | None",
        store: MemStore,
        db: Any = None,
    ) -> None:
        """Best-effort background CRDT push of local channel lineup to all online opted-in peers."""
        if multiroom is None or not get_setting_bool("Enable_Peer_Lineup_Sync", False):
            return
        if not get_setting_bool("Enable_ZeroConf", True) or get_setting_bool("Enable_Client", False):
            return
        peers = [
            p
            for p in multiroom.list_peers()
            if multiroom.is_peer_enabled_for_lineup(str(p.get("url") or ""))
        ]
        if not peers:
            return
        channels = [c.to_dict() for c in store.list_channels()]
        ts = get_lineup_updated_at(db)

        def _push() -> None:
            synced_peers: list[dict[str, Any]] = []
            for p in peers:
                st, _det, stats = probe_peer_details(p, timeout_sec=1.2)
                if st == "online" and (stats or {}).get("peer_lineup_sync"):
                    synced_peers.append(p)
            if synced_peers:
                MultiroomSync.clone_channels_to_peers(
                    synced_peers,
                    channels,
                    lineup_updated_at=ts,
                    db=db,
                    force_replace=False,
                )

        threading.Thread(target=_push, name="ptvl-lineup-push", daemon=True).start()

    @staticmethod
    def catchup_lineup_from_peers(
        peers: list[dict[str, Any]],
        store: MemStore,
        db: Any = None,
        on_rebuild: Callable[[str | None], Any] | None = None,
        on_flush: Callable[[], Any] | None = None,
        on_pvr_reload: Callable[[], Any] | None = None,
        publish_event: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> dict[str, Any] | None:
        """On startup/discovery, pull lineup from the newest online opted-in peer if it is ahead."""
        if not peers or not get_setting_bool("Enable_Peer_Lineup_Sync", False) or get_setting_bool("Enable_Client", False):
            return None
        local_ts = get_lineup_updated_at(db)
        best_url = ""
        best_ts = local_ts
        for p in peers:
            purl = str(p.get("url") or "").strip().rstrip("/")
            if not purl or not MultiroomSync.is_peer_enabled_for_lineup(purl):
                continue
            st, _det, stats = probe_peer_details(p, timeout_sec=1.2)
            if st == "online" and (stats or {}).get("peer_lineup_sync"):
                pts = int((stats or {}).get("lineup_updated_at") or 0)
                if pts > best_ts:
                    best_ts = pts
                    best_url = purl
        if best_url and best_ts > local_ts:
            return MultiroomSync.pull_channels_from_peer(
                best_url,
                store,
                db=db,
                on_rebuild=on_rebuild,
                on_flush=on_flush,
                on_pvr_reload=on_pvr_reload,
                publish_event=publish_event,
            )
        return None

    @staticmethod
    def sync_media_caches_from_peer(peer_url: str, db: Any) -> dict[str, int]:
        """Pull duration cache + trailer catalog from an online peer and merge into local DB."""
        if db is None or not peer_url:
            return {"durations": 0, "trailers": 0}
        try:
            url = f"{peer_url.rstrip('/')}/api/cache/sync"
            with urllib.request.urlopen(url, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            durs = data.get("durations")
            trls = data.get("trailers")
            ai_logos = data.get("ai_logos")
            d_cnt = db.restore_durations(durs) if isinstance(durs, dict) and durs else 0
            t_cnt = db.save_trailers(trls) if isinstance(trls, list) and trls else 0
            l_cnt = 0
            if isinstance(ai_logos, dict) and ai_logos:
                import base64

                from .kodi_compat import get_addon_data_dir

                ai_dir = os.path.join(get_addon_data_dir(), "ai_logos")
                os.makedirs(ai_dir, exist_ok=True)
                for fn, b64 in ai_logos.items():
                    safe_fn = os.path.basename(str(fn or ""))
                    if not safe_fn or not isinstance(b64, str):
                        continue
                    dst_p = os.path.join(ai_dir, safe_fn)
                    if not os.path.isfile(dst_p):
                        try:
                            with open(dst_p, "wb") as fh:
                                fh.write(base64.b64decode(b64))
                            l_cnt += 1
                        except Exception:
                            pass
            return {"durations": d_cnt, "trailers": t_cnt, "ai_logos": l_cnt}
        except Exception as exc:
            log(f"Media cache peer sync failed ({peer_url}): {exc}", -1)
            return {"durations": 0, "trailers": 0}

    @staticmethod
    def push_media_caches_to_peers(peers: list[dict[str, Any]], db: Any) -> None:
        """Best-effort async exchange of duration cache + trailer catalog with enabled LAN peers."""
        if db is None or not peers:
            return

        def _exchange() -> None:
            try:
                durs = db.dump_durations()
                trls = db.list_trailers()
                body = json.dumps({"durations": durs, "trailers": trls}).encode("utf-8") if (durs or trls) else b""
            except Exception:
                return
            for p in peers:
                purl = str(p.get("url") or "").rstrip("/")
                if not purl:
                    continue
                MultiroomSync.sync_media_caches_from_peer(purl, db)
                if body:
                    try:
                        req = urllib.request.Request(
                            f"{purl}/api/cache/sync",
                            data=body,
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        urllib.request.urlopen(req, timeout=4).close()
                    except Exception:
                        pass

        threading.Thread(target=_exchange, name="ptvl-cache-sync", daemon=True).start()

    @staticmethod
    def _parse_xmltv_max_stop(xmltv_txt: str, now_ts: int | None = None) -> int:
        """Return max programme stop epoch from XMLTV, or now + 3 days fallback."""
        import calendar

        now = int(time.time() if now_ts is None else now_ts)
        max_ts = 0
        for m in re.finditer(r'stop="(\d{14})(?:\s*([+-]\d{4}))?"', xmltv_txt or ""):
            try:
                t_struct = time.strptime(m.group(1), "%Y%m%d%H%M%S")
                ts = int(calendar.timegm(t_struct))
                tz = m.group(2)
                if tz:
                    sign = 1 if tz[0] == "+" else -1
                    off = (int(tz[1:3]) * 3600 + int(tz[3:5]) * 60) * sign
                    ts -= off
                max_ts = max(max_ts, ts)
            except Exception:
                continue
        return max_ts if max_ts > now else (now + 3 * 86400)

    def _fetch_peer_text(self, peer_url: str, feed_path: str, ttl_sec: float = 120.0, force: bool = False) -> str:
        """Fetch and briefly cache a peer's raw M3U/XMLTV/genres feed (?peer_raw=1)."""
        base_peer = peer_url.rstrip("/")
        key = f"{base_peer}/{feed_path.lstrip('/')}"
        now = time.monotonic()
        if not force:
            hit = self._peer_feed_cache.get(key)
            if hit and (now - hit[0]) < ttl_sec:
                return hit[1]
            if now < self._peer_dead_until.get(base_peer, 0.0):
                return ""
        try:
            req = urllib.request.Request(
                f"{key}?peer_raw=1",
                headers={"Accept-Encoding": "gzip, identity"},
            )
            with urllib.request.urlopen(req, timeout=4.0 if force else 1.5) as resp:
                raw = resp.read()
                enc = (resp.headers.get("Content-Encoding") or "").lower()
            if enc == "gzip" or raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            txt = raw.decode("utf-8", errors="replace")
            self._peer_dead_until.pop(base_peer, None)
            if len(self._peer_feed_cache) > 12:
                self._peer_feed_cache.clear()
            self._peer_feed_cache[key] = (now, txt)
            return txt
        except Exception:
            self._peer_dead_until[base_peer] = time.monotonic() + 30.0
            return ""

    def sync_peer_feeds(self, peer: dict[str, Any], force: bool = True) -> bool:
        """Pull a peer's M3U, XMLTV, and genres into MemDB cache for regular updates & offline use."""
        purl = str(peer.get("url") or "").strip().rstrip("/")
        pname = str(peer.get("name") or "Peer").strip()
        if not purl or not is_peer_share_verified(peer)[0] or not self.is_peer_enabled_for_lineup(purl):
            return False
        m3u_txt = self._fetch_peer_text(purl, M3UFLE, force=force)
        xmltv_txt = self._fetch_peer_text(purl, XMLTVFLE, force=force)
        genres_txt = self._fetch_peer_text(purl, GENREFLE, force=force)
        if not (m3u_txt and xmltv_txt):
            return False
        self._peer_sync_ts[purl] = time.monotonic()
        if self.db is not None and hasattr(self.db, "upsert_peer_feed"):
            expires_at = self._parse_xmltv_max_stop(xmltv_txt)
            self.db.upsert_peer_feed(purl, pname, m3u_txt, xmltv_txt, genres_txt, expires_at)
            self._cache_peer_logos(purl, m3u_txt, xmltv_txt)
            self.sync_media_caches_from_peer(purl, self.db)
        return True

    def _cache_peer_logos(self, peer_url: str, m3u_txt: str, xmltv_txt: str) -> int:
        """Fetch and cache peer channel logos in MemDB so they stay available offline."""
        if self.db is None or not hasattr(self.db, "upsert_peer_logo"):
            return 0
        from urllib.parse import unquote

        tag = self._peer_tag(peer_url)
        urls: set[str] = set()
        for pat in (r'tvg-logo="([^"]+)"', r'<icon\s+src="([^"]+)"'):
            for m in re.finditer(pat, m3u_txt + "\n" + xmltv_txt):
                u = m.group(1)
                if "/logos/" in u or "/logo/" in u:
                    urls.add(u)
        saved = 0
        for u in list(urls)[:120]:
            fname = os.path.basename(unquote(u.split("?", 1)[0]))
            if not fname:
                continue
            key = f"{tag}/{fname}"
            if hasattr(self.db, "get_peer_logo") and self.db.get_peer_logo(key) is not None:
                continue
            try:
                with urllib.request.urlopen(u, timeout=3) as resp:
                    data = resp.read()
                    mime = resp.headers.get("Content-Type") or "image/png"
                if data:
                    self.db.upsert_peer_logo(key, mime, data)
                    saved += 1
            except Exception:
                continue
        return saved

    def _rewrite_peer_logo_urls(self, txt: str, peer_url: str) -> str:
        tag = self._peer_tag(peer_url)
        local_base = f"http://{detect_lan_ip()}:{self.proxy_port}/peer-logo/{tag}"
        base_esc = re.escape(peer_url.rstrip("/"))
        return re.sub(rf'{base_esc}/logos?/([^"?\s]+)(?:\?[^"\s]*)?', rf"{local_base}/\1", txt)

    def _maybe_schedule_peer_sync(self, peer: dict[str, Any], refresh_sec: float = 900.0) -> None:
        purl = str(peer.get("url") or "").strip().rstrip("/")
        if not purl or not is_peer_share_verified(peer)[0] or not self.is_peer_enabled_for_lineup(purl):
            return
        if self._is_redundant_synced_peer(peer):
            return
        now_m = time.monotonic()
        last = self._peer_sync_ts.get(purl, 0.0)
        if last > 0.0 and (now_m - last) < refresh_sec:
            return
        with self._sync_lock:
            if purl in self._syncing_peers:
                return
            self._syncing_peers.add(purl)

        def _worker() -> None:
            try:
                self.sync_peer_feeds(peer, force=True)
            finally:
                with self._sync_lock:
                    self._syncing_peers.discard(purl)

        threading.Thread(target=_worker, name=f"ptvl-peer-sync-{self._peer_tag(purl)}", daemon=True).start()

    def _resolve_lineup_peer_feeds(self, feed_kind: str = "all") -> list[dict[str, str]]:
        """Return enabled peer feeds from online peers and non-expired MemDB cache (offline fallback)."""
        by_url: dict[str, dict[str, str]] = {}
        online_peers = self._active_lineup_peers()
        for p in online_peers[:5]:
            purl = str(p.get("url") or "").strip().rstrip("/")
            pname = str(p.get("name") or "Peer").strip()
            if not purl:
                continue
            if self.db is not None and hasattr(self.db, "get_peer_feed"):
                try:
                    cached = self.db.get_peer_feed(purl, feed_kind=feed_kind)
                except TypeError:
                    cached = self.db.get_peer_feed(purl)
            else:
                cached = None
            if cached:
                self._maybe_schedule_peer_sync(p)
                m3u_txt = cached.get("m3u", "") if feed_kind in ("all", "m3u") else ""
                xmltv_txt = cached.get("xmltv", "") if feed_kind in ("all", "xmltv") else ""
                genres_txt = cached.get("genres", "") if feed_kind in ("all", "genres") else ""
                upd_s = str(cached.get("updated_at") or 0)
            else:
                m3u_txt = self._fetch_peer_text(purl, M3UFLE) if feed_kind in ("all", "m3u") else ""
                xmltv_txt = self._fetch_peer_text(purl, XMLTVFLE) if feed_kind in ("all", "xmltv") else ""
                genres_txt = self._fetch_peer_text(purl, GENREFLE) if feed_kind in ("all", "genres") else ""
                upd_s = "live"
            if feed_kind == "providers" or m3u_txt or xmltv_txt or genres_txt:
                by_url[purl] = {
                    "url": purl,
                    "name": pname,
                    "m3u": m3u_txt,
                    "xmltv": xmltv_txt,
                    "genres": genres_txt,
                    "updated_at": upd_s,
                }
        if self.db is not None and hasattr(self.db, "list_valid_peer_feeds"):
            try:
                cached_list = self.db.list_valid_peer_feeds(feed_kind=feed_kind)
            except TypeError:
                cached_list = self.db.list_valid_peer_feeds()
            for cached in cached_list:
                purl = str(cached.get("peer_url") or "").strip().rstrip("/")
                if not purl or purl in by_url or not self.is_peer_enabled_for_lineup(purl):
                    continue
                if self._is_redundant_synced_peer(self.peers.get(purl) or {"url": purl}):
                    continue
                pname = str(cached.get("peer_name") or "Peer").strip()
                if pname and pname != purl:
                    self._known_peer_names[purl] = pname
                by_url[purl] = {
                    "url": purl,
                    "name": pname,
                    "m3u": cached.get("m3u", ""),
                    "xmltv": cached.get("xmltv", ""),
                    "genres": cached.get("genres", ""),
                    "updated_at": str(cached.get("updated_at") or 0),
                }
        return list(by_url.values())[:5]

    def get_cached_peer_now(
        self,
        peer_url: str,
        channel_id: str,
        now_ts: int | None = None,
    ) -> dict[str, Any] | None:
        """Resolve currently airing programme for an offline peer from MemDB cached XMLTV."""
        if self.db is None or not hasattr(self.db, "get_peer_feed") or not channel_id:
            return None
        purl = str(peer_url or "").strip().rstrip("/")
        xmltv = ""
        if hasattr(self.db, "get_peer_xmltv"):
            mem_hit = self._peer_now_mem.get(purl)
            res = self.db.get_peer_xmltv(purl, now_ts=now_ts, known_updated_at=mem_hit[0] if mem_hit else None)
            if res is None:
                self._peer_now_mem.pop(purl, None)
                return None
            upd, fetched_xml = res
            if mem_hit and mem_hit[0] == upd:
                xmltv = mem_hit[1]
            else:
                xmltv = fetched_xml
                if len(self._peer_now_mem) >= 4:
                    self._peer_now_mem.clear()
                self._peer_now_mem[purl] = (upd, xmltv)
        else:
            cached = self.db.get_peer_feed(purl)
            xmltv = str((cached or {}).get("xmltv") or "")
        if not xmltv:
            return None
        import xml.etree.ElementTree as ET
        from datetime import datetime

        from .mem_store import _PLOT_ITEM_RE, decode_plot_meta

        now = int(now_ts if now_ts is not None else time.time())
        ch_pat = re.compile(
            rf'<programme\b[^>]*\bchannel="{re.escape(channel_id)}"[^>]*>.*?</programme>',
            re.DOTALL,
        )

        def _parse_dt(val: str) -> int:
            s = str(val or "").strip()
            if not s:
                return 0
            for fmt in ("%Y%m%d%H%M%S %z", "%Y%m%d%H%M%S"):
                try:
                    dt = datetime.strptime(s, fmt)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return int(dt.timestamp())
                except ValueError:
                    continue
            return 0

        for m in ch_pat.finditer(xmltv):
            try:
                prog = ET.fromstring(m.group(0))
            except Exception:
                continue
            s_ts = _parse_dt(prog.attrib.get("start", ""))
            e_ts = _parse_dt(prog.attrib.get("stop", ""))
            if s_ts <= 0 or e_ts <= s_ts or not (s_ts <= now < e_ts):
                continue
            desc_raw = str(prog.findtext("desc") or "")
            meta = decode_plot_meta(desc_raw)
            fpath = str(meta.get("f") or "")
            if not fpath:
                continue
            icon_el = prog.find("icon")
            icon_src = str(icon_el.attrib.get("src") or "") if icon_el is not None else ""
            return {
                "path": fpath,
                "title": str(meta.get("t") or prog.findtext("title") or ""),
                "subtitle": str(prog.findtext("sub-title") or ""),
                "plot": _PLOT_ITEM_RE.sub("", desc_raw).strip(),
                "icon": str(meta.get("i") or icon_src or ""),
                "start": s_ts,
                "stop": e_ts,
                "duration": max(1, int(meta.get("d") or (e_ts - s_ts))),
                "source": "peer_cache",
            }
        return None

    @staticmethod
    def _peer_tag(peer_url: str) -> str:
        return hashlib.md5(peer_url.encode("utf-8")).hexdigest()[:6]

    @staticmethod
    def is_peer_enabled_for_lineup(peer_url: str) -> bool:
        raw = str(get_setting("Disabled_Peers", "") or "")
        disabled = {u.strip().rstrip("/") for u in raw.replace(",", "|").split("|") if u.strip()}
        return peer_url.strip().rstrip("/") not in disabled

    @staticmethod
    def _is_redundant_synced_peer(peer: dict[str, Any]) -> bool:
        """True when both local and peer share a synced lineup, so merging its M3U/XMLTV would duplicate channels."""
        return bool(get_setting_bool("Enable_Peer_Lineup_Sync", False) and peer.get("peer_lineup_sync"))

    def _active_lineup_peers(self) -> list[dict[str, Any]]:
        return [
            p
            for p in self.list_peers()
            if is_peer_share_verified(p)[0]
            and self.is_peer_enabled_for_lineup(str(p.get("url") or ""))
            and not self._is_redundant_synced_peer(p)
        ]

    def get_peer_lineup_signature(self, feed_kind: str = "all") -> str:
        """Fast metadata-only signature for enabled online/cached peers (zero blob decompression)."""
        parts: list[str] = []
        vers: dict[str, int] = {}
        if self.db is not None and hasattr(self.db, "get_peer_feed_versions"):
            try:
                vers = self.db.get_peer_feed_versions()
            except Exception:
                vers = {}
        seen: set[str] = set()
        for p in self._active_lineup_peers()[:5]:
            purl = str(p.get("url") or "").strip().rstrip("/")
            if not purl:
                continue
            seen.add(purl)
            parts.append(f"{purl}:{p.get('name', '')}:{vers.get(purl, 'L')}")
        for purl, upd in sorted(vers.items()):
            norm_u = purl.strip().rstrip("/")
            if norm_u and norm_u not in seen and self.is_peer_enabled_for_lineup(norm_u):
                if self._is_redundant_synced_peer(self.peers.get(norm_u) or {"url": norm_u}):
                    continue
                seen.add(norm_u)
                parts.append(f"{norm_u}:C:{upd}")
        if feed_kind == "providers":
            for purl, pname in sorted(self._known_peer_names.items()):
                norm_u = str(purl or "").strip().rstrip("/")
                if norm_u and norm_u not in seen and self.is_peer_enabled_for_lineup(norm_u):
                    parts.append(f"{norm_u}:{pname}:D")
        if not parts:
            return "none"
        return hashlib.md5("|".join(parts).encode("utf-8")).hexdigest()[:10]

    def _get_merged_cached(self, cache_key: str, sig: str) -> bytes | None:
        hit = self._merged_cache.get(cache_key)
        if hit is not None and hit[0] == sig:
            return hit[1]
        return None

    def _put_merged_cached(self, cache_key: str, sig: str, gz: bytes) -> None:
        max_entries = 2 if _is_low_ram_soc() else 6
        if len(self._merged_cache) >= max_entries and cache_key not in self._merged_cache:
            self._merged_cache.clear()
        self._merged_cache[cache_key] = (sig, gz)

    def merge_peer_m3u(self, base_gz: bytes, group_filter: str | None = None, base_etag: str = "") -> bytes:
        """Append online or MemDB-cached peers' M3U entries under friendly-name groups and providers."""
        cache_key = f"m3u:{group_filter or ''}"
        sig = ""
        if base_etag:
            sig = f"{base_etag}|{self.get_peer_lineup_signature('m3u')}"
            hit = self._get_merged_cached(cache_key, sig)
            if hit is not None:
                return hit
        feeds = self._resolve_lineup_peer_feeds("m3u")
        if not feeds:
            return base_gz
        try:
            base_txt = gzip.decompress(base_gz).decode("utf-8", errors="replace")
        except Exception:
            return base_gz

        extra_lines: list[str] = []
        for pf in feeds:
            purl = pf["url"]
            pname = pf["name"]
            if group_filter and group_filter != pname:
                continue
            txt = pf.get("m3u", "")
            if not txt:
                continue
            tag = self._peer_tag(purl)
            lines = txt.splitlines()
            skip_next_url = False
            for ln in lines:
                s = ln.strip()
                if not s or s.startswith("#EXTM3U"):
                    continue
                if s.startswith("#EXTINF:"):
                    if 'media="true"' in s:
                        skip_next_url = True
                        continue
                    skip_next_url = False
                    s = re.sub(r'tvg-id="([^"]*)"', rf'tvg-id="peer_{tag}_\1"', s)
                    if 'provider="' in s:
                        s = re.sub(r'provider="[^"]*"', f'provider="{pname}"', s)
                    else:
                        s = s.replace(",", f' provider="{pname}",', 1)
                    if 'group-title="' in s:
                        s = re.sub(r'group-title="[^"]*"', f'group-title="{pname}"', s)
                    else:
                        s = s.replace(",", f' group-title="{pname}",', 1)
                    s = self._rewrite_peer_logo_urls(s, purl)
                    peer_q = urllib.parse.quote(purl.rstrip("/"), safe="")
                    s = re.sub(
                        r'catchup-source="(plugin://plugin\.video\.pseudotv\.live/[^"]*?)(?:\.pvr)?"',
                        lambda m, peer_q=peer_q: (
                            f'catchup-source="{m.group(1)}'
                            + ("" if "peer=" in m.group(1) else f"&peer={peer_q}")
                            + (".pvr" if m.group(0).endswith('.pvr"') else "")
                            + '"'
                        ),
                        s,
                    )
                    extra_lines.append(s)
                elif skip_next_url:
                    if not s.startswith("#"):
                        skip_next_url = False
                    continue
                else:
                    if s.startswith("plugin://plugin.video.pseudotv.live/") and "peer=" not in s:
                        peer_q = urllib.parse.quote(purl.rstrip("/"), safe="")
                        if s.endswith(".pvr"):
                            s = f"{s[:-4]}&peer={peer_q}.pvr"
                        else:
                            sep = "&" if "?" in s else "?"
                            s = f"{s}{sep}peer={peer_q}"
                    extra_lines.append(s)
        if not extra_lines:
            return base_gz
        merged = (base_txt.rstrip() + "\n" + "\n".join(extra_lines) + "\n").encode("utf-8")
        out_gz = gzip.compress(merged, compresslevel=1)
        if sig:
            self._put_merged_cached(cache_key, sig, out_gz)
        return out_gz

    def merge_peer_xmltv(self, base_gz: bytes, base_etag: str = "") -> bytes:
        """Append online or MemDB-cached peers' XMLTV channels & programmes with prefixed IDs."""
        import zlib

        cache_key = "xmltv"
        sig = ""
        if base_etag:
            sig = f"{base_etag}|{self.get_peer_lineup_signature('xmltv')}"
            hit = self._get_merged_cached(cache_key, sig)
            if hit is not None:
                return hit
        feeds = self._resolve_lineup_peer_feeds("xmltv")
        if not feeds:
            return base_gz
        try:
            base_txt = gzip.decompress(base_gz).decode("utf-8", errors="replace")
        except Exception:
            return base_gz
        end_idx = base_txt.rfind("</tv>")
        if end_idx < 0:
            return base_gz

        comp = zlib.compressobj(1, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
        gz_chunks: list[bytes] = []
        head = comp.compress(base_txt[:end_idx].encode("utf-8"))
        del base_txt
        if head:
            gz_chunks.append(head)
        wrote_any = False
        for pf in feeds:
            purl = pf["url"]
            txt = pf.pop("xmltv", "")
            if not txt:
                continue
            s_idx = txt.find("<channel ")
            if s_idx < 0:
                s_idx = txt.find("<programme ")
            e_idx = txt.rfind("</tv>")
            if s_idx < 0 or e_idx <= s_idx:
                continue
            body = txt[s_idx:e_idx]
            del txt
            tag = self._peer_tag(purl)
            body = re.sub(r'(<channel\s+id=")([^"]+)(")', rf'\1peer_{tag}_\2\3', body)
            body = re.sub(r'(channel=")([^"]+)(")', rf'\1peer_{tag}_\2\3', body)
            body = self._rewrite_peer_logo_urls(body, purl)
            c = comp.compress((("\n" if wrote_any else "") + body).encode("utf-8"))
            del body
            if c:
                gz_chunks.append(c)
            wrote_any = True
        if not wrote_any:
            return base_gz
        end_c = comp.compress(b"\n</tv>\n")
        if end_c:
            gz_chunks.append(end_c)
        tail = comp.flush()
        if tail:
            gz_chunks.append(tail)
        out_gz = b"".join(gz_chunks)
        if sig:
            self._put_merged_cached(cache_key, sig, out_gz)
        return out_gz

    def merge_peer_genres(self, base_gz: bytes, base_etag: str = "") -> bytes:
        """Append unique genre entries from online or MemDB-cached peers."""
        cache_key = "genres"
        sig = ""
        if base_etag:
            sig = f"{base_etag}|{self.get_peer_lineup_signature('genres')}"
            hit = self._get_merged_cached(cache_key, sig)
            if hit is not None:
                return hit
        feeds = self._resolve_lineup_peer_feeds("genres")
        if not feeds:
            return base_gz
        try:
            base_txt = gzip.decompress(base_gz).decode("utf-8", errors="replace")
        except Exception:
            return base_gz
        end_idx = base_txt.rfind("</genres>")
        if end_idx < 0:
            return base_gz

        existing = set(re.findall(r'<genre[^>]*>([^<]+)</genre>', base_txt))
        add_lines: list[str] = []
        for pf in feeds:
            txt = pf.get("genres", "")
            if not txt:
                continue
            for m in re.finditer(r'(<genre\b[^>]*>([^<]+)</genre>)', txt):
                if m.group(2) not in existing:
                    existing.add(m.group(2))
                    add_lines.append("  " + m.group(1))
        if not add_lines:
            return base_gz
        merged = (base_txt[:end_idx] + "\n".join(add_lines) + "\n</genres>\n").encode("utf-8")
        out_gz = gzip.compress(merged, compresslevel=1)
        if sig:
            self._put_merged_cached(cache_key, sig, out_gz)
        return out_gz

    def merge_peer_providers(self, base_gz: bytes, base_etag: str = "") -> bytes:
        """Append friendly-named <providerMapping> entries (dimmed icon when offline & cache expired)."""
        from xml.sax.saxutils import escape as xml_escape

        cache_key = "providers"
        sig = ""
        if base_etag:
            sig = f"{base_etag}|{self.get_peer_lineup_signature('providers')}"
            hit = self._get_merged_cached(cache_key, sig)
            if hit is not None:
                return hit
        feeds = self._resolve_lineup_peer_feeds("providers")
        known_offline: list[dict[str, str]] = []
        active_urls = {str(pf.get("url") or "").strip().rstrip("/") for pf in feeds}
        for purl, pname in list(self._known_peer_names.items()):
            norm_u = str(purl or "").strip().rstrip("/")
            if norm_u and norm_u not in active_urls and self.is_peer_enabled_for_lineup(norm_u):
                known_offline.append({"url": norm_u, "name": str(pname or "Peer").strip(), "dim": "1"})
        if not feeds and not known_offline:
            return base_gz
        try:
            base_txt = gzip.decompress(base_gz).decode("utf-8", errors="replace")
        except Exception:
            return base_gz
        end_idx = base_txt.rfind("</providerMappings>")
        if end_idx < 0:
            return base_gz

        local_base = f"http://{detect_lan_ip()}:{self.proxy_port}"
        existing = set(re.findall(r"<providerName>([^<]+)</providerName>", base_txt))
        add_blocks: list[str] = []
        for pf in [*feeds, *known_offline]:
            pname = str(pf.get("name") or "").strip()
            if not pname or pname in existing:
                continue
            existing.add(pname)
            esc_name = xml_escape(pname)
            icon_file = "provider-logo-dim.png" if pf.get("dim") else "provider-logo.png"
            icon_url = xml_escape(f"{local_base}/logos/{icon_file}?v=3")
            add_blocks.append(
                f"  <providerMapping>\n"
                f"    <providerName>{esc_name}</providerName>\n"
                f"    <providerType>addon</providerType>\n"
                f"    <providerIconPath>{icon_url}</providerIconPath>\n"
                f"  </providerMapping>"
            )
        if not add_blocks:
            return base_gz
        merged = (base_txt[:end_idx] + "\n".join(add_blocks) + "\n</providerMappings>\n").encode("utf-8")
        out_gz = gzip.compress(merged, compresslevel=1)
        if sig:
            self._put_merged_cached(cache_key, sig, out_gz)
        return out_gz


def main(argv: list[str] | None = None) -> None:
    """CLI handler for settings.xml RunScript(..., Enable_ZeroConf | Select_Servers)."""
    args = argv or sys.argv
    action = args[1] if len(args) > 1 else "Select_Servers"
    if action == "Enable_ZeroConf":
        cur = get_setting_bool("Enable_ZeroConf", True)
        set_setting("Enable_ZeroConf", not cur)
        notify("PseudoTV Live", f"Multiroom Discovery: {'Enabled' if not cur else 'Disabled'}")
        return

    peers = MultiroomSync.discover_once(timeout_sec=1.5)
    if IN_KODI and xbmcgui is not None:
        dlg = xbmcgui.Dialog()
        port_s = get_property("proxy_port")
        local_port = int(port_s) if port_s.isdigit() else DEFAULT_PROXY_PORT
        raw_options = [
            (
                "[Use Local Server (Standalone Host)]",
                "Run channels locally on this device.\nPoint IPTV Simple to 127.0.0.1.",
            ),
            (
                "[Enter Remote Server URL Manually...]",
                "Type another Kodi device's server URL.\nStream its M3U, XMLTV, and genres directly.",
            ),
        ]
        for p in peers:
            raw_options.append(
                (
                    f"Link Direct to {p['name']} ({p['url']})",
                    f"Stream M3U, XMLTV, and playback from {p['name']}.\nSyncs IPTV Simple to {p['url']}.",
                )
            )
        options = [xbmcgui.ListItem(label=lbl, label2=desc) for lbl, desc in raw_options]

        idx = dlg.select("Multiroom — Direct Proxy Sharing", options, useDetails=True)
        if idx == 0:
            MultiroomSync.unlink_client_to_local(local_port)
            notify("PseudoTV Live", "Switched to Local Standalone Server")
        elif idx == 1:
            manual = dlg.input(f"Enter Primary Server URL (e.g. http://192.168.0.51:{DEFAULT_PROXY_PORT})", defaultt=get_setting("Remote_Server_URL", ""))
            if manual and manual.startswith(("http://", "https://")):
                MultiroomSync.link_client_to_peer(manual, peer_name="Remote Server")
                notify("PseudoTV Live", f"IPTV Simple linked to {manual}")
        elif idx >= 2:
            chosen = peers[idx - 2]
            MultiroomSync.link_client_to_peer(chosen["url"], peer_name=chosen["name"])
            notify("PseudoTV Live", f"IPTV Simple linked directly to {chosen['name']}")
    elif not peers:
        notify("PseudoTV Live", "No Multiroom peers found on LAN")


if __name__ == "__main__":
    main()
