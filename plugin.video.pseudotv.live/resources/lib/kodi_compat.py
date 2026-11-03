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
#
# -*- coding: utf-8 -*-
"""Kodi GUI-build variance shims.

Known breakages across Kodi versions/builds live here so the next alpha
change is a one-file fix:
- ControlGroup.addControl missing/raising on some builds.
- ControlLabel rejecting shadowColor kwarg (TypeError).
"""
from typing import Any

import xbmcgui

def createLabel(x: int, y: int, w: int, h: int, text: str = '', **kwargs: Any) -> 'xbmcgui.ControlLabel':
    """ControlLabel, dropping kwargs the build's constructor rejects."""
    try:    return xbmcgui.ControlLabel(x, y, w, h, text, **kwargs)
    except TypeError:
        kwargs.pop('shadowColor', None)
        return xbmcgui.ControlLabel(x, y, w, h, text, **kwargs)

def addControlsToGroup(group: Any, controls: list) -> bool:
    """Add controls to a ControlGroup; False if the build lacks ControlGroup.addControl."""
    try:
        for control in controls: group.addControl(control)
        return True
    except Exception: return False
