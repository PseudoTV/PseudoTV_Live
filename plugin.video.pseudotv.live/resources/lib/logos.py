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

import os
import re
import struct
import threading
import urllib.parse
import urllib.request
from typing import Any
import zlib
from collections import OrderedDict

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

    def __init__(self, max_cached: int = 300) -> None:
        self._lock = threading.RLock()
        self.max_cached = 40 if os.path.exists("/system/build.prop") else max_cached
        self._byte_cache: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._indexed = False
        # norm_name -> absolute file path
        self._loose_files: dict[str, str] = {}
        self._music_loose_files: dict[str, str] = {}
        # norm_name -> (addon_id, entry_rel_path, width, height)
        self._xbt_map: dict[str, tuple[str, str, int, int]] = {}
        self._music_xbt_map: dict[str, tuple[str, str, int, int]] = {}
        # norm_name -> artwork URL / VFS path from Kodi TVShows
        self._tvshow_art: dict[str, str] = {}
        self._fallback_bytes: tuple[bytes, str] | None = None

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

            for sdir, is_music in scan_dirs:
                if not os.path.isdir(sdir):
                    continue
                target_map = self._music_loose_files if is_music else self._loose_files
                for root, _dirs, files in os.walk(sdir):
                    for fn in files:
                        if fn.lower().endswith((".png", ".jpg", ".jpeg", ".gif")):
                            k = _norm(fn)
                            if k:
                                target_map[k] = os.path.join(root, fn)

            # 2. Index XBT resource packs (header-only scan; music packs kept separate for radio channels only)
            xbt_packs = list(_XBT_RESOURCE_ADDONS) + [p for p in custom_packs if p not in _XBT_RESOURCE_ADDONS]
            for pack in reversed(xbt_packs):
                target_xbt = self._music_xbt_map if _is_music_pack(pack) else self._xbt_map
                for rel in ("resources/Textures.xbt", "Textures.xbt"):
                    xbt_file = os.path.join(addons_dir, pack, rel.replace("/", os.sep))
                    if os.path.isfile(xbt_file):
                        for entry_path, w, h in _parse_xbt_entries(xbt_file):
                            k = _norm(os.path.basename(entry_path))
                            if k:
                                target_xbt[k] = (pack, entry_path, w, h)
                        break

            # 3. Index TV show clearlogos from Kodi library
            if IN_KODI:
                try:
                    tv_lim = 100 if os.path.exists("/system/build.prop") else 500
                    for show in KodiRPC.get_tvshows(limit=tv_lim):
                        stitle = show.get("title", "")
                        art = show.get("art") or {}
                        logo_url = art.get("clearlogo") or art.get("clearart") or ""
                        if stitle and logo_url:
                            self._tvshow_art[_norm(stitle)] = logo_url
                except Exception as exc:
                    log(f"LogoResolver TVShow index skipped: {exc}", -1)

            self._indexed = True
            log(
                f"LogoResolver indexed {len(self._loose_files)} loose, "
                f"{len(self._xbt_map)} XBT, {len(self._tvshow_art)} TV logos",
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

    def resolve(
        self,
        raw_name: str,
        is_radio: bool = False,
        channel_meta: dict[str, Any] | None = None,
    ) -> tuple[bytes, str]:
        """Return (image_bytes, mime_type) for a channel name.

        Music image packs (musicgenreicons, recordlabels, etc.) are restricted to radio channels.
        """
        clean_key = os.path.basename(raw_name.replace("\\", "/"))
        if os.path.splitext(clean_key)[0].lower() in ("provider-logo", "pseudotv live", "pseudotv"):
            color_logo = os.path.join(get_addon_path(), "resources", "skins", "default", "media", "logo.png")
            if os.path.isfile(color_logo):
                try:
                    with open(color_logo, "rb") as fh:
                        raw = fh.read()
                    return raw, _detect_mime(raw)
                except OSError:
                    pass
        cache_key = f"{clean_key}|{'R' if is_radio else 'V'}"
        with self._lock:
            cached = self._byte_cache.get(cache_key)
            if cached is not None:
                self._byte_cache.move_to_end(cache_key)
                return cached

        self._ensure_index()
        candidates = _candidate_keys(clean_key)
        found_bytes: bytes | None = None

        # Tier 1: Loose PNG/JPG files (music packs only searched for radio channels)
        loose_sources = (self._music_loose_files, self._loose_files) if is_radio else (self._loose_files,)
        for src in loose_sources:
            for cand in candidates:
                fpath = src.get(cand)
                if fpath and os.path.isfile(fpath):
                    try:
                        with open(fpath, "rb") as fh:
                            found_bytes = fh.read()
                        if found_bytes:
                            break
                    except OSError:
                        pass
            if found_bytes:
                break

        # Tier 2: TV Show clearlogo from Kodi VideoLibrary
        if not found_bytes:
            for cand in candidates:
                art_uri = self._tvshow_art.get(cand)
                if art_uri:
                    found_bytes = self._read_vfs_or_http(art_uri)
                    if found_bytes:
                        break

        # Tier 3: Kodi Textures.xbt resource packs (music packs restricted to radio channels)
        if not found_bytes:
            xbt_sources = (self._music_xbt_map, self._xbt_map) if is_radio else (self._xbt_map,)
            for src in xbt_sources:
                for cand in candidates:
                    xbt_hit = src.get(cand)
                    if xbt_hit:
                        found_bytes = self._read_xbt_entry(*xbt_hit)
                        if found_bytes:
                            break
                if found_bytes:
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
            self._byte_cache[cache_key] = result
            while len(self._byte_cache) > self.max_cached:
                self._byte_cache.popitem(last=False)
        return result
