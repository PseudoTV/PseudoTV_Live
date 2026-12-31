#   Copyright (C) 2026 Lunatixz
#
# This file is part of PseudoTV Live.
#
# PseudoTV Live is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
# -*- coding: utf-8 -*-

"""TrailerDB.org scraper and metadata parser for PseudoTV Live fillers."""

from __future__ import annotations

import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from .kodi_compat import log, youtube_plugin_url

_BASE_DATA = "https://trailerdb.org/data"


def _quality_to_res(quality: Any) -> str:
    try:
        q = int(quality or 0)
    except (TypeError, ValueError):
        return ""
    if q >= 2160:
        return "4k"
    if q >= 1080:
        return "1080p"
    if q >= 720:
        return "720p"
    if q > 0:
        return "sd"
    return ""


def _parse_trailerdb_movie(
    mv: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split a TrailerDB movie JSON payload into (trailers, featurettes_and_clips)."""
    if not isinstance(mv, dict):
        return [], []
    m_title = str(mv.get("title") or mv.get("original_title") or "Movie").strip()
    genres = [str(g).strip() for g in (mv.get("genres") or []) if str(g).strip()]
    year = int(mv.get("year") or 0)
    poster = str(mv.get("poster_path") or "").strip()
    icon = f"https://image.tmdb.org/t/p/w500{poster}" if poster.startswith("/") else poster

    trailers: list[dict[str, Any]] = []
    extras: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for v in mv.get("trailers") or []:
        if not isinstance(v, dict):
            continue
        yid = str(v.get("youtube_id") or "").strip()
        if not yid or yid in seen_ids:
            continue
        lang = str(v.get("language") or "").strip().lower()
        if lang and lang not in ("en", "en-us", "en-gb"):
            continue
        seen_ids.add(yid)
        v_type = str(v.get("type") or "trailer").strip().lower()
        v_title = str(v.get("title") or v_type.title()).strip()
        channel_net = str(v.get("channel_name") or "").strip()
        dur = int(v.get("duration") or 0) or (120 if v_type == "trailer" else 60)
        res = _quality_to_res(v.get("quality"))
        tags = list(dict.fromkeys([*genres, *([channel_net] if channel_net else []), *([res] if res else [])]))
        entry = {
            "title": f"{m_title} — {v_title}",
            "path": youtube_plugin_url(yid),
            "duration": dur,
            "source": "trailerdb",
            "icon": icon,
            "genres": genres or ["Trailer" if v_type == "trailer" else "Commercial"],
            "genre": genres[0] if genres else ("Trailer" if v_type == "trailer" else "Commercial"),
            "studios": [channel_net] if channel_net else [],
            "network": channel_net,
            "resolution": res,
            "year": year,
            "release_date": str(mv.get("release_date") or mv.get("release") or ""),
            "tags": tags,
            "is_root": len(tags) == 0,
        }
        if v_type == "trailer":
            trailers.append(entry)
        else:
            extras.append(entry)
    return trailers, extras


def fetch_trailerdb_media(
    max_movies: int = 40,
    coming_soon: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch trending movies from TrailerDB.org and return (trailers, featurettes_and_clips)."""
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        req = urllib.request.Request(f"{_BASE_DATA}/trending.json", headers=headers)
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            trending = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:
        log(f"TrailerDB trending fetch failed: {exc}", 1)
        return [], []

    rows = [r for r in (trending if isinstance(trending, list) else []) if isinstance(r, dict)]
    if coming_soon and rows:
        import time as _time
        cur_yr = int(_time.strftime("%Y"))
        today_iso = _time.strftime("%Y-%m-%d")
        rows.sort(
            key=lambda r: (
                1 if str(r.get("release_date") or "")[:10] > today_iso else 0,
                1 if int(r.get("year") or 0) >= cur_yr else 0,
                int(r.get("year") or 0),
            ),
            reverse=True,
        )

    imdb_ids: list[str] = []
    seen: set[str] = set()
    for row in rows:
        iid = str(row.get("imdb_id") or "").strip()
        if iid and iid not in seen:
            seen.add(iid)
            imdb_ids.append(iid)
        if len(imdb_ids) >= max(1, int(max_movies)):
            break
    if not imdb_ids:
        return [], []

    def _fetch_movie(iid: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        try:
            r = urllib.request.Request(f"{_BASE_DATA}/movie/{iid}.json", headers=headers)
            with urllib.request.urlopen(r, timeout=6.0) as resp:
                mv = json.loads(resp.read().decode("utf-8", "replace"))
            return _parse_trailerdb_movie(mv)
        except Exception:
            return [], []

    all_trailers: list[dict[str, Any]] = []
    all_extras: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=6) as pool_ex:
        futs = [pool_ex.submit(_fetch_movie, iid) for iid in imdb_ids]
        for fut in as_completed(futs):
            trs, exs = fut.result()
            all_trailers.extend(trs)
            all_extras.extend(exs)
    return all_trailers, all_extras
