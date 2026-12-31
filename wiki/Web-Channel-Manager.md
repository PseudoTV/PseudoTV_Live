# Channel Studio

Channel Studio is PseudoTV Live's full editor in a browser. Any phone, tablet, or PC on your local network can manage your channels, guide, DVR, and settings — no Kodi window needed.

> **Note:** The legacy in-Kodi Channel Manager window has been retired; all channel creation, editing, rules, EPG, DVR, and multi-room management live in **Channel Studio**.

## Opening Channel Studio (Browser or Kodi)

| Entry point | Where | Notes |
|---|---|---|
| Direct URL (fastest) | Any browser on your LAN | Open `http://<kodi-ip>:50001/` (or `http://localhost:50001/` on the same machine). |
| **Launch Channel Studio** | Kodi → PseudoTV Settings → Channels | Shows a scannable QR code with your LAN URL for a phone or tablet. |
| **Add to PseudoTV Live** | Kodi context menu on a library folder | Visible when Autotune is off; adds the folder directly to the next free channel slot. |
| **Channel Studio / Edit Channel** | Kodi context menu on a folder or guide entry | Opens the QR launcher for Channel Studio. |

Requirements:
- Kodi must be running with the PseudoTV Live service active (**Server Status** in Settings → Multi-room shows when it is ready).
- Your phone, tablet, or PC must be on the same local network.

## Page layout

1. **Header** — title, **Quick Tour** button (opens the first-time Welcome Guide & interactive UI walkthrough), **Rebuild Guide** button, live stats strip (channels, guide size, cache, build state), and a storage-advisory banner when the cache folder needs attention.
2. **Tab bar** — eight tabs: **Channels**, **Live EPG Guide**, **DVR & Timers**, **Seasonal Calendar**, **Fillers**, **Multiroom**, **Backup & System**, **Help & About**.
3. **Instance tabs** — one button per PseudoTV instance ("This Box" plus discovered LAN peers), each with a **status dot**: 🟢 green = online, ⚪ grey = offline (previously seen), 🔴 red = error/unreachable. Clicking a tab switches every data call to that instance's host.
4. **Content area** — one panel per tab.
5. **Footer** — project links (website, YouTube, GitHub, Reddit, Discord, Bluesky, Kodi forum) with icons.

Switching tabs or instances while the channel form has unsaved edits prompts for confirmation first.

## Tabs

| Tab | What's in it |
|---|---|
| **Channels** | Filter/search box, channel table (number, logo, name, groups, source badge + rule summary), **+ New Channel**, **+ Smart Picks**, **Channel Defaults** (global build/guide/interleave/filter defaults), **Autotune**, **Delete All**. Selecting a row opens the editor (below). |
| **Live EPG Guide** | Scrollable EPG grid with group filter, channel/show search, a moving "now" line, and a programme detail modal with **Watch on Kodi** (plays via catch-up VOD from the start), **Auto-Tune Timer**, **Schedule Recording**, **Save to DVR** and **Edit Channel**. |
| **DVR & Timers** | DVR recordings table (PseudoTV's own recordings, served as M3U VOD entries) and scheduled watch/record timers. |
| **Seasonal Calendar** | Month grid of holidays/seasons; click a day to edit (date key `MM-DD` or `YYYY-MM-DD`, theme name, search keyword, genres, tagline, logo, Kodi metadata rules including Actor/Director/Studio/Tag/Genre). Includes **Export Pack** / **Import Pack** (`.json`), **+ Add Custom Season**, and automatic multiroom sync. |
| **Fillers** | Global Pre-Roll / Mid-Roll / Post-Roll settings, `Include_PTVL_Bumpers` & `Include_Kodi_Bumpers` (Pre-Roll only), custom `Filler_Folder` (local or VFS `smb://`/`nfs://` with Kodi Path Picker), resource packs (`Codecs`, `Ratings`, `Bumpers`, `Adverts`, `Trailers`), Custom Shared Filler Lists, Indexed Pool browser, and **Test Channel Match**. |
| **Multiroom** | Peer list with status dots, online/offline detail, **Peer Lineup Clone & Automatic Sync**, share verification, and collapsed **Multiroom & HTTP Proxy Settings**. |
| **Backup & System** | Download/import **Channels JSON**, **Full System Dump**, **Clean Start**, RAM/SQLite breakdown, and **Settings** (**General**, **Playback & Overlays**, **Media & Durations**, **AI & Integrations**). See [Settings](Settings). |
| **Help & About** | Three sub-tabs: **Wiki & Docs** (searchable documentation), **Diagnostics** (Debug logging, Dead-Path Health, Live Logs), and **About & Community**. |

## Editing a channel

1. **Select a row** in the Channels table (or create a new channel from the editor) to open the form: channel number, name, source paths (ordered tags — click × to remove, **+ Add** opens a path browser, **Manual** accepts `plugin://`, `multipath://`, `http://` or filesystem paths), groups, and logo (click to set a URL, **Search** opens a logo picker grid).
2. **Toggles** — enabled, radio, favorite, catch-up.
3. **Rules** — the editor exposes the current rule set as fields: order + block size, grid alignment, pin lock, unwatched-only, rating cap, vignette/MST3K, keyword include/exclude, programme spacing, guide horizon (`min_days`), force subtitles, no-Trakt, rollback watched, info-on-tune, skip intro, commercial break, hide channel, deduplicate, exclude specials, min/max duration (minutes), min/max year, min star rating, active hours and days of week. Full semantics on [Rules](Rules).
4. **Save** validates (name 2–127 characters, at least one path) then POSTs to the selected instance. **Cancel** discards, **Clear** resets to a blank template (with confirmation).

### Smart Picks & Trakt

**Smart Picks & Trakt** opens a modal that browses Trakt lists for channel ideas:

- **Device auth by default** — click to generate a device code, scan the QR (or click the link) on your phone, approve in Trakt; PseudoTV receives the token automatically. No typing.
- With a **Trakt Client ID** configured (Advanced section), public lists *and* your own lists appear for one-click channel creation.
- Picks pre-fill name, paths and rules; review in the editor before saving.

### AI channel creation

**+ Create with AI** describes a channel in plain English ("90s sci-fi shows after 8pm", "Star Trek in stardate order"). It requires **Enable OpenRouter AI Channel Builder** and an OpenRouter API key in **Settings → AI & Integrations** (if unconfigured or on error, the modal reports the exact error and how to fix it instead of silently falling back). The AI returns ordered media IDs (`imdb`/`tmdb`/`tvdb`/`trakt`) matched against your Kodi library in `default` list order, greying out missing items while keeping them queued for future scans. For zero-signup local recommendations, use **+ Smart Picks** (which searches Kodi + public/user Trakt & MDBList lists and shows total pick duration).

In the **Channel Editor** (`+ New Channel` / **Edit**):
- **Picker-only Source Paths**: Use **`+ Library Picker`** or **`+ Smart Picks`** to choose paths—`source_type` is detected automatically (`Auto: <Type>`).
- **Multi-select Fillers & Per-Channel Overrides**: Pick `None (Disable Fillers)`, `Pre-Roll`, `Bumpers (Pre-Roll)`, `Ratings & Codecs (Pre-Roll)`, `Commercials (Post / Mid-Roll)`, `Trailers (Post / Mid-Roll)`, and/or `Post-Roll` (or leave as `Global Default`), set per-channel **Pre-Roll %**, **Post-Roll %**, and **Post-Roll Count**, and use 3-state `Global Default / Force On / Off (Disable)` overrides for **Rollback Watched**, **Info on Tune**, **Skip Intro (EDL)**, and **EDL Mid-Rolls**. Live Match Preview shows placeholder rows indicating where fillers will be inserted.
- **Unified Smart Picks, AI & List Matcher (`+ Smart Picks`):** Combines **Create with AI**, **Ask Your Library**, and **Trakt & MDBList** into three tabs sharing a single **`+ Make Channel`** footer button (plus **Build 3-Ch Pack** and an **AI Key** settings shortcut). AI and Trakt/MDBList builders support both **Add Now (Background Match)** and cancelable **Wait for Full Match**; strict-order mixed movie/episode lineups automatically materialize to a static `.m3u` basic playlist.
- **Channel Editor & Attention Helpers:** Includes multi-click **Active Days** checkboxes, searchable **Include/Exclude Studios** multiselect dropdowns, dynamic **Decade** buttons starting from the earliest decade in your Kodi library, a **Multi-Path Grouping Number** input, and a clickable/hoverable **`need attention`** badge in the Channels toolbar.
- **Hover `ⓘ` tooltips**: Hover over any field, rule, checkbox, or button for a brief description and concrete example.
- **Custom Web UI CSS (`custom.css`)**: Expand **Settings → General → Custom Web UI CSS** to override `:root` theme variables without altering the default layout.
- **Diagnostics Live Logs & DB Health**: **Help & About → Diagnostics** shows your active **Kodi Databases** (`Video:` / `Music:` schema or SQLite file) next to **Kodi Build**, **Dead-Path Health (Pruned Missing Media)** for movies/episodes/tracks, and a live viewer for in-memory PseudoTV activity and `kodi.log` tails (`Errors & Warnings`, `PseudoTV & IPTV Simple`, `Recent kodi.log`).

## Multi-room behaviour

- Data calls go to the **selected instance's host**, so one browser can manage every instance from the same tab bar.
- **Peer Lineup Clone & Independent Sync (`Multiroom` tab):** Each participating box opts in via **Multiroom → Allow Peer Lineup Sync / Clone**; boxes with it disabled remain independent outliers with their own local lineup. Click **Clone My Lineup → All Online Peers** to push your full channel list, numbers, sources, and rules to all opted-in online LAN peers. Combined with a shared Kodi MySQL library and network sources, every opted-in box builds and serves the exact same channels and timeline independently without needing an always-on primary box.
- The Multiroom tab checks each peer's live status for the green/grey/red dots; viewing a peer's channels updates the tab if that box goes offline.
- Peers must run a central Kodi MySQL library **or** shared network sources (verified in the peer list as "share verified") for channel media to resolve on every box. See [Home](Home) → Multi-room note.

## Floating widgets

- **Now Playing** (bottom right) polls playback state; dismissible with ✕.
- **Building** shows background guide builds; dismissible with ✕.

## Confirmations and alerts

| Message | When |
|---|---|
| "You have unsaved channel edits…" | Leaving the Channels tab or switching instance with edits |
| "Clear this channel to a blank template?" | **Clear** |
| "Delete all channels?" (Delete All) | Removing the whole lineup to start clean |
| "Channel name must be 2-127 characters." / "…at least one path" | **Save** validation |
| "Channel Saved", "Settings saved", "Import complete", "Backup created" | Successful operations |

## Recent Additions

- **Channel Health Badges**: Flags enabled channels with errors or empty guides (`need attention` pill in the Channels toolbar).
- **Bulk Channel Actions**: Select multiple channels via row checkboxes to **Enable**, **Disable**, **Apply Preset**, **Rebuild**, or **Delete Selected** in one batch.
- **Clone & Saved Rule Presets**: Duplicate any channel with **Clone**, and save/apply reusable rule presets in the Channel Editor.
- **Decade Quick-Presets & Strict Air Date**: One-click `60s`–`20s` pills next to `Year From`/`Year To` plus **Strict Episode Air Date**.
- **Prime Radio Genres + Raw Toggle**: Music genres roll up into ~22 prime radio categories by default, with a **Show all raw genres** toggle when browsing.
- **AI 3-Channel Pack Builder**: Generate a complementary 3-channel pack from one prompt (**Build 3-Ch Pack** in the AI Channel Builder).
- **Dead-Track Health (Help & About → Diagnostics)**: View pruned missing audio tracks, clear flagged paths, or trigger Kodi **Clean Music Library** / **Clean Video Library** directly from the browser.

## See also

- [Getting Started](Getting-Started) — Kodi sources, MySQL centralized DB & setup
- [Rules](Rules) — every per-channel rule and its options
- [Settings](Settings) — global settings reference
- [Fillers](Fillers) — pre-roll/post-roll/mid-roll configuration
