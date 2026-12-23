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

"""Concurrent, O(1)-horizon-checked incremental channel builder for PseudoTV Live."""

from __future__ import annotations

import datetime
import gc
import os
import platform
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from .constants import (
    DEFAULT_MAX_DAYS,
    DEFAULT_MIN_DAYS,
    DEFAULT_PAGE_LIMIT,
    FLAG_MUSIC,
    FLAG_RADIO,
    SRC_IPTV,
    SRC_PLUGIN,
    SRC_SEASONAL,
    SRC_TRAKT,
    SRC_UPNP,
    SRC_XSP,
)
from .db import MemDatabase
from .fillers import FillerPool
from .kodi_compat import BackgroundProgress, IN_KODI, get_monitor, get_setting_bool, get_setting_int, log
from .mem_store import ChannelConfig, MemStore, _is_low_ram_soc
from .rules import apply_rules
from .scheduler import build_schedule
from .sources import fetch_source_items


_RADIO_BLOCK_SEC = 10800  # 3-hour EPG blocks for radio channels
_IS_ANDROID = os.path.exists("/system/build.prop") or "android" in platform.platform().lower()


def _is_radio_channel(cfg: ChannelConfig) -> bool:
    return bool(cfg.radio or any(p.lower().startswith("musicdb://") for p in cfg.source_paths))


def _build_radio_epg_cells(
    cfg: ChannelConfig,
    start_ts: int,
    days: int,
    block_sec: int = _RADIO_BLOCK_SEC,
) -> list[dict[str, Any]]:
    """Generate lean 3-hour EPG placeholder cells for dynamic smart-playlist radio channels."""
    slot_start = start_ts - (start_ts % block_sec)
    total_cells = max(1, int(days) * 8)
    src_path = cfg.source_paths[0] if cfg.source_paths else ""
    return [
        {
            "start": slot_start + i * block_sec,
            "duration": block_sec,
            "title": cfg.name,
            "subtitle": "Dynamic Music Mix",
            "plot": f"Dynamic shuffled radio mix for {cfg.name}.",
            "path": src_path,
            "icon": cfg.logo or "",
            "genre": "Music",
            "meta": {"block_tracks": 0},
            "flags": FLAG_MUSIC | FLAG_RADIO,
        }
        for i in range(total_cells)
    ]


def _collapse_radio_blocks(
    schedule: list[dict[str, Any]],
    channel_name: str,
    block_sec: int = _RADIO_BLOCK_SEC,
) -> list[dict[str, Any]]:
    """Group individual radio tracks into 3-hour EPG blocks while preserving full playback lineup."""
    if not schedule:
        return []
    blocks: list[dict[str, Any]] = []
    cur_bucket: int | None = None
    cur_items: list[dict[str, Any]] = []

    def _flush() -> None:
        if not cur_items:
            return
        first = cur_items[0]
        last = cur_items[-1]
        start_ts = int(first["start"])
        stop_ts = int(last["start"]) + int(last.get("duration") or 0)
        dur = max(1, stop_ts - start_ts)
        seen: list[str] = []
        for it in cur_items:
            label = str(it.get("subtitle") or it.get("title") or "").strip()
            if label and label not in seen:
                seen.append(label)
        preview = ", ".join(seen[:8])
        more = len(seen) - 8
        plot = f"Featuring ({len(cur_items)} tracks): {preview}" + (f" (+{more} more)" if more > 0 else "")
        genre = next((str(it.get("genre") or "") for it in cur_items if it.get("genre")), "Music")
        icon = next((str(it.get("icon") or "") for it in cur_items if it.get("icon")), "")
        blocks.append(
            {
                "start": start_ts,
                "duration": dur,
                "title": f"{channel_name} — Music Block",
                "subtitle": f"{len(cur_items)} tracks",
                "plot": plot,
                "path": str(first.get("path") or ""),
                "icon": icon,
                "genre": genre,
                "meta": {"block_tracks": len(cur_items)},
                "flags": FLAG_MUSIC | FLAG_RADIO,
            }
        )

    for prog in schedule:
        bucket = int(prog["start"]) // block_sec
        if cur_bucket is not None and bucket != cur_bucket:
            _flush()
            cur_items = []
        cur_bucket = bucket
        cur_items.append(prog)
    _flush()
    return blocks


def _empty_source_hint(cfg: ChannelConfig) -> tuple[str, str]:
    st = cfg.source_type
    if st == SRC_XSP or any(p.lower().endswith(".xsp") for p in cfg.source_paths):
        return (
            "No matching items found in Smart Playlist.",
            "Check that the .xsp rules match media in your Kodi library, then run Rebuild Guide.",
        )
    if st == SRC_IPTV:
        return (
            "IPTV stream or M3U playlist is unreachable.",
            "Verify the stream/M3U URL and network connection, then run Rebuild Guide.",
        )
    if st in (SRC_PLUGIN, SRC_UPNP):
        return (
            "Addon or UPnP source returned no playable items.",
            "Ensure the plugin/UPnP server is enabled and reachable, then run Rebuild Guide.",
        )
    if st == SRC_TRAKT or any(
        p.startswith(("trakt://", "https://trakt.tv/", "mdblist://", "https://mdblist.com/", "http://mdblist.com/"))
        for p in cfg.source_paths
    ):
        return (
            "No items from this Trakt/MDBList list matched your Kodi library.",
            "Add matching movies/shows to Kodi or choose a different list, then run Rebuild Guide.",
        )
    if st == "ai" or cfg.rules.get("ai_items"):
        return (
            "No AI-selected titles matched your Kodi library.",
            "Try a broader AI prompt or scan more media into Kodi, then run Rebuild Guide.",
        )
    return (
        "No media found in Kodi library for this channel.",
        "Run a Kodi library scan or check the channel source in Channel Manager, then run Rebuild Guide.",
    )


class ChannelBuilder:
    """Builds and incrementally extends channel lineups and EPG blocks in MemStore."""

    def __init__(
        self,
        store: MemStore,
        db: MemDatabase,
        filler_pool: FillerPool | None = None,
        max_workers: int = 4,
    ) -> None:
        self.store = store
        self.db = db
        self.filler_pool = filler_pool
        self.max_workers = 1 if _IS_ANDROID else max(1, max_workers)

    def build_channel(
        self,
        cfg: ChannelConfig,
        force_refresh: bool = False,
        days: int | None = None,
    ) -> bool:
        """Fetch/cache lineup, apply rules, build or extend EPG schedule, and pack into MemStore."""
        if not cfg.enabled:
            return False

        now = int(time.time())
        max_days = days if days is not None else get_setting_int("Max_Days", DEFAULT_MAX_DAYS)
        min_days = int(cfg.rules.get("min_days") or 0) or get_setting_int("Min_Days", DEFAULT_MIN_DAYS)
        if _IS_ANDROID:
            # Cap EPG horizon to 1 day on low-RAM Android SoCs to prevent pvr.iptvsimple / Kodi OOM crashes
            max_days = min(max_days, 1)
            min_days = min(min_days, 1)
        page_limit = get_setting_int("Page_Limit", DEFAULT_PAGE_LIMIT)
        grid_align = int(cfg.rules.get("grid_align_min", 0) or 0)

        # Dedicated 365-day multi-day rotating Seasonal Engine path
        if cfg.source_type == SRC_SEASONAL or "seasonal://auto" in cfg.source_paths:
            from .seasonal import build_multiday_seasonal_schedule
            today_iso = datetime.date.today().isoformat()
            theme_rolled_over = cfg.extra.get("theme_date") != today_iso
            if not force_refresh and not theme_rolled_over:
                _ms, max_stop, p_cnt = self.store.get_channel_bounds(cfg.id)
                if p_cnt > 0 and max_stop >= now + min_days * 86400:
                    return True

            lineup_s, sched_s, today_theme = build_multiday_seasonal_schedule(
                start_ts=now,
                days=max_days,
                rules=cfg.rules,
                fallback_lineup=self.store.get_lineup(cfg.id),
            )
            if theme_rolled_over or cfg.name.startswith("Seasonal:"):
                cfg.name = f"Seasonal: {today_theme['name']}"
            if today_theme.get("logo") and not cfg.rules.get("logo_override"):
                cfg.logo = today_theme["logo"]
            cfg.extra.update(
                {
                    "theme_date": today_theme["date"],
                    "holiday": today_theme["name"],
                    "tagline": today_theme.get("tagline", ""),
                    "keyword": today_theme.get("keyword", ""),
                }
            )
            if not sched_s:
                self.store.set_channel_error(
                    cfg.id,
                    f"No library media matched today's theme ({today_theme['name']}).",
                    "Scan movies or TV episodes into your Kodi library and run Rebuild Guide.",
                )
                return False
            self.store.clear_channel_error(cfg.id)
            self.store.upsert_channel(cfg, lineup_items=lineup_s, programmes=sched_s, mark_dirty=True)
            return True

        # Fast O(1) schedule horizon check directly on packed EPG blob header/tail
        is_radio = _is_radio_channel(cfg)
        is_vod = bool((cfg.rules or {}).get("media_vod"))
        vod_stale = is_vod and (now - int(cfg.extra.get("vod_built_at") or 0)) >= 3600
        if not force_refresh and not cfg.rules.get("force_rebuild") and not vod_stale:
            _min_start, max_stop, prog_count = self.store.get_channel_bounds(cfg.id)
            if prog_count > 0 and max_stop >= now + min_days * 86400:
                return True
            if not is_radio and prog_count > 0 and max_stop > now:
                existing_lineup = self.store.get_lineup(cfg.id)
                if existing_lineup:
                    target_end = now + max_days * 86400
                    last_prog = self.store.get_last_programme(cfg.id) or {}
                    ext = build_schedule(
                        existing_lineup,
                        start_ts=max_stop,
                        end_ts_override=target_end,
                        filler_pool=self.filler_pool,
                        filler_mode=cfg.filler_mode,
                        channel_name=cfg.name,
                        groups=cfg.groups,
                        grid_align_min=grid_align,
                        active_hours=str(cfg.rules.get("active_hours") or ""),
                        days_of_week=str(cfg.rules.get("days_of_week") or ""),
                        rules=cfg.rules,
                        align_start_to_minute=False,
                        continue_after_path=str(last_prog.get("path") or ""),
                        continue_after_title=str(last_prog.get("title") or ""),
                    )
                    prune_before = now - 5 * 86400  # retain 5-day VOD catchup window
                    self.store.extend_channel_schedule(cfg.id, ext, prune_before_ts=prune_before)
                    return True

        if is_radio:
            # Lean dynamic radio: emit 3-hour EPG blocks and resolve tracks on-demand at tune time.
            radio_cells = _build_radio_epg_cells(cfg, start_ts=now, days=max_days)
            self.store.clear_channel_error(cfg.id)
            self.store.upsert_channel(cfg, lineup_items=[], programmes=radio_cells, mark_dirty=True)
            return True

        eff_order = str((cfg.rules or {}).get("order") or "default").lower()
        path_mode = str((cfg.rules or {}).get("path_mode") or "").lower()
        il_cnt = int((cfg.rules or {}).get("interleave_count") or 0)
        p_rep = int(bool((cfg.rules or {}).get("path_repeat")))
        source_key = (
            f"{cfg.source_type}:{'|'.join(cfg.source_paths)}|"
            f"order={eff_order}|pm={path_mode}|il={il_cnt}|rep={p_rep}|lim={page_limit}"
        )
        items: list[dict[str, Any]] | None = None
        use_cache = (
            not force_refresh
            and not cfg.rules.get("force_rebuild")
            and not get_setting_bool("Disable_Cache", False)
        )
        if use_cache and cfg.source_paths:
            items, _ = self.db.load_library_cache(source_key, max_age_sec=3600)

        if items is None:
            if cfg.source_paths:
                items = fetch_source_items(
                    cfg.source_type,
                    cfg.source_paths,
                    limit=page_limit,
                    channel_id=cfg.id,
                    db=self.db,
                    order=str(cfg.rules.get("order") or ""),
                    rules=cfg.rules,
                    store=self.store,
                )
                if items and get_setting_int("Duration_Type", 0) == 1 and get_setting_bool("Store_Duration", False) and get_setting_int("Store_Duration_Mode", 0) in (0, 2):
                    for it in items:
                        if it.get("path") and int(it.get("duration", 0)) > 0:
                            self.db.save_cached_duration(it["path"], int(it["duration"]))
                if items and not get_setting_bool("Disable_Cache", False):
                    self.db.save_library_cache(source_key, items)
            else:
                items = self.store.get_lineup(cfg.id)

        if not items:
            reason, hint = _empty_source_hint(cfg)
            self.store.set_channel_error(cfg.id, reason, hint)
            return False

        rule_cfg = cfg.rules
        if (
            len(cfg.source_paths) > 1
            and eff_order in ("default", "interleave")
            and path_mode != "append"
        ):
            rule_cfg = {**cfg.rules, "_multipath_interleaved": True}
        filtered = apply_rules(items, rule_cfg)
        if not filtered:
            self.store.set_channel_error(
                cfg.id,
                "All items were filtered out by channel rules.",
                "Relax channel rules (e.g. watched/rating/duration filters) in Channel Manager and run Rebuild Guide.",
            )
            return False

        if is_vod:
            cfg.extra["vod_built_at"] = now
            if vod_stale and not force_refresh and not cfg.rules.get("force_rebuild"):
                _ms, max_stop, prog_count = self.store.get_channel_bounds(cfg.id)
                if prog_count > 0 and max_stop >= now + min_days * 86400:
                    # Keep the live EPG timeline intact; only refresh the VOD lineup
                    self.store.clear_channel_error(cfg.id)
                    self.store.upsert_channel(cfg, lineup_items=filtered, programmes=None, mark_dirty=True)
                    return True
        last_prog = self.store.get_last_programme(cfg.id) if (not force_refresh and not cfg.rules.get("force_rebuild")) else None
        schedule = build_schedule(
            filtered,
            start_ts=now,
            days=max_days,
            filler_pool=self.filler_pool,
            filler_mode=cfg.filler_mode,
            channel_name=cfg.name,
            groups=cfg.groups,
            grid_align_min=grid_align,
            active_hours=str(cfg.rules.get("active_hours") or ""),
            days_of_week=str(cfg.rules.get("days_of_week") or ""),
            rules=cfg.rules,
            continue_after_path=str((last_prog or {}).get("path") or ""),
            continue_after_title=str((last_prog or {}).get("title") or ""),
        )
        self.store.clear_channel_error(cfg.id)
        self.store.upsert_channel(cfg, lineup_items=filtered, programmes=schedule, mark_dirty=True)
        return True

    def build_all(
        self,
        force_refresh: bool = False,
        flush: bool = True,
        days: int | None = None,
    ) -> dict[str, int]:
        """Build or incrementally extend all enabled channels and flush to SQLite WAL."""
        t0 = time.monotonic()
        channels = sorted(
            self.store.list_channels(enabled_only=True),
            key=lambda c: 1 if any(str(p).startswith("channel://") for p in (c.source_paths or [])) else 0,
        )
        built = 0
        failed = 0

        if not channels:
            return {"built": 0, "failed": 0, "elapsed_ms": 0}

        total = len(channels)
        done_cnt = 0
        mon = get_monitor()
        yield_on_play = _IS_ANDROID or _is_low_ram_soc() or not get_setting_bool("Run_While_Playing", True)

        def _wait_if_playing() -> bool:
            if not (IN_KODI and yield_on_play):
                return mon.abortRequested()
            try:
                import xbmc  # type: ignore

                player = xbmc.Player()
                while player.isPlayingVideo() and not mon.abortRequested():
                    if mon.waitForAbort(1.0):
                        return True
            except Exception:
                pass
            return mon.abortRequested()

        with BackgroundProgress(
            "PseudoTV Live",
            "Building channel guide...",
            delay_sec=0.0 if force_refresh else 0.5,
        ) as prog:
            if self.max_workers == 1:
                for ch in channels:
                    if _wait_if_playing():
                        break
                    done_cnt += 1
                    try:
                        if self.build_channel(ch, force_refresh, days=days):
                            built += 1
                        else:
                            failed += 1
                    except Exception as exc:
                        failed += 1
                        self.store.set_channel_error(
                            ch.id,
                            f"Channel build failed: {exc}",
                            "Check kodi.log for details and run Rebuild Guide in Channel Manager.",
                        )
                        log(f"Channel build failed for {ch.id}: {exc}", 1)
                    pct = int((done_cnt * 90) / total)
                    prog.update(pct, message=f"Building ({done_cnt}/{total}): {ch.name}")
                    if flush and done_cnt % 10 == 0:
                        self.db.flush(self.store)
                        self.store.evict_cold_blobs(max_ram_bytes=2 * 1024 * 1024, evict_lineups_after_sec=30)
                        gc.collect(1)
                    if _IS_ANDROID or _is_low_ram_soc():
                        if mon.waitForAbort(0.08):
                            break
            else:
                with ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="ptvl-build") as ex:
                    futures = {
                        ex.submit(self.build_channel, ch, force_refresh, days): ch for ch in channels
                    }
                    for fut in as_completed(futures):
                        if mon.abortRequested():
                            ex.shutdown(wait=False, cancel_futures=True)
                            break
                        ch = futures[fut]
                        cid = ch.id
                        done_cnt += 1
                        try:
                            if fut.result():
                                built += 1
                            else:
                                failed += 1
                        except Exception as exc:
                            failed += 1
                            self.store.set_channel_error(
                                cid,
                                f"Channel build failed: {exc}",
                                "Check kodi.log for details and run Rebuild Guide in Channel Manager.",
                            )
                            log(f"Channel build failed for {cid}: {exc}", 1)
                        pct = int((done_cnt * 90) / total)
                        prog.update(pct, message=f"Building ({done_cnt}/{total}): {ch.name}")
                        if flush and done_cnt % 25 == 0:
                            self.db.flush(self.store)
                            self.store.evict_cold_blobs(max_ram_bytes=4 * 1024 * 1024, evict_lineups_after_sec=30)
                            gc.collect(1)

            if flush and built > 0:
                prog.update(95, message="Saving guide to database...")
                self.db.flush(self.store)
                self.store.evict_cold_blobs(max_ram_bytes=2 * 1024 * 1024 if _IS_ANDROID else 4 * 1024 * 1024, evict_lineups_after_sec=60)
                gc.collect(1)
            prog.update(100, message=f"Guide ready ({built}/{total} channels)")

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        log(f"Built {built}/{len(channels)} channels in {elapsed_ms}ms (failed={failed})")
        return {"built": built, "failed": failed, "elapsed_ms": elapsed_ms}
