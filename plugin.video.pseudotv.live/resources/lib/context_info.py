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

"""Context menu handler: Info / Match (Similar) / Browse using embedded Plot item= metadata."""

from __future__ import annotations

import os
import sys

if not __package__:
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from resources.lib.kodi_compat import (
        IN_KODI,
        execute_builtin,
        get_info_label,
        notify,
    )
    from resources.lib.mem_store import decode_plot_meta
else:
    from .kodi_compat import IN_KODI, execute_builtin, get_info_label, notify
    from .mem_store import decode_plot_meta

try:
    import xbmcgui
except ImportError:
    xbmcgui = None


def main(argv: list[str] | None = None) -> None:
    args = argv or sys.argv
    action = args[1] if len(args) > 1 else "info"
    raw_plot = get_info_label("ListItem.Plot")
    meta = decode_plot_meta(raw_plot)
    title = meta.get("t") or get_info_label("ListItem.Title") or get_info_label("ListItem.Label") or "Program"
    fpath = meta.get("f") or ""

    if action == "info":
        if IN_KODI:
            execute_builtin("Action(Info)")
        else:
            notify("PseudoTV Live", f"Info: {title}")
    elif action == "match":
        if IN_KODI and title:
            execute_builtin(f"ActivateWindow(Videos,videodb://movies/titles/?filter={title},return)")
        else:
            notify("PseudoTV Live", f"Match: {title}")
    elif action == "browse":
        folder = os.path.dirname(fpath) if fpath else ""
        if IN_KODI and folder:
            execute_builtin(f"ActivateWindow(Videos,{folder},return)")
        else:
            notify("PseudoTV Live", f"Browse: {folder or title}")


if __name__ == "__main__":
    main()
