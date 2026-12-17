"""Concurrent, cache-aware channel builder for PseudoTV Live MEM Edition."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from .constants import DEFAULT_MAX_DAYS, DEFAULT_PAGE_LIMIT
from .db import MemDatabase
from .fillers import FillerPool
from .kodi_compat import get_setting_int, log
from .mem_store import ChannelConfig, MemStore
from .rules import apply_rules
from .scheduler import build_schedule
from .sources import fetch_source_items


class ChannelBuilder:
    """Builds and refreshes channel lineups and EPG blocks in MemStore."""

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
        self.max_workers = max(1, max_workers)

    def build_channel(
        self,
        cfg: ChannelConfig,
        force_refresh: bool = False,
        days: int | None = None,
    ) -> bool:
        """Fetch/cache lineup, apply rules, build EPG schedule, and pack into MemStore."""
        if not cfg.enabled:
            return False

        days = days if days is not None else get_setting_int("Max_Days", DEFAULT_MAX_DAYS)
        page_limit = get_setting_int("Page_Limit", DEFAULT_PAGE_LIMIT)
        source_key = f"{cfg.source_type}:{'|'.join(cfg.source_paths)}"

        items: list[dict[str, Any]] | None = None
        if not force_refresh and cfg.source_paths:
            items, _ = self.db.load_library_cache(source_key, max_age_sec=3600)

        if items is None:
            if cfg.source_paths:
                items = fetch_source_items(cfg.source_type, cfg.source_paths, limit=page_limit)
                if items:
                    self.db.save_library_cache(source_key, items)
            else:
                # Fall back to existing in-memory lineup if no source_paths
                items = self.store.get_lineup(cfg.id)

        if not items:
            return False

        filtered = apply_rules(items, cfg.rules)
        schedule = build_schedule(
            filtered,
            start_ts=int(time.time()),
            days=days,
            filler_pool=self.filler_pool,
            filler_mode=cfg.filler_mode,
            channel_name=cfg.name,
        )
        self.store.upsert_channel(cfg, lineup_items=filtered, programmes=schedule, mark_dirty=True)
        return True

    def build_all(self, force_refresh: bool = False, flush: bool = True) -> dict[str, int]:
        """Build all enabled channels concurrently and flush to SQLite WAL."""
        t0 = time.monotonic()
        channels = self.store.list_channels(enabled_only=True)
        built = 0
        failed = 0

        if not channels:
            return {"built": 0, "failed": 0, "elapsed_ms": 0}

        with ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="ptvl-build") as ex:
            futures = {
                ex.submit(self.build_channel, ch, force_refresh): ch.id for ch in channels
            }
            for fut in as_completed(futures):
                cid = futures[fut]
                try:
                    if fut.result():
                        built += 1
                    else:
                        failed += 1
                except Exception as exc:
                    failed += 1
                    log(f"Channel build failed for {cid}: {exc}", 1)

        if flush and built > 0:
            self.db.flush(self.store)

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        log(f"Built {built}/{len(channels)} channels in {elapsed_ms}ms (failed={failed})")
        return {"built": built, "failed": failed, "elapsed_ms": elapsed_ms}
