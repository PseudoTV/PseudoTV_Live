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

"""Fast EPG timeline scheduler with optional grid-padding for PseudoTV Live."""

from __future__ import annotations

import datetime
import time
from typing import Any

from .constants import DEFAULT_MAX_DAYS, FLAG_FILLER, FLAG_LIVE
from .fillers import FillerPool, inject_fillers, pack_gap_fillers
from .rules import filter_for_daypart


def _parse_hour_window(active_hours: str) -> tuple[int, int] | None:
    raw = (active_hours or "").strip()
    if "-" not in raw:
        return None
    try:
        a, b = raw.split("-", 1)
        h0 = int(a.split(":")[0].strip()) % 24
        h1 = int(b.split(":")[0].strip()) % 24
        return h0, h1
    except ValueError:
        return None


def _parse_days(days_of_week: str) -> set[str]:
    if not days_of_week:
        return set()
    return {d.strip().lower()[:3] for d in days_of_week.split(",") if d.strip()}


def _slot_in_window(ts: int, hour_win: tuple[int, int] | None, day_set: set[str]) -> bool:
    if not hour_win and not day_set:
        return True
    dt = datetime.datetime.fromtimestamp(ts)
    if day_set and dt.strftime("%a").lower()[:3] not in day_set:
        return False
    if hour_win:
        h0, h1 = hour_win
        hr = dt.hour
        if h0 <= h1:
            if not (h0 <= hr < h1):
                return False
        else:
            if not (hr >= h0 or hr < h1):
                return False
    return True


def build_schedule(
    lineup: list[dict[str, Any]],
    start_ts: int | None = None,
    days: int = DEFAULT_MAX_DAYS,
    end_ts_override: int | None = None,
    filler_pool: FillerPool | None = None,
    filler_mode: str = "",
    channel_name: str = "",
    groups: list[str] | tuple[str, ...] = (),
    grid_align_min: int = 0,
    active_hours: str = "",
    days_of_week: str = "",
    rules: dict[str, Any] | None = None,
    align_start_to_minute: bool = True,
    continue_after_path: str = "",
    continue_after_title: str = "",
) -> list[dict[str, Any]]:
    """Build a contiguous time-slotted EPG schedule from a channel lineup."""
    if not lineup:
        return []

    now = int(start_ts if start_ts is not None else time.time())
    cursor = (now - (now % 60)) if align_start_to_minute else now
    end_ts = end_ts_override if end_ts_override is not None else (cursor + max(1, days) * 86400)
    grid_sec = max(0, int(grid_align_min)) * 60

    seed_val = (rules or {}).get("seed")
    cycle = inject_fillers(
        lineup,
        filler_pool,
        filler_mode=filler_mode,
        seed=seed_val,
        rules=rules,
        channel_name=channel_name,
        groups=groups,
    )
    if not cycle:
        return []

    schedule: list[dict[str, Any]] = []
    idx = 0
    n = len(cycle)
    if continue_after_path or continue_after_title:
        matched = -1
        if continue_after_path:
            for ci, citem in enumerate(cycle):
                if citem.get("path") == continue_after_path:
                    matched = ci
                    break
        if matched < 0 and continue_after_title:
            for ci, citem in enumerate(cycle):
                if not (int(citem.get("flags", 0)) & FLAG_FILLER) and citem.get("title") == continue_after_title:
                    matched = ci
                    break
        if matched >= 0:
            idx = (matched + 1) % n
    max_entries = 12000
    hour_win = _parse_hour_window(active_hours)
    day_set = _parse_days(days_of_week)
    daypart = str((rules or {}).get("daypart") or "").strip()
    daypart_cache: dict[int, list[dict[str, Any]]] = {}

    while cursor < end_ts and len(schedule) < max_entries:
        if (hour_win or day_set) and not _slot_in_window(cursor, hour_win, day_set):
            next_hr = ((cursor // 3600) + 1) * 3600
            off_dur = max(60, min(next_hr, end_ts) - cursor)
            if schedule and schedule[-1].get("genre") == "Off-Air":
                schedule[-1]["duration"] += off_dur
            else:
                schedule.append(
                    {
                        "start": cursor,
                        "duration": off_dur,
                        "title": f"{channel_name or 'Channel'} — Off-Air",
                        "subtitle": "",
                        "plot": "Scheduled outside active broadcast hours/days.",
                        "path": "",
                        "icon": "",
                        "genre": "Off-Air",
                        "meta": {},
                        "flags": 0,
                    }
                )
            cursor += off_dur
            continue

        if daypart:
            local_hr = datetime.datetime.fromtimestamp(cursor).hour
            pool = daypart_cache.get(local_hr)
            if pool is None:
                pool = filter_for_daypart(cycle, daypart, local_hr) or cycle
                daypart_cache[local_hr] = pool
            item = pool[idx % len(pool)]
        else:
            item = cycle[idx % n]
        dur = max(30, int(item.get("duration", 1800)))
        if (item.get("flags", 0) & FLAG_LIVE) and dur < 1800:
            dur = 3600

        schedule.append(
            {
                "start": cursor,
                "duration": dur,
                "title": item.get("title") or channel_name or "Program",
                "subtitle": item.get("subtitle", ""),
                "plot": item.get("plot", ""),
                "path": item.get("path", ""),
                "icon": item.get("icon", ""),
                "genre": item.get("genre", ""),
                "meta": item.get("meta") or {},
                "flags": int(item.get("flags", 0)),
            }
        )
        cursor += dur

        # TV network grid alignment (fixed grid_align_min, or auto post-roll rounding for real-TV start times)
        eff_grid_sec = grid_sec
        if eff_grid_sec <= 0 and filler_pool is not None and dur >= 600:
            # Auto post-roll rounding: <=15m->15m, <=30m->30m, >30m->60m when post-roll fillers are active
            from .fillers import describe_filler_plan
            fplan = describe_filler_plan(filler_mode, rules)
            if fplan.get("post_types"):
                eff_grid_sec = 900 if dur <= 900 else (1800 if dur <= 1800 else 3600)
        if eff_grid_sec > 0 and (cursor % eff_grid_sec) != 0 and cursor < end_ts and not (int(item.get("flags", 0)) & FLAG_FILLER):
            rem = min(eff_grid_sec - (cursor % eff_grid_sec), end_ts - cursor)
            if rem > 0:
                from .fillers import describe_filler_plan
                post_ch = describe_filler_plan(filler_mode, rules).get("post_chance", 100)
                gap_fillers = pack_gap_fillers(
                    filler_pool,
                    rem,
                    filler_mode=filler_mode,
                    prog=schedule[-1],
                    seed=seed_val,
                    channel_name=channel_name,
                    groups=groups,
                    root_chance=post_ch,
                )
                for gf in gap_fillers:
                    gdur = max(1, int(gf.get("duration") or 30))
                    schedule.append(
                        {
                            "start": cursor,
                            "duration": gdur,
                            "title": gf.get("title") or "Intermission",
                            "subtitle": gf.get("subtitle", ""),
                            "plot": gf.get("plot", ""),
                            "path": gf.get("path", ""),
                            "icon": gf.get("icon", ""),
                            "genre": gf.get("genre") or "Intermission",
                            "meta": gf.get("meta") or {},
                            "flags": int(gf.get("flags", FLAG_FILLER)),
                        }
                    )
                    cursor += gdur
                    rem -= gdur
                if gap_fillers and rem > 0:
                    schedule[-1]["duration"] += rem
                    cursor += rem

        idx += 1

    return schedule
