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
"""Fast pure-Python media container duration parser (MP4/MOV, MKV/WebM, AVI, FLV, TS, NFO, STRM, FFProbe)."""

from __future__ import annotations

import hashlib
import http.cookiejar
import os
import queue
import re
import shutil
import struct
import subprocess
import threading
import urllib.request
from collections import OrderedDict
from typing import Any
from urllib.parse import parse_qs, urlparse

from .kodi_compat import (
    IN_KODI,
    get_setting,
    get_setting_bool,
    get_setting_int,
    log,
    translate_path,
)

try:
    import xbmcvfs
except ImportError:
    xbmcvfs = None


def _read_head(path: str, max_bytes: int = 131072) -> bytes:
    if path.startswith(("http://", "https://", "plugin://", "upnp://", "pvr://")):
        return b""
    if IN_KODI and xbmcvfs is not None:
        try:
            f = xbmcvfs.File(path)
            try:
                return bytes(f.readBytes(max_bytes))
            finally:
                f.close()
        except Exception:
            pass
    local = translate_path(path)
    if os.path.isfile(local):
        try:
            with open(local, "rb") as fh:
                return fh.read(max_bytes)
        except OSError:
            pass
    return b""


def _parse_mp4_duration(data: bytes) -> int:
    """Parse MP4/M4V/MOV `mvhd` atom for exact duration in seconds."""
    idx = data.find(b"mvhd")
    if idx < 0 or idx + 24 > len(data):
        return 0
    version = data[idx + 4]
    if version == 0 and idx + 24 <= len(data):
        timescale, duration = struct.unpack_from(">II", data, idx + 16)
        return int(round(duration / timescale)) if timescale > 0 else 0
    if version == 1 and idx + 36 <= len(data):
        timescale, duration = struct.unpack_from(">IQ", data, idx + 24)
        return int(round(duration / timescale)) if timescale > 0 else 0
    return 0


def _parse_avi_duration(data: bytes) -> int:
    """Parse AVI `avih` header for exact duration in seconds."""
    if len(data) < 64 or data[:4] != b"RIFF":
        return 0
    idx = data.find(b"avih")
    if idx < 0 or idx + 28 > len(data):
        return 0
    us_per_frame, _max_bps, _pad, _flags, total_frames = struct.unpack_from("<IIIII", data, idx + 8)
    if us_per_frame > 0 and total_frames > 0:
        return int(round((us_per_frame * total_frames) / 1_000_000.0))
    return 0


def _read_ebml_uint(data: bytes, offset: int) -> tuple[int, int]:
    """Read an EBML VINT-encoded integer (size/ID) and return (value, new_offset)."""
    if offset >= len(data):
        return 0, offset
    first = data[offset]
    if first == 0:
        return 0, offset + 1
    length = 1
    mask = 0x80
    while length <= 8 and not (first & mask):
        mask >>= 1
        length += 1
    if offset + length > len(data):
        return 0, len(data)
    val = first & (mask - 1)
    for b in data[offset + 1 : offset + length]:
        val = (val << 8) | b
    return val, offset + length


def _parse_mkv_duration(data: bytes) -> int:
    """Parse MKV/WebM TimecodeScale (0x2AD7B1) & Duration float (0x4489) in Info block."""
    if len(data) < 32 or data[:4] != b"\x1a\x45\xdf\xa3":
        return 0
    # Default MKV timecode scale is 1,000,000 ns (1 ms)
    tc_scale = 1_000_000
    ts_idx = data.find(b"\x2a\xd7\xb1")
    if 0 <= ts_idx and ts_idx + 8 <= len(data):
        sz, off = _read_ebml_uint(data, ts_idx + 3)
        if 1 <= sz <= 8 and off + sz <= len(data):
            tc_scale = int.from_bytes(data[off : off + sz], "big")

    dur_idx = data.find(b"\x44\x89")
    if 0 <= dur_idx and dur_idx + 6 <= len(data):
        sz, off = _read_ebml_uint(data, dur_idx + 2)
        if sz == 4 and off + 4 <= len(data):
            (raw_dur,) = struct.unpack_from(">f", data, off)
            return max(0, int(round((raw_dur * tc_scale) / 1_000_000_000.0)))
        if sz == 8 and off + 8 <= len(data):
            (raw_dur,) = struct.unpack_from(">d", data, off)
            return max(0, int(round((raw_dur * tc_scale) / 1_000_000_000.0)))
    return 0


def _read_tail(path: str, max_bytes: int = 131072) -> bytes:
    if path.startswith(("http://", "https://", "plugin://", "upnp://", "pvr://")):
        return b""
    local = translate_path(path)
    if os.path.isfile(local):
        try:
            size = os.path.getsize(local)
            with open(local, "rb") as fh:
                if size > max_bytes:
                    fh.seek(size - max_bytes)
                return fh.read(max_bytes)
        except OSError:
            pass
    if IN_KODI and xbmcvfs is not None:
        try:
            f = xbmcvfs.File(path)
            try:
                size = f.size()
                if size > max_bytes:
                    f.seek(size - max_bytes, 0)
                return bytes(f.readBytes(max_bytes))
            finally:
                f.close()
        except Exception:
            pass
    return b""


def _parse_flv_duration(data: bytes) -> int:
    """Parse FLV AMF0 `onMetaData` duration (seconds) from head bytes."""
    if len(data) < 32 or data[:3] != b"FLV":
        return 0
    idx = data.find(b"duration")
    if idx < 0 or idx + 17 > len(data):
        return 0
    if data[idx + 8] == 0x00:
        (dur,) = struct.unpack_from(">d", data, idx + 9)
        if 0 < dur < 86400 * 7:
            return int(round(dur))
    return 0


def _extract_ts_pcrs(data: bytes) -> list[int]:
    """Extract 90kHz PCR base timestamps from MPEG-TS 188/192-byte packets."""
    pcrs: list[int] = []
    n = len(data)
    if n < 376:
        return pcrs
    stride = 188
    start = -1
    for s in (188, 192):
        for off in range(min(s, n - s * 2)):
            if data[off] == 0x47 and data[off + s] == 0x47 and data[off + 2 * s] == 0x47:
                stride = s
                start = off
                break
        if start >= 0:
            break
    if start < 0:
        return pcrs

    pos = start
    while pos + 12 <= n:
        if data[pos] == 0x47:
            afc = (data[pos + 3] >> 4) & 0x03
            if afc in (2, 3) and pos + 12 <= n:
                afl = data[pos + 4]
                if afl >= 7 and (data[pos + 5] & 0x10):
                    b0, b1, b2, b3, b4 = data[pos + 6 : pos + 11]
                    pcr_base = (b0 << 25) | (b1 << 17) | (b2 << 9) | (b3 << 1) | (b4 >> 7)
                    pcrs.append(pcr_base)
        pos += stride
    return pcrs


def _parse_ts_duration(path: str, head: bytes) -> int:
    """Compute MPEG-TS / M2TS duration from first and last PCR timestamps."""
    first_pcrs = _extract_ts_pcrs(head)
    if not first_pcrs:
        return 0
    tail = _read_tail(path)
    last_pcrs = _extract_ts_pcrs(tail) if tail else []
    if not last_pcrs:
        last_pcrs = first_pcrs
    p0, p1 = first_pcrs[0], last_pcrs[-1]
    if p1 < p0:
        p1 += 1 << 33
    diff = p1 - p0
    return max(0, int(round(diff / 90000.0)))


_NFO_SEC_RE = re.compile(r"<durationinseconds>\s*(\d+)\s*</durationinseconds>", re.IGNORECASE)
_NFO_MIN_RE = re.compile(r"<runtime>\s*(\d+)\s*</runtime>", re.IGNORECASE)


def _parse_nfo_duration(path: str) -> int:
    """Parse sibling <stem>.nfo for <durationinseconds> or <runtime> (minutes)."""
    if path.startswith(("http://", "https://", "plugin://", "upnp://", "pvr://")):
        return 0
    stem, _ext = os.path.splitext(path)
    nfo_path = f"{stem}.nfo"
    raw = ""
    local = translate_path(nfo_path)
    if os.path.isfile(local):
        try:
            with open(local, encoding="utf-8", errors="ignore") as fh:
                raw = fh.read(32768)
        except OSError:
            pass
    elif IN_KODI and xbmcvfs is not None:
        try:
            if xbmcvfs.exists(nfo_path):
                f = xbmcvfs.File(nfo_path)
                try:
                    raw = f.read(32768)
                finally:
                    f.close()
        except Exception:
            pass
    if not raw:
        return 0
    m = _NFO_SEC_RE.search(raw)
    if m:
        return int(m.group(1))
    m = _NFO_MIN_RE.search(raw)
    if m:
        return int(m.group(1)) * 60
    return 0


def _silent_subprocess_kwargs() -> dict[str, Any]:
    """Return Windows-safe kwargs to suppress console window flashes for yt-dlp/ffprobe."""
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 1)
    si.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        "startupinfo": si,
    }


def _parse_ffprobe_duration(path: str) -> int:
    """Optional ffprobe fallback for local files when header/NFO parsing yields 0."""
    local = translate_path(path)
    if not os.path.isfile(local):
        return 0
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0
    try:
        out = subprocess.check_output(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                "-i",
                local,
            ],
            stderr=subprocess.DEVNULL,
            timeout=2.5,
            **_silent_subprocess_kwargs(),
        )
        val = float(out.decode("utf-8", "ignore").strip() or 0)
        return max(0, int(round(val)))
    except Exception:
        return 0


_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YT_LEN_RE = re.compile(r'"lengthSeconds"\s*:\s*"(\d+)"')
_YT_MS_RE = re.compile(r'"approxDurationMs"\s*:\s*"(\d+)"')
_MAX_YT_CACHE = 1024
_MAX_DUR_CACHE = 2048
_YT_DURATION_CACHE: OrderedDict[str, int] = OrderedDict()
_DURATION_LOCK = threading.Lock()
_DURATION_MEM_CACHE: OrderedDict[str, int] = OrderedDict()
_ASPECT_MEM_CACHE: OrderedDict[str, float] = OrderedDict()
_DURATION_DB: Any = None
_KODI_META_QUEUE: queue.Queue[tuple[str, str, int, dict[str, Any]]] = queue.Queue(maxsize=512)
_ENQUEUED_KODI_IDS: set[tuple[str, int]] = set()
_KODI_WORKER_STARTED = False


def _kodi_meta_worker() -> None:
    global _KODI_WORKER_STARTED
    from .kodi_compat import get_monitor
    from .kodi_rpc import KodiRPC

    mon = get_monitor()
    while not mon.abortRequested():
        try:
            method, id_key, dbid, fields = _KODI_META_QUEUE.get(timeout=1.5)
        except queue.Empty:
            with _DURATION_LOCK:
                if _KODI_META_QUEUE.empty():
                    _KODI_WORKER_STARTED = False
                    return
            continue
        try:
            if IN_KODI and fields and not mon.abortRequested():
                KodiRPC.call(method, {id_key: dbid, **fields})
                mon.waitForAbort(0.25)
        except Exception as exc:
            log(f"Low-priority Kodi metadata write failed ({method} {id_key}={dbid}): {exc}", 1)
        finally:
            _KODI_META_QUEUE.task_done()
    with _DURATION_LOCK:
        _KODI_WORKER_STARTED = False


def _enqueue_kodi_meta(method: str, id_key: str, dbid: int, payload: dict[str, Any]) -> bool:
    """Start the background Kodi metadata writer if needed and enqueue a JSON-RPC update."""
    global _KODI_WORKER_STARTED
    with _DURATION_LOCK:
        if not _KODI_WORKER_STARTED:
            t = threading.Thread(target=_kodi_meta_worker, name="ptvl-kodi-meta-writer", daemon=True)
            t.start()
            _KODI_WORKER_STARTED = True
    try:
        _KODI_META_QUEUE.put_nowait((method, id_key, dbid, payload))
        return True
    except queue.Full:
        return False


def enqueue_kodi_duration_write(raw_item: dict[str, Any] | None, duration_sec: int) -> bool:
    """Queue a low-priority Kodi JSON-RPC runtime update for a library movie/episode/musicvideo/song."""
    if not raw_item or duration_sec <= 0:
        return False
    mapping = (
        ("movieid", "VideoLibrary.SetMovieDetails"),
        ("episodeid", "VideoLibrary.SetEpisodeDetails"),
        ("musicvideoid", "VideoLibrary.SetMusicVideoDetails"),
        ("songid", "AudioLibrary.SetSongDetails"),
    )
    target = None
    for id_key, method in mapping:
        val = raw_item.get(id_key)
        if val is not None and int(val or 0) > 0:
            target = (method, id_key, int(val))
            break
    if not target:
        return False
    method, id_key, dbid = target
    dedup_key = (id_key, dbid)
    with _DURATION_LOCK:
        if dedup_key in _ENQUEUED_KODI_IDS:
            return False
        if len(_ENQUEUED_KODI_IDS) > 4096:
            _ENQUEUED_KODI_IDS.clear()
        _ENQUEUED_KODI_IDS.add(dedup_key)
    return _enqueue_kodi_meta(method, id_key, dbid, {"runtime": int(duration_sec)})


def _aspect_cache_key(path: str, overlay_path: str = "", meta_aspect: float = 0.0) -> str:
    """Build aspect cache key scoped by overlay image, file path, and container meta aspect."""
    key = f"{overlay_path}|{path}" if overlay_path else path
    if 0.5 <= float(meta_aspect or 0.0) <= 4.0:
        key = f"{key}|{float(meta_aspect):.2f}"
    return key


def get_cached_aspect(path: str, overlay_path: str = "", meta_aspect: float = 0.0) -> float:
    """Return cached black-bar-verified aspect ratio for (overlay, media path, meta aspect), or 0.0."""
    if not path:
        return 0.0
    ckey = _aspect_cache_key(path, overlay_path=overlay_path, meta_aspect=meta_aspect)
    with _DURATION_LOCK:
        hit = _ASPECT_MEM_CACHE.get(ckey)
        if hit:
            _ASPECT_MEM_CACHE.move_to_end(ckey)
            return hit
    if _DURATION_DB is not None:
        try:
            db_val = float(_DURATION_DB.get_cached_aspect(ckey) or 0.0)
            if 0.5 <= db_val <= 4.0:
                with _DURATION_LOCK:
                    _lru_put(_ASPECT_MEM_CACHE, ckey, db_val, _MAX_DUR_CACHE)
                return db_val
        except Exception:
            pass
    return 0.0


def save_cached_aspect(path: str, aspect: float, overlay_path: str = "", meta_aspect: float = 0.0) -> None:
    """Persist verified aspect ratio in memory LRU and SQLite aspect_cache."""
    if not path or not (0.5 <= float(aspect or 0.0) <= 4.0):
        return
    ckey = _aspect_cache_key(path, overlay_path=overlay_path, meta_aspect=meta_aspect)
    val = round(float(aspect), 2)
    with _DURATION_LOCK:
        _lru_put(_ASPECT_MEM_CACHE, ckey, val, _MAX_DUR_CACHE)
    if _DURATION_DB is not None:
        try:
            _DURATION_DB.save_cached_aspect(ckey, val)
        except Exception:
            pass


def enqueue_kodi_aspect_write(file_path: str, aspect: float) -> bool:
    """Queue a low-priority Kodi library aspect update when Verify_Aspect_Ratio + Kodi storage is enabled."""
    if not file_path or not (0.5 <= float(aspect or 0.0) <= 4.0):
        return False
    if not (get_setting_bool("Verify_Aspect_Ratio", False) and get_setting_int("Store_Aspect_Mode", 0) in (1, 2)):
        return False
    if not IN_KODI:
        return False
    from .kodi_rpc import KodiRPC

    fname = os.path.basename(file_path.replace("\\", "/"))
    if not fname:
        return False
    target = None
    for method, list_key, id_key, set_method in (
        ("VideoLibrary.GetMovies", "movies", "movieid", "VideoLibrary.SetMovieDetails"),
        ("VideoLibrary.GetEpisodes", "episodes", "episodeid", "VideoLibrary.SetEpisodeDetails"),
    ):
        res = KodiRPC.call(
            method,
            {
                "filter": {"field": "filename", "operator": "is", "value": fname},
                "properties": ["file"],
                "limits": {"start": 0, "end": 5},
            },
        )
        for item in res.get(list_key, []):
            if item.get("file") == file_path and int(item.get(id_key) or 0) > 0:
                target = (set_method, id_key, int(item[id_key]))
                break
        if target:
            break
    if not target:
        return False
    set_method, id_key, dbid = target
    return _enqueue_kodi_meta(
        set_method, id_key, dbid, {"streamdetails": {"video": [{"aspect": round(float(aspect), 2)}]}}
    )


def _lru_put(cache: OrderedDict[str, int], key: str, val: int, limit: int) -> None:
    cache[key] = val
    cache.move_to_end(key)
    while len(cache) > limit:
        cache.popitem(last=False)


def set_duration_db(db: Any) -> None:
    """Register MemDatabase instance so parsed durations persist in duration_cache."""
    global _DURATION_DB
    _DURATION_DB = db


def _extract_youtube_id(path: str) -> str:
    """Extract 11-char YouTube video ID from plugin:// or youtube.com / youtu.be URLs."""
    if not path:
        return ""
    low = path.lower()
    if "youtube" not in low and "youtu.be" not in low:
        return ""
    parsed = urlparse(path)
    qs = parse_qs(parsed.query)
    for key in ("video_id", "videoid", "v"):
        vals = qs.get(key)
        if vals and _YT_ID_RE.match(vals[0]):
            return vals[0]
    host = (parsed.netloc or "").lower()
    parts = [p for p in (parsed.path or "").split("/") if p]
    if host.endswith("youtu.be") and parts and _YT_ID_RE.match(parts[0]):
        return parts[0]
    if "youtube.com" in host and len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
        if _YT_ID_RE.match(parts[1]):
            return parts[1]
    return ""


def _parse_youtube_duration_from_html(html: str) -> int:
    m = _YT_LEN_RE.search(html)
    if m:
        return int(m.group(1))
    m_ms = _YT_MS_RE.search(html)
    if m_ms:
        return max(0, int(round(int(m_ms.group(1)) / 1000.0)))
    return 0


def _parse_youtube_duration(path: str) -> int:
    """Fetch YouTube video duration (seconds) using optional Netscape Youtube_Cookies file."""
    vid = _extract_youtube_id(path)
    if not vid:
        return 0
    with _DURATION_LOCK:
        if vid in _YT_DURATION_CACHE:
            _YT_DURATION_CACHE.move_to_end(vid)
            return _YT_DURATION_CACHE[vid]

    handlers: list[Any] = []
    cookies_setting = (get_setting("Youtube_Cookies", "") or "").strip()
    cookies_path = translate_path(cookies_setting) if cookies_setting else ""
    if cookies_path and os.path.isfile(cookies_path):
        try:
            cj = http.cookiejar.MozillaCookieJar(cookies_path)
            cj.load(ignore_discard=True, ignore_expires=True)
            handlers.append(urllib.request.HTTPCookieProcessor(cj))
        except Exception:
            pass

    dur = 0
    if IN_KODI:
        try:
            import xbmc  # type: ignore

            if xbmc.Player().isPlayingVideo():
                return 0
        except Exception:
            pass
    url = f"https://www.youtube.com/watch?v={vid}&hl=en"
    try:
        opener = urllib.request.build_opener(*handlers)
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        with opener.open(req, timeout=4.0) as resp:
            html = resp.read(524288).decode("utf-8", "ignore")
        dur = _parse_youtube_duration_from_html(html)
    except Exception:
        dur = 0

    if dur <= 0:
        for mod_name in ("yt_dlp", "youtube_dl"):
            try:
                yt_mod = __import__(mod_name)
                ydl_cls = getattr(yt_mod, "YoutubeDL", None)
                if ydl_cls is not None:
                    opts: dict[str, Any] = {
                        "quiet": True,
                        "no_warnings": True,
                        "skip_download": True,
                        "socket_timeout": 4,
                    }
                    if cookies_path and os.path.isfile(cookies_path):
                        opts["cookiefile"] = cookies_path
                    with ydl_cls(opts) as ydl:
                        info = ydl.extract_info(url, download=False)
                    if isinstance(info, dict) and int(info.get("duration") or 0) > 0:
                        dur = int(round(float(info["duration"])))
                        break
            except Exception:
                continue

    if dur <= 0:
        ytdlp = shutil.which("yt-dlp")
        if ytdlp and str(url).startswith(("http://", "https://")):
            cmd = [ytdlp, "--no-warnings", "--skip-download", "--print", "duration"]
            if cookies_path and os.path.isfile(cookies_path):
                cmd.extend(["--cookies", cookies_path])
            cmd.extend(["--", url])
            try:
                out = subprocess.check_output(
                    cmd,
                    stderr=subprocess.DEVNULL,
                    timeout=4.0,
                    **_silent_subprocess_kwargs(),
                )
                dur = max(0, int(round(float(out.decode("utf-8", "ignore").strip() or 0))))
            except Exception:
                dur = 0

    with _DURATION_LOCK:
        _lru_put(_YT_DURATION_CACHE, vid, max(0, dur), _MAX_YT_CACHE)
    return dur


def compute_media_fingerprint(path: str, head: bytes | None = None) -> str:
    """Return a rename-resilient fingerprint (yt:<id> or fp:<size>:<md5_head>) for a media path."""
    if not path:
        return ""
    vid = _extract_youtube_id(path)
    if vid:
        return f"yt:{vid}"
    if path.startswith(("http://", "https://", "plugin://", "upnp://", "pvr://")):
        return ""
    size = 0
    if IN_KODI and xbmcvfs is not None:
        try:
            st = xbmcvfs.Stat(path)
            size = int(st.st_size())
        except Exception:
            size = 0
    if size <= 0:
        local = translate_path(path)
        if os.path.isfile(local):
            try:
                size = os.path.getsize(local)
            except OSError:
                size = 0
    if size <= 0:
        return ""
    sample = head[:65536] if head is not None else _read_head(path, 65536)
    if not sample:
        return ""
    return f"fp:{size}:{hashlib.md5(sample).hexdigest()}"


def parse_media_duration(path: str, raw_item: dict[str, Any] | None = None, _depth: int = 0) -> int:
    """Return accurate duration in seconds from streamdetails, YouTube, container header, NFO, or ffprobe."""
    if raw_item:
        sd = raw_item.get("streamdetails") or {}
        vlist = sd.get("video") or []
        if vlist and int(vlist[0].get("duration") or 0) > 0:
            return int(vlist[0]["duration"])

    if not path or _depth > 2:
        return 0

    with _DURATION_LOCK:
        mem_hit = _DURATION_MEM_CACHE.get(path)
        if mem_hit is not None and mem_hit > 0:
            _DURATION_MEM_CACHE.move_to_end(path)
            return mem_hit
    if _DURATION_DB is not None and _depth == 0:
        try:
            db_hit = int(_DURATION_DB.get_cached_duration(path) or 0)
            if db_hit > 0:
                with _DURATION_LOCK:
                    _lru_put(_DURATION_MEM_CACHE, path, db_hit, _MAX_DUR_CACHE)
                return db_hit
        except Exception:
            pass

    low = path.lower()
    head: bytes = b""
    fp = compute_media_fingerprint(path) if ("youtube" in low or "youtu.be" in low) else ""
    if not fp and not low.startswith(("http://", "https://", "plugin://", "upnp://", "pvr://")):
        head = _read_head(path)
        fp = compute_media_fingerprint(path, head=head)

    if fp:
        with _DURATION_LOCK:
            fp_hit = _DURATION_MEM_CACHE.get(fp)
            if fp_hit is not None and fp_hit > 0:
                _DURATION_MEM_CACHE.move_to_end(fp)
                _lru_put(_DURATION_MEM_CACHE, path, fp_hit, _MAX_DUR_CACHE)
                return fp_hit
        if _DURATION_DB is not None and _depth == 0:
            try:
                db_fp_hit = int(_DURATION_DB.get_cached_duration(fp) or 0)
                if db_fp_hit > 0:
                    with _DURATION_LOCK:
                        _lru_put(_DURATION_MEM_CACHE, fp, db_fp_hit, _MAX_DUR_CACHE)
                        _lru_put(_DURATION_MEM_CACHE, path, db_fp_hit, _MAX_DUR_CACHE)
                    _DURATION_DB.save_cached_duration(path, db_fp_hit)
                    return db_fp_hit
            except Exception:
                pass

    dur = 0
    if "youtube" in low or "youtu.be" in low:
        dur = _parse_youtube_duration(path)
    elif low.endswith(".strm"):
        head_txt = (head or _read_head(path, 2048)).decode("utf-8", "ignore")
        for line in head_txt.splitlines():
            target = line.strip()
            if target and not target.startswith("#"):
                dur = parse_media_duration(target, None, _depth + 1)
                break
    elif low.endswith((".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".flv", ".ts", ".m2ts", ".mts")):
        if not head:
            head = _read_head(path)
        if head:
            if low.endswith((".mp4", ".m4v", ".mov")):
                dur = _parse_mp4_duration(head)
            elif low.endswith((".mkv", ".webm")):
                dur = _parse_mkv_duration(head)
            elif low.endswith(".avi"):
                dur = _parse_avi_duration(head)
            elif low.endswith(".flv"):
                dur = _parse_flv_duration(head)
            elif low.endswith((".ts", ".m2ts", ".mts")):
                dur = _parse_ts_duration(path, head)

    if dur <= 0:
        dur = _parse_nfo_duration(path)
    if dur <= 0:
        dur = _parse_ffprobe_duration(path)
    if dur > 0:
        with _DURATION_LOCK:
            _lru_put(_DURATION_MEM_CACHE, path, dur, _MAX_DUR_CACHE)
            if fp:
                _lru_put(_DURATION_MEM_CACHE, fp, dur, _MAX_DUR_CACHE)
        if _DURATION_DB is not None and _depth == 0 and get_setting_int("Store_Duration_Mode", 0) != 1:
            try:
                _DURATION_DB.save_cached_duration(path, dur)
                if fp:
                    _DURATION_DB.save_cached_duration(fp, dur)
            except Exception:
                pass
    return dur
