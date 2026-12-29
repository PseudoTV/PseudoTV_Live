# -*- coding: utf-8 -*-
"""Lazy loader for the Channel Studio web manager HTML/CSS/JS asset."""

from __future__ import annotations

import os

_MANAGER_HTML_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "web",
    "manager.html",
)


def get_web_manager_html() -> str:
    """Read Channel Studio HTML from resources/web/manager.html on demand (0 KB RAM when unused)."""
    with open(_MANAGER_HTML_PATH, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def __getattr__(name: str) -> str:
    if name == "_WEB_MANAGER_HTML":
        return get_web_manager_html()
    raise AttributeError(name)
