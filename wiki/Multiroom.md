# Multi-Room Setups & Examples

PseudoTV Live supports several ways to run multiple Kodi boxes across your home. Every setup streams live guide data directly between boxes over your local network rather than relying on slow static files, and works best when all boxes share a [centralized MySQL/MariaDB Kodi library](https://kodi.wiki/view/MySQL) and [network media sources](https://kodi.wiki/view/Adding_video_sources) (`smb://` / `nfs://`).

> **Important:** Give every Kodi box a unique **Friendly Instance Name** in **Settings → General**. Duplicate instance names are ignored.

---

## Comparison of Multi-Room Configurations

| Mode | Needs Always-On Primary? | Needs Shared MySQL + SMB/NFS? | Same Lineup & Timeline Across Rooms? | Outlier Rooms Allowed? | Best For |
|---|---|---|---|---|---|
| **1. Primary + Client Mode** *(Recommended if one box stays on)* | **Yes** | Yes (or primary serves paths) | **Yes** (instant live sync, zero drift) | No (clients mirror primary) | One always-on HTPC/Shield + any secondary boxes |
| **2. Peer Lineup Clone & Sync** *(Best if you power boxes off)* | **No** | Yes | **Yes** (matching daily schedule) | **Yes** (opt-in per box) | Households that sleep/power off Kodi boxes when leaving a room |
| **3. ZeroConf Peer Mesh** | Partial (cached guide while valid) | Yes (shared library) | Merged per-box channels | Yes (each box owns its own) | Different rooms owning different specialty channels |
| **4. Hybrid (Shared Core + Outliers)** | **No** | Yes | Yes on synced boxes | **Yes** | Main TVs synced + Kids/Guest room with custom channels |
| **5. Static Export / Remote URLs** | Depends on host | Yes | Static snapshot only | Yes | Third-party IPTV apps requiring static `.m3u`/`.xml` files |

---

## 1. Primary Server + Multiroom Client Mode *(Recommended When One Box Stays On)*

**Best for:** Setups where one Kodi box (e.g. a living-room Shield or always-on HTPC) stays running 24/7 and secondary boxes are lightweight streaming sticks.

**How it works:**
- Secondary boxes turn on **Multiroom Client Mode** in **Settings → Multiroom** and link via **Multiroom Proxy → Link This Box as a Multiroom Client**.
- The client's Kodi PVR guide automatically points to the primary box and receives live guide updates with zero local channel building.

**Trade-off vs. Option 2:** Zero duplicate building, but if the primary box goes offline, clients cannot receive guide updates or tune new shows once cached guide entries expire.

---

## 2. Independent Peer Lineup Clone & Sync *(Best When Boxes Are Powered Off)*

**Best for:** Turning off the basement Kodi box, walking to the living room or bedroom, and picking right back up on the **exact same channels, numbers, rules, and timeline** — without needing any other Kodi box left powered on.

**How it works:**
- Each participating box opts in via **Multiroom Proxy → Allow Peer Lineup Sync / Clone** (or **Settings → Multiroom**).
- **Automatic Sync on Edits:** Whenever you add, edit, or remove a channel on an opted-in box, PseudoTV automatically pushes the updated lineup to all online opted-in peers in the background.
- **Automatic Catch-Up on Startup:** If a box was powered off when you made changes on another TV, it automatically checks online peers on startup and pulls the newest lineup.
- **No Duplicate PVR Channels:** Synced boxes automatically skip merging each other's redundant guide feeds into Kodi PVR, while any independent **Outlier** rooms still appear cleanly.
- **Manual Push / Pull:** You can also use **Clone My Lineup → All Online Peers** or the per-peer **Push** / **Pull** buttons and status badges (`Lineup Synced`, `Peer Newer`, `Out-of-date`, `Outlier`) on any peer card in **Multiroom Proxy**.
- Each box builds its own guide independently using the same daily schedule order so random and interleaved channels stay lined up across rooms.

**Settings:**
- **Enable Peer Instances Over Network** = `ON`
- **Allow Peer Lineup Sync / Clone** = `ON` (on each participating box)
- **Multiroom Client Mode** = `OFF`

---

## 3. ZeroConf Peer Mesh (Merged Independent Lineups)

**Best for:** Rooms that each contribute their own specialty channels (e.g., Office builds *Tech & Docs*, Living Room builds *4K Movies*, Basement builds *Retro TV*) and share them into one combined guide.

**How it works:**
- Turn **Enable Peer Instances Over Network** `ON`, and leave **Multiroom Client Mode** and **Allow Peer Lineup Sync / Clone** `OFF`.
- Each box builds its own channels and automatically merges online peers that share the same Kodi library into its guide.
- Use **Settings → Multiroom → Peers Included in Lineups** to check or uncheck which peers appear in this box's guide.
- If a peer goes offline, its cached guide stays playable while programmes are still valid; once expired, offline peer channels are hidden until that box returns.

---

## 4. Hybrid (Shared Core + Independent Outliers)

**Best for:** Keeping main TVs (Living Room, Basement, Bedroom) identical while leaving a Kids Room or Guest Room with its own curated lineup.

**How it works:**
- Enable **Allow Peer Lineup Sync / Clone** on the main TVs so edits automatically sync between them (and use **Clone My Lineup** or **Push** / **Pull** anytime for manual sync).
- Leave **Allow Peer Lineup Sync / Clone** `OFF` on the Kids/Guest box. Synced boxes automatically skip pushing to it (`Outlier`), while still merging its unique channels into the guide if desired.

---

## 5. Static File Export / External Remote URLs

**Best for:** External IPTV players or legacy tools that require static `.m3u` / `.xml` files on disk.

**Settings:**
- Turn **Export M3U/XMLTV/Genres to User Folder** `ON` in **Settings → Multiroom**, or enter custom **Remote M3U / XMLTV / Genre URLs** to pull from an external source.
- **Note:** Slower disk/network file access and no instant live updates compared to Options 1–3.

---

## Recommended Configuration

- **If at least one Kodi box stays powered on or awake (Recommended default):** Use **Option 1 (Primary Server + Multiroom Client Mode)**. It gives you a true single source of truth with zero config drift, zero duplicate library scans, and guaranteed identical live EPG/timelines across every room.
- **If you shut down/sleep every Kodi box when leaving a room:** Use **Option 2 (Independent Peer Lineup Clone & Sync)**:
  1. Configure a shared **MySQL/MariaDB** Kodi library and **SMB/NFS** media paths on all boxes.
  2. Give each box a unique **Friendly Instance Name** in **Settings → General**.
  3. On every box you want synced, enable **Settings → Multiroom → Enable Peer Instances Over Network** (`ON`) and **Allow Peer Lineup Sync / Clone** (`ON`, also available at the top of **Multiroom Proxy**), leaving **Multiroom Client Mode** (`OFF`). *(Leave **Allow Peer Lineup Sync / Clone** `OFF` on any outlier room.)*
  4. Build or edit your channels in Channel Studio on any synced box — changes automatically sync to online peers, and offline boxes catch up automatically on startup (or use **Clone My Lineup → All Online Peers** / **Push** / **Pull** anytime).
