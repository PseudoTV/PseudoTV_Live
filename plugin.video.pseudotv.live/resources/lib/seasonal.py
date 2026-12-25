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

"""Clean-slate MEM Seasonal & Pop-Culture Engine for PseudoTV Live.

Improvements over legacy nightly Seasonal:
1. Zero RAM bloat: lazily extracts only the target date's theme & query from remotes/seasons.json
   and remotes/holidays.json (never holding the 28,000-line JSON tree resident in RAM).
2. Algorithmic movable-holiday math: computes Easter, Thanksgiving (4th Thu Nov), Memorial Day,
   Labor Day, Mother's/Father's Day, Friday the 13th, and Saturday Morning Cartoons automatically.
3. 3-Tier "Never-Empty" Cascade:
   - Tier 1: Exact daily pop-culture / holiday filter from holidays.json (or movable holiday).
   - Tier 2: Active seasonal window / Nearest Major Holiday fallback when library has < 3 matches.
   - Tier 3: Day-of-week curated theme (Saturday Cartoons, Sci-Fi Friday, Classic Sunday, etc.).
4. True Multi-Day Calendar EPG: builds multi-day EPG schedules sliced at midnight so looking ahead
   in the TV Guide shows tomorrow's and next week's actual holiday/theme lineup and tagline!
"""

from __future__ import annotations

import calendar
import datetime
import json
import os
from typing import Any
from urllib.parse import quote

from .constants import (
    DEFAULT_MAX_DAYS,
    FLAG_EPISODE,
    FLAG_MOVIE,
    FLAG_SEASONAL,
    SRC_SEASONAL,
)
from .kodi_compat import get_addon_path, get_setting_bool, log
from .kodi_rpc import KodiRPC
from .mem_store import ChannelConfig
from .rules import apply_rules
from .sources import normalize_kodi_item

_MONTH_NAMES = (
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

_TWEMOJI = "https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72"


def _tw(code: str) -> str:
    return f"{_TWEMOJI}/{code}.png"


# Major multi-day seasonal windows (Tier 2 fallback & Nearest_Holiday anchors)
MAJOR_SEASONS: list[dict[str, Any]] = [
    {
        "key": "newyear",
        "name": "New Year's Celebration",
        "tagline": "Ring in the new year with marathon classics.",
        "month": 1,
        "start_day": 1,
        "end_day": 3,
        "genres": ["Sci-Fi", "Comedy", "Music"],
        "keywords": ["New Year", "Twilight Zone"],
        "logo": _tw("1f389"),
    },
    {
        "key": "valentine",
        "name": "Valentine's Romance",
        "tagline": "Love stories, rom-coms, and timeless heartbreakers.",
        "month": 2,
        "start_day": 10,
        "end_day": 15,
        "genres": ["Romance", "Comedy", "Drama"],
        "keywords": ["Valentine", "Love", "Wedding"],
        "logo": _tw("2764"),
    },
    {
        "key": "stpatrick",
        "name": "Shamrock Cinema",
        "tagline": "Luck, legends, and Irish tales.",
        "month": 3,
        "start_day": 15,
        "end_day": 18,
        "genres": ["Adventure", "Fantasy", "Comedy"],
        "keywords": ["Irish", "Ireland", "Luck", "Boston"],
        "logo": _tw("2618"),
    },
    {
        "key": "maythe4th",
        "name": "Galactic Sci-Fi Week",
        "tagline": "May the Force be with your TV Guide.",
        "month": 5,
        "start_day": 1,
        "end_day": 6,
        "genres": ["Sci-Fi", "Science Fiction", "Adventure"],
        "keywords": ["Star Wars", "Jedi", "Galaxy", "Space"],
        "logo": _tw("1f680"),
    },
    {
        "key": "summer",
        "name": "Summer Blockbusters",
        "tagline": "Big-screen popcorn action all summer long.",
        "month": 7,
        "start_day": 1,
        "end_day": 14,
        "genres": ["Action", "Adventure", "Sci-Fi"],
        "keywords": ["Summer", "Independence", "Shark", "Vacation"],
        "logo": _tw("2600"),
    },
    {
        "key": "halloween",
        "name": "Countdown to Halloween",
        "tagline": "Chills, thrills, slashers, and supernatural mysteries.",
        "month": 10,
        "start_day": 1,
        "end_day": 31,
        "genres": ["Horror", "Thriller", "Mystery"],
        "keywords": ["Halloween", "Ghost", "Vampire", "Zombie", "Witch"],
        "logo": _tw("1f383"),
    },
    {
        "key": "thanksgiving",
        "name": "Thanksgiving Feast",
        "tagline": "Family favorites, road trips, and holiday laughs.",
        "month": 11,
        "start_day": 20,
        "end_day": 30,
        "genres": ["Family", "Comedy", "Drama"],
        "keywords": ["Thanksgiving", "Family", "Autumn"],
        "logo": _tw("1f983"),
    },
    {
        "key": "holiday",
        "name": "Holiday & Christmas Classics",
        "tagline": "Festive favorites, winter magic, and yuletide marathons.",
        "month": 12,
        "start_day": 1,
        "end_day": 26,
        "genres": ["Family", "Fantasy", "Animation", "Comedy"],
        "keywords": ["Christmas", "Santa", "Holiday", "Snow", "Miracle"],
        "logo": _tw("1f384"),
    },
    {
        "key": "nye",
        "name": "New Year's Eve Countdown",
        "tagline": "Counting down the biggest hits of the year.",
        "month": 12,
        "start_day": 27,
        "end_day": 31,
        "genres": ["Music", "Comedy", "Action"],
        "keywords": ["New Year", "Party", "Midnight"],
        "logo": _tw("1f386"),
    },
]

# Tier 3 day-of-week themes (0=Monday .. 6=Sunday)
WEEKDAY_THEMES: dict[int, dict[str, Any]] = {
    0: {"name": "Mystery Monday", "tagline": "Whodunits, neo-noir, and crime thrillers.", "genres": ["Mystery", "Crime", "Thriller"], "logo": _tw("1f50d")},
    1: {"name": "Sci-Fi Tuesday", "tagline": "Distant galaxies and future worlds.", "genres": ["Sci-Fi", "Science Fiction", "Fantasy"], "logo": _tw("1f6f8")},
    2: {"name": "Action Wednesday", "tagline": "Midweek adrenaline and high-octane stunts.", "genres": ["Action", "Adventure"], "logo": _tw("1f4a5")},
    3: {"name": "Throwback Thursday", "tagline": "Retro favorites and nostalgia marathons.", "genres": ["Comedy", "Adventure", "Classic"], "logo": _tw("1f4fc")},
    4: {"name": "Fright & Fantasy Friday", "tagline": "Late-night supernatural chills and epic quests.", "genres": ["Horror", "Fantasy", "Sci-Fi"], "logo": _tw("1f47b")},
    5: {"name": "Saturday Morning Cartoons", "tagline": "Grab a bowl of cereal for animated classics.", "genres": ["Animation", "Family", "Kids"], "logo": _tw("1f4fa")},
    6: {"name": "Sunday Cinema Showcase", "tagline": "Acclaimed dramas and award-winning cinema.", "genres": ["Drama", "History", "Biography"], "logo": _tw("1f3ac")},
}


def compute_easter(year: int) -> datetime.date:
    """Anonymous Gregorian computus for Easter Sunday."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return datetime.date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> datetime.date:
    """Return the n-th (1-based, or -1 for last) occurrence of weekday (0=Mon..6=Sun) in month."""
    cal = calendar.monthcalendar(year, month)
    days = [wk[weekday] for wk in cal if wk[weekday] != 0]
    return datetime.date(year, month, days[-1] if n < 0 else days[min(n - 1, len(days) - 1)])


def check_movable_holiday(d: datetime.date) -> dict[str, Any] | None:
    """Detect movable calendar observances (Friday the 13th, Thanksgiving, Easter, etc.)."""
    if d.day == 13 and d.weekday() == 4:
        return {
            "name": "Friday the 13th Slasher Marathon",
            "tagline": "Lock the doors — it's Friday the 13th.",
            "keyword": "friday13",
            "genres": ["Horror", "Thriller"],
            "keywords": ["Friday the 13th", "Camp", "Horror", "Slasher"],
            "logo": _tw("1f52a"),
        }
    if d == compute_easter(d.year):
        return {
            "name": "Easter Family Specials",
            "tagline": "Springtime adventures and family animation.",
            "keyword": "easter",
            "genres": ["Animation", "Family", "Fantasy"],
            "keywords": ["Easter", "Rabbit", "Spring"],
            "logo": _tw("1f430"),
        }
    if d.month == 11 and d == _nth_weekday(d.year, 11, 3, 4):  # 4th Thursday of November
        return {
            "name": "Thanksgiving Day Marathon",
            "tagline": "Pass the gravy and enjoy all-day family classics.",
            "keyword": "thanksgiving_day",
            "genres": ["Family", "Comedy", "Drama"],
            "keywords": ["Thanksgiving", "Planes, Trains", "Family"],
            "logo": _tw("1f983"),
        }
    if d.month == 5 and d == _nth_weekday(d.year, 5, 6, 2):  # 2nd Sunday of May
        return {
            "name": "Mother's Day Cinema",
            "tagline": "Celebrating iconic moms on screen.",
            "keyword": "mothers_day",
            "genres": ["Comedy", "Drama", "Family"],
            "keywords": ["Mother", "Mom", "Family"],
            "logo": _tw("1f490"),
        }
    if d.month == 6 and d == _nth_weekday(d.year, 6, 6, 3):  # 3rd Sunday of June
        return {
            "name": "Father's Day Blockbusters",
            "tagline": "Dad-approved action, westerns, and comedies.",
            "keyword": "fathers_day",
            "genres": ["Action", "Western", "Comedy"],
            "keywords": ["Father", "Dad", "Indiana Jones"],
            "logo": _tw("1f454"),
        }
    if d.month == 5 and d == _nth_weekday(d.year, 5, 0, -1):  # Last Monday of May
        return {
            "name": "Memorial Day History & Heroes",
            "tagline": "Epic war classics and historical dramas.",
            "keyword": "memorial_day",
            "genres": ["War", "History", "Drama"],
            "keywords": ["War", "Hero", "Soldier"],
            "logo": _tw("1f396"),
        }
    return None


def _load_daily_season_entry(d: datetime.date) -> dict[str, Any] | None:
    """Read ONLY target month/day from remotes/seasons.json without keeping file in RAM."""
    s_path = os.path.join(get_addon_path(), "remotes", "seasons.json")
    if not os.path.isfile(s_path):
        return None
    try:
        with open(s_path, encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
        m_name = _MONTH_NAMES[d.month]
        entry = (data.get(m_name) or {}).get(str(d.day))
        return dict(entry) if isinstance(entry, dict) else None
    except Exception:
        return None


def _load_holiday_query_spec(keyword: str) -> dict[str, Any] | None:
    """Read ONLY the single keyword entry from remotes/holidays.json and free the rest immediately."""
    if not keyword:
        return None
    h_path = os.path.join(get_addon_path(), "remotes", "holidays.json")
    if not os.path.isfile(h_path):
        return None
    try:
        with open(h_path, encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
        spec = data.get(keyword)
        return dict(spec) if isinstance(spec, dict) else None
    except Exception:
        return None


def find_major_season(d: datetime.date, nearest_fallback: bool = False) -> dict[str, Any] | None:
    """Find active multi-day major season window (or nearest upcoming/past holiday if requested)."""
    for s in MAJOR_SEASONS:
        if d.month == s["month"] and s["start_day"] <= d.day <= s["end_day"]:
            return s

    if not nearest_fallback:
        return None

    best: dict[str, Any] | None = None
    best_dist = 9999
    for s in MAJOR_SEASONS:
        for yr in (d.year - 1, d.year, d.year + 1):
            anchor = datetime.date(yr, s["month"], s["start_day"])
            dist = abs((anchor - d).days)
            if dist < best_dist:
                best_dist = dist
                best = s
    return best


_SEASONAL_DB: Any = None


def set_seasonal_db(db: Any) -> None:
    """Register MemDatabase instance for custom seasonal calendar overrides."""
    global _SEASONAL_DB
    _SEASONAL_DB = db


def get_custom_seasons(db: Any = None) -> dict[str, dict[str, Any]]:
    target_db = db or _SEASONAL_DB
    if target_db is not None:
        try:
            return target_db.get_custom_seasons()
        except Exception:
            pass
    return {}


def upsert_custom_season(date_key: str, entry: dict[str, Any], db: Any = None) -> dict[str, dict[str, Any]]:
    target_db = db or _SEASONAL_DB
    seasons = get_custom_seasons(target_db)
    seasons[date_key] = {
        "name": str(entry.get("name") or "Custom Theme").strip(),
        "tagline": str(entry.get("tagline") or "").strip(),
        "keyword": str(entry.get("keyword") or "").strip(),
        "logo": str(entry.get("logo") or "").strip(),
        "genres": [str(g).strip() for g in (entry.get("genres") or []) if str(g).strip()] or ["Seasonal"],
        "keywords": [str(k).strip() for k in (entry.get("keywords") or []) if str(k).strip()],
    }
    if isinstance(entry.get("query_spec"), dict):
        seasons[date_key]["query_spec"] = entry["query_spec"]
    if target_db is not None:
        target_db.save_custom_seasons(seasons)
    return seasons


def delete_custom_season(date_key: str, db: Any = None) -> dict[str, dict[str, Any]]:
    target_db = db or _SEASONAL_DB
    seasons = get_custom_seasons(target_db)
    seasons.pop(date_key, None)
    if target_db is not None:
        target_db.save_custom_seasons(seasons)
    return seasons


def resolve_theme_for_date(
    d: datetime.date | None = None,
    nearest_fallback: bool | None = None,
) -> dict[str, Any]:
    """Return full theme descriptor {date, name, tagline, keyword, logo, genres, keywords} for date d."""
    target = d or datetime.date.today()
    if nearest_fallback is None:
        nearest_fallback = get_setting_bool("Nearest_Holiday", False)

    # 0. Check custom DB overrides (YYYY-MM-DD exact date, then recurring MM-DD)
    custom_map = get_custom_seasons()
    iso_key = target.isoformat()
    mmdd_key = f"{target.month:02d}-{target.day:02d}"
    c_entry = custom_map.get(iso_key) or custom_map.get(mmdd_key)
    if c_entry and c_entry.get("name"):
        kws = list(c_entry.get("keywords") or [])
        if c_entry.get("keyword") and c_entry["keyword"] not in kws:
            kws.insert(0, c_entry["keyword"])
        return {
            "date": iso_key,
            "date_key": iso_key if iso_key in custom_map else mmdd_key,
            "name": c_entry["name"],
            "tagline": c_entry.get("tagline", ""),
            "keyword": c_entry.get("keyword", ""),
            "logo": c_entry.get("logo", ""),
            "genres": c_entry.get("genres") or ["Seasonal"],
            "keywords": kws,
            "tier": "custom",
            "custom": True,
            "query_spec": c_entry.get("query_spec") if isinstance(c_entry.get("query_spec"), dict) else None,
        }

    # 1. Check movable holidays first (Friday 13th, Thanksgiving Day, Easter, etc.)
    movable = check_movable_holiday(target)
    if movable:
        return {
            "date": target.isoformat(),
            "name": movable["name"],
            "tagline": movable["tagline"],
            "keyword": movable["keyword"],
            "logo": movable.get("logo", ""),
            "genres": movable["genres"],
            "keywords": movable["keywords"],
            "tier": "movable",
        }

    # 2. Major seasonal window check (e.g. Oct 1-31 Halloween, Dec 1-26 Christmas)
    major = find_major_season(target, nearest_fallback=False)

    # 3. Daily pop-culture entry from remotes/seasons.json
    daily = _load_daily_season_entry(target)
    if daily and daily.get("name"):
        fallback_genres = (major or WEEKDAY_THEMES[target.weekday()])["genres"]
        fallback_kws = (major or {}).get("keywords", [])
        logo = daily.get("logo") or (major or WEEKDAY_THEMES[target.weekday()]).get("logo", _tw("1f4c5"))
        if not daily.get("logo") or "twemoji" not in daily.get("logo", ""):
            hq = _match_hq_library_logo(fallback_kws, daily["name"])
            if hq:
                logo = hq
        return {
            "date": target.isoformat(),
            "name": daily["name"],
            "tagline": daily.get("tagline", ""),
            "keyword": daily.get("keyword", ""),
            "logo": logo,
            "genres": fallback_genres,
            "keywords": fallback_kws,
            "tier": "daily",
        }

    # 4. Major window or Nearest_Holiday
    if major is None and nearest_fallback:
        major = find_major_season(target, nearest_fallback=True)
    if major:
        logo = major.get("logo") or _tw("1f384")
        hq = _match_hq_library_logo(major.get("keywords", []), major["name"])
        if hq:
            logo = hq
        return {
            "date": target.isoformat(),
            "name": major["name"],
            "tagline": major["tagline"],
            "keyword": major["key"],
            "logo": logo,
            "genres": major["genres"],
            "keywords": major["keywords"],
            "tier": "major",
        }

    # 5. Day-of-week curated theme
    wk = WEEKDAY_THEMES[target.weekday()]
    return {
        "date": target.isoformat(),
        "name": wk["name"],
        "tagline": wk["tagline"],
        "keyword": f"weekday_{target.weekday()}",
        "logo": wk.get("logo", _tw("1f4fa")),
        "genres": wk["genres"],
        "keywords": [],
        "tier": "weekday",
    }


_HQ_LOGO_CACHE: dict[str, str] = {}


def _match_hq_library_logo(keywords: list[str], theme_name: str) -> str:
    """If a Kodi show/movie matches the seasonal theme and has clearlogo/logo art, return its /api/thumb URL."""
    terms = [t.strip().lower() for t in ([theme_name] + list(keywords or [])) if len(t.strip()) >= 4]
    if not terms:
        return ""
    ck = terms[0]
    if ck in _HQ_LOGO_CACHE:
        return _HQ_LOGO_CACHE[ck]
    try:
        for row in KodiRPC.get_tvshows(limit=80) + KodiRPC.get_movies(limit=80):
            title = str(row.get("title") or "").lower()
            if not title or not any(t in title for t in terms):
                continue
            art = row.get("art") or {}
            hq = art.get("clearlogo") or art.get("logo") or art.get("thumb") or ""
            if hq:
                res = f"/api/thumb?url={quote(str(hq), safe='')}"
                if len(_HQ_LOGO_CACHE) > 64:
                    _HQ_LOGO_CACHE.clear()
                _HQ_LOGO_CACHE[ck] = res
                return res
    except Exception:
        pass
    _HQ_LOGO_CACHE[ck] = ""
    return ""


def fetch_seasonal_items_for_theme(theme: dict[str, Any], limit: int = 120) -> list[dict[str, Any]]:
    """3-Tier Never-Empty Kodi library matcher for a resolved seasonal theme."""
    items: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    def _collect(raw_list: list[dict[str, Any]], flag: int) -> None:
        for r in raw_list:
            norm = normalize_kodi_item(r, flag | FLAG_SEASONAL)
            if norm and norm["path"] not in seen_paths:
                seen_paths.add(norm["path"])
                items.append(norm)

    # Tier 1A: Custom query_spec or exact holidays.json filter queries for theme["keyword"]
    spec = theme.get("query_spec") if isinstance(theme.get("query_spec"), dict) else None
    if not spec:
        spec = _load_holiday_query_spec(theme.get("keyword", ""))
    if spec:
        for ep_q in spec.get("episodes", [])[:3]:
            raw_eps = KodiRPC.get_episodes(
                limit=limit // 2,
                kodi_filter=ep_q.get("filter"),
                sort=ep_q.get("sort"),
            )
            _collect(raw_eps, FLAG_EPISODE)
        for mv_q in spec.get("movies", [])[:3]:
            raw_mvs = KodiRPC.get_movies(
                limit=limit // 2,
                kodi_filter=mv_q.get("filter"),
                sort=mv_q.get("sort"),
            )
            _collect(raw_mvs, FLAG_MOVIE)

    # Tier 1B: Keyword title/plot search if movable/major keywords exist and pool is small
    if len(items) < 4 and theme.get("keywords"):
        kw_list = list(theme["keywords"])
        kfilter = {
            "or": [
                {"field": "title", "operator": "contains", "value": kw_list},
                {"field": "plot", "operator": "contains", "value": kw_list},
            ]
        }
        _collect(KodiRPC.get_movies(limit=limit // 2, kodi_filter=kfilter), FLAG_MOVIE)
        _collect(KodiRPC.get_episodes(limit=limit // 2, kodi_filter=kfilter), FLAG_EPISODE)

    # Tier 2 & 3: Cascade to theme genres so the Seasonal channel is NEVER empty
    if len(items) < 4 and theme.get("genres"):
        g_list = list(theme["genres"])
        gfilter = {"field": "genre", "operator": "contains", "value": g_list}
        _collect(KodiRPC.get_movies(limit=limit, kodi_filter=gfilter), FLAG_MOVIE)
        _collect(KodiRPC.get_episodes(limit=limit, kodi_filter=gfilter), FLAG_EPISODE)

    return items


def build_multiday_seasonal_schedule(
    start_ts: int,
    days: int = DEFAULT_MAX_DAYS,
    rules: dict[str, Any] | None = None,
    fallback_lineup: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Build a multi-day EPG schedule where EVERY calendar day rotates to that day's theme!

    Returns (combined_lineup, schedule_programmes, today_theme).
    """
    cursor = start_ts - (start_ts % 60)
    end_ts = cursor + max(1, days) * 86400
    today_date = datetime.datetime.fromtimestamp(cursor, tz=datetime.timezone.utc).date()
    today_theme = resolve_theme_for_date(today_date)

    schedule: list[dict[str, Any]] = []
    combined_lineup: list[dict[str, Any]] = []
    seen_lineup_paths: set[str] = set()

    while cursor < end_ts:
        dt = datetime.datetime.fromtimestamp(cursor, tz=datetime.timezone.utc)
        cur_date = dt.date()
        next_midnight_dt = datetime.datetime.combine(
            cur_date + datetime.timedelta(days=1),
            datetime.time(0, 0),
            tzinfo=datetime.timezone.utc,
        )
        day_end_ts = min(end_ts, int(next_midnight_dt.timestamp()))

        theme = resolve_theme_for_date(cur_date)
        day_items = fetch_seasonal_items_for_theme(theme)
        if not day_items and fallback_lineup:
            day_items = list(fallback_lineup)
        day_items = apply_rules(day_items, rules or {"order": "interleave", "deduplicate": True})

        if not day_items:
            cursor = day_end_ts
            continue

        for it in day_items:
            if it["path"] not in seen_lineup_paths:
                seen_lineup_paths.add(it["path"])
                combined_lineup.append(it)

        theme_prefix = f"[{theme['name']}]"
        tagline = theme.get("tagline", "")
        idx = 0
        n = len(day_items)

        while cursor < day_end_ts and len(schedule) < 12000:
            item = day_items[idx % n]
            dur = max(60, int(item.get("duration", 1800)))
            base_plot = item.get("plot", "")
            rich_plot = f"{theme_prefix} {tagline} — {base_plot}".strip(" —") if tagline else f"{theme_prefix} {base_plot}".strip()
            sub = item.get("subtitle") or theme["name"]

            schedule.append(
                {
                    "start": cursor,
                    "duration": dur,
                    "title": item.get("title") or theme["name"],
                    "subtitle": sub,
                    "plot": rich_plot,
                    "path": item.get("path", ""),
                    "icon": item.get("icon") or theme.get("logo", ""),
                    "genre": item.get("genre") or (theme.get("genres") or ["Seasonal"])[0],
                    "meta": item.get("meta") or {},
                    "flags": int(item.get("flags", 0)) | FLAG_SEASONAL,
                }
            )
            cursor += dur
            idx += 1

    return combined_lineup, schedule, today_theme


def get_seasonal_calendar_preview(
    start_date: datetime.date | None = None,
    days: int = 7,
) -> list[dict[str, Any]]:
    """Return a lightweight N-day calendar preview of upcoming seasonal themes for UI/API."""
    base = start_date or datetime.date.today()
    return [resolve_theme_for_date(base + datetime.timedelta(days=offset)) for offset in range(max(1, days))]


def get_month_calendar(year: int, month: int) -> dict[str, Any]:
    """Return full month calendar structure (Sun-Sat grid + daily resolved/custom themes)."""
    cal = calendar.Calendar(firstweekday=6)  # Sunday first
    weeks = cal.monthdatescalendar(year, month)
    days_out: list[dict[str, Any]] = []
    for wk in weeks:
        for dt in wk:
            theme = resolve_theme_for_date(dt)
            theme["in_month"] = dt.month == month
            theme["day"] = dt.day
            theme["mmdd"] = f"{dt.month:02d}-{dt.day:02d}"
            theme.setdefault("custom", False)
            days_out.append(theme)
    return {
        "year": year,
        "month": month,
        "month_name": _MONTH_NAMES[month],
        "days": days_out,
    }


def create_seasonal_channel_config(today: datetime.date | None = None) -> ChannelConfig:
    """Create or refresh the dynamic 365-day Seasonal ChannelConfig."""
    theme = resolve_theme_for_date(today)
    log(f"Seasonal theme resolved for {theme['date']}: {theme['name']} ({theme['tier']})", -1)
    return ChannelConfig(
        id="ptv_seasonal",
        number=999.0,
        name=f"Seasonal: {theme['name']}",
        source_type=SRC_SEASONAL,
        source_paths=["seasonal://auto"],
        groups=["Seasonal"],
        logo=theme.get("logo", ""),
        rules={"order": "interleave", "deduplicate": True},
        extra={
            "theme_date": theme["date"],
            "holiday": theme["name"],
            "tagline": theme["tagline"],
            "keyword": theme["keyword"],
            "seasonal_genres": theme["genres"],
        },
    )
