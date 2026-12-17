"""Batched Kodi JSON-RPC client for PseudoTV Live MEM Edition."""

from __future__ import annotations

import itertools
from typing import Any

from .constants import DEFAULT_PAGE_LIMIT
from .kodi_compat import execute_jsonrpc

_REQ_COUNTER = itertools.count(1)


class KodiRPC:
    """Fast, batched JSON-RPC helper."""

    @staticmethod
    def call(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": next(_REQ_COUNTER),
            "method": method,
        }
        if params:
            payload["params"] = params
        resp = execute_jsonrpc(payload)
        return resp.get("result", {}) if isinstance(resp, dict) else {}

    @classmethod
    def get_movies(cls, limit: int = DEFAULT_PAGE_LIMIT, start: int = 0) -> list[dict[str, Any]]:
        res = cls.call(
            "VideoLibrary.GetMovies",
            {
                "properties": [
                    "title",
                    "runtime",
                    "plot",
                    "genre",
                    "year",
                    "mpaa",
                    "file",
                    "art",
                    "playcount",
                ],
                "limits": {"start": start, "end": start + limit},
            },
        )
        return res.get("movies", [])

    @classmethod
    def get_episodes(
        cls,
        tvshowid: int | None = None,
        limit: int = DEFAULT_PAGE_LIMIT,
        start: int = 0,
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
            ],
            "limits": {"start": start, "end": start + limit},
        }
        if tvshowid is not None:
            params["tvshowid"] = tvshowid
        res = cls.call("VideoLibrary.GetEpisodes", params)
        return res.get("episodes", [])

    @classmethod
    def get_tvshows(cls, limit: int = DEFAULT_PAGE_LIMIT, start: int = 0) -> list[dict[str, Any]]:
        res = cls.call(
            "VideoLibrary.GetTVShows",
            {
                "properties": ["title", "genre", "year", "mpaa", "art", "plot"],
                "limits": {"start": start, "end": start + limit},
            },
        )
        return res.get("tvshows", [])

    @classmethod
    def get_music_videos(cls, limit: int = DEFAULT_PAGE_LIMIT, start: int = 0) -> list[dict[str, Any]]:
        res = cls.call(
            "VideoLibrary.GetMusicVideos",
            {
                "properties": ["title", "artist", "album", "genre", "runtime", "file", "art", "year"],
                "limits": {"start": start, "end": start + limit},
            },
        )
        return res.get("musicvideos", [])

    @classmethod
    def get_songs(cls, limit: int = DEFAULT_PAGE_LIMIT, start: int = 0) -> list[dict[str, Any]]:
        res = cls.call(
            "AudioLibrary.GetSongs",
            {
                "properties": ["title", "artist", "album", "genre", "duration", "file", "thumbnail", "year"],
                "limits": {"start": start, "end": start + limit},
            },
        )
        return res.get("songs", [])

    @classmethod
    def get_directory(
        cls,
        directory: str,
        media: str = "video",
        limit: int = DEFAULT_PAGE_LIMIT,
    ) -> list[dict[str, Any]]:
        res = cls.call(
            "Files.GetDirectory",
            {
                "directory": directory,
                "media": media,
                "properties": [
                    "title",
                    "showtitle",
                    "season",
                    "episode",
                    "runtime",
                    "duration",
                    "plot",
                    "genre",
                    "year",
                    "mpaa",
                    "file",
                    "art",
                    "playcount",
                ],
                "limits": {"start": 0, "end": limit},
            },
        )
        return res.get("files", [])

    @classmethod
    def get_sources(cls, media: str = "video") -> list[dict[str, Any]]:
        res = cls.call("Files.GetSources", {"media": media})
        return res.get("sources", [])

    @classmethod
    def get_movie_genres(cls) -> list[dict[str, Any]]:
        return cls.call("VideoLibrary.GetGenres", {"type": "movie"}).get("genres", [])

    @classmethod
    def get_tv_genres(cls) -> list[dict[str, Any]]:
        return cls.call("VideoLibrary.GetGenres", {"type": "tvshow"}).get("genres", [])
