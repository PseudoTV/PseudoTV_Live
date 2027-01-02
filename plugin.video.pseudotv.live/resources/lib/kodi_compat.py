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

"""Lightweight Kodi compatibility layer with pure-Python test fallbacks."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import OrderedDict, deque
from pathlib import Path
from typing import ClassVar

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
    _store: ClassVar[dict[str, str]] = {}

    def get(self, key: str, default: str = "") -> str:
        return self._store.get(key, default)

    def set(self, key: str, value: str) -> None:
        self._store[key] = str(value)


_FALLBACK_SETTINGS = _FallbackSettings()
_FALLBACK_PROPS: dict[str, str] = {}
_LOG_RING_LOCK = threading.Lock()
_RECENT_LOGS: deque[str] = deque(maxlen=200)


def _record_log(level: int, msg: str) -> None:
    tag = "ERROR" if level > 0 else ("DEBUG" if level < 0 else "INFO")
    ts = time.strftime("%H:%M:%S")
    with _LOG_RING_LOCK:
        _RECENT_LOGS.append(f"[{ts}] [{tag}] {msg}")


def get_recent_logs(level_filter: str = "all") -> list[str]:
    """Return recent in-memory PseudoTV Live log lines."""
    with _LOG_RING_LOCK:
        items = list(_RECENT_LOGS)
    lf = (level_filter or "all").lower()
    if lf == "error":
        return [x for x in items if "[ERROR]" in x]
    if lf == "debug":
        return [x for x in items if "[DEBUG]" in x]
    return items


def read_kodi_log_tail(mode: str = "pseudotv", max_bytes: int = 65536, max_lines: int = 160) -> tuple[str, list[str]]:
    """Read tail of kodi.log (<=64KB) filtered by mode ('pseudotv', 'errors', or 'all')."""
    log_path = translate_path("special://logpath/kodi.log")
    if not log_path or not os.path.isfile(log_path):
        return log_path, []
    try:
        size = os.path.getsize(log_path)
        with open(log_path, "rb") as fh:
            if size > max_bytes:
                fh.seek(size - max_bytes)
            raw = fh.read().decode("utf-8", errors="replace")
        lines = raw.splitlines()
        if size > max_bytes and lines:
            lines = lines[1:]
        m = (mode or "pseudotv").lower()
        if m == "errors":
            lines = [ln for ln in lines if " error <" in ln.lower() or " warning <" in ln.lower() or "[error]" in ln.lower() or "traceback" in ln.lower()]
        elif m == "pseudotv":
            lines = [ln for ln in lines if "pseudotv" in ln.lower() or "iptvsimple" in ln.lower()]
        return log_path, lines[-max_lines:]
    except Exception:
        return log_path, []


def log(msg: str, level: int = 0) -> None:
    """Log message to Kodi log or Python logger (honours Debug_Enable)."""
    _record_log(level, msg)
    if IN_KODI:
        if level < 0 and get_setting_bool("Debug_Enable", False):
            xbmc_level = xbmc.LOGINFO
        elif level == 0:
            xbmc_level = xbmc.LOGINFO
        elif level < 0:
            xbmc_level = xbmc.LOGDEBUG
        else:
            xbmc_level = xbmc.LOGERROR
        xbmc.log(f"[{ADDON_ID}] {msg}", xbmc_level)
    else:
        if level > 0:
            _LOGGER.error(msg)
        elif level < 0:
            _LOGGER.debug(msg)
        else:
            _LOGGER.info(msg)


_PATH_SUB_CACHE: tuple[str, float, list[tuple[str, str]]] | None = None


def _raw_translate_path(path: str) -> str:
    """Translate Kodi special:// paths without applying advancedsettings pathsubstitution."""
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


def _load_path_substitutions() -> list[tuple[str, str]]:
    """Parse <pathsubstitution> rules from Kodi's advancedsettings.xml (mtime-cached)."""
    global _PATH_SUB_CACHE
    adv_path = _raw_translate_path("special://profile/advancedsettings.xml")
    if not adv_path or not os.path.isfile(adv_path):
        _PATH_SUB_CACHE = None
        return []
    try:
        mtime = os.path.getmtime(adv_path)
    except OSError:
        return []
    if _PATH_SUB_CACHE is not None and _PATH_SUB_CACHE[0] == adv_path and _PATH_SUB_CACHE[1] == mtime:
        return _PATH_SUB_CACHE[2]
    subs: list[tuple[str, str]] = []
    try:
        root = ET.parse(adv_path).getroot()
        for sub_el in root.findall(".//pathsubstitution/substitute"):
            frm = (sub_el.findtext("from") or "").strip()
            to = (sub_el.findtext("to") or "").strip()
            if frm and to:
                subs.append((frm, to))
    except Exception:
        subs = []
    subs.sort(key=lambda pair: len(pair[0]), reverse=True)
    _PATH_SUB_CACHE = (adv_path, mtime, subs)
    return subs


def apply_path_substitutions(path: str) -> str:
    """Rewrite a path using Kodi advancedsettings.xml <pathsubstitution> rules if matched."""
    raw = str(path or "").strip()
    if not raw:
        return raw
    subs = _load_path_substitutions()
    if not subs:
        return raw
    norm_raw = raw.replace("\\", "/")
    low_raw = norm_raw.lower()
    for frm, to in subs:
        norm_from = frm.replace("\\", "/").rstrip("/")
        low_from = norm_from.lower()
        if not low_from:
            continue
        if low_raw == low_from or low_raw.startswith(low_from + "/"):
            rest = norm_raw[len(norm_from) :].lstrip("/")
            base_to = to.rstrip("/\\")
            if "://" in base_to:
                return f"{base_to}/{rest}" if rest else base_to
            return os.path.join(base_to, *rest.split("/")) if rest else base_to
    return raw


def translate_path(path: str) -> str:
    """Resolve Kodi special:// paths (honoring advancedsettings pathsubstitution)."""
    sub = apply_path_substitutions(path)
    return _raw_translate_path(sub)


def vfs_listdir(path: str) -> tuple[list[str], list[str]]:
    """List (dirs, files) for a local, special://, or path-substituted/VFS directory."""
    candidates = [path]
    sub = apply_path_substitutions(path)
    if sub and sub != path:
        candidates.insert(0, sub)

    if IN_KODI and xbmcvfs is not None:
        for cand in (path, sub) if sub != path else (path,):
            try:
                dirs, files = xbmcvfs.listdir(cand)
                if dirs or files:
                    return list(dirs), list(files)
            except Exception:
                pass

    for cand in candidates:
        local = _raw_translate_path(cand)
        if local and os.path.isdir(local):
            dirs_out: list[str] = []
            files_out: list[str] = []
            try:
                for entry in os.listdir(local):
                    full = os.path.join(local, entry)
                    if os.path.isdir(full):
                        dirs_out.append(entry)
                    else:
                        files_out.append(entry)
                return dirs_out, files_out
            except OSError:
                continue
    return [], []


def vfs_read_text(path: str) -> str:
    """Read UTF-8 text from a local, special://, or path-substituted/VFS file."""
    candidates = [path]
    sub = apply_path_substitutions(path)
    if sub and sub != path:
        candidates.insert(0, sub)

    for cand in candidates:
        local = _raw_translate_path(cand)
        if local and os.path.isfile(local):
            try:
                with open(local, encoding="utf-8", errors="replace") as fh:
                    return fh.read()
            except OSError:
                pass

    if IN_KODI and xbmcvfs is not None:
        for cand in (path, sub) if sub != path else (path,):
            try:
                fh = xbmcvfs.File(cand)
                try:
                    raw = fh.readBytes() if hasattr(fh, "readBytes") else fh.read()
                finally:
                    fh.close()
                if isinstance(raw, (bytes, bytearray)):
                    return bytes(raw).decode("utf-8", errors="replace")
                if isinstance(raw, str) and raw:
                    return raw
            except Exception:
                continue
    return ""


def get_addon_data_dir() -> str:
    """Return writable addon_data directory."""
    if IN_KODI:
        try:
            addon = xbmcaddon.Addon(ADDON_ID)
            path = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
        except RuntimeError:
            path = os.path.join(tempfile.gettempdir(), "pseudotv_mem_data", ADDON_ID)
    else:
        path = os.path.join(tempfile.gettempdir(), "pseudotv_mem_data", ADDON_ID)
    os.makedirs(path, exist_ok=True)
    return path


def get_addon_path() -> str:
    """Return addon installation root directory."""
    if IN_KODI:
        try:
            return xbmcvfs.translatePath(xbmcaddon.Addon(ADDON_ID).getAddonInfo("path"))
        except RuntimeError:
            pass
    return str(Path(__file__).resolve().parents[2])


def get_setting(key: str, default: str = "") -> str:
    if IN_KODI:
        try:
            val = xbmcaddon.Addon(ADDON_ID).getSetting(key)
            return val if val != "" else default
        except RuntimeError:
            return default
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
        try:
            xbmcaddon.Addon(ADDON_ID).setSetting(key, str(value))
        except RuntimeError:
            pass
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


def detect_lan_ip() -> str:
    """Return this host's primary LAN IPv4 address, falling back to hostname or 127.0.0.1."""
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return str(sock.getsockname()[0])
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


def detect_friendly_name(explicit: str = "") -> str:
    """Return custom Remote_NAME / Kodi FriendlyName (rejecting 'Kodi' / 'localhost'), else system hostname."""
    import socket

    invalid = {"kodi", "localhost", "localhost.localdomain", "127.0.0.1", "::1"}
    for cand in (
        explicit,
        get_setting("Remote_NAME", ""),
        get_info_label("System.FriendlyName") if IN_KODI else "",
        socket.gethostname(),
    ):
        val = (cand or "").strip()
        if val and val.lower() not in invalid:
            return val
    return "PseudoTV"


def get_info_bool(cond: str) -> bool:
    if IN_KODI:
        return bool(xbmc.getCondVisibility(cond))
    return False


def youtube_plugin_url(video_id: str) -> str:
    """Build a Kodi playable URL for the user's installed YouTube addon (defaulting to plugin.video.youtube)."""
    yid = str(video_id or "").strip()
    if not yid:
        return ""
    if IN_KODI:
        if get_info_bool("System.HasAddon(plugin.video.youtube)") and get_info_bool("System.AddonIsEnabled(plugin.video.youtube)"):
            return f"plugin://plugin.video.youtube/play/?video_id={yid}"
        if get_info_bool("System.HasAddon(plugin.video.tubed)") and get_info_bool("System.AddonIsEnabled(plugin.video.tubed)"):
            return f"plugin://plugin.video.tubed/?mode=play&video_id={yid}"
        if get_info_bool("System.HasAddon(plugin.video.invidious)") and get_info_bool("System.AddonIsEnabled(plugin.video.invidious)"):
            return f"plugin://plugin.video.invidious/?action=video&videoId={yid}"
    return f"plugin://plugin.video.youtube/play/?video_id={yid}"


_HTTP_CONDITIONAL_CACHE: OrderedDict[str, tuple[str, str, bytes]] = OrderedDict()
_HTTP_CONDITIONAL_BYTES = 0
_HTTP_CACHE_MAX_BYTES = 4 * 1024 * 1024
_HTTP_CONDITIONAL_LOCK = threading.Lock()


def conditional_http_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 7.0,
) -> tuple[bytes, bool]:
    """Fetch URL with ETag/Last-Modified conditional caching (4 MB LRU cap); returns (body_bytes, from_cache_304)."""
    global _HTTP_CONDITIONAL_BYTES
    hdrs = dict(headers or {})
    with _HTTP_CONDITIONAL_LOCK:
        cached = _HTTP_CONDITIONAL_CACHE.get(url)
        if cached is not None:
            _HTTP_CONDITIONAL_CACHE.move_to_end(url)
    if cached:
        etag, last_mod, _ = cached
        if etag:
            hdrs.setdefault("If-None-Match", etag)
        if last_mod:
            hdrs.setdefault("If-Modified-Since", last_mod)
    req = urllib.request.Request(url, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            etag_val = str(resp.headers.get("ETag") or "").strip()
            lm_val = str(resp.headers.get("Last-Modified") or "").strip()
            if (etag_val or lm_val) and len(body) <= 512 * 1024:
                with _HTTP_CONDITIONAL_LOCK:
                    old = _HTTP_CONDITIONAL_CACHE.pop(url, None)
                    if old is not None:
                        _HTTP_CONDITIONAL_BYTES -= len(old[2])
                    _HTTP_CONDITIONAL_CACHE[url] = (etag_val, lm_val, body)
                    _HTTP_CONDITIONAL_BYTES += len(body)
                    while (_HTTP_CONDITIONAL_BYTES > _HTTP_CACHE_MAX_BYTES or len(_HTTP_CONDITIONAL_CACHE) > 256) and _HTTP_CONDITIONAL_CACHE:
                        _, (_, _, ev_body) = _HTTP_CONDITIONAL_CACHE.popitem(last=False)
                        _HTTP_CONDITIONAL_BYTES -= len(ev_body)
            return body, False
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and cached is not None:
            return cached[2], True
        raise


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


_LAST_NOTIFY: tuple[float, str] = (0.0, "")
_NOTIFY_LOCK = threading.Lock()

NOTIFY_STYLES: dict[str, tuple[str, int]] = {
    "info": ("FF5DADE2", 3500),
    "success": ("FF2EA043", 3500),
    "warn": ("FFF5B041", 4500),
    "error": ("FFE74C3C", 5500),
    "ai": ("FFBB8FCE", 4000),
    "dvr": ("FF48C9B0", 4000),
    "unknown": ("FF7F8C8D", 4000),
}


def _infer_notify_level(heading: str, message: str) -> str:
    low_h = (heading or "").lower()
    low_m = (message or "").lower()
    if any(w in low_m for w in ("failed", "error", "unavailable", "incorrect")):
        return "error"
    if any(w in low_m for w in ("no ", "cannot", "warning", "empty")):
        return "warn"
    if "ai" in low_h or "openrouter" in low_m:
        return "ai"
    if any(w in low_m for w in ("record", "timer", "dvr", "watch reminder")):
        return "dvr"
    if any(w in low_m for w in ("ready", "saved", "created", "added", "complete", "rebuilt", "linked", "imported", "reset")):
        return "success"
    return "info"


def notify(
    heading: str,
    message: str,
    time_ms: int = 0,
    icon: str = "",
    force: bool = False,
    level: str = "",
) -> None:
    global _LAST_NOTIFY
    if not force and not get_setting_bool("Enable_Notifications", True):
        return
    lvl = level if level in NOTIFY_STYLES else _infer_notify_level(heading, message)
    color, default_ms = NOTIFY_STYLES[lvl]
    dur_ms = time_ms if time_ms > 0 else default_ms

    now = time.monotonic()
    key = f"{lvl}:{heading}:{message}"
    with _NOTIFY_LOCK:
        if _LAST_NOTIFY[1] == key and (now - _LAST_NOTIFY[0]) < 2.5:
            return
        _LAST_NOTIFY = (now, key)

    if IN_KODI:
        if not icon:
            cand = os.path.join(get_addon_path(), "resources", "skins", "default", "media", "logo.png")
            if os.path.isfile(cand):
                icon = cand
        is_brand = (heading or "").strip().lower() in ("pseudotv", "pseudotv live")
        colored_head = heading if is_brand else f"[COLOR {color}][B]{heading}[/B][/COLOR]"
        has_dot = message.lstrip().startswith("[COLOR ") and "●[/COLOR]" in message[:32]
        colored_msg = message if has_dot else f"[COLOR {color}]●[/COLOR] {message}"
        xbmcgui.Dialog().notification(
            colored_head,
            colored_msg,
            icon=icon,
            time=dur_ms,
            sound=(lvl == "error"),
        )
    else:
        log(f"NOTIFY [{lvl.upper()}] [{heading}]: {message}")


class BackgroundProgress:
    """Non-blocking Kodi DialogProgressBG wrapper with optional lazy delay to avoid flicker."""

    def __init__(self, heading: str = "PseudoTV Live", message: str = "", delay_sec: float = 0.0) -> None:
        self.heading = heading
        self.initial_message = message
        self.delay_sec = max(0.0, float(delay_sec))
        self._t0 = time.monotonic()
        self._dlg = None
        self._created = False
        self._closed = False
        if self.delay_sec == 0.0:
            self._ensure_created(message)

    @staticmethod
    def _is_playing() -> bool:
        if not IN_KODI or xbmc is None:
            return False
        try:
            player = xbmc.Player()
            return bool(player.isPlayingVideo() or player.isPlaying())
        except Exception:
            return False

    def _hide_dialog(self) -> None:
        if self._dlg is not None:
            try:
                self._dlg.close()
            except Exception:
                pass
            self._dlg = None
        self._created = False

    def _ensure_created(self, message: str = "") -> None:
        if self._created or self._closed or not IN_KODI or self._is_playing():
            return
        try:
            dlg = xbmcgui.DialogProgressBG()
            dlg.create(self.heading, message or self.initial_message)
            self._dlg = dlg
            self._created = True
        except Exception:
            self._dlg = None

    def update(self, percent: int, heading: str | None = None, message: str = "") -> None:
        if self._closed or not IN_KODI:
            return
        if self._is_playing():
            if self._dlg is not None:
                self._hide_dialog()
            return
        if not self._created:
            if (time.monotonic() - self._t0) < self.delay_sec:
                return
            self._ensure_created(message)
        if self._dlg is None:
            return
        pct = max(0, min(100, int(percent)))
        try:
            if heading is not None:
                self._dlg.update(pct, heading, message)
            else:
                self._dlg.update(pct, self.heading, message)
        except Exception:
            pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._dlg is not None:
            try:
                self._dlg.close()
            except Exception:
                pass
            self._dlg = None

    def __enter__(self) -> "BackgroundProgress":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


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
