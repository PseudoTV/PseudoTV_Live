"""In-memory quantized & compressed store for PseudoTV Live MEM Edition.

Design goals:
- Minimize RAM on Android TV / Shield (2-3 GB RAM, 50-300 channels, 3-7 day EPG).
- String interning deduplicates repeated genres, paths, titles, plots, and artwork URLs.
- Programmes and lineup items are quantized into fixed-width C structs (38B / 34B)
  and stored per-channel as zlib-compressed binary blocks.
- Rendered M3U, XMLTV, and Genres payloads are cached in RAM as gzip-compressed bytes
  with strong ETags, decompressed in C only if a client does not accept gzip.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import struct
import threading
import time
import zlib
from dataclasses import dataclass, field, asdict
from typing import Any, Iterable
from xml.sax.saxutils import escape as xml_escape

from .constants import (
    DEFAULT_PROXY_HOST,
    DEFAULT_PROXY_PORT,
    FLAG_NONE,
    GENRE_COLORS,
)

# 38 bytes per programme:
# start_ts(I), duration(I), title_id(I), subtitle_id(I), plot_id(I),
# path_id(I), icon_id(I), genre_id(I), meta_id(I), flags(H)
PROG_STRUCT = struct.Struct("<IIIIIIIIIH")
PROG_SIZE = PROG_STRUCT.size

# 34 bytes per lineup media item:
# duration(I), title_id(I), subtitle_id(I), plot_id(I),
# path_id(I), icon_id(I), genre_id(I), meta_id(I), flags(H)
LINEUP_STRUCT = struct.Struct("<IIIIIIIIH")
LINEUP_SIZE = LINEUP_STRUCT.size

_EPOCH_OFFSET_FMT = "%Y%m%d%H%M%S +0000"


class StringTable:
    """Bi-directional interning table mapping strings <-> uint32 IDs."""

    __slots__ = ("_strings", "_index")

    def __init__(self) -> None:
        self._strings: list[str] = [""]
        self._index: dict[str, int] = {"": 0}

    def __len__(self) -> int:
        return len(self._strings)

    def intern(self, value: str | None) -> int:
        if not value:
            return 0
        idx = self._index.get(value)
        if idx is not None:
            return idx
        idx = len(self._strings)
        self._strings.append(value)
        self._index[value] = idx
        return idx

    def get(self, idx: int) -> str:
        if 0 <= idx < len(self._strings):
            return self._strings[idx]
        return ""

    def dump(self) -> bytes:
        """Serialize string table to a zlib-compressed binary blob."""
        parts = [struct.pack("<I", len(self._strings))]
        for s in self._strings[1:]:
            b = s.encode("utf-8", errors="replace")
            parts.append(struct.pack("<I", len(b)))
            parts.append(b)
        return zlib.compress(b"".join(parts), level=6)

    @classmethod
    def load(cls, blob: bytes) -> "StringTable":
        st = cls()
        if not blob:
            return st
        raw = zlib.decompress(blob)
        (count,) = struct.unpack_from("<I", raw, 0)
        offset = 4
        strings = [""]
        index = {"": 0}
        for i in range(1, count):
            (slen,) = struct.unpack_from("<I", raw, offset)
            offset += 4
            s = raw[offset : offset + slen].decode("utf-8", errors="replace")
            offset += slen
            strings.append(s)
            index[s] = i
        st._strings = strings
        st._index = index
        return st

    def approx_bytes(self) -> int:
        return sum(len(s) for s in self._strings)


@dataclass(slots=True)
class ChannelConfig:
    """Compact channel definition."""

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
    catchup: bool = False
    radio: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChannelConfig":
        return cls(
            id=str(data["id"]),
            number=float(data.get("number", 1)),
            name=str(data.get("name", f"Channel {data.get('number', 1)}")),
            source_type=str(data.get("source_type", "library")),
            source_paths=list(data.get("source_paths", [])),
            groups=list(data.get("groups", [])),
            logo=str(data.get("logo", "")),
            rules=dict(data.get("rules", {})),
            filler_mode=str(data.get("filler_mode", "")),
            enabled=bool(data.get("enabled", True)),
            catchup=bool(data.get("catchup", False)),
            radio=bool(data.get("radio", False)),
            extra=dict(data.get("extra", {})),
        )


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
        meta = p.get("meta")
        meta_str = json.dumps(meta, separators=(",", ":")) if meta else ""
        meta_id = st.intern(meta_str)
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
                meta_id,
                flags,
            )
        )
    return zlib.compress(bytes(buf), level=6)


def unpack_programmes(blob: bytes, st: StringTable) -> list[dict[str, Any]]:
    """Decompress a channel's programme block into dicts."""
    if not blob:
        return []
    raw = zlib.decompress(blob)
    out: list[dict[str, Any]] = []
    for (
        start_ts,
        duration,
        title_id,
        sub_id,
        plot_id,
        path_id,
        icon_id,
        genre_id,
        meta_id,
        flags,
    ) in PROG_STRUCT.iter_unpack(raw):
        meta_str = st.get(meta_id)
        out.append(
            {
                "start": start_ts,
                "duration": duration,
                "stop": start_ts + duration,
                "title": st.get(title_id),
                "subtitle": st.get(sub_id),
                "plot": st.get(plot_id),
                "path": st.get(path_id),
                "icon": st.get(icon_id),
                "genre": st.get(genre_id),
                "meta": json.loads(meta_str) if meta_str else {},
                "flags": flags,
            }
        )
    return out


def find_programme_at(blob: bytes, target_ts: int, st: StringTable) -> dict[str, Any] | None:
    """Binary-search packed EPG block for the programme airing at target_ts."""
    if not blob:
        return None
    raw = zlib.decompress(blob)
    count = len(raw) // PROG_SIZE
    if count == 0:
        return None

    lo, hi = 0, count - 1
    match_idx = -1
    while lo <= hi:
        mid = (lo + hi) // 2
        offset = mid * PROG_SIZE
        start_ts, duration = struct.unpack_from("<II", raw, offset)
        if start_ts <= target_ts < start_ts + duration:
            match_idx = mid
            break
        if target_ts < start_ts:
            hi = mid - 1
        else:
            lo = mid + 1

    if match_idx < 0:
        return None

    (
        start_ts,
        duration,
        title_id,
        sub_id,
        plot_id,
        path_id,
        icon_id,
        genre_id,
        meta_id,
        flags,
    ) = PROG_STRUCT.unpack_from(raw, match_idx * PROG_SIZE)
    meta_str = st.get(meta_id)
    return {
        "start": start_ts,
        "duration": duration,
        "stop": start_ts + duration,
        "offset": max(0, target_ts - start_ts),
        "title": st.get(title_id),
        "subtitle": st.get(sub_id),
        "plot": st.get(plot_id),
        "path": st.get(path_id),
        "icon": st.get(icon_id),
        "genre": st.get(genre_id),
        "meta": json.loads(meta_str) if meta_str else {},
        "flags": flags,
    }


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
        meta = item.get("meta")
        meta_str = json.dumps(meta, separators=(",", ":")) if meta else ""
        meta_id = st.intern(meta_str)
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
                meta_id,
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
        meta_id,
        flags,
    ) in LINEUP_STRUCT.iter_unpack(raw):
        meta_str = st.get(meta_id)
        out.append(
            {
                "duration": duration,
                "title": st.get(title_id),
                "subtitle": st.get(sub_id),
                "plot": st.get(plot_id),
                "path": st.get(path_id),
                "icon": st.get(icon_id),
                "genre": st.get(genre_id),
                "meta": json.loads(meta_str) if meta_str else {},
                "flags": flags,
            }
        )
    return out


def _fmt_xmltv_time(epoch_ts: int) -> str:
    return time.strftime(_EPOCH_OFFSET_FMT, time.gmtime(epoch_ts))


def _format_ch_num(num: float) -> str:
    return str(int(num)) if float(num).is_integer() else str(num)


class MemStore:
    """Thread-safe central in-memory store for channels, lineups, EPG, and IPTV Simple payloads."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.strings = StringTable()
        self.channels: dict[str, ChannelConfig] = {}
        self.epg_blobs: dict[str, bytes] = {}
        self.lineup_blobs: dict[str, bytes] = {}
        self.channel_hashes: dict[str, str] = {}
        self.dirty_channels: set[str] = set()
        self.deleted_channels: set[str] = set()
        self.meta_dirty: bool = False
        # key -> (gzip_bytes, etag)
        self._render_cache: dict[str, tuple[bytes, str]] = {}
        self.version: int = 0

    def _invalidate_renders(self) -> None:
        self._render_cache.clear()
        self.version += 1

    def upsert_channel(
        self,
        config: ChannelConfig,
        lineup_items: list[dict[str, Any]] | None = None,
        programmes: list[dict[str, Any]] | None = None,
        mark_dirty: bool = True,
    ) -> None:
        with self._lock:
            self.channels[config.id] = config
            if lineup_items is not None:
                self.lineup_blobs[config.id] = pack_lineup(lineup_items, self.strings)
            if programmes is not None:
                self.epg_blobs[config.id] = pack_programmes(programmes, self.strings)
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

    def set_raw_channel(
        self,
        config: ChannelConfig,
        lineup_blob: bytes,
        epg_blob: bytes,
        content_hash: str,
    ) -> None:
        """Load pre-packed blobs directly (used during fast SQLite hydration)."""
        with self._lock:
            self.channels[config.id] = config
            if lineup_blob:
                self.lineup_blobs[config.id] = lineup_blob
            if epg_blob:
                self.epg_blobs[config.id] = epg_blob
            self.channel_hashes[config.id] = content_hash
            self._invalidate_renders()

    def remove_channel(self, channel_id: str) -> bool:
        with self._lock:
            existed = channel_id in self.channels
            self.channels.pop(channel_id, None)
            self.epg_blobs.pop(channel_id, None)
            self.lineup_blobs.pop(channel_id, None)
            self.channel_hashes.pop(channel_id, None)
            self.dirty_channels.discard(channel_id)
            if existed:
                self.deleted_channels.add(channel_id)
                self.meta_dirty = True
                self._invalidate_renders()
            return existed

    def get_channel(self, channel_id: str) -> ChannelConfig | None:
        with self._lock:
            return self.channels.get(channel_id)

    def list_channels(self, enabled_only: bool = False) -> list[ChannelConfig]:
        with self._lock:
            chans = list(self.channels.values())
            if enabled_only:
                chans = [c for c in chans if c.enabled]
            chans.sort(key=lambda c: (c.number, c.name.lower()))
            return chans

    def get_programmes(self, channel_id: str) -> list[dict[str, Any]]:
        with self._lock:
            blob = self.epg_blobs.get(channel_id, b"")
            return unpack_programmes(blob, self.strings)

    def get_lineup(self, channel_id: str) -> list[dict[str, Any]]:
        with self._lock:
            blob = self.lineup_blobs.get(channel_id, b"")
            return unpack_lineup(blob, self.strings)

    def get_now_playing(self, channel_id: str, now_ts: int | None = None) -> dict[str, Any] | None:
        ts = int(now_ts if now_ts is not None else time.time())
        with self._lock:
            blob = self.epg_blobs.get(channel_id, b"")
            return find_programme_at(blob, ts, self.strings)

    def _get_or_build(self, cache_key: str, builder_fn) -> tuple[bytes, str]:
        with self._lock:
            cached = self._render_cache.get(cache_key)
            if cached is not None:
                return cached
            raw_bytes = builder_fn()
            gz_bytes = gzip.compress(raw_bytes, compresslevel=5)
            etag = f'"{hashlib.md5(raw_bytes).hexdigest()}"'
            self._render_cache[cache_key] = (gz_bytes, etag)
            return gz_bytes, etag

    def get_m3u(
        self,
        base_url: str = f"http://{DEFAULT_PROXY_HOST}:{DEFAULT_PROXY_PORT}",
        group_filter: str | None = None,
    ) -> tuple[bytes, str]:
        """Return (gzip_bytes, etag) for M3U playlist."""
        cache_key = f"m3u:{base_url}:{group_filter or ''}"

        def _build() -> bytes:
            lines = ['#EXTM3U x-tvg-url="' + f'{base_url}/xmltv"']
            for ch in self.list_channels(enabled_only=True):
                if group_filter and group_filter not in ch.groups:
                    continue
                ch_num = _format_ch_num(ch.number)
                groups = ";".join(ch.groups) if ch.groups else "PseudoTV"
                logo = ch.logo or f"{base_url}/logo/{ch.id}"
                radio_attr = ' radio="true"' if ch.radio else ""
                catchup_attr = ' catchup="default"' if ch.catchup else ""
                lines.append(
                    f'#EXTINF:-1 tvg-id="{ch.id}" tvg-chno="{ch_num}" '
                    f'tvg-name="{ch.name}" tvg-logo="{logo}" '
                    f'group-title="{groups}"{radio_attr}{catchup_attr},{ch.name}'
                )
                lines.append(f"plugin://plugin.video.pseudotv.live/?mode=play&channel={ch.id}")
            return ("\n".join(lines) + "\n").encode("utf-8")

        return self._get_or_build(cache_key, _build)

    def get_xmltv(
        self,
        base_url: str = f"http://{DEFAULT_PROXY_HOST}:{DEFAULT_PROXY_PORT}",
    ) -> tuple[bytes, str]:
        """Return (gzip_bytes, etag) for XMLTV EPG."""
        cache_key = f"xmltv:{base_url}"

        def _build() -> bytes:
            parts = [
                '<?xml version="1.0" encoding="UTF-8"?>\n',
                '<tv generator-info-name="PseudoTV Live MEM">\n',
            ]
            channels = self.list_channels(enabled_only=True)
            for ch in channels:
                logo = ch.logo or f"{base_url}/logo/{ch.id}"
                parts.append(f'  <channel id="{xml_escape(ch.id)}">\n')
                parts.append(f"    <display-name>{xml_escape(ch.name)}</display-name>\n")
                parts.append(f"    <display-name>{_format_ch_num(ch.number)}</display-name>\n")
                if logo:
                    parts.append(f'    <icon src="{xml_escape(logo)}" />\n')
                parts.append("  </channel>\n")

            for ch in channels:
                blob = self.epg_blobs.get(ch.id, b"")
                if not blob:
                    continue
                raw = zlib.decompress(blob)
                ch_id_esc = xml_escape(ch.id)
                for (
                    start_ts,
                    duration,
                    title_id,
                    sub_id,
                    plot_id,
                    _path_id,
                    icon_id,
                    genre_id,
                    meta_id,
                    _flags,
                ) in PROG_STRUCT.iter_unpack(raw):
                    start_s = _fmt_xmltv_time(start_ts)
                    stop_s = _fmt_xmltv_time(start_ts + duration)
                    title = self.strings.get(title_id) or ch.name
                    sub = self.strings.get(sub_id)
                    plot = self.strings.get(plot_id)
                    icon = self.strings.get(icon_id)
                    genre = self.strings.get(genre_id)
                    meta_str = self.strings.get(meta_id)
                    meta = json.loads(meta_str) if meta_str else {}

                    parts.append(
                        f'  <programme start="{start_s}" stop="{stop_s}" channel="{ch_id_esc}">\n'
                    )
                    parts.append(f"    <title>{xml_escape(title)}</title>\n")
                    if sub:
                        parts.append(f"    <sub-title>{xml_escape(sub)}</sub-title>\n")
                    if plot:
                        parts.append(f"    <desc>{xml_escape(plot)}</desc>\n")
                    if genre:
                        for g in genre.split(" / "):
                            g = g.strip()
                            if g:
                                parts.append(f"    <category>{xml_escape(g)}</category>\n")
                    if icon:
                        parts.append(f'    <icon src="{xml_escape(icon)}" />\n')
                    ep_num = meta.get("episode_xmltv")
                    if ep_num:
                        parts.append(
                            f'    <episode-num system="xmltv_ns">{xml_escape(str(ep_num))}</episode-num>\n'
                        )
                    if meta.get("year"):
                        parts.append(f"    <date>{xml_escape(str(meta['year']))}</date>\n")
                    if meta.get("mpaa"):
                        parts.append(
                            f"    <rating><value>{xml_escape(str(meta['mpaa']))}</value></rating>\n"
                        )
                    parts.append("  </programme>\n")

            parts.append("</tv>\n")
            return "".join(parts).encode("utf-8")

        return self._get_or_build(cache_key, _build)

    def get_genres(self) -> tuple[bytes, str]:
        """Return (gzip_bytes, etag) for IPTV Simple genres.xml."""

        def _build() -> bytes:
            parts = ['<?xml version="1.0" encoding="UTF-8"?>\n<genres>\n']
            for name, code in GENRE_COLORS.items():
                parts.append(f'  <genre type="{code}" subtype="0">{xml_escape(name)}</genre>\n')
            parts.append("</genres>\n")
            return "".join(parts).encode("utf-8")

        return self._get_or_build("genres", _build)

    def drain_dirty(self) -> tuple[set[str], set[str], bool]:
        """Return and clear dirty/deleted channel sets for DB flushing."""
        with self._lock:
            dirty = set(self.dirty_channels)
            deleted = set(self.deleted_channels)
            meta = self.meta_dirty
            self.dirty_channels.clear()
            self.deleted_channels.clear()
            self.meta_dirty = False
            return dirty, deleted, meta

    def memory_stats(self) -> dict[str, int]:
        with self._lock:
            epg_bytes = sum(len(b) for b in self.epg_blobs.values())
            lineup_bytes = sum(len(b) for b in self.lineup_blobs.values())
            cache_bytes = sum(len(gz) for gz, _ in self._render_cache.values())
            str_bytes = self.strings.approx_bytes()
            return {
                "channels": len(self.channels),
                "strings_count": len(self.strings),
                "strings_bytes": str_bytes,
                "epg_compressed_bytes": epg_bytes,
                "lineup_compressed_bytes": lineup_bytes,
                "render_cache_gzip_bytes": cache_bytes,
                "total_payload_bytes": str_bytes + epg_bytes + lineup_bytes + cache_bytes,
            }
