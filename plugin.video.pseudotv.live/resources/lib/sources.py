"""Unified media source resolver (Library, XSP, Plugin, UPnP, IPTV M3U)."""

from __future__ import annotations

import re
import urllib.request
from typing import Any

from .constants import (
    DEFAULT_PAGE_LIMIT,
    FLAG_EPISODE,
    FLAG_LIVE,
    FLAG_MOVIE,
    FLAG_MUSIC,
    FLAG_NONE,
    SRC_IPTV,
    SRC_LIBRARY,
    SRC_PLUGIN,
    SRC_UPNP,
    SRC_XSP,
)
from .kodi_rpc import KodiRPC

_EXTINF_RE = re.compile(r'#EXTINF:(?P<dur>-?\d+)[^,]*,(?P<title>.*)$')


def normalize_kodi_item(raw: dict[str, Any], default_flags: int = FLAG_NONE) -> dict[str, Any] | None:
    """Normalize a Kodi JSON-RPC item into a compact MEM lineup item."""
    path = raw.get("file") or raw.get("path") or ""
    if not path:
        return None

    dur = int(raw.get("runtime") or raw.get("duration") or 0)
    if dur <= 0:
        dur = 1800

    art = raw.get("art") or {}
    icon = art.get("thumb") or art.get("poster") or art.get("fanart") or raw.get("thumbnail") or ""

    show = raw.get("showtitle") or ""
    title = raw.get("title") or raw.get("label") or path
    subtitle = ""
    flags = default_flags

    if show:
        flags |= FLAG_EPISODE
        subtitle = title
        title = show
    elif raw.get("artist"):
        flags |= FLAG_MUSIC
        artist = raw["artist"]
        if isinstance(artist, list):
            artist = ", ".join(artist)
        subtitle = f"{artist} - {title}" if artist else title
    elif not (flags & FLAG_LIVE):
        flags |= FLAG_MOVIE

    meta: dict[str, Any] = {}
    season = raw.get("season")
    episode = raw.get("episode")
    if isinstance(season, int) and season >= 0 and isinstance(episode, int) and episode >= 0:
        meta["season"] = season
        meta["episode"] = episode
        meta["episode_xmltv"] = f"{max(0, season - 1)}.{max(0, episode - 1)}."
    if raw.get("year"):
        meta["year"] = raw["year"]
    if raw.get("mpaa"):
        meta["mpaa"] = raw["mpaa"]
    if raw.get("playcount") is not None:
        meta["playcount"] = int(raw["playcount"])

    return {
        "duration": dur,
        "title": title,
        "subtitle": subtitle,
        "plot": raw.get("plot") or "",
        "path": path,
        "icon": icon,
        "genre": raw.get("genre") or "",
        "meta": meta,
        "flags": flags,
    }


def parse_m3u_text(text: str) -> list[dict[str, Any]]:
    """Parse an M3U/M3U8 string into normalized live lineup items."""
    items: list[dict[str, Any]] = []
    pending_title = ""
    pending_dur = 3600
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            m = _EXTINF_RE.match(line)
            if m:
                d = int(m.group("dur"))
                pending_dur = d if d > 0 else 3600
                pending_title = m.group("title").strip()
        elif not line.startswith("#"):
            items.append(
                {
                    "duration": pending_dur,
                    "title": pending_title or line,
                    "subtitle": "",
                    "plot": "",
                    "path": line,
                    "icon": "",
                    "genre": "Live",
                    "meta": {},
                    "flags": FLAG_LIVE,
                }
            )
            pending_title = ""
            pending_dur = 3600
    return items


def fetch_source_items(
    source_type: str,
    source_paths: list[str],
    limit: int = DEFAULT_PAGE_LIMIT,
) -> list[dict[str, Any]]:
    """Resolve channel source_type + source_paths into normalized lineup items."""
    items: list[dict[str, Any]] = []

    if source_type == SRC_LIBRARY:
        for sp in source_paths:
            if sp == "movies":
                raw = KodiRPC.get_movies(limit=limit)
                for r in raw:
                    norm = normalize_kodi_item(r, FLAG_MOVIE)
                    if norm:
                        items.append(norm)
            elif sp == "episodes":
                raw = KodiRPC.get_episodes(limit=limit)
                for r in raw:
                    norm = normalize_kodi_item(r, FLAG_EPISODE)
                    if norm:
                        items.append(norm)
            elif sp == "musicvideos":
                raw = KodiRPC.get_music_videos(limit=limit)
                for r in raw:
                    norm = normalize_kodi_item(r, FLAG_MUSIC)
                    if norm:
                        items.append(norm)
            elif sp == "songs":
                raw = KodiRPC.get_songs(limit=limit)
                for r in raw:
                    norm = normalize_kodi_item(r, FLAG_MUSIC)
                    if norm:
                        items.append(norm)
            else:
                # Generic library path (e.g. videodb://...)
                raw = KodiRPC.get_directory(sp, limit=limit)
                for r in raw:
                    if r.get("filetype") == "file" or r.get("file"):
                        norm = normalize_kodi_item(r)
                        if norm:
                            items.append(norm)

    elif source_type in (SRC_XSP, SRC_PLUGIN, SRC_UPNP):
        for sp in source_paths:
            raw = KodiRPC.get_directory(sp, limit=limit)
            for r in raw:
                if r.get("filetype", "file") == "file" or r.get("file"):
                    norm = normalize_kodi_item(r)
                    if norm:
                        items.append(norm)

    elif source_type == SRC_IPTV:
        for sp in source_paths:
            if sp.startswith(("http://", "https://")):
                try:
                    with urllib.request.urlopen(sp, timeout=10) as resp:
                        text = resp.read().decode("utf-8", errors="replace")
                    items.extend(parse_m3u_text(text))
                except Exception:
                    pass
            else:
                items.append(
                    {
                        "duration": 3600,
                        "title": sp,
                        "subtitle": "",
                        "plot": "",
                        "path": sp,
                        "icon": "",
                        "genre": "Live",
                        "meta": {},
                        "flags": FLAG_LIVE,
                    }
                )

    return items
