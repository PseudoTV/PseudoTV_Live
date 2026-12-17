"""Predefined & seasonal channel templates for PseudoTV Live MEM Edition."""

from __future__ import annotations

import datetime
from typing import Any

from .constants import SRC_LIBRARY, SRC_SEASONAL
from .mem_store import ChannelConfig

SEASONAL_WINDOWS = [
    # (name, month, day_start, day_end, keywords)
    ("Halloween", 10, 15, 31, ["Horror", "Thriller"]),
    ("Thanksgiving", 11, 20, 30, ["Family", "Comedy"]),
    ("Holiday", 12, 1, 26, ["Family", "Fantasy"]),
    ("New Year", 12, 27, 31, ["Music", "Comedy"]),
    ("Valentine", 2, 10, 15, ["Romance", "Comedy"]),
]


def build_predefined_channels(
    movie_genres: list[str] | None = None,
    tv_genres: list[str] | None = None,
) -> list[ChannelConfig]:
    """Generate default/predefined channels from Kodi library genres."""
    chans: list[ChannelConfig] = [
        ChannelConfig(
            id="ptv_1",
            number=1.0,
            name="Movies",
            source_type=SRC_LIBRARY,
            source_paths=["movies"],
            groups=["Movies"],
            rules={"order": "random", "deduplicate": True},
        ),
        ChannelConfig(
            id="ptv_2",
            number=2.0,
            name="TV Shows",
            source_type=SRC_LIBRARY,
            source_paths=["episodes"],
            groups=["TV"],
            rules={"order": "interleave", "deduplicate": True},
        ),
        ChannelConfig(
            id="ptv_3",
            number=3.0,
            name="Music Videos",
            source_type=SRC_LIBRARY,
            source_paths=["musicvideos"],
            groups=["Music"],
            rules={"order": "random", "deduplicate": True},
        ),
    ]

    num = 10.0
    for g in (movie_genres or [])[:10]:
        chans.append(
            ChannelConfig(
                id=f"ptv_{int(num)}",
                number=num,
                name=f"{g} Movies",
                source_type=SRC_LIBRARY,
                source_paths=[f"videodb://movies/genres/{g}/"],
                groups=["Movies", g],
                rules={"order": "random", "deduplicate": True},
            )
        )
        num += 1.0

    for g in (tv_genres or [])[:10]:
        chans.append(
            ChannelConfig(
                id=f"ptv_{int(num)}",
                number=num,
                name=f"{g} TV",
                source_type=SRC_LIBRARY,
                source_paths=[f"videodb://tvshows/genres/{g}/"],
                groups=["TV", g],
                rules={"order": "interleave", "deduplicate": True},
            )
        )
        num += 1.0

    return chans


def get_active_seasonal_channel(today: datetime.date | None = None) -> ChannelConfig | None:
    """Return a seasonal ChannelConfig if today falls inside a holiday window."""
    d = today or datetime.date.today()
    for name, month, d_start, d_end, genres in SEASONAL_WINDOWS:
        if d.month == month and d_start <= d.day <= d_end:
            return ChannelConfig(
                id="ptv_seasonal",
                number=999.0,
                name=f"{name} Channel",
                source_type=SRC_SEASONAL,
                source_paths=["movies"],
                groups=["Seasonal", name],
                rules={"order": "random", "deduplicate": True},
                extra={"seasonal_genres": genres, "holiday": name},
            )
    return None
