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
from typing import Any, Dict, List, Optional


@dataclass
class Channel:
    """Typed channel configuration model backed by stdlib dataclasses."""
    id: str = ''
    type: str = ''
    number: int = 0
    name: str = ''
    logo: str = ''
    path: List[str] = field(default_factory=list)
    group: List[str] = field(default_factory=list)
    rules: Dict[Any, Any] = field(default_factory=dict)
    catchup: str = ''
    radio: bool = False
    favorite: bool = False
    changed: bool = False
    enable: bool = True

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]] = None) -> 'Channel':
        src = data or {}
        path = src.get('path', [])
        if isinstance(path, (str, bytes)):
            path = [path] if path else []
        group = src.get('group', [])
        if isinstance(group, (str, bytes)):
            group = [group] if group else []
        rules = src.get('rules')
        if not isinstance(rules, dict):
            rules = {}
        return cls(
            id=str(src.get('id', '')),
            type=str(src.get('type', '')),
            number=src.get('number', 0) or 0,
            name=str(src.get('name', '')),
            logo=str(src.get('logo', '')),
            path=list(path),
            group=list(group),
            rules=dict(rules),
            catchup=str(src.get('catchup', '')),
            radio=bool(src.get('radio', False)),
            favorite=bool(src.get('favorite', False)),
            changed=bool(src.get('changed', False)),
            enable=bool(src.get('enable', True)),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def defaults_dict(cls) -> Dict[str, Any]:
        return asdict(cls())
