#   Copyright (C) 2026 Lunatixz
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
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, TypedDict


class ProgrammeItem(TypedDict, total=False):
    """Zero-overhead static schema for XMLTV programme dicts."""
    channel: str
    start: str
    stop: str
    title: List[Any]
    desc: List[Any]
    category: List[Any]
    icon: List[Dict[str, str]]
    length: Dict[str, str]
    rating: List[Dict[str, str]]


@dataclass
class Program:
    """Typed single-programme helper for building/inspecting XMLTV items."""
    channel: str = ''
    start: str = ''
    stop: str = ''
    title: str = ''
    desc: str = ''
    categories: List[str] = field(default_factory=list)
    length: int = 0

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]] = None) -> 'Program':
        src = data or {}
        title = src.get('title', '')
        if isinstance(title, list) and title:
            title = title[0][0] if isinstance(title[0], (list, tuple)) else str(title[0])
        desc = src.get('desc', '')
        if isinstance(desc, list) and desc:
            desc = desc[0][0] if isinstance(desc[0], (list, tuple)) else str(desc[0])
        length = src.get('length', 0)
        if isinstance(length, dict):
            try:
                length = int(length.get('length', 0) or 0)
            except (ValueError, TypeError):
                length = 0
        return cls(
            channel=str(src.get('channel', '')),
            start=str(src.get('start', '')),
            stop=str(src.get('stop', '')),
            title=str(title or ''),
            desc=str(desc or ''),
            categories=list(src.get('categories') or []),
            length=int(length or 0),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
