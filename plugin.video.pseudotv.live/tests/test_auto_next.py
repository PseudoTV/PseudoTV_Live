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
    assert 'catchup="vod" catchup-days="-1"' in m3u_txt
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
    assert 'id="pane-about"' in _WEB_MANAGER_HTML
    assert "switchTab('about'" in _WEB_MANAGER_HTML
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
