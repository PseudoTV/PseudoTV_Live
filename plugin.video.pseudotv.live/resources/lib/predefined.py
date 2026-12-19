#   Copyright (C) 2026 Lunatixz
#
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

"""Predefined & seasonal channel generators for PseudoTV Live."""

from __future__ import annotations

import datetime
from typing import Any

from .constants import AUTOTUNE_CHANNEL_LIMIT, SRC_PREDEFINED, SRC_SEASONAL, SRC_XSP
from .mem_store import ChannelConfig
from .xsp import build_xsp_url

SEASONAL_WINDOWS = [
    ("Valentine's Day", 2, 10, 15, ["Romance", "Comedy"]),
    ("St. Patrick's Day", 3, 14, 18, ["Comedy", "Adventure"]),
    ("Summer Blockbusters", 7, 1, 10, ["Action", "Adventure", "Sci-Fi"]),
    ("Halloween", 10, 1, 31, ["Horror", "Thriller", "Mystery"]),
    ("Thanksgiving", 11, 20, 30, ["Family", "Comedy", "Drama"]),
    ("Holiday", 12, 1, 26, ["Family", "Fantasy", "Animation"]),
    ("New Year's", 12, 27, 31, ["Music", "Comedy"]),
]


def make_network_xsp(network: str) -> list[str]:
    return [
        build_xsp_url(
            "videodb://tvshows/studios/-1/-1/-1/",
            "episodes",
            and_rules=[{"field": "studio", "operator": "contains", "value": [network]}],
            order_method="episode",
        )
    ]


def make_show_xsp(show_title: str) -> list[str]:
    return [
        build_xsp_url(
            "videodb://tvshows/titles/-1/-1/-1/",
            "episodes",
            and_rules=[{"field": "tvshow", "operator": "is", "value": [show_title]}],
            order_method="episode",
        )
    ]


def make_tv_genre_xsp(genre: str) -> list[str]:
    return [
        build_xsp_url(
            "videodb://tvshows/genres/-1/-1/-1/",
            "episodes",
            and_rules=[{"field": "genre", "operator": "contains", "value": [genre]}],
            order_method="episode",
        )
    ]


def make_movie_genre_xsp(genre: str) -> list[str]:
    return [
        build_xsp_url(
            "videodb://movies/genres/",
            "movies",
            and_rules=[{"field": "genre", "operator": "contains", "value": [genre]}],
            order_method="random",
        )
    ]


def make_movie_studio_xsp(studio: str) -> list[str]:
    return [
        build_xsp_url(
            "videodb://movies/studios/",
            "movies",
            and_rules=[{"field": "studio", "operator": "contains", "value": [studio]}],
            order_method="random",
        )
    ]


def make_music_genre_xsp(genre: str) -> list[str]:
    return [
        build_xsp_url(
            "musicdb://songs/",
            "songs",
            and_rules=[{"field": "genre", "operator": "contains", "value": [genre]}],
            order_method="random",
        )
    ]


def make_mixed_recent_xsp() -> list[str]:
    return [
        build_xsp_url("videodb://recentlyaddedepisodes/", "episodes", order_method="episode"),
        build_xsp_url("videodb://recentlyaddedmovies/", "movies", order_method="random"),
    ]


def make_music_recent_xsp() -> list[str]:
    return [
        build_xsp_url("musicdb://songs/", "songs", order_method="dateadded", order_dir="descending")
    ]


def build_predefined_channels(
    movie_genres: list[str] | None = None,
    tv_genres: list[str] | None = None,
    tv_networks: list[str] | None = None,
    tv_shows: list[str] | None = None,
    movie_studios: list[str] | None = None,
    music_genres: list[str] | None = None,
    smart_playlists: list[dict[str, str]] | None = None,
    per_category_limit: int = AUTOTUNE_CHANNEL_LIMIT,
) -> list[ChannelConfig]:
    """Generate full suite of PseudoTV Live predefined channels across all categories."""
    chans: list[ChannelConfig] = []
    num = 1.0

    def _next_id() -> str:
        nonlocal num
        cid = f"ptv_{int(num)}"
        num += 1.0
        return cid

    # 1. Smart Playlists (.xsp)
    for sp in (smart_playlists or [])[:per_category_limit]:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name=sp["name"],
                source_type=SRC_XSP,
                source_paths=[sp["path"]],
                groups=["Playlists"],
                radio=sp.get("media") == "music",
            )
        )

    # 2. TV Networks
    for net in (tv_networks or [])[:per_category_limit]:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name=net,
                source_type=SRC_PREDEFINED,
                source_paths=make_network_xsp(net),
                groups=["Networks", "TV Shows"],
                rules={"order": "interleave", "deduplicate": True},
            )
        )

    # 3. TV Shows (24/7 single-series channels)
    for show in (tv_shows or [])[:per_category_limit]:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name=f"{show} 24/7",
                source_type=SRC_PREDEFINED,
                source_paths=make_show_xsp(show),
                groups=["TV Shows"],
                rules={"order": "episode", "deduplicate": True},
            )
        )

    # 4. TV Genres
    for g in (tv_genres or [])[:per_category_limit]:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name=f"{g} TV",
                source_type=SRC_PREDEFINED,
                source_paths=make_tv_genre_xsp(g),
                groups=["TV Shows"],
                rules={"order": "interleave", "deduplicate": True},
            )
        )

    # 5. Movie Genres
    for g in (movie_genres or [])[:per_category_limit]:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name=f"{g} Movies",
                source_type=SRC_PREDEFINED,
                source_paths=make_movie_genre_xsp(g),
                groups=["Movies"],
                rules={"order": "random", "deduplicate": True},
            )
        )

    # 6. Movie Studios
    for st in (movie_studios or [])[:per_category_limit]:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name=st,
                source_type=SRC_PREDEFINED,
                source_paths=make_movie_studio_xsp(st),
                groups=["Studios", "Movies"],
                rules={"order": "random", "deduplicate": True},
            )
        )

    # 7. Mixed Genres (shared between Movies & TV)
    shared_genres = sorted(set(movie_genres or []) & set(tv_genres or []))
    for g in shared_genres[: min(10, per_category_limit)]:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name=f"{g} Mix",
                source_type=SRC_PREDEFINED,
                source_paths=make_tv_genre_xsp(g) + make_movie_genre_xsp(g),
                groups=["Movies", "TV Shows"],
                rules={"order": "interleave", "deduplicate": True},
            )
        )

    # 8. Always-present Mixed Recent Video & core fallbacks
    n = num
    cid = _next_id()
    chans.append(
        ChannelConfig(
            id=cid,
            number=n,
            name="Recently Added",
            source_type=SRC_PREDEFINED,
            source_paths=make_mixed_recent_xsp(),
            groups=["Movies", "TV Shows"],
            rules={"order": "interleave", "deduplicate": True},
        )
    )

    if not movie_genres:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name="Movies",
                source_type="library",
                source_paths=["movies"],
                groups=["Movies"],
                rules={"order": "random", "deduplicate": True},
            )
        )
    if not tv_genres:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name="TV Shows",
                source_type="library",
                source_paths=["episodes"],
                groups=["TV Shows"],
                rules={"order": "interleave", "deduplicate": True},
            )
        )

    # 9. Music Genres & Mixed Recent Music (appended at end with radio=True)
    for mg in (music_genres or [])[:per_category_limit]:
        n = num
        cid = _next_id()
        chans.append(
            ChannelConfig(
                id=cid,
                number=n,
                name=f"{mg} Radio",
                source_type=SRC_PREDEFINED,
                source_paths=make_music_genre_xsp(mg),
                groups=["Music"],
                rules={"order": "random", "deduplicate": True},
                radio=True,
                catchup=False,
            )
        )

    n = num
    cid = _next_id()
    chans.append(
        ChannelConfig(
            id=cid,
            number=n,
            name="Recently Added Music",
            source_type=SRC_PREDEFINED,
            source_paths=make_music_recent_xsp(),
            groups=["Music"],
            rules={"order": "random", "deduplicate": True},
            radio=True,
            catchup=False,
        )
    )

    return chans


def get_active_seasonal_channel(
    today: datetime.date | None = None,
    nearest_fallback: bool = False,
) -> ChannelConfig | None:
    """Return a 365-day dynamic Seasonal & Pop-Culture ChannelConfig via seasonal.py."""
    from .seasonal import create_seasonal_channel_config
    _ = nearest_fallback  # handled inside seasonal.resolve_theme_for_date
    return create_seasonal_channel_config(today)
