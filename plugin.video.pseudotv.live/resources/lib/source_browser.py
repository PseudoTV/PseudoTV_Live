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
from collections import Counter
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
from .kodi_compat import IN_KODI, get_setting, notify, set_setting, translate_path
from .kodi_rpc import KodiRPC
from .predefined import (
    make_mixed_recent_xsp,
    make_movie_genre_xsp,
    make_movie_studio_xsp,
    make_music_genre_xsp,
    make_music_recent_xsp,
    make_network_xsp,
    make_show_xsp,
    make_tv_genre_xsp,
)
from .xsp import build_xsp_url, load_xsp_file

try:
    import xbmc
    import xbmcgui
except ImportError:
    xbmc = None
    xbmcgui = None

GROUP_CATALOG = [
    "Custom",
    "Favorites",
    "Movies",
    "Movie Genres",
    "Movie Studios",
    "TV",
    "TV Networks",
    "TV Shows",
    "TV Genres",
    "Mixed Genres",
    "Mixed Video",
    "Music",
    "Music Genres",
    "Radio",
    "Playlists",
    "Plugin",
    "Directory",
    "UPNP",
    "IPTV",
    "Seasonal",
]

_DBID_PATTERNS = (
    (re.compile(r"^videodb://tvshows/titles/(\d+)/?$", re.I), "tvshow"),
    (re.compile(r"^videodb://movies/genres/(\d+)/?$", re.I), "movie_genre"),
    (re.compile(r"^videodb://tvshows/genres/(\d+)/?$", re.I), "tv_genre"),
    (re.compile(r"^videodb://tvshows/studios/(\d+)/?$", re.I), "tv_studio"),
    (re.compile(r"^videodb://movies/studios/(\d+)/?$", re.I), "movie_studio"),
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
                with open(real_p, "r", encoding="utf-8", errors="replace") as fh:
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


# ---------------------------------------------------------------------------
# Interactive Kodi Dialog Pickers (Sources, Groups, Rules, Logos)
# ---------------------------------------------------------------------------


def _detail_select(
    dlg: Any,
    heading: str,
    entries: list[tuple[str, str]],
    multi: bool = False,
    preselect: list[int] | None = None,
) -> Any:
    """Show a Kodi select/multiselect dialog with 2-line label2 descriptions (useDetails=True)."""
    if not entries or not (IN_KODI and xbmcgui is not None):
        return [] if multi else -1
    liz = [xbmcgui.ListItem(label=lbl, label2=desc) for lbl, desc in entries]
    if multi:
        res = dlg.multiselect(heading, liz, preselect=preselect or [], useDetails=True)
        return res
    return dlg.select(heading, liz, useDetails=True)


def _pick_from_catalog(
    heading: str,
    entries: list[str] | list[tuple[str, str]],
    multi: bool = True,
    default_help: str = "Select item to include in channel.\nCombine multiple selections if desired.",
) -> list[str]:
    if not entries or not (IN_KODI and xbmcgui is not None):
        return []
    dlg = xbmcgui.Dialog()
    pairs: list[tuple[str, str]] = [
        (e, default_help) if isinstance(e, str) else e for e in entries
    ]
    if multi:
        idxs = _detail_select(dlg, heading, pairs, multi=True)
        return [pairs[i][0] for i in (idxs or []) if 0 <= i < len(pairs)]
    idx = _detail_select(dlg, heading, pairs, multi=False)
    return [pairs[idx][0]] if idx >= 0 else []


def _walk_directory_tree(dlg: Any, root_url: str, title: str, media: str = "video") -> str | None:
    """Walk plugin:// or directory paths on demand via Files.GetDirectory."""
    stack: list[tuple[str, str]] = [(root_url, title)]
    while stack:
        cur_path, cur_title = stack[-1]
        entries = KodiRPC.get_directory(cur_path, media=media, limit=250)
        dirs = [e for e in entries if e.get("filetype") == "directory" and e.get("file")]
        files = [e for e in entries if e.get("filetype") != "directory" and e.get("file")]

        menu: list[tuple[str, str]] = []
        actions: list[tuple[str, str, str]] = []
        # Allow selecting current folder once inside a subfolder or when root has playable files
        if len(stack) > 1 or files or not cur_path.startswith("plugin://"):
            menu.append(("[B][COLOR=FF2EA043]+ Select This Folder[/COLOR][/B]", f"Use all items in:\n{cur_path[:72]}"))
            actions.append(("select", cur_path, cur_title))
        if len(stack) > 1:
            menu.append(("[.. Back]", f"Return to parent folder:\n{stack[-2][1]}"))
            actions.append(("back", "", ""))
        for d in dirs:
            lbl = str(d.get("label") or d.get("title") or d["file"])
            menu.append((f"[Folder] {lbl}", f"Open folder to browse subfolders & files\n{d['file'][:72]}"))
            actions.append(("dir", d["file"], lbl))
        for f in files:
            lbl = str(f.get("label") or f.get("title") or f["file"])
            menu.append((f"[File] {lbl}", f"Use this media item as source\n{f['file'][:72]}"))
            actions.append(("file", f["file"], lbl))

        if not menu:
            notify("PseudoTV Live", f"No items found in {cur_title}")
            return None
        idx = _detail_select(dlg, f"Browse: {cur_title}", menu)
        if idx < 0:
            return None
        kind, target, lbl = actions[idx]
        if kind == "back":
            stack.pop()
        elif kind == "dir":
            stack.append((target, lbl))
        else:
            return target
    return None


def _browse_single_source_category(dlg: Any) -> dict[str, Any] | None:
    categories = [
        ("TV Shows (24/7 Series)", "Build a dedicated 24/7 marathon channel\nfor one or more TV series in your library."),
        ("TV Networks / Studios", "Group shows by broadcast network or studio\nwith automatic episode interleaving."),
        ("TV Genres", "Stream TV episodes matching selected genres\nfrom your Kodi VideoLibrary."),
        ("Movie Genres", "Stream movies matching selected genres\nfrom your Kodi VideoLibrary."),
        ("Movie Studios", "Build a studio showcase channel (e.g. Pixar,\nA24, Marvel) from your movie library."),
        ("Library Presets", "Quick-pick All Movies, All TV, Recently Added,\n365-Day Seasonal, or Music Radio."),
        ("Smart Playlists (.xsp)", "Use an existing Kodi .xsp smart playlist\nwith server-filtered JSON-RPC queries."),
        ("Custom Smart Filter Builder", "Create an inline dynamic ?xsp= filter\nby genre and release year."),
        ("Music Genres & Radio", "Create an audio-only Radio channel\nfrom your Kodi MusicLibrary genres."),
        ("Video & Music Add-ons (plugin://)", "Browse any installed Kodi video or audio\nplugin add-on folder as a channel source."),
        ("Folders & Network Shares (SMB / NFS / UPnP)", "Browse local folders, SMB/NFS shares,\nor UPnP media servers directly."),
        ("IPTV M3U / STRM / Stream URL", "Import an .m3u/.m3u8 playlist, .strm file,\nor direct http(s) live stream URL."),
        ("Trakt Public Lists & Trending", "Build channels from Trakt trending/popular\nor public lists matched by IMDb/TMDB/TVDB ID."),
    ]
    cat_idx = _detail_select(dlg, "Select Channel Source Type", categories)
    if cat_idx < 0:
        return None

    # 0. TV Shows
    if cat_idx == 0:
        shows = sorted({s.get("title", "") for s in KodiRPC.get_tvshows(limit=500) if s.get("title")})
        picked = _pick_from_catalog(
            "Select TV Show(s)",
            [(sh, f"24/7 series episodes for {sh}\nPortable dynamic ?xsp= query.") for sh in shows],
            multi=True,
        )
        if not picked:
            return None
        paths: list[str] = []
        for sh in picked:
            paths.extend(make_show_xsp(sh))
        name = f"{picked[0]} 24/7" if len(picked) == 1 else f"{picked[0]} & More"
        order = "episode" if len(picked) == 1 else "interleave"
        return {
            "paths": paths,
            "source_type": SRC_PREDEFINED,
            "suggested_name": name,
            "groups": ["TV Shows", "TV"],
            "radio": False,
            "rules": {"order": order},
        }

    # 1. TV Networks
    if cat_idx == 1:
        counts: Counter[str] = Counter()
        for s in KodiRPC.get_tvshows(limit=500):
            for st in s.get("studio") or []:
                if st:
                    counts[st] += 1
        nets = [st for st, _ in counts.most_common(200)]
        net_entries = [(st, f"{counts[st]} TV show(s) in library\nInterleaves episodes across series.") for st in nets]
        idxs = _detail_select(dlg, "Select TV Network(s)", net_entries, multi=True) if net_entries else None
        if not idxs:
            return None
        picked = [nets[i] for i in idxs]
        paths = []
        for net in picked:
            paths.extend(make_network_xsp(net))
        return {
            "paths": paths,
            "source_type": SRC_PREDEFINED,
            "suggested_name": " / ".join(picked[:2]),
            "groups": ["TV Networks", "TV"],
            "radio": False,
            "rules": {"order": "interleave"},
        }

    # 2. TV Genres
    if cat_idx == 2:
        genres = sorted({g.get("label", "") for g in KodiRPC.get_tv_genres() if g.get("label")})
        picked = _pick_from_catalog(
            "Select TV Genre(s)",
            [(g, f"All TV episodes tagged '{g}'\nScheduled with show interleaving.") for g in genres],
            multi=True,
        )
        if not picked:
            return None
        paths = []
        for g in picked:
            paths.extend(make_tv_genre_xsp(g))
        return {
            "paths": paths,
            "source_type": SRC_PREDEFINED,
            "suggested_name": f"{picked[0]} TV",
            "groups": ["TV Genres", "TV"] + picked[:2],
            "radio": False,
            "rules": {"order": "interleave"},
        }

    # 3. Movie Genres
    if cat_idx == 3:
        genres = sorted({g.get("label", "") for g in KodiRPC.get_movie_genres() if g.get("label")})
        picked = _pick_from_catalog(
            "Select Movie Genre(s)",
            [(g, f"All movies tagged '{g}'\nScheduled in random rotation.") for g in genres],
            multi=True,
        )
        if not picked:
            return None
        paths = []
        for g in picked:
            paths.extend(make_movie_genre_xsp(g))
        return {
            "paths": paths,
            "source_type": SRC_PREDEFINED,
            "suggested_name": f"{picked[0]} Movies",
            "groups": ["Movie Genres", "Movies"] + picked[:2],
            "radio": False,
            "rules": {"order": "random"},
        }

    # 4. Movie Studios
    if cat_idx == 4:
        counts = Counter()
        for m in KodiRPC.get_movies(limit=500):
            for st in m.get("studio") or []:
                if st:
                    counts[st] += 1
        studios = [st for st, _ in counts.most_common(200)]
        picked = _pick_from_catalog(
            "Select Movie Studio(s)",
            [(st, f"{counts[st]} movie(s) in library\nPlays studio catalog in random order.") for st in studios],
            multi=True,
        )
        if not picked:
            return None
        paths = []
        for st in picked:
            paths.extend(make_movie_studio_xsp(st))
        return {
            "paths": paths,
            "source_type": SRC_PREDEFINED,
            "suggested_name": picked[0],
            "groups": ["Movie Studios", "Movies"],
            "radio": False,
            "rules": {"order": "random"},
        }

    # 5. Library Presets
    if cat_idx == 5:
        presets = [
            ("All Movies", "Shuffle every movie in Kodi VideoLibrary\nIdeal for a general cinema channel.", ["movies"], SRC_LIBRARY, ["Movies"], False, {"order": "random"}),
            ("All TV Episodes", "Interleave episodes across all TV shows\nBalanced round-robin rotation.", ["episodes"], SRC_LIBRARY, ["TV"], False, {"order": "interleave"}),
            ("Recently Added Video", "Newest movies and TV episodes added\nKept fresh on every guide rebuild.", make_mixed_recent_xsp(), SRC_PREDEFINED, ["Mixed Video"], False, {"order": "interleave"}),
            ("365-Day Seasonal & Pop-Culture Channel", "Rotates themes daily (holidays, Friday 13th)\nAutomatically cascades if matches are low.", ["seasonal://auto"], SRC_SEASONAL, ["Seasonal"], False, {"order": "interleave"}),
            ("Music Videos", "All music videos from Kodi VideoLibrary\nShuffled continuous playback.", ["musicvideos"], SRC_LIBRARY, ["Music"], False, {"order": "random"}),
            ("Recently Added Music (Radio)", "Audio-only Radio channel of recent songs\nRoutes to Kodi's Radio PVR section.", make_music_recent_xsp(), SRC_PREDEFINED, ["Radio", "Music"], True, {"order": "random"}),
        ]
        p_idx = _detail_select(dlg, "Select Library Preset", [(p[0], p[1]) for p in presets])
        if p_idx < 0:
            return None
        pname, _pdesc, ppaths, pstype, pgroups, pradio, prules = presets[p_idx]
        return {
            "paths": ppaths,
            "source_type": pstype,
            "suggested_name": pname,
            "groups": pgroups,
            "radio": pradio,
            "rules": prules,
        }

    # 6. Smart Playlists (.xsp)
    if cat_idx == 6:
        found: list[tuple[str, str, str]] = []
        for sub in ("video", "music"):
            folder = translate_path(f"special://profile/playlists/{sub}")
            if os.path.isdir(folder):
                for fn in sorted(os.listdir(folder)):
                    if fn.lower().endswith(".xsp"):
                        full = os.path.join(folder, fn)
                        spec = load_xsp_file(full)
                        label = f"[{'Music' if sub == 'music' else 'Video'}] {(spec or {}).get('name') or fn}"
                        found.append((label, f"Smart Playlist ({sub})\n{full}", full))
        entries = [(f[0], f[1]) for f in found] + [
            ("[Browse for .xsp file...]", "Pick a custom .xsp file from disk\nor network share.")
        ]
        s_idx = _detail_select(dlg, "Select Smart Playlist", entries)
        if s_idx < 0:
            return None
        if s_idx < len(found):
            return parse_and_normalize_path(found[s_idx][2])
        browsed = dlg.browse(1, "Select .xsp Smart Playlist", "files", ".xsp", False, False, "special://profile/playlists/video/")
        return parse_and_normalize_path(browsed) if browsed else None

    # 7. Custom Smart Filter Builder
    if cat_idx == 7:
        m_idx = _detail_select(
            dlg,
            "Media Type",
            [
                ("Movies", "Filter Kodi movies by genre and year\nGenerates a portable ?xsp= query."),
                ("TV Episodes", "Filter Kodi TV episodes by genre and year\nGenerates a portable ?xsp= query."),
            ],
        )
        if m_idx < 0:
            return None
        is_movies = m_idx == 0
        base_db = "videodb://movies/titles/" if is_movies else "videodb://tvshows/titles/-1/-1/-1/"
        mtype = "movies" if is_movies else "episodes"
        and_clauses: list[dict[str, Any]] = []
        genre_val = dlg.input("Filter by Genre (blank for any)")
        if genre_val:
            and_clauses.append({"field": "genre", "operator": "contains", "value": [genre_val]})
        year_val = dlg.input("Minimum Year (e.g. 1990, blank for any)")
        if year_val and year_val.isdigit():
            and_clauses.append({"field": "year", "operator": "greaterthan", "value": [str(int(year_val) - 1)]})
        url = build_xsp_url(
            base_db,
            mtype,
            and_rules=and_clauses or None,
            order_method="random" if is_movies else "episode",
        )
        sname = f"{genre_val or 'Custom'} {'Movies' if is_movies else 'TV'}"
        return {
            "paths": [url],
            "source_type": SRC_PREDEFINED,
            "suggested_name": sname.strip(),
            "groups": ["Custom"],
            "radio": False,
            "rules": {"order": "random" if is_movies else "interleave"},
        }

    # 8. Music Genres & Radio
    if cat_idx == 8:
        genres = sorted({g.get("label", "") for g in KodiRPC.get_music_genres() if g.get("label")})
        picked = _pick_from_catalog(
            "Select Music Genre(s)",
            [(g, f"Audio Radio station for '{g}'\nPlays in Kodi's Radio PVR section.") for g in genres],
            multi=True,
        )
        if not picked:
            return None
        paths = []
        for g in picked:
            paths.extend(make_music_genre_xsp(g))
        return {
            "paths": paths,
            "source_type": SRC_PREDEFINED,
            "suggested_name": f"{picked[0]} Radio",
            "groups": ["Music Genres", "Music", "Radio"],
            "radio": True,
            "rules": {"order": "random"},
        }

    # 9. Video & Music Add-ons (plugin://)
    if cat_idx == 9:
        v_addons = [(a, "video") for a in KodiRPC.get_addons("video")]
        a_addons = [(a, "music") for a in KodiRPC.get_addons("audio")]
        addons = v_addons + a_addons
        if not addons:
            browsed = dlg.browse(0, "Select Plugin Directory", "video")
            return parse_and_normalize_path(browsed) if browsed else None
        addon_entries = [
            (
                a.get("name", a["addonid"]),
                f"ID: {a['addonid']} ({media})\n{(a.get('summary') or 'Walk add-on folders on demand.')[:75]}",
            )
            for a, media in addons
        ]
        a_idx = _detail_select(dlg, "Select Add-on to Browse", addon_entries)
        if a_idx < 0:
            return None
        chosen_addon, media = addons[a_idx]
        aid = chosen_addon["addonid"]
        aname = chosen_addon.get("name", aid)
        root_url = f"plugin://{aid}/"
        picked_path = _walk_directory_tree(dlg, root_url, aname, media=media)
        return parse_and_normalize_path(picked_path) if picked_path else None

    # 10. Folders & Network Shares (SMB / NFS / UPnP / Local)
    if cat_idx == 10:
        browsed = dlg.browse(0, "Select Media Folder", "video")
        return parse_and_normalize_path(browsed) if browsed else None

    # 11. IPTV M3U / STRM / Stream URL
    if cat_idx == 11:
        sub_idx = _detail_select(
            dlg,
            "IPTV / Stream Source",
            [
                ("Browse Basic Playlist (.m3u/.pls/.cue/.strm)", "Select a local or network playlist\n(.m3u, .m3u8, .pls, .cue, .strm)."),
                ("Enter Stream or M3U URL", "Paste an http(s):// live stream\nor remote M3U playlist URL."),
            ],
        )
        if sub_idx == 0:
            browsed = dlg.browse(1, "Select Basic Playlist File", "files", ".m3u|.m3u8|.pls|.cue|.strm")
            return parse_and_normalize_path(browsed) if browsed else None
        if sub_idx == 1:
            url = dlg.input("Enter http(s):// Stream or M3U URL")
            return parse_and_normalize_path(url) if url else None

    # 12. Trakt Public Lists & Trending
    if cat_idx == 12:
        t_opts = [
            ("Trakt Trending Movies", "Match currently trending Trakt movies\nagainst your local Kodi library.", "trakt://trending/movies", "Trending Movies"),
            ("Trakt Popular Movies", "Match popular Trakt movies\nagainst your local Kodi library.", "trakt://popular/movies", "Popular Movies"),
            ("Trakt Trending TV Shows", "Match currently trending Trakt series\nagainst your local Kodi library.", "trakt://trending/shows", "Trending TV"),
            ("Trakt Popular TV Shows", "Match popular Trakt TV shows\nagainst your local Kodi library.", "trakt://popular/shows", "Popular TV"),
            ("Enter Public Trakt List URL", "Paste a trakt.tv/users/.../lists/... URL\nto cross-match against your library.", "", ""),
        ]
        t_idx = _detail_select(dlg, "Trakt Public Lists (No Login Needed)", [(o[0], o[1]) for o in t_opts])
        if t_idx < 0:
            return None
        t_path, t_name = t_opts[t_idx][2], t_opts[t_idx][3]
        if not t_path:
            t_path = dlg.input("Enter Public Trakt List URL (https://trakt.tv/users/.../lists/...)")
            if not t_path:
                return None
            t_name = t_path.rstrip("/").split("/")[-1].replace("-", " ").title()
        return {
            "paths": [t_path],
            "source_type": "trakt",
            "suggested_name": t_name,
            "groups": ["Movies" if "movie" in t_path else "TV Shows"],
            "radio": False,
            "rules": {"order": "interleave" if "show" in t_path else "random"},
        }

    return None


def _confirm_reachable_source(dlg: Any, parsed: dict[str, Any]) -> bool:
    """Warn the user if the chosen source yields no reachable media items."""
    from .sources import fetch_source_items

    paths = parsed.get("paths") or []
    sample = fetch_source_items(parsed.get("source_type", "library"), paths, limit=1)
    if sample:
        return True
    pick_other = dlg.yesno(
        "No Reachable Media Found",
        f"No reachable media was found at:\n{paths[0]}\n\nResults will not show in the EPG. Choose another path?",
    )
    return not pick_other


def interactive_edit_paths(ch: dict[str, Any]) -> bool:
    """Multi-path source editor dialog allowing adding, combining, or removing sources."""
    if not (IN_KODI and xbmcgui is not None):
        return False
    dlg = xbmcgui.Dialog()
    changed = False

    while True:
        paths = list(ch.get("source_paths") or [])
        options: list[tuple[str, str]] = [
            ("[B][COLOR=FF2EA043]+ Add Source...[/COLOR][/B]", "Browse library, Smart Playlists, add-ons,\nfolders, or IPTV URLs to add.")
        ]
        if paths:
            options.append(("[B][COLOR=FF58A6FF]Done (Keep Sources)[/COLOR][/B]", f"Keep all {len(paths)} configured source(s)\nand return to channel editor."))
        for i, p in enumerate(paths, 1):
            options.append((f"{i}. {describe_path(p)}", f"Click to remove or replace source #{i}\n{p[:70]}"))

        idx = _detail_select(dlg, f"Sources for {ch.get('name', 'Channel')}", options)
        if idx < 0:
            break
        if idx == 0:
            parsed = _browse_single_source_category(dlg)
            if parsed and parsed.get("paths"):
                if not _confirm_reachable_source(dlg, parsed):
                    continue
                apply_parsed_source_to_channel(ch, parsed, append=bool(paths))
                changed = True
                if not paths:
                    break
        elif paths and idx == 1:
            break
        else:
            p_idx = idx - (2 if paths else 1)
            if 0 <= p_idx < len(paths):
                act = _detail_select(
                    dlg,
                    describe_path(paths[p_idx]),
                    [
                        ("Remove This Source", "Delete this source from the channel.\nOther combined sources remain intact."),
                        ("Replace This Source", "Pick a new source to take this slot's place.\nUpdates channel lineup on save."),
                        ("Cancel", "Keep this source unchanged."),
                    ],
                )
                if act == 0:
                    paths.pop(p_idx)
                    ch["source_paths"] = paths
                    changed = True
                elif act == 1:
                    parsed = _browse_single_source_category(dlg)
                    if parsed and parsed.get("paths"):
                        if not _confirm_reachable_source(dlg, parsed):
                            continue
                        paths.pop(p_idx)
                        ch["source_paths"] = paths
                        apply_parsed_source_to_channel(ch, parsed, append=True)
                        changed = True

    return changed


def interactive_edit_groups(ch: dict[str, Any]) -> bool:
    """Multi-select group picker with custom User_Groups creation."""
    if not (IN_KODI and xbmcgui is not None):
        return False
    dlg = xbmcgui.Dialog()
    cur_groups = [g for g in (ch.get("groups") or []) if g]
    user_groups = [g.strip() for g in get_setting("User_Groups", "").split("|") if g.strip()]
    all_groups = sorted(set(GROUP_CATALOG + user_groups + cur_groups))
    entries: list[tuple[str, str]] = [
        ("[+ Add Custom Group...]", "Create a new custom PVR group name\nand save it to your user groups list.")
    ] + [
        (g, f"Assign channel to '{g}' PVR group\nVisible in Kodi TV Guide group filter.")
        for g in all_groups
    ]
    preselect = [i + 1 for i, g in enumerate(all_groups) if g in cur_groups]

    selected = _detail_select(dlg, "Select Channel Groups", entries, multi=True, preselect=preselect)
    if selected is None:
        return False
    if 0 in selected:
        new_g = dlg.input("New Custom Group Name")
        if new_g and new_g.strip():
            ng = new_g.strip()
            if ng not in user_groups:
                user_groups.append(ng)
                set_setting("User_Groups", "|".join(user_groups))
            if ng not in cur_groups:
                cur_groups.append(ng)
            ch["groups"] = cur_groups
            return interactive_edit_groups(ch)

    chosen = [all_groups[i - 1] for i in selected if i > 0]
    ch["groups"] = chosen or ["Custom"]
    return True


def interactive_edit_rules(ch: dict[str, Any]) -> bool:
    """Structured interactive Rule & Filler editor with 2-line help descriptions."""
    if not (IN_KODI and xbmcgui is not None):
        return False
    dlg = xbmcgui.Dialog()
    rules = dict(ch.get("rules") or {})
    changed = False

    while True:
        order = rules.get("order", "default")
        exc_w = "Yes" if rules.get("exclude_watched") else "No"
        rmax = rules.get("rating_max") or "Any"
        grid = f"{rules.get('grid_align_min')}m" if rules.get("grid_align_min") else "Off"
        blk = str(rules.get("interleave_count") or rules.get("marathon_count") or 1)
        kw_in = rules.get("keyword_include") or "None"
        fillers = ch.get("filler_mode") or "Global/Off"
        vig = rules.get("vignette") or ("mst3k" if rules.get("mst3k") else "Off")
        pin = "Set" if rules.get("pin_lock") else "Off"
        space = str(rules.get("programme_spacing") or 0)
        mdays = str(rules.get("min_days") or "Global")
        pflags = [
            k
            for k, lbl in (
                ("force_subtitles", "Subs"),
                ("disable_trakt", "NoTrakt"),
                ("rollback_watched", "Rollback"),
                ("info_on_change", "Info"),
                ("hide_channel", "Hidden"),
            )
            if rules.get(k)
        ]
        pflag_txt = ", ".join(pflags) if pflags else "Default"

        menu: list[tuple[str, str]] = [
            (f"Playback Order: [B]{order}[/B]", "Choose how items are sequenced:\nrandom, interleave, episode, marathon, etc."),
            (f"Interleave / Marathon Block Size: [B]{blk}[/B]", "Number of consecutive episodes per show\nbefore rotating to the next series."),
            (f"Exclude Watched Media: [B]{exc_w}[/B]", "Skip movies/episodes with playcount > 0\nso only unwatched content airs."),
            (f"Max Content Rating: [B]{rmax}[/B]", "Block programmes above this MPAA/TV rating\n(e.g. PG or PG-13 for family channels)."),
            (f"TV Grid Alignment / Padding: [B]{grid}[/B]", "Align programme start times to 15/30/60m\nboundaries using commercials or padding."),
            (f"Keyword Filter (Include): [B]{kw_in}[/B]", "Only keep items whose title, path, or plot\ncontains this keyword."),
            (f"Fillers (Bumpers / Ads / Trailers): [B]{fillers}[/B]", "Insert bumpers, MPAA ratings, trailers,\nor commercials between programmes."),
            (f"Minimum Repeat Spacing: [B]{space} slots[/B]", "Prevent the same show from repeating within\nN consecutive schedule slots."),
            (f"CRT / Vignette / MST3K Overlay: [B]{vig}[/B]", "Apply CRT scanlines, vignette, or MST3K\nsilhouette overlay during playback."),
            (f"Channel PIN Lock: [B]{pin}[/B]", "Require a 4-digit PIN before playing\nthis channel from the TV Guide."),
            (f"Player & Visibility Flags: [B]{pflag_txt}[/B]", "Toggle subtitles, Trakt exclusion, watched\nrollback, info banner, or hide from M3U/XMLTV."),
            (f"Min Guide Days Override: [B]{mdays}[/B]", "Override global minimum EPG schedule days\nbuilt ahead for this channel."),
            ("[Clear All Rules]", "Reset all rules and per-channel fillers\nback to default behavior."),
            ("[Done]", "Return to the channel editor."),
        ]
        idx = _detail_select(dlg, f"Rules — {ch.get('name', 'Channel')}", menu)
        if idx < 0 or idx == 13:
            break
        if idx == 0:
            orders = [
                ("default", "Keep original source order\nas returned by Kodi or playlist."),
                ("random", "Shuffle all items randomly\non each channel rebuild."),
                ("interleave", "Alternate round-robin across shows\nso episodes never bunch together."),
                ("episode", "Play episodes strictly in Season/Episode\nnumerical order."),
                ("series_marathon", "Play multi-episode blocks per show\nbefore switching to the next show."),
                ("unwatched_first", "Prioritize unwatched items first,\nfollowed by watched items."),
                ("recent_first", "Play newest additions to your library\nfirst by date added."),
                ("year", "Sort chronologically by release year\nfrom oldest to newest."),
            ]
            o_idx = _detail_select(dlg, "Select Playback Order", orders)
            if o_idx >= 0:
                rules["order"] = orders[o_idx][0]
                changed = True
        elif idx == 1:
            val = dlg.numeric(0, "Episodes per Show Block (1-20)", blk)
            if val and val.isdigit():
                n = max(1, min(20, int(val)))
                rules["interleave_count"] = n
                rules["marathon_count"] = n
                changed = True
        elif idx == 2:
            rules["exclude_watched"] = not bool(rules.get("exclude_watched"))
            changed = True
        elif idx == 3:
            ratings = [
                ("Any", "No rating restriction; allow all titles."),
                ("G", "Allow G / TV-Y / TV-G rated content only."),
                ("PG", "Allow up to PG / TV-PG rated content."),
                ("PG-13", "Allow up to PG-13 / TV-14 rated content."),
                ("TV-14", "Allow up to TV-14 / PG-13 rated content."),
                ("R", "Allow up to R / TV-MA rated content."),
            ]
            r_idx = _detail_select(dlg, "Maximum Content Rating", ratings)
            if r_idx >= 0:
                if r_idx == 0:
                    rules.pop("rating_max", None)
                else:
                    rules["rating_max"] = ratings[r_idx][0]
                changed = True
        elif idx == 4:
            grids = [
                ("Off", "Pack programmes back-to-back\nwith exact runtime durations.", 0),
                ("15 Minutes", "Pad slots to :00, :15, :30, :45\nusing commercials or slot padding.", 15),
                ("30 Minutes", "Pad slots to :00 and :30\nfor classic broadcast TV guide alignment.", 30),
                ("60 Minutes", "Pad slots to top-of-the-hour (:00)\nfor hourly movie/special blocks.", 60),
            ]
            g_idx = _detail_select(dlg, "TV Grid Slot Alignment", [(g[0], g[1]) for g in grids])
            if g_idx >= 0:
                g_val = grids[g_idx][2]
                if g_val == 0:
                    rules.pop("grid_align_min", None)
                else:
                    rules["grid_align_min"] = g_val
                changed = True
        elif idx == 5:
            kw = dlg.input("Require Keyword in Title/Plot (blank to clear)", defaultt=rules.get("keyword_include", ""))
            if kw is not None:
                if kw.strip():
                    rules["keyword_include"] = kw.strip()
                else:
                    rules.pop("keyword_include", None)
                changed = True
        elif idx == 6:
            f_opts = [
                ("bumper", "Play short channel bumpers before shows\nfrom resource packs or User_Folder."),
                ("rating", "Play MPAA/TV rating cards matching\neach programme's rating."),
                ("trailer", "Insert movie trailers after programmes\nfrom trailers folder or library."),
                ("commercial", "Insert classic commercials after shows\nand during TV grid padding."),
            ]
            cur_f = {x.strip() for x in (ch.get("filler_mode") or "").split(",") if x.strip()}
            pre = [i for i, (name, _d) in enumerate(f_opts) if name in cur_f]
            f_sel = _detail_select(dlg, "Select Channel Fillers", f_opts, multi=True, preselect=pre)
            if f_sel is not None:
                ch["filler_mode"] = ",".join(f_opts[i][0] for i in f_sel)
                changed = True
        elif idx == 7:
            val = dlg.numeric(0, "Min Slots Before Same Show Repeats (0-20)", space)
            if val is not None and str(val).isdigit():
                n = int(val)
                if n <= 0:
                    rules.pop("programme_spacing", None)
                else:
                    rules["programme_spacing"] = min(20, n)
                changed = True
        elif idx == 8:
            v_opts = [
                ("Off", "No screen vignette or silhouette overlay."),
                ("scanlines", "Subtle retro CRT scanlines overlay\nacross fullscreen video playback."),
                ("vignette", "Darkened CRT corner vignette overlay\nacross fullscreen video playback."),
                ("mst3k", "Classic theater-seat silhouette overlay\nacross the bottom of playback."),
            ]
            v_idx = _detail_select(dlg, "CRT / Vignette / MST3K Overlay", v_opts)
            if v_idx >= 0:
                if v_idx == 0:
                    rules.pop("vignette", None)
                    rules.pop("mst3k", None)
                else:
                    rules["vignette"] = v_opts[v_idx][0]
                    if v_opts[v_idx][0] == "mst3k":
                        rules["mst3k"] = True
                    else:
                        rules.pop("mst3k", None)
                changed = True
        elif idx == 9:
            pin_val = dlg.numeric(0, "Enter 4-Digit PIN (blank/0 to clear)", "")
            if pin_val and str(pin_val) != "0":
                rules["pin_lock"] = str(pin_val).strip()
            else:
                rules.pop("pin_lock", None)
            changed = True
        elif idx == 10:
            flag_opts = [
                ("force_subtitles", "Force Subtitles On", "Automatically enable subtitles whenever\nplayback starts on this channel."),
                ("disable_trakt", "Disable Trakt Scrobbling", "Set script.trakt.exclude during playback\nso channel surfing does not scrobble."),
                ("rollback_watched", "Rollback Watched State", "Restore original playcount and resume point\nafter channel playback stops."),
                ("info_on_change", "Show Info Banner on Tune", "Display programme info overlay briefly\nwhen tuning into this channel."),
                ("hide_channel", "Hide from M3U & XMLTV", "Keep channel in config/backup but omit\nfrom served IPTV Simple M3U and XMLTV."),
            ]
            pre = [i for i, (k, _l, _d) in enumerate(flag_opts) if rules.get(k)]
            sel = _detail_select(
                dlg,
                "Player & Visibility Flags",
                [(lbl, desc) for _k, lbl, desc in flag_opts],
                multi=True,
                preselect=pre,
            )
            if sel is not None:
                sel_set = set(sel)
                for i, (k, _l, _d) in enumerate(flag_opts):
                    if i in sel_set:
                        rules[k] = True
                    else:
                        rules.pop(k, None)
                changed = True
        elif idx == 11:
            val = dlg.numeric(0, "Min Guide Days (1-14, 0 for global)", str(rules.get("min_days") or 0))
            if val is not None and str(val).isdigit():
                n = int(val)
                if n <= 0:
                    rules.pop("min_days", None)
                else:
                    rules["min_days"] = min(14, n)
                changed = True
        elif idx == 12:
            rules.clear()
            ch["filler_mode"] = ""
            changed = True

    if changed:
        ch["rules"] = rules
    return changed
