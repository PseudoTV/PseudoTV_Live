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

"""Settings, QR Code Dialog, and UI action dispatcher (utilities.py) for PseudoTV Live."""

from __future__ import annotations

import hashlib
import importlib
import os
import sys
from typing import Any

if not __package__:
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from resources.lib.constants import ADDON_ID, DEFAULT_PROXY_PORT
    from resources.lib.kodi_compat import (
        IN_KODI,
        detect_lan_ip,
        execute_builtin,
        get_addon_data_dir,
        get_addon_path,
        get_property,
        log,
        notify,
    )
    from resources.lib.manager_ui import get_proxy_base_url, open_manager
else:
    from .constants import ADDON_ID, DEFAULT_PROXY_PORT
    from .kodi_compat import (
        IN_KODI,
        detect_lan_ip,
        execute_builtin,
        get_addon_data_dir,
        get_addon_path,
        get_property,
        log,
        notify,
    )
    from .manager_ui import get_proxy_base_url, open_manager

try:
    import xbmcgui
except ImportError:
    xbmcgui = None

_BaseDialog = xbmcgui.WindowXMLDialog if (IN_KODI and xbmcgui is not None) else object


def get_lan_base_url() -> str:
    """Return LAN-reachable URL for QR codes (so phones can scan and open Web Manager)."""
    port_str = get_property("proxy_port")
    port = int(port_str) if port_str.isdigit() else DEFAULT_PROXY_PORT
    return f"http://{detect_lan_ip()}:{port}"


def generate_qr_png(url: str) -> str | None:
    """Generate a QR code PNG using pyqrcode and return its file path."""
    try:
        import pyqrcode
    except ImportError:
        return None
    tmp_dir = os.path.join(get_addon_data_dir(), "temp")
    os.makedirs(tmp_dir, exist_ok=True)
    digest = hashlib.md5(url.encode("utf-8")).hexdigest()[:12]
    out_path = os.path.join(tmp_dir, f"qr_{digest}.png")
    if not os.path.isfile(out_path):
        qr = pyqrcode.create(url)
        qr.png(out_path, scale=8)
    return out_path


class QRDialog(_BaseDialog):
    """Custom-skinned QR code modal (plugin.video.pseudotv.live.qrcode.xml)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.heading = kwargs.pop("heading", "PseudoTV Live")
        self.url = kwargs.pop("url", "")
        self.message = kwargs.pop("message", "")
        self.qr_path = kwargs.pop("qr_path", "")
        if IN_KODI and xbmcgui is not None:
            super().__init__(*args, **kwargs)

    def onInit(self) -> None:
        try:
            self.getControl(40000).setLabel(self.heading)
            if self.qr_path:
                self.getControl(40001).setImage(self.qr_path)
            body = f"{self.message}\n\n{self.url}".strip()
            self.getControl(40002).setText(body)
            self.getControl(40003).setLabel("Close")
        except Exception as exc:
            log(f"QRDialog onInit error: {exc}", 1)

    def onClick(self, controlId: int) -> None:
        if controlId == 40003:
            self.close()

    def onAction(self, action: Any) -> None:
        if action.getId() in (10, 92):
            self.close()


def show_qr_dialog(heading: str, url: str, message: str = "") -> None:
    """Display a QR code dialog for any URL, falling back to text dialog if needed."""
    qr_path = generate_qr_png(url)
    if IN_KODI and xbmcgui is not None and qr_path:
        try:
            dlg = QRDialog(
                "plugin.video.pseudotv.live.qrcode.xml",
                get_addon_path(),
                "default",
                "1080i",
                heading=heading,
                url=url,
                message=message,
                qr_path=qr_path,
            )
            dlg.doModal()
            del dlg
            return
        except Exception as exc:
            log(f"QRDialog failed: {exc}", 1)

    _show_text(heading, f"{message}\n{url}".strip())


def _show_text(heading: str, text: str) -> None:
    if IN_KODI and xbmcgui is not None:
        if len(text) > 350:
            xbmcgui.Dialog().textviewer(heading, text)
        else:
            xbmcgui.Dialog().ok(heading, text)
    else:
        notify(heading, text)


def _import_lib(mod_name: str):
    """Import sibling module whether utilities.py runs as package or top-level Kodi script."""
    if __package__:
        return importlib.import_module(f".{mod_name}", package=__package__)
    return importlib.import_module(f"resources.lib.{mod_name}")


def _show_utilities_menu() -> None:
    """Display the PseudoTV Live Utilities menu with 2-line descriptions."""
    if not (IN_KODI and xbmcgui is not None):
        open_manager()
        return
    items = [
        ("Channel Studio (Web / QR)", "Open or scan the QR code for the browser\nChannel Studio UI.", "Show_Remote_UI"),
        ("Position Channel Bug", "Interactively move the on-screen channel\nlogo using D-pad or arrow keys.", "Move_Channelbug"),
        ("Position OnNext Overlay", "Interactively move the Up Next programme\nbanner using D-pad or arrow keys.", "Move_OnNext"),
        ("Multiroom — Select Server", "Link IPTV Simple to another Kodi host on LAN\nor switch back to local standalone mode.", "Multiroom_Select"),
        ("Export Channels Backup", "Save all channel definitions and rules\nto a portable JSON backup file.", "Export_Channels"),
        ("Import Channels Backup", "Restore channels and rules from a saved\nPseudoTV Live JSON backup file.", "Import_Channels"),
        ("Live Status & Diagnostics (QR)", "Inspect live RAM store, EPG bounds, and\nactive proxy endpoints via QR or browser.", "Debug_QR"),
        ("Show Changelog", "View recent PseudoTV Live updates,\nfixes, and release notes.", "Show_Changelog"),
        ("Wiki & Documentation (QR)", "Scan QR code to open the PseudoTV Live\nwiki and setup documentation.", "Show_Wiki_QR"),
        ("Support Forum (QR)", "Scan QR code to open the Kodi community\nsupport thread.", "Show_Support_QR"),
        ("Clean Start (Reset Channels & PVR)", "Wipe all channels, schedules, DVR, and PVR\nguide data to start fresh as a new install.", "Clean_Start"),
        ("Open Addon Settings", "Configure playback, EPG, overlays, fillers,\nand service options.", "Open_Settings"),
    ]
    listitems = [xbmcgui.ListItem(label=lbl, label2=desc) for lbl, desc, _ in items]
    idx = xbmcgui.Dialog().select("PseudoTV Live — Utilities", listitems, useDetails=True)
    if idx < 0:
        return
    chosen = items[idx][2]
    if chosen == "Multiroom_Select":
        _import_lib("multiroom").main(["multiroom.py", "Select_Servers"])
    elif chosen in ("Export_Channels", "Import_Channels"):
        _import_lib("backup").main(["backup.py", chosen])
    else:
        run_utility_action(chosen)


def run_utility_action(action: str) -> None:
    lan_url = get_lan_base_url()
    local_url = get_proxy_base_url()

    if action == "Show_Menu":
        _show_utilities_menu()
    elif action in ("select", "Channel_Manager"):
        open_manager()
    elif action == "Show_Remote_UI":
        show_qr_dialog(
            "Channel Studio",
            f"{lan_url}/manager.html",
            "Scan with your phone or open on your network:",
        )
    elif action == "Show_Changelog":
        clog = os.path.join(get_addon_path(), "changelog.txt")
        txt = "PseudoTV Live (0.9.0+mem)"
        if os.path.isfile(clog):
            try:
                with open(clog, encoding="utf-8", errors="replace") as fh:
                    txt = fh.read()
            except OSError:
                pass
        _show_text("Changelog", txt)
    elif action == "Show_Wiki_QR":
        show_qr_dialog("PseudoTV Live Wiki", "https://github.com/PseudoTV/PseudoTV_Live/wiki", "Scan to open documentation:")
    elif action == "Show_Support_QR":
        show_qr_dialog("PseudoTV Live Support", "https://forum.kodi.tv/showthread.php?tid=355549", "Scan to open the Kodi support thread:")
    elif action == "Show_Welcome_QR":
        show_qr_dialog("Welcome to PseudoTV Live", f"{lan_url}/manager.html", "Scan to manage channels from any browser:")
    elif action == "Show_ZeroConf_QR":
        show_qr_dialog("Multiroom Peer", f"{lan_url}/pseudotv.m3u", "Scan or use this M3U URL on LAN clients:")
    elif action == "Debug_QR":
        show_qr_dialog("PseudoTV Diagnostics", f"{lan_url}/api/status", "Scan to inspect live RAM & channel stats:")
    elif action == "Clean_Start":
        import urllib.request

        if IN_KODI and xbmcgui is not None:
            ok = xbmcgui.Dialog().yesno(
                "Clean Start — Reset PseudoTV Live",
                "Wipe all channels, schedules, DVR recordings, timers, cached logos, and PVR guide data to start fresh?",
            )
            if not ok:
                return
        reset_ok = False
        try:
            req = urllib.request.Request(
                f"{local_url}/api/reset",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                reset_ok = resp.status == 200
        except Exception:
            reset_ok = False
        if not reset_ok:
            db = _import_lib("db").MemDatabase()
            db.wipe_all()
            db.close()
            _import_lib("iptv_simple").reload_iptv_simple()
        notify("PseudoTV Live", "Clean start complete — PVR & channels reset")
    elif action in ("Move_OnNext", "Move_Channelbug"):
        _import_lib("overlaytool").run_overlay_tool(focus="onnext" if action == "Move_OnNext" else "bug")
    elif action == "Select_Overlay":
        ov_mod = _import_lib("overlay")
        entries = ov_mod.list_overlay_vignettes()
        if not entries:
            notify("PseudoTV Live", "No overlay images found in configured Resource Overlays packs")
            return
        if xbmcgui is not None:
            items = []
            for e in entries:
                li = xbmcgui.ListItem(label=e["label"], label2=e["value"])
                thumb = ov_mod.resolve_vignette_path(e["value"])
                if thumb:
                    li.setArt({"icon": thumb, "thumb": thumb})
                items.append(li)
            idx = xbmcgui.Dialog().select("Browse Overlay Resource Packs", items, useDetails=True)
            if idx >= 0:
                chosen = entries[idx]
                kodi_compat = _import_lib("kodi_compat")
                kodi_compat.set_setting("Default_Overlay", "custom")
                kodi_compat.set_setting("Default_Overlay_Custom", chosen["value"])
                notify("Default Overlay Updated", chosen["label"])
    elif action == "Logger":
        show_qr_dialog("PseudoTV Status", f"{local_url}/api/status", "Live diagnostics JSON endpoint:")
    else:
        execute_builtin(f"Addon.OpenSettings({ADDON_ID})")


def main(argv: list[str] | None = None) -> None:
    args = argv or sys.argv
    action = args[1] if len(args) > 1 else "Show_Menu"
    run_utility_action(action)


if __name__ == "__main__":
    main()
