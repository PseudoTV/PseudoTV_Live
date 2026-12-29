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
import re
import time
from typing import Any
from urllib.parse import quote, urlparse

from .constants import (
    DEFAULT_MAX_DAYS,
    FLAG_EPISODE,
    FLAG_MOVIE,
    FLAG_SEASONAL,
    SRC_SEASONAL,
)
from .kodi_compat import IN_KODI, get_addon_path, get_setting_bool, log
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
_TRUSTED_LOGO_HOSTS = ("cdn.jsdelivr.net", "raw.githubusercontent.com")

_LUNAR_NEW_YEAR_DATES: dict[int, tuple[int, int]] = {
    2025: (1, 29), 2026: (2, 17), 2027: (2, 6), 2028: (1, 26), 2029: (2, 13),
    2030: (2, 3), 2031: (1, 23), 2032: (2, 11), 2033: (1, 31), 2034: (2, 19),
    2035: (2, 8),
}
_DIWALI_DATES: dict[int, tuple[int, int]] = {
    2025: (10, 20), 2026: (11, 8), 2027: (10, 29), 2028: (10, 17), 2029: (11, 5),
    2030: (10, 26), 2031: (11, 14), 2032: (11, 2), 2033: (10, 22), 2034: (11, 10),
    2035: (10, 30),
}
_HANUKKAH_STARTS: dict[int, tuple[int, int]] = {
    2025: (12, 15), 2026: (12, 5), 2027: (12, 25), 2028: (12, 13), 2029: (12, 2),
    2030: (12, 21), 2031: (12, 10), 2032: (11, 28), 2033: (12, 17), 2034: (12, 7),
    2035: (12, 26),
}


def _tw(code: str) -> str:
    return f"{_TWEMOJI}/{code}.png"


def _sanitize_seasonal_logo(logo: str, name: str = "", genres: list[str] | None = None) -> str:
    """Ensure seasonal logo URL is local/trusted CDN; fall back to theme-matched Twemoji."""
    raw = str(logo or "").strip()
    if raw.startswith(("/api/thumb", "/logos/", "image://", "special://", "resource://")):
        return raw
    if raw.startswith(("http://", "https://")):
        host = (urlparse(raw).hostname or "").lower()
        if host in _TRUSTED_LOGO_HOSTS:
            return raw
    text = f"{name} {' '.join(genres or [])}".lower()
    if "birthday" in text:
        return _tw("1f382")
    if any(k in text for k in ("halloween", "horror", "slasher", "friday the 13th", "scream")):
        return _tw("1f383")
    if any(k in text for k in ("christmas", "holiday", "santa", "yuletide")):
        return _tw("1f384")
    if any(k in text for k in ("hanukkah", "menorah")):
        return _tw("1f54e")
    if "diwali" in text:
        return _tw("1fa94")
    if "lunar" in text:
        return _tw("1f3ee")
    if any(k in text for k in ("patrick", "shamrock", "irish")):
        return _tw("2618")
    if "oktoberfest" in text:
        return _tw("1f37a")
    if "canada" in text:
        return _tw("1f341")
    if any(k in text for k in ("valentine", "romance", "love")):
        return _tw("2764")
    if any(k in text for k in ("batman", "bat-family", "gotham")):
        return _tw("1f987")
    if any(k in text for k in ("dracula", "vampire", "nosferatu", "twilight")):
        return _tw("1f9db")
    if any(k in text for k in ("zombie", "undead", "walking dead")):
        return _tw("1f9df")
    if any(k in text for k in ("ghost", "paranormal", "haunted", "ghostbusters")):
        return _tw("1f47b")
    if any(k in text for k in ("wizard", "harry potter", "magic", "witch", "sorcerer")):
        return _tw("1f9d9")
    if any(k in text for k in ("robot", "terminator", "cyberpunk", "mecha", "transformers")):
        return _tw("1f916")
    if any(k in text for k in ("alien", "ufo", "extraterrestrial", "predator")):
        return _tw("1f47d")
    if any(k in text for k in ("pirate", "buccaneer", "caribbean")):
        return _tw("1f3f4-200d-2620-fe0f")
    if any(k in text for k in ("godzilla", "kaiju", "dinosaur", "jurassic")):
        return _tw("1f996")
    if any(k in text for k in ("superhero", "superman", "spider-man", "spiderman", "marvel", "avengers", "justice league")):
        return _tw("1f9b8")
    if any(k in text for k in ("western", "cowboy", "frontier")):
        return _tw("1f920")
    if any(k in text for k in ("ninja", "samurai", "martial arts", "kung fu", "karate")):
        return _tw("1f977")
    if any(k in text for k in ("sci-fi", "science fiction", "star wars", "star trek", "space", "galaxy")):
        return _tw("1f680")
    if any(k in text for k in ("anime", "ghibli", "cartoon", "animation", "family")):
        return _tw("1f4fa")
    if any(k in text for k in ("mystery", "detective", "sherlock", "noir", "crime", "spy", "bond", "007")):
        return _tw("1f50d")
    if "action" in text:
        return _tw("1f4a5")
    if any(k in text for k in ("bastille", "international", "world", "british", "victoria", "anzac", "cinco de mayo", "earth")):
        return _tw("1f30d")
    return _tw("1f3ac")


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
        "key": "awards_season",
        "name": "Awards Season Showcase",
        "tagline": "Best Picture winners, acclaimed dramas, and prestige cinema.",
        "month": 2,
        "start_day": 20,
        "end_day": 28,
        "genres": ["Drama", "Biography", "History"],
        "keywords": ["Oscar", "Academy", "Award", "Best Picture"],
        "logo": _tw("1f3c6"),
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
            "keywords": ["Friday the 13th", "Jason Voorhees", "Crystal Lake", "Camp Crystal", "Slasher", "13th"],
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
            "keywords": ["Thanksgiving", "Turkey", "Pilgrim", "Friendsgiving", "Planes, Trains", "Feast"],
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
    if d.month == 9 and d == _nth_weekday(d.year, 9, 0, 1):  # 1st Monday of September
        return {
            "name": "Labor Day — Workplace & Comedy Classics",
            "tagline": "Blue-collar legends, office comedies, and everyday heroes.",
            "keyword": "labor_day",
            "genres": ["Comedy", "Drama"],
            "keywords": ["Labor Day", "Union", "Blue Collar", "Factory", "Worker", "Office"],
            "logo": _tw("1f6e0"),
        }
    lny = _LUNAR_NEW_YEAR_DATES.get(d.year)
    if lny and (d.month, d.day) == lny:
        return {
            "name": "Lunar New Year — Asian Cinema",
            "tagline": "Wuxia epics, martial arts legends, and family classics.",
            "keyword": "lunar_new_year",
            "genres": ["Action", "Fantasy", "Adventure", "Family"],
            "keywords": ["Dragon", "Kung Fu", "China", "Samurai", "Martial"],
            "logo": _tw("1f3ee"),
        }
    if d == compute_easter(d.year) - datetime.timedelta(days=47):  # Mardi Gras / Carnival
        return {
            "name": "Mardi Gras & Carnival Cinema",
            "tagline": "New Orleans jazz, parades, mystery, and late-night fun.",
            "keyword": "mardi_gras",
            "genres": ["Comedy", "Music", "Mystery", "Drama"],
            "keywords": ["New Orleans", "Carnival", "Mardi Gras", "Jazz", "Parade"],
            "logo": _tw("1f3ad"),
        }
    # Victoria Day (Canada): Monday strictly before May 25
    if d.month == 5 and 18 <= d.day <= 24 and d.weekday() == 0:
        return {
            "name": "Victoria Day — British & Commonwealth Classics",
            "tagline": "Period dramas, British wit, and classic Commonwealth TV.",
            "keyword": "victoria_day",
            "genres": ["Drama", "Comedy", "History", "Mystery"],
            "keywords": ["British", "London", "Royal", "Crown", "Canada", "BBC"],
            "logo": _tw("1f451"),
        }
    if d.month == 9 and d == _nth_weekday(d.year, 9, 5, 3):  # 3rd Saturday of September (Batman Day)
        return {
            "name": "Batman Day — Gotham Marathon",
            "tagline": "Dark Knights, neo-noir animation, and superhero classics.",
            "keyword": "batman_day",
            "genres": ["Action", "Animation", "Crime", "Sci-Fi"],
            "keywords": ["Batman", "Gotham", "Joker", "Dark Knight", "Justice League"],
            "logo": _tw("1f987"),
        }
    diw = _DIWALI_DATES.get(d.year)
    if diw and (d.month, d.day) == diw:
        return {
            "name": "Diwali — Festival of Lights Cinema",
            "tagline": "Mythic epics, vibrant family stories, and world cinema.",
            "keyword": "diwali",
            "genres": ["Family", "Fantasy", "Adventure", "Drama"],
            "keywords": ["India", "Light", "Festival", "Mumbai", "Bollywood"],
            "logo": _tw("1fa94"),
        }
    han = _HANUKKAH_STARTS.get(d.year)
    if han and (d.month, d.day) not in ((12, 24), (12, 25)):
        h_start = datetime.date(d.year, han[0], han[1])
        if h_start <= d < h_start + datetime.timedelta(days=8):
            return {
                "name": "Hanukkah — Festival of Lights",
                "tagline": "Heartwarming family classics, comedy, and holiday favorites.",
                "keyword": "hanukkah",
                "genres": ["Family", "Comedy", "Drama", "Animation"],
                "keywords": ["Hanukkah", "Holiday", "Family", "Miracle", "Lights"],
                "logo": _tw("1f54e"),
            }
    return None


def _load_seasons_json() -> dict[str, Any]:
    """Load remotes/seasons.json once for a single batch operation (never cached persistently)."""
    s_path = os.path.join(get_addon_path(), "remotes", "seasons.json")
    if not os.path.isfile(s_path):
        return {}
    try:
        with open(s_path, encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_daily_season_entry(
    d: datetime.date,
    seasons_data: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Read target month/day from remotes/seasons.json (or preloaded dict) without keeping it in RAM."""
    data = seasons_data if seasons_data is not None else _load_seasons_json()
    if not data:
        return None
    m_name = _MONTH_NAMES[d.month]
    entry = (data.get(m_name) or {}).get(str(d.day))
    return dict(entry) if isinstance(entry, dict) else None


def _load_holiday_query_spec(keyword: str) -> dict[str, Any] | None:
    """Read ONLY the single keyword entry (SQLite-indexed by holidays.json mtime, with JSON fallback)."""
    if not keyword:
        return None
    h_path = os.path.join(get_addon_path(), "remotes", "holidays.json")
    if not os.path.isfile(h_path):
        return None
    if _SEASONAL_DB is not None and hasattr(_SEASONAL_DB, "get_holiday_spec"):
        try:
            return _SEASONAL_DB.get_holiday_spec(keyword, h_path)
        except Exception:
            pass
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


def get_raw_custom_seasons(db: Any = None) -> dict[str, dict[str, Any]]:
    """Return raw custom_seasons map including _deleted tombstones for peer sync."""
    target_db = db or _SEASONAL_DB
    if target_db is not None:
        try:
            raw = target_db.get_custom_seasons()
            return dict(raw) if isinstance(raw, dict) else {}
        except Exception:
            pass
    return {}


def get_custom_seasons(db: Any = None) -> dict[str, dict[str, Any]]:
    """Return active (non-deleted) custom seasonal entries."""
    return {
        k: v
        for k, v in get_raw_custom_seasons(db).items()
        if isinstance(v, dict) and not v.get("_deleted")
    }


def merge_custom_seasons(
    local_raw: dict[str, Any],
    incoming_raw: dict[str, Any],
    fallback_ts: int = 0,
) -> tuple[dict[str, dict[str, Any]], bool]:
    """Per-date_key CRDT merge: newer _updated_at wins per date; preserves non-conflicting edits and tombstones."""
    merged: dict[str, dict[str, Any]] = {
        k: dict(v) for k, v in (local_raw or {}).items() if isinstance(v, dict)
    }
    changed = False
    for k, r_val in (incoming_raw or {}).items():
        if not isinstance(r_val, dict):
            continue
        r_ts = int(r_val.get("_updated_at") or fallback_ts or 0)
        l_val = merged.get(k)
        l_ts = int((l_val or {}).get("_updated_at") or 0)
        if l_val is None or r_ts > l_ts:
            nxt = dict(r_val)
            if r_ts > 0 and "_updated_at" not in nxt:
                nxt["_updated_at"] = r_ts
            merged[k] = nxt
            changed = True
    return merged, changed


def upsert_custom_season(date_key: str, entry: dict[str, Any], db: Any = None) -> dict[str, dict[str, Any]]:
    target_db = db or _SEASONAL_DB
    raw = get_raw_custom_seasons(target_db)
    prev_ts = int((raw.get(date_key) or {}).get("_updated_at") or 0)
    raw[date_key] = {
        "name": str(entry.get("name") or "Custom Theme").strip(),
        "tagline": str(entry.get("tagline") or "").strip(),
        "keyword": str(entry.get("keyword") or "").strip(),
        "logo": str(entry.get("logo") or "").strip(),
        "genres": [str(g).strip() for g in (entry.get("genres") or []) if str(g).strip()] or ["Seasonal"],
        "keywords": [str(k).strip() for k in (entry.get("keywords") or []) if str(k).strip()],
        "_updated_at": max(int(time.time()), prev_ts + 1),
    }
    if isinstance(entry.get("query_spec"), dict):
        raw[date_key]["query_spec"] = entry["query_spec"]
    if target_db is not None:
        target_db.save_custom_seasons(raw)
    return get_custom_seasons(target_db)


def delete_custom_season(date_key: str, db: Any = None) -> dict[str, dict[str, Any]]:
    target_db = db or _SEASONAL_DB
    raw = get_raw_custom_seasons(target_db)
    prev_ts = int((raw.get(date_key) or {}).get("_updated_at") or 0)
    raw[date_key] = {"_deleted": True, "_updated_at": max(int(time.time()), prev_ts + 1)}
    if target_db is not None:
        target_db.save_custom_seasons(raw)
    return get_custom_seasons(target_db)


def resolve_theme_for_date(
    d: datetime.date | None = None,
    nearest_fallback: bool | None = None,
    seasons_data: dict[str, Any] | None = None,
    custom_map: dict[str, dict[str, Any]] | None = None,
    library_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return full theme descriptor {date, name, tagline, keyword, logo, genres, keywords} for date d."""
    target = d or datetime.date.today()
    if nearest_fallback is None:
        nearest_fallback = get_setting_bool("Nearest_Holiday", False)

    # 0. Check custom DB overrides (YYYY-MM-DD exact date, then recurring MM-DD)
    cmap = custom_map if custom_map is not None else get_custom_seasons()
    iso_key = target.isoformat()
    mmdd_key = f"{target.month:02d}-{target.day:02d}"
    c_entry = cmap.get(iso_key) or cmap.get(mmdd_key)
    if c_entry and c_entry.get("name"):
        kws = list(c_entry.get("keywords") or [])
        if c_entry.get("keyword") and c_entry["keyword"] not in kws:
            kws.insert(0, c_entry["keyword"])
        return {
            "date": iso_key,
            "date_key": iso_key if iso_key in cmap else mmdd_key,
            "name": c_entry["name"],
            "tagline": c_entry.get("tagline", ""),
            "keyword": c_entry.get("keyword", ""),
            "logo": _sanitize_seasonal_logo(c_entry.get("logo", ""), c_entry["name"], c_entry.get("genres")),
            "genres": c_entry.get("genres") or ["Seasonal"],
            "keywords": kws,
            "tier": "custom",
            "custom": True,
            "query_spec": c_entry.get("query_spec") if isinstance(c_entry.get("query_spec"), dict) else None,
        }

    # 1. Check movable holidays first (Friday 13th, Thanksgiving Day, Easter, etc.)
    movable = check_movable_holiday(target)
    if movable:
        logo = _sanitize_seasonal_logo(movable.get("logo", ""), movable["name"], movable["genres"])
        return {
            "date": target.isoformat(),
            "name": movable["name"],
            "tagline": movable["tagline"],
            "keyword": movable["keyword"],
            "logo": logo,
            "genres": movable["genres"],
            "keywords": movable["keywords"],
            "tier": "movable",
        }

    # 2. Major seasonal window check (e.g. Oct 1-31 Halloween, Dec 1-26 Christmas)
    major = find_major_season(target, nearest_fallback=False)

    # 3. Daily pop-culture entry from remotes/seasons.json
    daily = _load_daily_season_entry(target, seasons_data=seasons_data)
    if daily and daily.get("name"):
        fallback_genres = (major or WEEKDAY_THEMES[target.weekday()])["genres"]
        fallback_kws = (major or {}).get("keywords", [])
        daily_kws = [
            str(daily.get("keyword") or "").strip(),
            *[str(x).strip() for x in (daily.get("keywords") or []) if str(x).strip()],
            *fallback_kws,
        ]
        logo = _sanitize_seasonal_logo(
            daily.get("logo") or (major or WEEKDAY_THEMES[target.weekday()]).get("logo", ""),
            daily["name"],
            fallback_genres,
        )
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
        logo = _sanitize_seasonal_logo(major.get("logo") or "", major["name"], major["genres"])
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
        "logo": _sanitize_seasonal_logo(wk.get("logo", ""), wk["name"], wk["genres"]),
        "genres": wk["genres"],
        "keywords": [],
        "tier": "weekday",
    }


_HQ_LOGO_CACHE: dict[str, str] = {}
_LIB_LOGO_CACHE: tuple[float, list[dict[str, Any]]] | None = None


def _get_library_logo_rows() -> list[dict[str, Any]]:
    """Fetch and cache (10 min) lightweight title+art rows that have a clearlogo/clearart/logo."""
    global _LIB_LOGO_CACHE
    now_m = time.monotonic()
    if IN_KODI and _LIB_LOGO_CACHE is not None and (now_m - _LIB_LOGO_CACHE[0]) < 600.0:
        return _LIB_LOGO_CACHE[1]
    raw_rows: list[dict[str, Any]] = []
    if IN_KODI:
        for rpc_m, rpc_k in (("VideoLibrary.GetTVShows", "tvshows"), ("VideoLibrary.GetMovies", "movies")):
            try:
                res = KodiRPC.call(rpc_m, {"properties": ["title", "art"]})
                if isinstance(res, dict) and res.get(rpc_k):
                    raw_rows.extend(res[rpc_k])
            except Exception:
                pass
    if not raw_rows:
        try:
            raw_rows = KodiRPC.get_tvshows(limit=0) + KodiRPC.get_movies(limit=0)
        except Exception:
            raw_rows = []
    filtered: list[dict[str, Any]] = []
    for r in raw_rows:
        art = r.get("art") or {}
        if art.get("clearlogo") or art.get("clearart") or art.get("logo"):
            filtered.append(
                {
                    "title": r.get("title") or "",
                    "art": {
                        "clearlogo": art.get("clearlogo") or "",
                        "clearart": art.get("clearart") or "",
                        "logo": art.get("logo") or "",
                    },
                }
            )
    if IN_KODI and filtered:
        _LIB_LOGO_CACHE = (now_m, filtered)
    return filtered

_GENERIC_LOGO_TERMS: frozenset[str] = frozenset(
    {
        "horror", "comedy", "drama", "action", "adventure", "fantasy", "mystery",
        "thriller", "romance", "family", "holiday", "christmas", "halloween",
        "thanksgiving", "easter", "valentine", "new year", "summer", "winter",
        "spring", "autumn", "sci-fi", "science fiction", "anime", "animation",
        "cartoon", "music", "war", "history", "love", "party", "classic",
        "international", "british", "french", "canadian", "german", "japanese",
        "world", "superhero", "slasher", "ghost", "vampire", "zombie", "witch",
        "camp", "hero", "soldier", "mother", "father", "award", "oscar", "feast",
        "festival", "lights", "cinema", "marathon", "showcase", "specials",
        "day", "night", "week", "month", "blockbusters", "celebration", "countdown",
        "classics", "movies", "films", "tv", "show", "series", "animated", "cult",
        "midnight", "retro", "nostalgia", "epic", "magic", "dream", "quest",
        "western", "crime", "noir", "spy", "dinosaur", "robot", "space", "galaxy",
    }
)

_BOILERPLATE_TAIL_RE = re.compile(
    r"(?:'s\s+birthday!?|\s+(?:day|week|marathon|night|cinema|showcase|classics|celebration|specials|tv|movies|films|festival|slasher|blockbusters|countdown))+$",
    re.IGNORECASE,
)

_NON_MEDIA_HOLIDAY_RE = re.compile(
    r"\b(?:birthday|bastille|diwali|lunar\s+new\s+year|hanukkah|canada\s+day|victoria\s+day|"
    r"anzac|oktoberfest|cinco\s+de\s+mayo|boxing\s+day|earth\s+day|flag\s+day|memorial\s+day|"
    r"veterans?\s+day|labor\s+day|thanksgiving|st\.?\s*patrick|new\s+year|mother'?s\s+day|"
    r"father'?s\s+day|international\b|world\s+\w+\s+day)\b",
    re.IGNORECASE,
)


def _extract_specific_logo_subjects(theme_name: str, keywords: list[str] | None = None) -> list[str]:
    """Return specific title/franchise/character subjects eligible for clearlogo matching (empty = stay on emoji)."""
    if _NON_MEDIA_HOLIDAY_RE.search(str(theme_name or "")):
        return []
    raw_cands: list[str] = []
    for part in re.split(r"[—–\-&:|/]", str(theme_name or "")):
        cleaned = _BOILERPLATE_TAIL_RE.sub("", part.strip()).strip(" !?.")
        if cleaned:
            raw_cands.append(cleaned)
    for kw in keywords or []:
        k_clean = str(kw or "").strip()
        if k_clean:
            raw_cands.append(k_clean)

    out: list[str] = []
    seen: set[str] = set()
    for cand in raw_cands:
        low = cand.lower()
        if len(low) < 3 or low in seen or low in _GENERIC_LOGO_TERMS:
            continue
        words = [w for w in re.split(r"\W+", low) if w]
        if not words or all(w in _GENERIC_LOGO_TERMS for w in words):
            continue
        seen.add(low)
        out.append(low)
    return out


def _match_hq_library_logo(
    keywords: list[str],
    theme_name: str,
    library_rows: list[dict[str, Any]] | None = None,
) -> str:
    """Return best-fitting /api/thumb clearlogo/logo for TV, movie, or character themes; empty falls back to Twemoji."""
    subjects = _extract_specific_logo_subjects(theme_name, keywords)
    if not subjects:
        return ""
    ck = "|".join(subjects[:4])
    if ck in _HQ_LOGO_CACHE:
        return _HQ_LOGO_CACHE[ck]
    best_score = 0
    best_hq = ""
    try:
        rows = library_rows if library_rows is not None else _get_library_logo_rows()
        for row in rows:
            title = str(row.get("title") or "").strip().lower()
            if not title:
                continue
            art = row.get("art") or {}
            hq = art.get("clearlogo") or art.get("clearart") or art.get("logo") or ""
            if not hq:
                continue
            score = 0
            for subj in subjects:
                if title == subj:
                    score = max(score, 100)
                elif title.startswith(subj + ":") or title.startswith(subj + " (") or title.startswith(subj + " "):
                    score = max(score, 85)
                elif len(subj) >= 4 and re.search(rf"(?<!\w){re.escape(subj)}(?!\w)", title):
                    score = max(score, 65)
            if score <= 0:
                continue
            if art.get("clearlogo"):
                score += 10
            if score > best_score:
                best_score = score
                best_hq = str(hq)
                if best_score >= 110:
                    break
        if best_hq:
            res = f"/api/thumb?url={quote(best_hq, safe='')}"
            if len(_HQ_LOGO_CACHE) > 512:
                _HQ_LOGO_CACHE.clear()
            _HQ_LOGO_CACHE[ck] = res
            return res
    except Exception:
        pass
    _HQ_LOGO_CACHE[ck] = ""
    return ""


_HOLIDAY_THEME_RE = re.compile(
    r"\b(?:holiday|christmas|xmas|halloween|thanksgiving|easter|valentine|st\.?\s*patrick|"
    r"patrick'?s|new\s*year|independence|july\s*4|4th\s*of\s*july|hanukkah|chanukah|"
    r"kwanzaa|diwali|lunar\s*new\s*year|memorial\s*day|labor\s*day|veterans?\s*day|"
    r"mother'?s\s*day|father'?s\s*day|april\s*fools|cinco\s*de\s*mayo|canada\s*day|"
    r"boxing\s*day|bastille|oktoberfest|earth\s*day|flag\s*day|arbor\s*day|groundhog|"
    r"mardi\s*gras|president'?s\s*day|mlk|juneteenth|remembrance|anzac|victoria\s*day)\b",
    re.IGNORECASE,
)


def _is_holiday_theme(theme: dict[str, Any]) -> bool:
    """True only for holiday-type themes eligible for broad genre fallback."""
    if theme.get("is_holiday") or theme.get("kind") == "holiday":
        return True
    hay = f"{theme.get('name', '')} {theme.get('keyword', '')}"
    return bool(_HOLIDAY_THEME_RE.search(hay))


_NON_PERSON_BIRTHDAYS = frozenset(
    {
        "sherlock holmes",
        "superman",
        "harry potter",
        "james bond",
        "dr. seuss",
        "douglas adams",
        "william shakespeare",
        "ray bradbury",
        "agatha christie",
        "john williams",
    }
)


def _extract_person_names(theme: dict[str, Any]) -> list[str]:
    """Extract person name(s) from birthday/celebrity theme names (supports 'A / B's Birthday!')."""
    name = str(theme.get("name") or "").strip()
    if "birthday" not in name.lower():
        return []
    cleaned = re.sub(r"(?:'s|’s)?\s*birthday[!?.]*$", "", name, flags=re.IGNORECASE).strip(" !?.-")
    out: list[str] = []
    for part in re.split(r"\s*/\s*", cleaned):
        p = part.strip(" !?.-")
        if len(p) >= 4 and p.lower() not in _NON_PERSON_BIRTHDAYS:
            out.append(p)
    return out


def build_default_spec_for_theme(theme_name: str, keyword: str = "") -> dict[str, Any] | None:
    """Return dynamic Kodi actor/director spec for person/birthday themes so UI & queries stay accurate."""
    persons = _extract_person_names({"name": theme_name, "keyword": keyword})
    if not persons:
        return None
    flt = {
        "or": [
            {"field": "actor", "operator": "contains", "value": persons},
            {"field": "director", "operator": "contains", "value": persons},
        ]
    }
    return {
        "movies": [{"sort": {"method": "year", "order": "ascending"}, "filter": flt}],
        "episodes": [{"sort": {"method": "random", "order": "ascending"}, "filter": flt}],
    }


def fetch_seasonal_items_for_theme(theme: dict[str, Any], limit: int = 120) -> list[dict[str, Any]]:
    """Tiered Kodi-filter-first matcher: accurate dynamic filters -> lazy content lookup -> holiday-only genre fallback."""
    items: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    def _collect(raw_list: list[dict[str, Any]], flag: int) -> None:
        for r in raw_list:
            norm = normalize_kodi_item(r, flag | FLAG_SEASONAL)
            if norm and norm["path"] not in seen_paths:
                seen_paths.add(norm["path"])
                items.append(norm)

    def _run_spec(spec: dict[str, Any]) -> None:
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

    # Tier 1A: User-authored custom query_spec rules
    custom_spec = theme.get("query_spec") if isinstance(theme.get("query_spec"), dict) else None
    if custom_spec:
        _run_spec(custom_spec)

    # Tier 1B: Dynamic Kodi metadata filters (actor, director, studio, tag)
    min_pool = max(12, min(limit, limit // 5))
    persons = _extract_person_names(theme)
    actors = [str(a).strip() for a in (theme.get("actors") or []) if str(a).strip()]
    directors = [str(d).strip() for d in (theme.get("directors") or []) if str(d).strip()]
    studios = [str(s).strip() for s in (theme.get("studios") or []) if str(s).strip()]
    tags = [str(t).strip() for t in (theme.get("tags") or []) if str(t).strip()]
    for person in persons:
        if person not in actors:
            actors.append(person)
        if person not in directors:
            directors.append(person)
    dyn_or: list[dict[str, Any]] = []
    if actors:
        dyn_or.append({"field": "actor", "operator": "contains", "value": actors})
    if directors:
        dyn_or.append({"field": "director", "operator": "contains", "value": directors})
    if studios:
        dyn_or.append({"field": "studio", "operator": "contains", "value": studios})
    if tags:
        dyn_or.append({"field": "tag", "operator": "contains", "value": tags})
    if dyn_or and len(items) < min_pool:
        dyn_filter: dict[str, Any] = dyn_or[0] if len(dyn_or) == 1 else {"or": dyn_or}
        _collect(KodiRPC.get_movies(limit=limit // 2, kodi_filter=dyn_filter), FLAG_MOVIE)
        _collect(KodiRPC.get_episodes(limit=limit // 2, kodi_filter=dyn_filter), FLAG_EPISODE)

    # Tier 2: Lazier direct content lookups (holidays.json / title+plot keywords) ONLY if Tier 1 came up short
    if len(items) < min_pool and not custom_spec:
        hl_spec = _load_holiday_query_spec(theme.get("keyword", ""))
        if hl_spec:
            _run_spec(hl_spec)

    if len(items) < min_pool and theme.get("keywords"):
        kw_list = list(theme["keywords"])
        mv_filter = {
            "or": [
                {"field": "title", "operator": "contains", "value": kw_list},
                {"field": "plot", "operator": "contains", "value": kw_list},
            ]
        }
        ep_filter = {
            "or": [
                {"field": "tvshow", "operator": "contains", "value": kw_list},
                {"field": "title", "operator": "contains", "value": kw_list},
                {"field": "plot", "operator": "contains", "value": kw_list},
            ]
        }
        _collect(KodiRPC.get_movies(limit=limit // 2, kodi_filter=mv_filter), FLAG_MOVIE)
        _collect(KodiRPC.get_episodes(limit=limit // 2, kodi_filter=ep_filter), FLAG_EPISODE)

    # Tier 3: Genre fallback ONLY for holiday themes (non-holidays stay accurate rather than padded)
    if len(items) < min_pool and theme.get("genres") and _is_holiday_theme(theme):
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
    seasons_data = _load_seasons_json()
    custom_map = get_custom_seasons()

    while cursor < end_ts:
        dt = datetime.datetime.fromtimestamp(cursor, tz=datetime.timezone.utc)
        cur_date = dt.date()
        next_midnight_dt = datetime.datetime.combine(
            cur_date + datetime.timedelta(days=1),
            datetime.time(0, 0),
            tzinfo=datetime.timezone.utc,
        )
        day_end_ts = min(end_ts, int(next_midnight_dt.timestamp()))

        theme = resolve_theme_for_date(cur_date, seasons_data=seasons_data, custom_map=custom_map)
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
    seasons_data = _load_seasons_json()
    custom_map = get_custom_seasons()
    return [
        resolve_theme_for_date(
            base + datetime.timedelta(days=offset),
            seasons_data=seasons_data,
            custom_map=custom_map,
        )
        for offset in range(max(1, days))
    ]


def get_month_calendar(year: int, month: int) -> dict[str, Any]:
    """Return full month calendar structure (Sun-Sat grid + daily resolved/custom themes)."""
    cal = calendar.Calendar(firstweekday=6)  # Sunday first
    weeks = cal.monthdatescalendar(year, month)
    seasons_data = _load_seasons_json()
    custom_map = get_custom_seasons()
    days_out: list[dict[str, Any]] = []
    for wk in weeks:
        for dt in wk:
            theme = resolve_theme_for_date(
                dt,
                seasons_data=seasons_data,
                custom_map=custom_map,
            )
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
