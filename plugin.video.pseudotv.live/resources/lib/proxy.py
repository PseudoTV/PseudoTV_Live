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

"""In-memory HTTP proxy server & Multi-Tab Web Channel Studio for PseudoTV Live."""

from __future__ import annotations

import concurrent.futures
import errno
import gzip
import hashlib
import ipaddress
import json
import os
import platform
import queue
import socket
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .backup import build_full_backup_payload, restore_full_backup_payload
from .constants import (
    ADDON_VERSION,
    BASIC_PLAYLISTS,
    DEFAULT_PAGE_LIMIT,
    DEFAULT_PROXY_BIND,
    DEFAULT_PROXY_PORT,
    GENREFLE,
    M3UFLE,
    MANAGERFLE,
    PROVIDERFLE,
    RADIOGROUPFLE,
    TVGROUPFLE,
    XMLTVFLE,
)
from .kodi_compat import (
    IN_KODI,
    detect_friendly_name,
    get_addon_data_dir,
    get_addon_path,
    get_info_label,
    get_monitor,
    get_setting,
    get_setting_bool,
    get_setting_int,
    log,
    set_setting,
    translate_path,
    vfs_listdir,
)
from .kodi_rpc import KodiRPC
from .logos import LogoResolver
from .mem_store import _GENRE_ALIASES, ChannelConfig, MemStore, _match_dvb_base_code
from .predefined import (
    make_decade_xsp,
    make_movie_genre_xsp,
    make_music_genre_xsp,
    make_movie_studio_xsp,
    make_network_xsp,
    make_show_xsp,
    make_tv_genre_xsp,
    rollup_music_genres,
)
from .proxy_ui import get_web_manager_html

_MAX_JSON_BODY_BYTES = 20 * 1024 * 1024
_ALLOWED_IMG_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tga", ".tif", ".tiff")
_AI_LOGO_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp")


class _PayloadTooLargeError(Exception):
    """Raised when an HTTP request body exceeds the configured size limit."""


def _is_local_or_lan_host(host: str) -> bool:
    """Return True if host is localhost, .local, loopback, or RFC1918/ULA private LAN IP."""
    h = str(host or "").strip().lower().strip("[]")
    if not h:
        return False
    if h == "localhost" or h.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return bool(
            (ip.is_private or ip.is_loopback)
            and not ip.is_link_local
            and not ip.is_multicast
            and not ip.is_unspecified
        )
    except ValueError:
        return False


def _is_local_or_lan_origin(origin: str) -> bool:
    """Return True if an HTTP Origin header points to localhost or a private LAN host."""
    try:
        parsed = urlparse(str(origin or "").strip())
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    return _is_local_or_lan_host(parsed.hostname or "")


def _is_allowed_peer_url(peer_url: str, known_peers: list[dict[str, Any]] | None = None) -> bool:
    """Validate that a peer-proxy target URL is a known peer or a private LAN HTTP(S) endpoint."""
    try:
        parsed = urlparse(str(peer_url or "").strip())
    except Exception:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    if parsed.username or parsed.password:
        return False
    norm_base = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    for p in known_peers or []:
        p_raw = str(p.get("url") or "").strip() if isinstance(p, dict) else ""
        if p_raw:
            pp = urlparse(p_raw)
            if f"{pp.scheme.lower()}://{pp.netloc.lower()}" == norm_base:
                return True
    return _is_local_or_lan_host(parsed.hostname)


def _is_within_dirs(target_path: str, allowed_roots: list[str]) -> bool:
    """Return True if realpath(target_path) lies inside at least one allowed root directory."""
    if not target_path:
        return False
    try:
        real_target = os.path.realpath(target_path)
    except Exception:
        return False
    for root in allowed_roots:
        if not root:
            continue
        try:
            real_root = os.path.realpath(root)
            if os.path.commonpath([real_target, real_root]) == real_root:
                return True
        except (ValueError, OSError):
            continue
    return False


def _is_valid_image_bytes(data: bytes, ext: str = "") -> bool:
    """Check magic bytes to ensure served/written payloads are real images, not arbitrary files."""
    if not data or len(data) < 4:
        return False
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if data.startswith(b"\xff\xd8\xff"):
        return True
    if data.startswith((b"GIF87a", b"GIF89a")):
        return True
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    if data.startswith(b"BM"):
        return True
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return True
    if data.startswith(b"\x00\x00\x01\x00"):
        return True
    if ext.lower() == ".tga" and not data.lstrip().startswith((b"<", b"#")):
        return True
    return False
from .rules import apply_rules
from .seasonal import (
    _load_holiday_query_spec,
    delete_custom_season,
    fetch_seasonal_items_for_theme,
    get_custom_seasons,
    get_month_calendar,
    get_seasonal_calendar_preview,
    upsert_custom_season,
)
from .source_browser import describe_path, parse_and_normalize_path
from .sources import fetch_source_items
from .xsp import load_xsp_file

_XSP_FACETS_CACHE: dict[str, tuple[float, dict[str, list[str]]]] = {}
_XSP_FACET_TTL_SEC = 60.0
_XSP_BASE_PATHS = {
    "movies": "videodb://movies/titles/",
    "tvshows": "videodb://tvshows/titles/",
    "episodes": "videodb://tvshows/titles/-1/-1/-1/",
    "songs": "musicdb://songs/",
}


def _get_xsp_facets(media_type: str) -> dict[str, list[str]]:
    """Return dynamic Kodi JSON-RPC facet values per field for the given XSP media type."""
    mt = str(media_type or "movies").strip().lower()
    if mt not in _XSP_BASE_PATHS:
        mt = "movies"
    now = time.monotonic()
    cached = _XSP_FACETS_CACHE.get(mt)
    if cached and (now - cached[0]) < _XSP_FACET_TTL_SEC:
        return cached[1]

    facets: dict[str, list[str]] = {}
    try:
        if mt == "movies":
            facets["genre"] = sorted({str(g.get("label") or "").strip() for g in KodiRPC.get_movie_genres() if g.get("label")}, key=str.lower)
            res = KodiRPC.call("VideoLibrary.GetMovies", {"properties": ["studio", "mpaa", "year", "country", "director"], "limits": {"start": 0, "end": 500}}) or {}
            rows = res.get("movies") or [] if isinstance(res, dict) else []
            studios, mpaa_s, years, countries, dirs = set(), set(), set(), set(), set()
            for r in rows:
                for st in r.get("studio") or []:
                    if st:
                        studios.add(str(st).strip())
                if r.get("mpaa"):
                    mpaa_s.add(str(r["mpaa"]).strip())
                if int(r.get("year") or 0) > 1880:
                    years.add(str(int(r["year"])))
                for c in r.get("country") or []:
                    if c:
                        countries.add(str(c).strip())
                for d in r.get("director") or []:
                    if d:
                        dirs.add(str(d).strip())
            facets["studio"] = sorted(studios, key=str.lower)
            facets["mpaa"] = sorted(mpaa_s, key=str.lower)
            facets["year"] = sorted(years, reverse=True)
            facets["country"] = sorted(countries, key=str.lower)
            facets["director"] = sorted(dirs, key=str.lower)[:150]
            t_res = KodiRPC.call("VideoLibrary.GetTags", {"type": "movie"}) or {}
            facets["tag"] = sorted({str(t.get("label") or "").strip() for t in (t_res.get("tags") or []) if t.get("label")}, key=str.lower)
            s_res = KodiRPC.call("VideoLibrary.GetMovieSets", {"properties": ["title"], "limits": {"start": 0, "end": 250}}) or {}
            facets["set"] = sorted({str(s.get("title") or "").strip() for s in (s_res.get("sets") or []) if s.get("title")}, key=str.lower)
        elif mt in ("tvshows", "episodes"):
            facets["genre"] = sorted({str(g.get("label") or "").strip() for g in KodiRPC.get_tv_genres() if g.get("label")}, key=str.lower)
            shows = KodiRPC.get_tvshows(limit=0)
            studios, mpaa_s, years, titles = set(), set(), set(), set()
            for s in shows:
                if s.get("title"):
                    titles.add(str(s["title"]).strip())
                for st in s.get("studio") or []:
                    if st:
                        studios.add(str(st).strip())
                if s.get("mpaa"):
                    mpaa_s.add(str(s["mpaa"]).strip())
                if int(s.get("year") or 0) > 1880:
                    years.add(str(int(s["year"])))
            facets["studio"] = sorted(studios, key=str.lower)
            facets["mpaa"] = sorted(mpaa_s, key=str.lower)
            facets["year"] = sorted(years, reverse=True)
            if mt == "episodes":
                facets["tvshow"] = sorted(titles, key=str.lower)
            t_res = KodiRPC.call("VideoLibrary.GetTags", {"type": "tvshow"}) or {}
            facets["tag"] = sorted({str(t.get("label") or "").strip() for t in (t_res.get("tags") or []) if t.get("label")}, key=str.lower)
        elif mt == "songs":
            facets["genre"] = sorted({str(g.get("label") or "").strip() for g in KodiRPC.get_music_genres() if g.get("label")}, key=str.lower)
            ar_res = KodiRPC.call("AudioLibrary.GetArtists", {"limits": {"start": 0, "end": 250}}) or {}
            facets["artist"] = sorted({str(a.get("artist") or a.get("label") or "").strip() for a in (ar_res.get("artists") or []) if (a.get("artist") or a.get("label"))}, key=str.lower)
            al_res = KodiRPC.call("AudioLibrary.GetAlbums", {"properties": ["year"], "limits": {"start": 0, "end": 250}}) or {}
            albums, years = set(), set()
            for a in (al_res.get("albums") or []) if isinstance(al_res, dict) else []:
                lbl = str(a.get("title") or a.get("label") or "").strip()
                if lbl:
                    albums.add(lbl)
                if int(a.get("year") or 0) > 1900:
                    years.add(str(int(a["year"])))
            facets["album"] = sorted(albums, key=str.lower)
            facets["year"] = sorted(years, reverse=True)
    except Exception:
        pass
    _XSP_FACETS_CACHE[mt] = (now, facets)
    return facets


def _build_custom_xsp_url(data: dict[str, Any]) -> str:
    """Build a dynamic Kodi videodb:// or musicdb:// ?xsp=... URL from structured builder input."""
    from .xsp import build_xsp_url

    mt = str(data.get("type") or "movies").strip().lower()
    if mt not in _XSP_BASE_PATHS:
        mt = "movies"
    match_mode = "or" if str(data.get("match") or "and").strip().lower() == "or" else "and"
    order_method = str(data.get("order_method") or "random").strip().lower()
    order_dir = "descending" if str(data.get("order_dir") or "ascending").strip().lower() == "descending" else "ascending"
    raw_rules = data.get("rules") if isinstance(data.get("rules"), list) else []
    clean_rules: list[dict[str, Any]] = []
    for r in raw_rules:
        if not isinstance(r, dict):
            continue
        field = str(r.get("field") or "").strip().lower()
        op = str(r.get("operator") or "is").strip().lower()
        val = str(r.get("value") or "").strip()
        if not field or not val:
            continue
        clean_rules.append({"field": field, "operator": op, "value": [v.strip() for v in val.split(",") if v.strip()] if "," in val else [val]})
    and_r = clean_rules if match_mode == "and" else None
    or_r = clean_rules if match_mode == "or" else None
    url = build_xsp_url(_XSP_BASE_PATHS[mt], mt, and_rules=and_r, or_rules=or_r, order_method=order_method, order_dir=order_dir)
    try:
        lim = int(data.get("limit") or 0)
    except (TypeError, ValueError):
        lim = 0
    if lim > 0 and "?xsp=" in url:
        base_p, q_p = url.split("?xsp=", 1)
        xsp_obj = json.loads(unquote(q_p))
        xsp_obj["limit"] = lim
        from urllib.parse import quote as _q

        url = f"{base_p}?xsp={_q(json.dumps(xsp_obj, separators=(',', ':')))}"
    return url


_WEB_SETTINGS_SCHEMA = (
    ("Remote_NAME", "str", ""),
    ("User_Folder", "str", "special://profile/addon_data/plugin.video.pseudotv.live/cache"),
    ("Resource_Logos", "str", "resource.images.pseudotv.logos|resource.images.studios.white|resource.images.studios.coloured|resource.images.moviegenreicons.white|resource.images.moviegenreicons.transparent|resource.images.musicgenreicons.text"),
    ("Resource_Overlays", "str", "resource.images.overlays.crttv"),
    ("Default_Overlay", "str", "off"),
    ("Default_Overlay_Custom", "str", ""),
    ("Overlay_Idle_BG", "str", "black"),
    ("Overlay_Idle_BG_Custom", "str", ""),
    ("Overlay_Brightness", "int", 100),
    ("Min_Days", "int", 1),
    ("Max_Days", "int", 3),
    ("EPG_Artwork", "int", 0),
    ("OSD_Timer", "int", 10),
    ("Enable_Autotune", "bool", True),
    ("Enable_Grouping", "bool", True),
    ("Nearest_Holiday", "bool", True),
    ("Build_Filler_Folders", "bool", False),
    ("Enable_PVR_RELOAD", "bool", True),
    ("Run_While_Playing", "bool", True),
    ("Clean_Recordings", "bool", True),
    ("Playback_Method", "int", 0),
    ("Enable_Auto_Next", "bool", True),
    ("Idle_Timer", "int", 0),
    ("Seek_Tolerance", "int", 30),
    ("Seek_Threshold", "int", 95),
    ("OnNext_Mode", "int", 2),
    ("OnNext_Position_XY", "str", "Auto"),
    ("Replay_Percentage", "int", 55),
    ("ChannelBug_Transparency", "int", 25),
    ("ChannelBug_Color", "str", "FFFFFFFF"),
    ("Channel_Bug_Position_XY", "str", "Auto"),
    ("Overlay_Enable", "bool", True),
    ("Enable_ChannelBug", "bool", True),
    ("Force_Diffuse", "bool", False),
    ("Enable_OnInfo", "bool", True),
    ("Enable_Skip_Intro", "bool", False),
    ("Disable_Trakt", "bool", False),
    ("Rollback_Watched", "bool", True),
    ("Page_Limit", "int", 50),
    ("Duration_Type", "int", 1),
    ("Store_Duration", "bool", True),
    ("Store_Duration_Mode", "int", 0),
    ("Verify_Aspect_Ratio", "bool", True),
    ("Store_Aspect_Mode", "int", 0),
    ("Youtube_Cookies", "str", "special://profile/addon_data/plugin.video.pseudotv.live/www.youtube.com_cookies.txt"),
    ("Enable_Extras", "bool", False),
    ("Ignore_Specials", "bool", True),
    ("Enable_Strms", "bool", False),
    ("Enable_3D", "bool", False),
    ("Interleave_Set", "int", 0),
    ("Enable_Even", "int", 0),
    ("Enable_Even_Force_Episode", "bool", False),
    ("Enable_Even_Force_Random", "bool", False),
    ("Enable_Preroll", "int", 1),
    ("Random_Pre_Chance", "int", 25),
    ("Enable_Postroll", "int", 0),
    ("Max_Postroll_Seconds", "int", 0),
    ("Random_Post_Chance", "int", 25),
    ("Enable_Midroll", "bool", False),
    ("Midroll_Min_Minutes", "int", 45),
    ("Enable_Fillers", "bool", True),
    ("Include_Trailers_KODI", "bool", True),
    ("Include_Adverts_iSpot", "bool", False),
    ("Include_iSpot_Trailers_As_Trailers", "bool", False),
    ("Include_Trailers_TrailerDB", "bool", False),
    ("Include_TrailerDB_Clips_As_Adverts", "bool", False),
    ("Trailers_Upcoming_Only", "bool", False),
    ("Trailers_Allow_Search", "bool", False),
    ("Trailers_Coming_Soon", "bool", False),
    ("Include_Kodi_Bumpers", "bool", True),
    ("Include_PTVL_Bumpers", "bool", True),
    ("Ratings_Movies_Only", "bool", True),
    ("Codecs_Movies_Only", "bool", True),
    ("Include_Bumpers_AVID", "bool", False),
    ("Filler_Folder", "str", ""),
    ("Resource_Bumpers", "str", ""),
    ("Resource_Ratings", "str", "resource.videos.ratings.mpaa.classic"),
    ("Resource_Codecs", "str", ""),
    ("Resource_Adverts", "str", ""),
    ("Resource_Trailers", "str", ""),
    ("TCP_PORT", "int", 50001),
    ("Enable_Client", "bool", False),
    ("Enable_ZeroConf", "bool", True),
    ("Enable_Peer_Lineup_Sync", "bool", False),
    ("Disabled_Peers", "str", ""),
    ("Remote_M3U", "str", ""),
    ("Remote_XMLTV", "str", ""),
    ("Remote_GENRE", "str", ""),
    ("Trakt_Client_ID", "str", ""),
    ("Trakt_Username", "str", ""),
    ("Allow_Artificial_Intelligence", "bool", False),
    ("Enable_Generative_Artwork", "bool", False),
    ("Generative_Contextual_Model", "str", "openrouter/free"),
    ("Generative_Image_Model", "str", "google/gemini-3.1-flash-lite-image"),
    ("Generative_Image_Style", "str", "Modern broadcast {type} {art_type} for {name} ({genre}, {theme}) — bold, uncluttered iconic mark that reads cleanly at small sizes."),
    ("Debug_Enable", "bool", False),
    ("Disable_Cache", "bool", False),
    ("Enable_File_Export", "bool", False),
)


def _pick_distinct_sample(
    progs: list[dict[str, Any]],
    s_idx: int,
    now_playing: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Pick a sample programme, cycling across distinct show/movie titles when s_idx >= 0."""
    if not progs:
        return now_playing
    if s_idx < 0:
        return now_playing or progs[0]
    distinct: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    if now_playing:
        nt = str(now_playing.get("title") or "").strip().lower()
        if nt:
            seen_titles.add(nt)
        distinct.append(now_playing)
    for p in progs:
        t = str(p.get("title") or "").strip().lower()
        if t and t in seen_titles:
            continue
        if t:
            seen_titles.add(t)
        distinct.append(p)
    pool = distinct if len(distinct) > 1 else progs
    return pool[s_idx % len(pool)]


class _ThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    # Bounded handler threads: plain thread-per-request is unbounded, which is
    # how low-RAM Android boxes end up with dozens of idle handler threads
    # (and native stacks) during browser bursts + IPTV Simple polls. 16 slots
    # cover normal load (IPTV Simple + SSE + a browser tab); beyond that callers
    # get a clean 503 and retry (IPTV Simple re-polls every ~10s).
    _slots = threading.BoundedSemaphore(32)

    def handle_error(self, request, client_address):
        import sys

        _, exc, _ = sys.exc_info()
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.settimeout(1.0)
                request.recv(4096)  # drain the request so close() sends FIN, not RST
            except OSError:
                pass
            try:
                request.sendall(b"HTTP/1.1 503 Server Busy\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def _maybe_materialize_mixed_playlist(cfg: ChannelConfig, materialize_trakt: bool = False, db: Any = None) -> None:
    """Materialize strict-order mixed movie/episode lineups (Trakt or AI) into a basic .m3u playlist."""
    from .constants import FLAG_EPISODE
    from .sources import detect_groups_from_items, write_mixed_m3u_playlist
    from .trakt import fetch_trakt_public_list, match_trakt_items_to_kodi

    matched: list[dict[str, Any]] = []
    ai_items = (cfg.rules or {}).get("ai_items")
    if isinstance(ai_items, list) and ai_items:
        matched, _ = match_trakt_items_to_kodi(ai_items)
        if not matched:
            return
        kinds = {("episode" if (int(it.get("flags") or 0) & FLAG_EPISODE) else "movie") for it in matched}
        eff_ord = str((cfg.rules or {}).get("order") or "default").lower()
        if len(kinds) > 1 or eff_ord in ("", "default"):
            m3u_file = write_mixed_m3u_playlist(cfg.name, matched)
            cfg.source_type = "playlist"
            cfg.source_paths = [m3u_file]
            cfg.rules.pop("ai_items", None)
            cfg.rules.setdefault("order", "default")
            if not cfg.groups or set(cfg.groups) <= {"Movies", "TV Shows", "Custom", "AI Curated"}:
                cfg.groups = detect_groups_from_items(matched)
        return

    if materialize_trakt and cfg.source_type == "trakt" and cfg.source_paths:
        from .mdblist import fetch_mdblist_public_list, is_mdblist_path

        lp = cfg.source_paths[0]
        raw_l = fetch_mdblist_public_list(lp, db=db) if is_mdblist_path(lp) else fetch_trakt_public_list(lp)
        matched, _ = match_trakt_items_to_kodi(raw_l)
        if matched:
            if not cfg.groups or set(cfg.groups) <= {"Movies", "TV Shows", "Custom"}:
                cfg.groups = detect_groups_from_items(matched)
            m3u_file = write_mixed_m3u_playlist(cfg.name, matched)
            cfg.source_type = "playlist"
            cfg.source_paths = [m3u_file]


def _detect_kodi_dbs() -> str:
    """Return active Kodi Video/Music database names from advancedsettings.xml, kodi.log, or Database/."""
    import glob
    import re
    import xml.etree.ElementTree as ET

    out: list[str] = []
    adv_path = translate_path("special://userdata/advancedsettings.xml")
    configured: dict[str, tuple[str, str, str]] = {}
    if adv_path and os.path.isfile(adv_path):
        try:
            root = ET.parse(adv_path).getroot()
            for tag, label in (("videodatabase", "Video"), ("musicdatabase", "Music")):
                el = root.find(tag)
                if el is not None:
                    db_type = (el.findtext("type") or "").strip().lower()
                    db_name = (el.findtext("name") or "").strip()
                    db_host = (el.findtext("host") or "").strip()
                    if db_name or db_type:
                        configured[label] = (db_type, db_name, db_host)
        except Exception:
            pass

    log_versions: dict[str, str] = {}
    if any(t in ("mysql", "mariadb") for t, _, _ in configured.values()):
        log_path = translate_path("special://logpath/kodi.log")
        if log_path and os.path.isfile(log_path):
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    for idx, line in enumerate(fh):
                        if idx > 3000:
                            break
                        m = re.search(r"Running database version\s+(\S+)", line)
                        if m:
                            vname = m.group(1).strip()
                            low = vname.lower()
                            if "video" in low:
                                log_versions["Video"] = vname
                            elif "music" in low:
                                log_versions["Music"] = vname
            except Exception:
                pass

    db_dir = translate_path("special://userdata/Database")
    for label, prefix in (("Video", "MyVideos"), ("Music", "MyMusic")):
        if label in configured:
            db_type, db_name, db_host = configured[label]
            disp = log_versions.get(label) or db_name or prefix
            meta = "@".join(p for p in (db_type, db_host) if p)
            out.append(f"{label}: {disp} ({meta})" if meta else f"{label}: {disp}")
        elif db_dir and os.path.isdir(db_dir):
            matches = sorted(glob.glob(os.path.join(db_dir, f"{prefix}*.db")))
            if matches:
                out.append(f"{label}: {os.path.basename(matches[-1])}")
    return " | ".join(out) if out else "-"


class MemProxyServer:
    """In-memory HTTP server proxying M3U, XMLTV, Genres, Groups, Logos, SSE, Playback, and Web Studio."""

    def __init__(
        self,
        store: MemStore,
        host: str = DEFAULT_PROXY_BIND,
        port: int = DEFAULT_PROXY_PORT,
        on_rebuild: Callable[[str | None], Any] | None = None,
        on_autotune: Callable[[], Any] | None = None,
        on_flush: Callable[[], Any] | None = None,
        on_pvr_reload: Callable[[], Any] | None = None,
        on_reset: Callable[[], Any] | None = None,
        multiroom: Any = None,
        db: Any = None,
        filler_pool: Any = None,
    ) -> None:
        self.store = store
        self.host = host
        self.port = port
        self.on_rebuild = on_rebuild
        self.on_autotune = on_autotune
        self.on_flush = on_flush
        self.on_pvr_reload = on_pvr_reload
        self.on_reset = on_reset
        self.multiroom = multiroom
        self.db = db
        self.filler_pool = filler_pool
        self.pvr_monitor = None
        self.pvr_telemetry: dict[str, Any] = {
            "m3u_last_fetch": 0,
            "m3u_last_etag": "",
            "xmltv_last_fetch": 0,
            "xmltv_last_etag": "",
            "genres_last_fetch": 0,
            "genres_last_etag": "",
        }
        self.started_at = time.time()
        self._server: _ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.logos = LogoResolver()
        self._sse_lock = threading.Lock()
        self._sse_subs: list[queue.Queue] = []

    @property
    def actual_port(self) -> int:
        if self._server is not None:
            return int(self._server.server_address[1])
        return self.port

    def base_url(self, host_override: str = "127.0.0.1") -> str:
        return f"http://{host_override}:{self.actual_port}"

    def publish_event(self, event_type: str, data: dict[str, Any] | None = None) -> None:
        payload = {"type": event_type, "version": self.store.version, "data": data or {}}
        with self._sse_lock:
            for q in list(self._sse_subs):
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    pass

    def _resolve_logo(self, raw_name: str, is_radio: bool | None = None) -> tuple[bytes, str]:
        stem = os.path.splitext(os.path.basename(raw_name.replace("\\", "/")))[0].lower()
        matched_ch = next(
            (ch for ch in self.store.list_channels() if (ch.name or "").strip().lower() == stem),
            None,
        )
        if is_radio is None:
            is_radio = bool(matched_ch.radio) if matched_ch else False
        ch_meta: dict[str, Any] | None = None
        if matched_ch is not None:
            rules = matched_ch.rules or {}
            genres = list(rules.get("include_genres") or []) or list(matched_ch.groups or [])
            ch_meta = {
                "name": matched_ch.name,
                "groups": ", ".join(str(g) for g in (matched_ch.groups or []) if g),
                "genre": ", ".join(str(g) for g in genres if g),
                "order": str(rules.get("order") or "default"),
                "theme": str(rules.get("keyword_include") or ""),
                "type": "Radio" if matched_ch.radio else "TV",
                "rating": str(rules.get("rating_max") or ""),
            }
        return self.logos.resolve(raw_name, is_radio=bool(is_radio), channel_meta=ch_meta)

    def _forward_peer_request(
        self, method: str, peer_url: str, target_path: str, body: bytes | None = None
    ) -> tuple[int, str, bytes]:
        if (
            not peer_url.startswith(("http://", "https://"))
            or not target_path.startswith(("/api/", "/logos/", "/logo/"))
            or ".." in target_path
            or "\r" in target_path
            or "\n" in target_path
        ):
            return 400, "application/json; charset=utf-8", b'{"error":"invalid_peer_request"}'
        known_peers = self.multiroom.list_peers() if self.multiroom is not None else []
        if not _is_allowed_peer_url(peer_url, known_peers=known_peers):
            return 403, "application/json; charset=utf-8", b'{"error":"forbidden_peer_url"}'
        url = f"{peer_url.rstrip('/')}{target_path}"
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                ctype = resp.headers.get("Content-Type", "application/json; charset=utf-8")
                return resp.status, ctype, resp.read(16 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            return exc.code, "application/json; charset=utf-8", exc.read(1024 * 1024)
        except Exception as exc:
            err = json.dumps({"error": str(exc)}).encode("utf-8")
            return 502, "application/json; charset=utf-8", err

    def _build_guide_slice(self, hours: int = 6) -> list[dict[str, Any]]:
        now = int(time.time())
        win_start = now - 1800
        win_end = now + max(1, min(24, hours)) * 3600
        out: list[dict[str, Any]] = []

        for ch in self.store.list_channels(enabled_only=True):
            progs = self.store.get_programmes(ch.id)
            sliced = []
            for p in progs:
                if p["stop"] > win_start and p["start"] < win_end:
                    g_name = str(p.get("genre") or "")
                    g_code = _match_dvb_base_code(g_name, _GENRE_ALIASES)
                    raw_meta = p.get("meta") or {}
                    meta = {
                        k: raw_meta[k]
                        for k in ("season", "episode", "year", "mpaa", "rating", "studio", "tagline")
                        if raw_meta.get(k) not in (None, "", 0)
                    }
                    sliced.append(
                        {
                            "start": p["start"],
                            "stop": p["stop"],
                            "duration": p["duration"],
                            "title": p["title"],
                            "subtitle": p["subtitle"],
                            "plot": p["plot"],
                            "path": p["path"],
                            "icon": p.get("icon") or "",
                            "genre": g_name,
                            "genre_id": f"0x{g_code:02X}" if g_code is not None else "",
                            "meta": meta,
                            "unavailable": False,
                        }
                    )
            if not sliced:
                err = self.store.get_channel_error(ch.id)
                desc = f"{err[0]} {err[1]}".strip() if err else "Channel schedule is currently unavailable."
                sliced = [
                    {
                        "start": now - (now % 3600),
                        "stop": now - (now % 3600) + 7200,
                        "duration": 7200,
                        "title": "Unavailable",
                        "subtitle": "",
                        "plot": desc,
                        "path": "",
                        "genre": "Undefined",
                        "genre_id": "",
                        "unavailable": True,
                    }
                ]
            out.append(
                {
                    "id": ch.id,
                    "number": ch.number,
                    "name": ch.name,
                    "logo": ch.logo,
                    "groups": ch.groups,
                    "programmes": sliced[:16],
                }
            )
        return out

    def _build_library_catalog(self, raw_music_genres: bool = False, force: bool = False) -> dict[str, Any]:
        """Return compact Kodi library catalog for the Web Studio's Quick Source Picker (5m TTL cache)."""
        cache = getattr(self, "_lib_catalog_cache", None)
        if cache is None:
            cache = {}
            self._lib_catalog_cache = cache
        key = bool(raw_music_genres)
        hit = cache.get(key)
        if not force and hit and (time.monotonic() - hit[0]) < 300.0:
            return hit[1]
        playlists: list[dict[str, Any]] = []
        for sub in ("video", "music", "mixed"):
            vdir = f"special://profile/playlists/{sub}"
            _dirs, files = vfs_listdir(vdir)
            for fn in sorted(files):
                low_fn = fn.lower()
                full = f"{vdir}/{fn}"
                if low_fn.endswith(".xsp"):
                    spec = load_xsp_file(full)
                    nm = (spec or {}).get("name") or os.path.splitext(fn)[0]
                    playlists.append(
                        {
                            "label": f"[{sub.title()}] {nm}",
                            "name": nm,
                            "path": full,
                            "source_type": "xsp",
                            "groups": ["Playlists"],
                            "radio": sub == "music",
                        }
                    )
                elif low_fn.endswith(BASIC_PLAYLISTS):
                    nm = os.path.splitext(fn)[0]
                    playlists.append(
                        {
                            "label": f"[Basic Playlist] {nm}",
                            "name": nm,
                            "path": full,
                            "source_type": "playlist",
                            "groups": ["Playlists"],
                            "radio": sub == "music",
                        }
                    )

        tvshows = KodiRPC.get_tvshows(limit=250)
        shows = [
            {
                "label": s["title"],
                "name": f"{s['title']} 24/7",
                "path": make_show_xsp(s["title"])[0],
                "source_type": "predefined",
                "groups": ["TV Shows", "TV"],
                "order": "episode",
            }
            for s in tvshows
            if s.get("title")
        ]
        net_counts: Counter[str] = Counter()
        for s in tvshows:
            for st in s.get("studio") or []:
                if st:
                    net_counts[st] += 1
        networks = [
            {
                "label": f"{st} ({cnt})",
                "name": st,
                "path": make_network_xsp(st)[0],
                "source_type": "predefined",
                "groups": ["TV Networks", "TV"],
                "order": "interleave",
            }
            for st, cnt in net_counts.most_common(60)
        ]
        studio_counts: Counter[str] = Counter(net_counts)
        mv_studio_counts: Counter[str] = Counter()
        try:
            mv_st_res = KodiRPC.call(
                "VideoLibrary.GetMovies",
                {"properties": ["studio"], "limits": {"start": 0, "end": 500}},
            )
            for m in (mv_st_res.get("movies") or []) if isinstance(mv_st_res, dict) else []:
                for st in m.get("studio") or []:
                    if st:
                        studio_counts[st] += 1
                        mv_studio_counts[st] += 1
        except Exception:
            pass
        movie_studios = [
            {
                "label": f"{st} ({cnt})",
                "name": st,
                "path": make_movie_studio_xsp(st)[0],
                "source_type": "predefined",
                "groups": ["Movie Studios", "Movies"],
                "order": "random",
            }
            for st, cnt in mv_studio_counts.most_common(80)
        ]
        studios = sorted([st for st, _ in studio_counts.most_common(250)], key=str.lower)
        min_years: list[int] = []
        max_years: list[int] = []
        for _rpc_m, _rpc_k in (("VideoLibrary.GetMovies", "movies"), ("VideoLibrary.GetTVShows", "tvshows")):
            try:
                _y_res = KodiRPC.call(
                    _rpc_m,
                    {
                        "properties": ["year"],
                        "filter": {"field": "year", "operator": "greaterthan", "value": "1880"},
                        "sort": {"method": "year", "order": "ascending"},
                        "limits": {"start": 0, "end": 5},
                    },
                )
                for _row in (_y_res.get(_rpc_k) or []) if isinstance(_y_res, dict) else []:
                    _yr = int(_row.get("year") or 0)
                    if _yr > 1880:
                        min_years.append(_yr)
                _ymax_res = KodiRPC.call(
                    _rpc_m,
                    {
                        "properties": ["year"],
                        "filter": {"field": "year", "operator": "greaterthan", "value": "1880"},
                        "sort": {"method": "year", "order": "descending"},
                        "limits": {"start": 0, "end": 3},
                    },
                )
                for _row in (_ymax_res.get(_rpc_k) or []) if isinstance(_ymax_res, dict) else []:
                    _yr = int(_row.get("year") or 0)
                    if _yr > 1880:
                        max_years.append(_yr)
            except Exception:
                pass
        min_decade = (min(min_years) // 10) * 10 if min_years else None
        max_decade = (max(max_years) // 10) * 10 if max_years else None
        decades: list[dict[str, Any]] = []
        if min_decade is not None and max_decade is not None:
            for d in range(min_decade, max_decade + 1, 10):
                lbl_s = f"{str(d)[2:]}s ({d}\u2013{d + 9})"
                flt = {
                    "and": [
                        {"field": "year", "operator": "greaterthan", "value": str(d - 1)},
                        {"field": "year", "operator": "lessthan", "value": str(d + 10)},
                    ]
                }
                for _rpc_m, _rpc_k, _mt, _kind, _ord in (
                    ("VideoLibrary.GetMovies", "movies", "movies", "Movies", "random"),
                    ("VideoLibrary.GetTVShows", "tvshows", "tvshows", "TV", "interleave"),
                ):
                    try:
                        _chk = KodiRPC.call(_rpc_m, {"properties": ["year"], "filter": flt, "limits": {"start": 0, "end": 1}})
                        if isinstance(_chk, dict) and (_chk.get(_rpc_k) or []):
                            decades.append(
                                {
                                    "label": f"{lbl_s} {_kind}",
                                    "name": f"{str(d)[2:]}s {_kind}",
                                    "path": make_decade_xsp(d, _mt)[0],
                                    "source_type": "predefined",
                                    "groups": ["Decades", _kind],
                                    "order": _ord,
                                }
                            )
                    except Exception:
                        pass
        m_genres = [
            {
                "label": g["label"],
                "name": f"{g['label']} Movies",
                "path": make_movie_genre_xsp(g["label"])[0],
                "source_type": "predefined",
                "groups": ["Movie Genres", "Movies", g["label"]],
                "order": "random",
            }
            for g in KodiRPC.get_movie_genres()
            if g.get("label")
        ]
        t_genres = [
            {
                "label": g["label"],
                "name": f"{g['label']} TV",
                "path": make_tv_genre_xsp(g["label"])[0],
                "source_type": "predefined",
                "groups": ["TV Genres", "TV", g["label"]],
                "order": "interleave",
            }
            for g in KodiRPC.get_tv_genres()
            if g.get("label")
        ]
        raw_mu = [str(g["label"]) for g in KodiRPC.get_music_genres() if g.get("label")]
        if raw_music_genres:
            mu_genres = [
                {
                    "label": g,
                    "name": f"{g} Radio",
                    "path": make_music_genre_xsp(g)[0],
                    "source_type": "predefined",
                    "groups": ["Music Genres", "Music", "Radio"],
                    "order": "random",
                    "radio": True,
                }
                for g in raw_mu
            ]
        else:
            mu_genres = [
                {
                    "label": (
                        f"{entry['name']} ({entry['subgenre_count']})"
                        if entry["subgenre_count"] > 1
                        else entry["name"]
                    ),
                    "name": f"{entry['name']} Radio",
                    "path": make_music_genre_xsp(entry["name"], keywords=entry["keywords"])[0],
                    "source_type": "predefined",
                    "groups": ["Music Genres", "Music", "Radio"],
                    "order": "random",
                    "radio": True,
                    "subgenre_count": entry["subgenre_count"],
                }
                for entry in rollup_music_genres(raw_mu)
            ]
        addons = [
            {
                "label": a.get("name") or a["addonid"],
                "name": a.get("name") or a["addonid"],
                "path": f"plugin://{a['addonid']}/",
                "source_type": "plugin",
                "groups": ["Plugin"],
                "browsable": True,
                "media": "video",
            }
            for a in KodiRPC.get_addons("video")
            if a.get("addonid")
        ] + [
            {
                "label": f"{a.get('name', a['addonid'])} [Audio]",
                "name": a.get("name", a["addonid"]),
                "path": f"plugin://{a['addonid']}/",
                "source_type": "plugin",
                "groups": ["Music"],
                "browsable": True,
                "media": "music",
            }
            for a in KodiRPC.get_addons("audio")
            if a.get("addonid")
        ]
        media_sources: list[dict[str, Any]] = []
        seen_src_paths: set[str] = set()
        for _m_type, _tag in (("video", "Video"), ("music", "Music"), ("files", "Files")):
            for _src in KodiRPC.get_sources(_m_type):
                _sp = str(_src.get("file") or "")
                _sl = str(_src.get("label") or _sp)
                _norm = _sp.rstrip("/").lower()
                if not _sp or _norm in seen_src_paths:
                    continue
                seen_src_paths.add(_norm)
                media_sources.append(
                    {
                        "label": f"{_sl} [{_tag}]",
                        "name": _sl,
                        "path": _sp,
                        "source_type": "library",
                        "groups": [_tag],
                        "browsable": True,
                        "media": "files" if _m_type == "files" else _m_type,
                    }
                )
        for _v_lbl, _v_path, _m_type in (
            ("Video Library Nodes (library://video/)", "library://video/", "video"),
            ("Music Library Nodes (library://music/)", "library://music/", "music"),
            ("Video Library (videodb://)", "videodb://", "video"),
            ("Music Library (musicdb://)", "musicdb://", "music"),
        ):
            _norm = _v_path.rstrip("/").lower()
            if _norm not in seen_src_paths:
                seen_src_paths.add(_norm)
                media_sources.append(
                    {
                        "label": _v_lbl,
                        "name": _v_lbl,
                        "path": _v_path,
                        "source_type": "library",
                        "groups": ["Library"],
                        "browsable": True,
                        "media": _m_type,
                    }
                )
        res = {
            "playlists": playlists,
            "networks": networks,
            "movie_studios": movie_studios,
            "studios": studios,
            "decades": decades,
            "min_decade": min_decade,
            "shows": sorted(shows, key=lambda x: x["label"].lower()),
            "movie_genres": m_genres,
            "tv_genres": t_genres,
            "music_genres": mu_genres,
            "raw_music_genres_count": len(raw_mu),
            "music_genres_rolled_up": not raw_music_genres,
            "media_sources": media_sources,
            "addons": addons,
        }
        cache[key] = (time.monotonic(), res)
        return res

    def start(self) -> int:
        if self._server is not None:
            return self.actual_port

        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            timeout = 15

            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _send_bytes(
                self,
                status: int,
                content_type: str,
                body: bytes,
                etag: str | None = None,
                is_gzip: bool = False,
                cache_control: str = "no-cache",
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", cache_control)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "SAMEORIGIN")
                origin = (self.headers.get("Origin") or "").strip()
                if origin and _is_local_or_lan_origin(origin):
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                elif not self.path.lower().startswith("/api/"):
                    self.send_header("Access-Control-Allow-Origin", "*")
                if etag:
                    self.send_header("ETag", etag)
                if is_gzip:
                    self.send_header("Content-Encoding", "gzip")
                self.send_header("Connection", "close")
                self.close_connection = True
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _reject_disallowed_origin(self) -> bool:
                origin = (self.headers.get("Origin") or "").strip()
                if origin and not _is_local_or_lan_origin(origin):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden_origin"})
                    return True
                return False

            def do_OPTIONS(self) -> None:
                origin = (self.headers.get("Origin") or "").strip()
                if origin and not _is_local_or_lan_origin(origin):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden_origin"})
                    return
                self.send_response(HTTPStatus.NO_CONTENT)
                if origin:
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _send_json(self, status: int, data: Any) -> None:
                body = json.dumps(data, separators=(",", ":")).encode("utf-8")
                self._send_bytes(status, "application/json; charset=utf-8", body)

            def _serve_gz_or_raw(self, content_type: str, gz_bytes: bytes, etag: str) -> None:
                inm = self.headers.get("If-None-Match", "")
                if inm and inm == etag:
                    self.send_response(HTTPStatus.NOT_MODIFIED)
                    self.send_header("ETag", etag)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                accept_enc = self.headers.get("Accept-Encoding", "")
                if "gzip" in accept_enc.lower():
                    self._send_bytes(HTTPStatus.OK, content_type, gz_bytes, etag=etag, is_gzip=True)
                else:
                    raw = gzip.decompress(gz_bytes)
                    self._send_bytes(HTTPStatus.OK, content_type, raw, etag=etag, is_gzip=False)

            def _read_json_body(self, max_bytes: int = _MAX_JSON_BODY_BYTES) -> dict[str, Any]:
                try:
                    length = int(self.headers.get("Content-Length", "0") or 0)
                except ValueError:
                    return {}
                if length <= 0:
                    return {}
                if length > max_bytes:
                    raise _PayloadTooLargeError("payload_too_large")
                raw = self.rfile.read(length)
                return json.loads(raw.decode("utf-8"))

            def do_HEAD(self) -> None:
                self.do_GET()

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path.rstrip("/") or "/"
                lower_path = path.lower()
                qs = parse_qs(parsed.query)
                host_hdr = self.headers.get("Host") or f"127.0.0.1:{proxy.actual_port}"
                base_url = f"http://{host_hdr}"

                if lower_path in ("/", "/manager", f"/{MANAGERFLE}"):
                    raw_b = getattr(proxy, "_ui_bytes", None)
                    gz_b = getattr(proxy, "_ui_gz", None)
                    etag_s = getattr(proxy, "_ui_etag", None)
                    if raw_b is None or gz_b is None or etag_s is None:
                        raw_b = get_web_manager_html().encode("utf-8")
                        gz_b = gzip.compress(raw_b, compresslevel=6)
                        etag_s = f'"{hashlib.md5(raw_b).hexdigest()[:12]}"'
                        proxy._ui_bytes = raw_b
                        proxy._ui_gz = gz_b
                        proxy._ui_etag = etag_s
                    if (self.headers.get("If-None-Match") or "").strip() == etag_s:
                        self.send_response(HTTPStatus.NOT_MODIFIED)
                        self.send_header("ETag", etag_s)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    use_gz = "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
                    self._send_bytes(
                        HTTPStatus.OK,
                        "text/html; charset=utf-8",
                        gz_b if use_gz else raw_b,
                        etag=etag_s,
                        is_gzip=use_gz,
                    )
                    return

                peer_raw = qs.get("peer_raw", ["0"])[0] == "1"
                share_peers = (
                    not peer_raw
                    and not get_setting_bool("Enable_Client", False)
                    and get_setting_bool("Enable_ZeroConf", True)
                    and proxy.multiroom is not None
                )

                def _serve_feed(ctype: str, gz: bytes, etag: str, kind: str, merge_fn: Callable[[bytes, str], bytes]) -> None:
                    if share_peers:
                        peer_sig = proxy.multiroom.get_peer_lineup_signature(kind)
                        eff_etag = f'"{etag.strip(chr(34))}:{peer_sig}"' if peer_sig and peer_sig != "none" else etag
                        inm = self.headers.get("If-None-Match", "")
                        if inm and inm == eff_etag:
                            self.send_response(HTTPStatus.NOT_MODIFIED)
                            self.send_header("ETag", eff_etag)
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        gz = merge_fn(gz, etag)
                        self._serve_gz_or_raw(ctype, gz, eff_etag)
                    else:
                        self._serve_gz_or_raw(ctype, gz, etag)

                if lower_path in ("/m3u", f"/{M3UFLE}"):
                    group = qs.get("group", [None])[0]
                    gz, etag = proxy.store.get_m3u(base_url=base_url, group_filter=group)
                    proxy.pvr_telemetry["m3u_last_fetch"] = int(time.time())
                    proxy.pvr_telemetry["m3u_last_etag"] = etag
                    _serve_feed(
                        "application/vnd.apple.mpegurl; charset=utf-8",
                        gz,
                        etag,
                        "m3u",
                        lambda b, e, g=group: proxy.multiroom.merge_peer_m3u(b, group_filter=g, base_etag=e),
                    )
                    return

                if lower_path in ("/xmltv", f"/{XMLTVFLE}"):
                    gz, etag = proxy.store.get_xmltv(base_url=base_url)
                    proxy.pvr_telemetry["xmltv_last_fetch"] = int(time.time())
                    proxy.pvr_telemetry["xmltv_last_etag"] = etag
                    _serve_feed(
                        "application/xml; charset=utf-8",
                        gz,
                        etag,
                        "xmltv",
                        lambda b, e: proxy.multiroom.merge_peer_xmltv(b, base_etag=e),
                    )
                    return

                if lower_path in ("/genres", f"/{GENREFLE}"):
                    gz, etag = proxy.store.get_genres()
                    proxy.pvr_telemetry["genres_last_fetch"] = int(time.time())
                    proxy.pvr_telemetry["genres_last_etag"] = etag
                    _serve_feed(
                        "application/xml; charset=utf-8",
                        gz,
                        etag,
                        "genres",
                        lambda b, e: proxy.multiroom.merge_peer_genres(b, base_etag=e),
                    )
                    return

                if lower_path in ("/tv_groups", f"/{TVGROUPFLE}"):
                    gz, etag = proxy.store.get_groups_xml(radio=False)
                    self._serve_gz_or_raw("application/xml; charset=utf-8", gz, etag)
                    return

                if lower_path in ("/radio_groups", f"/{RADIOGROUPFLE}"):
                    gz, etag = proxy.store.get_groups_xml(radio=True)
                    self._serve_gz_or_raw("application/xml; charset=utf-8", gz, etag)
                    return

                if lower_path in ("/providers", f"/{PROVIDERFLE}"):
                    gz, etag = proxy.store.get_providers_xml()
                    _serve_feed(
                        "application/xml; charset=utf-8",
                        gz,
                        etag,
                        "providers",
                        lambda b, e: proxy.multiroom.merge_peer_providers(b, base_etag=e),
                    )
                    return

                if lower_path == "/custom.css":
                    css_path = os.path.join(get_addon_data_dir(), "custom.css")
                    data = b"/* Custom PseudoTV Live Web UI CSS */\n"
                    if os.path.isfile(css_path):
                        with open(css_path, "rb") as fh:
                            data = fh.read()
                    self._send_bytes(HTTPStatus.OK, "text/css; charset=utf-8", data)
                    return

                if lower_path.startswith("/media/addon-overlay/"):
                    from .overlay import resolve_overlay_addon_file

                    rest = unquote(path[len("/media/addon-overlay/") :]).lstrip("/")
                    if "/" in rest:
                        aid, fname = rest.split("/", 1)
                        cand = resolve_overlay_addon_file(aid, fname)
                        if cand and os.path.isfile(cand):
                            with open(cand, "rb") as fh:
                                data = fh.read()
                            low_f = fname.lower()
                            if low_f.endswith((".jpg", ".jpeg")):
                                mime = "image/jpeg"
                            elif low_f.endswith(".gif"):
                                mime = "image/gif"
                            elif low_f.endswith(".webp"):
                                mime = "image/webp"
                            else:
                                mime = "image/png"
                            self._send_bytes(HTTPStatus.OK, mime, data, cache_control="public, max-age=3600")
                            return
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "media_not_found"})
                    return

                if lower_path == "/api/custom-image-preview":
                    raw_img = unquote(str(qs.get("path", [""])[0] or "")).strip()
                    if raw_img.startswith("special://"):
                        raw_img = translate_path(raw_img)
                    low_f = raw_img.lower()
                    _kodi_img_mimes = {
                        ".png": "image/png",
                        ".jpg": "image/jpeg",
                        ".jpeg": "image/jpeg",
                        ".gif": "image/gif",
                        ".webp": "image/webp",
                        ".bmp": "image/bmp",
                        ".tga": "image/x-tga",
                        ".tif": "image/tiff",
                        ".tiff": "image/tiff",
                    }
                    ext = os.path.splitext(low_f)[1]
                    allowed_img_roots = [
                        get_addon_data_dir(),
                        get_addon_path(),
                        translate_path("special://profile"),
                        translate_path("special://home/addons"),
                    ]
                    if raw_img and ext in _kodi_img_mimes:
                        if not _is_within_dirs(raw_img, allowed_img_roots):
                            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden_path"})
                            return
                        if os.path.isfile(raw_img):
                            with open(raw_img, "rb") as fh:
                                data = fh.read()
                            if _is_valid_image_bytes(data, ext):
                                self._send_bytes(HTTPStatus.OK, _kodi_img_mimes[ext], data, cache_control="no-cache")
                                return
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "image_not_found"})
                    return

                if lower_path == "/favicon.ico":
                    ico_path = os.path.join(get_addon_path(), "resources", "skins", "default", "media", "logo.ico")
                    if os.path.isfile(ico_path):
                        with open(ico_path, "rb") as fh:
                            self._send_bytes(HTTPStatus.OK, "image/x-icon", fh.read())
                        return
                    self.send_response(HTTPStatus.NO_CONTENT)
                    self.end_headers()
                    return

                if lower_path.startswith("/media/"):
                    rel = unquote(path[len("/media/") :]).lstrip("/")
                    media_dir = os.path.join(get_addon_path(), "resources", "skins", "default", "media")
                    if rel.lower().startswith("overlays/"):
                        fname = os.path.basename(rel[len("overlays/") :])
                        cands = [os.path.join(media_dir, "overlays", fname)]
                    else:
                        fname = os.path.basename(rel)
                        cands = [
                            os.path.join(media_dir, sub, fname) if sub else os.path.join(media_dir, fname)
                            for sub in ("", "backgrounds", "overlays")
                        ]
                    for cand in cands:
                        if os.path.isfile(cand):
                            with open(cand, "rb") as fh:
                                data = fh.read()
                            if fname.lower().endswith((".jpg", ".jpeg")):
                                mime = "image/jpeg"
                            elif fname.lower().endswith(".gif"):
                                mime = "image/gif"
                            elif fname.lower().endswith(".ico"):
                                mime = "image/x-icon"
                            else:
                                mime = "image/png"
                            self._send_bytes(HTTPStatus.OK, mime, data, cache_control="public, max-age=3600")
                            return
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "media_not_found"})
                    return

                if lower_path.startswith("/peer-logo/"):
                    rest = unquote(path[len("/peer-logo/") :]).lstrip("/")
                    if "/" in rest and proxy.db is not None and hasattr(proxy.db, "get_peer_logo"):
                        tag, fname = rest.split("/", 1)
                        hit = proxy.db.get_peer_logo(f"{tag}/{os.path.basename(fname)}")
                        if hit:
                            self._send_bytes(HTTPStatus.OK, hit[1], hit[0], cache_control="public, max-age=3600")
                            return
                    name = os.path.basename(rest)
                    img_bytes, mime = proxy._resolve_logo(name)
                    self._send_bytes(HTTPStatus.OK, mime, img_bytes, cache_control="public, max-age=3600")
                    return

                if lower_path.startswith(("/logos/", "/logo/")):
                    prefix = "/logos/" if lower_path.startswith("/logos/") else "/logo/"
                    name = unquote(path[len(prefix) :])
                    img_bytes, mime = proxy._resolve_logo(name)
                    self._send_bytes(HTTPStatus.OK, mime, img_bytes, cache_control="public, max-age=3600")
                    return

                if lower_path == "/api/thumb":
                    thumb_url = qs.get("url", [""])[0]
                    fallback = qs.get("fallback", [""])[0]
                    raw: bytes | None = None
                    if thumb_url:
                        t_low = thumb_url.lower()
                        allow_thumb = True
                        if t_low.startswith(("http://", "https://")):
                            tp = urlparse(thumb_url)
                            thost = (tp.hostname or "").lower().strip("[]")
                            if thost == "169.254.169.254" or thost.startswith("169.254."):
                                allow_thumb = False
                            elif thost in ("localhost", "127.0.0.1", "::1") and tp.port != proxy.actual_port:
                                allow_thumb = False
                        elif not t_low.startswith(("image://", "special://", "resource://", "smb://", "nfs://")):
                            allowed_img_roots = [
                                get_addon_data_dir(),
                                get_addon_path(),
                                translate_path("special://profile"),
                                translate_path("special://home/addons"),
                            ]
                            allow_thumb = _is_within_dirs(thumb_url, allowed_img_roots)
                        if allow_thumb:
                            raw = proxy.logos._read_vfs_or_http(thumb_url)
                    if raw and _is_valid_image_bytes(raw):
                        if raw.startswith(b"\xff\xd8\xff"):
                            mime = "image/jpeg"
                        elif raw.startswith(b"GIF8"):
                            mime = "image/gif"
                        elif len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
                            mime = "image/webp"
                        else:
                            mime = "image/png"
                        self._send_bytes(HTTPStatus.OK, mime, raw)
                        return
                    img_bytes, mime = proxy._resolve_logo(fallback)
                    self._send_bytes(HTTPStatus.OK, mime, img_bytes)
                    return

                if lower_path.startswith("/now/"):
                    cid = unquote(path[len("/now/") :])
                    now_prog = proxy.store.get_now_playing(cid)
                    if not now_prog:
                        ch_cfg = proxy.store.get_channel(cid)
                        msg = (
                            f"No programme scheduled right now on '{ch_cfg.name}' — rebuild guide or check channel sources."
                            if ch_cfg is not None
                            else f"Channel '{cid}' is not loaded in PseudoTV Live."
                        )
                        self._send_json(
                            HTTPStatus.NOT_FOUND,
                            {"error": "nothing_scheduled" if ch_cfg else "channel_not_found", "message": msg},
                        )
                        return
                    self._send_json(HTTPStatus.OK, now_prog)
                    return

                if lower_path.startswith("/upnext/"):
                    cid = unquote(path[len("/upnext/") :])
                    at_raw = qs.get("at", [""])[0]
                    max_raw = qs.get("max", [""])[0]
                    at_ts = int(at_raw) if at_raw.lstrip("-").isdigit() else None
                    max_next = max(1, min(20, int(max_raw))) if max_raw.isdigit() else 4
                    curr, upnext = proxy.store.get_playing_and_upnext(cid, now_ts=at_ts, max_next=max_next)
                    self._send_json(HTTPStatus.OK, {"current": curr, "upnext": upnext})
                    return

                if lower_path == "/peer-now":
                    purl = unquote(qs.get("peer", [""])[0]).strip()
                    chid = unquote(qs.get("chid", [""])[0]).strip()
                    if purl and chid and proxy.multiroom is not None:
                        prog = proxy.multiroom.get_cached_peer_now(purl, chid)
                        if prog and prog.get("path"):
                            self._send_json(HTTPStatus.OK, prog)
                            return
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                    return

                if lower_path.startswith("/lineup/"):
                    cid = unquote(path[len("/lineup/") :])
                    max_raw = qs.get("limit", [""])[0]
                    lim = max(1, min(500, int(max_raw))) if max_raw.isdigit() else 250
                    items = proxy.store.get_lineup(cid)[:lim]
                    if not items:
                        cfg = proxy.store.get_channel(cid)
                        if cfg and (cfg.radio or any(p.lower().startswith("musicdb://") for p in cfg.source_paths)):
                            rkey = f"radio_lineup:{cid}:{'|'.join(cfg.source_paths)}:{lim}"
                            cached_items, _ = proxy.db.load_library_cache(rkey, max_age_sec=3600)
                            if cached_items is not None:
                                items = cached_items
                            else:
                                items = [
                                    it
                                    for it in fetch_source_items(
                                        cfg.source_type,
                                        cfg.source_paths,
                                        limit=lim,
                                        channel_id=cfg.id,
                                        db=proxy.db,
                                        order="random",
                                    )
                                    if it and it.get("path") and not str(it["path"]).lower().startswith(("musicdb://", "videodb://", "library://"))
                                ][:lim]
                                if items:
                                    proxy.db.save_library_cache(rkey, items)
                    if proxy.db is not None and hasattr(proxy.db, "load_dead_paths"):
                        dead = proxy.db.load_dead_paths()
                        if dead:
                            items = [it for it in items if str(it.get("path") or "") not in dead]
                    self._send_json(HTTPStatus.OK, {"items": items})
                    return

                if lower_path == "/api/dead-paths":
                    dead = proxy.db.load_dead_paths() if proxy.db is not None and hasattr(proxy.db, "load_dead_paths") else set()
                    self._send_json(HTTPStatus.OK, {"count": len(dead), "paths": sorted(dead)[:200]})
                    return

                if lower_path == "/api/presets":
                    raw = proxy.db.get_kv("rule_presets") if proxy.db is not None else {}
                    presets = raw if isinstance(raw, dict) else {}
                    self._send_json(HTTPStatus.OK, {"ok": True, "presets": presets})
                    return

                if lower_path == "/api/starter-packs":
                    custom_raw = proxy.db.get_kv("custom_starter_packs", {}) if proxy.db is not None else {}
                    custom_packs = custom_raw if isinstance(custom_raw, dict) else {}
                    all_packs = [
                        {"id": k, "name": v["name"], "description": v.get("description", ""), "custom": False, "channels": [c.get("name", "") for c in v.get("channels", [])]}
                        for k, v in _STARTER_PACKS.items()
                    ]
                    for k, v in custom_packs.items():
                        if isinstance(v, dict) and isinstance(v.get("channels"), list):
                            all_packs.append({"id": k, "name": v.get("name", k), "description": v.get("description", "Custom starter pack"), "custom": True, "channels": [c.get("name", "") for c in v.get("channels", []) if isinstance(c, dict)]})
                    self._send_json(HTTPStatus.OK, {"ok": True, "packs": all_packs, "min_channels": 2, "max_channels": 12})
                    return

                if lower_path == "/api/starter-packs/discover":
                    import json as _json
                    from .kodi_rpc import KodiRPC
                    from .mdblist import (
                        fetch_mdblist_public_list,
                        fetch_mdblist_trending_lists,
                        get_mdblist_api_key,
                    )
                    from .trakt import (
                        build_kodi_library_index,
                        fetch_trakt_public_list,
                        fetch_trakt_trending_lists,
                        get_trakt_client_id,
                        match_trakt_items_to_kodi,
                    )

                    do_match = qs.get("match", ["0"])[0].lower() in ("1", "true", "yes")
                    force_refresh = qs.get("refresh", ["0"])[0].lower() in ("1", "true", "yes")
                    now_ts = int(time.time())
                    candidates: list[dict[str, Any]] = []
                    cached_used = False
                    if not force_refresh and proxy.db is not None and hasattr(proxy.db, "get_meta"):
                        try:
                            raw_c = proxy.db.get_meta("dynamic_packs_cache", "")
                            if raw_c:
                                obj = _json.loads(raw_c)
                                if isinstance(obj, dict) and (now_ts - int(obj.get("fetched_at") or 0)) < 86400:
                                    candidates = list(obj.get("candidates") or [])
                                    cached_used = bool(candidates)
                        except Exception:
                            pass
                    if not candidates:
                        try:
                            cid_tr = get_trakt_client_id()
                            for lst in (fetch_trakt_trending_lists(client_id=cid_tr) or [])[:12]:
                                u = str(lst.get("path") or lst.get("url") or "").strip() if isinstance(lst, dict) else ""
                                if u:
                                    candidates.append({
                                        "src": "trakt",
                                        "title": str(lst.get("name") or lst.get("title") or "Trakt List"),
                                        "url": u,
                                        "desc": str(lst.get("description") or "")[:140],
                                        "item_count": int(lst.get("item_count") or 0),
                                    })
                        except Exception:
                            pass
                        try:
                            mk = get_mdblist_api_key()
                            for lst in (fetch_mdblist_trending_lists(api_key=mk) or [])[:12]:
                                u = str(lst.get("path") or lst.get("url") or "").strip() if isinstance(lst, dict) else ""
                                if u:
                                    candidates.append({
                                        "src": "mdblist",
                                        "title": str(lst.get("name") or lst.get("title") or "MDBList"),
                                        "url": u,
                                        "desc": str(lst.get("description") or "")[:140],
                                        "item_count": int(lst.get("item_count") or 0),
                                    })
                        except Exception:
                            pass
                        if candidates and proxy.db is not None and hasattr(proxy.db, "set_meta"):
                            try:
                                proxy.db.set_meta("dynamic_packs_cache", _json.dumps({"fetched_at": now_ts, "candidates": candidates}))
                            except Exception:
                                pass

                    def _fmt_dyn_desc(cand_d: dict[str, Any], rules_d: dict[str, Any], is_tv_d: bool, count_txt: str) -> str:
                        raw_d = str(cand_d.get("desc") or "").strip()
                        if len(raw_d) >= 24:
                            return raw_d[:140]
                        src_lbl = "Trakt" if cand_d.get("src") == "trakt" else "MDBList"
                        media_lbl = "TV show" if is_tv_d else "movie"
                        bits = [f"Trending {src_lbl} {media_lbl} lineup"]
                        if count_txt:
                            bits.append(f"({count_txt})")
                        sched = []
                        if rules_d.get("year_min"):
                            sched.append(f"{rules_d['year_min']}–{rules_d.get('year_max', '')}")
                        if rules_d.get("daypart") == "night_mature":
                            sched.append("late-night slot")
                        elif rules_d.get("daypart") == "day_family":
                            sched.append("family-safe daytime")
                        if rules_d.get("rating_max"):
                            sched.append(f"capped at {rules_d['rating_max']}")
                        tail = f" featuring {', '.join(sched)}." if sched else " sorted newest-first for instant playback."
                        return " ".join(bits) + tail

                    def _group_dynamic_packs(items_in: list[dict[str, Any]]) -> list[dict[str, Any]]:
                        buckets_def = (
                            ("horror_thriller", "Horror & Thrillers Pack", ("horror", "slasher", "midnight", "scary", "thriller", "zombie", "ghost", "vampire", "spooky")),
                            ("scifi_fantasy", "Sci-Fi & Fantasy Pack", ("sci-fi", "scifi", "science fiction", "space", "fantasy", "star wars", "marvel", "superhero", "comic")),
                            ("family_anim", "Family & Animation Pack", ("family", "kids", "cartoon", "animated", "animation", "disney", "pixar", "anime", "ghibli")),
                            ("decades_classics", "Classics & Top Rated Pack", ("80s", "90s", "70s", "60s", "2000s", "classic", "retro", "vintage", "cult", "oscar", "criterion", "imdb", "top ")),
                            ("comedy_romance", "Comedy & Romance Pack", ("comedy", "sitcom", "funny", "rom-com", "romcom", "romance")),
                            ("trending_tv", "Trending TV Series Pack", ("tv", "series", "show", "binge", "season")),
                            ("trending_movies", "Trending Movies Pack", ()),
                        )
                        grouped: dict[str, list[dict[str, Any]]] = {bid: [] for bid, _, _ in buckets_def}
                        for it in items_in:
                            tl = str(it.get("name") or "").lower()
                            placed = False
                            for bid, _bname, kws in buckets_def:
                                if kws and any(k in tl for k in kws):
                                    grouped[bid].append(it)
                                    placed = True
                                    break
                            if not placed:
                                grouped["trending_movies"].append(it)
                        packs_out: list[dict[str, Any]] = []
                        for bid, bname, _ in buckets_def:
                            members = grouped[bid][:6]
                            if not members:
                                continue
                            srcs = sorted({("Trakt" if m.get("source") == "trakt" else "MDBList") for m in members})
                            ch_list = [m["channel"] for m in members if isinstance(m.get("channel"), dict)]
                            total_matched = sum(int(m.get("match_count") or 0) for m in members if m.get("match_count") is not None)
                            has_match = any(m.get("match_count") is not None for m in members)
                            sub_note = f"{len(ch_list)} sub-channels" if len(ch_list) > 1 else "1 channel"
                            m_note = f" ({total_matched} local matches)" if has_match else ""
                            packs_out.append({
                                "id": f"dynpack_{bid}",
                                "name": bname,
                                "source": "+".join(srcs).lower(),
                                "description": f"Dynamic {' & '.join(srcs)} lineup grouping {sub_note}{m_note} as decimal sub-channels.",
                                "match_count": total_matched if has_match else None,
                                "total_count": sum(int(m.get("total_count") or 0) for m in members),
                                "channels": ch_list,
                                "channel_names": [c.get("name", "") for c in ch_list],
                            })
                        return packs_out

                    if not do_match:
                        fast_items = []
                        for idx, cand in enumerate(candidates, 1):
                            t_low = cand["title"].lower()
                            is_tv_f = "tv" in t_low or "series" in t_low or "show" in t_low
                            rules: dict[str, Any] = {"order": "recent_first"}
                            if any(k in t_low for k in ("horror", "midnight", "slasher", "scary", "thriller")):
                                rules["daypart"] = "night_mature"
                                rules["active_hours"] = "22:00-03:00"
                            elif any(k in t_low for k in ("family", "kids", "cartoon", "disney", "pixar")):
                                rules["daypart"] = "day_family"
                                rules["rating_max"] = "PG"
                            tot_c = int(cand.get("item_count") or 0)
                            fast_items.append({
                                "id": f"dyn_{cand['src']}_{idx}",
                                "name": cand["title"],
                                "source": cand["src"],
                                "description": _fmt_dyn_desc(cand, rules, is_tv_f, f"{tot_c} items" if tot_c else ""),
                                "match_count": None,
                                "total_count": tot_c,
                                "channel": {
                                    "name": cand["title"],
                                    "source_type": "trakt",
                                    "source_paths": [cand["url"]],
                                    "groups": ["TV Shows"] if is_tv_f else ["Movies"],
                                    "rules": rules,
                                    "filler_mode": "bumper,commercial" if is_tv_f else "bumper,rating,trailer",
                                },
                            })
                        self._send_json(HTTPStatus.OK, {"ok": True, "packs": _group_dynamic_packs(fast_items), "cached": cached_used, "matched": False, "skipped_empty": 0})
                        return

                    from .mem_store import _is_low_ram_soc
                    from .services import _read_mem_available_kb

                    avail_kb = _read_mem_available_kb()
                    can_cache_idx = (not _is_low_ram_soc()) and (avail_kb is None or avail_kb >= 512 * 1024)
                    cached_idx_entry = getattr(proxy, "_kodi_lib_idx_cache", None) if can_cache_idx else None
                    if cached_idx_entry and (now_ts - int(cached_idx_entry[0])) < 300:
                        lib_idx, lib_m_cnt, lib_s_cnt = cached_idx_entry[1], cached_idx_entry[2], cached_idx_entry[3]
                    else:
                        kodi_movies = KodiRPC.get_movies(limit=0) or []
                        kodi_shows = KodiRPC.get_tvshows(limit=0) or []
                        if not kodi_movies and not kodi_shows:
                            self._send_json(HTTPStatus.OK, {"ok": True, "packs": [], "matched": True, "skipped_empty": len(candidates), "reason": "empty_library"})
                            return
                        lib_idx = build_kodi_library_index(kodi_movies, kodi_shows)
                        lib_m_cnt, lib_s_cnt = len(kodi_movies), len(kodi_shows)
                        if can_cache_idx:
                            proxy._kodi_lib_idx_cache = (now_ts, lib_idx, lib_m_cnt, lib_s_cnt)

                    def _match_one(cand: dict[str, Any]) -> dict[str, Any] | None:
                        try:
                            items = (
                                fetch_mdblist_public_list(cand["url"], db=proxy.db)
                                if cand["src"] == "mdblist"
                                else fetch_trakt_public_list(cand["url"])
                            ) or []
                            matched, stats = match_trakt_items_to_kodi(
                                items, prebuilt_index=lib_idx
                            )
                        except Exception:
                            return None
                        mc = int(stats.get("matched") or len(matched) or 0)
                        if mc <= 0:
                            return None
                        yrs = [int((m.get("meta") or {}).get("year") or m.get("year") or 0) for m in matched]
                        yrs = [y for y in yrs if y >= 1900]
                        is_tv = sum(1 for m in matched if str(m.get("media") or "").lower() in ("episode", "tvshow")) > len(matched) / 2
                        t_low = cand["title"].lower()
                        rules: dict[str, Any] = {"order": "recent_first"}
                        if yrs:
                            rules["year_min"] = min(yrs)
                            rules["year_max"] = max(yrs)
                        if any(k in t_low for k in ("horror", "midnight", "slasher", "scary", "thriller")):
                            rules["daypart"] = "night_mature"
                            rules["active_hours"] = "22:00-03:00"
                        elif any(k in t_low for k in ("family", "kids", "cartoon", "disney", "pixar")):
                            rules["daypart"] = "day_family"
                            rules["rating_max"] = "PG"
                        tot_m = int(stats.get("total") or len(items) or mc)
                        return {
                            "name": cand["title"],
                            "source": cand["src"],
                            "description": _fmt_dyn_desc(cand, rules, is_tv, f"{mc}/{tot_m} matched locally"),
                            "match_count": mc,
                            "total_count": tot_m,
                            "channel": {
                                "name": cand["title"],
                                "source_type": "trakt",
                                "source_paths": [cand["url"]],
                                "groups": ["TV Shows"] if is_tv else ["Movies"],
                                "rules": rules,
                                "filler_mode": "bumper,commercial" if is_tv else "bumper,rating,trailer",
                            },
                        }

                    matched_packs: list[dict[str, Any]] = []
                    skipped_empty = 0
                    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                        for res_p in ex.map(_match_one, candidates):
                            if res_p is None:
                                skipped_empty += 1
                            else:
                                res_p["id"] = f"dyn_{res_p['source']}_{len(matched_packs) + 1}"
                                matched_packs.append(res_p)
                    matched_packs.sort(key=lambda x: x["match_count"], reverse=True)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "packs": _group_dynamic_packs(matched_packs),
                            "cached": cached_used,
                            "matched": True,
                            "skipped_empty": skipped_empty,
                            "library_movies": lib_m_cnt,
                            "library_shows": lib_s_cnt,
                        },
                    )
                    return

                if lower_path == "/events":
                    sub_q: queue.Queue = queue.Queue(maxsize=32)
                    with proxy._sse_lock:
                        while len(proxy._sse_subs) >= 6:
                            oldest = proxy._sse_subs.pop(0)
                            try:
                                oldest.put_nowait(None)
                            except queue.Full:
                                pass
                        proxy._sse_subs.append(sub_q)
                    try:
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", "text/event-stream")
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Connection", "keep-alive")
                        self.send_header("X-Content-Type-Options", "nosniff")
                        sse_origin = (self.headers.get("Origin") or "").strip()
                        if sse_origin and _is_local_or_lan_origin(sse_origin):
                            self.send_header("Access-Control-Allow-Origin", sse_origin)
                            self.send_header("Vary", "Origin")
                        self.end_headers()
                        self.wfile.write(b": connected\n\n")
                        self.wfile.flush()
                        while proxy._server is not None:
                            try:
                                ev = sub_q.get(timeout=10.0)
                                if ev is None:
                                    break
                                msg = f"data: {json.dumps(ev)}\n\n".encode()
                                self.wfile.write(msg)
                                self.wfile.flush()
                            except queue.Empty:
                                self.wfile.write(b": ping\n\n")
                                self.wfile.flush()
                    except OSError:
                        pass
                    finally:
                        with proxy._sse_lock:
                            if sub_q in proxy._sse_subs:
                                proxy._sse_subs.remove(sub_q)
                    return

                if lower_path == "/api/qr":
                    from .utilities import generate_qr_png

                    target_url = qs.get("url", [""])[0].strip()
                    if not target_url:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "missing_url"})
                        return
                    qr_path = generate_qr_png(target_url)
                    if qr_path and os.path.isfile(qr_path):
                        with open(qr_path, "rb") as fh:
                            self._send_bytes(HTTPStatus.OK, "image/png", fh.read())
                        return
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "qr_unavailable"})
                    return

                if lower_path == "/api/trakt/callback":
                    code_txt = qs.get("code", [""])[0]
                    html_ok = (
                        "<!DOCTYPE html><html><body style='font-family:sans-serif;background:#00203a;color:#fff;padding:32px'>"
                        "<h2>Trakt Authorization Received</h2>"
                        f"<p>Authorization code: <code>{code_txt or 'none'}</code></p>"
                        "<p>You can close this tab and return to PseudoTV Live Channel Studio.</p>"
                        "</body></html>"
                    ).encode()
                    self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html_ok)
                    return

                if lower_path == "/api/lists/preset":
                    from .mdblist import (
                        fetch_mdblist_public_list,
                        fetch_mdblist_public_preset,
                        get_mdblist_api_key,
                    )
                    from .trakt import (
                        fetch_trakt_public_list,
                        get_trakt_client_id,
                        match_trakt_items_to_kodi,
                    )

                    kind = qs.get("kind", ["trending/movies"])[0].strip()
                    sources_used: list[str] = []
                    merged_lists: list[dict[str, Any]] = []
                    seen_paths: set[str] = set()
                    sample: list[str] = []
                    missing_all: list[str] = []
                    total_raw = 0

                    if get_trakt_client_id():
                        t_uri = f"trakt://{kind}"
                        t_raw = fetch_trakt_public_list(t_uri)
                        if t_raw:
                            sources_used.append("Trakt")
                            total_raw += len(t_raw)
                            t_matched, t_stats = match_trakt_items_to_kodi(t_raw)
                            merged_lists.append({"source": "trakt", "name": kind.replace("/", " ").title(), "item_count": len(t_raw), "path": t_uri})
                            for it in t_matched:
                                p = it.get("path") or ""
                                if p and p not in seen_paths:
                                    seen_paths.add(p)
                                    sample.append(f"[Trakt] {it.get('title', 'Item')}")
                            missing_all.extend(f"[Trakt] {m}" for m in (t_stats.get("missing") or [])[:8])

                    m_lists = fetch_mdblist_public_preset(kind)[:3]
                    for ml in m_lists:
                        merged_lists.append(ml)
                        m_raw = fetch_mdblist_public_list(ml["path"])
                        if m_raw:
                            if "MDBList" not in sources_used:
                                sources_used.append("MDBList")
                            total_raw += len(m_raw)
                            m_matched, m_stats = match_trakt_items_to_kodi(m_raw)
                            for it in m_matched:
                                p = it.get("path") or ""
                                if p and p not in seen_paths:
                                    seen_paths.add(p)
                                    sample.append(f"[MDBList] {it.get('title', 'Item')}")
                            missing_all.extend(f"[MDBList] {m}" for m in (m_stats.get("missing") or [])[:6])

                    if not sources_used and not get_trakt_client_id() and not get_mdblist_api_key():
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"ok": False, "error": "Set Trakt Client ID or MDBList API Key in Settings -> AI & Integrations first."},
                        )
                        return

                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "path": merged_lists[0]["path"] if merged_lists else f"trakt://{kind}",
                            "sources": sources_used,
                            "matched": len(seen_paths),
                            "total": total_raw,
                            "sample": sample[:12],
                            "missing": missing_all[:15],
                            "lists": merged_lists,
                        },
                    )
                    return

                if lower_path == "/api/lists/user":
                    from .mdblist import fetch_mdblist_user_lists, get_mdblist_api_key
                    from .trakt import (
                        fetch_trakt_user_lists,
                        get_trakt_client_id,
                        get_trakt_username,
                    )

                    has_trakt = bool(get_trakt_client_id())
                    has_mdb = bool(get_mdblist_api_key())
                    if not has_trakt and not has_mdb:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"ok": False, "error": "Set Trakt Client ID or MDBList API Key in Settings -> AI & Integrations first."},
                        )
                        return
                    uname = qs.get("username", [""])[0] or get_trakt_username()
                    t_lists = [{"source": "trakt", **l} for l in fetch_trakt_user_lists(uname)] if has_trakt else []
                    m_lists = fetch_mdblist_user_lists() if has_mdb else []
                    merged: list[dict[str, Any]] = []
                    for i in range(max(len(t_lists), len(m_lists))):
                        if i < len(t_lists):
                            merged.append(t_lists[i])
                        if i < len(m_lists):
                            merged.append(m_lists[i])
                    self._send_json(HTTPStatus.OK, {"ok": True, "lists": merged})
                    return

                if lower_path == "/api/trakt/user-lists":
                    from .trakt import (
                        fetch_trakt_user_lists,
                        get_trakt_client_id,
                        get_trakt_username,
                    )

                    if not get_trakt_client_id():
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"ok": False, "error": "Set Trakt Client ID in Settings first."},
                        )
                        return
                    uname = qs.get("username", [""])[0] or get_trakt_username()
                    lists = [{"source": "trakt", **l} for l in fetch_trakt_user_lists(uname)]
                    self._send_json(HTTPStatus.OK, {"ok": True, "username": uname, "lists": lists})
                    return

                if lower_path == "/api/mdblist/user-lists":
                    from .mdblist import fetch_mdblist_user_lists, get_mdblist_api_key

                    if not get_mdblist_api_key():
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"ok": False, "error": "Set MDBList API Key in Settings -> AI & Integrations first."},
                        )
                        return
                    lists = fetch_mdblist_user_lists()
                    self._send_json(HTTPStatus.OK, {"ok": True, "lists": lists})
                    return

                if lower_path == "/api/trakt/search":
                    from .mdblist import search_mdblist_lists
                    from .trakt import get_trakt_client_id, search_trakt_public_lists

                    has_trakt = bool(get_trakt_client_id())
                    q_txt = qs.get("q", [""])[0]
                    t_lists = [{"source": "trakt", **l} for l in search_trakt_public_lists(q_txt)] if has_trakt else []
                    m_lists = search_mdblist_lists(q_txt)
                    merged: list[dict[str, Any]] = []
                    for i in range(max(len(t_lists), len(m_lists))):
                        if i < len(t_lists):
                            merged.append(t_lists[i])
                        if i < len(m_lists):
                            merged.append(m_lists[i])
                    self._send_json(HTTPStatus.OK, {"ok": True, "lists": merged})
                    return

                if lower_path == "/api/logs":
                    from .kodi_compat import get_recent_logs, read_kodi_log_tail

                    mode = qs.get("mode", ["addon"])[0].lower()
                    if mode == "addon":
                        lines = get_recent_logs("all")
                        log_path = "in-memory ring buffer"
                    else:
                        log_path, lines = read_kodi_log_tail(mode=mode)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "mode": mode,
                            "debug_enabled": get_setting_bool("Debug_Enable", False),
                            "log_path": log_path,
                            "lines": lines,
                        },
                    )
                    return

                if lower_path == "/api/status":
                    pvr_sync = (
                        proxy.pvr_monitor.last_report
                        if proxy.pvr_monitor is not None
                        else {"state": "unknown", "telemetry": proxy.pvr_telemetry}
                    )
                    data_dir = get_addon_data_dir()
                    db_bytes = 0
                    for fn in ("pseudotv_mem.db", "pseudotv_mem.db-wal"):
                        fp = os.path.join(data_dir, fn)
                        if os.path.isfile(fp):
                            db_bytes += os.path.getsize(fp)
                    ai_dir = os.path.join(data_dir, "ai_logos")
                    ai_cnt = len(os.listdir(ai_dir)) if os.path.isdir(ai_dir) else 0
                    db_counts = proxy.db.cache_counts() if proxy.db is not None else {}
                    with proxy._sse_lock:
                        sse_cnt = len(proxy._sse_subs)
                    friendly_name = detect_friendly_name()
                    raw_host = (socket.gethostname() or "").strip()
                    host_display = (
                        friendly_name
                        if (not raw_host or raw_host.lower() in ("localhost", "localhost.localdomain", "127.0.0.1", "::1"))
                        else raw_host
                    )
                    sys_info = {
                        "os": f"{platform.system()} {platform.release()}".strip(),
                        "arch": platform.machine(),
                        "python": platform.python_version(),
                        "hostname": host_display,
                        "friendly_name": friendly_name,
                        "port": proxy.actual_port,
                        "sse_clients": sse_cnt,
                        "kodi_build": get_info_label("System.BuildVersion") if IN_KODI else "Standalone",
                        "kodi_dbs": _detect_kodi_dbs(),
                        "db_bytes": db_bytes,
                        "ai_logos_cached": ai_cnt,
                        "logos_cached": len(proxy.logos._byte_cache),
                        "durations_cached": db_counts.get("durations_cached", 0),
                        "trailers_cataloged": db_counts.get("trailers_cataloged", 0),
                        "library_cached": db_counts.get("library_cached", 0),
                        "trakt_cached": db_counts.get("trakt_cached", 0),
                        "user_folder": get_setting("User_Folder", ""),
                        "default_cache_on_profile": (
                            not (get_setting("User_Folder", "") or "").strip()
                            or "special://profile" in (get_setting("User_Folder", "") or "").lower()
                        ),
                        "file_export": get_setting_bool("Enable_File_Export", False),
                        "cache_disabled": get_setting_bool("Disable_Cache", False),
                        "remote_fillers": (
                            (
                                proxy.filler_pool.load_cached_remote_fillers(max_age_sec=86400)
                                if not any((getattr(proxy.filler_pool, "_remote_source_counts", {}) or {}).values())
                                and hasattr(proxy.filler_pool, "load_cached_remote_fillers")
                                else dict(getattr(proxy.filler_pool, "_remote_source_counts", {}) or {})
                            )
                            if proxy.filler_pool is not None
                            else {}
                        ),
                        "remote_fillers_enabled": bool(
                            get_setting_bool("Include_Adverts_iSpot", False)
                            or get_setting_bool("Include_Trailers_TrailerDB", False)
                            or get_setting_bool("Include_Bumpers_AVID", False)
                        ),
                        "lib_index": (
                            lambda _e, _lr, _av: {
                                "cached": bool(_e),
                                "movies": int(_e[2]) if _e else 0,
                                "shows": int(_e[3]) if _e else 0,
                                "age_sec": max(0, int(time.time()) - int(_e[0])) if _e else 0,
                                "allowed": (not _lr) and (_av is None or _av >= 512 * 1024),
                            }
                        )(
                            getattr(proxy, "_kodi_lib_idx_cache", None),
                            __import__("resources.lib.mem_store", fromlist=["_is_low_ram_soc"])._is_low_ram_soc(),
                            __import__("resources.lib.services", fromlist=["_read_mem_available_kb"])._read_mem_available_kb(),
                        ),
                        "filler_counts": proxy.filler_pool.counts() if proxy.filler_pool is not None else {},
                    }
                    from .multiroom import get_fillers_updated_at, get_ledger_updated_at, get_lineup_updated_at, get_seasonal_updated_at

                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "version": ADDON_VERSION,
                            "uptime_sec": int(time.time() - proxy.started_at),
                            "store_version": proxy.store.version,
                            "multiroom_client": get_setting_bool("Enable_Client", False),
                            "peer_lineup_sync": get_setting_bool("Enable_Peer_Lineup_Sync", False),
                            "lineup_updated_at": get_lineup_updated_at(proxy.db),
                            "seasonal_updated_at": get_seasonal_updated_at(proxy.db),
                            "fillers_updated_at": get_fillers_updated_at(proxy.db),
                            "ledger_updated_at": get_ledger_updated_at(proxy.db),
                            "remote_server": get_setting("Remote_Server_URL", ""),
                            "pvr_sync": pvr_sync,
                            "memory": proxy.store.memory_stats(),
                            "system": sys_info,
                        },
                    )
                    return

                if lower_path == "/api/youtube/cookies":
                    raw_path = (get_setting("Youtube_Cookies", "") or "").strip() or "special://profile/addon_data/plugin.video.pseudotv.live/www.youtube.com_cookies.txt"
                    cpath = translate_path(raw_path)
                    if not _is_within_dirs(cpath, [get_addon_data_dir()]):
                        self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden_path"})
                        return
                    content = ""
                    exists = os.path.isfile(cpath)
                    if exists:
                        try:
                            with open(cpath, encoding="utf-8", errors="replace") as fh:
                                content = fh.read()
                        except Exception:
                            content = ""
                    self._send_json(HTTPStatus.OK, {"ok": True, "path": cpath, "exists": exists, "content": content})
                    return

                if lower_path == "/api/overlay-options":
                    from .overlay import list_overlay_vignettes

                    addons_param = (qs.get("addons") or [None])[0]
                    self._send_json(HTTPStatus.OK, {"ok": True, "options": list_overlay_vignettes(addons_param)})
                    return

                if lower_path == "/api/resource-addons":
                    from .fillers import (
                        _DEFAULT_ADVERT_ADDONS,
                        _DEFAULT_BUMPER_ADDONS,
                        _DEFAULT_RATING_ADDONS,
                    )
                    from .logos import _LOOSE_RESOURCE_ADDONS, _XBT_RESOURCE_ADDONS

                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "images": KodiRPC.get_resource_addons("images"),
                            "videos": KodiRPC.get_resource_addons("videos"),
                            "defaults": {
                                "Resource_Logos": list(_LOOSE_RESOURCE_ADDONS) + list(_XBT_RESOURCE_ADDONS),
                                "Resource_Overlays": ["resource.images.overlays.crttv"],
                                "Resource_Bumpers": list(_DEFAULT_BUMPER_ADDONS),
                                "Resource_Ratings": list(_DEFAULT_RATING_ADDONS),
                                "Resource_Codecs": [],
                                "Resource_Adverts": list(_DEFAULT_ADVERT_ADDONS),
                                "Resource_Trailers": [],
                            },
                        },
                    )
                    return

                if lower_path == "/api/settings":
                    vals = {}
                    for k, tp, dflt in _WEB_SETTINGS_SCHEMA:
                        if tp == "bool":
                            vals[k] = get_setting_bool(k, bool(dflt))
                        elif tp == "int":
                            vals[k] = get_setting_int(k, int(dflt))
                        else:
                            vals[k] = get_setting(k, str(dflt))
                    vals["Open_Router_APIKEY_set"] = bool(get_setting("Open_Router_APIKEY", "").strip())
                    vals["Trakt_Client_Secret_set"] = bool(get_setting("Trakt_Client_Secret", "").strip())
                    vals["Trakt_Linked"] = bool(get_setting("Trakt_Access_Token", "").strip())
                    vals["MDBList_APIKEY_set"] = bool(get_setting("MDBList_APIKEY", "").strip())
                    self._send_json(HTTPStatus.OK, {"ok": True, "settings": vals})
                    return

                if lower_path == "/api/pvr_sync":
                    rep = (
                        proxy.pvr_monitor.evaluate(proxy.store, proxy.pvr_telemetry, base_url)
                        if proxy.pvr_monitor is not None
                        else {"telemetry": proxy.pvr_telemetry}
                    )
                    self._send_json(HTTPStatus.OK, rep)
                    return

                if lower_path == "/api/channels":
                    from .multiroom import get_channel_sync_meta, get_lineup_updated_at

                    chans = []
                    for c in proxy.store.list_channels():
                        d = c.to_dict()
                        np = proxy.store.get_now_playing(c.id)
                        err = proxy.store.get_channel_error(c.id)
                        d["now_playing"] = np["title"] if np else ""
                        d["error"] = f"{err[0]} {err[1]}".strip() if err else ""
                        if hasattr(proxy.store, "get_programme_count"):
                            d["prog_count"] = int(proxy.store.get_programme_count(c.id))
                        else:
                            d["prog_count"] = len(proxy.store.get_programmes(c.id))
                        d["path_descriptions"] = [describe_path(p) for p in c.source_paths]
                        chans.append(d)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "channels": chans,
                            "lineup_updated_at": get_lineup_updated_at(proxy.db),
                            "channel_sync_meta": get_channel_sync_meta(proxy.db),
                        },
                    )
                    return

                if lower_path.startswith("/api/channels/"):
                    cid = unquote(path[len("/api/channels/") :])
                    cfg = proxy.store.get_channel(cid)
                    if cfg is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    self._send_json(HTTPStatus.OK, cfg.to_dict())
                    return

                if lower_path == "/api/guide":
                    hours_s = qs.get("hours", ["6"])[0]
                    hrs = int(hours_s) if hours_s.isdigit() else 6
                    self._send_json(HTTPStatus.OK, {"guide": proxy._build_guide_slice(hrs)})
                    return

                if lower_path == "/api/library":
                    raw_mg = qs.get("raw_music_genres", ["0"])[0].lower() in ("1", "true", "yes")
                    force_lib = qs.get("refresh", ["0"])[0].lower() in ("1", "true", "yes")
                    self._send_json(HTTPStatus.OK, proxy._build_library_catalog(raw_music_genres=raw_mg, force=force_lib))
                    return

                if lower_path == "/api/browse":
                    dir_path = qs.get("path", [""])[0]
                    media = qs.get("media", ["video"])[0]
                    if not dir_path:
                        seen_src: set[str] = set()
                        dirs: list[dict[str, str]] = []
                        m_list = [media] if media in ("video", "music", "files", "pictures") else ["video", "music", "files"]
                        for m_kind in m_list:
                            for s in KodiRPC.get_sources(m_kind):
                                sp = str(s.get("file") or "").strip()
                                if not sp or sp in seen_src:
                                    continue
                                seen_src.add(sp)
                                dirs.append({"label": f"{s.get('label') or sp} ({m_kind})", "file": sp})
                        for lbl, sp in (
                            ("PseudoTV Addon Data (special://)", "special://userdata/addon_data/plugin.video.pseudotv.live/"),
                            ("Kodi Profile (special://)", "special://profile/"),
                        ):
                            if sp not in seen_src:
                                dirs.append({"label": lbl, "file": sp})
                        self._send_json(HTTPStatus.OK, {"path": "", "dirs": dirs, "files": []})
                        return
                    entries = KodiRPC.get_directory(dir_path, media="files" if media == "all" else media, limit=250)
                    dirs = [
                        {"label": str(e.get("label") or e.get("title") or e["file"]), "file": e["file"]}
                        for e in entries
                        if e.get("filetype") == "directory" and e.get("file")
                    ]
                    files = [
                        {"label": str(e.get("label") or e.get("title") or e["file"]), "file": e["file"]}
                        for e in entries
                        if e.get("filetype") != "directory" and e.get("file")
                    ]
                    self._send_json(HTTPStatus.OK, {"path": dir_path, "dirs": dirs, "files": files})
                    return

                if lower_path in ("/api/seasonal", "/seasons.json"):
                    days_s = qs.get("days", ["7"])[0]
                    ndays = int(days_s) if days_s.isdigit() else 7
                    self._send_json(
                        HTTPStatus.OK,
                        {"calendar": get_seasonal_calendar_preview(days=min(30, ndays))},
                    )
                    return

                if lower_path == "/api/seasonal/month":
                    import datetime as _dt

                    today = _dt.date.today()
                    y_s = qs.get("year", [str(today.year)])[0]
                    m_s = qs.get("month", [str(today.month)])[0]
                    yr = int(y_s) if y_s.isdigit() else today.year
                    mo = max(1, min(12, int(m_s) if m_s.isdigit() else today.month))
                    self._send_json(HTTPStatus.OK, get_month_calendar(yr, mo))
                    return

                if lower_path == "/api/cache/sync":
                    import base64

                    durs = proxy.db.dump_durations() if proxy.db is not None else {}
                    trls = proxy.db.list_trailers() if proxy.db is not None else []
                    ai_logos: dict[str, str] = {}
                    ai_dir = os.path.join(get_addon_data_dir(), "ai_logos")
                    if os.path.isdir(ai_dir):
                        for fn in sorted(os.listdir(ai_dir))[:60]:
                            fp = os.path.join(ai_dir, fn)
                            if os.path.isfile(fp) and fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                                try:
                                    with open(fp, "rb") as fh:
                                        ai_logos[fn] = base64.b64encode(fh.read()).decode("ascii")
                                except OSError:
                                    pass
                    self._send_json(HTTPStatus.OK, {"ok": True, "durations": durs, "trailers": trls, "ai_logos": ai_logos})
                    return

                if lower_path == "/api/seasonal/custom":
                    from .multiroom import get_seasonal_updated_at
                    from .seasonal import get_raw_custom_seasons

                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "custom_seasons": get_custom_seasons(proxy.db),
                            "raw_custom_seasons": get_raw_custom_seasons(proxy.db),
                            "seasonal_updated_at": get_seasonal_updated_at(proxy.db),
                        },
                    )
                    return

                if lower_path == "/api/fillers/test":
                    from .fillers import _filler_base_key, preview_channel_match

                    chid = qs.get("chid", [""])[0].strip()
                    apply_ch = qs.get("apply_chance", ["0"])[0].lower() in ("1", "true", "yes")
                    s_idx_raw = qs.get("sample_idx", ["-1"])[0].strip()
                    s_idx = int(s_idx_raw) if s_idx_raw.lstrip("-").isdigit() else -1
                    cfg = proxy.store.get_channel(chid) if chid else None
                    if cfg is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "channel_not_found"})
                        return
                    progs = proxy.store.get_programmes(cfg.id)
                    np = _pick_distinct_sample(progs, s_idx, proxy.store.get_now_playing(cfg.id))
                    up_titles = {_filler_base_key(p) for p in progs[1:] if _filler_base_key(p)} if progs else set()
                    if proxy.filler_pool is not None:
                        if hasattr(proxy.filler_pool, "prune_disabled_sources"):
                            proxy.filler_pool.prune_disabled_sources()
                        if hasattr(proxy.filler_pool, "ensure_remote_sources"):
                            from .fillers import _is_network_or_studio_channel as _is_net_st

                            ch_nms = [c.name for c in (proxy.store.list_channels() or []) if _is_net_st(c.groups, c.rules)] if proxy.store else []
                            proxy.filler_pool.ensure_remote_sources(channel_names=ch_nms)
                    self._send_json(HTTPStatus.OK, preview_channel_match(proxy.filler_pool, cfg, sample_prog=np, apply_chance=apply_ch, upcoming_titles=up_titles))
                    return

                if lower_path == "/api/fillers/pool":
                    cat = qs.get("category", [""])[0].strip().lower()
                    q_str = qs.get("q", [""])[0].strip()
                    chid = qs.get("chid", [""])[0].strip()
                    lim_s = qs.get("limit", ["250"])[0]
                    off_s = qs.get("offset", ["0"])[0]
                    inc_all = qs.get("include_all", ["0"])[0].lower() in ("1", "true", "yes")
                    apply_ch = qs.get("apply_chance", ["0"])[0].lower() in ("1", "true", "yes")
                    lim = int(lim_s) if lim_s.isdigit() else 250
                    off = int(off_s) if off_s.isdigit() else 0
                    if proxy.filler_pool is not None and hasattr(proxy.filler_pool, "prune_disabled_sources"):
                        proxy.filler_pool.prune_disabled_sources()
                    if proxy.filler_pool is not None and chid and hasattr(proxy.filler_pool, "match_channel"):
                        from .fillers import _filler_base_key

                        s_idx_raw = qs.get("sample_idx", ["-1"])[0].strip()
                        s_idx = int(s_idx_raw) if s_idx_raw.lstrip("-").isdigit() else -1
                        cfg = proxy.store.get_channel(chid)
                        progs = proxy.store.get_programmes(cfg.id) if cfg else []
                        np = _pick_distinct_sample(progs, s_idx, proxy.store.get_now_playing(cfg.id) if cfg else None)
                        up_titles = {_filler_base_key(p) for p in progs[1:] if _filler_base_key(p)} if progs else set()
                        snap = proxy.filler_pool.match_channel(
                            cfg, sample_prog=np, category=cat, query=q_str, limit=lim, offset=off, include_all=inc_all, apply_chance=apply_ch, upcoming_titles=up_titles
                        )
                    elif proxy.filler_pool is not None and hasattr(proxy.filler_pool, "snapshot"):
                        snap = proxy.filler_pool.snapshot(
                            category=cat, query=q_str, limit=lim, offset=off, include_all=inc_all
                        )
                    else:
                        snap = {"counts": {}, "root_counts": {}, "total": 0, "matched_total": 0, "offset": 0, "filler_root": "", "items": []}
                    self._send_json(HTTPStatus.OK, snap)
                    return

                if lower_path == "/api/fillers/custom":
                    from .fillers import FILLER_CATEGORIES, get_custom_fillers
                    from .multiroom import get_fillers_updated_at

                    cat = qs.get("category", [""])[0].strip().lower()
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "custom_fillers": get_custom_fillers(proxy.db, category=cat),
                            "categories": list(FILLER_CATEGORIES),
                            "fillers_updated_at": get_fillers_updated_at(proxy.db),
                        },
                    )
                    return

                if lower_path == "/api/seasonal/spec":
                    from .seasonal import build_default_spec_for_theme

                    kw = qs.get("keyword", [""])[0]
                    tname = qs.get("name", [""])[0]
                    spec = build_default_spec_for_theme(tname, kw) or _load_holiday_query_spec(kw)
                    self._send_json(HTTPStatus.OK, {"keyword": kw, "spec": spec})
                    return

                if lower_path == "/api/recordings":
                    self._send_json(
                        HTTPStatus.OK, {"recordings": proxy.store.list_recordings()}
                    )
                    return

                if lower_path == "/api/timers":
                    self._send_json(HTTPStatus.OK, {"timers": proxy.store.list_timers()})
                    return

                if lower_path == "/api/peers":
                    from .multiroom import (
                        get_lineup_updated_at,
                        get_local_library_profile,
                        is_peer_share_verified,
                        probe_peer_details,
                    )

                    raw_peers = list(proxy.multiroom.list_peers()) if (proxy.multiroom and get_setting_bool("Enable_ZeroConf", True)) else []
                    remote_cfg = get_setting("Remote_Server_URL", "").strip().rstrip("/")
                    if remote_cfg and not any(str(p.get("url") or "").rstrip("/") == remote_cfg for p in raw_peers):
                        raw_peers.append({"name": "", "url": remote_cfg, "last_seen": 0})
                    do_probe = qs.get("probe", ["1"])[0] != "0"
                    probe_results: dict[int, tuple[str, str, dict[str, Any] | None]] = {}
                    if do_probe and raw_peers:
                        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(raw_peers))) as pool:
                            futs = {pool.submit(probe_peer_details, p, 0.8): idx for idx, p in enumerate(raw_peers)}
                            for fut, idx in futs.items():
                                try:
                                    probe_results[idx] = fut.result(timeout=1.2)
                                except Exception:
                                    probe_results[idx] = ("offline" if int(raw_peers[idx].get("last_seen") or 0) > 0 else "error", "Probe timed out", None)
                    peers = []
                    for idx, p in enumerate(raw_peers):
                        purl_key = str(p.get("url") or "").rstrip("/")
                        if not p.get("name") and proxy.multiroom is not None:
                            known_n = proxy.multiroom._known_peer_names.get(purl_key, "")
                            if known_n:
                                p = {**p, "name": known_n}
                        ok_s, reason_s = is_peer_share_verified(p)
                        if do_probe:
                            p_status, p_detail, p_stats = probe_results.get(idx, ("error", "Unknown", None))
                            if p_stats:
                                raw_fn = str(p_stats.get("friendly_name") or "").strip()
                                raw_hn = str(p_stats.get("hostname") or "").strip()
                                invalid_h = {"localhost", "localhost.localdomain", "127.0.0.1", "::1"}
                                fname = (
                                    raw_fn
                                    if (raw_fn and raw_fn.lower() not in invalid_h)
                                    else (raw_hn if (raw_hn and raw_hn.lower() not in invalid_h) else "")
                                )
                                if fname:
                                    if proxy.multiroom is not None:
                                        proxy.multiroom._known_peer_names[purl_key] = fname
                                    if not p.get("name") or p.get("name") == p.get("url"):
                                        p = {**p, "name": fname}
                        else:
                            p_status = "offline" if int(p.get("last_seen") or 0) > 0 else "error"
                            p_detail = "Not probed"
                            p_stats = None
                        if p_status in ("offline", "error") and not ok_s and not p.get("central_db"):
                            reason_s = "peer_offline"
                        local_ts = get_lineup_updated_at(proxy.db)
                        peer_ts = int((p_stats or {}).get("lineup_updated_at") or p.get("lineup_updated_at") or 0)
                        if p_status != "online":
                            sync_status = "offline"
                        elif not (p_stats or {}).get("peer_lineup_sync"):
                            sync_status = "outlier"
                        elif peer_ts > local_ts:
                            sync_status = "newer"
                        elif local_ts > peer_ts:
                            sync_status = "outdated"
                        else:
                            sync_status = "synced"
                        peers.append({**p, "share_verified": ok_s, "share_reason": reason_s, "status": p_status, "status_detail": p_detail, "stats": p_stats, "sync_status": sync_status})
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "multiroom_client": get_setting_bool("Enable_Client", False),
                            "peer_lineup_sync": get_setting_bool("Enable_Peer_Lineup_Sync", False),
                            "lineup_updated_at": get_lineup_updated_at(proxy.db),
                            "remote_server": get_setting("Remote_Server_URL", ""),
                            "local_profile": get_local_library_profile(),
                            "peers": peers,
                        },
                    )
                    return

                if lower_path == "/api/xsp/facets":
                    qs = parse_qs(parsed.query)
                    mt = qs.get("type", ["movies"])[0]
                    self._send_json(HTTPStatus.OK, {"ok": True, "type": mt, "facets": _get_xsp_facets(mt)})
                    return

                if lower_path == "/api/peer-proxy":
                    peer_url = qs.get("peer", [""])[0]
                    target_path = qs.get("path", [""])[0]
                    code, ctype, raw = proxy._forward_peer_request("GET", peer_url, target_path)
                    self._send_bytes(code, ctype, raw)
                    return

                if lower_path == "/api/wiki":
                    wiki_dir = os.path.join(get_addon_path(), "wiki")
                    catalog = [
                        ("Home", "Home & Overview", "Getting Started", "Introduction, quick setup, and feature map"),
                        ("Getting-Started", "Getting Started", "Getting Started", "Install, first run, IPTV Simple wiring, first lineup"),
                        ("Web-Channel-Manager", "Channel Studio", "Channels", "Browser & Kodi entry points, channels, rules, smart picks, backups"),
                        ("Rules", "Channel Rules Reference", "Customization", "Build filters, ordering, scheduling, player and guide rules"),
                        ("Settings", "Settings Reference", "Configuration", "All PseudoTV Live settings and recommended defaults"),
                        ("Fillers", "Fillers", "Customization", "Bumpers, ratings, adverts, trailers and EDL mid-rolls"),
                        ("Multiroom", "Multiroom & Sync", "Multiroom", "LAN peer discovery, shared MySQL, clone/sync, and outlier mode"),
                        ("Playback-and-Next-Show", "Playback & Auto-Next", "Playback", "Live TV, EPG VOD catchup, and continuous auto-next"),
                    ]
                    hidden_wiki_slugs = {"Kodi-PVR-and-IPTV-Simple-Knowledge", "Channel-Manager"}
                    cat_map = {slug: (title, cat, summary) for slug, title, cat, summary in catalog}
                    order_map = {slug: i for i, (slug, *_rest) in enumerate(catalog)}
                    pages = []
                    slug_to_file: dict[str, str] = {}
                    if os.path.isdir(wiki_dir):
                        for fn in os.listdir(wiki_dir):
                            if not fn.lower().endswith(".md") or fn.startswith("_"):
                                continue
                            slug = fn[:-3]
                            if slug in hidden_wiki_slugs:
                                continue
                            fpath = os.path.join(wiki_dir, fn)
                            if not os.path.isfile(fpath):
                                continue
                            slug_to_file[slug] = fpath
                            meta = cat_map.get(slug, (slug.replace("-", " "), "Docs", ""))
                            pages.append(
                                {
                                    "slug": slug,
                                    "title": meta[0],
                                    "category": meta[1],
                                    "summary": meta[2],
                                    "github_url": f"https://github.com/PseudoTV/PseudoTV_Live/wiki/{slug}",
                                }
                            )
                    pages.sort(key=lambda p: (order_map.get(p["slug"], 999), p["title"].lower()))
                    req_page = qs.get("page", [""])[0].strip()
                    if req_page.lower().endswith(".md"):
                        req_page = req_page[:-3]
                    if req_page:
                        fpath = slug_to_file.get(req_page)
                        if not fpath:
                            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Wiki page '{req_page}' not found"})
                            return
                        try:
                            with open(fpath, encoding="utf-8", errors="replace") as wf:
                                content = wf.read()
                        except OSError as exc:
                            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
                            return
                        page_obj = next((p for p in pages if p["slug"] == req_page), {"slug": req_page, "title": req_page})
                        self._send_json(HTTPStatus.OK, {"ok": True, "page": page_obj, "content": content})
                        return
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "pages": pages,
                            "forum_url": "https://forum.kodi.tv/showthread.php?tid=355549",
                            "wiki_url": "https://github.com/PseudoTV/PseudoTV_Live/wiki",
                            "repo_url": "https://github.com/PseudoTV/PseudoTV_Live",
                        },
                    )
                    return

                if lower_path == "/api/export":
                    chans = [c.to_dict() for c in proxy.store.list_channels()]
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "version": ADDON_VERSION,
                            "channels": chans,
                            "recordings": proxy.store.list_recordings(),
                            "timers": proxy.store.list_timers(),
                        },
                    )
                    return

                if lower_path == "/api/export/full":
                    self._send_json(HTTPStatus.OK, build_full_backup_payload(proxy.store, proxy.db))
                    return

                if lower_path == "/api/ledger":
                    from .multiroom import get_ledger_updated_at

                    bm = proxy.db.dump_bookmarks() if (proxy.db is not None and hasattr(proxy.db, "dump_bookmarks")) else {}
                    self._send_json(HTTPStatus.OK, {"bookmarks": bm, "ledger_updated_at": get_ledger_updated_at(proxy.db)})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown_route", "path": path})

            def do_POST(self) -> None:
                if self._reject_disallowed_origin():
                    return
                parsed = urlparse(self.path)
                path = (parsed.path.rstrip("/") or "/").lower()
                try:
                    if path == "/api/channels/batch":
                        data = self._read_json_body()
                        if data.get("peer_clone") and not get_setting_bool("Enable_Peer_Lineup_Sync", False):
                            self._send_json(
                                HTTPStatus.FORBIDDEN,
                                {"ok": False, "error": "Peer Lineup Sync is disabled on this box (outlier mode)."},
                            )
                            return
                        from .multiroom import MultiroomSync, merge_lineup_crdt, record_channel_sync_op, set_lineup_updated_at

                        is_clone = bool(data.get("peer_clone"))
                        deleted_ids = [str(x) for x in data.get("deletes", []) if x]
                        upserts_raw = data.get("upserts", [])
                        if is_clone:
                            updated_ids, deleted_ids = merge_lineup_crdt(
                                proxy.store,
                                proxy.db,
                                upserts_raw,
                                incoming_ch_ts=data.get("ch_ts"),
                                incoming_tombstones=data.get("tombstones"),
                                force_replace=bool(data.get("force_replace")),
                                deletes=deleted_ids,
                            )
                            in_ts = int(data.get("lineup_updated_at") or 0)
                            set_lineup_updated_at(proxy.db, in_ts if in_ts > 0 else None)
                        else:
                            for cid in deleted_ids:
                                proxy.store.remove_channel(cid)
                            updated_ids = []
                            for item in upserts_raw:
                                cfg = ChannelConfig.from_dict(item)
                                proxy.store.upsert_channel(cfg)
                                updated_ids.append(cfg.id)
                            if deleted_ids:
                                record_channel_sync_op(proxy.db, deleted_ids, deleted=True)
                            if updated_ids:
                                record_channel_sync_op(proxy.db, updated_ids, deleted=False)
                            set_lineup_updated_at(proxy.db)
                        if proxy.on_flush:
                            proxy.on_flush()
                        if proxy.on_rebuild and updated_ids:
                            is_bulk = is_clone or len(updated_ids) > 3
                            cids_copy = list(updated_ids)

                            def _bg_rebuild() -> None:
                                if is_bulk:
                                    proxy.on_rebuild(None)
                                else:
                                    for cid in cids_copy:
                                        proxy.on_rebuild(cid)

                            threading.Thread(target=_bg_rebuild, name="ptvl-batch-rebuild", daemon=True).start()
                        elif proxy.on_pvr_reload and deleted_ids:
                            threading.Thread(target=proxy.on_pvr_reload, daemon=True).start()
                        if not is_clone:
                            MultiroomSync.push_lineup_to_peers_async(proxy.multiroom, proxy.store, proxy.db)
                        proxy.publish_event("batch_updated", {"updated": len(updated_ids), "deleted": len(deleted_ids)})
                        self._send_json(
                            HTTPStatus.OK,
                            {"ok": True, "updated": len(updated_ids), "deleted": len(deleted_ids)},
                        )
                        return

                    if path == "/api/presets":
                        data = self._read_json_body()
                        name = str(data.get("name") or "default").strip()[:64] or "default"
                        rules_in = data.get("rules") if isinstance(data.get("rules"), dict) else {}
                        filler_in = str(data.get("filler_mode") or "").strip()
                        raw = proxy.db.get_kv("rule_presets") if proxy.db is not None else {}
                        presets = dict(raw) if isinstance(raw, dict) else {}
                        if len(presets) >= 32 and name not in presets:
                            oldest_key = next(iter(presets))
                            presets.pop(oldest_key, None)
                        presets[name] = {
                            "rules": rules_in,
                            "filler_mode": filler_in,
                            "updated_at": int(time.time()),
                        }
                        if proxy.db is not None:
                            proxy.db.set_kv("rule_presets", presets)
                        self._send_json(HTTPStatus.OK, {"ok": True, "name": name, "presets": presets})
                        return

                    if path == "/api/starter-packs/save":
                        data = self._read_json_body()
                        raw_name = str(data.get("name") or "").strip()[:80]
                        if not raw_name:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "missing_name"})
                            return
                        ch_ids = [str(x).strip() for x in (data.get("channel_ids") or []) if str(x).strip()]
                        ch_ids = list(dict.fromkeys(ch_ids))
                        if len(ch_ids) < 2 or len(ch_ids) > 12:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Select between 2 and 12 channels."})
                            return
                        snaps = []
                        for cid in ch_ids:
                            cfg = proxy.store.get_channel(cid)
                            if cfg is not None:
                                snaps.append(cfg.to_dict())
                        if len(snaps) < 2:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Select at least 2 valid channels."})
                            return
                        import re as _re

                        pid = f"custom_{_re.sub(r'[^a-z0-9]+', '_', raw_name.lower()).strip('_') or 'pack'}"[:64]
                        desc = str(data.get("description") or "").strip()[:240]
                        if not desc:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Enter a description for the starter pack."})
                            return
                        if proxy.db is not None:
                            raw_cp = proxy.db.get_kv("custom_starter_packs", {})
                            cp = dict(raw_cp) if isinstance(raw_cp, dict) else {}
                            cp[pid] = {"name": raw_name, "description": desc, "channels": snaps}
                            proxy.db.set_kv("custom_starter_packs", cp)
                        self._send_json(HTTPStatus.OK, {"ok": True, "id": pid, "name": raw_name, "count": len(snaps)})
                        return

                    if path == "/api/starter-packs/apply":
                        data = self._read_json_body()
                        pid = str(data.get("pack_id") or "").strip()
                        inline_ch = data.get("channel")
                        inline_chs = data.get("channels")
                        if isinstance(inline_chs, list) and inline_chs:
                            pack = {"name": str(data.get("name") or pid or "Dynamic Pack"), "channels": inline_chs}
                        elif isinstance(inline_ch, dict) and str(inline_ch.get("name") or "").strip():
                            pack = {"name": str(inline_ch["name"]), "channels": [inline_ch]}
                        else:
                            custom_raw = proxy.db.get_kv("custom_starter_packs", {}) if proxy.db is not None else {}
                            custom_packs = custom_raw if isinstance(custom_raw, dict) else {}
                            pack = _STARTER_PACKS.get(pid) or custom_packs.get(pid)
                        if not isinstance(pack, dict):
                            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "pack_not_found"})
                            return
                        existing = proxy.store.list_channels() or []
                        existing_names = {c.name.strip().lower() for c in existing}
                        base_num = int(max((c.number for c in existing), default=0)) + 1
                        pack_chans = [t for t in (pack.get("channels") or []) if isinstance(t, dict) and str(t.get("name") or "").strip()]
                        use_sub = len(pack_chans) > 1
                        sub_div = 100.0 if len(pack_chans) > 10 else 10.0
                        sub_idx = 0
                        added: list[str] = []
                        skipped: list[str] = []
                        for tpl in pack_chans:
                            nm = str(tpl.get("name") or "").strip()
                            if nm.lower() in existing_names:
                                skipped.append(nm)
                                continue
                            ch_num = round(base_num + (sub_idx / sub_div), 2 if sub_div == 100.0 else 1) if use_sub else float(base_num)
                            sub_idx += 1
                            cid = f"starter_{pid}_{__import__('re').sub(r'[^a-z0-9]+', '_', nm.lower()).strip('_')}"
                            cfg_dict = dict(tpl)
                            cfg_dict["id"] = cid
                            cfg_dict["number"] = float(ch_num)
                            cfg_dict["name"] = nm
                            cfg_dict.setdefault("source_type", "library")
                            cfg_dict.setdefault("enabled", True)
                            cfg = ChannelConfig.from_dict(cfg_dict)
                            proxy.store.upsert_channel(cfg, mark_dirty=True)
                            existing_names.add(nm.lower())
                            added.append(f"{ch_num:g} {nm}" if use_sub else nm)
                        if added:
                            proxy.publish_event("channels_updated", {"starter_pack": pid, "added": len(added)})
                        self._send_json(HTTPStatus.OK, {"ok": True, "pack": pack.get("name", pid), "added": added, "skipped": skipped, "base_channel": base_num})
                        return

                    if path == "/api/dead-paths":
                        data = self._read_json_body()
                        paths_in = [str(p).strip() for p in (data.get("paths") or []) if str(p).strip()]
                        unmark_in = [str(p).strip() for p in (data.get("unmark") or []) if str(p).strip()]
                        added = 0
                        if proxy.db is not None and hasattr(proxy.db, "mark_dead_paths"):
                            if paths_in:
                                added = proxy.db.mark_dead_paths(paths_in)
                            for p in unmark_in:
                                proxy.db.unmark_dead_path(p)
                            count = len(proxy.db.load_dead_paths())
                        else:
                            count = 0
                        self._send_json(HTTPStatus.OK, {"ok": True, "added": added, "count": count})
                        return

                    if path == "/api/library/clean":
                        from .kodi_rpc import KodiRPC

                        data = self._read_json_body()
                        media = str(data.get("media") or "music").strip().lower()
                        cleaned: list[str] = []
                        if media in ("music", "both"):
                            KodiRPC.call("AudioLibrary.Clean", {"showdialogs": False})
                            cleaned.append("music")
                        if media in ("video", "both"):
                            KodiRPC.call("VideoLibrary.Clean", {"showdialogs": False})
                            cleaned.append("video")
                        if data.get("clear_dead_paths") and proxy.db is not None and hasattr(proxy.db, "clear_dead_paths"):
                            proxy.db.clear_dead_paths()
                        self._send_json(HTTPStatus.OK, {"ok": True, "cleaned": cleaned})
                        return

                    if path == "/api/check-source":
                        data = self._read_json_body()
                        paths_in = [str(p).strip() for p in (data.get("paths") or []) if str(p).strip()]
                        fpath = str(data.get("path") or "").strip()
                        if fpath and fpath not in paths_in:
                            paths_in.insert(0, fpath)
                        stype = str(data.get("source_type") or "library")
                        if not paths_in:
                            self._send_json(HTTPStatus.OK, {"ok": True, "reachable": False, "count": 0})
                            return
                        items = fetch_source_items(stype, paths_in, limit=1)
                        self._send_json(HTTPStatus.OK, {"ok": True, "reachable": bool(items), "count": len(items)})
                        return

                    if path == "/api/preview":
                        data = self._read_json_body()
                        stype = str(data.get("source_type", "library"))
                        spaths = [str(p) for p in data.get("source_paths", []) if p]
                        rules = dict(data.get("rules") or {})
                        page = max(0, int(data.get("page") or 0))
                        page_limit = max(1, int(data.get("limit") or get_setting_int("Page_Limit", DEFAULT_PAGE_LIMIT) or DEFAULT_PAGE_LIMIT))
                        offset = page * page_limit
                        from .sources import compute_smart_fetch_limit

                        eff_ord = str(rules.get("order") or "default").lower()
                        pm = str(rules.get("path_mode") or "").lower()
                        fetch_limit = compute_smart_fetch_limit(page_limit, rules)
                        items = fetch_source_items(
                            stype,
                            spaths,
                            limit=fetch_limit,
                            order=str(rules.get("order") or ""),
                            rules=rules,
                            offset=offset,
                            store=proxy.store,
                        )
                        rule_cfg = dict(rules)
                        if len(spaths) > 1 and eff_ord in ("default", "interleave") and pm != "append":
                            rule_cfg["_multipath_interleaved"] = True
                        if rule_cfg.get("seed") is None and data.get("id"):
                            import zlib
                            seed_day = int(time.time() // 86400)
                            rule_cfg["seed"] = zlib.crc32(f"{data['id']}:{seed_day}".encode("utf-8"))
                        filtered = apply_rules(items, rule_cfg)
                        missing_list: list[str] = []
                        ai_items = rules.get("ai_items")
                        if isinstance(ai_items, list) and ai_items:
                            from .trakt import match_trakt_items_to_kodi

                            _m_ai, st_ai = match_trakt_items_to_kodi(ai_items)
                            missing_list.extend(st_ai.get("missing") or [])
                        list_paths = [
                            sp for sp in spaths
                            if sp.startswith(("trakt://", "https://trakt.tv/", "mdblist://", "https://mdblist.com/", "http://mdblist.com/"))
                        ]
                        if list_paths:
                            from .mdblist import (
                                fetch_mdblist_public_list,
                                is_mdblist_path,
                            )
                            from .trakt import (
                                fetch_trakt_public_list,
                                match_trakt_items_to_kodi,
                            )

                            for lp in list_paths[:2]:
                                raw_l = fetch_mdblist_public_list(lp, db=proxy.db) if is_mdblist_path(lp) else fetch_trakt_public_list(lp)
                                if raw_l:
                                    _m, st_l = match_trakt_items_to_kodi(raw_l)
                                    missing_list.extend(st_l.get("missing") or [])
                        sample = []
                        rich_items = []
                        total_sec = 0
                        for i in filtered:
                            total_sec += int(i.get("duration") or 0)
                        for i in filtered[:25]:
                            meta = i.get("meta") or {}
                            se = ""
                            if meta.get("season") is not None and meta.get("episode") is not None:
                                se = f"S{int(meta['season']):02d}E{int(meta['episode']):02d}"
                            elif meta.get("year"):
                                se = str(meta["year"])
                            se_lbl = f" [{se}]" if se else ""
                            sub = f" - {i['subtitle']}" if i.get("subtitle") else ""
                            dur_m = max(1, int(round(int(i.get("duration") or 0) / 60.0))) if i.get("duration") else 0
                            if len(sample) < 10:
                                sample.append(f"{i.get('title', 'Item')}{se_lbl}{sub}")
                            rich_items.append(
                                {
                                    "title": i.get("title", "Item"),
                                    "subtitle": i.get("subtitle", ""),
                                    "se": se,
                                    "duration_min": dur_m,
                                    "mpaa": str(meta.get("mpaa") or ""),
                                    "genre": str(meta.get("genre") or ""),
                                }
                            )
                        total_min = int(round(total_sec / 60.0))
                        avg_min = int(round(total_min / len(filtered))) if filtered else 0
                        ratings = sorted(
                            {
                                str((it.get("meta") or {}).get("mpaa") or "").strip()
                                for it in items
                                if str((it.get("meta") or {}).get("mpaa") or "").strip()
                            }
                        )
                        durs_m = [
                            max(1, int(round(int(it.get("duration") or 0) / 60.0)))
                            for it in items
                            if int(it.get("duration") or 0) > 0
                        ]
                        from .fillers import describe_filler_plan, preview_fillers_for_programme

                        has_cached_fillers = bool(proxy.filler_pool is not None and proxy.filler_pool.has_any())
                        if has_cached_fillers:
                            f_mode = str(data.get("filler_mode") or "")
                            ch_nm = str(data.get("name") or "")
                            ch_grps = list(data.get("groups") or [])
                            for idx_it, (raw_it, rich_it) in enumerate(zip(filtered[:25], rich_items)):
                                mf = preview_fillers_for_programme(
                                    proxy.filler_pool,
                                    raw_it,
                                    filler_mode=f_mode,
                                    rules=rules,
                                    channel_name=ch_nm,
                                    groups=ch_grps,
                                    seed=42 + idx_it,
                                )
                                if mf is not None:
                                    rich_it["pre_fillers"] = mf["pre"]
                                    rich_it["mid_filler"] = mf.get("mid")
                                    rich_it["post_fillers"] = mf["post"]

                        self._send_json(
                            HTTPStatus.OK,
                            {
                                "ok": True,
                                "raw_count": len(items),
                                "page": page,
                                "page_limit": page_limit,
                                "offset": offset,
                                "has_next": len(items) >= page_limit,
                                "count": len(filtered),
                                "missing": missing_list[:15],
                                "total_duration_min": total_min,
                                "avg_duration_min": avg_min,
                                "ratings": ratings,
                                "min_dur_m": min(durs_m) if durs_m else 0,
                                "max_dur_m": max(durs_m) if durs_m else 0,
                                "sample": sample,
                                "items": rich_items,
                                "filler_pool_cached": has_cached_fillers,
                                "filler_plan": describe_filler_plan(str(data.get("filler_mode") or ""), rules),
                            },
                        )
                        return

                    if path == "/api/upload-custom-image":
                        import base64
                        data = self._read_json_body()
                        fname = os.path.basename(str(data.get("filename") or "custom.png")).strip()
                        b64 = str(data.get("data_b64") or "").strip()
                        ext = os.path.splitext(fname)[1].lower()
                        if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tga", ".tif", ".tiff"):
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "unsupported_image_type"})
                            return
                        try:
                            raw_bytes = base64.b64decode(b64, validate=True)
                        except Exception:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_base64"})
                            return
                        if len(raw_bytes) > 15 * 1024 * 1024:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "file_too_large"})
                            return
                        safe_name = "".join(c if (c.isalnum() or c in "._-") else "_" for c in fname)
                        media_out = os.path.join(translate_path("special://profile/addon_data/plugin.video.pseudotv.live/custom_media"), safe_name)
                        os.makedirs(os.path.dirname(media_out), exist_ok=True)
                        with open(media_out, "wb") as fh:
                            fh.write(raw_bytes)
                        self._send_json(HTTPStatus.OK, {"ok": True, "path": media_out})
                        return

                    if path == "/api/parse_path":
                        data = self._read_json_body()
                        res = parse_and_normalize_path(str(data.get("path", "")))
                        self._send_json(HTTPStatus.OK, res)
                        return

                    if path == "/api/channels":
                        data = self._read_json_body()
                        cfg = ChannelConfig.from_dict(data)
                        wants_bg = bool(data.get("background_match")) and bool(
                            (cfg.rules or {}).get("ai_items")
                            or (cfg.source_type == "trakt" and data.get("materialize_m3u"))
                        )
                        mat_trakt = bool(data.get("materialize_m3u"))
                        from .multiroom import MultiroomSync, record_channel_sync_op, set_lineup_updated_at

                        if wants_bg:
                            proxy.store.upsert_channel(cfg)
                            record_channel_sync_op(proxy.db, [cfg.id], deleted=False)
                            set_lineup_updated_at(proxy.db)
                            proxy.publish_event("channel_updated", {"id": cfg.id})

                            def _bg_match_and_rebuild() -> None:
                                try:
                                    _maybe_materialize_mixed_playlist(cfg, materialize_trakt=mat_trakt, db=proxy.db)
                                    proxy.store.upsert_channel(cfg)
                                    set_lineup_updated_at(proxy.db)
                                    if proxy.on_rebuild:
                                        proxy.on_rebuild(cfg.id)
                                    if proxy.on_flush:
                                        proxy.on_flush()
                                    MultiroomSync.push_lineup_to_peers_async(proxy.multiroom, proxy.store, proxy.db)
                                    proxy.publish_event("channel_updated", {"id": cfg.id})
                                except Exception as exc:
                                    log(f"Background match failed for {cfg.id}: {exc}", 1)

                            threading.Thread(target=_bg_match_and_rebuild, name=f"ptvl-bgmatch-{cfg.id}", daemon=True).start()
                            self._send_json(HTTPStatus.OK, {"ok": True, "id": cfg.id, "background_match": True})
                            return
                        _maybe_materialize_mixed_playlist(cfg, materialize_trakt=mat_trakt, db=proxy.db)
                        proxy.store.upsert_channel(cfg)
                        record_channel_sync_op(proxy.db, [cfg.id], deleted=False)
                        set_lineup_updated_at(proxy.db)
                        if proxy.on_rebuild:
                            proxy.on_rebuild(cfg.id)
                        if proxy.on_flush:
                            proxy.on_flush()
                        MultiroomSync.push_lineup_to_peers_async(proxy.multiroom, proxy.store, proxy.db)
                        proxy.publish_event("channel_updated", {"id": cfg.id})
                        self._send_json(HTTPStatus.OK, {"ok": True, "id": cfg.id})
                        return

                    if path == "/api/settings":
                        data = self._read_json_body()
                        allowed = {k: tp for k, tp, _ in _WEB_SETTINGS_SCHEMA}
                        updated: list[str] = []
                        for k, tp in allowed.items():
                            if k not in data:
                                continue
                            val = data[k]
                            if tp == "bool":
                                set_setting(k, "true" if bool(val) else "false")
                            elif tp == "int":
                                set_setting(k, str(int(val)))
                            else:
                                set_setting(k, str(val))
                            updated.append(k)
                        if "Open_Router_APIKEY" in data and str(data["Open_Router_APIKEY"]).strip():
                            set_setting("Open_Router_APIKEY", str(data["Open_Router_APIKEY"]).strip())
                            updated.append("Open_Router_APIKEY")
                        if "Trakt_Client_Secret" in data and str(data["Trakt_Client_Secret"]).strip():
                            set_setting("Trakt_Client_Secret", str(data["Trakt_Client_Secret"]).strip())
                            updated.append("Trakt_Client_Secret")
                        if "MDBList_APIKEY" in data and str(data["MDBList_APIKEY"]).strip():
                            set_setting("MDBList_APIKEY", str(data["MDBList_APIKEY"]).strip())
                            updated.append("MDBList_APIKEY")
                        if proxy.filler_pool is not None and any(
                            k in updated
                            for k in (
                                "Include_Trailers_KODI",
                                "Include_Adverts_iSpot",
                                "Include_iSpot_Trailers_As_Trailers",
                                "Include_Trailers_TrailerDB",
                                "Include_TrailerDB_Clips_As_Adverts",
                                "Include_Bumpers_AVID",
                            )
                        ):
                            if hasattr(proxy.filler_pool, "prune_disabled_sources"):
                                proxy.filler_pool.prune_disabled_sources()
                            if hasattr(proxy.filler_pool, "ensure_remote_sources"):
                                ch_nms = [c.name for c in (proxy.store.list_channels() or [])] if proxy.store else []
                                proxy.filler_pool.ensure_remote_sources(channel_names=ch_nms)
                        proxy.publish_event("settings_updated", {"keys": updated})
                        self._send_json(HTTPStatus.OK, {"ok": True, "updated": updated})
                        return

                    if path == "/api/recordings":
                        data = self._read_json_body()
                        title = str(data.get("title") or "Recording")
                        fpath = str(data.get("path") or "")
                        rec_id = str(
                            data.get("id")
                            or ("rec_" + hashlib.md5(f"{title}:{fpath}".encode()).hexdigest()[:12])
                        )
                        data["id"] = rec_id
                        data.setdefault("added_at", int(time.time()))
                        proxy.store.add_recording(rec_id, data)
                        if proxy.on_flush:
                            proxy.on_flush()
                        if proxy.on_pvr_reload:
                            threading.Thread(target=proxy.on_pvr_reload, daemon=True).start()
                        proxy.publish_event("recording_added", {"id": rec_id})
                        self._send_json(HTTPStatus.OK, {"ok": True, "id": rec_id})
                        return

                    if path == "/api/timers":
                        data = self._read_json_body()
                        ttype = str(data.get("type") or "watch")
                        chid = str(data.get("channel_id") or "")
                        start_ts = int(data.get("start") or (int(time.time()) + 1800))
                        tmr_id = str(
                            data.get("id")
                            or ("tmr_" + hashlib.md5(f"{ttype}:{chid}:{start_ts}:{data.get('title','')}".encode()).hexdigest()[:12])
                        )
                        data["id"] = tmr_id
                        data["start"] = start_ts
                        data.setdefault("created_at", int(time.time()))
                        proxy.store.add_timer(tmr_id, data)
                        if proxy.on_flush:
                            proxy.on_flush()
                        proxy.publish_event("timer_added", {"id": tmr_id})
                        self._send_json(HTTPStatus.OK, {"ok": True, "id": tmr_id})
                        return

                    if path == "/api/play":
                        from .constants import PROP_ACTIVE_CHANNEL
                        from .kodi_compat import clear_property, set_property

                        data = self._read_json_body()
                        fpath = str(data.get("path") or "").strip()
                        if not fpath:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "missing_path"})
                            return
                        chid = str(data.get("channel_id") or "").strip()
                        if chid:
                            set_property(PROP_ACTIVE_CHANNEL, chid)
                        else:
                            clear_property(PROP_ACTIVE_CHANNEL)
                        res = KodiRPC.call("Player.Open", {"item": {"file": fpath}})
                        if res is not None:
                            self._send_json(HTTPStatus.OK, {"ok": True})
                        else:
                            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": "kodi_rpc_unavailable"})
                        return

                    if path == "/api/multiroom/link":
                        from .iptv_simple import reload_iptv_simple
                        from .multiroom import MultiroomSync
                        data = self._read_json_body()
                        peer_url = str(data.get("url") or "").strip()
                        if not peer_url.startswith(("http://", "https://")):
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_url"})
                            return
                        MultiroomSync.link_client_to_peer(peer_url, peer_name=str(data.get("name") or "Remote Server"))
                        if proxy.multiroom is not None:
                            proxy.multiroom.start_sse_follower(
                                peer_url,
                                on_remote_update=lambda _ev: reload_iptv_simple(),
                            )
                        proxy.publish_event("multiroom_linked", {"url": peer_url})
                        self._send_json(HTTPStatus.OK, {"ok": True, "url": peer_url})
                        return

                    if path == "/api/multiroom/unlink":
                        from .multiroom import MultiroomSync
                        if proxy.multiroom is not None:
                            proxy.multiroom.stop_sse_follower()
                        MultiroomSync.unlink_client_to_local(proxy.actual_port)
                        proxy.publish_event("multiroom_unlinked")
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return

                    if path == "/api/rebuild":
                        data = self._read_json_body()
                        cid = data.get("channel_id")
                        if proxy.on_rebuild:
                            proxy.on_rebuild(cid)
                        if proxy.on_flush:
                            proxy.on_flush()
                        proxy.publish_event("rebuilt", {"channel_id": cid})
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return

                    if path == "/api/kodi/rpc":
                        from .kodi_rpc import KodiRPC

                        _allowed_prefixes = (
                            "Player.",
                            "Application.",
                            "Input.",
                            "GUI.",
                            "VideoLibrary.",
                            "AudioLibrary.",
                            "PVR.",
                            "Playlist.",
                            "Addons.",
                            "Settings.",
                            "JSONRPC.",
                            "Files.GetDirectory",
                            "Files.GetSources",
                            "System.GetProperties",
                            "System.GetInfoLabels",
                            "System.GetInfoBooleans",
                        )
                        data = self._read_json_body()
                        method = str(data.get("method") or "").strip()
                        params = data.get("params") if isinstance(data.get("params"), dict) else {}
                        if not method or not method.startswith(_allowed_prefixes):
                            self._send_json(
                                HTTPStatus.FORBIDDEN,
                                {"ok": False, "error": f"Disallowed or missing Kodi JSON-RPC method: {method}"},
                            )
                            return
                        res = KodiRPC.call(method, params)
                        self._send_json(HTTPStatus.OK, {"ok": True, "method": method, "result": res})
                        return

                    if path == "/api/reset":
                        proxy.store.clear_all()
                        if proxy.on_reset:
                            proxy.on_reset()
                        proxy.publish_event("reset", {})
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return

                    if path == "/api/ai/pack":
                        from .intergration import generate_channel_pack

                        data = self._read_json_body()
                        prompt_txt = str(data.get("prompt") or "").strip()
                        count_val = int(data.get("count") or 3)
                        res = generate_channel_pack(prompt_txt, count=count_val)
                        self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                        return

                    if path == "/api/ai/channel":
                        from .intergration import (
                            generate_channel_from_prompt,
                            generate_channel_locally,
                            is_ai_enabled,
                        )

                        data = self._read_json_body()
                        prompt_txt = str(data.get("prompt") or "").strip()
                        if not prompt_txt:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Enter a channel description first."})
                            return
                        if data.get("local_only") or not is_ai_enabled():
                            spec = generate_channel_locally(prompt_txt)
                            if isinstance(spec, dict):
                                spec.setdefault("used_local_fallback", True)
                        else:
                            spec = generate_channel_from_prompt(prompt_txt, library_context=data.get("context"))
                        if not spec or spec.get("error"):
                            err_msg = (spec or {}).get("error") or "AI channel generation failed. Check Settings → AI & Integrations."
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": err_msg})
                            return
                        if isinstance(data.get("selected_items"), list) and data["selected_items"]:
                            spec["source_type"] = "ai"
                            spec["source_paths"] = []
                            spec.setdefault("rules", {})["ai_items"] = data["selected_items"]
                            spec["rules"].setdefault("order", "default")
                        elif spec.get("items"):
                            spec.setdefault("rules", {})["ai_items"] = spec["items"]
                            spec["rules"].setdefault("order", "default")
                        used = {int(c.number) for c in proxy.store.list_channels()}
                        req_slot = int(data.get("slot") or 0)
                        slot_num = req_slot if (req_slot > 0 and req_slot not in used) else next(
                            (n for n in range(1, 1000) if n not in used), 999
                        )
                        cid = f"ai_{slot_num}_{abs(hash(spec['name'])) % 10000}"
                        cfg = ChannelConfig(
                            id=cid,
                            number=slot_num,
                            name=spec["name"],
                            groups=spec["groups"],
                            source_type=spec["source_type"],
                            source_paths=spec["source_paths"],
                            rules=spec["rules"],
                            filler_mode=spec.get("filler_mode", ""),
                        )
                        used_local_fb = bool(spec.get("used_local_fallback"))
                        if data.get("preview_only"):
                            self._send_json(HTTPStatus.OK, {"ok": True, "channel": cfg.to_dict(), "used_local_fallback": used_local_fb})
                            return
                        _maybe_materialize_mixed_playlist(cfg)
                        proxy.store.upsert_channel(cfg, mark_dirty=True)
                        if proxy.on_rebuild:
                            proxy.on_rebuild(cid)
                        if proxy.on_flush:
                            proxy.on_flush()
                        proxy.publish_event("channel_updated", {"id": cid})
                        self._send_json(HTTPStatus.OK, {"ok": True, "channel": cfg.to_dict(), "used_local_fallback": used_local_fb})
                        return

                    if path == "/api/custom-css":
                        data = self._read_json_body()
                        css_text = str(data.get("css") or "")
                        if len(css_text.encode("utf-8")) > 256 * 1024:
                            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "payload_too_large"})
                            return
                        css_path = os.path.join(get_addon_data_dir(), "custom.css")
                        if css_text.strip():
                            os.makedirs(os.path.dirname(css_path), exist_ok=True)
                            with open(css_path, "w", encoding="utf-8") as fh:
                                fh.write(css_text)
                        elif os.path.isfile(css_path):
                            os.remove(css_path)
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return

                    if path == "/api/autotune":
                        if proxy.on_autotune:
                            proxy.on_autotune()
                        if proxy.on_flush:
                            proxy.on_flush()
                        proxy.publish_event("autotuned")
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return

                    if path == "/api/import":
                        data = self._read_json_body()
                        count = 0
                        for item in data.get("channels", []):
                            cfg = ChannelConfig.from_dict(item)
                            proxy.store.upsert_channel(cfg)
                            count += 1
                        for rec in data.get("recordings", []):
                            rid = str(rec.get("id") or f"rec_{count}")
                            proxy.store.add_recording(rid, rec)
                        for tmr in data.get("timers", []):
                            tid = str(tmr.get("id") or f"tmr_{count}")
                            proxy.store.add_timer(tid, tmr)
                        if proxy.on_flush:
                            proxy.on_flush()
                        proxy.publish_event("imported", {"count": count})
                        self._send_json(HTTPStatus.OK, {"ok": True, "imported": count})
                        return

                    if path == "/api/import/full":
                        data = self._read_json_body()
                        res = restore_full_backup_payload(proxy.store, data, proxy.db)
                        if proxy.filler_pool is not None:
                            if hasattr(proxy.filler_pool, "load_custom_fillers"):
                                proxy.filler_pool.load_custom_fillers()
                            if hasattr(proxy.filler_pool, "load_cached_remote_fillers"):
                                proxy.filler_pool.load_cached_remote_fillers(max_age_sec=86400)
                        if proxy.on_flush:
                            proxy.on_flush()
                        proxy.publish_event("imported", res)
                        self._send_json(HTTPStatus.OK, {"ok": True, **res})
                        return

                    if path == "/api/seasonal/custom":
                        data = self._read_json_body()
                        dkey = str(data.get("date_key") or "").strip()
                        if not dkey:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "missing_date_key"})
                            return
                        from .multiroom import MultiroomSync, set_seasonal_updated_at
                        from .seasonal import get_raw_custom_seasons

                        seasons = upsert_custom_season(dkey, data, db=proxy.db)
                        s_ts = set_seasonal_updated_at(proxy.db)
                        if proxy.multiroom is not None and get_setting_bool("Enable_ZeroConf", True):
                            MultiroomSync.push_seasonal_to_peers(proxy.multiroom.list_peers(), get_raw_custom_seasons(proxy.db), updated_at=s_ts)
                        proxy.publish_event("seasonal_updated", {"date_key": dkey, "seasonal_updated_at": s_ts})
                        self._send_json(HTTPStatus.OK, {"ok": True, "custom_seasons": seasons, "seasonal_updated_at": s_ts})
                        return

                    if path == "/api/fillers/test":
                        from types import SimpleNamespace
                        from .fillers import _filler_base_key, preview_channel_match

                        data = self._read_json_body()
                        chid = str(data.get("id") or "").strip()
                        s_idx = int(data.get("sample_idx") if data.get("sample_idx") is not None else -1)
                        cfg = SimpleNamespace(
                            id=chid,
                            name=str(data.get("name") or ""),
                            groups=list(data.get("groups") or []),
                            filler_mode=str(data.get("filler_mode") or ""),
                            rules=dict(data.get("rules") or {}),
                        )
                        progs = proxy.store.get_programmes(chid) if chid else []
                        np = _pick_distinct_sample(progs, s_idx, proxy.store.get_now_playing(chid) if chid else None)
                        up_titles = {_filler_base_key(p) for p in progs[1:] if _filler_base_key(p)} if progs else set()
                        if proxy.filler_pool is not None:
                            if hasattr(proxy.filler_pool, "prune_disabled_sources"):
                                proxy.filler_pool.prune_disabled_sources()
                            if hasattr(proxy.filler_pool, "ensure_remote_sources"):
                                proxy.filler_pool.ensure_remote_sources()
                        self._send_json(HTTPStatus.OK, preview_channel_match(proxy.filler_pool, cfg, sample_prog=np, upcoming_titles=up_titles))
                        return

                    if path == "/api/fillers/rescan":
                        snap: dict[str, Any] = {"counts": {}, "root_counts": {}, "total": 0, "matched_total": 0, "offset": 0, "filler_root": "", "items": []}
                        if proxy.filler_pool is not None:
                            if not getattr(proxy, "_filler_rescan_active", False):
                                proxy._filler_rescan_active = True

                                def _bg_rescan() -> None:
                                    try:
                                        if hasattr(proxy.filler_pool, "populate_from_kodi"):
                                            proxy.filler_pool.populate_from_kodi(force=True)
                                        if hasattr(proxy.filler_pool, "load_custom_fillers"):
                                            proxy.filler_pool.load_custom_fillers()
                                        tot = sum(proxy.filler_pool.counts().values()) if hasattr(proxy.filler_pool, "counts") else 0
                                        proxy.publish_event("fillers_updated", {"rescanned": True, "total": tot})
                                    finally:
                                        proxy._filler_rescan_active = False

                                threading.Thread(target=_bg_rescan, daemon=True).start()
                            if hasattr(proxy.filler_pool, "snapshot"):
                                snap = proxy.filler_pool.snapshot()
                        self._send_json(HTTPStatus.OK, {"ok": True, "scanning": True, **snap})
                        return

                    if path == "/api/fillers/refresh_remote":
                        if proxy.filler_pool is not None and hasattr(proxy.filler_pool, "ensure_remote_sources"):
                            from .fillers import _is_network_or_studio_channel as _is_net_st

                            ch_nms = [c.name for c in (proxy.store.list_channels() or []) if _is_net_st(c.groups, c.rules)] if proxy.store else []

                            def _bg_remote() -> None:
                                try:
                                    proxy.filler_pool.ensure_remote_sources(background_refresh=False, channel_names=ch_nms)
                                    tot = sum(proxy.filler_pool.counts().values()) if hasattr(proxy.filler_pool, "counts") else 0
                                    proxy.publish_event("fillers_updated", {"remote_refreshed": True, "total": tot})
                                except Exception:
                                    pass

                            threading.Thread(target=_bg_remote, daemon=True).start()
                        self._send_json(HTTPStatus.OK, {"ok": True, "refreshing": True})
                        return

                    if path == "/api/fillers/custom":
                        from .fillers import save_custom_fillers
                        from .multiroom import MultiroomSync, set_fillers_updated_at

                        data = self._read_json_body()
                        cat = str(data.get("category") or "").strip().lower()
                        merge_mode = bool(data.get("merge"))
                        items_or_map = data.get("items") if (cat and isinstance(data.get("items"), list)) else data
                        saved, rejected = save_custom_fillers(proxy.db, items_or_map, category=cat, merge=merge_mode)
                        f_ts = set_fillers_updated_at(proxy.db)
                        if proxy.filler_pool is not None:
                            if hasattr(proxy.filler_pool, "load_custom_fillers"):
                                proxy.filler_pool.load_custom_fillers()
                            if hasattr(proxy.filler_pool, "load_cached_remote_fillers"):
                                proxy.filler_pool.load_cached_remote_fillers(max_age_sec=86400)
                        if proxy.multiroom is not None and get_setting_bool("Enable_ZeroConf", True):
                            MultiroomSync.push_fillers_to_peers(proxy.multiroom.list_peers(), saved, updated_at=f_ts)
                        proxy.publish_event("fillers_updated", {"category": cat or "all", "rejected": len(rejected), "fillers_updated_at": f_ts})
                        self._send_json(HTTPStatus.OK, {"ok": True, "custom_fillers": saved, "rejected": rejected, "fillers_updated_at": f_ts})
                        return

                    if path == "/api/fillers/sync":
                        from .fillers import save_custom_fillers
                        from .multiroom import get_fillers_updated_at, set_fillers_updated_at

                        data = self._read_json_body()
                        incoming = data.get("custom_fillers")
                        in_ts = int(data.get("fillers_updated_at") or 0)
                        local_ts = get_fillers_updated_at(proxy.db)
                        if in_ts > 0 and local_ts > in_ts:
                            self._send_json(HTTPStatus.OK, {"ok": True, "ignored": "stale", "fillers_updated_at": local_ts})
                            return
                        if proxy.db is not None and isinstance(incoming, dict):
                            save_custom_fillers(proxy.db, incoming, merge=False)
                            set_fillers_updated_at(proxy.db, in_ts if in_ts > 0 else None)
                            if proxy.filler_pool is not None and hasattr(proxy.filler_pool, "load_custom_fillers"):
                                proxy.filler_pool.load_custom_fillers()
                        proxy.publish_event("fillers_updated", {"synced": True, "fillers_updated_at": get_fillers_updated_at(proxy.db)})
                        self._send_json(HTTPStatus.OK, {"ok": True, "fillers_updated_at": get_fillers_updated_at(proxy.db)})
                        return

                    if path == "/api/ledger/sync":
                        from .multiroom import get_ledger_updated_at, set_ledger_updated_at

                        data = self._read_json_body()
                        bm = data.get("bookmarks")
                        in_ts = int(data.get("ledger_updated_at") or 0)
                        merged = 0
                        if proxy.db is not None and isinstance(bm, dict) and hasattr(proxy.db, "merge_bookmarks"):
                            merged = proxy.db.merge_bookmarks(bm)
                            if in_ts > get_ledger_updated_at(proxy.db):
                                set_ledger_updated_at(proxy.db, in_ts)
                        self._send_json(HTTPStatus.OK, {"ok": True, "merged": merged, "ledger_updated_at": get_ledger_updated_at(proxy.db)})
                        return

                    if path == "/api/peers/clone":
                        from .multiroom import MultiroomSync, get_lineup_updated_at, probe_peer_details, set_lineup_updated_at

                        if not get_setting_bool("Enable_Peer_Lineup_Sync", False):
                            self._send_json(
                                HTTPStatus.BAD_REQUEST,
                                {"ok": False, "error": "Enable 'Allow Peer Lineup Sync / Clone' in Settings → Multiroom on this box first."},
                            )
                            return
                        data = self._read_json_body()
                        target_url = str(data.get("peer_url") or "").strip().rstrip("/")
                        channels = [c.to_dict() for c in proxy.store.list_channels()]
                        skipped: list[dict[str, Any]] = []
                        if target_url:
                            peers = [{"url": target_url, "name": target_url}]
                        elif proxy.multiroom is not None and get_setting_bool("Enable_ZeroConf", True):
                            raw_peers = list(proxy.multiroom.list_peers())
                            disabled = {
                                p.strip().rstrip("/")
                                for p in get_setting("Disabled_Peers", "").replace(",", "|").split("|")
                                if p.strip()
                            }
                            cand_peers = [p for p in raw_peers if str(p.get("url") or "").rstrip("/") not in disabled]
                            probe_map: dict[int, tuple[str, str, dict[str, Any] | None]] = {}
                            if cand_peers:
                                with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(cand_peers))) as pool:
                                    futs = {pool.submit(probe_peer_details, p, 1.5): idx for idx, p in enumerate(cand_peers)}
                                    for fut, idx in futs.items():
                                        try:
                                            probe_map[idx] = fut.result(timeout=2.0)
                                        except Exception:
                                            probe_map[idx] = ("offline", "Probe timed out", None)
                            peers = []
                            for idx, p in enumerate(cand_peers):
                                purl = str(p.get("url") or "").rstrip("/")
                                p_status, _p_det, p_stats = probe_map.get(idx, (p.get("status", "offline"), "", p.get("stats")))
                                if p_status != "online":
                                    continue
                                if not (p_stats or {}).get("peer_lineup_sync"):
                                    skipped.append({"name": p.get("name") or purl, "url": purl, "ok": False, "skipped": True, "error": "Lineup Sync disabled (outlier)"})
                                    continue
                                peers.append({**p, "status": p_status, "stats": p_stats})
                        else:
                            peers = []
                        if not peers and not skipped:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "No online enabled LAN peers found to clone to."})
                            return
                        if not peers and skipped:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "No online peers have 'Allow Peer Lineup Sync / Clone' enabled yet (all are outliers).", "results": skipped})
                            return
                        ts = get_lineup_updated_at(proxy.db) or set_lineup_updated_at(proxy.db)
                        results = MultiroomSync.clone_channels_to_peers(
                            peers,
                            channels,
                            lineup_updated_at=ts,
                            db=proxy.db,
                            force_replace=bool(data.get("force_replace", True)),
                        ) + skipped
                        self._send_json(HTTPStatus.OK, {"ok": any(r.get("ok") for r in results), "results": results, "channels": len(channels)})
                        return

                    if path == "/api/peers/pull":
                        from .multiroom import MultiroomSync

                        if not get_setting_bool("Enable_Peer_Lineup_Sync", False):
                            self._send_json(
                                HTTPStatus.BAD_REQUEST,
                                {"ok": False, "error": "Enable 'Allow Peer Lineup Sync / Clone' on this box first."},
                            )
                            return
                        data = self._read_json_body()
                        peer_url = str(data.get("peer_url") or "").strip().rstrip("/")
                        if not peer_url:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Missing peer_url"})
                            return
                        res = MultiroomSync.pull_channels_from_peer(
                            peer_url,
                            proxy.store,
                            db=proxy.db,
                            on_rebuild=proxy.on_rebuild,
                            on_flush=proxy.on_flush,
                            on_pvr_reload=proxy.on_pvr_reload,
                            publish_event=proxy.publish_event,
                        )
                        self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_GATEWAY, res)
                        return

                    if path == "/api/cache/sync":
                        import base64

                        data = self._read_json_body()
                        d_cnt = 0
                        t_cnt = 0
                        l_cnt = 0
                        if proxy.db is not None:
                            durs = data.get("durations")
                            trls = data.get("trailers")
                            if isinstance(durs, dict) and durs:
                                d_cnt = proxy.db.restore_durations(durs)
                            if isinstance(trls, list) and trls:
                                t_cnt = proxy.db.save_trailers(trls)
                        ai_logos = data.get("ai_logos")
                        if isinstance(ai_logos, dict) and ai_logos:
                            ai_dir = os.path.join(get_addon_data_dir(), "ai_logos")
                            os.makedirs(ai_dir, exist_ok=True)
                            for fn, b64 in ai_logos.items():
                                safe_fn = os.path.basename(str(fn or ""))
                                ext = os.path.splitext(safe_fn)[1].lower()
                                if not safe_fn or ext not in _AI_LOGO_EXTS or not isinstance(b64, str):
                                    continue
                                dst_p = os.path.join(ai_dir, safe_fn)
                                if not os.path.isfile(dst_p):
                                    try:
                                        decoded = base64.b64decode(b64, validate=True)
                                        if len(decoded) > 5 * 1024 * 1024 or not _is_valid_image_bytes(decoded, ext):
                                            continue
                                        with open(dst_p, "wb") as fh:
                                            fh.write(decoded)
                                        l_cnt += 1
                                    except Exception:
                                        pass
                        self._send_json(HTTPStatus.OK, {"ok": True, "durations": d_cnt, "trailers": t_cnt, "ai_logos": l_cnt})
                        return

                    if path == "/api/xsp/build":
                        data = self._read_json_body()
                        url = _build_custom_xsp_url(data)
                        mt = str(data.get("type") or "movies").strip().lower()
                        resp: dict[str, Any] = {"ok": True, "path": url, "source_type": "predefined", "radio": mt == "songs"}
                        if data.get("preview"):
                            items = fetch_source_items("predefined", [url], limit=25)
                            resp["count"] = len(items)
                            resp["sample"] = [
                                f"{i.get('title', 'Item')}" + (f" ({i['meta']['year']})" if (i.get("meta") or {}).get("year") else "")
                                for i in items[:8]
                            ]
                        self._send_json(HTTPStatus.OK, resp)
                        return

                    if path == "/api/seasonal/sync":
                        from .multiroom import get_seasonal_updated_at, set_seasonal_updated_at
                        from .seasonal import get_raw_custom_seasons, merge_custom_seasons

                        data = self._read_json_body()
                        incoming = data.get("custom_seasons")
                        in_ts = int(data.get("seasonal_updated_at") or 0)
                        if proxy.db is not None and isinstance(incoming, dict):
                            merged, changed = merge_custom_seasons(get_raw_custom_seasons(proxy.db), incoming, fallback_ts=in_ts)
                            if changed:
                                proxy.db.save_custom_seasons(merged)
                            if in_ts > get_seasonal_updated_at(proxy.db):
                                set_seasonal_updated_at(proxy.db, in_ts)
                        proxy.publish_event("seasonal_updated", {"synced": True, "seasonal_updated_at": get_seasonal_updated_at(proxy.db)})
                        self._send_json(HTTPStatus.OK, {"ok": True, "seasonal_updated_at": get_seasonal_updated_at(proxy.db)})
                        return

                    if path == "/api/seasonal/test":
                        data = self._read_json_body()
                        items = fetch_seasonal_items_for_theme(data, limit=40)
                        sample = [
                            f"{i.get('title', 'Item')}" + (f" - {i['subtitle']}" if i.get("subtitle") else "")
                            for i in items[:10]
                        ]
                        self._send_json(HTTPStatus.OK, {"ok": True, "count": len(items), "sample": sample})
                        return

                    if path == "/api/recommend":
                        from .intergration import generate_channel_locally
                        from .trakt import recommend_from_prompt

                        data = self._read_json_body()
                        prompt_txt = str(data.get("prompt") or "")
                        lim_val = max(5, min(100, int(data.get("limit") or 25)))
                        res = recommend_from_prompt(prompt_txt, limit=lim_val)
                        local_spec = generate_channel_locally(prompt_txt)
                        if isinstance(local_spec, dict):
                            sc = res.setdefault("suggested_channel", {})
                            sc_rules = sc.setdefault("rules", {})
                            for rk, rv in (local_spec.get("rules") or {}).items():
                                sc_rules.setdefault(rk, rv)
                            if local_spec.get("filler_mode"):
                                sc.setdefault("filler_mode", local_spec["filler_mode"])
                        self._send_json(HTTPStatus.OK, {"ok": True, **res})
                        return

                    if path == "/api/trakt/device/start":
                        from .trakt import start_trakt_device_auth

                        data = self._read_json_body()
                        res = start_trakt_device_auth(str(data.get("client_id") or ""))
                        self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)
                        return

                    if path == "/api/youtube/cookies":
                        data = self._read_json_body()
                        raw_path = (str(data.get("path") or "").strip() or (get_setting("Youtube_Cookies", "") or "").strip() or "special://profile/addon_data/plugin.video.pseudotv.live/www.youtube.com_cookies.txt")
                        cpath = translate_path(raw_path)
                        if (
                            os.path.splitext(cpath)[1].lower() != ".txt"
                            or not _is_within_dirs(cpath, [get_addon_data_dir()])
                        ):
                            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden_path"})
                            return
                        content = str(data.get("content") or "").replace("\r\n", "\n")
                        if len(content.encode("utf-8")) > 512 * 1024:
                            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "payload_too_large"})
                            return
                        os.makedirs(os.path.dirname(cpath), exist_ok=True)
                        with open(cpath, "w", encoding="utf-8", newline="\n") as fh:
                            fh.write(content)
                        self._send_json(HTTPStatus.OK, {"ok": True, "path": cpath, "bytes": len(content.encode("utf-8"))})
                        return

                    if path == "/api/trakt/device/poll":
                        from .trakt import poll_trakt_device_token

                        data = self._read_json_body()
                        res = poll_trakt_device_token(
                            str(data.get("device_code") or ""),
                            client_id=str(data.get("client_id") or ""),
                            client_secret=str(data.get("client_secret") or ""),
                        )
                        self._send_json(HTTPStatus.OK, res)
                        return

                    if path == "/api/trakt/preview":
                        from .mdblist import fetch_mdblist_public_list, is_mdblist_path
                        from .trakt import (
                            fetch_trakt_public_list,
                            get_trakt_client_id,
                            match_trakt_items_to_kodi,
                        )

                        data = self._read_json_body()
                        tpath = str(data.get("path") or "").strip()
                        if is_mdblist_path(tpath):
                            t_items = fetch_mdblist_public_list(tpath, db=proxy.db)
                        else:
                            if not get_trakt_client_id():
                                self._send_json(
                                    HTTPStatus.BAD_REQUEST,
                                    {"ok": False, "error": "Set Trakt Client ID in Settings -> Integrations first (no Trakt login needed)."},
                                )
                                return
                            t_items = fetch_trakt_public_list(tpath)
                        from .sources import detect_groups_from_items

                        matched, stats = match_trakt_items_to_kodi(t_items)
                        sample = [i.get("title", "Item") for i in matched[:12]]
                        missing = list((stats.get("missing") or [])[:15])
                        detected_groups = detect_groups_from_items(matched)
                        src_name = "mdblist" if is_mdblist_path(tpath) else "trakt"
                        self._send_json(HTTPStatus.OK, {"ok": True, "source": src_name, "matched": stats.get("matched", 0), "total": stats.get("total", 0), "sample": sample, "missing": missing, "detected_groups": detected_groups})
                        return

                    if path == "/api/peer-proxy":
                        qs = parse_qs(parsed.query)
                        peer_url = qs.get("peer", [""])[0]
                        target_path = qs.get("path", [""])[0]
                        length = int(self.headers.get("Content-Length") or 0)
                        raw_body = self.rfile.read(length) if length > 0 else b""
                        code, ctype, raw = proxy._forward_peer_request("POST", peer_url, target_path, raw_body)
                        self._send_bytes(code, ctype, raw)
                        return

                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown_route"})
                except _PayloadTooLargeError:
                    self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "payload_too_large"})
                except (json.JSONDecodeError, UnicodeDecodeError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json"})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

            def do_DELETE(self) -> None:
                if self._reject_disallowed_origin():
                    return
                parsed = urlparse(self.path)
                path = parsed.path.rstrip("/") or "/"
                lower_path = path.lower()
                if lower_path.startswith("/api/starter-packs/"):
                    pid = unquote(path[len("/api/starter-packs/") :]).strip()
                    raw_cp = proxy.db.get_kv("custom_starter_packs", {}) if proxy.db is not None else {}
                    cp = dict(raw_cp) if isinstance(raw_cp, dict) else {}
                    deleted = cp.pop(pid, None) is not None
                    if deleted and proxy.db is not None:
                        proxy.db.set_kv("custom_starter_packs", cp)
                    self._send_json(HTTPStatus.OK if deleted else HTTPStatus.NOT_FOUND, {"ok": deleted, "id": pid})
                    return
                if lower_path == "/api/channels":
                    from .multiroom import MultiroomSync, record_channel_sync_op, set_lineup_updated_at

                    cids = [ch.id for ch in proxy.store.list_channels()]
                    removed = sum(1 for cid in cids if proxy.store.remove_channel(cid))
                    if removed:
                        proxy.store.compact_strings()
                        record_channel_sync_op(proxy.db, cids, deleted=True)
                        set_lineup_updated_at(proxy.db)
                        if proxy.on_flush:
                            proxy.on_flush()
                        MultiroomSync.push_lineup_to_peers_async(proxy.multiroom, proxy.store, proxy.db)
                    proxy.publish_event("channels_cleared", {"count": removed})
                    self._send_json(HTTPStatus.OK, {"ok": True, "removed": removed})
                    return
                if lower_path.startswith("/api/channels/"):
                    from .multiroom import MultiroomSync, record_channel_sync_op, set_lineup_updated_at

                    cid = unquote(path[len("/api/channels/") :])
                    removed = proxy.store.remove_channel(cid)
                    if removed:
                        record_channel_sync_op(proxy.db, [cid], deleted=True)
                        set_lineup_updated_at(proxy.db)
                        if proxy.on_flush:
                            proxy.on_flush()
                        if proxy.on_pvr_reload:
                            threading.Thread(target=proxy.on_pvr_reload, daemon=True).start()
                        MultiroomSync.push_lineup_to_peers_async(proxy.multiroom, proxy.store, proxy.db)
                    proxy.publish_event("channel_deleted", {"id": cid})
                    self._send_json(HTTPStatus.OK, {"ok": removed})
                    return
                if lower_path.startswith("/api/recordings/"):
                    rid = unquote(path[len("/api/recordings/") :])
                    removed = proxy.store.remove_recording(rid)
                    if removed and proxy.on_flush:
                        proxy.on_flush()
                    if removed and proxy.on_pvr_reload:
                        threading.Thread(target=proxy.on_pvr_reload, daemon=True).start()
                    proxy.publish_event("recording_deleted", {"id": rid})
                    self._send_json(HTTPStatus.OK, {"ok": removed})
                    return
                if lower_path.startswith("/api/timers/"):
                    tid = unquote(path[len("/api/timers/") :])
                    removed = proxy.store.remove_timer(tid)
                    if removed and proxy.on_flush:
                        proxy.on_flush()
                    proxy.publish_event("timer_deleted", {"id": tid})
                    self._send_json(HTTPStatus.OK, {"ok": removed})
                    return
                if lower_path.startswith("/api/seasonal/custom/"):
                    from .multiroom import MultiroomSync, set_seasonal_updated_at
                    from .seasonal import get_raw_custom_seasons

                    dkey = unquote(path[len("/api/seasonal/custom/") :])
                    delete_custom_season(dkey, db=proxy.db)
                    s_ts = set_seasonal_updated_at(proxy.db)
                    if proxy.multiroom is not None and get_setting_bool("Enable_ZeroConf", True):
                        MultiroomSync.push_seasonal_to_peers(proxy.multiroom.list_peers(), get_raw_custom_seasons(proxy.db), updated_at=s_ts)
                    proxy.publish_event("seasonal_updated", {"date_key": dkey, "deleted": True, "seasonal_updated_at": s_ts})
                    self._send_json(HTTPStatus.OK, {"ok": True})
                    return
                if lower_path.startswith("/api/presets/"):
                    pname = unquote(path[len("/api/presets/") :]).strip()[:64]
                    raw = proxy.db.get_kv("rule_presets") if proxy.db is not None else {}
                    presets = dict(raw) if isinstance(raw, dict) else {}
                    deleted = presets.pop(pname, None) is not None
                    if deleted and proxy.db is not None:
                        proxy.db.set_kv("rule_presets", presets)
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted": pname if deleted else ""})
                    return
                if lower_path == "/api/dead-paths":
                    cleared = (
                        proxy.db.clear_dead_paths()
                        if proxy.db is not None and hasattr(proxy.db, "clear_dead_paths")
                        else 0
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "cleared": cleared})
                    return
                if lower_path == "/api/xsp/facets":
                    qs = parse_qs(parsed.query)
                    mt = qs.get("type", ["movies"])[0]
                    self._send_json(HTTPStatus.OK, {"ok": True, "type": mt, "facets": _get_xsp_facets(mt)})
                    return

                if lower_path == "/api/peer-proxy":
                    qs = parse_qs(parsed.query)
                    peer_url = qs.get("peer", [""])[0]
                    target_path = qs.get("path", [""])[0]
                    code, ctype, raw = proxy._forward_peer_request("DELETE", peer_url, target_path)
                    self._send_bytes(code, ctype, raw)
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown_route"})

        mon = get_monitor()
        for attempt in range(30):
            try:
                self._server = _ThreadingHTTPServer((self.host, self.port), Handler)
                break
            except OSError as exc:
                if exc.errno not in (errno.EADDRINUSE, 98, 10048) or attempt == 29 or mon.abortRequested():
                    raise
                log(f"HTTP Proxy port {self.port} busy (attempt {attempt + 1}/30), waiting to bind...", -1)
                if mon.waitForAbort(0.5):
                    raise
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="ptvl-mem-proxy",
            daemon=True,
        )
        self._thread.start()
        log(f"HTTP Proxy listening on {self.host}:{self.actual_port}")
        return self.actual_port

    def stop(self) -> None:
        if self._server is not None:
            srv = self._server
            self._server = None
            with self._sse_lock:
                for q_sub in list(self._sse_subs):
                    try:
                        q_sub.put_nowait(None)
                    except queue.Full:
                        pass

            def _close_srv() -> None:
                try:
                    srv.shutdown()
                except Exception:
                    pass
                try:
                    srv.server_close()
                except Exception:
                    pass

            closer = threading.Thread(target=_close_srv, name="ptvl-proxy-stop", daemon=True)
            closer.start()
            closer.join(timeout=1.5)
            if closer.is_alive():
                try:
                    srv.server_close()
                except Exception:
                    pass
            self._thread = None
            log("HTTP Proxy stopped")


def __getattr__(name: str) -> Any:
    if name == "_WEB_MANAGER_HTML":
        return get_web_manager_html()
    raise AttributeError(name)


_STARTER_PACKS: dict[str, dict[str, Any]] = {
    "80s_cable": {
        "name": "80s Cable Lineup",
        "description": "Era-authentic 80s TV schedule with time slots (Saturday morning cartoons, daytime sitcoms, after-school adventure, prime time drama/movies, late-night sci-fi & midnight horror). Works with any user library.",
        "channels": [
            {
                "name": "80s Morning Cartoons",
                "groups": ["TV Shows", "Kids"],
                "rules": {"active_hours": "06:00-11:00", "days_of_week": "mon,tue,wed,thu,fri,sat,sun", "grid_align_min": 30, "daypart": "day_family", "include_genres": ["Animation", "Kids", "Family"], "year_min": 1980, "year_max": 1989, "rating_max": "TV-PG", "order": "interleave"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "80s Daytime Sitcoms",
                "groups": ["TV Shows"],
                "rules": {"active_hours": "11:00-16:00", "grid_align_min": 30, "include_genres": ["Comedy"], "exclude_genres": ["Animation", "Horror"], "year_min": 1980, "year_max": 1989, "rating_max": "TV-14", "order": "episode"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "80s After-School Action",
                "groups": ["TV Shows"],
                "rules": {"active_hours": "16:00-19:00", "days_of_week": "mon,tue,wed,thu,fri", "grid_align_min": 30, "include_genres": ["Action", "Adventure", "Sci-Fi"], "year_min": 1980, "year_max": 1989, "rating_max": "TV-14", "order": "interleave"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "80s Prime Time Drama",
                "groups": ["TV Shows"],
                "rules": {"active_hours": "19:00-23:00", "grid_align_min": 60, "include_genres": ["Drama", "Crime", "Mystery", "Thriller"], "year_min": 1980, "year_max": 1989, "order": "episode"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "80s Prime Time Comedy",
                "groups": ["Movies"],
                "rules": {"active_hours": "18:00-23:00", "grid_align_min": 30, "include_genres": ["Comedy", "Romance"], "year_min": 1980, "year_max": 1989, "rating_max": "PG-13", "order": "random"},
                "filler_mode": "bumper,rating,codec,commercial,trailer",
            },
            {
                "name": "80s Action Blockbusters",
                "groups": ["Movies"],
                "rules": {"active_hours": "17:00-01:00", "grid_align_min": 30, "include_genres": ["Action", "Adventure", "Sci-Fi", "Thriller"], "year_min": 1980, "year_max": 1989, "order": "random"},
                "filler_mode": "bumper,rating,codec,commercial,trailer",
            },
            {
                "name": "80s Late Night Sci-Fi",
                "groups": ["TV Shows"],
                "rules": {"active_hours": "22:00-03:00", "grid_align_min": 60, "daypart": "night_mature", "include_genres": ["Sci-Fi", "Science Fiction", "Mystery", "Fantasy"], "year_min": 1980, "year_max": 1989, "order": "series_marathon"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "80s Midnight Horror",
                "groups": ["Movies"],
                "rules": {"active_hours": "23:00-04:00", "grid_align_min": 30, "daypart": "night_mature", "include_genres": ["Horror", "Thriller"], "year_min": 1980, "year_max": 1989, "order": "random"},
                "filler_mode": "bumper,rating,codec,commercial,trailer",
            },
        ],
    },
    "90s_cable": {
        "name": "90s Cable Lineup",
        "description": "Era-authentic 90s TV schedule with time slots (morning cartoons, daytime sitcoms, after-school action, prime time drama/movies, late-night sci-fi & midnight horror). Works with any user library.",
        "channels": [
            {
                "name": "90s Morning Cartoons",
                "groups": ["TV Shows", "Kids"],
                "rules": {"active_hours": "06:00-11:00", "days_of_week": "mon,tue,wed,thu,fri,sat,sun", "grid_align_min": 30, "daypart": "day_family", "include_genres": ["Animation", "Kids", "Family"], "year_min": 1990, "year_max": 1999, "rating_max": "TV-PG", "order": "interleave"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "90s Daytime Sitcoms",
                "groups": ["TV Shows"],
                "rules": {"active_hours": "11:00-16:00", "grid_align_min": 30, "include_genres": ["Comedy"], "exclude_genres": ["Animation", "Horror"], "year_min": 1990, "year_max": 1999, "rating_max": "TV-14", "order": "episode"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "90s After-School Action",
                "groups": ["TV Shows"],
                "rules": {"active_hours": "16:00-19:00", "days_of_week": "mon,tue,wed,thu,fri", "grid_align_min": 30, "include_genres": ["Action", "Adventure", "Sci-Fi"], "year_min": 1990, "year_max": 1999, "rating_max": "TV-14", "order": "interleave"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "90s Prime Time Drama",
                "groups": ["TV Shows"],
                "rules": {"active_hours": "19:00-23:00", "grid_align_min": 60, "include_genres": ["Drama", "Crime", "Mystery", "Thriller"], "year_min": 1990, "year_max": 1999, "order": "episode"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "90s Prime Time Comedy",
                "groups": ["Movies"],
                "rules": {"active_hours": "18:00-23:00", "grid_align_min": 30, "include_genres": ["Comedy", "Romance"], "year_min": 1990, "year_max": 1999, "rating_max": "PG-13", "order": "random"},
                "filler_mode": "bumper,rating,codec,commercial,trailer",
            },
            {
                "name": "90s Action Blockbusters",
                "groups": ["Movies"],
                "rules": {"active_hours": "17:00-01:00", "grid_align_min": 30, "include_genres": ["Action", "Adventure", "Sci-Fi", "Thriller"], "year_min": 1990, "year_max": 1999, "order": "random"},
                "filler_mode": "bumper,rating,codec,commercial,trailer",
            },
            {
                "name": "90s Late Night Sci-Fi",
                "groups": ["TV Shows"],
                "rules": {"active_hours": "22:00-03:00", "grid_align_min": 60, "daypart": "night_mature", "include_genres": ["Sci-Fi", "Science Fiction", "Mystery", "Fantasy"], "year_min": 1990, "year_max": 1999, "order": "series_marathon"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "90s Midnight Horror",
                "groups": ["Movies"],
                "rules": {"active_hours": "23:00-04:00", "grid_align_min": 30, "daypart": "night_mature", "include_genres": ["Horror", "Thriller"], "year_min": 1990, "year_max": 1999, "order": "random"},
                "filler_mode": "bumper,rating,codec,commercial,trailer",
            },
        ],
    },
    "saturday_cartoons": {
        "name": "Saturday Morning Cartoons",
        "description": "Era-spanning animation showcase highlighting weekend/weekday schedules, duration sorting, year order, unwatched queues, and strict kids rating caps.",
        "channels": [
            {
                "name": "Saturday Morning Cartoons",
                "groups": ["TV Shows", "Kids"],
                "rules": {"days_of_week": "sat", "active_hours": "07:00-12:00", "grid_align_min": 30, "daypart": "day_family", "include_genres": ["Animation", "Kids", "Family"], "rating_max": "TV-Y7", "order": "interleave"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "After-School Animation",
                "groups": ["TV Shows", "Kids"],
                "rules": {"days_of_week": "mon,tue,wed,thu,fri", "active_hours": "15:00-18:00", "grid_align_min": 30, "daypart": "day_family", "include_genres": ["Animation", "Action", "Adventure"], "rating_max": "TV-PG", "order": "episode"},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "Classic Era Toons",
                "groups": ["TV Shows", "Kids"],
                "rules": {"include_genres": ["Animation", "Comedy"], "year_min": 1960, "year_max": 1995, "rating_max": "TV-PG", "order": "year", "grid_align_min": 30},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "Animated Feature Showcase",
                "groups": ["Movies", "Kids"],
                "rules": {"include_genres": ["Animation", "Family"], "rating_max": "PG", "order": "unwatched_first"},
                "filler_mode": "bumper,rating,trailer",
            },
            {
                "name": "Short-Form Cartoons",
                "groups": ["TV Shows", "Kids"],
                "rules": {"include_genres": ["Animation"], "exclude_genres": ["Horror", "Drama"], "rating_max": "TV-G", "order": "duration", "grid_align_min": 15},
                "filler_mode": "bumper,commercial",
            },
        ],
    },
    "late_night_scifi_horror": {
        "name": "Late Night Sci-Fi & Horror",
        "description": "Genre-pure sci-fi, mystery, and horror channels combining series marathons, year/recent sorting, unwatched discovery, and late-night daypart blocks.",
        "channels": [
            {
                "name": "Sci-Fi Marathon Vault",
                "groups": ["TV Shows"],
                "rules": {"include_genres": ["Sci-Fi", "Science Fiction"], "order": "series_marathon", "grid_align_min": 60},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "Midnight Creature Features",
                "groups": ["Movies"],
                "rules": {"active_hours": "23:00-04:00", "daypart": "night_mature", "include_genres": ["Horror", "Sci-Fi"], "exclude_genres": ["Comedy", "Family"], "year_min": 1950, "year_max": 1999, "order": "year"},
                "filler_mode": "bumper,rating,codec,trailer",
            },
            {
                "name": "Modern Prestige Horror",
                "groups": ["Movies"],
                "rules": {"active_hours": "21:00-02:00", "daypart": "night_mature", "include_genres": ["Horror", "Thriller", "Mystery"], "year_min": 2010, "order": "recent_first"},
                "filler_mode": "bumper,rating,codec,trailer",
            },
            {
                "name": "Unexplained & Mystery TV",
                "groups": ["TV Shows"],
                "rules": {"include_genres": ["Mystery", "Thriller", "Science Fiction"], "exclude_genres": ["Animation", "Kids"], "order": "unwatched_first", "grid_align_min": 60},
                "filler_mode": "bumper,commercial",
            },
            {
                "name": "Cult Sci-Fi Cinema",
                "groups": ["Movies"],
                "rules": {"include_genres": ["Sci-Fi", "Science Fiction", "Fantasy"], "exclude_genres": ["Kids", "Family"], "order": "random"},
                "filler_mode": "bumper,rating,codec,commercial,trailer",
            },
        ],
    },
    "family_movie_night": {
        "name": "Family Movie Network",
        "description": "All-ages movie and TV package showcasing matinee/weekend blocks, chronological classics, shortest-first picks, and PG/PG-13 rating filters.",
        "channels": [
            {
                "name": "Family Adventure Matinee",
                "groups": ["Movies"],
                "rules": {"active_hours": "11:00-18:00", "daypart": "day_family", "include_genres": ["Family", "Adventure"], "rating_max": "PG", "order": "unwatched_first", "grid_align_min": 30},
                "filler_mode": "bumper,rating,trailer",
            },
            {
                "name": "Friday Night Blockbusters",
                "groups": ["Movies"],
                "rules": {"days_of_week": "fri,sat", "active_hours": "19:00-00:00", "include_genres": ["Action", "Adventure", "Sci-Fi"], "rating_max": "PG-13", "order": "recent_first"},
                "filler_mode": "bumper,rating,codec,commercial,trailer",
            },
            {
                "name": "Classic Family Cinema",
                "groups": ["Movies"],
                "rules": {"include_genres": ["Family", "Comedy", "Adventure"], "year_min": 1960, "year_max": 1999, "rating_max": "PG", "order": "year"},
                "filler_mode": "bumper,rating,trailer",
            },
            {
                "name": "Quick Family Comedies",
                "groups": ["Movies"],
                "rules": {"include_genres": ["Comedy", "Family"], "exclude_genres": ["Horror", "Thriller"], "rating_max": "PG", "order": "duration"},
                "filler_mode": "bumper,rating,commercial",
            },
            {
                "name": "All-Ages TV Classics",
                "groups": ["TV Shows"],
                "rules": {"include_genres": ["Comedy", "Family"], "exclude_genres": ["Horror", "Crime"], "rating_max": "TV-PG", "order": "interleave", "grid_align_min": 30},
                "filler_mode": "bumper,commercial",
            },
        ],
    },
}
