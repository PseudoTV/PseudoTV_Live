"""Autotune discovery for PseudoTV Live MEM Edition."""

from __future__ import annotations

from .kodi_compat import get_setting_bool, log
from .kodi_rpc import KodiRPC
from .mem_store import ChannelConfig, MemStore
from .predefined import build_predefined_channels, get_active_seasonal_channel


def run_autotune(store: MemStore, include_seasonal: bool = True) -> list[ChannelConfig]:
    """Discover library genres and populate predefined channels in MemStore."""
    movie_genres = [g.get("label", "") for g in KodiRPC.get_movie_genres() if g.get("label")]
    tv_genres = [g.get("label", "") for g in KodiRPC.get_tv_genres() if g.get("label")]

    configs = build_predefined_channels(movie_genres=movie_genres, tv_genres=tv_genres)
    if include_seasonal or get_setting_bool("Nearest_Holiday", False):
        seasonal = get_active_seasonal_channel()
        if seasonal:
            configs.append(seasonal)

    for cfg in configs:
        if store.get_channel(cfg.id) is None:
            store.upsert_channel(cfg, mark_dirty=True)

    log(f"Autotune registered {len(configs)} channels")
    return configs
