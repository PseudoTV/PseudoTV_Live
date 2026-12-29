# Channel Rules

Rules are the per-channel settings that control **what goes into a channel, how it is ordered and scheduled, and how it behaves during playback**. Any rule set on a channel overrides the global default in [Settings](Settings).

## Where to edit rules

| Place | How |
|---|---|
| **Channel Studio** (browser) | Open the **Channels** tab → click **Edit** on any channel. Every filter, sort order, schedule option, overlay, and playback toggle is right in the editor. Click **Save Channel** to apply. |
| **Smart Picks & AI** | **"+ Smart Picks → Create with AI"** automatically configures matching filters, ordering, daypart, or curated show/movie lists from your description. |
| **Source Browser** (in Kodi) | The Kodi-side source/rules dialog lets you toggle common rules (sort order, rating cap, keywords, overlay, PIN lock, etc.). |

## How rules are applied

When a channel builds its guide, PseudoTV runs these steps in order:

1. **Content filters** — extras/STRM/3D toggles, watched/specials filters, year/decade, resolution, rating, duration, genres, studios, and keywords narrow down the matching items.
2. **Remove duplicates** — keeps one entry per unique file (on by default).
3. **Ordering** — arranges the remaining items (Episode, Interleave, Marathon, Random, etc.).
4. **Spacing & limit** — prevents back-to-back repeats of the same title and applies any item limit.
5. **Scheduling** — aligns start times to a time grid, applies active hours / active days / daypart, and fills the guide ahead.
6. **Guide publishing** — controls visibility, VOD/Recordings mode, custom channel number, label prefix, and custom logo.

---

## Content Filters

| Rule | Options | Default | What it does |
|---|---|---|---|
| **Exclude Watched** | On / Off | Off | Skip items you have already watched. |
| **Only Watched** | On / Off | Off | Include **only** already-watched items (great for comfort/rewatch or sleep channels). |
| **Exclude Specials (S00)** / **Include Specials (S00)** | On / Off | Global **Ignore Specials (S00)** | Skip or include Season 0 specials. |
| **Year From / Year To** | Year (0 = off) | Off | Keep only items within this year range (e.g. `1980`–`1989` for an 80s channel). Quick decade buttons (`60s`–`20s`) fill this automatically. |
| **Strict Episode Air Date** | On / Off | Off | When a year range is set, check each TV episode's own air date instead of the series premiere year (e.g. keeps 90s episodes of a late-80s show out of an 80s channel). |
| **Minimum Star Rating** | 0–10 | Off | Require at least this star rating. |
| **Max Content Rating** | MPAA / TV rating | Off | Drop anything rated higher than the chosen cap (e.g. `PG-13`, `TV-14`, `R`). |
| **Min / Max Resolution** | `SD`, `720p`, `1080p`, `4K` | Off | Keep only items within the chosen video resolution range. |
| **Min / Max Duration** | Minutes | Off | Keep only items within this runtime range (e.g. Min `90` min for feature films only). |
| **Keyword Filter (Include)** | Comma-separated words | Empty | Item title, file path, or plot must contain at least one of these words. |
| **Keyword Filter (Exclude)** | Comma-separated words | Empty | Drop any item whose title, path, or plot contains these words. |
| **Include / Exclude Genres** | Multi-select | Empty | Require at least one matching genre, or drop items with excluded genres. |
| **Include / Exclude Studios** | Multi-select | Empty | Keep or skip items from specific studios or TV networks. |
| **Include / Exclude Movie Extras** | On / Off | Global **Include Movie Extras** | Include or skip trailers, featurettes, and behind-the-scenes clips. |
| **Include / Exclude .strm Files** | On / Off | Global **Include .strm Files** | Include or skip `.strm` shortcut files. |
| **Include / Exclude 3D Media** | On / Off | Global **Include 3D Media** | Include or skip 3D video files. |
| **Deduplicate Items** | On / Off | **On** | Keep only one entry per unique file path. Turn off to allow repeats. |
| **AI Curated List** | Auto-populated | Empty | Ordered list of shows/movies/episodes picked by AI. Mixed movie + episode lists with `Default` order keep their exact sequence. |

---

## Ordering & Multi-Path Mixing

| Rule | Options | What it does |
|---|---|---|
| **Sort / Playback Order** | `Default`, `Random`, `Episode Order`, `Series Marathon`, `Unwatched First`, `Recently Added`, `Release Year`, `Duration`, `Interleave` | How items are arranged before scheduling. `Default` keeps the library/playlist order (unless **Even Distribution** is enabled globally). |
| **Interleave Count** | Number ≥ 1 | Episodes/items per show before rotating to the next show (e.g. `1` = A, B, A, B; `2` = A, A, B, B). Falls back to global **Even Distribution** / **Interleave Count**. |
| **Marathon Count** | Number ≥ 2 | Episodes per binge block when using **Series Marathon** (default `4`). |
| **Random Seed** | Optional number | Keeps a `Random` channel in the same shuffle order across rebuilds. When left blank, PseudoTV uses a daily seed so synced multi-room boxes stay aligned. |
| **Multi-Path Mode** | `Interleave` (default), `Balanced`, `Append` | When a channel has multiple source folders/playlists: `Interleave` alternates between paths, `Balanced` caps each path equally, and `Append` plays one path after another. |
| **Loop Shorter Paths** | On / Off (or global **Loop Shorter Paths**) | Repeats shorter paths when interleaving so they don't drop out early. |

---

## Scheduling & Guide Horizon

| Rule | Options | Default | What it does |
|---|---|---|---|
| **Programme Spacing** | Slots (0 = off) | Off | Minimum gap between two airings of the same show/title (e.g. `4` prevents the same show from appearing within 4 slots). |
| **Max Items** | Number (0 = unlimited) | Unlimited | Cap the channel lineup at N items. |
| **Grid Alignment** | Minutes (0 = off) | Off | Snap programme start times to an N-minute clock grid (e.g. `30` for `:00` and `:30` starts). |
| **Active Hours** | `HH-HH` (e.g. `20-06`) | All day | Only air programmes during this local time window (supports overnight wrap like `20-06` and minutes like `20:30-06:00`). Off-hours show as Off-Air. |
| **Active Days** | Day checkboxes (`Mon`–`Sun`) | All days | Only schedule this channel on the checked days of the week. |
| **Daypart Priority** | `Daytime Family (6am–8pm)` / `Late Night Mature (9pm–5am)` | Off | Prioritizes family-friendly ratings during daytime or mature ratings at night. |
| **Guide Days** | Days | Global **Minimum Guide Days** | How many days ahead this channel's EPG schedule is built. |
| **Force Rebuild** | On / Off | Off | One-shot flag that forces a full rebuild of this channel on the next update, then resets itself. |

---

## Playback & Overlay Rules

| Rule | Options | Default | What it does |
|---|---|---|---|
| **Overlay Effect** | `Off`, `CRT Scanlines`, `Screen Vignette`, `MST3K Silhouette`, Resource Pack, or Custom Image | Global **Default Overlay Effect** | Visual overlay/bezel shown during playback on this channel. |
| **Idle / Between-Video Background** | `Global Default`, `Black`, `TV Static`, `Digital Green`, `Custom Image` | Global **Idle / Between-Video Background** | Background shown behind the overlay when no video is playing or between shows. |
| **MST3K Silhouette** | On / Off | Off | Adds the Mystery Science Theater theater silhouette overlay. |
| **Disable All Overlays** | On / Off | Off | Turns off all overlay visuals (channel bug, vignette/CRT, and mini-OSD) on this channel. |
| **Show Channel Bug** | On / Off | Global **Enable Channel Bug** | Hide the corner channel logo on this channel (useful for burn-in-prone screens). |
| **Show Up Next** | On / Off | Global **Show OnNext** | Disable the "Coming Up Next" prompt on this channel. |
| **Show Info on Change** | On / Off | Global **Show Info on Channel Change** | Show the info banner whenever you tune to this channel. |
| **Restart Prompt (%)** | 0–99% | Global **Replay Prompt Percentage** | Offer a "Restart from beginning" prompt if you tune in past this completion percentage. |
| **PIN Lock** | PIN digits | Off | Require this PIN before the channel plays. |
| **Force Subtitles** | On / Off | Off | Force subtitles on for this channel. |
| **Auto-Skip Intro (EDL)** | On / Off | Global **Auto-Skip Intro** | Automatically skip intro markers found in `.edl` files. |
| **Skip Intro Window** | Seconds | `300` | Maximum seconds from the start of an episode to look for an EDL intro marker. |
| **Commercial Breaks (EDL)** | On / Off | Global **Insert EDL Mid-Roll Breaks** | Insert mid-roll breaks at EDL commercial marks during playback. |
| **Mid-Roll Min Duration** | Minutes | Global **Mid-Roll Min Duration** (`45`) | Shortest programme length eligible for EDL mid-roll breaks. |
| **Disable Trakt Scrobbling** | On / Off | Global **Disable Trakt Scrobbling** | Exclude this channel from Trakt scrobbling. |
| **Rollback Watched Status** | On / Off | Global **Rollback Watched Status** | Restore Kodi watched/resume status after playback so channel surfing never marks shows watched. |

---

## Guide Publishing & Stream Options

| Rule | Options | What it does |
|---|---|---|
| **Hide Channel** | On / Off | Keep the channel built in Channel Studio without publishing it to Kodi PVR. |
| **VOD / Recordings Mode** | On / Off | Publish this channel's items (up to 100) into Kodi **PVR → Recordings** as an on-demand folder instead of a live TV channel. |
| **Exclude from Channel List (M3U)** | On / Off | Omit the channel from the live channel playlist while keeping its guide entries. |
| **Exclude from Guide (XMLTV)** | On / Off | Omit programme listings from the EPG while keeping the channel tunable. |
| **Hide Groups** | Group names | Strip specific group names from this channel in Kodi PVR without removing the channel. |
| **Renumber Channel** | Number (decimals OK, e.g. `5.1`) | Override the channel number shown in Kodi PVR without changing its internal slot. |
| **Guide Label Prefix** | Short text (e.g. `HD`) | Add a short prefix badge before the channel name in the guide. |
| **Custom Channel Logo** | Path or URL | Override the auto-matched channel logo with a specific image. |
| **Kodi Stream Properties** | `key=value` lines | Advanced stream properties (e.g. inputstream or HTTP headers) passed to Kodi. |
| **Player Options (EXTVLCOPT)** | `key=value` lines | Advanced player options passed to external/VLC-compatible players. |

## See also

- [Settings](Settings) — the global defaults these rules override
- [Channel Studio](Web-Channel-Manager) — where rules are edited in the browser
- [Fillers](Fillers) — pre-roll, post-roll, and EDL mid-roll setup
- [Playback & Auto-Next](Playback-and-Next-Show) — how player rules behave at runtime
