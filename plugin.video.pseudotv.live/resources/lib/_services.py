"""Kodi service entrypoint for PseudoTV Live MEM Edition."""

from .services import MemService

if __name__ == "__main__":
    MemService().run_forever()
