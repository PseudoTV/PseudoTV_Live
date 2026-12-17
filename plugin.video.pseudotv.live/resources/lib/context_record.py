"""Context menu handler: record / delete recording."""

import sys
from .kodi_compat import get_info_label, notify


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "add"
    title = get_info_label("ListItem.Title") or get_info_label("ListItem.Label")
    notify("PseudoTV Live MEM", f"Recording ({action}): {title or 'Item'}")


if __name__ == "__main__":
    main()
