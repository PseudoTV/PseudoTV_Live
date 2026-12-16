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
class ServerEntry:
    """Typed multi-room peer entry stored in servers.json."""
    name: str = ''
    host: str = ''
    enabled: bool = False
    online: bool = False
    md5: str = ''
    channels: List[Any] = field(default_factory=list)
    settings: Dict[str, Any] = field(default_factory=dict)
    resume: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]] = None) -> 'ServerEntry':
        src = data or {}
        return cls(
            name=str(src.get('name', '')),
            host=str(src.get('host', '')),
            enabled=bool(src.get('enabled', False)),
            online=bool(src.get('online', False)),
            md5=str(src.get('md5', '')),
            channels=list(src.get('channels') or []),
            settings=dict(src.get('settings') or {}),
            resume=list(src.get('resume') or []),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
