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
import hashlib
import json
import os
import re
import sys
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
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.S)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"(\{.*\})", cleaned, re.S)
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
    return {
        "name": str(spec.get("name") or fallback_name).strip()[:48],
        "groups": groups[:3],
        "source_type": str(spec.get("source_type") or "library").strip(),
        "source_paths": paths[:4],
        "rules": rules,
        "filler_mode": str(spec.get("filler_mode") or "").strip(),
    }


_GENRE_HINTS = {
    "sci-fi": "Sci-Fi", "scifi": "Sci-Fi", "science fiction": "Sci-Fi",
    "horror": "Horror", "scary": "Horror", "slasher": "Horror",
    "comedy": "Comedy", "funny": "Comedy", "sitcom": "Comedy",
    "action": "Action", "adventure": "Adventure",
    "drama": "Drama", "mystery": "Mystery", "thriller": "Thriller",
    "animation": "Animation", "cartoon": "Animation", "cartoons": "Animation", "anime": "Animation",
    "documentary": "Documentary", "doc": "Documentary",
    "family": "Family", "kids": "Family",
    "fantasy": "Fantasy", "western": "Western", "crime": "Crime",
    "romance": "Romance", "holiday": "Holiday", "christmas": "Holiday", "halloween": "Horror",
}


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

    matched_genres: list[str] = []
    for kw, gname in _GENRE_HINTS.items():
        if kw in low and gname not in matched_genres:
            matched_genres.append(gname)

    is_radio = any(w in low for w in ("music", "radio", "songs", "audio"))
    is_movies = any(w in low for w in ("movie", "movies", "film", "films", "cinema"))
    is_tv = any(w in low for w in ("tv", "show", "shows", "series", "episode", "episodes", "sitcom", "cartoon"))

    and_rules: list[dict[str, Any]] = []
    if matched_genres:
        and_rules.append({"field": "genre", "operator": "contains", "value": matched_genres[:2]})

    decade_m = re.search(r"\b(19)?([5-9]0)s\b", low)
    if decade_m:
        yr_start = 1900 + int(decade_m.group(2))
        and_rules.append({"field": "year", "operator": "greaterthan", "value": [str(yr_start - 1)]})
        and_rules.append({"field": "year", "operator": "lessthan", "value": [str(yr_start + 10)]})
    elif "2000s" in low:
        and_rules.append({"field": "year", "operator": "greaterthan", "value": ["1999"]})
        and_rules.append({"field": "year", "operator": "lessthan", "value": ["2010"]})

    rules: dict[str, Any] = {}
    if "marathon" in low:
        rules["order"] = "series_marathon"
    elif "unwatched" in low:
        rules["order"] = "unwatched_first"
    elif any(w in low for w in ("recent", "new", "latest")):
        rules["order"] = "recent_first"
    elif "episode" in low:
        rules["order"] = "episode"
    else:
        rules["order"] = "random" if (is_movies and not is_tv) else "interleave"

    if any(w in low for w in ("after 8", "after 9", "late night", "night", "mature")):
        rules["daypart"] = "night_mature"
    if any(w in low for w in ("kids", "family", "pg")):
        rules["rating_max"] = "PG"
        rules.setdefault("daypart", "day_family")
    if "mst3k" in low:
        rules["vignette"] = "mst3k"
        rules["mst3k"] = True
    elif any(w in low for w in ("crt", "retro", "scanlines")):
        rules["vignette"] = "scanlines"

    fillers = [f for f in ("bumper", "rating", "commercial", "trailer") if f in low]
    filler_mode = ",".join(fillers)

    paths: list[str] = []
    groups: list[str] = []
    if is_radio:
        paths.append(build_xsp_url("musicdb://songs/", "songs", and_rules=and_rules or None, order_method="random"))
        groups.append("Music")
    else:
        if is_movies or not is_tv:
            paths.append(build_xsp_url("videodb://movies/titles/", "movies", and_rules=and_rules or None, order_method="random"))
            groups.append("Movies")
        if is_tv or not is_movies:
            paths.append(build_xsp_url("videodb://tvshows/titles/-1/-1/", "episodes", and_rules=and_rules or None, order_method="episode"))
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


def generate_channel_from_prompt(
    description: str,
    library_context: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Use OpenRouter (:free default) if configured, else zero-key local smart builder."""
    prompt_txt = (description or "").strip()
    if not prompt_txt:
        return None
    if not is_ai_enabled():
        return generate_channel_locally(prompt_txt)

    model = (get_setting("Generative_Contextual_Model", "") or "").strip() or _DEFAULT_CTX_MODEL
    ctx = library_context or {}
    sys_msg = (
        "You design PseudoTV Live TV channels as strict JSON. "
        "Return ONLY one JSON object with keys: "
        '"name" (short channel title), '
        '"groups" (1-2 category strings), '
        '"source_type" ("library" or "xsp"), '
        '"source_paths" (1-3 valid Kodi paths such as videodb://movies/genres/<id>/, '
        'videodb://movies/titles/, videodb://tvshows/titles/, or provided smart playlist paths), '
        '"rules" (object using optional keys: order [random|interleave|episode|series_marathon|unwatched_first|recent_first], '
        'keyword_include, rating_max [G|PG|PG-13|TV-14|R], daypart [day_family|night_mature], '
        'grid_align_min [0|15|30|60], programme_spacing [0-10], vignette [scanlines|vignette|mst3k]), '
        '"filler_mode" (optional comma list from bumper,rating,trailer,commercial).'
    )
    user_msg = (
        f"User request: {prompt_txt}\n"
        f"Available library summary: {json.dumps(ctx, ensure_ascii=False)[:1800]}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.4,
        "max_tokens": 500,
    }
    try:
        res = _or_request("/chat/completions", payload=payload, timeout=20.0)
        content = (
            ((res.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        )
        return parse_ai_channel_json(content, fallback_name=prompt_txt[:32].title()) or generate_channel_locally(prompt_txt)
    except Exception as exc:
        log(f"OpenRouter channel generation failed, falling back to local builder: {exc}", 1)
        return generate_channel_locally(prompt_txt)


def generate_channel_artwork(channel_name: str, art_type: str = "clearlogo") -> bytes | None:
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

    model = (get_setting("Generative_Image_Model", "") or "").strip() or _DEFAULT_IMG_MODEL
    style = (get_setting("Generative_Image_Style", "") or "").strip() or "modern broadcast TV"
    spec = _ART_SPECS.get(art_type, _ART_SPECS["clearlogo"])
    prompt = f"Create a {art_type} for TV channel '{channel_name}'. Style: {style}. Layout: {spec}."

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
