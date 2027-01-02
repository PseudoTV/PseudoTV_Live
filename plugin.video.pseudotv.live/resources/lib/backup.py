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

"""Backup & Restore (JSON export/import + settings.xml RunScript CLI) for PseudoTV Live."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from typing import Any

if not __package__:
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from resources.lib.constants import ADDON_VERSION
    from resources.lib.kodi_compat import get_addon_data_dir, log, notify
    from resources.lib.manager_ui import get_proxy_base_url
    from resources.lib.mem_store import ChannelConfig, MemStore
else:
    from .constants import ADDON_VERSION
    from .kodi_compat import get_addon_data_dir, log, notify
    from .manager_ui import get_proxy_base_url
    from .mem_store import ChannelConfig, MemStore


def export_channels(store: MemStore, dest_path: str | None = None) -> str:
    """Export all channel configurations and recordings to a compact JSON backup file."""
    if dest_path is None:
        dest_path = os.path.join(get_addon_data_dir(), "channels_backup.json")
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    payload: dict[str, Any] = {
        "version": ADDON_VERSION,
        "exported_at": int(time.time()),
        "channels": [c.to_dict() for c in store.list_channels()],
        "recordings": store.list_recordings(),
    }
    with open(dest_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    log(f"Exported {len(payload['channels'])} channels to {dest_path}")
    return dest_path


def import_channels(store: MemStore, src_path: str) -> int:
    """Import channel configurations from a JSON backup file into MemStore."""
    with open(src_path, encoding="utf-8") as fh:
        payload = json.load(fh)
    count = 0
    for item in payload.get("channels", []):
        cfg = ChannelConfig.from_dict(item)
        store.upsert_channel(cfg, mark_dirty=True)
        count += 1
    for rec in payload.get("recordings", []):
        rid = str(rec.get("id") or f"rec_{count}")
        store.add_recording(rid, rec)
    log(f"Imported {count} channels from {src_path}")
    return count


def build_full_backup_payload(store: MemStore, db: Any = None) -> dict[str, Any]:
    """Build full system backup payload (channels, DVR, seasons, fillers, durations, aspects, trailers, bookmarks, remote caches)."""
    from .fillers import get_custom_fillers

    remote_cache: dict[str, str] = {}
    if db is not None and hasattr(db, "get_meta"):
        for mk in ("avid_bumpers_cache", "ispot_adverts_cache", "trailerdb_cache"):
            val = db.get_meta(mk, "")
            if val:
                remote_cache[mk] = val
    payload: dict[str, Any] = {
        "version": ADDON_VERSION,
        "backup_type": "full",
        "exported_at": int(time.time()),
        "channels": [c.to_dict() for c in store.list_channels()],
        "recordings": store.list_recordings(),
        "timers": store.list_timers(),
        "custom_seasons": db.get_custom_seasons() if db is not None else {},
        "custom_fillers": get_custom_fillers(db) if db is not None else {},
        "duration_cache": db.dump_durations() if db is not None else {},
        "aspect_cache": db.dump_aspects() if (db is not None and hasattr(db, "dump_aspects")) else {},
        "trailer_catalog": db.list_trailers() if db is not None else [],
        "bookmarks": db.dump_bookmarks() if (db is not None and hasattr(db, "dump_bookmarks")) else {},
        "remote_filler_cache": remote_cache,
    }
    return payload


def restore_full_backup_payload(store: MemStore, payload: dict[str, Any], db: Any = None) -> dict[str, int]:
    """Restore channels, DVR, seasons, fillers, durations, aspects, trailers, bookmarks & remote caches."""
    from .fillers import save_custom_fillers

    ch_cnt = 0
    for item in payload.get("channels", []):
        store.upsert_channel(ChannelConfig.from_dict(item), mark_dirty=True)
        ch_cnt += 1
    for rec in payload.get("recordings", []):
        rid = str(rec.get("id") or f"rec_{ch_cnt}")
        store.add_recording(rid, rec)
    for tmr in payload.get("timers", []):
        tid = str(tmr.get("id") or f"tmr_{ch_cnt}")
        store.add_timer(tid, tmr)
    seasons_cnt = 0
    if db is not None and isinstance(payload.get("custom_seasons"), dict):
        merged = db.get_custom_seasons()
        merged.update(payload["custom_seasons"])
        db.save_custom_seasons(merged)
        seasons_cnt = len(payload["custom_seasons"])
    fill_cnt = 0
    if db is not None and isinstance(payload.get("custom_fillers"), dict):
        saved_f, _rej = save_custom_fillers(db, payload["custom_fillers"], merge=True)
        fill_cnt = sum(len(v) for v in saved_f.values())
    dur_cnt = 0
    if db is not None and isinstance(payload.get("duration_cache"), dict):
        dur_cnt = db.restore_durations(payload["duration_cache"])
    asp_cnt = 0
    if db is not None and hasattr(db, "restore_aspects") and isinstance(payload.get("aspect_cache"), dict):
        asp_cnt = db.restore_aspects(payload["aspect_cache"])
    tr_cnt = 0
    if db is not None and isinstance(payload.get("trailer_catalog"), list):
        tr_cnt = db.save_trailers(payload["trailer_catalog"])
    bm_cnt = 0
    if db is not None and hasattr(db, "merge_bookmarks") and isinstance(payload.get("bookmarks"), dict):
        bm_cnt = db.merge_bookmarks(payload["bookmarks"])
    rem_cnt = 0
    if db is not None and hasattr(db, "set_meta") and isinstance(payload.get("remote_filler_cache"), dict):
        for mk, val in payload["remote_filler_cache"].items():
            if mk in ("avid_bumpers_cache", "ispot_adverts_cache", "trailerdb_cache") and isinstance(val, str) and val:
                db.set_meta(mk, val)
                rem_cnt += 1
    return {
        "channels": ch_cnt,
        "custom_seasons": seasons_cnt,
        "custom_fillers": fill_cnt,
        "durations": dur_cnt,
        "aspects": asp_cnt,
        "trailers": tr_cnt,
        "bookmarks": bm_cnt,
        "remote_caches": rem_cnt,
    }


def main(argv: list[str] | None = None) -> None:
    """CLI handler invoked by settings.xml RunScript(..., Export_Channels | Import_Channels)."""
    args = argv or sys.argv
    action = args[1] if len(args) > 1 else "Export_Channels"
    base_url = get_proxy_base_url()
    bak_file = os.path.join(get_addon_data_dir(), "channels_backup.json")

    try:
        if action == "Export_Channels":
            with urllib.request.urlopen(f"{base_url}/api/export", timeout=5) as resp:
                raw = resp.read()
            os.makedirs(os.path.dirname(bak_file), exist_ok=True)
            with open(bak_file, "wb") as fh:
                fh.write(raw)
            notify("PseudoTV Live", f"Backup saved: {bak_file}")
        elif action in ("Import_Channels", "Recover_Backup"):
            if not os.path.isfile(bak_file):
                notify("PseudoTV Live", "No backup file found")
                return
            with open(bak_file, "rb") as fh:
                raw = fh.read()
            req = urllib.request.Request(
                f"{base_url}/api/import",
                data=raw,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            notify("PseudoTV Live", f"Imported {res.get('imported', 0)} channels")
    except Exception as exc:
        notify("PseudoTV Live", f"Backup operation failed: {exc}")


if __name__ == "__main__":
    main()
