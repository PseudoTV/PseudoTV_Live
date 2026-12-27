# Multi-Room Setups & Examples

PseudoTV Live supports several ways to run multiple Kodi boxes across your home. Every setup uses each box's in-memory HTTP proxy (`:50001`) rather than slow static XML/M3U files on SMB, and works best when all boxes share a [centralized MySQL/MariaDB Kodi library](https://kodi.wiki/view/MySQL) and [network media sources](https://kodi.wiki/view/Adding_video_sources) (`smb://` / `nfs://`).

> **Important:** Give every Kodi box a unique **Friendly Instance Name** (`Remote_NAME`) in **Settings → General**. Duplicate instance names are ignored.

---

## Comparison of Multi-Room Configurations

| Mode | Needs Always-On Primary? | Needs Shared MySQL + SMB/NFS? | Same Lineup & Timeline Across Rooms? | Outlier Rooms Allowed? | Best For |
|---|---|---|---|---|---|
| **1. Primary + Client Mode** *(Recommended if one box stays on)* | **Yes** | Yes (or primary serves paths) | **Yes** (live SSE mirror, zero drift) | No (clients mirror primary) | One always-on HTPC/Shield + any secondary boxes |
| **2. Peer Lineup Clone & Sync** *(Best if you power boxes off)* | **No** | Yes | **Yes** (deterministic daily seed) | **Yes** (`Enable_Peer_Lineup_Sync` opt-in) | Households that sleep/power off Kodi boxes when leaving a room |
| **3. ZeroConf Peer Mesh** | Partial (cached XMLTV while valid) | Yes (`share_verified`) | Merged per-box channels | Yes (each box owns its own) | Different rooms owning different specialty channels |
| **4. Hybrid (Shared Core + Outliers)** | **No** | Yes | Yes on synced boxes | **Yes** | Main TVs synced + Kids/Guest room with custom channels |
| **5. Static Export / Remote URLs** | Depends on host | Yes | Static snapshot only | Yes | Third-party IPTV apps requiring static `.m3u`/`.xml` files |

---

## 1. Independent Peer Lineup Clone & Sync *(Best When Boxes Are Powered Off)*

**Best for:** Turning off the basement Kodi box, walking to the living room or bedroom, and picking right back up on the **exact same channels, numbers, rules, and timeline** — without needing any other Kodi box left powered on.

**How it works:**
- Each participating box opts in via **Settings → Multiroom → Allow Peer Lineup Sync / Clone** (`Enable_Peer_Lineup_Sync = true`).
- In Channel Studio, open **Multiroom Proxy → Clone My Lineup → All Online Peers** (`POST /api/peers/clone`).
- PseudoTV copies your channel configs (`id`, `number`, `name`, `groups`, `source_type`, `source_paths`, `rules`) to every opted-in online peer.
- Each box runs its own fast in-memory HTTP proxy independently and uses **deterministic daily schedule seeding** (`builder.py`) so `random` and `interleave` channels resolve in the exact same order across rooms.

**Settings:**
- `Enable_ZeroConf` = `ON`
- `Enable_Peer_Lineup_Sync` = `ON` (on each participating box)
- `Enable_Client` = `OFF`

---

## 2. Primary Server + Multiroom Client Mode *(Recommended When One Box Stays On)*

**Best for:** Setups where one Kodi box (e.g. a living-room Shield or always-on HTPC) stays running 24/7 and secondary boxes are lightweight streaming sticks.

**How it works:**
- Secondary boxes turn on **Multiroom Client Mode** (`Enable_Client = true`) and link via **Multiroom Proxy → Link This Box as a Multiroom Client** (`http://<PRIMARY_IP>:50001`).
- The client's `pvr.iptvsimple` points straight at the primary's `/pseudotv.m3u`, `/pseudotv.xml`, and `/genres.xml`, and subscribes to `/events` (SSE) for instant guide updates with zero local channel building.

**Trade-off vs. Option 1:** Zero duplicate building, but if the primary box goes offline, clients cannot receive guide updates or `/now/*` resolution once cached programmes expire.

---

## 3. ZeroConf Peer Mesh (Merged Independent Lineups)

**Best for:** Rooms that each contribute their own specialty channels (e.g., Office builds *Tech & Docs*, Living Room builds *4K Movies*, Basement builds *Retro TV*) and share them into one combined guide.

**How it works:**
- `Enable_ZeroConf = ON`, `Enable_Client = OFF`, `Enable_Peer_Lineup_Sync = OFF`.
- Each box builds its own channels and automatically merges online `share_verified` peers into its M3U/XMLTV feeds.
- Use **Settings → Multiroom → Peers Included in Lineups** (`Disabled_Peers`) to check/uncheck which peers appear in this box's guide.
- If a peer goes offline, its cached XMLTV stays playable while programmes are still valid; once expired, offline peer channels are hidden and the peer's provider logo dims until it returns.

---

## 4. Hybrid (Shared Core + Independent Outliers)

**Best for:** Keeping main TVs (Living Room, Basement, Bedroom) identical while leaving a Kids Room or Guest Room with its own curated lineup.

**How it works:**
- Enable `Enable_Peer_Lineup_Sync = ON` on the main TVs so **Clone My Lineup** keeps them in sync.
- Leave `Enable_Peer_Lineup_Sync = OFF` on the Kids/Guest box. Clones automatically skip it (`Outlier (Sync OFF)`), and `POST /api/channels/batch` blocks remote clone overwrites (`403`), so its local lineup stays untouched.

---

## 5. Static File Export / External Remote URLs

**Best for:** External IPTV players or legacy tools that require static `.m3u` / `.xml` files on disk.

**Settings:**
- `Enable_File_Export = ON` (writes `pseudotv.m3u`, `pseudotv.xml`, `genres.xml` to `User_Folder` alongside the live HTTP proxy), or set `Remote_M3U` / `Remote_XMLTV` / `Remote_GENRE` to pull from an external source.
- **Note:** Slower disk/SMB I/O and no live SSE push updates compared to Options 1–3.

---

## Recommended Configuration

- **If at least one Kodi box stays powered on or awake (Recommended default):** Use **Option 2 (Primary Server + Multiroom Client Mode)**. It gives you a true single source of truth over SSE with zero config drift, zero duplicate library scans/builds, and guaranteed identical live EPG/timelines across every room.
- **If you shut down/sleep every Kodi box when leaving a room:** Use **Option 1 (Independent Peer Lineup Clone & Sync)**:
  1. Configure a shared **MySQL/MariaDB** Kodi library and **SMB/NFS** media paths on all boxes.
  2. Give each box a unique **Friendly Instance Name** in **Settings → General**.
  3. On every box you want synced, enable **Settings → Multiroom → Enable Peer Instances Over Network** (`ON`) and **Allow Peer Lineup Sync / Clone** (`ON`), leaving **Multiroom Client Mode** (`OFF`). *(Leave `Allow Peer Lineup Sync / Clone` `OFF` on any outlier room.)*
  4. Build or edit your channels in Channel Studio on any box, then click **Multiroom Proxy → Clone My Lineup → All Online Peers**.
