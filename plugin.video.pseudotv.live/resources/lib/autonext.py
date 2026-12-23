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

"""Auto-next playback resolution, one-shot override handoff, and PVR channel mapping."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from .constants import (
    DEFAULT_SEEK_THRESHOLD,
    DEFAULT_SEEK_TOLERANCE,
    FLAG_LIVE,
    IPTV_SIMPLE_ID,
    PROP_AUTONEXT_OVERRIDE,
)
from .kodi_compat import IN_KODI, clear_property, get_property, log, set_property
from .kodi_rpc import KodiRPC

AUTONEXT_OVERRIDE_TTL_SEC = 15.0
AUTONEXT_DELAY_SEC = 0.35


def _compute_live_offset(
    programme: dict[str, Any],
    now_ts: int,
    tolerance_sec: int,
    threshold_pct: int,
) -> int:
    if int(programme.get("flags", 0)) & FLAG_LIVE:
        return 0
    start = int(programme.get("start", now_ts))
    dur = max(1, int(programme.get("duration", 1)))
    offset = max(0, now_ts - start)
    if offset <= tolerance_sec:
        return 0
    if (offset * 100.0 / dur) >= threshold_pct:
        return 0
    return offset


def compute_next_seek(
    next_prog: dict[str, Any],
    now_ts: int | None = None,
    tolerance_sec: int = DEFAULT_SEEK_TOLERANCE,
    threshold_pct: int = DEFAULT_SEEK_THRESHOLD,
) -> int:
    """Compute seek offset for the next scheduled programme (0 on early end)."""
    if not next_prog:
        return 0
    dur = int(next_prog.get("duration") or 0)
    base_offset = max(0, int(next_prog.get("start_offset") or 0))
    if dur > 0:
        base_offset = min(base_offset, max(0, dur - 1))
    if int(next_prog.get("flags", 0)) & FLAG_LIVE:
        return base_offset
    ts = int(now_ts if now_ts is not None else time.time())
    start = int(next_prog.get("start") or 0)
    if start <= 0 or ts < start:
        return base_offset
    seek = _compute_live_offset(next_prog, ts, tolerance_sec, threshold_pct) + base_offset
    return min(seek, max(0, dur - 1)) if dur > 0 else seek


def _is_playable_programme(prog: dict[str, Any] | None) -> bool:
    if not prog or not str(prog.get("path") or "").strip():
        return False
    if str(prog.get("genre") or "").strip().lower() == "off-air":
        return False
    return True


def resolve_next_programme(
    curr_at_start: dict[str, Any] | None,
    upnext_at_start: list[dict[str, Any]] | None,
    curr_at_now: dict[str, Any] | None,
    upnext_at_now: list[dict[str, Any]] | None,
    played_file: str = "",
    prog_start: int = 0,
) -> dict[str, Any] | None:
    """Select the exact scheduled successor programme, handling early ends and overruns."""
    cand: dict[str, Any] | None = None
    if upnext_at_start:
        cand = upnext_at_start[0]
    elif curr_at_now:
        now_start = int(curr_at_now.get("start") or 0)
        if prog_start > 0 and now_start > prog_start:
            cand = curr_at_now
        elif played_file and curr_at_now.get("path") == played_file and upnext_at_now:
            cand = upnext_at_now[0]
        elif upnext_at_now:
            cand = upnext_at_now[0]
        elif played_file and curr_at_now.get("path") != played_file:
            # A different show is airing and no successor is listed — but only
            # when we know what we just played. Guessing with an empty
            # played_file could re-select the just-finished programme and
            # replay it instead of advancing.
            cand = curr_at_now
    elif upnext_at_now:
        cand = upnext_at_now[0]

    return cand if _is_playable_programme(cand) else None


def build_override_payload(
    channel_id: str,
    next_prog: dict[str, Any],
    seek_seconds: int = 0,
    direct: bool = False,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Create a short-lived one-shot override record for the next plugin tune."""
    ts = float(now_ts if now_ts is not None else time.time())
    return {
        "chid": str(channel_id),
        "token": uuid.uuid4().hex[:12],
        "exp": ts + AUTONEXT_OVERRIDE_TTL_SEC,
        "start": int(next_prog.get("start") or 0),
        "duration": int(next_prog.get("duration") or 0),
        "path": str(next_prog.get("path") or ""),
        "title": str(next_prog.get("title") or ""),
        "subtitle": str(next_prog.get("subtitle") or ""),
        "plot": str(next_prog.get("plot") or ""),
        "icon": str(next_prog.get("icon") or ""),
        "seek": max(0, int(seek_seconds)),
        "direct": bool(direct),
    }


def write_override(payload: dict[str, Any]) -> None:
    set_property(PROP_AUTONEXT_OVERRIDE, json.dumps(payload, separators=(",", ":")))


def _clear_override_if_unchanged(raw: str) -> None:
    """Clear the override only if it still holds the payload we just read (never clobber a newer write)."""
    if get_property(PROP_AUTONEXT_OVERRIDE) == raw:
        clear_property(PROP_AUTONEXT_OVERRIDE)


def consume_override(channel_id: str, now_ts: float | None = None) -> dict[str, Any] | None:
    """Validate and consume a one-shot auto-next override from Window(10000)."""
    raw = get_property(PROP_AUTONEXT_OVERRIDE)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except Exception:
        _clear_override_if_unchanged(raw)
        return None
    if not isinstance(data, dict):
        _clear_override_if_unchanged(raw)
        return None

    ts = float(now_ts if now_ts is not None else time.time())
    exp = float(data.get("exp") or 0)
    if exp < ts:
        _clear_override_if_unchanged(raw)
        return None
    if str(data.get("chid") or "") != str(channel_id):
        return None
    path = str(data.get("path") or "").strip()
    if not path:
        _clear_override_if_unchanged(raw)
        return None

    _clear_override_if_unchanged(raw)
    start_ts = int(data.get("start") or 0)
    dur = int(data.get("duration") or 0)
    return {
        "path": path,
        "title": str(data.get("title") or ""),
        "subtitle": str(data.get("subtitle") or ""),
        "plot": str(data.get("plot") or ""),
        "icon": str(data.get("icon") or ""),
        "duration": dur,
        "seek_seconds": max(0, int(data.get("seek") or 0)),
        "direct": bool(data.get("direct")),
        "programme": {
            "start": start_ts,
            "duration": dur,
            "path": path,
            "title": str(data.get("title") or ""),
        },
    }


def _split_ch_num(num: float) -> tuple[int, int]:
    whole = int(num)
    frac = int(round((float(num) - whole) * 100))
    return whole, frac


def match_pvr_channel_id(
    pvr_channels: list[dict[str, Any]],
    eff_num: float,
    ch_name: str,
    guide_label: str = "",
    iptv_client_ids: set[int] | None = None,
) -> int | None:
    """Match a PseudoTV channel to its Kodi PVR channelid cleanly."""
    if not pvr_channels:
        return None

    pool = pvr_channels
    if iptv_client_ids:
        filtered = [c for c in pvr_channels if c.get("clientid") in iptv_client_ids]
        if filtered:
            pool = filtered

    target_whole, target_sub = _split_ch_num(eff_num)
    disp_name = f"{guide_label} {ch_name}".strip() if guide_label else ch_name
    norm_targets = {n.strip().lower() for n in (disp_name, ch_name) if n and n.strip()}

    def _c_name(c: dict[str, Any]) -> str:
        return str(c.get("channel") or c.get("label") or "").strip().lower()

    num_matches: list[dict[str, Any]] = []
    for c in pool:
        c_whole = int(c.get("channelnumber", -1))
        c_sub = int(c.get("subchannelnumber", 0))
        if c_whole == target_whole and c_sub == target_sub:
            num_matches.append(c)

    if len(num_matches) == 1:
        cand = num_matches[0]
        if not norm_targets or _c_name(cand) in norm_targets:
            return int(cand["channelid"])
    if len(num_matches) > 1 and norm_targets:
        named = [c for c in num_matches if _c_name(c) in norm_targets]
        if len(named) == 1:
            return int(named[0]["channelid"])
        return None

    if norm_targets:
        name_matches = [c for c in pool if _c_name(c) in norm_targets]
        if len(name_matches) == 1:
            return int(name_matches[0]["channelid"])
        if len(name_matches) > 1:
            sub_num = [
                c for c in name_matches
                if int(c.get("channelnumber", -1)) == target_whole and int(c.get("subchannelnumber", 0)) == target_sub
            ]
            if len(sub_num) == 1:
                return int(sub_num[0]["channelid"])
    if len(num_matches) == 1 and not norm_targets:
        return int(num_matches[0]["channelid"])
    return None


class PVRChannelMapper:
    """Cached mapper from PseudoTV channel config to Kodi PVR channelid."""

    def __init__(self, ttl_sec: float = 120.0) -> None:
        self.ttl_sec = ttl_sec
        self._cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._client_ids: set[int] | None = None
        self._clients_ts: float = 0.0

    def clear(self) -> None:
        self._cache.clear()
        self._client_ids = None
        self._clients_ts = 0.0

    def _get_iptv_client_ids(self) -> set[int]:
        now = time.monotonic()
        if self._client_ids is not None and (now - self._clients_ts) < self.ttl_sec:
            return self._client_ids
        ids: set[int] = set()
        if IN_KODI:
            res = KodiRPC.call("PVR.GetClients", {"properties": ["addonid"]})
            for cl in res.get("clients") or []:
                if str(cl.get("addonid") or "") == IPTV_SIMPLE_ID and cl.get("clientid") is not None:
                    ids.add(int(cl["clientid"]))
        self._client_ids = ids
        self._clients_ts = now
        return ids

    def _get_group_channels(self, group_id: str) -> list[dict[str, Any]]:
        now = time.monotonic()
        hit = self._cache.get(group_id)
        if hit is not None and (now - hit[0]) < self.ttl_sec:
            return hit[1]
        chans: list[dict[str, Any]] = []
        if IN_KODI:
            res = KodiRPC.call(
                "PVR.GetChannels",
                {
                    "channelgroupid": group_id,
                    "properties": ["channel", "channelnumber", "subchannelnumber", "clientid"],
                    "limits": {"start": 0, "end": 1000},
                },
            )
            chans = res.get("channels") or []
        self._cache[group_id] = (now, chans)
        return chans

    def resolve(
        self,
        channel_id: str,
        ch_name: str,
        store: Any = None,
        is_radio: bool = False,
    ) -> int | None:
        if not IN_KODI:
            return None
        cfg = store.get_channel(channel_id) if store is not None else None
        eff_num = float((cfg.rules or {}).get("renumber") or cfg.number) if cfg else -1.0
        guide_label = str((cfg.rules or {}).get("guide_label") or "") if cfg else ""
        resolved_name = cfg.name if cfg else ch_name
        group_id = "allradio" if (cfg.radio if cfg else is_radio) else "alltv"
        client_ids = self._get_iptv_client_ids()
        pvr_id = match_pvr_channel_id(
            self._get_group_channels(group_id),
            eff_num,
            resolved_name,
            guide_label=guide_label,
            iptv_client_ids=client_ids,
        )
        if pvr_id is None:
            # Refresh once on miss in case PVR just reloaded
            self._cache.pop(group_id, None)
            pvr_id = match_pvr_channel_id(
                self._get_group_channels(group_id),
                eff_num,
                resolved_name,
                guide_label=guide_label,
                iptv_client_ids=client_ids,
            )
        if pvr_id is None:
            log(f"AutoNext PVR channel lookup missed for {channel_id} ({resolved_name})", -1)
        return pvr_id
