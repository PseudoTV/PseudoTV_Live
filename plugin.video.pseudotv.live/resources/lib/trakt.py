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

from .constants import FLAG_EPISODE, FLAG_MOVIE, SRC_PREDEFINED, SRC_TRAKT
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


def _index_kodi_library(
    items: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, int], dict[str, Any]]]:
    by_id: dict[str, dict[str, Any]] = {}
    by_ty: dict[tuple[str, int], dict[str, Any]] = {}
    for it in items:
        uids = it.get("uniqueid") or {}
        for k in ("imdb", "tmdb", "tvdb"):
            val = str(uids.get(k) or "").strip()
            if val:
                by_id[f"{k}:{val}"] = it
        title = str(it.get("title") or "").strip().lower()
        year = int(it.get("year") or 0)
        if title:
            by_ty[(title, year)] = it
            by_ty.setdefault((title, 0), it)
    return by_id, by_ty


def match_trakt_items_to_kodi(
    trakt_items: list[dict[str, Any]],
    kodi_movies: list[dict[str, Any]] | None = None,
    kodi_shows: list[dict[str, Any]] | None = None,
    fetch_episodes_fn: Any = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Cross-match Trakt items to playable Kodi library items via imdb/tmdb/tvdb/title+year."""
    from .sources import normalize_kodi_item

    if not trakt_items:
        return [], {"matched": 0, "total": 0}

    movies = kodi_movies if kodi_movies is not None else KodiRPC.get_movies(limit=1000)
    shows = kodi_shows if kodi_shows is not None else KodiRPC.get_tvshows(limit=500)
    m_by_id, m_by_ty = _index_kodi_library(movies)
    s_by_id, s_by_ty = _index_kodi_library(shows)

    matched_items: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    matched_titles = 0

    for t in trakt_items:
        ids = t.get("ids") or {}
        title_low = str(t.get("title") or "").strip().lower()
        year = int(t.get("year") or 0)
        is_show = t.get("type") == "show"

        id_map, ty_map = (s_by_id, s_by_ty) if is_show else (m_by_id, m_by_ty)
        hit = None
        for k in ("imdb", "tmdb", "tvdb"):
            v = str(ids.get(k) or "").strip()
            if v and f"{k}:{v}" in id_map:
                hit = id_map[f"{k}:{v}"]
                break
        if hit is None and title_low:
            hit = ty_map.get((title_low, year)) or ty_map.get((title_low, 0))
        if hit is None:
            continue

        matched_titles += 1
        if is_show:
            sid = int(hit.get("tvshowid") or 0)
            eps = (
                fetch_episodes_fn(sid)
                if fetch_episodes_fn
                else KodiRPC.get_episodes(tvshowid=sid, limit=60)
            )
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

    return matched_items, {"matched": matched_titles, "total": len(trakt_items)}


def recommend_from_prompt(
    prompt: str,
    limit: int = 15,
    kodi_movies: list[dict[str, Any]] | None = None,
    kodi_shows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Zero-signup smart recommendations from local Kodi library + weekday/mood heuristics."""
    from .intergration import generate_channel_locally

    q = (prompt or "").strip()
    low = q.lower()
    movies = kodi_movies if kodi_movies is not None else KodiRPC.get_movies(limit=500)
    shows = kodi_shows if kodi_shows is not None else KodiRPC.get_tvshows(limit=300)

    # Infer weekday theme boost if day name mentioned or "tonight"
    weekday_genres: set[str] = set()
    if any(w in low for w in ("friday", "tonight", "weekend")):
        weekday_genres.update(("action", "sci-fi", "thriller", "comedy"))
    elif "sunday" in low:
        weekday_genres.update(("drama", "classic", "documentary"))
    elif "saturday" in low:
        weekday_genres.update(("animation", "family", "adventure", "comedy"))

    unwatched_only = "unwatched" in low
    max_mins = 0
    m_dur = re.search(r"under\s+(\d+)\s*m", low)
    if m_dur:
        max_mins = int(m_dur.group(1))

    decade_range: tuple[int, int] | None = None
    dec_m = re.search(r"\b(19)?([5-9]0)s\b", low)
    if dec_m:
        y0 = 1900 + int(dec_m.group(2))
        decade_range = (y0, y0 + 9)
    elif "2000s" in low:
        decade_range = (2000, 2009)

    wants_shows = any(w in low for w in ("show", "shows", "series", "tv", "binge", "marathon"))
    wants_movies = any(w in low for w in ("movie", "movies", "film", "films")) or not wants_shows

    scored: list[tuple[float, dict[str, Any]]] = []
    pool: list[tuple[str, dict[str, Any]]] = []
    if wants_movies:
        pool.extend(("movie", m) for m in movies)
    if wants_shows:
        pool.extend(("show", s) for s in shows)

    tokens = {t for t in re.findall(r"[a-z0-9-]+", low) if len(t) >= 3}
    for mtype, item in pool:
        if unwatched_only and int(item.get("playcount") or 0) > 0:
            continue
        dur_min = int(round(int(item.get("runtime") or item.get("duration") or 0) / 60.0))
        if max_mins > 0 and dur_min > max_mins:
            continue
        yr = int(item.get("year") or 0)
        if decade_range and not (decade_range[0] <= yr <= decade_range[1]):
            continue

        sc = float(item.get("rating") or 0.0) * 0.5
        genres = [str(g).lower() for g in (item.get("genre") or [])]
        hay = " ".join(
            [
                str(item.get("title") or ""),
                str(item.get("plot") or ""),
                " ".join(genres),
                " ".join(str(s) for s in (item.get("studio") or [])),
            ]
        ).lower()
        for tok in tokens:
            if tok in hay:
                sc += 3.0
        if any(g in weekday_genres for g in genres):
            sc += 1.5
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
                    "mpaa": item.get("mpaa", ""),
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
    return {
        "prompt": q or f"{datetime.date.today().strftime('%A')} Picks",
        "picks": picks,
        "suggested_channel": channel_spec,
    }
