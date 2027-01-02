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

from difflib import SequenceMatcher
import json
import os
import random
import re
import time
from typing import Any

from .constants import (
    FILLER_BUMPER,
    FILLER_CODEC,
    FILLER_COMMERCIAL,
    FILLER_KODI_BUMPER,
    FILLER_POSTROLL,
    FILLER_PREROLL,
    FILLER_PTVL_BUMPER,
    FILLER_RATING,
    FILLER_TRAILER,
    FLAG_FILLER,
)
from .duration_parser import parse_media_duration
from .edl import get_edl_midroll_points
from .avid import fetch_avid_bumpers
from .ispot import fetch_ispot_adverts, is_ispot_trailer
from .trailerdb import fetch_trailerdb_media
from .rules import _RATING_RANK, _rating_level
from .kodi_compat import (
    IN_KODI,
    get_addon_data_dir,
    get_info_label,
    get_monitor,
    get_setting,
    get_setting_bool,
    get_setting_int,
    log,
    translate_path,
)
from .kodi_rpc import KodiRPC


def _item_source_key(item: dict[str, Any]) -> str:
    """Return normalized filler source key: folder, resource, kodi, ispot, trailerdb, or custom."""
    raw_src = str(item.get("source") or "").strip().lower()
    if raw_src in ("kodi", "ispot", "trailerdb", "avid", "resource", "custom", "folder"):
        return raw_src
    path = str(item.get("path") or "")
    if "resource." in path:
        return "resource"
    if path.startswith(("http://", "https://", "plugin://")) or item.get("is_custom"):
        return "custom"
    return "folder"


def _era_tokens(year: int = 0, text: str = "") -> list[str]:
    """Return normalized decade/era tokens (e.g. '1990s', '90s') from a year or text."""
    out: list[str] = []
    if year and int(year) >= 1900:
        dec = (int(year) // 10) * 10
        out.append(f"{dec}s")
        out.append(f"{dec % 100:02d}s")
    for m in re.findall(r"\b(?:19|20)?([0-9]0)s\b", str(text or ""), re.IGNORECASE):
        s2 = f"{m}s".lower()
        if s2 not in out:
            out.append(s2)
    return out


_NET_STUDIO_GROUPS = frozenset({"networks", "tv networks", "studios", "movie studios"})


def _is_network_or_studio_channel(
    groups: list[str] | tuple[str, ...] = (),
    rules: dict[str, Any] | None = None,
    studio: str = "",
    network: str = "",
) -> bool:
    """Return True only when the channel represents a TV network or movie studio (not a single TV show/movie/genre)."""
    if any(str(g or "").strip().lower() in _NET_STUDIO_GROUPS for g in (groups or ())):
        return True
    r = rules or {}
    if r.get("include_studios") or r.get("include_networks"):
        return True
    if not groups:
        return True
    return False


def _is_movie_programme(prog: dict[str, Any] | None) -> bool:
    """Return True when a programme represents a movie rather than an episode, TV show, or music."""
    if not prog:
        return True
    media = str(prog.get("media") or "").strip().lower()
    if media == "movie":
        return True
    if media in ("episode", "tvshow", "music"):
        return False
    p_meta = prog.get("meta") or {}
    if p_meta.get("season") is not None or p_meta.get("episode") is not None or prog.get("subtitle"):
        return False
    return True


def _is_coming_soon_trailer(cand: dict[str, Any]) -> bool:
    """Return True if trailer represents unreleased / future-dated content (excludes owned Kodi library items)."""
    if str(cand.get("source") or "").strip().lower() == "kodi":
        return False
    rdate = str(cand.get("release_date") or "").strip()[:10]
    today_iso = time.strftime("%Y-%m-%d")
    if len(rdate) == 10 and rdate[4] == "-":
        return rdate > today_iso
    cy = int(cand.get("year") or 0)
    return cy >= int(time.strftime("%Y"))


def _filler_base_key(item: dict[str, Any]) -> str:
    """Extract normalized base movie/show title so back-to-back clips from the same title can be avoided."""
    t = str(item.get("title") or "").strip().lower()
    for sep in (" — ", " - ", " ("):
        if sep in t:
            t = t.split(sep, 1)[0].strip()
    return t


def _split_ispot_items(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split iSpot.tv items into (commercials, trailers) gated by Include_iSpot_Trailers_As_Trailers."""
    if not get_setting_bool("Include_iSpot_Trailers_As_Trailers", False):
        return list(items), []
    comms: list[dict[str, Any]] = []
    trs: list[dict[str, Any]] = []
    for it in items:
        if is_ispot_trailer(it):
            trs.append(it)
        else:
            comms.append(it)
    return comms, trs

_DEFAULT_BUMPER_ADDONS: tuple[str, ...] = ()
_DEFAULT_RATING_ADDONS = ("resource.videos.ratings.mpaa.classic",)
_DEFAULT_ADVERT_ADDONS: tuple[str, ...] = ()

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


def get_filler_root() -> str:
    """Return configured Filler_Folder path, or default <User_Folder|addon_data>/fillers."""
    custom = (get_setting("Filler_Folder", "") or "").strip()
    if custom:
        return translate_path(custom)
    base_user = (get_setting("User_Folder", "") or "").strip()
    return (
        os.path.join(translate_path(base_user), "fillers")
        if base_user
        else os.path.join(get_addon_data_dir(), "fillers")
    )


def _scan_filler_dir_vfs(root_url: str, default_dur: int) -> list[dict[str, Any]]:
    """Recursively walk a Kodi VFS/network filler directory via Files.GetDirectory."""
    if not IN_KODI or not root_url:
        return []
    found: list[dict[str, Any]] = []
    queue: list[tuple[str, list[str]]] = [(root_url.rstrip("/"), [])]
    seen_dirs: set[str] = set()
    while queue and len(seen_dirs) < 120:
        cur_url, tags = queue.pop(0)
        if cur_url in seen_dirs:
            continue
        seen_dirs.add(cur_url)
        for ent in KodiRPC.get_directory(cur_url, media="video", limit=500):
            fpath = str(ent.get("file") or "").strip()
            if not fpath:
                continue
            if ent.get("filetype") == "directory":
                lbl = str(ent.get("label") or os.path.basename(fpath.rstrip("/")) or "").strip()
                sub = tags + ([lbl] if lbl and lbl not in (".", "..", "resources") else [])
                queue.append((fpath.rstrip("/"), sub))
                continue
            if not fpath.lower().endswith(_VIDEO_EXTS):
                continue
            title = str(ent.get("label") or os.path.splitext(os.path.basename(fpath))[0] or "Filler")
            dur = int(ent.get("runtime") or 0) or default_dur
            found.append(
                {
                    "title": title,
                    "path": fpath,
                    "duration": dur,
                    "genre": tags[-1] if tags else "Intermission",
                    "tags": list(tags),
                    "is_root": len(tags) == 0,
                }
            )
    return found


def _scan_filler_dir(root_dir: str, default_dur: int, virtual_root: str = "") -> list[dict[str, Any]]:
    """Walk a filler/resource directory once, indexing subfolder tags and cached durations."""
    if not os.path.isdir(root_dir):
        if "://" in str(root_dir or ""):
            return _scan_filler_dir_vfs(root_dir, default_dur)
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

FILLER_CATEGORIES = (
    FILLER_BUMPER,
    FILLER_PTVL_BUMPER,
    FILLER_KODI_BUMPER,
    FILLER_RATING,
    FILLER_CODEC,
    FILLER_COMMERCIAL,
    FILLER_TRAILER,
    FILLER_PREROLL,
    FILLER_POSTROLL,
)


_CAT_ALIASES = {
    "bumpers": FILLER_BUMPER,
    "ptvl_bumpers": FILLER_PTVL_BUMPER,
    "pseudotv": FILLER_PTVL_BUMPER,
    "kodi_bumpers": FILLER_KODI_BUMPER,
    "kodi": FILLER_KODI_BUMPER,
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
            FILLER_PTVL_BUMPER: [],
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
        self._remote_source_counts: dict[str, int] = {"ispot": 0, "trailerdb_trailers": 0, "trailerdb_extras": 0, "avid": 0}
        self._remote_health: dict[str, dict[str, Any]] = {
            "ispot": {"enabled": False, "count": 0, "last_fetched": 0, "status": "idle"},
            "trailerdb": {"enabled": False, "count": 0, "last_fetched": 0, "status": "idle"},
            "avid": {"enabled": False, "count": 0, "last_fetched": 0, "status": "idle"},
        }

    def remote_health(self) -> dict[str, dict[str, Any]]:
        """Return enabled/count/last_fetched/status metadata for third-party filler sources."""
        out: dict[str, dict[str, Any]] = {}
        cfg_map = {
            "ispot": ("Include_Adverts_iSpot", int(self._remote_source_counts.get("ispot", 0))),
            "trailerdb": ("Include_Trailers_TrailerDB", int(self._remote_source_counts.get("trailerdb_trailers", 0)) + int(self._remote_source_counts.get("trailerdb_extras", 0))),
            "avid": ("Include_Bumpers_AVID", int(self._remote_source_counts.get("avid", 0))),
        }
        for key, (setting_id, cnt) in cfg_map.items():
            cur = dict(self._remote_health.get(key) or {})
            enabled = get_setting_bool(setting_id, False)
            cur["enabled"] = enabled
            cur["count"] = cnt
            if not enabled:
                cur["status"] = "disabled"
            elif cnt > 0 and cur.get("status") in ("idle", "disabled", "empty"):
                cur["status"] = "ok"
            out[key] = cur
        return out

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
            copy["_q_src"] = _item_source_key(copy)
            copy["_q_mpaa_lvl"] = _rating_level(str(copy.get("mpaa") or copy.get("rating") or ""))
            _yr_q = int(copy.get("year") or 0)
            copy["_q_decade"] = (_yr_q // 10) if _yr_q >= 1900 else 0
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

    def _lookup_tag(
        self,
        filler_type: str,
        keys: list[str],
        chooser: Any,
        src_allow: set[str] | None = None,
    ) -> dict[str, Any] | None:
        tindex = self._tag_index.get(filler_type)
        if not tindex:
            return None
        for k in keys:
            nk = _norm_tag(k)
            if not nk:
                continue
            hits = tindex.get(nk)
            if hits:
                if src_allow:
                    hits = [h for h in hits if _item_source_key(h) in src_allow]
                if hits:
                    return dict(chooser(hits))
        return None

    def _lookup_tag_fuzzy(
        self,
        filler_type: str,
        key: str,
        chooser: Any,
        src_allow: set[str] | None = None,
        threshold: float = 0.82,
    ) -> dict[str, Any] | None:
        nk = _norm_tag(key)
        tindex = self._tag_index.get(filler_type)
        if not nk or not tindex:
            return None
        best_hits: list[dict[str, Any]] | None = None
        best_score = 0.0
        for tag, hits in tindex.items():
            if not tag or not hits:
                continue
            sc = SequenceMatcher(None, nk, tag).ratio()
            if sc >= threshold and sc > best_score:
                cand_hits = [h for h in hits if _item_source_key(h) in src_allow] if src_allow else hits
                if cand_hits:
                    best_score = sc
                    best_hits = cand_hits
        return dict(chooser(best_hits)) if best_hits else None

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
        rating_max: str = "",
        allowed_sources: list[str] | tuple[str, ...] | set[str] | None = None,
        exclude_paths: set[str] | None = None,
        exclude_bases: set[str] | None = None,
        upcoming_titles: set[str] | None = None,
    ) -> dict[str, Any] | None:
        chooser = rng.choice if rng else random.choice
        roller = rng.randint if rng else random.randint
        src_allow = {str(s).strip().lower() for s in (allowed_sources or ()) if str(s).strip()}
        ex_paths = exclude_paths or set()
        ex_bases = exclude_bases or set()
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
                hit = self._lookup_tag(FILLER_RATING, [norm_m], chooser, src_allow or None)
                if hit:
                    return hit
                for code, aliases in _RATING_KEYWORDS.items():
                    if norm_m == code or any(norm_m.endswith(a) for a in aliases):
                        matched = self._ratings_by_code.get(code)
                        if matched and src_allow:
                            matched = [m for m in matched if _item_source_key(m) in src_allow]
                        if matched:
                            return dict(chooser(matched))
        if not root_only and filler_type == FILLER_CODEC and all_codecs:
            hit = self._lookup_tag(FILLER_CODEC, all_codecs, chooser, src_allow or None)
            if hit:
                return hit
        raw_bucket = self._pools.get(filler_type) or []
        bucket = [c for c in raw_bucket if _item_source_key(c) in src_allow] if src_allow else raw_bucket
        if not bucket:
            return None
        root_pool_raw = self._root_pools.get(filler_type) or []
        root_pool_src = [c for c in root_pool_raw if _item_source_key(c) in src_allow] if src_allow else root_pool_raw
        if filler_type == FILLER_PTVL_BUMPER:
            if not get_setting_bool("Include_PTVL_Bumpers", True):
                return None
            if not root_only and channel_name:
                hit = self._lookup_tag(FILLER_PTVL_BUMPER, [channel_name], chooser, src_allow or None) or self._lookup_tag_fuzzy(FILLER_PTVL_BUMPER, channel_name, chooser, src_allow or None)
                if hit:
                    return hit
            if root_chance <= 0 or (root_chance < 100 and roller(1, 100) > root_chance):
                return None
            return dict(chooser(root_pool_src)) if root_pool_src else None
        if filler_type == FILLER_KODI_BUMPER:
            if not get_setting_bool("Include_Kodi_Bumpers", True):
                return None
            if root_chance <= 0 or (root_chance < 100 and roller(1, 100) > root_chance):
                return None
            kodi_ver = _get_kodi_major_build()
            hit = self._lookup_tag(FILLER_KODI_BUMPER, [kodi_ver, f"kodi {kodi_ver}"], chooser, src_allow or None)
            if hit and root_pool_src:
                return hit if (root_chance >= 100 or roller(1, 100) <= root_chance) else dict(chooser(root_pool_src))
            if hit:
                return hit
            return dict(chooser(root_pool_src)) if root_pool_src else dict(chooser(bucket))
        if filler_type == FILLER_BUMPER:
            allow_avid = _is_network_or_studio_channel(groups, studio=studio, network=network)
            if not root_only and channel_name:
                hits = self._tag_index.get(filler_type, {}).get(_norm_tag(channel_name)) or []
                if src_allow:
                    hits = [h for h in hits if (h.get("_q_src") or _item_source_key(h)) in src_allow]
                if not allow_avid:
                    hits = [h for h in hits if (h.get("_q_src") or _item_source_key(h)) != "avid"]
                if hits and year > 0:
                    dec = year // 10
                    era_hits = [
                        h for h in hits
                        if (h.get("_q_decade") and h["_q_decade"] == dec)
                        or (not h.get("_q_decade") and int(h.get("year") or 0) > 0 and (int(h.get("year") or 0) // 10) == dec)
                        or any(et in {_norm_tag(t) for t in (h.get("tags") or ())} for et in _era_tokens(year))
                    ]
                    if era_hits:
                        return dict(chooser(era_hits))
                if hits:
                    return dict(chooser(hits))
                bumper_src_allow = src_allow if allow_avid else (
                    {s for s in src_allow if s != "avid"} if src_allow else {"folder", "resource", "ptvl", "kodi", "custom"}
                )
                hit = self._lookup_tag(FILLER_BUMPER, [channel_name], chooser, bumper_src_allow) or self._lookup_tag_fuzzy(FILLER_BUMPER, channel_name, chooser, bumper_src_allow)
                if hit:
                    return hit
            if root_chance <= 0 or (root_chance < 100 and roller(1, 100) > root_chance):
                return None
            return dict(chooser(root_pool_src)) if root_pool_src else None
        if filler_type in (FILLER_TRAILER, FILLER_COMMERCIAL, FILLER_PREROLL, FILLER_POSTROLL):
            max_lvl = _RATING_RANK.get(str(rating_max or "").strip().upper(), 0)
            genre_parts = [g.strip().lower() for g in str(genre or "").replace("/", ",").split(",") if g.strip()]
            group_parts = [str(g).strip().lower() for g in (groups or ()) if str(g).strip()]
            s_low = (studio or network).strip().lower()
            c_low = channel_name.strip().lower()
            m_lvl = _rating_level(mpaa)
            m_low = mpaa.strip().lower()
            r_low = resolution.strip().lower()
            target_yr = int(year or 0)

            def _allowed_item(cand: dict[str, Any]) -> bool:
                if max_lvl > 0:
                    clvl = cand.get("_q_mpaa_lvl")
                    if clvl is None:
                        clvl = _rating_level(str(cand.get("mpaa") or cand.get("rating") or ""))
                    if clvl > max_lvl:
                        return False
                if filler_type == FILLER_TRAILER and genre_parts:
                    c_genres = [str(x).lower() for x in (cand.get("genres") or ([cand["genre"]] if cand.get("genre") else []))]
                    if c_genres and not any(any(gp in cg for cg in c_genres) for gp in genre_parts):
                        return False
                if filler_type == FILLER_TRAILER and get_setting_bool("Trailers_Coming_Soon", False):
                    if not _is_coming_soon_trailer(cand):
                        return False
                return True

            def _prefer_unseen(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
                if not (ex_paths or ex_bases) or len(cands) <= 1:
                    return cands
                fresh = [c for c in cands if str(c.get("path") or "") not in ex_paths and _filler_base_key(c) not in ex_bases]
                return fresh or cands

            if filler_type == FILLER_TRAILER and not root_only and get_setting_bool("Trailers_Upcoming_Only", False):
                up_set = upcoming_titles or set()
                if up_set:
                    up_hits = [c for c in bucket if _allowed_item(c) and _filler_base_key(c) in up_set]
                    if up_hits:
                        return dict(chooser(_prefer_unseen(up_hits)))
                if not get_setting_bool("Trailers_Allow_Search", False):
                    return None

            # Prefer personal/resource folder match by channel name before third-party metadata matching
            if not root_only and c_low:
                folder_hits = [
                    c for c in (self._tag_index.get(filler_type, {}).get(_norm_tag(channel_name)) or [])
                    if c.get("source") not in ("kodi", "trailerdb", "ispot")
                    and (not src_allow or _item_source_key(c) in src_allow)
                    and _allowed_item(c)
                ]
                if folder_hits:
                    return dict(chooser(folder_hits))

            # Match folder tags and/or third-party content metadata against channel & media attributes
            if not root_only and (genre_parts or s_low or m_low or r_low or target_yr or c_low or group_parts):
                scored: list[tuple[int, dict[str, Any]]] = []
                for cand in bucket:
                    if not _allowed_item(cand):
                        continue
                    sc = 0
                    c_genres = [str(x).lower() for x in (cand.get("genres") or ([cand["genre"]] if cand.get("genre") else []))]
                    c_studios = [str(x).lower() for x in (cand.get("studios") or [])]
                    c_net = str(cand.get("network") or "").lower()
                    c_tags = [str(x).lower() for x in (cand.get("tags") or [])]
                    c_yr = int(cand.get("year") or 0)
                    c_mpaa = str(cand.get("mpaa") or cand.get("rating") or "")
                    if c_low and (c_low in c_tags or c_low in c_net):
                        sc += 4
                    if any(gp in c_tags or gp in c_net for gp in group_parts):
                        sc += 3
                    if any(any(gp in cg for cg in c_genres) or any(gp in ct for ct in c_tags) for gp in genre_parts):
                        sc += 3
                    if s_low and (any(s_low in cs for cs in c_studios) or s_low in c_net or s_low in c_tags):
                        sc += 2
                    if (m_lvl > 0 and (cand.get("_q_mpaa_lvl") if cand.get("_q_mpaa_lvl") is not None else _rating_level(c_mpaa)) == m_lvl) or (m_low and m_low == c_mpaa.lower()):
                        if sc > 0:
                            sc += 2
                    if r_low and r_low == str(cand.get("resolution") or "").lower():
                        if sc > 0:
                            sc += 1
                    if target_yr > 0 and sc > 0:
                        era_toks = set(_era_tokens(target_yr, channel_name))
                        if c_yr > 0:
                            diff = abs(c_yr - target_yr)
                            if diff <= 5:
                                sc += 3
                            elif diff <= 10 or (c_yr // 10) == (target_yr // 10):
                                sc += 2
                        elif era_toks and (era_toks & set(c_tags)):
                            sc += 2
                    if sc > 0:
                        scored.append((sc, cand))
                if scored:
                    fresh_scored = [(s, c) for s, c in scored if str(c.get("path") or "") not in ex_paths and _filler_base_key(c) not in ex_bases] if (ex_paths or ex_bases) else scored
                    use_scored = fresh_scored or scored
                    top_sc = max(s for s, _ in use_scored)
                    top = [c for s, c in use_scored if s == top_sc]
                    return dict(chooser(top))
            if root_chance <= 0 or (root_chance < 100 and roller(1, 100) > root_chance):
                return None
            root_eligible = [c for c in root_pool_src if _allowed_item(c)]
            if root_eligible:
                return dict(chooser(_prefer_unseen(root_eligible)))
            if filler_type == FILLER_TRAILER and genre_parts:
                return None
            eligible = [c for c in bucket if _allowed_item(c)]
            return dict(chooser(_prefer_unseen(eligible))) if eligible else None
        if root_chance <= 0 or (root_chance < 100 and roller(1, 100) > root_chance):
            return None
        root_bucket = root_pool_src
        if root_bucket:
            return dict(chooser(root_bucket))
        if filler_type in (FILLER_RATING, FILLER_CODEC):
            return None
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
        filler_root = get_filler_root()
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
                tags = _display_tags(it)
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
                rating_val = str(it.get("rating") or it.get("mpaa") or "")
                entry = {
                    "category": c,
                    "title": title,
                    "path": path,
                    "duration": int(it.get("duration") or 0),
                    "tags": [t for t in tags if t != rating_val] if rating_val else tags,
                    "is_root": is_root,
                    "rating": rating_val,
                }
                if q_hit:
                    matched_exact.append(entry)
                else:
                    matched_root.append(entry)
        matched = matched_exact + matched_root
        return {
            "counts": self.counts(),
            "root_counts": {k: len(v) for k, v in self._root_pools.items()},
            "remote_counts": dict(self._remote_source_counts),
            "remote_health": self.remote_health(),
            "total": sum(len(v) for v in self._pools.values()),
            "matched_total": len(matched),
            "offset": off,
            "filler_root": filler_root,
            "items": matched[off : off + lim],
        }

    def match_channel(
        self,
        ch: Any,
        sample_prog: dict[str, Any] | None = None,
        category: str = "",
        query: str = "",
        limit: int = 250,
        offset: int = 0,
        include_all: bool = False,
        apply_chance: bool = False,
        upcoming_titles: set[str] | None = None,
    ) -> dict[str, Any]:
        """Return paginated filler pool items that match a channel's rules/metadata, with highlighted matched_tags."""
        filler_root = get_filler_root()
        if ch is None:
            return self.snapshot(category=category, query=query, limit=limit, offset=offset, include_all=include_all)
        rules = dict(getattr(ch, "rules", None) or {})
        fplan = describe_filler_plan(str(getattr(ch, "filler_mode", "") or ""), rules) if apply_chance else None
        pre_chance = int(fplan["pre_chance"]) if fplan else 100
        post_chance = int(fplan["post_chance"]) if fplan else 100
        chance_rng = random.Random() if apply_chance else None
        ch_name = str(getattr(ch, "name", "") or "")
        groups = list(getattr(ch, "groups", None) or [])
        p = sample_prog or {}
        p_meta = p.get("meta") or {}
        genres = list(rules.get("include_genres") or []) or groups
        genre = str(p.get("genre") or p_meta.get("genre") or ", ".join(str(g) for g in genres if g))
        rating_max = str(rules.get("rating_max") or "")
        mpaa = str(p_meta.get("mpaa") or rating_max)
        studio = str(p_meta.get("studio") or (rules.get("include_studios") or [""])[0] or "")
        p_codecs = [str(p_meta.get("audio_codec") or ""), str(p_meta.get("video_codec") or "")]
        p_res = str(p_meta.get("resolution") or "")
        p_year = int(p_meta.get("year") or 0)
        if p_year <= 0 and (rules.get("year_min") or rules.get("year_max")):
            ymin = int(rules.get("year_min") or rules.get("year_max") or 0)
            ymax = int(rules.get("year_max") or rules.get("year_min") or 0)
            p_year = (ymin + ymax) // 2 if (ymin and ymax) else (ymin or ymax)
        kodi_ver = _get_kodi_major_build()

        c_low = ch_name.strip().lower()
        c_norm = _norm_tag(ch_name)
        group_parts = [str(g).strip().lower() for g in groups if str(g).strip()]
        genre_parts = [g.strip().lower() for g in genre.replace("/", ",").split(",") if g.strip()]
        s_low = studio.strip().lower()
        max_lvl = _RATING_RANK.get(rating_max.strip().upper(), 0)
        src_allow = {str(s).strip().lower() for s in (rules.get("filler_sources") or ()) if str(s).strip()}
        norm_m = mpaa.lower().replace("rated ", "").replace("us:", "").strip()
        norm_rmax = rating_max.lower().replace("rated ", "").replace("us:", "").strip()

        all_codecs: list[str] = []
        for c_raw in [*p_codecs, p_res]:
            cn = _norm_tag(c_raw)
            if cn:
                all_codecs.append(cn)
                all_codecs.extend(_CODEC_ALIASES.get(cn, ()))
        codec_set = set(all_codecs)

        rating_keys = {k for k in (_norm_tag(mpaa), _norm_tag(norm_m)) if k}
        for code, aliases in _RATING_KEYWORDS.items():
            if norm_m == code or any(norm_m.endswith(a) for a in aliases):
                rating_keys.add(_norm_tag(code))
                for a in aliases:
                    rating_keys.add(_norm_tag(a))

        match_keys = {
            _norm_tag(x)
            for x in [ch_name, *groups, *genre.replace("/", ",").split(","), studio, mpaa, norm_m, norm_rmax, *p_codecs, p_res, str(p_year) if p_year > 0 else "", *_era_tokens(p_year, ch_name)]
            if str(x or "").strip()
        }
        match_keys |= codec_set

        cat_f = _norm_filler_cat(category) if category else ""
        q_low = str(query or "").strip().lower()
        off = max(0, int(offset or 0))
        lim = max(1, min(5000, int(limit or 250)))
        matched_exact: list[dict[str, Any]] = []
        matched_root: list[dict[str, Any]] = []
        cats = [cat_f] if cat_f and cat_f in self._pools else list(self._pools.keys())

        allow_avid_ch = _is_network_or_studio_channel(groups, rules=rules, studio=studio)
        allow_avid_ch = _is_network_or_studio_channel(groups, rules=rules, studio=studio)
        for c in cats:
            if c == FILLER_PTVL_BUMPER and not get_setting_bool("Include_PTVL_Bumpers", True):
                continue
            if c == FILLER_KODI_BUMPER and not get_setting_bool("Include_Kodi_Bumpers", True):
                continue
            if c == FILLER_RATING and get_setting_bool("Ratings_Movies_Only", True) and p and not _is_movie_programme(p):
                continue
            if c == FILLER_CODEC and get_setting_bool("Codecs_Movies_Only", True) and p and not _is_movie_programme(p):
                continue
            cat_chance = post_chance if c in (FILLER_COMMERCIAL, FILLER_TRAILER, FILLER_POSTROLL) else pre_chance
            allow_cat_root = (not apply_chance) or (cat_chance >= 100) or (cat_chance > 0 and chance_rng is not None and chance_rng.randint(1, 100) <= cat_chance)
            if apply_chance and c == FILLER_KODI_BUMPER and not allow_cat_root:
                continue
            for it in self._pools.get(c, []):
                if src_allow and _item_source_key(it) not in src_allow:
                    continue
                if c == FILLER_BUMPER and not allow_avid_ch and _item_source_key(it) == "avid":
                    continue
                title = str(it.get("title") or "")
                path = str(it.get("path") or "")
                tags = _display_tags(it)
                is_root = bool(it.get("is_root"))
                rating_val = str(it.get("rating") or it.get("mpaa") or "")
                it_norm_tags = {_norm_tag(x) for x in (it.get("tags") or []) if _norm_tag(x)}

                is_hit = False
                keys_for_type: set[str] = set()
                if c in (FILLER_BUMPER, FILLER_PTVL_BUMPER):
                    if c_norm and (
                        c_norm in it_norm_tags
                        or any(SequenceMatcher(None, c_norm, t).ratio() >= 0.82 for t in it_norm_tags)
                    ):
                        is_hit = True
                        keys_for_type = {c_norm}
                elif c == FILLER_KODI_BUMPER:
                    k_keys = {_norm_tag(kodi_ver), _norm_tag(f"kodi {kodi_ver}")}
                    if k_keys & it_norm_tags:
                        is_hit = True
                        keys_for_type = k_keys
                elif c == FILLER_RATING:
                    if rating_keys:
                        low_name = (" ".join(str(x) for x in (it.get("tags") or ())) + " " + os.path.basename(path) + " " + title).lower()
                        if (rating_keys & it_norm_tags) or any(
                            (norm_m == code or any(norm_m.endswith(a) for a in aliases)) and any(a in low_name for a in aliases)
                            for code, aliases in _RATING_KEYWORDS.items()
                        ):
                            is_hit = True
                            keys_for_type = rating_keys
                elif c == FILLER_CODEC:
                    if codec_set and (codec_set & it_norm_tags):
                        is_hit = True
                        keys_for_type = codec_set
                else:
                    allowed = True
                    if max_lvl > 0:
                        clvl = _rating_level(rating_val)
                        if clvl > max_lvl:
                            allowed = False
                    if allowed and c == FILLER_TRAILER and genre_parts:
                        c_genres_chk = [str(x).lower() for x in (it.get("genres") or ([it["genre"]] if it.get("genre") else []))]
                        if c_genres_chk and not any(any(gp in cg for cg in c_genres_chk) for gp in genre_parts):
                            allowed = False
                    if allowed and c == FILLER_TRAILER and get_setting_bool("Trailers_Coming_Soon", False):
                        if not _is_coming_soon_trailer(it):
                            allowed = False
                    if allowed and c == FILLER_TRAILER and get_setting_bool("Trailers_Upcoming_Only", False):
                        up_set = upcoming_titles or set()
                        up_match = bool(up_set and _filler_base_key(it) in up_set)
                        if up_match:
                            is_hit = True
                            keys_for_type = match_keys
                        elif not get_setting_bool("Trailers_Allow_Search", False):
                            allowed = False
                    if allowed and not is_hit:
                        c_genres = [str(x).lower() for x in (it.get("genres") or ([it["genre"]] if it.get("genre") else []))]
                        c_studios = [str(x).lower() for x in (it.get("studios") or [])]
                        c_net = str(it.get("network") or "").lower()
                        c_tags = [str(x).lower() for x in (it.get("tags") or [])]
                        if (
                            (c_low and (c_low in c_tags or c_low in c_net or (c_norm and c_norm in it_norm_tags)))
                            or any(gp in c_tags or gp in c_net for gp in group_parts)
                            or any(any(gp in cg for cg in c_genres) or any(gp in ct for ct in c_tags) for gp in genre_parts)
                            or (s_low and (any(s_low in cs for cs in c_studios) or s_low in c_net or s_low in c_tags))
                        ):
                            is_hit = True
                            keys_for_type = match_keys

                if not is_hit and not ((include_all or apply_chance) and (is_root or (c == FILLER_COMMERCIAL and _item_source_key(it) == "ispot")) and (not tags or _item_source_key(it) == "ispot") and allow_cat_root):
                    continue
                if q_low:
                    if not (
                        q_low in title.lower()
                        or q_low in path.lower()
                        or any(q_low in t.lower() for t in tags)
                        or q_low in rating_val.lower()
                    ):
                        continue

                raw_src = str(it.get("source") or "").strip().lower()
                if raw_src:
                    src_label = {"kodi": "Kodi", "trailerdb": "TrailerDB", "ispot": "iSpot", "avid": "AVID"}.get(raw_src, raw_src)
                elif "resource." in path:
                    src_label = "Resource"
                elif path.startswith(("http://", "https://", "plugin://")):
                    src_label = "Remote"
                else:
                    src_label = "Folder"

                disp_tags = [t for t in tags if t != rating_val] if rating_val else tags
                matched_tags = [
                    str(t)
                    for t in disp_tags
                    if any(
                        k == _norm_tag(t) or (len(k) >= 2 and (k in _norm_tag(t) or _norm_tag(t) in k))
                        for k in keys_for_type
                    )
                ]
                entry = {
                    "category": c,
                    "title": title,
                    "path": path,
                    "source": src_label,
                    "duration": int(it.get("duration") or 0),
                    "tags": disp_tags,
                    "matched_tags": matched_tags,
                    "is_root": is_root,
                    "rating": rating_val,
                }
                if is_hit:
                    matched_exact.append(entry)
                else:
                    matched_root.append(entry)

        matched = matched_exact + matched_root
        return {
            "counts": self.counts(),
            "root_counts": {k: len(v) for k, v in self._root_pools.items()},
            "remote_counts": dict(self._remote_source_counts),
            "remote_health": self.remote_health(),
            "total": sum(len(v) for v in self._pools.values()),
            "matched_total": len(matched),
            "offset": off,
            "filler_root": filler_root,
            "channel": ch_name,
            "sample_title": str(p.get("title") or ""),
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

    def load_cached_remote_fillers(self, max_age_sec: int = 86400) -> dict[str, int]:
        """Load cached iSpot.tv, TrailerDB.org, and AVID.wiki fillers from SQLite into the live pool."""
        counts = {"ispot": 0, "trailerdb_trailers": 0, "trailerdb_extras": 0, "avid": 0}
        if self._db is None or not (hasattr(self._db, "get_meta")):
            return counts
        now_ts = int(time.time())
        if get_setting_bool("Include_Bumpers_AVID", False):
            try:
                raw_av = self._db.get_meta("avid_bumpers_cache", "")
                if raw_av:
                    obj = json.loads(raw_av)
                    items = obj.get("items") if isinstance(obj, dict) else None
                    if isinstance(items, list) and (max_age_sec <= 0 or (now_ts - int(obj.get("fetched_at") or 0)) < max_age_sec):
                        for it in items:
                            if isinstance(it, dict):
                                it.setdefault("source", "avid")
                        self.add_items(FILLER_BUMPER, items, persist=False)
                        counts["avid"] = len(items)
                        self._remote_health["avid"] = {"enabled": True, "count": len(items), "last_fetched": int(obj.get("fetched_at") or 0), "status": "ok"}
            except Exception:
                pass
        if get_setting_bool("Include_Adverts_iSpot", False):
            try:
                raw_cache = self._db.get_meta("ispot_adverts_cache", "")
                if raw_cache:
                    obj = json.loads(raw_cache)
                    items = obj.get("items") if isinstance(obj, dict) else None
                    if isinstance(items, list) and (max_age_sec <= 0 or (now_ts - int(obj.get("fetched_at") or 0)) < max_age_sec):
                        for it in items:
                            if isinstance(it, dict):
                                it.setdefault("source", "ispot")
                        comm_items, tr_items = _split_ispot_items(items)
                        if comm_items:
                            self.add_items(FILLER_COMMERCIAL, comm_items, persist=False)
                        if tr_items:
                            self.add_items(FILLER_TRAILER, tr_items, persist=False)
                        counts["ispot"] = len(comm_items) + len(tr_items)
                        self._remote_health["ispot"] = {"enabled": True, "count": counts["ispot"], "last_fetched": int(obj.get("fetched_at") or 0), "status": "ok"}
            except Exception:
                pass
        if get_setting_bool("Include_Trailers_TrailerDB", False):
            try:
                raw_tdb = self._db.get_meta("trailerdb_cache", "")
                if raw_tdb:
                    obj = json.loads(raw_tdb)
                    if isinstance(obj, dict) and (max_age_sec <= 0 or (now_ts - int(obj.get("fetched_at") or 0)) < max_age_sec):
                        trs = list(obj.get("trailers") or [])
                        exs = list(obj.get("extras") or [])
                        for it in trs + exs:
                            if isinstance(it, dict):
                                it.setdefault("source", "trailerdb")
                        if trs:
                            self.add_items(FILLER_TRAILER, trs, persist=False)
                            counts["trailerdb_trailers"] = len(trs)
                        if exs and get_setting_bool("Include_TrailerDB_Clips_As_Adverts", False):
                            self.add_items(FILLER_COMMERCIAL, exs, persist=False)
                            counts["trailerdb_extras"] = len(exs)
                        self._remote_health["trailerdb"] = {"enabled": True, "count": counts["trailerdb_trailers"] + counts["trailerdb_extras"], "last_fetched": int(obj.get("fetched_at") or 0), "status": "ok"}
            except Exception:
                pass
        self._remote_source_counts.update(counts)
        return counts

    def populate_from_kodi(self, force: bool = False) -> dict[str, int]:
        """Discover fillers from DB trailer catalog, user folders, resource addons, and Kodi movies."""
        cached_dur: dict[str, int] = {}
        if self._db is not None:
            try:
                cached_tr = self._db.list_trailers()
                if cached_tr:
                    self.add_items(FILLER_TRAILER, cached_tr, persist=False)
                    for ct in cached_tr:
                        cp = str(ct.get("path") or "")
                        cd = int(ct.get("duration") or 0)
                        if cp and cd > 0:
                            cached_dur[cp] = cd
            except Exception:
                pass
        if os.path.exists("/system/build.prop"):
            try:
                import xbmc  # type: ignore

                if xbmc.Player().isPlayingVideo():
                    return {}
            except Exception:
                pass
        filler_root = get_filler_root()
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

        # 1. Local / User filler directories (with 6h SQLite scan cache unless forced)
        cache_key = f"filler_scan_cache:{filler_root}"
        used_local_cache = False
        if not force and self._db is not None and hasattr(self._db, "get_meta"):
            try:
                raw_sc = self._db.get_meta(cache_key, "")
                if raw_sc:
                    sc_obj = json.loads(raw_sc)
                    if isinstance(sc_obj, dict) and (int(time.time()) - int(sc_obj.get("scanned_at") or 0)) < 21600:
                        for ftype, fitems in (sc_obj.get("by_type") or {}).items():
                            if isinstance(fitems, list) and fitems:
                                self.add_items(ftype, fitems, persist=False)
                        used_local_cache = True
            except Exception:
                pass
        if not used_local_cache:
            scanned_by_type: dict[str, list[dict[str, Any]]] = {}
            for ftype, fdir in folder_map.items():
                found = _scan_filler_dir(fdir, 30 if ftype != FILLER_TRAILER else 120)
                if found:
                    self.add_items(ftype, found)
                    scanned_by_type[ftype] = found
            if self._db is not None and hasattr(self._db, "set_meta"):
                try:
                    self._db.set_meta(cache_key, json.dumps({"scanned_at": int(time.time()), "by_type": scanned_by_type}))
                except Exception:
                    pass

        # 1B. Curated shared custom filler lists (special:// & non-local URLs)
        self.load_custom_fillers()

        if not IN_KODI:
            return self.counts()

        # 2. Installed Kodi video resource addons
        inc_ptvl_bumpers = get_setting_bool("Include_PTVL_Bumpers", True)
        inc_kodi_bumpers = get_setting_bool("Include_Kodi_Bumpers", True)
        addon_groups = [
            (FILLER_BUMPER, _split_addon_list(get_setting("Resource_Bumpers", ""), _DEFAULT_BUMPER_ADDONS), 15),
            *([(FILLER_PTVL_BUMPER, ["resource.videos.bumpers.pseudotv"], 15)] if inc_ptvl_bumpers else []),
            *([(FILLER_KODI_BUMPER, ["resource.videos.bumpers.kodi"], 15)] if inc_kodi_bumpers else []),
            (FILLER_RATING, _split_addon_list(get_setting("Resource_Ratings", ""), _DEFAULT_RATING_ADDONS), 12),
            (FILLER_CODEC, _split_addon_list(get_setting("Resource_Codecs", ""), ()), 12),
            (FILLER_COMMERCIAL, _split_addon_list(get_setting("Resource_Adverts", ""), _DEFAULT_ADVERT_ADDONS), 30),
            (FILLER_TRAILER, _split_addon_list(get_setting("Resource_Trailers", ""), ()), 120),
        ]
        seen_addon_scans: set[tuple[str, str]] = set()
        for ftype, addon_ids, default_dur in addon_groups:
            for aid in addon_ids:
                if aid == "resource.videos.bumpers.kodi" and not inc_kodi_bumpers:
                    continue
                if aid == "resource.videos.bumpers.pseudotv" and not inc_ptvl_bumpers:
                    continue
                if ftype == FILLER_BUMPER and aid == "resource.videos.bumpers.kodi":
                    target_type = FILLER_KODI_BUMPER
                elif ftype == FILLER_BUMPER and aid == "resource.videos.bumpers.pseudotv":
                    target_type = FILLER_PTVL_BUMPER
                else:
                    target_type = ftype
                if (target_type, aid) in seen_addon_scans:
                    continue
                seen_addon_scans.add((target_type, aid))
                v_root = f"special://home/addons/{aid}/resources"
                res_dir = translate_path(v_root)
                found = _scan_filler_dir(res_dir, default_dur, virtual_root=v_root)
                if found:
                    self.add_items(target_type, found)

        # 3. Kodi library movie trailers (full paginated catalog with genre, studio, network, mpaa, resolution)
        if get_setting_bool("Include_Trailers_KODI", False):
            chunk = 500
            start = 0
            while True:
                if IN_KODI and get_monitor().abortRequested():
                    break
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
                probe_local = get_setting_int("Duration_Type", 1) == 1
                for m in movies:
                    tr = m.get("trailer")
                    if tr:
                        art = m.get("art") or {}
                        genres = [str(g) for g in (m.get("genre") or []) if g]
                        studios = [str(s) for s in (m.get("studio") or []) if s]
                        low_tr = tr.lower()
                        parsed_dur = cached_dur.get(tr, 0)
                        if (
                            parsed_dur <= 0
                            and probe_local
                            and "youtube" not in low_tr
                            and "youtu.be" not in low_tr
                            and not low_tr.startswith("plugin://")
                        ):
                            parsed_dur = parse_media_duration(tr)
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
                                "source": "kodi",
                            }
                        )
                if chunk_trailers:
                    self.add_items(FILLER_TRAILER, chunk_trailers, persist=True)
                total_movies = int((res.get("limits") or {}).get("total") or 0)
                start += len(movies)
                if len(movies) < chunk or (total_movies > 0 and start >= total_movies):
                    break

        # 4 & 5. Optional iSpot.tv & TrailerDB.org remote fillers (cached 24h in SQLite)
        self.ensure_remote_sources()

        for pool_key in (FILLER_TRAILER, FILLER_COMMERCIAL):
            if len(self._pools.get(pool_key, [])) > 1:
                random.shuffle(self._pools[pool_key])
            if len(self._root_pools.get(pool_key, [])) > 1:
                random.shuffle(self._root_pools[pool_key])

        counts = self.counts()
        if any(counts.values()):
            log(f"FillerPool populated: {counts}", -1)
        return counts

    def ensure_remote_sources(
        self,
        background_refresh: bool = True,
        channel_names: list[str] | tuple[str, ...] = (),
    ) -> dict[str, int]:
        """Load cached or live iSpot.tv, TrailerDB.org & AVID.wiki fillers; refresh expired caches in background."""
        cached_remote = self.load_cached_remote_fillers(max_age_sec=86400)
        inc_ispot = get_setting_bool("Include_Adverts_iSpot", False)
        inc_tdb = get_setting_bool("Include_Trailers_TrailerDB", False)
        inc_avid = get_setting_bool("Include_Bumpers_AVID", False)
        need_ispot = inc_ispot and self._remote_source_counts.get("ispot", 0) == 0 and cached_remote["ispot"] == 0
        need_tdb = inc_tdb and self._remote_source_counts.get("trailerdb_trailers", 0) == 0 and cached_remote["trailerdb_trailers"] == 0
        need_avid = inc_avid and self._remote_source_counts.get("avid", 0) == 0 and cached_remote["avid"] == 0

        if (need_ispot or need_tdb or need_avid) and background_refresh:
            stale = self.load_cached_remote_fillers(max_age_sec=0)
            if (
                (not need_ispot or stale["ispot"] > 0)
                and (not need_tdb or stale["trailerdb_trailers"] > 0)
                and (not need_avid or stale["avid"] > 0)
            ):
                if not getattr(self, "_bg_remote_refresh", False):
                    self._bg_remote_refresh = True
                    import threading as _th

                    def _bg_fetch() -> None:
                        try:
                            self.ensure_remote_sources(background_refresh=False, channel_names=channel_names)
                        finally:
                            self._bg_remote_refresh = False

                    _th.Thread(target=_bg_fetch, daemon=True).start()
                return dict(self._remote_source_counts)

        if need_avid or (not background_refresh and inc_avid):
            avid_items = fetch_avid_bumpers(page_names=channel_names, max_pages=24)
            if avid_items:
                if self._db is not None and hasattr(self._db, "set_meta"):
                    try:
                        self._db.set_meta("avid_bumpers_cache", json.dumps({"fetched_at": int(time.time()), "items": avid_items}))
                    except Exception:
                        pass
                self.add_items(FILLER_BUMPER, avid_items, persist=False)
                self._remote_source_counts["avid"] = len(avid_items)
                self._remote_health["avid"] = {"enabled": True, "count": len(avid_items), "last_fetched": int(time.time()), "status": "ok"}
            else:
                self._remote_health["avid"] = {"enabled": True, "count": self._remote_source_counts.get("avid", 0), "last_fetched": int(time.time()), "status": "empty"}

        if need_ispot or (not background_refresh and inc_ispot):
            ispot_ads = fetch_ispot_adverts(max_ads=24)
            if ispot_ads:
                if self._db is not None and hasattr(self._db, "set_meta"):
                    try:
                        self._db.set_meta("ispot_adverts_cache", json.dumps({"fetched_at": int(time.time()), "items": ispot_ads}))
                    except Exception:
                        pass
                comm_items, tr_items = _split_ispot_items(ispot_ads)
                if comm_items:
                    self.add_items(FILLER_COMMERCIAL, comm_items, persist=False)
                if tr_items:
                    self.add_items(FILLER_TRAILER, tr_items, persist=False)
                self._remote_source_counts["ispot"] = len(comm_items) + len(tr_items)
                self._remote_health["ispot"] = {"enabled": True, "count": self._remote_source_counts["ispot"], "last_fetched": int(time.time()), "status": "ok"}
            else:
                self._remote_health["ispot"] = {"enabled": True, "count": self._remote_source_counts.get("ispot", 0), "last_fetched": int(time.time()), "status": "empty"}

        if need_tdb or (not background_refresh and inc_tdb):
            tdb_trailers, tdb_extras = fetch_trailerdb_media(
                max_movies=40, coming_soon=get_setting_bool("Trailers_Coming_Soon", False)
            )
            if tdb_trailers or tdb_extras:
                if self._db is not None and hasattr(self._db, "set_meta"):
                    try:
                        self._db.set_meta(
                            "trailerdb_cache",
                            json.dumps({"fetched_at": int(time.time()), "trailers": tdb_trailers, "extras": tdb_extras}),
                        )
                    except Exception:
                        pass
                if tdb_trailers:
                    self.add_items(FILLER_TRAILER, tdb_trailers, persist=False)
                    self._remote_source_counts["trailerdb_trailers"] = len(tdb_trailers)
                if tdb_extras and get_setting_bool("Include_TrailerDB_Clips_As_Adverts", False):
                    self.add_items(FILLER_COMMERCIAL, tdb_extras, persist=False)
                    self._remote_source_counts["trailerdb_extras"] = len(tdb_extras)
                tdb_cnt = self._remote_source_counts.get("trailerdb_trailers", 0) + self._remote_source_counts.get("trailerdb_extras", 0)
                self._remote_health["trailerdb"] = {"enabled": True, "count": tdb_cnt, "last_fetched": int(time.time()), "status": "ok"}
            else:
                tdb_cnt = self._remote_source_counts.get("trailerdb_trailers", 0) + self._remote_source_counts.get("trailerdb_extras", 0)
                self._remote_health["trailerdb"] = {"enabled": True, "count": tdb_cnt, "last_fetched": int(time.time()), "status": "empty"}
        return dict(self._remote_source_counts)

    def prune_disabled_sources(self) -> None:
        """Remove cached/in-memory items belonging to filler sources currently disabled in settings."""
        inc_kodi = get_setting_bool("Include_Trailers_KODI", True)
        inc_ispot = get_setting_bool("Include_Adverts_iSpot", False)
        inc_ispot_tr = get_setting_bool("Include_iSpot_Trailers_As_Trailers", False)
        inc_tdb = get_setting_bool("Include_Trailers_TrailerDB", False)
        inc_tdb_ads = get_setting_bool("Include_TrailerDB_Clips_As_Adverts", False)
        inc_avid = get_setting_bool("Include_Bumpers_AVID", False)

        def _keep(ftype: str, it: dict[str, Any]) -> bool:
            src = _item_source_key(it)
            if src == "avid":
                return inc_avid
            if src == "kodi":
                return inc_kodi
            if src == "ispot":
                if not inc_ispot:
                    return False
                if ftype == FILLER_TRAILER:
                    return inc_ispot_tr
                return True
            if src == "trailerdb":
                if not inc_tdb:
                    return False
                if ftype == FILLER_COMMERCIAL:
                    return inc_tdb_ads
                return True
            return True

        for ftype in (FILLER_BUMPER, FILLER_TRAILER, FILLER_COMMERCIAL):
            bucket = self._pools.get(ftype) or []
            kept = [it for it in bucket if _keep(ftype, it)]
            if len(kept) != len(bucket):
                self._pools[ftype] = kept
                self._root_pools[ftype] = [it for it in kept if it.get("is_root") or (not it.get("tags") and not it.get("studios") and not it.get("network"))]
                tindex: dict[str, list[dict[str, Any]]] = {}
                for it in kept:
                    for tag in _extract_item_tags(it):
                        tindex.setdefault(tag, []).append(it)
                self._tag_index[ftype] = tindex
        if not inc_avid:
            self._remote_source_counts["avid"] = 0
        if not inc_ispot:
            self._remote_source_counts["ispot"] = 0
        if not inc_tdb:
            self._remote_source_counts["trailerdb_trailers"] = 0
            self._remote_source_counts["trailerdb_extras"] = 0
        elif not inc_tdb_ads:
            self._remote_source_counts["trailerdb_extras"] = 0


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
        if get_setting_bool("Include_PTVL_Bumpers", True):
            modes.append(FILLER_PTVL_BUMPER)
        if get_setting_bool("Include_Kodi_Bumpers", True):
            modes.append(FILLER_KODI_BUMPER)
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
    allowed_sources: list[str] | tuple[str, ...] | set[str] | None = None,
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
            mid_kinds = [FILLER_COMMERCIAL, FILLER_TRAILER, FILLER_BUMPER]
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
                    allowed_sources=allowed_sources,
                )
                if filler:
                    segments.append(filler)
                    break
    return segments or [prog]


def _display_tags(it: dict[str, Any]) -> list[str]:
    """Collect deduplicated human-readable folder/metadata tags for UI display & matching."""
    out: list[str] = []
    for src_val in (
        *(it.get("tags") or []),
        *(it.get("genres") or []),
        it.get("genre") or "",
        *(it.get("studios") or []),
        it.get("network") or "",
        it.get("mpaa") or "",
        it.get("rating") or "",
        it.get("resolution") or "",
        str(it.get("year")) if int(it.get("year") or 0) > 0 else "",
    ):
        sv = str(src_val).strip()
        if sv and sv not in ("Intermission", "Trailer") and sv not in out:
            out.append(sv)
    return out


def preview_channel_match(
    pool: FillerPool | None,
    ch: Any,
    sample_prog: dict[str, Any] | None = None,
    apply_chance: bool = False,
    upcoming_titles: set[str] | None = None,
) -> dict[str, Any]:
    """Return a non-destructive preview of which filler clips match a channel's tags/rules."""
    if pool is None or ch is None:
        return {"ok": False, "matches": {}}
    rules = dict(getattr(ch, "rules", None) or {})
    ch_name = str(getattr(ch, "name", "") or "")
    groups = list(getattr(ch, "groups", None) or [])
    p = sample_prog or {}
    p_meta = p.get("meta") or {}
    genres = list(rules.get("include_genres") or []) or groups
    genre = str(p.get("genre") or p_meta.get("genre") or ", ".join(str(g) for g in genres if g))
    rating_max = str(rules.get("rating_max") or "")
    allowed_sources = rules.get("filler_sources") or ()
    mpaa = str(p_meta.get("mpaa") or rating_max)
    studio = str(p_meta.get("studio") or (rules.get("include_studios") or [""])[0] or "")
    p_codecs = [str(p_meta.get("audio_codec") or ""), str(p_meta.get("video_codec") or "")]
    p_res = str(p_meta.get("resolution") or "")
    p_year = int(p_meta.get("year") or 0)
    if p_year <= 0 and (rules.get("year_min") or rules.get("year_max")):
        ymin = int(rules.get("year_min") or rules.get("year_max") or 0)
        ymax = int(rules.get("year_max") or rules.get("year_min") or 0)
        p_year = (ymin + ymax) // 2 if (ymin and ymax) else (ymin or ymax)
    rng = random.Random(42)
    match_keys = {_norm_tag(x) for x in [ch_name, *groups, *genre.replace("/", ",").split(","), studio, mpaa, *p_codecs, p_res, *_era_tokens(p_year, ch_name)] if str(x or "").strip()}
    for c_raw in [*p_codecs, p_res]:
        cn = _norm_tag(c_raw)
        for al in _CODEC_ALIASES.get(cn, ()):
            match_keys.add(_norm_tag(al))
    kodi_ver = _get_kodi_major_build()
    fplan = describe_filler_plan(str(getattr(ch, "filler_mode", "") or ""), rules) if apply_chance else None
    matches: dict[str, dict[str, Any] | None] = {}
    reasons: dict[str, str] = {}
    for ftype in (
        FILLER_BUMPER,
        FILLER_PTVL_BUMPER,
        FILLER_KODI_BUMPER,
        FILLER_RATING,
        FILLER_CODEC,
        FILLER_COMMERCIAL,
        FILLER_TRAILER,
    ):
        if ftype == FILLER_RATING and get_setting_bool("Ratings_Movies_Only", True) and p and not _is_movie_programme(p):
            matches[ftype] = None
            reasons[ftype] = "ratings_movies_only"
            continue
        if ftype == FILLER_CODEC and get_setting_bool("Codecs_Movies_Only", True) and p and not _is_movie_programme(p):
            matches[ftype] = None
            reasons[ftype] = "codecs_movies_only"
            continue
        if fplan is not None:
            rc = int(fplan["post_chance"] if ftype in (FILLER_TRAILER, FILLER_COMMERCIAL) else fplan["pre_chance"])
            pick_rng = random.Random()
        else:
            rc = 0 if ftype in (FILLER_TRAILER, FILLER_COMMERCIAL) else 100
            pick_rng = rng
        hit = pool.pick(
            ftype,
            pick_rng,
            mpaa=mpaa,
            genre=genre,
            studio=studio,
            codecs=p_codecs,
            channel_name=ch_name,
            groups=groups,
            resolution=p_res,
            year=p_year,
            root_chance=rc,
            rating_max=rating_max,
            allowed_sources=allowed_sources,
            upcoming_titles=upcoming_titles if ftype == FILLER_TRAILER else None,
        )
        if hit:
            h_tags = _display_tags(hit)
            for extra_k in (hit.get("rating"), hit.get("mpaa"), hit.get("network"), hit.get("resolution"), hit.get("year")):
                rs = str(extra_k or "").strip()
                if rs and rs not in h_tags:
                    h_tags.append(rs)
            norm_m = mpaa.lower().replace("rated ", "").replace("us:", "").strip()
            norm_rmax = rating_max.lower().replace("rated ", "").replace("us:", "").strip()
            if ftype in (FILLER_BUMPER, FILLER_PTVL_BUMPER):
                keys_for_type = ({_norm_tag(ch_name)} if ch_name.strip() else set()) | {_norm_tag(et) for et in _era_tokens(p_year, ch_name) if et}
            elif ftype == FILLER_KODI_BUMPER:
                keys_for_type = {_norm_tag(kodi_ver), _norm_tag(f"kodi {kodi_ver}")}
            elif ftype == FILLER_RATING:
                keys_for_type = {k for k in (_norm_tag(mpaa), _norm_tag(norm_m)) if k}
                for code, aliases in _RATING_KEYWORDS.items():
                    if norm_m == code or any(norm_m.endswith(a) for a in aliases):
                        keys_for_type.add(_norm_tag(code))
                        for a in aliases:
                            keys_for_type.add(_norm_tag(a))
            elif ftype == FILLER_CODEC:
                keys_for_type = {_norm_tag(x) for x in [*p_codecs, p_res] if str(x or "").strip()}
                for c_raw in [*p_codecs, p_res]:
                    for al in _CODEC_ALIASES.get(_norm_tag(c_raw), ()):
                        keys_for_type.add(_norm_tag(al))
            else:
                keys_for_type = set(match_keys)
                for extra_m in (norm_m, norm_rmax, str(p_year) if p_year > 0 else ""):
                    nk = _norm_tag(extra_m)
                    if nk:
                        keys_for_type.add(nk)
            matched_tags = [
                str(t)
                for t in h_tags
                if any(
                    k == _norm_tag(t) or (len(k) >= 2 and (k in _norm_tag(t) or _norm_tag(t) in k))
                    for k in keys_for_type
                )
            ]
            raw_src = str(hit.get("source") or "").strip().lower()
            raw_path = str(hit.get("path") or "")
            if raw_src:
                src_label = {"kodi": "Kodi", "trailerdb": "TrailerDB", "ispot": "iSpot", "avid": "AVID"}.get(raw_src, raw_src)
            elif "resource." in raw_path:
                src_label = "Resource"
            elif raw_path.startswith(("http://", "https://", "plugin://")):
                src_label = "Remote"
            else:
                src_label = "Folder"
            matches[ftype] = {
                "title": hit.get("title") or "",
                "path": raw_path,
                "source": src_label,
                "tags": h_tags,
                "matched_tags": matched_tags,
                "is_root": bool(hit.get("is_root")),
                "duration": int(hit.get("duration") or 0),
            }
        else:
            matches[ftype] = None
            if not pool._pools.get(ftype):
                reasons[ftype] = "empty_pool"
            elif rc == 0 and ftype in (FILLER_KODI_BUMPER, FILLER_PTVL_BUMPER):
                reasons[ftype] = "root_chance_0"
            else:
                reasons[ftype] = "no_rule_or_tag_match"
    return {
        "ok": True,
        "channel": ch_name,
        "sample_title": str(p.get("title") or ""),
        "sample": {
            "title": str(p.get("title") or ""),
            "genre": genre,
            "mpaa": mpaa,
            "studio": studio,
            "resolution": p_res,
            "year": p_year,
            "codecs": [c for c in p_codecs if c],
        },
        "matches": matches,
        "reasons": reasons,
    }


def describe_filler_plan(channel_filler_mode: str = "", rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return effective filler types, chances, and triggers for Channel Studio preview (no disk scan)."""
    r = rules or {}
    eff = resolve_effective_filler_mode(channel_filler_mode)
    modes = {m.strip().lower() for m in eff.split(",") if m.strip()}
    pre_types = [t for t in ("bumper", "ptvl_bumper", "kodi_bumper", "rating", "codec", "preroll") if t in modes]
    post_types = [t for t in ("commercial", "trailer", "postroll") if t in modes]
    raw_pre = r.get("pre_chance")
    raw_post = r.get("post_chance")
    pre_chance = max(0, min(100, int(raw_pre))) if raw_pre not in (None, "") else (get_setting_int("Random_Pre_Chance", 100) or 100)
    post_chance = max(0, min(100, int(raw_post))) if raw_post not in (None, "") else (get_setting_int("Random_Post_Chance", 100) or 100)
    if not get_setting_bool("Enable_Fillers", False) and not channel_filler_mode:
        pre_types, post_types = [], []
    mid_on = bool(r.get("commercial_break")) if r.get("commercial_break") is not None else get_setting_bool("Enable_Midroll", False)
    mid_min = max(4, int(r.get("commercial_break_min") or get_setting_int("Midroll_Min_Minutes", 45) or 45))
    raw_pc = r.get("post_count")
    post_count = max(0, min(10, int(raw_pc))) if raw_pc not in (None, "") else max(0, min(10, get_setting_int("Enable_Postroll", 0)))
    if post_count == 0 and post_types:
        post_count = 1
    raw_max_sec = r.get("post_max_sec")
    post_max_sec = max(0, int(raw_max_sec)) if raw_max_sec not in (None, "") else max(0, get_setting_int("Max_Postroll_Seconds", 0))
    return {
        "effective_mode": eff,
        "pre_types": pre_types,
        "post_types": post_types,
        "pre_chance": pre_chance,
        "post_chance": post_chance,
        "post_count": post_count,
        "post_max_sec": post_max_sec,
        "midroll_enabled": bool(mid_on),
        "midroll_min": mid_min,
        "grid_align_min": max(0, int(r.get("grid_align_min") or 0)),
        "filler_sources": [str(s).strip().lower() for s in (r.get("filler_sources") or ()) if str(s).strip()],
    }


def preview_fillers_for_programme(
    pool: FillerPool | None,
    prog: dict[str, Any],
    filler_mode: str = "",
    rules: dict[str, Any] | None = None,
    channel_name: str = "",
    groups: list[str] | tuple[str, ...] = (),
    seed: int = 42,
) -> dict[str, list[dict[str, Any]]] | None:
    """Pick cached pre/post fillers for one preview programme without disk scanning."""
    if pool is None or not pool.has_any():
        return None
    r = rules or {}
    fplan = describe_filler_plan(filler_mode, r)
    rng = random.Random(seed)
    p_meta = prog.get("meta") or {}
    mpaa = str(p_meta.get("mpaa", ""))
    p_genre = str(prog.get("genre") or p_meta.get("genre") or "")
    p_studio = str(p_meta.get("studio") or "")
    p_codecs = [str(p_meta.get("audio_codec") or ""), str(p_meta.get("video_codec") or "")]
    p_res = str(p_meta.get("resolution") or "")
    p_year = int(p_meta.get("year") or 0)
    rating_max = str(r.get("rating_max") or "")
    allowed_sources = r.get("filler_sources") or ()

    def _fmt(ftype: str, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": ftype,
            "title": str(item.get("title") or os.path.basename(str(item.get("path") or "")) or ftype),
            "duration": int(item.get("duration") or 0),
            "tags": _display_tags(item)[:3],
        }

    pre_list: list[dict[str, Any]] = []
    for pre in fplan["pre_types"]:
        if pre == FILLER_RATING and get_setting_bool("Ratings_Movies_Only", True) and not _is_movie_programme(prog):
            continue
        if pre == FILLER_CODEC and get_setting_bool("Codecs_Movies_Only", True) and not _is_movie_programme(prog):
            continue
        hit = pool.pick(
            pre,
            rng,
            mpaa=mpaa,
            genre=p_genre,
            studio=p_studio,
            codecs=p_codecs,
            channel_name=channel_name,
            groups=groups,
            resolution=p_res,
            year=p_year,
            root_chance=fplan["pre_chance"],
            rating_max=rating_max,
            allowed_sources=allowed_sources,
        )
        if hit:
            pre_list.append(_fmt(pre, hit))

    post_list: list[dict[str, Any]] = []
    post_kinds = list(fplan["post_types"])
    post_count = int(fplan["post_count"] or 0)
    if post_kinds and post_count > 0:
        seen_paths: set[str] = set()
        rng.shuffle(post_kinds)
        for post in post_kinds:
            if len(post_list) >= post_count:
                break
            hit = pool.pick(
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
                rating_max=rating_max,
                allowed_sources=allowed_sources,
            )
            if hit and str(hit.get("path") or "") not in seen_paths:
                seen_paths.add(str(hit.get("path") or ""))
                post_list.append(_fmt(post, hit))
        attempts = 0
        while len(post_list) < post_count and attempts < post_count * 2:
            attempts += 1
            post = rng.choice(post_kinds)
            hit = pool.pick(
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
                root_chance=fplan["post_chance"],
                root_only=True,
                rating_max=rating_max,
                allowed_sources=allowed_sources,
            )
            if hit and str(hit.get("path") or "") not in seen_paths:
                seen_paths.add(str(hit.get("path") or ""))
                post_list.append(_fmt(post, hit))

    mid_hit: dict[str, Any] | None = None
    if fplan["midroll_enabled"]:
        for mkind in (FILLER_COMMERCIAL, FILLER_TRAILER, FILLER_BUMPER):
            m_cand = pool.pick(
                mkind,
                rng,
                mpaa=mpaa,
                genre=p_genre,
                studio=p_studio,
                codecs=p_codecs,
                channel_name=channel_name,
                groups=groups,
                resolution=p_res,
                year=p_year,
                root_chance=fplan["post_chance"],
                rating_max=rating_max,
                allowed_sources=allowed_sources,
            )
            if m_cand:
                mid_hit = _fmt(mkind, m_cand)
                break

    return {"pre": pre_list, "mid": mid_hit, "post": post_list}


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
    raw_pmax = rules.get("post_max_sec")
    post_max_sec = max(0, int(raw_pmax)) if raw_pmax not in (None, "") else max(0, get_setting_int("Max_Postroll_Seconds", 0))
    mid_min_secs = max(4, int(rules.get("commercial_break_min") or get_setting_int("Midroll_Min_Minutes", 45) or 45)) * 60
    out: list[dict[str, Any]] = []

    rating_max = str(rules.get("rating_max") or "")
    allowed_sources = rules.get("filler_sources") or ()
    recent_post_paths: list[str] = []
    recent_post_bases: list[str] = []
    for idx_prog, prog in enumerate(programmes):
        upcoming_titles = {_filler_base_key(p) for p in programmes[idx_prog + 1 :] if _filler_base_key(p)}
        p_meta = prog.get("meta") or {}
        mpaa = str(p_meta.get("mpaa", ""))
        p_genre = str(prog.get("genre") or p_meta.get("genre") or "")
        p_studio = str(p_meta.get("studio") or "")
        p_codecs = [str(p_meta.get("audio_codec") or ""), str(p_meta.get("video_codec") or "")]
        p_res = str(p_meta.get("resolution") or "")
        p_year = int(p_meta.get("year") or 0)
        if modes:
            for pre in (FILLER_PREROLL, FILLER_BUMPER, FILLER_PTVL_BUMPER, FILLER_KODI_BUMPER, FILLER_RATING, FILLER_CODEC):
                if pre in modes:
                    if pre == FILLER_RATING and get_setting_bool("Ratings_Movies_Only", True) and not _is_movie_programme(prog):
                        continue
                    if pre == FILLER_CODEC and get_setting_bool("Codecs_Movies_Only", True) and not _is_movie_programme(prog):
                        continue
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
                        year=p_year,
                        root_chance=pre_chance,
                        allowed_sources=allowed_sources,
                    )
                    if item:
                        out.append(item)

        if midroll_on:
            out.extend(_split_edl_midrolls(prog, pool, rng, mid_min_secs, channel_name=channel_name, groups=groups, post_chance=post_chance, allowed_sources=allowed_sources))
        else:
            out.append(prog)

        if modes and post_count > 0:
            post_kinds = [
                k for k in (FILLER_COMMERCIAL, FILLER_TRAILER, FILLER_POSTROLL)
                if k in modes
            ]
            if post_kinds:
                slot_posts: list[dict[str, Any]] = []
                slot_sec = 0
                seen_post_paths: set[str] = set()
                seen_post_bases: set[str] = set()
                # Pass 1: channel/content matches first (0% generic root)
                rng.shuffle(post_kinds)
                for post in post_kinds:
                    if len(slot_posts) >= post_count:
                        break
                    if post_max_sec > 0 and slot_posts and slot_sec >= post_max_sec:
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
                        rating_max=rating_max,
                        allowed_sources=allowed_sources,
                        exclude_paths=seen_post_paths | set(recent_post_paths),
                        exclude_bases=seen_post_bases | set(recent_post_bases),
                        upcoming_titles=upcoming_titles if post == FILLER_TRAILER else None,
                    )
                    if item and item.get("path") not in seen_post_paths:
                        dur_i = max(0, int(item.get("duration") or 0))
                        if post_max_sec > 0 and slot_posts and (slot_sec + dur_i) > post_max_sec:
                            continue
                        p_str = str(item.get("path") or "")
                        b_str = _filler_base_key(item)
                        seen_post_paths.add(p_str)
                        if b_str:
                            seen_post_bases.add(b_str)
                        slot_posts.append(item)
                        slot_sec += dur_i
                # Pass 2: fill remaining count with generic/root fallbacks gated by post_chance
                attempts = 0
                while len(slot_posts) < post_count and attempts < post_count * 2:
                    if post_max_sec > 0 and slot_posts and slot_sec >= post_max_sec:
                        break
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
                        rating_max=rating_max,
                        allowed_sources=allowed_sources,
                        exclude_paths=seen_post_paths | set(recent_post_paths),
                        exclude_bases=seen_post_bases | set(recent_post_bases),
                        upcoming_titles=upcoming_titles if post == FILLER_TRAILER else None,
                    )
                    if item and item.get("path") not in seen_post_paths:
                        dur_i = max(0, int(item.get("duration") or 0))
                        if post_max_sec > 0 and slot_posts and (slot_sec + dur_i) > post_max_sec:
                            continue
                        p_str = str(item.get("path") or "")
                        b_str = _filler_base_key(item)
                        seen_post_paths.add(p_str)
                        if b_str:
                            seen_post_bases.add(b_str)
                        slot_posts.append(item)
                        slot_sec += dur_i
                for sp in slot_posts:
                    p_str = str(sp.get("path") or "")
                    b_str = _filler_base_key(sp)
                    if p_str:
                        recent_post_paths.append(p_str)
                    if b_str:
                        recent_post_bases.append(b_str)
                recent_post_paths = recent_post_paths[-6:]
                recent_post_bases = recent_post_bases[-4:]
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
