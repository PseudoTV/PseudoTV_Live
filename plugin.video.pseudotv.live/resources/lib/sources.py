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

"""Unified media source resolver (Library, XSP, Plugin, UPnP, IPTV M3U)."""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any
from urllib.parse import parse_qs, urlparse

from .constants import (
    DEFAULT_PAGE_LIMIT,
    FLAG_EPISODE,
    FLAG_LIVE,
    FLAG_MOVIE,
    FLAG_MUSIC,
    FLAG_NONE,
    FLAG_RADIO,
    SRC_IPTV,
    SRC_LIBRARY,
    SRC_PLAYLIST,
    SRC_PLUGIN,
    SRC_PREDEFINED,
    SRC_SEASONAL,
    SRC_TRAKT,
    SRC_UPNP,
    SRC_XSP,
    THUMB_ART_ORDER,
)
from .duration_parser import enqueue_kodi_duration_write, parse_media_duration
from .kodi_compat import get_setting_bool, get_setting_int, log
from .kodi_rpc import KodiRPC
from .xsp import load_xsp_file

_EXTINF_RE = re.compile(r"#EXTINF:(?P<dur>-?\d+)[^,]*,(?P<title>.*)$")


def get_unified_thumb(raw: dict[str, Any], opt: int | None = None) -> str:
    """Resolve consistent EPG artwork across show/season/album/artist prefixes by EPG_Artwork preference."""
    style = get_setting_int("EPG_Artwork", 0) if opt is None else int(opt)
    keys = THUMB_ART_ORDER.get(1 if style == 1 else 0, THUMB_ART_ORDER[0])
    art = raw.get("art") or {}
    for key in keys:
        val = (
            art.get(f"album.{key}")
            or art.get(f"albumartist.{key}")
            or art.get(f"artist.{key}")
            or art.get(f"season.{key}")
            or art.get(f"tvshow.{key}")
            or art.get(key)
            or raw.get(key)
        )
        if val:
            return str(val)
    return ""


def normalize_kodi_item(raw: dict[str, Any], default_flags: int = FLAG_NONE) -> dict[str, Any] | None:
    """Normalize a Kodi JSON-RPC item into a compact MEM lineup item."""
    path = raw.get("file") or raw.get("path") or ""
    if not path:
        return None

    dur = int(raw.get("runtime") or raw.get("duration") or 0)
    if dur <= 0 or get_setting_int("Duration_Type", 0) == 1:
        parsed_dur = parse_media_duration(path, raw)
        if parsed_dur > 0:
            dur = parsed_dur
            if get_setting_int("Store_Duration_Mode", 0) in (1, 2):
                enqueue_kodi_duration_write(raw, parsed_dur)
    if dur <= 0:
        dur = 240 if (default_flags & FLAG_MUSIC) else 1800

    icon = get_unified_thumb(raw)

    show = raw.get("showtitle") or ""
    title = raw.get("title") or raw.get("label") or path
    subtitle = ""
    flags = default_flags

    if show:
        flags |= FLAG_EPISODE
        subtitle = title
        title = show
    elif raw.get("artist"):
        flags |= FLAG_MUSIC
        artist = raw["artist"]
        if isinstance(artist, list):
            artist = ", ".join(artist)
        subtitle = f"{artist} - {title}" if artist else title
    elif not (flags & (FLAG_LIVE | FLAG_MUSIC)):
        flags |= FLAG_MOVIE

    meta: dict[str, Any] = {}
    season = raw.get("season")
    episode = raw.get("episode")
    if isinstance(season, int) and season >= 0 and isinstance(episode, int) and episode >= 0:
        meta["season"] = season
        meta["episode"] = episode
        meta["episode_xmltv"] = f"{max(0, season - 1)}.{max(0, episode - 1)}."
    if raw.get("year"):
        meta["year"] = raw["year"]
    if raw.get("mpaa"):
        meta["mpaa"] = raw["mpaa"]
    if raw.get("playcount") is not None:
        meta["playcount"] = int(raw["playcount"])
    if raw.get("dateadded"):
        meta["dateadded"] = str(raw["dateadded"])

    genre_raw = raw.get("genre") or ""
    if not genre_raw and show:
        genre_raw = KodiRPC.get_tvshow_genres_map().get(show.strip().lower(), "")
    if isinstance(genre_raw, (list, tuple)):
        genre_val = " / ".join(str(g).strip() for g in genre_raw if str(g).strip())
    else:
        genre_val = str(genre_raw).strip()

    return {
        "duration": dur,
        "title": title,
        "subtitle": subtitle,
        "plot": raw.get("plot") or "",
        "path": path,
        "icon": icon,
        "genre": genre_val,
        "meta": meta,
        "flags": flags,
    }


def parse_m3u_text(text: str) -> list[dict[str, Any]]:
    """Parse an M3U/M3U8 string into normalized live lineup items."""
    items: list[dict[str, Any]] = []
    pending_title = ""
    pending_dur = 3600
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            m = _EXTINF_RE.match(line)
            if m:
                d = int(m.group("dur"))
                pending_dur = d if d > 0 else 3600
                pending_title = m.group("title").strip()
        elif not line.startswith("#"):
            items.append(
                {
                    "duration": pending_dur,
                    "title": pending_title or line,
                    "subtitle": "",
                    "plot": "",
                    "path": line,
                    "icon": "",
                    "genre": "Live",
                    "meta": {},
                    "flags": FLAG_LIVE,
                }
            )
            pending_title = ""
            pending_dur = 3600
    return items


def _fetch_xsp_parsed(spec: dict[str, Any], default_limit: int) -> list[dict[str, Any]]:
    mtype = spec.get("type", "movies")
    lim = spec.get("limit") or default_limit
    kfilter = spec.get("kodi_filter")
    ksort = spec.get("sort")
    out: list[dict[str, Any]] = []
    if mtype in ("movies", "movie"):
        for r in KodiRPC.get_movies(limit=lim, kodi_filter=kfilter, sort=ksort):
            norm = normalize_kodi_item(r, FLAG_MOVIE)
            if norm:
                out.append(norm)
    elif mtype in ("episodes", "tvshows"):
        for r in KodiRPC.get_episodes(limit=lim, kodi_filter=kfilter, sort=ksort):
            norm = normalize_kodi_item(r, FLAG_EPISODE)
            if norm:
                out.append(norm)
    elif mtype in ("songs", "music"):
        for r in KodiRPC.get_songs(limit=lim, kodi_filter=kfilter):
            norm = normalize_kodi_item(r, FLAG_MUSIC | FLAG_RADIO)
            if norm:
                out.append(norm)
    elif mtype == "musicvideos":
        for r in KodiRPC.get_music_videos(limit=lim):
            norm = normalize_kodi_item(r, FLAG_MUSIC)
            if norm:
                out.append(norm)
    return out


def fetch_source_items(
    source_type: str,
    source_paths: list[str],
    limit: int = DEFAULT_PAGE_LIMIT,
) -> list[dict[str, Any]]:
    """Resolve channel source_type + source_paths into normalized lineup items."""
    items: list[dict[str, Any]] = []

    for sp in source_paths:
        # Handle .xsp file paths directly via server-filtered JSON-RPC
        if sp.lower().endswith(".xsp"):
            spec = load_xsp_file(sp)
            if spec:
                items.extend(_fetch_xsp_parsed(spec, limit))
                continue

        if source_type == SRC_TRAKT or sp.startswith(("trakt://", "https://trakt.tv/")):
            from .trakt import fetch_trakt_public_list, match_trakt_items_to_kodi

            t_items = fetch_trakt_public_list(sp)
            matched, _stats = match_trakt_items_to_kodi(t_items)
            items.extend(matched[:limit])
            continue

        if source_type in (SRC_LIBRARY, SRC_PREDEFINED, SRC_SEASONAL):
            if sp == "movies":
                for r in KodiRPC.get_movies(limit=limit):
                    norm = normalize_kodi_item(r, FLAG_MOVIE)
                    if norm:
                        items.append(norm)
            elif sp == "episodes":
                for r in KodiRPC.get_episodes(limit=limit):
                    norm = normalize_kodi_item(r, FLAG_EPISODE)
                    if norm:
                        items.append(norm)
            elif sp == "musicvideos":
                for r in KodiRPC.get_music_videos(limit=limit):
                    norm = normalize_kodi_item(r, FLAG_MUSIC)
                    if norm:
                        items.append(norm)
            elif sp == "songs":
                for r in KodiRPC.get_songs(limit=limit):
                    norm = normalize_kodi_item(r, FLAG_MUSIC | FLAG_RADIO)
                    if norm:
                        items.append(norm)
            else:
                media = "music" if sp.startswith("musicdb://") else "video"
                dir_rows = KodiRPC.get_directory(sp, media=media, limit=limit)
                if not dir_rows and "?xsp=" in sp:
                    try:
                        q_xsp = parse_qs(urlparse(sp).query).get("xsp", [""])[0]
                        if q_xsp:
                            xspec = json.loads(q_xsp)
                            rules_obj = xspec.get("rules") or {}
                            kfilter: dict[str, Any] | None = None
                            if "and" in rules_obj or "or" in rules_obj:
                                key = "and" if "and" in rules_obj else "or"
                                kfilter = {
                                    key: [
                                        {
                                            "field": r.get("field", ""),
                                            "operator": r.get("operator", "contains"),
                                            "value": r.get("value", []),
                                        }
                                        for r in (rules_obj.get(key) or [])
                                    ]
                                }
                            items.extend(
                                _fetch_xsp_parsed(
                                    {"type": xspec.get("type", "movies"), "kodi_filter": kfilter, "sort": xspec.get("order")},
                                    limit,
                                )
                            )
                            continue
                    except Exception:
                        pass
                for r in dir_rows:
                    if r.get("filetype", "file") == "file" and r.get("file"):
                        dflags = (FLAG_MUSIC | FLAG_RADIO) if media == "music" else FLAG_NONE
                        norm = normalize_kodi_item(r, dflags)
                        if norm:
                            items.append(norm)
                if not items and dir_rows:
                    for sub in [d for d in dir_rows if d.get("filetype") == "directory" and d.get("file")][:5]:
                        for r in KodiRPC.get_directory(sub["file"], media=media, limit=limit):
                            if r.get("filetype", "file") == "file" and r.get("file"):
                                dflags = (FLAG_MUSIC | FLAG_RADIO) if media == "music" else FLAG_NONE
                                norm = normalize_kodi_item(r, dflags)
                                if norm:
                                    items.append(norm)

        elif source_type in (SRC_XSP, SRC_PLAYLIST, SRC_PLUGIN, SRC_UPNP):
            media = "music" if sp.startswith("musicdb://") else "video"
            dir_rows = KodiRPC.get_directory(sp, media=media, limit=limit)
            for r in dir_rows:
                if r.get("filetype", "file") == "file" and r.get("file"):
                    norm = normalize_kodi_item(r)
                    if norm:
                        items.append(norm)

        elif source_type == SRC_IPTV:
            if sp.startswith(("http://", "https://")):
                try:
                    with urllib.request.urlopen(sp, timeout=10) as resp:
                        text = resp.read().decode("utf-8", errors="replace")
                    items.extend(parse_m3u_text(text))
                except Exception:
                    pass
            elif sp.lower().endswith((".m3u", ".m3u8")):
                try:
                    with open(sp, "r", encoding="utf-8", errors="replace") as fh:
                        items.extend(parse_m3u_text(fh.read()))
                except OSError:
                    pass
            else:
                items.append(
                    {
                        "duration": 3600,
                        "title": sp,
                        "subtitle": "",
                        "plot": "",
                        "path": sp,
                        "icon": "",
                        "genre": "Live",
                        "meta": {},
                        "flags": FLAG_LIVE,
                    }
                )

    if not items and source_paths:
        log(f"Source returned 0 items ({source_type}): {source_paths[0][:120]}", -1)
    return items
