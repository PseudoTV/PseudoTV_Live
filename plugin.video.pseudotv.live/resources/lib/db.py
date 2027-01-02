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

"""SQLite WAL persistence layer for PseudoTV Live.

Acts as non-volatile backing store for MemStore's volatile packed memory:
- On startup: hydrates StringTable, recordings, and pre-compressed channel/EPG blobs in milliseconds.
- During runtime / shutdown: flushes only dirty channels + StringTable + recordings in a single WAL transaction.
- Also stores compressed Kodi library query caches and playback resume bookmarks.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import zlib
from collections.abc import Iterable
from typing import Any

from .constants import DB_FILENAME, DB_SCHEMA_VERSION
from .kodi_compat import get_addon_data_dir, log
from .mem_store import PROG_FMT_VERSION, ChannelConfig, MemStore, StringTable


class MemDatabase:
    """Thread-safe SQLite WAL backing store."""

    def __init__(self, db_path: str | None = None) -> None:
        if db_path is None:
            db_path = os.path.join(get_addon_data_dir(), DB_FILENAME)
        self.db_path = db_path
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._lock = threading.RLock()
        self._last_flushed_strings_sig: tuple[int, int] | None = None
        self._dead_paths_cache: dict[str, int] | None = None
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        self._init_pragmas()
        self._init_schema()

    def _init_pragmas(self) -> None:
        from .mem_store import _is_low_ram_soc

        cur = self._conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA synchronous=NORMAL;")
        cur.execute("PRAGMA temp_store=MEMORY;")
        cur.execute("PRAGMA cache_size=-4000;")
        cur.execute("PRAGMA busy_timeout=5000;")
        cur.execute("PRAGMA wal_autocheckpoint=400;")
        mmap_bytes = 0 if _is_low_ram_soc() else 16 * 1024 * 1024
        try:
            cur.execute(f"PRAGMA mmap_size={mmap_bytes};")
        except sqlite3.Error:
            pass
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
                CREATE TABLE IF NOT EXISTS recordings (
                    id TEXT PRIMARY KEY,
                    rec_blob BLOB NOT NULL,
                    added_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS timers (
                    id TEXT PRIMARY KEY,
                    timer_blob BLOB NOT NULL,
                    start_ts INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS play_ledger (
                    channel_id TEXT PRIMARY KEY,
                    media_path TEXT NOT NULL,
                    position_sec INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS library_cache (
                    source_key TEXT PRIMARY KEY,
                    items_blob BLOB NOT NULL,
                    content_hash TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS duration_cache (
                    path_md5 TEXT PRIMARY KEY,
                    duration INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS aspect_cache (
                    path_md5 TEXT PRIMARY KEY,
                    aspect REAL NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS kv_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trailer_catalog (
                    path TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    genres_json TEXT NOT NULL,
                    studios_json TEXT NOT NULL,
                    network TEXT NOT NULL DEFAULT '',
                    mpaa TEXT NOT NULL DEFAULT '',
                    resolution TEXT NOT NULL DEFAULT '',
                    year INTEGER NOT NULL DEFAULT 0,
                    duration INTEGER NOT NULL DEFAULT 120,
                    icon TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS peer_feed_cache (
                    peer_url TEXT PRIMARY KEY,
                    peer_name TEXT NOT NULL,
                    m3u_blob BLOB NOT NULL,
                    xmltv_blob BLOB NOT NULL,
                    genres_blob BLOB NOT NULL,
                    updated_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS peer_logo_cache (
                    logo_key TEXT PRIMARY KEY,
                    mime TEXT NOT NULL,
                    img_blob BLOB NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dead_paths (
                    path TEXT PRIMARY KEY,
                    flagged_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS holiday_specs (
                    keyword TEXT PRIMARY KEY,
                    spec_json TEXT NOT NULL
                );
                """
            )
            try:
                self._conn.execute("ALTER TABLE trailer_catalog ADD COLUMN year INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            self._conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                ("schema_version", str(DB_SCHEMA_VERSION).encode("utf-8")),
            )
            self._conn.commit()

    def wipe_all(self) -> None:
        """Delete all persisted channels, schedules, recordings, timers, and caches."""
        tables = (
            "meta",
            "channels",
            "channel_data",
            "recordings",
            "timers",
            "play_ledger",
            "library_cache",
            "duration_cache",
            "aspect_cache",
            "kv_state",
            "trailer_catalog",
            "peer_feed_cache",
            "peer_logo_cache",
            "dead_paths",
        )
        with self._lock:
            for tbl in tables:
                self._conn.execute(f"DELETE FROM {tbl}")
            self._conn.commit()
            self._dead_paths_cache = {}

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.execute("PRAGMA optimize;")
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except sqlite3.Error:
                pass
            self._conn.close()

    def hydrate(self, store: MemStore) -> int:
        """Load StringTable, recordings, and compressed channel blobs into MemStore."""
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = 'string_table'"
            ).fetchone()
            if row and row["value"]:
                store.strings = StringTable.load(bytes(row["value"]))
            self._last_flushed_strings_sig = (id(store.strings), store.strings._gen)

            # Packed schedule format migration: drop blobs written by an older
            # PROG/LINEUP layout once; the builder top-up rebuilds them.
            fmt_row = self._conn.execute("SELECT value FROM meta WHERE key = 'prog_fmt'").fetchone()
            fmt_ver =0
            if fmt_row:
                try:
                    fmt_ver = int(bytes(fmt_row["value"]))
                except (TypeError, ValueError):
                    fmt_ver =0
            if fmt_ver != PROG_FMT_VERSION:
                self._conn.execute("UPDATE channel_data SET lineup_blob = X'', epg_blob = X'', content_hash = ''")
                self._conn.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES ('prog_fmt', ?)",
                    (str(PROG_FMT_VERSION).encode("utf-8"),),
                )
                self._conn.commit()

            rec_rows = self._conn.execute("SELECT id, rec_blob FROM recordings").fetchall()
            for rr in rec_rows:
                rec_dict = json.loads(zlib.decompress(bytes(rr["rec_blob"])).decode("utf-8"))
                store.add_recording(str(rr["id"]), rec_dict, mark_dirty=False)

            tmr_rows = self._conn.execute("SELECT id, timer_blob FROM timers").fetchall()
            for tr in tmr_rows:
                tmr_dict = json.loads(zlib.decompress(bytes(tr["timer_blob"])).decode("utf-8"))
                store.add_timer(str(tr["id"]), tmr_dict, mark_dirty=False)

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
        """Persist dirty (or all) channels + changed StringTable/recordings/timers atomically."""
        dirty, deleted, meta_dirty, rec_dirty, tmr_dirty = store.drain_dirty_granular()
        if force_all:
            dirty = set(store.channels.keys())
            meta_dirty = True
            rec_dirty = True
            tmr_dirty = True

        if not dirty and not deleted and not meta_dirty and not rec_dirty and not tmr_dirty:
            return 0

        now = int(time.time())
        rec_rows = (
            [
                (
                    str(rec["id"]),
                    sqlite3.Binary(zlib.compress(json.dumps(rec, separators=(",", ":")).encode("utf-8"), level=6)),
                    int(rec.get("added_at", now)),
                )
                for rec in store.list_recordings()
            ]
            if rec_dirty
            else []
        )
        tmr_rows = (
            [
                (
                    str(tmr["id"]),
                    sqlite3.Binary(zlib.compress(json.dumps(tmr, separators=(",", ":")).encode("utf-8"), level=6)),
                    int(tmr.get("start", now)),
                )
                for tmr in store.list_timers()
            ]
            if tmr_dirty
            else []
        )
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute("BEGIN IMMEDIATE;")
                str_sig = (id(store.strings), store.strings._gen)
                wrote_strings = force_all or str_sig != self._last_flushed_strings_sig
                if wrote_strings:
                    st_blob = store.strings.dump()
                    cur.execute(
                        "INSERT OR REPLACE INTO meta(key, value) VALUES ('string_table', ?)",
                        (sqlite3.Binary(st_blob),),
                    )

                cur.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES ('last_flush', ?)",
                    (str(now).encode("utf-8"),),
                )
                cur.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES ('prog_fmt', ?)",
                    (str(PROG_FMT_VERSION).encode("utf-8"),),
                )

                if rec_dirty:
                    cur.execute("DELETE FROM recordings;")
                    if rec_rows:
                        cur.executemany(
                            "INSERT INTO recordings(id, rec_blob, added_at) VALUES (?, ?, ?)",
                            rec_rows,
                        )

                if tmr_dirty:
                    cur.execute("DELETE FROM timers;")
                    if tmr_rows:
                        cur.executemany(
                            "INSERT INTO timers(id, timer_blob, start_ts) VALUES (?, ?, ?)",
                            tmr_rows,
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
                    lineup_blob = store.lineup_blobs.get(cid)
                    epg_blob = store.epg_blobs.get(cid)
                    chash = store.channel_hashes.get(cid, "")

                    cur.execute(
                        """
                        INSERT OR REPLACE INTO channels(id, number, name, config_blob, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (cid, cfg.number, cfg.name, sqlite3.Binary(cfg_blob), now),
                    )
                    if lineup_blob is not None and epg_blob is not None:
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
                    else:
                        existing = cur.execute(
                            "SELECT lineup_blob, epg_blob FROM channel_data WHERE id = ?",
                            (cid,),
                        ).fetchone()
                        final_lineup = (
                            sqlite3.Binary(lineup_blob)
                            if lineup_blob is not None
                            else (existing["lineup_blob"] if existing else sqlite3.Binary(b""))
                        )
                        final_epg = (
                            sqlite3.Binary(epg_blob)
                            if epg_blob is not None
                            else (existing["epg_blob"] if existing else sqlite3.Binary(b""))
                        )
                        cur.execute(
                            """
                            INSERT OR REPLACE INTO channel_data(id, lineup_blob, epg_blob, content_hash, updated_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (cid, final_lineup, final_epg, chash, now),
                        )
                    written += 1

                self._conn.commit()
                if wrote_strings:
                    self._last_flushed_strings_sig = str_sig
                return written
            except Exception:
                self._conn.rollback()
                raise

    def load_channel_blob(self, channel_id: str, kind: str) -> bytes:
        """Load a single cold lineup_blob or epg_blob from SQLite for transparent page-in."""
        col = "lineup_blob" if kind == "lineup" else "epg_blob"
        with self._lock:
            row = self._conn.execute(
                f"SELECT {col} FROM channel_data WHERE id = ?",
                (channel_id,),
            ).fetchone()
        if not row:
            return b""
        return bytes(row[col] or b"")

    # --- Play ledger (resume / pause bookmarks) ---

    def save_bookmark(self, channel_id: str, media_path: str, position_sec: int) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO play_ledger(channel_id, media_path, position_sec, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (channel_id, media_path, max(0, int(position_sec)), int(time.time())),
            )
            self._conn.commit()

    def get_bookmark(self, channel_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT media_path, position_sec, updated_at FROM play_ledger WHERE channel_id = ?",
                (channel_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "media_path": str(row["media_path"]),
            "position_sec": int(row["position_sec"]),
            "updated_at": int(row["updated_at"]),
        }

    def dump_bookmarks(self) -> dict[str, dict[str, Any]]:
        """Return all play_ledger bookmarks keyed by channel_id."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT channel_id, media_path, position_sec, updated_at FROM play_ledger"
            ).fetchall()
        return {
            str(r["channel_id"]): {
                "media_path": str(r["media_path"]),
                "position_sec": int(r["position_sec"]),
                "updated_at": int(r["updated_at"]),
            }
            for r in rows
        }

    def merge_bookmarks(self, incoming: dict[str, dict[str, Any]]) -> int:
        """Merge remote play_ledger bookmarks per channel_id, keeping whichever is newer."""
        if not isinstance(incoming, dict) or not incoming:
            return 0
        local = self.dump_bookmarks()
        rows: list[tuple[str, str, int, int]] = []
        for cid, rec in incoming.items():
            if not isinstance(rec, dict) or not cid:
                continue
            r_ts = int(rec.get("updated_at") or 0)
            l_ts = int((local.get(str(cid)) or {}).get("updated_at") or 0)
            if r_ts > l_ts and rec.get("media_path"):
                rows.append((str(cid), str(rec["media_path"]), max(0, int(rec.get("position_sec") or 0)), r_ts))
        if not rows:
            return 0
        with self._lock:
            self._conn.executemany(
                "INSERT OR REPLACE INTO play_ledger(channel_id, media_path, position_sec, updated_at) VALUES (?, ?, ?, ?)",
                rows,
            )
            self._conn.commit()
        return len(rows)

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

    def clear_library_cache(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM library_cache;")
            self._conn.commit()

    # --- Parsed / Player-measured Duration cache ---

    def save_cached_duration(self, path: str, duration_sec: int) -> None:
        if not path or duration_sec <= 0:
            return
        key = hashlib.md5(path.encode("utf-8", errors="replace")).hexdigest()
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO duration_cache(path_md5, duration, updated_at) VALUES (?, ?, ?)",
                (key, int(duration_sec), int(time.time())),
            )
            self._conn.commit()

    def get_cached_duration(self, path: str) -> int:
        if not path:
            return 0
        key = hashlib.md5(path.encode("utf-8", errors="replace")).hexdigest()
        with self._lock:
            row = self._conn.execute(
                "SELECT duration FROM duration_cache WHERE path_md5 = ?", (key,)
            ).fetchone()
        return int(row["duration"]) if row else 0

    def save_cached_aspect(self, path: str, aspect: float) -> None:
        if not path or not (0.5 <= float(aspect or 0.0) <= 4.0):
            return
        key = hashlib.md5(path.encode("utf-8", errors="replace")).hexdigest()
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO aspect_cache(path_md5, aspect, updated_at) VALUES (?, ?, ?)",
                (key, round(float(aspect), 2), int(time.time())),
            )
            self._conn.commit()

    def get_cached_aspect(self, path: str) -> float:
        if not path:
            return 0.0
        key = hashlib.md5(path.encode("utf-8", errors="replace")).hexdigest()
        with self._lock:
            row = self._conn.execute(
                "SELECT aspect FROM aspect_cache WHERE path_md5 = ?", (key,)
            ).fetchone()
        return float(row["aspect"]) if row else 0.0

    def dump_durations(self) -> dict[str, int]:
        """Return all {path_md5: duration_sec} entries from duration_cache."""
        with self._lock:
            rows = self._conn.execute("SELECT path_md5, duration FROM duration_cache").fetchall()
        return {str(r["path_md5"]): int(r["duration"]) for r in rows}

    def restore_durations(self, durations: dict[str, Any]) -> int:
        """Bulk-restore {path_md5: duration_sec} entries into duration_cache."""
        if not durations:
            return 0
        now = int(time.time())
        rows = [(str(k), int(v), now) for k, v in durations.items() if k and int(v) > 0]
        with self._lock:
            self._conn.executemany(
                "INSERT OR REPLACE INTO duration_cache(path_md5, duration, updated_at) VALUES (?, ?, ?)",
                rows,
            )
            self._conn.commit()
        return len(rows)

    def dump_aspects(self) -> dict[str, float]:
        """Return all {path_md5: aspect_ratio} entries from aspect_cache."""
        with self._lock:
            rows = self._conn.execute("SELECT path_md5, aspect FROM aspect_cache").fetchall()
        return {str(r["path_md5"]): float(r["aspect"]) for r in rows}

    def restore_aspects(self, aspects: dict[str, Any]) -> int:
        """Bulk-restore {path_md5: aspect_ratio} entries into aspect_cache."""
        if not aspects:
            return 0
        now = int(time.time())
        rows = [(str(k), float(v), now) for k, v in aspects.items() if k and float(v or 0) > 0]
        if not rows:
            return 0
        with self._lock:
            self._conn.executemany(
                "INSERT OR REPLACE INTO aspect_cache(path_md5, aspect, updated_at) VALUES (?, ?, ?)",
                rows,
            )
            self._conn.commit()
        return len(rows)

    def get_custom_seasons(self) -> dict[str, dict[str, Any]]:
        val = self.get_kv("custom_seasons", {})
        return val if isinstance(val, dict) else {}

    def save_custom_seasons(self, seasons: dict[str, dict[str, Any]]) -> None:
        self.set_kv("custom_seasons", seasons)

    def save_trailers(self, trailers: list[dict[str, Any]]) -> int:
        """Persist trailer catalog entries (with genre, studio, network, mpaa, resolution)."""
        if not trailers:
            return 0
        now = int(time.time())
        rows = []
        for t in trailers:
            path = str(t.get("path") or "").strip()
            if not path:
                continue
            rows.append(
                (
                    path,
                    str(t.get("title") or "Trailer"),
                    json.dumps(list(t.get("genres") or [])),
                    json.dumps(list(t.get("studios") or [])),
                    str(t.get("network") or ""),
                    str(t.get("mpaa") or ""),
                    str(t.get("resolution") or ""),
                    int(t.get("year") or 0),
                    int(t.get("duration") or 120),
                    str(t.get("icon") or ""),
                    now,
                )
            )
        if not rows:
            return 0
        with self._lock:
            self._conn.executemany(
                """
                INSERT OR REPLACE INTO trailer_catalog(
                    path, title, genres_json, studios_json, network, mpaa, resolution, year, duration, icon, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            self._conn.commit()
        return len(rows)

    def list_trailers(self) -> list[dict[str, Any]]:
        """Load persisted trailer catalog entries from SQLite."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM trailer_catalog ORDER BY title").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            genres = json.loads(r["genres_json"])
            studios = json.loads(r["studios_json"])
            out.append(
                {
                    "path": r["path"],
                    "title": r["title"],
                    "genres": genres,
                    "genre": genres[0] if genres else "Trailer",
                    "studios": studios,
                    "network": r["network"],
                    "mpaa": r["mpaa"],
                    "resolution": r["resolution"],
                    "year": int(r["year"] or 0) if "year" in r.keys() else 0,
                    "duration": int(r["duration"] or 120),
                    "icon": r["icon"],
                }
            )
        return out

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

    def cache_counts(self) -> dict[str, int]:
        """Return lightweight row counts for cached durations, trailers, library queries, and Trakt lists."""
        with self._lock:
            dur_cnt = int(self._conn.execute("SELECT COUNT(*) FROM duration_cache").fetchone()[0])
            tr_cnt = int(self._conn.execute("SELECT COUNT(*) FROM trailer_catalog").fetchone()[0])
            lib_cnt = int(self._conn.execute("SELECT COUNT(*) FROM library_cache").fetchone()[0])
            trakt_cnt = int(self._conn.execute("SELECT COUNT(*) FROM kv_state WHERE key LIKE 'trakt:%'").fetchone()[0])
        return {
            "durations_cached": dur_cnt,
            "trailers_cataloged": tr_cnt,
            "library_cached": lib_cnt,
            "trakt_cached": trakt_cnt,
        }

    def upsert_peer_feed(
        self,
        peer_url: str,
        peer_name: str,
        m3u_txt: str,
        xmltv_txt: str,
        genres_txt: str,
        expires_at: int,
    ) -> None:
        """Persist zlib-compressed peer M3U/XMLTV/genres feeds for offline resilience."""
        url_key = str(peer_url or "").strip().rstrip("/")
        if not url_key:
            return
        now = int(time.time())
        m3u_comp = zlib.compress((m3u_txt or "").encode("utf-8"), level=5)
        xmltv_comp = zlib.compress((xmltv_txt or "").encode("utf-8"), level=5)
        genres_comp = zlib.compress((genres_txt or "").encode("utf-8"), level=5)
        exp_ts = int(expires_at or (now + 3 * 86400))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO peer_feed_cache(peer_url, peer_name, m3u_blob, xmltv_blob, genres_blob, updated_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(peer_url) DO UPDATE SET
                    peer_name = excluded.peer_name,
                    m3u_blob = excluded.m3u_blob,
                    xmltv_blob = excluded.xmltv_blob,
                    genres_blob = excluded.genres_blob,
                    updated_at = excluded.updated_at,
                    expires_at = excluded.expires_at
                """,
                (
                    url_key,
                    str(peer_name or url_key),
                    m3u_comp,
                    xmltv_comp,
                    genres_comp,
                    now,
                    exp_ts,
                ),
            )
            self._conn.commit()

    def get_peer_xmltv(self, peer_url: str, now_ts: int | None = None, known_updated_at: int | None = None) -> tuple[int, str] | None:
        """Return (updated_at, xmltv_str) for a valid cached peer feed; skips decompress if updated_at == known_updated_at."""
        url_key = str(peer_url or "").strip().rstrip("/")
        if not url_key:
            return None
        now = int(time.time() if now_ts is None else now_ts)
        with self._lock:
            meta_row = self._conn.execute(
                "SELECT updated_at, expires_at FROM peer_feed_cache WHERE peer_url = ?",
                (url_key,),
            ).fetchone()
            if not meta_row:
                return None
            if int(meta_row["expires_at"]) <= now:
                self._conn.execute("DELETE FROM peer_feed_cache WHERE peer_url = ?", (url_key,))
                self._conn.commit()
                return None
            upd = int(meta_row["updated_at"])
            if known_updated_at is not None and upd == known_updated_at:
                return upd, ""
            blob_row = self._conn.execute(
                "SELECT xmltv_blob FROM peer_feed_cache WHERE peer_url = ?",
                (url_key,),
            ).fetchone()
        if not blob_row:
            return None
        return upd, zlib.decompress(blob_row["xmltv_blob"]).decode("utf-8", errors="replace")

    @staticmethod
    def _peer_feed_cols(feed_kind: str) -> str:
        if feed_kind == "m3u":
            return "peer_url, peer_name, m3u_blob, updated_at, expires_at"
        if feed_kind == "xmltv":
            return "peer_url, peer_name, xmltv_blob, updated_at, expires_at"
        if feed_kind == "genres":
            return "peer_url, peer_name, genres_blob, updated_at, expires_at"
        if feed_kind == "providers":
            return "peer_url, peer_name, updated_at, expires_at"
        return "peer_url, peer_name, m3u_blob, xmltv_blob, genres_blob, updated_at, expires_at"

    @staticmethod
    def _decode_peer_feed_row(row: sqlite3.Row, feed_kind: str) -> dict[str, Any]:
        return {
            "peer_url": row["peer_url"],
            "peer_name": row["peer_name"],
            "m3u": zlib.decompress(row["m3u_blob"]).decode("utf-8", errors="replace") if feed_kind in ("all", "m3u") else "",
            "xmltv": zlib.decompress(row["xmltv_blob"]).decode("utf-8", errors="replace") if feed_kind in ("all", "xmltv") else "",
            "genres": zlib.decompress(row["genres_blob"]).decode("utf-8", errors="replace") if feed_kind in ("all", "genres") else "",
            "updated_at": int(row["updated_at"]),
            "expires_at": int(row["expires_at"]),
        }

    def get_peer_feed_versions(self, now_ts: int | None = None) -> dict[str, int]:
        """Return {peer_url: updated_at} for all valid cached peer feeds without reading blobs."""
        now = int(time.time() if now_ts is None else now_ts)
        with self._lock:
            rows = self._conn.execute(
                "SELECT peer_url, updated_at FROM peer_feed_cache WHERE expires_at > ?",
                (now,),
            ).fetchall()
        return {str(r["peer_url"]): int(r["updated_at"]) for r in rows}

    def get_peer_feed(self, peer_url: str, now_ts: int | None = None, feed_kind: str = "all") -> dict[str, Any] | None:
        """Return cached peer feeds if still valid (expires_at > now), else None."""
        url_key = str(peer_url or "").strip().rstrip("/")
        if not url_key:
            return None
        now = int(time.time() if now_ts is None else now_ts)
        cols = self._peer_feed_cols(feed_kind)
        with self._lock:
            row = self._conn.execute(
                f"SELECT {cols} FROM peer_feed_cache WHERE peer_url = ?",
                (url_key,),
            ).fetchone()
            if not row:
                return None
            if int(row["expires_at"]) <= now:
                self._conn.execute("DELETE FROM peer_feed_cache WHERE peer_url = ?", (url_key,))
                self._conn.commit()
                return None
        return self._decode_peer_feed_row(row, feed_kind)

    def upsert_peer_logo(self, logo_key: str, mime: str, img_bytes: bytes) -> None:
        """Persist a peer channel logo image in SQLite for offline availability."""
        key = str(logo_key or "").strip()
        if not key or not img_bytes:
            return
        now = int(time.time())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO peer_logo_cache(logo_key, mime, img_blob, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(logo_key) DO UPDATE SET
                    mime = excluded.mime,
                    img_blob = excluded.img_blob,
                    updated_at = excluded.updated_at
                """,
                (key, str(mime or "image/png"), bytes(img_bytes), now),
            )
            self._conn.commit()

    def get_peer_logo(self, logo_key: str) -> tuple[bytes, str] | None:
        """Return (img_bytes, mime) for a cached peer logo, or None."""
        key = str(logo_key or "").strip()
        if not key:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT img_blob, mime FROM peer_logo_cache WHERE logo_key = ?", (key,)
            ).fetchone()
        if not row:
            return None
        return bytes(row["img_blob"]), str(row["mime"] or "image/png")

    def list_valid_peer_feeds(self, now_ts: int | None = None, feed_kind: str = "all") -> list[dict[str, Any]]:
        """Return all non-expired cached peer feeds, pruning any whose cache has run dry."""
        now = int(time.time() if now_ts is None else now_ts)
        cols = self._peer_feed_cols(feed_kind)
        with self._lock:
            self._conn.execute("DELETE FROM peer_feed_cache WHERE expires_at <= ?", (now,))
            rows = self._conn.execute(
                f"SELECT {cols} FROM peer_feed_cache ORDER BY peer_name"
            ).fetchall()
            self._conn.commit()
        return [self._decode_peer_feed_row(row, feed_kind) for row in rows]

    def load_dead_paths(self, max_age_sec: int = 604800) -> set[str]:
        """Return active dead/missing media paths using an in-memory cache with TTL."""
        now = int(time.time())
        cutoff = now - max(0, int(max_age_sec))
        with self._lock:
            if self._dead_paths_cache is None:
                rows = self._conn.execute(
                    "SELECT path, flagged_at FROM dead_paths WHERE flagged_at >= ?",
                    (cutoff,),
                ).fetchall()
                self._dead_paths_cache = {str(r["path"]): int(r["flagged_at"]) for r in rows}
            else:
                expired = [p for p, ts in self._dead_paths_cache.items() if ts < cutoff]
                for p in expired:
                    self._dead_paths_cache.pop(p, None)
            return {p for p, ts in self._dead_paths_cache.items() if ts >= cutoff}

    def mark_dead_paths(self, paths: Iterable[str]) -> int:
        """Persist missing media paths in SQLite and update the in-memory dead-path cache."""
        cleaned = list(dict.fromkeys(str(p).strip() for p in paths if p and str(p).strip()))
        if not cleaned:
            return 0
        now = int(time.time())
        rows = [(p, now) for p in cleaned]
        with self._lock:
            self._conn.executemany(
                "INSERT OR REPLACE INTO dead_paths(path, flagged_at) VALUES (?, ?)",
                rows,
            )
            self._conn.commit()
            if self._dead_paths_cache is not None:
                for p in cleaned:
                    self._dead_paths_cache[p] = now
        return len(cleaned)

    def unmark_dead_path(self, path: str) -> bool:
        """Remove a path from dead_paths if it is currently flagged (zero-write fast path)."""
        p = str(path or "").strip()
        if not p:
            return False
        if self._dead_paths_cache is not None and p not in self._dead_paths_cache:
            return False
        with self._lock:
            if self._dead_paths_cache is not None and p not in self._dead_paths_cache:
                return False
            cur = self._conn.execute("DELETE FROM dead_paths WHERE path = ?", (p,))
            self._conn.commit()
            if self._dead_paths_cache is not None:
                self._dead_paths_cache.pop(p, None)
            return cur.rowcount > 0

    def clear_dead_paths(self) -> int:
        """Clear all flagged dead paths from SQLite and the in-memory cache."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM dead_paths")
            self._conn.commit()
            self._dead_paths_cache = {}
            return max(0, int(cur.rowcount or 0))

    def get_holiday_spec(self, keyword: str, json_path: str) -> dict[str, Any] | None:
        """Return a single holiday spec from SQLite, re-indexing only when holidays.json changes."""
        if not keyword or not json_path or not os.path.isfile(json_path):
            return None
        try:
            st = os.stat(json_path)
            sig = f"{st.st_size}:{int(st.st_mtime)}"
        except OSError:
            return None
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = 'holidays_sig'").fetchone()
            cur_sig = row["value"].decode("utf-8", errors="ignore") if row and isinstance(row["value"], bytes) else (row["value"] if row else "")
            if cur_sig != sig:
                try:
                    with open(json_path, encoding="utf-8", errors="replace") as fh:
                        data = json.load(fh)
                    if isinstance(data, dict):
                        self._conn.execute("DELETE FROM holiday_specs")
                        self._conn.executemany(
                            "INSERT OR REPLACE INTO holiday_specs(keyword, spec_json) VALUES (?, ?)",
                            [(str(k), json.dumps(v)) for k, v in data.items() if isinstance(v, dict)],
                        )
                        self._conn.execute(
                            "INSERT OR REPLACE INTO meta(key, value) VALUES ('holidays_sig', ?)",
                            (sig.encode("utf-8"),),
                        )
                        self._conn.commit()
                except Exception:
                    return None
            hit = self._conn.execute(
                "SELECT spec_json FROM holiday_specs WHERE keyword = ?",
                (str(keyword),),
            ).fetchone()
            if hit:
                try:
                    obj = json.loads(hit["spec_json"])
                    return dict(obj) if isinstance(obj, dict) else None
                except Exception:
                    return None
        return None
