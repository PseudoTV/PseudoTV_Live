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

"""Channel Studio QR launcher for PseudoTV Live."""

from __future__ import annotations

from urllib.parse import quote

from .constants import DEFAULT_PROXY_HOST, DEFAULT_PROXY_PORT
from .kodi_compat import IN_KODI, get_property, log, notify


def get_proxy_base_url() -> str:
    port_str = get_property("proxy_port")
    port = int(port_str) if port_str.isdigit() else DEFAULT_PROXY_PORT
    return f"http://{DEFAULT_PROXY_HOST}:{port}"


def open_manager(focus_channel_id: str = "") -> None:
    """Display the Channel Studio QR code & LAN URL dialog."""
    from .utilities import get_lan_base_url, show_qr_dialog

    lan_url = get_lan_base_url()
    target = f"{lan_url}/manager.html"
    if focus_channel_id:
        target = f"{target}#ch={quote(focus_channel_id)}"

    if not IN_KODI:
        log(f"Channel Studio available at {target}")
        return

    try:
        show_qr_dialog(
            "Channel Studio",
            target,
            "Scan with your phone or open in any browser to manage channels:",
        )
    except Exception as exc:
        log(f"Channel Studio QR dialog error: {exc}", 1)
        notify("PseudoTV Live", f"Channel Studio: {target}")
