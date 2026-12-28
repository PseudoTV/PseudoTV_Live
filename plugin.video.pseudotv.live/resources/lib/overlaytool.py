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
from .overlay import _parse_xy

try:
    import xbmcgui
except ImportError:
    xbmcgui = None

_BaseDialog = xbmcgui.WindowXMLDialog if (IN_KODI and xbmcgui is not None) else object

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


def _clamp_xy(x: int, y: int, width: int, height: int, max_w: int = 1920, max_h: int = 1080) -> tuple[int, int]:
    return max(0, min(max_w - width, x)), max(0, min(max_h - height, y))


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
        self._replay_bar_bg: Any = None
        self._replay_bar_fg: Any = None
        self._vig_ctrl: Any = None
        self._bg_ctrl: Any = None
        self._win_w, self._win_h = 1920, 1080
        self._sx, self._sy = 1.0, 1.0
        self._bug_w, self._bug_h = _BUG_W, _BUG_H
        self._thumb_w, self._thumb_h = _THUMB_W, _THUMB_H
        self._gap, self._btn_w, self._btn_h = 16, 132, 34
        self._replay_box_w, self._replay_box_h, self._replay_bar_h = 400, 52, 3
        self._bug_diffuse = "0xFFFFFFFF"
        if IN_KODI and xbmcgui is not None:
            super().__init__(*args, **kwargs)

    def onInit(self) -> None:
        if not (IN_KODI and xbmcgui is not None):
            return
        from .overlay import (
            _bug_diffuse_hex,
            _overlay_brightness_diffuse,
            _scale_pos,
            compute_overlay_transparent_box,
            resolve_vignette_path,
        )

        win_w = self.getWidth() or 1920
        win_h = self.getHeight() or 1080
        sx, sy = win_w / 1920.0, win_h / 1080.0
        self._win_w, self._win_h = win_w, win_h
        self._sx, self._sy = sx, sy
        bug_w = max(64, int(round(_BUG_W * sx)))
        bug_h = max(45, int(round(_BUG_H * sy)))
        thumb_w = max(96, int(round(_THUMB_W * sx)))
        thumb_h = max(54, int(round(_THUMB_H * sy)))
        gap = max(8, int(round(16 * sx)))
        btn_w = max(110, int(round(132 * max(sx, 0.75))))
        btn_h = max(28, int(round(34 * max(sy, 0.75))))
        self._bug_w, self._bug_h = bug_w, bug_h
        self._thumb_w, self._thumb_h = thumb_w, thumb_h
        self._gap, self._btn_w, self._btn_h = gap, btn_w, btn_h
        self._bug_diffuse = "0xFFFFFFFF"
        self.bug_x, self.bug_y = _scale_pos(self.bug_x, self.bug_y, bug_w, bug_h, win_w, win_h)
        self.next_x, self.next_y = _scale_pos(self.next_x, self.next_y, min(win_w, thumb_w + gap + 180), thumb_h, win_w, win_h)
        text_x = self.next_x + thumb_w + gap
        gap_to_bug = max(16, int(round(28 * sx)))
        max_right = (self.bug_x - gap_to_bug) if self.bug_x > (text_x + 160) else (win_w - max(12, int(round(24 * sx))))
        text_w = max(160, max_right - text_x)

        media_dir = os.path.join(get_addon_path(), "resources", "skins", "default", "media")
        logo_tex = os.path.join(media_dir, "wlogo.png")
        fanart_tex = os.path.join(media_dir, "landscape.png")
        vig_raw = get_setting("Default_Overlay", "").strip()
        if vig_raw.lower() == "custom":
            vig_raw = get_setting("Default_Overlay_Custom", "").strip()
        vig_mode = vig_raw.lower()
        vig_tex = ""
        if vig_mode in ("scanlines", "vignette", "crt"):
            vig_tex = os.path.join(media_dir, "overlays", "scanlines.png" if vig_mode in ("scanlines", "crt") else "vignette.png")
        elif vig_raw and vig_mode not in ("off", "mst3k"):
            vig_tex = resolve_vignette_path(vig_raw)
        if not vig_tex:
            ratio_tex = os.path.join(media_dir, "overlays", "ratio.png")
            vig_tex = ratio_tex if os.path.isfile(ratio_tex) else ""
        fo_tex = os.path.join(media_dir, "colors", "blue.png")
        if not os.path.isfile(fo_tex):
            fo_tex = os.path.join(media_dir, "colors", "white.png")
        nofo_tex = os.path.join(media_dir, "colors", "grey.png")

        if vig_tex and os.path.isfile(vig_tex):
            box = compute_overlay_transparent_box(vig_tex)
            if box is not None:
                black_tex = os.path.join(media_dir, "colors", "black.png")
                if os.path.isfile(black_tex):
                    bx0 = int(round(box[0] * win_w))
                    by0 = int(round(box[1] * win_h))
                    bw0 = max(160, int(round((box[2] - box[0]) * win_w)))
                    bh0 = max(90, int(round((box[3] - box[1]) * win_h)))
                    self._bg_ctrl = xbmcgui.ControlImage(bx0, by0, bw0, bh0, black_tex, aspectRatio=0)
                    self.addControl(self._bg_ctrl)
            self._vig_ctrl = xbmcgui.ControlImage(0, 0, win_w, win_h, vig_tex, aspectRatio=0)
            ov_diff = _overlay_brightness_diffuse()
            if ov_diff and hasattr(self._vig_ctrl, "setColorDiffuse"):
                self._vig_ctrl.setColorDiffuse(f"0x{ov_diff}")
            self.addControl(self._vig_ctrl)

        self._bug_ctrl = xbmcgui.ControlImage(self.bug_x, self.bug_y, bug_w, bug_h, logo_tex, aspectRatio=2)
        self._next_art = xbmcgui.ControlImage(self.next_x, self.next_y, thumb_w, thumb_h, fanart_tex, aspectRatio=2)
        self._next_kicker = xbmcgui.ControlLabel(text_x, self.next_y + max(4, int(round(8 * sy))), text_w, max(18, int(round(28 * sy))), "COMING UP NEXT  •  9:30 PM", font="font12", textColor="0xFF5DADE2")
        self._next_title = xbmcgui.ControlLabel(text_x, self.next_y + max(20, int(round(40 * sy))), text_w, max(24, int(round(42 * sy))), "Sample Show (1999)", font="font14", textColor="0xFFFFFFFF")
        self._next_sub = xbmcgui.ControlLabel(text_x, self.next_y + max(44, int(round(84 * sy))), text_w, max(18, int(round(32 * sy))), "1x01  •  Sample Episode", font="font12", textColor="0xFFB0C4D8")
        box_h = max(44, int(round(52 * sy)))
        bar_h = max(2, int(round(3 * sy)))
        box_w = min(win_w - self.next_x - max(12, int(round(24 * sx))), thumb_w + gap + text_w)
        self._replay_box_w, self._replay_box_h, self._replay_bar_h = box_w, box_h, bar_h
        rep_y = max(16, self.next_y - box_h - 2)
        btn_y = rep_y + max(4, (box_h - bar_h - btn_h) // 2)
        pad_x = max(10, int(round(14 * sx)))
        self._replay_btn = xbmcgui.ControlButton(
            self.next_x + pad_x,
            btn_y,
            btn_w,
            btn_h,
            "Restart",
            focusTexture=fo_tex if os.path.isfile(fo_tex) else "",
            noFocusTexture=nofo_tex if os.path.isfile(nofo_tex) else "",
            alignment=6,
            font="font12",
            textColor="FFE0E6ED",
            focusedColor="FFFFFFFF",
        )
        timer_x = self.next_x + pad_x + btn_w + pad_x
        self._replay_lbl = xbmcgui.ControlLabel(
            timer_x,
            btn_y + max(3, int(round(5 * sy))),
            max(100, box_w - (timer_x - self.next_x) - pad_x),
            btn_h,
            "Live in 15s",
            font="font10",
            textColor="FFB0C4D8",
        )
        bar_tex = os.path.join(media_dir, "colors", "white.png")
        if not os.path.isfile(bar_tex):
            bar_tex = os.path.join(media_dir, "colors", "black.png")
        if os.path.isfile(bar_tex):
            self._replay_bar_bg = xbmcgui.ControlImage(self.next_x, rep_y + box_h - bar_h, box_w, bar_h, bar_tex, colorDiffuse="265DADE2")
            self._replay_bar_fg = xbmcgui.ControlImage(self.next_x, rep_y + box_h - bar_h, int(box_w * 0.65), bar_h, bar_tex, colorDiffuse="CC5DADE2")

        ctrls = [
            self._bug_ctrl,
            self._next_art,
            self._next_kicker,
            self._next_title,
            self._next_sub,
            self._replay_btn,
            self._replay_lbl,
        ]
        if self._replay_bar_bg is not None:
            ctrls.append(self._replay_bar_bg)
        if self._replay_bar_fg is not None:
            ctrls.append(self._replay_bar_fg)
        for ctrl in ctrls:
            self.addControl(ctrl)
        self._apply_focus_visuals()

    def _apply_focus_visuals(self) -> None:
        if not (IN_KODI and xbmcgui is not None):
            return
        is_bug = self._focus_target != "onnext"
        if self._bug_ctrl is not None:
            self._bug_ctrl.setColorDiffuse(self._bug_diffuse if is_bug else "0x66FFFFFF")
        if self._next_art is not None:
            self._next_art.setColorDiffuse("0x66FFFFFF" if is_bug else "0xFFFFFFFF")

    def _nudge(self, dx: int, dy: int) -> None:
        sx, sy = self._sx, self._sy
        if self._focus_target == "onnext":
            card_w = min(self._win_w, self._thumb_w + self._gap + 180)
            self.next_x, self.next_y = _clamp_xy(self.next_x + dx, self.next_y + dy, card_w, self._thumb_h, self._win_w, self._win_h)
            text_x = self.next_x + self._thumb_w + self._gap
            gap_to_bug = max(16, int(round(28 * sx)))
            bug_vert_overlap = (self.bug_y < self.next_y + self._thumb_h) and ((self.bug_y + self._bug_h) > self.next_y)
            max_right = (self.bug_x - gap_to_bug) if (bug_vert_overlap and self.bug_x > (text_x + 160)) else (self._win_w - max(12, int(round(24 * sx))))
            text_w = max(160, max_right - text_x)
            rep_y = max(16, self.next_y - self._replay_box_h - 2)
            btn_y = rep_y + max(4, (self._replay_box_h - self._replay_bar_h - self._btn_h) // 2)
            pad_x = max(10, int(round(14 * sx)))
            if self._next_art is not None:
                self._next_art.setPosition(self.next_x, self.next_y)
            if self._next_kicker is not None:
                self._next_kicker.setPosition(text_x, self.next_y + max(4, int(round(8 * sy))))
                self._next_kicker.setWidth(text_w)
            if self._next_title is not None:
                self._next_title.setPosition(text_x, self.next_y + max(20, int(round(40 * sy))))
                self._next_title.setWidth(text_w)
            if self._next_sub is not None:
                self._next_sub.setPosition(text_x, self.next_y + max(44, int(round(84 * sy))))
                self._next_sub.setWidth(text_w)
            if self._replay_btn is not None:
                self._replay_btn.setPosition(self.next_x + pad_x, btn_y)
            if self._replay_lbl is not None:
                self._replay_lbl.setPosition(self.next_x + pad_x + self._btn_w + pad_x, btn_y + max(3, int(round(5 * sy))))
            if self._replay_bar_bg is not None:
                self._replay_bar_bg.setPosition(self.next_x, rep_y + self._replay_box_h - self._replay_bar_h)
            if self._replay_bar_fg is not None:
                self._replay_bar_fg.setPosition(self.next_x, rep_y + self._replay_box_h - self._replay_bar_h)
        else:
            self.bug_x, self.bug_y = _clamp_xy(self.bug_x + dx, self.bug_y + dy, self._bug_w, self._bug_h, self._win_w, self._win_h)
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
