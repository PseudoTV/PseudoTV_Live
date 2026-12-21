# -*- coding: utf-8 -*-
"""Parametrized matrix tests covering channel configs, sources, rules, sorting, scheduling, fillers, and M3U/XMLTV."""

from __future__ import annotations

import gzip
from unittest.mock import patch

import pytest

from resources.lib.builder import ChannelBuilder
from resources.lib.constants import (
    FILLER_BUMPER,
    FILLER_COMMERCIAL,
    FILLER_PREROLL,
    FILLER_RATING,
    FILLER_TRAILER,
    FLAG_FILLER,
    FLAG_LIVE,
)
from resources.lib.db import MemDatabase
from resources.lib.fillers import FillerPool
from resources.lib.kodi_rpc import KodiRPC
from resources.lib.mem_store import ChannelConfig, MemStore


_SYNTH_MOVIES = [
    {
        "title": "Family Classic",
        "runtime": 5400,
        "year": 1985,
        "mpaa": "G",
        "genre": ["Comedy", "Family"],
        "playcount": 1,
        "dateadded": "2020-01-01 00:00:00",
        "file": "/movies/family_classic.mkv",
        "plot": "Lighthearted family comedy.",
    },
    {
        "title": "Space Adventure",
        "runtime": 7200,
        "year": 1995,
        "mpaa": "PG-13",
        "genre": ["Sci-Fi", "Action"],
        "playcount": 0,
        "dateadded": "2024-05-01 00:00:00",
        "file": "/movies/space_adv.mkv",
        "plot": "Interstellar mission.",
    },
    {
        "title": "Midnight Noir",
        "runtime": 6000,
        "year": 2015,
        "mpaa": "R",
        "genre": ["Thriller", "Crime"],
        "playcount": 0,
        "dateadded": "2025-01-10 00:00:00",
        "file": "/movies/midnight_noir.mkv",
        "plot": "Gritty detective story.",
    },
    {
        "title": "Short Doc",
        "runtime": 1800,
        "year": 2023,
        "mpaa": "PG",
        "genre": ["Documentary"],
        "playcount": 1,
        "dateadded": "2025-03-01 00:00:00",
        "file": "/movies/short_doc.mkv",
        "plot": "Short nature feature.",
    },
]

_SYNTH_EPISODES = [
    {"title": "Pilot", "showtitle": "Alpha", "season": 1, "episode": 1, "runtime": 1500, "playcount": 1, "dateadded": "2022-01-01", "file": "/tv/a_s01e01.mkv"},
    {"title": "Second", "showtitle": "Alpha", "season": 1, "episode": 2, "runtime": 1500, "playcount": 0, "dateadded": "2022-01-02", "file": "/tv/a_s01e02.mkv"},
    {"title": "Third", "showtitle": "Alpha", "season": 1, "episode": 3, "runtime": 1500, "playcount": 0, "dateadded": "2022-01-03", "file": "/tv/a_s01e03.mkv"},
    {"title": "Behind Scenes", "showtitle": "Alpha", "season": 0, "episode": 1, "runtime": 900, "playcount": 0, "dateadded": "2022-01-04", "file": "/tv/a_s00e01.mkv"},
    {"title": "Beginnings", "showtitle": "Beta", "season": 1, "episode": 1, "runtime": 1500, "playcount": 1, "dateadded": "2023-01-01", "file": "/tv/b_s01e01.mkv"},
    {"title": "Next Step", "showtitle": "Beta", "season": 1, "episode": 2, "runtime": 1500, "playcount": 0, "dateadded": "2023-01-02", "file": "/tv/b_s01e02.mkv"},
]

_SYNTH_DIRS = {
    "videodb://movies/a": [
        {"filetype": "file", "file": "/da/1.mkv", "title": "DA1", "runtime": 3600},
        {"filetype": "file", "file": "/da/2.mkv", "title": "DA2", "runtime": 3600},
        {"filetype": "file", "file": "/da/3.mkv", "title": "DA3", "runtime": 3600},
    ],
    "videodb://movies/b": [
        {"filetype": "file", "file": "/db/1.mkv", "title": "DB1", "runtime": 3600},
    ],
    "plugin://addon.matrix/root": [
        {"filetype": "directory", "file": "plugin://addon.matrix/sub", "label": "Sub"},
        {"filetype": "directory", "file": "plugin://addon.matrix/root", "label": "Loop"},
    ],
    "plugin://addon.matrix/sub": [
        {"filetype": "file", "file": "plugin://addon.matrix/play/1", "title": "Plug1", "runtime": 1800},
        {"filetype": "file", "file": "plugin://addon.matrix/play/2", "title": "Plug2", "runtime": 1800},
    ],
}


def _fake_rpc_call(method: str, params: dict):
    if method == "JSONRPC.Introspect":
        return {}
    if method == "VideoLibrary.GetMovies":
        rows = list(_SYNTH_MOVIES)
        sort = (params.get("sort") or {}).get("method")
        if sort == "year":
            rows.sort(key=lambda r: r.get("year", 0))
        elif sort == "dateadded":
            rows.sort(key=lambda r: r.get("dateadded", ""), reverse=True)
        elif sort == "time":
            rows.sort(key=lambda r: r.get("runtime", 0))
        elif sort == "playcount":
            rows.sort(key=lambda r: r.get("playcount", 0))
        lim = params.get("limits") or {"start": 0, "end": 50}
        return {"movies": rows[lim["start"] : lim["end"]], "limits": {"start": lim["start"], "end": lim["end"], "total": len(rows)}}
    if method == "VideoLibrary.GetEpisodes":
        rows = list(_SYNTH_EPISODES)
        lim = params.get("limits") or {"start": 0, "end": 50}
        return {"episodes": rows[lim["start"] : lim["end"]], "limits": {"start": lim["start"], "end": lim["end"], "total": len(rows)}}
    if method == "Files.GetDirectory":
        rows = _SYNTH_DIRS.get(params.get("directory", ""), [])
        lim = params.get("limits") or {"start": 0, "end": 50}
        return {"files": rows[lim["start"] : lim["end"]], "limits": {"start": lim["start"], "end": lim["end"], "total": len(rows)}}
    return {}


def _make_filler_pool() -> FillerPool:
    pool = FillerPool()
    pool.add_items(FILLER_PREROLL, [{"title": "Pre", "path": "/f/pre.mp4", "duration": 10, "flags": FLAG_FILLER}], persist=False)
    pool.add_items(FILLER_BUMPER, [{"title": "Bumper", "path": "/f/bmp.mp4", "duration": 10, "flags": FLAG_FILLER}], persist=False)
    pool.add_items(FILLER_RATING, [{"title": "Rated", "path": "/f/rat.mp4", "duration": 5, "flags": FLAG_FILLER}], persist=False)
    pool.add_items(FILLER_COMMERCIAL, [{"title": "Ad 30", "path": "/f/ad30.mp4", "duration": 30, "flags": FLAG_FILLER}], persist=False)
    pool.add_items(FILLER_TRAILER, [{"title": "Trl 60", "path": "/f/trl60.mp4", "duration": 60, "flags": FLAG_FILLER}], persist=False)
    return pool


@pytest.mark.parametrize(
    "source_path,order,extra_rules,check_fn",
    [
        ("movies", "year", {}, lambda items: [i["meta"]["year"] for i in items] == [1985, 1995, 2015, 2023]),
        ("movies", "duration", {}, lambda items: [i["duration"] for i in items] == [1800, 5400, 6000, 7200]),
        ("movies", "recent_first", {}, lambda items: items[0]["meta"]["year"] == 2023),
        ("movies", "unwatched_first", {}, lambda items: items[0]["meta"]["playcount"] == 0 and items[1]["meta"]["playcount"] == 0),
        ("movies", "random", {"seed": 42}, lambda items: len(items) == 4),
        ("episodes", "episode", {"exclude_specials": True}, lambda items: [i["title"] for i in items] == ["Alpha", "Alpha", "Alpha", "Beta", "Beta"]),
        ("episodes", "interleave", {"exclude_specials": True, "interleave_count": 1}, lambda items: [i["title"] for i in items] == ["Alpha", "Beta", "Alpha", "Beta", "Alpha"]),
        ("episodes", "series_marathon", {"exclude_specials": True, "marathon_count": 2}, lambda items: [i["title"] for i in items] == ["Alpha", "Alpha", "Beta", "Beta", "Alpha"]),
    ],
)
def test_channel_order_matrix(tmp_path, source_path, order, extra_rules, check_fn):
    store = MemStore()
    db = MemDatabase(str(tmp_path / "order.db"))
    try:
        builder = ChannelBuilder(store, db)
        rules = {"order": order, **extra_rules}
        cfg = ChannelConfig(id="ch_ord", number=1.0, name="Order Test", source_type="library", source_paths=[source_path], rules=rules)
        store.upsert_channel(cfg)
        with patch.object(KodiRPC, "call", side_effect=_fake_rpc_call):
            assert builder.build_channel(cfg, force_refresh=True, days=1) is True
        lineup = store.get_lineup("ch_ord")
        assert check_fn(lineup)
    finally:
        db.close()


@pytest.mark.parametrize(
    "source_path,rules,expected_paths",
    [
        ("movies", {"exclude_watched": True}, {"/movies/space_adv.mkv", "/movies/midnight_noir.mkv"}),
        ("movies", {"year_min": 1990, "year_max": 2020}, {"/movies/space_adv.mkv", "/movies/midnight_noir.mkv"}),
        ("movies", {"rating_max": "PG-13"}, {"/movies/family_classic.mkv", "/movies/space_adv.mkv", "/movies/short_doc.mkv"}),
        ("movies", {"min_duration": 5000, "max_duration": 6500}, {"/movies/family_classic.mkv", "/movies/midnight_noir.mkv"}),
        ("movies", {"include_genres": ["Sci-Fi"]}, {"/movies/space_adv.mkv"}),
        ("movies", {"exclude_genres": ["Documentary", "Thriller"]}, {"/movies/family_classic.mkv", "/movies/space_adv.mkv"}),
        ("movies", {"keyword_include": "detective"}, {"/movies/midnight_noir.mkv"}),
        ("movies", {"keyword_exclude": "noir"}, {"/movies/family_classic.mkv", "/movies/space_adv.mkv", "/movies/short_doc.mkv"}),
        ("movies", {"max_items": 2, "order": "year"}, {"/movies/family_classic.mkv", "/movies/short_doc.mkv"} | {"/movies/space_adv.mkv"}),
        ("episodes", {"exclude_specials": True, "exclude_watched": True}, {"/tv/a_s01e02.mkv", "/tv/a_s01e03.mkv", "/tv/b_s01e02.mkv"}),
    ],
)
def test_channel_filter_matrix(tmp_path, source_path, rules, expected_paths):
    store = MemStore()
    db = MemDatabase(str(tmp_path / "filter.db"))
    try:
        builder = ChannelBuilder(store, db)
        cfg = ChannelConfig(id="ch_flt", number=2.0, name="Filter Test", source_type="library", source_paths=[source_path], rules=rules)
        store.upsert_channel(cfg)
        with patch.object(KodiRPC, "call", side_effect=_fake_rpc_call):
            assert builder.build_channel(cfg, force_refresh=True, days=1) is True
        paths = {i["path"] for i in store.get_lineup("ch_flt")}
        if "max_items" in rules:
            assert len(paths) == rules["max_items"]
        else:
            assert paths == expected_paths
    finally:
        db.close()


@pytest.mark.parametrize(
    "rules,expected_titles",
    [
        ({}, ["DA1", "DB1", "DA2", "DA3"]),
        ({"path_mode": "interleave", "path_repeat": True}, ["DA1", "DB1", "DA2", "DB1", "DA3", "DB1"]),
        ({"path_mode": "balanced"}, ["DA1", "DB1"]),
        ({"path_mode": "append"}, ["DA1", "DA2", "DA3", "DB1"]),
    ],
)
def test_multipath_mode_matrix(tmp_path, rules, expected_titles):
    store = MemStore()
    db = MemDatabase(str(tmp_path / "mp.db"))
    try:
        builder = ChannelBuilder(store, db)
        cfg = ChannelConfig(
            id="ch_mp",
            number=3.0,
            name="MultiPath",
            source_type="library",
            source_paths=["videodb://movies/a", "videodb://movies/b"],
            rules=rules,
        )
        store.upsert_channel(cfg)
        with patch.object(KodiRPC, "call", side_effect=_fake_rpc_call):
            assert builder.build_channel(cfg, force_refresh=True, days=1) is True
        assert [i["title"] for i in store.get_lineup("ch_mp")] == expected_titles
    finally:
        db.close()


@pytest.mark.parametrize(
    "ch_kwargs,check_sched",
    [
        (
            {"source_type": "library", "source_paths": ["movies"], "rules": {"grid_align_min": 30}},
            lambda progs, lineup: any((p["start"] + p["duration"]) % 1800 == 0 for p in progs) and any(p["flags"] & FLAG_FILLER for p in progs),
        ),
        (
            {"source_type": "library", "source_paths": ["movies"], "rules": {"active_hours": "20-21"}},
            lambda progs, lineup: any(p["genre"] == "Off-Air" for p in progs),
        ),
        (
            {"source_type": "plugin", "source_paths": ["plugin://addon.matrix/root"], "rules": {}},
            lambda progs, lineup: [i["title"] for i in lineup] == ["Plug1", "Plug2"],
        ),
        (
            {"source_type": "iptv", "source_paths": ["udp://239.0.0.1:1234"], "rules": {}},
            lambda progs, lineup: bool(progs) and (progs[0]["flags"] & FLAG_LIVE) != 0,
        ),
        (
            {"source_type": "library", "source_paths": ["musicdb://genres/1/"], "logo": "http://img/r.png", "radio": True, "rules": {}},
            lambda progs, lineup: lineup == [] and len(progs) == 8 and progs[0]["icon"] == "http://img/r.png",
        ),
    ],
)
def test_schedule_sources_and_fillers_matrix(tmp_path, ch_kwargs, check_sched):
    store = MemStore()
    db = MemDatabase(str(tmp_path / "sched.db"))
    try:
        pool = _make_filler_pool()
        builder = ChannelBuilder(store, db, filler_pool=pool)
        cfg = ChannelConfig(id="ch_sc", number=4.0, name="Sched", filler_mode="commercial,trailer", **ch_kwargs)
        store.upsert_channel(cfg)
        with patch.object(KodiRPC, "call", side_effect=_fake_rpc_call):
            assert builder.build_channel(cfg, force_refresh=True, days=1) is True
        progs = store.get_programmes("ch_sc")
        lineup = store.get_lineup("ch_sc")
        assert len(progs) >= 1
        # Verify contiguous timestamps
        for a, b in zip(progs, progs[1:]):
            assert a["start"] + a["duration"] == b["start"]
        assert check_sched(progs, lineup)
    finally:
        db.close()


def test_m3u_xmltv_channel_matrix(tmp_path):
    store = MemStore()
    db = MemDatabase(str(tmp_path / "guide.db"))
    try:
        builder = ChannelBuilder(store, db)
        c1 = ChannelConfig(
            id="ch_tv",
            number=10.0,
            name="Sci-Fi TV",
            groups=["TV Shows"],
            source_type="library",
            source_paths=["episodes"],
            catchup=True,
            rules={"renumber": 101, "guide_label": "HD", "exclude_specials": True},
        )
        c2 = ChannelConfig(
            id="ch_hid",
            number=11.0,
            name="Hidden",
            source_type="library",
            source_paths=["movies"],
            rules={"hide_channel": True},
        )
        store.upsert_channel(c1)
        store.upsert_channel(c2)
        with patch.object(KodiRPC, "call", side_effect=_fake_rpc_call):
            assert builder.build_channel(c1, force_refresh=True, days=1) is True
            assert builder.build_channel(c2, force_refresh=True, days=1) is True

        m3u_gz, _ = store.get_m3u(base_url="http://127.0.0.1:50001")
        m3u = gzip.decompress(m3u_gz).decode("utf-8")
        assert 'tvg-chno="101"' in m3u
        assert "HD Sci-Fi TV" in m3u
        assert 'catchup="vod" catchup-days="5"' in m3u
        assert "Hidden" not in m3u

        xml_gz, _ = store.get_xmltv(base_url="http://127.0.0.1:50001")
        xml = gzip.decompress(xml_gz).decode("utf-8")
        assert 'channel id="ch_tv"' in xml
        assert 'channel id="ch_hid"' not in xml
        assert "<episode-num system=\"onscreen\">S01E01</episode-num>" in xml
        assert "catchup-id=" in xml
    finally:
        db.close()
