"""Unit tests for auto-next playback resolution, override handoff, PVR mapping, and proxy /upnext."""

from __future__ import annotations

import json
import os
import time
import urllib.request

from resources.lib import kodi_compat
from resources.lib.autonext import (
    build_override_payload,
    compute_next_seek,
    consume_override,
    match_pvr_channel_id,
    resolve_next_programme,
    write_override,
)
from resources.lib.constants import (
    FLAG_LIVE,
    PROP_ACTIVE_CHANNEL,
    PROP_AUTONEXT_OVERRIDE,
    PROP_LIVE_DIRECT_CHAIN,
    PROP_LIVE_MODE,
    PROP_LIVE_PROG_START,
)
from resources.lib.mem_store import ChannelConfig, MemStore
from resources.lib.overlay import MemPlayer, is_autonext_eligible
from resources.lib.proxy import MemProxyServer, _WEB_MANAGER_HTML, _WEB_SETTINGS_SCHEMA


def _prog(start: int, dur: int = 1800, path: str = "/media/ep1.mkv", title: str = "Show 1", genre: str = "Comedy", flags: int = 0) -> dict:
    return {
        "start": start,
        "duration": dur,
        "path": path,
        "title": title,
        "subtitle": "",
        "plot": "",
        "icon": "",
        "genre": genre,
        "flags": flags,
    }


def test_resolve_next_programme_cases() -> None:
    p1 = _prog(1000, 1800, "/media/ep1.mkv", "Ep 1")
    p2 = _prog(2800, 1800, "/media/ep2.mkv", "Ep 2")
    p3 = _prog(4600, 1800, "/media/ep3.mkv", "Ep 3")

    # Early end / exact boundary: upnext_at_start wins
    assert resolve_next_programme(p1, [p2, p3], p1, [p2, p3], "/media/ep1.mkv", 1000) == p2

    # Schedule rebuilt / overrun into p2: curr_at_now has newer start
    assert resolve_next_programme(None, [], p2, [p3], "/media/ep1.mkv", 1000) == p2

    # Still inside p1 window with no start_at_prog match: pick upnext_at_now
    assert resolve_next_programme(None, [], p1, [p2], "/media/ep1.mkv", 1000) == p2

    # Off-Air or empty path stops cleanly
    off_air = _prog(2800, 3600, "", "Off-Air", genre="Off-Air")
    assert resolve_next_programme(p1, [off_air], p1, [off_air], "/media/ep1.mkv", 1000) is None
    assert resolve_next_programme(p1, [_prog(2800, 1800, "", "Empty")], None, [], "/media/ep1.mkv", 1000) is None

    # Empty played_file must never re-select the current programme (no replay)
    assert resolve_next_programme(None, [], p1, [], "", 1000) is None
    assert resolve_next_programme(None, [], p2, [], "", 0) is None


def test_compute_next_seek_cases() -> None:
    p2 = _prog(2000, 1800, "/media/ep2.mkv")
    # Early end (before next start) -> 0
    assert compute_next_seek(p2, now_ts=1950, tolerance_sec=15, threshold_pct=85) == 0
    # Within tolerance -> 0
    assert compute_next_seek(p2, now_ts=2010, tolerance_sec=15, threshold_pct=85) == 0
    # Overrun past tolerance -> live offset
    assert compute_next_seek(p2, now_ts=2120, tolerance_sec=15, threshold_pct=85) == 120
    # Past threshold -> 0
    assert compute_next_seek(p2, now_ts=3700, tolerance_sec=15, threshold_pct=85) == 0
    # Live flag -> 0
    live_p = _prog(2000, 1800, "http://stream/live.m3u8", flags=FLAG_LIVE)
    assert compute_next_seek(live_p, now_ts=2500, tolerance_sec=15, threshold_pct=85) == 0

    # Seek (base_offset + live offset) is clamped just under the duration
    big = _prog(2000, 1800)
    big["start_offset"] = 5000
    assert compute_next_seek(big, now_ts=2120, tolerance_sec=15, threshold_pct=85) == 1799


def test_override_roundtrip_and_expiry() -> None:
    kodi_compat.clear_property(PROP_AUTONEXT_OVERRIDE)
    nxt = _prog(2800, 1800, "/media/ep2.mkv", "Ep 2")
    payload = build_override_payload("ch_1", nxt, seek_seconds=45, direct=False, now_ts=1000.0)
    write_override(payload)

    # Wrong channel leaves override untouched, returns None
    assert consume_override("ch_other", now_ts=1002.0) is None

    # Valid consume is one-shot
    consumed = consume_override("ch_1", now_ts=1002.0)
    assert consumed is not None
    assert consumed["path"] == "/media/ep2.mkv"
    assert consumed["seek_seconds"] == 45
    assert consumed["programme"]["start"] == 2800
    assert consume_override("ch_1", now_ts=1003.0) is None

    # Expired override is cleared and returns None
    write_override(build_override_payload("ch_1", nxt, now_ts=1000.0))
    assert consume_override("ch_1", now_ts=1050.0) is None
    assert kodi_compat.get_property(PROP_AUTONEXT_OVERRIDE) == ""


def test_match_pvr_channel_id() -> None:
    pvr_list = [
        {"channelid": 10, "channelnumber": 5, "subchannelnumber": 0, "channel": "Comedy Central", "clientid": 1},
        {"channelid": 11, "channelnumber": 5, "subchannelnumber": 1, "channel": "Comedy Sub", "clientid": 1},
        {"channelid": 20, "channelnumber": 5, "subchannelnumber": 0, "channel": "Other Backend", "clientid": 99},
        {"channelid": 30, "channelnumber": 12, "subchannelnumber": 0, "channel": "HD News", "clientid": 1},
    ]
    assert match_pvr_channel_id(pvr_list, 5.0, "Comedy Central", iptv_client_ids={1}) == 10
    assert match_pvr_channel_id(pvr_list, 5.01, "Comedy Sub", iptv_client_ids={1}) == 11
    assert match_pvr_channel_id(pvr_list, 99.0, "News", guide_label="HD", iptv_client_ids={1}) == 30


def test_memplayer_eligibility_and_callbacks() -> None:
    assert is_autonext_eligible({"chid": "c1", "live_mode": "live", "is_tv": True}) is True
    assert is_autonext_eligible({"chid": "c1", "live_mode": "live", "is_radio": True}) is True
    assert is_autonext_eligible({"chid": "c1", "live_mode": "live", "direct_chain": True}) is True
    assert is_autonext_eligible({"chid": "c1", "live_mode": "live", "is_tv": True, "is_epg": True}) is False
    assert is_autonext_eligible({"chid": "c1", "live_mode": "live", "is_tv": True, "is_rec": True}) is False
    assert is_autonext_eligible({"chid": "c1", "live_mode": "vod", "is_tv": True}) is False
    assert is_autonext_eligible({"chid": "c1", "live_mode": "playlist"}) is False

    ended_events: list[dict] = []
    player = MemPlayer(on_playback_ended=ended_events.append)
    kodi_compat.set_property(PROP_ACTIVE_CHANNEL, "ch1")
    kodi_compat.set_property(PROP_LIVE_MODE, "live")
    kodi_compat.set_property(PROP_LIVE_PROG_START, "1000")
    kodi_compat.set_property(PROP_LIVE_DIRECT_CHAIN, "1")
    player.onAVStarted()
    assert player._ctx["prog_start"] == 1000
    assert player.play_gen == 1

    player.onPlayBackEnded()
    assert len(ended_events) == 1
    assert ended_events[0]["chid"] == "ch1"
    assert kodi_compat.get_property(PROP_ACTIVE_CHANNEL) == ""

    # Manual stop increments play_gen and never fires on_playback_ended
    kodi_compat.set_property(PROP_ACTIVE_CHANNEL, "ch1")
    kodi_compat.set_property(PROP_LIVE_MODE, "live")
    kodi_compat.set_property(PROP_LIVE_DIRECT_CHAIN, "1")
    player.onAVStarted()
    gen_before = player.play_gen
    player.onPlayBackStopped()
    assert player.play_gen > gen_before
    assert len(ended_events) == 1


def test_proxy_upnext_at_param() -> None:
    store = MemStore()
    now = int(time.time())
    progs = [
        _prog(now - 600, 1800, "/media/ep1.mkv", "Ep 1"),
        _prog(now + 1200, 1800, "/media/ep2.mkv", "Ep 2"),
        _prog(now + 3000, 1800, "/media/ep3.mkv", "Ep 3"),
    ]
    store.upsert_channel(ChannelConfig(id="ch1", number=1, name="TestTV"), programmes=progs)
    srv = MemProxyServer(store, host="127.0.0.1", port=0)
    port = srv.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/upnext/ch1?at={now - 600}&max=2", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        assert data["current"]["title"] == "Ep 1"
        assert [p["title"] for p in data["upnext"]] == ["Ep 2", "Ep 3"]
    finally:
        srv.stop()


def test_enable_auto_next_settings_parity() -> None:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "resources", "settings.xml"), "r", encoding="utf-8") as fh:
        xml_txt = fh.read()
    assert 'id="Enable_Auto_Next"' in xml_txt
    assert "set_Enable_Auto_Next" in _WEB_MANAGER_HTML
    assert "Enable_Auto_Next" in _WEB_MANAGER_HTML
    assert any(k == "Enable_Auto_Next" and default is True for k, _t, default in _WEB_SETTINGS_SCHEMA)


def test_proxy_lineup_and_radio_playlist_dispatch(monkeypatch) -> None:
    from resources.lib import playback

    store = MemStore()
    tracks = [
        {
            "duration": 210,
            "title": f"Track {i}",
            "subtitle": f"Artist {i} - Track {i}",
            "plot": "",
            "path": f"smb://server/music/track_{i}.mp3",
            "icon": "",
            "genre": "Reggae",
            "meta": {},
            "flags": 0,
        }
        for i in range(5)
    ]
    store.upsert_channel(
        ChannelConfig(id="ptv_171", number=171, name="Reggae Radio", radio=True),
        lineup_items=tracks,
        programmes=[_prog(int(time.time()) - 300, 10800, tracks[0]["path"], "Reggae Radio")],
    )
    srv = MemProxyServer(store, host="127.0.0.1", port=0)
    port = srv.start()
    try:
        items = playback.fetch_lineup_from_proxy("ptv_171", base_url=f"http://127.0.0.1:{port}", limit=3)
        assert len(items) == 3
        assert items[0]["path"].endswith("track_0.mp3")
    finally:
        srv.stop()

    called: list[str] = []
    monkeypatch.setattr(playback, "play_radio_playlist", lambda chid: called.append(chid))
    playback.handle_plugin_call(["plugin.py", "1", "?mode=radio&name=Reggae%20Radio&chid=ptv_171&channel=ptv_171.pvr"])
    assert called == ["ptv_171"]


def test_peer_status_probe_and_instance_dots() -> None:
    from resources.lib.multiroom import probe_peer_status

    store = MemStore()
    srv = MemProxyServer(store, host="127.0.0.1", port=0)
    port = srv.start()
    try:
        st, _ = probe_peer_status({"url": f"http://127.0.0.1:{port}", "last_seen": int(time.time())})
        assert st == "online"
    finally:
        srv.stop()

    # Previously discovered peer whose socket is now closed -> offline (grey)
    st_off, _ = probe_peer_status({"url": "http://127.0.0.1:59998", "last_seen": int(time.time()) - 120}, timeout_sec=0.3)
    assert st_off == "offline"

    # Configured/missing peer never seen -> error (red)
    st_err, _ = probe_peer_status({"url": "http://127.0.0.1:59998", "last_seen": 0}, timeout_sec=0.3)
    assert st_err == "error"

    assert ".inst-dot.online" in _WEB_MANAGER_HTML
    assert ".inst-dot.offline" in _WEB_MANAGER_HTML
    assert ".inst-dot.error" in _WEB_MANAGER_HTML


def test_epg_non_live_broadcast_vod_and_catchup_days(monkeypatch):
    import gzip
    import types
    from resources.lib import iptv_simple, playback
    from resources.lib.mem_store import ChannelConfig, MemStore, encode_item_token

    store = MemStore()
    store.upsert_channel(ChannelConfig(id="ptv_10", number=10, name="Action", catchup=True))
    m3u_gz, _ = store.get_m3u(base_url="http://127.0.0.1:50001")
    m3u_txt = gzip.decompress(m3u_gz).decode("utf-8")
    assert 'catchup="vod" catchup-days="5"' in m3u_txt
    assert "mode=vod" in m3u_txt and "vid={catchup-id}" in m3u_txt

    desired = iptv_simple._desired_iptv_settings("http://127.0.0.1:50001")
    assert desired["catchupEnabled"] == "true"
    assert desired["catchupPlayEpgAsLive"] == "false"
    assert desired["catchupOnlyOnFinishedProgrammes"] == "false"

    resolved_calls = []
    played = []

    class FakeListItem:
        def __init__(self, label="", path=""):
            self.label = label
            self.path = path
            self.props = {}

        def setProperty(self, k, v):
            self.props[k] = v

        def setArt(self, art):
            self.art = art

    class FakePlayer:
        stopped = False

        def isPlaying(self):
            return not FakePlayer.stopped

        def stop(self):
            FakePlayer.stopped = True

        def play(self, path, li):
            played.append((path, li.label, li.props))

    monkeypatch.setattr(playback, "IN_KODI", True)
    monkeypatch.setattr(playback, "xbmc", types.SimpleNamespace(Player=FakePlayer))
    monkeypatch.setattr(playback, "xbmcgui", types.SimpleNamespace(ListItem=FakeListItem))
    monkeypatch.setattr(
        playback,
        "xbmcplugin",
        types.SimpleNamespace(setResolvedUrl=lambda h, ok, li: resolved_calls.append((h, ok))),
    )
    monkeypatch.setattr(playback, "_check_pin_lock", lambda cid: True)
    monkeypatch.setattr(playback, "get_info_label", lambda k: "Future Ep" if k == "ListItem.Title" else "")

    tok = encode_item_token({"p": "smb://nas/Shows/Ep2.mkv"})
    # Immediate detached launch (delay_sec=0) when handle=-1 or via handle_plugin_call
    orig_launch = playback._launch_vod_detached
    monkeypatch.setattr(playback, "_launch_vod_detached", lambda chid, res, handle=-1: orig_launch(chid, res, handle=handle, delay_sec=0))
    playback.handle_plugin_call(
        ["default.py", "7", f"?mode=vod&chid=ptv_10&vid={tok}&duration=1800.pvr"]
    )
    assert resolved_calls == [(7, False)]
    assert len(played) == 1
    assert played[0][0] == "smb://nas/Shows/Ep2.mkv"
    assert played[0][1] == "Future Ep"
    assert "StartOffset" not in played[0][2]
    assert FakePlayer.stopped is True


def test_wiki_tab_and_api(tmp_path):
    import json
    import socket
    import urllib.error
    import urllib.request
    from resources.lib.mem_store import MemStore
    from resources.lib.proxy import _WEB_MANAGER_HTML, MemProxyServer

    assert 'id="pane-wiki"' in _WEB_MANAGER_HTML
    assert "switchTab('wiki'" in _WEB_MANAGER_HTML
    assert 'id="help-sub-about"' in _WEB_MANAGER_HTML
    assert "switchHelpSub('about'" in _WEB_MANAGER_HTML
    assert "site-footer" in _WEB_MANAGER_HTML
    assert "https://bsky.app/profile/pseudotv.com" in _WEB_MANAGER_HTML
    assert "https://www.youtube.com/@PseudoTVLive" in _WEB_MANAGER_HTML
    assert "https://forum.kodi.tv/showthread.php?tid=355549" in _WEB_MANAGER_HTML
    assert "https://github.com/PseudoTV/PseudoTV_Live/wiki" in _WEB_MANAGER_HTML

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    store = MemStore()
    proxy = MemProxyServer(store, port=port)
    proxy.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base}/api/wiki", timeout=2.0) as resp:
            idx = json.loads(resp.read().decode("utf-8"))
        assert idx["ok"] is True
        assert idx["forum_url"] == "https://forum.kodi.tv/showthread.php?tid=355549"
        slugs = [p["slug"] for p in idx["pages"]]
        assert "Home" in slugs and "Rules" in slugs

        with urllib.request.urlopen(f"{base}/api/wiki?page=Home", timeout=2.0) as resp:
            pg = json.loads(resp.read().decode("utf-8"))
        assert pg["ok"] is True
        assert pg["page"]["slug"] == "Home"
        assert len(pg["content"]) > 50

        try:
            urllib.request.urlopen(f"{base}/api/wiki?page=../../secret", timeout=2.0)
            assert False, "Expected 404 for unknown/traversal slug"
        except urllib.error.HTTPError as err:
            assert err.code == 404
    finally:
        proxy.stop()


def test_meta_quantized_roundtrip_and_format():
    from resources.lib.mem_store import (
        META_SIZE,
        PROG_FMT_VERSION,
        StringTable,
        pack_meta,
        pack_programmes,
        unpack_meta,
        unpack_programmes,
    )

    assert META_SIZE == 24
    assert PROG_FMT_VERSION == 2

    st = StringTable()
    full = {
        "season": 2,
        "episode": 5,
        "episode_xmltv": "1.4.",
        "year": 1999,
        "mpaa": "TV-14",
        "playcount": 0,
        "dateadded": "2024-05-01 10:00:00",
        "studio": "WB",
        "rating": 7.5,
    }
    blob = pack_meta(full, st)
    assert len(blob) == META_SIZE
    assert unpack_meta(blob, st) == full

    # Sentinels: empty, specials (season 0), music block, absent playcount
    assert unpack_meta(pack_meta({}, st), st) == {}
    specials = {"season": 0, "episode": 3}
    assert unpack_meta(pack_meta(specials, st), st) == specials
    music = {"block_tracks": 12}
    assert unpack_meta(pack_meta(music, st), st) == music
    no_pc = {"season": 1, "episode": 1}
    out = unpack_meta(pack_meta(no_pc, st), st)
    assert "playcount" not in out and out == no_pc

    # Full programme blob round-trip
    progs = [
        {
            "start": 1700000000,
            "duration": 1800,
            "title": "Ep1",
            "subtitle": "",
            "plot": "Plot",
            "path": "/media/e1.mkv",
            "icon": "",
            "genre": "Drama",
            "meta": full,
            "flags": 4,
        },
        {
            "start": 1700018000,
            "duration": 600,
            "title": "Music Block",
            "subtitle": "",
            "plot": "",
            "path": "/music/x.mp3",
            "icon": "",
            "genre": "Rock",
            "meta": music,
            "flags": 16,
        },
    ]
    out_progs = unpack_programmes(pack_programmes(progs, st), st)
    assert len(out_progs) == 2
    assert out_progs[0]["meta"] == full
    assert out_progs[0]["title"] == "Ep1"
    assert out_progs[0]["stop"] == 1700000000 + 1800
    assert out_progs[1]["meta"] == music

    # Canonical episode_xmltv must NOT be interned into StringTable
    st_ep = StringTable()
    pack_meta({"season": 3, "episode": 7, "episode_xmltv": "2.6."}, st_ep)
    assert len(st_ep) == 1  # only "" at index 0
    custom_blob = pack_meta({"season": 3, "episode": 7, "episode_xmltv": "custom/ep"}, st_ep)
    assert len(st_ep) == 2
    assert unpack_meta(custom_blob, st_ep)["episode_xmltv"] == "custom/ep"


def test_db_flush_skips_unchanged_string_table_and_snapshots(tmp_path):
    from unittest.mock import patch
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import ChannelConfig, MemStore, StringTable

    db = MemDatabase(str(tmp_path / "test.db"))
    try:
        store = MemStore()
        cfg = ChannelConfig(id="ch1", number=1.0, name="Ch 1")
        store.upsert_channel(
            cfg,
            [{"duration": 60, "title": "Show", "path": "/a.mkv"}],
            [{"start": 1700000000, "duration": 60, "title": "Show", "path": "/a.mkv"}],
        )
        store.add_recording("r1", {"id": "r1", "title": "Rec1", "path": "/r.mkv", "added_at": 1})
        store.add_timer("t1", {"id": "t1", "title": "Tmr1", "start": 1700001000})
        assert db.flush(store) == 1

        # Updating channel config only (no new strings, no rec/timer changes) must skip StringTable.dump
        cfg2 = ChannelConfig(id="ch1", number=1.0, name="Ch 1", favorite=True)
        store.upsert_channel(cfg2)
        with patch.object(StringTable, "dump", side_effect=AssertionError("should not dump unchanged StringTable")):
            assert db.flush(store) == 1

        # Hydrated store preserves recordings, timers, and channel
        store2 = MemStore()
        assert db.hydrate(store2) == 1
        assert store2.get_channel("ch1").favorite is True
        assert len(store2.list_recordings()) == 1
        assert len(store2.list_timers()) == 1
    finally:
        db.close()


def test_chunked_pagination_episode_order_and_cursor(tmp_path):
    from unittest.mock import patch
    from resources.lib.db import MemDatabase
    from resources.lib.kodi_rpc import KodiRPC
    from resources.lib.sources import fetch_source_items

    all_eps = [
        {"title": f"Ep {i}", "showtitle": "Show", "season": 1, "episode": i, "runtime": 1200, "file": f"/tv/s01e{i:02d}.mkv"}
        for i in range(1, 6)
    ]
    seen_calls = []

    def fake_call(method, params):
        seen_calls.append((method, dict(params)))
        lim = params.get("limits") or {"start": 0, "end": 50}
        s, e = lim["start"], lim["end"]
        return {"episodes": all_eps[s:e], "limits": {"start": s, "end": min(e, len(all_eps)), "total": len(all_eps)}}

    db = MemDatabase(str(tmp_path / "cursor.db"))
    try:
        with patch.object(KodiRPC, "call", side_effect=fake_call), patch.object(KodiRPC, "_default_chunk_size", return_value=2):
            # Build 1: limit=3, chunk_size=2 -> 2 RPC calls (0..2, 2..3), default episode sort
            items1 = fetch_source_items("library", ["episodes"], limit=3, channel_id="ch_ep", db=db)
            assert [it["meta"]["episode"] for it in items1] == [1, 2, 3]
            assert seen_calls[0][1]["sort"] == {"method": "episode", "order": "ascending"}
            assert seen_calls[0][1]["limits"] == {"start": 0, "end": 2}
            assert seen_calls[1][1]["limits"] == {"start": 2, "end": 3}

            # Build 2: resumes at offset 3 -> episodes 4, 5 and wraps cursor to 0
            items2 = fetch_source_items("library", ["episodes"], limit=3, channel_id="ch_ep", db=db)
            assert [it["meta"]["episode"] for it in items2] == [4, 5]

            # Build 3: wrapped back to episode 1
            items3 = fetch_source_items("library", ["episodes"], limit=3, channel_id="ch_ep", db=db)
            assert [it["meta"]["episode"] for it in items3] == [1, 2, 3]
    finally:
        db.close()


def test_bfs_directory_walker_handles_nested_plugins_and_loopback():
    from unittest.mock import patch
    from resources.lib.kodi_rpc import KodiRPC
    from resources.lib.sources import fetch_source_items

    tree = {
        "plugin://addon.test/root": [
            {"filetype": "directory", "file": "plugin://addon.test/s1", "label": "Season 1"},
            {"filetype": "directory", "file": "plugin://addon.test/root", "label": "Loop"},
        ],
        "plugin://addon.test/s1": [
            {"filetype": "file", "file": "plugin://addon.test/play/1", "title": "Ep 1", "runtime": 1500},
            {"filetype": "file", "file": "plugin://addon.test/play/2", "title": "Ep 2", "runtime": 1500},
        ],
    }

    def fake_call(method, params):
        if method != "Files.GetDirectory":
            return {}
        d = params["directory"]
        rows = tree.get(d, [])
        lim = params.get("limits") or {"start": 0, "end": 50}
        s, e = lim["start"], lim["end"]
        return {"files": rows[s:e], "limits": {"start": s, "end": min(e, len(rows)), "total": len(rows)}}

    with patch.object(KodiRPC, "call", side_effect=fake_call):
        items = fetch_source_items("plugin", ["plugin://addon.test/root"], limit=10)
        assert [it["title"] for it in items] == ["Ep 1", "Ep 2"]


def test_random_order_and_lean_dynamic_radio_channel(tmp_path):
    from unittest.mock import patch
    from resources.lib.builder import ChannelBuilder
    from resources.lib.db import MemDatabase
    from resources.lib.kodi_rpc import KodiRPC
    from resources.lib.mem_store import ChannelConfig, MemStore
    from resources.lib.sources import fetch_source_items

    seen_sorts = []

    def fake_call(method, params):
        seen_sorts.append(params.get("sort"))
        return {"movies": [{"title": "M1", "runtime": 5400, "file": "/m1.mkv"}], "limits": {"start": 0, "end": 1, "total": 1}}

    with patch.object(KodiRPC, "call", side_effect=fake_call):
        fetch_source_items("library", ["movies"], limit=10, order="random")
        assert seen_sorts[0] == {"method": "random"}

    # Lean dynamic radio channel must NOT fetch/intern track lists at build time
    store = MemStore()
    db = MemDatabase(str(tmp_path / "radio.db"))
    try:
        builder = ChannelBuilder(store, db)
        rcfg = ChannelConfig(
            id="rad1",
            number=90.0,
            name="Rock Radio",
            source_type="library",
            source_paths=["musicdb://genres/1/"],
            logo="http://img/rock.png",
            radio=True,
        )
        store.upsert_channel(rcfg)
        with patch("resources.lib.builder.fetch_source_items", side_effect=AssertionError("radio build must not fetch tracks")):
            assert builder.build_channel(rcfg, force_refresh=True, days=2) is True
        assert store.get_lineup("rad1") == []
        progs = store.get_programmes("rad1")
        assert len(progs) == 16  # 2 days * 8 (3h) blocks
        assert progs[0]["icon"] == "http://img/rock.png"
        assert progs[0]["genre"] == "Music"
    finally:
        db.close()


def test_m3u_catchup_days_and_epg_cell_vod_launch():
    import gzip
    from unittest.mock import patch
    from resources.lib.mem_store import ChannelConfig, MemStore, encode_plot_meta
    from resources.lib.playback import handle_plugin_call

    store = MemStore()
    cfg = ChannelConfig(id="ch_vod", number=2.0, name="Comedy", catchup=True)
    store.upsert_channel(cfg)
    m3u_bytes, _etag = store.get_m3u()
    m3u = gzip.decompress(m3u_bytes).decode("utf-8")
    assert 'catchup="vod" catchup-days="5" catchup-source="plugin://' in m3u
    assert "?mode=live&name=Comedy&chid=ch_vod&channel=ch_vod.pvr" in m3u

    # Clicking a future/past EPG cell with mode=live + ListItem.Plot must launch detached VOD
    plot = encode_plot_meta("Future Show", {"c": "ch_vod", "f": "/tv/future.mkv", "t": "Future Show", "d": 1800})
    launched = []

    def fake_resolve(chid, force_vod_path=None, explicit_seek=None, explicit_title=None):
        if force_vod_path:
            return {"path": force_vod_path, "title": explicit_title, "seek_seconds": 0, "duration": 1800}
        return {"path": "/tv/live_now.mkv", "title": "Live Now", "seek_seconds": 400, "duration": 1800}

    with (
        patch("resources.lib.playback._check_pin_lock", return_value=True),
        patch("resources.lib.playback.get_info_label", return_value=plot),
        patch("resources.lib.playback.resolve_channel_play", side_effect=fake_resolve),
        patch("resources.lib.playback._launch_vod_detached", side_effect=lambda cid, res, handle=-1: launched.append((cid, res))),
    ):
        handle_plugin_call(["plugin://plugin.video.pseudotv.live/", "1", "?mode=live&chid=ch_vod"])
    assert len(launched) == 1
    assert launched[0][0] == "ch_vod"
    assert launched[0][1]["path"] == "/tv/future.mkv"
    assert launched[0][1]["seek_seconds"] == 0


def test_multipath_integration_and_sort_hints():
    from unittest.mock import patch
    from resources.lib.kodi_rpc import KodiRPC
    from resources.lib.sources import fetch_source_items

    seen_sorts = []
    dirs = {
        "videodb://movies/a": [
            {"filetype": "file", "file": "/a1.mkv", "title": "A1", "runtime": 3600},
            {"filetype": "file", "file": "/a2.mkv", "title": "A2", "runtime": 3600},
            {"filetype": "file", "file": "/a3.mkv", "title": "A3", "runtime": 3600},
        ],
        "videodb://movies/b": [
            {"filetype": "file", "file": "/b1.mkv", "title": "B1", "runtime": 3600},
        ],
    }

    def fake_call(method, params):
        if method == "JSONRPC.Introspect":
            return {}
        seen_sorts.append(params.get("sort"))
        if method == "Files.GetDirectory":
            rows = dirs.get(params["directory"], [])
            return {"files": rows, "limits": {"start": 0, "end": len(rows), "total": len(rows)}}
        return {"movies": [{"title": "M", "runtime": 5400, "file": "/m.mkv"}], "limits": {"start": 0, "end": 1, "total": 1}}

    with patch.object(KodiRPC, "call", side_effect=fake_call):
        # Default multi-path interleave: A1, B1, A2, A3
        inter = fetch_source_items("library", ["videodb://movies/a", "videodb://movies/b"], limit=10)
        assert [i["title"] for i in inter] == ["A1", "B1", "A2", "A3"]

        # Balanced: caps each path to min_len=1 -> A1, B1
        bal = fetch_source_items("library", ["videodb://movies/a", "videodb://movies/b"], limit=10, rules={"path_mode": "balanced"})
        assert [i["title"] for i in bal] == ["A1", "B1"]

        # Interleave with repeat_short: A1, B1, A2, B1, A3, B1
        rep = fetch_source_items("library", ["videodb://movies/a", "videodb://movies/b"], limit=10, rules={"path_repeat": True})
        assert [i["title"] for i in rep] == ["A1", "B1", "A2", "B1", "A3", "B1"]

        # Server-side sort hint for recent_first
        seen_sorts.clear()
        fetch_source_items("library", ["movies"], limit=5, order="recent_first")
        assert seen_sorts[0] == {"method": "dateadded", "order": "descending"}


def test_grid_gap_filler_packing():
    from resources.lib.constants import FILLER_COMMERCIAL
    from resources.lib.fillers import FillerPool
    from resources.lib.scheduler import build_schedule

    pool = FillerPool()
    pool.add_items(
        FILLER_COMMERCIAL,
        [
            {"title": "Ad 60", "path": "/ad60.mp4", "duration": 60, "flags": 8},
            {"title": "Ad 30", "path": "/ad30.mp4", "duration": 30, "flags": 8},
        ],
        persist=False,
    )
    # 25-min show (1500s) on a 30-min grid (1800s) leaves 300s gap -> packs multiple real ads
    sched = build_schedule(
        [{"title": "Show", "path": "/s.mkv", "duration": 1500, "flags": 4}],
        start_ts=1700002800,  # aligned to 30-min boundary
        days=1,
        filler_pool=pool,
        grid_align_min=30,
    )
    first_block = []
    for s in sched:
        if s["title"] == "Show" and first_block:
            break
        first_block.append(s)
    # Show + at least 2 real-duration commercials, ending on 30-min boundary (1700002800 + 1800)
    assert len(first_block) >= 3
    assert (first_block[-1]["start"] + first_block[-1]["duration"]) % 1800 == 0


def test_random_chunk_dedup_and_force_random_fetch():
    from unittest.mock import patch
    from resources.lib.kodi_rpc import KodiRPC
    from resources.lib.sources import fetch_source_items

    # Simulate two random chunks returning overlapping file '/m1.mkv'
    calls = []

    def fake_call(method, params):
        calls.append(params.get("sort"))
        lim = params.get("limits") or {"start": 0, "end": 2}
        if lim["start"] == 0:
            return {"movies": [{"title": "M1", "file": "/m1.mkv", "runtime": 3600}, {"title": "M2", "file": "/m2.mkv", "runtime": 3600}], "limits": {"start": 0, "end": 2, "total": 4}}
        return {"movies": [{"title": "M1", "file": "/m1.mkv", "runtime": 3600}, {"title": "M3", "file": "/m3.mkv", "runtime": 3600}], "limits": {"start": 2, "end": 4, "total": 4}}

    with (
        patch.object(KodiRPC, "call", side_effect=fake_call),
        patch.object(KodiRPC, "_default_chunk_size", return_value=2),
        patch("resources.lib.sources.get_setting_int", return_value=2),
        patch("resources.lib.sources.get_setting_bool", side_effect=lambda k, d=False: k == "Enable_Even_Force_Random"),
    ):
        items = fetch_source_items("library", ["movies"], limit=3)
        assert calls[0] == {"method": "random"}
        assert [i["path"] for i in items] == ["/m1.mkv", "/m2.mkv", "/m3.mkv"]


def test_ai_artwork_prompt_uses_channel_meta_and_style_placeholders(tmp_path):
    import base64
    from unittest.mock import patch
    from resources.lib.intergration import generate_channel_artwork

    captured = []

    def fake_or(endpoint, payload=None, timeout=30.0):
        captured.append(payload["messages"][0]["content"])
        b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
        return {"choices": [{"message": {"images": [{"image_url": {"url": f"data:image/png;base64,{b64}"}}]}}]}

    with (
        patch("resources.lib.intergration.is_ai_artwork_enabled", return_value=True),
        patch("resources.lib.intergration.get_addon_data_dir", return_value=str(tmp_path)),
        patch(
            "resources.lib.intergration.get_setting",
            side_effect=lambda k, d="": "retro neon {genre} {order} {theme}" if k == "Generative_Image_Style" else d,
        ),
        patch("resources.lib.intergration._or_request", side_effect=fake_or),
    ):
        out = generate_channel_artwork(
            "Sci-Fi Night",
            art_type="clearlogo",
            channel_meta={"genre": "Sci-Fi", "order": "random", "theme": "cyberpunk", "type": "TV"},
        )
    assert out and out.startswith(b"\x89PNG")
    assert len(captured) == 1
    assert "Sci-Fi Night" in captured[0]
    assert "which airs Sci-Fi programmes" in captured[0]
    assert "in random order" in captured[0]
    assert "Style: retro neon Sci-Fi random cyberpunk." in captured[0]


def test_ai_channel_prompt_includes_kodi_library_summary():
    from unittest.mock import patch
    from resources.lib import intergration
    from resources.lib.kodi_rpc import KodiRPC

    intergration._LIB_SUMMARY_CACHE = None
    captured_msgs = []

    def fake_rpc(method, params=None):
        if method == "VideoLibrary.GetGenres" and (params or {}).get("type") == "movie":
            return {"genres": [{"title": "Sci-Fi"}, {"title": "Comedy"}]}
        if method == "VideoLibrary.GetGenres" and (params or {}).get("type") == "tvshow":
            return {"genres": [{"title": "Drama"}]}
        if method == "AudioLibrary.GetGenres":
            return {"genres": [{"title": "Rock"}]}
        if method == "VideoLibrary.GetTVShows":
            return {"tvshows": [{"title": "The X-Files"}]}
        if method == "VideoLibrary.GetMovies":
            return {"movies": [{"title": "Alien", "year": 1979}]}
        return {}

    def fake_or(endpoint, payload=None, timeout=20.0):
        captured_msgs.append(payload["messages"])
        return {"choices": [{"message": {"content": '{"name":"Sci-Fi Hub","groups":["Movies"],"source_type":"library","source_paths":["movies"],"rules":{"include_genres":["Sci-Fi"]}}'}}]}

    with (
        patch.object(KodiRPC, "call", side_effect=fake_rpc),
        patch("resources.lib.intergration.is_ai_enabled", return_value=True),
        patch("resources.lib.intergration._or_request", side_effect=fake_or),
    ):
        spec = intergration.generate_channel_from_prompt("Create a sci-fi channel")
    assert spec and spec["name"] == "Sci-Fi Hub"
    user_content = captured_msgs[0][1]["content"]
    assert "The X-Files" in user_content
    assert "Alien (1979)" in user_content
    assert "Sci-Fi" in user_content


def test_mdblist_url_parsing_normalization_and_library_match():
    import io
    import json
    from unittest.mock import patch
    from resources.lib.kodi_rpc import KodiRPC
    from resources.lib.mdblist import _MEM_CACHE, parse_mdblist_url
    from resources.lib.sources import fetch_source_items

    assert parse_mdblist_url("https://mdblist.com/lists/alice/top-scifi") == "https://mdblist.com/lists/alice/top-scifi/json"
    assert parse_mdblist_url("mdblist://alice/top-scifi") == "https://mdblist.com/lists/alice/top-scifi/json"
    assert parse_mdblist_url("mdblist://list/12345", api_key="secret") == "https://api.mdblist.com/lists/12345/items?apikey=secret"

    _MEM_CACHE.clear()
    mdb_payload = json.dumps([
        {"title": "Alien", "release_year": 1979, "imdb_id": "tt0078748", "mediatype": "movie"},
        {"title": "Missing Film", "release_year": 2099, "imdb_id": "tt9999999", "mediatype": "movie"},
    ]).encode("utf-8")

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    def fake_rpc(method, params=None):
        if method == "VideoLibrary.GetMovies":
            return {"movies": [{"title": "Alien", "year": 1979, "runtime": 7020, "file": "/movies/alien.mkv", "uniqueid": {"imdb": "tt0078748"}}], "limits": {"start": 0, "end": 1, "total": 1}}
        if method == "VideoLibrary.GetTVShows":
            return {"tvshows": [], "limits": {"start": 0, "end": 0, "total": 0}}
        return {}

    with (
        patch("urllib.request.urlopen", return_value=FakeResp(mdb_payload)),
        patch.object(KodiRPC, "call", side_effect=fake_rpc),
    ):
        items = fetch_source_items("trakt", ["https://mdblist.com/lists/alice/top-scifi"], limit=20)
    assert len(items) == 1
    assert items[0]["path"] == "/movies/alien.mkv"


def test_mdblist_search_trending_and_user_lists_origin():
    from unittest.mock import patch
    from resources.lib import mdblist

    mdblist._MEM_CACHE.clear()
    sample_rows = [
        {"id": 99, "name": "Top 90s", "user_name": "bob", "slug": "top-90s", "items": 50, "likes": 12},
    ]
    with patch("resources.lib.mdblist._mdblist_api_get", return_value=sample_rows):
        res_search = mdblist.search_mdblist_lists("90s", api_key="k1")
        res_top = mdblist.fetch_mdblist_trending_lists(api_key="k1")
        res_user = mdblist.fetch_mdblist_user_lists(api_key="k1")
    for lst in (res_search, res_top, res_user):
        assert len(lst) == 1
        assert lst[0]["source"] == "mdblist"
        assert lst[0]["path"] == "mdblist://lists/bob/top-90s"
        assert lst[0]["item_count"] == 50


def test_ask_your_library_mood_decade_and_family_filtering():
    from resources.lib.trakt import recommend_from_prompt

    movies = [
        {"title": "Funny 90s Family", "year": 1994, "genre": ["Comedy", "Family"], "mpaa": "PG", "runtime": 5400, "rating": 7.5, "playcount": 0, "file": "/m1.mkv"},
        {"title": "Dark R Thriller", "year": 1996, "genre": ["Thriller"], "mpaa": "R", "runtime": 7200, "rating": 8.5, "playcount": 0, "file": "/m2.mkv"},
        {"title": "Modern Space", "year": 2022, "genre": ["Sci-Fi"], "mpaa": "PG-13", "runtime": 6000, "rating": 8.0, "playcount": 0, "file": "/m3.mkv"},
    ]
    res = recommend_from_prompt("funny 90s family movies under 100 min", kodi_movies=movies, kodi_shows=[])
    titles = [p["title"] for p in res["picks"]]
    assert titles == ["Funny 90s Family"]
    assert res["suggested_channel"]["rules"]["year_min"] == 1990
    assert res["suggested_channel"]["rules"]["rating_max"] in ("PG", "PG-13")
    assert res["suggested_channel"]["rules"]["max_duration"] == 6000

    # Verify match_trakt_items_to_kodi reports missing titles alongside matched items
    from resources.lib.trakt import match_trakt_items_to_kodi
    matched, stats = match_trakt_items_to_kodi(
        [{"type": "movie", "title": "Not In Library", "year": 2025, "ids": {"imdb": "tt0000000"}}],
        kodi_movies=[],
        kodi_shows=[],
    )
    assert matched == []
    assert stats["missing"] == ["Not In Library (2025)"]


def test_ai_builder_90s_apostrophe_era_and_episode_firstaired_year():
    from resources.lib.intergration import generate_channel_locally
    from resources.lib.rules import apply_rules
    from resources.lib.sources import normalize_kodi_item

    spec = generate_channel_locally("90's scifi tv shows")
    assert spec["rules"]["year_min"] == 1990
    assert spec["rules"]["year_max"] == 1999
    assert "Sci-Fi" in spec["rules"]["include_genres"]

    ep94 = normalize_kodi_item({"title": "Pilot", "showtitle": "Babylon 5", "season": 1, "episode": 1, "firstaired": "1994-01-26", "runtime": 2600, "genre": ["Sci-Fi"], "file": "/tv/b5.mkv"})
    ep22 = normalize_kodi_item({"title": "Ep", "showtitle": "Modern Show", "season": 1, "episode": 1, "firstaired": "2022-05-01", "runtime": 2600, "genre": ["Sci-Fi"], "file": "/tv/mod.mkv"})
    filtered = apply_rules([ep94, ep22], spec["rules"])
    assert [i["title"] for i in filtered] == ["Babylon 5"]


def test_scheduler_daypart_filters_by_local_hour():
    import datetime
    from resources.lib.scheduler import build_schedule

    lineup = [
        {"title": "Family Show", "path": "/fam.mkv", "duration": 1800, "meta": {"mpaa": "G"}, "flags": 4},
        {"title": "R Movie", "path": "/rmov.mkv", "duration": 1800, "meta": {"mpaa": "R"}, "flags": 4},
    ]
    # Anchor at 12:00 local time -> day_family must pick only Family Show during 06:00-20:00
    noon = int(datetime.datetime(2026, 6, 15, 12, 0, 0).timestamp())
    sched = build_schedule(lineup, start_ts=noon, days=1, rules={"daypart": "day_family"})
    day_titles = {s["title"] for s in sched if 6 <= datetime.datetime.fromtimestamp(s["start"]).hour < 20}
    assert day_titles == {"Family Show"}


def test_recommend_from_prompt_free_similar_lists_for_unowned_seed():
    from unittest.mock import patch
    from resources.lib.trakt import recommend_from_prompt

    owned_shows = [
        {"title": "Farscape", "year": 1999, "genre": ["Sci-Fi", "Adventure"], "studio": ["Syfy"], "rating": 8.4, "playcount": 0, "file": "/tv/farscape/"},
        {"title": "Friends", "year": 1994, "genre": ["Comedy"], "studio": ["NBC"], "rating": 8.5, "playcount": 0, "file": "/tv/friends/"},
    ]
    fake_seed = {"title": "Babylon 5", "genres": ["sci-fi", "adventure"], "studio": "pten", "year": 1994, "imdb": "tt0105946"}
    fake_mdb = [{"source": "mdblist", "name": "90s Sci-Fi", "path": "mdblist://lists/alice/90s-scifi"}]
    with (
        patch("resources.lib.trakt._fetch_free_seed_context", return_value=fake_seed),
        patch("resources.lib.trakt.get_trakt_client_id", return_value=""),
        patch("resources.lib.mdblist.search_mdblist_lists", return_value=fake_mdb),
    ):
        res = recommend_from_prompt("shows like Babylon 5", kodi_movies=[], kodi_shows=owned_shows)
    assert res["picks"][0]["title"] == "Farscape"
    assert res["similar_lists"] == fake_mdb


def test_recommend_90s_scifi_matches_movies_and_shows():
    from resources.lib.trakt import recommend_from_prompt

    movies = [
        {"title": "The Matrix", "year": 1999, "genre": ["Sci-Fi", "Action"], "runtime": 8160, "rating": 8.7, "playcount": 0, "file": "/m/matrix.mkv"},
        {"title": "Dune", "year": 2021, "genre": ["Sci-Fi"], "runtime": 9300, "rating": 8.0, "playcount": 0, "file": "/m/dune.mkv"},
    ]
    shows = [
        {"title": "Babylon 5", "year": 1994, "genre": ["Sci-Fi", "Drama"], "rating": 8.4, "episode": 110, "playcount": 0, "file": "/tv/b5/"},
    ]
    res = recommend_from_prompt("90's scifi", kodi_movies=movies, kodi_shows=shows)
    assert {p["title"] for p in res["picks"]} == {"The Matrix", "Babylon 5"}
    b5 = next(p for p in res["picks"] if p["title"] == "Babylon 5")
    assert b5["episodes"] == 110
    assert b5["duration_min"] == 110 * 42
    assert res["total_duration_min"] == 136 + 110 * 42


def test_ai_channel_builder_star_trek_chronological_episode_order():
    from resources.lib.intergration import generate_channel_locally

    spec = generate_channel_locally("Star Trek in chronological episode order")
    assert spec is not None
    assert spec["rules"]["keyword_include"] == "Star Trek"
    assert spec["rules"]["order"] == "episode"
    assert spec["rules"]["exclude_specials"] is True
    assert any("tvshow" in p and "Star+Trek" in p or "Star%20Trek" in p for p in spec["source_paths"])


def test_ai_ordered_items_match_kodi_preserve_default_order_and_track_missing():
    from resources.lib.trakt import match_trakt_items_to_kodi

    movies = [
        {"movieid": 10, "title": "Star Trek: First Contact", "year": 1996, "runtime": 6660, "uniqueid": {"imdb": "tt0117731"}, "file": "/m/fc.mkv"},
    ]
    shows = [
        {"tvshowid": 5, "title": "Star Trek: Enterprise", "year": 2001, "uniqueid": {"tvdb": "73893"}},
    ]
    ep_map = {
        5: [
            {"episodeid": 101, "title": "Broken Bow", "season": 1, "episode": 1, "runtime": 5400, "showtitle": "Star Trek: Enterprise", "file": "/tv/ent/s01e01.mkv"},
        ]
    }
    ai_items = [
        {"type": "episode", "title": "Star Trek: Enterprise", "season": 1, "episode": 1, "ids": {"tvdb": "73893"}},
        {"type": "episode", "title": "Star Trek: Discovery", "season": 1, "episode": 1, "ids": {"tvdb": "328711"}},
        {"type": "movie", "title": "Star Trek: First Contact", "year": 1996, "ids": {"imdb": "tt0117731"}},
    ]
    matched, stats = match_trakt_items_to_kodi(
        ai_items, kodi_movies=movies, kodi_shows=shows, fetch_episodes_fn=lambda sid: ep_map.get(sid, [])
    )
    assert [m["path"] for m in matched] == ["/tv/ent/s01e01.mkv", "/m/fc.mkv"]
    assert stats["matched"] == 2
    assert stats["total"] == 3
    assert stats["missing"] == ["Star Trek: Discovery S01E01"]


def test_ai_channel_returns_actionable_error_without_key():
    from unittest.mock import patch
    from resources.lib import intergration

    with patch("resources.lib.intergration.is_ai_enabled", return_value=False):
        with patch("resources.lib.intergration.get_setting_bool", return_value=False):
            res = intergration.generate_channel_from_prompt("Star Trek")
            assert "disabled" in res["error"].lower()
            assert "Settings" in res["error"]
        with patch("resources.lib.intergration.get_setting_bool", return_value=True):
            res2 = intergration.generate_channel_from_prompt("Star Trek")
            assert "api key" in res2["error"].lower()
            assert "Smart Picks" in res2["error"]


def test_filler_pool_matches_channel_genre_studio_rating_and_codec(tmp_path):
    from resources.lib.fillers import FillerPool, _scan_filler_dir
    from resources.lib.constants import FILLER_BUMPER, FILLER_RATING

    hbo_dir = tmp_path / "HBO"
    comedy_dir = tmp_path / "Comedy"
    kodi22_dir = tmp_path / "22"
    dts_dir = tmp_path / "DTS"
    hbo_dir.mkdir()
    comedy_dir.mkdir()
    kodi22_dir.mkdir()
    dts_dir.mkdir()
    (tmp_path / "root_bumper.mp4").write_bytes(b"")
    (hbo_dir / "hbo_ident.mp4").write_bytes(b"")
    (comedy_dir / "laugh_break.mp4").write_bytes(b"")
    (kodi22_dir / "kodi_22.mp4").write_bytes(b"")
    (dts_dir / "dts_sound.mp4").write_bytes(b"")

    pool = FillerPool()
    pool.add_items(FILLER_BUMPER, _scan_filler_dir(str(tmp_path), 15), persist=False)
    pool.add_items(
        FILLER_RATING,
        [
            {"title": "dts_audio", "path": str(dts_dir / "dts_sound.mp4"), "duration": 10, "tags": ["dts"]},
            {"title": "ddp_audio", "path": "/r/dd+.mp4", "duration": 10, "tags": ["dd+"]},
            {"title": "pg13_card", "path": "/r/pg13.mp4", "duration": 10, "tags": ["pg-13"]},
            {"title": "tv14_card", "path": "/r/tv14.mp4", "duration": 10, "tags": ["tv-14"]},
        ],
        persist=False,
    )
    assert pool.pick(FILLER_BUMPER, channel_name="HBO")["path"].endswith("hbo_ident.mp4")
    assert pool.pick(FILLER_BUMPER, genre="Comedy")["path"].endswith("laugh_break.mp4")
    assert pool.pick(FILLER_BUMPER, channel_name="Unmatched Channel")["path"].endswith("kodi_22.mp4")
    root_only_pool = FillerPool()
    root_only_pool.add_items(
        FILLER_BUMPER,
        [
            {"title": "hbo", "path": str(hbo_dir / "hbo_ident.mp4"), "tags": ["HBO"], "is_root": False},
            {"title": "root_b", "path": str(tmp_path / "root_bumper.mp4"), "tags": [], "is_root": True},
        ],
        persist=False,
    )
    assert root_only_pool.pick(FILLER_BUMPER, channel_name="Unmatched Channel")["path"].endswith("root_bumper.mp4")
    assert pool.pick(FILLER_RATING, mpaa="Rated PG-13")["path"] == "/r/pg13.mp4"
    assert pool.pick(FILLER_RATING, mpaa="US:TV-14")["path"] == "/r/tv14.mp4"
    assert pool.pick(FILLER_RATING, codec="dts")["path"].endswith("dts_sound.mp4")
    assert pool.pick(FILLER_RATING, codecs=["eac3"])["path"] == "/r/dd+.mp4"


def test_overlay_scale_pos_keeps_bug_and_onnext_visible_on_pal_720x576():
    from resources.lib.overlay import _scale_pos

    bx, by = _scale_pos(1720, 930, 64, 51, 720, 576)
    assert 0 <= bx <= 720 - 64
    assert 0 <= by <= 576 - 51
    nx, ny = _scale_pos(72, 864, 280, 67, 720, 576)
    assert 0 <= nx <= 720 - 280
    assert 0 <= ny <= 576 - 67
