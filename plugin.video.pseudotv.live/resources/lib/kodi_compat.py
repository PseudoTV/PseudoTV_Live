"""Lightweight Kodi compatibility layer with pure-Python test fallbacks."""

import os
import json
import time
import logging
import tempfile
from pathlib import Path

from .constants import ADDON_ID

_LOGGER = logging.getLogger("pseudotv.mem")

try:
    import xbmc
    import xbmcaddon
    import xbmcgui
    import xbmcplugin
    import xbmcvfs
    IN_KODI = True
except ImportError:
    IN_KODI = False
    xbmc = None
    xbmcaddon = None
    xbmcgui = None
    xbmcplugin = None
    xbmcvfs = None


class _FallbackSettings:
    """In-memory settings store for non-Kodi environments and unit tests."""
    _store: dict[str, str] = {}

    def get(self, key: str, default: str = "") -> str:
        return self._store.get(key, default)

    def set(self, key: str, value: str) -> None:
        self._store[key] = str(value)


_FALLBACK_SETTINGS = _FallbackSettings()
_FALLBACK_PROPS: dict[str, str] = {}


def log(msg: str, level: int = 0) -> None:
    """Log message to Kodi log or Python logger."""
    if IN_KODI:
        xbmc_level = xbmc.LOGINFO if level == 0 else (xbmc.LOGDEBUG if level < 0 else xbmc.LOGERROR)
        xbmc.log(f"[{ADDON_ID}] {msg}", xbmc_level)
    else:
        if level > 0:
            _LOGGER.error(msg)
        elif level < 0:
            _LOGGER.debug(msg)
        else:
            _LOGGER.info(msg)


def translate_path(path: str) -> str:
    """Resolve Kodi special:// paths or return local path in test mode."""
    if IN_KODI:
        return xbmcvfs.translatePath(path)
    if path.startswith("special://profile/addon_data/"):
        rel = path.replace("special://profile/addon_data/", "")
        base = os.path.join(tempfile.gettempdir(), "pseudotv_mem_data", rel)
        os.makedirs(base, exist_ok=True)
        return base
    if path.startswith("special://"):
        rel = path.split("://", 1)[1]
        base = os.path.join(tempfile.gettempdir(), "pseudotv_mem_data", rel)
        os.makedirs(os.path.dirname(base), exist_ok=True)
        return base
    return path


def get_addon_data_dir() -> str:
    """Return writable addon_data directory."""
    if IN_KODI:
        addon = xbmcaddon.Addon(ADDON_ID)
        path = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
    else:
        path = os.path.join(tempfile.gettempdir(), "pseudotv_mem_data", ADDON_ID)
    os.makedirs(path, exist_ok=True)
    return path


def get_addon_path() -> str:
    """Return addon installation root directory."""
    if IN_KODI:
        return xbmcvfs.translatePath(xbmcaddon.Addon(ADDON_ID).getAddonInfo("path"))
    return str(Path(__file__).resolve().parents[2])


def get_setting(key: str, default: str = "") -> str:
    if IN_KODI:
        val = xbmcaddon.Addon(ADDON_ID).getSetting(key)
        return val if val != "" else default
    return _FALLBACK_SETTINGS.get(key, default)


def get_setting_bool(key: str, default: bool = False) -> bool:
    val = get_setting(key, "")
    if val == "":
        return default
    return val.lower() in ("true", "1", "yes")


def get_setting_int(key: str, default: int = 0) -> int:
    val = get_setting(key, "")
    if val == "":
        return default
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return default


def set_setting(key: str, value) -> None:
    if IN_KODI:
        xbmcaddon.Addon(ADDON_ID).setSetting(key, str(value))
    else:
        _FALLBACK_SETTINGS.set(key, str(value))


def get_property(key: str, window_id: int = 10000) -> str:
    if IN_KODI:
        return xbmcgui.Window(window_id).getProperty(f"{ADDON_ID}.{key}")
    return _FALLBACK_PROPS.get(f"{window_id}:{key}", "")


def set_property(key: str, value: str, window_id: int = 10000) -> None:
    if IN_KODI:
        xbmcgui.Window(window_id).setProperty(f"{ADDON_ID}.{key}", str(value))
    else:
        _FALLBACK_PROPS[f"{window_id}:{key}"] = str(value)


def clear_property(key: str, window_id: int = 10000) -> None:
    if IN_KODI:
        xbmcgui.Window(window_id).clearProperty(f"{ADDON_ID}.{key}")
    else:
        _FALLBACK_PROPS.pop(f"{window_id}:{key}", None)


def get_info_label(label: str) -> str:
    if IN_KODI:
        return xbmc.getInfoLabel(label)
    return ""


def get_info_bool(cond: str) -> bool:
    if IN_KODI:
        return bool(xbmc.getCondVisibility(cond))
    return False


def execute_builtin(cmd: str) -> None:
    if IN_KODI:
        xbmc.executebuiltin(cmd)
    else:
        log(f"execute_builtin (stub): {cmd}", -1)


def execute_jsonrpc(payload: dict) -> dict:
    if IN_KODI:
        raw = xbmc.executeJSONRPC(json.dumps(payload))
        return json.loads(raw) if raw else {}
    return {"jsonrpc": "2.0", "id": payload.get("id", 1), "result": {}}


def notify(heading: str, message: str, time_ms: int = 4000) -> None:
    if IN_KODI:
        xbmcgui.Dialog().notification(heading, message, time=time_ms)
    else:
        log(f"NOTIFY [{heading}]: {message}")


def get_monitor():
    if IN_KODI:
        return xbmc.Monitor()
    return _StubMonitor()


class _StubMonitor:
    def __init__(self):
        self._aborted = False

    def abortRequested(self) -> bool:
        return self._aborted

    def waitForAbort(self, timeout: float = 1.0) -> bool:
        time.sleep(min(timeout, 0.05))
        return self._aborted

    def abort(self) -> None:
        self._aborted = True
