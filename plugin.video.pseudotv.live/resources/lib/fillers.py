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
from typing import Any

from .constants import (
    FILLER_BUMPER,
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
    "g": ("g", "tv-g", "tv-y"),
    "pg": ("pg", "tv-pg", "tv-y7"),
    "pg-13": ("pg-13", "pg13", "tv-14"),
    "r": ("r", "tv-ma"),
    "nc-17": ("nc-17", "nc17"),
}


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


class FillerPool:
    """In-memory pool of filler items keyed by filler type, plus MPAA & trailer metadata lookup."""

    def __init__(self, db: Any = None) -> None:
        self._db = db
        self._pools: dict[str, list[dict[str, Any]]] = {
            FILLER_BUMPER: [],
            FILLER_COMMERCIAL: [],
            FILLER_TRAILER: [],
            FILLER_RATING: [],
            FILLER_PREROLL: [],
            FILLER_POSTROLL: [],
        }
        self._ratings_by_code: dict[str, list[dict[str, Any]]] = {}

    def set_db(self, db: Any) -> None:
        self._db = db

    def clear(self) -> None:
        for b in self._pools.values():
            b.clear()
        self._ratings_by_code.clear()

    def add_items(self, filler_type: str, items: list[dict[str, Any]], persist: bool = True) -> None:
        bucket = self._pools.setdefault(filler_type, [])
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
            if filler_type == FILLER_TRAILER:
                added_trailers.append(copy)
            elif filler_type == FILLER_RATING:
                low_name = (os.path.basename(copy["path"]) + " " + copy.get("title", "")).lower()
                for code, aliases in _RATING_KEYWORDS.items():
                    if any(a in low_name for a in aliases):
                        self._ratings_by_code.setdefault(code, []).append(copy)
        if persist and added_trailers and self._db is not None:
            try:
                self._db.save_trailers(added_trailers)
            except Exception:
                pass

    def pick(
        self,
        filler_type: str,
        rng: random.Random | None = None,
        mpaa: str = "",
        genre: str = "",
        studio: str = "",
        resolution: str = "",
        year: int = 0,
    ) -> dict[str, Any] | None:
        chooser = rng.choice if rng else random.choice
        if filler_type == FILLER_RATING and mpaa:
            norm_m = mpaa.lower().replace("rated ", "").strip()
            for code, aliases in _RATING_KEYWORDS.items():
                if norm_m == code or any(norm_m.endswith(a) for a in aliases):
                    matched = self._ratings_by_code.get(code)
                    if matched:
                        return dict(chooser(matched))
        bucket = self._pools.get(filler_type)
        if not bucket:
            return None
        if filler_type == FILLER_TRAILER and (genre or studio or mpaa or resolution or year):
            g_low = genre.strip().lower()
            s_low = studio.strip().lower()
            m_low = mpaa.strip().lower()
            r_low = resolution.strip().lower()
            target_yr = int(year or 0)
            scored: list[tuple[int, dict[str, Any]]] = []
            for cand in bucket:
                sc = 0
                c_genres = [str(x).lower() for x in (cand.get("genres") or ([cand["genre"]] if cand.get("genre") else []))]
                c_studios = [str(x).lower() for x in (cand.get("studios") or [])]
                c_net = str(cand.get("network") or "").lower()
                c_yr = int(cand.get("year") or 0)
                if g_low and any(g_low in cg for cg in c_genres):
                    sc += 3
                if s_low and (any(s_low in cs for cs in c_studios) or s_low in c_net):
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
        return dict(chooser(bucket))

    def counts(self) -> dict[str, int]:
        return {k: len(v) for k, v in self._pools.items()}

    def has_any(self) -> bool:
        return any(bool(v) for v in self._pools.values())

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
        video_exts = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".flv")
        for ftype, fdir in folder_map.items():
            if os.path.isdir(fdir):
                found: list[dict[str, Any]] = []
                for root, _dirs, files in os.walk(fdir):
                    for fn in files:
                        if fn.lower().endswith(video_exts):
                            found.append(
                                {
                                    "title": os.path.splitext(fn)[0],
                                    "path": os.path.join(root, fn),
                                    "duration": 30 if ftype != FILLER_TRAILER else 120,
                                    "genre": "Intermission",
                                }
                            )
                if found:
                    self.add_items(ftype, found)

        if not IN_KODI:
            return self.counts()

        # 2. Installed Kodi video resource addons
        addon_groups = [
            (FILLER_BUMPER, _split_addon_list(get_setting("Resource_Bumpers", ""), _DEFAULT_BUMPER_ADDONS), 15),
            (FILLER_RATING, _split_addon_list(get_setting("Resource_Ratings", ""), _DEFAULT_RATING_ADDONS), 12),
            (FILLER_COMMERCIAL, _split_addon_list(get_setting("Resource_Adverts", ""), _DEFAULT_ADVERT_ADDONS), 30),
            (FILLER_TRAILER, _split_addon_list(get_setting("Resource_Trailers", ""), ()), 120),
        ]
        for ftype, addon_ids, default_dur in addon_groups:
            for aid in addon_ids:
                res_dir = translate_path(f"special://home/addons/{aid}/resources")
                if not os.path.isdir(res_dir):
                    continue
                found = []
                for root, _dirs, files in os.walk(res_dir):
                    for fn in files:
                        if fn.lower().endswith(video_exts):
                            found.append(
                                {
                                    "title": os.path.splitext(fn)[0],
                                    "path": os.path.join(root, fn),
                                    "duration": default_dur,
                                    "genre": "Intermission",
                                }
                            )
                if found:
                    self.add_items(ftype, found)

        # 3. Kodi library movie trailers (full catalog with genre, studio, network, mpaa, resolution)
        if get_setting_bool("Include_Trailers_KODI", False):
            res = KodiRPC.call(
                "VideoLibrary.GetMovies",
                {
                    "properties": ["title", "trailer", "art", "genre", "studio", "mpaa", "streamdetails", "year"],
                    "limits": {"start": 0, "end": 1000},
                },
            )
            trailers = []
            for m in res.get("movies", []):
                tr = m.get("trailer")
                if tr:
                    art = m.get("art") or {}
                    genres = [str(g) for g in (m.get("genre") or []) if g]
                    studios = [str(s) for s in (m.get("studio") or []) if s]
                    low_tr = tr.lower()
                    parsed_dur = (
                        parse_media_duration(tr)
                        if ("youtube" in low_tr or "youtu.be" in low_tr or get_setting_int("Duration_Type", 0) == 1)
                        else 0
                    )
                    trailers.append(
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
            if trailers:
                self.add_items(FILLER_TRAILER, trailers, persist=True)

        counts = self.counts()
        if any(counts.values()):
            log(f"FillerPool populated: {counts}", -1)
        return counts


def resolve_effective_filler_mode(channel_filler_mode: str) -> str:
    """Combine per-channel filler_mode with global settings.xml filler toggles."""
    if channel_filler_mode:
        return channel_filler_mode
    if not get_setting_bool("Enable_Fillers", False):
        return ""
    modes: list[str] = []
    if get_setting_int("Enable_Preroll", 0) > 0:
        modes.extend([FILLER_BUMPER, FILLER_RATING])
    if get_setting_int("Enable_Postroll", 0) > 0:
        modes.extend([FILLER_COMMERCIAL, FILLER_TRAILER])
    return ",".join(modes)


def _split_edl_midrolls(
    prog: dict[str, Any],
    pool: FillerPool,
    rng: random.Random,
    min_secs: int,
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
            for kind in (FILLER_COMMERCIAL, FILLER_BUMPER, FILLER_TRAILER):
                filler = pool.pick(kind, rng, mpaa=mpaa, genre=p_genre, studio=p_studio, year=p_year)
                if filler:
                    segments.append(filler)
                    break
    return segments or [prog]


def inject_fillers(
    programmes: list[dict[str, Any]],
    pool: FillerPool | None,
    filler_mode: str = "",
    seed: int | None = None,
    rules: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Interleave configured fillers (including EDL mid-rolls, MPAA matching & chance %) between programmes."""
    effective_mode = resolve_effective_filler_mode(filler_mode)
    rules = rules or {}
    midroll_on = bool(rules.get("commercial_break")) or get_setting_bool("Enable_Midroll", False)
    if not programmes or pool is None or (not effective_mode and not midroll_on) or not pool.has_any():
        return programmes

    rng = random.Random(seed) if seed is not None else random.Random()
    modes = {m.strip().lower() for m in effective_mode.split(",") if m.strip()}
    pre_chance = get_setting_int("Random_Pre_Chance", 100) or 100
    post_chance = get_setting_int("Random_Post_Chance", 100) or 100
    mid_min_secs = max(5, int(rules.get("commercial_break_min") or get_setting_int("Midroll_Min_Minutes", 45) or 45)) * 60
    out: list[dict[str, Any]] = []

    for prog in programmes:
        mpaa = str((prog.get("meta") or {}).get("mpaa", ""))
        if modes and rng.randint(1, 100) <= pre_chance:
            for pre in (FILLER_PREROLL, FILLER_BUMPER, FILLER_RATING):
                if pre in modes:
                    item = pool.pick(pre, rng, mpaa=mpaa)
                    if item:
                        out.append(item)

        if midroll_on:
            out.extend(_split_edl_midrolls(prog, pool, rng, mid_min_secs))
        else:
            out.append(prog)

        if modes and rng.randint(1, 100) <= post_chance:
            p_meta = prog.get("meta") or {}
            p_genre = str(prog.get("genre") or p_meta.get("genre") or "")
            p_studio = str(p_meta.get("studio") or "")
            p_year = int(p_meta.get("year") or 0)
            for post in (FILLER_TRAILER, FILLER_COMMERCIAL, FILLER_POSTROLL):
                if post in modes:
                    item = pool.pick(
                        post,
                        rng,
                        mpaa=mpaa,
                        genre=p_genre,
                        studio=p_studio,
                        year=p_year,
                    )
                    if item:
                        out.append(item)

    return out
