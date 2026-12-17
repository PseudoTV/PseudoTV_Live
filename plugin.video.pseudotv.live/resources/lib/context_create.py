"""Context menu handler: add channel or open Channel Manager."""

import json
import sys
import urllib.request

from .kodi_compat import IN_KODI, get_info_label, notify
from .manager_ui import get_proxy_base_url, open_manager


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "open_manager"
    if action == "open_manager":
        open_manager()
        return

    if action == "add":
        label = get_info_label("ListItem.Label") or "Custom Channel"
        path = get_info_label("ListItem.FolderPath") or get_info_label("ListItem.FileNameAndPath")
        if not path:
            notify("PseudoTV Live MEM", "No playable/folder path selected")
            return
        payload = json.dumps(
            {
                "id": f"ptv_custom_{abs(hash(path)) % 100000}",
                "number": 900.0,
                "name": label,
                "source_type": "plugin" if path.startswith("plugin://") else "library",
                "source_paths": [path],
                "groups": ["Custom"],
            }
        ).encode("utf-8")
        try:
            req = urllib.request.Request(
                f"{get_proxy_base_url()}/api/channels",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=5).read()
            notify("PseudoTV Live MEM", f"Added channel: {label}")
        except Exception as exc:
            if IN_KODI:
                notify("PseudoTV Live MEM", f"Add failed: {exc}")


if __name__ == "__main__":
    main()
