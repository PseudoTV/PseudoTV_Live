"""Pseudo-live playback resolution and plugin URL router."""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from typing import Any
from urllib.parse import parse_qs

from .constants import (
    DEFAULT_PROXY_HOST,
    DEFAULT_PROXY_PORT,
    DEFAULT_SEEK_THRESHOLD,
    DEFAULT_SEEK_TOLERANCE,
    FLAG_LIVE,
)
from .kodi_compat import (
    IN_KODI,
    get_property,
    get_setting_int,
    log,
    notify,
)
from .mem_store import MemStore

try:
    import xbmcgui
    import xbmcplugin
except ImportError:
    xbmcgui = None
    xbmcplugin = None


def compute_seek_offset(
    programme: dict[str, Any],
    now_ts: int | None = None,
    tolerance_sec: int = DEFAULT_SEEK_TOLERANCE,
    threshold_pct: int = DEFAULT_SEEK_THRESHOLD,
) -> int:
    """Compute pseudo-live seek offset in seconds (0 if live, near start, or past threshold)."""
    if not programme:
        return 0
    if int(programme.get("flags", 0)) & FLAG_LIVE:
        return 0

    ts = int(now_ts if now_ts is not None else time.time())
    start = int(programme.get("start", ts))
    dur = max(1, int(programme.get("duration", 1)))
    offset = max(0, ts - start)

    if offset <= tolerance_sec:
        return 0
    if (offset * 100.0 / dur) >= threshold_pct:
        return 0
    return offset


def fetch_now_playing_from_proxy(
    channel_id: str,
    host: str = DEFAULT_PROXY_HOST,
    port: int | None = None,
) -> dict[str, Any] | None:
    """Fetch current programme for channel_id from the running in-memory HTTP proxy."""
    if port is None:
        prop_port = get_property("proxy_port")
        port = int(prop_port) if prop_port.isdigit() else DEFAULT_PROXY_PORT

    url = f"http://{host}:{port}/now/{channel_id}"
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        log(f"Proxy /now/{channel_id} lookup failed: {exc}", 1)
        return None


def resolve_channel_play(
    channel_id: str,
    store: MemStore | None = None,
    now_ts: int | None = None,
) -> dict[str, Any] | None:
    """Resolve playable path and seek offset for a channel."""
    prog = store.get_now_playing(channel_id, now_ts=now_ts) if store else fetch_now_playing_from_proxy(channel_id)
    if not prog or not prog.get("path"):
        return None

    tol = get_setting_int("Seek_Tolerance", DEFAULT_SEEK_TOLERANCE)
    thresh = get_setting_int("Seek_Threshold", DEFAULT_SEEK_THRESHOLD)
    seek_sec = compute_seek_offset(prog, now_ts=now_ts, tolerance_sec=tol, threshold_pct=thresh)
    return {
        "path": prog["path"],
        "title": prog.get("title", ""),
        "subtitle": prog.get("subtitle", ""),
        "plot": prog.get("plot", ""),
        "icon": prog.get("icon", ""),
        "duration": prog.get("duration", 0),
        "seek_seconds": seek_sec,
        "programme": prog,
    }


def handle_plugin_call(argv: list[str] | None = None) -> None:
    """Entry point for plugin://plugin.video.pseudotv.live/."""
    args = argv or sys.argv
    handle = int(args[1]) if len(args) > 1 and args[1].lstrip("-").isdigit() else -1
    query = args[2].lstrip("?") if len(args) > 2 else ""
    params = parse_qs(query)
    mode = params.get("mode", ["menu"])[0]
    channel_id = params.get("channel", [""])[0]

    if mode == "play" and channel_id:
        resolved = resolve_channel_play(channel_id)
        if not resolved:
            notify("PseudoTV Live MEM", f"Nothing scheduled for {channel_id}")
            if IN_KODI and xbmcplugin and handle >= 0:
                xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
            return

        if IN_KODI and xbmcgui and xbmcplugin and handle >= 0:
            li = xbmcgui.ListItem(label=resolved["title"], path=resolved["path"])
            li.setProperty("IsPlayable", "true")
            if resolved["seek_seconds"] > 0:
                li.setProperty("StartOffset", str(resolved["seek_seconds"]))
                li.setProperty("ResumeTime", str(resolved["seek_seconds"]))
            if resolved["icon"]:
                li.setArt({"thumb": resolved["icon"], "icon": resolved["icon"]})
            xbmcplugin.setResolvedUrl(handle, True, li)
        return

    if mode == "manager":
        from .manager_ui import open_manager
        open_manager()
        return

    # Default directory listing in Kodi
    if IN_KODI and xbmcgui and xbmcplugin and handle >= 0:
        li = xbmcgui.ListItem(label="Open Channel Manager")
        xbmcplugin.addDirectoryItem(
            handle,
            "plugin://plugin.video.pseudotv.live/?mode=manager",
            li,
            isFolder=False,
        )
        xbmcplugin.endOfDirectory(handle)
