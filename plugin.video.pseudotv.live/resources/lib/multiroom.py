"""Lightweight UDP peer discovery & HTTP sync for Multiroom MEM Edition."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request
from typing import Any

from .constants import DISCOVERY_MAGIC, DISCOVERY_PORT
from .kodi_compat import log
from .mem_store import ChannelConfig, MemStore


class MultiroomSync:
    """UDP LAN peer discovery + HTTP channel config sync."""

    def __init__(self, proxy_port: int, instance_name: str = "PseudoTV-MEM") -> None:
        self.proxy_port = proxy_port
        self.instance_name = instance_name
        self.peers: dict[str, dict[str, Any]] = {}
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None

    def start_beacon(self) -> None:
        """Listen for peer beacons and broadcast presence periodically."""
        if self._thread is not None:
            return
        self._stop_evt.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="ptvl-multiroom", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        self._thread = None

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

        last_bcast = 0.0
        payload = json.dumps(
            {
                "magic": DISCOVERY_MAGIC.decode("ascii"),
                "name": self.instance_name,
                "port": self.proxy_port,
            }
        ).encode("utf-8")

        while not self._stop_evt.is_set():
            now = time.time()
            if now - last_bcast >= 15.0:
                try:
                    sock.sendto(payload, ("255.255.255.255", DISCOVERY_PORT))
                except OSError:
                    pass
                last_bcast = now

            try:
                data, addr = sock.recvfrom(1024)
                info = json.loads(data.decode("utf-8"))
                if info.get("magic") == DISCOVERY_MAGIC.decode("ascii"):
                    peer_url = f"http://{addr[0]}:{int(info['port'])}"
                    self.peers[addr[0]] = {
                        "name": info.get("name", addr[0]),
                        "url": peer_url,
                        "last_seen": int(now),
                    }
            except (socket.timeout, ValueError, KeyError, OSError):
                continue

        sock.close()

    @staticmethod
    def pull_from_peer(peer_url: str, store: MemStore) -> int:
        """Pull channel definitions from a primary MEM peer via /api/export."""
        url = f"{peer_url.rstrip('/')}/api/export"
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        count = 0
        for item in data.get("channels", []):
            store.upsert_channel(ChannelConfig.from_dict(item), mark_dirty=True)
            count += 1
        return count
