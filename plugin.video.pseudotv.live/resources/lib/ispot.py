#   Copyright (C) 2026 Lunatixz
#
# This file is part of PseudoTV Live.
#
# PseudoTV Live is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
# -*- coding: utf-8 -*-

"""iSpot.tv commercial scraper and metadata parser for PseudoTV Live fillers."""

from __future__ import annotations

import html as _html
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from .kodi_compat import log

_SKIP_TAGS = {"tv advertising", "tv ad metrics", "ispot", "home", "browse"}

_INDUSTRY_TO_GENRES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("video game", "mobile game", "gaming", "playstation", "xbox", "nintendo", "esports"), ("Gaming", "Action", "Sci-Fi", "Animation")),
    (("toy", "kids", "children", "baby", "toddler"), ("Kids", "Family", "Animation")),
    (("movie", "film", "cinema", "theater", "box office", "streaming"), ("Drama", "Comedy", "Action", "Entertainment")),
    (("life & entertainment", "tv &", "broadcast", "cable", "music"), ("Entertainment", "Comedy", "Drama", "Music")),
    (("sports", "fitness", "nfl", "nba", "mlb", "nhl", "ncaa", "olympic", "athletic"), ("Sports", "Action")),
    (("electronics", "software", "app", "tech", "computer", "wireless", "telecom", "ai"), ("Sci-Fi", "Tech", "Action")),
    (("automotive", "vehicle", "car", "truck", "suv", "tire"), ("Action", "Adventure", "Documentary")),
    (("travel", "tourism", "airline", "hotel", "cruise", "resort"), ("Travel", "Adventure", "Documentary")),
    (("food", "beverage", "restaurant", "fast food", "coffee", "snack", "pizza"), ("Comedy", "Family", "Reality", "Lifestyle")),
    (("retail", "apparel", "fashion", "beauty", "home &", "furniture"), ("Lifestyle", "Comedy", "Reality")),
    (("pharmaceutical", "medical", "rx:", "health", "insurance", "financial", "banking"), ("News", "Drama", "Documentary")),
)

_KNOWN_NETWORKS: tuple[str, ...] = (
    "Adult Swim", "Cartoon Network", "Nickelodeon", "Disney Channel", "Comedy Central",
    "ESPN", "TNT", "TBS", "Syfy", "HGTV", "Food Network", "Discovery", "History",
    "NBC", "CBS", "ABC", "FOX", "MTV", "AMC", "FX", "CNN", "MSNBC", "Paramount",
)

_BROWSE_URLS: tuple[str, ...] = (
    "https://www.ispot.tv/browse",
    "https://www.ispot.tv/browse/life-and-entertainment",
    "https://www.ispot.tv/browse/electronics-and-communication",
    "https://www.ispot.tv/browse/food-and-beverage",
    "https://www.ispot.tv/browse/restaurants",
    "https://www.ispot.tv/browse/vehicles",
)


def _parse_ispot_ad_html(html_text: str) -> dict[str, Any] | None:
    """Extract playable MP4 URL, duration, title, and brand/industry tags from an iSpot.tv ad page."""
    if not html_text:
        return None
    vid_m = re.search(
        r'<meta[^>]+property=["\']og:video:url["\'][^>]+content=["\']([^"\']+\.mp4[^"\']*)["\']',
        html_text,
        re.IGNORECASE,
    )
    if not vid_m:
        vid_m = re.search(r'https://videos-cdn\.ispot\.tv/[^"\'\s<>]+\.mp4[^"\'\s<>]*', html_text)
    if not vid_m:
        return None
    mp4_url = _html.unescape(vid_m.group(1) if vid_m.lastindex else vid_m.group(0)).strip()

    title = ""
    t_m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html_text, re.IGNORECASE)
    if t_m:
        title = _html.unescape(_html.unescape(t_m.group(1))).strip()
    if not title:
        title = "iSpot Commercial"

    dur = 30
    d_m = re.search(r'<meta[^>]+property=["\']og:video:duration["\'][^>]+content=["\'](\d+)["\']', html_text, re.IGNORECASE)
    if d_m:
        dur = max(5, int(d_m.group(1)))
    else:
        desc_m = re.search(r'(\d+)\s+second\s+TV\s+commercial', html_text, re.IGNORECASE)
        if desc_m:
            dur = max(5, int(desc_m.group(1)))

    tags: list[str] = []

    def _add_tag(val: str) -> None:
        v = _html.unescape(_html.unescape(str(val or ""))).strip()
        if not v or v.lower() in _SKIP_TAGS or v in tags:
            return
        tags.append(v)

    for ld_raw in re.findall(r'<script[^>]+ld\+json[^>]*>(.*?)</script>', html_text, re.IGNORECASE | re.DOTALL):
        try:
            ld = json.loads(ld_raw)
        except Exception:
            continue
        if isinstance(ld, dict) and ld.get("@type") == "BreadcrumbList":
            for el in ld.get("itemListElement") or []:
                if isinstance(el, dict) and el.get("name"):
                    _add_tag(str(el["name"]))

    tag_m = re.search(r'<meta[^>]+property=["\']og:video:tag["\'][^>]+content=["\']([^"\']+)["\']', html_text, re.IGNORECASE)
    if tag_m:
        for part in tag_m.group(1).split(","):
            _add_tag(part)

    kw_m = re.search(r'<meta[^>]+name=["\']keywords["\'][^>]+content=["\']([^"\']+)["\']', html_text, re.IGNORECASE)
    if kw_m:
        for part in kw_m.group(1).split(","):
            _add_tag(part)

    desc_text = ""
    desc_meta = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']', html_text, re.IGNORECASE)
    if desc_meta:
        desc_text = _html.unescape(_html.unescape(desc_meta.group(1))).strip()

    genres: list[str] = list(tags)
    hay_low = " ".join([title, desc_text, *tags]).lower()
    for keys, mapped in _INDUSTRY_TO_GENRES:
        if any(k in hay_low for k in keys):
            for g in mapped:
                if g not in genres:
                    genres.append(g)

    network = ""
    studios: list[str] = []
    for net in _KNOWN_NETWORKS:
        if re.search(rf"\b{re.escape(net)}\b", f"{title} {desc_text} {' '.join(tags)}", re.IGNORECASE):
            if not network:
                network = net
            if net not in studios:
                studios.append(net)

    mpaa = ""
    if any(k in hay_low for k in ("alcohol", "beer", "wine", "liquor", "spirits", "betting", "casino", "gambling", "sportsbook")):
        mpaa = "TV-MA"
    elif any(k in hay_low for k in ("pharmaceutical", "rx:", "prescription", "weight loss", "side effects", "ask your doctor")):
        mpaa = "TV-14"
    elif any(k in hay_low for k in ("toy", "kids", "family", "disney", "nickelodeon")):
        mpaa = "TV-G"

    return {
        "title": title,
        "path": mp4_url,
        "duration": dur,
        "source": "ispot",
        "genre": genres[0] if genres else "Commercial",
        "genres": genres,
        "studios": studios,
        "network": network,
        "mpaa": mpaa,
        "tags": tags,
        "is_root": len(tags) == 0 and len(genres) == 0,
    }


def is_ispot_trailer(item: dict[str, Any]) -> bool:
    """Return True if an iSpot.tv item looks like a movie/TV trailer or teaser."""
    hay = " ".join([str(item.get("title") or ""), *(str(t) for t in (item.get("tags") or []))])
    return bool(re.search(r"\b(?:trailer|teaser)\b", hay, re.IGNORECASE))


def fetch_ispot_adverts(max_ads: int = 24) -> list[dict[str, Any]]:
    """Fetch recent commercials across diverse iSpot.tv categories with mapped genres, networks, and ratings."""
    headers = {"User-Agent": "Mozilla/5.0"}

    def _fetch_browse(url: str) -> list[str]:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=7.0) as resp:
                html_txt = resp.read().decode("utf-8", "replace")
            return list(dict.fromkeys(re.findall(r'href=["\'](/ad/[A-Za-z0-9]+/[^"\']+)["\']', html_txt)))
        except Exception:
            return []

    buckets: list[list[str]] = []
    with ThreadPoolExecutor(max_workers=len(_BROWSE_URLS)) as b_ex:
        for res_slugs in b_ex.map(_fetch_browse, _BROWSE_URLS):
            if res_slugs:
                buckets.append(res_slugs)
    if not buckets:
        log("iSpot browse fetch failed: no category pages returned ads", 1)
        return []

    ad_slugs: list[str] = []
    seen_slugs: set[str] = set()
    limit = max(1, int(max_ads))
    idx = 0
    while len(ad_slugs) < limit:
        progressed = False
        for b in buckets:
            if idx < len(b):
                slug = b[idx]
                if slug not in seen_slugs:
                    seen_slugs.add(slug)
                    ad_slugs.append(slug)
                    if len(ad_slugs) >= limit:
                        break
                progressed = True
        if not progressed:
            break
        idx += 1
    if not ad_slugs:
        return []

    def _fetch_one(slug: str) -> dict[str, Any] | None:
        try:
            r = urllib.request.Request(f"https://www.ispot.tv{slug}", headers=headers)
            with urllib.request.urlopen(r, timeout=6.0) as resp:
                return _parse_ispot_ad_html(resp.read().decode("utf-8", "replace"))
        except Exception:
            return None

    out: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=6) as pool_ex:
        futs = [pool_ex.submit(_fetch_one, s) for s in ad_slugs]
        for fut in as_completed(futs):
            item = fut.result()
            if item:
                out.append(item)
    return out
