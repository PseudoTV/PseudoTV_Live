![PseudoTV Live](https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/plugin.video.pseudotv.live/resources/images/fanart.jpg)
[![PseudoTV Live](https://opengraph.githubassets.com/b515e27858c045536f54116a571f79bda90cde077f4a9e87af8908cb0801b6a2/PseudoTV/PseudoTV_Live)](https://github.com/PseudoTV/PseudoTV_Live)

# PseudoTV Live for Kodi™

> **Note:** All code in this project is written by a human developer. AI tools are used solely for linting, code review, and quality assurance purposes.

## What is it?

PseudoTV Live transforms your Kodi Library and Sources (Plugins, UPnP, etc...) into linear TV similar to broadcast television, complete with configurable channels & advanced channel rules. Interface provided by Kodi via IPTV Simple PVR Backend.

This version of the project is a ground-up rework around an in-memory core and the browser-based **Channel Studio**:

- **In-memory guide engine** — channels, EPG, SQLite-indexed seasonal specs, and caches live in RAM (SQLite-backed), served gzip'd with ETags; builds are incremental and pause under memory pressure.
- **Channel Studio** — a single-page web editor at `http://<host>:50001/` (with a first-time Welcome Guide & interactive Quick Tour) featuring tabs for Channels, Live EPG Guide, DVR & Timers, Seasonal Calendar, Multiroom Proxy, Backup & System (with Settings), and Help & About; open it from Kodi via QR code. Instance tabs show live 🟢/⚪/🔴 status dots.
- **Library Picker, Dynamic XSP & Smart Picks** — build channels from TV Networks, Movie Studios, Decades, Smart Playlists, Library Folders, Add-ons, Dynamic XSP rules, Trakt/MDBList lists, or OpenRouter AI, with real-time **Live Match Preview** and 3-state per-channel rule overrides.
- **EPG catch-up VOD & Auto-Next** — selecting any past *or future* programme in the guide plays it from the start as a PVR broadcast; Auto-Next chains scheduled programmes with OnNext overlays, EDL mid-roll breaks, and EDL skip-intro (VOD/Catchup/DVR/Playlist playback so linear TV stays synced to EPG).
- **Fillers & Seasonal Calendar** — `Pre-Roll → Bumpers → Ratings & Codecs` before content, Kodi version bumpers (Mid/Post-Roll), root-fallback-only `Chance %`, static `Post-Roll Count` / Auto Post-Roll TV rounding, and shareable `.json` packs for **Custom Shared Filler Lists** and **Seasonal Calendar** events (using native Kodi `actor`/`director`/`studio`/`tag` filters).
- **Durations that stick** — missing runtimes are parsed (file headers / yt-dlp), fingerprint-cached, and optionally written back to your Kodi library.
- **Multi-room** — LAN discovery, peer status dots, share verification (central DB / shared paths), and automatic **Peer Lineup & CRDT Sync** for channels, seasonal overrides, custom fillers, and playback bookmarks (`play_ledger`) without duplicating PVR channels.
- **MCP Server (AI & Kodi Control)** — standalone zero-dependency stdio MCP server (`plugin.video.pseudotv.live/tools/pseudotv_mcp.py`) that auto-discovers whichever PseudoTV Live instance is online (`localhost:50001`, `/api/peers`, or UDP port `49153`), configures settings, builds channels/packs, and proxies safe Kodi JSON-RPC controls with no Kodi HTTP webserver required. See [MCP Server Wiki](https://github.com/PseudoTV/PseudoTV_Live/wiki/MCP-Server).

## What it isn't!

PseudoTV Live is not an IPTV service, it does not provide content or support live streams. Users are required to supply media via Kodi library.

---

[Changelog](https://github.com/PseudoTV/PseudoTV_Live/raw/master/plugin.video.pseudotv.live/changelog.txt)

[Wiki: Github](https://github.com/PseudoTV/PseudoTV_Live/wiki)

[Forum: Kodi](https://forum.kodi.tv/showthread.php?tid=355549)

[Discussion: Kodi](https://forum.kodi.tv/showthread.php?tid=346803)

[Discussion: Github](https://github.com/PseudoTV/PseudoTV_Live/discussions)

[Discussion: Reddit](https://www.reddit.com/r/PseudoTV/)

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
