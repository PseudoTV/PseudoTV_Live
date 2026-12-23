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

"""Interactive XY positioning tool for Channel Bug and OnNext overlay."""

from __future__ import annotations

import os
import re
from typing import Any

from .kodi_compat import (
    IN_KODI,
    get_addon_path,
    get_setting,
    get_setting_int,
    log,
    notify,
    set_setting,
)

try:
    import xbmcgui
except ImportError:
    xbmcgui = None

_BaseDialog = xbmcgui.WindowXMLDialog if (IN_KODI and xbmcgui is not None) else object
_POS_RE = re.compile(r"(-?\d+)\s*,\s*(-?\d+)")

_DEFAULT_BUG_XY = (1720, 930)
_DEFAULT_ONNEXT_XY = (72, 864)
_BUG_W, _BUG_H = 136, 96
_CARD_W, _CARD_H = 760, 126
_THUMB_W, _THUMB_H = 224, 126

_ACTION_LEFT = 1
_ACTION_RIGHT = 2
_ACTION_UP = 3
_ACTION_DOWN = 4
_ACTION_SELECT = {7, 100}
_ACTION_CLOSE = {9, 10, 13, 92, 110}
_ACTION_RESET = {101, 117}


def _parse_xy(raw: str, default_xy: tuple[int, int]) -> tuple[int, int]:
    if raw:
        m = _POS_RE.search(raw)
        if m:
            return int(m.group(1)), int(m.group(2))
    return default_xy


def _clamp_xy(x: int, y: int, width: int, height: int) -> tuple[int, int]:
    return max(0, min(1920 - width, x)), max(0, min(1080 - height, y))


class OverlayTool(_BaseDialog):
    """WindowXMLDialog allowing D-pad/arrow positioning of Channel Bug and OnNext."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._focus_target = str(kwargs.pop("focus_target", "bug")).lower()
        self.bug_x, self.bug_y = _parse_xy(get_setting("Channel_Bug_Position_XY", ""), _DEFAULT_BUG_XY)
        self.next_x, self.next_y = _parse_xy(get_setting("OnNext_Position_XY", ""), _DEFAULT_ONNEXT_XY)
        self._bug_ctrl: Any = None
        self._next_bg: Any = None
        self._next_bar: Any = None
        self._next_art: Any = None
        self._next_kicker: Any = None
        self._next_title: Any = None
        self._next_sub: Any = None
        self._replay_btn: Any = None
        self._replay_lbl: Any = None
        self._vig_ctrl: Any = None
        if IN_KODI and xbmcgui is not None:
            super().__init__(*args, **kwargs)

    def onInit(self) -> None:
        if not (IN_KODI and xbmcgui is not None):
            return
        from .overlay import _scale_pos

        win_w = self.getWidth() or 1920
        win_h = self.getHeight() or 1080
        sx, sy = win_w / 1920.0, win_h / 1080.0
        bug_w = max(64, int(round(_BUG_W * sx)))
        bug_h = max(45, int(round(_BUG_H * sy)))
        thumb_w = max(96, int(round(_THUMB_W * sx)))
        thumb_h = max(54, int(round(_THUMB_H * sy)))
        gap = max(8, int(round(16 * sx)))
        self.bug_x, self.bug_y = _scale_pos(self.bug_x, self.bug_y, bug_w, bug_h, win_w, win_h)
        self.next_x, self.next_y = _scale_pos(self.next_x, self.next_y, min(win_w, thumb_w + gap + 180), thumb_h, win_w, win_h)
        text_x = self.next_x + thumb_w + gap
        gap_to_bug = max(16, int(round(28 * sx)))
        max_right = (self.bug_x - gap_to_bug) if self.bug_x > (text_x + 160) else (win_w - max(12, int(round(24 * sx))))
        text_w = max(160, max_right - text_x)

        media_dir = os.path.join(get_addon_path(), "resources", "skins", "default", "media")
        logo_tex = os.path.join(media_dir, "wlogo.png")
        fanart_tex = os.path.join(media_dir, "landscape.png")
        vig_tex = os.path.join(media_dir, "overlays", "ratio.png")
        fo_tex = os.path.join(media_dir, "buttons", "dialogbutton-fo.png")
        nofo_tex = os.path.join(media_dir, "buttons", "dialogbutton-nofo.png")

        if os.path.isfile(vig_tex):
            self._vig_ctrl = xbmcgui.ControlImage(0, 0, win_w, win_h, vig_tex, aspectRatio=0)
            self.addControl(self._vig_ctrl)

        self._bug_ctrl = xbmcgui.ControlImage(self.bug_x, self.bug_y, bug_w, bug_h, logo_tex, aspectRatio=2)
        self._next_art = xbmcgui.ControlImage(self.next_x, self.next_y, thumb_w, thumb_h, fanart_tex, aspectRatio=2)
        self._next_kicker = xbmcgui.ControlLabel(text_x, self.next_y + max(4, int(round(8 * sy))), text_w, max(18, int(round(28 * sy))), "COMING UP NEXT  •  9:30 PM", font="font12", textColor="0xFF5DADE2")
        self._next_title = xbmcgui.ControlLabel(text_x, self.next_y + max(20, int(round(40 * sy))), text_w, max(24, int(round(42 * sy))), "Sample Show (1999)", font="font14", textColor="0xFFFFFFFF")
        self._next_sub = xbmcgui.ControlLabel(text_x, self.next_y + max(44, int(round(84 * sy))), text_w, max(18, int(round(32 * sy))), "1x01  •  Sample Episode", font="font12", textColor="0xFFB0C4D8")
        btn_w = max(110, int(round(132 * max(sx, 0.75))))
        btn_h = max(28, int(round(34 * max(sy, 0.75))))
        rep_y = max(16, self.next_y - max(44, int(round(52 * sy))) - 2)
        self._replay_btn = xbmcgui.ControlButton(
            self.next_x + max(10, int(round(14 * sx))),
            rep_y + 4,
            btn_w,
            btn_h,
            "Restart",
            focusTexture=fo_tex if os.path.isfile(fo_tex) else "",
            noFocusTexture=nofo_tex if os.path.isfile(nofo_tex) else "",
            alignment=6,
            font="font12",
            textColor="FFFFFFFF",
            focusedColor="FF141414",
        )
        self._replay_lbl = xbmcgui.ControlLabel(
            self.next_x + max(10, int(round(14 * sx))) + btn_w + 14,
            rep_y + 9,
            180,
            btn_h,
            "Live in 15s",
            font="font10",
            textColor="FFB0C4D8",
        )

        for ctrl in (
            self._bug_ctrl,
            self._next_art,
            self._next_kicker,
            self._next_title,
            self._next_sub,
            self._replay_btn,
            self._replay_lbl,
        ):
            self.addControl(ctrl)
        self._apply_focus_visuals()

    def _apply_focus_visuals(self) -> None:
        if not (IN_KODI and xbmcgui is not None):
            return
        is_bug = self._focus_target != "onnext"
        if self._bug_ctrl is not None:
            self._bug_ctrl.setColorDiffuse("0xFFFFFFFF" if is_bug else "0x66FFFFFF")
        if self._next_art is not None:
            self._next_art.setColorDiffuse("0x66FFFFFF" if is_bug else "0xFFFFFFFF")

    def _nudge(self, dx: int, dy: int) -> None:
        if self._focus_target == "onnext":
            self.next_x, self.next_y = _clamp_xy(self.next_x + dx, self.next_y + dy, _CARD_W, _CARD_H)
            if self._next_art is not None:
                self._next_art.setPosition(self.next_x, self.next_y)
            if self._next_kicker is not None:
                self._next_kicker.setPosition(self.next_x + 240, self.next_y + 8)
            if self._next_title is not None:
                self._next_title.setPosition(self.next_x + 240, self.next_y + 40)
            if self._next_sub is not None:
                self._next_sub.setPosition(self.next_x + 240, self.next_y + 84)
            if self._replay_btn is not None:
                self._replay_btn.setPosition(self.next_x + 14, max(16, self.next_y - 50))
            if self._replay_lbl is not None:
                self._replay_lbl.setPosition(self.next_x + 160, max(21, self.next_y - 45))
        else:
            self.bug_x, self.bug_y = _clamp_xy(self.bug_x + dx, self.bug_y + dy, _BUG_W, _BUG_H)
            if self._bug_ctrl is not None:
                self._bug_ctrl.setPosition(self.bug_x, self.bug_y)

    def _reset_current(self) -> None:
        if self._focus_target == "onnext":
            self.next_x, self.next_y = _DEFAULT_ONNEXT_XY
        else:
            self.bug_x, self.bug_y = _DEFAULT_BUG_XY
        self._nudge(0, 0)

    def _save_and_close(self) -> None:
        set_setting("Channel_Bug_Position_XY", f"({self.bug_x}, {self.bug_y})")
        set_setting("OnNext_Position_XY", f"({self.next_x}, {self.next_y})")
        notify(
            "PseudoTV Live",
            f"Saved Bug ({self.bug_x}, {self.bug_y}) / OnNext ({self.next_x}, {self.next_y})",
        )
        if IN_KODI and xbmcgui is not None:
            self.close()

    def onAction(self, action: Any) -> None:
        aid = action.getId() if hasattr(action, "getId") else int(action or 0)
        step = max(5, min(60, get_setting_int("Overlay_Move_Step", 20)))
        if aid == _ACTION_LEFT:
            self._nudge(-step, 0)
        elif aid == _ACTION_RIGHT:
            self._nudge(step, 0)
        elif aid == _ACTION_UP:
            self._nudge(0, -step)
        elif aid == _ACTION_DOWN:
            self._nudge(0, step)
        elif aid in _ACTION_SELECT:
            self._focus_target = "bug" if self._focus_target == "onnext" else "onnext"
            self._apply_focus_visuals()
        elif aid in _ACTION_RESET:
            self._reset_current()
        elif aid in _ACTION_CLOSE:
            self._save_and_close()


def run_overlay_tool(focus: str = "bug") -> bool:
    """Launch the interactive OverlayTool dialog, or notify when outside Kodi."""
    if not (IN_KODI and xbmcgui is not None):
        log(f"OverlayTool skipped (not in Kodi): focus={focus}")
        return False
    try:
        dlg = OverlayTool(
            "plugin.video.pseudotv.live.overlaytool.xml",
            get_addon_path(),
            "default",
            "1080i",
            focus_target=focus,
        )
        dlg.doModal()
        del dlg
        return True
    except Exception as exc:
        log(f"OverlayTool failed: {exc}")
        notify("PseudoTV Live", f"Overlay positioning failed: {exc}")
        return False
