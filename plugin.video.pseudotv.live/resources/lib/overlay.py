"""Lightweight channel bug & info overlay controller for MEM Edition."""

from __future__ import annotations

from .kodi_compat import IN_KODI, get_setting_bool, log

try:
    import xbmcgui
except ImportError:
    xbmcgui = None


class OverlayController:
    """Manages Kodi overlay state (channel bug, OnInfo, OnNext)."""

    def __init__(self) -> None:
        self.enabled = get_setting_bool("Overlay_Enable", True)
        self.channel_bug = get_setting_bool("Enable_ChannelBug", True)
        self.active = False

    def show(self, channel_name: str = "", title: str = "") -> None:
        if not self.enabled:
            return
        self.active = True
        if IN_KODI and xbmcgui is not None:
            log(f"Overlay show: {channel_name} - {title}", -1)

    def hide(self) -> None:
        self.active = False
