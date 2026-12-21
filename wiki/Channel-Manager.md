# Opening Channel Studio from Kodi

> **Note:** The legacy in-Kodi Channel Manager window has been completely retired in this version. All channel creation, editing, rules, EPG, DVR, and multi-room management live in the **Web Channel Studio** (`http://<kodi-ip>:50001`).

## How to open Channel Studio

- **From any browser (fastest):** Open `http://<kodi-ip>:50001` (or `http://localhost:50001` on the same machine) on your phone, tablet, or PC.
- **From Kodi Settings (QR Code):** Open **PseudoTV Live → Settings → Launch Channel Studio** to display a scannable QR code pointing to `http://<lan-ip>:50001`.
- **From Kodi Context Menu:**
  - **Add to PseudoTV Live** on a playable library folder adds it directly to the next free channel slot.
  - **Channel Studio / Edit Channel** opens the QR launcher for the Web UI.

## Typical workflow

1. Open `http://<kodi-ip>:50001` in your browser.
2. In the **Channels** tab, use **`+ New Channel`** (with **`+ Library Picker`** or **`+ Smart Picks`**), **`+ Create with AI`**, or **`Autotune`**.
3. Set any per-channel [Rules](Rules) or [Fillers](Fillers) and click **Save Channel**.
4. PseudoTV rebuilds the guide in the background and reloads `pvr.iptvsimple` automatically when **Auto-Reload IPTV Simple on Changes** is enabled.

## See also

- [Channel Studio (Web)](Web-Channel-Manager) — full Web UI reference
- [Getting Started](Getting-Started) — Kodi sources, MySQL centralized DB & setup
- [Rules](Rules) — every per-channel rule and its options
- [Settings](Settings) — global settings reference
