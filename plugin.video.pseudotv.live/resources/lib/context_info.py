"""Context menu handler: info / match / browse."""

import sys
from .kodi_compat import get_info_label, notify


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "info"
    title = get_info_label("ListItem.Title") or get_info_label("ListItem.Label")
    notify("PseudoTV Live MEM", f"{action.title()}: {title or 'Unknown'}")


if __name__ == "__main__":
    main()
