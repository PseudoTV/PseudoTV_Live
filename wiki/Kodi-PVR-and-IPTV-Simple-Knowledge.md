# Kodi PVR & pvr.iptvsimple Knowledge Base

Durable reference notes from inspecting Kodi's PVR/JSON-RPC source and `pvr.iptvsimple`, plus how PseudoTV Live plugs into both.

Verified 2026-12-19 against:
- Kodi `master` (`c20f23af39a2dc44285da4797659077d9dcc8a27`)
- Kodi `Omega` (21) branch source (differences noted where relevant)
- `pvr.iptvsimple` `Piers` branch (`22.6.5-Piers`, `e5c7e8aee5d43dd45cd8080b7c01989cfbe775c7`)

See also: [Playback & Next-Show](Playback-and-Next-Show) for the end-of-show callback / auto-next deep dive.

---

## 1. Kodi PVR architecture map

| File (`xbmc/xbmc`) | Responsibility |
|---|---|
| `xbmc/pvr/PVRManager.cpp` | Owns PVR clients, channel groups, EPG container, timers, recordings, playback state; dispatches `OnPlaybackStarted/Stopped/Ended`. |
| `xbmc/pvr/PVRPlaybackState.cpp` | Tracks currently playing channel / recording / EPG tag; `StartPlayback()`, `OnPreparePlayback()`, `OnPlaybackStarted/Stopped/Ended()`, `GetNextAutoplayItem()`. |
| `xbmc/pvr/PVRItem.cpp` | Wraps `CFileItem` and extracts channel / EPG tag / timer / recording info (e.g. `GetEpgInfoTag()` returns current EPG for PVR channels, EPG tag for `IsEPG()`, timer's EPG tag for timers). |
| `xbmc/pvr/PVRStreamProperties.cpp` | Reads stream property map: `GetStreamURL()`, `GetStreamMimeType()`, `EPGPlaybackAsLive()`, `LivePlaybackAsEPG()`. |
| `xbmc/pvr/filesystem/PVRGUIDirectory.cpp` | Resolves `pvr://...` items (`Resolve()` → `OnPreparePlayback()`), virtual folders for channels/guide/recordings. |
| `xbmc/pvr/channels/PVRChannel.cpp`, `PVRChannelGroup*` | Channel/group model, channel number/order, last-watched updates. |
| `xbmc/pvr/epg/EpgInfoTag.cpp` | `CPVREpgInfoTag::IsPlayable()` delegates to the PVR client's `IsEPGTagPlayable()`. |
| `xbmc/pvr/guilib/PVRGUIActionsPlayback.cpp` | UI entry points: `PlayRecording()`, `PlayEpgTag()`, `SwitchToChannel()`, `PlayMedia()`, `PlayChannelOnStartup()`. |
| `xbmc/pvr/PVRContextMenus.cpp` | Context-menu entries: "Play programme" (`PlayEpgTag`), "Play programmes from here" / "Play only this programme" (`PlayEpgTagFromHere`, depends on `pvrplayback.autoplaynextprogramme`). |
| `xbmc/application/ApplicationPlay.cpp` | `GatherPlaybackDetails()` → `ResolvePath()` (loops `dir->Resolve(item)`). |
| `xbmc/filesystem/PluginDirectory.cpp` | Resolves `plugin://...` URLs via addon script + `setResolvedUrl`; `GetPluginResult()` merges result into original `CFileItem`. |
| `xbmc/application/ApplicationMessageHandling.cpp` (Omega: `Application.cpp`) | Handles `GUI_MSG_PLAYBACK_STARTED/ENDED/STOPPED`, `TMSG_MEDIA_PLAY`, playlist advance/close logic. |
| `xbmc/PlayListPlayer.cpp` | `PLAYLIST_VIDEO`/`MUSIC`/`PICTURE`; `TMSG_MEDIA_PLAY`, `PlayNext()` / `PlayPrevious()` / `OnAction()` next/prev. |
| `xbmc/interfaces/json-rpc/PlayerOperations.cpp` | JSON-RPC `Player.Open`, `Player.GoTo`, `Player.GetItem`, etc. |
| `xbmc/interfaces/json-rpc/PlaylistOperations.cpp` | JSON-RPC `Playlist.Add`, `Insert`, `Remove`, `Clear`, `GetItems`. |
| `xbmc/interfaces/json-rpc/PVROperations.cpp` | JSON-RPC `PVR.GetChannels`, `GetBroadcasts`, `GetRecording*`, providers, timers, etc. |

### PVR item URL shapes

- TV/radio channels: `pvr://channels/(tv|radio)/<group>@<clientid>/<instanceid>@<addonid>_<channeluid>.pvr` (`PVRChannelsPath.cpp`).
- EPG guide items: `pvr://guide/(tv|radio)/...` (resolved to `CFileItem(epgTag)`).
- Recordings: `pvr://recordings/...`.

### Client startup / capabilities (`pvr.iptvsimple`)

- Kodi loads every configured `pvr.iptvsimple` addon instance (each has its own `instance-settings-<instanceId>.xml` under `addon_data/pvr.iptvsimple/`; `settings.xml` holds base/default addon settings).
- On `ConnectionEstablished()`: `IptvSimple` initialises channels/groups/providers/playlist loader, loads M3U, initialises EPG with max past/future days, then starts a refresh thread (`IptvSimple.cpp:L62-L79`).
- `GetCapabilities()` (`IptvSimple.cpp:L102-L117`): `SupportsEPG=true`, `SupportsTV=true`, `SupportsRadio=true`, `SupportsChannelGroups=true`, `SupportsProviders=true`, `SupportsRecordings=true` (used for M3U media entries), `SupportsChannelScan=true`; `SupportsRecordingsRename=false`, `SupportsRecordingsLifetimeChange=false`, `SupportsDescrambleInfo=false`, `SupportsRecordingsDelete=false`. IPTV Simple is not a tuner/recorder: no timer creation callbacks in `IptvSimple.cpp`.
- `ConnectionManager` polls the M3U location every `connectioncheckinterval` (default 5s, timeout 10s); only the initial M3U connection check gates startup (`ConnectionLost()` at startup is ignored per `IptvSimple.cpp:L57-L60`).

---

## 2. Kodi PVR playback lifecycle

### Launch paths

| Entry | Calls |
|---|---|
| `SwitchToChannel(item)` / `PlayMedia(item)` for PVR channel | `CPVRPlaybackState::StartPlayback(CFileItem(groupMember), CHECK_AUTO_PLAY_NEXT_ITEM)` (`PVRGUIActionsPlayback.cpp`, master `:L240-L241`, `:L373-L405`; Omega `:L313`). |
| `PlayEpgTag(item)` (Guide / JSON-RPC `broadcastid`) | Resolves `GetEpgTagStreamProperties()`; if `props.EPGPlaybackAsLive()` true → plays `groupMember` (live channel), else plays `CFileItem(epgTag)`; calls `StartPlayback(...)` (`PVRGUIActionsPlayback.cpp`, master `:L139-L159`, Omega `:L190-L233`). |
| `PlayRecording(item)` | If `IsAutoPlayNextItem(item)` → builds folder playlist via `GetItemsForPlayList(CHECK_AUTO_PLAY_NEXT_ITEM)`; else single recording via `StartPlayback(...)` (`PVRGUIActionsPlayback.cpp`, master `:L78-L137`). |
| `Player.Open` JSON-RPC | `broadcastid` → `PlayEpgTag`; `channelid` → `PlayMedia(groupMember)`; `recordingid` → `PlayMedia(recording)`; `path` → `PlayFileItemList`/`PlayFile` (`PlayerOperations.cpp`, master `:L862-L1138`, Omega `:L835-L1000`). |

### Resolution / open

1. `CPVRPlaybackState::StartPlayback()` (master `PVRPlaybackState.cpp:L453-L472`, Omega `:L349-L402`):
   - For `item->IsEPG()`: if mode is `CHECK_AUTO_PLAY_NEXT_ITEM` and Kodi setting `pvrplayback.autoplaynextprogramme` is true, or mode is `PLAY_FROM_HERE`, sets property `epg_playlist_item = true`.
   - Resolves/attaches stream URL + properties (master: later via `OnPreparePlayback`; Omega: inside `StartPlayback` via client calls).
   - Posts `TMSG_MEDIA_PLAY` (`PlayListPlayer.cpp:L947-L1046`): single item → `g_application.PlayFile()`; list → queued into `PLAYLIST_VIDEO`/`MUSIC` and `Play()`.
2. `CApplication::PlayFile()` → `CApplicationPlay::GatherPlaybackDetails()` → `ResolvePath()` (`ApplicationPlay.cpp:L46-L73`, `:L366-L421`):
   - Loops `CDirectoryFactory::Create(m_item)->Resolve(m_item)` up to `MAX_ITEM_RESOLVE_ATTEMPTS`.
   - For PVR items: `CPVRGUIDirectory::Resolve()` (`PVRGUIDirectory.cpp:L124-L142`) → `CPVRPlaybackState::OnPreparePlayback(item)` (`PVRPlaybackState.cpp:L215-L248`).
3. `OnPreparePlayback()` calls the PVR client:
   - Channel: `GetChannelStreamProperties()`; EPG tag: `GetEpgTagStreamProperties()`; recording: `GetRecordingStreamProperties()`.
   - `ResolveChannel()` (master `:L154-L174`) calls `client->StreamClosed()` (source `DEFAULT`) and if `props.LivePlaybackAsEPG()` swaps channel item → `CFileItem(epgTag)`.
   - `ResolveEPG()` (master `:L176-L201`) if `props.EPGPlaybackAsLive()` swaps EPG item → `CFileItem(groupMember)` / `ResolveChannel(..., PVR_SOURCE_EPG_AS_LIVE)`.
   - Applies stream URL as dynpath, MIME type, content lookup flag, and every stream property as item property.
4. For `plugin://` URLs (PseudoTV): `CPluginDirectory::GetResolvedPluginResult()` (`PluginDirectory.cpp:L101-L139`) / `GetPluginResult()` (`:L142-L176`) runs the plugin, sets `resultItem` dynpath to resolved media path, and `MergeInfo()` (`FileItem.cpp:L1492-L1565`) preserves existing `EPGInfoTag`/`PVRChannelGroupMemberInfoTag` unless the plugin result provides one, while appending player properties.

### End of playback

1. `CVideoPlayer` calls `m_callback.OnPlayBackStarted/Ended` (`VideoPlayer.cpp:L877`, `:L3258`).
2. `CApplicationPlayerCallback::OnPlayBackEnded()` (`ApplicationPlayerCallback.cpp:L55-L63`) sends `GUI_MSG_PLAYBACK_ENDED`.
3. Handler (master `ApplicationMessageHandling.cpp:L789-L838`, Omega `Application.cpp:L2943-L2978`):
   - `pvrManager.OnPlaybackEnded(CurrentFileItem())` → `CPVRPlaybackState::OnPlaybackEnded(item)`.
   - If `epg_playlist_item` property is true → skip `CPlayListPlayer::PlayNext(1, true)` / `ClosePlayer()` / `PlaybackCleanup()` so the player stays open for continuous EPG playback.
   - If false → `CPlayListPlayer::PlayNext(1, true)` (advances queued video playlist), or `ClosePlayer()` + `PlaybackCleanup()` if playlist exhausted.
   - `XBPython().OnPlayBackEnded()` fires for Python `xbmc.Player` subclasses (`MemPlayer.onPlayBackEnded` in PseudoTV) after the above.

### Native auto-next (summary)

- `CPVRPlaybackState::GetNextAutoplayItem()` (master `PVRPlaybackState.cpp:L392-L440`, Omega `:L288-L336`):
  - Returns `{}` unless `epg_playlist_item` property is true.
  - Requires item `HasEPGInfoTag()` matching playing client/channel/broadcast IDs.
  - Walks the channel's `CPVREpg::GetTags()` to find the next EPG tag; at timeline end falls back to the live channel.
- Only EPG-tag-started playback gets `epg_playlist_item`; live channels, recordings, and raw plugin paths do not.
- Setting `pvrplayback.autoplaynextprogramme` in Kodi `system/settings/settings.xml` (master L2133 / Omega L1886, default `true`).

### Relevant Kodi PVR settings

From Kodi `system/settings/settings.xml` (master):
- `pvrplayback.autoplaynextprogramme` (bool, default `true`)
- `pvrplayback.switchtofullscreenchanneltypes` (int, default `3` = TV+radio)
- `pvrplayback.confirmchannelswitch` (bool, default `true`)
- `pvrplayback.channelentrytimeout` (int, default `0`)
- `pvrplayback.delaymarklastwatched` (int, default `0`)
- `pvrplayback.signalquality` (bool, default `true`)
- `pvrplayback.enableradiords` / `trafficadvisory` / `trafficadvisoryvolume`
- `pvrmanager.backendchannelgroupsorder` / `backendchannelorder` / `usebackendchannelnumbers` / `startgroupchannelnumbersfromone`
- `pvrmanager.preselectplayingchannel` (bool, default `false`)

### Stream properties used between PVR clients and Kodi

- `PVR_STREAM_PROPERTY_STREAMURL` (stream URL / dynpath)
- `PVR_STREAM_PROPERTY_INPUTSTREAM` (e.g. `inputstream.adaptive`, `inputstream.ffmpegdirect`, built-in ffmpeg)
- `PVR_STREAM_PROPERTY_MIMETYPE`
- `PVR_STREAM_PROPERTY_ISREALTIMESTREAM`
- `PVR_STREAM_PROPERTY_EPGPLAYBACKASLIVE` (`props.EPGPlaybackAsLive()`)
- `PVR_STREAM_PROPERTY_LIVEPLAYBACKASEPG` (`props.LivePlaybackAsEPG()`)
- Client-specific `inputstream.ffmpegdirect.*` / `inputstream.adaptive.*` properties (passed through onto `CFileItem`)

---

## 3. Kodi JSON-RPC: PVR & playback reference

Transport: HTTP POST `/jsonrpc` or WebSocket `/jsonrpc`, JSON-RPC 2.0.

### Playback methods

- `Player.Open` (`PlayerOperations.cpp:L862-L1071` master; `:L835-L1000` Omega)
  - `{"item":{"playlistid":0|1|2,"position":N}}` → play Kodi playlist
  - `{"item":{"path":"..."}}` → file/directory/slideshow/playlist
  - `{"item":{"broadcastid":N}}` → `CPVRGUIActionsPlayback::PlayEpgTag()` (EPG-tag path; checks `epgTag->IsPlayable()`; enables native EPG auto-next if setting on)
  - `{"item":{"channelid":N}}` → `PlayMedia(groupMember)` / `SwitchToChannel()` (live channel path; no native auto-next)
  - `{"item":{"recordingid":N}}` → `PlayMedia(recording)` (checks/sets `resume` option)
  - Options: `options.shuffled`, `options.repeat`, `options.resume`, `options.playername`
- `Player.GoTo` (`PlayerOperations.cpp:L1195-L1256`; Omega `:L1016+`)
  - `"to":"next"` / `"previous"` → `ACTION_NEXT_ITEM` / `ACTION_PREV_ITEM`; ignored when playlist is single-item non-repeat (`PlayListPlayer.cpp:L73-L87`)
  - integer `to`: PVR channel → `ACTION_CHANNEL_SWITCH` (channel **number**); non-PVR → playlist index
  - No "next programme on same channel" RPC
- `Player.GetActivePlayers`, `Player.GetItem`, `Player.GetProperties`, `Player.PlayPause`, `Player.SetSpeed`, `Player.Stop`, `Player.Seek`, `Player.SetShuffle`, `Player.SetRepeat`
- `Playlist.GetItems`, `GetProperties`, `Add`, `Insert`, `Remove`, `Clear` (`PlaylistOperations.cpp`)

### PVR methods (`PVROperations.cpp`)

- `PVR.GetProperties`, `PVR.GetChannels` (`channelgroupid`, `properties`, `limits`; returns `channelid`), `PVR.GetChannelDetails`, `PVR.GetChannelGroups`, `PVR.GetChannelGroupDetails`
- `PVR.GetBroadcasts` (`channelid`, `properties`, `limits`; returns `broadcasts` with `broadcastid`), `PVR.GetBroadcastDetails`, `PVR.GetBroadcastIsPlayable`
- `PVR.GetProviders`, `PVR.GetProviderDetails`
- `PVR.GetRecordings`, `PVR.GetRecordingDetails`
- `PVR.GetTimers`, `PVR.GetTimerDetails`, `PVR.AddTimer`, `PVR.DeleteTimer` (not implemented by `pvr.iptvsimple`)

### Notifications (`schema/notifications.json`)

`Player.OnPlay`, `Player.OnAVStart`, `Player.OnAVChange`, `Player.OnPause`, `Player.OnResume`, `Player.OnStop`, `Player.OnSpeedChanged`, `Player.OnSeek`, `Player.OnPropertyChanged`, plus PVR timer/channel notifications.
- Natural end vs user stop: `Player.OnStop` carries `data.end: true` for natural end (`ApplicationMessageHandling.cpp:L796-L797`; Omega `Application.cpp:L2947-L2950`). No `Player.OnPlaybackEnded` notification exists.

### Example

```json
{"jsonrpc":"2.0","id":1,"method":"PVR.GetChannels","params":{"channelgroupid":"alltv","properties":["channel","channelnumber"]}}
{"jsonrpc":"2.0","id":2,"method":"PVR.GetBroadcasts","params":{"channelid":123,"properties":["title","starttime","endtime"]}}
{"jsonrpc":"2.0","id":3,"method":"Player.Open","params":{"item":{"broadcastid":456}}}
```

---

## 4. `pvr.iptvsimple` internals (`Piers` 22.6.5)

### Instance settings & defaults (`InstanceSettings.h/.cpp`)

| Setting | Default | Notes |
|---|---|---|
| `m3uPathType` / `m3uPath` / `m3uUrl` | REMOTE_PATH(1) / "" | REMOTE_PATH uses URL; LOCAL uses file path. |
| `m3uCache` | true | Only used when `m3uRefreshMode == DISABLED`; cache file `iptv.m3u.cache-<instanceNumber>`. |
| `m3uRefreshMode` | `DISABLED(0)` | `0=DISABLED`, `1=REPEATED_REFRESH`, `2=ONCE_PER_DAY`. |
| `m3uRefreshIntervalMins` | 60 | For repeated refresh. |
| `m3uRefreshHour` | 4 | For once-per-day refresh. |
| `startNum` / `numberByOrder` | 1 / false | Channel numbering. |
| `tvGroupMode` / `radioGroupMode` | ALL_GROUPS(0) | Also `tvChannelGroupsOnly` / `radioChannelGroupsOnly`, custom group files. |
| `epgPathType` / `epgPath` / `epgUrl` / `epgCache` | REMOTE_PATH(1) / "" / true | Cache `xmltv.xml.cache-<instanceNumber>`, used only if refresh disabled. |
| `epgTimeShift` / `epgTSOverride` | 0.0 h / false | EPG time shift; `tvg-shift` in M3U overrides. |
| `epgIgnoreCaseForChannelIds` | true | Match EPG `channel` attr to `tvg-id` case-insensitively. |
| `useEpgGenreText` | false | Genre mapping vs raw EPG genre text. |
| `genresPathType` / `genresPath` / `genresUrl` | LOCAL_PATH(0) / default mapping file | Genre mapping XML. |
| `logoPathType` / `logoPath` / `logoBaseUrl` / `logoFromEpg` | REMOTE_PATH(1) / "" / `PREFER_M3U(1)` | `logoFromEpg`: 0=IGNORE_XMLTV, 1=PREFER_M3U, 2=PREFER_XMLTV. |
| `mediaEnabled` / `mediaVODAsRecordings` | true / true | M3U media/VOD entries exposed as PVR recordings. |
| `timeshiftEnabled` (All/Http/Udp/Custom) | false / true / true / true / false | Live timeshifting toggles. |
| `catchupEnabled` | false | Global catchup switch. |
| `catchupDays` | 3 | Default catchup window. |
| `allChannelsCatchupMode` | DISABLED(0) | Override mode for channels without tags. |
| `catchupOverrideMode` | WITHOUT_TAGS(0) | `0=WITHOUT_TAGS`, `1=WITH_TAGS`, `2=ALL_CHANNELS`. |
| `catchupCorrection` | 0.0 h | Catchup time correction. |
| `catchupPlayEpgAsLive` | false | If true, EPG tag catchup plays as live channel (`PVR_STREAM_PROPERTY_EPGPLAYBACKASLIVE=true`). |
| `catchupWatchEpgBeginBufferMins` / `EndBufferMins` | 5 / 15 | Buffers for EPG-as-video catchup duration. |
| `catchupOnlyOnFinishedProgrammes` | false | Restrict catchup/playability to finished programmes. |
| `connectionchecktimeout` / `connectioncheckinterval` | 10 / 5 sec | M3U connection monitor. |
| `transformMulticastStreamUrls`, `udpxyHost`, `udpxyPort` | false, "", 4022 | UDP multicast → HTTP relay rewrite. |
| `useFFmpegReconnect` / `useInputstreamAdaptiveforHls` | true / false | Inputstream selection hints. |
| `defaultUserAgent`, `defaultInputstream`, `defaultMimeType` | "" | Optional defaults. |

### Refresh / caching behavior

- `IptvSimple` thread loop (`IptvSimple.cpp:L136-L173`): sleeps `PROCESS_LOOP_WAIT_SECS=2`; repeated refresh triggers when elapsed >= interval; once-per-day triggers when hour == `m3uRefreshHour`; reload calls `ReloadAddonInstanceSettings()`, `ReloadPlayList()`, `ReloadEPG()`.
- `PlaylistLoader::LoadPlayList()` (`PlaylistLoader.cpp:L69-L88`): `useM3UCache = refreshMode == DISABLED && m3uCache`; if refresh enabled, cache is ignored.
- `Epg::LoadEPG()` (`Epg.cpp:L157-L162`): same `useEPGCache` logic.
- `Epg` window: `DEFAULT_EPG_MAX_DAYS = 3` fallback; Kodi calls `SetEPGMaxPastDays` / `SetEPGMaxFutureDays` (via `PVRClient`); EPG tags filtered to `[now - maxPast, now + maxFuture]` with `start`/`stop` required (`EpgEntry.cpp:L197-L216`).
- `ConnectionManager` checks M3U URL reachability; on reconnect `ConnectionEstablished()` resets channels/groups/providers and reloads M3U + EPG (`IptvSimple.cpp:L62-L79`).

### M3U parsing (`PlaylistLoader.cpp`, `data/Channel.cpp`)

Header line `#EXTM3U` supports:
- `x-tvg-url=` or `url-tvg=` (comma list; first used) → `tvgUrl`
- `tvg-shift=` (hours), `catchup-correction=` (hours)
- `catchup=` / `catchup-type=` (default for channels), `catchup-days=`, `catchup-source=`
- `catchup="xc"` in header enables Xeev-style catchup for channels whose names start with `"* "` or `"[+] "` (mode `XTREAM_CODES`).

Channel `#EXTINF` attributes (`PlaylistLoader.cpp:L330-L480`):
- `tvg-id=` (or `tvg-ID=`), `tvg-name=`, `tvg-logo=`, `tvg-chno=` (or `ch-number=`; supports `.` subchannel), `tvg-shift=`, `radio="true"`, `group-title=`
- `catchup=` / `catchup-type=`, `catchup-days=`, `catchup-source=`, `catchup-correction=`, `timeshift=` (siptv days), `tvg-rec=` (days)
- `provider=`, `provider-type=`, `provider-logo=`, `provider-countries=`, `provider-languages=`
- `media=`, `media-dir=`, `media-size=`
- `realtime="false"` (`REALTIME_OVERRIDE`): special case — see below.

Directives:
- `#EXTGRP:` group directive; `#KODIPROP:`, `#EXTVLCOPT:`, `#EXTVLCOPT--`, `#WEBPROP:` properties
- `#EXT-X-PLAYLIST-TYPE:VOD` sets `isRealTime=false` (routes to media/recordings when `mediaEnabled` and `mediaVODAsRecordings`)
- Stream URL line starting with `@` sets `isWebUrl=true` and strips `@`.

Catchup modes parsed: `default`, `append`, `shift`, `flussonic`, `flussonic-hls`, `flussonic-ts`, `fs`, `xc`, `vod` (`Channel.cpp:L415-L437`). `catchup="vod"` with no `catchup-source` defaults source to `{catchup-id}` (`Channel.cpp:L407-L415`). `tvg-rec`/`timeshift` used for days only if no catchup days present (`:L445-L471`).

Catchup days precedence (`PlaylistLoader.cpp:L452-L462`):
1. per-channel `catchup-days=`
2. header `catchup-days=` (only if header `catchup-source` present)
3. `IGNORE_CATCHUP_DAYS` (`-1`) if mode is `VOD`
4. `timeshift=` / `tvg-rec=` days
5. addon `catchupDays` setting (default 3)

`Channel::IsCatchupSupported()` (`Channel.cpp:L261-L264`): `catchupEnabled && m_hasCatchup && !m_catchupSource.empty()`.

#### `realtime="false"` semantics (important for PseudoTV audio passthrough)

- By default, channels get `PVR_STREAM_PROPERTY_ISREALTIMESTREAM="true"` (`PlaylistLoader.cpp:L250-L251`).
- `realtime="false"` sets `overrideRealTime=true`, which **suppresses** adding `ISREALTIMESTREAM="true"` while keeping the entry as a normal channel (not media/VOD). Source comment: *"there are cases where we want the stream to be represented as a channel with live streaming disabled to allow features such as passthrough to work. We don't want this to be VOD as then it would be treated like media."* (`PlaylistLoader.cpp:L248-L251`, `:L56-L60`).
- PseudoTV's M3U emits `realtime="false"` intentionally so passthrough audio works instead of forced stereo/downmix/timeshift handling.

### XMLTV / EPG parsing (`Epg.cpp`, `data/EpgEntry.cpp`)

- `<programme start="..." stop="..." channel="...">`; `start` and `stop` are required (`EpgEntry.cpp:L197-L203`).
- Reads `catchup-id` attribute (`:L206-L207`).
- Nodes: `<title>`, `<sub-title>`, `<desc>`, `<category>` (joined), `<episode-num>` (xmltv_ns etc.), `<rating system=""><value>`, `<icon>`, `<star-rating>`; first-aired logic (`:L228-L?`).
- PseudoTV's XMLTV injects PseudoTV-specific compact tokens into `catchup-id` and into `<desc>` (`item=` encoded metadata) for its own plugin/catchup resolution.
- Logos: `logoFromEpg` controls fallback between M3U `tvg-logo` and XMLTV `<icon>`.

### CatchupController flow (`CatchupController.cpp`)

Three scenarios:
1. **Channel live playback** — `ProcessChannelForPlayback()` (`:L30-L104`):
   - Gets live EPG entry; if timeshift enabled/eligible sets `m_catchupStartTime/EndTime`; otherwise sets `m_programmeCatchupId` from live EPG; builds `inputstream.ffmpegdirect.*` catchup properties when `m_controlsLiveStream`.
2. **EPG tag → live (timeshifted)** — `ProcessEPGTagForTimeshiftedPlayback()` (`:L106-L150`):
   - Used when `catchupPlayEpgAsLive` true and channel supports timeshifting or VOD.
   - Sets `PVR_STREAM_PROPERTY_EPGPLAYBACKASLIVE="true"` (line 146) so Kodi converts playback to live channel (`ResolveEPG` / Omega `PlayEpgTag`).
3. **EPG tag → video (catchup)** — `ProcessEPGTagForVideoPlayback()` (`:L152-L200`):
   - Used when `catchupPlayEpgAsLive` false.
   - Sets start/end from tag, applies begin/end buffers for duration; sets `m_playbackIsVideo = true`.
   - `SetCatchupInputStreamProperties(playbackAsLive=false, ...)` (when ffmpegdirect controls live stream): adds `inputstream.ffmpegdirect.stream_mode="catchup"`, `catchup_url_format_string`, `catchup_buffer_start_time`, `catchup_buffer_end_time`, `catchup_buffer_offset`, `timezone_shift`, `programme_catchup_id`, `catchup_terminates`, `catchup_granularity`, etc. (`:L210-L245`).

URL formatting (`BuildEpgTagUrl`, `:L468-L486`; `FormatDateTime`, `:L363-L406`; `FormatDateTimeNowOnly`, `:L408-L466`):
- If `(startTime > 0 && startTime + offset < now - 5)` or `(IgnoreCatchupDays && catchup-id non-empty)` → formats `catchup-source` with `{utc}`, `${start}`, `{utcend}`, `${end}`, `{lutc}`, `${now}`, `${timestamp}`, `{duration}`/`${duration}`, `{offset}`/`${offset}`, plus date specifiers (`Y,m,d,H,M,S`) and `{catchup-id}`.
- Else → formats the channel's `streamURL` via `FormatDateTimeNowOnly` with the tag's `start`/`duration` (so placeholders like `{utc}`, `{duration}`, `{utcend}`, `{catchup-id}` are filled) and current-time specifiers.
- `GetCatchupUrl()` (`:L498-L522`): caps duration at `now` if programme end is in future; adds EPG begin/end buffer minutes if video mode.
- `GetEPGTagStreamProperties()` (`IptvSimple.cpp:L304-L334`): returns `PVR_ERROR_FAILED` when catchup URL is empty.
- `IsEPGTagPlayable()` (`IptvSimple.cpp:L336-L367`):
  - Requires `catchupEnabled`, channel found + `IsCatchupSupported()`.
  - If not `IgnoreCatchupDays` (`catchup-days="-1"`): requires `tag.start < now`, `tag.start >= now - catchupDays`, and `(!catchupOnlyOnFinishedProgrammes || tag.end < now)`.
  - Consequence: future-scheduled EPG tags are **not playable** via `Player.Open {"item":{"broadcastid": ...}}` with PseudoTV's `catchup-days="5"`; already-started/past tags are.
  - Kodi's PVR auto-next (`GetNextAutoplayItem` → `StartPlayback`) does not re-check `IsPlayable` before calling `GetEpgTagStreamProperties`, so chained next tags still resolve.

### Media / VOD as PVR recordings

- `PlaylistLoader.cpp:L215-L245`: entries with `media`, `media-dir`, `media-size`, `#EXT-X-PLAYLIST-TYPE:VOD` (or `mediaForcePlaylist`), and (`mediaEnabled` + (`isMediaEntry` or (`mediaVODAsRecordings` && `!isRealTime`))) are added to `Media` instead of channels.
- `Media::GetMedia` exposes them as PVR recordings; `GetRecordingsAmount/GetRecordings` (`IptvSimple.cpp:L385-L413`) and `GetRecordingStreamProperties` (`:L415-L429`) call `SetAllStreamProperties(..., MediaEntry, ...)`.
- PseudoTV uses `media="true"` for DVR recordings (`mem_store.py:L1074-L1088`), with `mediaEnabled=true`, `mediaVODAsRecordings=true`, `mediaGroupByTitle=true`, `mediaGroupBySeason=true`.
- Recordings are not EPG tags, so `Player.Open recordingid` does not participate in EPG auto-next.

### Inputstream selection (`StreamUtils::SetAllStreamProperties`, `StreamUtils.cpp:L50-L174`)

- If channel explicitly sets `PVR_STREAM_PROPERTY_INPUTSTREAM` (e.g. `inputstream.ffmpegdirect`, `inputstream.adaptive`) or has `inputstream.adaptive.drm`/`drm_legacy` properties, that inputstream is used and props passed through.
- Otherwise stream type is inspected (HLS/TS/DASH/SMOOTH/other):
  - HLS/TS with catchup+timeshift support and `inputstream.ffmpegdirect` installed → catchup inputstream + `videodefaultplayer` + `inputstream.ffmpegdirect.stream_mode=timeshift`/`catchup`.
  - HLS/TS without those → built-in `PVR_STREAM_PROPERTY_VALUE_INPUTSTREAMFFMPEG`.
  - Adaptive DRM/HLS → `inputstream.adaptive`; strips `|header` options into `inputstream.adaptive.common_headers` when no explicit header props.
- All parsed channel `#KODIPROP`/`#EXTVLCOPT` properties and catchup props are appended to the PVR stream property list.

### `pvr.iptvsimple` gotchas

1. **Multiple instances load independently**: every `instance-settings-<id>.xml` in `addon_data/pvr.iptvsimple/` becomes a separate PVR client with its own M3U/EPG load. Stale duplicates double channel/EPG memory (contributed to Shield OOM/crashes). Back up/remove duplicates.
2. **`catchup-days` matters**: PseudoTV's M3U uses `catchup-days="5"`; IPTV Simple's `IsEPGTagPlayable` rejects not-yet-started/future tags unless `catchup-days="-1"` (ignore window) on the channel. `catchup="vod"` with no `catchup-days` defaults to `-1`.
3. **`catchupPlayEpgAsLive=true` disables native EPG auto-next**: it sets `PVR_STREAM_PROPERTY_EPGPLAYBACKASLIVE=true`, causing Kodi to play an EPG tag as a live channel. Keep `false` for EPG-tag/catchup + auto-next.
4. **`realtime="false"` is intentional**: prevents `ISREALTIMESTREAM=true` / timeshift/VOD classification, avoiding stereo downmix and preserving passthrough. Do not "fix" it to true.
5. **`m3uCache`/`epgCache` only apply when refresh mode is disabled**; with `m3uRefreshMode=1` (repeated), each refresh re-fetches URLs (PseudoTV sets `m3uCache=false`, `epgCache=false`, `m3uRefreshMode=1`, `m3uRefreshIntervalMins=15`).
6. **Live PVR channel vs EPG tag**: PseudoTV's live M3U URL (`mode=live`) is a **channel** stream. Kodi's native auto-next requires playback started as an **EPG tag** (`PlayEpgTag`/`broadcastid`), not channel tune or raw plugin path.
7. **No client-side timers/recording**: IPTV Simple capabilities only surface M3U media as recordings; timers/recording creation are not implemented.

---

## 5. PseudoTV Live ↔ IPTV Simple mapping

### Config written by PseudoTV (`resources/lib/iptv_simple.py`)

`_desired_iptv_settings(base_url)` (`:L42-L67`) sets:
- Instance: `kodi_addon_instance_name="PseudoTV Live"`, `kodi_addon_instance_enabled="true"`
- M3U: `m3uPathType=1`, `m3uUrl={base_url}/pseudotv.m3u`, `m3uCache=false`, `m3uRefreshMode=1`, `m3uRefreshIntervalMins=15`
- EPG: `epgPathType=1`, `epgUrl={base_url}/pseudotv.xml`, `epgCache=false`, `epgIgnoreCaseForChannelIds=true`, `useEpgGenreText=false`
- Genres: `genresPathType=1`, `genresUrl={base_url}/genres.xml`
- Groups: `tvGroupMode=0`, `tvChannelGroupsOnly=false`, `radioGroupMode=0`, `radioChannelGroupsOnly=false`; plus Kodi `pvrmanager.syncchannelgroups=true` when grouping enabled (`:L140-L151`)
- Catchup/media: `catchupEnabled=true`, `allChannelsCatchupMode=0`, `catchupPlayEpgAsLive=false`, `mediaEnabled=true`, `mediaVODAsRecordings=true`

Instance XML lookup (`_find_ptvl_instance_xml`, `:L70-L92`): scans sorted `instance-settings-*.xml`; returns first file whose `kodi_addon_instance_name` contains "PseudoTV Live" or `m3uUrl` contains `pseudotv.m3u`; else picks `max_idx+1` (or 1). Note sorted order means an older higher-numbered duplicate can remain untouched and still be loaded by Kodi.

Reload (`reload_iptv_simple`, `:L165-L174`):
- `Addons.SetAddonEnabled(pvr.iptvsimple, false)` → 0.75s sleep → enable → 0.25s sleep → `StartPVRManager` → `KodiRPC.clear_cache()`.
- `PVRSyncMonitor` (`:L208-L356`): evaluates proxy ETags (`/pseudotv.m3u`, `/pseudotv.xml`) vs PVR telemetry, Kodi channel count (`PVR.GetChannels` alltv + allradio), sample broadcast title (`PVR.GetBroadcasts`) vs `store.get_now_playing()`, scans log tail for IPTV Simple errors/genre load count; triggers cooldown-guarded (120s) reload on `stale_pvr`/`m3u_mismatch`/`connection_error` unless playing.
- `check_stale_pvr_guard()` (`:L156-L162`): if `store_channel_count == 0` and `Pvr.HasTVChannels`, forces reload.

### Feeds PseudoTV emits (`resources/lib/mem_store.py`)

- **M3U** (`get_m3u`, `:L1019-L1092`):
  - Header: `#EXTM3U tvg-shift="" x-tvg-url="{base_url}/pseudotv.xml" x-tvg-id="" catchup-correction=""`
  - Channel line: `#EXTINF:-1 tvg-id="{ch.id}" tvg-chno="{num}" tvg-name="{disp_name}" tvg-logo="{logo}" provider="PseudoTV Live" provider-type="video|audio" provider-logo="{plogo}" realtime="false" group-title="{groups}"[ radio="true"][ catchup="vod" catchup-days="5" catchup-source="plugin://plugin.video.pseudotv.live/?mode=vod&name=...&chid=...&vid={catchup-id}&start={utc}&duration={duration}&stop={utcend}.pvr"]`
  - Optional `#KODIPROP:` / `#EXTVLCOPT:` lines from `ch.extra`/rules
  - Stream URL: `plugin://plugin.video.pseudotv.live/?mode={live|radio}&name={qname}&chid={qchid}[&vid={catchup-id}&start={utc}&duration={duration}&stop={utcend}]&channel={qchid}.pvr`
  - DVR recordings appended with `#EXTINF:{duration} ... group-title="Recordings" media="true"` + `plugin://...?mode=dvr&title=...&vid=...&seek=...&duration=...pvr`
- **XMLTV** (`get_xmltv`, `:L1094-L1205`):
  - `<channel id="{ch.id}">` with `<display-name>` name/number and `<icon src>`
  - `<programme start="YYYYMMDDHHMMSS +0000" stop="..." channel="{ch.id}"[ catchup-id="{encoded_token}"]>` for normal programmes (skip `FLAG_LIVE` or missing path); `<title>`, `<sub-title>`, `<desc>` (with encoded `item=` plot meta when `embed_plot_meta`), `<category>` per genre.
  - Empty/broken channels emit 26h of `Unavailable` slots with error/hint.
- **Genres**: `/genres.xml` served by proxy for IPTV Simple genre mapping.
- **Playback modes** (`playback.py`):
  - `mode=live`/`tv`/`play`/`radio`/`resume`: resolves current EPG programme to a single file + `StartOffset`/`ResumeTime` and calls `xbmcplugin.setResolvedUrl()`; if `Playback_Method == 1`, redirects to `play_continuous_playlist()`.
  - `mode=vod`/`dvr`: forced file via `vid` token, from start (or DVR `seek`).
  - `mode=playlist`/`broadcast`: queue current + up to 4 `/upnext` programmes into `xbmc.PlayList(xbmc.PLAYLIST_VIDEO)` then `xbmc.Player().play(pl)`.
  - Callbacks: `MemPlayer` in `overlay.py:L416-L603` (`onAVStarted` overlay/seek, `onPlayBackPaused/Stopped` bookmark, `onPlayBackEnded` only `_cleanup()`); `services.py:L372-L375` polls `check_progress()` every 2s for EDL skip-intro and OnNext banner.

### Android / Shield SoC operational notes

- Shield (2.88 GB RAM) crashed when `pvr.iptvsimple` had two instance configs each loading ~18,019 EPG entries; duplicate `instance-settings-785942077.xml` moved to `addon_data/pvr.iptvsimple_backup/`, leaving `instance-settings-1223082.xml` (loopback URL).
- PseudoTV caps EPG horizon on Android (`_IS_ANDROID`, `builder.py` `build_channel`) to 1 day to keep `pvr.iptvsimple` EPG/Kodi memory low.
- Other SoC guards: 1 MB blob cap (`mem_store.py`), 40-logo cache cap (`logos.py`), `max_workers=1` + playback yield (`builder.py`), deferred verify + `MemAvailable < 280 MB` eviction (`services.py`).

---

## 6. Source references

Upstream inspected:
- Kodi `xbmc/xbmc`:
  - `xbmc/pvr/PVRManager.cpp`, `PVRPlaybackState.cpp/.h`, `PVRItem.cpp`, `PVRStreamProperties.cpp/.h`, `PVRContextMenus.cpp`
  - `xbmc/pvr/guilib/PVRGUIActionsPlayback.cpp`, `PVRGUIActionsChannels.cpp`, `PVRGUIActionsEPG.cpp`
  - `xbmc/pvr/filesystem/PVRGUIDirectory.cpp`, `xbmc/pvr/channels/PVRChannel.cpp`, `PVRChannelsPath.cpp`, `xbmc/pvr/epg/EpgInfoTag.cpp`
  - `xbmc/application/Application.cpp`, `ApplicationPlay.cpp`, `ApplicationPlayer.cpp`, `ApplicationPlayerCallback.cpp`, `ApplicationMessageHandling.cpp`
  - `xbmc/filesystem/PluginDirectory.cpp`, `xbmc/FileItem.cpp`, `xbmc/PlayListPlayer.cpp`
  - `xbmc/interfaces/json-rpc/PlayerOperations.cpp`, `PlaylistOperations.cpp`, `PVROperations.cpp`, `schema/methods.json`, `schema/notifications.json`
  - `system/settings/settings.xml`
- `pvr.iptvsimple` (`D:\GitHub\pvr.iptvsimple`):
  - `src/IptvSimple.cpp`, `src/iptvsimple/InstanceSettings.cpp/.h`, `PlaylistLoader.cpp/.h`, `ConnectionManager.cpp/.h`, `CatchupController.cpp/.h`, `Epg.cpp/.h`, `Media.cpp`, `data/Channel.cpp/.h`, `data/EpgEntry.cpp/.h`, `data/MediaEntry.cpp`, `utilities/StreamUtils.cpp`, `utilities/WebStreamExtractor.cpp`
- PseudoTV Live:
  - `resources/lib/iptv_simple.py`, `mem_store.py`, `playback.py`, `overlay.py`, `services.py`, `proxy.py`, `builder.py`, `kodi_rpc.py`, `kodi_compat.py`
