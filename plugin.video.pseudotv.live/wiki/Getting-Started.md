# Getting Started

## Requirements

- **Kodi 19+ (Matrix or newer)** with a populated video library (movies/TV) — PseudoTV builds channels from what you already have.
- **`pvr.iptvsimple`** (IPTV Simple Client) — the PVR backend PseudoTV feeds. Install from the Kodi repo if missing.
- Optional but recommended: `script.module.requests` (installed automatically), a central **MySQL Kodi library** or shared network paths for multi-room, and `script.trakt` if you use Trakt.

## Kodi Library Prerequisites (Official Kodi Wiki)

PseudoTV Live builds channels from your existing Kodi library. Before starting, make sure Kodi has your media scanned and (for multi-room) shared properly:

- **Adding Media Sources:** [Adding video sources](https://kodi.wiki/view/Adding_video_sources) · [Adding music sources](https://kodi.wiki/view/Adding_music_sources) · [Naming video files (Movies & TV)](https://kodi.wiki/view/Naming_video_files)
- **Network Shares:** [SMB / File sharing](https://kodi.wiki/view/SMB) (use `smb://` or `nfs://` paths rather than local drive letters if sharing across devices)
- **Centralized Multi-Room Database:** [MySQL / MariaDB setup](https://kodi.wiki/view/MySQL) · [`advancedsettings.xml`](https://kodi.wiki/view/Advancedsettings.xml)
- **Smart Playlists & PVR:** [Smart playlists (`.xsp`)](https://kodi.wiki/view/Smart_playlists) · [Kodi PVR](https://kodi.wiki/view/PVR) · [IPTV Simple Client](https://kodi.wiki/view/Add-on:IPTV_Simple_Client)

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

1. Open **Channel Studio** in any browser on your LAN at `http://<kodi-ip>:50001` (or launch the QR dialog from Kodi's **Channel Manager** setting / context menu).
2. Create channels in the **Channels** tab: **`+ New Channel`** (pick sources via **`+ Library Picker`** or **`+ Smart Picks`** — source type is auto-detected), **`+ Create with AI`** (OpenRouter key required), or **`+ Smart Picks`** (Kodi + Trakt/MDBList lists).
3. Configure [Rules](Rules) and **Save Channel** — PseudoTV rebuilds the guide in the background.

## How it wires into Kodi

PseudoTV runs an HTTP server (default `http://<host>:50001`) and **configures IPTV Simple itself**:

| Feed | URL | Purpose |
|---|---|---|
| M3U | `http://<host>:50001/pseudotv.m3u` | Channel list (with catch-up attributes) |
| XMLTV | `http://<host>:50001/pseudotv.xml` | Programme guide (EPG) |
| Genres | `http://<host>:50001/genres.xml` | Genre text → DVB colour mapping |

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

1. Install PseudoTV on each box; give each a unique **Friendly Instance Name** in **Settings → General**.
2. Set up a [centralized MySQL/MariaDB Kodi library](https://kodi.wiki/view/MySQL) and [network SMB/NFS sources](https://kodi.wiki/view/Adding_video_sources) so every box resolves the same media paths.
3. **Enable Peer Instances Over Network** (`Enable_ZeroConf`, on by default in **Settings → Multiroom**) discovers peers automatically over LAN. The Channel Studio top bar shows each box with green/grey/red status dots.
4. Choose how your rooms stay in sync:
   - **Independent Peer Clone & Sync (Recommended when boxes sleep/power off):** Enable **Allow Peer Lineup Sync / Clone** (`Enable_Peer_Lineup_Sync`) in **Settings → Multiroom** on each participating box (any box with it disabled remains an independent outlier with its own lineup), then open **Multiroom Proxy → Clone My Lineup → All Online Peers**. This copies your channel lineup, rules, and deterministic daily schedule seed to every opted-in online peer — **without** writing slow static M3U/XMLTV files to SMB. Each box runs its own fast in-memory HTTP proxy independently, so shutting down the basement box never interrupts the living room or bedroom.
   - **Primary / Client Mode (Thin Client):** Link a secondary box via **Multiroom Proxy → Link This Box as a Multiroom Client** (or **Settings → Multiroom → Multiroom Client Mode**) to stream M3U/XMLTV directly from an always-on primary box.
   - See [Multi-Room Setups](Multiroom) for all 5 multi-room configurations (Clone & Sync, Primary/Client, ZeroConf Mesh, Hybrid Outliers, Static Export) and our recommended setup.
