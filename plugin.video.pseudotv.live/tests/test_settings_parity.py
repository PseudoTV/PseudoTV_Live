# -*- coding: utf-8 -*-
"""Verify settings.xml <-> WebUI _WEB_SETTINGS_SCHEMA parity and conditional HTTP caching."""

from __future__ import annotations

import io
import os
import urllib.error
import xml.etree.ElementTree as ET

from resources.lib import fillers, kodi_compat, proxy

_KODI_ONLY_EXCLUDES = {
    "Update_Status",
    "Open_Manager",
    "Default_Channels",
    "Export_Channels",
    "Import_Channels",
    "Launch_SmartplaylistEditor",
    "Launch_NodeEditor",
    "Launch_LiveSettings",
    "Remote_Status",
    "ZeroConf_Status",
    "Select_server",
}

_SECRET_KEYS = {
    "Open_Router_APIKEY",
    "Trakt_Client_Secret",
    "Trakt_Access_Token",
    "Trakt_Refresh_Token",
    "MDBList_APIKEY",
}


def test_settings_xml_matches_web_schema():
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    xml_path = os.path.join(root_dir, "resources", "settings.xml")
    tree = ET.parse(xml_path)
    xml_ids = {
        s.attrib["id"]
        for s in tree.findall(".//setting")
        if s.attrib.get("id") and s.attrib.get("type") != "action"
    }
    schema_ids = {k for k, _, _ in proxy._WEB_SETTINGS_SCHEMA}
    missing = sorted(xml_ids - schema_ids - _KODI_ONLY_EXCLUDES - _SECRET_KEYS)
    assert missing == [], f"Settings missing from _WEB_SETTINGS_SCHEMA: {missing}"
    leaked_secrets = sorted(schema_ids & _SECRET_KEYS)
    assert leaked_secrets == [], f"Secret keys must not be in _WEB_SETTINGS_SCHEMA: {leaked_secrets}"


def test_conditional_http_get_returns_cached_on_304(monkeypatch):
    kodi_compat._HTTP_CONDITIONAL_CACHE.clear()
    url = "https://example.invalid/test.json"

    class _Resp:
        headers = {"ETag": '"v1"', "Last-Modified": "Wed, 01 Jan 2026 00:00:00 GMT"}

        def read(self):
            return b'{"ok":true}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    calls = []

    def _fake_urlopen(req, timeout=7.0):
        calls.append(dict(req.header_items()))
        if len(calls) == 1:
            return _Resp()
        raise urllib.error.HTTPError(url, 304, "Not Modified", {}, io.BytesIO(b""))

    monkeypatch.setattr(kodi_compat.urllib.request, "urlopen", _fake_urlopen)
    body1, cached1 = kodi_compat.conditional_http_get(url)
    assert body1 == b'{"ok":true}' and cached1 is False
    body2, cached2 = kodi_compat.conditional_http_get(url)
    assert body2 == b'{"ok":true}' and cached2 is True
    assert calls[1].get("If-none-match") == '"v1"'


def test_preview_channel_match_includes_reasons():
    pool = fillers.FillerPool()

    class _Ch:
        id = "1"
        name = "Test Ch"
        groups = []
        rules = {}
        filler_mode = ""

    res = fillers.preview_channel_match(pool, _Ch())
    assert res["ok"] is True
    assert "reasons" in res
    assert res["reasons"].get("bumper") == "empty_pool"
