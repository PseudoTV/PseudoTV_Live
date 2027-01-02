# MCP Server (AI IDE & Kodi Control)

PseudoTV Live ships a standalone, zero-dependency stdio **Model Context Protocol (MCP)** server at `plugin.video.pseudotv.live/tools/pseudotv_mcp.py`. Configure it **once** in any MCP-compatible AI IDE (Antigravity, Claude Code, Cursor, Codex, etc.) to manage whichever PseudoTV Live instance is currently online — and control Kodi directly without enabling Kodi's built-in HTTP webserver.

## How Auto-Discovery Works

Whenever a tool is called, the MCP server resolves an online instance automatically in this order:

1. Explicit `url` or `instance` argument passed to the tool (or `PSEUDOTV_URL` env var).
2. Sticky active instance (re-verified every 15 seconds, with automatic failover if it goes offline).
3. Localhost probe: `http://127.0.0.1:50001/api/status` (also loads LAN peers from `/api/peers`).
4. UDP beacon listener on port `49153` (`PTVL_MEM_PEER_V1`) to find any online LAN instance (PC, Livingroom Shield, Bedroom, etc.).

No extra Python packages are required (stdlib only), and it runs outside Kodi so it adds **0 KB RAM** to Kodi/Shield.

## One-Time IDE Setup

Add this entry to your IDE's MCP configuration file:

```json
{
  "mcpServers": {
    "pseudotv-live": {
      "command": "python",
      "args": ["D:/GitHub/PseudoTV_Live/plugin.video.pseudotv.live/tools/pseudotv_mcp.py"]
    }
  }
}
```

Optional environment variable to pin a preferred host:

```json
"env": { "PSEUDOTV_URL": "http://192.168.0.123:50001" }
```

Quick connectivity check from a terminal:

```bash
python D:/GitHub/PseudoTV_Live/plugin.video.pseudotv.live/tools/pseudotv_mcp.py --check
```

## Tool Reference (26 Tools)

### Instance Discovery & Health
| Tool | Description |
|---|---|
| `list_instances` | Discover and list all online PseudoTV Live instances on localhost and LAN. |
| `select_instance` | Pin the active target by friendly name (e.g. `"Kodi Livingroom"`) or base URL. |
| `get_status` | Read version, uptime, RAM/SQLite stats, cache counts, and system info (`/api/status`). |
| `get_pvr_sync` | Read Kodi PVR / IPTV Simple sync status (`/api/pvr_sync`). |
| `export_backup` | Export full system backup JSON (`/api/export/full`). |
| `get_logs` | Read recent PseudoTV Live / proxy log lines (`/api/logs`). |

### PseudoTV Configuration & Channels
| Tool | Description |
|---|---|
| `get_settings` | Read redacted PseudoTV Live settings (API keys/secrets are never returned). |
| `update_settings` | Update PseudoTV Live settings (`POST /api/settings`). |
| `list_channels` | List all configured channels (`GET /api/channels`). |
| `upsert_channels` | Create or update channels with full rules, time slots, sub-channel numbers, and fillers (`POST /api/channels/batch`). |
| `delete_channels` | Delete one or more channels by channel ID (`POST /api/channels/batch`). |
| `get_guide` | Fetch the rolling EPG guide slice (`GET /api/guide`). |
| `rebuild_guide` | Rebuild the EPG guide for one `channel_id` or all channels (`POST /api/rebuild`). |

### Smart Picks, Packs, Fillers & Seasonal
| Tool | Description |
|---|---|
| `list_starter_packs` | List built-in and custom saved Starter Packs. |
| `apply_starter_pack` | Add a Starter Pack using decimal sub-channel numbers (`base`, `base.1`, `base.2`, ...). |
| `discover_dynamic_packs` | Discover themed Trakt & MDBList sub-channel packs (optionally matched against Kodi library). |
| `create_ai_channel` | Generate or preview a single channel from plain English with full inferred rules. |
| `create_ai_pack` | Generate a themed 2–6 channel pack from plain English. |
| `recommend_library` | Query the local Kodi library (*Ask Your Library*) and return matched items + inferred rules. |
| `inspect_fillers` | Inspect filler pool counts, remote health (iSpot, TrailerDB, AVID), and items. |
| `test_filler_match` | Preview which fillers match a channel ID and inspect rejection reasons. |
| `get_seasonal_month` | Fetch the seasonal/holiday theme calendar for a month and year. |

### Kodi Control & Library Proxy (`POST /api/kodi/rpc`)
| Tool | Description |
|---|---|
| `kodi_playback` | Control playback: `now_playing`, `play_pause`, `stop`, `next`, `previous`, `seek`, `set_volume`, `toggle_mute`, `open_file`, `open_channel`. |
| `kodi_navigate` | Remote UI control: `up`, `down`, `left`, `right`, `select`, `back`, `home`, `info`, `context_menu`, `show_osd`, `send_text`, `notify`. |
| `kodi_library` | Library actions: `get_movies`, `get_tvshows`, `get_episodes`, `scan_video`, `scan_audio`, `clean_video`. |
| `kodi_rpc` | Direct safe Kodi JSON-RPC passthrough (allowed prefixes: `Player.`, `Application.`, `Input.`, `GUI.`, `VideoLibrary.`, `AudioLibrary.`, `PVR.`, `Playlist.`, `Addons.`, `Settings.`, `JSONRPC.`, `Files.GetDirectory`, `Files.GetSources`, `System.GetProperties`, `System.GetInfoLabels`, `System.GetInfoBooleans`). Destructive OS power commands (`System.Shutdown`/`Reboot`/`Suspend`/`Hibernate`) are blocked with `403 Forbidden`. |

## Example Prompts

- *"List my online PseudoTV Live instances and switch to Kodi Livingroom."*
- *"Create a 90s comedy movie channel after 9pm on weekends capped at PG-13 with bumpers and commercials, then rebuild the guide."*
- *"Apply the 80s Cable Lineup starter pack."*
- *"Check what is currently playing on Kodi, pause it, and set volume to 50."*
- *"Trigger a Kodi video library scan and notify the screen when done."*

See also: [Channel Studio](Web-Channel-Manager), [Settings](Settings), [Rules](Rules), [Multi-Room Setups](Multiroom).
