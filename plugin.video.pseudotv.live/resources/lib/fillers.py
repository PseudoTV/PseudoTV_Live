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

"""Auto-discovering Filler engine (bumpers, ratings, commercials, trailers) for PseudoTV Live.

Discovers filler videos from:
1. Installed Kodi video resource addons (resource.videos.bumpers.*, ratings.*, adverts.*)
2. Addon settings (Resource_Bumpers, Resource_Ratings, Resource_Adverts, Resource_Trailers)
3. User_Folder/fillers/{bumpers,ratings,commercials,trailers} (creating folders if Build_Filler_Folders=true)
4. Kodi VideoLibrary movie trailers (when Include_Trailers_KODI=true)
"""

from __future__ import annotations

import os
import random
import re
from typing import Any

from .constants import (
    FILLER_BUMPER,
    FILLER_CODEC,
    FILLER_COMMERCIAL,
    FILLER_POSTROLL,
    FILLER_PREROLL,
    FILLER_RATING,
    FILLER_TRAILER,
    FLAG_FILLER,
)
from .duration_parser import parse_media_duration
from .edl import get_edl_midroll_points
from .kodi_compat import (
    IN_KODI,
    get_addon_data_dir,
    get_info_label,
    get_setting,
    get_setting_bool,
    get_setting_int,
    log,
    translate_path,
)
from .kodi_rpc import KodiRPC

_DEFAULT_BUMPER_ADDONS = (
    "resource.videos.bumpers.pseudotv",
    "resource.videos.bumpers.kodi",
)
_DEFAULT_RATING_ADDONS = ("resource.videos.ratings.mpaa.classic",)
_DEFAULT_ADVERT_ADDONS = ("resource.videos.adverts.pseudotv",)

_RATING_KEYWORDS = {
    "tv-y": ("tv-y", "tvy", "g"),
    "tv-y7": ("tv-y7", "tvy7", "tv-y7-fv", "pg"),
    "tv-g": ("tv-g", "tvg", "g"),
    "tv-pg": ("tv-pg", "tvpg", "pg"),
    "tv-14": ("tv-14", "tv14", "pg-13", "pg13"),
    "tv-ma": ("tv-ma", "tvma", "r", "nc-17"),
    "g": ("g", "tv-g", "tv-y"),
    "pg": ("pg", "tv-pg", "tv-y7"),
    "pg-13": ("pg-13", "pg13", "tv-14"),
    "r": ("r", "tv-ma"),
    "nc-17": ("nc-17", "nc17", "tv-ma"),
    "nr": ("nr", "not rated", "unrated"),
}

_CODEC_KEYWORDS = (
    "atmos", "truehd", "dtshd", "dts-hd", "dtsx", "dts", "eac3", "dd+", "ac3", "dd",
    "aac", "flac", "mp3", "lpcm", "pcm",
    "hevc", "h265", "x265", "h264", "x264", "avc", "av1", "vp9", "vc1", "mpeg2",
    "4k", "uhd", "hdr", "dovi", "dolby vision", "1080p", "720p", "sd",
)

_CODEC_ALIASES: dict[str, tuple[str, ...]] = {
    "eac3": ("eac3", "dd+", "dolby digital plus"),
    "ac3": ("ac3", "dd", "dolby digital"),
    "dtshd_ma": ("dtshd", "dts-hd", "dts"),
    "dts": ("dts", "dtshd"),
    "truehd": ("truehd", "atmos"),
    "hevc": ("hevc", "h265", "x265"),
    "h265": ("h265", "hevc", "x265"),
    "h264": ("h264", "avc", "x264"),
    "avc": ("avc", "h264", "x264"),
}

_VIDEO_EXTS = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".flv")


def _get_kodi_major_build() -> str:
    if IN_KODI:
        m = re.search(r"^(\d{2})\.", str(get_info_label("System.BuildVersion") or ""))
        if m:
            return m.group(1)
    return "22"


def _norm_tag(val: str) -> str:
    return " ".join(str(val or "").strip().lower().replace("_", " ").split())


def _extract_item_tags(item: dict[str, Any]) -> list[str]:
    """Extract normalized lookup tags (subfolders, genres, studios, network, mpaa, codecs, stem)."""
    tags: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        t = _norm_tag(raw)
        if t and t not in seen:
            seen.add(t)
            tags.append(t)

    for t in item.get("tags") or ():
        _add(str(t))
    for g in item.get("genres") or ():
        _add(str(g))
    if item.get("genre"):
        for part in str(item["genre"]).replace("/", ",").split(","):
            _add(part)
    for s in item.get("studios") or ():
        _add(str(s))
    if item.get("network"):
        _add(str(item["network"]))
    if item.get("mpaa"):
        _add(str(item["mpaa"]).lower().replace("rated ", ""))
    if item.get("codec"):
        _add(str(item["codec"]))
    if item.get("resolution"):
        _add(str(item["resolution"]))
    stem = _norm_tag(os.path.splitext(os.path.basename(str(item.get("path") or "")))[0])
    if stem:
        _add(stem)
        for ck in _CODEC_KEYWORDS:
            if ck in stem:
                _add(ck)
    return tags


def _scan_filler_dir(root_dir: str, default_dur: int, virtual_root: str = "") -> list[dict[str, Any]]:
    """Walk a filler/resource directory once, indexing subfolder tags and cached durations."""
    if not os.path.isdir(root_dir):
        return []
    found: list[dict[str, Any]] = []
    v_root = virtual_root.rstrip("/")
    for cur_root, _dirs, files in os.walk(root_dir):
        rel = os.path.relpath(cur_root, root_dir)
        sub_tags = [
            seg for seg in rel.replace("\\", "/").split("/")
            if seg and seg not in (".", "..", "resources")
        ]
        for fn in files:
            if not fn.lower().endswith(_VIDEO_EXTS):
                continue
            fpath = os.path.join(cur_root, fn)
            parsed = parse_media_duration(fpath)
            dur = parsed if parsed > 0 else default_dur
            if v_root:
                rel_file = os.path.relpath(fpath, root_dir).replace("\\", "/")
                stored_path = f"{v_root}/{rel_file}"
            else:
                stored_path = fpath
            found.append(
                {
                    "title": os.path.splitext(fn)[0],
                    "path": stored_path,
                    "duration": dur,
                    "genre": sub_tags[-1] if sub_tags else "Intermission",
                    "tags": sub_tags,
                    "is_root": len(sub_tags) == 0,
                }
            )
    return found


def _split_addon_list(raw: str, defaults: tuple[str, ...]) -> list[str]:
    out = [x.strip() for x in (raw or "").replace(",", "|").split("|") if x.strip()]
    for d in defaults:
        if d not in out:
            out.append(d)
    return out


def _res_label(streamdetails: dict[str, Any] | None) -> str:
    vlist = (streamdetails or {}).get("video") or []
    if not vlist:
        return ""
    w = int(vlist[0].get("width") or 0)
    h = int(vlist[0].get("height") or 0)
    if w >= 3800 or h >= 2100:
        return "4K"
    if w >= 1900 or h >= 1000:
        return "1080p"
    if w >= 1200 or h >= 700:
        return "720p"
    return "SD" if (w > 0 or h > 0) else ""


_PLAYABLE_KODI_SCHEMES = (
    "special://",
    "http://",
    "https://",
    "plugin://",
    "smb://",
    "nfs://",
    "nfs4://",
    "upnp://",
    "ftp://",
    "ftps://",
    "sftp://",
    "ssh://",
    "webdav://",
    "dav://",
    "davs://",
    "afp://",
    "zeroconf://",
    "multipath://",
    "stacks://",
    "library://",
    "videodb://",
    "musicdb://",
    "pvr://",
    "rtsp://",
    "rtmp://",
    "udp://",
    "rtp://",
    "rss://",
    "shout://",
    "mms://",
    "mmsh://",
    "zip://",
    "rar://",
    "iso9660://",
    "bluray://",
    "dvd://",
    "cdda://",
    "androidapp://",
)

FILLER_KODI_BUMPER = "kodi_bumper"

FILLER_CATEGORIES = (
    FILLER_BUMPER,
    FILLER_RATING,
    FILLER_CODEC,
    FILLER_COMMERCIAL,
    FILLER_TRAILER,
    FILLER_PREROLL,
    FILLER_POSTROLL,
)


_CAT_ALIASES = {
    "bumpers": FILLER_BUMPER,
    "ratings": FILLER_RATING,
    "codecs": FILLER_CODEC,
    "commercials": FILLER_COMMERCIAL,
    "adverts": FILLER_COMMERCIAL,
    "advert": FILLER_COMMERCIAL,
    "trailers": FILLER_TRAILER,
}


def _norm_filler_cat(cat: str) -> str:
    c = str(cat or "").strip().lower()
    return _CAT_ALIASES.get(c, c)


def is_playable_kodi_filler_path(path: str) -> bool:
    """True only for Kodi-playable special:// or non-local network/plugin URLs."""
    p = str(path or "").strip()
    if not p:
        return False
    return p.lower().startswith(_PLAYABLE_KODI_SCHEMES)


def normalize_custom_filler_item(raw: Any, category: str = FILLER_BUMPER) -> dict[str, Any] | None:
    """Validate and normalize a curated filler entry (dict or URL string)."""
    if isinstance(raw, str):
        path = raw.strip()
        data: dict[str, Any] = {"path": path}
    elif isinstance(raw, dict):
        data = raw
        path = str(data.get("path") or data.get("url") or "").strip()
    else:
        return None
    if not is_playable_kodi_filler_path(path):
        return None
    default_dur = 120 if category == FILLER_TRAILER else 30
    try:
        dur = max(1, int(data.get("duration") or default_dur))
    except (TypeError, ValueError):
        dur = default_dur
    tail = path.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    title = str(data.get("title") or "").strip() or os.path.splitext(tail)[0] or path[:48]
    tags = [str(t).strip().lower() for t in (data.get("tags") or []) if str(t).strip()]
    genres = [str(g).strip() for g in (data.get("genres") or []) if str(g).strip()]
    studios = [str(s).strip() for s in (data.get("studios") or []) if str(s).strip()]
    return {
        "title": title,
        "path": path,
        "duration": dur,
        "tags": tags,
        "genres": genres,
        "studios": studios,
        "mpaa": str(data.get("mpaa") or "").strip(),
    }


def get_custom_fillers(db: Any, category: str = "") -> dict[str, list[dict[str, Any]]]:
    """Return persisted curated filler lists keyed by category."""
    raw = db.get_kv("custom_fillers", {}) if (db is not None and hasattr(db, "get_kv")) else {}
    out: dict[str, list[dict[str, Any]]] = {c: [] for c in FILLER_CATEGORIES}
    if isinstance(raw, dict):
        for raw_cat, raw_list in raw.items():
            cat = _norm_filler_cat(str(raw_cat))
            if cat not in out or not isinstance(raw_list, list):
                continue
            for item in raw_list:
                norm = normalize_custom_filler_item(item, cat)
                if norm:
                    out[cat].append(norm)
    nc = _norm_filler_cat(category)
    if nc and nc in out:
        return {nc: out[nc]}
    return out


def save_custom_fillers(
    db: Any,
    payload: Any,
    category: str = "",
    merge: bool = False,
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Validate (special:// & non-local URLs only) and persist custom filler lists."""
    current = get_custom_fillers(db)
    rejected: list[str] = []

    def _ingest(raw_cat: str, raw_list: list[Any]) -> None:
        cat = _norm_filler_cat(raw_cat)
        if cat not in FILLER_CATEGORIES:
            return
        base = list(current[cat]) if merge else []
        seen = {x["path"] for x in base}
        for raw in raw_list:
            norm = normalize_custom_filler_item(raw, cat)
            if norm is None:
                bad_p = raw.get("path") or raw.get("url") if isinstance(raw, dict) else str(raw)
                if bad_p:
                    rejected.append(str(bad_p))
                continue
            if norm["path"] not in seen:
                seen.add(norm["path"])
                base.append(norm)
        current[cat] = base

    nc = _norm_filler_cat(category)
    if nc and nc in FILLER_CATEGORIES and isinstance(payload, list):
        _ingest(nc, payload)
    elif isinstance(payload, dict):
        src = payload.get("custom_fillers") if isinstance(payload.get("custom_fillers"), dict) else payload
        for raw_cat, raw_list in src.items():
            if isinstance(raw_list, list):
                _ingest(str(raw_cat), raw_list)

    if db is not None and hasattr(db, "set_kv"):
        db.set_kv("custom_fillers", current)
    return current, rejected


class FillerPool:
    """In-memory pool of filler items keyed by filler type, plus MPAA & trailer metadata lookup."""

    def __init__(self, db: Any = None) -> None:
        self._db = db
        self._pools: dict[str, list[dict[str, Any]]] = {
            FILLER_BUMPER: [],
            FILLER_COMMERCIAL: [],
            FILLER_TRAILER: [],
            FILLER_RATING: [],
            FILLER_CODEC: [],
            FILLER_PREROLL: [],
            FILLER_POSTROLL: [],
            FILLER_KODI_BUMPER: [],
        }
        self._ratings_by_code: dict[str, list[dict[str, Any]]] = {}
        self._tag_index: dict[str, dict[str, list[dict[str, Any]]]] = {k: {} for k in self._pools}
        self._root_pools: dict[str, list[dict[str, Any]]] = {k: [] for k in self._pools}
        self._custom_paths: dict[str, set[str]] = {k: set() for k in self._pools}

    def set_db(self, db: Any) -> None:
        self._db = db

    def clear(self) -> None:
        for b in self._pools.values():
            b.clear()
        self._ratings_by_code.clear()
        for tmap in self._tag_index.values():
            tmap.clear()
        for rb in self._root_pools.values():
            rb.clear()
        for cp in self._custom_paths.values():
            cp.clear()

    def add_items(self, filler_type: str, items: list[dict[str, Any]], persist: bool = True) -> None:
        bucket = self._pools.setdefault(filler_type, [])
        tindex = self._tag_index.setdefault(filler_type, {})
        rbucket = self._root_pools.setdefault(filler_type, [])
        existing_paths = {b.get("path") for b in bucket}
        added_trailers: list[dict[str, Any]] = []
        for item in items:
            p = item.get("path")
            if not p or p in existing_paths:
                continue
            existing_paths.add(p)
            copy = dict(item)
            copy["flags"] = int(copy.get("flags", 0)) | FLAG_FILLER
            copy.setdefault("duration", 30)
            bucket.append(copy)
            tags = _extract_item_tags(copy)
            if copy.get("is_root") or (not copy.get("tags") and not copy.get("studios") and not copy.get("network")):
                rbucket.append(copy)
            for tag in tags:
                tindex.setdefault(tag, []).append(copy)
            if filler_type == FILLER_TRAILER:
                added_trailers.append(copy)
            elif filler_type == FILLER_RATING:
                low_name = (" ".join(str(x) for x in (copy.get("tags") or ())) + " " + os.path.basename(copy["path"]) + " " + copy.get("title", "")).lower()
                for code, aliases in _RATING_KEYWORDS.items():
                    if any(a in low_name for a in aliases):
                        self._ratings_by_code.setdefault(code, []).append(copy)
        if persist and added_trailers and self._db is not None:
            try:
                self._db.save_trailers(added_trailers)
            except Exception:
                pass

    def _lookup_tag(self, filler_type: str, keys: list[str], chooser: Any) -> dict[str, Any] | None:
        tindex = self._tag_index.get(filler_type)
        if not tindex:
            return None
        for k in keys:
            nk = _norm_tag(k)
            if not nk:
                continue
            hits = tindex.get(nk)
            if hits:
                return dict(chooser(hits))
        return None

    def pick(
        self,
        filler_type: str,
        rng: random.Random | None = None,
        mpaa: str = "",
        genre: str = "",
        studio: str = "",
        network: str = "",
        codec: str = "",
        codecs: list[str] | tuple[str, ...] = (),
        channel_name: str = "",
        groups: list[str] | tuple[str, ...] = (),
        resolution: str = "",
        year: int = 0,
        root_chance: int = 100,
        root_only: bool = False,
    ) -> dict[str, Any] | None:
        chooser = rng.choice if rng else random.choice
        roller = rng.randint if rng else random.randint
        all_codecs: list[str] = []
        for c_raw in [codec, *(codecs or ()), resolution]:
            cn = _norm_tag(c_raw)
            if not cn:
                continue
            all_codecs.append(cn)
            all_codecs.extend(_CODEC_ALIASES.get(cn, ()))
        if filler_type == FILLER_RATING and not root_only:
            if mpaa:
                norm_m = mpaa.lower().replace("rated ", "").replace("us:", "").strip()
                hit = self._lookup_tag(FILLER_RATING, [norm_m], chooser)
                if hit:
                    return hit
                for code, aliases in _RATING_KEYWORDS.items():
                    if norm_m == code or any(norm_m.endswith(a) for a in aliases):
                        matched = self._ratings_by_code.get(code)
                        if matched:
                            return dict(chooser(matched))
            if all_codecs:
                hit = self._lookup_tag(FILLER_RATING, all_codecs, chooser)
                if hit:
                    return hit
        if not root_only and filler_type == FILLER_CODEC and all_codecs:
            hit = self._lookup_tag(FILLER_CODEC, all_codecs, chooser)
            if hit:
                return hit
        bucket = self._pools.get(filler_type)
        if not bucket:
            return None
        if filler_type == FILLER_KODI_BUMPER:
            if root_chance <= 0 or (root_chance < 100 and roller(1, 100) > root_chance):
                return None
            kodi_ver = _get_kodi_major_build()
            hit = self._lookup_tag(FILLER_KODI_BUMPER, [kodi_ver, f"kodi {kodi_ver}"], chooser)
            if hit:
                return hit
            root_k = self._root_pools.get(FILLER_KODI_BUMPER)
            return dict(chooser(root_k)) if root_k else dict(chooser(bucket))
        if not root_only and filler_type in (FILLER_BUMPER, FILLER_COMMERCIAL, FILLER_PREROLL, FILLER_POSTROLL):
            genre_parts = [g.strip() for g in str(genre or "").replace("/", ",").split(",") if g.strip()]
            keys = [
                channel_name,
                *(groups or ()),
                studio,
                network,
                *genre_parts,
                *all_codecs,
            ]
            hit = self._lookup_tag(filler_type, keys, chooser)
            if hit:
                return hit
        if not root_only and filler_type == FILLER_TRAILER and (genre or studio or network or mpaa or resolution or year or channel_name):
            g_low = genre.strip().lower()
            s_low = (studio or network).strip().lower()
            c_low = channel_name.strip().lower()
            m_low = mpaa.strip().lower()
            r_low = resolution.strip().lower()
            target_yr = int(year or 0)
            scored: list[tuple[int, dict[str, Any]]] = []
            for cand in bucket:
                sc = 0
                c_genres = [str(x).lower() for x in (cand.get("genres") or ([cand["genre"]] if cand.get("genre") else []))]
                c_studios = [str(x).lower() for x in (cand.get("studios") or [])]
                c_net = str(cand.get("network") or "").lower()
                c_tags = [str(x).lower() for x in (cand.get("tags") or [])]
                c_yr = int(cand.get("year") or 0)
                if c_low and (c_low in c_tags or c_low in c_net):
                    sc += 4
                if g_low and (any(g_low in cg for cg in c_genres) or any(g_low in ct for ct in c_tags)):
                    sc += 3
                if s_low and (any(s_low in cs for cs in c_studios) or s_low in c_net or s_low in c_tags):
                    sc += 2
                if m_low and m_low == str(cand.get("mpaa") or "").lower():
                    sc += 2
                if r_low and r_low == str(cand.get("resolution") or "").lower():
                    sc += 1
                if target_yr > 0 and c_yr > 0:
                    diff = abs(c_yr - target_yr)
                    if diff <= 5:
                        sc += 3
                    elif diff <= 10 or (c_yr // 10) == (target_yr // 10):
                        sc += 2
                if sc > 0:
                    scored.append((sc, cand))
            if scored:
                top_sc = max(s for s, _ in scored)
                top = [c for s, c in scored if s == top_sc]
                return dict(chooser(top))
        if root_chance <= 0 or (root_chance < 100 and roller(1, 100) > root_chance):
            return None
        root_bucket = self._root_pools.get(filler_type)
        if root_bucket:
            return dict(chooser(root_bucket))
        return dict(chooser(bucket))

    def counts(self) -> dict[str, int]:
        return {k: len(v) for k, v in self._pools.items()}

    def snapshot(
        self,
        category: str = "",
        query: str = "",
        limit: int = 200,
        offset: int = 0,
        include_all: bool = False,
    ) -> dict[str, Any]:
        """Return pool counts, root counts, filler root path, and paginated filtered items."""
        base_user = get_setting("User_Folder", "")
        filler_root = (
            os.path.join(translate_path(base_user), "fillers")
            if base_user
            else os.path.join(get_addon_data_dir(), "fillers")
        )
        cat_f = _norm_filler_cat(category) if category else ""
        q_low = str(query or "").strip().lower()
        off = max(0, int(offset or 0))
        lim = max(1, min(5000, int(limit or 200)))
        matched_exact: list[dict[str, Any]] = []
        matched_root: list[dict[str, Any]] = []
        cats = [cat_f] if cat_f and cat_f in self._pools else list(self._pools.keys())
        for c in cats:
            for it in self._pools.get(c, []):
                title = str(it.get("title") or "")
                path = str(it.get("path") or "")
                raw_tags: list[str] = []
                for src_val in (
                    *(it.get("tags") or []),
                    *(it.get("genres") or []),
                    it.get("genre") or "",
                    *(it.get("studios") or []),
                    it.get("network") or "",
                    it.get("resolution") or "",
                ):
                    sv = str(src_val).strip()
                    if sv and sv not in ("Intermission", "Trailer") and sv not in raw_tags:
                        raw_tags.append(sv)
                tags = raw_tags
                is_root = bool(it.get("is_root"))
                q_hit = (
                    not q_low
                    or q_low in title.lower()
                    or q_low in path.lower()
                    or any(q_low in t.lower() for t in tags)
                    or q_low in str(it.get("mpaa") or it.get("rating") or "").lower()
                )
                if not q_hit and not (include_all and is_root and not tags):
                    continue
                entry = {
                    "category": c,
                    "title": title,
                    "path": path,
                    "duration": int(it.get("duration") or 0),
                    "tags": tags,
                    "is_root": is_root,
                    "rating": str(it.get("rating") or it.get("mpaa") or ""),
                }
                if q_hit:
                    matched_exact.append(entry)
                else:
                    matched_root.append(entry)
        matched = matched_exact + matched_root
        return {
            "counts": self.counts(),
            "root_counts": {k: len(v) for k, v in self._root_pools.items()},
            "total": sum(len(v) for v in self._pools.values()),
            "matched_total": len(matched),
            "offset": off,
            "filler_root": filler_root,
            "items": matched[off : off + lim],
        }

    def has_any(self) -> bool:
        return any(bool(v) for v in self._pools.values())

    def load_custom_fillers(self) -> int:
        """Load curated user custom_fillers from MemDatabase into the live pool, pruning removed paths."""
        if self._db is None:
            return 0
        total = 0
        for ftype, items in get_custom_fillers(self._db).items():
            new_paths = {x["path"] for x in items}
            stale = self._custom_paths.get(ftype, set()) - new_paths
            if stale:
                self._pools[ftype] = [x for x in self._pools.get(ftype, []) if x.get("path") not in stale]
                self._root_pools[ftype] = [x for x in self._root_pools.get(ftype, []) if x.get("path") not in stale]
                for tk, tlist in self._tag_index.get(ftype, {}).items():
                    self._tag_index[ftype][tk] = [x for x in tlist if x.get("path") not in stale]
                if ftype == FILLER_RATING:
                    for rk, rlist in self._ratings_by_code.items():
                        self._ratings_by_code[rk] = [x for x in rlist if x.get("path") not in stale]
            self._custom_paths[ftype] = new_paths
            if items:
                self.add_items(ftype, items, persist=False)
                total += len(items)
        return total

    def populate_from_kodi(self) -> dict[str, int]:
        """Discover fillers from DB trailer catalog, user folders, resource addons, and Kodi movies."""
        if self._db is not None:
            try:
                cached_tr = self._db.list_trailers()
                if cached_tr:
                    self.add_items(FILLER_TRAILER, cached_tr, persist=False)
            except Exception:
                pass
        if os.path.exists("/system/build.prop"):
            try:
                import xbmc  # type: ignore

                if xbmc.Player().isPlayingVideo():
                    return {}
            except Exception:
                pass
        base_user = get_setting("User_Folder", "")
        filler_root = (
            os.path.join(translate_path(base_user), "fillers")
            if base_user
            else os.path.join(get_addon_data_dir(), "fillers")
        )
        folder_map = {
            FILLER_BUMPER: os.path.join(filler_root, "bumpers"),
            FILLER_RATING: os.path.join(filler_root, "ratings"),
            FILLER_CODEC: os.path.join(filler_root, "codecs"),
            FILLER_COMMERCIAL: os.path.join(filler_root, "commercials"),
            FILLER_TRAILER: os.path.join(filler_root, "trailers"),
        }

        if get_setting_bool("Build_Filler_Folders", False):
            for fdir in folder_map.values():
                try:
                    os.makedirs(fdir, exist_ok=True)
                except OSError:
                    pass

        # 1. Local / User filler directories
        for ftype, fdir in folder_map.items():
            found = _scan_filler_dir(fdir, 30 if ftype != FILLER_TRAILER else 120)
            if found:
                self.add_items(ftype, found)

        # 1B. Curated shared custom filler lists (special:// & non-local URLs)
        self.load_custom_fillers()

        if not IN_KODI:
            return self.counts()

        # 2. Installed Kodi video resource addons
        addon_groups = [
            (FILLER_BUMPER, _split_addon_list(get_setting("Resource_Bumpers", ""), _DEFAULT_BUMPER_ADDONS), 15),
            (FILLER_RATING, _split_addon_list(get_setting("Resource_Ratings", ""), _DEFAULT_RATING_ADDONS), 12),
            (FILLER_CODEC, _split_addon_list(get_setting("Resource_Codecs", ""), ()), 12),
            (FILLER_COMMERCIAL, _split_addon_list(get_setting("Resource_Adverts", ""), _DEFAULT_ADVERT_ADDONS), 30),
            (FILLER_TRAILER, _split_addon_list(get_setting("Resource_Trailers", ""), ()), 120),
        ]
        for ftype, addon_ids, default_dur in addon_groups:
            for aid in addon_ids:
                v_root = f"special://home/addons/{aid}/resources"
                res_dir = translate_path(v_root)
                found = _scan_filler_dir(res_dir, default_dur, virtual_root=v_root)
                if found:
                    target_type = FILLER_KODI_BUMPER if (ftype == FILLER_BUMPER and aid == "resource.videos.bumpers.kodi") else ftype
                    self.add_items(target_type, found)

        # 3. Kodi library movie trailers (full paginated catalog with genre, studio, network, mpaa, resolution)
        if get_setting_bool("Include_Trailers_KODI", False):
            chunk = 500
            start = 0
            while True:
                res = KodiRPC.call(
                    "VideoLibrary.GetMovies",
                    {
                        "properties": ["title", "trailer", "art", "genre", "studio", "mpaa", "streamdetails", "year"],
                        "limits": {"start": start, "end": start + chunk},
                    },
                )
                movies = res.get("movies") or []
                if not movies:
                    break
                chunk_trailers = []
                for m in movies:
                    tr = m.get("trailer")
                    if tr:
                        art = m.get("art") or {}
                        genres = [str(g) for g in (m.get("genre") or []) if g]
                        studios = [str(s) for s in (m.get("studio") or []) if s]
                        low_tr = tr.lower()
                        parsed_dur = (
                            parse_media_duration(tr)
                            if ("youtube" in low_tr or "youtu.be" in low_tr or get_setting_int("Duration_Type", 1) == 1)
                            else 0
                        )
                        chunk_trailers.append(
                            {
                                "title": f"{m.get('title', 'Movie')} (Trailer)",
                                "path": tr,
                                "duration": parsed_dur if parsed_dur > 0 else 120,
                                "icon": art.get("thumb") or art.get("poster") or "",
                                "genres": genres or ["Trailer"],
                                "genre": genres[0] if genres else "Trailer",
                                "studios": studios,
                                "network": studios[0] if studios else "",
                                "mpaa": str(m.get("mpaa") or ""),
                                "resolution": _res_label(m.get("streamdetails")),
                                "year": int(m.get("year") or 0),
                            }
                        )
                if chunk_trailers:
                    self.add_items(FILLER_TRAILER, chunk_trailers, persist=True)
                total_movies = int((res.get("limits") or {}).get("total") or 0)
                start += len(movies)
                if len(movies) < chunk or (total_movies > 0 and start >= total_movies):
                    break

        counts = self.counts()
        if any(counts.values()):
            log(f"FillerPool populated: {counts}", -1)
        return counts


def resolve_effective_filler_mode(channel_filler_mode: str) -> str:
    """Combine per-channel filler_mode with global settings.xml filler toggles ('none'/'off' disables)."""
    if channel_filler_mode:
        if channel_filler_mode.strip().lower() in ("none", "off", "disabled"):
            return ""
        return channel_filler_mode
    if not get_setting_bool("Enable_Fillers", False):
        return ""
    modes: list[str] = []
    if get_setting_int("Enable_Preroll", 1) > 0:
        modes.extend([FILLER_BUMPER, FILLER_RATING, FILLER_CODEC])
    if get_setting_int("Enable_Postroll", 0) > 0:
        modes.extend([FILLER_COMMERCIAL, FILLER_TRAILER])
    return ",".join(modes)


def _split_edl_midrolls(
    prog: dict[str, Any],
    pool: FillerPool,
    rng: random.Random,
    min_secs: int,
    channel_name: str = "",
    groups: list[str] | tuple[str, ...] = (),
    post_chance: int = 100,
) -> list[dict[str, Any]]:
    """Split a long non-music programme at EDL commercial markers (action=3) with mid-roll fillers."""
    dur = int(prog.get("duration") or 0)
    if dur < min_secs or prog.get("media") == "music":
        return [prog]
    pts = get_edl_midroll_points(str(prog.get("path") or ""), dur)
    if not pts:
        return [prog]

    p_meta = prog.get("meta") or {}
    mpaa = str(p_meta.get("mpaa", ""))
    p_genre = str(prog.get("genre") or p_meta.get("genre") or "")
    p_studio = str(p_meta.get("studio") or "")
    p_codecs = [str(p_meta.get("audio_codec") or ""), str(p_meta.get("video_codec") or "")]
    p_res = str(p_meta.get("resolution") or "")
    p_year = int(p_meta.get("year") or 0)
    base_offset = int(prog.get("start_offset") or 0)
    bounds = [0, *pts, dur]
    segments: list[dict[str, Any]] = []
    for idx in range(len(bounds) - 1):
        seg_dur = bounds[idx + 1] - bounds[idx]
        if seg_dur < 30:
            continue
        seg = dict(prog)
        seg["start_offset"] = base_offset + bounds[idx]
        seg["duration"] = seg_dur
        segments.append(seg)
        if idx < len(bounds) - 2:
            mid_kinds = [FILLER_COMMERCIAL, FILLER_TRAILER, FILLER_BUMPER, FILLER_KODI_BUMPER]
            rng.shuffle(mid_kinds)
            for kind in mid_kinds:
                filler = pool.pick(
                    kind,
                    rng,
                    mpaa=mpaa,
                    genre=p_genre,
                    studio=p_studio,
                    codecs=p_codecs,
                    channel_name=channel_name,
                    groups=groups,
                    resolution=p_res,
                    year=p_year,
                    root_chance=post_chance,
                )
                if filler:
                    segments.append(filler)
                    break
    return segments or [prog]


def describe_filler_plan(channel_filler_mode: str = "", rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return effective filler types, chances, and triggers for Channel Studio preview (no disk scan)."""
    r = rules or {}
    eff = resolve_effective_filler_mode(channel_filler_mode)
    modes = {m.strip().lower() for m in eff.split(",") if m.strip()}
    pre_types = [t for t in ("bumper", "rating", "codec", "preroll") if t in modes]
    post_types = [t for t in ("commercial", "trailer", "postroll") if t in modes]
    raw_pre = r.get("pre_chance")
    raw_post = r.get("post_chance")
    pre_chance = max(0, min(100, int(raw_pre))) if raw_pre not in (None, "") else (get_setting_int("Random_Pre_Chance", 100) or 100)
    post_chance = max(0, min(100, int(raw_post))) if raw_post not in (None, "") else (get_setting_int("Random_Post_Chance", 100) or 100)
    if not get_setting_bool("Enable_Fillers", False) and not channel_filler_mode:
        pre_types, post_types = [], []
    mid_on = bool(r.get("commercial_break")) if r.get("commercial_break") is not None else get_setting_bool("Enable_Midroll", False)
    mid_min = max(5, int(r.get("commercial_break_min") or get_setting_int("Midroll_Min_Minutes", 45) or 45))
    raw_pc = r.get("post_count")
    post_count = max(0, min(10, int(raw_pc))) if raw_pc not in (None, "") else max(0, min(10, get_setting_int("Enable_Postroll", 0)))
    if post_count == 0 and post_types:
        post_count = 1
    return {
        "effective_mode": eff,
        "pre_types": pre_types,
        "post_types": post_types,
        "pre_chance": pre_chance,
        "post_chance": post_chance,
        "post_count": post_count,
        "midroll_enabled": bool(mid_on),
        "midroll_min": mid_min,
        "grid_align_min": max(0, int(r.get("grid_align_min") or 0)),
    }


def inject_fillers(
    programmes: list[dict[str, Any]],
    pool: FillerPool | None,
    filler_mode: str = "",
    seed: int | None = None,
    rules: dict[str, Any] | None = None,
    channel_name: str = "",
    groups: list[str] | tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Interleave configured fillers (including EDL mid-rolls, MPAA/codec/channel matching & chance %) between programmes."""
    effective_mode = resolve_effective_filler_mode(filler_mode)
    rules = rules or {}
    midroll_on = bool(rules["commercial_break"]) if rules.get("commercial_break") is not None else get_setting_bool("Enable_Midroll", False)
    if not programmes or pool is None or (not effective_mode and not midroll_on) or not pool.has_any():
        return programmes

    rng = random.Random(seed) if seed is not None else random.Random()
    modes = {m.strip().lower() for m in effective_mode.split(",") if m.strip()}
    raw_pre = rules.get("pre_chance")
    raw_post = rules.get("post_chance")
    pre_chance = max(0, min(100, int(raw_pre))) if raw_pre not in (None, "") else (get_setting_int("Random_Pre_Chance", 100) or 100)
    post_chance = max(0, min(100, int(raw_post))) if raw_post not in (None, "") else (get_setting_int("Random_Post_Chance", 100) or 100)
    raw_pc = rules.get("post_count")
    post_count = max(0, min(10, int(raw_pc))) if raw_pc not in (None, "") else max(0, min(10, get_setting_int("Enable_Postroll", 0)))
    if post_count == 0 and any(k in modes for k in (FILLER_COMMERCIAL, FILLER_TRAILER, FILLER_POSTROLL, FILLER_BUMPER)):
        post_count = 1
    mid_min_secs = max(5, int(rules.get("commercial_break_min") or get_setting_int("Midroll_Min_Minutes", 45) or 45)) * 60
    out: list[dict[str, Any]] = []

    for prog in programmes:
        p_meta = prog.get("meta") or {}
        mpaa = str(p_meta.get("mpaa", ""))
        p_genre = str(prog.get("genre") or p_meta.get("genre") or "")
        p_studio = str(p_meta.get("studio") or "")
        p_codecs = [str(p_meta.get("audio_codec") or ""), str(p_meta.get("video_codec") or "")]
        p_res = str(p_meta.get("resolution") or "")
        p_year = int(p_meta.get("year") or 0)
        if modes:
            for pre in (FILLER_PREROLL, FILLER_BUMPER, FILLER_RATING, FILLER_CODEC):
                if pre in modes:
                    item = pool.pick(
                        pre,
                        rng,
                        mpaa=mpaa,
                        genre=p_genre,
                        studio=p_studio,
                        codecs=p_codecs,
                        channel_name=channel_name,
                        groups=groups,
                        resolution=p_res,
                        root_chance=pre_chance,
                    )
                    if item:
                        out.append(item)

        if midroll_on:
            out.extend(_split_edl_midrolls(prog, pool, rng, mid_min_secs, channel_name=channel_name, groups=groups, post_chance=post_chance))
        else:
            out.append(prog)

        if modes and post_count > 0:
            post_kinds = [
                k for k in (FILLER_COMMERCIAL, FILLER_TRAILER, FILLER_POSTROLL)
                if k in modes
            ]
            if FILLER_BUMPER in modes and pool.counts().get(FILLER_KODI_BUMPER, 0) > 0:
                post_kinds.append(FILLER_KODI_BUMPER)
            if post_kinds:
                slot_posts: list[dict[str, Any]] = []
                seen_post_paths: set[str] = set()
                # Pass 1: channel/content matches first (0% generic root)
                rng.shuffle(post_kinds)
                for post in post_kinds:
                    if len(slot_posts) >= post_count:
                        break
                    item = pool.pick(
                        post,
                        rng,
                        mpaa=mpaa,
                        genre=p_genre,
                        studio=p_studio,
                        codecs=p_codecs,
                        channel_name=channel_name,
                        groups=groups,
                        resolution=p_res,
                        year=p_year,
                        root_chance=0,
                    )
                    if item and item.get("path") not in seen_post_paths:
                        seen_post_paths.add(str(item.get("path") or ""))
                        slot_posts.append(item)
                # Pass 2: fill remaining count with generic/root fallbacks gated by post_chance
                attempts = 0
                while len(slot_posts) < post_count and attempts < post_count * 2:
                    attempts += 1
                    post = rng.choice(post_kinds)
                    item = pool.pick(
                        post,
                        rng,
                        mpaa=mpaa,
                        genre=p_genre,
                        studio=p_studio,
                        codecs=p_codecs,
                        channel_name=channel_name,
                        groups=groups,
                        resolution=p_res,
                        year=p_year,
                        root_chance=post_chance,
                        root_only=True,
                    )
                    if item and item.get("path") not in seen_post_paths:
                        seen_post_paths.add(str(item.get("path") or ""))
                        slot_posts.append(item)
                out.extend(slot_posts)

    return out


def pack_gap_fillers(
    pool: FillerPool | None,
    gap_sec: int,
    filler_mode: str = "",
    prog: dict[str, Any] | None = None,
    max_items: int = 8,
    seed: int | None = None,
    channel_name: str = "",
    groups: list[str] | tuple[str, ...] = (),
    root_chance: int = 100,
) -> list[dict[str, Any]]:
    """Pack real-duration post-roll fillers (commercials/trailers/bumpers) into a grid gap."""
    if pool is None or gap_sec < 15 or not pool.has_any():
        return []
    if str(filler_mode or "").strip().lower() in ("none", "off", "disabled"):
        return []
    effective_mode = resolve_effective_filler_mode(filler_mode)
    enabled = {m.strip().lower() for m in effective_mode.split(",") if m.strip()}
    counts = pool.counts()
    candidate_kinds = [
        k for k in (FILLER_COMMERCIAL, FILLER_TRAILER, FILLER_POSTROLL, FILLER_BUMPER, FILLER_KODI_BUMPER)
        if counts.get(k, 0) > 0 and (not enabled or k in enabled or (k == FILLER_KODI_BUMPER and FILLER_BUMPER in enabled))
    ]
    if not candidate_kinds:
        return []

    p_meta = (prog or {}).get("meta") or {}
    mpaa = str(p_meta.get("mpaa") or "")
    p_genre = str((prog or {}).get("genre") or p_meta.get("genre") or "")
    p_studio = str(p_meta.get("studio") or "")
    p_codecs = [str(p_meta.get("audio_codec") or ""), str(p_meta.get("video_codec") or "")]
    p_res = str(p_meta.get("resolution") or "")
    p_year = int(p_meta.get("year") or 0)
    rng = random.Random(seed) if seed is not None else random.Random()

    packed: list[dict[str, Any]] = []
    rem = int(gap_sec)
    misses = 0
    while rem >= 15 and len(packed) < max_items and misses < len(candidate_kinds) * 2:
        kind = rng.choice(candidate_kinds)
        item = pool.pick(
            kind,
            rng,
            mpaa=mpaa,
            genre=p_genre,
            studio=p_studio,
            codecs=p_codecs,
            channel_name=channel_name,
            groups=groups,
            resolution=p_res,
            year=p_year,
            root_chance=root_chance,
        )
        if not item:
            misses += 1
            continue
        dur = max(1, int(item.get("duration") or 0))
        if dur <= rem:
            packed.append(dict(item))
            rem -= dur
            misses = 0
        else:
            misses += 1
    return packed
