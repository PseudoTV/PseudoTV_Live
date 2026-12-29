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
import os
import random
import re
import urllib.request
from collections import deque
from itertools import cycle, islice
from typing import Any
from urllib.parse import parse_qs, urlparse

from .constants import (
    BASIC_PLAYLISTS,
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
    if dur <= 0 or get_setting_int("Duration_Type", 1) == 1:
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
    elif raw.get("artist") or raw.get("displayartist") or raw.get("songid"):
        flags |= FLAG_MUSIC
        artist = raw.get("displayartist") or raw.get("artist") or ""
        if isinstance(artist, list):
            artist = ", ".join(str(a).strip() for a in artist if str(a).strip())
        subtitle = f"{artist} - {title}" if artist else title
    elif not (flags & (FLAG_LIVE | FLAG_MUSIC)):
        flags |= FLAG_MOVIE

    meta: dict[str, Any] = {}
    if (flags & FLAG_MUSIC) or raw.get("artist") or raw.get("songid"):
        art_raw_str = raw.get("displayartist") or raw.get("artist") or ""
        if isinstance(art_raw_str, list):
            art_raw_str = ", ".join(str(a).strip() for a in art_raw_str if str(a).strip())
        art_raw_str = str(art_raw_str).strip()
        if art_raw_str:
            meta["artist"] = art_raw_str
        alb_art = raw.get("albumartist") or ""
        if isinstance(alb_art, list):
            alb_art = ", ".join(str(a).strip() for a in alb_art if str(a).strip())
        alb_art = str(alb_art).strip()
        if alb_art:
            meta["albumartist"] = alb_art
        if raw.get("album"):
            meta["album"] = str(raw["album"]).strip()
        sid_raw = raw.get("songid") if raw.get("songid") is not None else raw.get("id")
        try:
            sid_int = int(sid_raw or 0)
            if sid_int > 0:
                meta["songid"] = sid_int
        except (TypeError, ValueError):
            pass
        allowed_art = (
            {"thumb", "icon", "fanart", "artist.fanart", "albumartist.fanart", "album.thumb", "clearlogo", "artist.clearlogo", "banner", "discart"}
            | {f"fanart{i}" for i in range(1, 9)}
            | {f"artist.fanart{i}" for i in range(1, 9)}
            | {f"albumartist.fanart{i}" for i in range(1, 5)}
        )
        raw_art = raw.get("art") if isinstance(raw.get("art"), dict) else {}
        art_out: dict[str, str] = {}
        for k, v in raw_art.items():
            if k in allowed_art and v:
                art_out[k] = str(v)
                if len(art_out) >= 14:
                    break
        fanart_url = (
            art_out.get("artist.fanart")
            or art_out.get("albumartist.fanart")
            or art_out.get("fanart")
            or str(raw.get("fanart") or "")
        )
        if fanart_url:
            meta["fanart"] = fanart_url
            art_out.setdefault("fanart", fanart_url)
        if art_out:
            meta["art"] = art_out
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
    for air_key in ("firstaired", "premiered"):
        air_val = str(raw.get(air_key) or "").strip()
        if len(air_val) >= 4 and air_val[:4].isdigit():
            meta["aired_year"] = int(air_val[:4])
            break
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
    """Parse an M3U/M3U8 string into normalized lineup items (live URLs or local/Kodi media)."""
    items: list[dict[str, Any]] = []
    pending_title = ""
    pending_dur = 1800
    pending_logo = ""
    pending_genre = ""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            m = _EXTINF_RE.match(line)
            if m:
                d = int(m.group("dur"))
                pending_dur = d if d > 0 else 1800
                pending_title = m.group("title").strip()
            lm = re.search(r'tvg-logo="([^"]*)"', line)
            pending_logo = lm.group(1) if lm else ""
            gm = re.search(r'group-title="([^"]*)"', line)
            pending_genre = gm.group(1) if gm else ""
        elif not line.startswith("#"):
            is_stream = line.lower().startswith(("http://", "https://", "rtsp://", "rtmp://", "udp://"))
            items.append(
                {
                    "duration": pending_dur if not is_stream else (pending_dur if pending_dur != 1800 else 3600),
                    "title": pending_title or line,
                    "subtitle": "",
                    "plot": "",
                    "path": line,
                    "icon": pending_logo,
                    "genre": pending_genre or ("Live" if is_stream else ""),
                    "meta": {},
                    "flags": FLAG_LIVE if is_stream else FLAG_MOVIE,
                }
            )
            pending_title = ""
            pending_dur = 1800
            pending_logo = ""
            pending_genre = ""
    return items


def parse_basic_playlist_file(path: str) -> list[dict[str, Any]]:
    """Parse .m3u, .m3u8, .pls, .cue, or .strm playlist files into normalized items."""
    from .kodi_compat import translate_path, vfs_read_text

    text = vfs_read_text(path)
    if not text:
        return []
    real_path = translate_path(path) or path

    low = real_path.lower()
    if low.endswith((".m3u", ".m3u8")):
        return parse_m3u_text(text)
    if low.endswith(".strm"):
        for raw in text.splitlines():
            u = raw.strip()
            if u and not u.startswith("#"):
                return [{"duration": 1800, "title": os.path.splitext(os.path.basename(real_path))[0], "subtitle": "", "plot": "", "path": u, "icon": "", "genre": "", "meta": {}, "flags": FLAG_MOVIE}]
        return []
    if low.endswith(".pls"):
        files: dict[str, str] = {}
        titles: dict[str, str] = {}
        lengths: dict[str, int] = {}
        for raw in text.splitlines():
            line = raw.strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            kl = k.strip().lower()
            if kl.startswith("file"):
                files[kl[4:]] = v.strip()
            elif kl.startswith("title"):
                titles[kl[5:]] = v.strip()
            elif kl.startswith("length"):
                try:
                    lengths[kl[6:]] = max(60, int(v.strip()))
                except ValueError:
                    pass
        return [
            {
                "duration": lengths.get(idx, 1800),
                "title": titles.get(idx) or fpath,
                "subtitle": "",
                "plot": "",
                "path": fpath,
                "icon": "",
                "genre": "",
                "meta": {},
                "flags": FLAG_LIVE if fpath.lower().startswith(("http://", "https://")) else FLAG_MOVIE,
            }
            for idx, fpath in sorted(files.items(), key=lambda kv: (len(kv[0]), kv[0]))
            if fpath
        ]
    if low.endswith(".cue"):
        base_dir = os.path.dirname(real_path)
        cur_file = ""
        out: list[dict[str, Any]] = []
        cur_title = ""
        for raw in text.splitlines():
            line = raw.strip()
            if line.upper().startswith("FILE "):
                m = re.search(r'"([^"]+)"', line)
                if m:
                    cand = m.group(1)
                    cur_file = cand if os.path.isabs(cand) else os.path.join(base_dir, cand)
            elif line.upper().startswith("TITLE ") and cur_file:
                m = re.search(r'"([^"]+)"', line)
                if m:
                    cur_title = m.group(1)
                    out.append({"duration": 240, "title": cur_title, "subtitle": "", "plot": "", "path": cur_file, "icon": "", "genre": "Music", "meta": {}, "flags": FLAG_MUSIC})
        if not out and cur_file:
            out.append({"duration": 1800, "title": os.path.splitext(os.path.basename(real_path))[0], "subtitle": "", "plot": "", "path": cur_file, "icon": "", "genre": "", "meta": {}, "flags": FLAG_MOVIE})
        return out
    return []


def write_mixed_m3u_playlist(name: str, items: list[dict[str, Any]]) -> str:
    """Materialize a mixed lineup into a static .m3u playlist file under addon_data/playlists/."""
    from .kodi_compat import get_addon_data_dir

    pl_dir = os.path.join(get_addon_data_dir(), "playlists")
    os.makedirs(pl_dir, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "_", str(name or "mixed").lower()).strip("_") or "mixed"
    out_path = os.path.join(pl_dir, f"{slug}.m3u")
    lines = ["#EXTM3U"]
    for it in items:
        fpath = str(it.get("path") or "").strip()
        if not fpath:
            continue
        dur = max(1, int(it.get("duration") or 1800))
        title = str(it.get("title") or "Item").replace("\n", " ").replace('"', "'")
        sub = str(it.get("subtitle") or "").strip().replace("\n", " ").replace('"', "'")
        disp = f"{title} - {sub}" if sub else title
        logo = str(it.get("icon") or "").replace('"', "")
        genre = str(it.get("genre") or "").replace('"', "")
        attrs = []
        if logo:
            attrs.append(f'tvg-logo="{logo}"')
        if genre:
            attrs.append(f'group-title="{genre}"')
        attr_s = (" " + " ".join(attrs)) if attrs else ""
        lines.append(f"#EXTINF:{dur}{attr_s},{disp}")
        lines.append(fpath)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return out_path


def _cursor_key(channel_id: str, source_key: str) -> str:
    digest = hashlib.md5(source_key.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return f"autopage:{channel_id}:{digest}"


def detect_groups_from_items(items: list[dict[str, Any]]) -> list[str]:
    """Infer channel group tags ('TV Shows', 'Movies', 'Music') from normalized items."""
    has_tv = False
    has_mov = False
    has_mus = False
    for it in items or []:
        flags = int(it.get("flags") or 0)
        meta = it.get("meta") or {}
        if (flags & FLAG_EPISODE) or meta.get("season") is not None or meta.get("episode") is not None or it.get("type") in ("show", "episode"):
            has_tv = True
        elif flags & (FLAG_MUSIC | FLAG_RADIO) or it.get("type") == "music":
            has_mus = True
        elif not (flags & FLAG_LIVE):
            has_mov = True
    out: list[str] = []
    if has_tv:
        out.append("TV Shows")
    if has_mov:
        out.append("Movies")
    if has_mus:
        out.append("Music")
    return out or ["Movies"]


def _fetch_with_cursor(
    rpc_fn: Any,
    limit: int,
    channel_id: str | None,
    db: Any,
    source_key: str,
    sort: dict[str, Any] | None = None,
    start_override: int | None = None,
    **kwargs: Any,
) -> list[dict[str, Any]]:
    """Fetch a paginated KodiRPC list, advancing/wrapping a persistent cursor when total > limit."""
    start = max(0, int(start_override)) if start_override is not None else 0
    ckey = ""
    if start_override is None and channel_id and db is not None and limit > 0:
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
    if start > 0 and not rows and start_override is None:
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
    start: int = 0,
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
        dir_start = start if dirs_seen == 1 and start > 0 else 0
        dir_rows = KodiRPC.get_directory(cur, media=media, limit=remaining or DEFAULT_PAGE_LIMIT, start=dir_start, sort=sort)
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
    start_override: int | None = None,
) -> list[dict[str, Any]]:
    mtype = spec.get("type", "movies")
    lim = spec.get("limit") or default_limit
    kfilter = spec.get("kodi_filter")
    ksort = spec.get("sort")
    out: list[dict[str, Any]] = []
    if mtype in ("movies", "movie"):
        for r in _fetch_with_cursor(KodiRPC.get_movies, lim, channel_id, db, source_key, sort=ksort, start_override=start_override, kodi_filter=kfilter):
            norm = normalize_kodi_item(r, FLAG_MOVIE)
            if norm:
                out.append(norm)
    elif mtype in ("episodes", "tvshows"):
        for r in _fetch_with_cursor(KodiRPC.get_episodes, lim, channel_id, db, source_key, sort=ksort, start_override=start_override, kodi_filter=kfilter):
            norm = normalize_kodi_item(r, FLAG_EPISODE)
            if norm:
                out.append(norm)
    elif mtype in ("songs", "music"):
        for r in _fetch_with_cursor(KodiRPC.get_songs, lim, channel_id, db, source_key, sort=ksort, start_override=start_override, kodi_filter=kfilter):
            norm = normalize_kodi_item(r, FLAG_MUSIC | FLAG_RADIO)
            if norm:
                out.append(norm)
    elif mtype == "musicvideos":
        for r in _fetch_with_cursor(KodiRPC.get_music_videos, lim, channel_id, db, source_key, sort=ksort, start_override=start_override):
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


_FILTER_RULE_KEYS = (
    "only_unwatched",
    "only_watched",
    "keyword_include",
    "keyword_exclude",
    "min_duration",
    "max_duration",
    "year_min",
    "year_max",
    "rating_min",
    "rating_max",
    "include_genres",
    "exclude_genres",
    "min_resolution",
    "max_resolution",
    "include_studios",
    "exclude_studios",
    "daypart",
)


def compute_smart_fetch_limit(page_limit: int, rules: dict[str, Any] | None = None) -> int:
    """Scale raw fetch pool size so sort modes and content filters have enough items without over-fetching."""
    base = max(1, int(page_limit or DEFAULT_PAGE_LIMIT))
    r = rules or {}
    eff_ord = str(r.get("order") or "default").lower()
    has_filters = any(r.get(k) for k in _FILTER_RULE_KEYS)
    low_ram = _is_low_ram_soc()
    if eff_ord in ("series_marathon", "interleave"):
        return max(base, 200 if low_ram else 400)
    if has_filters or eff_ord in ("random", "recent_first", "year", "duration", "unwatched_first"):
        return max(base, 150 if low_ram else 250)
    return base


def fetch_source_items(
    source_type: str,
    source_paths: list[str],
    limit: int = DEFAULT_PAGE_LIMIT,
    channel_id: str | None = None,
    db: Any = None,
    order: str | None = None,
    rules: dict[str, Any] | None = None,
    offset: int = 0,
    store: Any = None,
    _visited: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Resolve channel source_type + source_paths into normalized lineup items."""
    rules = rules or {}
    eff_order = str(order or rules.get("order") or "").lower()
    st_off = max(0, int(offset or 0))
    ai_items = rules.get("ai_items")
    if isinstance(ai_items, list) and ai_items:
        from .trakt import match_trakt_items_to_kodi

        matched, _ = match_trakt_items_to_kodi(ai_items)
        if eff_order not in ("", "default"):
            from .rules import apply_rules

            matched = apply_rules(matched, rules)
        return matched[st_off : st_off + limit] if limit > 0 else matched[st_off:]
    req_sort: dict[str, Any] | None = _ORDER_TO_RPC_SORT.get(eff_order)
    if req_sort is None and eff_order in ("", "default", "interleave"):
        even_n = get_setting_int("Enable_Even", 0)
        if even_n > 0 or eff_order == "interleave":
            if get_setting_bool("Enable_Even_Force_Random", False) and not get_setting_bool("Enable_Even_Force_Episode", False):
                req_sort = {"method": "random"}
            elif get_setting_bool("Enable_Even_Force_Episode", False) and eff_order == "interleave":
                req_sort = {"method": "episode", "order": "ascending"}
    multi_path = len(source_paths) > 1
    per_path_offset = st_off // max(1, len(source_paths)) if (multi_path and st_off > 0) else st_off
    per_start_ovr = per_path_offset if offset > 0 else None
    per_path_items: list[list[dict[str, Any]]] = []
    visited = set(_visited or ()) | ({channel_id} if channel_id else set())

    for idx_sp, sp in enumerate(source_paths):
        rem_paths = max(1, len(source_paths) - idx_sp)
        rem_budget = max(1, limit - sum(len(x) for x in per_path_items)) if limit > 0 else 0
        per_path_limit = max(1, (rem_budget + rem_paths - 1) // rem_paths) if (multi_path and limit > 0) else limit
        cur_items: list[dict[str, Any]] = []

        # Channel-as-source (channel://<id>): reuse another (possibly hidden) channel's lineup
        if sp.startswith("channel://"):
            ref_id = sp[len("channel://") :].strip()
            if not ref_id or ref_id in visited:
                log(f"Skipping cyclic or invalid channel source: {sp}", 1)
                continue
            if store is not None:
                ref_items = store.get_lineup(ref_id)
                if not ref_items:
                    ref_cfg = store.get_channel(ref_id)
                    if ref_cfg and ref_cfg.source_paths:
                        from .rules import apply_rules

                        raw_ref = fetch_source_items(
                            ref_cfg.source_type,
                            ref_cfg.source_paths,
                            limit=per_path_limit,
                            channel_id=ref_id,
                            db=db,
                            order=str((ref_cfg.rules or {}).get("order") or ""),
                            rules=ref_cfg.rules,
                            store=store,
                            _visited=visited | {ref_id},
                        )
                        ref_items = apply_rules(raw_ref, ref_cfg.rules)
                if ref_items:
                    cur_items.extend(
                        ref_items[per_path_offset : per_path_offset + per_path_limit]
                        if per_path_limit > 0
                        else ref_items[per_path_offset:]
                    )
                    if cur_items:
                        per_path_items.append(cur_items)
            continue
        # Handle .xsp file paths directly via server-filtered JSON-RPC
        if sp.lower().endswith(".xsp"):
            spec = load_xsp_file(sp)
            if spec:
                if req_sort:
                    spec = {**spec, "sort": req_sort}
                xsp_kw = {"start_override": per_start_ovr} if per_start_ovr is not None else {}
                cur_items.extend(_fetch_xsp_parsed(spec, per_path_limit, channel_id=channel_id, db=db, source_key=sp, **xsp_kw))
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
            if eff_order not in ("", "default"):
                from .rules import apply_rules

                matched = apply_rules(matched, rules)
            cur_items.extend(matched[per_path_offset : per_path_offset + per_path_limit] if per_path_limit > 0 else matched[per_path_offset:])
            if cur_items:
                per_path_items.append(cur_items)
            continue

        if source_type in (SRC_LIBRARY, SRC_PREDEFINED, SRC_SEASONAL):
            if sp == "movies":
                for r in _fetch_with_cursor(KodiRPC.get_movies, per_path_limit, channel_id, db, sp, sort=req_sort, start_override=per_start_ovr):
                    norm = normalize_kodi_item(r, FLAG_MOVIE)
                    if norm:
                        cur_items.append(norm)
            elif sp == "episodes":
                for r in _fetch_with_cursor(KodiRPC.get_episodes, per_path_limit, channel_id, db, sp, sort=req_sort, start_override=per_start_ovr):
                    norm = normalize_kodi_item(r, FLAG_EPISODE)
                    if norm:
                        cur_items.append(norm)
            elif sp == "musicvideos":
                for r in _fetch_with_cursor(KodiRPC.get_music_videos, per_path_limit, channel_id, db, sp, sort=req_sort, start_override=per_start_ovr):
                    norm = normalize_kodi_item(r, FLAG_MUSIC)
                    if norm:
                        cur_items.append(norm)
            elif sp == "songs":
                for r in _fetch_with_cursor(KodiRPC.get_songs, per_path_limit, channel_id, db, sp, sort=req_sort, start_override=per_start_ovr):
                    norm = normalize_kodi_item(r, FLAG_MUSIC | FLAG_RADIO)
                    if norm:
                        cur_items.append(norm)
            else:
                media = "music" if sp.startswith("musicdb://") else "video"
                dflags = (FLAG_MUSIC | FLAG_RADIO) if media == "music" else FLAG_NONE
                if "?xsp=" in sp:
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
                            xsp_kw = {"start_override": per_start_ovr} if per_start_ovr is not None else {}
                            xsp_items = _fetch_xsp_parsed(
                                {"type": xspec.get("type", "movies"), "kodi_filter": kfilter, "sort": req_sort or xspec.get("order")},
                                per_path_limit,
                                channel_id=channel_id,
                                db=db,
                                source_key=sp,
                                **xsp_kw,
                            )
                            if xsp_items:
                                cur_items.extend(xsp_items)
                                per_path_items.append(cur_items)
                                continue
                    except Exception:
                        pass
                cur_items.extend(_walk_directory(sp, media=media, limit=per_path_limit, sort=req_sort, dflags=dflags, start=per_path_offset))

        elif source_type in (SRC_XSP, SRC_PLAYLIST, SRC_PLUGIN, SRC_UPNP):
            if sp.lower().endswith(BASIC_PLAYLISTS):
                pl_items = parse_basic_playlist_file(sp)
                if pl_items:
                    sliced = pl_items[per_path_offset : per_path_offset + per_path_limit] if per_path_limit > 0 else pl_items[per_path_offset:]
                    cur_items.extend(sliced)
                    if cur_items:
                        per_path_items.append(cur_items)
                    continue
            media = "music" if sp.startswith("musicdb://") else "video"
            dflags = (FLAG_MUSIC | FLAG_RADIO) if media == "music" else FLAG_NONE
            cur_items.extend(_walk_directory(sp, media=media, limit=per_path_limit, sort=req_sort, dflags=dflags, start=per_path_offset))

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
                    with open(sp, encoding="utf-8", errors="replace") as fh:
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
    dead_paths: set[str] = set()
    if db is not None and hasattr(db, "load_dead_paths"):
        try:
            dead_paths = db.load_dead_paths()
        except Exception:
            dead_paths = set()

    if len(per_path_items) == 1:
        items = per_path_items[0]
        if dead_paths:
            items = [it for it in items if str(it.get("path") or "") not in dead_paths]
        return items[:limit] if limit > 0 else items

    path_mode = str(rules.get("path_mode") or "").lower()
    if not path_mode:
        path_mode = "interleave" if eff_order in ("", "default", "interleave", "random", "series_marathon") else "append"

    if path_mode in ("append", "sequential"):
        items = [it for seq in per_path_items for it in seq]
    else:
        if path_mode in ("balanced", "even"):
            min_len = min(len(seq) for seq in per_path_items)
            per_path_items = [seq[:min_len] for seq in per_path_items]
        if eff_order == "series_marathon":
            block = max(2, int(rules.get("marathon_count") or 4))
        else:
            block = max(
                1,
                int(
                    rules.get("interleave_count")
                    or get_setting_int("Enable_Even", 0)
                    or get_setting_int("Interleave_Set", 0)
                    or 1
                ),
            )
        repeat_short = bool(rules.get("path_repeat")) or get_setting_bool("Interleave_Repeat", False)
        items = _interleave_lists(per_path_items, block_size=block, repeat_short=repeat_short)

    if dead_paths:
        items = [it for it in items if str(it.get("path") or "") not in dead_paths]
    return items[:limit] if limit > 0 else items
