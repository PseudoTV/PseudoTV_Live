"""Fast EPG timeline scheduler for PseudoTV Live MEM Edition."""

from __future__ import annotations

import time
from typing import Any

from .constants import DEFAULT_MAX_DAYS, FLAG_LIVE
from .fillers import FillerPool, inject_fillers


def build_schedule(
    lineup: list[dict[str, Any]],
    start_ts: int | None = None,
    days: int = DEFAULT_MAX_DAYS,
    filler_pool: FillerPool | None = None,
    filler_mode: str = "",
    channel_name: str = "",
) -> list[dict[str, Any]]:
    """Build a contiguous time-slotted EPG schedule from a channel lineup."""
    if not lineup:
        return []

    now = int(start_ts if start_ts is not None else time.time())
    # Align start to 1-minute boundary for cleaner EPG grids
    cursor = now - (now % 60)
    end_ts = cursor + max(1, days) * 86400

    # Inject fillers once per cycle if configured
    cycle = inject_fillers(lineup, filler_pool, filler_mode=filler_mode)
    if not cycle:
        return []

    schedule: list[dict[str, Any]] = []
    idx = 0
    n = len(cycle)
    # Safety cap to prevent runaway loops on 1-second items
    max_entries = 10000

    while cursor < end_ts and len(schedule) < max_entries:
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
        idx += 1

    return schedule
