"""Filler (bumpers, commercials, trailers, ratings) injection for MEM Edition."""

from __future__ import annotations

import random
from typing import Any

from .constants import (
    FILLER_BUMPER,
    FILLER_COMMERCIAL,
    FILLER_RATING,
    FILLER_TRAILER,
    FLAG_FILLER,
)


class FillerPool:
    """In-memory pool of filler items keyed by filler type."""

    def __init__(self) -> None:
        self._pools: dict[str, list[dict[str, Any]]] = {
            FILLER_BUMPER: [],
            FILLER_COMMERCIAL: [],
            FILLER_TRAILER: [],
            FILLER_RATING: [],
        }

    def add_items(self, filler_type: str, items: list[dict[str, Any]]) -> None:
        bucket = self._pools.setdefault(filler_type, [])
        for item in items:
            copy = dict(item)
            copy["flags"] = int(copy.get("flags", 0)) | FLAG_FILLER
            bucket.append(copy)

    def pick(self, filler_type: str, rng: random.Random | None = None) -> dict[str, Any] | None:
        bucket = self._pools.get(filler_type)
        if not bucket:
            return None
        chooser = rng.choice if rng else random.choice
        return dict(chooser(bucket))

    def has_any(self) -> bool:
        return any(bool(v) for v in self._pools.values())


def inject_fillers(
    programmes: list[dict[str, Any]],
    pool: FillerPool | None,
    filler_mode: str = "",
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Interleave configured fillers between main programmes (before time assignment)."""
    if not programmes or pool is None or not filler_mode or not pool.has_any():
        return programmes

    rng = random.Random(seed) if seed is not None else random.Random()
    modes = {m.strip().lower() for m in filler_mode.split(",") if m.strip()}
    out: list[dict[str, Any]] = []

    for prog in programmes:
        if FILLER_BUMPER in modes:
            b = pool.pick(FILLER_BUMPER, rng)
            if b:
                out.append(b)
        if FILLER_RATING in modes:
            r = pool.pick(FILLER_RATING, rng)
            if r:
                out.append(r)

        out.append(prog)

        if FILLER_TRAILER in modes:
            t = pool.pick(FILLER_TRAILER, rng)
            if t:
                out.append(t)
        if FILLER_COMMERCIAL in modes:
            c = pool.pick(FILLER_COMMERCIAL, rng)
            if c:
                out.append(c)

    return out
