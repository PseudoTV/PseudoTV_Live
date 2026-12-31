#   Copyright (C) 2026 Lunatixz
#
# This file is part of PseudoTV Live.
#
# PseudoTV Live is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
# -*- coding: utf-8 -*-

"""AVID.wiki (Audiovisual Identity Database) network & studio bumper scraper."""

from __future__ import annotations

from difflib import SequenceMatcher
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from urllib.parse import quote

from .kodi_compat import log, youtube_plugin_url

_AVID_API = "https://www.avid.wiki/w/api.php"
_FUZZY_THRESHOLD = 0.82
_YT_RE = re.compile(
    r"(?:youtube\.com/watch\?v=|youtube\.com/embed/|youtube-nocookie\.com/embed/|youtu\.be/)([A-Za-z0-9_-]{11})",
    re.IGNORECASE,
)


def _norm_avid_name(val: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(val or "").lower()).strip()


def _avid_fuzzy_ratio(a: str, b: str) -> float:
    na, nb = _norm_avid_name(a), _norm_avid_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def _extract_avid_youtube_ids(parse_data: dict[str, Any]) -> list[str]:
    """Extract deduplicated 11-char YouTube video IDs from MediaWiki parse output."""
    ids: list[str] = []
    seen: set[str] = set()
    for url in parse_data.get("externallinks") or []:
        m = _YT_RE.search(str(url or ""))
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            ids.append(m.group(1))
    html_txt = str((parse_data.get("text") or {}).get("*") or "")
    for m in _YT_RE.finditer(html_txt):
        if m.group(1) not in seen:
            seen.add(m.group(1))
            ids.append(m.group(1))
    return ids


def parse_avid_page(
    page_title: str,
    parse_data: dict[str, Any],
    max_per_page: int = 3,
    tag_name: str = "",
) -> list[dict[str, Any]]:
    """Convert an AVID.wiki MediaWiki parse payload into FILLER_BUMPER items."""
    title_clean = str(parse_data.get("title") or page_title or "").strip()
    if not title_clean or not isinstance(parse_data, dict):
        return []
    yids = _extract_avid_youtube_ids(parse_data)
    if not yids:
        return []
    html_txt = str((parse_data.get("text") or {}).get("*") or "")
    decades: list[str] = []
    for dm in re.findall(r"\b(19[5-9]0s|20[0-2]0s)\b", html_txt, re.IGNORECASE):
        dl = dm.lower()
        if dl not in decades:
            decades.append(dl)
    tags = [title_clean, *decades[:6]]
    if tag_name and tag_name.strip().lower() != title_clean.lower():
        tags.append(tag_name.strip())
    rep_yr = int(decades[0][:4]) if decades else 0
    out: list[dict[str, Any]] = []
    for idx, yid in enumerate(yids[: max(1, int(max_per_page))], 1):
        out.append(
            {
                "title": f"{title_clean} Ident #{idx}",
                "path": youtube_plugin_url(yid),
                "duration": 15,
                "source": "avid",
                "studios": [title_clean],
                "network": title_clean,
                "year": rep_yr,
                "tags": list(tags),
                "is_root": False,
            }
        )
    return out


def fetch_avid_bumpers(
    page_names: list[str] | tuple[str, ...] = (),
    max_pages: int = 24,
    max_per_page: int = 3,
) -> list[dict[str, Any]]:
    """Fetch TV network idents & studio bumpers from AVID.wiki for matched channel names only (no fallback)."""
    headers = {"User-Agent": "Mozilla/5.0"}
    targets: list[str] = []
    seen_targets: set[str] = set()
    for name in page_names or ():
        clean = str(name or "").strip()
        if clean and clean.lower() not in seen_targets:
            seen_targets.add(clean.lower())
            targets.append(clean)
    if not targets:
        return []

    def _parse_page(ptitle: str, orig_name: str) -> list[dict[str, Any]]:
        url = f"{_AVID_API}?action=parse&page={quote(ptitle)}&redirects=1&prop=text|externallinks&format=json"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=7.0) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        pdata = payload.get("parse")
        if isinstance(pdata, dict):
            return parse_avid_page(ptitle, pdata, max_per_page=max_per_page, tag_name=orig_name)
        return []

    def _fetch_one(orig_name: str) -> list[dict[str, Any]]:
        try:
            direct = _parse_page(orig_name, orig_name)
            if direct:
                return direct
            s_url = f"{_AVID_API}?action=query&list=search&srsearch={quote(orig_name)}&srnamespace=0&srlimit=3&format=json"
            s_req = urllib.request.Request(s_url, headers=headers)
            with urllib.request.urlopen(s_req, timeout=7.0) as resp:
                s_data = json.loads(resp.read().decode("utf-8", "replace"))
            best_title = ""
            best_score = 0.0
            for hit in (s_data.get("query") or {}).get("search") or []:
                cand = str(hit.get("title") or "").strip()
                sc = _avid_fuzzy_ratio(orig_name, cand)
                if sc >= _FUZZY_THRESHOLD and sc > best_score:
                    best_score = sc
                    best_title = cand
            if best_title:
                return _parse_page(best_title, orig_name)
        except Exception as exc:
            log(f"AVID fetch failed ({orig_name}): {exc}", 1)
        return []

    out: list[dict[str, Any]] = []
    limit = max(1, int(max_pages))
    with ThreadPoolExecutor(max_workers=6) as pool_ex:
        futs = [pool_ex.submit(_fetch_one, t) for t in targets[:limit]]
        for fut in as_completed(futs):
            out.extend(fut.result())
    return out
