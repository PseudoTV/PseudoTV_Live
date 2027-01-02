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

"""Trakt Public Lists, ID Cross-Matching (imdb/tmdb/tvdb/trakt), & Zero-Signup Smart Recommendations."""

from __future__ import annotations

import datetime
import json
import re
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from typing import Any
from urllib.parse import quote, urlparse

from .constants import FLAG_EPISODE, FLAG_MOVIE
from .kodi_compat import get_setting, log, set_setting
from .kodi_rpc import KodiRPC

_TRAKT_API = "https://api.trakt.tv"
_DEFAULT_TRAKT_CLIENT_ID = "nV4qPwRCRWneP9YdLXOOiTUQMjidykA3m6dz_nVQjVM"
_TRAKT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
_CACHE_TTL_SEC = 21600  # 6 hours
_MAX_MEM_CACHE = 32
_MEM_CACHE: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_TRAKT_DB: Any = None


def _mem_cache_put(key: str, ts: float, data: Any) -> None:
    _MEM_CACHE[key] = (ts, data)
    _MEM_CACHE.move_to_end(key)
    while len(_MEM_CACHE) > _MAX_MEM_CACHE:
        _MEM_CACHE.popitem(last=False)


def set_trakt_db(db: Any) -> None:
    global _TRAKT_DB
    _TRAKT_DB = db


def get_trakt_client_id() -> str:
    return (get_setting("Trakt_Client_ID", "") or "").strip() or _DEFAULT_TRAKT_CLIENT_ID


def get_trakt_client_secret() -> str:
    return (get_setting("Trakt_Client_Secret", "") or "").strip()


def get_trakt_username() -> str:
    return (get_setting("Trakt_Username", "") or "").strip()


def _trakt_headers(client_id: str, access_token: str = "") -> dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "trakt-api-version": "2",
        "trakt-api-key": client_id,
        "User-Agent": _TRAKT_UA,
    }
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    return headers


def start_trakt_device_auth(client_id: str = "", client_secret: str = "") -> dict[str, Any]:
    """Request a Trakt Device OAuth code for trakt.tv/activate ('Authorize This Device')."""
    cid = (client_id or get_trakt_client_id()).strip()
    csec = (client_secret or get_trakt_client_secret()).strip()
    payload: dict[str, str] = {"client_id": cid, "scope": "read"}
    if csec:
        payload["client_secret"] = csec
    req = urllib.request.Request(
        f"{_TRAKT_API}/oauth/device/code",
        data=json.dumps(payload).encode("utf-8"),
        headers=_trakt_headers(cid),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        user_code = str(data.get("user_code") or "")
        verify_url = str(data.get("verification_url") or "https://trakt.tv/activate")
        qr_url = f"{verify_url.rstrip('/')}/{user_code}" if user_code else verify_url
        return {
            "ok": True,
            "device_code": data.get("device_code", ""),
            "user_code": user_code,
            "verification_url": verify_url,
            "qr_url": qr_url,
            "expires_in": int(data.get("expires_in") or 600),
            "interval": int(data.get("interval") or 5),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def poll_trakt_device_token(device_code: str, client_id: str = "", client_secret: str = "") -> dict[str, Any]:
    """Poll Trakt /oauth/device/token until the user completes authorization on trakt.tv/activate."""
    cid = (client_id or get_trakt_client_id()).strip()
    csec = (client_secret or get_trakt_client_secret()).strip()
    if not cid or not device_code:
        return {"ok": False, "status": "missing_credentials"}
    payload: dict[str, str] = {"code": device_code, "client_id": cid}
    if csec:
        payload["client_secret"] = csec
    req = urllib.request.Request(
        f"{_TRAKT_API}/oauth/device/token",
        data=json.dumps(payload).encode("utf-8"),
        headers=_trakt_headers(cid),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            tok = json.loads(resp.read().decode("utf-8"))
        access = tok.get("access_token", "")
        refresh = tok.get("refresh_token", "")
        if access:
            set_setting("Trakt_Access_Token", access)
            if refresh:
                set_setting("Trakt_Refresh_Token", refresh)
            username = fetch_trakt_me(cid, access)
            if username:
                set_setting("Trakt_Username", username)
            return {"ok": True, "status": "authorized", "username": username}
        return {"ok": False, "status": "pending"}
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace").lower()
        except Exception:
            pass
        if exc.code == 400 and "expired" not in body and "denied" not in body and "incorrect" not in body:
            return {"ok": False, "status": "pending"}
        if exc.code in (404, 409, 410, 418) or any(k in body for k in ("expired", "denied", "incorrect")):
            return {"ok": False, "status": "expired", "error": f"HTTP {exc.code}"}
        return {"ok": False, "status": "error", "error": f"HTTP {exc.code}"}
    except Exception as exc:
        return {"ok": False, "status": "error", "error": str(exc)}


def fetch_trakt_me(client_id: str, access_token: str) -> str:
    """Return the authenticated Trakt user's username/slug."""
    for path in ("/users/settings", "/users/me"):
        req = urllib.request.Request(f"{_TRAKT_API}{path}", headers=_trakt_headers(client_id, access_token))
        try:
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            user = data.get("user") if isinstance(data.get("user"), dict) else data
            name = str((user.get("ids") or {}).get("slug") or user.get("username") or "").strip()
            if name:
                return name
        except Exception:
            continue
    return ""


def refresh_trakt_token(client_id: str = "", client_secret: str = "") -> str:
    """Refresh an expired Trakt access token using Trakt_Refresh_Token."""
    cid = (client_id or get_trakt_client_id()).strip()
    csec = (client_secret or get_trakt_client_secret()).strip()
    rtok = (get_setting("Trakt_Refresh_Token", "") or "").strip()
    if not cid or not rtok:
        return ""
    payload: dict[str, str] = {
        "refresh_token": rtok,
        "client_id": cid,
        "grant_type": "refresh_token",
    }
    if csec:
        payload["client_secret"] = csec
    req = urllib.request.Request(
        f"{_TRAKT_API}/oauth/token",
        data=json.dumps(payload).encode("utf-8"),
        headers=_trakt_headers(cid),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            tok = json.loads(resp.read().decode("utf-8"))
        access = str(tok.get("access_token") or "").strip()
        new_refresh = str(tok.get("refresh_token") or "").strip()
        if access:
            set_setting("Trakt_Access_Token", access)
            if new_refresh:
                set_setting("Trakt_Refresh_Token", new_refresh)
            log("Refreshed Trakt access token automatically", -1)
            return access
    except Exception as exc:
        log(f"Trakt token refresh failed: {exc}", 1)
    return ""


def _trakt_get(endpoint: str, client_id: str = "") -> Any:
    cid = (client_id or get_trakt_client_id()).strip()
    if not cid:
        return None
    cache_key = f"trakt:{endpoint}"
    now = time.time()
    hit = _MEM_CACHE.get(cache_key)
    if hit and (now - hit[0]) < _CACHE_TTL_SEC:
        _MEM_CACHE.move_to_end(cache_key)
        return hit[1]
    if _TRAKT_DB is not None:
        try:
            cached = _TRAKT_DB.get_kv(cache_key)
            if isinstance(cached, dict) and (now - float(cached.get("ts", 0))) < _CACHE_TTL_SEC:
                _mem_cache_put(cache_key, float(cached["ts"]), cached["data"])
                return cached["data"]
        except Exception:
            pass

    req = urllib.request.Request(
        f"{_TRAKT_API}{endpoint}",
        headers=_trakt_headers(cid),
    )
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        _mem_cache_put(cache_key, now, data)
        if _TRAKT_DB is not None:
            try:
                _TRAKT_DB.set_kv(cache_key, {"ts": now, "data": data})
            except Exception:
                pass
        return data
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            new_tok = refresh_trakt_token(cid)
            if new_tok:
                retry_req = urllib.request.Request(
                    f"{_TRAKT_API}{endpoint}",
                    headers=_trakt_headers(cid, new_tok),
                )
                try:
                    with urllib.request.urlopen(retry_req, timeout=8.0) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    _mem_cache_put(cache_key, now, data)
                    if _TRAKT_DB is not None:
                        try:
                            _TRAKT_DB.set_kv(cache_key, {"ts": now, "data": data})
                        except Exception:
                            pass
                    return data
                except Exception as retry_exc:
                    log(f"Trakt API retry failed ({endpoint}): {retry_exc}", 1)
                    return None
        log(f"Trakt API request failed ({endpoint}): {exc}", 1)
        return None
    except Exception as exc:
        log(f"Trakt API request failed ({endpoint}): {exc}", 1)
        return None


def parse_trakt_endpoint(source_path: str) -> str:
    """Convert trakt:// shorthand or https://trakt.tv/... URL into Trakt API v2 endpoint."""
    p = (source_path or "").strip()
    if p == "trakt://trending/movies":
        return "/movies/trending?limit=50"
    if p == "trakt://popular/movies":
        return "/movies/popular?limit=50"
    if p == "trakt://trending/shows":
        return "/shows/trending?limit=50"
    if p == "trakt://popular/shows":
        return "/shows/popular?limit=50"
    m_rel = re.match(r"^trakt://related/(movie|show)/([^/?#]+)$", p)
    if m_rel:
        mtype, ident = m_rel.groups()
        plural = "movies" if mtype == "movie" else "shows"
        return f"/{plural}/{ident}/related?limit=40"
    m_usr = re.match(r"^trakt://user/([^/]+)/lists/([^/?#]+)$", p)
    if m_usr:
        usr, slug = m_usr.groups()
        return f"/users/{usr}/lists/{slug}/items?limit=100"
    m_wl = re.match(r"^trakt://user/([^/]+)/(watchlist|favorites)(?:/(movies|shows))?$", p)
    if m_wl:
        usr, kind, sub = m_wl.groups()
        tail = f"/{sub}" if sub else ""
        return f"/users/{usr}/{kind}{tail}?limit=100"
    if "trakt.tv/users/" in p:
        parsed = urlparse(p)
        parts = [seg for seg in parsed.path.split("/") if seg]
        if len(parts) >= 4 and parts[0] == "users" and parts[2] == "lists":
            return f"/users/{parts[1]}/lists/{parts[3]}/items?limit=100"
        if len(parts) >= 3 and parts[0] == "users" and parts[2] in ("watchlist", "favorites"):
            return f"/users/{parts[1]}/{parts[2]}?limit=100"
    return ""


def _normalize_trakt_entry(raw: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    if isinstance(raw.get("episode"), dict):
        ep = raw["episode"]
        sh = raw.get("show") if isinstance(raw.get("show"), dict) else {}
        return {
            "type": "episode",
            "title": sh.get("title") or ep.get("title") or "",
            "episode_title": ep.get("title") or "",
            "year": sh.get("year") or ep.get("year") or 0,
            "season": int(ep.get("season") or 0),
            "episode": int(ep.get("number") or ep.get("episode") or 0),
            "ids": ep.get("ids") or {},
            "show_ids": sh.get("ids") or {},
            "overview": ep.get("overview") or sh.get("overview") or "",
            "tagline": sh.get("tagline") or "",
            "rating": float(ep.get("rating") or sh.get("rating") or 0),
            "runtime": int(ep.get("runtime") or sh.get("runtime") or 0),
            "certification": sh.get("certification") or "",
            "genres": list(sh.get("genres") or []),
        }
    obj = raw.get("movie") or raw.get("show") or (raw if raw.get("ids") and raw.get("title") else None)
    if not isinstance(obj, dict):
        return None
    if "movie" in raw:
        mtype = "movie"
    elif "show" in raw:
        mtype = "show"
    else:
        mtype = raw.get("type") or ("show" if "tvdb" in (obj.get("ids") or {}) else "movie")
    return {
        "type": mtype,
        "title": obj.get("title", ""),
        "year": obj.get("year") or 0,
        "ids": obj.get("ids") or {},
        "overview": obj.get("overview") or "",
        "tagline": obj.get("tagline") or "",
        "rating": float(obj.get("rating") or 0),
        "runtime": int(obj.get("runtime") or 0),
        "certification": obj.get("certification") or "",
        "genres": list(obj.get("genres") or []),
    }


def fetch_trakt_public_list(source_path: str, client_id: str = "") -> list[dict[str, Any]]:
    """Fetch and normalize items from a public Trakt list/trending/popular/related endpoint."""
    ep = parse_trakt_endpoint(source_path)
    if not ep:
        return []
    cid = (client_id or get_trakt_client_id()).strip()
    if cid and "extended=" not in ep:
        ep += ("&" if "?" in ep else "?") + "extended=full"
    raw = _trakt_get(ep, client_id=cid)
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw:
        norm = _normalize_trakt_entry(entry)
        if norm:
            out.append(norm)
    return out


def fetch_trakt_trending_lists(client_id: str = "") -> list[dict[str, Any]]:
    """Return curated public Trakt lists from /lists/popular + /lists/trending."""
    out: list[dict[str, Any]] = []
    for ep in ("/lists/trending?limit=15", "/lists/popular?limit=15"):
        raw = _trakt_get(ep, client_id=client_id)
        if not isinstance(raw, list):
            continue
        for row in raw:
            lst = row.get("list") if isinstance(row.get("list"), dict) else row
            if not isinstance(lst, dict):
                continue
            user = ((lst.get("user") or {}).get("ids") or {}).get("slug") or (lst.get("user") or {}).get("username") or ""
            slug = ((lst.get("ids") or {}).get("slug")) or ""
            if user and slug:
                out.append(
                    {
                        "name": str(lst.get("name") or slug),
                        "user": str(user),
                        "slug": str(slug),
                        "item_count": int(lst.get("item_count") or 0),
                        "path": f"trakt://user/{user}/lists/{slug}",
                    }
                )
    return out


def search_trakt_public_lists(query: str = "", client_id: str = "") -> list[dict[str, Any]]:
    """Search public Trakt user lists by keyword (or return trending/popular if blank)."""
    q = (query or "").strip()
    if not q:
        return fetch_trakt_trending_lists(client_id=client_id)
    raw = _trakt_get(f"/search/list?query={quote(q)}&limit=20", client_id=client_id)
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for row in raw:
        lst = row.get("list") if isinstance(row.get("list"), dict) else row
        if not isinstance(lst, dict):
            continue
        user = ((lst.get("user") or {}).get("ids") or {}).get("slug") or (lst.get("user") or {}).get("username") or ""
        slug = ((lst.get("ids") or {}).get("slug")) or ""
        if user and slug:
            out.append(
                {
                    "name": str(lst.get("name") or slug),
                    "user": str(user),
                    "slug": str(slug),
                    "item_count": int(lst.get("item_count") or 0),
                    "likes": int(lst.get("likes") or 0),
                    "path": f"trakt://user/{user}/lists/{slug}",
                }
            )
    return out


def fetch_trakt_user_lists(username: str = "", client_id: str = "") -> list[dict[str, Any]]:
    """Return a Trakt user's custom public lists, watchlist, and favorites using Client ID."""
    usr = (username or get_trakt_username()).strip()
    if not usr:
        return []
    out: list[dict[str, Any]] = [
        {"name": f"{usr} Watchlist (Movies)", "user": usr, "slug": "watchlist-movies", "item_count": 0, "path": f"trakt://user/{usr}/watchlist/movies"},
        {"name": f"{usr} Watchlist (Shows)", "user": usr, "slug": "watchlist-shows", "item_count": 0, "path": f"trakt://user/{usr}/watchlist/shows"},
        {"name": f"{usr} Favorites (Movies)", "user": usr, "slug": "favorites-movies", "item_count": 0, "path": f"trakt://user/{usr}/favorites/movies"},
    ]
    raw = _trakt_get(f"/users/{quote(usr)}/lists", client_id=client_id)
    if isinstance(raw, list):
        for lst in raw:
            if not isinstance(lst, dict):
                continue
            slug = ((lst.get("ids") or {}).get("slug")) or ""
            if slug:
                out.append(
                    {
                        "name": str(lst.get("name") or slug),
                        "user": usr,
                        "slug": str(slug),
                        "item_count": int(lst.get("item_count") or 0),
                        "path": f"trakt://user/{usr}/lists/{slug}",
                    }
                )
    return out


def _norm_match_title(raw: str) -> str:
    s = re.sub(r"\s*\(\d{4}\)\s*$", "", str(raw or "").strip()).lower()
    s = s.replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _index_kodi_library(
    items: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, int], dict[str, Any]]]:
    by_id: dict[str, dict[str, Any]] = {}
    by_ty: dict[tuple[str, int], dict[str, Any]] = {}
    for it in items:
        uids = it.get("uniqueid") or {}
        for k in ("trakt", "imdb", "tmdb", "tvdb"):
            val = str(uids.get(k) or "").strip()
            if val:
                by_id[f"{k}:{val}"] = it
                if k == "imdb" and val.startswith("tt"):
                    by_id.setdefault(f"imdb:{val[2:]}", it)
                elif k == "imdb" and val.isdigit():
                    by_id.setdefault(f"imdb:tt{val}", it)
        year = int(it.get("year") or 0)
        for cand_raw in (it.get("title"), it.get("originaltitle")):
            title = str(cand_raw or "").strip().lower()
            if not title:
                continue
            by_ty[(title, year)] = it
            by_ty.setdefault((title, 0), it)
            nt = _norm_match_title(title)
            if nt:
                by_ty.setdefault((nt, year), it)
                by_ty.setdefault((nt, 0), it)
            if ":" in title and year > 0:
                prefix = _norm_match_title(title.split(":", 1)[0])
                if prefix:
                    by_ty.setdefault((prefix, year), it)
    return by_id, by_ty


def build_kodi_library_index(
    kodi_movies: list[dict[str, Any]] | None = None,
    kodi_shows: list[dict[str, Any]] | None = None,
) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[tuple[str, int], dict[str, Any]], dict[tuple[str, str], dict[str, Any]], dict[tuple[str, int], dict[str, Any]]]:
    """Pre-build reusable (m_by_id, m_by_ty, s_by_id, s_by_ty) O(1) lookup tables once per batch/scan."""
    movies = kodi_movies if kodi_movies is not None else KodiRPC.get_movies(limit=0)
    shows = kodi_shows if kodi_shows is not None else KodiRPC.get_tvshows(limit=0)
    m_by_id, m_by_ty = _index_kodi_library(movies)
    s_by_id, s_by_ty = _index_kodi_library(shows)
    return m_by_id, m_by_ty, s_by_id, s_by_ty


def match_trakt_items_to_kodi(
    trakt_items: list[dict[str, Any]],
    kodi_movies: list[dict[str, Any]] | None = None,
    kodi_shows: list[dict[str, Any]] | None = None,
    fetch_episodes_fn: Any = None,
    prebuilt_index: tuple[dict[tuple[str, str], dict[str, Any]], dict[tuple[str, int], dict[str, Any]], dict[tuple[str, str], dict[str, Any]], dict[tuple[str, int], dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Cross-match Trakt items to playable Kodi library items via imdb/tmdb/tvdb/title+year."""
    from .sources import normalize_kodi_item

    if not trakt_items:
        return [], {"matched": 0, "total": 0}

    if prebuilt_index is not None:
        m_by_id, m_by_ty, s_by_id, s_by_ty = prebuilt_index
    else:
        movies = kodi_movies if kodi_movies is not None else KodiRPC.get_movies(limit=0)
        shows = kodi_shows if kodi_shows is not None else KodiRPC.get_tvshows(limit=0)
        m_by_id, m_by_ty = _index_kodi_library(movies)
        s_by_id, s_by_ty = _index_kodi_library(shows)

    matched_items: list[dict[str, Any]] = []
    missing_titles: list[str] = []
    seen_paths: set[str] = set()
    ep_cache: dict[int, list[dict[str, Any]]] = {}
    matched_titles = 0

    for t in trakt_items:
        ids = t.get("ids") or {}
        show_ids = t.get("show_ids") or {}
        title_raw = str(t.get("title") or "").strip()
        title_low = title_raw.lower()
        year = int(t.get("year") or 0)
        itype = str(t.get("type") or "movie").lower()
        is_show = itype == "show"
        is_ep = itype == "episode"

        id_map, ty_map = (s_by_id, s_by_ty) if (is_show or is_ep) else (m_by_id, m_by_ty)
        hit = None
        for id_src in (show_ids, ids) if is_ep else (ids,):
            for k in ("trakt", "imdb", "tmdb", "tvdb"):
                v = str(id_src.get(k) or "").strip()
                if v and f"{k}:{v}" in id_map:
                    hit = id_map[f"{k}:{v}"]
                    break
            if hit is not None:
                break
        if hit is None and title_low:
            nt = _norm_match_title(title_raw)
            hit = (
                ty_map.get((title_low, year))
                or (ty_map.get((nt, year)) if nt else None)
                or ty_map.get((title_low, 0))
                or (ty_map.get((nt, 0)) if nt else None)
            )
            if hit is None and ":" in title_low:
                show_part = _norm_match_title(title_low.split(":", 1)[0])
                if show_part and year > 0:
                    hit = ty_map.get((show_part, year))
                if hit is None and is_ep and show_part:
                    hit = ty_map.get((show_part, 0))
        if hit is None:
            if title_raw:
                se_sfx = f" S{int(t.get('season') or 0):02d}E{int(t.get('episode') or 0):02d}" if (is_ep and t.get("episode")) else ""
                miss_lbl = f"{title_raw}{se_sfx}" if se_sfx else (f"{title_raw} ({year})" if year else title_raw)
                if miss_lbl not in missing_titles:
                    missing_titles.append(miss_lbl)
            continue

        matched_titles += 1
        if is_show or is_ep:
            sid = int(hit.get("tvshowid") or 0)
            if sid not in ep_cache:
                ep_cache[sid] = (
                    fetch_episodes_fn(sid)
                    if fetch_episodes_fn
                    else KodiRPC.get_episodes(tvshowid=sid, limit=500)
                )
            eps = ep_cache[sid]
            if is_ep and (t.get("season") or t.get("episode")):
                want_s = int(t.get("season") or 0)
                want_e = int(t.get("episode") or 0)
                eps = [
                    ep for ep in eps
                    if (not want_s or int(ep.get("season") or 0) == want_s)
                    and (not want_e or int(ep.get("episode") or 0) == want_e)
                ]
                if not eps and title_raw:
                    matched_titles -= 1
                    missing_titles.append(f"{title_raw} S{want_s:02d}E{want_e:02d}")
                    continue
            for ep in eps:
                norm = normalize_kodi_item(ep, FLAG_EPISODE)
                if norm and norm["path"] not in seen_paths:
                    seen_paths.add(norm["path"])
                    matched_items.append(norm)
        else:
            norm = normalize_kodi_item(hit, FLAG_MOVIE)
            if norm and norm["path"] not in seen_paths:
                seen_paths.add(norm["path"])
                matched_items.append(norm)

    return matched_items, {"matched": matched_titles, "total": len(trakt_items), "missing": missing_titles}


_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "something", "some", "any",
    "watch", "good", "best", "great", "like", "want", "need", "find", "give", "show",
    "shows", "movie", "movies", "film", "films", "series", "night", "tonight", "today",
    "under", "over", "less", "more", "than", "min", "mins", "minutes", "hour", "hours",
    "unwatched", "new", "recent", "classic", "old", "only", "make", "channel",
})

_MOOD_GENRES: dict[str, tuple[str, ...]] = {
    "funny": ("comedy",), "laugh": ("comedy",), "hilarious": ("comedy",), "sitcom": ("comedy",),
    "scary": ("horror", "thriller"), "spooky": ("horror", "mystery"), "halloween": ("horror",),
    "creepy": ("horror", "thriller"), "slasher": ("horror",),
    "scifi": ("sci-fi", "science fiction"), "sci-fi": ("sci-fi", "science fiction"),
    "space": ("sci-fi",), "aliens": ("sci-fi",), "cyberpunk": ("sci-fi",), "futuristic": ("sci-fi",),
    "romcom": ("romance", "comedy"), "doc": ("documentary",), "docs": ("documentary",), "anime": ("anime", "animation"),
    "cozy": ("family", "comedy", "romance", "animation"), "feel-good": ("comedy", "family", "romance"),
    "kids": ("family", "animation"), "cartoon": ("animation", "family"), "animated": ("animation",),
    "dark": ("thriller", "crime", "noir", "horror"), "gritty": ("crime", "thriller", "drama"),
    "mind-bending": ("sci-fi", "mystery", "thriller"), "twist": ("mystery", "thriller"),
    "fast": ("action", "adventure"), "explosive": ("action",), "superhero": ("action", "adventure", "sci-fi"),
    "romantic": ("romance",), "date": ("romance", "comedy"),
    "christmas": ("family", "holiday"), "holiday": ("family", "holiday"),
    "true": ("documentary", "biography"), "history": ("history", "documentary"),
}


_SEED_PHRASE_RE = re.compile(r"(?:more\s+like|similar\s+to|shows?\s+like|movies?\s+like|like)\s+([a-z0-9][a-z0-9\s:'&-]{1,48})", re.IGNORECASE)


def _fetch_free_seed_context(seed_title: str) -> dict[str, Any]:
    """Resolve seed show genres, network, year & summary via free zero-key TVMaze API (cached)."""
    key = f"tvmaze_seed:{seed_title.lower().strip()}"
    now = time.time()
    cached = _MEM_CACHE.get(key)
    if cached and now - cached[0] < 3600:
        return dict(cached[1])
    info: dict[str, Any] = {}
    try:
        req = urllib.request.Request(
            f"https://api.tvmaze.com/singlesearch/shows?q={urllib.parse.quote(seed_title)}",
            headers={"User-Agent": "PseudoTV-Live/0.9", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(data, dict) and data.get("name"):
            prem = str(data.get("premiered") or "")
            net = ((data.get("network") or data.get("webChannel") or {}).get("name") or "").strip()
            info = {
                "title": str(data.get("name") or ""),
                "genres": [str(g).lower() for g in (data.get("genres") or []) if g],
                "studio": net.lower(),
                "year": int(prem[:4]) if prem[:4].isdigit() else 0,
                "imdb": str(((data.get("externals") or {}).get("imdb")) or "").strip(),
            }
    except Exception:
        info = {}
    _mem_cache_put(key, now, info)
    return info


def recommend_from_prompt(
    prompt: str,
    limit: int = 15,
    kodi_movies: list[dict[str, Any]] | None = None,
    kodi_shows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Zero-signup smart recommendations from local Kodi library + mood/decade/rating/duration heuristics."""
    from .intergration import generate_channel_locally

    q = (prompt or "").strip()
    low = q.lower()
    neg_terms: list[str] = []
    for nm in re.finditer(r"\b(?:no|without|not|exclude|except)\s+([a-z0-9-]+)", low):
        neg_terms.append(nm.group(1))
    pos_low = re.sub(r"\b(?:no|without|not|exclude|except)\s+[a-z0-9-]+\b", " ", low)

    movies = kodi_movies if kodi_movies is not None else KodiRPC.get_movies(limit=0)
    shows = kodi_shows if kodi_shows is not None else KodiRPC.get_tvshows(limit=0)

    # Mood, weekday & synonym genre expansion (from positive terms only)
    boost_genres: set[str] = set()
    if any(w in pos_low for w in ("friday", "tonight", "weekend")):
        boost_genres.update(("action", "sci-fi", "thriller", "comedy"))
    elif "sunday" in pos_low:
        boost_genres.update(("drama", "classic", "documentary"))
    elif "saturday" in pos_low:
        boost_genres.update(("animation", "family", "adventure", "comedy"))

    raw_words = re.findall(r"[a-z0-9-]+", pos_low)
    for w in raw_words:
        if w in _MOOD_GENRES:
            boost_genres.update(_MOOD_GENRES[w])

    unwatched_only = "unwatched" in pos_low
    max_mins = 0
    min_mins = 0
    m_dur = re.search(r"(?:under|less than|<)\s*(\d+)\s*(?:m|min|mins|minutes)?\b", pos_low)
    if m_dur:
        max_mins = int(m_dur.group(1))
    elif "short" in pos_low:
        max_mins = 100
    m_over = re.search(r"(?:over|more than|>)\s*(\d+)\s*(?:m|min|mins|minutes)?\b", pos_low)
    if m_over:
        min_mins = int(m_over.group(1))

    decade_range: tuple[int, int] | None = None
    rng_m = re.search(r"\b((?:19|20)\d{2})\s*(?:-|to)\s*((?:19|20)\d{2})\b", pos_low)
    after_m = re.search(r"\b(?:after|since|from)\s+((?:19|20)\d{2})\b", pos_low)
    before_m = re.search(r"\b(?:before|pre-?)\s*((?:19|20)\d{2})\b", pos_low)
    dec_m = re.search(r"\b(19|20)?([0-9]0)'?s\b", pos_low)
    yr_exact_m = re.search(r"\b((?:19|20)\d{2})\b", pos_low)
    if rng_m:
        decade_range = (int(rng_m.group(1)), int(rng_m.group(2)))
    elif after_m:
        decade_range = (int(after_m.group(1)), 2099)
    elif before_m:
        decade_range = (1900, int(before_m.group(1)))
    elif dec_m:
        prefix = dec_m.group(1)
        tens = int(dec_m.group(2))
        y0 = (int(prefix) * 100 + tens) if prefix else ((2000 + tens) if tens <= 20 else (1900 + tens))
        decade_range = (y0, y0 + 9)
    elif yr_exact_m:
        y_ex = int(yr_exact_m.group(1))
        decade_range = (y_ex, y_ex)
    elif any(w in pos_low for w in ("recent", "new", "modern")):
        decade_range = (2018, 2099)
    elif any(w in pos_low for w in ("classic", "retro", "old")):
        decade_range = (1900, 1995)

    min_rating = 0.0
    rat_m = re.search(r"(?:rated?|rating)\s*(?:over|above|>=?)?\s*(\d(?:\.\d)?)\+?|(\d(?:\.\d)?)\+", pos_low)
    if rat_m:
        min_rating = float(rat_m.group(1) or rat_m.group(2) or 0)
    elif any(w in pos_low for w in ("highly rated", "top rated", "acclaimed")):
        min_rating = 7.0

    min_res = ""
    if any(w in pos_low for w in ("4k", "uhd", "2160p")):
        min_res = "4k"
    elif any(w in pos_low for w in ("1080p", "full hd", "bluray")):
        min_res = "1080p"
    elif "720p" in pos_low:
        min_res = "720p"

    family_only = any(w in pos_low for w in ("family", "kids", "cartoon"))
    mature_disallow = {"r", "nc-17", "tv-ma"} if family_only else set()

    explicit_shows = any(w in pos_low for w in ("show", "shows", "series", "tv", "binge", "marathon", "sitcom"))
    explicit_movies = any(w in pos_low for w in ("movie", "movies", "film", "films"))
    wants_shows = explicit_shows or not explicit_movies
    wants_movies = explicit_movies or not explicit_shows

    scored: list[tuple[float, dict[str, Any]]] = []
    pool: list[tuple[str, dict[str, Any]]] = []
    if wants_movies:
        pool.extend(("movie", m) for m in movies)
    if wants_shows:
        pool.extend(("show", s) for s in shows)

    _filter_stop = _STOPWORDS | {
        "after", "before", "since", "rated", "rating", "highly", "top", "acclaimed",
        "4k", "uhd", "2160p", "1080p", "720p", "bluray", "full",
        "movies", "shows", "short", "over", "under", "more", "less", "than",
    }
    tokens = {
        t for t in raw_words
        if len(t) >= 3
        and t not in _filter_stop
        and not t.isdigit()
        and not re.fullmatch(r"(?:19|20)?\d0s", t)
    }
    has_structured_filter = bool(
        boost_genres or decade_range or min_rating > 0 or min_res or max_mins > 0 or min_mins > 0 or unwatched_only or family_only
    )

    # Free public similar-list / seed-title enrichment ("shows like X" / "similar to X")
    seed_m = _SEED_PHRASE_RE.search(q)
    seed_query = seed_m.group(1).strip(" .?!\"'") if seed_m else ""
    seed_genres: set[str] = set()
    seed_studio = ""
    seed_year = 0
    related_paths: set[str] = set()
    similar_lists: list[dict[str, Any]] = []

    if seed_query:
        sq_low = seed_query.lower()
        seed_hit = next(
            (it for _t, it in pool if sq_low in str(it.get("title") or "").lower()),
            None,
        )
        if seed_hit:
            seed_genres.update(str(g).lower() for g in (seed_hit.get("genre") or []) if g)
            seed_studio = " ".join(str(s).lower() for s in (seed_hit.get("studio") or []))
            seed_year = int(seed_hit.get("year") or 0)
            seed_imdb = str(((seed_hit.get("uniqueid") or {}).get("imdb")) or "").strip()
        else:
            tv_info = _fetch_free_seed_context(seed_query)
            seed_genres.update(tv_info.get("genres") or [])
            seed_studio = str(tv_info.get("studio") or "")
            seed_year = int(tv_info.get("year") or 0)
            seed_imdb = str(tv_info.get("imdb") or "")

        boost_genres.update(seed_genres)
        if get_trakt_client_id() and seed_imdb:
            rel_uri = f"trakt://related/{'show' if wants_shows else 'movie'}/{seed_imdb}"
            rel_raw = fetch_trakt_public_list(rel_uri)
            if rel_raw:
                rel_matched, _ = match_trakt_items_to_kodi(rel_raw, kodi_movies=movies, kodi_shows=shows)
                related_paths.update(it["path"] for it in rel_matched if it.get("path"))
                similar_lists.append({"source": "trakt", "name": f"Related to {seed_query.title()}", "path": rel_uri})

        try:
            from .mdblist import search_mdblist_lists

            for kw in ([seed_query] + list(seed_genres)[:2]):
                for ml in search_mdblist_lists(kw)[:2]:
                    if ml not in similar_lists:
                        similar_lists.append(ml)
                if len(similar_lists) >= 3:
                    break
        except Exception:
            pass

    for mtype, item in pool:
        if unwatched_only and int(item.get("playcount") or 0) > 0:
            continue
        mpaa = str(item.get("mpaa") or "").strip()
        if mature_disallow and mpaa.lower() in mature_disallow:
            continue
        dur_min = int(round(int(item.get("runtime") or item.get("duration") or 0) / 60.0))
        if max_mins > 0 and dur_min > max_mins:
            continue
        if min_mins > 0 and 0 < dur_min < min_mins:
            continue
        ep_count = int(item.get("episode") or 0)
        if dur_min == 0 and mtype == "show" and ep_count > 0:
            dur_min = ep_count * 42
        yr = int(item.get("year") or 0)
        if decade_range and (yr <= 0 or not (decade_range[0] <= yr <= decade_range[1])):
            continue
        rating_val = float(item.get("rating") or 0.0)
        if min_rating > 0 and rating_val < min_rating:
            continue
        if min_res:
            vstreams = ((item.get("streamdetails") or {}).get("video") or [])
            vh = max((int(v.get("height") or 0) for v in vstreams if isinstance(v, dict)), default=0)
            vw = max((int(v.get("width") or 0) for v in vstreams if isinstance(v, dict)), default=0)
            if min_res == "4k" and vw < 3800 and vh < 2000:
                continue
            if min_res == "1080p" and vh < 1000 and vw < 1900:
                continue
            if min_res == "720p" and vh < 700 and vw < 1200:
                continue

        sc = rating_val * 0.4
        genres = [str(g).lower() for g in (item.get("genre") or [])]
        title_l = str(item.get("title") or "").lower()
        plot_l = str(item.get("plot") or "").lower()
        studio_list = [str(s).lower() for s in (item.get("studio") or []) if s]
        studio_l = " ".join(studio_list)
        genre_str = " ".join(genres)

        if neg_terms and any(nt in genre_str or nt in title_l or nt in studio_l for nt in neg_terms):
            continue

        tok_hits = 0
        for tok in tokens:
            if tok in title_l:
                sc += 6.0
                tok_hits += 1
            elif tok in studio_list:
                sc += 6.5
                tok_hits += 1
            elif tok in genre_str:
                sc += 5.0
                tok_hits += 1
            elif tok in studio_l:
                sc += 3.5
                tok_hits += 1
            elif tok in plot_l:
                sc += 2.0
                tok_hits += 1

        if boost_genres and any(bg in g or g in bg for bg in boost_genres for g in genres):
            sc += 4.5
            tok_hits += 1
        if seed_studio and seed_studio in studio_l:
            sc += 3.0
            tok_hits += 1
        if seed_year and yr and abs(yr - seed_year) <= 8:
            sc += 2.0
        if item.get("file") in related_paths:
            sc += 10.0
            tok_hits += 1
        if tokens and tok_hits == 0 and not has_structured_filter:
            continue
        if int(item.get("playcount") or 0) == 0:
            sc += 0.5
        uids = item.get("uniqueid") or {}
        scored.append(
            (
                sc,
                {
                    "type": mtype,
                    "title": item.get("title", "Title"),
                    "year": yr,
                    "genres": item.get("genre") or [],
                    "mpaa": mpaa,
                    "episodes": ep_count,
                    "duration_min": dur_min,
                    "rating": round(float(item.get("rating") or 0), 1),
                    "imdb": str(uids.get("imdb") or ""),
                    "tmdb": str(uids.get("tmdb") or ""),
                    "path": item.get("file", ""),
                },
            )
        )

    scored.sort(key=lambda x: x[0], reverse=True)
    picks = [x[1] for x in scored[:limit]]
    channel_spec = generate_channel_locally(q or "Friday Night Picks")
    rules = channel_spec.setdefault("rules", {})
    if decade_range:
        rules.setdefault("year_min", decade_range[0])
        if decade_range[1] < 2099:
            rules.setdefault("year_max", decade_range[1])
    if family_only:
        rules.setdefault("rating_max", "PG-13")
    if max_mins > 0:
        rules.setdefault("max_duration", max_mins * 60)
    if unwatched_only:
        rules.setdefault("exclude_watched", True)
    if min_rating > 0:
        rules.setdefault("rating_min", min_rating)
    if min_res:
        rules.setdefault("min_resolution", min_res)
    if neg_terms:
        rules.setdefault("exclude_genres", [nt.title() for nt in neg_terms])
    if similar_lists:
        rules.setdefault("include_genres", [g.title() for g in sorted(seed_genres)[:2]]) if seed_genres else None
    return {
        "prompt": q or f"{datetime.date.today().strftime('%A')} Picks",
        "picks": picks,
        "total_matched": len(scored),
        "total_duration_min": sum(int(p.get("duration_min") or 0) for p in picks),
        "similar_lists": similar_lists[:4],
        "suggested_channel": channel_spec,
    }
