# Home

**PseudoTV Live** turns your Kodi library into an always-on set of live TV channels. It builds a virtual channel lineup from the movies, shows and music you already own, keeps a rolling electronic programme guide (EPG) for them, and serves it to Kodi through IPTV Simple — so you can browse, flip and watch your own content like broadcast television.

![PseudoTV Live](https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/plugin.video.pseudotv.live/resources/images/fanart.jpg)

[Website](https://www.pseudotvlive.com) · [YouTube](https://www.youtube.com/@PseudoTVLive) · [Discussions](https://github.com/PseudoTV/PseudoTV_Live/discussions) · [Reddit](https://www.reddit.com/r/PseudoTV) · [Discord](https://discord.com/channels/726310663605190662/726310664032878602) · [Bluesky](https://bsky.app/profile/pseudotv.com) · [Kodi Forum support thread](https://forum.kodi.tv/showthread.php?tid=355549)

## What it does

- **Virtual channels** — Autotune samples your library into a ready-made lineup, or build channels by hand from folders, smart playlists, plugin paths and more.
- **Live guide (EPG)** — a rolling XMLTV guide served to `pvr.iptvsimple`, with genre colours, catch-up (play any past/future programme from the start), and channel logos.
- **Channel Studio** — a full channel editor in any browser on your LAN (phone, tablet, PC): channels, rules, EPG, DVR, seasons, backups, settings.
- **Rules** — per-channel control over ordering, interleaving, filters, scheduling, fillers and playback behaviour (see [Rules](Rules)).
- **Fillers** — bumpers, MPAA rating cards, adverts and trailers inserted between programmes (see [Fillers](Fillers)).
- **Auto-Next** — when a show ends the next scheduled programme starts automatically (see [Playback & Auto-Next](Playback-and-Next-Show)).
- **Multi-room** — several Kodi boxes share one lineup over LAN discovery, with a central MySQL library or shared paths.
- **Seasonal channels** — holiday-themed channels that rotate to the nearest upcoming holiday.
- **DVR** — save programmes to PseudoTV's own recordings list, schedule watch/record timers.
- **MCP Server** — zero-dependency stdio MCP server (`tools/pseudotv_mcp.py`) with LAN auto-discovery to configure PseudoTV, build channels/packs, and control Kodi from any AI IDE (see [MCP Server](MCP-Server)).

## Quick start

1. **Install** PseudoTV Live plus `pvr.iptvsimple` (IPTV Simple Client) — see [Getting Started](Getting-Started).
2. Open **Settings → Channels** and turn on **Autotune Channels** (or leave it off and build channels yourself in Channel Studio).
3. PseudoTV configures IPTV Simple automatically (M3U/XMLTV/genre URLs on `http://<host>:50001`). Open **Settings → Channels → PVR & Live TV Settings** if you want to verify.
4. Open the Kodi TV guide — your channels appear with a live EPG. Flip channels like normal TV.
5. Press **Channel Manager** in settings (or the context menu) to scan the QR code and open **Channel Studio** in a browser for full editing.

## Documentation

| Page | What it covers |
|---|---|
| [Getting Started](Getting-Started) | Install, first run, IPTV Simple wiring, first lineup |
| [Settings](Settings) | Every setting with defaults, dependencies and tips (Kodi dialog + Web Studio tab) |
| [Rules](Rules) | Every per-channel rule: what it does, its options, and when it runs |
| [Channel Studio](Web-Channel-Manager) | The Web UI editor: channels, rules, live EPG, DVR, seasons, multiroom, settings, backups |
| [Multi-Room Setups](Multiroom) | Peer Lineup Clone & Sync, Primary/Client mode, ZeroConf mesh, hybrid outliers, and recommended setup |
| [Opening Channel Studio from Kodi](Channel-Manager) | QR launcher & Kodi context-menu shortcuts to open the Web Studio |
| [Fillers](Fillers) | Bumpers, ratings, adverts, trailers and EDL mid-rolls |
| [Playback & Auto-Next](Playback-and-Next-Show) | How playback works, catch-up VOD, auto-next, skip intro, troubleshooting |
| [Kodi PVR & IPTV Simple Knowledge](Kodi-PVR-and-IPTV-Simple-Knowledge) | Developer reference: Kodi PVR, JSON-RPC and `pvr.iptvsimple` internals |
| [MCP Server (AI & Kodi Control)](MCP-Server) | One-time AI IDE setup, LAN auto-discovery, channel/settings tools, and built-in Kodi JSON-RPC proxy |

## The short version

1. **Autotune** builds a starting lineup from your video library, or open **Channel Studio** and build one by hand.
2. **Rules** shape each channel — sort order, duration, filters, scheduling, fillers and playback behaviour.
3. PseudoTV keeps building the guide in the background and serves it to IPTV Simple.
4. Flip channels in Kodi, or manage everything from a browser with **Channel Studio**.

Two levels of configuration apply to every channel: **global** defaults set in Settings, and **per-channel** rules set in Channel Studio. The per-channel rule always wins. That distinction is explained on [Settings](Settings) and in full on [Rules](Rules).

> **Multi-room note:** Each PseudoTV Live instance on your network must have a unique **Instance Name** and use universal/centralised media paths — see the [Kodi MySQL centralized database guide](https://kodi.wiki/view/MySQL) and [Adding video sources](https://kodi.wiki/view/Adding_video_sources). Duplicate instance names are not allowed; any duplicate instance or colliding channel ID is ignored. See [Channel Studio](Web-Channel-Manager) → Multiroom.
