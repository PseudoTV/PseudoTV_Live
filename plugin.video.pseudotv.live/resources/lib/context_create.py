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

"""Context menu handler: Add Channel from any Kodi folder/addon or Open Channel Manager on slot."""

from __future__ import annotations

import json
import os
import sys
import urllib.request

if not __package__:
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from resources.lib.constants import ADDON_NAME, CHANNEL_LIMIT
    from resources.lib.kodi_compat import IN_KODI, get_info_label, notify
    from resources.lib.mem_store import decode_plot_meta
    from resources.lib.playback import get_active_proxy_base_url
    from resources.lib.source_browser import (
        apply_parsed_source_to_channel,
        parse_and_normalize_path,
    )
else:
    from .constants import ADDON_NAME, CHANNEL_LIMIT
    from .kodi_compat import IN_KODI, get_info_label, notify
    from .mem_store import decode_plot_meta
    from .playback import get_active_proxy_base_url
    from .source_browser import apply_parsed_source_to_channel, parse_and_normalize_path

try:
    import xbmcgui
except ImportError:
    xbmcgui = None


def _next_free_channel_number(base_url: str) -> int:
    used: set[int] = set()
    try:
        with urllib.request.urlopen(f"{base_url}/api/channels", timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for ch in data.get("channels", []):
            used.add(int(float(ch.get("number", 0))))
    except Exception:
        pass
    for slot in range(1, CHANNEL_LIMIT + 1):
        if slot not in used:
            return slot
    return 1


def main(argv: list[str] | None = None) -> None:
    args = argv or sys.argv
    action = args[1] if len(args) > 1 else "open_manager"

    if action == "open_manager":
        from resources.lib.manager_ui import open_manager
        meta = decode_plot_meta(get_info_label("ListItem.Plot"))
        open_manager(focus_channel_id=str(meta.get("c") or ""))
        return

    if action == "add":
        li = getattr(sys, "listitem", None)
        path = ""
        label = ""
        if li is not None:
            try:
                path = li.getPath() or ""
                label = li.getLabel() or ""
            except Exception:
                pass
        path = path or get_info_label("ListItem.FolderPath") or get_info_label("ListItem.FileNameAndPath")
        label = (label or get_info_label("ListItem.Label") or "").strip()

        if not path:
            notify("PseudoTV Live", "No playable folder or source path selected")
            return

        if IN_KODI and xbmcgui is not None:
            if not xbmcgui.Dialog().yesno(
                ADDON_NAME,
                f"Create a new PseudoTV Live channel from '{label or path}'?",
            ):
                return

        base_url = get_active_proxy_base_url()
        slot = _next_free_channel_number(base_url)
        parsed = parse_and_normalize_path(path)
        new_ch = {
            "id": f"ptv_{slot}",
            "number": float(slot),
            "name": label or parsed.get("suggested_name") or f"Channel {slot}",
            "groups": ["Custom"],
            "favorite": True,
            "enabled": True,
            "catchup": True,
        }
        apply_parsed_source_to_channel(new_ch, parsed, append=False)
        if label:
            new_ch["name"] = label

        try:
            body = json.dumps({"upserts": [new_ch], "deletes": []}).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url}/api/channels/batch",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=20).read()
            notify("PseudoTV Live", f"Channel {slot}: {new_ch['name']} Added!")
        except Exception as exc:
            notify("PseudoTV Live", f"Add channel failed: {exc}")


if __name__ == "__main__":
    main()
