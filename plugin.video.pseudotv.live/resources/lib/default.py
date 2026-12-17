"""Plugin entry point for PseudoTV Live MEM Edition."""

import sys
from .playback import handle_plugin_call

if __name__ == "__main__":
    handle_plugin_call(sys.argv)
