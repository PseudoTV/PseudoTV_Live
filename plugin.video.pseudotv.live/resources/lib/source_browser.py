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

"""Fast clean-slate Source Browser & Smart Path Parser for PseudoTV Live.

Replaces legacy slow VFS crawling and player seek-probing with:
1. Direct JSON-RPC catalog pickers (TV Shows, Networks, Genres, Studios, XSPs, Plugins).
2. Portable path normalization: upgrades raw videodb:// DBID paths into DBID-independent
   dynamic ?xsp= queries so channels survive database rebuilds and Multiroom sync.
3. Human-readable ?xsp= summaries and automatic channel naming, grouping, and rule defaults.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .constants import (
    BASIC_PLAYLISTS,
    SRC_IPTV,
    SRC_LIBRARY,
    SRC_PLAYLIST,
    SRC_PLUGIN,
    SRC_PREDEFINED,
    SRC_SEASONAL,
    SRC_UPNP,
    SRC_XSP,
)
from .kodi_compat import translate_path
from .kodi_rpc import KodiRPC
from .predefined import (
    make_movie_genre_xsp,
    make_movie_studio_xsp,
    make_network_xsp,
    make_show_xsp,
    make_tv_genre_xsp,
)
from .xsp import load_xsp_file

_DBID_PATTERNS = (
    (re.compile(r"^videodb://tvshows/titles/(\d+)/?$", re.IGNORECASE), "tvshow"),
    (re.compile(r"^videodb://movies/genres/(\d+)/?$", re.IGNORECASE), "movie_genre"),
    (re.compile(r"^videodb://tvshows/genres/(\d+)/?$", re.IGNORECASE), "tv_genre"),
    (re.compile(r"^videodb://tvshows/studios/(\d+)/?$", re.IGNORECASE), "tv_studio"),
    (re.compile(r"^videodb://movies/studios/(\d+)/?$", re.IGNORECASE), "movie_studio"),
)


def describe_path(path: str) -> str:
    """Format a source path (including URL-encoded ?xsp= queries) for crisp UI display."""
    if not path:
        return "None"
    if "?xsp=" in path or "&xsp=" in path:
        try:
            q = path.split("xsp=", 1)[1]
            spec = json.loads(unquote(q))
            mtype = (spec.get("type") or "media").title()
            order = (spec.get("order") or {}).get("method", "default")
            rules = spec.get("rules") or {}
            clauses = rules.get("and") or rules.get("or") or []
            parts = []
            for c in clauses:
                val = c.get("value", "")
                if isinstance(val, list):
                    val = ", ".join(str(v) for v in val)
                parts.append(f"{c.get('field')}={val}")
            rule_txt = "; ".join(parts) if parts else "all"
            return f"{mtype} [{rule_txt}] ({order})"
        except Exception:
            pass
    if path.lower().endswith(".xsp"):
        return f"XSP: {os.path.basename(path)}"
    return path


def _resolve_dbid_label(kind: str, dbid: int) -> str:
    if kind == "tvshow":
        return KodiRPC.get_tvshow_title_by_id(dbid)
    if kind == "movie_genre":
        for g in KodiRPC.get_movie_genres():
            if int(g.get("genreid", -1)) == dbid:
                return g.get("label", "")
    if kind == "tv_genre":
        for g in KodiRPC.get_tv_genres():
            if int(g.get("genreid", -1)) == dbid:
                return g.get("label", "")
    if kind in ("tv_studio", "movie_studio"):
        parent = "videodb://tvshows/studios/" if kind == "tv_studio" else "videodb://movies/studios/"
        for item in KodiRPC.get_directory(parent, media="video", limit=500):
            if int(item.get("id", -1)) == dbid:
                return item.get("label", "")
    return ""


def parse_and_normalize_path(raw_path: str) -> dict[str, Any]:
    """Parse any Kodi/VFS/XSP/IPTV/SMB path into normalized channel attributes."""
    p = (raw_path or "").strip()
    if not p:
        return {
            "paths": [],
            "source_type": SRC_LIBRARY,
            "suggested_name": "",
            "groups": ["Custom"],
            "radio": False,
            "rules": {},
        }

    low = p.lower()

    # 0. Dynamic 365-Day Seasonal Auto-Source
    if low.startswith("seasonal://"):
        from .seasonal import resolve_theme_for_date
        theme = resolve_theme_for_date()
        return {
            "paths": ["seasonal://auto"],
            "source_type": SRC_SEASONAL,
            "suggested_name": f"Seasonal: {theme['name']}",
            "groups": ["Seasonal"],
            "radio": False,
            "rules": {"order": "interleave"},
        }

    # 1. Smart Playlist (.xsp) file
    if low.endswith(".xsp"):
        spec = load_xsp_file(p)
        stem = os.path.splitext(os.path.basename(p.rstrip("/\\")))[0]
        name = (spec or {}).get("name") or stem
        mtype = (spec or {}).get("type", "movies")
        is_radio = mtype in ("songs", "music", "albums", "artists") or "playlists/music" in low.replace("\\", "/")
        return {
            "paths": [p],
            "source_type": SRC_XSP,
            "suggested_name": name,
            "groups": ["Playlists", "Music"] if is_radio else ["Playlists"],
            "radio": is_radio,
            "rules": {},
        }

    # 2. Raw videodb:// DBID paths -> upgrade to portable dynamic ?xsp= URLs
    for regex, kind in _DBID_PATTERNS:
        m = regex.match(p)
        if m:
            label = _resolve_dbid_label(kind, int(m.group(1)))
            if label:
                if kind == "tvshow":
                    return {
                        "paths": make_show_xsp(label),
                        "source_type": SRC_PREDEFINED,
                        "suggested_name": f"{label} 24/7",
                        "groups": ["TV Shows", "TV"],
                        "radio": False,
                        "rules": {"order": "episode"},
                    }
                if kind == "tv_studio":
                    return {
                        "paths": make_network_xsp(label),
                        "source_type": SRC_PREDEFINED,
                        "suggested_name": label,
                        "groups": ["TV Networks", "TV"],
                        "radio": False,
                        "rules": {"order": "interleave"},
                    }
                if kind == "tv_genre":
                    return {
                        "paths": make_tv_genre_xsp(label),
                        "source_type": SRC_PREDEFINED,
                        "suggested_name": f"{label} TV",
                        "groups": ["TV Genres", "TV", label],
                        "radio": False,
                        "rules": {"order": "interleave"},
                    }
                if kind == "movie_genre":
                    return {
                        "paths": make_movie_genre_xsp(label),
                        "source_type": SRC_PREDEFINED,
                        "suggested_name": f"{label} Movies",
                        "groups": ["Movie Genres", "Movies", label],
                        "radio": False,
                        "rules": {"order": "random"},
                    }
                if kind == "movie_studio":
                    return {
                        "paths": make_movie_studio_xsp(label),
                        "source_type": SRC_PREDEFINED,
                        "suggested_name": label,
                        "groups": ["Movie Studios", "Movies"],
                        "radio": False,
                        "rules": {"order": "random"},
                    }

    # 3. Inline ?xsp= query URLs
    if "xsp=" in low:
        is_radio = low.startswith("musicdb://")
        suggested = "Smart Channel"
        try:
            spec = json.loads(unquote(p.split("xsp=", 1)[1]))
            clauses = (spec.get("rules") or {}).get("and") or (spec.get("rules") or {}).get("or") or []
            if clauses:
                val = clauses[0].get("value", "")
                if isinstance(val, list) and val:
                    val = val[0]
                if val:
                    suggested = str(val)
        except Exception:
            pass
        return {
            "paths": [p],
            "source_type": SRC_PREDEFINED,
            "suggested_name": suggested,
            "groups": ["Music"] if is_radio else ["Custom"],
            "radio": is_radio,
            "rules": {},
        }

    # 4. STRM files (unwrap inner URL if readable local file)
    if low.endswith(".strm"):
        stem = os.path.splitext(os.path.basename(p.rstrip("/\\")))[0]
        real_p = translate_path(p)
        if os.path.isfile(real_p):
            try:
                with open(real_p, encoding="utf-8", errors="replace") as fh:
                    first_line = fh.readline().strip()
                if first_line:
                    inner = parse_and_normalize_path(first_line)
                    inner["suggested_name"] = stem
                    return inner
            except OSError:
                pass
        return {
            "paths": [p],
            "source_type": SRC_IPTV,
            "suggested_name": stem,
            "groups": ["IPTV"],
            "radio": False,
            "rules": {},
        }

    # 5. Local Basic Playlists (.m3u, .m3u8, .pls, .cue, .strm) vs Remote IPTV / Live streams
    if low.startswith(("http://", "https://", "rtmp://", "rtsp://")):
        parsed = urlparse(p)
        base = os.path.splitext(os.path.basename(parsed.path.rstrip("/")))[0] or parsed.netloc or "IPTV Stream"
        return {
            "paths": [p],
            "source_type": SRC_IPTV,
            "suggested_name": unquote(base),
            "groups": ["IPTV"],
            "radio": False,
            "rules": {},
        }
    if low.endswith(BASIC_PLAYLISTS):
        base = os.path.splitext(os.path.basename(p.rstrip("/\\")))[0] or "Playlist"
        return {
            "paths": [p],
            "source_type": SRC_PLAYLIST,
            "suggested_name": unquote(base),
            "groups": ["Playlists"],
            "radio": False,
            "rules": {},
        }

    # 6. Plugin VFS URLs (plugin://plugin.video.xyz/...)
    if low.startswith("plugin://"):
        parsed = urlparse(p)
        addon_id = parsed.netloc
        qs = parse_qs(parsed.query)
        label = (
            qs.get("name", [None])[0]
            or qs.get("title", [None])[0]
            or addon_id.split(".")[-1].title()
        )
        is_radio = "audio" in addon_id or "music" in addon_id
        return {
            "paths": [p],
            "source_type": SRC_PLUGIN,
            "suggested_name": unquote(str(label)),
            "groups": ["Plugin", "Radio"] if is_radio else ["Plugin"],
            "radio": is_radio,
            "rules": {},
        }

    # 7. UPnP servers
    if low.startswith("upnp://"):
        return {
            "paths": [p],
            "source_type": SRC_UPNP,
            "suggested_name": "UPnP Media",
            "groups": ["UPNP"],
            "radio": False,
            "rules": {},
        }

    # 8. Music library shorthands / musicdb://
    if p == "songs" or low.startswith("musicdb://"):
        return {
            "paths": [p],
            "source_type": SRC_LIBRARY,
            "suggested_name": "Music Radio",
            "groups": ["Music", "Radio"],
            "radio": True,
            "rules": {"order": "random"},
        }

    # 9. Built-in library shorthands (movies, episodes, musicvideos) & SMB/NFS/local folders
    shorthand_names = {
        "movies": ("All Movies", ["Movies"], {"order": "random"}),
        "episodes": ("All TV Shows", ["TV"], {"order": "interleave"}),
        "musicvideos": ("Music Videos", ["Music"], {"order": "random"}),
    }
    if p in shorthand_names:
        sname, sgroups, srules = shorthand_names[p]
        return {
            "paths": [p],
            "source_type": SRC_LIBRARY,
            "suggested_name": sname,
            "groups": sgroups,
            "radio": False,
            "rules": srules,
        }

    trimmed = p.rstrip("/\\")
    folder_name = unquote(os.path.basename(trimmed)) or "Directory Channel"
    return {
        "paths": [p],
        "source_type": SRC_LIBRARY,
        "suggested_name": folder_name,
        "groups": ["Directory"],
        "radio": False,
        "rules": {},
    }


def apply_parsed_source_to_channel(ch: dict[str, Any], parsed: dict[str, Any], append: bool = False) -> None:
    """Merge parsed path metadata into a channel dict (auto-naming & grouping when blank/default)."""
    existing_paths = list(ch.get("source_paths") or []) if append else []
    for np in parsed.get("paths") or []:
        if np not in existing_paths:
            existing_paths.append(np)
    ch["source_paths"] = existing_paths

    if not append or not ch.get("source_type"):
        ch["source_type"] = parsed.get("source_type", SRC_LIBRARY)

    cur_name = str(ch.get("name", "")).strip()
    if (not cur_name or cur_name.startswith("Channel ")) and parsed.get("suggested_name"):
        ch["name"] = parsed["suggested_name"]

    cur_groups = list(ch.get("groups") or [])
    if not cur_groups or cur_groups == ["Custom"]:
        ch["groups"] = list(parsed.get("groups") or ["Custom"])

    if parsed.get("radio"):
        ch["radio"] = True
        ch["catchup"] = False

    if parsed.get("rules"):
        merged_rules = dict(parsed["rules"])
        merged_rules.update(ch.get("rules") or {})
        ch["rules"] = merged_rules
