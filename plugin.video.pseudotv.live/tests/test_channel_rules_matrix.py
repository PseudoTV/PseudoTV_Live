"""End-to-end tests for channel rules, filters, interleaving, sorting, and schedule output."""

from __future__ import annotations

from unittest.mock import patch

from resources.lib.rules import apply_rules
from resources.lib.scheduler import build_schedule
from resources.lib.sources import fetch_source_items


def _sample_items():
    return [
        {
            "title": "Show Alpha",
            "subtitle": "Pilot",
            "plot": "First space mission",
            "path": "/tv/alpha/s01e01.mkv",
            "duration": 1800,
            "genre": "Sci-Fi / Action",
            "meta": {"season": 1, "episode": 1, "year": 2020, "playcount": 1, "mpaa": "TV-PG", "dateadded": "2024-01-01", "rating": 8.1},
            "flags": 2,
        },
        {
            "title": "Show Alpha",
            "subtitle": "Sequel",
            "plot": "Second space mission",
            "path": "/tv/alpha/s01e02.mkv",
            "duration": 1800,
            "genre": "Sci-Fi / Action",
            "meta": {"season": 1, "episode": 2, "year": 2020, "playcount": 0, "mpaa": "TV-PG", "dateadded": "2024-01-02", "rating": 8.4},
            "flags": 2,
        },
        {
            "title": "Show Beta",
            "subtitle": "Opening",
            "plot": "Comedy episode",
            "path": "/tv/beta/s01e01.mkv",
            "duration": 1200,
            "genre": "Comedy",
            "meta": {"season": 1, "episode": 1, "year": 2023, "playcount": 0, "mpaa": "TV-14", "dateadded": "2024-03-01", "rating": 7.5},
            "flags": 2,
        },
        {
            "title": "Show Beta",
            "subtitle": "Finale",
            "plot": "Comedy finale",
            "path": "/tv/beta/s01e02.mkv",
            "duration": 2400,
            "genre": "Comedy",
            "meta": {"season": 1, "episode": 2, "year": 2023, "playcount": 1, "mpaa": "TV-MA", "dateadded": "2024-03-05", "rating": 6.2},
            "flags": 2,
        },
        {
            "title": "Bonus Featurette",
            "subtitle": "Behind the Scenes",
            "plot": "Extras clip",
            "path": "/tv/alpha/extras/behind_the_scenes.mkv",
            "duration": 600,
            "genre": "Sci-Fi",
            "meta": {"season": 0, "episode": 1, "year": 2020, "playcount": 0, "mpaa": "TV-G", "dateadded": "2024-04-01", "rating": 5.0},
            "flags": 2,
        },
    ]


def test_rules_hygiene_and_metadata_filters():
    items = _sample_items()
    # Default hygiene excludes extras and specials
    clean = apply_rules(items, {})
    assert "/tv/alpha/extras/behind_the_scenes.mkv" not in [i["path"] for i in clean]

    # Genre, rating, year, duration, watched, and multi-keyword filters
    filtered = apply_rules(
        items,
        {
            "include_genres": ["Sci-Fi", "Comedy"],
            "exclude_genres": ["Action"],
            "rating_max": "TV-14",
            "year_min": 2021,
            "rating_min": 7.0,
            "min_duration": 1000,
            "max_duration": 2000,
            "keyword_include": "opening, space",
            "keyword_exclude": "finale",
            "exclude_watched": True,
        },
    )
    assert [i["path"] for i in filtered] == ["/tv/beta/s01e01.mkv"]


def test_rules_series_marathon_interleave_and_spacing():
    items = [
        {"title": "Show B", "path": "b1.mkv", "duration": 1800, "meta": {"season": 1, "episode": 1}},
        {"title": "Show B", "path": "b2.mkv", "duration": 1800, "meta": {"season": 1, "episode": 2}},
        {"title": "Show B", "path": "b3.mkv", "duration": 1800, "meta": {"season": 1, "episode": 3}},
        {"title": "Show A", "path": "a1.mkv", "duration": 1800, "meta": {"season": 1, "episode": 1}},
        {"title": "Show A", "path": "a2.mkv", "duration": 1800, "meta": {"season": 1, "episode": 2}},
        {"title": "Show A", "path": "a3.mkv", "duration": 1800, "meta": {"season": 1, "episode": 3}},
    ]

    marathon = apply_rules(items, {"order": "series_marathon", "marathon_count": 2})
    assert [i["path"] for i in marathon] == ["a1.mkv", "a2.mkv", "b1.mkv", "b2.mkv", "a3.mkv", "b3.mkv"]

    interleaved = apply_rules(items, {"order": "interleave", "interleave_count": 1})
    assert [i["path"] for i in interleaved] == ["a1.mkv", "b1.mkv", "a2.mkv", "b2.mkv", "a3.mkv", "b3.mkv"]

    spaced = apply_rules(items, {"order": "episode", "programme_spacing": 1})
    titles = [i["title"] for i in spaced]
    assert all(titles[idx] != titles[idx + 1] for idx in range(len(titles) - 1))


def test_multipath_interleave_and_schedule_output():
    path_a = [{"title": "Movie 1", "path": "m1.mkv", "duration": 1800, "meta": {}}, {"title": "Movie 2", "path": "m2.mkv", "duration": 1800, "meta": {}}]
    path_b = [{"title": "Movie 3", "path": "m3.mkv", "duration": 1800, "meta": {}}]

    with patch("resources.lib.sources._walk_directory", side_effect=[path_a, path_b]):
        fetched = fetch_source_items(
            "library",
            ["/movies/a", "/movies/b"],
            limit=10,
            order="default",
            rules={"path_mode": "interleave", "interleave_count": 1, "path_repeat": True},
        )
    final_items = apply_rules(fetched, {"order": "default", "path_repeat": True})
    assert [i["path"] for i in final_items] == ["m1.mkv", "m3.mkv", "m2.mkv", "m3.mkv"]

    sched = build_schedule(final_items, start_ts=1_700_000_000, days=1, grid_align_min=30)
    assert len(sched) > 0
    assert all(p["duration"] >= 1800 for p in sched)
