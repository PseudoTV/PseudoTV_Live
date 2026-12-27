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

"""Public MDBList JSON list resolver & normalizer for PseudoTV Live."""

from __future__ import annotations

import json
import re
import time
import urllib.request
from typing import Any
from urllib.parse import quote, urlparse

from .kodi_compat import get_setting, log

_MEM_CACHE: dict[str, tuple[float, Any]] = {}
_MEM_CACHE_MAX = 64


def _mem_cache_put(key: str, ts: float, data: Any) -> None:
    _MEM_CACHE[key] = (ts, data)
    if len(_MEM_CACHE) > _MEM_CACHE_MAX:
        oldest = min(_MEM_CACHE.items(), key=lambda kv: kv[1][0])[0]
        _MEM_CACHE.pop(oldest, None)


def get_mdblist_api_key() -> str:
    return (get_setting("MDBList_APIKEY", "") or "").strip()


def is_mdblist_path(source_path: str) -> bool:
    p = (source_path or "").strip().lower()
    return p.startswith(("mdblist://", "https://mdblist.com/", "http://mdblist.com/"))


def parse_mdblist_url(source_path: str, api_key: str = "") -> str:
    """Convert mdblist:// or https://mdblist.com/lists/<user>/<slug> into its JSON/API URL."""
    p = (source_path or "").strip()
    if not p:
        return ""
    key = (api_key or "").strip()
    if p.startswith("mdblist://"):
        tail = p[len("mdblist://") :].strip("/")
        if tail.startswith("lists/"):
            tail = tail[len("lists/") :]
        parts = [seg for seg in tail.split("/") if seg]
        if len(parts) >= 2 and parts[0] == "list" and parts[1].isdigit() and key:
            return f"https://api.mdblist.com/lists/{parts[1]}/items?apikey={key}"
        if len(parts) >= 2:
            return f"https://mdblist.com/lists/{parts[0]}/{parts[1]}/json"
        return ""
    if "mdblist.com/" in p.lower():
        parsed = urlparse(p)
        parts = [seg for seg in parsed.path.split("/") if seg]
        if len(parts) >= 3 and parts[0] == "lists":
            return f"https://mdblist.com/lists/{parts[1]}/{parts[2]}/json"
    return ""


def _normalize_mdblist_entry(raw: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    title = str(raw.get("title") or raw.get("name") or "").strip()
    if not title:
        return None
    mtype_raw = str(raw.get("mediatype") or raw.get("type") or "").strip().lower()
    is_ep = mtype_raw == "episode"
    is_show = mtype_raw in ("show", "shows", "tv", "series") or (not mtype_raw and bool(raw.get("tvdb_id")))
    ids = {
        "imdb": str(raw.get("imdb_id") or raw.get("imdb") or "").strip(),
        "tmdb": str(raw.get("tmdb_id") or raw.get("tmdb") or raw.get("id") or "").strip(),
        "tvdb": str(raw.get("tvdb_id") or raw.get("tvdb") or "").strip(),
    }
    return {
        "type": "episode" if is_ep else ("show" if is_show else "movie"),
        "title": str(raw.get("show_title") or title) if is_ep else title,
        "season": int(raw.get("season") or 0) if is_ep else 0,
        "episode": int(raw.get("episode") or 0) if is_ep else 0,
        "year": int(raw.get("release_year") or raw.get("year") or 0),
        "ids": {k: v for k, v in ids.items() if v},
        "overview": str(raw.get("overview") or ""),
        "tagline": "",
        "rating": float(raw.get("score") or raw.get("rating") or 0),
        "runtime": int(raw.get("runtime") or 0),
        "certification": str(raw.get("certification") or ""),
        "genres": list(raw.get("genres") or []),
    }


def fetch_mdblist_public_list(source_path: str, db: Any = None, api_key: str = "") -> list[dict[str, Any]]:
    """Fetch and normalize a public MDBList (/json, no key) or private/user list when MDBList_APIKEY is set."""
    key = (api_key or get_mdblist_api_key()).strip()
    url = parse_mdblist_url(source_path, api_key=key)
    if not url:
        return []
    now = time.time()
    cached = _MEM_CACHE.get(url)
    if cached and now - cached[0] < 1800:
        raw = cached[1]
    else:
        raw = None
        if db is not None:
            try:
                db_hit = db.get_kv(f"mdblist:{url}")
                if isinstance(db_hit, dict) and now - float(db_hit.get("ts", 0)) < 1800:
                    raw = db_hit.get("data")
                    _mem_cache_put(url, float(db_hit.get("ts", now)), raw)
            except Exception:
                pass
        if raw is None:
            urls_to_try = [url]
            if key and url.startswith("https://mdblist.com/lists/") and url.endswith("/json"):
                parts = url[len("https://mdblist.com/lists/") : -len("/json")].split("/")
                if len(parts) == 2:
                    urls_to_try.append(f"https://api.mdblist.com/lists/{parts[0]}/{parts[1]}/items?apikey={key}")
            for candidate in urls_to_try:
                req = urllib.request.Request(
                    candidate,
                    headers={"User-Agent": "PseudoTV-Live/0.9", "Accept": "application/json"},
                )
                try:
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        raw = json.loads(resp.read().decode("utf-8", errors="replace"))
                    _mem_cache_put(url, now, raw)
                    if db is not None:
                        try:
                            db.set_kv(f"mdblist:{url}", {"ts": now, "data": raw})
                        except Exception:
                            pass
                    break
                except Exception as exc:
                    log(f"MDBList GET {candidate.split('?')[0]} error: {exc}", 1)
            if raw is None:
                return []

    rows: list[dict[str, Any]] = []
    if isinstance(raw, list):
        rows = raw
    elif isinstance(raw, dict):
        if isinstance(raw.get("items"), list):
            rows = raw["items"]
        else:
            for k in ("movies", "shows"):
                if isinstance(raw.get(k), list):
                    for r in raw[k]:
                        if isinstance(r, dict) and "mediatype" not in r:
                            r = {**r, "mediatype": "show" if k == "shows" else "movie"}
                        rows.append(r)
    out: list[dict[str, Any]] = []
    for entry in rows:
        norm = _normalize_mdblist_entry(entry)
        if norm:
            out.append(norm)
    return out


_RATE_LIMITED_UNTIL: float = 0.0


def _mdblist_api_get(url: str) -> Any:
    global _RATE_LIMITED_UNTIL
    now = time.time()
    cached = _MEM_CACHE.get(url)
    if now < _RATE_LIMITED_UNTIL:
        return cached[1] if cached else None
    if cached and now - cached[0] < 900:
        return cached[1]
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "PseudoTV-Live/0.9", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        _mem_cache_put(url, now, data)
        return data
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                wait_sec = max(60, min(900, int(retry_after))) if retry_after else 120
            except (TypeError, ValueError):
                wait_sec = 120
            _RATE_LIMITED_UNTIL = now + wait_sec
            log(f"MDBList API rate-limited (429); backing off for {wait_sec}s", 1)
            return cached[1] if cached else None
        log(f"MDBList API GET {url.split('?')[0]} error: {exc}", 1)
        return None
    except Exception as exc:
        log(f"MDBList API GET {url.split('?')[0]} error: {exc}", 1)
        return None


def _normalize_mdblist_meta(row: dict[str, Any], default_user: str = "mdblist") -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    name = str(row.get("name") or "").strip()
    if not name:
        return None
    user = str(row.get("user_name") or row.get("user") or default_user).strip()
    slug = str(row.get("slug") or "").strip()
    lid = row.get("id")
    if user and slug:
        path = f"mdblist://lists/{user}/{slug}"
    elif lid:
        path = f"mdblist://list/{lid}"
    else:
        return None
    return {
        "source": "mdblist",
        "name": name,
        "user": user,
        "slug": slug,
        "item_count": int(row.get("items") or row.get("item_count") or 0),
        "likes": int(row.get("likes") or 0),
        "path": path,
    }


_PUBLIC_TOPLISTS_URL = "https://mdblist.com/toplists/"
_TOPLIST_LINK_RE = re.compile(r"/lists/([a-zA-Z0-9_-]+)/([a-zA-Z0-9_-]+)")


def _fetch_public_toplists() -> list[dict[str, Any]]:
    """Fetch public MDBList top lists from mdblist.com/toplists/ with zero API key."""
    now = time.time()
    cached = _MEM_CACHE.get(_PUBLIC_TOPLISTS_URL)
    if cached and now - cached[0] < 1800:
        return list(cached[1])
    req = urllib.request.Request(
        _PUBLIC_TOPLISTS_URL,
        headers={"User-Agent": "PseudoTV-Live/0.9"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        log(f"MDBList toplists fetch error: {exc}", 1)
        return []
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for user, slug in _TOPLIST_LINK_RE.findall(html):
        if (user, slug) in seen or slug in ("json", "create", "user"):
            continue
        seen.add((user, slug))
        out.append(
            {
                "source": "mdblist",
                "name": slug.replace("-", " ").title(),
                "user": user,
                "slug": slug,
                "item_count": 0,
                "likes": 0,
                "path": f"mdblist://lists/{user}/{slug}",
            }
        )
        if len(out) >= 25:
            break
    if out:
        _mem_cache_put(_PUBLIC_TOPLISTS_URL, now, out)
    return out


def fetch_mdblist_trending_lists(api_key: str = "") -> list[dict[str, Any]]:
    """Fetch top/trending MDBList lists (uses API key if set, else public mdblist.com/toplists/)."""
    key = (api_key or get_mdblist_api_key()).strip()
    if key:
        raw = _mdblist_api_get(f"https://api.mdblist.com/lists/top?apikey={quote(key)}")
        if isinstance(raw, list) and raw:
            out = [n for n in (_normalize_mdblist_meta(r) for r in raw[:20]) if n]
            if out:
                return out
    return _fetch_public_toplists()


def search_mdblist_lists(query: str = "", api_key: str = "") -> list[dict[str, Any]]:
    """Search MDBList lists (API search if key set, else filter public toplists)."""
    q = (query or "").strip()
    if not q:
        return fetch_mdblist_trending_lists(api_key=api_key)
    key = (api_key or get_mdblist_api_key()).strip()
    if key:
        raw = _mdblist_api_get(f"https://api.mdblist.com/lists/search?s={quote(q)}&apikey={quote(key)}")
        if isinstance(raw, list) and raw:
            out = [n for n in (_normalize_mdblist_meta(r) for r in raw[:20]) if n]
            if out:
                return out
    q_low = q.lower()
    return [lst for lst in _fetch_public_toplists() if q_low in lst["name"].lower() or q_low in lst["user"].lower()]


def fetch_mdblist_user_lists(api_key: str = "") -> list[dict[str, Any]]:
    """Fetch the authenticated user's MDBList lists via MDBList_APIKEY."""
    key = (api_key or get_mdblist_api_key()).strip()
    if not key:
        return []
    raw = _mdblist_api_get(f"https://api.mdblist.com/lists/user/?apikey={quote(key)}")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for row in raw:
        norm = _normalize_mdblist_meta(row, default_user="me")
        if norm:
            out.append(norm)
    return out


def fetch_mdblist_public_preset(preset: str, api_key: str = "") -> list[dict[str, Any]]:
    """Return top/matching MDBList lists for a preset ('trending/movies', 'popular/shows', etc.)."""
    key = (api_key or get_mdblist_api_key()).strip()
    kind = (preset or "").strip().lower()
    is_tv = "show" in kind or "tv" in kind
    if key:
        q = ("popular tv" if "popular" in kind else "trending tv") if is_tv else ("popular movies" if "popular" in kind else "trending movies")
        hits = search_mdblist_lists(q, api_key=key)
        if hits:
            return hits
    top = _fetch_public_toplists()
    if is_tv:
        filtered = [l for l in top if any(w in l["slug"].lower() for w in ("show", "tv", "series"))]
    else:
        filtered = [l for l in top if any(w in l["slug"].lower() for w in ("movie", "film"))]
    return filtered or top
