"""Comprehensive test suite and RAM/speed benchmark for PseudoTV Live."""

from __future__ import annotations

import datetime
import gzip
import json
import runpy
import time
import urllib.error
import urllib.request

import pytest

from resources.lib import backup, predefined
from resources.lib.builder import ChannelBuilder
from resources.lib.constants import (
    FILLER_BUMPER,
    FILLER_COMMERCIAL,
    FILLER_RATING,
    FLAG_EPISODE,
    FLAG_LIVE,
    FLAG_MOVIE,
)
from resources.lib.db import MemDatabase
from resources.lib.duration_parser import parse_media_duration
from resources.lib.fillers import FillerPool, inject_fillers
from resources.lib.iptv_simple import PVRSyncMonitor
from resources.lib.logos import LogoResolver, _candidate_keys, _encode_bgra_to_png
from resources.lib.mem_store import (
    ChannelConfig,
    MemStore,
    StringTable,
    decode_plot_meta,
    encode_item_token,
    encode_plot_meta,
    find_playing_and_upnext,
    find_programme_at,
    get_blob_bounds,
    pack_programmes,
    unpack_programmes,
)
from resources.lib.multiroom import MultiroomSync
from resources.lib.playback import (
    compute_seek_offset,
    get_active_proxy_base_url,
    parse_plugin_query,
    resolve_channel_play,
    resolve_vid_param,
)
from resources.lib.proxy import MemProxyServer
from resources.lib.rules import apply_rules
from resources.lib.scheduler import build_schedule
from resources.lib.seasonal import (
    build_multiday_seasonal_schedule,
    check_movable_holiday,
    compute_easter,
    get_seasonal_calendar_preview,
    resolve_theme_for_date,
)
from resources.lib.services import MemService
from resources.lib.source_browser import (
    apply_parsed_source_to_channel,
    describe_path,
    parse_and_normalize_path,
)
from resources.lib.sources import parse_m3u_text
from resources.lib.xsp import build_xsp_url, parse_xsp_xml


def _sample_items(count: int = 20, show_prefix: str = "Show") -> list[dict]:
    items = []
    ratings = ["G", "PG", "PG-13", "R"]
    for i in range(count):
        items.append(
            {
                "duration": 1800,
                "title": f"{show_prefix} {i % 4}",
                "subtitle": f"Episode {i + 1}",
                "plot": f"Plot for episode {i + 1} of {show_prefix}",
                "path": f"smb://nas/tv/{show_prefix}_{i}.mkv",
                "icon": f"http://img/thumb_{i % 4}.jpg",
                "genre": ["Comedy", "Drama"] if i % 2 == 0 else "Sci-Fi",
                "meta": {
                    "season": 1,
                    "episode": i + 1,
                    "year": 2020 + (i % 5),
                    "playcount": i % 3,
                    "mpaa": ratings[i % 4],
                    "dateadded": f"2026-01-{(i % 28) + 1:02d} 12:00:00",
                },
                "flags": FLAG_EPISODE,
            }
        )
    return items


def test_string_table_and_plot_token_roundtrip():
    st = StringTable()
    ids = [st.intern("Comedy"), st.intern("Drama"), st.intern("Comedy"), st.intern("")]
    assert ids[0] == ids[2]
    assert ids[3] == 0
    st2 = StringTable.load(st.dump())
    assert st2.get(ids[0]) == "Comedy"
    assert st2.get(ids[1]) == "Drama"

    encoded_plot = encode_plot_meta("Great episode.", {"c": "ptv_1", "f": "/tv/ep1.mkv", "d": 1800})
    assert 'item="' in encoded_plot
    decoded = decode_plot_meta(encoded_plot)
    assert decoded["c"] == "ptv_1"
    assert decoded["f"] == "/tv/ep1.mkv"


def test_pack_bounds_bsearch_upnext_and_incremental_extend():
    st = StringTable()
    progs = [
        {"start": 1000, "duration": 1800, "title": "A", "path": "/a.mkv", "genre": "Action", "flags": FLAG_MOVIE},
        {"start": 2800, "duration": 1800, "title": "B", "path": "/b.mkv", "genre": "Comedy", "flags": FLAG_MOVIE},
        {"start": 4600, "duration": 3600, "title": "C", "path": "/c.mkv", "genre": "Drama", "flags": FLAG_MOVIE},
    ]
    blob = pack_programmes(progs, st)
    min_s, max_stop, cnt = get_blob_bounds(blob)
    assert (min_s, max_stop, cnt) == (1000, 8200, 3)

    unpacked = unpack_programmes(blob, st)
    assert len(unpacked) == 3
    assert unpacked[1]["title"] == "B"

    found = find_programme_at(blob, 3000, st)
    assert found is not None and found["title"] == "B" and found["offset"] == 200

    curr, upnext = find_playing_and_upnext(blob, 1500, st, max_next=2)
    assert curr is not None and curr["title"] == "A"
    assert [u["title"] for u in upnext] == ["B", "C"]

    store = MemStore()
    cfg = ChannelConfig(id="ptv_1", number=1, name="Ch 1")
    store.upsert_channel(cfg, programmes=progs)
    store.extend_channel_schedule(
        "ptv_1",
        [{"start": 8200, "duration": 1800, "title": "D", "path": "/d.mkv"}],
        prune_before_ts=2900,
    )
    ext_progs = store.get_programmes("ptv_1")
    assert [p["title"] for p in ext_progs] == ["B", "C", "D"]


def test_rules_fillers_grid_scheduler_and_xsp():
    items = _sample_items(16)
    filtered = apply_rules(
        items,
        {
            "exclude_watched": True,
            "rating_max": "PG-13",
            "order": "series_marathon",
            "marathon_count": 2,
            "max_items": 8,
        },
    )
    assert 0 < len(filtered) <= 8
    assert all(i["meta"]["playcount"] == 0 for i in filtered)
    assert all(i["meta"]["mpaa"] != "R" for i in filtered)

    pool = FillerPool()
    pool.add_items(FILLER_BUMPER, [{"duration": 15, "title": "Bumper", "path": "/bump.mp4"}])
    pool.add_items(FILLER_COMMERCIAL, [{"duration": 30, "title": "Ad", "path": "/ad.mp4"}])
    with_fillers = inject_fillers(filtered, pool, filler_mode="bumper,commercial", seed=42)
    assert len(with_fillers) == len(filtered) * 3

    sched = build_schedule(
        filtered,
        start_ts=1700000000,
        days=1,
        filler_pool=pool,
        grid_align_min=30,
    )
    assert len(sched) > 20
    # Every aligned block pair lands cleanly on a 30-min (1800s) boundary
    assert (sched[-1]["start"] + sched[-1]["duration"]) % 1800 == 0

    xsp_url = build_xsp_url(
        "videodb://movies/genres/",
        "movies",
        and_rules=[{"field": "genre", "operator": "contains", "value": ["Sci-Fi"]}],
    )
    assert "xsp=" in xsp_url

    parsed_xsp = parse_xsp_xml(
        """<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>
        <smartplaylist type="episodes">
            <name>90s Sitcoms</name>
            <match>all</match>
            <rule field="genre" operator="contains"><value>Comedy</value></rule>
            <limit>100</limit>
            <order direction="ascending">episode</order>
        </smartplaylist>"""
    )
    assert parsed_xsp["type"] == "episodes"
    assert parsed_xsp["name"] == "90s Sitcoms"
    assert parsed_xsp["limit"] == 100
    assert parsed_xsp["kodi_filter"]["field"] == "genre"


def test_sqlite_wal_persistence_recordings_and_bookmarks(tmp_path):
    db_file = str(tmp_path / "mem_test.db")
    store = MemStore()
    cfg = ChannelConfig.from_dict(
        {"id": "ptv_1", "number": 1, "name": "Legacy Import Ch", "group": ["Movies"], "path": ["movies"]}
    )
    sched = build_schedule(_sample_items(10), start_ts=1700000000, days=1)
    store.upsert_channel(cfg, lineup_items=_sample_items(10), programmes=sched)
    store.add_recording("rec_1", {"title": "Saved Movie", "path": "/movies/saved.mkv", "duration": 5400})

    db = MemDatabase(db_file)
    db.save_bookmark("ptv_1", "/movies/saved.mkv", 325)
    assert db.get_bookmark("ptv_1")["position_sec"] == 325

    written = db.flush(store)
    assert written == 1

    store2 = MemStore()
    loaded = db.hydrate(store2)
    assert loaded == 1
    assert store2.get_channel("ptv_1").name == "Legacy Import Ch"
    assert len(store2.list_recordings()) == 1
    assert store2.list_recordings()[0]["title"] == "Saved Movie"
    assert len(store2.get_programmes("ptv_1")) == len(sched)

    store2.remove_channel("ptv_1")
    db.flush(store2)
    store3 = MemStore()
    assert db.hydrate(store3) == 0
    db.close()


def test_http_proxy_all_pseudotv_endpoints_and_logos():
    store = MemStore()
    now = int(time.time())
    cfg = ChannelConfig(id="ptv_10", number=10, name="Action HD", groups=["Movies", "Action"])
    sched = build_schedule(_sample_items(10), start_ts=now - 300, days=1)
    store.upsert_channel(cfg, lineup_items=_sample_items(10), programmes=sched)
    store.add_recording("rec_99", {"title": "DVR Ep 1", "path": "/dvr/ep1.mkv", "duration": 1800})

    # Add a second channel with no EPG data + an error hint to verify "Unavailable" fallback EPG
    empty_cfg = ChannelConfig(id="ptv_99", number=99, name="Broken XSP", source_type="xsp")
    store.upsert_channel(empty_cfg)
    store.set_channel_error("ptv_99", "No matching items found in Smart Playlist.", "Check .xsp rules and run Rebuild Guide.")

    proxy = MemProxyServer(store, host="127.0.0.1", port=0)
    port = proxy.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # Standard /pseudotv.m3u with catchup + DVR media="true"
        with urllib.request.urlopen(f"{base}/pseudotv.m3u") as resp:
            m3u_text = resp.read().decode("utf-8")
            etag = resp.headers["ETag"]
        assert "#EXTM3U" in m3u_text
        assert 'catchup="vod"' in m3u_text
        assert 'media="true",DVR Ep 1' in m3u_text

        # Conditional 304
        req304 = urllib.request.Request(f"{base}/pseudotv.m3u", headers={"If-None-Match": etag})
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req304)
        assert exc_info.value.code == 304

        # Standard /pseudotv.xml gzipped with catchup-id & [COLOR item="..."]
        req_gz = urllib.request.Request(f"{base}/pseudotv.xml", headers={"Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req_gz) as resp:
            assert resp.headers.get("Content-Encoding") == "gzip"
            xml_text = gzip.decompress(resp.read()).decode("utf-8")
        assert 'catchup-id="' in xml_text
        assert "COLOR item=" in xml_text
        assert "<title>Unavailable</title>" in xml_text
        assert "No matching items found in Smart Playlist." in xml_text

        # Genres (must use DVB hex genreId="0x..." and expand EPG categories + catcombo pairings)
        for ep, expected in [
            ("/genres.xml", 'genreId="0x10">Sci-Fi</genre>'),
            ("/genres.xml", 'genreId="0x10">Comedy / Drama</genre>'),
            ("/genres.xml", 'genreId="0xB0">Holiday</genre>'),
            ("/tv_groups.xml", "<customTVGroups>"),
            ("/providers.xml", "<providerMappings>"),
            ("/manager.html", "PseudoTV Live"),
        ]:
            with urllib.request.urlopen(f"{base}{ep}") as resp:
                assert expected in resp.read().decode("utf-8")

        with urllib.request.urlopen(f"{base}/logos/Action%20HD.png?v=2") as resp:
            logo_bytes = resp.read()
            assert logo_bytes.startswith(b"\x89PNG")

        # Verify LogoResolver candidate normalization & pure-stdlib BGRA->PNG encoder
        assert "50s tv" in _candidate_keys("50's Sitcom's.png")
        assert "chiller" in _candidate_keys("Chillers.png")
        tiny_png = _encode_bgra_to_png(b"\x00\x80\xff\xff" * 4, 2, 2)
        assert tiny_png.startswith(b"\x89PNG")
        lr = LogoResolver()
        b_data, b_mime = lr.resolve("Action Movies.png")
        assert b_mime == "image/png" and len(b_data) > 50

        with urllib.request.urlopen(f"{base}/upnext/ptv_10") as resp:
            un_json = json.loads(resp.read().decode("utf-8"))
            assert un_json["current"] is not None
            assert len(un_json["upnext"]) >= 1

        # Batch upsert + delete endpoint used by 999-slot MemManagerDialog
        batch_body = json.dumps(
            {
                "upserts": [
                    {
                        "id": "ptv_42",
                        "number": 42,
                        "name": "Sci-Fi Vault",
                        "source_type": "predefined",
                        "source_paths": predefined.make_movie_genre_xsp("Sci-Fi"),
                        "groups": ["Movies", "Sci-Fi"],
                    }
                ],
                "deletes": ["ptv_99"],
            }
        ).encode("utf-8")
        req_b = urllib.request.Request(
            f"{base}/api/channels/batch",
            data=batch_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_b) as resp:
            b_res = json.loads(resp.read().decode("utf-8"))
            assert b_res["updated"] == 1 and b_res["deleted"] == 1
        assert store.get_channel("ptv_42") is not None
        assert store.get_channel("ptv_99") is None
    finally:
        proxy.stop()


def test_playback_query_cleanup_catchup_and_seek():
    # Strip unresolved IPTV Simple catchup placeholders & .pvr suffix cleanly
    q = "?mode=vod&name=Action&chid=ptv_10&vid={catchup-id}&start={utc}&duration={duration}&stop={utcend}.pvr"
    params = parse_plugin_query(q)
    assert params["mode"] == "vod"
    assert params["chid"] == "ptv_10"
    assert "vid" not in params

    tok = encode_item_token({"p": "smb://nas/movies/heat.mkv"})
    assert resolve_vid_param(tok) == "smb://nas/movies/heat.mkv"

    prog = {"start": 1000, "duration": 1000, "path": "/movie.mkv", "flags": FLAG_MOVIE}
    assert compute_seek_offset(prog, now_ts=1010, tolerance_sec=15, threshold_pct=85) == 0
    assert compute_seek_offset(prog, now_ts=1200, tolerance_sec=15, threshold_pct=85) == 200
    assert compute_seek_offset(prog, now_ts=1900, tolerance_sec=15, threshold_pct=85) == 0
    live_prog = {"start": 1000, "duration": 3600, "path": "http://live", "flags": FLAG_LIVE}
    assert compute_seek_offset(live_prog, now_ts=1500) == 0

    store = MemStore()
    store.upsert_channel(ChannelConfig(id="ptv_1", number=1, name="Test"), programmes=[prog])
    res = resolve_channel_play("ptv_1", store=store, now_ts=1200)
    assert res is not None and res["seek_seconds"] == 200


def test_predefined_categories_m3u_backup_and_seasonal(tmp_path):
    chans = predefined.build_predefined_channels(
        movie_genres=["Action", "Sci-Fi"],
        tv_genres=["Sci-Fi", "Comedy"],
        tv_networks=["HBO"],
        tv_shows=["Seinfeld"],
        movie_studios=["A24"],
        music_genres=["Synthwave"],
    )
    group_union = {g for c in chans for g in c.groups}
    assert {"Networks", "TV Shows", "Movies", "Studios", "Music"} <= group_union
    assert any(c.radio for c in chans)

    m3u = "#EXTM3U\n#EXTINF:-1,News Live\nhttp://example.com/news.m3u8\n"
    assert parse_m3u_text(m3u)[0]["flags"] & FLAG_LIVE

    store = MemStore()
    store.upsert_channel(ChannelConfig(id="ptv_5", number=5, name="Backup Ch"))
    bak = backup.export_channels(store, str(tmp_path / "bak.json"))
    store2 = MemStore()
    assert backup.import_channels(store2, bak) == 1

    halloween = predefined.get_active_seasonal_channel(datetime.date(2026, 10, 31))
    assert halloween is not None and "Halloween" in halloween.name


def test_clean_slate_seasonal_engine_and_multiday_rotation():
    # Movable holidays: Easter 2026 is April 5; Feb 13 2026 is Friday the 13th; Nov 26 2026 is 4th Thu (Thanksgiving)
    assert compute_easter(2026) == datetime.date(2026, 4, 5)
    fri13 = check_movable_holiday(datetime.date(2026, 2, 13))
    assert fri13 is not None and "Friday the 13th" in fri13["name"]
    tgiv = check_movable_holiday(datetime.date(2026, 11, 26))
    assert tgiv is not None and "Thanksgiving" in tgiv["name"]

    # Lazy seasons.json daily theme lookup (Jan 1 -> New Years Anthologies)
    jan1 = resolve_theme_for_date(datetime.date(2026, 1, 1))
    assert "New Year" in jan1["name"]

    # 7-day preview returns 7 distinct dates
    cal = get_seasonal_calendar_preview(datetime.date(2026, 12, 24), days=7)
    assert len(cal) == 7

    # Multi-day midnight theme rotation across 3 days using fallback lineup
    dec31_noon = int(datetime.datetime(2026, 12, 31, 12, 0, tzinfo=datetime.timezone.utc).timestamp())
    lineup_s, sched_s, today_theme = build_multiday_seasonal_schedule(
        start_ts=dec31_noon,
        days=2,
        fallback_lineup=_sample_items(8, show_prefix="HolidayEp"),
    )
    assert len(lineup_s) == 8
    assert len(sched_s) > 40
    # Day 1 (Dec 31) and Day 2 (Jan 1) carry their respective day's theme in subtitle/plot
    assert today_theme["date"] == "2026-12-31"
    jan1_theme = resolve_theme_for_date(datetime.date(2027, 1, 1))["name"]
    assert any(jan1_theme in p["plot"] for p in sched_s)


def test_smart_path_parser_and_source_descriptions():
    # Inline ?xsp= query parsing & human-readable description
    xsp_path = predefined.make_network_xsp("Adult Swim")[0]
    parsed = parse_and_normalize_path(xsp_path)
    assert parsed["suggested_name"] == "Adult Swim"
    assert "studio=Adult Swim" in describe_path(xsp_path)

    # Plugin, SMB directory, IPTV stream, and Music DB detection
    p_plug = parse_and_normalize_path("plugin://plugin.video.plutotv/?mode=live&name=Pluto%20SciFi")
    assert p_plug["source_type"] == "plugin" and p_plug["suggested_name"] == "Pluto SciFi"

    p_smb = parse_and_normalize_path("smb://192.168.0.51/Media/80s Action/")
    assert p_smb["source_type"] == "library" and p_smb["suggested_name"] == "80s Action"

    p_iptv = parse_and_normalize_path("https://streams.example.com/live/retro_tv.m3u8")
    assert p_iptv["source_type"] == "iptv" and p_iptv["suggested_name"] == "retro_tv"

    p_music = parse_and_normalize_path("musicdb://songs/")
    assert p_music["radio"] is True

    draft = {"id": "ptv_7", "number": 7.0, "name": "", "groups": ["Custom"]}
    apply_parsed_source_to_channel(draft, parsed, append=False)
    assert draft["name"] == "Adult Swim"
    assert draft["source_paths"] == [xsp_path]


def test_timers_dvr_seek_mpaa_fillers_multiroom_and_entrypoints(tmp_path):
    # 1. MPAA Rating-matched filler selection & programme spacing rule
    pool = FillerPool()
    pool.add_items(
        FILLER_RATING,
        [
            {"title": "Rated G", "path": "/ratings/mpaa_g.mp4", "duration": 10},
            {"title": "Rated PG-13", "path": "/ratings/mpaa_pg-13.mp4", "duration": 10},
        ],
    )
    picked = pool.pick(FILLER_RATING, mpaa="Rated PG-13")
    assert picked is not None and "pg-13" in picked["path"]

    spaced = apply_rules(_sample_items(12), {"programme_spacing": 2})
    assert len(spaced) == 12
    assert spaced[0]["title"] != spaced[1]["title"]

    # 2. Timers + DVR seek offset + Web Studio /api/guide, /api/timers, /api/library, /api/peers
    svc = MemService(db_path=str(tmp_path / "full_svc.db"), proxy_port=0)
    port = svc.start()
    base = f"http://127.0.0.1:{port}"
    try:
        now = int(time.time())
        cfg = ChannelConfig(
            id="ptv_25",
            number=25,
            name="Retro Vault",
            groups=["Movies"],
            rules={"guide_label": "HD", "renumber": 250},
        )
        sched = build_schedule(_sample_items(8), start_ts=now - 300, days=1)
        svc.store.upsert_channel(cfg, lineup_items=_sample_items(8), programmes=sched)

        # Schedule a due "record" timer via HTTP API and verify MemService promotes it to DVR
        tmr_body = json.dumps(
            {
                "type": "record",
                "channel_id": "ptv_25",
                "channel_name": "Retro Vault",
                "title": "Due Timer Movie",
                "path": "smb://nas/movies/due.mkv",
                "start": now - 5,
                "duration": 5400,
            }
        ).encode("utf-8")
        req_t = urllib.request.Request(
            f"{base}/api/timers",
            data=tmr_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_t) as resp:
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True

        svc._process_due_timers()
        assert len(svc.store.list_timers()) == 0
        recs = svc.store.list_recordings()
        assert any(r["title"] == "Due Timer Movie" for r in recs)

        # Add DVR recording with live resume seek offset and verify M3U output + renumber/guide_label
        svc.store.add_recording(
            "rec_seek",
            {"title": "Midway Rec", "path": "/tv/mid.mkv", "duration": 1800, "seek": 420},
        )
        with urllib.request.urlopen(f"{base}/pseudotv.m3u") as resp:
            m3u_txt = resp.read().decode("utf-8")
        assert 'tvg-chno="250"' in m3u_txt
        assert "HD Retro Vault" in m3u_txt
        assert "seek=420" in m3u_txt

        # Verify Web Studio JSON endpoints (/api/guide, /api/library, /api/peers, /api/channels/<id>)
        with urllib.request.urlopen(f"{base}/api/guide?hours=4") as resp:
            g_data = json.loads(resp.read().decode("utf-8"))
            assert any(c["id"] == "ptv_25" for c in g_data["guide"])
        with urllib.request.urlopen(f"{base}/api/library") as resp:
            lib_data = json.loads(resp.read().decode("utf-8"))
            assert "shows" in lib_data and "networks" in lib_data
        with urllib.request.urlopen(f"{base}/api/peers") as resp:
            assert "peers" in json.loads(resp.read().decode("utf-8"))
        with urllib.request.urlopen(f"{base}/api/channels/ptv_25") as resp:
            assert json.loads(resp.read().decode("utf-8"))["name"] == "Retro Vault"
        with urllib.request.urlopen(f"{base}/api/seasonal?days=5") as resp:
            assert len(json.loads(resp.read().decode("utf-8"))["calendar"]) == 5

        # 3. Direct Multiroom Client Proxy Linking & Unlinking + Port 50001 + Live Discovery
        from resources.lib.constants import DEFAULT_PROXY_PORT
        assert DEFAULT_PROXY_PORT == 50001
        MultiroomSync.link_client_to_peer("http://192.168.0.51:50001", peer_name="LivingRoom")
        assert get_active_proxy_base_url() == "http://192.168.0.51:50001"
        svc.multiroom.peers["http://192.168.0.51:50001"] = {
            "name": "LivingRoom",
            "url": "http://192.168.0.51:50001",
        }
        assert any(p["url"] == "http://192.168.0.51:50001" for p in MultiroomSync.discover_once(timeout_sec=0.2))
        svc.multiroom.stop_sse_follower()
        MultiroomSync.unlink_client_to_local(port)
        assert get_active_proxy_base_url() == f"http://127.0.0.1:{port}"
    finally:
        svc.stop()

    # 4. Verify all 10 Kodi top-level script entrypoints load with __package__ unset
    for script_name in (
        "_services.py",
        "default.py",
        "context_create.py",
        "context_info.py",
        "context_play.py",
        "context_record.py",
        "backup.py",
        "multiroom.py",
        "utilities.py",
        "intergration.py",
    ):
        runpy.run_path(f"resources/lib/{script_name}", run_name="_kodi_entrypoint_check")


def test_duration_parser_and_sqlite_duration_cache(tmp_path):
    # 1. streamdetails fast path
    assert parse_media_duration("/x.mkv", {"streamdetails": {"video": [{"duration": 2745}]}}) == 2745

    # 2. Pure-Python MP4 mvhd v0 atom (timescale=1000, duration=90000 -> 90s)
    import struct
    mp4_file = tmp_path / "sample.mp4"
    mvhd = b"mvhd" + b"\x00" * 12 + struct.pack(">II", 1000, 90000) + b"\x00" * 16
    mp4_file.write_bytes(b"\x00\x00\x00\x18ftypisom" + mvhd)
    assert parse_media_duration(str(mp4_file)) == 90

    # 3. Pure-Python AVI avih header (40000 us/frame * 2500 frames = 100s)
    avi_file = tmp_path / "sample.avi"
    avih = b"avih" + struct.pack("<IIIIII", 56, 40000, 0, 0, 0, 2500) + b"\x00" * 32
    avi_file.write_bytes(b"RIFF\x00\x01\x00\x00AVI " + avih)
    assert parse_media_duration(str(avi_file)) == 100

    # 4. SQLite duration_cache round-trip
    db = MemDatabase(str(tmp_path / "dur.db"))
    db.save_cached_duration(str(mp4_file), 90)
    assert db.get_cached_duration(str(mp4_file)) == 90
    db.close()


def test_pvr_sync_monitor_and_proxy_telemetry(tmp_path):
    svc = MemService(db_path=str(tmp_path / "sync.db"), proxy_port=0)
    port = svc.start()
    base = f"http://127.0.0.1:{port}"
    try:
        cfg = ChannelConfig(id="ptv_1", number=1, name="Sync Ch", groups=["Movies"])
        sched = build_schedule(_sample_items(6), start_ts=int(time.time()) - 60, days=1)
        svc.store.upsert_channel(cfg, lineup_items=_sample_items(6), programmes=sched)

        # Before IPTV Simple fetches XMLTV -> epg_pending
        rep_pending = svc.pvr_monitor.evaluate(svc.store, svc.proxy.pvr_telemetry, base)
        assert rep_pending["state"] == "epg_pending"
        assert rep_pending["in_sync"] is False

        # Simulate IPTV Simple fetching /pseudotv.m3u and /pseudotv.xml
        urllib.request.urlopen(f"{base}/pseudotv.m3u").read()
        urllib.request.urlopen(f"{base}/pseudotv.xml").read()

        with urllib.request.urlopen(f"{base}/api/pvr_sync") as resp:
            rep_synced = json.loads(resp.read().decode("utf-8"))
        assert rep_synced["state"] == "synced"
        assert rep_synced["in_sync"] is True
        assert rep_synced["m3u_etag_match"] is True
        assert rep_synced["xmltv_etag_match"] is True

        # Simulate stale PVR (store empty while Pvr.HasTVChannels=True)
        for ch_cfg in svc.store.list_channels():
            svc.store.remove_channel(ch_cfg.id)
        rep_stale = svc.pvr_monitor.evaluate(
            svc.store,
            svc.proxy.pvr_telemetry,
            base,
            kodi_state={"has_tv": True, "kodi_channels": 1, "sample_epg_match": False, "kodi_now_title": ""},
        )
        assert rep_stale["state"] == "stale_pvr"
        assert rep_stale["in_sync"] is False
    finally:
        svc.stop()


def test_incremental_builder_and_300ch_7day_ram_benchmark(tmp_path):
    """Benchmark 300 channels x 7-day EPG (~100k programmes) RAM footprint, build, hydration, and O(1) skip."""
    store = MemStore()
    items = _sample_items(24, show_prefix="BenchShow")
    now = int(time.time())
    t0 = time.monotonic()

    for c in range(1, 301):
        cfg = ChannelConfig(
            id=f"ptv_{c}",
            number=float(c),
            name=f"Channel {c}",
            groups=["Benchmark", f"Group {c % 10}"],
        )
        sched = build_schedule(items, start_ts=now, days=7, channel_name=cfg.name)
        store.upsert_channel(cfg, lineup_items=items, programmes=sched, mark_dirty=True)

    m3u_gz, _ = store.get_m3u()
    xml_gz, _ = store.get_xmltv()
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    stats = store.memory_stats()
    total_mb = stats["total_payload_bytes"] / (1024 * 1024)
    assert stats["channels"] == 300
    assert total_mb < 6.0, f"RAM payload too large: {total_mb:.2f} MB"
    assert len(m3u_gz) > 1000
    assert len(xml_gz) > 10000

    db = MemDatabase(str(tmp_path / "bench.db"))
    assert db.flush(store) == 300

    # Incremental O(1) horizon check across all 300 channels should skip in < 100ms
    builder = ChannelBuilder(store, db)
    t_inc = time.monotonic()
    inc_res = builder.build_all(force_refresh=False, flush=False)
    inc_ms = int((time.monotonic() - t_inc) * 1000)
    assert inc_res["built"] == 300
    assert inc_ms < 250

    store_rehydrated = MemStore()
    t1 = time.monotonic()
    loaded = db.hydrate(store_rehydrated)
    hydrate_ms = int((time.monotonic() - t1) * 1000)
    assert loaded == 300
    assert hydrate_ms < 1000
    db.close()

    svc = MemService(db_path=str(tmp_path / "svc.db"), proxy_port=0)
    port = svc.start()
    assert port > 0
    svc.stop()
    print(
        f"\n[BENCHMARK] 300ch x 7d build+render={elapsed_ms}ms, "
        f"payload={total_mb:.2f}MB, hydrate={hydrate_ms}ms, O(1)-topup-check={inc_ms}ms"
    )


def test_overlaytool_rules_and_extended_duration_parsers(tmp_path):
    import struct
    from resources.lib.duration_parser import (
        _parse_flv_duration,
        _parse_nfo_duration,
        _parse_ts_duration,
        parse_media_duration,
    )
    from resources.lib.overlaytool import OverlayTool, _clamp_xy

    # OverlayTool clamps cleanly within 1920x1080 even outside Kodi
    assert _clamp_xy(-50, 2000, 128, 128) == (0, 952)
    ot = OverlayTool(focus_target="onnext")
    assert ot._focus_target == "onnext"

    # FLV AMF0 duration parsing
    flv_bytes = b"FLV\x01\x05\x00\x00\x00\x09" + b"\x00" * 12 + b"duration\x00" + struct.pack(">d", 125.4)
    assert _parse_flv_duration(flv_bytes) == 125

    # MPEG-TS PCR head/tail duration parsing (90kHz clock, 60s delta)
    def _ts_pkt(pcr_base: int) -> bytes:
        pkt = bytearray(188)
        pkt[0] = 0x47
        pkt[3] = 0x20  # adaptation field only
        pkt[4] = 7
        pkt[5] = 0x10  # PCR flag
        pkt[6] = (pcr_base >> 25) & 0xFF
        pkt[7] = (pcr_base >> 17) & 0xFF
        pkt[8] = (pcr_base >> 9) & 0xFF
        pkt[9] = (pcr_base >> 1) & 0xFF
        pkt[10] = ((pcr_base & 1) << 7)
        return bytes(pkt)

    ts_file = tmp_path / "sample.ts"
    ts_file.write_bytes(_ts_pkt(90000 * 10) * 3 + _ts_pkt(90000 * 70) * 3)
    assert parse_media_duration(str(ts_file)) == 60

    # NFO + STRM fallback parsing
    vid_file = tmp_path / "movie.unknown"
    vid_file.write_bytes(b"")
    (tmp_path / "movie.nfo").write_text("<movie><runtime>92</runtime></movie>", encoding="utf-8")
    assert _parse_nfo_duration(str(vid_file)) == 92 * 60
    strm_file = tmp_path / "movie.strm"
    strm_file.write_text(str(ts_file), encoding="utf-8")
    assert parse_media_duration(str(strm_file)) == 60

    # Serve filter rules: exclude_from_m3u / exclude_from_xmltv
    store = MemStore()
    store.upsert_channel(ChannelConfig(id="ch_vis", number=1, name="Visible"))
    store.upsert_channel(ChannelConfig(id="ch_nom3u", number=2, name="NoM3U", rules={"exclude_from_m3u": True}))
    store.upsert_channel(ChannelConfig(id="ch_noxml", number=3, name="NoXML", rules={"exclude_from_xmltv": True}))
    m3u_txt = gzip.decompress(store.get_m3u()[0]).decode("utf-8")
    xml_txt = gzip.decompress(store.get_xmltv()[0]).decode("utf-8")
    assert "Visible" in m3u_txt and "NoM3U" not in m3u_txt and "NoXML" in m3u_txt
    assert "Visible" in xml_txt and "NoM3U" in xml_txt and "NoXML" not in xml_txt


def test_youtube_duration_and_ai_channel_parser():
    from resources.lib.duration_parser import (
        _extract_youtube_id,
        _parse_youtube_duration_from_html,
    )
    from resources.lib.intergration import parse_ai_channel_json

    assert _extract_youtube_id("plugin://plugin.video.youtube/play/?video_id=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert _extract_youtube_id("https://youtu.be/dQw4w9WgXcQ?t=10") == "dQw4w9WgXcQ"
    assert _extract_youtube_id("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert _parse_youtube_duration_from_html('{"lengthSeconds":"213"}') == 213
    assert _parse_youtube_duration_from_html('{"approxDurationMs":"90500"}') == 90

    ai_raw = '```json\n{"name":"90s Sci-Fi","groups":["Sci-Fi"],"source_type":"library","source_paths":["videodb://tvshows/titles/"],"rules":{"order":"interleave","daypart":"night_mature"}}\n```'
    spec = parse_ai_channel_json(ai_raw)
    assert spec is not None
    assert spec["name"] == "90s Sci-Fi"
    assert spec["rules"]["order"] == "interleave"

    from resources.lib.intergration import _DEFAULT_CTX_MODEL, generate_channel_locally
    assert _DEFAULT_CTX_MODEL == "openrouter/free"
    loc = generate_channel_locally("90s sci-fi shows after 8pm retro crt commercials")
    assert loc is not None
    assert loc["rules"]["daypart"] == "night_mature"
    assert loc["rules"]["vignette"] == "scanlines"
    assert "commercial" in loc["filler_mode"]
    assert any("Sci-Fi" in p for p in loc["source_paths"])


def test_clean_start_reset(tmp_path):
    db = MemDatabase(str(tmp_path / "reset_test.db"))
    store = MemStore()
    store.upsert_channel(ChannelConfig(id="ch1", number=1, name="Test"))
    db.flush(store)
    assert len(store.channels) == 1

    proxy = MemProxyServer(store, host="127.0.0.1", port=0, on_reset=db.wipe_all)
    port = proxy.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/reset",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True
        assert len(store.channels) == 0
        rehydrated = MemStore()
        assert db.hydrate(rehydrated) == 0
    finally:
        proxy.stop()
        db.close()

    # Verify utilities._import_lib resolves sibling modules even when __package__ is unset
    u_ns = runpy.run_path("resources/lib/utilities.py", run_name="_test_utils_pkg")
    assert u_ns["_import_lib"]("db").MemDatabase is MemDatabase
    assert callable(u_ns["_import_lib"]("overlaytool").run_overlay_tool)


def test_duration_cache_and_kodirpc_coalescing(tmp_path):
    from resources.lib.duration_parser import parse_media_duration, set_duration_db
    from resources.lib.kodi_rpc import KodiRPC

    db = MemDatabase(str(tmp_path / "dur_cache.db"))
    set_duration_db(db)
    fake_path = str(tmp_path / "cached_ep.mp4")
    db.save_cached_duration(fake_path, 2640)
    assert parse_media_duration(fake_path) == 2640
    set_duration_db(None)
    db.close()

    KodiRPC.clear_cache()
    res = KodiRPC.call("VideoLibrary.GetMovies", {"limits": {"start": 0, "end": 5}})
    assert isinstance(res, dict)


def test_custom_seasons_calendar_sync_and_full_backup(tmp_path):
    from resources.lib.constants import FILLER_TRAILER
    from resources.lib.multiroom import MultiroomSync
    from resources.lib.seasonal import set_seasonal_db

    db1 = MemDatabase(str(tmp_path / "p1.db"))
    db2 = MemDatabase(str(tmp_path / "p2.db"))
    set_seasonal_db(db1)
    store1 = MemStore()
    store1.upsert_channel(ChannelConfig(id="ch_s1", number=1, name="Movie Night"))
    db1.save_cached_duration("C:/media/film.mkv", 5400)
    fp = FillerPool(db=db1)
    fp.add_items(
        FILLER_TRAILER,
        [
            {
                "title": "Dune (Trailer)",
                "path": "plugin://plugin.video.youtube/play/?video_id=n9xhJrPXop4",
                "genres": ["Sci-Fi", "Action"],
                "studios": ["Legendary"],
                "network": "Legendary",
                "mpaa": "PG-13",
                "resolution": "4K",
                "duration": 150,
            },
            {
                "title": "Toy Story (Trailer)",
                "path": "plugin://plugin.video.youtube/play/?video_id=v-PjgYDrg70",
                "genres": ["Animation", "Family"],
                "studios": ["Pixar"],
                "network": "Pixar",
                "mpaa": "G",
                "resolution": "1080p",
                "duration": 110,
            },
        ],
    )
    picked_tr = fp.pick(FILLER_TRAILER, genre="Animation", studio="Pixar", mpaa="G", resolution="1080p")
    assert picked_tr is not None and "Toy Story" in picked_tr["title"]

    proxy1 = MemProxyServer(store1, host="127.0.0.1", port=0, db=db1)
    port1 = proxy1.start()
    base1 = f"http://127.0.0.1:{port1}"
    try:
        # 1. Save custom seasonal override via API and verify monthly calendar
        req = urllib.request.Request(
            f"{base1}/api/seasonal/custom",
            data=json.dumps(
                {"date_key": "12-25", "name": "Cozy Xmas Custom", "keyword": "Christmas", "genres": ["Holiday"]}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True

        with urllib.request.urlopen(f"{base1}/api/seasonal/month?year=2026&month=12", timeout=5) as resp:
            cal = json.loads(resp.read().decode("utf-8"))
        dec25 = next(d for d in cal["days"] if d["date"] == "2026-12-25")
        assert dec25["custom"] is True and dec25["name"] == "Cozy Xmas Custom"

        # 2. Sync custom seasons to second instance DB
        synced = MultiroomSync.sync_seasonal_from_peer(base1, db2)
        assert synced == 1
        assert db2.get_custom_seasons()["12-25"]["name"] == "Cozy Xmas Custom"

        # 3. Full Backup export & restore into fresh DB + Store
        with urllib.request.urlopen(f"{base1}/api/export/full", timeout=5) as resp:
            full_dump = resp.read()
        assert b"Cozy Xmas Custom" in full_dump and b"duration_cache" in full_dump

        store3 = MemStore()
        db3 = MemDatabase(str(tmp_path / "p3.db"))
        proxy3 = MemProxyServer(store3, host="127.0.0.1", port=0, db=db3)
        port3 = proxy3.start()
        try:
            imp_req = urllib.request.Request(
                f"http://127.0.0.1:{port3}/api/import/full",
                data=full_dump,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(imp_req, timeout=5) as resp:
                imp_res = json.loads(resp.read().decode("utf-8"))
            assert imp_res["channels"] == 1
            assert imp_res["custom_seasons"] == 1
            assert imp_res["durations"] == 1
            assert imp_res["trailers"] == 2
            assert db3.get_cached_duration("C:/media/film.mkv") == 5400
            assert len(db3.list_trailers()) == 2
        finally:
            proxy3.stop()
            db3.close()
    finally:
        set_seasonal_db(None)
        proxy1.stop()
        db1.close()
        db2.close()


def test_trakt_id_cross_match_and_zero_signup_recommendations():
    from resources.lib.trakt import (
        match_trakt_items_to_kodi,
        parse_trakt_endpoint,
        recommend_from_prompt,
    )

    assert parse_trakt_endpoint("trakt://trending/movies") == "/movies/trending?limit=50"
    assert parse_trakt_endpoint("https://trakt.tv/users/giladg/lists/latest-releases") == "/users/giladg/lists/latest-releases/items?limit=100"
    assert parse_trakt_endpoint("trakt://related/movie/tt0133093") == "/movies/tt0133093/related?limit=40"

    kodi_movies = [
        {
            "title": "The Matrix",
            "year": 1999,
            "runtime": 8160,
            "genre": ["Sci-Fi", "Action"],
            "rating": 8.7,
            "playcount": 0,
            "file": "/movies/matrix.mkv",
            "uniqueid": {"imdb": "tt0133093", "tmdb": "603"},
        },
        {
            "title": "Toy Story",
            "year": 1995,
            "runtime": 4860,
            "genre": ["Animation", "Family"],
            "rating": 8.3,
            "playcount": 1,
            "file": "/movies/toystory.mkv",
            "uniqueid": {"imdb": "tt0114709", "tmdb": "862"},
        },
    ]
    trakt_list = [
        {"type": "movie", "title": "Matrix (Alt Title)", "year": 1999, "ids": {"imdb": "tt0133093"}},
        {"type": "movie", "title": "Unowned Film", "year": 2024, "ids": {"imdb": "tt9999999"}},
    ]
    matched, stats = match_trakt_items_to_kodi(trakt_list, kodi_movies=kodi_movies, kodi_shows=[])
    assert stats == {"matched": 1, "total": 2, "missing": ["Unowned Film (2024)"]}
    assert matched[0]["title"] == "The Matrix"

    recs = recommend_from_prompt("unwatched 90s sci-fi movies for friday", kodi_movies=kodi_movies, kodi_shows=[])
    assert recs["picks"] and recs["picks"][0]["title"] == "The Matrix"

    import socket
    from resources.lib.multiroom import detect_friendly_name
    assert detect_friendly_name("Kodi") == (socket.gethostname() or "PseudoTV")
    assert detect_friendly_name("Living Room Shield") == "Living Room Shield"


def test_tiered_ram_swap_and_page_in(tmp_path):
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import ChannelConfig, MemStore

    db = MemDatabase(str(tmp_path / "swap.db"))
    store = MemStore()
    store.attach_db(db)

    cfg = ChannelConfig(id="swap1", number=10, name="Cold Swap Test")
    lineup = [{"title": "Track 1", "duration": 180, "path": "/music/t1.mp3"}]
    progs = [{"start": 1700000000, "duration": 180, "title": "Show A", "path": "/v/a.mkv"}]
    store.upsert_channel(cfg, lineup_items=lineup, programmes=progs, mark_dirty=True)
    db.flush(store)

    ev = store.evict_cold_blobs(max_ram_bytes=1, cold_age_sec=0.0, evict_lineups_after_sec=0.0)
    assert ev["evicted_lineups"] == 1
    assert ev["evicted_epg"] == 1
    assert ev["freed_bytes"] > 0

    st = store.memory_stats()
    assert st["swapped_epg"] == 1
    assert st["swapped_lineups"] == 1

    # O(1) bounds remain available without paging in
    assert store.get_channel_bounds("swap1") == (1700000000, 1700000180, 1)

    # Transparent page-in restores both EPG and lineup intact
    restored_progs = store.get_programmes("swap1")
    restored_lineup = store.get_lineup("swap1")
    assert restored_progs[0]["title"] == "Show A"
    assert restored_lineup[0]["title"] == "Track 1"
    assert store.memory_stats()["page_ins"] == 2
    db.close()


def test_string_table_compaction(tmp_path):
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import ChannelConfig, MemStore

    db = MemDatabase(str(tmp_path / "compact.db"))
    store = MemStore()
    store.attach_db(db)

    for i in range(12):
        cfg = ChannelConfig(id=f"ch_{i}", number=i + 1, name=f"Channel {i}")
        lineup = [{"title": f"Unique Song {i} " + ("x" * 40), "duration": 120, "path": f"/m/{i}.mp3"}]
        progs = [{"start": 1700000000, "duration": 120, "title": f"Unique Show {i} " + ("y" * 40), "path": f"/v/{i}.mkv"}]
        store.upsert_channel(cfg, lineup_items=lineup, programmes=progs, mark_dirty=True)
    db.flush(store)

    for i in range(10):
        store.remove_channel(f"ch_{i}")

    before_len = len(store.strings)
    res = store.compact_strings()
    assert res["reclaimed_strings"] > 0
    assert res["freed_bytes"] > 0
    assert len(store.strings) < before_len

    # Remaining channels stay intact after compaction + DB flush
    assert store.get_programmes("ch_10")[0]["title"].startswith("Unique Show 10")
    assert store.get_lineup("ch_11")[0]["title"].startswith("Unique Song 11")
    db.close()


def test_new_rules_and_time_window():
    from resources.lib.rules import apply_rules
    from resources.lib.scheduler import build_schedule

    items = [
        {"title": "Show", "duration": 1800, "path": "/v/s0.mkv", "meta": {"season": 0, "episode": 1, "year": 1995, "rating": 8.0}},
        {"title": "Show", "duration": 1800, "path": "/v/s1.mkv", "meta": {"season": 1, "episode": 1, "year": 1995, "rating": 8.5}},
        {"title": "Old", "duration": 1800, "path": "/v/old.mkv", "meta": {"season": 1, "episode": 1, "year": 1975, "rating": 9.0}},
        {"title": "Low", "duration": 1800, "path": "/v/low.mkv", "meta": {"season": 1, "episode": 1, "year": 1995, "rating": 4.0}},
    ]
    res = apply_rules(items, {"exclude_specials": True, "year_min": 1990, "year_max": 1999, "rating_min": 7.0})
    assert [i["path"] for i in res] == ["/v/s1.mkv"]

    sched = build_schedule(res, start_ts=1700000000, days=1, active_hours="20-22")
    assert any(p["genre"] == "Off-Air" for p in sched)
    assert any(p["path"] == "/v/s1.mkv" for p in sched)


def test_duration_fingerprint_survives_rename(tmp_path):
    from resources.lib.db import MemDatabase
    from resources.lib.duration_parser import compute_media_fingerprint, parse_media_duration, set_duration_db

    db = MemDatabase(str(tmp_path / "dur.db"))
    set_duration_db(db)
    f1 = tmp_path / "movie_old.mp4"
    f1.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"A" * 128)
    fp = compute_media_fingerprint(str(f1))
    assert fp.startswith("fp:")
    db.save_cached_duration(fp, 5432)

    f2 = tmp_path / "movie_renamed.mp4"
    f1.rename(f2)
    assert parse_media_duration(str(f2)) == 5432
    set_duration_db(None)
    db.close()


def test_stringtable_quantization_and_lazy_index():
    from resources.lib.mem_store import StringTable

    st = StringTable()
    long_plot = "A long repetitive plot description " * 20
    idx = st.intern(long_plot)
    assert st.approx_bytes() < len(long_plot)
    assert st.get(idx) == long_plot

    st.drop_index()
    assert st._index is None
    assert st.intern(long_plot) == idx

    restored = StringTable.load(st.dump())
    assert restored._index is None
    assert restored.get(idx) == long_plot


def test_render_cache_ttl_and_logo_sqlite_index(tmp_path, monkeypatch):
    from resources.lib import logos
    from resources.lib.mem_store import MemStore

    store = MemStore()
    store._get_or_build("k1", lambda: b"payload-1")
    store._get_or_build("k2", lambda: b"payload-2")
    store._get_or_build("k3", lambda: b"payload-3")
    assert len(store._render_cache) <= 2
    assert "k1" not in store._render_cache

    store._render_cache_ts["k2"] -= 500.0
    freed = store.evict_render_cache(max_age_sec=120.0)
    assert freed > 0
    assert "k2" not in store._render_cache

    monkeypatch.setattr(logos, "get_addon_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(logos, "get_addon_path", lambda: str(tmp_path / "addon"))
    lr = logos.LogoResolver()
    conn = lr._get_idx_db()
    logo_file = tmp_path / "espn.png"
    logo_file.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    conn.execute("INSERT OR REPLACE INTO logo_idx VALUES ('loose', 'espn', ?, '', 0, 0)", (str(logo_file),))
    conn.commit()
    lr._indexed = True
    data, mime = lr.resolve("ESPN")
    assert data == b"\x89PNG\r\n\x1a\nfake"
    assert mime == "image/png"

    scifi_file = tmp_path / "sci_fi.png"
    scifi_file.write_bytes(b"\x89PNG\r\n\x1a\nscifi")
    sw_file = tmp_path / "star_wars.png"
    sw_file.write_bytes(b"\x89PNG\r\n\x1a\nsw")
    conn.execute("INSERT OR REPLACE INTO logo_idx VALUES ('loose', 'sci fi', ?, '', 0, 0)", (str(scifi_file),))
    conn.execute("INSERT OR REPLACE INTO logo_idx VALUES ('loose', 'star wars', ?, '', 0, 0)", (str(sw_file),))
    conn.commit()
    assert lr.resolve("SciFi")[0] == b"\x89PNG\r\n\x1a\nscifi"
    assert lr.resolve("Star Wars: Skeleton Crew 24/7")[0] == b"\x89PNG\r\n\x1a\nsw"

    # A newly added exact match must supersede a previously cached fuzzy match
    exact_sw = tmp_path / "star_wars_skeleton_crew_24_7.png"
    exact_sw.write_bytes(b"\x89PNG\r\n\x1a\nexact_sc")
    conn.execute("INSERT OR REPLACE INTO logo_idx VALUES ('loose', 'star wars skeleton crew 24 7', ?, '', 0, 0)", (str(exact_sw),))
    conn.commit()
    assert lr.resolve("Star Wars: Skeleton Crew 24/7")[0] == b"\x89PNG\r\n\x1a\nexact_sc"

    # Fuzzy match must not match different numbers/decades or single-token subsets (e.g. 'MTV 00' vs 'mtv' / 'mtv 80')
    mtv_file = tmp_path / "mtv.png"
    mtv_file.write_bytes(b"\x89PNG\r\n\x1a\nmtv")
    mtv80_file = tmp_path / "mtv80.png"
    mtv80_file.write_bytes(b"\x89PNG\r\n\x1a\nmtv80")
    conn.execute("INSERT OR REPLACE INTO logo_idx VALUES ('loose', 'mtv', ?, '', 0, 0)", (str(mtv_file),))
    conn.execute("INSERT OR REPLACE INTO logo_idx VALUES ('loose', 'mtv 80', ?, '', 0, 0)", (str(mtv80_file),))
    conn.commit()
    assert lr._fuzzy_lookup_idx("loose", "mtv 00") is None
    mtv00s_file = tmp_path / "mtv00s.png"
    mtv00s_file.write_bytes(b"\x89PNG\r\n\x1a\nmtv00s")
    conn.execute("INSERT OR REPLACE INTO logo_idx VALUES ('loose', 'mtv 00s', ?, '', 0, 0)", (str(mtv00s_file),))
    conn.commit()
    assert lr._fuzzy_lookup_idx("loose", "mtv 00")[0] == str(mtv00s_file)

    # Hard domain guard: non-radio/non-music channel (e.g. '90s') must not fuzzy-match '90s radio' / '90s music'
    radio90_file = tmp_path / "90s_radio.png"
    radio90_file.write_bytes(b"\x89PNG\r\n\x1a\nr90")
    music90_file = tmp_path / "90s_music.png"
    music90_file.write_bytes(b"\x89PNG\r\n\x1a\nm90")
    conn.execute("INSERT OR REPLACE INTO logo_idx VALUES ('loose', '90s radio', ?, '', 0, 0)", (str(radio90_file),))
    conn.execute("INSERT OR REPLACE INTO logo_idx VALUES ('loose', '90s music', ?, '', 0, 0)", (str(music90_file),))
    conn.commit()
    assert lr._fuzzy_lookup_idx("loose", "90s") is None
    assert lr._fuzzy_lookup_idx("loose", "90s tv") is None
    assert lr._fuzzy_lookup_idx("loose", "90s radio hits")[0] == str(radio90_file)


def test_multiroom_lineup_sync_revision_and_outlier_merge(tmp_path, monkeypatch):
    from resources.lib import multiroom as mr
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import MemStore

    db = MemDatabase(str(tmp_path / "mr_sync.db"))
    assert mr.get_lineup_updated_at(db) == 0
    t1 = mr.set_lineup_updated_at(db)
    t2 = mr.set_lineup_updated_at(db)
    assert t2 > t1
    assert mr.get_lineup_updated_at(db) == t2
    assert mr.set_lineup_updated_at(db, 123456) == 123456
    assert mr.get_lineup_updated_at(db) == 123456

    sync = mr.MultiroomSync(proxy_port=50001, db=db)
    sync.peers = {
        "http://192.168.0.10:50001": {"url": "http://192.168.0.10:50001", "name": "SyncedBox", "central_db": True, "mysql_host": "192.168.0.5", "peer_lineup_sync": True},
        "http://192.168.0.11:50001": {"url": "http://192.168.0.11:50001", "name": "OutlierBox", "central_db": True, "mysql_host": "192.168.0.5", "peer_lineup_sync": False},
    }
    monkeypatch.setattr(mr, "is_peer_share_verified", lambda p: (True, "verified"))
    monkeypatch.setattr(mr, "get_setting_bool", lambda k, d=False: True if k == "Enable_Peer_Lineup_Sync" else d)
    active = sync._active_lineup_peers()
    assert [p["name"] for p in active] == ["OutlierBox"]

    monkeypatch.setattr(mr, "get_setting_bool", lambda k, d=False: False if k == "Enable_Peer_Lineup_Sync" else d)
    active_all = sync._active_lineup_peers()
    assert len(active_all) == 2

    # Catch-up selects the newest online opted-in peer
    store = MemStore()
    pulled_urls: list[str] = []
    monkeypatch.setattr(mr, "get_setting_bool", lambda k, d=False: True if k == "Enable_Peer_Lineup_Sync" else (False if k == "Enable_Client" else d))
    monkeypatch.setattr(
        mr,
        "probe_peer_details",
        lambda p, timeout_sec=1.2: (
            "online",
            "Online",
            {"peer_lineup_sync": True, "lineup_updated_at": 200000 if "10" in p["url"] else 150000},
        ),
    )
    monkeypatch.setattr(
        mr.MultiroomSync,
        "pull_channels_from_peer",
        staticmethod(lambda url, st, **kw: pulled_urls.append(url) or {"ok": True, "updated": 3}),
    )
    res = mr.MultiroomSync.catchup_lineup_from_peers(list(sync.peers.values()), store, db=db)
    assert res == {"ok": True, "updated": 3}
    assert pulled_urls == ["http://192.168.0.10:50001"]

    # Seasonal last-writer-wins catchup (pull newer, push pending local to behind peer)
    db.save_custom_seasons({"10-31": {"name": "Local Spook", "keyword": "horror"}})
    s_ts = mr.set_seasonal_updated_at(db, 5000)
    assert mr.get_seasonal_updated_at(db) == 5000
    pushed: list[tuple[list[str], int]] = []
    pulled_s: list[str] = []
    monkeypatch.setattr(
        mr,
        "probe_peer_details",
        lambda p, timeout_sec=1.2: (
            "online",
            "Online",
            {"seasonal_updated_at": 6000 if "10" in p["url"] else 2000},
        ),
    )
    monkeypatch.setattr(
        mr.MultiroomSync,
        "sync_seasonal_from_peer",
        staticmethod(lambda url, d: pulled_s.append(url) or mr.set_seasonal_updated_at(d, 6000)),
    )
    monkeypatch.setattr(
        mr.MultiroomSync,
        "push_seasonal_to_peers",
        staticmethod(lambda peers, seasons, updated_at=0: pushed.append(([p["url"] for p in peers], updated_at))),
    )
    mr.MultiroomSync.catchup_seasonal_from_peers(list(sync.peers.values()), db)
    assert pulled_s == ["http://192.168.0.10:50001"]
    assert pushed == [(["http://192.168.0.11:50001"], 6000)]
    db.close()


def test_seasonal_tiered_kodi_filters_and_holiday_only_genre_fallback(monkeypatch):
    from resources.lib import seasonal

    calls: list[tuple[str, dict | None]] = []

    def _fake_movies(limit=50, kodi_filter=None, sort=None):
        calls.append(("movies", kodi_filter))
        f_str = str(kodi_filter or "")
        if "'field': 'actor'" in f_str and "Jude Law" in f_str:
            return [{"movieid": i, "title": f"Jude Film {i}", "file": f"/m/{i}.mkv", "runtime": 5400} for i in range(15)]
        if "'field': 'genre'" in f_str:
            return [{"movieid": 99, "title": "Genre Pad", "file": "/m/pad.mkv", "runtime": 5400}]
        return []

    monkeypatch.setattr(seasonal.KodiRPC, "get_movies", staticmethod(_fake_movies))
    monkeypatch.setattr(seasonal.KodiRPC, "get_episodes", staticmethod(lambda **kw: []))
    monkeypatch.setattr(seasonal, "_load_holiday_query_spec", lambda kw: (_ for _ in ()).throw(AssertionError("Tier 2 should not run when Tier 1 satisfies pool")))

    # 1. Birthday theme uses dynamic actor/director filter first and skips Tier 2 + skips genre fallback
    res = seasonal.fetch_seasonal_items_for_theme({"name": "Jude Law's Birthday!", "keyword": "jude_law", "genres": ["Drama"]}, limit=50)
    assert len(res) == 15
    assert any("'field': 'actor'" in str(f) for _, f in calls)
    assert not any("'field': 'genre'" in str(f) for _, f in calls)

    # 2. Empty non-holiday theme must NOT fall back to genres
    calls.clear()
    monkeypatch.setattr(seasonal, "_load_holiday_query_spec", lambda kw: None)
    res_empty = seasonal.fetch_seasonal_items_for_theme({"name": "Unknown Actor's Birthday", "keyword": "none", "genres": ["Drama"]}, limit=50)
    assert res_empty == []
    assert not any("'field': 'genre'" in str(f) for _, f in calls)

    # 3. Holiday theme DOES fall back to genres when Tier 1/2 are empty
    calls.clear()
    res_hol = seasonal.fetch_seasonal_items_for_theme({"name": "Cozy Christmas", "keyword": "christmas", "genres": ["Holiday"]}, limit=50)
    assert len(res_hol) == 1
    assert any("'field': 'genre'" in str(f) for _, f in calls)

    # 4. Per-date CRDT merge preserves non-conflicting offline edits & tombstones
    local_raw = {
        "10-31": {"name": "Halloween", "_updated_at": 100},
        "12-25": {"name": "Old Xmas", "_updated_at": 50},
    }
    remote_raw = {
        "11-15": {"name": "Bedroom Night", "_updated_at": 105},
        "12-25": {"_deleted": True, "_updated_at": 200},
    }
    merged, changed = seasonal.merge_custom_seasons(local_raw, remote_raw)
    assert changed is True
    assert merged["10-31"]["name"] == "Halloween"
    assert merged["11-15"]["name"] == "Bedroom Night"
    assert merged["12-25"]["_deleted"] is True


def test_holiday_sqlite_index_and_lineup_crdt_merge(tmp_path):
    from resources.lib import multiroom as mr
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import ChannelConfig, MemStore

    db = MemDatabase(str(tmp_path / "crdt_hl.db"))
    h_json = tmp_path / "holidays.json"
    h_json.write_text('{"jude_law": {"movies": [{"filter": {"field": "actor", "value": ["Jude Law"]}}]}}', encoding="utf-8")
    spec = db.get_holiday_spec("jude_law", str(h_json))
    assert spec and spec["movies"][0]["filter"]["field"] == "actor"
    assert db.get_holiday_spec("missing", str(h_json)) is None

    # Lineup CRDT merge preserves non-conflicting offline channel edits & applies tombstones
    store = MemStore()
    store.upsert_channel(ChannelConfig(id="ch_local", number=1, name="Local Box", source_type="library"))
    store.upsert_channel(ChannelConfig(id="ch_del", number=2, name="To Delete", source_type="library"))
    mr.record_channel_sync_op(db, ["ch_local", "ch_del"], deleted=False, ts=100)

    upd, dls = mr.merge_lineup_crdt(
        store,
        db,
        incoming_chs=[{"id": "ch_remote", "number": 3, "name": "Remote Box", "source_type": "library"}],
        incoming_ch_ts={"ch_remote": 150},
        incoming_tombstones={"ch_del": 200},
        force_replace=False,
    )
    assert "ch_remote" in upd
    assert "ch_del" in dls
    ids = {c.id for c in store.list_channels()}
    assert ids == {"ch_local", "ch_remote"}
    db.close()


def test_custom_filler_lists_kodi_playable_only(tmp_path):
    from resources.lib import fillers
    from resources.lib.db import MemDatabase

    assert fillers.is_playable_kodi_filler_path("special://home/addons/res/bumper.mp4") is True
    assert fillers.is_playable_kodi_filler_path("https://example.com/ad.mp4") is True
    assert fillers.is_playable_kodi_filler_path("plugin://plugin.video.youtube/play/?video_id=123") is True
    assert fillers.is_playable_kodi_filler_path("smb://nas/fillers/spot.mkv") is True
    assert fillers.is_playable_kodi_filler_path(r"C:\Videos\local_bumper.mp4") is False
    assert fillers.is_playable_kodi_filler_path("/storage/emulated/0/bump.mp4") is False
    assert fillers.is_playable_kodi_filler_path("file:///tmp/local.mp4") is False

    db = MemDatabase(str(tmp_path / "fillers_custom.db"))
    saved, rejected = fillers.save_custom_fillers(
        db,
        {
            "bumpers": [
                {"title": "Retro", "path": "https://cdn.example.com/retro.mp4", "duration": 15, "tags": ["retro"]},
                {"title": "Bad Local", "path": r"C:\local.mp4", "duration": 10},
            ],
            "trailers": ["special://profile/trailers/t1.mkv"],
        },
    )
    assert len(saved["bumper"]) == 1
    assert len(saved["trailer"]) == 1
    assert rejected == [r"C:\local.mp4"]

    pool = fillers.FillerPool(db=db)
    loaded = pool.load_custom_fillers()
    assert loaded == 2
    assert pool.counts()["bumper"] == 1
    assert pool.counts()["trailer"] == 1

    # Removing a custom filler prunes it from live RAM pool immediately on reload
    fillers.save_custom_fillers(db, [], category="bumper")
    pool.load_custom_fillers()
    assert pool.counts()["bumper"] == 0
    assert pool.counts()["trailer"] == 1
    db.close()


def test_http_routes_gzip_fillers_backup_and_ledger(tmp_path):
    import gzip
    import json
    import urllib.error
    import urllib.request

    from resources.lib import fillers
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import MemStore
    from resources.lib.proxy import MemProxyServer

    db = MemDatabase(str(tmp_path / "http_int.db"))
    store = MemStore()
    pool = fillers.FillerPool(db=db)
    srv = MemProxyServer(store, host="127.0.0.1", port=0, db=db, filler_pool=pool)
    port = srv.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # 1. Gzip + ETag 304 on /manager
        req = urllib.request.Request(f"{base}/manager", headers={"Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.headers.get("Content-Encoding") == "gzip"
            etag = resp.headers.get("ETag")
            assert etag
            body = gzip.decompress(resp.read()).decode("utf-8")
            assert "Channel Studio" in body
        req_304 = urllib.request.Request(f"{base}/manager", headers={"If-None-Match": etag})
        try:
            urllib.request.urlopen(req_304, timeout=5)
            assert False, "Expected 304 Not Modified"
        except urllib.error.HTTPError as exc:
            assert exc.code == 304

        # 2. /api/fillers/custom + live FillerPool + local path rejection
        p_req = urllib.request.Request(
            f"{base}/api/fillers/custom",
            data=json.dumps({
                "category": "bumper",
                "items": [
                    {"title": "NetBumper", "path": "https://cdn.example.com/b.mp4", "duration": 12},
                    {"title": "LocalBad", "path": "/storage/emulated/0/b.mp4", "duration": 10},
                ],
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(p_req, timeout=5) as r2:
            res2 = json.loads(r2.read().decode("utf-8"))
        assert res2["ok"] is True
        assert res2["rejected"] == ["/storage/emulated/0/b.mp4"]
        assert pool.counts()["bumper"] == 1

        # 3. /api/export/full includes custom_fillers
        with urllib.request.urlopen(f"{base}/api/export/full", timeout=5) as r3:
            full_bak = json.loads(r3.read().decode("utf-8"))
        assert len(full_bak["custom_fillers"]["bumper"]) == 1

        # 4. /api/fillers/sync updates pool
        s_req = urllib.request.Request(
            f"{base}/api/fillers/sync",
            data=json.dumps({
                "custom_fillers": {"trailer": ["special://profile/trailers/t2.mkv"]},
                "fillers_updated_at": int(res2["fillers_updated_at"]) + 10,
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(s_req, timeout=5) as r4:
            assert json.loads(r4.read().decode("utf-8"))["ok"] is True
        assert pool.counts()["trailer"] == 1

        # 5. /api/ledger/sync + /api/ledger
        l_req = urllib.request.Request(
            f"{base}/api/ledger/sync",
            data=json.dumps({
                "bookmarks": {"ch1": {"media_path": "smb://nas/show/s01e03.mkv", "position_sec": 420, "updated_at": 9999}},
                "ledger_updated_at": 9999,
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(l_req, timeout=5) as r5:
            assert json.loads(r5.read().decode("utf-8"))["merged"] == 1
        with urllib.request.urlopen(f"{base}/api/ledger", timeout=5) as r6:
            ldg = json.loads(r6.read().decode("utf-8"))
        assert ldg["bookmarks"]["ch1"]["position_sec"] == 420
    finally:
        srv.stop()
        db.close()


def test_kodi_bumper_special_pool_version_and_post_chance(monkeypatch):
    import random
    from resources.lib import fillers

    monkeypatch.setattr(fillers, "_get_kodi_major_build", lambda: "21")
    pool = fillers.FillerPool()
    pool.add_items(
        fillers.FILLER_KODI_BUMPER,
        [
            {"title": "Kodi 21 Spot", "path": "special://kodi/21/spot.mp4", "tags": ["21"], "duration": 10},
            {"title": "Kodi 20 Spot", "path": "special://kodi/20/spot.mp4", "tags": ["20"], "duration": 10},
            {"title": "HBO Tag", "path": "special://kodi/hbo/spot.mp4", "tags": ["hbo"], "duration": 10},
        ],
    )
    rng = random.Random(42)
    # 0% chance -> never picked
    assert pool.pick(fillers.FILLER_KODI_BUMPER, rng, channel_name="HBO", root_chance=0) is None
    # 100% chance -> matches only Kodi version (ignores channel_name="HBO")
    picked = pool.pick(fillers.FILLER_KODI_BUMPER, rng, channel_name="HBO", root_chance=100)
    assert picked is not None and picked["path"] == "special://kodi/21/spot.mp4"
    # Pre-roll never picks FILLER_KODI_BUMPER; post-roll does when bumper is enabled
    progs = [{"title": "Show", "path": "smb://nas/s.mkv", "duration": 1800, "meta": {}}]
    res_pre = fillers.inject_fillers(progs, pool, filler_mode="bumper", rules={"pre_chance": 100, "post_chance": 0}, seed=1)
    assert len(res_pre) == 1  # skipped in pre-roll & 0% in post-roll
    res_post = fillers.inject_fillers(progs, pool, filler_mode="bumper", rules={"pre_chance": 100, "post_chance": 100}, seed=1)
    assert len(res_post) == 2 and res_post[1]["path"] == "special://kodi/21/spot.mp4"

    # Static post_count picks matched items first, then fills remainder with generics
    pool2 = fillers.FillerPool()
    pool2.add_items(
        fillers.FILLER_COMMERCIAL,
        [
            {"title": "SciFi Ad", "path": "https://ads/scifi.mp4", "tags": ["sci-fi"], "duration": 30},
            {"title": "Root Ad", "path": "https://ads/root.mp4", "tags": [], "is_root": True, "duration": 30},
        ],
    )
    progs2 = [{"title": "Trek", "path": "smb://nas/trek.mkv", "duration": 1800, "genre": "Sci-Fi", "meta": {}}]
    res_cnt = fillers.inject_fillers(progs2, pool2, filler_mode="commercial", rules={"post_count": 2, "post_chance": 100}, seed=7)
    assert len(res_cnt) == 3
    assert res_cnt[1]["path"] == "https://ads/scifi.mp4"
    assert res_cnt[2]["path"] == "https://ads/root.mp4"


def test_skip_intro_blocked_on_linear_tv_allowed_on_vod_and_playlist(monkeypatch):
    from resources.lib import overlay

    seeks: list[float] = []
    mp = overlay.MemPlayer(resolve_channel=None)
    mp._last_chid = "ch1"
    mp._last_file = "smb://nas/show/s01e01.mkv"
    mp._active_rules = {"skip_intro": True, "skip_intro_max": 300}
    mp._ctx_started_at = 0.0
    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay, "get_property", lambda k: "ch1" if k == overlay.PROP_ACTIVE_CHANNEL else "")
    monkeypatch.setattr(overlay, "get_edl_intro_skip_target", lambda path, pos, max_window=300: 90.0)
    monkeypatch.setattr(mp, "seekTime", lambda t: seeks.append(float(t)), raising=False)
    monkeypatch.setattr(mp, "isPlayingVideo", lambda: True, raising=False)
    monkeypatch.setattr(mp, "getTime", lambda: 10.0, raising=False)
    monkeypatch.setattr(mp, "getTotalTime", lambda: 1800.0, raising=False)

    # Linear TV ('live'): Skip Intro must NOT shift EPG timeline
    mp._ctx = {"live_mode": "live"}
    mp.check_progress(get_upnext_fn=lambda c, max_next=8: (None, []))
    assert seeks == []

    # VOD / Playlist: Skip Intro executes normally
    mp._intro_skipped_file = ""
    mp._ctx = {"live_mode": "vod"}
    mp.check_progress(get_upnext_fn=lambda c, max_next=8: (None, []))
    assert seeks == [90.0]

    mp._intro_skipped_file = ""
    mp._ctx = {"live_mode": "playlist"}
    mp.check_progress(get_upnext_fn=lambda c, max_next=8: (None, []))
    assert seeks == [90.0, 90.0]


def test_scan_filler_dir_virtual_root_uses_special_protocol(tmp_path):
    from resources.lib.fillers import _scan_filler_dir

    sub = tmp_path / "21"
    sub.mkdir()
    clip = sub / "bumper.mp4"
    clip.write_bytes(b"00")
    found = _scan_filler_dir(
        str(tmp_path),
        default_dur=15,
        virtual_root="special://home/addons/resource.videos.bumpers.kodi/resources",
    )
    assert len(found) == 1
    assert found[0]["path"] == "special://home/addons/resource.videos.bumpers.kodi/resources/21/bumper.mp4"
    assert found[0]["tags"] == ["21"]


def test_multiroom_client_resolves_remote_channel_meta_and_proxy_base(monkeypatch):
    import io
    import json
    import urllib.request
    from resources.lib.overlay import OverlayController
    from resources.lib.services import MemService

    monkeypatch.setattr("resources.lib.services.get_setting_bool", lambda k, d=False: True if k == "Enable_Client" else d)
    monkeypatch.setattr("resources.lib.overlay.get_setting_bool", lambda k, d=False: True if k == "Enable_Client" else d)
    monkeypatch.setattr("resources.lib.overlay.get_property", lambda k: "http://192.168.1.50:34567" if k == "remote_server_url" else "")
    monkeypatch.setattr("resources.lib.playback.get_setting_bool", lambda k, d=False: True if k == "Enable_Client" else d)
    monkeypatch.setattr("resources.lib.playback.get_property", lambda k: "http://192.168.1.50:34567" if k == "remote_server_url" else "")

    class _FakeResp:
        def __init__(self, body: dict):
            self._buf = io.BytesIO(json.dumps(body).encode("utf-8"))

        def read(self):
            return self._buf.read()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda url, timeout=2.5: _FakeResp(
            {
                "id": "ptv_6",
                "name": "Comedy HD",
                "logo": "http://127.0.0.1:34567/logos/Comedy%20HD.png?v=2",
                "rules": {"bug_pos": "BR"},
            }
        ),
    )

    svc = MemService.__new__(MemService)
    svc.store = type("_EmptyStore", (), {"get_channel": lambda *a: None, "list_channels": lambda *a: []})()
    cid, cname, logo, rules = svc._resolve_channel_meta("ptv_6")
    assert cid == "ptv_6"
    assert cname == "Comedy HD"
    assert logo == "http://192.168.1.50:34567/logos/Comedy%20HD.png?v=2"
    assert rules == {"bug_pos": "BR"}

    oc = OverlayController()
    assert oc._proxy_base() == "http://192.168.1.50:34567"


def test_filler_index_snapshot_filters_and_counts():
    from resources.lib.fillers import FILLER_BUMPER, FILLER_COMMERCIAL, FillerPool

    idx = FillerPool()
    idx.add_items(
        FILLER_BUMPER,
        [
            {"title": "SciFi Bump", "path": "special://home/addons/b/sci.mp4", "duration": 15, "tags": ["Sci-Fi"], "is_root": False},
            {"title": "Root Bump", "path": "special://home/addons/b/root.mp4", "duration": 10, "tags": [], "is_root": True},
        ],
    )
    idx.add_items(
        FILLER_COMMERCIAL,
        [{"title": "Retro Ad", "path": "https://cdn.example.com/ad.mp4", "duration": 30, "tags": ["80s"], "is_root": False}],
    )

    snap_all = idx.snapshot()
    assert snap_all["total"] == 3
    assert snap_all["counts"][FILLER_BUMPER] == 2
    assert snap_all["root_counts"][FILLER_BUMPER] == 1

    snap_q = idx.snapshot(category="bumper", query="sci-fi")
    assert len(snap_q["items"]) == 1
    assert snap_q["items"][0]["title"] == "SciFi Bump"

    snap_inc = idx.snapshot(category="bumper", query="sci-fi", include_all=True)
    assert [it["title"] for it in snap_inc["items"]] == ["SciFi Bump", "Root Bump"]


def test_codec_filler_category_pick_and_custom_persistence(tmp_path):
    from resources.lib.constants import FILLER_CODEC
    from resources.lib.fillers import FillerPool, get_custom_fillers, inject_fillers, save_custom_fillers
    from resources.lib.db import MemDatabase

    db = MemDatabase(str(tmp_path / "mem.db"))
    saved, rejected = save_custom_fillers(
        db,
        [{"title": "DD+ Bumper", "path": "special://home/addons/c/ddplus.mp4", "duration": 10, "tags": ["dd+"]}],
        category=FILLER_CODEC,
    )
    assert rejected == []
    assert len(get_custom_fillers(db, FILLER_CODEC)[FILLER_CODEC]) == 1

    pool = FillerPool(db=db)
    assert pool.load_custom_fillers() == 1
    assert pool.snapshot(category="codec")["counts"][FILLER_CODEC] == 1

    progs = [{"title": "Movie", "path": "smb://nas/m.mkv", "duration": 5400, "meta": {"audio_codec": "eac3"}}]
    out = inject_fillers(progs, pool, filler_mode="codec", seed=1)
    assert len(out) == 2
    assert out[0]["title"] == "DD+ Bumper"
    db.close()












