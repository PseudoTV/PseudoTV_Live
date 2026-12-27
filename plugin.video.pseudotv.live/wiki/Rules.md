# Rules

Rules are the per-channel settings that shape **what goes into a channel, how it is ordered and scheduled, and how it behaves during playback**. Every channel carries its own rule map (`rules` on the channel object); a per-channel rule always overrides the global default in [Settings](Settings).

> **Note:** The old numbered rule system (rule IDs `100`–`1200`, `{id: {values: …}}` maps) was removed. Rules are now plain named keys — the ones documented below — edited in the **Channel Studio** channel editor (browser) or set programmatically by the AI builder.

## Where to edit rules

| Surface | How |
|---|---|
| **Channel Studio** (browser) | Channels tab → select a channel → the editor form has dedicated fields for ordering, filters, scheduling, playback and overlay rules (see the tables below). Save the channel to persist. |
| **Smart Picks & AI** | **"+ Smart Picks → Create with AI"** writes a curated rule set or `ai_items` list for the described channel (order, rating cap, daypart, vignette, …). Review or match afterwards. |
| **Source Browser** (in Kodi) | The Kodi-side path/rules dialog can toggle common rules (`order`, `interleave_count`, `marathon_count`, `exclude_watched`, `rating_max`, `keyword_include`, `programme_spacing`, `vignette`, `pin_lock`, `min_days`, …). |

## How rules are applied

When a channel is (re)built, the engine runs in this order:

1. **Content filters** — extras/strm/3D toggles, watched/specials exclusion, year, rating, duration and keyword filters reduce the candidate items.
2. **Deduplicate** — the same file path appears once (on by default).
3. **Order** — the chosen sort/interleave strategy arranges the remaining items.
4. **Spacing & limit** — `programme_spacing` avoids back-to-back repeats of the same title; `max_items` caps the channel length.
5. **Scheduling** — `grid_align_min`, `active_hours` and `days_of_week` lay items onto the timeline; `min_days` decides how far ahead the guide is kept filled.
6. **Served guide** — `hide_channel`, `exclude_from_m3u`/`exclude_from_xmltv`, `hide_groups`, `renumber`, `guide_label` and `logo_override` control how the channel appears in M3U/XMLTV.

## Build filters (content selection)

| Rule key | Type | Default | What it does |
|---|---|---|---|
| `exclude_watched` | bool | off | Drop items with a playcount > 0 (unwatched-only channel). |
| `exclude_specials` | bool | off | Drop Season 0 (specials) episodes. |
| `year_min` / `year_max` | int | 0 (off) | Keep only items whose year is within the range. `year_min=1980, year_max=1999` = a 90s channel. |
| `rating_min` | number | 0 (off) | Minimum **star rating** (0–10, Kodi `rating` field). |
| `rating_max` | string | "" (off) | Maximum **MPAA/VCHIP** rating, e.g. `PG-13`, `TV-14`, `R`. Anything above it is dropped. |
| `min_duration` / `max_duration` | int (seconds) | 0 (off) | Duration window. The Channel Studio form asks for **minutes** and stores seconds. Example: `min_duration=5400` keeps only items ≥ 90 min (movies). |
| `keyword_include` | string | "" | Case-insensitive substring that must appear in the item's title, path or plot. |
| `keyword_exclude` | string | "" | Substring that disqualifies an item. |
| `include_genres` / `exclude_genres` | list of strings | `[]` | Require at least one matching genre (`include_genres`), or drop any item matching `exclude_genres`. |
| `ai_items` | list of dicts | `[]` | Ordered list of curated items (`type`, `title`, `year`, `season`, `episode`, `ids`) matched against Kodi by `imdb`/`tmdb`/`tvdb`/`trakt` or title+year. Mixed movie/episode `ai_items` with `order="default"` are materialized into a `.m3u` basic playlist to preserve exact order. |
| `include_extras` / `exclude_extras` | bool | global `Enable_Extras` | Include/exclude movie extras & featurettes (`-trailer`, `/extras/`, `featurette`, `behind the scenes` tokens). |
| `include_strms` / `exclude_strm` | bool | global `Enable_Strms` | Include/exclude `.strm` files. |
| `include_3d` / `exclude_3d` | bool | global `Enable_3D` | Include/exclude 3D files (`.3d.`, `.sbs.`, …). |
| `deduplicate` | bool | **on** | One entry per unique file path. Set `false` to allow the same file in multiple slots. |

**Example — clean 80s action movies only:**

```json
{
  "year_min": 1980, "year_max": 1989,
  "rating_max": "R",
  "keyword_include": "action",
  "order": "year"
}
```

## Ordering

| Rule key | Values | What it does |
|---|---|---|
| `order` | `default` \| `random` \| `episode` \| `series_marathon` \| `unwatched_first` \| `recent_first` \| `year` \| `duration` \| `interleave` | How items are arranged before scheduling. |
| `interleave_count` | int ≥ 1 | Block size for `interleave` (and `path_mode: interleave`/`balanced`) — consecutive items per show or source path before rotating. Global fallback: `Enable_Even` / `Interleave_Set`. |
| `marathon_count` | int ≥ 2 | Episodes per block for `series_marathon` (default 4). |
| `seed` | int | Optional RNG seed so `random` is reproducible across rebuilds. When omitted, `ChannelBuilder` uses a deterministic daily seed (`crc32(channel_id:day)`) so multi-room peers stay in sync. |

Order meanings:

- `default` — library/playlist order (becomes `interleave` automatically when the global `Enable_Even` > 1).
- `episode` — sort by title → season → episode.
- `series_marathon` — episode order, then blocks of `marathon_count` episodes per show (binge chunks rotating between series).
- `interleave` — episode order, then round-robin blocks of `interleave_count` per title (classic "one episode of each show" rotation).
- `unwatched_first` — unwatched items first (episode order inside each group).
- `recent_first` — newest `dateadded` first.
- `year` / `duration` — ascending year or runtime.
- `random` — shuffle (use `seed` for a stable shuffle).

**Visual output examples** (given `Show A [E1, E2, E3]`, `Show B [E1, E2]`):

```text
episode          → A-E1, A-E2, A-E3, B-E1, B-E2
interleave (1)   → A-E1, B-E1, A-E2, B-E2, A-E3
interleave (2)   → A-E1, A-E2, B-E1, B-E2, A-E3
series_marathon  → A-E1..E4, B-E1..E4, A-E5..E8
unwatched_first  → [all playcount=0 in episode order], then [watched]
random           → B-E2, A-E1, B-E1, A-E3, A-E2  (server-side + deduped)
```

### Multi-path integration (`path_mode` & `path_repeat`)

When a channel combines multiple `source_paths`, `path_mode` controls how they merge:

| Rule key | Values | What it does |
|---|---|---|
| `path_mode` | `interleave` (default) \| `balanced` \| `append` | How multiple paths are combined at fetch time. |
| `path_repeat` | bool (or global `Interleave_Repeat`) | Cycle shorter paths so they don't drop out early. |

**Visual output examples** (given `Path A [A1, A2, A3]`, `Path B [B1]`):

```text
interleave              → A1, B1, A2, A3
interleave + path_repeat→ A1, B1, A2, B1, A3, B1
balanced                → A1, B1   (equal cap per path)
append                  → A1, A2, A3, B1
```

**Example — two episodes of each show, rotating:**

```json
{ "order": "interleave", "interleave_count": 2 }
```

## Scheduling

| Rule key | Type | Default | What it does |
|---|---|---|---|
| `programme_spacing` | int (slots) | 0 (off) | Minimum gap between two programmes with the same title. `programme_spacing=4` never airs the same show within 4 slots. |
| `max_items` | int | 0 (unlimited) | Cap the channel at N items. |
| `grid_align_min` | int (minutes) | 0 (off) | Align programme starts to an N-minute grid (e.g. `30` for classic :00/:30 broadcast alignment). |
| `active_hours` | `HH-HH` | "" (all day) | Only schedule inside this local-hour window; wraps midnight. Example: `20-06` = primetime/overnight channel. Minutes allowed (`20:30-6`). |
| `days_of_week` | comma list | "" (all days) | Only schedule on these days, first 3 letters: `mon,tue,fri`. |
| `min_days` | int (days) | global `Min_Days` | Per-channel guide horizon — how many days ahead this channel's schedule is kept filled. |
| `force_rebuild` | bool | off | One-shot flag: rebuild this channel on the next update, then it clears itself. |

## Additional Filters & Overrides

| Rule key | Type | Default | What it does |
|---|---|---|---|
| `strict_aired_year` | bool | off | When `year_min`/`year_max` is set, filter TV episodes by each episode's original air date (`firstaired`) instead of the series premiere year. |
| `only_watched` | bool | off | Include only already-watched items (rewatch / sleep mode). |
| `min_resolution` / `max_resolution` | string | "" | Filter by video resolution tier (`sd`, `720p`, `1080p`, `4k`). |
| `include_studios` / `exclude_studios` | list / comma string | "" | Keep or skip items matching the specified studios or networks. |
| `daypart` | string | "" | Prioritize `day_family` (6am–8pm) or `night_mature` (9pm–5am) ratings. |
| `logo_override` | string | "" | Custom logo URL or Kodi image path overriding the fuzzy-matched logo. |
| `guide_label` | string | "" | Short prefix label shown before the channel name in M3U/XMLTV. |
| `renumber` | number | 0 | Override displayed channel number in M3U/XMLTV without changing channel ID. |
| `skip_intro_max` | int (sec) | 300 | Max seconds from episode start to scan for EDL intro-skip markers. |
| `exclude_from_m3u` | bool | off | Omit channel from the M3U playlist while keeping it in the editor/XMLTV. |
| `exclude_from_xmltv` | bool | off | Omit channel programmes from XMLTV while keeping it in the editor/M3U. |

**Example — weekday-afternoon block on a 30-minute grid:**

```json
{ "active_hours": "15-18", "days_of_week": "mon,tue,wed,thu,fri", "grid_align_min": 30, "rating_max": "TV-PG" }
```

**Visual schedule examples:**

```text
programme_spacing=2 : [Seinfeld, Friends, Cheers, Seinfeld, ...] (never < 2 slots apart)
grid_align_min=30   : 12:00 Show (25m) → 12:25 Ads/Trailer (5m) → 12:30 Next Show
active_hours="20-06": 06:00–20:00 "Channel — Off-Air" → 20:00–06:00 Scheduled Shows
```

## Player rules (during playback)

| Rule key | Type | Default | What it does |
|---|---|---|---|
| `show_onnext` | bool | global `OnNext_Mode` | `false` disables the "Up Next" prompt on this channel. |
| `disable_overlay` | bool | off | Turn off all overlay visuals (channel bug, vignette, OSD) for this channel. |
| `show_channel_bug` | bool | global `Enable_ChannelBug` | `false` hides the corner channel logo for this channel (useful for burn-in-prone screens). |
| `vignette` | `scanlines` \| `vignette` \| `crt` \| `mst3k` \| custom path/URL | "" (off) | Screen effect overlay (or custom PNG/GIF/WebP path/URL) shown during playback. |
| `overlay_idle_bg` | `black` \| `static` \| `green` \| `custom` | global `Overlay_Idle_BG` | Background shown behind the overlay when no video is playing or between transitions. |
| `overlay_idle_bg_custom` | path / URL | "" | Custom image path/URL used when `overlay_idle_bg` is `"custom"`. |
| `mst3k` | bool | off | Mystery Science Theater silhouette bars (also reachable via `vignette: "mst3k"`). |
| `force_subtitles` | bool | off | Force subtitles on for this channel. |
| `disable_trakt` | bool | global `Disable_Trakt` | Exclude this channel from Trakt scrobbling. |
| `rollback_watched` | bool | global `Rollback_Watched` | Restore playcount/resume after playback so PseudoTV never dirties your library. |
| `restart_percentage` | int (%) | global `Replay_Percentage` | Per-channel "restart from beginning?" prompt threshold. |
| `info_on_change` | bool | global `Enable_OnInfo` | Show the info OSD when this channel is tuned. |
| `skip_intro` | bool | global `Enable_Skip_Intro` | Enable EDL intro auto-skip on this channel. |
| `skip_intro_max` | int (seconds) | `300` | Largest intro window (from start) the EDL skip will jump to. |
| `pin_lock` | string (PIN) | "" | Require this PIN before the channel plays (prompted on tune). |
| `commercial_break` | bool | global `Enable_Midroll` | Force EDL mid-roll breaks on this channel. |
| `commercial_break_min` | int (minutes) | global `Midroll_Min_Minutes` (45) | Minimum programme length before a mid-roll insert counts. |

**Example — locked late-night channel:**

```json
{ "pin_lock": "1234", "active_hours": "21-5", "rating_max": "R", "show_channel_bug": false }
```

## Guide / served-channel filters

These rules change how the channel is **published** to IPTV Simple (M3U/XMLTV), not what it contains:

| Rule key | Type | What it does |
|---|---|---|
| `hide_channel` | bool | Keep the channel out of the served lineup entirely (still builds, not exposed). |
| `media_vod` | bool | Omit the channel from Live TV / EPG (no channel number) and publish its lineup (up to 100 items) into Kodi **PVR → Recordings** as an on-demand folder (`media="true"`). Default: `false`. |
| `exclude_from_m3u` | bool | Exclude from the M3U playlist (no tune-able channel). |
| `exclude_from_xmltv` | bool | Exclude from the XMLTV guide. |
| `hide_groups` | list of names | Drop these group names from the channel's `group-title` (keeps the channel but not the group). |
| `renumber` | number | Publish the channel under a different channel number (supports decimals for subchannels, e.g. `5.1`). |
| `guide_label` | string | Prefix shown before the channel name in the guide (e.g. `HD`). |
| `logo_override` | path/URL | Force a specific channel logo instead of the auto-resolved one. |

## Raw stream properties

| Rule key | Type | What it does |
|---|---|---|
| `kodiprops` | list of `key=value` | Emitted as `#KODIPROP:` lines on the M3U entry (inputstream, headers, etc.). |
| `extvlcopt` | list of `key=value` | Emitted as `#EXTVLCOPT:` lines (VLC-style options for other players). |

## See also

- [Settings](Settings) — the global defaults these rules override
- [Channel Studio](Web-Channel-Manager) — where rules are edited in the browser
- [Fillers](Fillers) — pre-roll/post-roll/EDL mid-roll configuration
- [Playback & Auto-Next](Playback-and-Next-Show) — how player rules behave at runtime
