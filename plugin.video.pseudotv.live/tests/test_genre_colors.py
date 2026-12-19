"""Unit tests for consistent EPG genre enrichment, XMLTV category emission, and genres.xml."""

from __future__ import annotations

import gzip
import time

from resources.lib.db import MemDatabase
from resources.lib.mem_store import ChannelConfig, MemStore
from resources.lib.sources import normalize_kodi_item


def test_normalize_episode_inherits_tvshow_genre(monkeypatch) -> None:
    from resources.lib import kodi_rpc

    monkeypatch.setattr(
        kodi_rpc.KodiRPC,
        "get_tvshow_genres_map",
        classmethod(lambda cls: {"seinfeld": "Comedy / Sitcom"}),
    )
    ep = {
        "title": "The Contest",
        "showtitle": "Seinfeld",
        "season": 4,
        "episode": 11,
        "runtime": 1320,
        "file": "/tv/Seinfeld/S04E11.mkv",
    }
    norm = normalize_kodi_item(ep)
    assert norm is not None
    assert norm["genre"] == "Comedy / Sitcom"


def test_get_genres_includes_evicted_db_channels_and_comma_categories(tmp_path) -> None:
    db = MemDatabase(db_path=str(tmp_path / "test_genres.db"))
    store = MemStore()
    store.attach_db(db)
    now = int(time.time())
    progs = [
        {
            "start": now - 300,
            "duration": 1800,
            "title": "Space Show",
            "subtitle": "",
            "plot": "",
            "path": "/tv/space.mkv",
            "icon": "",
            "genre": "Sci-Fi, Speculative Fiction",
            "meta": {},
            "flags": 0,
        }
    ]
    store.upsert_channel(ChannelConfig(id="ch_evict", number=1, name="SciFi Channel"), programmes=progs)
    db.flush(store)

    # Simulate cold-blob eviction so ch_evict is only in SQLite, not in store.epg_blobs
    store.evict_cold_blobs(max_ram_bytes=0, cold_age_sec=0.0)
    store._invalidate_renders()
    assert "ch_evict" not in store.epg_blobs

    gz_gen, _ = store.get_genres()
    gen_txt = gzip.decompress(gz_gen).decode("utf-8")
    assert 'genreId="0x10">Sci-Fi</genre>' in gen_txt
    # Scanning genres should not re-pin evicted blobs into RAM
    assert "ch_evict" not in store.epg_blobs

    gz_xml, _ = store.get_xmltv()
    xml_txt = gzip.decompress(gz_xml).decode("utf-8")
    assert "<category>Sci-Fi</category>" in xml_txt
    assert "<category>Speculative Fiction</category>" in xml_txt
    db.close()
