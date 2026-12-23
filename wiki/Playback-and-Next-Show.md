# Playback & Auto-Next

How PseudoTV Live plays content, what happens when a programme ends, and how to troubleshoot playback.

## Playback modes

| Mode | What it is | When it's used |
|---|---|---|
| **Live channel tune** | The normal PVR path — you flip to a channel and it plays "now" on the timeline, with channel bug, OSD and auto-next. | Pressing select on a channel in the Kodi guide/channels window, zapping up/down. |
| **EPG programme (catch-up VOD)** | The selected guide entry plays as an on-demand file **from the beginning**, detached from the live PVR stream so the OSD shows *that programme's* title/art/plot — not what is currently airing. | Selecting a past **or future** programme in the guide (Play programme) or via PseudoTV context actions. Uses IPTV Simple catch-up (`catchup-id`) resolved to `?mode=vod`. |
| **Continuous playlist** | Queues the selected programme plus upcoming schedule into a Kodi playlist. | Context menu "Play Continuous Channel Playlist" or `Playback_Method = Playlist`. |
| **Radio / music** | Radio channels play as a music playlist (`PLAYLIST_MUSIC`) so Kodi treats them as audio, not video. | Tuning a radio channel. |
| **DVR recording** | Saved recordings play as PseudoTV VOD entries with optional resume seek. | DVR & Timers tab, recordings window. |

**Playback Method** (Settings → Global) picks the default for live tunes:

- `0` **PVR Callback** (default, recommended) — plays through Kodi's PVR pipeline; keeps Live TV identity, overlays and native EPG auto-next intact.
- `1` **Playlist** — queues a playlist instead; useful if your skin/player handles playlists better, but you lose some PVR behaviours.

## Auto-Next (next show starts automatically)

When the current programme ends, PseudoTV starts the next scheduled programme on the same channel. Two mechanisms cooperate:

1. **Kodi native EPG auto-next** — when playback started from an EPG tag, Kodi's `pvrplayback.autoplaynextprogramme` chains to the next tag. PseudoTV keeps this enabled and deliberately does **not** double-advance those.
2. **PseudoTV's own callback** — for normal live channel tunes, PseudoTV's playback monitor detects the natural end of the current show and kicks off the successor from the schedule (with a short delay so Kodi's own cleanup finishes first).

Rules and safeguards:

- Auto-next only fires on **natural** programme end. Manual stop, seeking past the end deliberately, or backing out cancels it.
- EPG-tag playback and DVR/VOD items are never advanced by the PseudoTV callback (Kodi owns those).
- The **OnNext** overlay (Settings → Global → **Show OnNext**) previews what's coming: `0 Disabled`, `1 Text`, `2 Artwork` (default), `3 OSD`, `4 UpNext` (requires the Up Next addon). Position is adjustable (**OnNext Position** mover).
- Per-channel: `show_onnext: false` disables the prompt for one channel (see [Rules](Rules)).

> **Kodi setting to check:** Settings → Player → "Play next programme automatically" (`pvrplayback.autoplaynextprogramme`) should be ON for native EPG chaining.

## Playback behaviours worth knowing

- **Catch-up from start** — every non-live EPG selection plays from `00:00`, even while a live channel is running; the previous stream is stopped first so the player is clean.
- **Seek tolerance/threshold** (Settings → Global) — `Seek_Tolerance` (default 60 s) absorbs small live-timing differences; `Seek_Threshold` (default 98 %) skips content near the end past that percentage instead of deep-seeking (100 disables).
- **Rollback Watched** (default ON) — after PseudoTV playback, playcount and resume point are restored so your library isn't dirtied by channel surfing.
- **Replay Prompt** (`Replay_Percentage`, default 55 %) — offers to restart a programme once you've passed this much of it.
- **Skip Intro (EDL)** — if the file (or its `.edl` sidecar) marks an intro, PseudoTV auto-skips it when **Enable Auto-Skip Intro** is on (global) or `skip_intro` is set on the channel. `skip_intro_max` (default 300 s) bounds the search window.
- **EDL mid-rolls** — **Insert EDL Mid-Roll Breaks** (global, default OFF) or the per-channel `commercial_break` rule uses existing EDL marks to schedule mid-programme breaks; `Midroll_Min_Minutes` (default 45) sets the shortest programme that gets them.
- **PIN channels** — a channel with `pin_lock` prompts for the PIN on tune (see [Rules](Rules)); channels without PINs skip the extra check via `has.PinLocks` alongside `<reuselanguageinvoker>true</reuselanguageinvoker>` for fast channel changes.
- **Local Provider TV Guide & Friendly Branding** — clicking the PseudoTV Live addon icon opens Kodi's TV Guide scoped to your local provider/group (`ReplaceWindow(TVGuide,...)`), and local M3U/providers use your box's friendly name with the color transparent PseudoTV logo (`provider-logo.png`).
- **Continuous EPG Extension & Two-Tier Playback Gate** — schedule extensions resume from `max_stop` (next item in lineup, exact second, no Episode 1 reset/overlap). During active playback, PseudoTV **never** toggles `pvr.iptvsimple` enabled/disabled (deferring structural reloads until playback stops with a 2-hour-cooldown toast), while Kodi's `epg.preventupdateswhileplayingtv` gates non-disruptive `useEpgGenreText` light reloads and top-ups.
- **Trakt** — scrobbling follows the global **Disable Trakt Scrobbling** toggle and the per-channel `disable_trakt` rule. Trakt device authorization is configured in Settings → AI & Integrations (scan the QR, approve, done — no typing).

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Guide cells show no title/plot | IPTV Simple hasn't reloaded the XMLTV. Enable **Auto PVR Refresh**, or wait for the 15-minute M3U refresh; verify `/pseudotv.xml` in a browser. |
| "Error resolving item … is not playable" when tuning | The channel's media path is missing/unreachable (SMB down, path moved). Rebuild the guide; check the channel's paths in Channel Studio. |
| Selecting a guide programme plays the *live* channel instead of the show | Use **Play programme** (PVR info dialog) rather than the default action, or set Kodi's PVR guide **Default select action** to *Play programme*. PseudoTV's catch-up needs `catchup="vod"` loaded (it is emitted by default). |
| Auto-next doesn't fire | Check `pvrplayback.autoplaynextprogramme` is ON, and that playback actually started as EPG-tag/live (not a DVR item). See the log for `autonext` lines. |
| Audio downmixes to stereo on channels | IPTV Simple must keep `realtime="false"` on PseudoTV channels (PseudoTV sets it). Don't "fix" it to true — see [Kodi PVR & IPTV Simple Knowledge](Kodi-PVR-and-IPTV-Simple-Knowledge). |
| Playback stutters while the guide rebuilds | Turn off **Build During Playback** (Settings → Options). |
| Radio channel plays as video/silence | Radio needs the playlist-music path; rebuild the guide so the `radio="true"` M3U attributes are present. |

**Logs:** Settings → Miscellaneous → **Submit Log** uploads `kodi.log` (filter for `[plugin.video.pseudotv.live]`). Enable **Enable Debug Logging** first for a full trace.

## For developers

Detailed internals — entry points (`handle_plugin_call` modes `live`/`vod`/`dvr`/`playlist`/`radio`), the playback monitor, override records, and how Kodi's PVR/EPG-tag pipeline interacts with IPTV Simple catch-up — are covered in [Kodi PVR & IPTV Simple Knowledge](Kodi-PVR-and-IPTV-Simple-Knowledge).

## See also

- [Rules](Rules) — per-channel playback rules
- [Settings](Settings) — Global (playback, overlays) and Fillers sections
- [Fillers](Fillers) — bumpers/ratings/ads/trailers and EDL breaks
