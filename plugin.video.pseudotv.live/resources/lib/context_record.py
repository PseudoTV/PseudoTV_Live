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

"""Context menu handler: DVR Recordings (from start / live offset) & Watch/Record Timers."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.request

if not __package__:
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from resources.lib.kodi_compat import IN_KODI, get_info_label, notify
    from resources.lib.mem_store import decode_plot_meta
    from resources.lib.playback import (
        fetch_now_playing_from_proxy,
        get_active_proxy_base_url,
        schedule_timer_via_proxy,
    )
else:
    from .kodi_compat import IN_KODI, get_info_label, notify
    from .mem_store import decode_plot_meta
    from .playback import (
        fetch_now_playing_from_proxy,
        get_active_proxy_base_url,
        schedule_timer_via_proxy,
    )

try:
    import xbmcgui
except ImportError:
    xbmcgui = None


def main(argv: list[str] | None = None) -> None:
    args = argv or sys.argv
    action = args[1] if len(args) > 1 else "add"
    base_url = get_active_proxy_base_url()
    meta = decode_plot_meta(get_info_label("ListItem.Plot"))
    chid = str(meta.get("c") or "")
    title = str(meta.get("t") or get_info_label("ListItem.Title") or get_info_label("ListItem.Label") or "Recording")
    fpath = str(meta.get("f") or get_info_label("ListItem.FileNameAndPath") or "")
    dur = int(meta.get("d") or 1800)
    ch_name = get_info_label("ListItem.ChannelName") or chid
    rec_id = "rec_" + hashlib.md5(f"{title}:{fpath}".encode("utf-8")).hexdigest()[:12]

    try:
        if action == "add":
            if not fpath:
                notify("PseudoTV Live", "Cannot record item without media path")
                return

            seek_sec = 0
            now_prog = fetch_now_playing_from_proxy(chid, base_url=base_url) if chid else None
            is_airing_now = bool(now_prog and now_prog.get("path") == fpath)

            if IN_KODI and xbmcgui is not None:
                dlg = xbmcgui.Dialog()
                if is_airing_now:
                    live_offset = max(0, int(now_prog.get("offset", 0)) - 5)
                    items = [
                        xbmcgui.ListItem(label="Save to DVR Recordings (From Beginning)", label2="Add to PVR Recordings and play\nfrom the start (0:00)."),
                        xbmcgui.ListItem(label=f"Save to DVR Recordings (Resume +{live_offset // 60}m)", label2="Add to PVR Recordings and resume\nnear the current live broadcast point."),
                    ]
                    c_idx = dlg.select(f"Record — {title}", items, useDetails=True)
                    if c_idx < 0:
                        return
                    if c_idx == 1:
                        seek_sec = live_offset
                else:
                    items = [
                        xbmcgui.ListItem(label="Add to DVR Recordings Immediately", label2="Save this programme to PVR Recordings\nfor instant on-demand playback."),
                        xbmcgui.ListItem(label="Set Auto-Tune Watch Reminder (+30m)", label2="Notify and auto-tune Kodi to this channel\nwhen the reminder timer fires."),
                    ]
                    c_idx = dlg.select(f"DVR & Timers — {title}", items, useDetails=True)
                    if c_idx < 0:
                        return
                    if c_idx == 1:
                        start_ts = int(time.time()) + 1800
                        tid = "tmr_" + hashlib.md5(f"watch:{chid}:{title}".encode("utf-8")).hexdigest()[:12]
                        schedule_timer_via_proxy(
                            {
                                "id": tid,
                                "type": "watch",
                                "channel_id": chid,
                                "channel_name": ch_name,
                                "title": title,
                                "path": fpath,
                                "start": start_ts,
                                "duration": dur,
                            }
                        )
                        notify("PseudoTV Live", f"Watch Reminder set: {title}")
                        return

            payload = json.dumps(
                {
                    "id": rec_id,
                    "title": title,
                    "path": fpath,
                    "duration": dur,
                    "seek": seek_sec,
                    "added_at": int(time.time()),
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url}/api/recordings",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=5).read()
            notify("PseudoTV Live", f"Added Recording: {title}")

        elif action == "del":
            from urllib.parse import unquote

            target_id = ""
            matched_title = title
            pvr_tail = os.path.splitext(os.path.basename(unquote(fpath).rstrip("/\\")))[0].strip().lower() if fpath else ""
            title_l = title.strip().lower()
            try:
                with urllib.request.urlopen(f"{base_url}/api/recordings", timeout=4) as resp:
                    recs = json.loads(resp.read().decode("utf-8")).get("recordings", [])
                for r in recs:
                    rt = str(r.get("title") or "").strip()
                    rtl = rt.lower()
                    if (
                        r.get("id") == rec_id
                        or (title_l and rtl == title_l)
                        or (pvr_tail and rtl == pvr_tail)
                        or (fpath and str(r.get("path") or "") == fpath)
                    ):
                        target_id = str(r.get("id") or "")
                        matched_title = rt or title
                        break
            except Exception:
                pass
            if not target_id:
                notify("PseudoTV Live", f"Recording not found: {title}")
                return
            req = urllib.request.Request(f"{base_url}/api/recordings/{target_id}", method="DELETE")
            urllib.request.urlopen(req, timeout=5).read()
            notify("PseudoTV Live", f"Removed Recording: {matched_title}")
    except Exception as exc:
        notify("PseudoTV Live", f"Recording failed: {exc}")


if __name__ == "__main__":
    main()
