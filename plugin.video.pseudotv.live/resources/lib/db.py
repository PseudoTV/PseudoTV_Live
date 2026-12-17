"""SQLite WAL persistence layer for PseudoTV Live MEM Edition.

Acts as non-volatile backing store for MemStore's volatile packed memory:
- On startup: hydrates StringTable and pre-compressed channel/EPG blobs in milliseconds.
- During runtime / shutdown: flushes only dirty channels + StringTable in a single WAL transaction.
- Also caches Kodi JSON-RPC library query results (zlib-compressed) for incremental builds.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import zlib
from typing import Any

from .constants import DB_FILENAME, DB_SCHEMA_VERSION
from .kodi_compat import get_addon_data_dir, log
from .mem_store import ChannelConfig, MemStore, StringTable


class MemDatabase:
    """Thread-safe SQLite WAL backing store."""

    def __init__(self, db_path: str | None = None) -> None:
        if db_path is None:
            db_path = os.path.join(get_addon_data_dir(), DB_FILENAME)
        self.db_path = db_path
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        self._init_pragmas()
        self._init_schema()

    def _init_pragmas(self) -> None:
        cur = self._conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA synchronous=NORMAL;")
        cur.execute("PRAGMA temp_store=MEMORY;")
        cur.execute("PRAGMA cache_size=-4000;")
        cur.execute("PRAGMA busy_timeout=5000;")
        self._conn.commit()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS channels (
                    id TEXT PRIMARY KEY,
                    number REAL NOT NULL,
                    name TEXT NOT NULL,
                    config_blob BLOB NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS channel_data (
                    id TEXT PRIMARY KEY,
                    lineup_blob BLOB NOT NULL,
                    epg_blob BLOB NOT NULL,
                    content_hash TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS library_cache (
                    source_key TEXT PRIMARY KEY,
                    items_blob BLOB NOT NULL,
                    content_hash TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS kv_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                """
            )
            self._conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                ("schema_version", str(DB_SCHEMA_VERSION).encode("utf-8")),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except sqlite3.Error:
                pass
            self._conn.close()

    def hydrate(self, store: MemStore) -> int:
        """Load StringTable and compressed channel blobs into MemStore."""
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = 'string_table'"
            ).fetchone()
            if row and row["value"]:
                store.strings = StringTable.load(bytes(row["value"]))

            chan_rows = self._conn.execute(
                """
                SELECT c.id, c.config_blob,
                       COALESCE(d.lineup_blob, X'') AS lineup_blob,
                       COALESCE(d.epg_blob, X'') AS epg_blob,
                       COALESCE(d.content_hash, '') AS content_hash
                FROM channels c
                LEFT JOIN channel_data d ON c.id = d.id
                ORDER BY c.number ASC
                """
            ).fetchall()

            loaded = 0
            for r in chan_rows:
                cfg_dict = json.loads(zlib.decompress(bytes(r["config_blob"])).decode("utf-8"))
                cfg = ChannelConfig.from_dict(cfg_dict)
                store.set_raw_channel(
                    cfg,
                    bytes(r["lineup_blob"]),
                    bytes(r["epg_blob"]),
                    str(r["content_hash"]),
                )
                loaded += 1
            log(f"Hydrated {loaded} channels ({len(store.strings)} interned strings) from SQLite", -1)
            return loaded

    def flush(self, store: MemStore, force_all: bool = False) -> int:
        """Persist dirty (or all) channels + StringTable atomically."""
        dirty, deleted, meta_dirty = store.drain_dirty()
        if force_all:
            dirty = set(store.channels.keys())
            meta_dirty = True

        if not dirty and not deleted and not meta_dirty:
            return 0

        now = int(time.time())
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute("BEGIN IMMEDIATE;")
                if meta_dirty or dirty:
                    st_blob = store.strings.dump()
                    cur.execute(
                        "INSERT OR REPLACE INTO meta(key, value) VALUES ('string_table', ?)",
                        (sqlite3.Binary(st_blob),),
                    )
                    cur.execute(
                        "INSERT OR REPLACE INTO meta(key, value) VALUES ('last_flush', ?)",
                        (str(now).encode("utf-8"),),
                    )

                for cid in deleted:
                    cur.execute("DELETE FROM channels WHERE id = ?", (cid,))
                    cur.execute("DELETE FROM channel_data WHERE id = ?", (cid,))

                written = 0
                for cid in dirty:
                    cfg = store.get_channel(cid)
                    if cfg is None:
                        continue
                    cfg_blob = zlib.compress(
                        json.dumps(cfg.to_dict(), separators=(",", ":")).encode("utf-8"),
                        level=6,
                    )
                    lineup_blob = store.lineup_blobs.get(cid, b"")
                    epg_blob = store.epg_blobs.get(cid, b"")
                    chash = store.channel_hashes.get(cid, "")

                    cur.execute(
                        """
                        INSERT OR REPLACE INTO channels(id, number, name, config_blob, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (cid, cfg.number, cfg.name, sqlite3.Binary(cfg_blob), now),
                    )
                    cur.execute(
                        """
                        INSERT OR REPLACE INTO channel_data(id, lineup_blob, epg_blob, content_hash, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            cid,
                            sqlite3.Binary(lineup_blob),
                            sqlite3.Binary(epg_blob),
                            chash,
                            now,
                        ),
                    )
                    written += 1

                self._conn.commit()
                return written
            except Exception:
                self._conn.rollback()
                raise

    # --- Library query cache ---

    def save_library_cache(self, source_key: str, items: list[dict[str, Any]]) -> str:
        raw = json.dumps(items, separators=(",", ":")).encode("utf-8")
        chash = hashlib.md5(raw).hexdigest()
        blob = zlib.compress(raw, level=6)
        now = int(time.time())
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO library_cache(source_key, items_blob, content_hash, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (source_key, sqlite3.Binary(blob), chash, now),
            )
            self._conn.commit()
        return chash

    def load_library_cache(
        self, source_key: str, max_age_sec: int = 3600
    ) -> tuple[list[dict[str, Any]] | None, str]:
        now = int(time.time())
        with self._lock:
            row = self._conn.execute(
                "SELECT items_blob, content_hash, updated_at FROM library_cache WHERE source_key = ?",
                (source_key,),
            ).fetchone()
        if not row:
            return None, ""
        if max_age_sec > 0 and (now - int(row["updated_at"])) > max_age_sec:
            return None, str(row["content_hash"])
        raw = zlib.decompress(bytes(row["items_blob"]))
        return json.loads(raw.decode("utf-8")), str(row["content_hash"])

    # --- Generic KV state ---

    def set_kv(self, key: str, value: Any) -> None:
        raw = json.dumps(value) if not isinstance(value, str) else value
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO kv_state(key, value, updated_at) VALUES (?, ?, ?)",
                (key, raw, int(time.time())),
            )
            self._conn.commit()

    def get_kv(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM kv_state WHERE key = ?", (key,)
            ).fetchone()
        if not row:
            return default
        val = row["value"]
        try:
            return json.loads(val)
        except (json.JSONDecodeError, TypeError):
            return val
