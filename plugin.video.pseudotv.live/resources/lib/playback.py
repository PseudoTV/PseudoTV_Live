#   Copyright (C) 2026 Lunatixz
#
#
# This file is part of PseudoTV Live.
#
# PseudoTV Live is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# PseudoTV Live is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with PseudoTV Live.  If not, see <http://www.gnu.org/licenses/>.
# -*- coding: utf-8 -*-

"""Pseudo-live playback, Future Show options, Timers, VOD, DVR, Playlist, PIN lock, and Multiroom routing."""

from __future__ import annotations

import json
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import parse_qsl, quote, unquote

from .autonext import consume_override
from .constants import (
    ADDON_ID,
    ADDON_NAME,
    DEFAULT_PROXY_HOST,
    DEFAULT_PROXY_PORT,
    DEFAULT_SEEK_THRESHOLD,
    DEFAULT_SEEK_TOLERANCE,
    FLAG_LIVE,
    PROP_ACTIVE_CHANNEL,
    PROP_LIVE_DIRECT_CHAIN,
    PROP_LIVE_MODE,
    PROP_LIVE_PROG_START,
    PROP_LIVE_SEEK_TARGET,
    RADIO_ITEM_LIMIT,
)
from .kodi_compat import (
    IN_KODI,
    clear_property,
    execute_builtin,
    get_info_bool,
    get_info_label,
    get_monitor,
    get_property,
    get_setting,
    get_setting_bool,
    get_setting_int,
    log,
    notify,
    set_property,
)
from .mem_store import _PLOT_ITEM_RE, MemStore, decode_item_token, decode_plot_meta

try:
    import xbmc
    import xbmcgui
    import xbmcplugin
    import xbmcvfs
except ImportError:
    xbmc = None
    xbmcgui = None
    xbmcplugin = None
    xbmcvfs = None

_PLACEHOLDER_RE = re.compile(r"[&?]?(?:vid|now|start|duration|stop)=\{[^}]*\}")


def get_active_proxy_base_url() -> str:
    """Return remote primary proxy URL in Multiroom client mode, else local proxy URL."""
    if get_setting_bool("Enable_Client", False):
        rem = (get_property("remote_server_url") or get_setting("Remote_Server_URL", "")).strip().rstrip("/")
        if rem.startswith(("http://", "https://")):
            return rem
    prop_port = get_property("proxy_port")
    port = int(prop_port) if prop_port.isdigit() else DEFAULT_PROXY_PORT
    return f"http://{DEFAULT_PROXY_HOST}:{port}"


def compute_seek_offset(
    programme: dict[str, Any],
    now_ts: int | None = None,
    tolerance_sec: int = DEFAULT_SEEK_TOLERANCE,
    threshold_pct: int = DEFAULT_SEEK_THRESHOLD,
) -> int:
    """Compute pseudo-live seek offset in seconds (0 if live, near start, or past threshold)."""
    if not programme:
        return 0
    if int(programme.get("flags", 0)) & FLAG_LIVE:
        return 0

    ts = int(now_ts if now_ts is not None else time.time())
    start = int(programme.get("start", ts))
    dur = max(1, int(programme.get("duration", 1)))
    offset = max(0, ts - start)

    if offset <= tolerance_sec:
        return 0
    if (offset * 100.0 / dur) >= threshold_pct:
        return 0
    return offset


def fetch_now_playing_from_proxy(
    channel_id: str,
    base_url: str | None = None,
) -> dict[str, Any] | None:
    base = base_url or get_active_proxy_base_url()
    req_timeout = 1.5 if base_url else 4
    try:
        with urllib.request.urlopen(f"{base}/now/{channel_id}", timeout=req_timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            err_body = json.loads(exc.read().decode("utf-8", "replace"))
            detail = str(err_body.get("message") or err_body.get("error") or "")
        except Exception:
            pass
        log(f"Playback lookup for {channel_id} returned HTTP {exc.code}: {detail or exc.reason}", 1)
        return {"_error": detail or f"Nothing scheduled right now for channel {channel_id}."}
    except Exception as exc:
        log(f"Proxy /now/{channel_id} unreachable: {exc}", 1)
        if base_url:
            try:
                local_base = get_active_proxy_base_url()
                q_peer = quote(str(base_url).rstrip("/"), safe="")
                q_ch = quote(str(channel_id), safe="")
                with urllib.request.urlopen(f"{local_base}/peer-now?peer={q_peer}&chid={q_ch}", timeout=4) as lresp:
                    cached_prog = json.loads(lresp.read().decode("utf-8"))
                    if isinstance(cached_prog, dict) and cached_prog.get("path"):
                        return cached_prog
            except Exception:
                pass
        return {"_error": "Remote peer is offline." if base_url else "PseudoTV Live service is unavailable."}


def fetch_upnext_from_proxy(
    channel_id: str,
    base_url: str | None = None,
    at_ts: int | None = None,
    max_next: int = 4,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    base = base_url or get_active_proxy_base_url()
    qs_parts = []
    if at_ts is not None:
        qs_parts.append(f"at={int(at_ts)}")
    if max_next != 4:
        qs_parts.append(f"max={int(max_next)}")
    suffix = ("?" + "&".join(qs_parts)) if qs_parts else ""
    try:
        with urllib.request.urlopen(f"{base}/upnext/{channel_id}{suffix}", timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("current"), data.get("upnext", [])
    except Exception as exc:
        log(f"Proxy /upnext/{channel_id} lookup failed: {exc}", 1)
        return None, []


def fetch_lineup_from_proxy(
    channel_id: str,
    base_url: str | None = None,
    limit: int = RADIO_ITEM_LIMIT,
) -> list[dict[str, Any]]:
    base = base_url or get_active_proxy_base_url()
    try:
        with urllib.request.urlopen(f"{base}/lineup/{channel_id}?limit={int(limit)}", timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("items", [])
    except Exception as exc:
        log(f"Proxy /lineup/{channel_id} lookup failed: {exc}", 1)
        return []


def fetch_channel_config_from_proxy(channel_id: str) -> dict[str, Any] | None:
    base = get_active_proxy_base_url()
    try:
        with urllib.request.urlopen(f"{base}/api/channels/{channel_id}", timeout=3) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def schedule_timer_via_proxy(timer_payload: dict[str, Any]) -> bool:
    base = get_active_proxy_base_url()
    body = json.dumps(timer_payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/api/timers",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=5).read()
        return True
    except Exception as exc:
        log(f"Schedule timer failed: {exc}", 1)
        return False


def resolve_vid_param(vid_raw: str) -> str:
    """Resolve vid parameter (either compact base64+zlib catchup-id token or URL-encoded path)."""
    if not vid_raw or vid_raw in ("-1", "{catchup-id}"):
        return ""
    decoded = decode_item_token(vid_raw)
    if decoded.get("p"):
        return str(decoded["p"])
    return unquote(vid_raw)


def fetch_recording_from_proxy(
    rec_id: str = "",
    vid_path: str = "",
    base_url: str = "",
    timeout: float = 2.0,
) -> dict[str, Any] | None:
    """Fetch matching DVR recording metadata from the local proxy."""
    base = (base_url or get_active_proxy_base_url()).rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/api/recordings", timeout=timeout) as resp:
            recs = json.loads(resp.read().decode("utf-8")).get("recordings") or []
    except Exception:
        return None
    for r in recs:
        if not isinstance(r, dict):
            continue
        if rec_id and str(r.get("id") or "") == rec_id:
            return r
        if vid_path and str(r.get("path") or "") == vid_path:
            return r
    return None


def resolve_channel_play(
    channel_id: str,
    store: MemStore | None = None,
    now_ts: int | None = None,
    force_vod_path: str = "",
    explicit_seek: int | None = None,
    explicit_title: str = "",
    peer_url: str = "",
    ignore_gui_listitem: bool = False,
    recording_meta: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Resolve playable path and seek offset for live, VOD catchup, future VOD, or DVR playback."""
    if force_vod_path:
        rec = recording_meta or {}
        if ignore_gui_listitem:
            clean_plot = str(rec.get("plot") or "")
            sub = str(rec.get("subtitle") or "")
            icon = str(rec.get("icon") or "")
            dur = int(rec.get("duration") or 0)
            title = str(rec.get("title") or explicit_title or force_vod_path)
            meta = dict(rec.get("meta") or {})
            if rec.get("genre") and not meta.get("genre"):
                meta["genre"] = rec.get("genre")
        else:
            clean_plot = _PLOT_ITEM_RE.sub("", get_info_label("ListItem.Plot") or "").strip()
            sub = get_info_label("ListItem.EpisodeName") or ""
            icon = get_info_label("ListItem.Art(thumb)") or get_info_label("ListItem.Icon") or ""
            dur = 0
            title = explicit_title or get_info_label("ListItem.Title") or force_vod_path
            meta = {}
        return {
            "path": force_vod_path,
            "title": title,
            "subtitle": sub,
            "plot": clean_plot,
            "icon": icon,
            "duration": dur,
            "seek_seconds": max(0, int(explicit_seek or 0)),
            "programme": {
                "path": force_vod_path,
                "title": title,
                "subtitle": sub,
                "plot": clean_plot,
                "icon": icon,
                "meta": meta,
            },
        }

    prog = (
        fetch_now_playing_from_proxy(channel_id, base_url=peer_url)
        if peer_url
        else (
            store.get_now_playing(channel_id, now_ts=now_ts)
            if store
            else fetch_now_playing_from_proxy(channel_id)
        )
    )
    if isinstance(prog, dict) and prog.get("_error"):
        return {"_error": prog["_error"]}
    if not prog or not prog.get("path"):
        return None
    if str(prog["path"]).startswith(("videodb://", "musicdb://", "library://")):
        return {"_error": f"Channel '{channel_id}' resolved to a library folder instead of a media file — rebuild the guide."}

    tol = get_setting_int("Seek_Tolerance", DEFAULT_SEEK_TOLERANCE)
    thresh = get_setting_int("Seek_Threshold", DEFAULT_SEEK_THRESHOLD)
    base_offset = max(0, int(prog.get("start_offset") or 0))
    seek_sec = (
        max(0, explicit_seek)
        if explicit_seek is not None
        else compute_seek_offset(prog, now_ts=now_ts, tolerance_sec=tol, threshold_pct=thresh)
    ) + base_offset
    return {
        "path": prog["path"],
        "title": prog.get("title", ""),
        "subtitle": prog.get("subtitle", ""),
        "plot": prog.get("plot", ""),
        "icon": prog.get("icon", ""),
        "duration": prog.get("duration", 0),
        "seek_seconds": seek_sec,
        "programme": prog,
    }


def _check_pin_lock(channel_id: str) -> bool:
    """Return True if unlocked or user enters matching PIN; False if PIN check fails."""
    if not (IN_KODI and xbmcgui is not None) or not channel_id:
        return True
    if get_property("has.PinLocks") == "false":
        return True
    ch = fetch_channel_config_from_proxy(channel_id)
    if not ch:
        return True
    pin = str((ch.get("rules") or {}).get("pin_lock", "")).strip()
    if not pin:
        return True
    entered = xbmcgui.Dialog().numeric(0, f"Enter PIN for {ch.get('name', channel_id)}")
    if str(entered).strip() != pin:
        notify("PseudoTV Live", "Incorrect Channel PIN")
        return False
    return True


def _record_expected_paths(paths: list[str]) -> None:
    """Record paths PseudoTV is about to play so onAVStarted can distinguish them from regular Kodi playback."""
    clean = [str(p).strip() for p in paths if str(p or "").strip()]
    if clean:
        set_property("pseudotv_expected_paths", json.dumps(clean[:100]))


def _build_kodi_listitem(resolved: dict[str, Any]):
    li = xbmcgui.ListItem(label=resolved["title"], path=resolved["path"])
    li.setProperty("IsPlayable", "true")
    li.setProperty("pseudotv_active", "1")
    _record_expected_paths([resolved["path"]])
    if resolved["seek_seconds"] > 0:
        li.setProperty("StartOffset", str(resolved["seek_seconds"]))
    if resolved.get("icon"):
        li.setArt({"thumb": resolved["icon"], "icon": resolved["icon"], "poster": resolved["icon"]})
    try:
        vtag = li.getVideoInfoTag()
        vtag.setTitle(resolved["title"])
        if resolved.get("subtitle"):
            try:
                vtag.setEpisodeName(resolved["subtitle"])
            except AttributeError:
                pass
        if resolved.get("plot"):
            vtag.setPlot(resolved["plot"])
        if resolved.get("duration"):
            vtag.setDuration(int(resolved["duration"]))
        if resolved["seek_seconds"] > 0:
            try:
                vtag.setResumePoint(float(resolved["seek_seconds"]), float(resolved.get("duration") or 0))
            except AttributeError:
                li.setProperty("ResumeTime", str(resolved["seek_seconds"]))
                if resolved.get("duration"):
                    li.setProperty("TotalTime", str(resolved["duration"]))
    except AttributeError:
        if resolved["seek_seconds"] > 0:
            li.setProperty("ResumeTime", str(resolved["seek_seconds"]))
            if resolved.get("duration"):
                li.setProperty("TotalTime", str(resolved["duration"]))
    return li


def parse_plugin_query(raw_query: str) -> dict[str, str]:
    """Clean .pvr suffix and unresolved IPTV Simple catchup placeholders from plugin query."""
    cleaned = raw_query
    if cleaned.endswith(".pvr"):
        cleaned = cleaned[:-4]
    cleaned = _PLACEHOLDER_RE.sub("", cleaned)
    cleaned = cleaned.lstrip("?&")
    cleaned = re.sub(r"[&?]+", "&", cleaned)
    params = dict(parse_qsl(cleaned))
    for k in ("chid", "channel", "stop", "duration", "start"):
        if params.get(k, "").endswith(".pvr"):
            params[k] = params[k][:-4]
    return params


def _launch_vod_detached(
    channel_id: str,
    resolved: dict[str, Any],
    handle: int = -1,
    delay_sec: float = 0.25,
) -> None:
    """Stop active playback, break Kodi PVR channel bind, and launch VOD from start."""
    if channel_id:
        set_property(PROP_ACTIVE_CHANNEL, channel_id)
    set_property(PROP_LIVE_SEEK_TARGET, "0")
    set_property(PROP_LIVE_MODE, "vod")
    set_property(PROP_LIVE_PROG_START, "0")
    set_property(PROP_LIVE_DIRECT_CHAIN, "0")
    if IN_KODI and xbmcgui and xbmcplugin and handle >= 0:
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
    if IN_KODI and xbmc is not None and xbmcgui is not None:
        player = xbmc.Player()
        if hasattr(player, "isPlaying") and player.isPlaying():
            player.stop()
            for _ in range(10):
                if not player.isPlaying():
                    break
                time.sleep(0.2)
        li = _build_kodi_listitem(resolved)
        path = resolved["path"]
        if handle >= 0 and delay_sec > 0:
            t_vod = threading.Timer(delay_sec, lambda: xbmc.Player().play(path, li))
            t_vod.daemon = True
            t_vod.start()
        else:
            player.play(path, li)


def play_continuous_playlist(
    channel_id: str,
    first_path: str = "",
    first_title: str = "",
    channel_name: str = "",
) -> None:
    """Queue selected or live programme + upcoming schedule into Kodi video playlist."""
    curr, upnext = fetch_upnext_from_proxy(channel_id)
    first_resolved = (
        resolve_channel_play(channel_id, force_vod_path=first_path, explicit_seek=0, explicit_title=first_title)
        if first_path
        else resolve_channel_play(channel_id)
    )
    if not first_resolved and not curr:
        notify("PseudoTV Live", f"Nothing scheduled for {channel_name or channel_id}")
        return

    if IN_KODI and xbmc and xbmcgui and first_resolved:
        pl = xbmc.PlayList(xbmc.PLAYLIST_VIDEO)
        pl.clear()
        pl.add(first_resolved["path"], _build_kodi_listitem(first_resolved))
        for nxt in upnext:
            if nxt.get("path") and nxt["path"] != first_resolved["path"]:
                n_res = {
                    "path": nxt["path"],
                    "title": nxt.get("title", ""),
                    "plot": nxt.get("plot", ""),
                    "icon": nxt.get("icon", ""),
                    "duration": nxt.get("duration", 0),
                    "seek_seconds": 0,
                }
                pl.add(nxt["path"], _build_kodi_listitem(n_res))
        set_property(PROP_ACTIVE_CHANNEL, channel_id)
        set_property(PROP_LIVE_MODE, "playlist")
        set_property(PROP_LIVE_PROG_START, "0")
        set_property(PROP_LIVE_DIRECT_CHAIN, "0")
        _record_expected_paths([first_resolved["path"], *(str(n.get("path") or "") for n in upnext)])
        xbmc.Player().play(pl)


def _build_kodi_music_listitem(track: dict[str, Any]):
    title = str(track.get("title") or track.get("path") or "")
    meta = track.get("meta") if isinstance(track.get("meta"), dict) else {}
    li = xbmcgui.ListItem(label=title, path=track["path"])
    li.setProperty("IsPlayable", "true")
    art_dict: dict[str, str] = {}
    if isinstance(meta.get("art"), dict):
        for k, v in meta["art"].items():
            if v:
                art_dict[str(k)] = str(v)
    icon_url = str(track.get("icon") or "")
    if icon_url:
        art_dict.setdefault("thumb", icon_url)
        art_dict.setdefault("icon", icon_url)
    fanart_url = (
        str(meta.get("fanart") or "")
        or art_dict.get("artist.fanart", "")
        or art_dict.get("albumartist.fanart", "")
        or art_dict.get("fanart", "")
        or icon_url
    )
    if fanart_url:
        art_dict.setdefault("fanart", fanart_url)
    if art_dict:
        li.setArt(art_dict)
    try:
        mtag = li.getMusicInfoTag()
        try:
            mtag.setTitle(title)
        except (AttributeError, TypeError, ValueError):
            pass
        artist_val = str(meta.get("artist") or "").strip()
        if not artist_val:
            sub = str(track.get("subtitle") or "")
            if " - " in sub:
                artist_val = sub.split(" - ", 1)[0].strip()
            elif sub:
                artist_val = sub.strip()
        if artist_val:
            try:
                mtag.setArtist(artist_val)
            except (AttributeError, TypeError, ValueError):
                pass
        if meta.get("albumartist"):
            try:
                mtag.setAlbumArtist(str(meta["albumartist"]))
            except (AttributeError, TypeError, ValueError):
                pass
        if meta.get("album"):
            try:
                mtag.setAlbum(str(meta["album"]))
            except (AttributeError, TypeError, ValueError):
                pass
        genre_raw = str(track.get("genre") or "").strip()
        if genre_raw:
            genres = [g.strip() for g in re.split(r"\s*/\s*|\s*,\s*|\s*;\s*", genre_raw) if g.strip()]
            if genres:
                try:
                    mtag.setGenres(genres)
                except (AttributeError, TypeError, ValueError):
                    pass
        if meta.get("year"):
            try:
                mtag.setYear(int(meta["year"]))
            except (AttributeError, TypeError, ValueError):
                pass
        if track.get("duration"):
            try:
                mtag.setDuration(int(track["duration"]))
            except (AttributeError, TypeError, ValueError):
                pass
        try:
            song_id = int(meta.get("songid") or 0)
            if song_id > 0:
                mtag.setDbId(song_id, "song")
        except (AttributeError, TypeError, ValueError):
            pass
    except AttributeError:
        pass
    return li


def _focus_playback_window(player: Any, is_audio: bool = False, timeout_sec: float = 5.0) -> None:
    """Wait briefly for Kodi playback to start, then focus the visualisation/fullscreen window."""
    mon = get_monitor()
    deadline = time.monotonic() + timeout_sec

    def _ready() -> bool:
        try:
            return bool(player.isPlayingAudio()) if is_audio else bool(player.isPlaying())
        except Exception:
            return False

    while not mon.abortRequested() and not _ready():
        if time.monotonic() >= deadline or mon.waitForAbort(0.25):
            return
    if mon.waitForAbort(0.25):
        return
    window = "visualisation" if (is_audio or player.isPlayingAudio()) else "fullscreenvideo"
    if not get_info_bool(f"Window.IsVisible({window})"):
        execute_builtin(f"ActivateWindow({window})")


def is_probeable_media_path(path: str) -> bool:
    """Return True if path is a local/network filesystem path safe for xbmcvfs.exists()."""
    p = str(path or "").strip()
    if not p:
        return False
    low = p.lower()
    if low.startswith(
        (
            "http://",
            "https://",
            "plugin://",
            "pvr://",
            "upnp://",
            "musicdb://",
            "videodb://",
            "library://",
            "rtmp://",
            "rtsp://",
            "mms://",
        )
    ):
        return False
    if low.startswith(("smb://", "nfs://", "ftp://", "sftp://", "dav://", "davs://", "/", "\\\\")):
        return True
    return len(p) >= 3 and p[1] == ":" and p[2] in ("\\", "/")


def media_path_host_key(path: str) -> str:
    """Return a normalized host key ('scheme://host' or 'local') for NAS-alive checks."""
    p = str(path or "").strip()
    if "://" in p:
        scheme, rest = p.split("://", 1)
        host = rest.split("/", 1)[0].split("\\", 1)[0]
        if host:
            return f"{scheme.lower()}://{host.lower()}"
    return "local"


def report_dead_paths_to_proxy(paths: list[str], base_url: str | None = None) -> bool:
    """Report confirmed missing media paths to the local MemProxyServer (fail-silent)."""
    cleaned = [str(p).strip() for p in paths if p and str(p).strip()]
    if not cleaned:
        return False
    base = base_url or get_active_proxy_base_url()
    body = json.dumps({"paths": cleaned}).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/api/dead-paths",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=2).read()
        return True
    except Exception as exc:
        log(f"Report dead paths failed: {exc}", 1)
        return False


def play_radio_playlist(
    channel_id: str,
    limit: int = RADIO_ITEM_LIMIT,
    peer_url: str = "",
    channel_name: str = "",
    fallback_dir: str = "",
) -> None:
    """Queue radio station tracks into Kodi PLAYLIST_MUSIC (shuffled) and open visualisation."""
    base = peer_url or None
    display_name = channel_name or channel_id
    items = fetch_lineup_from_proxy(channel_id, base_url=base, limit=limit)
    if not items:
        curr, upnext = fetch_upnext_from_proxy(channel_id, base_url=base, max_next=20)
        items = ([curr] if curr else []) + list(upnext or [])
    playable = [
        it
        for it in items
        if it
        and it.get("path")
        and not str(it["path"]).lower().startswith(("musicdb://", "videodb://", "library://"))
    ]
    if not playable and IN_KODI:
        dir_urls = [
            str(it["path"])
            for it in items
            if it and str(it.get("path") or "").lower().startswith("musicdb://")
        ]
        if not dir_urls and fallback_dir.lower().startswith("musicdb://"):
            dir_urls = [fallback_dir]
        if dir_urls:
            from .kodi_rpc import KodiRPC

            res = KodiRPC.call(
                "Files.GetDirectory",
                {
                    "directory": dir_urls[0],
                    "media": "music",
                    "properties": ["title", "artist", "albumartist", "album", "genre", "year", "duration", "file", "thumbnail", "fanart", "art"],
                    "limits": {"start": 0, "end": int(limit)},
                },
            ) or {}
            for f in res.get("files") or []:
                fpath = str(f.get("file") or "")
                if fpath and not fpath.lower().startswith(("musicdb://", "videodb://", "library://")):
                    f_art = f.get("art") if isinstance(f.get("art"), dict) else {}
                    f_artist = f.get("artist") or ""
                    if isinstance(f_artist, list):
                        f_artist = ", ".join(str(a).strip() for a in f_artist if str(a).strip())
                    f_alb_artist = f.get("albumartist") or ""
                    if isinstance(f_alb_artist, list):
                        f_alb_artist = ", ".join(str(a).strip() for a in f_alb_artist if str(a).strip())
                    f_genre = f.get("genre") or ""
                    if isinstance(f_genre, list):
                        f_genre = " / ".join(str(g).strip() for g in f_genre if str(g).strip())
                    f_title = f.get("title") or f.get("label") or fpath
                    f_meta: dict[str, Any] = {}
                    if f_artist:
                        f_meta["artist"] = str(f_artist)
                    if f_alb_artist:
                        f_meta["albumartist"] = str(f_alb_artist)
                    if f.get("album"):
                        f_meta["album"] = str(f["album"])
                    if f.get("year"):
                        f_meta["year"] = f["year"]
                    if f.get("id") or f.get("songid"):
                        f_meta["songid"] = int(f.get("songid") or f.get("id") or 0)
                    f_fanart = str(f_art.get("artist.fanart") or f_art.get("fanart") or f.get("fanart") or "")
                    if f_fanart:
                        f_meta["fanart"] = f_fanart
                    if f_art:
                        f_meta["art"] = {str(k): str(v) for k, v in f_art.items() if v}
                    playable.append(
                        {
                            "path": fpath,
                            "title": f_title,
                            "subtitle": f"{f_artist} - {f_title}" if f_artist else "",
                            "genre": str(f_genre),
                            "duration": int(f.get("duration") or 0),
                            "icon": f.get("thumbnail") or "",
                            "meta": f_meta,
                        }
                    )
    if not playable:
        if peer_url:
            notify("PseudoTV Live", f"{display_name}: remote peer unreachable")
        else:
            notify("PseudoTV Live", f"No tracks available for {display_name}")
        return

    shuffled = list(playable)
    random.shuffle(shuffled)
    if IN_KODI and xbmcvfs is not None and shuffled:
        # Verify only until the first reachable track so startup stays instant.
        dead_candidates: list[str] = []
        found_idx: int | None = None
        alive_host = ""
        for idx, cand in enumerate(shuffled[:8]):
            cpath = str(cand.get("path") or "")
            if not is_probeable_media_path(cpath):
                found_idx = idx
                break
            try:
                exists = bool(xbmcvfs.exists(cpath))
            except Exception:
                # Treat VFS errors as inconclusive so we never blacklist on transient hiccups.
                found_idx = idx
                break
            if exists:
                found_idx = idx
                alive_host = media_path_host_key(cpath)
                break
            dead_candidates.append(cpath)
        if found_idx is not None:
            dead_set = set(dead_candidates)
            first_trk = shuffled[found_idx]
            rest = [
                trk
                for i, trk in enumerate(shuffled)
                if i != found_idx and str(trk.get("path") or "") not in dead_set
            ]
            shuffled = [first_trk] + rest
            if dead_candidates and alive_host:
                confirmed_dead = [
                    p for p in dead_candidates if media_path_host_key(p) == alive_host
                ]
                if confirmed_dead:
                    report_dead_paths_to_proxy(confirmed_dead, base_url=base)
    if IN_KODI and xbmc and xbmcgui:
        pl = xbmc.PlayList(xbmc.PLAYLIST_MUSIC)
        pl.clear()
        for trk in shuffled[:limit]:
            pl.add(trk["path"], _build_kodi_music_listitem(trk))
        set_property(PROP_ACTIVE_CHANNEL, channel_id)
        set_property(PROP_LIVE_MODE, "playlist")
        set_property(PROP_LIVE_PROG_START, "0")
        set_property(PROP_LIVE_DIRECT_CHAIN, "0")
        set_property("radio_activate_vis", "1")
        player = xbmc.Player()
        player.play(pl)
        _focus_playback_window(player, is_audio=True)


def _open_local_tv_guide(instance_name: str = ADDON_NAME) -> str:
    """Open Kodi's TV Guide scoped to the local PseudoTV Live provider/group (nightly pattern)."""
    target_cmd = "ReplaceWindow(TVGuide)"
    try:
        dirs = xbmcvfs.listdir("pvr://channels/tv/")[0] if xbmcvfs is not None else []
        target_low = instance_name.lower()
        chosen = ""
        # Prefer exact local provider/group (e.g. "PseudoTV Live", "PseudoTV Live@4",
        # "PseudoTV Live (TV)@4") before broader prefix matches like peer instances.
        for raw_name in dirs:
            dec = unquote(raw_name)
            base = dec.partition("@")[0].strip().lower()
            if base in (target_low, f"{target_low} (tv)"):
                chosen = raw_name
                break
        if not chosen:
            for raw_name in dirs:
                if unquote(raw_name).lower().startswith(target_low):
                    chosen = raw_name
                    break
        if not chosen:
            for raw_name in dirs:
                if unquote(raw_name).lower().startswith("all channels"):
                    chosen = raw_name
                    break
        if chosen:
            group, sep, tail = unquote(chosen).partition("@")
            path = f"pvr://channels/tv/{quote(group, safe='()')}{sep + tail if sep else ''}"
            target_cmd = f"ReplaceWindow(TVGuide,{path})"
    except Exception:
        pass
    execute_builtin(target_cmd)
    return target_cmd


def handle_plugin_call(argv: list[str] | None = None) -> None:
    """Entry point for plugin://plugin.video.pseudotv.live/ across all modes."""
    args = argv or sys.argv
    handle = int(args[1]) if len(args) > 1 and args[1].lstrip("-").isdigit() else -1
    raw_query = args[2] if len(args) > 2 else ""
    params = parse_plugin_query(raw_query)

    mode = params.get("mode", "")
    channel_id = params.get("chid") or params.get("channel") or ""

    plot_meta = decode_plot_meta(get_info_label("ListItem.Plot"))
    if not channel_id and plot_meta.get("c"):
        channel_id = str(plot_meta["c"])

    if not mode:
        if IN_KODI and xbmcplugin and handle >= 0:
            xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
        if get_info_bool("Pvr.HasTVChannels"):
            _open_local_tv_guide()
        else:
            execute_builtin(f"Addon.OpenSettings({ADDON_ID})")
        return

    if mode == "manager":
        from .manager_ui import open_manager
        open_manager()
        return

    # One-shot internal auto-next override (already PIN-authorized during channel tune)
    if mode in ("play", "live", "tv", "radio", "resume") and channel_id:
        override = consume_override(channel_id)
        if override and IN_KODI and xbmcgui and xbmcplugin and handle >= 0:
            set_property(PROP_ACTIVE_CHANNEL, channel_id)
            set_property(PROP_LIVE_SEEK_TARGET, str(max(0, int(override.get("seek_seconds") or 0))))
            set_property(PROP_LIVE_MODE, "live")
            set_property(PROP_LIVE_PROG_START, str(int((override.get("programme") or {}).get("start") or 0)))
            set_property(PROP_LIVE_DIRECT_CHAIN, "1" if override.get("direct") else "0")
            xbmcplugin.setResolvedUrl(handle, True, _build_kodi_listitem(override))
            return

    if channel_id and not _check_pin_lock(channel_id):
        if IN_KODI and xbmcplugin and handle >= 0:
            xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
        return

    # Continuous Radio / Music Playlist mode (matches nightly playRadio using PLAYLIST_MUSIC)
    if mode == "radio" and channel_id:
        peer_url = unquote(params.get("peer", "") or "").strip()
        ch_name = unquote(params.get("name", "") or "").strip()
        if IN_KODI and xbmcplugin and handle >= 0:
            xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
        try:
            play_radio_playlist(
                channel_id,
                peer_url=peer_url,
                channel_name=ch_name,
                fallback_dir=str(plot_meta.get("f") or ""),
            )
        except TypeError:
            play_radio_playlist(channel_id)
        return

    # Continuous Playlist / Broadcast mode (works from EPG context menu even with no chid in URL!)
    if mode in ("playlist", "broadcast"):
        ch_name = unquote(params.get("name", "") or "").strip()
        if IN_KODI and xbmcplugin and handle >= 0:
            xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
        if channel_id:
            play_continuous_playlist(
                channel_id,
                first_path=str(plot_meta.get("f", "")),
                first_title=str(plot_meta.get("t", "")),
                channel_name=ch_name,
            )
        return

    # VOD Catchup, Future-Item On-Demand & DVR playback (plays clicked item from start)
    if mode in ("vod", "dvr"):
        vid_path = resolve_vid_param(params.get("vid", "")) or ("" if mode == "dvr" else str(plot_meta.get("f", "")))
        rec_id = unquote(params.get("rec_id", "")) if mode == "dvr" else ""
        rec_meta = fetch_recording_from_proxy(rec_id=rec_id, vid_path=vid_path) if mode == "dvr" else None
        title = (
            (str(rec_meta.get("title") or "") if rec_meta else "")
            or unquote(params.get("title", ""))
            or ("" if mode == "dvr" else (str(plot_meta.get("t", "")) or get_info_label("ListItem.Title")))
        )
        seek_val = int(params["seek"]) if (mode == "dvr" and params.get("seek", "").isdigit()) else 0
        resolved = (
            resolve_channel_play(
                channel_id,
                force_vod_path=vid_path,
                explicit_seek=seek_val,
                explicit_title=title,
                ignore_gui_listitem=(mode == "dvr"),
                recording_meta=rec_meta,
            )
            if vid_path
            else resolve_channel_play(channel_id, explicit_seek=0)
        )
        if not resolved:
            notify("PseudoTV Live", "Requested VOD/DVR item unavailable")
            if IN_KODI and xbmcplugin and handle >= 0:
                xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
            return
        if not resolved.get("duration") and params.get("duration", "").isdigit():
            resolved["duration"] = int(params["duration"])
        if mode == "vod":
            if params.get("replay") == "1" and IN_KODI and xbmcgui and xbmcplugin and handle >= 0:
                if channel_id:
                    set_property(PROP_ACTIVE_CHANNEL, channel_id)
                set_property(PROP_LIVE_SEEK_TARGET, "0")
                set_property(PROP_LIVE_MODE, "vod")
                set_property(PROP_LIVE_PROG_START, "0")
                set_property(PROP_LIVE_DIRECT_CHAIN, "0")
                xbmcplugin.setResolvedUrl(handle, True, _build_kodi_listitem(resolved))
                return
            _launch_vod_detached(channel_id, resolved, handle=handle)
            return
        if IN_KODI and xbmcgui and xbmcplugin and handle >= 0:
            if channel_id:
                set_property(PROP_ACTIVE_CHANNEL, channel_id)
            else:
                clear_property(PROP_ACTIVE_CHANNEL)
            set_property(PROP_LIVE_SEEK_TARGET, str(max(0, int(resolved.get("seek_seconds") or 0))))
            set_property(PROP_LIVE_MODE, mode)
            set_property(PROP_LIVE_PROG_START, "0")
            set_property(PROP_LIVE_DIRECT_CHAIN, "0")
            xbmcplugin.setResolvedUrl(handle, True, _build_kodi_listitem(resolved))
        return

    # Live / TV / Radio / Play / Resume (also handles past/future EPG cell VOD via catchup-id or ListItem.Plot)
    if mode in ("play", "live", "tv", "radio", "resume") and channel_id:
        peer_url = unquote(params.get("peer", "") or "").strip()
        live_vid_path = resolve_vid_param(params.get("vid", ""))
        clicked_path = str(plot_meta.get("f", "") or "")
        clicked_chid = str(plot_meta.get("c", "") or "")
        vid_path = live_vid_path or clicked_path
        try:
            p_start = int(params.get("start") or 0)
        except ValueError:
            p_start = 0
        try:
            p_dur = int(params.get("duration") or 0)
        except ValueError:
            p_dur = 0
        try:
            p_stop = int(params.get("stop") or 0) or ((p_start + p_dur) if (p_start > 0 and p_dur > 0) else 0)
        except ValueError:
            p_stop = 0
        now_epoch = int(time.time())
        is_outside_live_window = p_start > 0 and p_stop > 0 and not (p_start <= now_epoch < p_stop)
        if vid_path and is_outside_live_window:
            vod_title = unquote(params.get("title", "")) or str(plot_meta.get("t", "")) or get_info_label("ListItem.Title")
            resolved = resolve_channel_play(
                channel_id, force_vod_path=vid_path, explicit_seek=0, explicit_title=vod_title
            )
            if resolved:
                if not resolved.get("duration") and p_dur > 0:
                    resolved["duration"] = p_dur
                _launch_vod_detached(channel_id, resolved, handle=handle)
                return

        resolved = resolve_channel_play(channel_id, peer_url=peer_url) if peer_url else resolve_channel_play(channel_id)
        try:
            clicked_s = int(plot_meta.get("s") or 0)
            clicked_e = int(plot_meta.get("e") or 0)
        except (TypeError, ValueError):
            clicked_s, clicked_e = 0, 0
        clicked_is_live_cell = clicked_s > 0 and clicked_e > 0 and (clicked_s <= now_epoch < clicked_e)
        if (
            clicked_path
            and not clicked_is_live_cell
            and (not clicked_chid or clicked_chid == channel_id)
            and (not resolved or clicked_path != str(resolved.get("path") or ""))
        ):
            vod_title = unquote(params.get("title", "")) or str(plot_meta.get("t", "")) or get_info_label("ListItem.Title")
            vod_resolved = resolve_channel_play(
                channel_id, force_vod_path=clicked_path, explicit_seek=0, explicit_title=vod_title
            )
            if vod_resolved:
                if not vod_resolved.get("duration") and int(plot_meta.get("d") or 0) > 0:
                    vod_resolved["duration"] = int(plot_meta["d"])
                _launch_vod_detached(channel_id, vod_resolved, handle=handle)
                return

        pb_method = get_setting_int("Playback_Method", 0)
        if mode in ("live", "tv") and pb_method == 1:
            if IN_KODI and xbmcplugin and handle >= 0:
                xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
            play_continuous_playlist(channel_id)
            return
        if mode in ("live", "tv") and pb_method == 2 and resolved and not resolved.get("_error"):
            vod_resolved = resolve_channel_play(
                channel_id,
                force_vod_path=str(resolved.get("path") or ""),
                explicit_seek=0,
                explicit_title=str(resolved.get("title") or ""),
            )
            if vod_resolved:
                _launch_vod_detached(channel_id, vod_resolved, handle=handle)
                return
        if (not resolved or resolved.get("_error")) and plot_meta.get("f"):
            epg_path = str(plot_meta["f"])
            if not epg_path.lower().startswith(("videodb://", "musicdb://", "library://")):
                epg_start = int(plot_meta.get("s") or 0)
                epg_dur = max(1, int(plot_meta.get("d") or 1))
                epg_seek = (
                    compute_seek_offset(
                        {"start": epg_start, "duration": epg_dur},
                        now_ts=now_epoch,
                        tolerance_sec=get_setting_int("Seek_Tolerance", DEFAULT_SEEK_TOLERANCE),
                        threshold_pct=get_setting_int("Seek_Threshold", DEFAULT_SEEK_THRESHOLD),
                    )
                    if epg_start > 0
                    else 0
                )
                resolved = resolve_channel_play(
                    channel_id,
                    force_vod_path=epg_path,
                    explicit_seek=epg_seek,
                    explicit_title=str(plot_meta.get("t") or ""),
                )
                if resolved and epg_dur > 1:
                    resolved["duration"] = epg_dur
                    resolved.setdefault("programme", {})["start"] = epg_start
        if not resolved or resolved.get("_error"):
            ch_display = unquote(params.get("name", "") or "").strip() or channel_id
            err_raw = (resolved or {}).get("_error")
            err_msg = f"{ch_display}: {err_raw}" if err_raw else f"Nothing scheduled right now for {ch_display}."
            log(f"Channel playback unavailable ({channel_id}): {err_msg}", 1)
            notify("PseudoTV Live", err_msg)
            if IN_KODI and xbmcplugin and handle >= 0:
                xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
            return
        if IN_KODI and xbmcgui and xbmcplugin and handle >= 0:
            if channel_id:
                set_property(PROP_ACTIVE_CHANNEL, channel_id)
            else:
                clear_property(PROP_ACTIVE_CHANNEL)
            set_property(PROP_LIVE_SEEK_TARGET, str(max(0, int(resolved.get("seek_seconds") or 0))))
            set_property(PROP_LIVE_MODE, "live")
            set_property(PROP_LIVE_PROG_START, str(int((resolved.get("programme") or {}).get("start") or 0)))
            set_property(PROP_LIVE_DIRECT_CHAIN, "0")
            xbmcplugin.setResolvedUrl(handle, True, _build_kodi_listitem(resolved))
        return
