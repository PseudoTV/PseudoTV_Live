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

"""Autotune discovery across Kodi library & smart playlists for PseudoTV Live."""

from __future__ import annotations

import os
from collections import Counter

from .constants import AUTOTUNE_CHANNEL_LIMIT
from .kodi_compat import BackgroundProgress, get_setting_bool, log, translate_path
from .kodi_rpc import KodiRPC
from .mem_store import ChannelConfig, MemStore
from .predefined import build_predefined_channels, get_active_seasonal_channel
from .xsp import load_xsp_file


def _discover_smart_playlists() -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for sub, media in (("video", "video"), ("music", "music")):
        folder = translate_path(f"special://profile/playlists/{sub}")
        if not os.path.isdir(folder):
            continue
        try:
            for fname in sorted(os.listdir(folder)):
                if fname.lower().endswith(".xsp"):
                    fpath = os.path.join(folder, fname)
                    spec = load_xsp_file(fpath)
                    name = (spec or {}).get("name") or os.path.splitext(fname)[0]
                    found.append({"name": name, "path": fpath, "media": media})
        except OSError:
            pass
    return found


def run_autotune(store: MemStore, include_seasonal: bool = True) -> list[ChannelConfig]:
    """Discover library studios, shows, genres, and XSP playlists into MemStore."""
    with BackgroundProgress("PseudoTV Live", "Scanning Kodi library...", delay_sec=0.2) as prog:
        prog.update(10, message="Scanning genres...")
        movie_genres = [g.get("label", "") for g in KodiRPC.get_movie_genres() if g.get("label")]
        tv_genres = [g.get("label", "") for g in KodiRPC.get_tv_genres() if g.get("label")]
        music_genres = [g.get("label", "") for g in KodiRPC.get_music_genres() if g.get("label")]

        prog.update(30, message="Scanning TV shows & networks...")
        tvshows = KodiRPC.get_tvshows(limit=250)
        tv_show_titles = [s.get("title", "") for s in tvshows if s.get("title")]
        net_counter: Counter[str] = Counter()
        for s in tvshows:
            for st in s.get("studio") or []:
                if st:
                    net_counter[st] += 1
        tv_networks = [st for st, _ in net_counter.most_common(AUTOTUNE_CHANNEL_LIMIT)]

        prog.update(55, message="Scanning movie studios...")
        movies = KodiRPC.get_movies(limit=250)
        studio_counter: Counter[str] = Counter()
        for m in movies:
            for st in m.get("studio") or []:
                if st:
                    studio_counter[st] += 1
        movie_studios = [st for st, _ in studio_counter.most_common(AUTOTUNE_CHANNEL_LIMIT)]

        prog.update(75, message="Discovering smart playlists...")
        smart_playlists = _discover_smart_playlists()

        configs = build_predefined_channels(
            movie_genres=movie_genres,
            tv_genres=tv_genres,
            tv_networks=tv_networks,
            tv_shows=tv_show_titles[:AUTOTUNE_CHANNEL_LIMIT],
            movie_studios=movie_studios,
            music_genres=music_genres,
            smart_playlists=smart_playlists,
        )

        nearest = get_setting_bool("Nearest_Holiday", False)
        if include_seasonal or nearest:
            seasonal = get_active_seasonal_channel(nearest_fallback=nearest)
            if seasonal:
                configs.append(seasonal)

        prog.update(90, message=f"Registering {len(configs)} channels...")
        added = 0
        for cfg in configs:
            if store.get_channel(cfg.id) is None:
                store.upsert_channel(cfg, mark_dirty=True)
                added += 1

        prog.update(100, message=f"Autotune found {len(configs)} channels ({added} new)")
        log(f"Autotune registered {added} new channels (discovered={len(configs)})")
        return configs
