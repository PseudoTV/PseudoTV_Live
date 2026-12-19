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

from .constants import DEFAULT_MAX_DAYS, FILLER_COMMERCIAL, FLAG_LIVE
from .fillers import FillerPool, inject_fillers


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
    grid_align_min: int = 0,
    active_hours: str = "",
    days_of_week: str = "",
    rules: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build a contiguous time-slotted EPG schedule from a channel lineup."""
    if not lineup:
        return []

    now = int(start_ts if start_ts is not None else time.time())
    cursor = now - (now % 60)
    end_ts = end_ts_override if end_ts_override is not None else (cursor + max(1, days) * 86400)
    grid_sec = max(0, int(grid_align_min)) * 60

    cycle = inject_fillers(lineup, filler_pool, filler_mode=filler_mode, rules=rules)
    if not cycle:
        return []

    schedule: list[dict[str, Any]] = []
    idx = 0
    n = len(cycle)
    max_entries = 12000
    hour_win = _parse_hour_window(active_hours)
    day_set = _parse_days(days_of_week)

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

        # Optional TV grid alignment (e.g. pad to next 15/30 min boundary)
        if grid_sec > 0 and (cursor % grid_sec) != 0 and cursor < end_ts:
            rem = grid_sec - (cursor % grid_sec)
            filler = filler_pool.pick(FILLER_COMMERCIAL) if filler_pool else None
            if filler:
                schedule.append(
                    {
                        "start": cursor,
                        "duration": rem,
                        "title": filler.get("title") or "Intermission",
                        "subtitle": "",
                        "plot": "",
                        "path": filler.get("path", ""),
                        "icon": filler.get("icon", ""),
                        "genre": "Intermission",
                        "meta": {},
                        "flags": int(filler.get("flags", 0)),
                    }
                )
                cursor += rem
            else:
                # Pad the preceding programme slot cleanly to grid boundary
                schedule[-1]["duration"] += rem
                cursor += rem

        idx += 1

    return schedule
