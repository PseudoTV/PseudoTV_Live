"""Background service coordinator for PseudoTV Live MEM Edition."""

from __future__ import annotations

import time

from .autotune import run_autotune
from .builder import ChannelBuilder
from .constants import DEFAULT_PROXY_BIND, DEFAULT_PROXY_PORT, FLUSH_INTERVAL_SEC
from .db import MemDatabase
from .iptv_simple import configure_iptv_simple, reload_iptv_simple
from .kodi_compat import (
    get_monitor,
    get_setting_bool,
    get_setting_int,
    log,
    set_property,
)
from .mem_store import MemStore
from .multiroom import MultiroomSync
from .proxy import MemProxyServer


class MemService:
    """Lifecycle manager for MemStore, SQLite WAL persistence, HTTP Proxy, and Builder."""

    def __init__(self, db_path: str | None = None, proxy_port: int | None = None) -> None:
        self.store = MemStore()
        self.db = MemDatabase(db_path=db_path)
        self.builder = ChannelBuilder(self.store, self.db)
        port = proxy_port if proxy_port is not None else get_setting_int("Proxy_Port", DEFAULT_PROXY_PORT)
        self.proxy = MemProxyServer(
            self.store,
            host=DEFAULT_PROXY_BIND,
            port=port,
            on_rebuild=self._handle_rebuild,
            on_flush=lambda: self.db.flush(self.store),
        )
        self.multiroom: MultiroomSync | None = None

    def _handle_rebuild(self, channel_id: str | None = None) -> None:
        if channel_id:
            cfg = self.store.get_channel(channel_id)
            if cfg:
                self.builder.build_channel(cfg, force_refresh=True)
        else:
            self.builder.build_all(force_refresh=True, flush=False)

    def start(self) -> int:
        t0 = time.monotonic()
        loaded = self.db.hydrate(self.store)
        port = self.proxy.start()
        set_property("proxy_port", str(port))

        base_url = self.proxy.base_url()
        if configure_iptv_simple(base_url):
            reload_iptv_simple()

        if loaded == 0 and get_setting_bool("Enable_Autotune", True):
            run_autotune(self.store)
            self.builder.build_all(force_refresh=True, flush=True)

        if get_setting_bool("Enable_Client", False):
            self.multiroom = MultiroomSync(proxy_port=port)
            self.multiroom.start_beacon()

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        log(f"MemService started in {elapsed_ms}ms (channels={len(self.store.channels)}, port={port})")
        return port

    def run_forever(self) -> None:
        self.start()
        monitor = get_monitor()
        last_flush = time.monotonic()

        while not monitor.abortRequested():
            if monitor.waitForAbort(1.0):
                break
            now = time.monotonic()
            if now - last_flush >= FLUSH_INTERVAL_SEC:
                try:
                    flushed = self.db.flush(self.store)
                    if flushed:
                        log(f"Periodic WAL flush: {flushed} channels", -1)
                except Exception as exc:
                    log(f"Periodic WAL flush error: {exc}", 1)
                last_flush = now

        self.stop()

    def stop(self) -> None:
        if self.multiroom:
            self.multiroom.stop()
        try:
            self.db.flush(self.store)
        except Exception as exc:
            log(f"Shutdown flush error: {exc}", 1)
        self.proxy.stop()
        self.db.close()
        log("MemService stopped cleanly")
