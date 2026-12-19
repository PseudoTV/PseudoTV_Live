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

"""Lightweight Kodi/MPlayer .edl sidecar parser for mid-roll breaks and intro skipping."""

from __future__ import annotations

import os
from typing import Any

from .kodi_compat import IN_KODI

try:
    import xbmcvfs  # type: ignore
except ImportError:
    xbmcvfs = None  # type: ignore


def _edl_path_for(media_path: str) -> str:
    if not media_path or media_path.startswith(("http://", "https://", "plugin://", "videodb://", "musicdb://")):
        return ""
    stem, _ext = os.path.splitext(media_path)
    return f"{stem}.edl" if stem else ""


def parse_edl(media_path: str) -> list[tuple[float, float, int]]:
    """Parse `<media>.edl` into `[(start_sec, end_sec, action), ...]`."""
    edl_path = _edl_path_for(media_path)
    if not edl_path:
        return []

    raw = ""
    if os.path.isfile(edl_path):
        try:
            with open(edl_path, "r", encoding="utf-8", errors="replace") as fh:
                raw = fh.read()
        except OSError:
            return []
    elif IN_KODI and xbmcvfs is not None:
        try:
            if xbmcvfs.exists(edl_path):
                fh = xbmcvfs.File(edl_path)
                try:
                    raw = fh.read()
                finally:
                    fh.close()
        except Exception:
            return []
    else:
        return []

    entries: list[tuple[float, float, int]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            start = float(parts[0])
            end = float(parts[1])
            action = int(parts[2])
        except ValueError:
            continue
        if end >= start >= 0:
            entries.append((start, end, action))
    return entries


def get_edl_midroll_points(media_path: str, duration: int) -> list[int]:
    """Return sorted EDL commercial-break timestamps (action == 3) inside a programme."""
    if duration < 180:
        return []
    pts = [
        int(start)
        for start, _end, action in parse_edl(media_path)
        if action == 3 and 60 < start < (duration - 60)
    ]
    return sorted(set(pts))


def get_edl_intro_skip_target(media_path: str, pos_sec: float, max_window: int = 300) -> float:
    """If `pos_sec` sits inside an EDL intro/cut segment near start, return its end timestamp."""
    if pos_sec < 0 or max_window <= 0:
        return 0.0
    for start, end, action in parse_edl(media_path):
        if action in (0, 3) and start <= max_window and start <= pos_sec < end and (end - start) >= 3:
            return float(end)
    return 0.0
