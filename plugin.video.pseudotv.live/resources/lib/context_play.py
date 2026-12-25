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

"""Context menu handler: Play Programme / Play Continuous Channel Playlist."""

from __future__ import annotations

import os
import sys

if not __package__:
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from resources.lib.kodi_compat import get_info_label, notify
    from resources.lib.mem_store import decode_plot_meta
    from resources.lib.playback import (
        _launch_vod_detached,
        play_continuous_playlist,
        resolve_channel_play,
    )
else:
    from .kodi_compat import get_info_label, notify
    from .mem_store import decode_plot_meta
    from .playback import (
        _launch_vod_detached,
        play_continuous_playlist,
        resolve_channel_play,
    )

try:
    import xbmc
except ImportError:
    xbmc = None


def main(argv: list[str] | None = None) -> None:
    args = argv or sys.argv
    mode = args[1] if len(args) > 1 else "playlist"
    meta = decode_plot_meta(get_info_label("ListItem.Plot"))
    chid = str(meta.get("c") or "")
    fpath = str(meta.get("f") or "")
    title = str(meta.get("t") or get_info_label("ListItem.Title") or "")

    if not chid and not fpath:
        notify("PseudoTV Live", "No playable PseudoTV programme selected")
        return

    if mode == "playlist" and chid:
        play_continuous_playlist(chid, first_path=fpath, first_title=title)
    else:
        resolved = resolve_channel_play(chid, force_vod_path=fpath, explicit_seek=0, explicit_title=title)
        if resolved:
            _launch_vod_detached(chid, resolved, handle=-1)


if __name__ == "__main__":
    main()
