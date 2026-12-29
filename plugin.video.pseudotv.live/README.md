![PseudoTV Live](https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/plugin.video.pseudotv.live/resources/images/fanart.jpg)

# PseudoTV Live for Kodi™

> **Note:** All code in this project is written by a human developer. AI tools are used solely for linting, code review, and quality assurance purposes.

## What is it?

PseudoTV Live transforms your Kodi Library and Sources (Plugins, UPnP, etc…) into
**linear broadcast-style television** — configurable channels, advanced channel
rules, a rolling EPG with catch-up, PVR auto-next, and multi-room sync. The
interface is provided by Kodi via the IPTV Simple PVR backend, and everything is
managed from **Channel Studio**, the built-in web editor.

This build (`0.9.0+mem`) is a ground-up rework around an in-memory guide
engine and a single-page web UI.

## What it isn't!

PseudoTV Live is **not** an IPTV service. It does not provide content or support
live streams. Users are required to supply media through their own Kodi library.

---

## Features

### In-memory guide engine
- Channels, EPG, string tables and caches live in RAM with SQLite persistence;
  M3U, XMLTV and genres are served gzip'd with ETags instead of written to disk.
- Incremental background builds that pause and re-queue under memory pressure —
  safe on low-RAM boxes like the Shield.
- Compact, zlib-quantized metadata storage keeps guide memory small.

### Channel Studio (web UI)
- Single-page editor at `http://<host>:50001/` (lazy-loaded & gzip'd) — seven tabs: **Channels**, **Live EPG Guide**, **DVR & Timers**, **Seasonal Calendar**, **Multiroom Proxy**, **Backup & System** (with Settings sub-tabs), and **Help & About**.
- Includes a first-time **Welcome Guide & interactive Quick Tour**, drag-and-drop channel reordering, and a **Live Match Preview** (with optional **Show Fillers** toggle).
- Open it from Kodi with the **Channel Manager** button (QR code) or the context menu; scan from your phone or open on any LAN browser.
- Instance tabs with live status dots (🟢 online / ⚪ offline / 🔴 error) for this box and every discovered peer.
- **Delete All** / **Clean Start** for a fast reset, full backup export/import (including `custom_seasons` and `custom_fillers`), and a live RAM/cache breakdown.
- Built-in searchable **wiki** and official links in **Help & About**.
- Active tab, settings sub-tab, and wiki page are restored after a refresh.

### Linear TV from your own library
- Movies, TV shows, music, playlists and smart playlists (XSP) become always-on
  channels with numbering, groups, favourites and radio support.
- **Auto-Tune** builds a complete lineup from your library (networks, genres,
  studios, music genres, seasonal, recommended) with progress feedback.
- Auto-generated **EPG (XMLTV)** with artwork, DVB genre colours, ratings and
  plot synopses; season/episode data included.

### EPG playback & Auto-Next
- Selecting **any past or future programme** in the guide plays it **from the
  start** as a PVR broadcast (catch-up VOD) — the OSD shows *that* programme's
  title, art and plot, not what is currently airing.
- **Auto-Next**: when a show ends, the next scheduled programme starts
  automatically (PseudoTV callback + Kodi native EPG-tag chaining), with an
  **OnNext** preview overlay (text/artwork/OSD/UpNext modes).
- **EDL support**: EDL mid-roll breaks (global or 3-state per-channel override), plus EDL auto skip-intro restricted to VOD/Catchup/DVR/Playlist playback so linear TV stays aligned with EPG start times.
- Radio channels play through Kodi's music-playlist path.

### Channel rules & Seasonal Calendar
- Named per-channel rules (no legacy numbered rule IDs) for content filters, ordering/interleave, scheduling windows (`active_hours`, `days_of_week`), PIN locks, overlays, fillers (including `None` / 3-state `Global Default / Force On / Off` overrides), and guide presentation — edited directly in Channel Studio. See the wiki [Rules](https://github.com/PseudoTV/PseudoTV_Live/wiki/Rules) page.
- **Seasonal Calendar**: Tiered Kodi-filter-first matching (`actor`, `director`, `studio`, `tag` with holiday-only genre fallbacks), SQLite-indexed `holidays.json`, and shareable `.json` **Seasonal Packs**.

### Media pipeline
- Missing runtimes are parsed from file headers or yt-dlp, **fingerprint-cached**
  (survives renames), and optionally written back to the Kodi library through a
  low-priority queue.
- **YouTube**: silent yt-dlp calls, yt-dlp discovery on every platform, an
  in-process `script.module.youtube.dl` fallback, and a YouTube duration parser;
  paste a `cookies.txt` in Channel Studio settings.
- Trailers carry year/genre/resolution/network/studio/MPAA metadata so fillers
  pair with the right era and channel.

### Fillers
- `Pre-Roll → Bumpers → Ratings & Codecs` before content (1 entry each), dedicated Kodi version bumper pool (Mid/Post-Roll only, gated by `Post-Roll %`), root-fallback-only `Chance %` (quarter-step dropdowns), static `Post-Roll Count` (matches first, then generics), and Auto Post-Roll TV network rounding.
- **Custom Shared Filler Lists** (collapsible in Settings → Fillers & Media): curate, export, and import `.json` packs using any Kodi VFS/network protocol (`special://`, `upnp://`, `plugin://`, `smb://`, `nfs://`, `http(s)://`, etc.).

### Trakt & AI (optional)
- **Trakt device-code auth**: scan the QR / click once on your phone — no
  typing. Smart Picks browses public Trakt lists (and your own lists with a
  Client ID) to create channels in one click.
- **OpenRouter AI** channel builder and artwork fallback (bring-your-own-key).

### Multi-room (multi-instance)
- LAN discovery (ZeroConf/Bonjour) with peer **status dots** and **share verification** (central MySQL Kodi library or shared network paths required).
- **Peer Lineup Clone & Automatic CRDT Sync**: Opt-in boxes automatically sync channel lineups, seasonal calendar overrides, custom shared filler lists, and playback bookmarks (`play_ledger`) with startup/beacon catch-up, **Outlier** room support, and duplicate PVR channel suppression.
- Outlier peer M3U/XMLTV/genres merge under friendly-name groups; artwork/logo/duration caches exchange between online instances.
- Requirement: each instance needs a **unique Instance Name** and universal media paths — duplicates are ignored.

### Overlays & extras
- Channel bug (with transparency/position controls), OnNext overlay, info-on-
  tune OSD, replay prompt, PIN locks, vignette/MST3K effects, idle timer.

---

## Resources

PseudoTV Live ships with and/or depends on the following optional resource addons:

- **Images**: `resource.images.pseudotv.logos`, `resource.images.studios.white`,
  `resource.images.studios.coloured`, `resource.images.moviegenreicons.white/.transparent`,
  `resource.images.musicgenreicons.text`, `resource.images.overlays.crttv`
- **Video**: `resource.videos.bumpers.pseudotv`, `resource.videos.bumpers.kodi`,
  `resource.videos.ratings.mpaa.classic`, `resource.videos.adverts.pseudotv`,
  `resource.videos.trailers.pseudotv`

---

## Requirements

- Kodi **19 (Matrix)** or newer
- `pvr.iptvsimple` (IPTV Simple Client) enabled
- A populated Kodi video/music library

## Install

Install from the **PseudoTV Repository** (`repository.pseudotv`), or sideload the
addon zip. After install, enable the addon — PseudoTV configures IPTV Simple's
M3U/XMLTV/genre URLs itself.

---

## Quick Start

1. Install and enable PseudoTV Live + IPTV Simple Client.
2. Turn on **Autotune Channels** (Settings → Channels) for a ready-made lineup,
   or leave it off and build by hand.
3. Press **Channel Manager** → scan the QR → **Channel Studio** opens in your
   browser (or go straight to `http://<host>:50001/`).
4. Create channels (**+ Create with AI**, **Smart Picks & Trakt**, or manual
   paths + rules) and Save.
5. Return to Kodi's **Live TV** — your channels and EPG appear there. Select a
   past programme to watch it from the start; let a show end to see Auto-Next.

Full walkthrough: the wiki's [Getting Started](https://github.com/PseudoTV/PseudoTV_Live/wiki/Getting-Started) page.

---

## Configuration Categories

| Category | What you can set |
|----------|------------------|
| Channels | Autotune, Channel Studio launcher, channel list, backup/restore, PVR/IPTV Simple launchers |
| Options | Shared cache folder, artwork packs, EPG art, guide horizon, build behaviour, playlist-change detection |
| Global | Playback method, seek, overlays (channel bug/OnNext), durations + storage target, skip intro, interleave defaults |
| Fillers | Pre/post-roll, resource packs, EDL mid-rolls, random chances |
| Multi-room | Server status/port, instance info, ZeroConf discovery, server picker |
| Integrations | OpenRouter AI models/artwork, Trakt client ID/username (device auth in Channel Studio) |
| Miscellaneous | Utilities menu, QR links, debug logging, log/snapshot submit, PVR refresh, static file export, API pacing |

---

## Documentation

- [Wiki home](https://github.com/PseudoTV/PseudoTV_Live/wiki) — Getting Started, Settings, Rules, Channel Studio, Fillers, Playback & Auto-Next
- [Changelog](https://github.com/PseudoTV/PseudoTV_Live/raw/master/plugin.video.pseudotv.live/changelog.txt)
- [Kodi forum support thread](https://forum.kodi.tv/showthread.php?tid=355549)
- [GitHub Discussions](https://github.com/PseudoTV/PseudoTV_Live/discussions) · [Reddit](https://www.reddit.com/r/PseudoTV/)

[![License](https://img.shields.io/github/license/PseudoTV/PseudoTV_Live?style=flat-square)](https://github.com/PseudoTV/PseudoTV_Live/blob/master/LICENSE)
[![Codacy Badge](https://img.shields.io/codacy/grade/efcc007bd689449f8cf89569ac6a311b.svg?style=flat-square)](https://www.codacy.com/app/PseudoTV/PseudoTV_Live/dashboard)
[![GitHub commit activity](https://img.shields.io/github/commit-activity/m/PseudoTV/PseudoTV_Live.svg?color=red&style=flat-square)](https://github.com/PseudoTV/PseudoTV_Live/commits?author=Lunatixz)
[![Kodi URL](https://img.shields.io/badge/Supports-Kodi%2019+-blue.svg?style=flat-square)](https://kodi.tv/download)
[![Donate to Kodi](https://img.shields.io/badge/Donate%20to-Kodi-blue.svg?style=flat-square)](https://kodi.tv/contribute/donate)
[![Donate to Lunatixzl](https://img.shields.io/badge/Donate%20to-Lunatixz-blue.svg?style=flat-square)](https://paypal.me/Lunatixz)

# Special Thanks:
- @xbmc If you are enjoying this project please donate to Kodi!
- @phunkyfish for his continued work and help with IPTV Simple.
- @IAmJayFord for awesome PseudoTV Live Icon/Fanart sets.
- @preroller for fantastic PseudoTV Live Bumpers.

# GitHub Sponsors

A huge thank you to our generous sponsors who help keep PseudoTV Live development going!

[![Sponsors](https://img.shields.io/github/sponsors/PseudoTV?label=Sponsors&style=for-the-badge)](https://github.com/sponsors/PseudoTV)

<!-- AUTO-SPONSORS-START -->
<!-- This section is auto-updated by GitHub Actions -->
*Sponsor list available on the [Sponsors page](https://github.com/sponsors/PseudoTV)*
<!-- AUTO-SPONSORS-END -->

### License

* [GNU GPL v3](http://www.gnu.org/licenses/gpl.html)
* Copyright 2009-2026

### Community

<p align="center"><a href="https://www.pseudotvlive.com"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/pseudotv.png" height="40" alt="PseudoTV Live"></a>&nbsp;&nbsp;<a href="https://www.youtube.com/@PseudoTVLive"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/youtube.png" height="40" alt="YouTube"></a>&nbsp;&nbsp;<a href="https://github.com/PseudoTV/PseudoTV_Live/discussions"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/github.png" height="40" alt="GitHub"></a>&nbsp;&nbsp;<a href="https://www.reddit.com/r/PseudoTV"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/reddit.png" height="40" alt="Reddit"></a>&nbsp;&nbsp;<a href="https://discord.com/channels/726310663605190662/726310664032878602"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/discord.png" height="40" alt="Discord"></a>&nbsp;&nbsp;<a href="https://bsky.app/profile/pseudotv.com"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/bluesky.png" height="40" alt="Bluesky"></a>&nbsp;&nbsp;<img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/instagram.png" height="40" alt="Instagram">&nbsp;&nbsp;<a href="https://forum.kodi.tv/forumdisplay.php?fid=231"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/kodi.png" height="40" alt="Kodi Forum"></a></p>
