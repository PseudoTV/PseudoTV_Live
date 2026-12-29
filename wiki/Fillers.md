# Fillers

Fillers are the short clips that play **between** programmes to make a channel feel like real broadcast TV: MPAA rating cards, bumpers ("we'll be right back"), adverts and trailers.

## The three insert points

| Insert | Setting | What plays |
|---|---|---|
| **Pre-roll** (before a programme) | Settings → Fillers → **Enable Pre-Roll** | Rating cards + bumpers |
| **Mid-roll** (inside long programmes, at EDL marks) | Settings → Fillers → **Insert EDL Mid-Roll Breaks** | Breaks at existing EDL points |
| **Post-roll** (after a programme) | Settings → Fillers → **Enable Post-Roll** | Adverts + trailers |

Everything is gated by the master toggle **Include Fillers** (Settings → Global) — turn that off to disable all filler activity at once.

**Visual timeline examples:**

```text
Pre + Post-Roll : [Rating 5s] → [Show 22m] → [Bumper 10s] → [Ad 30s] → [Next Show]
EDL Mid-Roll    : [Movie Pt 1 (24m)] → [Commercial 30s] → [Movie Pt 2 (24m)]
Grid Gap (30m)  : [12:00 Show 25m] → [12:25 Trailer 2m + Ad 1m + Ad 2m] → [12:30 Next Show]
```

## Where the clips come from

PseudoTV keeps a **FillerPool** of candidate clips collected from:

1. **Resource packs** (Settings → Fillers):
   - **Bumper Resources** — default `resource.videos.bumpers.pseudotv` + `resource.videos.bumpers.kodi`.
   - **Rating Resources** — default `resource.videos.ratings.mpaa.classic`.
   - **Advert Resources** / **Trailer Resources** — add your own video addons that ship commercials/trailers.
2. **Your Kodi library**:
   - **Include Kodi Trailers** (default ON) — library trailers are eligible as post-roll.
   - **Include Kodi Extras** (default ON) — extras/specials double as post-roll fillers.
   - Trailers are matched by **era and genre** to the channel's programme where possible (year/network/studio/resolution metadata helps the pairing).
3. **Random fallback** — when nothing matches, a random pool clip is used with probability **Random Pre-Roll Chance** / **Random Post-Roll Chance** (default 25 % each).

> **Tip:** Run a build and check the log line `FillerPool populated: {…}` (Settings → Miscellaneous → Submit Log, filter for `FillerPool`) to see how many clips of each type are available. An empty pool means no resource packs and no library trailers were found.

## Configuration reference

| Setting | Default | Notes |
|---|---|---|
| **Enable Fillers** (Global) | ON | Master switch for all fillers. |
| **Pre-Roll** | Auto | `Auto` or `Disabled`. Enabled only when **Enable Fillers** is ON. |
| **Random Pre-Roll Chance** | 25 % | Chance a random clip is used when nothing matches. |
| **Bumper Resource Packs** | PseudoTV + Kodi bumpers | Choose one or more bumper packs. |
| **Rating Resource Packs** | MPAA classic | Choose one or more rating packs. |
| **Post-Roll** | Disabled | `Auto`, `Disabled`, or `1`–`3` inserts per gap. |
| **Random Post-Roll Chance** | 25 % | Random fallback chance. |
| **Advert / Trailer Resource Packs** | (none) | Add packs for extra variety. |
| **Include Kodi Trailers / Extras** | ON | Library trailers and extras as post-roll. |
| **Build Filler Folders** (Options) | OFF | Writes per-channel filler folders under the cache folder — only if you want to inspect or edit picked clips. |
| **Insert EDL Mid-Roll Breaks** | OFF | Schedules commercial breaks from `.edl` files (below). |

## EDL mid-rolls and skip-intro

If your files have **EDL sidecar** files (`.edl`) with commercial marks:

- **Insert EDL Mid-Roll Breaks** schedules a break at each mark during playback. **Mid-Roll Min Duration** (default 45 min) skips mid-rolls on shorter programmes.
- Per-channel override: **Commercial Breaks (EDL)** and **Min Duration (mins)** in Channel Studio (see [Rules](Rules)).
- EDL intro marks power **Auto-Skip Intro** — see [Playback & Auto-Next](Playback-and-Next-Show).

No EDL files? Mid-rolls simply never trigger; pre/post-roll still work from the pool.

## Per-channel control

- A channel can force **Commercial Breaks (EDL)** on or off regardless of the global mid-roll toggle.
- Fillers are inserted at build time between programmes, so they follow the channel's schedule (including active hours gaps).

## Tips

- **Start small:** Pre-Roll Auto + Post-Roll Disabled, then add post-rolls once the pool has clips.
- **Broadcast feel:** Rating card → programme → bumper → advert → next programme is the classic chain; enable both pre and post with **Post-Roll = 1**.
- **Ads-free?** Leave **Enable Fillers** ON with Pre-Roll/Post-Roll Disabled and **Insert EDL Mid-Roll Breaks** OFF — or flip the master switch off.
- **Too many trailers:** Disable **Include Kodi Trailers** or reduce **Random Post-Roll Chance**.

## See also

- [Settings](Settings) → Fillers section
## Subfolder, Rating, Codec & Root-Folder Matching

Filler pools index subfolders, filenames, and metadata in O(1) lookup tables:

- **Pre-Roll (`Bumpers` + `Ratings & Codecs`)**:
  - **Bumpers** match against `channel_name`, channel `groups`, `studio`, `network`, `genre`, and the running **Kodi major build version** (e.g. `21`, `22` for `resource.videos.bumpers.kodi`).
  - **Ratings & Codecs** match **MPAA** (`G`, `PG`, `PG-13`, `R`, `NC-17`, `NR`), **TV V-Chip** (`TV-Y`, `TV-Y7`, `TV-G`, `TV-PG`, `TV-14`, `TV-MA`), **audio codecs** (`Atmos`, `TrueHD`, `DTS-HD`, `DTS`, `EAC3`/`DD+`, `AC3`/`DD`, `AAC`, `FLAC`, `MP3`), **video codecs** (`HEVC`/`H265`, `H264`/`AVC`, `AV1`), and **resolution** (`4K`, `1080p`, `720p`, `SD`). Exact rating matches are checked before cross-mapping aliases (`TV-14` ↔ `PG-13`).
- **Post-Roll & Mid-Roll (`Commercials` + `Trailers`)**:
  - **Commercials** match against `channel_name`, `groups`, `studio`, `network`, `genre`, and codecs.
  - **Trailers** score Kodi library & resource trailers by `channel name`, `genre`, `studio`/`network`, `mpaa`, `resolution`, and release year proximity.
- **Root Directories (General-Use Fallback)**:
  - Files placed directly in the **root** of a filler folder or resource `resources/` directory are treated as **general-use** fillers. If a channel has no matching subfolder (e.g. no `HBO/` bumper), PseudoTV picks randomly from the general-use root pool (when **Random Pre-Roll Chance** / **Random Post-Roll Chance** triggers) so channel-specific subfolder clips never leak onto unrelated channels.
- **Per-Channel Selection**:
  - In **Channels → Edit → Fillers**, use the multi-select dropdown (`Bumpers (Pre-Roll)`, `Ratings & Codecs (Pre-Roll)`, `Commercials (Post / Mid-Roll)`, `Trailers (Post / Mid-Roll)`), or leave it at **Global Default**.

## Custom Shared Filler Lists (Import & Export)

In **Backup & System → Settings → Fillers & Media → Custom Shared Filler Lists**, you can curate custom filler clips per category (`Bumpers`, `Ratings`, `Commercials`, `Trailers`, `Pre-Roll`, `Post-Roll`) and share them across rooms or with other users:

- **Playable Kodi Paths Only:** Only Kodi-playable non-local sources are accepted (`special://`, `http://`, `https://`, `plugin://`, `smb://`, `nfs://`, `upnp://`, `ftp://`, `rtsp://`, etc.). Local device paths (such as `C:\...` or `/storage/...`) are rejected so shared lists work on every Kodi box.
- **Export / Import Packs:** Use **Export Category** or **Export All** to save a `.json` pack, and **Import Pack** to merge shared lists into your library.
- **Automatic Multiroom Sync:** Curated filler lists automatically sync across your LAN Kodi boxes (including offline catch-up when a box boots) and update the live filler pool immediately.

## See also

- [Rules](Rules) → Player rules (`commercial_break`, `commercial_break_min`)
- [Playback & Auto-Next](Playback-and-Next-Show) → EDL skip intro and troubleshooting
