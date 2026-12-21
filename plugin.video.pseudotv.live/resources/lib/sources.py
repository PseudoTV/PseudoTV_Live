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

import hashlib
import json
import random
import re
import urllib.request
from collections import deque
from itertools import cycle, islice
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
from .mem_store import _is_low_ram_soc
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
    elif raw.get("firstaired") and str(raw["firstaired"])[:4].isdigit():
        meta["year"] = int(str(raw["firstaired"])[:4])
    if raw.get("mpaa"):
        meta["mpaa"] = raw["mpaa"]
    if raw.get("studio"):
        st = raw["studio"]
        meta["studio"] = st[0] if isinstance(st, (list, tuple)) and st else str(st)
    sd = raw.get("streamdetails")
    if isinstance(sd, dict):
        aud = (sd.get("audio") or [{}])[0] if sd.get("audio") else {}
        vid = (sd.get("video") or [{}])[0] if sd.get("video") else {}
        if isinstance(aud, dict) and aud.get("codec"):
            meta["audio_codec"] = str(aud["codec"]).lower()
        if isinstance(vid, dict):
            if vid.get("codec"):
                meta["video_codec"] = str(vid["codec"]).lower()
            vw = int(vid.get("width") or 0)
            vh = int(vid.get("height") or 0)
            if vw >= 3800 or vh >= 2100:
                meta["resolution"] = "4k"
            elif vw >= 1900 or vh >= 1000:
                meta["resolution"] = "1080p"
            elif vw >= 1200 or vh >= 700:
                meta["resolution"] = "720p"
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


def _cursor_key(channel_id: str, source_key: str) -> str:
    digest = hashlib.md5(source_key.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return f"autopage:{channel_id}:{digest}"


def _fetch_with_cursor(
    rpc_fn: Any,
    limit: int,
    channel_id: str | None,
    db: Any,
    source_key: str,
    sort: dict[str, Any] | None = None,
    **kwargs: Any,
) -> list[dict[str, Any]]:
    """Fetch a paginated KodiRPC list, advancing/wrapping a persistent cursor when total > limit."""
    start = 0
    ckey = ""
    if channel_id and db is not None and limit > 0:
        ckey = _cursor_key(channel_id, source_key)
        saved = db.get_kv(ckey)
        if isinstance(saved, dict):
            total_prev = int(saved.get("total", 0) or 0)
            if sort and sort.get("method") == "random" and total_prev > limit:
                start = random.randint(0, total_prev - limit)
            else:
                start = max(0, int(saved.get("next_offset", 0) or 0))
        elif isinstance(saved, int):
            start = max(0, saved)

    page_meta: dict[str, int] = {}
    call_kwargs = dict(kwargs)
    if sort is not None:
        call_kwargs["sort"] = sort
    rows = rpc_fn(limit=limit, start=start, meta_out=page_meta, **call_kwargs)
    if start > 0 and not rows:
        # Library shrank past saved offset; wrap immediately to 0.
        page_meta.clear()
        rows = rpc_fn(limit=limit, start=0, meta_out=page_meta, **call_kwargs)

    if ckey and db is not None and limit > 0:
        total = int(page_meta.get("total", 0) or 0)
        if total > limit:
            db.set_kv(ckey, {"next_offset": int(page_meta.get("next_offset", 0) or 0), "total": total})
        elif db.get_kv(ckey) is not None:
            db.set_kv(ckey, {"next_offset": 0, "total": total})
    return rows


def _walk_directory(
    root_path: str,
    media: str = "video",
    limit: int = DEFAULT_PAGE_LIMIT,
    sort: dict[str, Any] | None = None,
    dflags: int = FLAG_NONE,
    max_dirs: int | None = None,
) -> list[dict[str, Any]]:
    """Bounded BFS directory/plugin walker with loopback protection."""
    dir_cap = max_dirs if max_dirs is not None else (10 if _is_low_ram_soc() else 25)
    queue: deque[str] = deque([root_path])
    visited: set[str] = set()
    out: list[dict[str, Any]] = []
    dirs_seen = 0
    is_random = bool(sort and sort.get("method") == "random")

    while queue and dirs_seen < dir_cap and (limit <= 0 or len(out) < limit):
        cur = queue.popleft()
        if not cur or cur in visited:
            continue
        visited.add(cur)
        dirs_seen += 1

        remaining = (limit - len(out)) if limit > 0 else 0
        dir_rows = KodiRPC.get_directory(cur, media=media, limit=remaining or DEFAULT_PAGE_LIMIT, sort=sort)
        subdirs: list[str] = []
        for r in dir_rows:
            ftype = r.get("filetype", "file")
            fpath = r.get("file") or ""
            if not fpath:
                continue
            if ftype == "directory":
                if fpath not in visited:
                    subdirs.append(fpath)
            elif ftype == "file":
                norm = normalize_kodi_item(r, dflags)
                if norm:
                    out.append(norm)
                    if limit > 0 and len(out) >= limit:
                        break
        if subdirs:
            if is_random:
                random.shuffle(subdirs)
            queue.extend(subdirs)
    return out


def _fetch_xsp_parsed(
    spec: dict[str, Any],
    default_limit: int,
    channel_id: str | None = None,
    db: Any = None,
    source_key: str = "xsp",
) -> list[dict[str, Any]]:
    mtype = spec.get("type", "movies")
    lim = spec.get("limit") or default_limit
    kfilter = spec.get("kodi_filter")
    ksort = spec.get("sort")
    out: list[dict[str, Any]] = []
    if mtype in ("movies", "movie"):
        for r in _fetch_with_cursor(KodiRPC.get_movies, lim, channel_id, db, source_key, sort=ksort, kodi_filter=kfilter):
            norm = normalize_kodi_item(r, FLAG_MOVIE)
            if norm:
                out.append(norm)
    elif mtype in ("episodes", "tvshows"):
        for r in _fetch_with_cursor(KodiRPC.get_episodes, lim, channel_id, db, source_key, sort=ksort, kodi_filter=kfilter):
            norm = normalize_kodi_item(r, FLAG_EPISODE)
            if norm:
                out.append(norm)
    elif mtype in ("songs", "music"):
        for r in _fetch_with_cursor(KodiRPC.get_songs, lim, channel_id, db, source_key, kodi_filter=kfilter):
            norm = normalize_kodi_item(r, FLAG_MUSIC | FLAG_RADIO)
            if norm:
                out.append(norm)
    elif mtype == "musicvideos":
        for r in _fetch_with_cursor(KodiRPC.get_music_videos, lim, channel_id, db, source_key):
            norm = normalize_kodi_item(r, FLAG_MUSIC)
            if norm:
                out.append(norm)
    return out


_ORDER_TO_RPC_SORT: dict[str, dict[str, str]] = {
    "random": {"method": "random"},
    "recent_first": {"method": "dateadded", "order": "descending"},
    "year": {"method": "year", "order": "ascending"},
    "duration": {"method": "time", "order": "ascending"},
    "unwatched_first": {"method": "playcount", "order": "ascending"},
    "episode": {"method": "episode", "order": "ascending"},
    "series_marathon": {"method": "episode", "order": "ascending"},
}


def _interleave_lists(
    seqs: list[list[dict[str, Any]]],
    block_size: int = 1,
    repeat_short: bool = False,
) -> list[dict[str, Any]]:
    """Interleave multiple source item lists in blocks, optionally cycling shorter lists."""
    non_empty = [s for s in seqs if s]
    if not non_empty:
        return []
    if len(non_empty) == 1:
        return list(non_empty[0])
    step = max(1, int(block_size))
    out: list[dict[str, Any]] = []
    if repeat_short:
        iters = [cycle(s) for s in non_empty]
        max_len = max(len(s) for s in non_empty)
        blocks = (max_len + step - 1) // step
        for _ in range(blocks):
            for it in iters:
                out.extend(dict(x) for x in islice(it, step))
        return out
    positions = [0] * len(non_empty)
    active = True
    while active:
        active = False
        for i, seq in enumerate(non_empty):
            pos = positions[i]
            if pos < len(seq):
                out.extend(seq[pos : pos + step])
                positions[i] = pos + step
                if positions[i] < len(seq):
                    active = True
    return out


def fetch_source_items(
    source_type: str,
    source_paths: list[str],
    limit: int = DEFAULT_PAGE_LIMIT,
    channel_id: str | None = None,
    db: Any = None,
    order: str | None = None,
    rules: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Resolve channel source_type + source_paths into normalized lineup items."""
    rules = rules or {}
    ai_items = rules.get("ai_items")
    if isinstance(ai_items, list) and ai_items:
        from .trakt import match_trakt_items_to_kodi

        matched, _ = match_trakt_items_to_kodi(ai_items)
        return matched[:limit] if limit > 0 else matched
    eff_order = str(order or rules.get("order") or "").lower()
    req_sort: dict[str, Any] | None = _ORDER_TO_RPC_SORT.get(eff_order)
    if req_sort is None and eff_order in ("", "default", "interleave"):
        even_n = get_setting_int("Enable_Even", 0)
        if even_n > 0 or eff_order == "interleave":
            if get_setting_bool("Enable_Even_Force_Random", False) and not get_setting_bool("Enable_Even_Force_Episode", True):
                req_sort = {"method": "random"}
            elif get_setting_bool("Enable_Even_Force_Episode", True) and eff_order == "interleave":
                req_sort = {"method": "episode", "order": "ascending"}
    multi_path = len(source_paths) > 1
    per_path_limit = max(1, (limit + len(source_paths) - 1) // len(source_paths)) if (multi_path and limit > 0) else limit
    per_path_items: list[list[dict[str, Any]]] = []

    for sp in source_paths:
        cur_items: list[dict[str, Any]] = []
        # Handle .xsp file paths directly via server-filtered JSON-RPC
        if sp.lower().endswith(".xsp"):
            spec = load_xsp_file(sp)
            if spec:
                cur_items.extend(_fetch_xsp_parsed(spec, per_path_limit, channel_id=channel_id, db=db, source_key=sp))
                if cur_items:
                    per_path_items.append(cur_items)
                continue

        if source_type == SRC_TRAKT or sp.startswith(
            ("trakt://", "https://trakt.tv/", "mdblist://", "https://mdblist.com/", "http://mdblist.com/")
        ):
            from .mdblist import fetch_mdblist_public_list, is_mdblist_path
            from .trakt import fetch_trakt_public_list, match_trakt_items_to_kodi

            t_items = fetch_mdblist_public_list(sp, db=db) if is_mdblist_path(sp) else fetch_trakt_public_list(sp)
            matched, _stats = match_trakt_items_to_kodi(t_items)
            cur_items.extend(matched[:per_path_limit] if per_path_limit > 0 else matched)
            if cur_items:
                per_path_items.append(cur_items)
            continue

        if source_type in (SRC_LIBRARY, SRC_PREDEFINED, SRC_SEASONAL):
            if sp == "movies":
                for r in _fetch_with_cursor(KodiRPC.get_movies, per_path_limit, channel_id, db, sp, sort=req_sort):
                    norm = normalize_kodi_item(r, FLAG_MOVIE)
                    if norm:
                        cur_items.append(norm)
            elif sp == "episodes":
                for r in _fetch_with_cursor(KodiRPC.get_episodes, per_path_limit, channel_id, db, sp, sort=req_sort):
                    norm = normalize_kodi_item(r, FLAG_EPISODE)
                    if norm:
                        cur_items.append(norm)
            elif sp == "musicvideos":
                for r in _fetch_with_cursor(KodiRPC.get_music_videos, per_path_limit, channel_id, db, sp):
                    norm = normalize_kodi_item(r, FLAG_MUSIC)
                    if norm:
                        cur_items.append(norm)
            elif sp == "songs":
                for r in _fetch_with_cursor(KodiRPC.get_songs, per_path_limit, channel_id, db, sp):
                    norm = normalize_kodi_item(r, FLAG_MUSIC | FLAG_RADIO)
                    if norm:
                        cur_items.append(norm)
            else:
                media = "music" if sp.startswith("musicdb://") else "video"
                dflags = (FLAG_MUSIC | FLAG_RADIO) if media == "music" else FLAG_NONE
                walked = _walk_directory(sp, media=media, limit=per_path_limit, sort=req_sort, dflags=dflags)
                if not walked and "?xsp=" in sp:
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
                            cur_items.extend(
                                _fetch_xsp_parsed(
                                    {"type": xspec.get("type", "movies"), "kodi_filter": kfilter, "sort": xspec.get("order")},
                                    per_path_limit,
                                    channel_id=channel_id,
                                    db=db,
                                    source_key=sp,
                                )
                            )
                            if cur_items:
                                per_path_items.append(cur_items)
                            continue
                    except Exception:
                        pass
                cur_items.extend(walked)

        elif source_type in (SRC_XSP, SRC_PLAYLIST, SRC_PLUGIN, SRC_UPNP):
            media = "music" if sp.startswith("musicdb://") else "video"
            dflags = (FLAG_MUSIC | FLAG_RADIO) if media == "music" else FLAG_NONE
            cur_items.extend(_walk_directory(sp, media=media, limit=per_path_limit, sort=req_sort, dflags=dflags))

        elif source_type == SRC_IPTV:
            if sp.startswith(("http://", "https://")):
                try:
                    with urllib.request.urlopen(sp, timeout=10) as resp:
                        text = resp.read().decode("utf-8", errors="replace")
                    cur_items.extend(parse_m3u_text(text))
                except Exception:
                    pass
            elif sp.lower().endswith((".m3u", ".m3u8")):
                try:
                    with open(sp, "r", encoding="utf-8", errors="replace") as fh:
                        cur_items.extend(parse_m3u_text(fh.read()))
                except OSError:
                    pass
            else:
                cur_items.append(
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

        if cur_items:
            per_path_items.append(cur_items)

    if not per_path_items:
        log(f"Source returned 0 items ({source_type}): {source_paths[0][:120]}", -1) if source_paths else None
        return []
    if len(per_path_items) == 1:
        items = per_path_items[0]
        return items[:limit] if limit > 0 else items

    path_mode = str(rules.get("path_mode") or "").lower()
    if not path_mode:
        path_mode = "interleave" if eff_order in ("", "default", "interleave", "random") else "append"

    if path_mode in ("append", "sequential"):
        items = [it for seq in per_path_items for it in seq]
    else:
        if path_mode in ("balanced", "even"):
            min_len = min(len(seq) for seq in per_path_items)
            per_path_items = [seq[:min_len] for seq in per_path_items]
        block = max(1, int(rules.get("interleave_count") or get_setting_int("Interleave_Set", 1) or 1))
        repeat_short = bool(rules.get("path_repeat")) or get_setting_bool("Interleave_Repeat", False)
        items = _interleave_lists(per_path_items, block_size=block, repeat_short=repeat_short)

    return items[:limit] if limit > 0 else items
