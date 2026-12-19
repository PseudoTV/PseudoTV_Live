# Getting Started

## Requirements

- **Kodi 19+ (Matrix or newer)** with a populated video library (movies/TV) — PseudoTV builds channels from what you already have.
- **`pvr.iptvsimple`** (IPTV Simple Client) — the PVR backend PseudoTV feeds. Install from the Kodi repo if missing.
- Optional but recommended: `script.module.requests` (installed automatically), a central **MySQL Kodi library** or shared network paths for multi-room, and `script.trakt` if you use Trakt.

## Install

1. Install PseudoTV Live from the PseudoTV repository (or zip). Kodi enables it and the background service starts.
2. On first run the welcome dialog offers quick actions: open **Channel Studio**, addon settings, import/recover channels, or select a server (multi-room).
3. If prompted, raise Kodi's **settings level** to *Advanced* or *Expert* — several PseudoTV settings only appear at higher levels.

## First lineup (two options)

### Option A — Autotune (fastest)

1. Settings → Channels → enable **Autotune Channels**.
2. PseudoTV samples your library per category (shows, movies, genres, networks, music…) and fills channel slots automatically.
3. Wait for the first build (status shows in Channel Studio's header), then open the Kodi TV guide.

### Option B — Build by hand (full control)

1. Leave Autotune **off** (this reveals the Channel Manager button).
2. Press **Channel Manager** → scan the QR → **Channel Studio** opens in your browser.
3. Create channels: **+ Create with AI** (describe it in English), **Smart Picks & Trakt** (browse Trakt lists), or add a channel manually with paths + groups + [Rules](Rules).
4. Save — PseudoTV rebuilds the guide in the background.

## How it wires into Kodi

PseudoTV runs an HTTP server (default `http://<host>:50001`) and **configures IPTV Simple itself**:

| Feed | URL | Purpose |
|---|---|---|
| M3U | `http://<host>:50001/pseudotv.m3u` | Channel list (with catch-up attributes) |
| XMLTV | `http://<host>:50001/pseudotv.xml` | Programme guide (EPG) |
| Genres | `http://<host>:50001/pseudotv.genres` | Genre text → DVB colour mapping |

You normally don't touch these — but if you ever need to verify: Settings → Channels → **IPTV Simple Settings**, or the launch buttons in the same group. Refresh interval is 15 minutes with caching disabled, so guide edits propagate on their own; enable **Auto PVR Refresh** (Miscellaneous) for instant refreshes after edits.

## Verify it works

1. Open the Kodi **TV guide** — channels appear with logos, numbers and a populated EPG.
2. Tune a channel — playback starts with the channel bug overlay.
3. Select a **past** programme in the guide → it plays from the beginning (catch-up VOD).
4. Let a show end → the next scheduled programme auto-starts (see [Playback & Auto-Next](Playback-and-Next-Show)).

## Where to go next

- [Settings](Settings) — every option with defaults and recommendations.
- [Rules](Rules) — shape each channel (order, filters, scheduling, PINs).
- [Channel Studio](Web-Channel-Manager) — the browser editor in depth.
- [Fillers](Fillers) — bumpers, ratings, ads and trailers between shows.
- Stuck? The [Kodi forum support thread](https://forum.kodi.tv/showthread.php?tid=355549) or [Discord](https://discord.com/channels/726310663605190662/726310664032878602).

## Multi-room (several Kodi boxes)

1. Install PseudoTV on each box; give each a unique **Instance Name** (Settings → Multi-room).
2. Use a **central MySQL Kodi library** or identical shared network paths so every box resolves the same media.
3. Instances discover each other automatically (ZeroConf/Bonjour on Windows — **Install Bonjour** button if needed). The Channel Studio instance tabs show peers with green/grey/red status dots.
4. Open Channel Studio on any box to manage the shared lineup.
