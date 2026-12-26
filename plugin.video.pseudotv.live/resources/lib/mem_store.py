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

"""In-memory quantized & compressed store for PseudoTV Live.

Design goals:
- Minimize RAM on Android TV / Shield (2-3 GB RAM, 50-300 channels, 3-7 day EPG).
- String interning deduplicates repeated genres, paths, titles, plots, and artwork URLs.
- Programmes and lineup items are quantized into fixed-width C structs (38B / 34B)
  and stored per-channel as zlib-compressed binary blocks.
- O(1) schedule horizon checks and O(log N) binary search for now-playing / UpNext
  operate directly on raw struct bytes without object allocation.
- Rendered M3U (with VOD catchup + DVR recordings), XMLTV (with invisible Kodi EPG
  plot item= tags and catchup-id), Genres, Groups, and Providers are cached in RAM
  as gzip-compressed bytes with strong ETags.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import struct
import threading
import time
import zlib
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

from .constants import (
    ADDON_ID,
    ADDON_NAME,
    DEFAULT_PROXY_HOST,
    DEFAULT_PROXY_PORT,
    FLAG_FILLER,
    FLAG_LIVE,
    FLAG_NONE,
    GENRE_COLORS,
    XMLTVFLE,
)
from .kodi_compat import detect_friendly_name, get_addon_path, get_setting_bool

# 38 bytes per programme:
# start_ts(I), duration(I), title_id(I), subtitle_id(I), plot_id(I),
# path_id(I), icon_id(I), genre_id(I), meta_id(I), flags(H)
PROG_STRUCT = struct.Struct("<IIIIIIII24sH")  # v2: inline 24-byte quantized meta record
PROG_SIZE = PROG_STRUCT.size
PROG_FMT_VERSION = 2

# 54 bytes per lineup media item (v2):
# duration(I), title_id(I), subtitle_id(I), plot_id(I),
# path_id(I), icon_id(I), genre_id(I), meta(24s), flags(H)
LINEUP_STRUCT = struct.Struct("<IIIIIII24sH")
LINEUP_SIZE = LINEUP_STRUCT.size

# Fixed 24-byte quantized programme meta record — JSON only for rare extras:
# season_enc(B)=season+1, episode(H), year(H), playcount(B;255=absent),
# block_tracks(H;0=absent), dateadded_id(I), mpaa_id(I),
# episode_xmltv_id(I), extras_id(I)
META_STRUCT = struct.Struct("<BHHBHIIII")
META_SIZE = META_STRUCT.size
# Explicit sentinels: an all-zero record would decode playcount=0 (present).
_EMPTY_META_BIN = META_STRUCT.pack(0, 0, 0, 255, 0, 0, 0, 0, 0)
_EPXML_AUTO_SENTINEL = 0xFFFFFFFF
_META_FIXED_KEYS = frozenset(
    {"season", "episode", "year", "playcount", "block_tracks", "dateadded", "mpaa", "episode_xmltv"}
)

_EPOCH_OFFSET_FMT = "%Y%m%d%H%M%S +0000"


_LOW_RAM_SOC: bool | None = None


def _is_low_ram_soc() -> bool:
    """True on Android boxes and desktops with <4.2GB RAM (memoized)."""
    global _LOW_RAM_SOC
    if _LOW_RAM_SOC is not None:
        return _LOW_RAM_SOC
    result = False
    if os.path.exists("/system/build.prop"):
        result = True
    else:
        try:
            with open("/proc/meminfo", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        result = kb < 4_200_000
                        break
        except OSError:
            result = False
    _LOW_RAM_SOC = result
    return result

_PLOT_ITEM_RE = re.compile(r'\[COLOR item="([^"]+)"\]\[/COLOR\]')


def encode_item_token(payload: dict[str, Any]) -> str:
    """Compact URL-safe base64+zlib token for catchup-id and Kodi Plot item= tags."""
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    comp = zlib.compress(raw, level=1)
    return base64.urlsafe_b64encode(comp).decode("ascii").rstrip("=")


def decode_item_token(token: str) -> dict[str, Any]:
    """Decode compact URL-safe base64 JSON (or legacy base64+zlib) token."""
    if not token:
        return {}
    try:
        pad = "=" * (-len(token) % 4)
        raw_bytes = base64.urlsafe_b64decode(token + pad)
        raw = raw_bytes if raw_bytes[:1] == b"{" else zlib.decompress(raw_bytes)
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def encode_plot_meta(plot: str, meta_payload: dict[str, Any]) -> str:
    """Embed invisible Kodi [COLOR item="..."][/COLOR] metadata for EPG context menus."""
    tok = encode_item_token(meta_payload)
    base = plot.strip() if plot else ""
    return f'{base} [COLOR item="{tok}"][/COLOR]' if base else f'[COLOR item="{tok}"][/COLOR]'


def decode_plot_meta(plot_text: str) -> dict[str, Any]:
    """Extract embedded metadata dict from Kodi ListItem.Plot."""
    if not plot_text:
        return {}
    m = _PLOT_ITEM_RE.search(plot_text)
    if not m:
        return {}
    return decode_item_token(m.group(1))


class StringTable:
    """Bi-directional interning table mapping strings <-> uint32 IDs with zlib quantization & lazy index."""

    __slots__ = ("_strings", "_index", "_gen")
    _ZLIB_THRESHOLD = 256

    def __init__(self) -> None:
        self._strings: list[str | bytes] = [""]
        self._index: dict[str, int] | None = {"": 0}
        self._gen: int = 0

    def __len__(self) -> int:
        return len(self._strings)

    def _ensure_index(self) -> dict[str, int]:
        if self._index is None:
            idx_map: dict[str, int] = {"": 0}
            for i in range(1, len(self._strings)):
                idx_map[self.get(i)] = i
            self._index = idx_map
        return self._index

    def drop_index(self) -> None:
        """Free reverse-lookup hash table when idle; rebuilt lazily on next intern()."""
        self._index = None

    def intern(self, value: str | None) -> int:
        if not value:
            return 0
        index = self._ensure_index()
        idx = index.get(value)
        if idx is not None:
            return idx
        idx = len(self._strings)
        raw_b = value.encode("utf-8", errors="replace")
        if len(raw_b) > self._ZLIB_THRESHOLD:
            comp = zlib.compress(raw_b, level=1)
            stored: str | bytes = comp if len(comp) < len(raw_b) else value
        else:
            stored = value
        self._strings.append(stored)
        index[value] = idx
        self._gen += 1
        return idx

    def get(self, idx: int) -> str:
        if 0 <= idx < len(self._strings):
            val = self._strings[idx]
            if isinstance(val, bytes):
                return zlib.decompress(val).decode("utf-8", errors="replace")
            return val
        return ""

    def dump(self) -> bytes:
        parts = [struct.pack("<I", len(self._strings))]
        for i in range(1, len(self._strings)):
            val = self._strings[i]
            b = zlib.decompress(val) if isinstance(val, bytes) else val.encode("utf-8", errors="replace")
            parts.append(struct.pack("<I", len(b)))
            parts.append(b)
        return zlib.compress(b"".join(parts), level=6)

    @classmethod
    def load(cls, blob: bytes) -> StringTable:
        st = cls()
        if not blob:
            return st
        raw = zlib.decompress(blob)
        (count,) = struct.unpack_from("<I", raw, 0)
        offset = 4
        strings: list[str | bytes] = [""]
        for _i in range(1, count):
            (slen,) = struct.unpack_from("<I", raw, offset)
            offset += 4
            raw_b = raw[offset : offset + slen]
            offset += slen
            if slen > cls._ZLIB_THRESHOLD:
                comp = zlib.compress(raw_b, level=1)
                strings.append(comp if len(comp) < slen else raw_b.decode("utf-8", errors="replace"))
            else:
                strings.append(raw_b.decode("utf-8", errors="replace"))
        st._strings = strings
        st._index = None  # keep lazy until next intern()
        return st

    def approx_bytes(self) -> int:
        return sum(len(s) for s in self._strings)


@dataclass(slots=True)
class ChannelConfig:
    """Compact channel definition compatible with PseudoTV Live channel attributes."""

    id: str
    number: float
    name: str
    source_type: str = "library"
    source_paths: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    logo: str = ""
    rules: dict[str, Any] = field(default_factory=dict)
    filler_mode: str = ""
    enabled: bool = True
    catchup: bool = True
    radio: bool = False
    favorite: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChannelConfig:
        # Accept both MEM keys (source_paths/groups/enabled) and legacy nightly keys (path/group/enable/type)
        paths = data.get("source_paths") if "source_paths" in data else data.get("path", [])
        if isinstance(paths, str):
            paths = [paths] if paths else []
        groups = data.get("groups") if "groups" in data else data.get("group", [])
        if isinstance(groups, str):
            groups = [g.strip() for g in groups.split(";") if g.strip()]
        enabled = data.get("enabled") if "enabled" in data else data.get("enable", True)
        catchup_val = data.get("catchup", True)
        catchup_bool = bool(catchup_val) and str(catchup_val).lower() not in ("false", "0", "none", "")
        return cls(
            id=str(data["id"]),
            number=float(data.get("number", 1)),
            name=str(data.get("name", f"Channel {data.get('number', 1)}")),
            source_type=str(data.get("source_type") or data.get("type") or "library"),
            source_paths=list(paths),
            groups=list(groups),
            logo=str(data.get("logo", "")),
            rules=dict(data.get("rules", {})),
            filler_mode=str(data.get("filler_mode", "")),
            enabled=bool(enabled),
            catchup=catchup_bool,
            radio=bool(data.get("radio", False)),
            favorite=bool(data.get("favorite", False)),
            extra=dict(data.get("extra", {})),
        )


def pack_meta(meta: dict[str, Any] | None, st: StringTable) -> bytes:
    """Quantize programme/item metadata into a fixed 24-byte record.

    Common fields become narrow ints or interned string IDs; derivable
    ``episode_xmltv`` values are omitted from StringTable via sentinel;
    rare extras fall back to one interned JSON blob.
    """
    if not meta:
        return _EMPTY_META_BIN
    season = meta.get("season")
    season_enc = (int(season) + 1) if isinstance(season, int) and not isinstance(season, bool) and 0 <= season <= 254 else 0
    episode = meta.get("episode")
    ep = int(episode) if isinstance(episode, int) and not isinstance(episode, bool) and 0 <= episode <= 65535 else 0
    try:
        year = min(max(int(meta.get("year") or 0), 0), 65535)
    except (TypeError, ValueError):
        year = 0
    pc_raw = meta.get("playcount")
    playcount = min(int(pc_raw), 254) if isinstance(pc_raw, int) and not isinstance(pc_raw, bool) and pc_raw >= 0 else 255
    bt_raw = meta.get("block_tracks")
    block_tracks = min(int(bt_raw), 65535) if isinstance(bt_raw, int) and not isinstance(bt_raw, bool) and bt_raw > 0 else 0
    dateadded_id = st.intern(str(meta["dateadded"])) if meta.get("dateadded") else 0
    mpaa_id = st.intern(str(meta["mpaa"])) if meta.get("mpaa") else 0
    ep_xmltv = meta.get("episode_xmltv")
    if ep_xmltv:
        ep_xmltv_s = str(ep_xmltv)
        if season_enc and ep_xmltv_s == f"{max(0, (season_enc - 1) - 1)}.{max(0, ep - 1)}.":
            epnum_id = _EPXML_AUTO_SENTINEL
        else:
            epnum_id = st.intern(ep_xmltv_s)
    else:
        epnum_id = 0
    extras = {k: v for k, v in meta.items() if k not in _META_FIXED_KEYS}
    extra_id = st.intern(json.dumps(extras, separators=(",", ":"))) if extras else 0
    return META_STRUCT.pack(season_enc, ep, year, playcount, block_tracks, dateadded_id, mpaa_id, epnum_id, extra_id)


def unpack_meta(raw: bytes, st: StringTable) -> dict[str, Any]:
    """Rebuild a metadata dict from its packed 24-byte record (inverse of pack_meta)."""
    if not raw or len(raw) < META_SIZE or raw[:META_SIZE] == _EMPTY_META_BIN:
        return {}
    season_enc, episode, year, playcount, block_tracks, d_id, m_id, e_id, x_id = META_STRUCT.unpack(raw[:META_SIZE])
    out: dict[str, Any] = {}
    if season_enc:
        out["season"] = season_enc - 1
        out["episode"] = episode
    if year:
        out["year"] = year
    if playcount != 255:
        out["playcount"] = playcount
    if block_tracks:
        out["block_tracks"] = block_tracks
    if d_id:
        out["dateadded"] = st.get(d_id)
    if m_id:
        out["mpaa"] = st.get(m_id)
    if e_id == _EPXML_AUTO_SENTINEL and season_enc:
        out["episode_xmltv"] = f"{max(0, (season_enc - 1) - 1)}.{max(0, episode - 1)}."
    elif e_id:
        out["episode_xmltv"] = st.get(e_id)
    if x_id:
        try:
            extra = json.loads(st.get(x_id))
            if isinstance(extra, dict):
                out.update(extra)
        except (ValueError, TypeError):
            pass
    return out


def pack_programmes(programmes: Iterable[dict[str, Any]], st: StringTable) -> bytes:
    """Quantize & zlib-compress a channel's programme schedule."""
    buf = bytearray()
    for p in programmes:
        start_ts = max(0, int(p.get("start", 0)))
        duration = max(1, int(p.get("duration", 0)))
        title_id = st.intern(p.get("title", ""))
        sub_id = st.intern(p.get("subtitle", ""))
        plot_id = st.intern(p.get("plot", ""))
        path_id = st.intern(p.get("path", ""))
        icon_id = st.intern(p.get("icon", ""))
        genre_val = p.get("genre", "")
        if isinstance(genre_val, (list, tuple)):
            genre_val = " / ".join(str(g) for g in genre_val if g)
        genre_id = st.intern(str(genre_val))
        meta_bin = pack_meta(p.get("meta"), st)
        flags = int(p.get("flags", FLAG_NONE)) & 0xFFFF
        buf.extend(
            PROG_STRUCT.pack(
                start_ts,
                duration,
                title_id,
                sub_id,
                plot_id,
                path_id,
                icon_id,
                genre_id,
                meta_bin,
                flags,
            )
        )
    return zlib.compress(bytes(buf), level=6)


def _unpack_prog_at(raw: bytes, idx: int, st: StringTable, target_ts: int | None = None) -> dict[str, Any]:
    (
        start_ts,
        duration,
        title_id,
        sub_id,
        plot_id,
        path_id,
        icon_id,
        genre_id,
        meta_bin,
        flags,
    ) = PROG_STRUCT.unpack_from(raw, idx * PROG_SIZE)
    d: dict[str, Any] = {
        "start": start_ts,
        "duration": duration,
        "stop": start_ts + duration,
        "title": st.get(title_id),
        "subtitle": st.get(sub_id),
        "plot": st.get(plot_id),
        "path": st.get(path_id),
        "icon": st.get(icon_id),
        "genre": st.get(genre_id),
        "meta": unpack_meta(meta_bin, st),
        "flags": flags,
    }
    if target_ts is not None:
        d["offset"] = max(0, target_ts - start_ts)
    return d


def unpack_programmes(blob: bytes, st: StringTable) -> list[dict[str, Any]]:
    """Decompress a channel's programme block into dicts."""
    if not blob:
        return []
    raw = zlib.decompress(blob)
    count = len(raw) // PROG_SIZE
    return [_unpack_prog_at(raw, i, st) for i in range(count)]


def get_blob_bounds(blob: bytes) -> tuple[int, int, int]:
    """Return (min_start, max_stop, count) in O(1) without unpacking strings."""
    if not blob:
        return 0, 0, 0
    raw = zlib.decompress(blob)
    count = len(raw) // PROG_SIZE
    if count == 0:
        return 0, 0, 0
    (first_start,) = struct.unpack_from("<I", raw, 0)
    last_start, last_dur = struct.unpack_from("<II", raw, (count - 1) * PROG_SIZE)
    return first_start, last_start + last_dur, count


def _bsearch_index(raw: bytes, count: int, target_ts: int) -> int:
    lo, hi = 0, count - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        start_ts, duration = struct.unpack_from("<II", raw, mid * PROG_SIZE)
        if start_ts <= target_ts < start_ts + duration:
            return mid
        if target_ts < start_ts:
            hi = mid - 1
        else:
            lo = mid + 1
    return -1


def find_programme_at(
    blob: bytes, target_ts: int, st: StringTable, raw_override: bytes | None = None
) -> dict[str, Any] | None:
    """Binary-search packed EPG block for the programme airing at target_ts."""
    if not blob and raw_override is None:
        return None
    raw = raw_override if raw_override is not None else zlib.decompress(blob)
    count = len(raw) // PROG_SIZE
    if count == 0:
        return None
    idx = _bsearch_index(raw, count, target_ts)
    if idx < 0:
        return None
    return _unpack_prog_at(raw, idx, st, target_ts=target_ts)


def find_playing_and_upnext(
    blob: bytes, target_ts: int, st: StringTable, max_next: int = 3, raw_override: bytes | None = None
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Return (current_programme, [next_programmes...]) in a single binary search."""
    if not blob and raw_override is None:
        return None, []
    raw = raw_override if raw_override is not None else zlib.decompress(blob)
    count = len(raw) // PROG_SIZE
    if count == 0:
        return None, []
    idx = _bsearch_index(raw, count, target_ts)
    if idx < 0:
        return None, []
    curr = _unpack_prog_at(raw, idx, st, target_ts=target_ts)
    upnext = [
        _unpack_prog_at(raw, j, st)
        for j in range(idx + 1, min(count, idx + 1 + max_next))
    ]
    return curr, upnext


def pack_lineup(items: Iterable[dict[str, Any]], st: StringTable) -> bytes:
    """Quantize & zlib-compress a channel's source media lineup."""
    buf = bytearray()
    for item in items:
        duration = max(1, int(item.get("duration", 1800)))
        title_id = st.intern(item.get("title", ""))
        sub_id = st.intern(item.get("subtitle", ""))
        plot_id = st.intern(item.get("plot", ""))
        path_id = st.intern(item.get("path", ""))
        icon_id = st.intern(item.get("icon", ""))
        genre_val = item.get("genre", "")
        if isinstance(genre_val, (list, tuple)):
            genre_val = " / ".join(str(g) for g in genre_val if g)
        genre_id = st.intern(str(genre_val))
        meta_bin = pack_meta(item.get("meta"), st)
        flags = int(item.get("flags", FLAG_NONE)) & 0xFFFF
        buf.extend(
            LINEUP_STRUCT.pack(
                duration,
                title_id,
                sub_id,
                plot_id,
                path_id,
                icon_id,
                genre_id,
                meta_bin,
                flags,
            )
        )
    return zlib.compress(bytes(buf), level=6)


def unpack_lineup(blob: bytes, st: StringTable) -> list[dict[str, Any]]:
    """Decompress a channel's source media lineup."""
    if not blob:
        return []
    raw = zlib.decompress(blob)
    out: list[dict[str, Any]] = []
    for (
        duration,
        title_id,
        sub_id,
        plot_id,
        path_id,
        icon_id,
        genre_id,
        meta_bin,
        flags,
    ) in LINEUP_STRUCT.iter_unpack(raw):
        out.append(
            {
                "duration": duration,
                "title": st.get(title_id),
                "subtitle": st.get(sub_id),
                "plot": st.get(plot_id),
                "path": st.get(path_id),
                "icon": st.get(icon_id),
                "genre": st.get(genre_id),
                "meta": unpack_meta(meta_bin, st),
                "flags": flags,
            }
        )
    return out


def _fmt_xmltv_time(epoch_ts: int) -> str:
    return time.strftime(_EPOCH_OFFSET_FMT, time.gmtime(epoch_ts))


def _format_ch_num(num: float) -> str:
    return str(int(num)) if float(num).is_integer() else str(num)


_GENRE_ALIASES = {
    # 0x10: Movie / Drama / Action / Sci-Fi / Comedy / Thriller
    "movie": 0x10, "movies": 0x10, "drama": 0x10, "tv movie": 0x10, "classic": 0x10, "romance": 0x10,
    "action": 0x10, "adventure": 0x10, "western": 0x10, "war": 0x10, "martial arts": 0x10, "superhero": 0x10,
    "crime": 0x10, "detective": 0x10, "mystery": 0x10, "thriller": 0x10, "suspense": 0x10, "police": 0x10, "noir": 0x10,
    "scifi": 0x10, "sci-fi": 0x10, "science fiction": 0x10, "science-fiction": 0x10, "cyberpunk": 0x10,
    "fantasy": 0x10, "horror": 0x10, "supernatural": 0x10, "paranormal": 0x10, "slasher": 0x10,
    "comedy": 0x10, "sitcom": 0x10, "stand-up": 0x10, "standup": 0x10, "sketch": 0x10, "satire": 0x10,
    "action & adventure": 0x10, "sci-fi & fantasy": 0x10, "crime & mystery": 0x10,
    # 0x20: News / Documentary / History
    "news": 0x20, "current affairs": 0x20, "weather": 0x20, "documentary": 0x20, "documentaries": 0x20,
    "history": 0x20, "biography": 0x20, "true crime": 0x20, "interview": 0x20,
    # 0x30: Show / Game Show / Reality / Talk
    "show": 0x30, "game show": 0x30, "reality": 0x30, "reality-tv": 0x30, "talk": 0x30, "talk show": 0x30,
    "variety": 0x30, "late night": 0x30, "awards": 0x30, "mini-series": 0x30,
    # 0x40: Sports
    "sports": 0x40, "sport": 0x40, "football": 0x40, "basketball": 0x40, "baseball": 0x40, "soccer": 0x40,
    "hockey": 0x40, "racing": 0x40, "motorsport": 0x40, "wrestling": 0x40, "mma": 0x40, "boxing": 0x40, "golf": 0x40,
    # 0x50: Kids / Family / Animation / Anime
    "kids": 0x50, "children": 0x50, "family": 0x50, "animation": 0x50, "anime": 0x50, "cartoon": 0x50, "cartoons": 0x50,
    "kids & family": 0x50, "teen": 0x50,
    # 0x60: Music / Dance / Radio
    "music": 0x60, "musical": 0x60, "concert": 0x60, "rock": 0x60, "pop": 0x60, "jazz": 0x60, "blues": 0x60,
    "hip-hop": 0x60, "rap": 0x60, "electronic": 0x60, "dance": 0x60, "country": 0x60, "folk": 0x60,
    "metal": 0x60, "punk": 0x60, "classical": 0x60, "soul": 0x60, "r&b": 0x60, "reggae": 0x60, "indie": 0x60,
    # 0x70: Arts / Culture
    "arts": 0x70, "culture": 0x70, "theatre": 0x70, "film": 0x70, "literature": 0x70,
    # 0x80: Social / Politics / Economics
    "politics": 0x80, "war & politics": 0x80, "economics": 0x80, "business": 0x80,
    # 0x90: Science / Nature / Educational
    "educational": 0x90, "education": 0x90, "science": 0x90, "nature": 0x90, "wildlife": 0x90, "tech": 0x90, "space": 0x90,
    # 0xA0: Leisure / Food / Travel / Lifestyle
    "food": 0xA0, "cooking": 0xA0, "travel": 0xA0, "home & garden": 0xA0, "diy": 0xA0, "lifestyle": 0xA0, "automotive": 0xA0,
    # 0xB0: Special / Holiday / Seasonal / Live
    "holiday": 0xB0, "seasonal": 0xB0, "special": 0xB0, "live": 0xB0, "intermission": 0xB0,
}


def _match_dvb_base_code(cat_name: str, base_map: dict[str, int]) -> int | None:
    low = cat_name.strip().lower()
    if not low:
        return None
    if low in _GENRE_ALIASES:
        return _GENRE_ALIASES[low] & 0xF0
    if low in base_map:
        return base_map[low] & 0xF0
    for tok in re.split(r"[\s/&,;.-]+", low):
        if len(tok) >= 3:
            if tok in _GENRE_ALIASES:
                return _GENRE_ALIASES[tok] & 0xF0
            if tok in base_map:
                return base_map[tok] & 0xF0
    return None


_GROUP_ALIASES = {
    "TV": "TV Shows",
    "TV Genres": "TV Shows",
    "TV Networks": "Networks",
    "Movie Genres": "Movies",
    "Movie Studios": "Studios",
    "Music Genres": "Music",
    "Mixed Music": "Music",
    "Mixed Video": "Movies",
    "Mixed Genres": "Movies",
    "Recent": "Movies",
}
_CANONICAL_GROUPS = {
    "Movies",
    "TV Shows",
    "Networks",
    "Studios",
    "Music",
    "Playlists",
    "Seasonal",
    "Favorites",
}
_KEEP_SINGLETON_GROUPS = {"Favorites", "Seasonal", ADDON_NAME}


def _compact_groups(channels: list[ChannelConfig]) -> dict[str, list[str]]:
    """Normalize legacy group names and prune 1-channel singleton groups."""
    from collections import Counter

    per_ch: dict[str, list[str]] = {}
    counts: Counter[str] = Counter()
    for ch in channels:
        hidden = set(ch.rules.get("hide_groups", []))
        raw_list = list(ch.groups) if ch.groups else [ADDON_NAME]
        normed: list[str] = []
        for g in raw_list:
            g_clean = _GROUP_ALIASES.get(g.strip(), g.strip())
            if g_clean and g_clean not in hidden and g_clean not in normed:
                normed.append(g_clean)
        canon = [g for g in normed if g in _CANONICAL_GROUPS]
        if canon:
            normed = canon
        if ch.favorite and "Favorites" not in normed:
            normed.insert(0, "Favorites")
        if not normed:
            normed = [ADDON_NAME]
        per_ch[ch.id] = normed
        for g in normed:
            counts[g] += 1

    for cid, glist in per_ch.items():
        if len(glist) > 1:
            kept = [g for g in glist if counts[g] >= 2 or g in _KEEP_SINGLETON_GROUPS]
            per_ch[cid] = kept or [glist[0]]
    return per_ch


class MemStore:
    """Thread-safe central in-memory store for channels, lineups, EPG, DVR, and IPTV Simple payloads."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._render_lock = threading.Lock()
        self.strings = StringTable()
        self.channels: dict[str, ChannelConfig] = {}
        self.epg_blobs: dict[str, bytes] = {}
        self.lineup_blobs: dict[str, bytes] = {}
        self.recordings: dict[str, dict[str, Any]] = {}
        self.timers: dict[str, dict[str, Any]] = {}
        self.channel_errors: dict[str, tuple[str, str]] = {}
        self.channel_hashes: dict[str, str] = {}
        self.dirty_channels: set[str] = set()
        self.deleted_channels: set[str] = set()
        self.meta_dirty: bool = False
        self.recordings_dirty: bool = False
        self.timers_dirty: bool = False
        # key -> (gzip_bytes, etag)
        self._render_cache: dict[str, tuple[bytes, str]] = {}
        self._render_cache_ts: dict[str, float] = {}
        self._raw_epg_cache: dict[str, tuple[bytes, bytes]] = {}
        self.version: int = 0
        # Tiered RAM <-> SQLite pagefile tracking
        self._db: Any = None
        self._last_access: dict[str, float] = {}
        self._bounds_cache: dict[str, tuple[int, int, int]] = {}
        self._swapped_epg: set[str] = set()
        self._swapped_lineups: set[str] = set()
        self._swap_outs: int = 0
        self._page_ins: int = 0
        self._string_churn: int = 0

    def attach_db(self, db: Any) -> None:
        """Attach SQLite backing store for transparent cold-blob swap/page-in."""
        with self._lock:
            self._db = db

    def _touch(self, channel_id: str) -> None:
        self._last_access[channel_id] = time.monotonic()

    def _get_epg_blob(self, channel_id: str) -> bytes:
        self._touch(channel_id)
        blob = self.epg_blobs.get(channel_id)
        if blob is not None:
            return blob
        if channel_id in self._swapped_epg and self._db is not None:
            restored = self._db.load_channel_blob(channel_id, "epg")
            self.epg_blobs[channel_id] = restored
            self._swapped_epg.discard(channel_id)
            self._page_ins += 1
            return restored
        return b""

    def _get_raw_epg(self, channel_id: str) -> bytes:
        blob = self._get_epg_blob(channel_id)
        if not blob:
            self._raw_epg_cache.pop(channel_id, None)
            return b""
        hit = self._raw_epg_cache.get(channel_id)
        if hit is not None and hit[0] is blob:
            del self._raw_epg_cache[channel_id]
            self._raw_epg_cache[channel_id] = hit
            return hit[1]
        raw = zlib.decompress(blob)
        cap = 4 if _is_low_ram_soc() else 8
        if len(self._raw_epg_cache) >= cap and channel_id not in self._raw_epg_cache:
            oldest = next(iter(self._raw_epg_cache))
            self._raw_epg_cache.pop(oldest, None)
        self._raw_epg_cache[channel_id] = (blob, raw)
        return raw

    def _get_lineup_blob(self, channel_id: str) -> bytes:
        self._touch(channel_id)
        blob = self.lineup_blobs.get(channel_id)
        if blob is not None:
            return blob
        if channel_id in self._swapped_lineups and self._db is not None:
            restored = self._db.load_channel_blob(channel_id, "lineup")
            self.lineup_blobs[channel_id] = restored
            self._swapped_lineups.discard(channel_id)
            self._page_ins += 1
            return restored
        return b""

    def evict_render_cache(
        self,
        max_age_sec: float | None = None,
        max_entries: int = 2,
    ) -> int:
        """Evict expired or excess entries from _render_cache and return bytes freed."""
        if max_age_sec is None:
            max_age_sec = 60.0 if _is_low_ram_soc() else 180.0
        with self._lock:
            if not self._render_cache:
                return 0
            now = time.monotonic()
            freed = 0
            expired = [k for k, ts in self._render_cache_ts.items() if (now - ts) >= max_age_sec]
            for k in expired:
                entry = self._render_cache.pop(k, None)
                self._render_cache_ts.pop(k, None)
                if entry:
                    freed += len(entry[0])
            while len(self._render_cache) > max(0, max_entries):
                oldest_k = min(self._render_cache, key=lambda k: self._render_cache_ts.get(k, 0.0))
                entry = self._render_cache.pop(oldest_k, None)
                self._render_cache_ts.pop(oldest_k, None)
                if entry:
                    freed += len(entry[0])
            return freed

    def evict_cold_blobs(
        self,
        max_ram_bytes: int = 8 * 1024 * 1024,
        cold_age_sec: float = 300.0,
        evict_lineups_after_sec: float = 180.0,
    ) -> dict[str, int]:
        """Swap cold/old channel blobs from RAM to SQLite while keeping hot data fast."""
        if _is_low_ram_soc():
            max_ram_bytes = min(max_ram_bytes, 512 * 1024)
            cold_age_sec = min(cold_age_sec, 30.0)
            evict_lineups_after_sec = min(evict_lineups_after_sec, 15.0)
        with self._lock:
            freed = self.evict_render_cache()
            if self._db is None:
                return {"evicted_lineups": 0, "evicted_epg": 0, "freed_bytes": freed}
            now = time.monotonic()
            ev_lineups = 0
            ev_epg = 0

            candidates = [
                (
                    0 if not cfg.enabled else 1,
                    self._last_access.get(cid, 0.0),
                    cid,
                )
                for cid, cfg in self.channels.items()
                if cid not in self.dirty_channels
            ]
            candidates.sort()

            cur_total = self.memory_stats()["total_payload_bytes"]
            for is_en, last_ts, cid in candidates:
                age = now - last_ts
                if cid in self.lineup_blobs and (age >= evict_lineups_after_sec or cur_total > max_ram_bytes or not is_en):
                    blob = self.lineup_blobs.pop(cid, b"")
                    if blob:
                        self._swapped_lineups.add(cid)
                        self._swap_outs += 1
                        ev_lineups += 1
                        freed += len(blob)
                        cur_total -= len(blob)

            if cur_total > max_ram_bytes and self._render_cache:
                rc_bytes = sum(len(gz) for gz, _ in self._render_cache.values())
                self._render_cache.clear()
                freed += rc_bytes
                cur_total -= rc_bytes

            if cur_total > max_ram_bytes and self._raw_epg_cache:
                freed += sum(len(raw) for _b, raw in self._raw_epg_cache.values())
                self._raw_epg_cache.clear()

            if cur_total > max_ram_bytes:
                for is_en, last_ts, cid in candidates:
                    if cur_total <= max_ram_bytes:
                        break
                    age = now - last_ts
                    if cid in self.epg_blobs and (age >= cold_age_sec or not is_en):
                        blob = self.epg_blobs.pop(cid, b"")
                        if blob:
                            self._bounds_cache[cid] = get_blob_bounds(blob)
                            self._raw_epg_cache.pop(cid, None)
                            self._swapped_epg.add(cid)
                            self._swap_outs += 1
                            ev_epg += 1
                            freed += len(blob)
                            cur_total -= len(blob)

            self.strings.drop_index()
            return {"evicted_lineups": ev_lineups, "evicted_epg": ev_epg, "freed_bytes": freed}

    def compact_strings(self, force: bool = False, min_churn: int = 10) -> dict[str, int]:
        """Rebuild StringTable from active channels to reclaim orphaned strings after deletes/rebuilds."""
        with self._lock:
            if not force and self._string_churn < min_churn:
                return {"reclaimed_strings": 0, "freed_bytes": 0}
            old_st = self.strings
            old_count = len(old_st)
            old_bytes = old_st.approx_bytes()
            new_st = StringTable()
            for cid in list(self.channels.keys()):
                epg_blob = self._get_epg_blob(cid)
                if epg_blob:
                    progs = unpack_programmes(epg_blob, old_st)
                    self.epg_blobs[cid] = pack_programmes(progs, new_st)
                lineup_blob = self._get_lineup_blob(cid)
                if lineup_blob:
                    lineup = unpack_lineup(lineup_blob, old_st)
                    self.lineup_blobs[cid] = pack_lineup(lineup, new_st)
                self.dirty_channels.add(cid)
            self.strings = new_st
            self.meta_dirty = True
            self._string_churn = 0
            self._invalidate_renders()
            if self._db is not None:
                self._db.flush(self)
                self.evict_cold_blobs()
            return {
                "reclaimed_strings": max(0, old_count - len(new_st)),
                "freed_bytes": max(0, old_bytes - new_st.approx_bytes()),
            }

    def _invalidate_renders(self) -> None:
        self._render_cache.clear()
        self._render_cache_ts.clear()
        self._raw_epg_cache.clear()
        self.version += 1

    def clear_all(self) -> None:
        """Wipe all in-memory channels, schedules, lineups, recordings, timers, and caches."""
        with self._lock:
            self.strings = StringTable()
            self.channels.clear()
            self.epg_blobs.clear()
            self.lineup_blobs.clear()
            self.recordings.clear()
            self.timers.clear()
            self.channel_errors.clear()
            self.channel_hashes.clear()
            self.dirty_channels.clear()
            self.deleted_channels.clear()
            self._last_access.clear()
            self._bounds_cache.clear()
            self._swapped_epg.clear()
            self._swapped_lineups.clear()
            self._string_churn = 0
            self.meta_dirty = False
            self.recordings_dirty = False
            self.timers_dirty = False
            self._invalidate_renders()

    def upsert_channel(
        self,
        config: ChannelConfig,
        lineup_items: list[dict[str, Any]] | None = None,
        programmes: list[dict[str, Any]] | None = None,
        mark_dirty: bool = True,
    ) -> None:
        with self._lock:
            if config.id in self.channels and (lineup_items is not None or programmes is not None):
                self._string_churn += 1
            self.channels[config.id] = config
            if lineup_items is not None:
                self.lineup_blobs[config.id] = pack_lineup(lineup_items, self.strings)
                self._swapped_lineups.discard(config.id)
            if programmes is not None:
                self.epg_blobs[config.id] = pack_programmes(programmes, self.strings)
                self._swapped_epg.discard(config.id)
                self._bounds_cache.pop(config.id, None)
            self._touch(config.id)
            h_src = (
                json.dumps(config.to_dict(), sort_keys=True).encode("utf-8")
                + self.lineup_blobs.get(config.id, b"")
                + self.epg_blobs.get(config.id, b"")
            )
            self.channel_hashes[config.id] = hashlib.md5(h_src).hexdigest()
            if mark_dirty:
                self.dirty_channels.add(config.id)
                self.deleted_channels.discard(config.id)
                self.meta_dirty = True
            self._invalidate_renders()

    def extend_channel_schedule(
        self,
        channel_id: str,
        new_programmes: list[dict[str, Any]],
        prune_before_ts: int = 0,
    ) -> None:
        """Prune expired entries and append new programmes directly in packed struct space."""
        if not new_programmes:
            return
        with self._lock:
            cfg = self.channels.get(channel_id)
            if cfg is None:
                return
            old_blob = self._get_epg_blob(channel_id)
            kept = bytearray()
            if old_blob:
                raw = zlib.decompress(old_blob)
                for off in range(0, len(raw), PROG_SIZE):
                    s_ts, dur = struct.unpack_from("<II", raw, off)
                    if s_ts + dur > prune_before_ts:
                        kept.extend(raw[off : off + PROG_SIZE])
            new_raw = zlib.decompress(pack_programmes(new_programmes, self.strings))
            kept.extend(new_raw)
            self.epg_blobs[channel_id] = zlib.compress(bytes(kept), level=6)
            self._swapped_epg.discard(channel_id)
            self._bounds_cache.pop(channel_id, None)
            self.dirty_channels.add(channel_id)
            self.meta_dirty = True
            self._invalidate_renders()

    def set_raw_channel(
        self,
        config: ChannelConfig,
        lineup_blob: bytes,
        epg_blob: bytes,
        content_hash: str,
    ) -> None:
        """Load pre-packed blobs directly (used during fast SQLite hydration)."""
        with self._lock:
            if config.id in self.channels and (lineup_blob or epg_blob):
                self._string_churn += 1
            self.channels[config.id] = config
            if lineup_blob:
                self.lineup_blobs[config.id] = lineup_blob
                self._swapped_lineups.discard(config.id)
            if epg_blob:
                self.epg_blobs[config.id] = epg_blob
                self._swapped_epg.discard(config.id)
                self._bounds_cache.pop(config.id, None)
            self._touch(config.id)
            self.channel_hashes[config.id] = content_hash
            self._invalidate_renders()

    def remove_channel(self, channel_id: str) -> bool:
        with self._lock:
            existed = channel_id in self.channels
            self.channels.pop(channel_id, None)
            self.epg_blobs.pop(channel_id, None)
            self.lineup_blobs.pop(channel_id, None)
            self._last_access.pop(channel_id, None)
            self._bounds_cache.pop(channel_id, None)
            self._swapped_epg.discard(channel_id)
            self._swapped_lineups.discard(channel_id)
            self.channel_hashes.pop(channel_id, None)
            self.dirty_channels.discard(channel_id)
            if existed:
                self._string_churn += 1
                self.deleted_channels.add(channel_id)
                self.meta_dirty = True
                self._invalidate_renders()
            return existed

    # --- DVR / Pseudo-Recordings ---

    def add_recording(self, rec_id: str, rec: dict[str, Any], mark_dirty: bool = True) -> None:
        with self._lock:
            rec_copy = dict(rec)
            rec_copy["id"] = rec_id
            self.recordings[rec_id] = rec_copy
            if mark_dirty:
                self.meta_dirty = True
                self.recordings_dirty = True
            self._invalidate_renders()

    def remove_recording(self, rec_id: str) -> bool:
        with self._lock:
            removed = self.recordings.pop(rec_id, None) is not None
            if removed:
                self.meta_dirty = True
                self.recordings_dirty = True
                self._invalidate_renders()
            return removed

    def list_recordings(self) -> list[dict[str, Any]]:
        with self._lock:
            return sorted(self.recordings.values(), key=lambda r: r.get("added_at", 0), reverse=True)

    # --- Timers (Watch Reminders & Scheduled Recordings) ---

    def add_timer(self, timer_id: str, timer: dict[str, Any], mark_dirty: bool = True) -> None:
        with self._lock:
            t_copy = dict(timer)
            t_copy["id"] = timer_id
            self.timers[timer_id] = t_copy
            if mark_dirty:
                self.meta_dirty = True
                self.timers_dirty = True

    def remove_timer(self, timer_id: str) -> bool:
        with self._lock:
            removed = self.timers.pop(timer_id, None) is not None
            if removed:
                self.meta_dirty = True
                self.timers_dirty = True
            return removed

    def list_timers(self) -> list[dict[str, Any]]:
        with self._lock:
            return sorted(self.timers.values(), key=lambda t: int(t.get("start", 0)))

    def pop_due_timers(self, now_ts: int | None = None) -> list[dict[str, Any]]:
        """Remove and return all timers whose start timestamp has arrived."""
        ts = int(now_ts if now_ts is not None else time.time())
        due: list[dict[str, Any]] = []
        with self._lock:
            for tid in list(self.timers.keys()):
                tmr = self.timers[tid]
                if int(tmr.get("start", 0)) <= ts:
                    due.append(self.timers.pop(tid))
            if due:
                self.meta_dirty = True
                self.timers_dirty = True
        return due

    # --- Channel & Schedule Readers ---

    def set_channel_error(self, channel_id: str, reason: str, fix_hint: str) -> None:
        with self._lock:
            self.channel_errors[channel_id] = (reason, fix_hint)
            self._invalidate_renders()

    def clear_channel_error(self, channel_id: str) -> None:
        with self._lock:
            if self.channel_errors.pop(channel_id, None) is not None:
                self._invalidate_renders()

    def get_channel_error(self, channel_id: str) -> tuple[str, str] | None:
        with self._lock:
            return self.channel_errors.get(channel_id)

    def get_channel(self, channel_id: str) -> ChannelConfig | None:
        with self._lock:
            return self.channels.get(channel_id)

    def get_channel_bounds(self, channel_id: str) -> tuple[int, int, int]:
        with self._lock:
            if channel_id in self.epg_blobs:
                return get_blob_bounds(self.epg_blobs[channel_id])
            if channel_id in self._bounds_cache:
                return self._bounds_cache[channel_id]
            return get_blob_bounds(self._get_epg_blob(channel_id))

    def list_channels(self, enabled_only: bool = False) -> list[ChannelConfig]:
        with self._lock:
            chans = list(self.channels.values())
            if enabled_only:
                chans = [c for c in chans if c.enabled]
            chans.sort(key=lambda c: (c.number, c.name.lower()))
            return chans

    def get_programmes(self, channel_id: str) -> list[dict[str, Any]]:
        with self._lock:
            blob = self._get_epg_blob(channel_id)
            return unpack_programmes(blob, self.strings)

    def get_lineup(self, channel_id: str) -> list[dict[str, Any]]:
        with self._lock:
            blob = self._get_lineup_blob(channel_id)
            return unpack_lineup(blob, self.strings)

    def get_last_programme(self, channel_id: str, skip_fillers: bool = True) -> dict[str, Any] | None:
        """Return the last programme (preferring non-filler/non-Off-Air) in O(1)."""
        with self._lock:
            raw = self._get_raw_epg(channel_id)
            if not raw:
                return None
            count = len(raw) // PROG_SIZE
            if count <= 0:
                return None
            fallback = None
            for i in range(count - 1, max(-1, count - 16), -1):
                prog = _unpack_prog_at(raw, i, self.strings)
                if fallback is None:
                    fallback = prog
                if not skip_fillers:
                    return prog
                if not (int(prog.get("flags", 0)) & FLAG_FILLER) and prog.get("genre") != "Off-Air" and prog.get("path"):
                    return prog
            return fallback

    def get_now_playing(self, channel_id: str, now_ts: int | None = None) -> dict[str, Any] | None:
        ts = int(now_ts if now_ts is not None else time.time())
        with self._lock:
            raw = self._get_raw_epg(channel_id)
            return find_programme_at(b"", ts, self.strings, raw_override=raw) if raw else None

    def get_playing_and_upnext(
        self, channel_id: str, now_ts: int | None = None, max_next: int = 3
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        ts = int(now_ts if now_ts is not None else time.time())
        with self._lock:
            raw = self._get_raw_epg(channel_id)
            return find_playing_and_upnext(b"", ts, self.strings, max_next=max_next, raw_override=raw) if raw else (None, [])

    # --- IPTV Simple Gzip-Cached Feed Builders ---

    def _get_or_build(self, cache_key: str, builder_fn) -> tuple[bytes, str]:
        with self._lock:
            self.evict_render_cache()
            cached = self._render_cache.get(cache_key)
            if cached is not None:
                self._render_cache_ts[cache_key] = time.monotonic()
                return cached
        with self._render_lock:
            with self._lock:
                cached = self._render_cache.get(cache_key)
                if cached is not None:
                    self._render_cache_ts[cache_key] = time.monotonic()
                    return cached
                ver = self.version
            raw_bytes = builder_fn()
            gz_bytes = gzip.compress(raw_bytes, compresslevel=1)
            etag = f'"{hashlib.md5(raw_bytes).hexdigest()}"'
            with self._lock:
                if self.version == ver:
                    self._render_cache[cache_key] = (gz_bytes, etag)
                    self._render_cache_ts[cache_key] = time.monotonic()
                    self.evict_render_cache()
            return gz_bytes, etag

    def _get_or_build_stream(self, cache_key: str, stream_fn) -> tuple[bytes, str]:
        with self._lock:
            self.evict_render_cache()
            cached = self._render_cache.get(cache_key)
            if cached is not None:
                self._render_cache_ts[cache_key] = time.monotonic()
                return cached
        with self._render_lock:
            with self._lock:
                cached = self._render_cache.get(cache_key)
                if cached is not None:
                    self._render_cache_ts[cache_key] = time.monotonic()
                    return cached
                ver = self.version
            comp = zlib.compressobj(1, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
            md5 = hashlib.md5()
            gz_chunks: list[bytes] = []

            def _emit(chunk: bytes) -> None:
                if not chunk:
                    return
                md5.update(chunk)
                c = comp.compress(chunk)
                if c:
                    gz_chunks.append(c)

            stream_fn(_emit)
            tail = comp.flush()
            if tail:
                gz_chunks.append(tail)
            gz_bytes = b"".join(gz_chunks)
            etag = f'"{md5.hexdigest()}"'
            with self._lock:
                if self.version == ver:
                    self._render_cache[cache_key] = (gz_bytes, etag)
                    self._render_cache_ts[cache_key] = time.monotonic()
                    self.evict_render_cache()
            return gz_bytes, etag

    def get_m3u(
        self,
        base_url: str = f"http://{DEFAULT_PROXY_HOST}:{DEFAULT_PROXY_PORT}",
        group_filter: str | None = None,
    ) -> tuple[bytes, str]:
        """Return (gzip_bytes, etag) for IPTV Simple M3U playlist (live + VOD catchup + DVR)."""
        provider_name = detect_friendly_name().replace('"', "'")
        cache_key = f"m3u:{base_url}:{group_filter or ''}:{provider_name}"

        def _build() -> bytes:
            lines = [
                f'#EXTM3U tvg-shift="" x-tvg-url="{base_url}/{XMLTVFLE}" x-tvg-id="" catchup-correction=""'
            ]
            grouping_on = get_setting_bool("Enable_Grouping", True)
            enabled_chans = [
                c
                for c in self.list_channels(enabled_only=True)
                if not c.rules.get("hide_channel") and not c.rules.get("exclude_from_m3u")
            ]
            compacted = _compact_groups(enabled_chans) if grouping_on else {}
            for ch in enabled_chans:
                if ch.rules.get("media_vod"):
                    grp_name = ch.name.replace('"', "")
                    for it in self.get_lineup(ch.id)[:100]:
                        it_title = str(it.get("title") or ch.name).replace('"', "'")
                        it_sub = str(it.get("subtitle") or "").strip()
                        disp = f"{it_title} - {it_sub}".replace('"', "'") if it_sub else it_title
                        it_logo = it.get("icon") or ch.logo or f"{base_url}/logos/{quote(ch.name)}.png?v=2"
                        it_path = quote(str(it.get("path") or ""))
                        it_dur = max(1, int(it.get("duration") or 1800))
                        if not it_path:
                            continue
                        lines.append(
                            f'#EXTINF:{it_dur} tvg-name="{disp}" tvg-logo="{it_logo}" '
                            f'group-title="{grp_name}" media="true",{disp}'
                        )
                        lines.append(
                            f"plugin://{ADDON_ID}/?mode=dvr&title={quote(disp)}&vid={it_path}&seek=0&duration={it_dur}.pvr"
                        )
                    continue
                groups_list = compacted.get(ch.id, [ADDON_NAME]) if grouping_on else [ADDON_NAME]
                if group_filter and group_filter not in groups_list:
                    continue
                eff_num = float(ch.rules.get("renumber") or ch.number)
                ch_num = _format_ch_num(eff_num)
                groups = ";".join(groups_list)

                logo = ch.rules.get("logo_override") or ch.logo or f"{base_url}/logos/{quote(ch.name)}.png?v=2"
                disp_name = f"{ch.rules.get('guide_label', '')} {ch.name}".strip() if ch.rules.get("guide_label") else ch.name
                qname = quote(disp_name)
                qchid = quote(ch.id)
                radio_attr = ' radio="true"' if ch.radio else ""
                ptype = "audio" if ch.radio else "video"
                plogo = f"{base_url}/logos/provider-logo.png?v=3"
                catchup_attr = ""
                if ch.catchup and not ch.radio:
                    csource = (
                        f"plugin://{ADDON_ID}/?mode=vod&name={qname}&chid={qchid}"
                        "&vid={catchup-id}&start={utc}&duration={duration}&stop={utcend}.pvr"
                    )
                    catchup_attr = f' catchup="vod" catchup-days="5" catchup-source="{csource}"'

                lines.append(
                    f'#EXTINF:-1 tvg-id="{ch.id}" tvg-chno="{ch_num}" '
                    f'tvg-name="{disp_name}" tvg-logo="{logo}" '
                    f'provider="{provider_name}" provider-type="{ptype}" provider-logo="{plogo}" '
                    f'realtime="false" group-title="{groups}"{radio_attr}{catchup_attr},{disp_name}'
                )
                for kprop in (ch.extra.get("kodiprops") or ch.rules.get("kodiprops") or []):
                    if kprop:
                        lines.append(f"#KODIPROP:{kprop}")
                for vopt in (ch.extra.get("extvlcopt") or ch.rules.get("extvlcopt") or []):
                    if vopt:
                        lines.append(f"#EXTVLCOPT:{vopt}")
                play_mode = "radio" if ch.radio else "live"
                lines.append(
                    f"plugin://{ADDON_ID}/?mode={play_mode}&name={qname}&chid={qchid}&channel={qchid}.pvr"
                )

            # Append DVR Pseudo-Recordings (IPTV Simple media="true" entries with optional seek)
            for rec in self.list_recordings():
                raw_rid = str(rec.get("id") or "")
                rid = quote(raw_rid)
                rtitle = str(rec.get("title", "Recording")).replace('"', "'")
                rlogo = rec.get("icon") or f"{base_url}/logos/{quote(rtitle)}.png?v=2"
                rpath = quote(rec.get("path", ""))
                rdur = int(rec.get("duration", 1800))
                rseek = max(0, int(rec.get("seek", 0)))
                qtitle = quote(rtitle)
                lines.append(
                    f'#EXTINF:{rdur} tvg-id="{raw_rid}" tvg-name="{rtitle}" tvg-logo="{rlogo}" '
                    f'group-title="Recordings" media="true",{rtitle}'
                )
                lines.append(
                    f"plugin://{ADDON_ID}/?mode=dvr&rec_id={rid}&title={qtitle}&vid={rpath}&seek={rseek}&duration={rdur}&dummy=.pvr"
                )

            return ("\n".join(lines) + "\n").encode("utf-8")

        return self._get_or_build(cache_key, _build)

    def get_xmltv(
        self,
        base_url: str = f"http://{DEFAULT_PROXY_HOST}:{DEFAULT_PROXY_PORT}",
        embed_plot_meta: bool = True,
    ) -> tuple[bytes, str]:
        """Return (gzip_bytes, etag) for XMLTV EPG with catchup-id and Kodi plot item= tags."""
        cache_key = f"xmltv:{base_url}:{int(embed_plot_meta)}"

        def _stream(emit) -> None:
            with self._lock:
                st_snap = self.strings
                channels = [
                    c
                    for c in self.list_channels(enabled_only=True)
                    if not c.rules.get("hide_channel") and not c.rules.get("exclude_from_xmltv") and not c.rules.get("media_vod")
                ]
                blobs_map = {ch.id: self._get_epg_blob(ch.id) for ch in channels}
                errs_map = dict(self.channel_errors)

            parts = [
                '<?xml version="1.0" encoding="UTF-8"?>\n',
                '<tv generator-info-name="PseudoTV Live">\n',
            ]
            for ch in channels:
                logo = ch.logo or f"{base_url}/logos/{quote(ch.name)}.png?v=2"
                parts.append(f'  <channel id="{xml_escape(ch.id)}">\n')
                parts.append(f"    <display-name>{xml_escape(ch.name)}</display-name>\n")
                parts.append(f"    <display-name>{_format_ch_num(ch.number)}</display-name>\n")
                if logo:
                    parts.append(f'    <icon src="{xml_escape(logo)}" />\n')
                parts.append("  </channel>\n")
            emit("".join(parts).encode("utf-8"))
            parts.clear()

            catchup_tok_cache: dict[int, str] = {}
            plot_esc_cache: dict[int, str] = {}
            sub_esc_cache: dict[int, str] = {}
            tok_prefix_cache: dict[tuple[str, int, int, int], bytes] = {}
            now_ts = int(time.time())

            for ch in channels:
                blob = blobs_map.get(ch.id, b"")
                _min_s, max_stop, p_count = get_blob_bounds(blob) if blob else (0, 0, 0)
                ch_id_esc = xml_escape(ch.id)

                if p_count == 0 or max_stop <= now_ts:
                    # Emit "Unavailable" EPG slots with actionable troubleshooting description
                    err = errs_map.get(ch.id)
                    reason = err[0] if err else "Channel schedule is currently unavailable."
                    hint = err[1] if err else "Verify the channel source or library media, then run Rebuild Guide in Channel Manager."
                    desc_esc = xml_escape(f"{reason} {hint}".strip())
                    slot_start = (now_ts - (now_ts % 3600)) - 3600
                    for i in range(13):  # 26-hour horizon in 2h blocks
                        s_ts = slot_start + i * 7200
                        e_ts = s_ts + 7200
                        parts.append(
                            f'  <programme start="{_fmt_xmltv_time(s_ts)}" stop="{_fmt_xmltv_time(e_ts)}" channel="{ch_id_esc}">\n'
                        )
                        parts.append("    <title>Unavailable</title>\n")
                        parts.append(f"    <desc>{desc_esc}</desc>\n")
                        parts.append("    <category>Undefined</category>\n")
                        parts.append("  </programme>\n")
                    emit("".join(parts).encode("utf-8"))
                    parts.clear()
                    continue

                raw = zlib.decompress(blob)
                for (
                    start_ts,
                    duration,
                    title_id,
                    sub_id,
                    plot_id,
                    path_id,
                    icon_id,
                    genre_id,
                    meta_bin,
                    flags,
                ) in PROG_STRUCT.iter_unpack(raw):
                    start_s = _fmt_xmltv_time(start_ts)
                    stop_s = _fmt_xmltv_time(start_ts + duration)
                    title = st_snap.get(title_id) or ch.name
                    sub_esc = sub_esc_cache.get(sub_id)
                    if sub_esc is None:
                        sub_raw = st_snap.get(sub_id)
                        sub_esc = xml_escape(sub_raw) if sub_raw else ""
                        sub_esc_cache[sub_id] = sub_esc
                    icon = st_snap.get(icon_id)
                    genre = st_snap.get(genre_id)
                    meta = unpack_meta(meta_bin, st_snap)

                    catchup_attr = ""
                    if ch.catchup and path_id and not (flags & FLAG_LIVE):
                        cid_tok = catchup_tok_cache.get(path_id)
                        if cid_tok is None:
                            cid_tok = encode_item_token({"p": st_snap.get(path_id)})
                            catchup_tok_cache[path_id] = cid_tok
                        catchup_attr = f' catchup-id="{cid_tok}"'

                    parts.append(
                        f'  <programme start="{start_s}" stop="{stop_s}" channel="{ch_id_esc}"{catchup_attr}>\n'
                    )
                    parts.append(f"    <title>{xml_escape(title)}</title>\n")
                    if sub_esc:
                        parts.append(f"    <sub-title>{sub_esc}</sub-title>\n")

                    plot_esc = plot_esc_cache.get(plot_id)
                    if plot_esc is None:
                        p_raw = (st_snap.get(plot_id) or "").strip()
                        plot_esc = xml_escape(p_raw) if p_raw else ""
                        plot_esc_cache[plot_id] = plot_esc

                    if embed_plot_meta and path_id:
                        media_path = st_snap.get(path_id)
                        if media_path:
                            pkey = (ch.id, path_id, title_id, duration)
                            pref = tok_prefix_cache.get(pkey)
                            if pref is None:
                                pref = (
                                    f'{{"c":{json.dumps(ch.id)},"f":{json.dumps(media_path)},'
                                    f'"t":{json.dumps(title)},"d":{int(duration)},"s":'
                                ).encode("utf-8")
                                tok_prefix_cache[pkey] = pref
                            tok_raw = pref + f'{int(start_ts)},"e":{int(start_ts + duration)}}}'.encode("utf-8")
                            tok = base64.urlsafe_b64encode(tok_raw).decode("ascii").rstrip("=")
                            desc_esc = f'{plot_esc} [COLOR item="{tok}"][/COLOR]' if plot_esc else f'[COLOR item="{tok}"][/COLOR]'
                        else:
                            desc_esc = plot_esc
                    else:
                        desc_esc = plot_esc
                    if desc_esc:
                        parts.append(f"    <desc>{desc_esc}</desc>\n")

                    if genre:
                        cat_parts = [g.strip() for g in re.split(r"\s*/\s*|\s*,\s*|\s*;\s*", genre) if g.strip()]
                        for g in cat_parts:
                            parts.append(f"    <category>{xml_escape(g)}</category>\n")
                    if icon:
                        parts.append(f'    <icon src="{xml_escape(icon)}" />\n')
                    if duration > 0:
                        parts.append(f'    <length units="seconds">{duration}</length>\n')
                    if meta:
                        ep_num = meta.get("episode_xmltv")
                        if ep_num:
                            parts.append(
                                f'    <episode-num system="xmltv_ns">{xml_escape(str(ep_num))}</episode-num>\n'
                            )
                        s_val, e_val = meta.get("season"), meta.get("episode")
                        if s_val is not None and e_val is not None:
                            try:
                                si, ei = int(s_val), int(e_val)
                                if si > 0 and ei > 0:
                                    parts.append(f'    <episode-num system="onscreen">S{si:02d}E{ei:02d}</episode-num>\n')
                            except (TypeError, ValueError):
                                pass
                        if meta.get("year"):
                            parts.append(f"    <date>{xml_escape(str(meta['year']))}</date>\n")
                        mpaa_val = str(meta.get("mpaa") or "").strip()
                        if mpaa_val and mpaa_val.upper() != "NA":
                            rsys = "VCHIP" if mpaa_val.upper().startswith("TV-") else "MPAA"
                            parts.append(
                                f'    <rating system="{rsys}"><value>{xml_escape(mpaa_val)}</value></rating>\n'
                            )
                        star_val = meta.get("rating")
                        if star_val:
                            try:
                                s_score = int(round(float(star_val)))
                                if s_score > 0:
                                    parts.append(f"    <star-rating><value>{s_score}/10</value></star-rating>\n")
                            except (TypeError, ValueError):
                                pass
                        if meta.get("playcount") == 0:
                            parts.append("    <new />\n")
                        dirs = (meta.get("director") or [])[:5]
                        wrts = (meta.get("writer") or [])[:5]
                        acts = (meta.get("cast") or [])[:5]
                        if dirs or wrts or acts:
                            parts.append("    <credits>\n")
                            for d_name in dirs:
                                parts.append(f"      <director>{xml_escape(str(d_name))}</director>\n")
                            for w_name in wrts:
                                parts.append(f"      <writer>{xml_escape(str(w_name))}</writer>\n")
                            for a_item in acts:
                                a_name = a_item.get("name") if isinstance(a_item, dict) else a_item
                                if a_name:
                                    parts.append(f"      <actor>{xml_escape(str(a_name))}</actor>\n")
                            parts.append("    </credits>\n")
                    parts.append("  </programme>\n")
                if parts:
                    emit("".join(parts).encode("utf-8"))
                    parts.clear()

            emit(b"</tv>\n")

        return self._get_or_build_stream(cache_key, _stream)

    def get_genres(self) -> tuple[bytes, str]:
        """Return (gzip_bytes, etag) for IPTV Simple genres.xml.

        Mirrors nightly's buildGenres expansion: starts from remotes/genres.xml + GENRE_COLORS
        + _GENRE_ALIASES, then dynamically adds every unique <category> from the active EPG
        programmes, normalized to base DVB 0xN0 IDs so Estuary epg-genres/*.png match.
        """

        def _build() -> bytes:
            base_map: dict[str, int] = {}
            display_names: dict[str, tuple[str, int]] = {}

            # 1. Seed from remotes/genres.xml if present
            genres_file = os.path.join(get_addon_path(), "remotes", "genres.xml")
            if os.path.isfile(genres_file):
                try:
                    import xml.etree.ElementTree as ET
                    tree = ET.parse(genres_file)
                    for el in tree.getroot().findall("genre"):
                        gid_str = el.attrib.get("genreId", "")
                        if not gid_str or not el.text:
                            continue
                        code = int(gid_str, 16) & 0xF0
                        for part in el.text.split(" / "):
                            p = part.strip()
                            if p:
                                low = p.lower()
                                base_map.setdefault(low, code)
                                display_names.setdefault(low, (p, code))
                except Exception:
                    pass

            # 2. Merge GENRE_COLORS and _GENRE_ALIASES
            for name, code in GENRE_COLORS.items():
                bcode = code & 0xF0
                low = name.lower()
                base_map[low] = bcode
                display_names[low] = (name, bcode)
            for name, code in _GENRE_ALIASES.items():
                bcode = code & 0xF0
                base_map.setdefault(name, bcode)
                display_names.setdefault(name, (name.title(), bcode))

            # 3. Dynamically expand with actual programme <category> values across all channels
            # (including evicted SQLite-backed blobs, without re-pinning them in RAM)
            seen_genre_ids: set[int] = set()
            with self._lock:
                st_snap = self.strings
                ch_list = self.list_channels(enabled_only=True)
                mem_blobs = {ch.id: self.epg_blobs.get(ch.id) for ch in ch_list}
                db_ref = self._db
            for ch in ch_list:
                blob = mem_blobs.get(ch.id)
                if blob is None and db_ref is not None:
                    blob = db_ref.load_channel_blob(ch.id, "epg")
                if not blob:
                    continue
                raw = zlib.decompress(blob)
                for off in range(0, len(raw), PROG_SIZE):
                    (_s, _d, _t, _sub, _pl, _pa, _ic, gid, _m, _fl) = PROG_STRUCT.unpack_from(raw, off)
                    if gid:
                        seen_genre_ids.add(gid)

            for gid in seen_genre_ids:
                g_str = st_snap.get(gid)
                if not g_str:
                    continue
                parts_cat = [c.strip() for c in re.split(r"\s*/\s*|\s*,\s*|\s*;\s*", g_str) if c.strip()]
                first_matched: int | None = None
                for c in parts_cat:
                    matched = _match_dvb_base_code(c, base_map)
                    if matched is not None:
                        if first_matched is None:
                            first_matched = matched
                        if c.lower() not in display_names:
                            display_names[c.lower()] = (c, matched)
                # Emit full catcombo pairing (e.g. "Comedy / Drama") just like nightly buildGenres
                if len(parts_cat) > 1 and first_matched is not None:
                    combo = " / ".join(parts_cat)
                    if combo.lower() not in display_names:
                        display_names[combo.lower()] = (combo, first_matched)

            parts = [
                '<?xml version="1.0" encoding="UTF-8"?>\n<genres>\n',
                f"  <name>{xml_escape(ADDON_NAME)}</name>\n",
            ]
            for _low, (label, code) in sorted(display_names.items(), key=lambda kv: (kv[1][1], kv[0])):
                parts.append(f'  <genre genreId="0x{code:02X}">{xml_escape(label)}</genre>\n')
            parts.append("</genres>\n")
            return "".join(parts).encode("utf-8")

        return self._get_or_build("genres", _build)

    def get_groups_xml(self, radio: bool = False) -> tuple[bytes, str]:
        """Return (gzip_bytes, etag) for IPTV Simple customTVGroups / customRadioGroups XML."""
        key = "radio_groups" if radio else "tv_groups"

        def _build() -> bytes:
            chans = [c for c in self.list_channels(enabled_only=True) if c.radio == radio]
            compacted = _compact_groups(chans)
            seen: list[str] = []
            for ch in chans:
                for g in compacted.get(ch.id, []):
                    if g and g not in seen:
                        seen.append(g)
            tag = "customRadioGroups" if radio else "customTVGroups"
            parts = [f'<?xml version="1.0" encoding="UTF-8"?>\n<{tag}>\n']
            for g in seen:
                parts.append(f"  <channelGroupName>{xml_escape(g)}</channelGroupName>\n")
            parts.append(f"</{tag}>\n")
            return "".join(parts).encode("utf-8")

        return self._get_or_build(key, _build)

    def get_providers_xml(self) -> tuple[bytes, str]:
        """Return (gzip_bytes, etag) for IPTV Simple providers.xml."""
        provider_name = detect_friendly_name()

        def _build() -> bytes:
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                "<providerMappings>\n"
                f"  <providerMapping>\n"
                f"    <providerName>{xml_escape(provider_name)}</providerName>\n"
                f"    <providerType>addon</providerType>\n"
                f"  </providerMapping>\n"
                "</providerMappings>\n"
            )
            return xml.encode("utf-8")

        return self._get_or_build(f"providers:{provider_name}", _build)

    def drain_dirty(self) -> tuple[set[str], set[str], bool]:
        """Return and clear dirty/deleted channel sets for DB flushing."""
        dirty, deleted, meta, _rec, _tmr = self.drain_dirty_granular()
        return dirty, deleted, meta

    def drain_dirty_granular(self) -> tuple[set[str], set[str], bool, bool, bool]:
        """Return and clear dirty/deleted channels plus granular meta/recordings/timers flags."""
        with self._lock:
            dirty = set(self.dirty_channels)
            deleted = set(self.deleted_channels)
            meta = self.meta_dirty
            rec = self.recordings_dirty
            tmr = self.timers_dirty
            self.dirty_channels.clear()
            self.deleted_channels.clear()
            self.meta_dirty = False
            self.recordings_dirty = False
            self.timers_dirty = False
            return dirty, deleted, meta, rec, tmr

    def memory_stats(self) -> dict[str, int]:
        with self._lock:
            epg_bytes = sum(len(b) for b in self.epg_blobs.values())
            lineup_bytes = sum(len(b) for b in self.lineup_blobs.values())
            cache_bytes = sum(len(gz) for gz, _ in self._render_cache.values())
            str_bytes = self.strings.approx_bytes()
            prog_count = sum(self.get_channel_bounds(cid)[2] for cid in self.channels)
            vod_channels = sum(1 for c in self.channels.values() if c.enabled and c.rules.get("media_vod"))
            return {
                "channels": len(self.channels),
                "vod_channels": vod_channels,
                "live_channels": max(0, len(self.channels) - vod_channels),
                "recordings": len(self.recordings),
                "timers": len(self.timers),
                "programmes": prog_count,
                "strings_count": len(self.strings),
                "strings_bytes": str_bytes,
                "epg_bytes": epg_bytes,
                "lineup_bytes": lineup_bytes,
                "epg_compressed_bytes": epg_bytes,
                "lineup_compressed_bytes": lineup_bytes,
                "render_cache_gzip_bytes": cache_bytes,
                "total_payload_bytes": str_bytes + epg_bytes + lineup_bytes + cache_bytes,
                "swapped_epg": len(self._swapped_epg),
                "swapped_lineups": len(self._swapped_lineups),
                "swap_outs": self._swap_outs,
                "page_ins": self._page_ins,
            }
