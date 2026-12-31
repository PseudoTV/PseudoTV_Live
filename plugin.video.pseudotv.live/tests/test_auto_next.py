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
    # When PVR channel numbers shift, prefer exact channel name match over wrong-name number match
    shifted = [
        {"channelid": 1128, "channelnumber": 6, "subchannelnumber": 0, "channel": "80's", "clientid": 1},
        {"channelid": 1129, "channelnumber": 7, "subchannelnumber": 0, "channel": "90's", "clientid": 1},
    ]
    assert match_pvr_channel_id(shifted, 7.0, "80's", iptv_client_ids={1}) == 1128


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

    # Stale live EPG cell (s <= now < e) must NOT hijack into explicit_seek=0 VOD
    now_ep = int(time.time())
    live_plot = encode_plot_meta(
        "A-Team", {"c": "ch_vod", "f": "/tv/ateam.mkv", "t": "A-Team", "d": 5400, "s": now_ep - 4800, "e": now_ep + 600}
    )
    launched.clear()
    with (
        patch("resources.lib.playback._check_pin_lock", return_value=True),
        patch("resources.lib.playback.get_info_label", return_value=live_plot),
        patch("resources.lib.playback.resolve_channel_play", side_effect=fake_resolve),
        patch("resources.lib.playback._launch_vod_detached", side_effect=lambda cid, res, handle=-1: launched.append((cid, res))),
    ):
        handle_plugin_call(["plugin://plugin.video.pseudotv.live/", "1", "?mode=live&chid=ch_vod"])
    assert launched == []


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
    assert "keyword_include" not in spec["rules"]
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

    from resources.lib.fillers import FILLER_CODEC, FILLER_KODI_BUMPER

    pool = FillerPool()
    scanned = _scan_filler_dir(str(tmp_path), 15)
    pool.add_items(FILLER_BUMPER, scanned, persist=False)
    pool.add_items(FILLER_KODI_BUMPER, scanned, persist=False)
    pool.add_items(
        FILLER_RATING,
        [
            {"title": "pg13_card", "path": "/r/pg13.mp4", "duration": 10, "tags": ["pg-13"]},
            {"title": "tv14_card", "path": "/r/tv14.mp4", "duration": 10, "tags": ["tv-14"]},
        ],
        persist=False,
    )
    pool.add_items(
        FILLER_CODEC,
        [
            {"title": "dts_audio", "path": str(dts_dir / "dts_sound.mp4"), "duration": 10, "tags": ["dts"]},
            {"title": "ddp_audio", "path": "/r/dd+.mp4", "duration": 10, "tags": ["dd+"]},
        ],
        persist=False,
    )
    assert pool.pick(FILLER_BUMPER, channel_name="HBO")["path"].endswith("hbo_ident.mp4")
    assert pool.pick(FILLER_BUMPER, channel_name="Comedy")["path"].endswith("laugh_break.mp4")
    assert pool.pick(FILLER_BUMPER, genre="Comedy", root_chance=0) is None
    assert pool.pick(FILLER_BUMPER, channel_name="Unmatched Channel")["path"].endswith("root_bumper.mp4")
    assert pool.pick(FILLER_KODI_BUMPER, channel_name="Unmatched Channel")["path"].endswith("kodi_22.mp4")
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
    assert pool.pick(FILLER_RATING, codec="dts", root_chance=0) is None
    assert pool.pick(FILLER_CODEC, codec="dts")["path"].endswith("dts_sound.mp4")
    assert pool.pick(FILLER_CODEC, codecs=["eac3"])["path"] == "/r/dd+.mp4"


def test_overlay_scale_pos_keeps_bug_and_onnext_visible_on_pal_720x576():
    from resources.lib.overlay import _scale_pos

    bx, by = _scale_pos(1720, 930, 64, 51, 720, 576)
    assert 0 <= bx <= 720 - 64
    assert 0 <= by <= 576 - 51
    nx, ny = _scale_pos(72, 864, 280, 67, 720, 576)
    assert 0 <= nx <= 720 - 280
    assert 0 <= ny <= 576 - 67


def test_pvr_ready_toast_held_until_pvr_loads_channels(tmp_path):
    from unittest.mock import patch
    from resources.lib.mem_store import ChannelConfig
    from resources.lib.services import MemService

    svc = MemService(db_path=str(tmp_path / "test.db"), proxy_port=0)
    svc.store.upsert_channel(ChannelConfig(id="c1", number=1, name="Ch 1", source_type="library", source_paths=["movies"]))
    svc.store.upsert_channel(ChannelConfig(id="c2", number=2, name="Ch 2", source_type="library", source_paths=["movies"]))

    notified = []
    with (
        patch("resources.lib.services.IN_KODI", True),
        patch("resources.lib.services.notify", side_effect=lambda h, m: notified.append(m)),
        patch.object(svc.pvr_monitor, "get_kodi_pvr_state", return_value={"has_tv": False, "kodi_channels": 0}),
    ):
        assert svc._maybe_notify_pvr_ready() is False
        assert notified == []

    with (
        patch("resources.lib.services.IN_KODI", True),
        patch("resources.lib.services.notify", side_effect=lambda h, m: notified.append(m)),
        patch.object(svc.pvr_monitor, "get_kodi_pvr_state", return_value={"has_tv": True, "kodi_channels": 2}),
    ):
        assert svc._maybe_notify_pvr_ready() is True
        assert notified == ["Ready — 2 channels online in PVR"]


def test_fetch_source_items_xsp_overrides_sort_with_playback_order():
    from unittest.mock import patch
    from resources.lib import sources

    captured_sorts = []

    def fake_fetch_xsp_parsed(spec, limit, channel_id="", db=None, source_key=""):
        captured_sorts.append(spec.get("sort"))
        return [{"title": "Movie A", "file": "a.mkv", "duration": 6000}]

    xsp_url = 'videodb://movies/genres/?xsp=%7B%22type%22%3A%22movies%22%2C%22order%22%3A%7B%22method%22%3A%22sorttitle%22%7D%7D'
    with patch("resources.lib.sources._fetch_xsp_parsed", side_effect=fake_fetch_xsp_parsed):
        sources.fetch_source_items("library", [xsp_url], limit=40, order="random", rules={"order": "random"})
        sources.fetch_source_items("library", [xsp_url], limit=40, order="recent_first", rules={"order": "recent_first"})
        sources.fetch_source_items("library", [xsp_url], limit=40, order="default", rules={"order": "default"})

    assert captured_sorts == [
        {"method": "random"},
        {"method": "dateadded", "order": "descending"},
        {"method": "sorttitle"},
    ]


def test_kodi_rpc_get_resource_addons_filters_images_and_videos():
    from unittest.mock import patch
    from resources.lib.kodi_rpc import KodiRPC

    def fake_call(method, params=None):
        assert method == "Addons.GetAddons"
        t = (params or {}).get("type")
        if t == "kodi.resource.images":
            return {"addons": [{"addonid": "resource.images.logos.white", "name": "White Logos", "summary": "Logos"}]}
        if t is None:
            return {"addons": [{"addonid": "resource.videos.bumpers.kodi", "name": "Kodi Bumpers", "summary": "Bumpers"}]}
        return {"addons": []}

    with patch.object(KodiRPC, "call", side_effect=fake_call):
        imgs = KodiRPC.get_resource_addons("images")
        vids = KodiRPC.get_resource_addons("videos")

    assert [a["id"] for a in imgs] == ["resource.images.logos.white"]
    assert [a["id"] for a in vids] == ["resource.videos.bumpers.kodi"]


def test_kodi_rpc_get_resource_addons_classifies_video_packs_even_if_tagged_as_images():
    from unittest.mock import patch
    from resources.lib.kodi_rpc import KodiRPC

    def fake_call(method, params=None):
        t = (params or {}).get("type")
        if t == "kodi.resource.images" or t is None:
            return {
                "addons": [
                    {"addonid": "resource.images.pseudotv.logos", "name": "Logos", "summary": "", "enabled": True},
                    {"addonid": "resource.videos.bumpers.kodi", "name": "Kodi Bumpers", "summary": "", "enabled": True},
                ]
            }
        return {"addons": []}

    with patch.object(KodiRPC, "call", side_effect=fake_call):
        imgs = KodiRPC.get_resource_addons("images")
        vids = KodiRPC.get_resource_addons("videos")

    assert [a["id"] for a in imgs] == ["resource.images.pseudotv.logos"]
    assert [a["id"] for a in vids] == ["resource.videos.bumpers.kodi"]


def test_maybe_prompt_replay_triggers_overlay_and_seeks_zero():
    from unittest.mock import MagicMock, patch
    from resources.lib import overlay

    player = overlay.MemPlayer()
    player._last_file = "movie.mkv"
    player._ctx = {"chid": "ptv_1"}
    player.getTotalTime = MagicMock(return_value=1000.0)
    player.isPlayingVideo = MagicMock(return_value=True)
    player.getPlayingFile = MagicMock(return_value="movie.mkv")
    player.seekTime = MagicMock()

    class _SyncThread:
        def __init__(self, target=None, daemon=None):
            self._t = target
        def start(self):
            self._t()

    fake_xbmc = MagicMock()
    fake_xbmc.getCondVisibility.side_effect = lambda cond: "fullscreenvideo" in str(cond)
    with (
        patch.object(overlay, "IN_KODI", True),
        patch.object(overlay, "xbmc", fake_xbmc),
        patch.object(overlay, "xbmcgui", MagicMock()),
        patch.object(overlay, "get_info_label", return_value="Sample Movie"),
        patch.object(overlay, "_show_replay_overlay", return_value=True) as mock_ov,
        patch("time.sleep"),
        patch("threading.Thread", _SyncThread),
    ):
        player._maybe_prompt_replay("Movies", target_sec=900.0, restart_pct=85, live_mode="live")

    mock_ov.assert_called_once()
    assert mock_ov.call_args[0][2] >= 15
    played_url = fake_xbmc.Player.return_value.play.call_args[0][0]
    assert "mode=vod" in played_url and "chid=ptv_1" in played_url and "vid=movie.mkv" in played_url


def test_apply_rules_all_playback_sort_orders():
    from resources.lib.rules import apply_rules

    items = [
        {"title": "Show B", "path": "b1.mkv", "duration": 1800, "meta": {"season": 1, "episode": 2, "year": 2020, "playcount": 1, "dateadded": "2024-01-01"}},
        {"title": "Show A", "path": "a2.mkv", "duration": 900, "meta": {"season": 1, "episode": 2, "year": 2022, "playcount": 0, "dateadded": "2024-03-01"}},
        {"title": "Show A", "path": "a1.mkv", "duration": 2700, "meta": {"season": 1, "episode": 1, "year": 2019, "playcount": 1, "dateadded": "2024-02-01"}},
    ]

    assert [i["path"] for i in apply_rules(items, {"order": "default"})] == ["b1.mkv", "a2.mkv", "a1.mkv"]
    assert [i["path"] for i in apply_rules(items, {"order": "episode"})] == ["a1.mkv", "a2.mkv", "b1.mkv"]
    assert [i["path"] for i in apply_rules(items, {"order": "year"})] == ["a1.mkv", "b1.mkv", "a2.mkv"]
    assert [i["path"] for i in apply_rules(items, {"order": "duration"})] == ["a2.mkv", "b1.mkv", "a1.mkv"]
    assert [i["path"] for i in apply_rules(items, {"order": "recent_first"})] == ["a2.mkv", "a1.mkv", "b1.mkv"]
    assert [i["path"] for i in apply_rules(items, {"order": "unwatched_first"})] == ["a2.mkv", "a1.mkv", "b1.mkv"]
    assert [i["path"] for i in apply_rules(items, {"order": "interleave", "interleave_count": 1})] == ["a1.mkv", "b1.mkv", "a2.mkv"]
    assert [i["path"] for i in apply_rules(items, {"order": "random", "seed": 42})] != ["b1.mkv", "a2.mkv", "a1.mkv"]


def test_fetch_source_items_xsp_prefers_rpc_sort_over_walk_directory():
    from unittest.mock import patch
    from resources.lib import sources

    xsp_url = 'videodb://movies/genres/?xsp=%7B%22type%22%3A%22movies%22%2C%22order%22%3A%7B%22method%22%3A%22sorttitle%22%7D%7D'
    with (
        patch("resources.lib.sources._fetch_xsp_parsed", return_value=[{"title": "Sorted", "path": "s.mkv", "duration": 6000}]) as mock_xsp,
        patch("resources.lib.sources._walk_directory", return_value=[{"title": "Walked", "path": "w.mkv", "duration": 6000}]) as mock_walk,
    ):
        res = sources.fetch_source_items("library", [xsp_url], limit=40, order="year", rules={"order": "year"})

    assert [i["path"] for i in res] == ["s.mkv"]
    mock_xsp.assert_called_once()
    mock_walk.assert_not_called()


def test_fetch_source_items_trakt_and_ai_honor_playback_order_before_slice():
    from unittest.mock import patch
    from resources.lib import sources

    matched = [
        {"title": "Show B", "path": "b1.mkv", "duration": 1800, "meta": {"season": 1, "episode": 2, "year": 2020}},
        {"title": "Show A", "path": "a2.mkv", "duration": 900, "meta": {"season": 1, "episode": 2, "year": 2022}},
        {"title": "Show A", "path": "a1.mkv", "duration": 2700, "meta": {"season": 1, "episode": 1, "year": 2019}},
    ]
    with (
        patch("resources.lib.trakt.fetch_trakt_public_list", return_value=[{}]),
        patch("resources.lib.trakt.match_trakt_items_to_kodi", return_value=(matched, {})),
    ):
        trakt_res = sources.fetch_source_items("trakt", ["trakt://trending/shows"], limit=2, order="year", rules={"order": "year"})
        ai_res = sources.fetch_source_items("ai", [], limit=2, order="duration", rules={"order": "duration", "ai_items": [{"title": "x"}]})

    assert [i["path"] for i in trakt_res] == ["a1.mkv", "b1.mkv"]
    assert [i["path"] for i in ai_res] == ["a2.mkv", "b1.mkv"]


def test_check_progress_skips_filler_for_onnext_artwork():
    from unittest.mock import MagicMock, patch
    from resources.lib import overlay
    from resources.lib.constants import FLAG_FILLER

    ov = MagicMock()
    player = overlay.MemPlayer(overlay=ov)
    player._last_file = "ep1.mkv"
    player.isPlayingVideo = MagicMock(return_value=True)
    player.getTotalTime = MagicMock(return_value=1800.0)
    player.getTime = MagicMock(return_value=1770.0)

    upnext = [
        {"title": "Bumper", "icon": "", "flags": FLAG_FILLER},
        {"title": "Next Show", "icon": "image://next_thumb.jpg/", "flags": 0},
    ]
    with (
        patch.object(overlay, "IN_KODI", True),
        patch.object(overlay, "get_property", return_value="ch1"),
        patch.object(overlay, "get_info_label", return_value="Sci-Fi"),
    ):
        player.check_progress(lambda ch, max_next=3: (None, upnext))

    ov.show_onnext.assert_called_once()
    passed_prog = ov.show_onnext.call_args[0][0]
    assert passed_prog["title"] == "Next Show"
    assert passed_prog["icon"] == "image://next_thumb.jpg/"


def test_multiroom_merge_peer_m3u_respects_disabled_peers():
    import gzip
    from unittest.mock import patch
    from resources.lib import multiroom

    sync = multiroom.MultiroomSync(proxy_port=50001)
    sync.peers = {
        "http://192.168.0.10:50001": {"url": "http://192.168.0.10:50001", "name": "BoxA", "central_db": True, "has_network_sources": True},
        "http://192.168.0.11:50001": {"url": "http://192.168.0.11:50001", "name": "BoxB", "central_db": True, "has_network_sources": True},
    }
    base_gz = gzip.compress(b"#EXTM3U\n")
    with (
        patch("resources.lib.multiroom.is_peer_share_verified", return_value=(True, "ok")),
        patch("resources.lib.multiroom.get_setting", return_value="http://192.168.0.10:50001"),
        patch.object(sync, "_fetch_peer_text", return_value='#EXTM3U\n#EXTINF:-1 tvg-id="c1",Ch1\nhttp://x/1\n') as mock_fetch,
    ):
        merged = gzip.decompress(sync.merge_peer_m3u(base_gz)).decode("utf-8")

    mock_fetch.assert_called_once_with("http://192.168.0.11:50001", multiroom.M3UFLE)
    assert "Ch1" in merged


def test_due_record_timer_adds_recording_and_reloads_pvr(tmp_path):
    import time
    from unittest.mock import patch
    from resources.lib.services import MemService

    svc = MemService(db_path=str(tmp_path / "test.db"), proxy_port=0)
    svc.store.add_timer(
        "t1",
        {"type": "record", "title": "Late Show", "path": "/tv/late.mkv", "duration": 1800, "start": int(time.time()) - 5},
    )
    with (
        patch("resources.lib.services.notify") as mock_notify,
        patch("resources.lib.services.reload_iptv_simple") as mock_reload,
    ):
        svc._process_due_timers()

    recs = svc.store.list_recordings()
    assert len(recs) == 1
    assert recs[0]["title"] == "Late Show"
    assert svc.store.list_timers() == []
    mock_notify.assert_called_once()
    mock_reload.assert_called_once()


def test_mem_store_raw_epg_cache_avoids_repeat_zlib_decompress():
    import zlib
    from unittest.mock import patch
    from resources.lib.mem_store import ChannelConfig, MemStore

    store = MemStore()
    cfg = ChannelConfig(id="c1", number=1, name="Ch1", source_type="library", source_paths=["movies"])
    progs = [{"start": 1000, "duration": 1800, "title": "Show 1", "path": "a.mkv"}]
    store.upsert_channel(cfg, programmes=progs)

    with patch("resources.lib.mem_store.zlib.decompress", wraps=zlib.decompress) as mock_dec:
        c1, _ = store.get_playing_and_upnext("c1", now_ts=1100)
        c2 = store.get_now_playing("c1", now_ts=1200)
        c3, _ = store.get_playing_and_upnext("c1", now_ts=1300)

    assert c1["title"] == "Show 1"
    assert c2["title"] == "Show 1"
    assert c3["title"] == "Show 1"
    assert mock_dec.call_count == 1


def test_media_vod_channel_emits_m3u_media_true_and_omits_from_xmltv():
    import gzip
    from resources.lib.mem_store import ChannelConfig, MemStore

    store = MemStore()
    cfg = ChannelConfig(
        id="vod1",
        number=50,
        name="90s Boxset",
        source_type="library",
        source_paths=["movies"],
        rules={"media_vod": True},
    )
    lineup = [{"title": "Matrix", "path": "/movies/matrix.mkv", "duration": 7200, "icon": ""}]
    progs = [{"start": 1000, "duration": 7200, "title": "Matrix", "path": "/movies/matrix.mkv"}]
    store.upsert_channel(cfg, lineup_items=lineup, programmes=progs)

    m3u_gz, _ = store.get_m3u("http://127.0.0.1:50001")
    xml_gz, _ = store.get_xmltv("http://127.0.0.1:50001")
    m3u_txt = gzip.decompress(m3u_gz).decode("utf-8")
    xml_txt = gzip.decompress(xml_gz).decode("utf-8")

    assert 'group-title="90s Boxset" media="true",Matrix' in m3u_txt
    assert "mode=dvr" in m3u_txt
    assert 'tvg-chno="50"' not in m3u_txt
    assert 'id="vod1"' not in xml_txt


def test_handle_rebuild_triggers_iptv_simple_reload(tmp_path):
    from unittest.mock import patch
    from resources.lib.mem_store import ChannelConfig
    from resources.lib.services import MemService

    svc = MemService(db_path=str(tmp_path / "test.db"), proxy_port=0)
    svc.store.upsert_channel(ChannelConfig(id="c1", number=1, name="Ch 1", source_type="library", source_paths=["movies"]))

    with (
        patch.object(svc.builder, "build_channel", return_value=True) as mock_build,
        patch("resources.lib.services.get_setting_bool", return_value=True),
        patch("resources.lib.services.reload_iptv_simple") as mock_reload,
        patch("resources.lib.services.notify"),
    ):
        svc._handle_rebuild("c1")

    mock_build.assert_called_once()
    mock_reload.assert_called_once()


def test_match_trakt_items_matches_star_trek_1966_by_normalized_title_and_year():
    from resources.lib.trakt import match_trakt_items_to_kodi

    kodi_shows = [
        {"tvshowid": 42, "title": "Star Trek: The Original Series", "year": 1966, "uniqueid": {"tvdb": "77526"}},
    ]
    trakt_items = [
        {"type": "show", "title": "Star Trek", "year": 1966, "ids": {}},
    ]
    matched, stats = match_trakt_items_to_kodi(
        trakt_items,
        kodi_movies=[],
        kodi_shows=kodi_shows,
        fetch_episodes_fn=lambda sid: [{"title": "The Man Trap", "showtitle": "Star Trek: The Original Series", "season": 1, "episode": 1, "file": "tos_s01e01.mkv", "runtime": 3000}],
    )
    assert stats["matched"] == 1
    assert len(matched) == 1
    assert matched[0]["path"] == "tos_s01e01.mkv"


def test_match_trakt_mixed_episode_and_movie_list_preserves_exact_order_and_ids():
    from resources.lib.trakt import _normalize_trakt_entry, match_trakt_items_to_kodi

    raw_list = [
        {"episode": {"season": 1, "number": 2, "title": "Ep 2", "ids": {"trakt": 902}}, "show": {"title": "Wrong Name", "ids": {"trakt": 500}}},
        {"movie": {"title": "Wrong Movie Name", "ids": {"tmdb": 888}}},
        {"episode": {"season": 1, "number": 1, "title": "Ep 1", "ids": {"trakt": 901}}, "show": {"title": "Wrong Name", "ids": {"trakt": 500}}},
    ]
    normed = [_normalize_trakt_entry(r) for r in raw_list]
    kodi_movies = [{"title": "Star Trek Movie", "file": "mov.mkv", "runtime": 6000, "uniqueid": {"tmdb": "888"}}]
    kodi_shows = [{"tvshowid": 7, "title": "Star Trek", "uniqueid": {"trakt": "500"}}]
    kodi_eps = [
        {"title": "Ep 1", "showtitle": "Star Trek", "season": 1, "episode": 1, "file": "ep1.mkv", "runtime": 2700},
        {"title": "Ep 2", "showtitle": "Star Trek", "season": 1, "episode": 2, "file": "ep2.mkv", "runtime": 2700},
    ]
    matched, stats = match_trakt_items_to_kodi(
        normed,
        kodi_movies=kodi_movies,
        kodi_shows=kodi_shows,
        fetch_episodes_fn=lambda sid: kodi_eps,
    )
    assert stats["matched"] == 3
    assert [m["path"] for m in matched] == ["ep2.mkv", "mov.mkv", "ep1.mkv"]


def test_probe_peer_details_extracts_channels_vod_dvr_and_stats():
    import io
    import json
    from unittest.mock import patch
    from resources.lib.multiroom import probe_peer_details

    payload = {
        "ok": True,
        "uptime_sec": 3600,
        "multiroom_client": False,
        "memory": {"channels": 12, "vod_channels": 2, "live_channels": 10, "recordings": 4, "timers": 1, "programmes": 500, "total_payload_bytes": 20480},
        "system": {"db_bytes": 40960, "hostname": "LivingRoom"},
        "pvr_sync": {"state": "synced", "kodi_channels": 10},
    }

    class _Resp(io.BytesIO):
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): pass

    with patch("urllib.request.urlopen", return_value=_Resp(json.dumps(payload).encode("utf-8"))):
        st, det, stats = probe_peer_details({"url": "http://192.168.0.123:50001"})

    assert st == "online" and det == "Online"
    assert stats["live_channels"] == 10
    assert stats["vod_channels"] == 2
    assert stats["recordings"] == 4
    assert stats["timers"] == 1
    assert stats["pvr_state"] == "synced"


def test_basic_playlist_m3u_write_and_parse_preserves_mixed_order(tmp_path):
    from unittest.mock import patch
    from resources.lib.sources import fetch_source_items, write_mixed_m3u_playlist

    mixed = [
        {"title": "Star Trek", "subtitle": "Where No Man Has Gone Before", "path": "/tv/tos_s01e03.mkv", "duration": 3000, "icon": "", "genre": "Sci-Fi"},
        {"title": "Star Trek: The Motion Picture", "subtitle": "", "path": "/movies/tmp.mkv", "duration": 7900, "icon": "", "genre": "Sci-Fi"},
        {"title": "Star Trek: The Next Generation", "subtitle": "Encounter at Farpoint", "path": "/tv/tng_s01e01.mkv", "duration": 5400, "icon": "", "genre": "Sci-Fi"},
    ]
    with patch("resources.lib.kodi_compat.get_addon_data_dir", return_value=str(tmp_path)):
        m3u_path = write_mixed_m3u_playlist("Star Trek Mix", mixed)
        fetched = fetch_source_items("playlist", [m3u_path], limit=20)

    assert m3u_path.endswith(".m3u")
    assert [i["path"] for i in fetched] == ["/tv/tos_s01e03.mkv", "/movies/tmp.mkv", "/tv/tng_s01e01.mkv"]


def test_detect_groups_and_fetch_source_items_pagination_offset(tmp_path):
    from unittest.mock import patch
    from resources.lib.constants import FLAG_EPISODE, FLAG_MOVIE
    from resources.lib.sources import detect_groups_from_items, fetch_source_items, write_mixed_m3u_playlist

    mixed = [
        {"title": "Show 1", "path": "/tv/1.mkv", "duration": 1800, "flags": FLAG_EPISODE, "meta": {"season": 1, "episode": 1}},
        {"title": "Movie 1", "path": "/movies/1.mkv", "duration": 5400, "flags": FLAG_MOVIE, "meta": {}},
        {"title": "Movie 2", "path": "/movies/2.mkv", "duration": 5400, "flags": FLAG_MOVIE, "meta": {}},
    ]
    assert detect_groups_from_items(mixed) == ["TV Shows", "Movies"]

    with patch("resources.lib.kodi_compat.get_addon_data_dir", return_value=str(tmp_path)):
        m3u_path = write_mixed_m3u_playlist("Paged Mix", mixed)
        p0 = fetch_source_items("playlist", [m3u_path], limit=2, offset=0)
        p1 = fetch_source_items("playlist", [m3u_path], limit=2, offset=2)

    assert [i["path"] for i in p0] == ["/tv/1.mkv", "/movies/1.mkv"]
    assert [i["path"] for i in p1] == ["/movies/2.mkv"]


def test_mst3k_overlay_scales_fullscreen_and_switches_once_to_loop_second():
    from unittest.mock import MagicMock, patch
    from resources.lib import overlay

    ov = overlay.OverlayController()
    fake_win = MagicMock()
    fake_win.getWidth.return_value = 1920
    fake_win.getHeight.return_value = 1080
    fake_xbmcgui = MagicMock()
    fake_xbmcgui.Window.return_value = fake_win
    ctrl_inst = MagicMock()
    fake_xbmcgui.ControlImage.return_value = ctrl_inst

    with (
        patch.object(overlay, "IN_KODI", True),
        patch.object(overlay, "xbmcgui", fake_xbmcgui),
        patch.object(overlay, "get_addon_path", return_value="/addon"),
        patch.object(ov, "_record_cid"),
        patch("time.monotonic", side_effect=[100.0, 100.0, 130.0, 160.0, 165.0]),
    ):
        ov.show(channel_name="Sci-Fi", rules={"vignette": "mst3k", "show_channel_bug": False})
        assert fake_xbmcgui.ControlImage.call_args[0][:5] == (-16, -16, 1952, 1112, "/addon/resources/skins/default/media/overlays/MST3K_1.gif")
        assert fake_xbmcgui.ControlImage.call_args[1]["aspectRatio"] == 0
        ov.tick()
        ov.tick()
        ov.tick()

    ctrl_inst.setImage.assert_called_once_with("/addon/resources/skins/default/media/overlays/MST3K_2.gif", False)
    assert ov._mst3k_next_flip == 0.0
    ctrl_inst.setPosition.assert_called_with(-8, -12)


def test_overlay_resource_day_night_pairing_and_resolution(tmp_path, monkeypatch):
    import resources.lib.overlay as ov

    fake_addon = tmp_path / "plugin.video.pseudotv.live"
    res_dir = tmp_path / "resource.images.overlays.crttv" / "resources"
    res_dir.mkdir(parents=True)
    for name in ("exodus_Trinitron_Day.png", "exodus_Trinitron_Night.png", "exodus_cl-justspeakers.png"):
        (res_dir / name).write_bytes(b"png")

    monkeypatch.setattr(ov, "get_addon_path", lambda: str(fake_addon))

    opts = ov.list_overlay_vignettes("resource.images.overlays.crttv")
    assert [o["value"] for o in opts] == [
        "resource://resource.images.overlays.crttv/exodus_Trinitron_Day.png",
        "resource://resource.images.overlays.crttv/exodus_cl-justspeakers.png",
    ]
    trinitron = opts[0]
    assert "(Day/Night)" in trinitron["label"]
    assert trinitron["preview_url"].endswith("exodus_Trinitron_Day.png")
    assert trinitron["night_url"].endswith("exodus_Trinitron_Night.png")
    assert opts[1]["night_url"] == ""

    day_path = ov.resolve_vignette_path(trinitron["value"], now_hour=12)
    night_path = ov.resolve_vignette_path(trinitron["value"], now_hour=22)
    assert day_path.endswith("exodus_Trinitron_Day.png")
    assert night_path.endswith("exodus_Trinitron_Night.png")


def test_compute_overlay_transparent_box_for_crt_vs_fullscreen(tmp_path):
    from PIL import Image, ImageDraw
    import resources.lib.overlay as ov

    crt_path = tmp_path / "crt_bezel.png"
    im = Image.new("RGBA", (200, 100), (20, 20, 20, 255))
    ImageDraw.Draw(im).rectangle([40, 10, 160, 90], fill=(0, 0, 0, 0))
    im.save(crt_path)

    full_path = tmp_path / "full_scanlines.png"
    im2 = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    im2.save(full_path)

    box = ov.compute_overlay_transparent_box(str(crt_path))
    assert box is not None
    assert 0.15 <= box[0] <= 0.25 and 0.05 <= box[1] <= 0.15
    assert 0.75 <= box[2] <= 0.85 and 0.85 <= box[3] <= 0.95
    assert ov.compute_overlay_transparent_box(str(full_path)) is None

    # Verify stdlib PNG alpha reader fallback (works even if PIL is absent in Kodi)
    parsed = ov._read_png_alpha_rows(str(crt_path))
    assert parsed is not None
    pw, ph, prows = parsed
    assert (pw, ph) == (200, 100)
    fb_box = ov._box_from_alpha_grid(pw, ph, lambda x, y: prows[y][x] < 128)
    assert fb_box == box


def test_crt_bezel_window_scaled_rects_and_osd_keeps_open(monkeypatch):
    from unittest.mock import MagicMock
    import resources.lib.overlay as ov

    rects = ov.compute_bezel_scaled_rects((0.2, 0.1, 0.8, 0.9))
    vx, vy, vw, vh = rects["video"]
    assert (vx, vy, vw, vh) == (384, 108, 1152, 864)
    for key in ("bug", "osd", "onnext"):
        rx, ry, rw, rh = rects[key]
        assert rx >= vx and ry >= vy
        assert rx + rw <= vx + vw and ry + rh <= vy + vh

    win = ov.CRTBezelWindow("plugin.video.pseudotv.live.crtbezel.xml", "/addon", tex_path="/crt.png", box=(0.2, 0.1, 0.8, 0.9), channel_name="Retro")
    win.close = MagicMock()
    ctrls = {cid: MagicMock() for cid in (500, 501, 502, 600, 601, 602, 603)}
    win.getControl = lambda cid: ctrls[cid]
    monkeypatch.setattr(ov, "get_info_label", lambda k: "Back to the Future" if "Title" in k else "00:10")
    win.onAction(11)  # INFO
    win.close.assert_not_called()
    ctrls[500].setVisible.assert_called_with(True)


def test_format_programme_display_short_ep_and_smart_movie_year():
    import resources.lib.overlay as ov

    t_ep, ep_tag, sub_ep = ov.format_programme_display({"title": "Seinfeld", "subtitle": "The Contest", "season": 4, "episode": 11}, "NBC")
    assert t_ep == "Seinfeld"
    assert ep_tag == "4x11"
    assert sub_ep == "4x11  •  The Contest"

    t_mov, ep_mov, _ = ov.format_programme_display({"title": "The Matrix", "year": 1999}, "HBO")
    assert t_mov == "The Matrix (1999)"
    assert ep_mov == ""

    t_dup, _, _ = ov.format_programme_display({"title": "Blade Runner (1982)", "year": 1982}, "Sci-Fi")
    assert t_dup == "Blade Runner (1982)"

    t_2001, _, _ = ov.format_programme_display({"title": "2001: A Space Odyssey", "year": 1968}, "TCM")
    assert t_2001 == "2001: A Space Odyssey"


def test_multiroom_peer_feed_memdb_cache_offline_fallback_and_providers(tmp_path, monkeypatch):
    import gzip
    import time
    from resources.lib.db import MemDatabase
    import resources.lib.multiroom as mr

    db = MemDatabase(str(tmp_path / "peer_test.db"))
    sync = mr.MultiroomSync(proxy_port=50001, instance_name="Local", db=db)
    peer = {"name": "Living Room", "url": "http://192.168.1.50:50001", "central_db": True, "mysql_host": "nas", "has_network_sources": True}
    monkeypatch.setattr(mr, "is_peer_share_verified", lambda p: (True, "verified"))
    monkeypatch.setattr(sync, "is_peer_enabled_for_lineup", lambda u: True)

    future_stop = time.strftime("%Y%m%d%H%M%S", time.gmtime(time.time() + 7200))
    sample_m3u = '#EXTM3U\n#EXTINF:-1 tvg-id="c1" tvg-name="Sci-Fi" tvg-logo="http://192.168.1.50:50001/logos/Sci-Fi.png?v=2" provider="PseudoTV Live" group-title="Movies",Sci-Fi\nhttp://192.168.1.50:50001/live\n'
    sample_xmltv = f'<?xml version="1.0"?><tv><channel id="c1"><display-name>Sci-Fi</display-name><icon src="http://192.168.1.50:50001/logos/Sci-Fi.png?v=2" /></channel><programme start="20261221000000 +0000" stop="{future_stop} +0000" channel="c1"><title>Matrix</title></programme></tv>'
    sample_genres = '<?xml version="1.0"?><genres><genre genreId="0x10">Sci-Fi</genre></genres>'

    monkeypatch.setattr(
        sync,
        "_fetch_peer_text",
        lambda u, fp, ttl_sec=120.0, force=False: sample_m3u if fp == mr.M3UFLE else (sample_xmltv if fp == mr.XMLTVFLE else sample_genres),
    )
    monkeypatch.setattr(sync, "_cache_peer_logos", lambda u, m, x: 1)
    monkeypatch.setattr(sync, "sync_media_caches_from_peer", lambda u, d: {"durations": 0, "trailers": 0, "ai_logos": 0})
    db.upsert_peer_logo(f"{sync._peer_tag(peer['url'])}/Sci-Fi.png", "image/png", b"fakepng")
    assert sync.sync_peer_feeds(peer, force=True) is True

    # Simulate peer going offline: peers list is empty, _fetch_peer_text returns ""
    sync.peers.clear()
    monkeypatch.setattr(sync, "_fetch_peer_text", lambda u, fp, ttl_sec=120.0, force=False: "")

    base_m3u = gzip.compress(b"#EXTM3U\n")
    merged_m3u = gzip.decompress(sync.merge_peer_m3u(base_m3u)).decode("utf-8")
    assert 'group-title="Living Room"' in merged_m3u
    assert 'provider="Living Room"' in merged_m3u
    assert "/peer-logo/" in merged_m3u
    assert db.get_peer_logo(f"{sync._peer_tag(peer['url'])}/Sci-Fi.png") == (b"fakepng", "image/png")

    base_xmltv = gzip.compress(b"<tv>\n</tv>\n")
    merged_xmltv = gzip.decompress(sync.merge_peer_xmltv(base_xmltv)).decode("utf-8")
    assert "Matrix" in merged_xmltv

    base_genres = gzip.compress(b"<genres>\n</genres>\n")
    merged_genres = gzip.decompress(sync.merge_peer_genres(base_genres)).decode("utf-8")
    assert "Sci-Fi" in merged_genres

    base_prov = gzip.compress(b"<providerMappings>\n</providerMappings>\n")
    merged_prov = gzip.decompress(sync.merge_peer_providers(base_prov)).decode("utf-8")
    assert "<providerName>Living Room</providerName>" in merged_prov

    # Once cache runs dry (expires_at <= now), it prunes itself
    db.upsert_peer_feed("http://192.168.1.50:50001", "Living Room", sample_m3u, sample_xmltv, sample_genres, expires_at=int(time.time()) - 10)
    assert db.list_valid_peer_feeds() == []


def test_deferred_epg_refresh_toast_cooldown_and_flush(monkeypatch):
    from unittest.mock import MagicMock
    import resources.lib.iptv_simple as iptv

    mon = iptv.PVRSyncMonitor()
    toasts = []
    reloads = []
    now_t = [1000.0]

    monkeypatch.setattr(iptv.time, "monotonic", lambda: now_t[0])
    monkeypatch.setattr(iptv, "notify", lambda h, m, time_ms=4500: toasts.append((h, m)))
    monkeypatch.setattr(iptv, "reload_iptv_simple", lambda: reloads.append(True))

    mon.mark_deferred_refresh()
    assert mon.pending_epg_refresh is True
    assert len(toasts) == 1
    assert "after playback" in toasts[0][1].lower()

    # Within 2hr cooldown (7200s): no second toast
    now_t[0] = 1000.0 + 3600.0
    mon.mark_deferred_refresh()
    assert len(toasts) == 1

    # Past 2hr cooldown: toast fires again
    now_t[0] = 1000.0 + 7201.0
    mon.mark_deferred_refresh()
    assert len(toasts) == 2

    # Playback ends: flush runs reload and clears pending flag
    assert mon.flush_pending_refresh() is True
    assert mon.pending_epg_refresh is False
    assert len(reloads) == 1
    assert mon.flush_pending_refresh() is False


def test_two_tier_playback_gates(monkeypatch):
    import resources.lib.iptv_simple as iptv

    mon = iptv.PVRSyncMonitor(reload_cooldown_sec=0)
    calls = []
    deferred = []
    prevent_flag = [False]

    monkeypatch.setattr(iptv, "_is_kodi_playing", lambda: True)
    monkeypatch.setattr(iptv, "is_epg_prevent_updates_while_playing", lambda: prevent_flag[0])
    monkeypatch.setattr(iptv, "reload_iptv_simple", lambda force_backend=True: calls.append(force_backend))
    monkeypatch.setattr(mon, "mark_deferred_refresh", lambda: deferred.append(True))

    # 1. Primary gate: structural M3U mismatch while playing ALWAYS defers even when preventupdateswhileplayingtv=False
    monkeypatch.setattr(
        mon,
        "evaluate",
        lambda *_a, **_kw: {"in_sync": False, "state": "m3u_mismatch", "kodi_channels": 1, "store_channels": 2},
    )
    mon.reconcile(None, {}, "http://127.0.0.1:8000", auto_reload=True)
    assert calls == []
    assert len(deferred) == 1

    # 2. Secondary gate: epg_pending while playing + preventupdateswhileplayingtv=True -> defers
    prevent_flag[0] = True
    monkeypatch.setattr(
        mon,
        "evaluate",
        lambda *_a, **_kw: {"in_sync": False, "state": "epg_pending", "kodi_channels": 2, "store_channels": 2},
    )
    mon.reconcile(None, {}, "http://127.0.0.1:8000", auto_reload=True)
    assert calls == []
    assert len(deferred) == 2

    # 3. Secondary gate open: epg_pending while playing + preventupdateswhileplayingtv=False -> light reload
    prevent_flag[0] = False
    mon.reconcile(None, {}, "http://127.0.0.1:8000", auto_reload=True)
    assert calls == [False]
    assert len(deferred) == 2


def test_open_local_tv_guide(monkeypatch):
    from types import SimpleNamespace
    import resources.lib.playback as pb

    cmds = []
    monkeypatch.setattr(pb, "execute_builtin", lambda c: cmds.append(c))

    # Prefers local provider/group over remote peer group
    monkeypatch.setattr(
        pb,
        "xbmcvfs",
        SimpleNamespace(
            listdir=lambda _p: (
                ["All%20channels", "PseudoTV%20Live%20(Bedroom)@5", "PseudoTV%20Live%20(TV)@4"],
                [],
            )
        ),
    )
    res = pb._open_local_tv_guide("PseudoTV Live")
    assert res == "ReplaceWindow(TVGuide,pvr://channels/tv/PseudoTV%20Live%20(TV)@4)"
    assert cmds[-1] == res

    # Falls back to All channels when no PseudoTV group exists
    monkeypatch.setattr(pb, "xbmcvfs", SimpleNamespace(listdir=lambda _p: (["All channels"], [])))
    res2 = pb._open_local_tv_guide("PseudoTV Live")
    assert res2 == "ReplaceWindow(TVGuide,pvr://channels/tv/All%20channels)"


def test_proxy_bind_retries_eaddrinuse(monkeypatch):
    import errno
    from types import SimpleNamespace
    import resources.lib.proxy as px

    attempts = [0]

    class FakeServer:
        server_address = ("127.0.0.1", 59999)

        def __init__(self, _addr, _handler):
            attempts[0] += 1
            if attempts[0] < 3:
                raise OSError(errno.EADDRINUSE, "Address already in use")

        def serve_forever(self):
            return

        def shutdown(self):
            return

        def server_close(self):
            return

    monkeypatch.setattr(px, "_ThreadingHTTPServer", FakeServer)
    monkeypatch.setattr(px, "get_monitor", lambda: SimpleNamespace(abortRequested=lambda: False, waitForAbort=lambda _s: False))

    p = px.MemProxyServer(store=SimpleNamespace(), host="127.0.0.1", port=59999)
    port = p.start()
    assert port == 59999
    assert attempts[0] == 3
    p.stop()


def test_pin_lock_fast_path(monkeypatch):
    from types import SimpleNamespace
    import resources.lib.playback as pb

    fetches = []
    prop = ["false"]
    monkeypatch.setattr(pb, "IN_KODI", True)
    monkeypatch.setattr(pb, "xbmcgui", SimpleNamespace(Dialog=lambda: SimpleNamespace(numeric=lambda *_a: "1234")))
    monkeypatch.setattr(pb, "get_property", lambda _k: prop[0])
    monkeypatch.setattr(
        pb,
        "fetch_channel_config_from_proxy",
        lambda chid: fetches.append(chid) or {"name": "Test", "rules": {"pin_lock": "1234"}},
    )

    assert pb._check_pin_lock("ch1") is True
    assert fetches == []

    prop[0] = "true"
    assert pb._check_pin_lock("ch1") is True
    assert fetches == ["ch1"]


def test_extend_channel_schedule_continues_without_reset_or_overlap():
    from resources.lib.mem_store import ChannelConfig, MemStore
    from resources.lib.scheduler import build_schedule

    store = MemStore()
    cfg = ChannelConfig(id="ch_ext", name="Cheers", number=11, source_type="library", source_paths=["p"])
    lineup = [
        {"title": "Ep 1", "path": "/tv/ep1.mkv", "duration": 1355},
        {"title": "Ep 2", "path": "/tv/ep2.mkv", "duration": 1355},
        {"title": "Ep 3", "path": "/tv/ep3.mkv", "duration": 1355},
    ]
    # Initial 1-item block ending at non-minute-aligned timestamp
    init_sched = [{"start": 100020, "duration": 1355, "title": "Ep 1", "path": "/tv/ep1.mkv", "flags": 0}]
    store.upsert_channel(cfg, lineup_items=lineup, programmes=init_sched, mark_dirty=False)

    _min_s, max_stop, _cnt = store.get_channel_bounds("ch_ext")
    assert max_stop == 101375
    last = store.get_last_programme("ch_ext")
    assert last["path"] == "/tv/ep1.mkv"

    ext = build_schedule(
        lineup,
        start_ts=max_stop,
        end_ts_override=max_stop + 2710,
        align_start_to_minute=False,
        continue_after_path=last["path"],
        continue_after_title=last["title"],
    )
    assert ext[0]["start"] == max_stop  # no backward minute-rounding overlap
    assert ext[0]["path"] == "/tv/ep2.mkv"  # continues to Ep 2 instead of resetting to Ep 1
    assert ext[1]["path"] == "/tv/ep3.mkv"


def test_multiroom_pathsubstitution_and_shared_mysql_verified(tmp_path, monkeypatch):
    import resources.lib.multiroom as mr

    adv = tmp_path / "advancedsettings.xml"
    adv.write_text(
        "<advancedsettings>"
        "<videodatabase><type>mysql</type><host>192.168.0.51</host></videodatabase>"
        "<pathsubstitution><substitute><from>special://masterprofile/sources.xml</from>"
        "<to>smb://192.168.0.51/XBMC/userdata/sources.xml</to></substitute></pathsubstitution>"
        "</advancedsettings>",
        encoding="utf-8",
    )
    monkeypatch.setattr(mr, "_LOCAL_PROFILE_CACHE", None)
    monkeypatch.setattr(
        mr,
        "translate_path",
        lambda p: str(adv) if p.endswith("advancedsettings.xml") else str(tmp_path / "missing_sources.xml"),
    )

    prof = mr.get_local_library_profile()
    assert prof["central_db"] is True
    assert prof["mysql_host"] == "192.168.0.51"
    assert prof["has_network_sources"] is True
    assert "smb" in prof["net_protocols"]

    # Also verifies when both share the exact same MySQL host even if peer lacks local sources.xml
    ok, reason = mr.is_peer_share_verified({"central_db": True, "mysql_host": "192.168.0.51", "has_network_sources": False})
    assert ok is True
    assert reason == "verified"


def test_local_provider_uses_friendly_name(monkeypatch):
    import gzip
    import resources.lib.iptv_simple as iptv
    import resources.lib.mem_store as ms
    from resources.lib.mem_store import ChannelConfig, MemStore

    monkeypatch.setattr(ms, "detect_friendly_name", lambda: "Kodi Livingroom")
    monkeypatch.setattr(iptv, "detect_friendly_name", lambda: "Kodi Livingroom")

    store = MemStore()
    cfg = ChannelConfig(id="ptv_1", name="Sci-Fi", number=1, source_type="library", source_paths=["p"])
    store.upsert_channel(cfg, lineup_items=[], programmes=[], mark_dirty=False)

    m3u_gz, _ = store.get_m3u()
    m3u_txt = gzip.decompress(m3u_gz).decode("utf-8")
    assert 'provider="Kodi Livingroom"' in m3u_txt
    assert "/logos/provider-logo.png" in m3u_txt

    from resources.lib.logos import LogoResolver
    raw_plogo, mime_plogo = LogoResolver().resolve("provider-logo.png")
    assert mime_plogo == "image/png"
    assert len(raw_plogo) > 1000

    prov_gz, _ = store.get_providers_xml()
    prov_txt = gzip.decompress(prov_gz).decode("utf-8")
    assert "<providerName>Kodi Livingroom</providerName>" in prov_txt
    assert iptv._desired_iptv_settings("http://127.0.0.1:50001")["defaultProviderName"] == "Kodi Livingroom"


def test_peer_state_change_toast_with_cooldown(monkeypatch):
    import resources.lib.multiroom as mr

    sync = mr.MultiroomSync(proxy_port=50001)
    toasts = []
    now_m = [1000.0]
    monkeypatch.setattr(mr.time, "monotonic", lambda: now_m[0])
    monkeypatch.setattr(mr, "notify", lambda h, m, time_ms=4000, level="": toasts.append((h, m, level)))

    # Transition to online emits green-level toast with friendly name (no IP when friendly name exists)
    assert sync._notify_peer_state("http://192.168.0.123:50001", "Kodi Livingroom", "online", peer_ip="192.168.0.123") is True
    assert len(toasts) == 1
    assert toasts[0][2] == "success" and toasts[0][1] == "Kodi Livingroom online"

    # Duplicate online is ignored
    assert sync._notify_peer_state("http://192.168.0.123:50001", "Kodi Livingroom", "online") is False
    assert len(toasts) == 1

    # Immediate offline within cooldown is suppressed (state still updates)
    assert sync._notify_peer_state("http://192.168.0.123:50001", "Kodi Livingroom", "offline") is False
    assert len(toasts) == 1

    # Past cooldown (300s), transitioning back to online emits green-dot toast
    now_m[0] = 1301.0
    assert sync._notify_peer_state("http://192.168.0.123:50001", "Kodi Livingroom", "online") is True
    assert len(toasts) == 2

    # check_stale_peers marks offline with red-dot toast once past cooldown
    now_m[0] = 1602.0
    sync.peers["http://192.168.0.123:50001"] = {"name": "Kodi Livingroom", "url": "http://192.168.0.123:50001", "last_seen": 10}
    monkeypatch.setattr(mr, "probe_peer_status", lambda *_a, **_kw: ("offline", "Offline"))
    sync.check_stale_peers(stale_sec=60.0, prune_after_sec=9999999999)
    assert len(toasts) == 3
    assert toasts[2][2] == "error" and "offline" in toasts[2][1]
    assert "http://192.168.0.123:50001" in sync.peers

    # Once offline past prune_after_sec, peer is pruned from sync.peers (top tabs)
    sync.check_stale_peers(stale_sec=60.0, prune_after_sec=1800.0)
    assert "http://192.168.0.123:50001" not in sync.peers


def test_multipath_interleave_preserves_movie_order_and_unbalanced_budget(monkeypatch):
    import resources.lib.sources as src
    from resources.lib.constants import FLAG_MOVIE
    from resources.lib.rules import apply_rules

    p1 = [{"title": "Zebra", "path": "/m/z1.mkv", "duration": 6000, "flags": FLAG_MOVIE}]
    p2 = [
        {"title": "Alpha", "path": "/m/a1.mkv", "duration": 6000, "flags": FLAG_MOVIE},
        {"title": "Beta", "path": "/m/b1.mkv", "duration": 6000, "flags": FLAG_MOVIE},
        {"title": "Gamma", "path": "/m/g1.mkv", "duration": 6000, "flags": FLAG_MOVIE},
    ]
    monkeypatch.setattr(src, "_walk_directory", lambda sp, **_kw: list(p1 if sp == "p1" else p2))

    # Unbalanced 2-path channel with limit=4 returns all 4 items (not capped at 2+1=3)
    items = src.fetch_source_items("playlist", ["p1", "p2"], limit=4, rules={"order": "interleave", "interleave_count": 1})
    assert [i["title"] for i in items] == ["Zebra", "Alpha", "Beta", "Gamma"]

    # _multipath_interleaved preserves path-interleaved order instead of alphabetical sort
    out = apply_rules(items, {"order": "interleave", "_multipath_interleaved": True})
    assert [i["title"] for i in out] == ["Zebra", "Alpha", "Beta", "Gamma"]


def test_channel_as_source_and_cycle_guard():
    import resources.lib.sources as src
    from resources.lib.mem_store import ChannelConfig, MemStore

    store = MemStore()
    c1 = ChannelConfig(id="ch_1", name="Hidden Block", number=1, source_type="library", source_paths=["p1"], rules={"hide_channel": True})
    c2 = ChannelConfig(id="ch_2", name="Master", number=2, source_type="library", source_paths=["channel://ch_1", "channel://ch_2"])
    store.upsert_channel(c1, lineup_items=[{"title": "Show A", "path": "/a.mkv", "duration": 1800}], programmes=[], mark_dirty=False)
    store.upsert_channel(c2, lineup_items=[], programmes=[], mark_dirty=False)

    items = src.fetch_source_items("library", c2.source_paths, channel_id="ch_2", store=store)
    assert [i["path"] for i in items] == ["/a.mkv"]


def test_basic_playlist_source_detection():
    from resources.lib.constants import SRC_IPTV, SRC_PLAYLIST
    from resources.lib.source_browser import parse_and_normalize_path

    assert parse_and_normalize_path("special://profile/playlists/video/mix.m3u")["source_type"] == SRC_PLAYLIST
    assert parse_and_normalize_path("C:/media/mix.pls")["source_type"] == SRC_PLAYLIST
    assert parse_and_normalize_path("C:/media/album.cue")["source_type"] == SRC_PLAYLIST
    assert parse_and_normalize_path("C:/media/stream.strm")["source_type"] == SRC_IPTV
    assert parse_and_normalize_path("http://192.168.1.5:50001/pseudotv.m3u")["source_type"] == SRC_IPTV


def test_overlay_idle_background_schema_and_crt_xml(tmp_path, monkeypatch):
    from resources.lib import overlay, proxy

    schema_map = {k: (t, d) for k, t, d in proxy._WEB_SETTINGS_SCHEMA}
    assert schema_map["Overlay_Idle_BG"] == ("str", "black")
    assert schema_map["Overlay_Idle_BG_Custom"] == ("str", "")
    assert 'id="set_Overlay_Idle_BG"' in proxy._WEB_MANAGER_HTML
    assert 'id="set_Overlay_Idle_BG_Custom"' in proxy._WEB_MANAGER_HTML
    assert 'id="edVignetteCustom"' in proxy._WEB_MANAGER_HTML
    assert 'id="edOverlayIdleBgCustom"' in proxy._WEB_MANAGER_HTML
    assert "['Overlay_Idle_BG', 'str']" in proxy._WEB_MANAGER_HTML

    skin_dir = tmp_path / "resources" / "skins" / "default" / "1080i"
    skin_dir.mkdir(parents=True)
    mgr = overlay.OverlayController.__new__(overlay.OverlayController)

    for mode, custom_path, expected_tex in (
        ("black", "", 'colordiffuse="FF000000">colors/black.png'),
        ("static", "", ">backgrounds/static.gif<"),
        ("green", "", ">backgrounds/digital_static.gif<"),
        ("custom", "C:/custom/idle.gif", ">C:/custom/idle.gif<"),
    ):
        monkeypatch.setattr(
            overlay,
            "get_setting",
            lambda key, default="", _m=mode, _c=custom_path: _m if key == "Overlay_Idle_BG" else (_c if key == "Overlay_Idle_BG_Custom" else default),
        )
        mgr._write_crt_bezel_xml(str(tmp_path), "overlays/crt.png", (0.1, 0.1, 0.8, 0.8))
        xml_text = (skin_dir / "plugin.video.pseudotv.live.crtbezel.xml").read_text(encoding="utf-8")
        assert expected_tex in xml_text
        assert "<visible>!Player.HasVideo</visible>" in xml_text
        assert "<fadetime>350</fadetime>" in xml_text
        assert 'time="350"' in xml_text
        assert xml_text.index('id="101"') < xml_text.index('id="200"') < xml_text.index('id="300"')


def test_seamless_transition_keep_crt_on_autonext():
    from unittest.mock import MagicMock
    from resources.lib import overlay

    calls = []
    mp = overlay.MemPlayer.__new__(overlay.MemPlayer)
    mp.play_gen = 0
    mp._ctx_started_at = 0.0
    mp._last_pos = 0
    mp._last_file = ""
    mp._orig_playcount = None
    mp._active_rules = {"overlay_idle_bg": "static"}
    mp.resolve_channel = None
    mp.on_bookmark = None
    mp.on_playback_ended = MagicMock()
    mp.overlay = MagicMock()
    mp.overlay.hide = lambda **kw: calls.append(kw)

    mp._ctx = {"chid": "ptv_1", "live_mode": "live", "is_tv": True}
    mp.onPlayBackEnded()
    assert calls[-1]["keep_crt"] is True
    assert calls[-1]["idle_bg"] == "static"
    assert mp.on_playback_ended.called

    mp.onPlayBackStopped()
    assert calls[-1]["keep_crt"] is False

    mp.onAVStarted()
    assert mp.overlay._close_transition_backdrop.called


def test_compute_bezel_scaled_rects_aspect_aware():
    from resources.lib.overlay import compute_bezel_scaled_rects

    # 4:3 transparent bezel opening (1080x810 centered in 1920x1080)
    box_43 = (420 / 1920.0, 135 / 1080.0, 1500 / 1920.0, 945 / 1080.0)
    r_raw = compute_bezel_scaled_rects(box_43)
    assert r_raw["video"] == (420, 135, 1080, 810)

    # 16:9 content inside 4:3 bezel -> fits width (1080), shrinks height to 608 and centers vertically
    r_169 = compute_bezel_scaled_rects(box_43, content_aspect=1.78)
    vx, vy, vw, vh = r_169["video"]
    assert vw == 1080
    assert vh < 810
    assert vy > 135
    # Bug & OnNext anchor inside the fitted 16:9 picture rather than letterbox bars
    assert r_169["bug"][1] >= vy
    assert r_169["bug"][1] + r_169["bug"][3] <= vy + vh


def test_rollback_watched_uses_filename_and_restores_resume(monkeypatch):
    from resources.lib import overlay

    calls = []
    fpath = "smb://192.168.0.51/TV/Show/Season 01/Show - S01E01.mkv"

    def fake_rpc(method, params=None):
        calls.append((method, params))
        if method == "VideoLibrary.GetEpisodes":
            return {"episodes": [{"episodeid": 42, "file": fpath, "playcount": 1, "resume": {"position": 120.0, "total": 1800.0}}]}
        return {}

    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay.KodiRPC, "call", staticmethod(fake_rpc))
    mp = overlay.MemPlayer.__new__(overlay.MemPlayer)
    mp._active_rules = {"rollback_watched": True}
    mp._orig_playcount = None

    mp._snapshot_watched_state(fpath)
    assert calls[1][1]["filter"] == {"field": "filename", "operator": "is", "value": "Show - S01E01.mkv"}
    assert mp._orig_playcount == ("episode", 42, 1, {"position": 120.0, "total": 1800.0})

    mp._restore_watched_state()
    assert calls[-1] == ("VideoLibrary.SetEpisodeDetails", {"episodeid": 42, "playcount": 1, "resume": {"position": 120.0, "total": 1800.0}})


def test_channels_actions_wrapper_present():
    from resources.lib import proxy

    assert '<div class="ch-actions"' in proxy._WEB_MANAGER_HTML
    assert '<td style="display:flex;gap:6px">' not in proxy._WEB_MANAGER_HTML
    assert 'res.used_local_fallback' in proxy._WEB_MANAGER_HTML


def test_local_ai_builder_star_wars_no_redundant_keyword_include():
    from resources.lib.intergration import generate_channel_locally

    spec = generate_channel_locally("Star Wars saga")
    assert spec is not None
    assert "keyword_include" not in spec["rules"]
    assert any("Star%20Wars" in p for p in spec["source_paths"])
    assert not any("saga" in p.lower() for p in spec["source_paths"])


def test_multiroom_peer_toast_single_dot_colors(monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import kodi_compat, multiroom

    sent = []
    fake_dlg = MagicMock()
    fake_dlg.notification = lambda head, msg, **kw: sent.append((head, msg, kw))
    monkeypatch.setattr(kodi_compat, "IN_KODI", True)
    monkeypatch.setattr(kodi_compat, "get_setting_bool", lambda *_a, **_kw: True)
    monkeypatch.setattr(kodi_compat, "get_addon_path", lambda: ".")
    monkeypatch.setattr(kodi_compat, "xbmcgui", MagicMock(Dialog=lambda: fake_dlg))

    ms = multiroom.MultiroomSync.__new__(multiroom.MultiroomSync)
    ms._peer_states = {}
    ms._peer_toast_ts = {}
    ms.peer_toast_cooldown_sec = 0.0
    ms._known_peer_names = {}

    for st, expected_color in (("online", "FF2EA043"), ("offline", "FFE74C3C"), ("unknown", "FF7F8C8D")):
        ms._notify_peer_state("http://192.168.0.123:50001", "Livingroom", st, "192.168.0.123")
        msg = sent[-1][1]
        assert msg.count("●") == 1
        assert f"[COLOR {expected_color}]●[/COLOR]" in msg


def test_multiroom_peer_m3u_and_playback_resolution(monkeypatch):
    import gzip
    from resources.lib import multiroom, playback

    ms = multiroom.MultiroomSync(proxy_port=50001)
    peer_url = "http://192.168.0.123:50001"
    peer_m3u = (
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-id="ptv_57" tvg-chno="57" tvg-name="Star Wars" '
        'catchup="vod" catchup-source="plugin://plugin.video.pseudotv.live/?mode=vod&chid=ptv_57&vid={catchup-id}.pvr",Star Wars\n'
        "plugin://plugin.video.pseudotv.live/?mode=live&name=Star%20Wars&chid=ptv_57&channel=ptv_57.pvr\n"
    )
    monkeypatch.setattr(
        ms,
        "_resolve_lineup_peer_feeds",
        lambda _kind: [{"url": peer_url, "name": "Kodi Livingroom", "m3u": peer_m3u}],
    )
    base_gz = gzip.compress(b"#EXTM3U\n")
    merged = gzip.decompress(ms.merge_peer_m3u(base_gz)).decode("utf-8")
    assert 'tvg-id="peer_' in merged
    assert "peer=http%3A%2F%2F192.168.0.123%3A50001.pvr" in merged
    assert "&peer=http%3A%2F%2F192.168.0.123%3A50001" in merged

    seen = []
    monkeypatch.setattr(
        playback,
        "fetch_now_playing_from_proxy",
        lambda cid, base_url=None: (seen.append((cid, base_url)), {"path": "/tv/sw.mkv", "title": "Star Wars", "duration": 1800, "start": 0})[1],
    )
    res = playback.resolve_channel_play("ptv_57", peer_url=peer_url)
    assert seen == [("ptv_57", peer_url)]
    assert res["path"] == "/tv/sw.mkv"


def test_black_bar_aspect_detection_and_refit(tmp_path, monkeypatch):
    from resources.lib import db as db_mod, duration_parser as dp, overlay

    # 1. All-black 160x90 BGRA frame -> None
    w, h = 160, 90
    all_black = bytes(w * h * 4)
    assert overlay.detect_active_aspect_from_bgra(all_black, w, h, frame_aspect=1.78) is None

    # 2. 160x90 frame with 11px top/bottom letterbox bars -> ~2.36 active aspect
    buf = bytearray(w * h * 4)
    for y in range(11, h - 11):
        for x in range(w):
            p = (y * w + x) * 4
            buf[p] = buf[p + 1] = buf[p + 2] = 200
            buf[p + 3] = 255
    ar = overlay.detect_active_aspect_from_bgra(bytes(buf), w, h, frame_aspect=1.78)
    assert ar is not None and 2.3 <= ar <= 2.45

    # 3. Retry on all-black capture, cache in aspect_cache, enqueue Kodi write, refit window
    mdb = db_mod.MemDatabase(str(tmp_path / "m.db"))
    dp.set_duration_db(mdb)
    kodi_writes = []
    monkeypatch.setattr(dp, "enqueue_kodi_aspect_write", lambda fp, a: kodi_writes.append((fp, a)) or True)
    monkeypatch.setattr(overlay, "get_setting_int", lambda k, d=0: 0 if k == "Store_Aspect_Mode" else d)
    ctrl = overlay.OverlayController()
    ctrl._crt_file_path = "/tv/movie.mkv"
    ctrl._aspect_verify_gen = 1
    refits = []
    ctrl._open_crt_bezel_window = lambda *a, **kw: refits.append(kw.get("content_aspect_override"))

    seq = iter([None, ar])
    res = ctrl._verify_aspect_and_refit(
        "/tv/movie.mkv", "tex.png", (0.1, 0.1, 0.9, 0.9), "Movies", "", "black", "",
        initial_aspect=1.78, gen=1, capture_fn=lambda _fa: next(seq), sleep_fn=lambda _s: None,
    )
    assert res == ar
    assert dp.get_cached_aspect("/tv/movie.mkv", overlay_path="tex.png", meta_aspect=1.78) == ar
    assert kodi_writes == [("/tv/movie.mkv", ar)]
    assert refits == [ar]


def test_crt_bezel_reopens_if_fullscreenvideo_replaced_it(tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import overlay

    skin_dir = tmp_path / "resources" / "skins" / "default" / "1080i"
    skin_dir.mkdir(parents=True)
    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay, "get_addon_path", lambda: str(tmp_path))
    monkeypatch.setattr(overlay, "xbmcgui", MagicMock())
    monkeypatch.setattr(overlay, "get_setting", lambda k, d="": "black" if k == "Overlay_Idle_BG" else d)
    monkeypatch.setattr(overlay, "get_setting_bool", lambda k, d=False: False)
    monkeypatch.setattr(overlay, "_read_video_aspect", lambda: 1.78)
    monkeypatch.setattr(overlay, "xbmc", MagicMock(getCondVisibility=lambda cond: cond == "Window.IsVisible(fullscreenvideo)"))

    opened = []
    monkeypatch.setattr(overlay, "CRTBezelWindow", lambda *a, **kw: (opened.append(True), MagicMock())[1])

    ctrl = overlay.OverlayController()
    ctrl._crt_win = MagicMock()
    ctrl._crt_tex_path = "overlays/crt.png"
    ctrl._crt_box = (0.1, 0.1, 0.9, 0.9)
    ctrl._crt_idle_bg = "black||1.78"

    ctrl._open_crt_bezel_window("overlays/crt.png", (0.1, 0.1, 0.9, 0.9), "80's", "")
    assert opened == [True]


def test_compute_black_bar_view_zoom():
    from resources.lib.overlay import compute_bezel_scaled_rects, compute_black_bar_view_zoom

    assert compute_black_bar_view_zoom(1.78, 1.78) == 1.0
    assert compute_black_bar_view_zoom(1.78, 1.33) == round(1.78 / 1.33, 3)
    assert compute_black_bar_view_zoom(1.78, 2.35) == round(2.35 / 1.78, 3)
    assert compute_black_bar_view_zoom(0.0, 1.33) == 1.0
    # Real CRT overscan: 1.43 SDTV inside 984x748 (1.316) CRT glass expands width behind bezel, keeping full height
    crt_box = (324 / 1920.0, 144 / 1080.0, 1308 / 1920.0, 892 / 1080.0)
    vx, vy, vw, vh = compute_bezel_scaled_rects(crt_box, content_aspect=1.43)["video"]
    assert vy == 144 and vh == 748 and vw > 984 and vx < 324
    # 4:3 Kodi window (1058x720) compresses physical CRT cutout; 1.33 video expands videowindow width behind bezel
    wx, wy, ww, wh = compute_bezel_scaled_rects(crt_box, content_aspect=1.33, screen_aspect=1058 / 720.0)["video"]
    assert wy == 144 and wh == 748 and ww > 984 and wx < 324


def test_overlay_brightness_and_burn_in_bleed(tmp_path, monkeypatch):
    from resources.lib import overlay

    monkeypatch.setattr(overlay, "get_setting_int", lambda k, d=0: 75 if k == "Overlay_Brightness" else d)
    assert overlay._overlay_brightness_diffuse() == "FFBFBFBF"
    monkeypatch.setattr(overlay, "get_setting_int", lambda k, d=0: 100 if k == "Overlay_Brightness" else d)
    assert overlay._overlay_brightness_diffuse() == ""

    skin_dir = tmp_path / "resources" / "skins" / "default" / "1080i"
    skin_dir.mkdir(parents=True)
    monkeypatch.setattr(overlay, "get_setting_int", lambda k, d=0: 70 if k == "Overlay_Brightness" else d)
    mgr = overlay.OverlayController.__new__(overlay.OverlayController)
    mgr._write_crt_bezel_xml(str(tmp_path), "overlays/crt.png", (0.2, 0.1, 0.8, 0.9))
    xml_text = (skin_dir / "plugin.video.pseudotv.live.crtbezel.xml").read_text(encoding="utf-8")
    assert "<posx>-16</posx><posy>-16</posy><width>1952</width><height>1112</height>" in xml_text
    assert "<colordiffuse>FFB2B2B2</colordiffuse>" in xml_text


def test_inplace_crt_switch_schedules_aspect_verify(monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import overlay

    mgr = overlay.OverlayController.__new__(overlay.OverlayController)
    mgr._crt_win = MagicMock()
    mgr._crt_tex_path = "/old_crt.png"
    mgr._crt_box = (0.2, 0.1, 0.8, 0.9)
    mgr._crt_idle_bg = "black||1.33|1.000|1.78|"
    mgr._crt_file_path = "/old.mkv"
    mgr._saved_view_mode = None
    scheduled = []
    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay, "xbmcgui", MagicMock())
    monkeypatch.setattr(overlay, "xbmc", MagicMock(getCondVisibility=lambda _c: False))
    monkeypatch.setattr(overlay, "get_setting_bool", lambda k, d=False: True if k == "Verify_Aspect_Ratio" else d)
    monkeypatch.setattr(overlay, "_read_video_aspect", lambda: 1.78)
    monkeypatch.setattr(overlay, "_read_screen_aspect", lambda: 16.0 / 9.0)
    monkeypatch.setattr("resources.lib.duration_parser.get_cached_aspect", lambda _p, **_kw: 0.0)
    monkeypatch.setattr(mgr, "_schedule_aspect_verify", lambda *a: scheduled.append(a))

    new_box = (0.15, 0.05, 0.85, 0.90)
    mgr._open_crt_bezel_window("/new_crt.png", new_box, "SciFi", "/bug.png", file_path="/new_show.mkv")
    assert mgr._crt_file_path == "/new_show.mkv"
    assert mgr._crt_tex_path == "/new_crt.png"
    assert mgr._crt_box == new_box
    assert len(scheduled) == 1 and scheduled[0][0] == "/new_show.mkv"


def test_aspect_cache_scoped_by_overlay_and_meta():
    from resources.lib import duration_parser as dp

    dp.save_cached_aspect("/media/ep1.mkv", 1.33, overlay_path="/crt_a.png", meta_aspect=1.78)
    assert dp.get_cached_aspect("/media/ep1.mkv", overlay_path="/crt_a.png", meta_aspect=1.78) == 1.33
    assert dp.get_cached_aspect("/media/ep1.mkv", overlay_path="/crt_b.png", meta_aspect=1.78) == 0.0
    assert dp.get_cached_aspect("/media/ep1.mkv", overlay_path="/crt_a.png", meta_aspect=1.33) == 0.0


def test_pvr_channel_change_prefers_pvr_name_and_cleans_crt_state(monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import overlay

    mgr = overlay.OverlayController.__new__(overlay.OverlayController)
    mgr._crt_win = MagicMock()
    mgr._crt_tex_path = "/crt.png"
    mgr._crt_box = (0.1, 0.1, 0.9, 0.9)
    mgr._crt_file_path = "/old.mkv"
    mgr._crt_idle_bg = "black"
    mgr._crt_bug_base_pos = (10, 10)
    mgr._aspect_verify_gen = 3
    mgr._saved_view_mode = {"viewmode": "normal"}
    restored = []
    monkeypatch.setattr(mgr, "_restore_overlay_view_box", lambda: restored.append(True))
    mgr._on_crt_window_closed()
    assert mgr._crt_win is None and mgr._crt_file_path == "" and mgr._crt_idle_bg == ""
    assert mgr._aspect_verify_gen == 4 and restored == [True]

    # MemPlayer.onAVStarted must resolve VideoPlayer.ChannelName before stale PROP_ACTIVE_CHANNEL
    seen_queries = []
    mp = overlay.MemPlayer.__new__(overlay.MemPlayer)
    mp.overlay = MagicMock()
    mp.play_gen = 0
    mp._ctx = {}
    mp._ctx_started_at = 0.0
    mp._active_rules = {}
    mp._last_file = ""
    mp._onnext_shown_file = ""
    mp._intro_skipped_file = ""
    mp._replay_prompted_file = ""
    mp._refresh_pvr_kind = lambda: None
    mp.resolve_channel = lambda q: (seen_queries.append(q) or ("ch_b", "Channel B", "", {"disable_overlay": True}))
    monkeypatch.setattr(overlay, "get_property", lambda k: "ch_a" if k == overlay.PROP_ACTIVE_CHANNEL else "")
    monkeypatch.setattr(overlay, "get_info_label", lambda k: "Channel B" if k == "VideoPlayer.ChannelName" else "")
    monkeypatch.setattr(overlay, "set_property", lambda *_a: None)
    monkeypatch.setattr(overlay, "clear_property", lambda *_a: None)
    mp.onAVStarted()
    assert seen_queries == ["Channel B"]
    assert mp._active_rules.get("disable_overlay") is True


def test_crt_back_backgrounds_player_and_restores_on_fullscreen(monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import overlay

    mgr = overlay.OverlayController()
    spec = ("/crt.png", (0.2, 0.1, 0.8, 0.9), "Retro", "/bug.png", "black", "", "/ep.mkv")
    mgr._crt_last_open_args = spec
    fake_win = overlay.CRTBezelWindow(
        "plugin.video.pseudotv.live.crtbezel.xml",
        "/addon",
        tex_path="/crt.png",
        box=(0.2, 0.1, 0.8, 0.9),
        channel_name="Retro",
        on_close=mgr._on_crt_window_closed,
        on_background=mgr._on_crt_window_backgrounded,
    )
    fake_win.close = MagicMock()
    mgr._crt_win = fake_win
    fake_xbmc = MagicMock()
    fake_xbmc.getCondVisibility.return_value = False
    fake_xbmc.Player.return_value.isPlayingVideo.return_value = True
    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay, "xbmc", fake_xbmc)

    fake_win.onAction(92)  # BACK / PREVIOUS_MENU
    fake_xbmc.Player.return_value.stop.assert_not_called()
    assert mgr._crt_win is None
    assert mgr._crt_bg_restore == spec

    # While seekbar/OSD is open or within cooldown, tick() must NOT prematurely steal focus back to CRT
    restored = []
    monkeypatch.setattr(mgr, "_open_crt_bezel_window", lambda *a, **kw: restored.append((a, kw)))
    fake_xbmc.getCondVisibility.side_effect = lambda c: c in ("Window.IsVisible(fullscreenvideo)", "Window.IsVisible(seekbar)")
    mgr._crt_bg_cooldown_until = 0.0
    mgr.tick()
    assert restored == []
    assert mgr._crt_bg_restore == spec

    # When user brings player back to fullscreen focus without OSD/seekbar, tick() restores the CRT overlay
    fake_xbmc.getCondVisibility.side_effect = lambda c: c == "Window.IsVisible(fullscreenvideo)"
    mgr.tick()
    assert mgr._crt_bg_restore is None
    assert len(restored) == 1 and restored[0][0][:4] == spec[:4]

    # Switching to a non-CRT channel via show() must clear _crt_bg_restore so tick() never restores the old CRT
    mgr._crt_bg_restore = spec
    mgr.show(channel_name="Adult Swim", rules={})
    assert mgr._crt_bg_restore is None


def test_crt_up_down_respects_kodi_confirm_channel_switch(monkeypatch):
    from unittest.mock import MagicMock
    import time as _time
    from resources.lib import overlay

    steps = []
    bg_called = []
    fake_xbmc = MagicMock()
    fake_xbmc.getCondVisibility.return_value = True
    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay, "xbmc", fake_xbmc)
    monkeypatch.setattr(overlay, "_kodi_confirm_channel_switch", lambda: True)

    win = overlay.CRTBezelWindow(
        "plugin.video.pseudotv.live.crtbezel.xml",
        "/addon",
        on_step=lambda d: steps.append(d),
        on_background=lambda: bg_called.append(True),
    )
    win.close = MagicMock()
    win.onAction(3)  # UP with confirm-switch ON -> sends Action(Up) on fullscreenvideo, does not step
    deadline = _time.monotonic() + 1.5
    while _time.monotonic() < deadline:
        if any("Action(Up)" in str(c) for c in fake_xbmc.executebuiltin.call_args_list):
            break
        _time.sleep(0.02)
    assert steps == []
    assert bg_called == [True]
    assert any("Action(Up)" in str(c) for c in fake_xbmc.executebuiltin.call_args_list)

    # With confirm-switch OFF -> steps directly
    win._closing = False
    monkeypatch.setattr(overlay, "_kodi_confirm_channel_switch", lambda: False)
    win.onAction(3)
    _time.sleep(0.05)
    assert steps == [1]


def test_dvr_recording_ignores_stale_gui_listitem_meta(monkeypatch):
    from resources.lib import playback

    monkeypatch.setattr(
        playback,
        "get_info_label",
        lambda k: {"ListItem.Title": "Alice", "ListItem.Plot": "Alice plot", "ListItem.EpisodeName": "Alice ep"}.get(k, ""),
    )
    rec = {
        "id": "rec_tz",
        "title": "The Twilight Zone",
        "subtitle": "Time Enough at Last",
        "plot": "Henry Bemis just wants to read.",
        "icon": "/tz.jpg",
        "duration": 1500,
        "path": "/tv/tz_s01e08.mkv",
        "meta": {"season": 1, "episode": 8},
    }
    res = playback.resolve_channel_play(
        "",
        force_vod_path="/tv/tz_s01e08.mkv",
        explicit_seek=120,
        explicit_title="The Twilight Zone",
        ignore_gui_listitem=True,
        recording_meta=rec,
    )
    assert res["title"] == "The Twilight Zone"
    assert res["subtitle"] == "Time Enough at Last"
    assert res["plot"] == "Henry Bemis just wants to read."
    assert res["icon"] == "/tz.jpg"
    assert res["duration"] == 1500
    assert res["seek_seconds"] == 120


def test_context_record_del_matches_pvr_tail_and_m3u_has_tvg_id(monkeypatch):
    import gzip
    import io
    import json
    from resources.lib import context_record, mem_store

    store = mem_store.MemStore()
    store.add_recording("rec_tz", {"id": "rec_tz", "title": "The Twilight Zone (2002)", "path": "/tv/tz.avi", "duration": 30})
    m3u_gz, _ = store.get_m3u()
    m3u = gzip.decompress(m3u_gz).decode("utf-8")
    assert 'tvg-id="rec_tz"' in m3u
    assert "rec_id=rec_tz" in m3u

    calls = []

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *_a):
            return False

    def fake_urlopen(req, timeout=4):
        url = req if isinstance(req, str) else req.full_url
        method = "GET" if isinstance(req, str) else req.get_method()
        calls.append((method, url))
        if method == "GET":
            return _Resp(json.dumps({"recordings": [{"id": "rec_tz", "title": "The Twilight Zone (2002)", "path": "/tv/tz.avi"}]}).encode("utf-8"))
        return _Resp(b'{"ok": true}')

    monkeypatch.setattr(context_record.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(context_record, "notify", lambda *_a: None)
    monkeypatch.setattr(
        context_record,
        "get_info_label",
        lambda k: {
            "ListItem.Title": "Alice s01e01 Pilot",
            "ListItem.FileNameAndPath": "pvr://recordings/tv/active/Recordings/Alice s01e01%20Pilot, TV, 20261223_205300, 202074437-/Recordings/The Twilight Zone (2002).pvr",
        }.get(k, ""),
    )
    context_record.main(["context_record.py", "del"])
    assert ("DELETE", f"{context_record.get_active_proxy_base_url()}/api/recordings/rec_tz") in calls


def test_radio_playlist_forwards_peer_url_and_filters_musicdb(monkeypatch):
    from resources.lib import playback

    seen = []
    monkeypatch.setattr(playback, "IN_KODI", False)
    monkeypatch.setattr(
        playback,
        "fetch_lineup_from_proxy",
        lambda cid, base_url=None, limit=250: (seen.append(("lineup", cid, base_url)) or []),
    )
    monkeypatch.setattr(
        playback,
        "fetch_upnext_from_proxy",
        lambda cid, base_url=None, max_next=20: (
            seen.append(("upnext", cid, base_url)) or ({"path": "musicdb://songs/?xsp=foo"}, [])
        ),
    )
    notified = []
    monkeypatch.setattr(playback, "notify", lambda _t, m: notified.append(m))

    playback.handle_plugin_call(
        ["plugin.py", "-1", "?mode=radio&name=Soul%20Radio&chid=ptv_163&peer=http%3A%2F%2F192.168.0.123%3A50001.pvr"]
    )
    assert ("lineup", "ptv_163", "http://192.168.0.123:50001") in seen
    assert ("upnext", "ptv_163", "http://192.168.0.123:50001") in seen
    assert notified and "Soul Radio" in notified[0] and "ptv_163" not in notified[0]


def test_offline_peer_falls_back_to_epg_plot_meta_and_clean_toast(monkeypatch):
    import time as _time
    from unittest.mock import MagicMock
    from resources.lib import mem_store, playback

    # 1. Clean _error string (no raw WinError/traceback leaked)
    monkeypatch.setattr(playback.urllib.request, "urlopen", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("[WinError 10061] refused")))
    err = playback.fetch_now_playing_from_proxy("ptv_8", base_url="http://192.168.0.123:50001")
    assert err == {"_error": "Remote peer is offline."}

    # 2. When peer is offline but ListItem.Plot has XMLTV item= metadata, playback succeeds from shared path
    now_s = int(_time.time()) - 120
    plot_str = mem_store.encode_plot_meta("Plot text", {"f": "smb://server/TV/Show/ep.mkv", "s": now_s, "e": now_s + 1800, "d": 1800, "t": "Episode 1"})
    monkeypatch.setattr(playback, "IN_KODI", True)
    monkeypatch.setattr(playback, "xbmcgui", MagicMock())
    monkeypatch.setattr(playback, "xbmcplugin", MagicMock())
    monkeypatch.setattr(playback, "get_info_label", lambda k: plot_str if k == "ListItem.Plot" else "")
    monkeypatch.setattr(playback, "set_property", lambda *_a: None)
    monkeypatch.setattr(playback, "clear_property", lambda *_a: None)
    notified = []
    monkeypatch.setattr(playback, "notify", lambda _t, m: notified.append(m))

    playback.handle_plugin_call(
        ["plugin.py", "1", "?mode=live&name=Retro%20TV&chid=ptv_8&peer=http%3A%2F%2F192.168.0.123%3A50001.pvr"]
    )
    assert not notified
    playback.xbmcplugin.setResolvedUrl.assert_called()
    assert playback.xbmcplugin.setResolvedUrl.call_args[0][1] is True


def test_get_cached_peer_now_resolves_offline_peer_programme(tmp_path):
    import time as _time
    from datetime import datetime, timezone
    from resources.lib import db as db_mod, mem_store, multiroom

    db = db_mod.MemDatabase(str(tmp_path / "test.db"))
    now_s = int(_time.time())
    t0 = datetime.fromtimestamp(now_s - 300, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")
    t1 = datetime.fromtimestamp(now_s + 1500, tz=timezone.utc).strftime("%Y%m%d%H%M%S +0000")
    desc = mem_store.encode_plot_meta("Sam &amp; Diane", {"f": "smb://nas/TV/Cheers/s01e01.mkv", "d": 1800, "t": "Cheers"})
    xmltv = (
        f'<tv><programme start="{t0}" stop="{t1}" channel="ptv_11">'
        f"<title>Cheers</title><sub-title>Give Me a Ring Sometime</sub-title>"
        f"<desc>{desc}</desc></programme></tv>"
    )
    db.upsert_peer_feed("http://192.168.0.123:50001", "Living Room", "#EXTM3U", xmltv, "", expires_at=now_s + 1500)
    mgr = multiroom.MultiroomSync(proxy_port=50001, db=db)
    prog = mgr.get_cached_peer_now("http://192.168.0.123:50001", "ptv_11", now_ts=now_s)
    assert prog is not None
    assert prog["path"] == "smb://nas/TV/Cheers/s01e01.mkv"
    assert prog["title"] == "Cheers"
    assert prog["subtitle"] == "Give Me a Ring Sometime"
    # Expired feed is not returned
    db.upsert_peer_feed("http://192.168.0.123:50001", "Living Room", "#EXTM3U", xmltv, "", expires_at=now_s - 10)
    assert mgr.get_cached_peer_now("http://192.168.0.123:50001", "ptv_11", now_ts=now_s) is None


def test_dim_provider_logo_and_offline_provider_icon(monkeypatch):
    import gzip
    from resources.lib import logos, multiroom

    full_bytes, mime = logos.LogoResolver().resolve("provider-logo.png")
    dim_bytes, dim_mime = logos.LogoResolver().resolve("provider-logo-dim.png")
    assert mime == "image/png" and dim_mime == "image/png"
    assert full_bytes[:8] == b"\x89PNG\r\n\x1a\n" and dim_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    assert dim_bytes != full_bytes

    mgr = multiroom.MultiroomSync(proxy_port=50001)
    mgr._known_peer_names["http://192.168.0.123:50001"] = "Living Room"
    base_xml = gzip.compress(b'<?xml version="1.0"?><providerMappings></providerMappings>')

    # Offline + no cached programs -> dimmed provider logo
    monkeypatch.setattr(mgr, "_resolve_lineup_peer_feeds", lambda _k="all": [])
    out_dim = gzip.decompress(mgr.merge_peer_providers(base_xml)).decode("utf-8")
    assert "Living Room" in out_dim and "provider-logo-dim.png" in out_dim

    # Back online -> full color provider logo restored
    monkeypatch.setattr(mgr, "_resolve_lineup_peer_feeds", lambda _k="all": [{"url": "http://192.168.0.123:50001", "name": "Living Room"}])
    out_full = gzip.decompress(mgr.merge_peer_providers(base_xml)).decode("utf-8")
    assert "Living Room" in out_full and "provider-logo.png" in out_full and "provider-logo-dim.png" not in out_full


def test_oled_pixel_shifter_advances_across_ticks(monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import overlay

    monkeypatch.setattr(overlay, "IN_KODI", True)
    now = [1000.0]
    monkeypatch.setattr(overlay.time, "monotonic", lambda: now[0])

    oc = overlay.OverlayController()
    oc._shift_idx = 0
    oc._shift_next = now[0] + overlay._BURN_IN_SHIFT_SEC
    oc._bug_base_pos = (1600, 900)
    oc._crt_bug_base_pos = (1400, 800)
    oc._bug_ctrl = MagicMock()
    oc._vignette_ctrl = MagicMock()
    oc._mst3k_ctrl = MagicMock()
    c300, c400 = MagicMock(), MagicMock()
    crt_win = MagicMock()
    crt_win.getControl.side_effect = lambda cid: c300 if cid == 300 else c400
    oc._crt_win = crt_win

    # Early ticks before 45s must NOT wipe _shift_next or base positions
    now[0] = 1002.0
    oc.tick()
    assert oc._shift_next == 1000.0 + overlay._BURN_IN_SHIFT_SEC
    assert oc._bug_base_pos == (1600, 900)
    assert oc._crt_bug_base_pos == (1400, 800)
    oc._bug_ctrl.setPosition.assert_not_called()

    # Once 45s elapses, controls shift to _BURN_IN_OFFSETS[1] == (8, 4)
    now[0] = 1046.0
    oc.tick()
    dx, dy = overlay._BURN_IN_OFFSETS[1]
    oc._bug_ctrl.setPosition.assert_called_once_with(1600 + dx, 900 + dy)
    oc._vignette_ctrl.setPosition.assert_called_once_with(-16 + dx, -16 + dy)
    oc._mst3k_ctrl.setPosition.assert_called_once_with(-16 + dx, -16 + dy)
    c300.setPosition.assert_called_once_with(-16 + dx, -16 + dy)
    c400.setPosition.assert_called_once_with(1400 + dx, 800 + dy)
    assert oc._shift_idx == 1
    assert oc._shift_next == 1046.0 + overlay._BURN_IN_SHIFT_SEC


def test_crt_mini_osd_transport_buttons(tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import overlay

    box = (0.2, 0.1, 0.8, 0.9)
    rects = overlay.compute_bezel_scaled_rects(box)
    ox, oy, ow, oh = rects["osd"]
    btn_rects = overlay._compute_osd_button_rects(ox, oy, ow, oh)
    assert [r[0] for r in btn_rects] == [510, 511, 512, 513, 514, 515]
    for _cid, bx, by, bw, bh in btn_rects:
        assert bx >= ox and by >= oy + 92
        assert bx + bw <= ox + ow and by + bh <= oy + oh

    mgr = overlay.OverlayController()
    mgr._write_crt_bezel_xml(str(tmp_path), "overlays/crt.png", box)
    xml_path = tmp_path / "resources" / "skins" / "default" / "1080i" / "plugin.video.pseudotv.live.crtbezel.xml"
    xml = xml_path.read_text(encoding="utf-8")
    for cid, label in ((510, "Pause"), (511, "Stop"), (512, "Ch -"), (513, "Ch +"), (514, "Mute"), (515, "Restart")):
        assert f'<control type="button" id="{cid}">' in xml
        assert f"<label>{label}</label>" in xml
    assert '<control type="image" id="503">' in xml
    assert '<control type="label" id="504">' in xml
    assert "<onleft>515</onleft><onright>511</onright>" in xml
    assert '<texturefocus colordiffuse="FF2E86C1">colors/white.png</texturefocus>' in xml

    fake_xbmc = MagicMock()
    monkeypatch.setattr(overlay, "xbmc", fake_xbmc)
    monkeypatch.setattr(overlay, "get_info_label", lambda k: "Back to the Future" if "Title" in k else "00:10")
    monkeypatch.setattr(overlay, "get_info_bool", lambda _k: False)

    closed = []
    restarted = []
    win = overlay.CRTBezelWindow(
        "plugin.video.pseudotv.live.crtbezel.xml",
        "/addon",
        box=box,
        channel_name="Retro",
        on_close=lambda: closed.append(True),
        on_restart=lambda: restarted.append(True),
        get_upnext=lambda: "Up Next: Cheers (1x02)",
    )
    win.close = MagicMock()
    win.setFocusId = MagicMock()
    ctrls = {cid: MagicMock() for cid in (500, 501, 502, 503, 504, 510, 511, 512, 513, 514, 515, 600, 601, 602, 603)}
    ctrls[510].getLabel.return_value = "Pause"
    ctrls[514].getLabel.return_value = "Mute"
    win.getControl = lambda cid: ctrls[cid]

    # OK opens mini-OSD and focuses Play/Pause (510)
    win.onAction(7)
    for cid in (500, 501, 502, 510, 511, 512, 513, 514, 515):
        ctrls[cid].setVisible.assert_called_with(True)
    win.setFocusId.assert_called_with(510)

    # Coming Up Next docks above the open mini-OSD bar
    win.show_scaled_onnext("UP NEXT", "Cheers", "8:30 PM", "/thumb.jpg", duration=5.0)
    nx_pos = ctrls[600].setPosition.call_args[0]
    assert nx_pos[1] < oy

    # Play/Pause and Mute button clicks
    win.onClick(510)
    fake_xbmc.executebuiltin.assert_any_call("Action(PlayPause)")
    win.onClick(514)
    fake_xbmc.executebuiltin.assert_any_call("Action(Mute)")

    # BACK while mini-OSD is open hides mini-OSD without closing bezel window
    win.onAction(92)
    win.close.assert_not_called()
    for cid in (500, 501, 502, 503, 504, 510, 511, 512, 513, 514, 515):
        ctrls[cid].setVisible.assert_called_with(False)

    # Re-open mini-OSD, click Restart (515), then re-open and click Stop (511)
    win.onAction(7)
    win.onClick(515)
    import time as _t
    _t.sleep(0.05)
    assert restarted == [True]
    win.onAction(7)
    win.onClick(511)
    win.close.assert_called_once()
    assert closed == [True]
    fake_xbmc.Player().stop.assert_called_once()


def test_radio_playback_activates_visualisation_once_confirmed(monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import overlay, playback

    calls = []
    # _focus_playback_window(is_audio=True) waits for isPlayingAudio(), ignoring isPlaying() while False
    audio_states = iter([False, False, True])
    fake_player = MagicMock()
    fake_player.isPlaying.return_value = True
    fake_player.isPlayingAudio.side_effect = lambda: next(audio_states, True)
    fake_mon = MagicMock()
    fake_mon.abortRequested.return_value = False
    fake_mon.waitForAbort.return_value = False
    monkeypatch.setattr(playback, "get_monitor", lambda: fake_mon)
    monkeypatch.setattr(playback, "get_info_bool", lambda _k: False)
    monkeypatch.setattr(playback, "execute_builtin", lambda cmd: calls.append(cmd))

    playback._focus_playback_window(fake_player, is_audio=True, timeout_sec=5.0)
    assert calls == ["ActivateWindow(visualisation)"]
    assert fake_player.isPlayingAudio.call_count >= 3

    # MemPlayer.onAVStarted() fires ActivateWindow(visualisation) once and clears the flag
    props = {"radio_activate_vis": "1"}
    ov_calls = []
    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay, "get_property", lambda k: props.get(k, ""))
    monkeypatch.setattr(overlay, "clear_property", lambda k: props.pop(k, None))
    monkeypatch.setattr(overlay, "get_info_bool", lambda _k: False)
    monkeypatch.setattr(overlay, "get_info_label", lambda _k: "")
    monkeypatch.setattr(overlay, "execute_builtin", lambda cmd: ov_calls.append(cmd))

    mp = overlay.MemPlayer()
    mp.overlay = MagicMock()
    mp.isPlayingAudio = lambda: True
    mp.isPlayingVideo = lambda: False

    mp.onAVStarted()
    assert ov_calls == ["ActivateWindow(visualisation)"]
    assert "radio_activate_vis" not in props
    mp.overlay._close_crt_window.assert_called_once()
    mp.overlay.show.assert_not_called()

    # Second track must NOT re-trigger ActivateWindow(visualisation)
    mp.onAVStarted()
    assert ov_calls == ["ActivateWindow(visualisation)"]


def test_streaming_xmltv_and_plain_base64_tokens():
    import gzip
    import hashlib
    import re
    import time
    import xml.etree.ElementTree as ET
    from resources.lib.mem_store import (
        ChannelConfig,
        MemStore,
        decode_item_token,
        encode_item_token,
    )

    # Legacy zlib token remains readable
    legacy_tok = encode_item_token({"c": "ptv_1", "f": "smb://nas/legacy.mkv", "t": "Legacy"})
    assert decode_item_token(legacy_tok) == {"c": "ptv_1", "f": "smb://nas/legacy.mkv", "t": "Legacy"}

    st = MemStore()
    now_ts = int(time.time())
    cfg = ChannelConfig(id="ptv_1", number=1, name="Movies")
    progs = [
        {"start": now_ts, "duration": 1800, "title": "Heat", "plot": "Crime drama", "path": "smb://nas/heat.mkv"},
        {"start": now_ts + 1800, "duration": 1800, "title": "Heat", "plot": "Crime drama", "path": "smb://nas/heat.mkv"},
    ]
    st.upsert_channel(cfg, lineup_items=[], programmes=progs, mark_dirty=False)
    gz, etag = st.get_xmltv(base_url="http://127.0.0.1:50001")
    raw = gzip.decompress(gz)
    assert etag == f'"{hashlib.md5(raw).hexdigest()}"'
    xml_txt = raw.decode("utf-8")
    ET.fromstring(xml_txt)
    m = re.search(r'\[COLOR item="([^"]+)"\]\[/COLOR\]', xml_txt)
    assert m is not None
    decoded = decode_item_token(m.group(1))
    assert decoded["c"] == "ptv_1"
    assert decoded["f"] == "smb://nas/heat.mkv"
    assert decoded["t"] == "Heat"


def test_peer_feed_single_column_projection_and_merge_cache(tmp_path):
    import gzip
    import time
    from resources.lib.db import MemDatabase
    from resources.lib.multiroom import MultiroomSync

    db = MemDatabase(str(tmp_path / "mem.db"))
    exp = int(time.time()) + 3600
    peer_url = "http://192.168.0.53:50001"
    db.upsert_peer_feed(
        peer_url,
        "Bedroom",
        '#EXTM3U\n#EXTINF:-1 tvg-id="ptv_1",Show\nplugin://plugin.video.pseudotv.live/?mode=live&chid=ptv_1.pvr\n',
        '<tv><channel id="ptv_1"><display-name>Show</display-name></channel></tv>',
        '<genres><genre genreId="0x10">Movie</genre></genres>',
        exp,
    )
    f_m3u = db.get_peer_feed(peer_url, feed_kind="m3u")
    assert f_m3u["m3u"] and f_m3u["xmltv"] == "" and f_m3u["genres"] == ""
    f_prov = db.get_peer_feed(peer_url, feed_kind="providers")
    assert f_prov["m3u"] == "" and f_prov["xmltv"] == "" and f_prov["genres"] == ""
    vers = db.get_peer_feed_versions()
    assert peer_url in vers

    mr = MultiroomSync(50001, db=db)
    base_xml = gzip.compress(b'<?xml version="1.0"?><tv></tv>')
    out1 = mr.merge_peer_xmltv(base_xml, base_etag='"e1"')
    out2 = mr.merge_peer_xmltv(base_xml, base_etag='"e1"')
    assert out1 is out2  # served straight from _merged_cache
    assert "peer_" in gzip.decompress(out1).decode("utf-8")
    db.close()


def test_raw_epg_cache_evicted_on_memory_pressure(tmp_path):
    import time
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import ChannelConfig, MemStore

    db = MemDatabase(str(tmp_path / "evict.db"))
    st = MemStore()
    st.attach_db(db)
    now_ts = int(time.time())
    cfg = ChannelConfig(id="ptv_ev", number=1, name="Test")
    progs = [{"start": now_ts + i * 1800, "duration": 1800, "title": f"Ep {i}", "path": f"/m/{i}.mkv"} for i in range(40)]
    st.upsert_channel(cfg, lineup_items=[], programmes=progs, mark_dirty=True)
    db.flush(st)
    _ = st.get_now_playing("ptv_ev", now_ts=now_ts)
    assert "ptv_ev" in st._raw_epg_cache
    st.evict_cold_blobs(max_ram_bytes=0, cold_age_sec=0.0, evict_lineups_after_sec=0.0)
    assert "ptv_ev" not in st._raw_epg_cache
    db.close()


def test_radio_artwork_normalization_and_pack_roundtrip():
    from resources.lib.constants import FLAG_MUSIC, FLAG_RADIO
    from resources.lib.mem_store import StringTable, pack_lineup, unpack_lineup
    from resources.lib.sources import normalize_kodi_item

    raw = {
        "songid": 42,
        "file": "smb://nas/Music/Pink Floyd/Time.mp3",
        "title": "Time",
        "artist": ["Pink Floyd"],
        "albumartist": ["Pink Floyd"],
        "album": "The Dark Side of the Moon",
        "genre": ["Rock", "Progressive Rock"],
        "year": 1973,
        "duration": 413,
        "thumbnail": "image://thumb.jpg/",
        "fanart": "image://fanart.jpg/",
        "art": {
            "artist.fanart": "image://af0.jpg/",
            "artist.fanart1": "image://af1.jpg/",
            "clearlogo": "image://logo.png/",
            "discart": "image://disc.png/",
        },
    }
    item = normalize_kodi_item(raw, default_flags=FLAG_MUSIC | FLAG_RADIO)
    assert item["meta"]["artist"] == "Pink Floyd"
    assert item["meta"]["albumartist"] == "Pink Floyd"
    assert item["meta"]["album"] == "The Dark Side of the Moon"
    assert item["meta"]["songid"] == 42
    assert item["meta"]["fanart"] == "image://af0.jpg/"
    assert item["meta"]["art"]["artist.fanart1"] == "image://af1.jpg/"
    assert item["meta"]["art"]["clearlogo"] == "image://logo.png/"
    assert item["meta"]["art"]["discart"] == "image://disc.png/"

    st = StringTable()
    restored = unpack_lineup(pack_lineup([item], st), st)[0]
    assert restored["meta"]["songid"] == 42
    assert restored["meta"]["album"] == "The Dark Side of the Moon"
    assert restored["meta"]["art"]["discart"] == "image://disc.png/"


def test_build_kodi_music_listitem_sets_full_art_and_dbid(monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import playback

    fake_li = MagicMock()
    fake_mtag = MagicMock()
    fake_li.getMusicInfoTag.return_value = fake_mtag
    fake_gui = MagicMock()
    fake_gui.ListItem.return_value = fake_li
    monkeypatch.setattr(playback, "xbmcgui", fake_gui)

    track = {
        "path": "smb://nas/Music/Time.mp3",
        "title": "Time",
        "subtitle": "Pink Floyd - Time",
        "genre": "Rock / Progressive Rock",
        "duration": 413,
        "icon": "image://thumb.jpg/",
        "meta": {
            "artist": "Pink Floyd",
            "albumartist": "Pink Floyd",
            "album": "The Dark Side of the Moon",
            "year": 1973,
            "songid": 42,
            "fanart": "image://af0.jpg/",
            "art": {
                "artist.fanart1": "image://af1.jpg/",
                "clearlogo": "image://logo.png/",
                "discart": "image://disc.png/",
            },
        },
    }
    playback._build_kodi_music_listitem(track)
    art_arg = fake_li.setArt.call_args[0][0]
    assert art_arg["thumb"] == "image://thumb.jpg/"
    assert art_arg["fanart"] == "image://af0.jpg/"
    assert art_arg["artist.fanart1"] == "image://af1.jpg/"
    assert art_arg["clearlogo"] == "image://logo.png/"
    assert art_arg["discart"] == "image://disc.png/"
    fake_mtag.setArtist.assert_called_once_with("Pink Floyd")
    fake_mtag.setAlbumArtist.assert_called_once_with("Pink Floyd")
    fake_mtag.setAlbum.assert_called_once_with("The Dark Side of the Moon")
    fake_mtag.setGenres.assert_called_once_with(["Rock", "Progressive Rock"])
    fake_mtag.setYear.assert_called_once_with(1973)
    fake_mtag.setDuration.assert_called_once_with(413)
    fake_mtag.setDbId.assert_called_once_with(42, "song")


def test_radio_slideshow_fallback_and_artistslideshow_defer(monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import overlay

    fake_win = MagicMock()
    fake_win.getWidth.return_value = 1920
    fake_win.getHeight.return_value = 1080
    fake_ctrl = MagicMock()
    fake_gui = MagicMock()
    fake_gui.Window.return_value = fake_win
    fake_gui.ControlImage.return_value = fake_ctrl
    now = [2000.0]

    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay, "xbmcgui", fake_gui)
    monkeypatch.setattr(overlay.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(overlay, "get_info_label", lambda k: "image://af0.jpg/" if k == "Player.Art(fanart)" else "")
    monkeypatch.setattr(overlay.KodiRPC, "get_artist_art", classmethod(lambda _cls, _n: ["image://af0.jpg/", "image://af1.jpg/"]))

    oc = overlay.OverlayController()
    # When script.artistslideshow is installed & enabled -> defer completely
    monkeypatch.setattr(overlay, "get_info_bool", lambda _k: True)
    oc.start_radio_slideshow(artist_name="Pink Floyd")
    assert oc._radio_art_ctrl is None
    fake_gui.ControlImage.assert_not_called()

    # When script.artistslideshow is absent -> attach fullscreen slideshow on Window(12006)
    monkeypatch.setattr(overlay, "get_info_bool", lambda _k: False)
    oc.start_radio_slideshow(artist_name="Pink Floyd", interval_sec=12.0)
    fake_gui.Window.assert_called_with(12006)
    assert oc._radio_art_list == ["image://af0.jpg/", "image://af1.jpg/"]
    assert oc._radio_art_ctrl is fake_ctrl

    # Advance 13s -> cycles to second image
    now[0] = 2013.0
    oc.tick()
    fake_ctrl.setImage.assert_called_once_with("image://af1.jpg/", False)

    # hide() cleans up radio slideshow
    oc.hide()
    assert oc._radio_art_ctrl is None
    assert oc._radio_art_list == []


def test_dead_paths_db_lifecycle_and_ttl(tmp_path):
    import time
    from resources.lib.db import MemDatabase

    db = MemDatabase(str(tmp_path / "dead.db"))
    try:
        assert db.load_dead_paths() == set()
        assert db.mark_dead_paths(["smb://nas/a.mp3", "  ", "smb://nas/a.mp3", "smb://nas/b.flac"]) == 2
        assert db.load_dead_paths() == {"smb://nas/a.mp3", "smb://nas/b.flac"}

        # Force old timestamp on a.mp3 to verify TTL pruning
        old_ts = int(time.time()) - 1000
        with db._lock:
            db._conn.execute("UPDATE dead_paths SET flagged_at = ? WHERE path = ?", (old_ts, "smb://nas/a.mp3"))
            db._conn.commit()
            db._dead_paths_cache = None
        assert db.load_dead_paths(max_age_sec=600) == {"smb://nas/b.flac"}

        # Fast-path unmark on unflagged path returns False
        assert db.unmark_dead_path("smb://nas/never.mp3") is False
        assert db.unmark_dead_path("smb://nas/b.flac") is True
        assert db.load_dead_paths() == set()

        db.mark_dead_paths(["smb://nas/c.mp3"])
        # Includes expired a.mp3 still stored in SQLite plus c.mp3
        assert db.clear_dead_paths() == 2
        assert db.load_dead_paths() == set()

        db.mark_dead_paths(["smb://nas/d.mp3"])
        db.wipe_all()
        assert db.load_dead_paths() == set()
    finally:
        db.close()


def test_proxy_lineup_filters_dead_paths_and_api_endpoints(tmp_path):
    import json
    import urllib.request
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import ChannelConfig, MemStore
    from resources.lib.proxy import MemProxyServer

    store = MemStore()
    db = MemDatabase(str(tmp_path / "proxy_dead.db"))
    cfg = ChannelConfig(
        id="ptv_r1",
        number=101,
        name="Test Radio",
        source_type="playlist",
        source_paths=["musicdb://genres/1/"],
        radio=True,
    )
    store.upsert_channel(cfg, lineup_items=[], programmes=[])
    rkey = "radio_lineup:ptv_r1:musicdb://genres/1/:250"
    db.save_library_cache(
        rkey,
        [
            {"path": "smb://nas/alive.mp3", "title": "Alive"},
            {"path": "smb://nas/dead.mp3", "title": "Dead"},
        ],
    )
    proxy = MemProxyServer(store, host="127.0.0.1", port=0, db=db)
    port = proxy.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # POST /api/dead-paths flags dead.mp3
        req = urllib.request.Request(
            f"{base}/api/dead-paths",
            data=json.dumps({"paths": ["smb://nas/dead.mp3"]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        post_res = json.loads(urllib.request.urlopen(req, timeout=3).read().decode("utf-8"))
        assert post_res["ok"] is True
        assert post_res["added"] == 1
        assert post_res["count"] == 1

        # GET /api/dead-paths lists it
        get_res = json.loads(urllib.request.urlopen(f"{base}/api/dead-paths", timeout=3).read().decode("utf-8"))
        assert get_res["paths"] == ["smb://nas/dead.mp3"]

        # GET /lineup/ptv_r1 filters dead.mp3 even from cached library_cache
        lineup_res = json.loads(urllib.request.urlopen(f"{base}/lineup/ptv_r1", timeout=3).read().decode("utf-8"))
        assert [it["path"] for it in lineup_res["items"]] == ["smb://nas/alive.mp3"]

        # DELETE /api/dead-paths clears it
        del_req = urllib.request.Request(f"{base}/api/dead-paths", method="DELETE")
        del_res = json.loads(urllib.request.urlopen(del_req, timeout=3).read().decode("utf-8"))
        assert del_res == {"ok": True, "cleared": 1}
        assert db.load_dead_paths() == set()
    finally:
        proxy.stop()
        db.close()


def test_play_radio_playlist_verifies_first_track_and_respects_nas_safeguard(monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import playback

    items = [
        {"path": "smb://nas/missing1.mp3", "title": "M1"},
        {"path": "smb://nas/missing2.mp3", "title": "M2"},
        {"path": "smb://nas/alive.mp3", "title": "A1"},
        {"path": "smb://nas/later.mp3", "title": "L1"},
    ]
    reported = []
    added_paths = []
    fake_pl = MagicMock()
    fake_pl.add.side_effect = lambda p, _li: added_paths.append(p)
    fake_xbmc = MagicMock()
    fake_xbmc.PLAYLIST_MUSIC = 0
    fake_xbmc.PlayList.return_value = fake_pl
    fake_gui = MagicMock()
    fake_vfs = MagicMock()
    fake_vfs.exists.side_effect = lambda p: p in ("smb://nas/alive.mp3", "smb://nas/later.mp3")

    monkeypatch.setattr(playback, "IN_KODI", True)
    monkeypatch.setattr(playback, "xbmc", fake_xbmc)
    monkeypatch.setattr(playback, "xbmcgui", fake_gui)
    monkeypatch.setattr(playback, "xbmcvfs", fake_vfs)
    monkeypatch.setattr(playback, "fetch_lineup_from_proxy", lambda *_a, **_kw: list(items))
    monkeypatch.setattr(playback, "_build_kodi_music_listitem", lambda trk: MagicMock(title=trk["title"]))
    monkeypatch.setattr(playback, "_focus_playback_window", lambda *_a, **_kw: None)
    monkeypatch.setattr(playback, "report_dead_paths_to_proxy", lambda paths, base_url=None: reported.extend(paths) or True)
    monkeypatch.setattr(playback.random, "shuffle", lambda _lst: None)

    playback.play_radio_playlist("ptv_r1", channel_name="Test Radio")

    assert added_paths[0] == "smb://nas/alive.mp3"
    assert "smb://nas/missing1.mp3" not in added_paths
    assert "smb://nas/missing2.mp3" not in added_paths
    assert reported == ["smb://nas/missing1.mp3", "smb://nas/missing2.mp3"]
    fake_pl.shuffle.assert_not_called()

    # NAS completely unreachable -> do NOT blacklist anything
    reported.clear()
    added_paths.clear()
    fake_vfs.exists.side_effect = lambda _p: False
    playback.play_radio_playlist("ptv_r1", channel_name="Test Radio")
    assert reported == []
    assert len(added_paths) == 4


def test_radio_queue_pruner_removes_missing_upcoming_and_aborts_when_nas_offline(monkeypatch):
    import threading
    from unittest.mock import MagicMock
    from resources.lib import overlay

    dead_reported = []
    removed = []
    fake_pl = MagicMock()
    fake_pl.remove.side_effect = lambda p: removed.append(p)
    fake_xbmc = MagicMock()
    fake_xbmc.PLAYLIST_MUSIC = 0
    fake_xbmc.PlayList.return_value = fake_pl
    fake_vfs = MagicMock()

    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay, "xbmc", fake_xbmc)
    monkeypatch.setattr(overlay, "xbmcvfs", fake_vfs)
    monkeypatch.setattr(overlay, "get_property", lambda k: "ptv_r1" if k == "active_channel" else "")

    def _rpc(method, _params=None):
        if method == "Player.GetProperties":
            return {"position": 0}
        if method == "Playlist.GetItems":
            return {
                "items": [
                    {"file": "smb://nas/current.mp3"},
                    {"file": "smb://nas/good.mp3"},
                    {"file": "smb://nas/dead.mp3"},
                    {"file": "smb://nas/already_verified.mp3"},
                ]
            }
        return {}

    monkeypatch.setattr(overlay.KodiRPC, "call", staticmethod(_rpc))

    player = overlay.MemPlayer(on_dead_paths=lambda ps: dead_reported.extend(ps))
    player.isPlayingAudio = lambda: True
    player.getPlayingFile = lambda: "smb://nas/current.mp3"
    player._verified_audio_paths.add("smb://nas/already_verified.mp3")

    checked = []

    def _exists(p):
        checked.append(p)
        return p != "smb://nas/dead.mp3"

    fake_vfs.exists.side_effect = _exists
    stop_ev = threading.Event()
    monkeypatch.setattr(stop_ev, "wait", lambda _d: False)

    player._prune_radio_queue("ptv_r1", "smb://nas/current.mp3", stop_ev)
    assert removed == ["smb://nas/dead.mp3"]
    assert dead_reported == ["smb://nas/dead.mp3"]
    assert "smb://nas/already_verified.mp3" not in checked
    assert "smb://nas/good.mp3" in player._verified_audio_paths

    # Offline unconfirmed host -> aborts after 5 consecutive failures without blacklisting
    dead_reported.clear()
    removed.clear()
    checked.clear()

    def _rpc_offline(method, _params=None):
        if method == "Player.GetProperties":
            return {"position": 0}
        if method == "Playlist.GetItems":
            return {"items": [{"file": f"smb://other/{i}.mp3"} for i in range(8)]}
        return {}

    monkeypatch.setattr(overlay.KodiRPC, "call", staticmethod(_rpc_offline))
    fake_vfs.exists.side_effect = lambda p: checked.append(p) or False
    player._prune_radio_queue("ptv_r1", "", stop_ev)
    assert dead_reported == []
    assert removed == []
    assert len(checked) == 5


def test_strict_aired_year_enforces_episode_decade():
    from resources.lib import proxy_ui, rules, sources

    ep_87 = sources.normalize_kodi_item(
        {
            "title": "Encounter at Farpoint",
            "showtitle": "Star Trek: The Next Generation",
            "season": 1,
            "episode": 1,
            "year": 1987,
            "firstaired": "1987-09-28",
            "runtime": 2700,
            "file": "smb://nas/tng/s01e01.mkv",
        }
    )
    ep_91 = sources.normalize_kodi_item(
        {
            "title": "Darmok",
            "showtitle": "Star Trek: The Next Generation",
            "season": 5,
            "episode": 2,
            "year": 1987,
            "firstaired": "1991-09-30",
            "runtime": 2700,
            "file": "smb://nas/tng/s05e02.mkv",
        }
    )
    assert ep_87["meta"]["aired_year"] == 1987
    assert ep_91["meta"]["aired_year"] == 1991

    # Default (strict_aired_year=False): uses series premiere year -> keeps both
    default_out = rules.apply_rules(
        [ep_87, ep_91],
        {"year_min": 1980, "year_max": 1989, "deduplicate": False},
    )
    assert [it["subtitle"] for it in default_out] == ["Encounter at Farpoint", "Darmok"]

    # Strict episode air date: enforces 1980-1989 per episode -> keeps only 1987 episode
    strict_out = rules.apply_rules(
        [ep_87, ep_91],
        {"year_min": 1980, "year_max": 1989, "strict_aired_year": True, "deduplicate": False},
    )
    assert [it["subtitle"] for it in strict_out] == ["Encounter at Farpoint"]
    assert 'id="edStrictAiredYear"' in proxy_ui._WEB_MANAGER_HTML
    assert "strict_aired_year" in proxy_ui._WEB_MANAGER_HTML


def test_replay_percentage_zero_disables_prompt_and_crt_xml_skips_unchanged_write(tmp_path, monkeypatch):
    import os
    from resources.lib import overlay

    # 1. _write_crt_bezel_xml skips rewriting when contents are identical
    mgr = overlay.OverlayController()
    mgr._write_crt_bezel_xml(str(tmp_path), "overlays/crt.png", (0.2, 0.1, 0.8, 0.9))
    xml_path = tmp_path / "resources" / "skins" / "default" / "1080i" / "plugin.video.pseudotv.live.crtbezel.xml"
    mtime_1 = os.path.getmtime(xml_path)
    os.utime(xml_path, (mtime_1 - 10, mtime_1 - 10))
    old_mtime = os.path.getmtime(xml_path)
    mgr._write_crt_bezel_xml(str(tmp_path), "overlays/crt.png", (0.2, 0.1, 0.8, 0.9))
    assert os.path.getmtime(xml_path) == old_mtime

    # 2. _OVERLAY_BOX_CACHE caps at 64 entries
    overlay._OVERLAY_BOX_CACHE.clear()
    for i in range(70):
        overlay._OVERLAY_BOX_CACHE[f"k{i}"] = None
    assert overlay.compute_overlay_transparent_box(str(tmp_path / "missing.png")) is None
    assert len(overlay._OVERLAY_BOX_CACHE) == 1

    # 3. Replay_Percentage == 0 sets restart_percentage to "0" (not fallback 85)
    props = {}
    monkeypatch.setattr(overlay, "IN_KODI", True)
    monkeypatch.setattr(overlay, "xbmcgui", None)
    monkeypatch.setattr(overlay, "get_property", lambda k: "ptv_1" if k == overlay.PROP_ACTIVE_CHANNEL else "")
    monkeypatch.setattr(overlay, "set_property", lambda k, v: props.__setitem__(k, v))
    monkeypatch.setattr(overlay, "get_info_label", lambda _k: "")
    monkeypatch.setattr(overlay, "get_setting_int", lambda k, d=0: 0 if k == "Replay_Percentage" else d)
    monkeypatch.setattr(overlay, "get_setting_bool", lambda _k, d=False: d)
    mp = overlay.MemPlayer(resolve_channel=lambda _x: ("ptv_1", "Ch 1", "", {}))
    mp.isPlayingAudio = lambda: False
    mp.isPlayingVideo = lambda: True
    mp.getPlayingFile = lambda: "smb://nas/show.mkv"
    mp.onAVStarted()
    assert props["restart_percentage"] == "0"


def test_db_wipe_all_clears_all_tables_and_kodi_rpc_lru_eviction(tmp_path, monkeypatch):
    import time
    from resources.lib.db import MemDatabase
    from resources.lib.kodi_rpc import KodiRPC

    db = MemDatabase(str(tmp_path / "wipe.db"))
    try:
        db.save_cached_aspect("smb://nas/a.mkv", 1.33)
        db.upsert_peer_feed("http://peer1:50001", "Peer 1", "m3u", "xmltv", "genres", int(time.time()) + 3600)
        db.upsert_peer_logo("peer1_logo", "image/png", b"png")
        db.mark_dead_paths(["smb://nas/dead.mp3"])
        db.wipe_all()
        assert db.get_cached_aspect("smb://nas/a.mkv") == 0.0
        assert db.get_peer_feed("http://peer1:50001") is None
        assert db.get_peer_logo("peer1_logo") is None
        assert db.load_dead_paths() == set()
    finally:
        db.close()

    # LRU eviction on >256 entries keeps recent keys instead of clearing everything
    KodiRPC.clear_cache()
    monkeypatch.setattr("resources.lib.kodi_rpc.execute_jsonrpc", lambda _p: {"result": {"ok": 1}})
    for i in range(260):
        KodiRPC.call("VideoLibrary.GetMovies", {"i": i})
    assert len(KodiRPC._read_cache) == 256
    assert 'VideoLibrary.GetMovies:{"i": 0}' not in KodiRPC._read_cache
    assert 'VideoLibrary.GetMovies:{"i": 259}' in KodiRPC._read_cache
    KodiRPC.clear_cache()


def test_proxy_library_clean_and_ui_audit_controls(tmp_path, monkeypatch):
    import json
    import urllib.request
    from resources.lib import kodi_rpc, proxy_ui
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import MemStore
    from resources.lib.proxy import MemProxyServer

    called_methods = []
    monkeypatch.setattr(
        kodi_rpc.KodiRPC,
        "call",
        classmethod(lambda _cls, m, p=None: called_methods.append((m, p)) or {}),
    )
    store = MemStore()
    db = MemDatabase(str(tmp_path / "clean.db"))
    db.mark_dead_paths(["smb://nas/dead.mp3"])
    proxy = MemProxyServer(store, host="127.0.0.1", port=0, db=db)
    port = proxy.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/library/clean",
            data=json.dumps({"media": "both", "clear_dead_paths": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        res = json.loads(urllib.request.urlopen(req, timeout=3).read().decode("utf-8"))
        assert res == {"ok": True, "cleaned": ["music", "video"]}
        assert [m for m, _ in called_methods] == ["AudioLibrary.Clean", "VideoLibrary.Clean"]
        assert db.load_dead_paths() == set()
    finally:
        proxy.stop()
        db.close()

    html = proxy_ui._WEB_MANAGER_HTML
    for token in (
        "diagDeadPathsOut",
        "diagDeadPathsCount",
        "Decades",
        "Media Sources (Folders)",
        "edLogo",
        "edGuideLabel",
        "edSkipIntroMax",
        "edNum",
        "edExcludeM3u",
        "edExcludeXmltv",
    ):
        assert token in html


def test_edl_parser_and_autotune_discovery(tmp_path, monkeypatch):
    from resources.lib import autotune, edl
    from resources.lib.mem_store import MemStore

    media_file = tmp_path / "show.mkv"
    edl_file = tmp_path / "show.edl"
    edl_file.write_text("# comment\n10.0 95.0 0\n600.0 660.0 3\nbad line\n", encoding="utf-8")
    parsed = edl.parse_edl(str(media_file))
    assert parsed == [(10.0, 95.0, 0), (600.0, 660.0, 3)]
    assert edl.get_edl_midroll_points(str(media_file), duration=1800) == [600]
    assert edl.get_edl_intro_skip_target(str(media_file), pos_sec=12.0, max_window=300) == 95.0

    monkeypatch.setattr(autotune, "_discover_smart_playlists", lambda: [])
    monkeypatch.setattr(autotune.KodiRPC, "get_movie_genres", classmethod(lambda _cls: [{"label": "Action"}]))
    monkeypatch.setattr(autotune.KodiRPC, "get_tv_genres", classmethod(lambda _cls: [{"label": "Comedy"}]))
    monkeypatch.setattr(autotune.KodiRPC, "get_music_genres", classmethod(lambda _cls: []))
    monkeypatch.setattr(autotune.KodiRPC, "get_tvshows", classmethod(lambda _cls, limit=250: [{"title": "Show A", "studio": ["HBO"]}]))
    monkeypatch.setattr(autotune.KodiRPC, "get_movies", classmethod(lambda _cls, limit=250: [{"title": "Movie A", "studio": ["A24"]}]))
    store = MemStore()
    chans = autotune.run_autotune(store, include_seasonal=False)
    assert isinstance(chans, list)
    assert len(store.list_channels()) >= 1


def test_music_genre_rollup_and_library_api_toggle(monkeypatch):
    import json
    import urllib.request
    from urllib.parse import parse_qs, urlparse
    from resources.lib import kodi_rpc, predefined, proxy_ui
    from resources.lib.mem_store import MemStore
    from resources.lib.proxy import MemProxyServer

    raw_genres = [
        "Gangsta Rap;Hip Hop;West Coast Hip Hop",
        "Conscious Hip Hop",
        "Trap",
        "Blue-Eyed Soul",
        "Neo Soul",
        "Bluegrass",
        "Chicago Blues",
        "Pop Punk",
        "Synthwave",
    ]
    rolled = predefined.rollup_music_genres(raw_genres)
    by_name = {r["name"]: r for r in rolled}
    assert "Hip Hop & Rap" in by_name
    assert by_name["Hip Hop & Rap"]["subgenre_count"] == 3
    assert "R&B & Soul" in by_name
    assert by_name["R&B & Soul"]["subgenre_count"] == 2
    assert "Country" in by_name  # Bluegrass -> Country
    assert "Blues" in by_name and by_name["Blues"]["subgenre_count"] == 1  # only Chicago Blues
    assert "Punk" in by_name
    assert "Electronic & Dance" in by_name
    assert len(rolled) < len(raw_genres)

    xsp_url = predefined.make_music_genre_xsp("Hip Hop & Rap", keywords=["hip hop", "rap", "trap"])[0]
    parsed_xsp = json.loads(parse_qs(urlparse(xsp_url).query)["xsp"][0])
    assert "or" in parsed_xsp["rules"]
    assert len(parsed_xsp["rules"]["or"]) == 3

    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_tvshows", classmethod(lambda _cls, limit=250: []))
    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_movie_genres", classmethod(lambda _cls: []))
    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_tv_genres", classmethod(lambda _cls: []))
    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_music_genres", classmethod(lambda _cls: [{"label": g} for g in raw_genres]))
    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_addons", classmethod(lambda _cls, _t="video": []))

    proxy = MemProxyServer(MemStore(), host="127.0.0.1", port=0)
    port = proxy.start()
    try:
        cat_prime = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/library", timeout=3).read().decode("utf-8"))
        assert cat_prime["music_genres_rolled_up"] is True
        assert cat_prime["raw_music_genres_count"] == len(raw_genres)
        assert len(cat_prime["music_genres"]) == len(rolled)

        cat_raw = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/library?raw_music_genres=1", timeout=3).read().decode("utf-8"))
        assert cat_raw["music_genres_rolled_up"] is False
        assert len(cat_raw["music_genres"]) == len(raw_genres)
    finally:
        proxy.stop()

    assert "raw_music_genres" in proxy_ui._WEB_MANAGER_HTML
    assert "toggleRawMusicGenres" in proxy_ui._WEB_MANAGER_HTML


def test_proxy_security_hardening(tmp_path, monkeypatch):
    import base64
    import json
    import os
    import urllib.error
    import urllib.request
    from urllib.parse import quote
    from resources.lib import proxy as proxy_mod
    from resources.lib.mem_store import MemStore

    data_dir = tmp_path / "addon_data"
    outside_dir = tmp_path / "outside"
    data_dir.mkdir()
    outside_dir.mkdir()
    secret_file = outside_dir / "secret.xml"
    secret_file.write_text("<secret>TOPSECRET</secret>", encoding="utf-8")
    outside_img = outside_dir / "pic.png"
    outside_img.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    monkeypatch.setattr(proxy_mod, "get_addon_data_dir", lambda: str(data_dir))
    monkeypatch.setattr(proxy_mod, "translate_path", lambda p: str(data_dir) if p == "special://profile" else p)
    monkeypatch.setattr(proxy_mod, "get_addon_path", lambda: str(data_dir))

    srv = proxy_mod.MemProxyServer(MemStore(), host="127.0.0.1", port=0)
    port = srv.start()
    base = f"http://127.0.0.1:{port}"

    def _status(req):
        try:
            with urllib.request.urlopen(req, timeout=3) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    try:
        # 1. Arbitrary file write blocked on POST /api/youtube/cookies
        bad_cookie_req = urllib.request.Request(
            f"{base}/api/youtube/cookies",
            data=json.dumps({"path": str(outside_dir / "evil.txt"), "content": "x"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        assert _status(bad_cookie_req)[0] == 403

        # Valid .txt inside addon data dir allowed
        good_cookie_req = urllib.request.Request(
            f"{base}/api/youtube/cookies",
            data=json.dumps({"path": str(data_dir / "ok_cookies.txt"), "content": "# Netscape"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        assert _status(good_cookie_req)[0] == 200

        # 2. Custom image preview blocks paths outside allowed roots
        code, _, _ = _status(urllib.request.Request(f"{base}/api/custom-image-preview?path={quote(str(outside_img))}"))
        assert code == 403

        # 3. /api/thumb refuses non-image bytes / outside files (no secret leak)
        code, hdrs, body = _status(urllib.request.Request(f"{base}/api/thumb?url={quote(str(secret_file))}&fallback=Test"))
        assert code == 200
        assert b"TOPSECRET" not in body
        assert hdrs.get("X-Content-Type-Options") == "nosniff"

        # 4. SSRF blocked on /api/peer-proxy (metadata IP, public internet, path traversal)
        assert _status(urllib.request.Request(f"{base}/api/peer-proxy?peer={quote('http://169.254.169.254')}&path=/api/status"))[0] == 403
        assert _status(urllib.request.Request(f"{base}/api/peer-proxy?peer={quote('https://example.com')}&path=/api/status"))[0] == 403
        assert _status(urllib.request.Request(f"{base}/api/peer-proxy?peer={quote('http://192.168.1.50:50001')}&path=/api/../secret"))[0] == 400

        # 5. CSRF Origin check on POST
        csrf_req = urllib.request.Request(
            f"{base}/api/settings",
            data=json.dumps({}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
            method="POST",
        )
        assert _status(csrf_req)[0] == 403

        lan_req = urllib.request.Request(
            f"{base}/api/settings",
            data=json.dumps({}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
            method="POST",
        )
        code, hdrs, _ = _status(lan_req)
        assert code == 200
        assert hdrs.get("Access-Control-Allow-Origin") == f"http://127.0.0.1:{port}"

        # 6. Oversized JSON payload rejected with 413
        big_req = urllib.request.Request(
            f"{base}/api/settings",
            data=b"{}",
            headers={"Content-Type": "application/json", "Content-Length": str(25 * 1024 * 1024)},
            method="POST",
        )
        assert _status(big_req)[0] == 413

        # 7. /api/cache/sync refuses non-image extension (.py) in ai_logos
        sync_req = urllib.request.Request(
            f"{base}/api/cache/sync",
            data=json.dumps({"ai_logos": {"evil.py": base64.b64encode(b"print(1)").decode("ascii")}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        code, _, raw = _status(sync_req)
        assert code == 200
        assert json.loads(raw.decode("utf-8"))["ai_logos"] == 0
        assert not os.path.exists(data_dir / "ai_logos" / "evil.py")
    finally:
        srv.stop()


def test_trakt_401_auto_refresh_and_mdblist_429_cooldown(monkeypatch):
    import io
    import json
    import urllib.error
    from resources.lib import mdblist, trakt

    settings = {
        "Trakt_Client_ID": "cid123",
        "Trakt_Client_Secret": "sec123",
        "Trakt_Access_Token": "expired_tok",
        "Trakt_Refresh_Token": "ref_tok",
    }
    monkeypatch.setattr(trakt, "get_setting", lambda k, d="": settings.get(k, d))
    monkeypatch.setattr(trakt, "set_setting", lambda k, v: settings.__setitem__(k, v))
    trakt._MEM_CACHE.clear()
    trakt.set_trakt_db(None)

    calls = []

    class _FakeResp:
        def __init__(self, obj):
            self._buf = json.dumps(obj).encode("utf-8")

        def read(self):
            return self._buf

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    def _fake_trakt_open(req, timeout=8.0):
        calls.append((req.full_url, req.get_header("Authorization")))
        if req.full_url.endswith("/oauth/token"):
            return _FakeResp({"access_token": "fresh_tok", "refresh_token": "fresh_ref"})
        if req.get_header("Authorization") == "Bearer fresh_tok":
            return _FakeResp([{"title": "Recovered"}])
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))

    monkeypatch.setattr(trakt.urllib.request, "urlopen", _fake_trakt_open)
    data = trakt._trakt_get("/users/me/watchlist")
    assert data == [{"title": "Recovered"}]
    assert settings["Trakt_Access_Token"] == "fresh_tok"
    assert settings["Trakt_Refresh_Token"] == "fresh_ref"
    assert len(calls) == 3

    # MDBList 429 cooldown prevents hammering API
    mdblist._MEM_CACHE.clear()
    mdblist._RATE_LIMITED_UNTIL = 0.0
    mdb_hits = []

    def _fake_mdb_open(req, timeout=10):
        mdb_hits.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "90"}, io.BytesIO(b""))

    monkeypatch.setattr(mdblist.urllib.request, "urlopen", _fake_mdb_open)
    assert mdblist._mdblist_api_get("https://api.mdblist.com/lists/top?apikey=k") is None
    assert mdblist._mdblist_api_get("https://api.mdblist.com/lists/top?apikey=k") is None
    assert len(mdb_hits) == 1
    assert mdblist._RATE_LIMITED_UNTIL > 0
    mdblist._RATE_LIMITED_UNTIL = 0.0


def test_new_channel_rules_resolution_studios_only_watched_daypart(monkeypatch):
    import time
    from resources.lib import rules

    items = [
        {"title": "A", "duration": 1800, "meta": {"playcount": 1, "resolution": "4k", "studio": "HBO", "mpaa": "TV-MA"}},
        {"title": "B", "duration": 1800, "meta": {"playcount": 0, "resolution": "720p", "studio": "Hallmark", "mpaa": "G"}},
        {"title": "C", "duration": 1800, "meta": {"playcount": 2, "resolution": "1080p", "studio": "A24", "mpaa": "PG"}},
    ]
    assert [i["title"] for i in rules.apply_rules(items, {"only_watched": True, "deduplicate": False})] == ["A", "C"]
    assert [i["title"] for i in rules.apply_rules(items, {"min_resolution": "1080p", "deduplicate": False})] == ["A", "C"]
    assert [i["title"] for i in rules.apply_rules(items, {"max_resolution": "720p", "deduplicate": False})] == ["B"]
    assert [i["title"] for i in rules.apply_rules(items, {"include_studios": ["HBO", "A24"], "deduplicate": False})] == ["A", "C"]
    assert [i["title"] for i in rules.apply_rules(items, {"exclude_studios": "Hallmark", "deduplicate": False})] == ["A", "C"]

    fake_tm = time.struct_time((2026, 12, 27, 10, 0, 0, 6, 361, 0))
    monkeypatch.setattr(rules.time, "localtime", lambda *_a: fake_tm)
    dp_out = rules.apply_rules(items, {"daypart": "day_family", "deduplicate": False})
    assert "A" not in [i["title"] for i in dp_out]


def test_ai_channel_pack_and_new_ui_controls(monkeypatch):
    import json
    import urllib.request
    from resources.lib import intergration, proxy_ui
    from resources.lib.mem_store import MemStore
    from resources.lib.proxy import MemProxyServer

    monkeypatch.setattr(intergration, "is_ai_enabled", lambda: False)
    monkeypatch.setattr(intergration, "_collect_library_summary", lambda: {"genres": ["Sci-Fi"]})
    monkeypatch.setattr(
        intergration,
        "generate_channel_locally",
        lambda p: {"name": p[:24], "groups": ["Sci-Fi"], "source_type": "predefined", "source_paths": ["videodb://movies/genres/"], "rules": {}},
    )
    pack = intergration.generate_channel_pack("90s sci-fi", count=3)
    assert pack["ok"] is True
    assert pack["used_local_fallback"] is True
    assert len(pack["channels"]) == 3

    srv = MemProxyServer(MemStore(), host="127.0.0.1", port=0)
    port = srv.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/ai/pack",
            data=json.dumps({"prompt": "90s sci-fi", "count": 3}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        res = json.loads(urllib.request.urlopen(req, timeout=3).read().decode("utf-8"))
        assert res["ok"] is True
        assert len(res["channels"]) == 3
    finally:
        srv.stop()

    html = proxy_ui._WEB_MANAGER_HTML
    for tok in (
        "chHealthBadge",
        "cloneChannelById",
        "copyChannelPreset",
        "pasteChannelPreset",
        "edOnlyWatched",
        "edMinRes",
        "edMaxRes",
        "edIncStudios",
        "edExcStudios",
        "edDaypart",
        "edPin",
        "generateAiPack",
    ):
        assert tok in html


def test_seasonal_icons_international_holidays_and_rich_pool(monkeypatch):
    import datetime
    import json
    import os
    from urllib.parse import urlparse
    from resources.lib import seasonal

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    seasons = json.load(open(os.path.join(root, "remotes", "seasons.json"), encoding="utf-8"))
    holidays = json.load(open(os.path.join(root, "remotes", "holidays.json"), encoding="utf-8"))
    total = 0
    for _m, days in seasons.items():
        for _d, val in days.items():
            total += 1
            assert str(val.get("name") or "").strip()
            logo = str(val.get("logo") or "").strip()
            assert urlparse(logo).netloc.lower() in seasonal._TRUSTED_LOGO_HOSTS
            kw = str(val.get("keyword") or "").strip()
            if kw:
                assert kw in holidays
    assert total == 366

    # Movable international & fandom holidays
    assert seasonal.check_movable_holiday(datetime.date(2026, 2, 17))["keyword"] == "lunar_new_year"
    assert seasonal.check_movable_holiday(datetime.date(2026, 9, 19))["keyword"] == "batman_day"
    assert seasonal.check_movable_holiday(datetime.date(2026, 11, 8))["keyword"] == "diwali"
    assert seasonal.check_movable_holiday(datetime.date(2026, 5, 18))["keyword"] == "victoria_day"
    assert seasonal.check_movable_holiday(datetime.date(2026, 2, 17)) is not None

    # Broken/hotlink-blocked icons are replaced cleanly
    san = seasonal._sanitize_seasonal_logo("https://pngimg.com/uploads/bad.png", "Halloween Night", ["Horror"])
    assert "cdn.jsdelivr.net" in san and "1f383.png" in san

    # Rich pool cascade + tvshow matching in Tier 1B
    ep_filters = []

    def _fake_get_movies(limit=120, kodi_filter=None, sort=None):
        return [{"title": f"M{i}", "file": f"smb://nas/m{i}.mkv", "runtime": 5400} for i in range(6)]

    def _fake_get_episodes(limit=120, kodi_filter=None, sort=None):
        ep_filters.append(kodi_filter)
        return [{"title": f"E{i}", "showtitle": "Show", "file": f"smb://nas/e{i}.mkv", "runtime": 2700} for i in range(2)]

    monkeypatch.setattr(seasonal.KodiRPC, "get_movies", classmethod(lambda _cls, **kw: _fake_get_movies(**kw)))
    monkeypatch.setattr(seasonal.KodiRPC, "get_episodes", classmethod(lambda _cls, **kw: _fake_get_episodes(**kw)))
    monkeypatch.setattr(seasonal, "_load_holiday_query_spec", lambda _kw: None)

    items = seasonal.fetch_seasonal_items_for_theme(
        {"keyword": "test", "keywords": ["Ghost"], "genres": ["Horror"]},
        limit=120,
    )
    assert len(items) >= 8
    assert any(
        isinstance(f, dict)
        and any(cond.get("field") == "tvshow" for cond in f.get("or", []))
        for f in ep_filters
    )


def test_movable_holidays_have_rich_movie_tv_plot_specs():
    import datetime
    import json
    import os
    from resources.lib import seasonal

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    holidays = json.load(open(os.path.join(root, "remotes", "holidays.json"), encoding="utf-8"))
    expected = (
        "friday13",
        "thanksgiving_day",
        "easter",
        "mothers_day",
        "fathers_day",
        "memorial_day",
        "labor_day",
        "lunar_new_year",
        "mardi_gras",
        "victoria_day",
        "batman_day",
        "diwali",
        "hanukkah",
    )
    for kw in expected:
        assert kw in holidays
        spec = holidays[kw]
        assert spec.get("episodes") and spec.get("movies")
        ep_fields = {c["field"] for c in spec["episodes"][0]["filter"]["and"][0]["or"]}
        mv_fields = {c["field"] for c in spec["movies"][0]["filter"]["and"][0]["or"]}
        assert {"tvshow", "title", "plot"} <= ep_fields
        assert {"title", "plot"} <= mv_fields

    # Dynamic date resolution (Friday the 13th, Thanksgiving, Labor Day)
    for d in (datetime.date(2026, 2, 13), datetime.date(2026, 3, 13), datetime.date(2026, 11, 13)):
        theme = seasonal.resolve_theme_for_date(d)
        assert theme["tier"] == "movable" and theme["keyword"] == "friday13"
    tg = seasonal.resolve_theme_for_date(datetime.date(2026, 11, 26))
    assert tg["tier"] == "movable" and tg["keyword"] == "thanksgiving_day"
    ld = seasonal.resolve_theme_for_date(datetime.date(2026, 9, 7))
    assert ld["tier"] == "movable" and ld["keyword"] == "labor_day"


def test_seasonal_twemoji_default_and_specific_clearlogo_match(monkeypatch):
    import json
    import os
    from resources.lib import seasonal

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    seasons = json.load(open(os.path.join(root, "remotes", "seasons.json"), encoding="utf-8"))
    for _m, days in seasons.items():
        for _d, val in days.items():
            assert str(val.get("logo") or "").startswith(seasonal._TWEMOJI + "/")

    seasonal._HQ_LOGO_CACHE.clear()
    fake_movies = [
        {"title": "Halloween", "art": {"thumb": "image://hal_thumb.jpg/"}},
        {"title": "Friday the 13th", "art": {"clearlogo": "image://f13_logo.png/"}},
    ]
    monkeypatch.setattr(seasonal.KodiRPC, "get_tvshows", classmethod(lambda _cls, limit=80: []))
    monkeypatch.setattr(seasonal.KodiRPC, "get_movies", classmethod(lambda _cls, limit=80: fake_movies))

    # Generic themes stay on Twemoji (no clearlogo override)
    assert seasonal._match_hq_library_logo(["Halloween", "Ghost"], "Halloween Night") == ""
    assert seasonal._match_hq_library_logo(["Summer", "Action"], "Summer Blockbusters") == ""

    # Specific title with clearlogo upgrades from emoji to /api/thumb clearlogo
    got = seasonal._match_hq_library_logo(["Friday the 13th", "Slasher"], "Friday the 13th Slasher Marathon")
    assert got.startswith("/api/thumb?url=") and "f13_logo.png" in got
    # Birthdays and international holidays stay on transparent Twemoji
    assert seasonal._match_hq_library_logo(["Batman"], "Tom Hanks's Birthday!") == ""
    assert seasonal._match_hq_library_logo(["Bastille"], "Bastille Day") == ""
    assert "1f382.png" in seasonal._sanitize_seasonal_logo("", "Tom Hanks's Birthday!", [])
    # Character themes fall back to trait-matched Twemoji when no clearlogo matches
    assert "1f987.png" in seasonal._sanitize_seasonal_logo("", "Batman Day", [])
    seasonal._HQ_LOGO_CACHE.clear()


def test_web_manager_js_syntax_and_unique_html_ids(tmp_path):
    import re
    import shutil
    import subprocess
    from resources.lib import proxy_ui

    html = proxy_ui._WEB_MANAGER_HTML
    html_part = html.split("<script>", 1)[0]
    ids = re.findall(r'\bid="([^"]+)"', html_part)
    dups = sorted({x for x in ids if ids.count(x) > 1})
    assert dups == [], f"Duplicate HTML IDs: {dups}"

    node = shutil.which("node")
    if node:
        m = re.search(r"<script>(.*?)</script>", html, re.S)
        assert m is not None
        js_file = tmp_path / "web_manager_check.js"
        js_file.write_text(m.group(1), encoding="utf-8")
        res = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr


def test_server_saved_presets_and_bulk_ui(tmp_path):
    import json
    import urllib.request
    from resources.lib import proxy_ui
    from resources.lib.db import MemDatabase
    from resources.lib.mem_store import MemStore
    from resources.lib.proxy import MemProxyServer

    db = MemDatabase(str(tmp_path / "presets.db"))
    srv = MemProxyServer(MemStore(), host="127.0.0.1", port=0, db=db)
    port = srv.start()
    base = f"http://127.0.0.1:{port}"
    try:
        post_req = urllib.request.Request(
            f"{base}/api/presets",
            data=json.dumps(
                {"name": "default", "rules": {"strict_aired_year": True, "year_min": 1980}, "filler_mode": "auto"}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        post_res = json.loads(urllib.request.urlopen(post_req, timeout=3).read().decode("utf-8"))
        assert post_res["ok"] is True
        assert post_res["presets"]["default"]["rules"]["strict_aired_year"] is True

        get_res = json.loads(urllib.request.urlopen(f"{base}/api/presets", timeout=3).read().decode("utf-8"))
        assert get_res["presets"]["default"]["filler_mode"] == "auto"

        del_req = urllib.request.Request(f"{base}/api/presets/default", method="DELETE")
        del_res = json.loads(urllib.request.urlopen(del_req, timeout=3).read().decode("utf-8"))
        assert del_res == {"ok": True, "deleted": "default"}

        get_after = json.loads(urllib.request.urlopen(f"{base}/api/presets", timeout=3).read().decode("utf-8"))
        assert "default" not in get_after["presets"]
    finally:
        srv.stop()
        db.close()

    html = proxy_ui._WEB_MANAGER_HTML
    for tok in (
        "chBulkBar",
        "bulkApplyPreset",
        "bulkDeleteChannels",
        "bulkToggleEnabled",
        "bulkRebuildChannels",
        "/api/presets",
        "edPresetSelect",
        "bulkPresetSelect",
        "loadSavedPresets",
        "deleteSelectedPreset",
        "reorderChannelsByDrop",
        "addEventListener('keydown'",
    ):
        assert tok in html


def test_get_month_calendar_loads_seasons_json_once(monkeypatch):
    from resources.lib import seasonal

    load_calls = []
    orig_loader = seasonal._load_seasons_json

    def _counting_loader():
        load_calls.append(1)
        return orig_loader()

    monkeypatch.setattr(seasonal, "_load_seasons_json", _counting_loader)
    monkeypatch.setattr(seasonal, "_match_hq_library_logo", lambda *_a, **_kw: "")
    cal = seasonal.get_month_calendar(2026, 10)
    assert len(cal["days"]) >= 28
    assert len(load_calls) == 1


def test_kodi_path_substitution_smart_playlists(tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from resources.lib import autotune, kodi_compat, kodi_rpc, sources, xsp
    from resources.lib.mem_store import MemStore
    from resources.lib.proxy import MemProxyServer

    profile_dir = tmp_path / "profile"
    sub_root = tmp_path / "shared_playlists"
    (profile_dir).mkdir()
    (sub_root / "video").mkdir(parents=True)
    (sub_root / "music").mkdir(parents=True)
    (profile_dir / "advancedsettings.xml").write_text(
        "<advancedsettings><pathsubstitution><substitute>"
        f"<from>special://profile/playlists</from><to>{sub_root}</to>"
        "</substitute></pathsubstitution></advancedsettings>",
        encoding="utf-8",
    )
    (sub_root / "video" / "80s.xsp").write_text(
        '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
        '<smartplaylist type="episodes"><name>80s Sitcoms</name><match>all</match><limit>25</limit>'
        '<rule field="year" operator="lessthan"><value>1990</value></rule></smartplaylist>',
        encoding="utf-8",
    )
    (sub_root / "music" / "chill.m3u").write_text("#EXTM3U\n#EXTINF:180,Track 1\nsmb://nas/track1.mp3\n", encoding="utf-8")

    kodi_compat._PATH_SUB_CACHE = None
    monkeypatch.setattr(
        kodi_compat,
        "_raw_translate_path",
        lambda p: str(profile_dir / p[len("special://profile/") :]) if p.startswith("special://profile/") else p,
    )

    assert xsp.load_xsp_file("special://profile/playlists/video/80s.xsp")["name"] == "80s Sitcoms"
    assert xsp.load_xsp_file("special://profile/playlists/video/80s.xsp")["limit"] == 25
    m3u_items = sources.parse_basic_playlist_file("special://profile/playlists/music/chill.m3u")
    assert len(m3u_items) == 1 and m3u_items[0]["path"] == "smb://nas/track1.mp3"

    auto_pls = autotune._discover_smart_playlists()
    assert any(p["name"] == "80s Sitcoms" and p["path"] == "special://profile/playlists/video/80s.xsp" for p in auto_pls)

    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_tvshows", classmethod(lambda _cls, limit=250: []))
    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_movie_genres", classmethod(lambda _cls: []))
    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_tv_genres", classmethod(lambda _cls: []))
    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_music_genres", classmethod(lambda _cls: []))
    monkeypatch.setattr(kodi_rpc.KodiRPC, "get_addons", classmethod(lambda _cls, _t="video": []))

    cat = MemProxyServer(MemStore(), host="127.0.0.1", port=0)._build_library_catalog()
    assert any(p["name"] == "80s Sitcoms" for p in cat["playlists"])
    assert any(p["name"] == "chill" and p["source_type"] == "playlist" for p in cat["playlists"])

    # Also verify Kodi xbmcvfs VFS fallback (e.g. smb:// substitution where local os.path is False)
    fake_vfs = MagicMock()
    fake_vfs.listdir.side_effect = lambda p: ([], ["nas_list.xsp"]) if p == "special://profile/playlists/video" else ([], [])
    fake_fh = MagicMock()
    fake_fh.readBytes.return_value = b'<smartplaylist type="movies"><name>NAS Movies</name><limit>50</limit></smartplaylist>'
    fake_vfs.File.return_value = fake_fh
    monkeypatch.setattr(kodi_compat, "IN_KODI", True)
    monkeypatch.setattr(kodi_compat, "xbmcvfs", fake_vfs)
    monkeypatch.setattr(kodi_compat, "_raw_translate_path", lambda _p: "")
    kodi_compat._PATH_SUB_CACHE = None

    assert kodi_compat.vfs_listdir("special://profile/playlists/video") == ([], ["nas_list.xsp"])
    assert xsp.load_xsp_file("special://profile/playlists/video/nas_list.xsp")["limit"] == 50
    kodi_compat._PATH_SUB_CACHE = None


def test_recommend_from_prompt_filters_and_exclusions():
    from resources.lib.trakt import recommend_from_prompt

    movies = [
        {"title": "Modern Sci-Fi", "year": 2020, "genre": ["Sci-Fi"], "rating": 8.2, "runtime": 6600, "streamdetails": {"video": [{"width": 3840, "height": 2160}]}, "file": "/m/scifi4k.mkv"},
        {"title": "HD Drama", "year": 2018, "genre": ["Drama"], "rating": 7.5, "runtime": 6000, "streamdetails": {"video": [{"width": 1920, "height": 1080}]}, "file": "/m/drama1080.mkv"},
        {"title": "Action Classic", "year": 1995, "genre": ["Action"], "rating": 7.9, "runtime": 6300, "streamdetails": {"video": [{"width": 1280, "height": 720}]}, "file": "/m/act95.mkv"},
        {"title": "Action Horror", "year": 1994, "genre": ["Action", "Horror"], "rating": 7.1, "runtime": 5800, "streamdetails": {"video": [{"width": 1280, "height": 720}]}, "file": "/m/ah94.mkv"},
    ]
    res_after = recommend_from_prompt("movies after 2015", kodi_movies=movies, kodi_shows=[])
    assert {p["title"] for p in res_after["picks"]} == {"Modern Sci-Fi", "HD Drama"}
    assert res_after["total_matched"] == 2

    res_1080 = recommend_from_prompt("1080p movies", kodi_movies=movies, kodi_shows=[])
    assert {p["title"] for p in res_1080["picks"]} == {"Modern Sci-Fi", "HD Drama"}

    res_excl = recommend_from_prompt("90s action no horror", kodi_movies=movies, kodi_shows=[])
    assert [p["title"] for p in res_excl["picks"]] == ["Action Classic"]
    assert res_excl["suggested_channel"]["rules"]["exclude_genres"] == ["Horror"]

    res_rat = recommend_from_prompt("highly rated movies", kodi_movies=movies, kodi_shows=[])
    assert res_rat["total_matched"] == 4


def test_maybe_materialize_mixed_playlist_flags(tmp_path, monkeypatch):
    from unittest.mock import patch
    from resources.lib import kodi_compat, proxy
    from resources.lib.constants import FLAG_EPISODE, FLAG_MOVIE
    from resources.lib.mem_store import ChannelConfig

    monkeypatch.setattr(kodi_compat, "get_addon_data_dir", lambda: str(tmp_path))
    cfg = ChannelConfig(
        id="ai_mix_1",
        number=10,
        name="Mixed Chronological",
        groups=["AI Curated"],
        source_type="ai",
        source_paths=[],
        rules={"order": "default", "ai_items": [{"type": "movie", "title": "M1"}, {"type": "episode", "title": "E1"}]},
    )
    matched = [
        {"title": "M1", "path": "/m/m1.mkv", "duration": 5400, "flags": FLAG_MOVIE, "genre": "Sci-Fi"},
        {"title": "Show", "subtitle": "E1", "path": "/tv/e1.mkv", "duration": 2700, "flags": FLAG_EPISODE, "genre": "Sci-Fi"},
    ]
    with patch("resources.lib.trakt.match_trakt_items_to_kodi", return_value=(matched, {})):
        proxy._maybe_materialize_mixed_playlist(cfg)

    assert cfg.source_type == "playlist"
    assert len(cfg.source_paths) == 1
    assert cfg.source_paths[0].endswith(".m3u")
    assert "ai_items" not in cfg.rules
    assert cfg.rules["order"] == "default"
    content = open(cfg.source_paths[0], encoding="utf-8").read()
    assert content.index("/m/m1.mkv") < content.index("/tv/e1.mkv")


def test_peer_lineup_sync_opt_in_and_probe(tmp_path):
    import json
    import urllib.error
    import urllib.request
    from io import BytesIO
    from unittest.mock import patch
    from resources.lib import multiroom, proxy
    from resources.lib.mem_store import MemStore

    class _FakeResp:
        def __init__(self, payload, status=200):
            self._buf = BytesIO(json.dumps(payload).encode("utf-8"))
            self.status = status
        def read(self):
            return self._buf.read()
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    with patch.object(urllib.request, "urlopen", return_value=_FakeResp({"uptime_sec": 60, "memory": {"channels": 5}, "peer_lineup_sync": True})):
        st, _d, stats = multiroom.probe_peer_details({"url": "http://192.168.1.99:50001"})
    assert st == "online"
    assert stats["peer_lineup_sync"] is True

    store = MemStore()
    srv = proxy.MemProxyServer(store=store, host="127.0.0.1", port=0)
    port = srv.start()
    try:
        body = json.dumps({"peer_clone": True, "upserts": [], "deletes": []}).encode("utf-8")
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/channels/batch", data=body, headers={"Content-Type": "application/json"}, method="POST")
        with patch("resources.lib.proxy.get_setting_bool", return_value=False):
            try:
                urllib.request.urlopen(req, timeout=5)
                assert False, "Expected 403 when Enable_Peer_Lineup_Sync is False"
            except urllib.error.HTTPError as exc:
                assert exc.code == 403
        with patch("resources.lib.proxy.get_setting_bool", return_value=True):
            with urllib.request.urlopen(req, timeout=5) as r:
                assert r.status == 200
    finally:
        srv.stop()


def test_builder_deterministic_daily_seed():
    import zlib
    from unittest.mock import patch
    from resources.lib.builder import ChannelBuilder
    from resources.lib.mem_store import ChannelConfig, MemStore

    store = MemStore()
    cfg = ChannelConfig(id="ptv_seed_1", number=1, name="Seeded", source_type="library", source_paths=["movies"], rules={"order": "random"})
    sample_items = [{"title": f"M{i}", "path": f"/m/{i}.mkv", "duration": 3600} for i in range(6)]
    fixed_now = 1_700_000_000
    expected_seed = zlib.crc32(f"{cfg.id}:{int(fixed_now // 86400)}".encode("utf-8"))

    b = ChannelBuilder(store=store, db=None)
    seen_seeds = []
    with (
        patch("resources.lib.builder.fetch_source_items", return_value=list(sample_items)),
        patch("resources.lib.builder.time.time", return_value=fixed_now),
        patch("resources.lib.builder.apply_rules", side_effect=lambda items, r: (seen_seeds.append(r.get("seed")), list(items))[1]),
        patch("resources.lib.builder.build_schedule", return_value=[]),
        patch("resources.lib.builder.get_setting_bool", return_value=True),
        patch("resources.lib.builder.get_setting_int", return_value=1),
    ):
        b.build_channel(cfg, force_refresh=True)
    assert seen_seeds == [expected_seed]

















