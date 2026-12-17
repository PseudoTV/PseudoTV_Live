"""Kodi native & Web Channel Manager UI helpers for PseudoTV Live MEM Edition."""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from .constants import DEFAULT_PROXY_HOST, DEFAULT_PROXY_PORT
from .kodi_compat import IN_KODI, get_property, log, notify

try:
    import xbmcgui
except ImportError:
    xbmcgui = None


def get_proxy_base_url() -> str:
    port_str = get_property("proxy_port")
    port = int(port_str) if port_str.isdigit() else DEFAULT_PROXY_PORT
    return f"http://{DEFAULT_PROXY_HOST}:{port}"


def open_manager() -> None:
    """Open interactive Kodi Channel Manager or display Web Manager URL."""
    base_url = get_proxy_base_url()
    if not IN_KODI or xbmcgui is None:
        log(f"Channel Manager available at {base_url}/manager")
        return

    try:
        with urllib.request.urlopen(f"{base_url}/api/channels", timeout=3) as resp:
            data: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
        channels = data.get("channels", [])
        labels = [
            f"{c['number']} - {c['name']} ({c.get('now_playing') or 'Idle'})"
            for c in channels
        ]
        labels.append(f"[Web Manager: {base_url}/manager]")
        labels.append("[Rebuild All Channels]")

        idx = xbmcgui.Dialog().select("PseudoTV Live MEM — Channels", labels)
        if idx == len(labels) - 1:
            req = urllib.request.Request(f"{base_url}/api/rebuild", data=b"{}", method="POST")
            urllib.request.urlopen(req, timeout=10).read()
            notify("PseudoTV Live MEM", "Rebuilt all channels")
        elif idx == len(labels) - 2:
            xbmcgui.Dialog().ok("Web Channel Manager", f"Open in browser:\n{base_url}/manager")
    except Exception as exc:
        log(f"Manager error: {exc}", 1)
        notify("PseudoTV Live MEM", f"Manager unavailable ({base_url})")
