"""Channel rules engine for PseudoTV Live MEM Edition."""

from __future__ import annotations

import random
from collections import defaultdict
from typing import Any


def apply_rules(items: list[dict[str, Any]], rules: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Apply channel rules (filtering, deduplication, ordering, interleaving, limits)."""
    if not items:
        return []
    if not rules:
        return list(items)

    out = list(items)

    if rules.get("exclude_watched"):
        out = [i for i in out if int((i.get("meta") or {}).get("playcount", 0)) == 0]

    min_dur = int(rules.get("min_duration", 0) or 0)
    max_dur = int(rules.get("max_duration", 0) or 0)
    if min_dur > 0:
        out = [i for i in out if int(i.get("duration", 0)) >= min_dur]
    if max_dur > 0:
        out = [i for i in out if int(i.get("duration", 0)) <= max_dur]

    if rules.get("deduplicate", True):
        seen: set[str] = set()
        deduped: list[dict[str, Any]] = []
        for i in out:
            p = i.get("path", "")
            if p not in seen:
                seen.add(p)
                deduped.append(i)
        out = deduped

    order = rules.get("order", "default")
    if order == "random":
        seed = rules.get("seed")
        rng = random.Random(seed) if seed is not None else random
        rng.shuffle(out)
    elif order == "episode":
        out.sort(
            key=lambda i: (
                (i.get("title") or "").lower(),
                int((i.get("meta") or {}).get("season", 0)),
                int((i.get("meta") or {}).get("episode", 0)),
            )
        )
    elif order == "year":
        out.sort(key=lambda i: int((i.get("meta") or {}).get("year", 0)))
    elif order == "duration":
        out.sort(key=lambda i: int(i.get("duration", 0)))
    elif order == "interleave":
        out = _interleave_by_title(out)

    max_items = int(rules.get("max_items", 0) or 0)
    if max_items > 0:
        out = out[:max_items]

    return out


def _interleave_by_title(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Round-robin interleave items grouped by title (e.g. TV show name)."""
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        buckets[item.get("title") or ""].append(item)

    result: list[dict[str, Any]] = []
    keys = list(buckets.keys())
    idx = 0
    while buckets:
        k = keys[idx % len(keys)]
        bucket = buckets.get(k)
        if bucket:
            result.append(bucket.pop(0))
            if not bucket:
                del buckets[k]
                keys.remove(k)
                if not keys:
                    break
                continue
        idx += 1
    return result
