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

"""OpenRouter AI integration: natural-language Channel Builder & optional Artwork Fallback."""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
import urllib.request
from typing import Any

if not __package__:
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from resources.lib.kodi_compat import (
        IN_KODI,
        get_addon_data_dir,
        get_setting,
        get_setting_bool,
        log,
        notify,
        set_setting,
    )
else:
    from .kodi_compat import (
        IN_KODI,
        get_addon_data_dir,
        get_setting,
        get_setting_bool,
        log,
        notify,
        set_setting,
    )

try:
    import xbmcgui
except ImportError:
    xbmcgui = None

_OPENROUTER_API = "https://openrouter.ai/api/v1"
_DEFAULT_CTX_MODEL = "openrouter/free"
_DEFAULT_IMG_MODEL = "google/gemini-2.5-flash-image-preview"

_ART_SPECS = {
    "clearlogo": "centered, uncluttered TV channel emblem with bold readable lettering on a solid dark background",
    "fanart": "widescreen 16:9 atmospheric television background artwork without text",
    "poster": "portrait 2:3 television channel poster with bold title",
    "landscape": "widescreen 16:9 channel banner artwork",
}


def is_ai_enabled() -> bool:
    return get_setting_bool("Allow_Artificial_Intelligence", False) and bool(
        (get_setting("Open_Router_APIKEY", "") or "").strip()
    )


def is_ai_artwork_enabled() -> bool:
    return is_ai_enabled() and get_setting_bool("Enable_Generative_Artwork", False)


def _or_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/PseudoTV/PseudoTV_Live",
        "X-Title": "PseudoTV Live",
    }


def _or_request(path: str, payload: dict[str, Any] | None = None, timeout: float = 20.0) -> dict[str, Any]:
    api_key = (get_setting("Open_Router_APIKEY", "") or "").strip()
    url = f"{_OPENROUTER_API}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = _or_headers(api_key) if api_key else {"Content-Type": "application/json"}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_openrouter_models(kind: str = "context") -> list[dict[str, Any]]:
    """Fetch available text or image models from OpenRouter."""
    data = _or_request("/models", payload=None, timeout=10.0)
    models = data.get("data") or []
    out: list[dict[str, Any]] = []
    for m in models:
        mid = str(m.get("id") or "")
        if not mid:
            continue
        arch = m.get("architecture") or {}
        out_mods = [str(x).lower() for x in (arch.get("output_modalities") or [])]
        is_img = "image" in out_mods or "image" in mid.lower() or "flux" in mid.lower()
        if kind == "image" and not is_img:
            continue
        if kind != "image" and out_mods and "text" not in out_mods:
            continue
        pricing = m.get("pricing") or {}
        prompt_cost = str(pricing.get("prompt") or "0")
        is_free = mid.endswith(":free") or prompt_cost in ("0", "0.0")
        out.append(
            {
                "id": mid,
                "name": str(m.get("name") or mid),
                "context_length": int(m.get("context_length") or 0),
                "free": is_free,
            }
        )
    out.sort(key=lambda x: (0 if x["free"] else 1, x["name"].lower()))
    return out


def pick_model_dialog(kind: str = "context") -> str:
    """Interactive Kodi selector for OpenRouter text/image models."""
    if not (IN_KODI and xbmcgui is not None):
        return ""
    try:
        models = fetch_openrouter_models(kind=kind)
    except Exception as exc:
        notify("PseudoTV Live", f"OpenRouter model fetch failed: {exc}")
        return ""
    if not models:
        notify("PseudoTV Live", "No matching OpenRouter models found")
        return ""
    items = []
    for m in models[:100]:
        tag = "Free" if m["free"] else "Paid"
        ctx = f"{m['context_length']:,} ctx" if m["context_length"] else "Image/Gen"
        items.append(xbmcgui.ListItem(label=m["name"], label2=f"{m['id']}\n{tag} · {ctx}"))
    title = "Select AI Channel Model" if kind == "context" else "Select AI Artwork Model"
    idx = xbmcgui.Dialog().select(title, items, useDetails=True)
    if idx < 0:
        return ""
    chosen = models[idx]["id"]
    setting_key = "Generative_Contextual_Model" if kind == "context" else "Generative_Image_Model"
    set_setting(setting_key, chosen)
    notify("PseudoTV Live", f"Saved {chosen}")
    return chosen


def parse_ai_channel_json(raw_text: str, fallback_name: str = "AI Channel") -> dict[str, Any] | None:
    """Extract and normalize a channel JSON specification from LLM output."""
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"(\{.*\})", cleaned, re.DOTALL)
        if brace:
            cleaned = brace.group(1)
    try:
        spec = json.loads(cleaned)
    except (ValueError, TypeError):
        return None
    if not isinstance(spec, dict):
        return None

    paths = [str(p).strip() for p in (spec.get("source_paths") or []) if str(p).strip()]
    if not paths:
        paths = ["videodb://movies/titles/", "videodb://tvshows/titles/"]
    groups = [str(g).strip() for g in (spec.get("groups") or []) if str(g).strip()] or ["AI Curated"]
    rules = dict(spec.get("rules") or {})
    raw_items = spec.get("items") or []
    items: list[dict[str, Any]] = []
    if isinstance(raw_items, list):
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            ids = it.get("ids") if isinstance(it.get("ids"), dict) else {}
            items.append(
                {
                    "type": str(it.get("type") or "movie").strip().lower(),
                    "title": str(it.get("title") or "").strip(),
                    "year": int(it.get("year") or 0) if str(it.get("year") or "").isdigit() else 0,
                    "season": int(it.get("season") or 0) if str(it.get("season") or "").isdigit() else 0,
                    "episode": int(it.get("episode") or 0) if str(it.get("episode") or "").isdigit() else 0,
                    "ids": {k: str(ids.get(k) or it.get(k) or "").strip() for k in ("imdb", "tmdb", "tvdb", "trakt") if str(ids.get(k) or it.get(k) or "").strip()},
                }
            )
    out: dict[str, Any] = {
        "name": str(spec.get("name") or fallback_name).strip()[:48],
        "groups": groups[:3],
        "source_type": str(spec.get("source_type") or "library").strip(),
        "source_paths": paths[:4],
        "rules": rules,
        "filler_mode": str(spec.get("filler_mode") or "").strip(),
    }
    if items:
        out["items"] = items
    return out


_GENRE_HINTS = {
    "sci-fi": "Sci-Fi", "scifi": "Sci-Fi", "science fiction": "Sci-Fi", "space": "Sci-Fi",
    "horror": "Horror", "scary": "Horror", "spooky": "Horror", "creepy": "Horror", "slasher": "Horror",
    "comedy": "Comedy", "funny": "Comedy", "hilarious": "Comedy", "sitcom": "Comedy", "romcom": "Comedy",
    "action": "Action", "superhero": "Action", "adventure": "Adventure",
    "drama": "Drama", "mystery": "Mystery", "thriller": "Thriller", "dark": "Thriller", "gritty": "Crime",
    "animation": "Animation", "cartoon": "Animation", "cartoons": "Animation", "anime": "Animation",
    "documentary": "Documentary", "doc": "Documentary", "docs": "Documentary",
    "family": "Family", "kids": "Family", "cozy": "Family", "feel-good": "Comedy",
    "fantasy": "Fantasy", "western": "Western", "crime": "Crime",
    "romance": "Romance", "romantic": "Romance", "holiday": "Holiday", "christmas": "Holiday", "halloween": "Horror",
}


_PROMPT_STOPWORDS = {
    "in", "on", "with", "and", "or", "the", "a", "an", "for", "to", "of", "from", "by", "all",
    "about", "featuring", "based", "around", "into", "that", "this", "which", "what", "who",
    "where", "when", "why", "how", "are", "is", "was", "were", "be", "have", "has", "do", "does",
    "can", "could", "would", "should", "me", "my", "you", "your", "some", "any", "something",
    "like", "similar", "more", "suggest", "recommend", "recommendations", "find", "give",
    "chronological", "chronologically", "order", "episode", "episodes", "random", "shuffle",
    "marathon", "unwatched", "recent", "new", "latest", "tv", "show", "shows", "series",
    "movie", "movies", "film", "films", "cinema", "music", "radio", "songs", "audio",
    "after", "before", "pm", "am", "late", "night", "tonight", "today", "weekend",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "mature", "kids", "family", "pg", "fast", "explosive", "mind-bending",
    "crt", "retro", "scanlines", "mst3k", "bumper", "rating", "commercial", "trailer",
    "channel", "channels", "stream", "play", "watch", "only", "just", "best", "good", "great",
    "saga", "universe", "collection", "franchise", "everything", "stuff", "content", "top", "classic", "classics", "favorites", "favorite",
}


def _extract_subject_keywords(prompt_txt: str) -> str:
    """Extract franchise/show/topic keywords from a prompt after stripping modifiers & genres."""
    cleaned = re.sub(r"\b(?:19|20)?[0-9]0'?s\b", " ", prompt_txt, flags=re.IGNORECASE)
    for kw in sorted(_GENRE_HINTS.keys(), key=len, reverse=True):
        cleaned = re.sub(r"\b" + re.escape(kw) + r"\b", " ", cleaned, flags=re.IGNORECASE)
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9'&-]*", cleaned)
    kept = [t for t in tokens if t.lower() not in _PROMPT_STOPWORDS and not t.isdigit()]
    return " ".join(kept[:4]).strip()


def generate_channel_locally(description: str) -> dict[str, Any] | None:
    """Zero-key local smart prompt builder turning plain English into a valid ChannelConfig spec."""
    prompt_txt = (description or "").strip()
    if not prompt_txt:
        return None
    low = prompt_txt.lower()

    if __package__:
        from .xsp import build_xsp_url
    else:
        from resources.lib.xsp import build_xsp_url

    excluded_genres: list[str] = []
    for neg_m in re.finditer(r"\b(?:no|without|except|exclude|not)\s+([a-z][a-z\- ]{2,20})\b", low):
        frag = neg_m.group(1).strip()
        for kw, gname in _GENRE_HINTS.items():
            if kw in frag and gname not in excluded_genres:
                excluded_genres.append(gname)

    matched_genres: list[str] = []
    for kw, gname in _GENRE_HINTS.items():
        if kw in low and gname not in matched_genres and gname not in excluded_genres:
            matched_genres.append(gname)

    is_radio = any(w in low for w in ("music", "radio", "songs", "audio"))
    is_movies = any(w in low for w in ("movie", "movies", "film", "films", "cinema"))
    is_tv = any(w in low for w in ("tv", "show", "shows", "series", "episode", "episodes", "sitcom", "cartoon", "chronological"))
    subject = _extract_subject_keywords(prompt_txt)

    and_rules: list[dict[str, Any]] = []
    if matched_genres:
        and_rules.append({"field": "genre", "operator": "contains", "value": matched_genres[:2]})

    decade_m = re.search(r"\b(19|20)?([0-9]0)'?s\b", low)
    yr_start = 0
    yr_end = 0
    if decade_m:
        prefix = decade_m.group(1)
        tens = int(decade_m.group(2))
        yr_start = (int(prefix) * 100 + tens) if prefix else ((2000 + tens) if tens <= 20 else (1900 + tens))
        yr_end = yr_start + 9
        and_rules.append({"field": "year", "operator": "greaterthan", "value": [str(yr_start - 1)]})
        and_rules.append({"field": "year", "operator": "lessthan", "value": [str(yr_end + 1)]})

    rules: dict[str, Any] = {}
    if matched_genres:
        rules["include_genres"] = matched_genres[:2]
    if excluded_genres:
        rules["exclude_genres"] = excluded_genres[:3]
    if yr_start and yr_end:
        rules["year_min"] = yr_start
        rules["year_max"] = yr_end
    if "marathon" in low:
        rules["order"] = "series_marathon"
    elif "unwatched" in low:
        rules["order"] = "unwatched_first"
    elif any(w in low for w in ("recent", "newest", "latest")):
        rules["order"] = "recent_first"
    elif any(w in low for w in ("short", "quick")):
        rules["order"] = "duration"
    elif any(w in low for w in ("oldest", "chronological", "episode")):
        rules["order"] = "year" if (is_movies and not is_tv) else "episode"
        if not is_movies:
            rules["exclude_specials"] = True
    elif any(w in low for w in ("shuffle", "random")):
        rules["order"] = "random"
    else:
        rules["order"] = "random" if (is_movies and not is_tv) else "interleave"

    # Time slots & days of week
    after_m = re.search(r"\bafter\s+(\d{1,2})\s*(am|pm)?\b", low)
    if after_m:
        hr = int(after_m.group(1))
        ampm = (after_m.group(2) or "").lower()
        if ampm == "pm" and hr < 12:
            hr += 12
        elif not ampm and 5 <= hr <= 11:
            hr += 12
        end_hr = (hr + 5) % 24
        rules["active_hours"] = f"{hr:02d}:00-{end_hr:02d}:00"
        if hr >= 20 or hr < 4:
            rules["daypart"] = "night_mature"
    elif any(w in low for w in ("midnight", "late night")):
        rules["active_hours"] = "23:00-04:00"
        rules["daypart"] = "night_mature"
    elif any(w in low for w in ("morning", "mornings")):
        rules["active_hours"] = "06:00-11:00"
    elif any(w in low for w in ("afternoon", "daytime")):
        rules["active_hours"] = "11:00-17:00"
    elif any(w in low for w in ("prime time", "primetime", "evening")):
        rules["active_hours"] = "19:00-23:00"
    elif any(w in low for w in ("night", "mature")):
        rules["daypart"] = "night_mature"

    if any(w in low for w in ("weekend", "weekends")):
        rules["days_of_week"] = "sat,sun"
    elif any(w in low for w in ("weekday", "weekdays")):
        rules["days_of_week"] = "mon,tue,wed,thu,fri"
    else:
        day_hits = [d[:3] for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday") if d in low]
        if day_hits:
            rules["days_of_week"] = ",".join(day_hits)

    if any(w in low for w in ("30 min", "30-min", "half hour")):
        rules["grid_align_min"] = 30
    elif any(w in low for w in ("60 min", "60-min", "hourly")):
        rules["grid_align_min"] = 60

    # Rating caps
    rm = re.search(r"\b(tv-y7|tv-pg|tv-14|tv-ma|tv-g|pg-13|pg|g)\b", low)
    if rm:
        rules["rating_max"] = rm.group(1).upper()
    elif any(w in low for w in ("kids", "family")):
        rules["rating_max"] = "TV-PG" if (is_tv and not is_movies) else "PG"
        rules.setdefault("daypart", "day_family")

    if "mst3k" in low:
        rules["vignette"] = "mst3k"
        rules["mst3k"] = True
    elif any(w in low for w in ("crt", "retro", "scanlines")):
        rules["vignette"] = "scanlines"

    if "no filler" in low or "without filler" in low:
        filler_mode = ""
    else:
        f_map = (("bumper", "bumper"), ("rating", "rating"), ("codec", "codec"), ("commercial", "commercial"), ("advert", "commercial"), ("ads", "commercial"), ("trailer", "trailer"))
        fillers = list(dict.fromkeys(val for kw, val in f_map if re.search(rf"\b{kw}s?\b", low)))
        filler_mode = ",".join(fillers)

    paths: list[str] = []
    groups: list[str] = []
    if is_radio:
        s_rules = list(and_rules)
        if subject:
            s_rules.append({"field": "title", "operator": "contains", "value": [subject]})
        paths.append(build_xsp_url("musicdb://songs/", "songs", and_rules=s_rules or None, order_method="random"))
        groups.append("Music")
    else:
        if is_movies or not is_tv:
            m_rules = list(and_rules)
            if subject:
                m_rules.append({"field": "title", "operator": "contains", "value": [subject]})
            paths.append(build_xsp_url("videodb://movies/titles/", "movies", and_rules=m_rules or None, order_method="random"))
            groups.append("Movies")
        if is_tv or not is_movies:
            tv_rules = list(and_rules)
            if subject:
                tv_rules.append({"field": "tvshow", "operator": "contains", "value": [subject]})
            paths.append(build_xsp_url("videodb://tvshows/titles/-1/-1/", "episodes", and_rules=tv_rules or None, order_method="episode"))
            groups.append("TV Shows")

    return {
        "name": prompt_txt[:42].strip().title(),
        "groups": groups[:2] or ["Movies"],
        "source_type": "predefined",
        "source_paths": paths,
        "rules": rules,
        "filler_mode": filler_mode,
        "radio": is_radio,
    }


_LIB_SUMMARY_CACHE: tuple[float, dict[str, Any]] | None = None


def _collect_library_summary(ttl_sec: float = 300.0) -> dict[str, Any]:
    """Collect a compact summary of actual Kodi library genres, shows, and movies (cached 5m)."""
    global _LIB_SUMMARY_CACHE
    now = time.monotonic()
    if _LIB_SUMMARY_CACHE is not None and (now - _LIB_SUMMARY_CACHE[0]) < ttl_sec:
        return _LIB_SUMMARY_CACHE[1]

    summary: dict[str, Any] = {}
    try:
        from .kodi_rpc import KodiRPC

        m_genres = [str(g.get("title") or "").strip() for g in KodiRPC.get_movie_genres() if g.get("title")]
        tv_genres = [str(g.get("title") or "").strip() for g in KodiRPC.get_tv_genres() if g.get("title")]
        mu_genres = [str(g.get("title") or "").strip() for g in KodiRPC.get_music_genres() if g.get("title")]
        shows = [
            f"{s.get('title')} ({s['year']})" if s.get("year") else str(s.get("title") or "")
            for s in KodiRPC.get_tvshows(limit=40)
            if s.get("title")
        ]
        movies = [
            f"{m.get('title')} ({m['year']})" if m.get("year") else str(m.get("title") or "")
            for m in KodiRPC.get_movies(limit=25, sort={"method": "dateadded", "order": "descending"})
            if m.get("title")
        ]
        if m_genres:
            summary["movie_genres"] = m_genres[:30]
        if tv_genres:
            summary["tv_genres"] = tv_genres[:30]
        if mu_genres:
            summary["music_genres"] = mu_genres[:20]
        if shows:
            summary["tvshows"] = shows[:40]
        if movies:
            summary["movies_sample"] = movies[:25]
    except Exception:
        pass
    _LIB_SUMMARY_CACHE = (now, summary)
    return summary


def generate_channel_from_prompt(
    description: str,
    library_context: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Use OpenRouter AI to curate a channel; return {'error': ...} with actionable guidance on failure."""
    prompt_txt = (description or "").strip()
    if not prompt_txt:
        return {"error": "Enter a channel description first."}
    if not is_ai_enabled():
        if not get_setting_bool("Allow_Artificial_Intelligence", False):
            return {
                "error": "OpenRouter AI is disabled. Turn on 'Enable OpenRouter AI Channel Builder' in Settings → AI & Integrations."
            }
        return {
            "error": "No OpenRouter API Key is set. Add your OpenRouter API key in Settings → AI & Integrations (or use '+ Smart Picks' for zero-signup local recommendations)."
        }

    model = (get_setting("Generative_Contextual_Model", "") or "").strip() or _DEFAULT_CTX_MODEL
    ctx = library_context if library_context else _collect_library_summary()
    sys_msg = (
        "You are a media curator for PseudoTV Live (movies, TV shows, episodes, music). "
        "STRICT OUTPUT RULES:\n"
        "1. Output ONLY one valid JSON object (no markdown, no prose, no clarifying questions). "
        "If the request is brief or ambiguous, make smart assumptions and proceed.\n"
        "2. Populate `items` with ALL matching movies/shows/episodes requested by the user (do not truncate arbitrarily) in the EXACT order "
        "requested by the user (e.g. chronological, stardate, release year, episode, ranked, or thematic). "
        "Honor any order cue in the prompt.\n"
        "3. For EVERY entry in `items`, include as many known external IDs as possible inside `ids` "
        "(`imdb` with 'tt' prefix, `tmdb` numeric string, `tvdb` numeric string, `trakt` numeric string) "
        "plus exact `title` and `year` (and `season`/`episode` for episodes) so PseudoTV can match them to Kodi.\n"
        "4. Default `rules.order` to \"default\" so PseudoTV strictly preserves your `items` output order "
        "(only set \"random\", \"episode\", \"year\", or \"interleave\" if the user explicitly asks to shuffle or interleave).\n"
        "Exact JSON schema:\n"
        '{"name":"Short Channel Title","groups":["Category"],"source_type":"ai"|"trakt"|"predefined"|"library",'
        '"source_paths":["videodb://... or trakt://... or mdblist://..."],'
        '"rules":{"order":"default"|"random"|"episode"|"series_marathon"|"interleave"|"unwatched_first"|"recent_first"|"year"|"duration",'
        '"include_genres":[],"exclude_genres":[],"year_min":0,"year_max":0,"strict_aired_year":false,'
        '"rating_max":"","active_hours":"","days_of_week":"","grid_align_min":0,"daypart":"day_family"|"night_mature"|"",'
        '"only_watched":false,"min_resolution":"","max_resolution":"",'
        '"include_studios":[],"exclude_studios":[],"keyword_include":"","exclude_specials":true,'
        '"commercial_break":false,"media_vod":false,"pre_chance":100,"post_chance":100,"pin_lock":""},'
        '"items":[{"type":"movie"|"show"|"episode"|"song","title":"Title","year":1999,"season":1,"episode":1,'
        '"ids":{"imdb":"tt0133093","tmdb":"603","tvdb":"","trakt":"481"}}],'
        '"filler_mode":"bumper,rating,codec,commercial,trailer"}'
    )
    user_msg = (
        f"Request: {prompt_txt}\n"
        f"Library Context: {json.dumps(ctx, ensure_ascii=False)[:1800]}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.2,
        "max_tokens": 4096,
    }
    try:
        res = _or_request("/chat/completions", payload=payload, timeout=20.0)
        content = (
            ((res.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        )
        parsed = parse_ai_channel_json(content, fallback_name=prompt_txt[:32].title())
        if parsed:
            return parsed
        local_fb = generate_channel_locally(prompt_txt)
        if local_fb:
            return local_fb
        return {
            "error": "OpenRouter AI returned an invalid channel format. Try rephrasing your prompt or switching the Contextual AI Model in Settings → AI & Integrations."
        }
    except Exception as exc:
        log(f"OpenRouter channel generation failed: {exc}", 1)
        return {
            "error": f"OpenRouter AI request failed: {exc}. Check your OpenRouter API key, internet connection, or model in Settings → AI & Integrations."
        }


def generate_channel_pack(
    description: str,
    count: int = 3,
    library_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a themed pack of 2-6 complementary channels from one prompt (AI with local fallback)."""
    prompt_txt = (description or "").strip()
    if not prompt_txt:
        return {"ok": False, "error": "Enter a theme description first."}
    cm = re.search(r"\b([2-6])\s*[- ]?\s*(?:ch|channel|sub-?channel)s?\b", prompt_txt, re.I)
    if cm and count in (0, 3):
        n = max(2, min(6, int(cm.group(1))))
    else:
        n = max(2, min(6, int(count or 3)))
    ctx = library_context if library_context else _collect_library_summary()
    if is_ai_enabled():
        model = (get_setting("Generative_Contextual_Model", "") or "").strip() or _DEFAULT_CTX_MODEL
        sys_msg = (
            f"You are a TV network programmer for PseudoTV Live. Generate exactly {n} distinct, complementary "
            "channels for the user's theme, applying realistic time slots (`active_hours`, `days_of_week`), "
            "`grid_align_min` (15/30/60), `daypart`, `rating_max`, `order`, and `filler_mode`. "
            "Return ONLY a JSON object with a `channels` array:\n"
            '{"channels":[{"name":"Title","groups":["Category"],"source_type":"trakt"|"predefined"|"library",'
            '"source_paths":["videodb://... or trakt://... or mdblist://..."],'
            '"rules":{"order":"random"|"episode"|"series_marathon"|"interleave"|"unwatched_first"|"recent_first"|"year"|"duration",'
            '"include_genres":[],"exclude_genres":[],"year_min":0,"year_max":0,"strict_aired_year":false,'
            '"rating_max":"","active_hours":"","days_of_week":"","grid_align_min":30,"daypart":"",'
            '"only_watched":false,"min_resolution":"","keyword_include":"","exclude_specials":true,"commercial_break":false,"media_vod":false},'
            '"items":[],"filler_mode":"bumper,rating,codec,commercial,trailer"}]}'
        )
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": sys_msg},
                {
                    "role": "user",
                    "content": f"Theme: {prompt_txt}\nLibrary Context: {json.dumps(ctx, ensure_ascii=False)[:1800]}",
                },
            ],
            "temperature": 0.4,
            "max_tokens": 2200,
        }
        try:
            res = _or_request("/chat/completions", payload=payload, timeout=25.0)
            content = ((res.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            m = re.search(r"\{.*\}", content, re.S)
            if m:
                raw_obj = json.loads(m.group(0))
                raw_list = raw_obj.get("channels") if isinstance(raw_obj, dict) else None
                if isinstance(raw_list, list):
                    parsed_channels = []
                    for idx, entry in enumerate(raw_list[:n], 1):
                        p = parse_ai_channel_json(json.dumps(entry), fallback_name=f"{prompt_txt[:24].title()} {idx}")
                        if p:
                            parsed_channels.append(p)
                    if parsed_channels:
                        return {"ok": True, "channels": parsed_channels, "used_local_fallback": False}
        except Exception as exc:
            log(f"OpenRouter channel pack failed, falling back locally: {exc}", 1)

    suffixes = ["Prime", "Late Night", "Classics", "Marathon", "Weekend", "Spotlight"]
    channels: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for idx in range(n):
        sub_prompt = f"{prompt_txt} {suffixes[idx % len(suffixes)]}"
        ch = generate_channel_locally(sub_prompt)
        if not ch:
            continue
        base_name = str(ch.get("name") or f"{prompt_txt[:20].title()} {idx + 1}").strip()
        if base_name.lower() in seen_names:
            base_name = f"{prompt_txt[:20].title()} {suffixes[idx % len(suffixes)]}"
        ch["name"] = base_name
        seen_names.add(base_name.lower())
        channels.append(ch)
    if not channels:
        return {"ok": False, "error": "Could not build channels from that prompt."}
    return {"ok": True, "channels": channels, "used_local_fallback": True}


def generate_channel_artwork(
    channel_name: str,
    art_type: str = "clearlogo",
    channel_meta: dict[str, Any] | None = None,
) -> bytes | None:
    """Optional OpenRouter image-generation fallback, cached on disk under ai_logos/."""
    if not is_ai_artwork_enabled() or not channel_name:
        return None

    slug = re.sub(r"[^a-z0-9]+", "_", channel_name.lower()).strip("_") or "channel"
    cache_dir = os.path.join(get_addon_data_dir(), "ai_logos")
    os.makedirs(cache_dir, exist_ok=True)
    cache_path = os.path.join(cache_dir, f"{slug}_{art_type}.png")
    if os.path.isfile(cache_path):
        try:
            with open(cache_path, "rb") as fh:
                return fh.read()
        except OSError:
            pass

    meta = channel_meta or {}
    ch_type = str(meta.get("type") or "TV")
    genre = str(meta.get("genre") or meta.get("groups") or "")
    groups = str(meta.get("groups") or genre)
    order = str(meta.get("order") or "")
    theme = str(meta.get("theme") or "")
    rating = str(meta.get("rating") or "")
    ctx = {
        "name": channel_name,
        "channel": channel_name,
        "genre": genre or "general entertainment",
        "groups": groups or "TV",
        "order": order or "default",
        "theme": theme,
        "type": ch_type,
        "rating": rating,
        "art_type": art_type,
    }

    model = (get_setting("Generative_Image_Model", "") or "").strip() or _DEFAULT_IMG_MODEL
    raw_style = (get_setting("Generative_Image_Style", "") or "").strip() or "Modern broadcast {type} {art_type} for {name} ({genre}, {theme}) — bold, uncluttered iconic mark that reads cleanly at small sizes."
    style = re.sub(r"\{([a-z_]+)\}", lambda m: ctx.get(m.group(1).lower(), m.group(0)), raw_style, flags=re.IGNORECASE)
    spec = _ART_SPECS.get(art_type, _ART_SPECS["clearlogo"])

    desc_parts = [f"Create a network channel {art_type} for a {ch_type} channel named '{channel_name}'"]
    if genre:
        desc_parts.append(f"which airs {genre} programmes")
    if order and order.lower() != "default":
        desc_parts.append(f"in {order} order")
    if theme:
        desc_parts.append(f"(theme: {theme})")
    if rating:
        desc_parts.append(f"rated up to {rating}")
    prompt = f"{' '.join(desc_parts)}. Style: {style}. Layout: {spec}."

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "modalities": ["image", "text"],
    }
    try:
        res = _or_request("/chat/completions", payload=payload, timeout=30.0)
        msg = ((res.get("choices") or [{}])[0].get("message") or {})
        images = msg.get("images") or []
        data_url = ""
        if images and isinstance(images[0], dict):
            data_url = ((images[0].get("image_url") or {}).get("url") or "")
        if not data_url:
            content = str(msg.get("content") or "")
            m = re.search(r"(data:image/[^;\s]+;base64,[A-Za-z0-9+/=]+)", content)
            if m:
                data_url = m.group(1)
        if ";base64," not in data_url:
            return None
        raw_bytes = base64.b64decode(data_url.split(";base64,", 1)[1])
        with open(cache_path, "wb") as fh:
            fh.write(raw_bytes)
        return raw_bytes
    except Exception as exc:
        log(f"OpenRouter artwork fallback failed for {channel_name}: {exc}", 1)
        return None


def main(argv: list[str] | None = None) -> None:
    args = argv or sys.argv
    action = args[1] if len(args) > 1 else "info"
    if action == "getContextModels":
        pick_model_dialog("context")
    elif action == "getImageModels":
        pick_model_dialog("image")
    else:
        status = "Enabled" if is_ai_enabled() else "Disabled (set API key in Settings)"
        notify("PseudoTV Live AI", f"OpenRouter AI: {status}")


if __name__ == "__main__":
    main()
