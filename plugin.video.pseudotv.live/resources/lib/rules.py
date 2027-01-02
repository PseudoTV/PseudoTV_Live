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

"""Comprehensive channel rules engine (Build, Schedule, Player, Overlay, Serve) for PseudoTV Live."""

from __future__ import annotations

import random
from collections import defaultdict
import time
from typing import Any

from .constants import FLAG_MOVIE
from .kodi_compat import get_setting_bool, get_setting_int

_RATING_RANK = {
    "TV-Y": 1,
    "TV-G": 1,
    "G": 1,
    "TV-Y7": 2,
    "TV-PG": 2,
    "PG": 2,
    "PG-13": 3,
    "TV-14": 3,
    "R": 4,
    "TV-MA": 4,
    "NC-17": 5,
}

_EXTRAS_RE_TOKENS = ("-trailer", "/extras/", "\\extras\\", "featurette", "behind the scenes")
_3D_TOKENS = (".3d.", " 3d ", ".sbs.", ".hsbs.", ".htab.")


def _rating_level(mpaa: str) -> int:
    if not mpaa:
        return 0
    norm = mpaa.upper().replace("RATED ", "").strip()
    for code, lvl in _RATING_RANK.items():
        if norm == code or norm.endswith(f" {code}"):
            return lvl
    return 0


_RES_RANK = {"sd": 1, "480p": 1, "576p": 1, "720p": 2, "1080p": 3, "4k": 4, "2160p": 4}


def apply_rules(items: list[dict[str, Any]], rules: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Apply channel & global build/ordering/spacing rules."""
    if not items:
        return []
    rules = rules or {}
    out = list(items)

    # Global media hygiene filters (overridable per-channel)
    inc_extras = False if rules.get("exclude_extras") else rules.get("include_extras", get_setting_bool("Enable_Extras", False))
    inc_strms = False if rules.get("exclude_strm") else rules.get("include_strms", get_setting_bool("Enable_Strms", False))
    inc_3d = False if rules.get("exclude_3d") else rules.get("include_3d", get_setting_bool("Enable_3D", False))

    if not inc_strms:
        out = [i for i in out if not (i.get("path") or "").lower().endswith(".strm")]
    if not inc_extras:
        out = [
            i
            for i in out
            if not any(tok in (i.get("path") or "").lower() for tok in _EXTRAS_RE_TOKENS)
        ]
    if not inc_3d:
        out = [
            i
            for i in out
            if not any(tok in (i.get("path") or "").lower() for tok in _3D_TOKENS)
        ]

    if rules.get("exclude_watched"):
        out = [i for i in out if int((i.get("meta") or {}).get("playcount", 0)) == 0]
    elif rules.get("only_watched"):
        out = [i for i in out if int((i.get("meta") or {}).get("playcount", 0)) > 0]

    min_res = str(rules.get("min_resolution") or "").strip().lower()
    max_res = str(rules.get("max_resolution") or "").strip().lower()
    if min_res in _RES_RANK:
        min_rank = _RES_RANK[min_res]
        out = [
            i
            for i in out
            if _RES_RANK.get(str((i.get("meta") or {}).get("resolution") or "sd").lower(), 1) >= min_rank
        ]
    if max_res in _RES_RANK:
        max_rank = _RES_RANK[max_res]
        out = [
            i
            for i in out
            if _RES_RANK.get(str((i.get("meta") or {}).get("resolution") or "sd").lower(), 1) <= max_rank
        ]

    excl_specials = False if rules.get("include_specials") else rules.get("exclude_specials", get_setting_bool("Ignore_Specials", True))
    if excl_specials:
        out = [
            i
            for i in out
            if (i.get("meta") or {}).get("season") is None or int((i.get("meta") or {}).get("season", 1)) != 0
        ]

    year_min = int(rules.get("year_min", 0) or 0)
    year_max = int(rules.get("year_max", 0) or 0)
    strict_aired = bool(rules.get("strict_aired_year"))
    if year_min > 0 or year_max > 0:
        def _item_year(it: dict[str, Any]) -> int:
            m = it.get("meta") or {}
            if strict_aired:
                return int(m.get("aired_year") or m.get("year", 0) or 0)
            return int(m.get("year", 0) or 0)

        if year_min > 0:
            out = [i for i in out if _item_year(i) >= year_min]
        if year_max > 0:
            out = [i for i in out if 0 < _item_year(i) <= year_max]

    rating_min = float(rules.get("rating_min", 0) or 0)
    if rating_min > 0:
        out = [i for i in out if float((i.get("meta") or {}).get("rating", 0) or 0) >= rating_min]

    min_dur = int(rules.get("min_duration", 0) or 0)
    max_dur = int(rules.get("max_duration", 0) or 0)
    if min_dur > 0:
        out = [i for i in out if int(i.get("duration", 0)) >= min_dur]
    if max_dur > 0:
        out = [i for i in out if int(i.get("duration", 0)) <= max_dur]

    def _parse_kws(val: Any) -> list[str]:
        if isinstance(val, (list, tuple)):
            raw_parts = [str(x) for x in val]
        else:
            raw_parts = str(val or "").split(",")
        return [p.strip().lower() for p in raw_parts if p.strip()]

    def _item_text(it: dict[str, Any]) -> str:
        return (
            f"{it.get('title', '')} {it.get('subtitle', '')} "
            f"{it.get('show', '')} {it.get('path', '')} {it.get('plot', '')}"
        ).lower()

    kw_inc = _parse_kws(rules.get("keyword_include", ""))
    if kw_inc:
        out = [i for i in out if any(k in _item_text(i) for k in kw_inc)]

    kw_exc = _parse_kws(rules.get("keyword_exclude", ""))
    if kw_exc:
        out = [i for i in out if not any(k in _item_text(i) for k in kw_exc)]

    rating_max = str(rules.get("rating_max", "")).strip().upper()
    if rating_max in _RATING_RANK:
        max_lvl = _RATING_RANK[rating_max]
        out = [
            i
            for i in out
            if _rating_level(str((i.get("meta") or {}).get("mpaa", ""))) <= max_lvl
        ]

    inc_genres = {str(g).strip().lower() for g in (rules.get("include_genres") or []) if str(g).strip()}
    if inc_genres:
        out = [
            i
            for i in out
            if any(g.strip().lower() in inc_genres for g in str(i.get("genre") or "").replace(",", "/").split("/") if g.strip())
        ]

    exc_genres = {str(g).strip().lower() for g in (rules.get("exclude_genres") or []) if str(g).strip()}
    if exc_genres:
        out = [
            i
            for i in out
            if not any(g.strip().lower() in exc_genres for g in str(i.get("genre") or "").replace(",", "/").split("/") if g.strip())
        ]

    if rules.get("deduplicate", not bool(rules.get("path_repeat"))):
        seen: set[str] = set()
        deduped: list[dict[str, Any]] = []
        for i in out:
            p = i.get("path", "")
            if p not in seen:
                seen.add(p)
                deduped.append(i)
        out = deduped

    order = str(rules.get("order", "default")).lower()
    even_n = get_setting_int("Enable_Even", 0)
    interleave_block = max(1, int(rules.get("interleave_count") or even_n or get_setting_int("Interleave_Set", 0) or 1))
    multipath_interleaved = bool(rules.get("_multipath_interleaved"))
    rng = random.Random(rules.get("seed")) if rules.get("seed") is not None else random

    if order == "default" and even_n > 1 and not multipath_interleaved:
        distinct_tv = {i.get("title") for i in out if not (int(i.get("flags", 0)) & FLAG_MOVIE)}
        if len(distinct_tv) > 1:
            order = "interleave"

    if order == "random":
        rng.shuffle(out)
    elif order == "episode":
        out.sort(key=_episode_sort_key)
    elif order == "series_marathon":
        out.sort(key=_episode_sort_key)
        block = max(2, int(rules.get("marathon_count", 4) or 4))
        out = _interleave_by_title(out, block_size=block)
    elif order == "unwatched_first":
        out.sort(
            key=lambda i: (
                1 if int((i.get("meta") or {}).get("playcount", 0)) > 0 else 0,
                _episode_sort_key(i),
            )
        )
    elif order == "recent_first":
        out.sort(
            key=lambda i: str(
                (i.get("meta") or {}).get("dateadded")
                or (i.get("meta") or {}).get("aired")
                or (i.get("meta") or {}).get("premiered")
                or (i.get("meta") or {}).get("year")
                or ""
            ),
            reverse=True,
        )
    elif order == "year":
        out.sort(key=lambda i: int((i.get("meta") or {}).get("year", 0)))
    elif order == "duration":
        out.sort(key=lambda i: int(i.get("duration", 0)))
    elif order == "interleave":
        if get_setting_bool("Enable_Even_Force_Random", False) and not get_setting_bool("Enable_Even_Force_Episode", False):
            rng.shuffle(out)
        elif not multipath_interleaved:
            out.sort(key=_episode_sort_key)
            out = _interleave_by_title(out, block_size=interleave_block)

    # Studio / network include & exclude filters
    inc_studios = _parse_kws(rules.get("include_studios"))
    exc_studios = _parse_kws(rules.get("exclude_studios"))
    if inc_studios:
        out = [
            i
            for i in out
            if any(s in str((i.get("meta") or {}).get("studio") or "").lower() for s in inc_studios)
        ]
    if exc_studios:
        out = [
            i
            for i in out
            if not any(s in str((i.get("meta") or {}).get("studio") or "").lower() for s in exc_studios)
        ]

    # Daypart filter
    daypart = str(rules.get("daypart") or "").strip().lower()
    if daypart in ("day_family", "night_mature", "late_night"):
        out = filter_for_daypart(out, daypart, time.localtime().tm_hour)

    # Programme spacing rule: prevent same show/title within N consecutive slots when possible
    min_spacing = int(rules.get("programme_spacing", 0) or 0)
    if min_spacing > 0 and len(out) > min_spacing + 1:
        out = _enforce_spacing(out, min_spacing)

    max_items = int(rules.get("max_items", 0) or 0)
    if max_items > 0:
        out = out[:max_items]

    return out


def filter_for_daypart(items: list[dict[str, Any]], daypart: str, hour_local: int) -> list[dict[str, Any]]:
    """Filter or prioritize items matching a channel's daypart rule at hour_local (0-23)."""
    if not daypart or not items:
        return items
    dp = daypart.lower()
    if dp == "day_family" and 6 <= hour_local < 20:
        fam = [i for i in items if _rating_level(str((i.get("meta") or {}).get("mpaa", ""))) <= 2]
        return fam or items
    if dp in ("night_mature", "late_night") and (hour_local >= 21 or hour_local < 5):
        mat = [i for i in items if _rating_level(str((i.get("meta") or {}).get("mpaa", ""))) >= 3]
        return mat or items
    return items


def _enforce_spacing(items: list[dict[str, Any]], gap: int) -> list[dict[str, Any]]:
    pool = list(items)
    result: list[dict[str, Any]] = []
    recent: list[str] = []
    while pool:
        picked_idx = 0
        for idx, cand in enumerate(pool):
            t = cand.get("title", "")
            if t not in recent:
                picked_idx = idx
                break
        chosen = pool.pop(picked_idx)
        result.append(chosen)
        recent.append(chosen.get("title", ""))
        if len(recent) > gap:
            recent.pop(0)
    return result


def _episode_sort_key(item: dict[str, Any]) -> tuple[str, int, int]:
    meta = item.get("meta") or {}
    return (
        (item.get("title") or "").lower(),
        int(meta.get("season", 0)),
        int(meta.get("episode", 0)),
    )


def _interleave_by_title(items: list[dict[str, Any]], block_size: int = 1) -> list[dict[str, Any]]:
    """Round-robin interleave items grouped by title in chunks of block_size."""
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        buckets[item.get("title") or ""].append(item)

    result: list[dict[str, Any]] = []
    keys = list(buckets.keys())
    idx = 0
    while buckets and keys:
        k = keys[idx % len(keys)]
        bucket = buckets.get(k)
        if bucket:
            for _ in range(min(block_size, len(bucket))):
                result.append(bucket.pop(0))
            if not bucket:
                del buckets[k]
                keys.remove(k)
                if not keys:
                    break
                continue
        idx += 1
    return result
