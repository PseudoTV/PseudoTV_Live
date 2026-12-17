"""Backup & Restore (JSON export/import) for PseudoTV Live MEM Edition."""

from __future__ import annotations

import json
import os
import time
from typing import Any

from .constants import ADDON_VERSION
from .kodi_compat import get_addon_data_dir, log
from .mem_store import ChannelConfig, MemStore


def export_channels(store: MemStore, dest_path: str | None = None) -> str:
    """Export all channel configurations to a compact JSON backup file."""
    if dest_path is None:
        dest_path = os.path.join(get_addon_data_dir(), "channels_backup.json")
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    payload: dict[str, Any] = {
        "version": ADDON_VERSION,
        "exported_at": int(time.time()),
        "channels": [c.to_dict() for c in store.list_channels()],
    }
    with open(dest_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    log(f"Exported {len(payload['channels'])} channels to {dest_path}")
    return dest_path


def import_channels(store: MemStore, src_path: str) -> int:
    """Import channel configurations from a JSON backup file into MemStore."""
    with open(src_path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    count = 0
    for item in payload.get("channels", []):
        cfg = ChannelConfig.from_dict(item)
        store.upsert_channel(cfg, mark_dirty=True)
        count += 1
    log(f"Imported {count} channels from {src_path}")
    return count
