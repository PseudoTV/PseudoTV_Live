# Channel Studio (from Kodi)

Channel editing lives in the browser **Channel Studio** (see [Channel Studio (Web)](Web-Channel-Manager)). Inside Kodi, PseudoTV provides launchers that open it — the legacy full-screen Kodi manager window (`plugin.video.pseudotv.live.manager.xml`) was retired in this version and is no longer used.

## Entry points inside Kodi

| Entry point | Where | Notes |
|---|---|---|
| **Channel Manager** (action button) | Settings → Channels → Manager & Backup | Visible only while **Autotune** (`Enable_Autotune`) is off. Shows a QR dialog headed **Channel Studio** with `http://<lan-host>:50001/manager.html` — scan it with your phone or open the URL on any browser. |
| **Channel Studio** (context menu) | Context menu on a folder/list item | Visible when Autotune is off and the item has no PseudoTV plot data. Opens the studio (QR dialog → browser). |
| **Edit Channel** (context menu) | Context menu on a PseudoTV guide/search entry | Visible when the item's plot contains PseudoTV metadata and Autotune is off. Opens the studio focused on that channel (`#ch=<id>`). |
| **Add to PseudoTV Live** (context menu) | Context menu on a playable folder | Adds the folder straight to the first free channel slot after the prompt "Would you like to add: **name** to the first available PseudoTV Live channel?" — the studio itself is not shown. |
| **More** (first run) | The "Welcome to PseudoTV Live — No Channels found!" prompt | Lists **Channel Studio**, addon settings, and (when available) **Import Channels**, **Recover Channels** and **Select Server**. |
| **Remote UI** (action button) | Settings → Miscellaneous → Documents | QR for the remote web UI while **Server Status** is Online. |

## Related settings (Channels group)

| Setting | Label | Purpose |
|---|---|---|
| `Open_Manager` | Channel Manager | Launches the Channel Studio QR dialog. Hidden while Autotune is on (autotuned lineups are managed differently). |
| `Default_Channels` | Channel List | Which channel list loads when the studio opens — **Auto** (default), **Ask**, the local instance, or another multi-room instance. Shown only when Autotune is off and enabled servers exist. |
| `Export_Channels` / `Import_Channels` | Backup Channels / Restore Channels | Save or load the lineup as a backup file. Visible only when channels/backups exist. |

## Typical flow

1. Turn **Autotune Channels** off if you want a hand-built lineup (Settings → Channels).
2. Press **Channel Manager** → scan the QR → Channel Studio opens in your browser.
3. Create channels (**+ Create with AI**, **Smart Picks & Trakt**, or blank + paths), set [Rules](Rules), Save.
4. PseudoTV rebuilds the guide in the background; the Kodi TV guide updates on the next IPTV Simple refresh (or immediately with **Auto PVR Refresh** enabled).

## See also

- [Channel Studio (Web)](Web-Channel-Manager) — the full browser editor reference
- [Rules](Rules) — every per-channel rule and its options
- [Settings](Settings) — the settings that drive the launchers
