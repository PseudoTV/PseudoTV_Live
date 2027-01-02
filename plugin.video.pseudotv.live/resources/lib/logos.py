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

"""Fast in-memory multi-source channel logo resolver for PseudoTV Live.

Indexes and resolves channel logos in O(1) across:
1. User logos folder (addon_data/logos & User_Folder/logos)
2. Bundled addon resources/images/
3. Installed loose-image Kodi resource packs (resource.images.pseudotv.logos, tvlogos.com)
4. Installed Textures.xbt Kodi resource packs (studios.white/coloured, moviegenreicons, musicgenreicons)
5. Kodi VideoLibrary TV Show clearlogo / clearart
6. Fallback transparent watermark (wlogo.png)
"""

from __future__ import annotations

import difflib
import os
import re
import sqlite3
import struct
import tempfile
import threading
import urllib.parse
import urllib.request
import zlib
from collections import OrderedDict
from typing import Any

from .kodi_compat import (
    IN_KODI,
    get_addon_data_dir,
    get_addon_path,
    get_setting,
    log,
    translate_path,
)
from .kodi_rpc import KodiRPC

try:
    import xbmcvfs
except ImportError:
    xbmcvfs = None

_BLANK_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)

_LOOSE_RESOURCE_ADDONS = (
    "resource.images.pseudotv.logos",
    "resource.images.tvlogos.com",
)

_XBT_RESOURCE_ADDONS = (
    "resource.images.studios.white",
    "resource.images.studios.coloured",
    "resource.images.moviegenreicons.transparent",
    "resource.images.moviegenreicons.white",
    "resource.images.musicgenreicons.text",
    "resource.images.recordlabels.white",
)

_CLEAN_RE = re.compile(r"[^a-z0-9]+")
_DECADE_SITCOM_RE = re.compile(r"^(\d{2})s?\s+sitcoms?$")
_FUZZY_STOPWORDS = {
    "the", "and", "tv", "hd", "24", "7", "247", "live", "channel", "ch", "network",
    "movies", "movie", "shows", "show", "series", "hits", "classics", "classic", "radio", "music",
}


def _norm(name: str) -> str:
    s = os.path.splitext(name)[0].lower().replace("'", "").replace("&", " and ")
    return _CLEAN_RE.sub(" ", s).strip()


def _candidate_keys(raw_name: str) -> list[str]:
    """Generate ordered normalized lookup keys for a channel name."""
    base = _norm(raw_name)
    if not base:
        return []
    keys: list[str] = [base]

    def _add(k: str) -> None:
        k = k.strip()
        if k and k not in keys:
            keys.append(k)

    # Strip common suffixes ("24 7", "channel", "movies", "tv", "radio", "mix", "episodes")
    for suffix in (" 24 7", " channel", " network", " movies", " tv", " radio", " mix", " episodes", " seasons", " tv shows"):
        if base.endswith(suffix):
            _add(base[: -len(suffix)])

    # Handle "50s sitcoms" -> "50s tv", "00s sitcoms" -> "00s tv"
    m = _DECADE_SITCOM_RE.match(base)
    if m:
        _add(f"{m.group(1)}s tv")
        _add("comedy")

    # Plural -> singular ("chillers" -> "chiller")
    if base.endswith("s") and len(base) > 4:
        _add(base[:-1])

    # Split hyphenated / multi-part titles ("marvel cinematic universe movies" -> first words)
    if " - " in raw_name:
        left = _norm(raw_name.split(" - ", 1)[0])
        _add(left)

    return keys


def _parse_xbt_entries(xbt_path: str) -> list[tuple[str, int, int]]:
    """Read XBTF frame header directory without loading texture pixel payloads."""
    entries: list[tuple[str, int, int]] = []
    try:
        with open(xbt_path, "rb") as fh:
            hdr = fh.read(9)
            if len(hdr) < 9 or hdr[:4] != b"XBTF":
                return entries
            (num_files,) = struct.unpack("<I", hdr[5:9])
            for _ in range(min(num_files, 20000)):
                rec = fh.read(264)
                if len(rec) < 264:
                    break
                rel_path = rec[:256].split(b"\x00", 1)[0].decode("utf-8", "replace")
                _loop, num_frames = struct.unpack("<II", rec[256:264])
                w, h = 0, 0
                for f_idx in range(num_frames):
                    f_hdr = fh.read(40)
                    if len(f_hdr) < 40:
                        break
                    if f_idx == 0:
                        w, h = struct.unpack("<II", f_hdr[:8])
                if rel_path and w > 0 and h > 0:
                    entries.append((rel_path, w, h))
    except OSError:
        pass
    return entries


def _dim_rgba_png(raw: bytes, factor: float = 0.40) -> bytes:
    """Return a dimmed copy of an 8-bit RGBA PNG (preserving alpha) using pure stdlib."""
    if len(raw) < 33 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        return raw
    pos = 8
    w = h = bd = ct = 0
    idat_parts: list[bytes] = []
    while pos + 8 <= len(raw):
        clen, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
        cdata = raw[pos + 8 : pos + 8 + clen]
        pos += 12 + clen
        if ctype == b"IHDR" and len(cdata) >= 13:
            w, h, bd, ct = struct.unpack(">IIBB", cdata[:10])
        elif ctype == b"IDAT":
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            break
    if bd != 8 or ct != 6 or w <= 0 or h <= 0 or not idat_parts:
        return raw
    decompressed = zlib.decompress(b"".join(idat_parts))
    stride = w * 4
    if len(decompressed) < h * (stride + 1):
        return raw
    prev = bytearray(stride)
    bgra_out = bytearray(w * h * 4)
    in_off = 0
    out_off = 0
    for _ in range(h):
        ftype = decompressed[in_off]
        in_off += 1
        row = bytearray(decompressed[in_off : in_off + stride])
        in_off += stride
        if ftype == 1:
            for i in range(4, stride):
                row[i] = (row[i] + row[i - 4]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = row[i - 4] if i >= 4 else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = row[i - 4] if i >= 4 else 0
                b = prev[i]
                c = prev[i - 4] if i >= 4 else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        prev = row
        for x in range(0, stride, 4):
            r = int(row[x] * factor)
            g = int(row[x + 1] * factor)
            b = int(row[x + 2] * factor)
            bgra_out[out_off] = b
            bgra_out[out_off + 1] = g
            bgra_out[out_off + 2] = r
            bgra_out[out_off + 3] = row[x + 3]
            out_off += 4
    return _encode_bgra_to_png(bytes(bgra_out), w, h)


def _encode_bgra_to_png(bgra: bytes, width: int, height: int) -> bytes:
    """Pure-stdlib encoder turning raw Kodi XBT BGRA pixels into PNG bytes."""
    stride = width * 4
    scanlines = bytearray()
    for y in range(height):
        row = bytearray(bgra[y * stride : (y + 1) * stride])
        # Swap B and R channels in slice steps
        b_chan = row[0::4]
        row[0::4] = row[2::4]
        row[2::4] = b_chan
        scanlines.append(0)
        scanlines.extend(row)

    def _png_chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(scanlines), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _detect_mime(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"GIF8"):
        return "image/gif"
    return "image/png"


def _is_music_pack(pack_id: str) -> bool:
    low = (pack_id or "").lower()
    return "music" in low or "recordlabel" in low or "album" in low


class LogoResolver:
    """Thread-safe O(1) indexed logo resolver with bounded in-memory byte cache."""

    def __init__(self, max_cached: int = 300, max_bytes: int | None = None) -> None:
        self._lock = threading.RLock()
        is_android = os.path.exists("/system/build.prop")
        self.max_cached = 40 if is_android else max_cached
        self.max_bytes = max_bytes if max_bytes is not None else (8 * 1024 * 1024 if is_android else 24 * 1024 * 1024)
        self._byte_cache: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._byte_cache_bytes: int = 0
        self._fuzzy_keys: set[str] = set()
        self._index_gen: int = 0
        self._indexed = False
        self._idx_db: sqlite3.Connection | None = None
        self._idx_db_path: str = ""
        self._fallback_bytes: tuple[bytes, str] | None = None

    def _get_idx_db(self) -> sqlite3.Connection:
        if self._idx_db is not None:
            return self._idx_db
        data_dir = get_addon_data_dir()
        db_dir = data_dir if (data_dir and os.path.isdir(data_dir)) else tempfile.gettempdir()
        self._idx_db_path = os.path.join(db_dir, "logo_index.db")
        conn = sqlite3.connect(self._idx_db_path, check_same_thread=False, timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA cache_size=-2000")
        conn.execute("PRAGMA mmap_size=0")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS logo_idx ("
            "kind TEXT NOT NULL, norm_key TEXT NOT NULL, "
            "val1 TEXT NOT NULL, val2 TEXT NOT NULL DEFAULT '', "
            "w INTEGER NOT NULL DEFAULT 0, h INTEGER NOT NULL DEFAULT 0, "
            "PRIMARY KEY (kind, norm_key))"
        )
        self._idx_db = conn
        return conn

    def _lookup_idx(self, kind: str, candidates: list[str]) -> tuple[str, str, int, int] | None:
        if not candidates:
            return None
        placeholders = ",".join("?" for _ in candidates)
        with self._lock:
            if self._idx_db is None:
                return None
            rows = self._idx_db.execute(
                f"SELECT norm_key, val1, val2, w, h FROM logo_idx WHERE kind=? AND norm_key IN ({placeholders})",
                [kind, *candidates],
            ).fetchall()
        if not rows:
            return None
        by_key = {r[0]: (r[1], r[2], int(r[3]), int(r[4])) for r in rows}
        for cand in candidates:
            if cand in by_key:
                return by_key[cand]
        return None

    def _fuzzy_lookup_idx(self, kind: str, norm_query: str) -> tuple[str, str, int, int] | None:
        """Fast SQLite-prefiltered fuzzy match run only after exact candidate lookup misses."""
        if not norm_query or len(norm_query) < 3:
            return None
        compact_q = norm_query.replace(" ", "")
        tokens = [t for t in norm_query.split() if len(t) >= 3 and t not in _FUZZY_STOPWORDS]
        if not tokens:
            tokens = [t for t in norm_query.split() if len(t) >= 2]
        tokens.sort(key=len, reverse=True)
        top_toks = tokens[:2]
        with self._lock:
            if self._idx_db is None:
                return None
            row = self._idx_db.execute(
                "SELECT val1, val2, w, h FROM logo_idx WHERE kind=? AND REPLACE(norm_key, ' ', '')=? LIMIT 1",
                (kind, compact_q),
            ).fetchone()
            if row:
                return (row[0], row[1], int(row[2]), int(row[3]))
            if not top_toks:
                return None
            like_clauses = " OR ".join("norm_key LIKE ?" for _ in top_toks)
            params = [kind, *(f"%{t}%" for t in top_toks)]
            rows = self._idx_db.execute(
                f"SELECT norm_key, val1, val2, w, h FROM logo_idx WHERE kind=? AND ({like_clauses}) LIMIT 50",
                params,
            ).fetchall()
        if not rows:
            return None
        q_raw = set(norm_query.split())
        audio_words = {"radio", "music", "fm", "am"}
        kids_words = {"kids", "junior", "jr"}
        q_has_audio = bool(q_raw & audio_words)
        q_has_kids = bool(q_raw & kids_words)
        q_toks = [t for t in norm_query.split() if t not in _FUZZY_STOPWORDS]
        q_set = set(q_toks)
        q_nums = [m.group(0) for t in q_toks for m in (re.search(r"\d+", t),) if m]
        best_score = 0.0
        best_row: tuple[str, str, int, int] | None = None
        for r_key, v1, v2, w, h in rows:
            if len(r_key) < 3:
                continue
            r_raw = set(r_key.split())
            if (r_raw & audio_words) and not q_has_audio:
                continue
            if (r_raw & kids_words) and not q_has_kids:
                continue
            r_toks_list = [t for t in r_key.split() if t not in _FUZZY_STOPWORDS]
            r_nums = [m.group(0) for t in r_toks_list for m in (re.search(r"\d+", t),) if m]
            if q_nums != r_nums:
                continue
            seq_ratio = difflib.SequenceMatcher(None, norm_query, r_key).ratio()
            r_set = set(r_toks_list)
            jaccard = (len(q_set & r_set) / float(len(q_set | r_set))) if (q_set and r_set) else 0.0
            subset_bonus = 0.85 if (len(r_set) >= 2 and r_set.issubset(q_set)) else 0.0
            score = max(seq_ratio, jaccard * 0.85, subset_bonus) + (seq_ratio * 0.02)
            if score > best_score:
                best_score = score
                best_row = (v1, v2, int(w), int(h))
        return best_row if best_score >= 0.80 else None

    def _addons_root(self) -> str:
        return os.path.dirname(get_addon_path().rstrip("/\\"))

    def _ensure_index(self) -> None:
        if self._indexed:
            return
        with self._lock:
            if self._indexed:
                return
            addon_root = get_addon_path()
            addons_dir = self._addons_root()

            # Load transparent wlogo.png fallback first
            for fb in (
                os.path.join(addon_root, "resources", "skins", "default", "media", "wlogo.png"),
                os.path.join(addon_root, "resources", "skins", "default", "media", "logo.png"),
                os.path.join(addon_root, "resources", "images", "icon.png"),
            ):
                if os.path.isfile(fb):
                    try:
                        with open(fb, "rb") as fh:
                            raw = fh.read()
                        self._fallback_bytes = (raw, _detect_mime(raw))
                        break
                    except OSError:
                        pass

            # 1. Index loose image folders (lowest -> highest priority overwrites)
            custom_packs = [
                p.strip()
                for p in get_setting("Resource_Logos", "").replace(",", "|").split("|")
                if p.strip()
            ]
            loose_packs = list(_LOOSE_RESOURCE_ADDONS) + [p for p in custom_packs if p not in _LOOSE_RESOURCE_ADDONS]
            scan_dirs: list[tuple[str, bool]] = []
            for pack in reversed(loose_packs):
                pdir = os.path.join(addons_dir, pack, "resources")
                if os.path.isdir(pdir):
                    scan_dirs.append((pdir, _is_music_pack(pack)))

            scan_dirs.append((os.path.join(addon_root, "resources", "images"), False))
            scan_dirs.append((os.path.join(get_addon_data_dir(), "logos"), False))
            user_folder = get_setting("User_Folder", "")
            if user_folder:
                scan_dirs.append((os.path.join(translate_path(user_folder), "logos"), False))

            conn = self._get_idx_db()
            conn.execute("DELETE FROM logo_idx")
            loose_cnt = 0
            xbt_cnt = 0
            tv_cnt = 0

            for sdir, is_music in scan_dirs:
                if not os.path.isdir(sdir):
                    continue
                kind = "music_loose" if is_music else "loose"
                batch: list[tuple[str, str, str, str, int, int]] = []
                for root, _dirs, files in os.walk(sdir):
                    for fn in files:
                        if fn.lower().endswith((".png", ".jpg", ".jpeg", ".gif")):
                            k = _norm(fn)
                            if k:
                                batch.append((kind, k, os.path.join(root, fn), "", 0, 0))
                                if not is_music:
                                    loose_cnt += 1
                if batch:
                    conn.executemany("INSERT OR REPLACE INTO logo_idx VALUES (?,?,?,?,?,?)", batch)

            # 2. Index XBT resource packs (header-only scan; music packs kept separate for radio channels only)
            xbt_packs = list(_XBT_RESOURCE_ADDONS) + [p for p in custom_packs if p not in _XBT_RESOURCE_ADDONS]
            for pack in reversed(xbt_packs):
                is_mpack = _is_music_pack(pack)
                kind = "music_xbt" if is_mpack else "xbt"
                for rel in ("resources/Textures.xbt", "Textures.xbt"):
                    xbt_file = os.path.join(addons_dir, pack, rel.replace("/", os.sep))
                    if os.path.isfile(xbt_file):
                        batch = []
                        for entry_path, w, h in _parse_xbt_entries(xbt_file):
                            k = _norm(os.path.basename(entry_path))
                            if k:
                                batch.append((kind, k, pack, entry_path, w, h))
                                if not is_mpack:
                                    xbt_cnt += 1
                        if batch:
                            conn.executemany("INSERT OR REPLACE INTO logo_idx VALUES (?,?,?,?,?,?)", batch)
                        break

            # 3. Index TV show clearlogos from Kodi library
            if IN_KODI:
                try:
                    tv_lim = 100 if os.path.exists("/system/build.prop") else 500
                    batch = []
                    for show in KodiRPC.get_tvshows(limit=tv_lim):
                        stitle = show.get("title", "")
                        art = show.get("art") or {}
                        logo_url = art.get("clearlogo") or art.get("clearart") or ""
                        if stitle and logo_url:
                            batch.append(("tv", _norm(stitle), logo_url, "", 0, 0))
                            tv_cnt += 1
                    if batch:
                        conn.executemany("INSERT OR REPLACE INTO logo_idx VALUES (?,?,?,?,?,?)", batch)
                except Exception as exc:
                    log(f"LogoResolver TVShow index skipped: {exc}", -1)

            conn.commit()
            self._indexed = True
            self._index_gen += 1
            self._byte_cache.clear()
            self._fuzzy_keys.clear()
            log(
                f"LogoResolver indexed {loose_cnt} loose, "
                f"{xbt_cnt} XBT, {tv_cnt} TV logos (SQLite)",
                -1,
            )

    def _read_vfs_or_http(self, uri: str) -> bytes | None:
        target = uri
        if target.startswith("image://"):
            inner = target[len("image://") :].rstrip("/")
            target = urllib.parse.unquote(inner)

        if target.startswith(("http://", "https://")):
            try:
                with urllib.request.urlopen(target, timeout=4) as resp:
                    return resp.read()
            except Exception:
                return None

        if IN_KODI and xbmcvfs is not None:
            try:
                f = xbmcvfs.File(target)
                try:
                    data = bytes(f.readBytes())
                    if data:
                        return data
                finally:
                    f.close()
            except Exception:
                pass

        local = translate_path(target)
        if os.path.isfile(local):
            try:
                with open(local, "rb") as fh:
                    return fh.read()
            except OSError:
                pass
        return None

    def _read_xbt_entry(self, addon_id: str, entry_path: str, width: int, height: int) -> bytes | None:
        if not (IN_KODI and xbmcvfs is not None):
            return None
        res_uri = f"resource://{addon_id}/{entry_path}"
        raw = self._read_vfs_or_http(res_uri)
        if not raw:
            return None
        if raw.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")):
            return raw
        if len(raw) == width * height * 4:
            return _encode_bgra_to_png(raw, width, height)
        return None

    def clear_cache(self) -> None:
        with self._lock:
            self._byte_cache.clear()
            self._fuzzy_keys.clear()

    def invalidate_index(self) -> None:
        """Force index rebuild and drop cached fuzzy/logo bytes on next resolve."""
        with self._lock:
            self._indexed = False
            self._byte_cache.clear()
            self._fuzzy_keys.clear()

    def resolve(
        self,
        raw_name: str,
        is_radio: bool = False,
        channel_meta: dict[str, Any] | None = None,
    ) -> tuple[bytes, str]:
        """Return (image_bytes, mime_type) for a channel name.

        Music image packs (musicgenreicons, recordlabels, etc.) are restricted to radio channels.
        """
        if "://" in raw_name or raw_name.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
            clean_key = os.path.basename(raw_name.replace("\\", "/"))
        else:
            clean_key = raw_name.replace("\\", " ").replace("/", " ")
        stem_low = os.path.splitext(clean_key)[0].lower()
        if stem_low in ("provider-logo", "provider-logo-dim", "pseudotv live", "pseudotv"):
            color_logo = os.path.join(get_addon_path(), "resources", "skins", "default", "media", "logo.png")
            if os.path.isfile(color_logo):
                try:
                    with open(color_logo, "rb") as fh:
                        raw = fh.read()
                    if stem_low == "provider-logo-dim":
                        dim_key = "provider-logo-dim|V"
                        with self._lock:
                            hit = self._byte_cache.get(dim_key)
                            if hit is not None:
                                return hit
                        dim_raw = _dim_rgba_png(raw, 0.40)
                        res = (dim_raw, _detect_mime(dim_raw))
                        with self._lock:
                            self._byte_cache[dim_key] = res
                        return res
                    return raw, _detect_mime(raw)
                except OSError:
                    pass
        cache_key = f"{clean_key}|{'R' if is_radio else 'V'}"
        with self._lock:
            cached = self._byte_cache.get(cache_key)
            if cached is not None and cache_key not in self._fuzzy_keys:
                self._byte_cache.move_to_end(cache_key)
                return cached

        self._ensure_index()
        candidates = _candidate_keys(clean_key)
        found_bytes: bytes | None = None
        used_fuzzy = False

        # Tier 1: Loose PNG/JPG files (music packs only searched for radio channels)
        loose_kinds = ("music_loose", "loose") if is_radio else ("loose",)
        for kind in loose_kinds:
            hit = self._lookup_idx(kind, candidates)
            if hit and hit[0] and os.path.isfile(hit[0]):
                try:
                    with open(hit[0], "rb") as fh:
                        found_bytes = fh.read()
                    if found_bytes:
                        break
                except OSError:
                    pass

        # Tier 2: TV Show clearlogo from Kodi VideoLibrary
        if not found_bytes:
            hit = self._lookup_idx("tv", candidates)
            if hit and hit[0]:
                found_bytes = self._read_vfs_or_http(hit[0])

        # Tier 3: Kodi Textures.xbt resource packs (music packs restricted to radio channels)
        if not found_bytes:
            xbt_kinds = ("music_xbt", "xbt") if is_radio else ("xbt",)
            for kind in xbt_kinds:
                xbt_hit = self._lookup_idx(kind, candidates)
                if xbt_hit:
                    found_bytes = self._read_xbt_entry(*xbt_hit)
                    if found_bytes:
                        break

        # Tier 3.5: Miss-only SQLite pre-filtered fuzzy match across indexed tiers
        if not found_bytes and cached is not None:
            with self._lock:
                self._byte_cache.move_to_end(cache_key)
                return cached
        if not found_bytes and candidates:
            fq = candidates[0]
            for kind in loose_kinds:
                hit = self._fuzzy_lookup_idx(kind, fq)
                if hit and hit[0] and os.path.isfile(hit[0]):
                    try:
                        with open(hit[0], "rb") as fh:
                            found_bytes = fh.read()
                        if found_bytes:
                            used_fuzzy = True
                            break
                    except OSError:
                        pass
            if not found_bytes:
                hit = self._fuzzy_lookup_idx("tv", fq)
                if hit and hit[0]:
                    found_bytes = self._read_vfs_or_http(hit[0])
                    if found_bytes:
                        used_fuzzy = True
            if not found_bytes:
                for kind in xbt_kinds:
                    xbt_hit = self._fuzzy_lookup_idx(kind, fq)
                    if xbt_hit:
                        found_bytes = self._read_xbt_entry(*xbt_hit)
                        if found_bytes:
                            used_fuzzy = True
                            break

        # Tier 4: Optional OpenRouter AI artwork fallback
        if not found_bytes:
            from .intergration import generate_channel_artwork, is_ai_artwork_enabled

            if is_ai_artwork_enabled():
                stem = os.path.splitext(clean_key)[0]
                found_bytes = generate_channel_artwork(stem, art_type="clearlogo", channel_meta=channel_meta)

        if found_bytes:
            result = (found_bytes, _detect_mime(found_bytes))
        elif self._fallback_bytes is not None:
            result = self._fallback_bytes
        else:
            result = (_BLANK_PNG, "image/png")

        with self._lock:
            old = self._byte_cache.pop(cache_key, None)
            if old is not None:
                self._byte_cache_bytes -= len(old[0])
            self._byte_cache[cache_key] = result
            self._byte_cache_bytes += len(result[0])
            self._byte_cache.move_to_end(cache_key)
            if used_fuzzy or not found_bytes:
                self._fuzzy_keys.add(cache_key)
            else:
                self._fuzzy_keys.discard(cache_key)
            while (len(self._byte_cache) > self.max_cached or self._byte_cache_bytes > self.max_bytes) and self._byte_cache:
                ev_k, ev_v = self._byte_cache.popitem(last=False)
                self._byte_cache_bytes = max(0, self._byte_cache_bytes - len(ev_v[0]))
                self._fuzzy_keys.discard(ev_k)
        return result
