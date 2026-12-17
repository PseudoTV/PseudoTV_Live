"""IPTV Simple PVR integration for PseudoTV Live MEM Edition."""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET

from .constants import ADDON_NAME, IPTV_SIMPLE_ID
from .kodi_compat import IN_KODI, execute_builtin, log, translate_path

try:
    import xbmcaddon
except ImportError:
    xbmcaddon = None


def configure_iptv_simple(base_url: str, instance_num: int = 1) -> bool:
    """Point pvr.iptvsimple at the in-memory HTTP proxy URLs."""
    m3u_url = f"{base_url}/m3u"
    xmltv_url = f"{base_url}/xmltv"
    genres_url = f"{base_url}/genres"

    if IN_KODI and xbmcaddon is not None:
        try:
            iptv = xbmcaddon.Addon(IPTV_SIMPLE_ID)
            changed = False
            desired = {
                "m3uPathType": "1",
                "m3uUrl": m3u_url,
                "m3uCache": "false",
                "epgPathType": "1",
                "epgUrl": xmltv_url,
                "epgCache": "false",
                "genresPathType": "1",
                "genresUrl": genres_url,
                "useEpgGenreText": "true",
                "epgIgnoreCaseForChannelIds": "true",
            }
            for k, v in desired.items():
                if iptv.getSetting(k) != v:
                    iptv.setSetting(k, v)
                    changed = True
            if changed:
                log(f"Updated {IPTV_SIMPLE_ID} settings -> {base_url}")
            return changed
        except Exception as exc:
            log(f"Failed to configure {IPTV_SIMPLE_ID} via xbmcaddon: {exc}", 1)

    # Fallback: update instance-settings XML if present
    cfg_path = translate_path(
        f"special://profile/addon_data/{IPTV_SIMPLE_ID}/instance-settings-{instance_num}.xml"
    )
    if os.path.exists(cfg_path):
        try:
            tree = ET.parse(cfg_path)
            root = tree.getroot()
            updates = {
                "kodi_addon_instance_name": ADDON_NAME,
                "m3uPathType": "1",
                "m3uUrl": m3u_url,
                "epgPathType": "1",
                "epgUrl": xmltv_url,
                "genresPathType": "1",
                "genresUrl": genres_url,
            }
            for elem in root.findall("setting"):
                sid = elem.attrib.get("id")
                if sid in updates:
                    elem.text = updates[sid]
            tree.write(cfg_path, encoding="utf-8", xml_declaration=True)
            return True
        except Exception as exc:
            log(f"Failed to update {cfg_path}: {exc}", 1)
    return False


def reload_iptv_simple() -> None:
    """Trigger Kodi PVR / IPTV Simple refresh."""
    if IN_KODI:
        execute_builtin("PVR.SearchMissingChannelIcons")
        execute_builtin("StartPVRManager")
    log("Triggered IPTV Simple reload", -1)
