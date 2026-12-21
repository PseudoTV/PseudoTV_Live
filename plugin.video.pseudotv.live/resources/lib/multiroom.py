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
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Callable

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
        get_info_label,
        get_property,
        get_setting,
        get_setting_bool,
        log,
        notify,
        set_property,
        set_setting,
        translate_path,
    )
    from resources.lib.mem_store import ChannelConfig, MemStore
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
        get_info_label,
        get_property,
        get_setting,
        get_setting_bool,
        log,
        notify,
        set_property,
        set_setting,
        translate_path,
    )
    from .mem_store import ChannelConfig, MemStore

try:
    import xbmcgui
except ImportError:
    xbmcgui = None


def detect_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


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


def detect_friendly_name(explicit: str = "") -> str:
    """Return custom Remote_NAME / Kodi FriendlyName (if not default 'Kodi'), else system hostname."""
    for cand in (
        explicit,
        get_setting("Remote_NAME", ""),
        get_info_label("System.FriendlyName") if IN_KODI else "",
    ):
        val = (cand or "").strip()
        if val and val.lower() != "kodi":
            return val
    return (socket.gethostname() or "").strip() or "PseudoTV"


_NETWORK_PROTOCOLS = ("smb://", "nfs://", "http://", "https://", "ftp://", "ftps://", "upnp://", "dav://", "davs://", "ssh://", "sftp://")
_LOCAL_PROFILE_CACHE: dict[str, Any] | None = None


def get_local_library_profile(force: bool = False) -> dict[str, Any]:
    """Inspect Kodi advancedsettings.xml (MySQL/MariaDB) and sources.xml (network paths)."""
    global _LOCAL_PROFILE_CACHE
    if _LOCAL_PROFILE_CACHE is not None and not force:
        return _LOCAL_PROFILE_CACHE

    central_db = False
    mysql_host = ""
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
        except Exception:
            pass

    protocols: set[str] = set()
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
                    "hostname": str(sys_i.get("hostname") or ""),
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
    """Verify local + peer both use the same central Kodi MySQL DB and network sources.xml paths."""
    local = get_local_library_profile()
    if not local["central_db"]:
        return False, "local_no_mysql_db"
    if not local["has_network_sources"]:
        return False, "local_no_network_sources"
    if not peer.get("central_db"):
        return False, "peer_no_mysql_db"
    if not peer.get("has_network_sources"):
        return False, "peer_no_network_sources"
    p_host = str(peer.get("mysql_host") or "").strip().lower()
    if p_host and local["mysql_host"] and p_host != local["mysql_host"]:
        return False, "mysql_host_mismatch"
    return True, "verified"


class MultiroomSync:
    """UDP LAN peer discovery + Direct Proxy client linking + SSE event follower."""

    def __init__(self, proxy_port: int, instance_name: str = "") -> None:
        self.proxy_port = proxy_port
        self.instance_name = detect_friendly_name(instance_name)
        self.peers: dict[str, dict[str, Any]] = {}
        self._peer_feed_cache: dict[str, tuple[float, str]] = {}
        self._stop_evt = threading.Event()
        self._sse_stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._sse_thread: threading.Thread | None = None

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
        self._sse_thread = None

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
                    with urllib.request.urlopen(events_url, timeout=30) as resp:
                        for raw_line in resp:
                            if self._stop_evt.is_set() or stop_evt.is_set():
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
        self._thread = None
        self._sse_thread = None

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
                    self.peers[peer_url] = {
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
                        "last_seen": int(now),
                    }
            except (socket.timeout, ValueError, KeyError, OSError):
                continue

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
                except (socket.timeout, ValueError, KeyError, OSError):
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
        """Pull custom_seasons from a primary peer into local MemDatabase."""
        if db is None or not peer_url:
            return 0
        try:
            url = f"{peer_url.rstrip('/')}/api/seasonal/custom"
            with urllib.request.urlopen(url, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            seasons = data.get("custom_seasons")
            if isinstance(seasons, dict):
                db.save_custom_seasons(seasons)
                return len(seasons)
        except Exception as exc:
            log(f"Seasonal peer sync failed ({peer_url}): {exc}", -1)
        return 0

    @staticmethod
    def push_seasonal_to_peers(peers: list[dict[str, Any]], custom_seasons: dict[str, Any]) -> None:
        """Best-effort async push of custom_seasons to enabled LAN peers."""
        if not peers:
            return
        body = json.dumps({"custom_seasons": custom_seasons}).encode("utf-8")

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
            d_cnt = db.restore_durations(durs) if isinstance(durs, dict) and durs else 0
            t_cnt = db.save_trailers(trls) if isinstance(trls, list) and trls else 0
            return {"durations": d_cnt, "trailers": t_cnt}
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

    def _fetch_peer_text(self, peer_url: str, feed_path: str, ttl_sec: float = 120.0) -> str:
        """Fetch and briefly cache a peer's raw M3U/XMLTV/genres feed (?peer_raw=1)."""
        key = f"{peer_url.rstrip('/')}/{feed_path.lstrip('/')}"
        now = time.monotonic()
        hit = self._peer_feed_cache.get(key)
        if hit and (now - hit[0]) < ttl_sec:
            return hit[1]
        try:
            req = urllib.request.Request(
                f"{key}?peer_raw=1",
                headers={"Accept-Encoding": "gzip, identity"},
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                raw = resp.read()
                enc = (resp.headers.get("Content-Encoding") or "").lower()
            if enc == "gzip" or raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            txt = raw.decode("utf-8", errors="replace")
            if len(self._peer_feed_cache) > 12:
                self._peer_feed_cache.clear()
            self._peer_feed_cache[key] = (now, txt)
            return txt
        except Exception:
            return ""

    @staticmethod
    def _peer_tag(peer_url: str) -> str:
        return hashlib.md5(peer_url.encode("utf-8")).hexdigest()[:6]

    @staticmethod
    def is_peer_enabled_for_lineup(peer_url: str) -> bool:
        raw = str(get_setting("Disabled_Peers", "") or "")
        disabled = {u.strip().rstrip("/") for u in raw.replace(",", "|").split("|") if u.strip()}
        return peer_url.strip().rstrip("/") not in disabled

    def _active_lineup_peers(self) -> list[dict[str, Any]]:
        return [
            p
            for p in self.list_peers()
            if is_peer_share_verified(p)[0] and self.is_peer_enabled_for_lineup(str(p.get("url") or ""))
        ]

    def merge_peer_m3u(self, base_gz: bytes, group_filter: str | None = None) -> bytes:
        """Temporarily append online peers' M3U entries under friendly-name groups."""
        peers = self._active_lineup_peers()
        if not peers:
            return base_gz
        try:
            base_txt = gzip.decompress(base_gz).decode("utf-8", errors="replace")
        except Exception:
            return base_gz

        extra_lines: list[str] = []
        for p in peers[:3]:
            purl = str(p.get("url") or "").rstrip("/")
            pname = str(p.get("name") or "Peer").strip()
            if not purl:
                continue
            if group_filter and group_filter != pname:
                continue
            txt = self._fetch_peer_text(purl, M3UFLE)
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
                    if 'group-title="' in s:
                        s = re.sub(r'group-title="[^"]*"', f'group-title="{pname}"', s)
                    else:
                        s = s.replace(",", f' group-title="{pname}",', 1)
                    extra_lines.append(s)
                elif skip_next_url:
                    if not s.startswith("#"):
                        skip_next_url = False
                    continue
                else:
                    extra_lines.append(s)
        if not extra_lines:
            return base_gz
        merged = (base_txt.rstrip() + "\n" + "\n".join(extra_lines) + "\n").encode("utf-8")
        return gzip.compress(merged, compresslevel=5)

    def merge_peer_xmltv(self, base_gz: bytes) -> bytes:
        """Temporarily append online peers' XMLTV channels & programmes with prefixed IDs."""
        peers = self._active_lineup_peers()
        if not peers:
            return base_gz
        try:
            base_txt = gzip.decompress(base_gz).decode("utf-8", errors="replace")
        except Exception:
            return base_gz
        end_idx = base_txt.rfind("</tv>")
        if end_idx < 0:
            return base_gz

        chunks: list[str] = []
        for p in peers[:3]:
            purl = str(p.get("url") or "").rstrip("/")
            if not purl:
                continue
            txt = self._fetch_peer_text(purl, XMLTVFLE)
            if not txt:
                continue
            s_idx = txt.find("<channel ")
            if s_idx < 0:
                s_idx = txt.find("<programme ")
            e_idx = txt.rfind("</tv>")
            if s_idx < 0 or e_idx <= s_idx:
                continue
            body = txt[s_idx:e_idx]
            tag = self._peer_tag(purl)
            body = re.sub(r'(<channel\s+id=")([^"]+)(")', rf'\1peer_{tag}_\2\3', body)
            body = re.sub(r'(channel=")([^"]+)(")', rf'\1peer_{tag}_\2\3', body)
            chunks.append(body)
        if not chunks:
            return base_gz
        merged = (base_txt[:end_idx] + "\n".join(chunks) + "\n</tv>\n").encode("utf-8")
        chunks.clear()
        return gzip.compress(merged, compresslevel=5)

    def merge_peer_genres(self, base_gz: bytes) -> bytes:
        """Temporarily append unique genre entries from online peers."""
        peers = self._active_lineup_peers()
        if not peers:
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
        for p in peers[:3]:
            purl = str(p.get("url") or "").rstrip("/")
            if not purl:
                continue
            txt = self._fetch_peer_text(purl, GENREFLE)
            if not txt:
                continue
            for m in re.finditer(r'(<genre\b[^>]*>([^<]+)</genre>)', txt):
                if m.group(2) not in existing:
                    existing.add(m.group(2))
                    add_lines.append("  " + m.group(1))
        if not add_lines:
            return base_gz
        merged = (base_txt[:end_idx] + "\n".join(add_lines) + "\n</genres>\n").encode("utf-8")
        return gzip.compress(merged, compresslevel=5)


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
