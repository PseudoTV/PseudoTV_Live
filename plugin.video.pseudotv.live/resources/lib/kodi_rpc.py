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

"""Batched Kodi JSON-RPC client for PseudoTV Live."""

from __future__ import annotations

import itertools
from collections import OrderedDict
import json
import threading
import time
from typing import Any, ClassVar

from .constants import DEFAULT_PAGE_LIMIT
from .kodi_compat import IN_KODI, execute_jsonrpc, log
from .mem_store import _is_low_ram_soc

_REQ_COUNTER = itertools.count(1)
_SAFE_FILE_FIELDS = [
    "title",
    "file",
    "runtime",
    "duration",
    "plot",
    "genre",
    "year",
    "firstaired",
    "premiered",
    "mpaa",
    "art",
    "thumbnail",
    "playcount",
    "showtitle",
    "season",
    "episode",
]


class KodiRPC:
    """Fast, server-filtered JSON-RPC helper with single-flight read coalescing."""

    _file_fields_cache: list[str] | None = None
    _cache_lock = threading.Lock()
    _read_cache: ClassVar[OrderedDict[str, tuple[float, dict[str, Any]]]] = OrderedDict()
    _inflight: ClassVar[dict[str, threading.Event]] = {}
    _artist_art_cache: ClassVar[dict[str, tuple[float, list[str]]]] = {}
    _CACHE_TTL_SEC = 15.0
    _READ_PREFIXES = (
        "VideoLibrary.Get",
        "AudioLibrary.Get",
        "Files.Get",
        "PVR.Get",
    )

    @classmethod
    def clear_cache(cls) -> None:
        with cls._cache_lock:
            cls._read_cache.clear()

    @classmethod
    def call(cls, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        is_read = method.startswith(cls._READ_PREFIXES)
        cache_key = ""
        if is_read:
            cache_key = f"{method}:{json.dumps(params or {}, sort_keys=True)}"
            while True:
                with cls._cache_lock:
                    hit = cls._read_cache.get(cache_key)
                    if hit is not None and (time.monotonic() - hit[0]) < cls._CACHE_TTL_SEC:
                        cls._read_cache.move_to_end(cache_key)
                        return hit[1]
                    evt = cls._inflight.get(cache_key)
                    if evt is None:
                        evt = threading.Event()
                        cls._inflight[cache_key] = evt
                        break
                evt.wait(timeout=10.0)

        try:
            payload: dict[str, Any] = {
                "jsonrpc": "2.0",
                "id": next(_REQ_COUNTER),
                "method": method,
            }
            if params:
                payload["params"] = params
            resp = execute_jsonrpc(payload)
            if isinstance(resp, dict) and resp.get("error"):
                log(f"JSONRPC {method} error: {resp['error']}", 1)
                result: dict[str, Any] = {}
            else:
                result = resp.get("result", {}) if isinstance(resp, dict) else {}
            if is_read and result:
                with cls._cache_lock:
                    cls._read_cache[cache_key] = (time.monotonic(), result)
                    cls._read_cache.move_to_end(cache_key)
                    while len(cls._read_cache) > 256:
                        cls._read_cache.popitem(last=False)
            return result
        finally:
            if is_read and cache_key:
                with cls._cache_lock:
                    done_evt = cls._inflight.pop(cache_key, None)
                if done_evt is not None:
                    done_evt.set()

    @classmethod
    def get_file_fields(cls) -> list[str]:
        """Discover valid List.Fields.Files from Kodi (excluding slow streamdetails)."""
        if cls._file_fields_cache is not None:
            return cls._file_fields_cache
        res = cls.call(
            "JSONRPC.Introspect",
            {"filter": {"id": "List.Fields.Files", "type": "type"}},
        )
        items = (
            res.get("types", {})
            .get("List.Fields.Files", {})
            .get("items", {})
            .get("enums")
        )
        if isinstance(items, list) and items:
            cls._file_fields_cache = [f for f in items if f != "streamdetails"]
            return cls._file_fields_cache
        cls._file_fields_cache = ["title", "file", "runtime", "duration", "plot", "genre", "year", "firstaired", "premiered", "dateadded", "art", "playcount", "showtitle", "season", "episode"]
        return cls._file_fields_cache

    @classmethod
    def _default_chunk_size(cls) -> int:
        return 50 if _is_low_ram_soc() else 100

    @classmethod
    def _paginated_call(
        cls,
        method: str,
        base_params: dict[str, Any],
        result_key: str | tuple[str, ...],
        limit: int = DEFAULT_PAGE_LIMIT,
        start: int = 0,
        chunk_size: int | None = None,
        meta_out: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch JSON-RPC list in small chunks while preserving server-side sort order."""
        chunk = max(1, int(chunk_size or cls._default_chunk_size()))
        out: list[dict[str, Any]] = []
        offset = max(0, int(start))
        total = 0
        low_ram = _is_low_ram_soc()
        is_random = isinstance(base_params.get("sort"), dict) and base_params["sort"].get("method") == "random"
        seen_files: set[str] | None = set() if is_random else None

        while True:
            remaining = (limit - len(out)) if limit > 0 else chunk
            if limit > 0 and remaining <= 0:
                break
            step = min(chunk, remaining) if limit > 0 else chunk
            params = dict(base_params)
            params["limits"] = {"start": offset, "end": offset + step}
            res = cls.call(method, params)
            if not isinstance(res, dict):
                break
            lim_info = res.get("limits")
            if isinstance(lim_info, dict) and lim_info.get("total") is not None:
                try:
                    total = int(lim_info["total"])
                except (TypeError, ValueError):
                    pass
            if isinstance(result_key, tuple):
                batch: list[dict[str, Any]] = []
                for k in result_key:
                    val = res.get(k)
                    if val:
                        batch = val
                        break
            else:
                batch = res.get(result_key) or []
            if not isinstance(batch, list) or not batch:
                break
            raw_count = len(batch)
            if seen_files is not None:
                deduped: list[dict[str, Any]] = []
                for item in batch:
                    fpath = item.get("file") if isinstance(item, dict) else None
                    if fpath:
                        if fpath in seen_files:
                            continue
                        seen_files.add(fpath)
                    deduped.append(item)
                if not deduped:
                    break
                batch = deduped
            if limit > 0 and len(out) + len(batch) > limit:
                need = limit - len(out)
                out.extend(batch[:need])
                offset += need
                break
            out.extend(batch)
            offset += raw_count
            # Guard against endpoints/VFS plugins that ignore limits and return all items at once
            if raw_count > step:
                break
            if total > 0 and offset >= total:
                break
            if raw_count < step:
                break
            if low_ram:
                time.sleep(0.02)
            elif IN_KODI:
                try:
                    import xbmc  # type: ignore

                    p = xbmc.Player()
                    if p.isPlayingVideo() or p.isPlaying():
                        time.sleep(0.015)
                except Exception:
                    pass

        if meta_out is not None:
            meta_out["next_offset"] = 0 if (total > 0 and offset >= total) else offset
            meta_out["total"] = total
        return out

    @classmethod
    def get_movies(
        cls,
        limit: int = DEFAULT_PAGE_LIMIT,
        start: int = 0,
        kodi_filter: dict[str, Any] | None = None,
        sort: dict[str, Any] | None = None,
        chunk_size: int | None = None,
        meta_out: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "properties": [
                "title",
                "runtime",
                "plot",
                "genre",
                "studio",
                "year",
                "mpaa",
                "file",
                "art",
                "playcount",
                "dateadded",
                "uniqueid",
                "rating",
                "streamdetails",
            ],
        }
        if kodi_filter:
            params["filter"] = kodi_filter
        if sort:
            params["sort"] = sort
        return cls._paginated_call(
            "VideoLibrary.GetMovies",
            params,
            "movies",
            limit=limit,
            start=start,
            chunk_size=chunk_size,
            meta_out=meta_out,
        )

    @classmethod
    def get_episodes(
        cls,
        tvshowid: int | None = None,
        limit: int = DEFAULT_PAGE_LIMIT,
        start: int = 0,
        kodi_filter: dict[str, Any] | None = None,
        sort: dict[str, Any] | None = None,
        chunk_size: int | None = None,
        meta_out: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "properties": [
                "title",
                "showtitle",
                "season",
                "episode",
                "runtime",
                "plot",
                "file",
                "art",
                "playcount",
                "firstaired",
                "dateadded",
            ],
            "sort": sort if sort is not None else {"method": "episode", "order": "ascending"},
        }
        if tvshowid is not None:
            params["tvshowid"] = tvshowid
        if kodi_filter:
            params["filter"] = kodi_filter
        return cls._paginated_call(
            "VideoLibrary.GetEpisodes",
            params,
            "episodes",
            limit=limit,
            start=start,
            chunk_size=chunk_size,
            meta_out=meta_out,
        )

    @classmethod
    def get_tvshows(
        cls,
        limit: int = DEFAULT_PAGE_LIMIT,
        start: int = 0,
        chunk_size: int | None = None,
        meta_out: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        return cls._paginated_call(
            "VideoLibrary.GetTVShows",
            {"properties": ["title", "genre", "studio", "year", "mpaa", "art", "plot", "uniqueid", "rating", "episode"]},
            "tvshows",
            limit=limit,
            start=start,
            chunk_size=chunk_size,
            meta_out=meta_out,
        )

    @classmethod
    def get_tvshow_genres_map(cls) -> dict[str, str]:
        """Return {showtitle_lower: 'Genre1 / Genre2'} cached across episode normalizations."""
        shows = cls.get_tvshows(limit=1000)
        mapping: dict[str, str] = {}
        for sh in shows:
            title = str(sh.get("title") or "").strip().lower()
            genres = sh.get("genre") or []
            if isinstance(genres, (list, tuple)):
                g_str = " / ".join(str(g).strip() for g in genres if str(g).strip())
            else:
                g_str = str(genres).strip()
            if title and g_str:
                mapping[title] = g_str
        return mapping

    @classmethod
    def get_music_videos(
        cls,
        limit: int = DEFAULT_PAGE_LIMIT,
        start: int = 0,
        sort: dict[str, Any] | None = None,
        chunk_size: int | None = None,
        meta_out: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "properties": ["title", "artist", "album", "genre", "runtime", "file", "art", "year", "dateadded", "playcount"],
        }
        if sort and sort.get("method") != "episode":
            params["sort"] = sort
        return cls._paginated_call(
            "VideoLibrary.GetMusicVideos",
            params,
            "musicvideos",
            limit=limit,
            start=start,
            chunk_size=chunk_size,
            meta_out=meta_out,
        )

    @classmethod
    def get_songs(
        cls,
        limit: int = DEFAULT_PAGE_LIMIT,
        start: int = 0,
        sort: dict[str, Any] | None = None,
        kodi_filter: dict[str, Any] | None = None,
        chunk_size: int | None = None,
        meta_out: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "properties": [
                "title",
                "artist",
                "albumartist",
                "displayartist",
                "album",
                "genre",
                "duration",
                "file",
                "thumbnail",
                "fanart",
                "art",
                "year",
                "dateadded",
                "playcount",
            ],
        }
        if sort and sort.get("method") in ("random", "year", "dateadded", "playcount"):
            params["sort"] = sort
        if kodi_filter:
            params["filter"] = kodi_filter
        return cls._paginated_call(
            "AudioLibrary.GetSongs",
            params,
            "songs",
            limit=limit,
            start=start,
            chunk_size=chunk_size,
            meta_out=meta_out,
        )

    @classmethod
    def get_artist_art(cls, artist_name: str, ttl_sec: float = 600.0) -> list[str]:
        """Return deduplicated fanart/backdrop URLs for an artist (cached 10 min)."""
        name = (artist_name or "").strip()
        if not name:
            return []
        key = name.lower()
        now = time.monotonic()
        with cls._cache_lock:
            hit = cls._artist_art_cache.get(key)
            if hit is not None and (now - hit[0]) < ttl_sec:
                return list(hit[1])
        res = cls.call(
            "AudioLibrary.GetArtists",
            {
                "filter": {"field": "artist", "operator": "is", "value": name},
                "properties": ["fanart", "art", "thumbnail"],
                "limits": {"start": 0, "end": 1},
            },
        ) or {}
        artists = res.get("artists") or []
        imgs: list[str] = []
        if artists:
            a = artists[0]
            art = a.get("art") if isinstance(a.get("art"), dict) else {}
            cands = [art.get("fanart", "")]
            cands.extend(art.get(f"fanart{i}", "") for i in range(1, 11))
            cands.extend([a.get("fanart", ""), art.get("banner", ""), art.get("thumb", ""), a.get("thumbnail", "")])
            seen: set[str] = set()
            for u in cands:
                su = str(u or "").strip()
                if su and su not in seen:
                    seen.add(su)
                    imgs.append(su)
        with cls._cache_lock:
            if len(cls._artist_art_cache) >= 64:
                cls._artist_art_cache.clear()
            cls._artist_art_cache[key] = (now, imgs)
        return list(imgs)

    @classmethod
    def get_directory(
        cls,
        directory: str,
        media: str = "video",
        limit: int = DEFAULT_PAGE_LIMIT,
        start: int = 0,
        sort: dict[str, Any] | None = None,
        chunk_size: int | None = None,
        meta_out: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "directory": directory,
            "media": media,
            "properties": cls.get_file_fields(),
        }
        # Omit empty sort so ?xsp= smart playlists preserve their own <order>
        if sort:
            params["sort"] = sort
        return cls._paginated_call(
            "Files.GetDirectory",
            params,
            ("files", "filedetails"),
            limit=limit,
            start=start,
            chunk_size=chunk_size,
            meta_out=meta_out,
        )

    @classmethod
    def get_sources(cls, media: str = "video") -> list[dict[str, Any]]:
        res = cls.call("Files.GetSources", {"media": media})
        return [s for s in (res.get("sources") or []) if isinstance(s, dict) and s.get("file")]

    @classmethod
    def get_movie_genres(cls) -> list[dict[str, Any]]:
        return cls.call("VideoLibrary.GetGenres", {"type": "movie"}).get("genres", [])

    @classmethod
    def get_tv_genres(cls) -> list[dict[str, Any]]:
        return cls.call("VideoLibrary.GetGenres", {"type": "tvshow"}).get("genres", [])

    @classmethod
    def get_music_genres(cls) -> list[dict[str, Any]]:
        return cls.call("AudioLibrary.GetGenres").get("genres", [])

    @classmethod
    def get_tvshow_title_by_id(cls, tvshow_id: int) -> str:
        res = cls.call(
            "VideoLibrary.GetTVShowDetails",
            {"tvshowid": int(tvshow_id), "properties": ["title"]},
        )
        return res.get("tvshowdetails", {}).get("title", "")

    @classmethod
    def get_addons(cls, content: str = "video") -> list[dict[str, Any]]:
        from .constants import ADDON_ID

        by_id: dict[str, dict[str, Any]] = {}
        res = cls.call(
            "Addons.GetAddons",
            {
                "type": "xbmc.python.pluginsource",
                "content": content,
                "enabled": True,
                "properties": ["name", "thumbnail", "summary"],
            },
        )
        for a in res.get("addons", []):
            aid = a.get("addonid")
            if aid and aid != ADDON_ID:
                by_id[aid] = a

        # Fallback: catch plugins that omit content metadata or list pluginsource as secondary extension
        prefix = "plugin.audio." if content in ("audio", "music") else "plugin.video."
        all_res = cls.call(
            "Addons.GetAddons",
            {
                "enabled": True,
                "properties": ["name", "thumbnail", "summary"],
            },
        )
        for a in all_res.get("addons", []):
            aid = a.get("addonid", "")
            if aid.startswith(prefix) and aid != ADDON_ID and aid not in by_id:
                by_id[aid] = a

        return sorted(by_id.values(), key=lambda x: str(x.get("name") or x.get("addonid", "")).lower())

    @classmethod
    def get_resource_addons(cls, kind: str = "all") -> list[dict[str, Any]]:
        """List Kodi image/video resource addons from JSON-RPC and Kodi addon folders."""
        import os
        import xml.etree.ElementTree as ET

        from .kodi_compat import translate_path

        want_img = kind in ("all", "images")
        want_vid = kind in ("all", "videos")
        by_id: dict[str, dict[str, Any]] = {}

        def _classify(aid: str, ext_type: str = "") -> str | None:
            low = aid.lower()
            if low.startswith("resource.videos."):
                return "videos" if want_vid else None
            if low.startswith("resource.images."):
                return "images" if want_img else None
            if ext_type == "kodi.resource.videos":
                return "videos" if want_vid else None
            if ext_type == "kodi.resource.images":
                return "images" if want_img else None
            return None

        # Note: Kodi JSON-RPC Addon.Types only includes kodi.resource.images (not kodi.resource.videos);
        # video resource packs are discovered via untyped Addons.GetAddons and filesystem scan below.
        if want_img:
            res = cls.call(
                "Addons.GetAddons",
                {"type": "kodi.resource.images", "properties": ["name", "thumbnail", "summary", "enabled"]},
            )
            for a in res.get("addons", []):
                aid = a.get("addonid")
                if not aid or aid in by_id:
                    continue
                eff_kind = _classify(aid, "kodi.resource.images")
                if eff_kind:
                    by_id[aid] = {
                        "id": aid,
                        "name": a.get("name") or aid,
                        "summary": a.get("summary") or "",
                        "enabled": bool(a.get("enabled", True)),
                        "type": eff_kind,
                    }

        # Fallback: catch resource.* addons via untyped GetAddons
        all_res = cls.call(
            "Addons.GetAddons",
            {"properties": ["name", "thumbnail", "summary", "enabled"]},
        )
        for a in all_res.get("addons", []):
            aid = a.get("addonid", "")
            if not aid or aid in by_id:
                continue
            rkind = _classify(aid)
            if rkind:
                by_id[aid] = {
                    "id": aid,
                    "name": a.get("name") or aid,
                    "summary": a.get("summary") or "",
                    "enabled": bool(a.get("enabled", True)),
                    "type": rkind,
                }

        # Scan both user and system Kodi addon directories
        for special_root in ("special://home/addons", "special://xbmc/addons", "special://xbmcbinaddons"):
            addons_dir = translate_path(special_root)
            if not addons_dir or not os.path.isdir(addons_dir):
                continue
            try:
                entries = os.listdir(addons_dir)
            except OSError:
                continue
            for entry in entries:
                adir = os.path.join(addons_dir, entry)
                if not os.path.isdir(adir) or entry in by_id:
                    continue
                name = entry
                summary = ""
                ext_type = ""
                axml = os.path.join(adir, "addon.xml")
                if os.path.isfile(axml):
                    try:
                        root = ET.parse(axml).getroot()
                        name = root.attrib.get("name") or entry
                        for ext in root.findall("extension"):
                            pt = ext.attrib.get("point", "")
                            if pt in ("kodi.resource.images", "kodi.resource.videos"):
                                ext_type = pt
                                break
                            if pt == "xbmc.addon.metadata":
                                s_el = ext.find("summary")
                                if s_el is not None and s_el.text:
                                    summary = s_el.text.strip()
                    except Exception:
                        pass
                rkind = _classify(entry, ext_type)
                if rkind:
                    by_id[entry] = {
                        "id": entry,
                        "name": name,
                        "summary": summary,
                        "enabled": True,
                        "type": rkind,
                    }

        return sorted(by_id.values(), key=lambda x: str(x.get("name") or x.get("id", "")).lower())

