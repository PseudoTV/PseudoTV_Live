# -*- coding: utf-8 -*-
"""Unit tests for upgraded local rule parsing and standalone stdio MCP server."""

from __future__ import annotations

import http.server
import json
import sys
import threading
from pathlib import Path

from resources.lib.intergration import generate_channel_locally

_TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import pseudotv_mcp  # noqa: E402


def test_generate_channel_locally_extracts_extended_rules():
    spec = generate_channel_locally(
        "90s comedy movies no horror after 9pm on weekends PG 30 min short with bumpers and ads"
    )
    assert spec is not None
    r = spec["rules"]
    assert "Comedy" in (r.get("include_genres") or [])
    assert "Horror" in (r.get("exclude_genres") or [])
    assert r["year_min"] == 1990 and r["year_max"] == 1999
    assert r["active_hours"] == "21:00-02:00"
    assert r["daypart"] == "night_mature"
    assert r["days_of_week"] == "sat,sun"
    assert r["rating_max"] == "PG"
    assert r["grid_align_min"] == 30
    assert r["order"] == "duration"
    assert "bumper" in spec["filler_mode"] and "commercial" in spec["filler_mode"]


def test_mcp_server_initialize_list_and_call():
    class _Handler(http.server.BaseHTTPRequestHandler):
        def _send_json(self, code, payload):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):  # noqa: N802
            if self.path == "/api/status":
                self._send_json(200, {"version": "0.9.9j", "system": {"friendly_name": "TestBox"}})
            elif self.path == "/api/channels":
                self._send_json(200, {"channels": [{"id": "c1", "number": 1, "name": "Sci-Fi"}]})
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if self.path == "/api/settings":
                self._send_json(200, {"ok": True, "updated": data})
            elif self.path == "/api/channels/batch":
                self._send_json(200, {"ok": True, "upserted": len(data.get("upserts") or []), "deleted": len(data.get("deletes") or [])})
            elif self.path == "/api/rebuild":
                self._send_json(200, {"ok": True, "channel_id": data.get("channel_id")})
            elif self.path == "/api/kodi/rpc":
                allowed = (
                    "Player.", "Application.", "Input.", "GUI.", "VideoLibrary.", "AudioLibrary.",
                    "PVR.", "Playlist.", "Addons.", "Settings.", "JSONRPC.",
                    "Files.GetDirectory", "Files.GetSources", "System.GetProperties",
                    "System.GetInfoLabels", "System.GetInfoBooleans",
                )
                method = str(data.get("method") or "")
                if not method.startswith(allowed):
                    self._send_json(403, {"ok": False, "error": "disallowed"})
                else:
                    self._send_json(200, {"ok": True, "method": method, "params": data.get("params") or {}, "result": "OK"})
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *args):
            return

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        reg = pseudotv_mcp.InstanceRegistry(env_url=f"http://127.0.0.1:{port}")
        init_resp = pseudotv_mcp.handle_rpc_message(reg, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert init_resp["result"]["serverInfo"]["name"] == "pseudotv-live"

        list_resp = pseudotv_mcp.handle_rpc_message(reg, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {x["name"] for x in list_resp["result"]["tools"]}
        assert {
            "list_instances", "select_instance", "get_status", "list_channels", "recommend_library",
            "update_settings", "upsert_channels", "delete_channels", "rebuild_guide",
            "kodi_rpc", "kodi_playback", "kodi_navigate", "kodi_library",
        } <= tool_names

        st_resp = pseudotv_mcp.handle_rpc_message(
            reg, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_status", "arguments": {}}}
        )
        assert st_resp["result"]["isError"] is False
        st_data = json.loads(st_resp["result"]["content"][0]["text"])
        assert st_data["version"] == "0.9.9j"

        ch_resp = pseudotv_mcp.handle_rpc_message(
            reg, {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_channels", "arguments": {}}}
        )
        ch_data = json.loads(ch_resp["result"]["content"][0]["text"])
        assert ch_data["channels"][0]["name"] == "Sci-Fi"

        set_resp = pseudotv_mcp.handle_rpc_message(
            reg, {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "update_settings", "arguments": {"settings": {"Enable_Fillers": True}}}}
        )
        assert json.loads(set_resp["result"]["content"][0]["text"])["updated"]["Enable_Fillers"] is True

        up_resp = pseudotv_mcp.handle_rpc_message(
            reg, {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "upsert_channels", "arguments": {"channels": [{"id": "c2", "number": 2, "name": "Retro"}]}}}
        )
        assert json.loads(up_resp["result"]["content"][0]["text"])["upserted"] == 1

        rpc_resp = pseudotv_mcp.handle_rpc_message(
            reg, {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "kodi_rpc", "arguments": {"method": "Player.PlayPause", "params": {"playerid": 1}}}}
        )
        assert json.loads(rpc_resp["result"]["content"][0]["text"])["method"] == "Player.PlayPause"

        blocked_resp = pseudotv_mcp.handle_rpc_message(
            reg, {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "kodi_rpc", "arguments": {"method": "System.Shutdown"}}}
        )
        assert blocked_resp["result"]["isError"] is True

        vol_resp = pseudotv_mcp.handle_rpc_message(
            reg, {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "kodi_playback", "arguments": {"action": "set_volume", "value": 55}}}
        )
        vol_data = json.loads(vol_resp["result"]["content"][0]["text"])
        assert vol_data["method"] == "Application.SetVolume" and vol_data["params"]["volume"] == 55

        nav_resp = pseudotv_mcp.handle_rpc_message(
            reg, {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "kodi_navigate", "arguments": {"action": "notify", "title": "Hi", "text": "Ready"}}}
        )
        nav_data = json.loads(nav_resp["result"]["content"][0]["text"])
        assert nav_data["method"] == "GUI.ShowNotification" and nav_data["params"]["message"] == "Ready"
    finally:
        srv.shutdown()
        srv.server_close()
