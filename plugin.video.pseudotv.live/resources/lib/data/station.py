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
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

_HYPHEN_MAP = {
    'tvg_shift': 'tvg-shift',
    'x_tvg_url': 'x-tvg-url',
    'media_dir': 'media-dir',
    'media_size': 'media-size',
    'media_type': 'media-type',
    'catchup_source': 'catchup-source',
    'catchup_days': 'catchup-days',
    'catchup_correction': 'catchup-correction',
    'provider_type': 'provider-type',
    'provider_logo': 'provider-logo',
    'provider_countries': 'provider-countries',
    'provider_languages': 'provider-languages',
    'x_playlist_type': 'x-playlist-type',
}


@dataclass
class M3UStation:
    """Typed M3U station entry with hyphenated IPTV Simple key mapping."""
    id: str = ''
    number: Any = 0
    name: str = ''
    logo: str = ''
    group: List[str] = field(default_factory=list)
    catchup: str = 'vod'
    radio: bool = False
    favorite: bool = False
    realtime: bool = False
    media: Any = ''
    label: str = ''
    url: str = ''
    tvg_shift: str = ''
    x_tvg_url: str = ''
    media_dir: str = ''
    media_size: str = ''
    media_type: str = ''
    catchup_source: str = ''
    catchup_days: str = ''
    catchup_correction: str = ''
    provider: str = ''
    provider_type: str = 'addon'
    provider_logo: str = ''
    provider_countries: str = ''
    provider_languages: str = ''
    x_playlist_type: str = ''
    kodiprops: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]] = None) -> 'M3UStation':
        src = data or {}
        kwargs: Dict[str, Any] = {}
        for f_name in cls.__dataclass_fields__:
            ext_key = _HYPHEN_MAP.get(f_name, f_name)
            if ext_key in src:
                val = src[ext_key]
                if isinstance(val, list):
                    val = list(val)
                kwargs[f_name] = val
        return cls(**kwargs)

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for f_name in self.__dataclass_fields__:
            ext_key = _HYPHEN_MAP.get(f_name, f_name)
            val = getattr(self, f_name)
            out[ext_key] = list(val) if isinstance(val, list) else val
        return out
