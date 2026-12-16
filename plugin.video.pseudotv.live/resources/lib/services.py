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
#
# -*- coding: utf-8 -*-
from typing     import Any, Optional, Callable
from variables  import *
from cqueue     import *
from cache      import Cache
from _services  import _Service
from overlay    import Background, Overlay, Replay
from rules      import RulesList
from tasks      import Tasks
from jsonrpc    import JSONRPC
from constants  import _getAvailMEM, _getSelfRSS # underscore-private: not in variables' star export
import gc, sys

SERVICE_HEALTH = {'advance_last': 0.0, 'advance_ms': None}  # /api/health metrics

def _idleRestart(service) -> bool:
    """Planned process restart for constrained devices.

    The post-build RSS floor and texture-rotation climber only reset when the
    Kodi PROCESS restarts — CPython arenas hold RSS (gc reclaims objects, not
    memory). pendingRestart is NOT this: it only recycles the in-process
    service loop so tasks pick up settings changes.

    Only USER activity blocks a restart (playback, busy dialog, settings open,
    library scan); queue/interrupt state does not, because RestartApp is a
    clean teardown (_stop persists the queues). Vitals + hold reasons log
    every tick (debug). No-op on boxes that never reach the RSS ceiling.

    Android: RestartApp quits without relaunching (a dark box), so the Android
    path notifies the user instead (house inform-only convention); desktop
    platforms keep RestartApp.
    """
    try:
        avail, rss = _getAvailMEM(), _getSelfRSS()
        LOG('_idleRestart vitals, rss=%d avail=%d postQue=%d jsonQue=%d logoQue=%d trailerQue=%d pyb=%d pyo=%d' % (
            rss, avail, len(getattr(service, 'postQue', ())), len(getattr(service, 'jsonQue', ())),
            len(getattr(service, 'logoQue', ())), len(getattr(service, 'trailerQue', ())),
            sys.getallocatedblocks(), len(gc.get_objects())), xbmc.LOGDEBUG)
        if service._isPlaying() or service.player.isPlaying():
            service.log('_idleRestart, held: playing', xbmc.LOGDEBUG); return False
        if service.suspend() or Globals.builtin.isBusyDialog() or Globals.builtin.isScanning():
            service.log('_idleRestart, held: settings/busy/scanning', xbmc.LOGDEBUG); return False
        if rss < RSS_PRESSURE_LIMIT: return False
        now  = time.time()
        last = float(Globals.settings.getCacheSetting('idleRestart', default=0) or 0)
        if now - last < IDLE_RESTART_COOLDOWN:
            service.log('_idleRestart, held: cooldown (%.0fm left)' % ((IDLE_RESTART_COOLDOWN - (now - last)) / 60), xbmc.LOGDEBUG)
            return False
        Globals.settings.setCacheSetting('idleRestart', now)
        if xbmc.getCondVisibility('System.Platform.Android'):
            # RestartApp on Android quits WITHOUT relaunching — a dark box,
            # worse than the memory pressure it tried to prevent. Inform
            # instead (house convention) and let the pressure guards quarantine
            # PTV's own work.
            service.log('_idleRestart, critical rss >= %dMB — Android cannot self-restart, notifying user' % (RSS_PRESSURE_LIMIT // (1024 * 1024)), xbmc.LOGWARNING)
            Globals.dialog.notificationDialog(LANGUAGE(33247), time=10)
        else:
            service.log('_idleRestart, idle with rss >= %dMB — restarting Kodi to reclaim memory' % (RSS_PRESSURE_LIMIT // (1024 * 1024)), xbmc.LOGINFO)
            Globals.builtin.executebuiltin('RestartApp')
        return True
    except Exception as e:
        service.log('_idleRestart, failed: %s' % (e), xbmc.LOGDEBUG)
        return False

def _libDirtyBump(force: bool, now: float, last: float, cooldown: float = 60.0) -> bool:
    """Debounce for library cache invalidation — OnUpdate storms during scans
    coalesce into one checksum bump per cooldown; scan-end/clean always bump."""
    return bool(force) or (now - last) >= cooldown

TRANSITION_HOLD = 2  # seconds of new media before the end-of-programme transition card drops

class Player(xbmc.Player):
    """
    Player Event Trigger Execution Pipeline:
    1. onPlayBackStarted
    2. onAVChange (if codec shifts/resolves during playback initialization)
    3. onAVStarted
    4. onPlayBackSeek / onPlayBackStopped / onPlayBackEnded
    """


    def __init__(self, monitor: 'Monitor', service: 'Service'):
        super(Player, self).__init__()
        self.pendingItem    = {}
        self.playingItem    = {}
        self.lastSubState   = False
        self.background     = None
        self.overlay        = None
        self._overlay_lock  = RLock()  # serializes overlay/background open/close (prevents logo stacking + dialog leaks); RLock allows nested calls (toggleBackground → toggleOverlay)
        self.replay         = None
        self.runActions     = None
        self.playingThread  = None
        self.playingStopped = Event()
        self._lastStopTime  = {}  # {chid: timestamp} — EOF loop detection cooldown
        self._lastPlayTime  = {}  # {chid: timestamp} — rapid channel-switch debounce
        self._pvrRetried    = set()  # {chid} — channels already retried this session (prevents infinite loop)
        self._pvrFailCount  = {}  # {chid: count} — consecutive PVR stream failures per channel
        self._lastStallPos  = -1     # last known playback position (seconds)
        self._lastStallTime = 0.0    # when _lastStallPos was last updated
        
        self.enableOverlay     = Globals.settings.getSettingBool('Overlay_Enable')
        self.infoOnChange      = Globals.settings.getSettingBool('Enable_OnInfo')
        self.disableTrakt      = Globals.settings.getSettingBool('Disable_Trakt')
        self.rollbackPlaycount = Globals.settings.getSettingBool('Rollback_Watched')
        self.saveDuration      = Globals.settings.getSettingBool('Store_Duration')
        self.minDuration       = Globals.settings.getSettingInt('Seek_Tolerance')
        self._newChannel       = False  # skip minDuration gate on first _after_ channel change
        self.maxProgress       = Globals.settings.getSettingInt('Seek_Threshold')
        self.sleepTime         = Globals.settings.getSettingInt('Idle_Timer')
        self.runWhilePlaying   = Globals.settings.getSettingBool('Run_While_Playing')
        self.replayPercentage  = Globals.settings.getSettingInt('Replay_Percentage')
        self.OnNextMode        = Globals.settings.getSettingInt('OnNext_Mode')
        self.onNextPosition    = Globals.settings.getSetting("OnNext_Position_XY")	
        self.playbackTimeout   = Globals.settings.getSettingInt('Playback_Timeout')
        
        self.monitor = monitor
        self.service = service
        self.pool    = service.pool
        self.jsonRPC = service.jsonRPC
        
        
    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG(f"{self.__class__.__name__}: {msg}", level)


    def onPlayBackStarted(self):
        self.pendingItem.update({'invoked': time.time(), 'pending': True, 'item': {}})
        self.log(f"onPlayBackStarted: pendingItem={self.pendingItem}")


    def onAVStarted(self):
        self.pendingItem.update({'invoked': -1, 'pending': False, 'playing': True, 'item': {}})
        self.log(f"onAVStarted: pendingItem={self.pendingItem}")
        self.pool.submit(self._onPlay,{})


    def onAVChange(self):
        self.log(f"onAVChange: playingItem={self.playingItem}")
        self.pool.submit(self._onCheckpoint,self.playingItem)
                   
                   
    def onPlayBackSeek(self, seek_time: Optional[float] = None, seek_offset: Optional[float] = None):
        self.playingItem.setdefault('seek',{}).update({'seek':seek_time, 'offset': seek_offset})
        self.log(f"onPlayBackSeek: seek={seek_time}, offset={seek_offset}")
    
    
    def onPlayBackError(self):
        self.pendingItem.update({'invoked': -1, 'pending': False, 'last': self.playingItem})
        self.log("onPlayBackError", xbmc.LOGERROR)
        self.pool.submit(self._onError,self.playingItem)
        
        
    def onPlayBackEnded(self):
        self.pendingItem.update({'invoked': -1, 'pending': False, 'item': {}, 'last': self.playingItem})
        self.log("onPlayBackEnded")
        # Dedicated thread, not the shared pool: _onChange carries the advance to
        # the next programme, and pool submit was observed landing 3 minutes late
        # at EOF (backlogged behind parser/logo/trailer work) - black screen until
        # a backlog slot freed up.
        Thread(target=self._advanceHealth, args=(self.playingItem,),
               name=f"{ADDON_ID}.advance", daemon=True).start()
        
        
    def _advanceHealth(self, playingItem: dict):
        """Advance dispatch timed for /api/health (advance latency visibility)."""
        started = time.time()
        try:    self._onChange(playingItem)
        finally:
            SERVICE_HEALTH['advance_last'] = started
            SERVICE_HEALTH['advance_ms']   = round((time.time() - started) * 1000, 1)
        
        
    def onPlayBackStopped(self):
        self.pendingItem.update({'invoked': -1, 'pending': False, 'playing': False, 'item': {}, 'last': {}})
        self.log("onPlayBackStopped")
        self.pool.submit(self._onStop,self.playingItem)


    def getplayingItem(self) -> dict:
        try: 
            playingItem = FileAccess._decodeString(self.getPlayerItem().getProperty('sysInfo')) or {}
            if f"@{Globals._slugify(ADDON_NAME)}" in playingItem.get('chid', ''):
                fitem = Globals._combineDicts(playingItem.get('fitem', {}), Globals._decodePlot(Globals.builtin.getInfoLabel('VideoPlayer.Plot')))
                nitem = Globals._combineDicts(playingItem.get('nitem', {}), Globals._decodePlot(Globals.builtin.getInfoLabel('VideoPlayer.NextPlot')))
                citem = Globals._combineDicts(fitem.get('citem', {}), next((item for item in getattr(self.service, 'curchannels', []) if item.get('id', -1) == playingItem.get('chid', 0)), {}))
                
            fitem['runtime']  = self.getPlayerTime()
            fitem['isfiller'] = Globals._isFiller(fitem)
            nitem['isfiller'] = Globals._isFiller(nitem)
            if nitem['isfiller'] and self.jsonRPC:
                # OnNext must show the next REAL programme - skip filler cells
                # (bumpers/ads/ratings/breaks) to its meta and air time.
                nitem = self.jsonRPC.getNextItem(citem, nitem) or nitem
                nitem['isfiller'] = Globals._isFiller(nitem)
                self.log('getplayingItem, OnNext skip fillers -> [%s] %s @ %s' % (
                    nitem.get('showlabel') or nitem.get('label', '?'), nitem.get('genre'), nitem.get('start')))
                
                playingItem['isPseudoTV'] = True
                playingItem['chfile']     = Globals.builtin.getInfoLabel('Player.Filename')
                playingItem['chfolder']   = Globals.builtin.getInfoLabel('Player.Folderpath')
                playingItem['chpath']     = Globals.builtin.getInfoLabel('Player.Filenameandpath')
                playingItem['callback']   = self.jsonRPC.getCallback(playingItem)
                playingItem.update({'fitem': fitem, 'nitem': nitem, 'citem': citem})
                Globals.properties.setProperty('lastPlayed.sysInfo', playingItem)
            return playingItem
        except Exception as e: 
            self.log(f"getplayingItem compilation failed: {str(e)}", xbmc.LOGERROR)
            return {}
            
            
    def getPlayerItem(self) -> xbmcgui.ListItem:
        try:
            if not self.isPlaying(): return xbmcgui.ListItem()
            return self.getPlayingItem()
        except Exception as e:
            self.log(f'getPlayerItem, failed: {e}', xbmc.LOGWARNING)
            self.monitor.waitForAbort(OSD_TIMER)
            return self.getPlayingItem() if self.isPlaying() else xbmcgui.ListItem()
        
        
    def getPlayerFile(self) -> str:
        return self.getPlayingFile() if self.isPlaying() else self.playingItem.get('fitem', {}).get('file')


    def getPlayerTime(self) -> int:
        return (self.getTimeLabel('Duration') or self.getTotalTime()) if self.isPlaying() else (self.playingItem.get('fitem', {}).get('runtime') or -1)
       
       
    def getPlayedTime(self) -> int:
        return (self.getTimeLabel('Time') or self.getTime()) if self.isPlaying() else -1
       
       
    def getRemainingTime(self) -> int:
        return (self.getPlayerTime() - self.getPlayedTime()) if self.isPlaying() else self.getTimeLabel('TimeRemaining')


    def getPlayerProgress(self) -> int:
        if self.isPlaying(): 
            try: return abs(int((self.getRemainingTime() / self.getPlayerTime()) * 100) - 100)
            except ZeroDivisionError: return 0
        return int(Globals.builtin.getInfoLabel('Player.Progress') or '-1')


    def getTimeLabel(self, prop: str = 'TimeRemaining') -> int:
        return Globals._timeString2Seconds(Globals.builtin.getInfoLabel(f"Player.{prop}(hh:mm:ss)")) if self.isPlaying() else -1


    def isPlayingFiller(self) -> bool:
        if self.isPlaying(): return Globals._isFiller({'genre': Globals.builtin.getInfoLabel('VideoPlayer.Genre(slash)').split(' / ')})
        return Globals._isFiller(self.playingItem.get('fitem', {}))
        
        
    def isNextFiller(self) -> bool:
        if self.isPlaying(): return Globals._isFiller({'genre': Globals.builtin.getInfoLabel('VideoPlayer.NextGenre(slash)').split(' / ')})
        return Globals._isFiller(self.playingItem.get('nitem', {}))


    def isPlaylist(self) -> bool:
        return bool(self.playingItem.get('isPlaylist', False))


    def isPseudoTV(self) -> bool:
        return bool(self.playingItem.get('isPseudoTV', False))


    def isPlayingPseudoTV(self) -> bool:
        return self.pendingItem.get('playing', False) and self.isPseudoTV() and self.isPlaying()


    def setSubtitles(self, state: Optional[bool] = None):
        if not Globals.builtin.hasSubtitle(): state = False
        elif state is None:           state = Globals.builtin.isSubtitle()
        self.showSubtitles(state)
  
  
    def _onCheckpoint(self, playingItem: Optional[dict] = None):
        self.log("_onCheckpoint, playingItem")
        if playingItem is None: playingItem = self.getplayingItem()
        if self.isPlayingPseudoTV() and not self.isPlayingFiller() and playingItem.get('isPlaylist', False):
            playingFile = self.getPlayerFile()
            # pendingItem['item'] is never populated (always {}), so the old
            # three-way comparison was always False. Verify against the actual
            # file from the playing item's fitem directly.
            fitem_file = playingItem.get('fitem', {}).get('file', '')
            if fitem_file and fitem_file == playingFile:
                    resume = { "file"    : playingFile,
                               "position": ceil(self.getPlayedTime()),
                               "total"   : self.getPlayerTime(),
                               "updated" : {'instance': Globals.properties.getFriendlyName(), 'time': Globals._getUTCstamp()} }
                    self.playingItem.setdefault('resume',{}).update(resume)
                    self.log(f"_onCheckpoint, {resume}")
                    for start, stop, action in (self.playingItem.get('_edl') or ()):
                        if action in (0, 3) and start <= resume['position'] < (stop - 2):
                            self.log(f"_onCheckpoint, EDL skip {start} -> {stop} (action={action})")
                            self.seekTime(stop)
                            break


    def _onPlaying(self):
        if self.enableOverlay:
            _remaining = floor(self.getRemainingTime())
            # Negative remaining = live/unknown-duration stream (Duration 0) — no
            # end to transition to, so leave overlay/background untouched.
            if 0 <= _remaining < (OSD_TIMER * 2):
                self.log(f"_onPlaying, _remaining {_remaining}")
                self.toggleOverlay(False)
                self.toggleBackground(True)
            elif _remaining >= (OSD_TIMER * 2):
                _played = ceil(self.getPlayedTime())
                # Hold the transition card until TRANSITION_HOLD seconds of the
                # new stream have rendered - mid-programme seeks away from the
                # end (large _played) still close it on this tick.
                if _played >= TRANSITION_HOLD:
                    self.toggleBackground(False)
                # Track position for stall detection (SMB disconnect mid-play)
                if _played != self._lastStallPos:
                    self._lastStallPos = _played
                    self._lastStallTime = time.time()
                # On new channel change, show overlay immediately — don't wait
                # for minDuration gate (Seek_Tolerance can be 60s+, during which
                # the channel bug is invisible to the user).
                if _played > self.minDuration or self._newChannel:
                    self._newChannel = False
                    if self.overlay is None:
                        self.log(f"_onPlaying, _played {_played}")
                        self.toggleOverlay(True)
                    else:
                        self.toggleOnNext(True)
                else: self.toggleOverlay(False)
                
                
    def _onPlay(self, playingItem: Optional[dict] = None):
        if playingItem is None: playingItem = {}
        self.log("_onPlay")
        if not playingItem:
            playingItem = self.getplayingItem()
        self.toggleInfo(False)
        self.toggleOverlay(False)
        # Transition card: keep it across the stream-open gap. The ticker drops
        # it TRANSITION_HOLD seconds into the new stream; this timer is the
        # close for paths that never restart the ticker (debounce/cooldown) and
        # runs before any early return below. Fires harmlessly if already closed.
        timerit(self.toggleBackground)(TRANSITION_HOLD, False)
        self.lastSubState = Globals.builtin.isSubtitle()
        
        if playingItem.get('isPseudoTV'):
            oldInfo = self.playingItem
            newChan = oldInfo.get('chid', 'unknown') != playingItem.get('chid','unavailable')
            if newChan:
                # Publish the new channel before any early return below. The
                # overlay ticker rebuilds from player.playingItem; the cooldown
                # and debounce returns used to skip this assignment, leaving the
                # previous channel's bug on screen for the whole zap.
                self.playingItem = playingItem
                # EOF loop detection: if the same channel was stopped < 10s ago,
                # PVR is likely relaunching after an early EOF. Skip heavy rules
                # processing to avoid constant overlay create/destroy cycles.
                chid = playingItem.get('chid', '')
                lastStop = self._lastStopTime.get(chid, 0)
                if lastStop and (time.time() - lastStop) < 10:
                    # Allow PVR stream failure retries (stopped < 2s ago)
                    if (time.time() - lastStop) < 2:
                        self.log(f"_onPlay, PVR retry for {chid}")
                    else:
                        self.log(f"_onPlay, EOF loop cooldown — skipping rules for {chid}")
                        self._newChannel = False
                        return
                # Rapid channel-switch debounce: if any channel started < 3s ago,
                # skip heavy rules/overlay to avoid player state conflicts from
                # rapid user channel surfing.
                now = time.time()
                # snapshot values to avoid RuntimeError during concurrent insert
                lastPlay = max(list(self._lastPlayTime.values()) or [0])
                if lastPlay and (now - lastPlay) < 3:
                    self.log(f"_onPlay, rapid switch debounce - skipping rules (last play {now - lastPlay:.1f}s ago)")
                    self._newChannel = False
                    self._lastPlayTime[chid] = now
                    return
                self._lastPlayTime[chid] = now
                self._newChannel = True
                self.runActions  = RulesList([playingItem.get('citem', {})]).runActions
                self.playingItem = self._runActions(RULES_ACTION_PLAYER_START, playingItem.get('citem', {}), playingItem, inherited=self)
                Globals.properties.setTrakt(self.disableTrakt)
                self.setSubtitles(self.lastSubState)
                self.toggleReplay(bool(self.replayPercentage))
            else:
                self.playingItem = playingItem
                if playingItem.get('radio', False): 
                    Globals.builtin.executebuiltin('Action(back)')
                    Globals.builtin.executewindow('ReplaceWindow(visualisation)')
                elif playingItem.get('isPlaylist', False): 
                    Globals.builtin.executewindow('ReplaceWindow(fullscreenvideo)')
            self.toggleInfo(self.infoOnChange)   
            
            if self.jsonRPC:
                self.jsonRPC.quePlaycount(oldInfo.get('fitem', {}), self.rollbackPlaycount)
                self.jsonRPC._setRuntime(playingItem.get('fitem', {}), playingItem.get('fitem', {}).get('runtime'), self.saveDuration)
                if not self.playingItem.get('callback'):
                    self.playingItem['callback'] = self.jsonRPC.getCallback(self.playingItem)
                    Globals.properties.setProperty('lastPlayed.sysInfo', self.playingItem)
            
            # The _onPlaying timer loop self-terminates when playback pauses between
            # content changes (isPlaying() goes False), so restart it whenever a
            # PseudoTV item is playing and no loop is alive — not just on channel
            # changes. Otherwise onnext/overlay/background tracking stops after the
            # first content of a channel.
            if self.playingThread is None or not self.playingThread.is_alive():
                self.playingStopped.clear()
                self.playingThread = Thread(target=self.monitor._onPlay, name=f"{ADDON_ID}.playingLoop", daemon=True)
                self.playingThread.start()
                    
                    
    def _onChange(self, playingItem: Optional[dict] = None):
        self.log("_onChange")
        if playingItem is None: playingItem = {}
        self.toggleOverlay(False)
        # Card must survive the gap into the new media (_onPlay's timer closes
        # it ~2s after AV starts). Safety: close anyway if no stream appears.
        timerit(self.toggleBackground)(float(TRANSITION_HOLD + OSD_TIMER * 2), False)
        if playingItem:
            if not playingItem.get('isPlaylist', False):
                # The item's pvr:// callback is instant and targets the same
                # channel; prefer it. The channelid RPC path costs cold-cache
                # round-trips (three JSON-RPC calls, 90s+ each while Kodi's RPC
                # worker is saturated at a programme boundary) and Player.Open
                # with channelid is rejected as "Invalid params" on Kodi 23 -
                # the advance sat on black screen until the fallback fired.
                callback = playingItem.get('callback')
                if callback:
                    # direct xbmc.executebuiltin: Globals.builtin.executebuiltin
                    # acquires the shared Builtin lock with a 3s timeout and
                    # silently RETURNS when contended - at a busy programme
                    # boundary that skipped the advance entirely (observed: EOF
                    # with no PlayMedia at all). The advance must not be
                    # skippable; call the Kodi API straight from this thread.
                    self.log(f"_onChange, PlayMedia({callback})")
                    xbmc.executebuiltin(f"PlayMedia({callback})")
                elif not (self.jsonRPC and self.jsonRPC.playChannel(playingItem)):
                    self.log('_onChange, no callback and playChannel failed', xbmc.LOGWARNING)
            self._runActions(RULES_ACTION_PLAYER_CHANGE, playingItem.get('citem', {}), playingItem, inherited=self)
        else:
            self.toggleBackground(False)
        
        
    def _onError(self, playingItem: Optional[dict] = None):
        self.log("_onError", xbmc.LOGERROR)
        if playingItem is None: playingItem = {}
        # Always act on playback errors — gating on Debug_Enable means a real
        # stream failure with debug off is a silent no-op (no stop, no recovery).
        if self.isPseudoTV():
            Globals.dialog.notificationDialog(LANGUAGE(32000))
            self.onPlayBackStopped()
           
           
    def _onStop(self, playingItem: Optional[dict] = None):
        self.log("_onStop")
        if playingItem is None: playingItem = {}
        self.toggleInfo(False)
        self.toggleOverlay(False)
        self.toggleBackground(False)
        
        # Track stop time per channel for EOF loop detection.
        chid = playingItem.get('chid', '')
        if chid:
            self._lastStopTime[chid] = time.time()
            # PVR stream failure retry: if the same channel was started < 2s ago,
            # Kodi failed to open the PVR stream. Retry after a short delay.
            # Track consecutive failures — if the same stream keeps failing,
            # trigger a PVR refresh to reset the stream state.
            lastPlay = self._lastPlayTime.get(chid, 0)
            if lastPlay and (time.time() - lastPlay) < 2:
                self._pvrFailCount[chid] = self._pvrFailCount.get(chid, 0) + 1
                fail_count = self._pvrFailCount[chid]
                self.log(f"_onStop, PVR stream failure #{fail_count} for {chid}")
                if fail_count < 3 and chid not in self._pvrRetried:
                    self.log(f"_onStop, retrying {chid} in 2s")
                    self._pvrRetried.add(chid)
                    # callback-first, same rationale as _onChange (direct call:
                    # the Builtin lock can silently skip a contended builtin)
                    callback = playingItem.get('callback')
                    if callback: timerit(xbmc.executebuiltin)(2.0, f"PlayMedia({callback})")
                    else:        timerit(self.service.jsonRPC.playChannel)(2.0, playingItem)
                elif fail_count >= 3:
                    self.log(f"_onStop, {chid} failed {fail_count} times — triggering PVR refresh")
                    self._pvrFailCount[chid] = 0
                    self._pvrRetried.discard(chid)
                    if hasattr(self.service, '_que') and hasattr(self.service, 'tasks'):
                        self.service._que(self.service.tasks.chkPVRRefresh, 1, 0)
        
        if playingItem:
            Globals.properties.setTrakt(False)
            if playingItem.get('isPlaylist', False): xbmc.PlayList(xbmc.PLAYLIST_VIDEO).clear()
            if self.jsonRPC: self.jsonRPC.quePlaycount(playingItem.get('fitem', {}), self.rollbackPlaycount)
            self._runActions(RULES_ACTION_PLAYER_STOP, playingItem.get('citem', {}), playingItem, inherited=self)
            self.playingItem = {}
        self.playingStopped.set()
            
            
    def _runActions(self, action: str, citem: Optional[dict] = None, parameter: Any = None, inherited: Any = None) -> Any:
        if citem is None: citem = {}
        if self.runActions: return self.runActions(action, citem, parameter, inherited)
        return parameter


    def _onSleep(self):
        self.log('_onSleep')
        xbmc.playSFX(NOTE_WAV)
        dia = Globals.dialog.progressDialog(message=LANGUAGE(30078))
        inc = int(100 / 15)
        cnx = False
        
        for sec in range(1, 16):
            if self.monitor.abortRequested() or self.service._shutdown(1.0) or dia is None:
                cnx = True
                break
            msg = f"{LANGUAGE(32039)}\n{LANGUAGE(32040).format(seconds=15 - sec)}"
            dia = Globals.dialog.progressDialog((inc * sec), dia, msg)
        if dia: Globals.dialog.progressDialog(100, dia)
        return not cnx


    def toggleBackground(self, state: bool = False):
        self.log(f"toggleBackground, state = {state}")
        # Serialize open/close: two threads entering toggleBackground(True)
        # concurrently both see `background is None`, both construct and .show()
        # a dialog — the loser's instance is overwritten and never closable.
        with self._overlay_lock:
            try:
                if state and self.background is None:
                    if self.overlay: self.toggleOverlay(False)
                    self.background = Background(BACKGROUND_XML, ADDON_PATH, "default", service=self.service)
                    self.background.show()
                elif not state:
                    if hasattr(self.background, '_expand'): self.background._expand() # method is _expand; _expandVideo never existed
                    if hasattr(self.background, 'close'): self.background.close()
                    self.background = None
            except Exception as e: self.log(f"toggleBackground, failed: {e}", xbmc.LOGERROR)


    def toggleOverlay(self, state: bool = False):
        self.log(f"toggleOverlay, state = {state}")
        # Serialize open/close: rapid channel switches call toggleOverlay from
        # different threads, so a new Overlay can be created while the previous
        # one is still tearing down — its channel-bug control on the Fullscreen
        # Video window (12005) isn't removed yet and logos stack. The lock makes
        # a close fully complete (controls removed) before the next open.
        with self._overlay_lock:
            try:
                if state and self.overlay is None:
                    self.overlay = Overlay(OVERLAY_XML, ADDON_PATH, "default", "1080i", service=self.service)
                    self.overlay.onInit()
                elif not state:
                    if hasattr(self.overlay, 'close'): self.overlay.onClose()
                    self.overlay = None
            except Exception as e: self.log(f"toggleOverlay, failed: {e}", xbmc.LOGERROR)


    def toggleOnNext(self, state: bool = False):
        self.log(f"toggleOnNext, state = {state}")
        if self.overlay is None: return
        try:
            cur_fitem = self.playingItem.get('fitem', {})
            cur_citem = self.playingItem.get('citem', {})
            # Refresh on channel-id change even when the file check can't fire:
            # PVR items with an empty/equal file left a previous channel's bug
            # on screen after a zap.
            if (cur_fitem.get('file') and cur_fitem.get('file') != self.overlay.fitem.get('file')) \
                    or (cur_citem.get('id') and self.overlay.citem.get('id') != cur_citem.get('id')):
                self.overlay.update(self.playingItem)
            total_time = self.getPlayerTime()
            threshold = max(60, min(total_time * 0.15, 600))
            _remaining = floor(self.getRemainingTime())
            if threshold >= _remaining >= max(20, threshold // 3):
                self.log(f"toggleOnNext, remaining {_remaining:.0f}s, threshold {threshold:.0f}s")
                self.overlay.showOnNext()
        except AttributeError as e:
            # overlay was set to None by a concurrent toggleOverlay(False)
            self.log(f"toggleOnNext, overlay unavailable: {e}", xbmc.LOGDEBUG)


    def toggleReplay(self, state: bool = False):
        self.log(f"toggleReplay, state = {state}")
        # show_dialog()/doModal() block until the dialog closes, so the reference
        # is reset in finally - otherwise self.replay stays set and the next
        # channel change (state=True) skips the prompt forever.
        if state and self.replay is None:
            self.replay = Replay(REPLAY_XML, ADDON_PATH, "default", "1080i", service=self.service)
            try:
                if   hasattr(self.replay, 'show_dialog'): self.replay.show_dialog()
                elif hasattr(self.replay, 'doModal'):     self.replay.doModal()
            finally:
                self.replay = None
        elif not state:
            if   hasattr(self.replay, 'onClose'): self.replay.onClose()
            elif hasattr(self.replay, 'close'):   self.replay.close()
            self.replay = None


    @debounceit(OSD_TIMER)
    def toggleInfo(self, state: bool = False):
        self.log(f"toggleInfo, state = {state}")
        if state and not Globals.builtin.getInfoBool('Window.IsVisible(fullscreeninfo)'):
            Globals.builtin.executewindow('ActivateWindow(fullscreeninfo)')
            timerit(self.toggleInfo)(float(OSD_TIMER), False)
        elif not state:
            if Globals.builtin.getInfoBool('Window.IsVisible(fullscreeninfo)'):
                Globals.builtin.executebuiltin('Action(back)')
            Globals.builtin.executebuiltin('Globals.dialog.Close(fullscreeninfo)')
           
           
class Monitor(xbmc.Monitor):
    def __init__(self, service: 'Service'):
        super(Monitor, self).__init__()
        self.idleTime   = 0
        self.isIdle     = False
        self.isPlaying  = False
        self.service    = service
        self.pool       = service.pool
        self.jsonRPC    = service.jsonRPC
        self.player     = Player(monitor=self, service=service)
        self._play_lock = Lock()  # serializes _onPlay loops across content changes
        LOG(f"Monitor: Player created = {self.player is not None}")
        
        
    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG(f"{self.__class__.__name__}: {msg}", level)


    def _onPlay(self):
        self.log("_onPlay, started")
        # Serialize the timer loop: if a previous loop is still winding down (its
        # overlay/background close hasn't completed), block here until it fully
        # exits before starting again — otherwise the new loop opens the overlay
        # while the previous one is still closing.
        with self._play_lock:
            while not self.abortRequested() and not self.player.playingStopped.is_set():
                if not self.player.isPlayingPseudoTV(): break
                if self.waitForAbort(0.25): break
                self.log("_onPlay, loop")
                self.player._onPlaying()
            self.log("_onPlay, stopped")

    def _onIdle(self):
        #chkidle
        self.idleTime = Globals.builtin.getIdle()
        self.isIdle   = self.idleTime > OSD_TIMER
        self.log(f"__onIdle, isIdle = {self.isIdle}")
        #chkerror — arm timeout even when AV never started (playing=False).
        # Previously gated on isPlayingPseudoTV() which requires playing=True,
        # so a stream that never reached AV would never trip the timeout.
        if (self.player.pendingItem.get('invoked', -1) > 0
                and not Globals.builtin.isBusyDialog()
                and (time.time() - self.player.pendingItem.get('invoked', -1)) > self.player.playbackTimeout):
            self.player.onPlayBackError()
        #chkstall — detect playback position stuck (SMB disconnect mid-play).
        # If position hasn't advanced in 30s while playing, the stream is dead.
        # _lastStallPos is bookkeeping maintained by the _onPlaying loop, which
        # can starve 90s+ behind a hung executeJSONRPC — confirm against the
        # live player before firing, else a healthy stream gets a false error
        # and _onError clears playingItem, breaking the programme-end advance.
        if (self.player.isPlaying() and self.player._lastStallTime > 0
                and (time.time() - self.player._lastStallTime) > 30
                and self.player._lastStallPos >= 0):
            current = self.player.getPlayedTime()
            if current != self.player._lastStallPos:
                self.log(f"_onIdle, stall bookkeeping frozen at {self.player._lastStallPos}s but player at {current}s — resync", xbmc.LOGDEBUG)
                self.player._lastStallPos   = current
                self.player._lastStallTime  = time.time()
            else:
                self.log(f"_onIdle, stall detected: position stuck at {self.player._lastStallPos}s for 30s+ — triggering error", xbmc.LOGWARNING)
                self.player._lastStallTime = time.time()  # reset to avoid repeated triggers
                self.player.onPlayBackError()
        if self.player.isPlayingPseudoTV():
            #chksleep
            if self.player.sleepTime > 0 and (self.idleTime > (self.player.sleepTime * MIN_EPG_DURATION)):
                    if self.player._onSleep(): self.player.stop()
            #chkresume
            self.player.onAVChange()


    def onNotification(self, sender: str, method: str, data: str):
        self.log(f"onNotification received -> Sender: {sender} | Method: {method} | Data: {data}")
        if 'pvr' in sender.lower() or 'PVR' in method:
            self._logEvents(method, data)
        elif 'VideoLibrary' in method:
            self._onLibraryEvent(method)
        elif sender == ADDON_ID and ADDON_NAME in method:
            self._onDataChanged(data)


    def _onLibraryEvent(self, method: str):
        """Rotate the library cache checksum (jsonrpc._libraryChecksum) so the
        next build re-queries the library once instead of waiting out a TTL."""
        try:
            force = ('OnScanFinished' in method) or ('OnCleanFinished' in method)
            now   = time.time()
            last  = float(Globals.settings.getCacheSetting('libDirty', default=0) or 0)
            if _libDirtyBump(force, now, last):
                Globals.settings.setCacheSetting('libDirty', int(now))
                self.log(f"_onLibraryEvent, {method} -> libDirty bumped")
        except Exception as e:
            self.log(f"_onLibraryEvent, error: {e}", xbmc.LOGDEBUG)


    def _onDataChanged(self, data):
        """Handle data-changed notification from PseudoTV instances.
        
        Kodi's NotifyAll wraps data in a list: "data":[data].
        So `data` may be a list containing the dict.
        
        On single-machine (no enabled multiroom servers), always trigger
        refresh — any data change on this instance affects local PVR.
        On multiroom, only refresh for enabled servers (not strangers).
        """
        try:
            info = FileAccess.loadJSON(data) if data else {}
            if isinstance(info, list):
                info = info[0] if info else {}
            remote_name = info.get('friendly_name', '')
            if remote_name:
                import sys
                Globals = sys.modules['variables'].Globals
                from multiroom import Multiroom
                enabled = Multiroom(service=self.service).getEnabled()
                if not enabled or (isinstance(enabled, list) and any(isinstance(s, dict) and s.get('name') == remote_name for s in enabled)):
                    self.log(f"_onDataChanged, {remote_name} saved {info.get('type','')} -> chkPVRRefresh")
                    Globals.properties.setPropTimer('chkPVRRefresh')
                else:
                    self.log(f"_onDataChanged, {remote_name} not in enabled servers, skipping")
        except Exception as e:
            self.log(f"_onDataChanged, error: {e}", xbmc.LOGDEBUG)


    def _logEvents(self, method: str, data: str):
        """Track PVR-related notification events and store in status dict.
        
        Matches Kodi's PVR announcement method names to event types:
          OnChannelUpdate / OnChannelGroupUpdate / OnEpgUpdate / OnRecordingUpdate /
          OnTimerUpdate / OnProviderUpdate / OnScanStarted / OnScanFinished /
          ConnectionStateChange

        Triggers chkPVRSync on relevant events to keep PVR state current.
        """
        self.log(f'_logEvents, {method}, {data}')
        try:              info = FileAccess.loadJSON(data) if data else {}
        except Exception: info = {}
        # Determine if this is an actionable event that affects PseudoTV state
        is_actionable = any(k in method for k in ('Channel', 'Epg', 'Scanner', 'Scan'))
        if is_actionable:
            self.log(f"_logEvents, channel {info.get('channeltype', 'tv')} update received" if 'Channel' in method else
                      "_logEvents, EPG update received" if 'Epg' in method else
                     f"_logEvents, scanner event: {method}")
            Globals.properties.setLogDirty()
        try:
            now = time.time()
            status = Globals.settings.instances.updatePVRStatus(Globals.properties.getRemoteHost(),Globals.properties.getFriendlyName())
            status['notifications'].update({'last_event':method, 'last_time':now})
            status['notifications']['events'].append({'method': method, 'data': info, 'time': now})
            # Keep only last 50 events
            if len(status['notifications']['events']) > 50:
                status['notifications']['events'] = status['notifications']['events'][-50:]
            # Update per-event-type tracking
            pvr_events = status.get('pvr_events', {})
            event_map = {'Channel': 'channel_update', 'ChannelGroup': 'group_update',
                         'Epg': 'epg_update', 'Recording': 'recording_update',
                         'Timer': 'timer_update', 'Provider': 'provider_update',
                         'ScanStart': 'scan_start', 'ScanStop': 'scan_stop',
                         'Connection': 'connection'}
            for key, event_type in event_map.items():
                if key in method and event_type in pvr_events:
                    pvr_events[event_type]['last_time'] = now
                    pvr_events[event_type]['count'] = pvr_events[event_type].get('count', 0) + 1
            # Only trigger refresh for actionable events (Channel/Epg/Scanner/Scan)
            # Skip when PVR is reloading (togglePVRBackend in progress) — would create a loop.
            if is_actionable and not Globals.properties.isPVRReloading():
                Globals.properties.setPropTimer('chkPVRRefresh')
        except Exception as e:
            self.log('onPVRNotification, failed: %s' % e, xbmc.LOGDEBUG)


    @debounceit(SERVICE_INTERVAL)
    def onSettingsChanged(self):
        self.log('onSettingsChanged; queuing settings synchronization...')
        if self.service.pendingShutdown: return  # Don't process during shutdown
        # Drop the getSetting read cache so changed settings take effect immediately.
        import sys
        try:
            sys.modules['constants']._SETTINGS_CACHE.clear()
        except Exception as e: self.log(f"onSettingsChanged, cache clear failed: {e}", xbmc.LOGDEBUG)
        self.service._que(self._updatePlayerSettings,1)
        self.service._que(self._updateServiceSettings,1)
            
            
    def _updateServiceSettings(self):
        self.log('_updateServiceSettings')
        if hasattr(self.service, 'tasks'):
            self.service.curchannels = self.service.tasks.getChannels()
            self.service.cursettings = self.service.tasks.chkSettingsChange(self.service.cursettings)
       
       
    def _updatePlayerSettings(self):
        self.log('_updatePlayerSettings')
        self.player.enableOverlay      = Globals.settings.getSettingBool('Overlay_Enable')
        self.player.infoOnChange       = Globals.settings.getSettingBool('Enable_OnInfo')
        self.player.disableTrakt       = Globals.settings.getSettingBool('Disable_Trakt')
        self.player.rollbackPlaycount  = Globals.settings.getSettingBool('Rollback_Watched')
        self.player.saveDuration       = Globals.settings.getSettingBool('Store_Duration')
        self.player.minDuration        = Globals.settings.getSettingInt('Seek_Tolerance')
        self.player.maxProgress        = Globals.settings.getSettingInt('Seek_Threshold')
        self.player.sleepTime          = Globals.settings.getSettingInt('Idle_Timer')
        self.player.runWhilePlaying    = Globals.settings.getSettingBool('Run_While_Playing')
        self.player.replayPercentage   = Globals.settings.getSettingInt('Replay_Percentage')
        self.player.OnNextMode         = Globals.settings.getSettingInt('OnNext_Mode')
        self.player.onNextPosition     = Globals.settings.getSetting("OnNext_Position_XY")

class Service(object):
    pendingShutdown  = False
    pendingRestart   = False
    pendingInterrupt = False
    pendingSuspend   = False
    
    def __init__(self):
        self.log("Initializing core system service layers...")
        self.isClient    = Globals.settings.getSettingBool('Enable_Client')
        self.jsonQue     = set(Globals.settings.getCacheSetting('jsonQue', default=[]))
        self.postQue     = set(Globals.settings.getCacheSetting('postQue', default=[]))
        self.logoQue     = set(Globals.settings.getCacheSetting('logoQue', default=[]))
        self.trailerQue  = set(Globals.settings.getCacheSetting('trailerQue', default=[]))
        self.imageCache  = OrderedDict(Globals.settings.getCacheSetting('imageCache', default={}))
        
        self.pool        = ExecutorPool()
        self.cache       = Cache(mem_cache=True)
        self.jsonRPC     = JSONRPC(service=self)
        self.monitor     = Monitor(service=self)
        self.player      = self.monitor.player
        self.tasks       = Tasks(service=self)
        self.queue       = CustomQueue(service=self)
        
        self.curchannels = self.tasks.getChannels()
        # "Clean Start" (Utilities._runCleanup full=True) saved the pre-clean
        # settings so they can be restored after settings.xml is regenerated.
        # This MUST happen once at boot — doing it inside chkSettingsChange would
        # restore the OLD value over a user's first manual edit (e.g. toggling
        # Enable_Autotune), because that very edit triggers onSettingsChanged.
        try:
            _cleanup = Globals.settings.getCacheSetting('Utilities._runCleanup', default={})
            if Globals.settings.restoreSettings(_cleanup):
                Globals.settings.setCacheSetting('Utilities._runCleanup', None)
        except Exception as e:
            self.log('restore clean-start settings failed: %s' % e, xbmc.LOGWARNING)
        self.cursettings = Globals.settings.getCurrentSettings()


    # No __del__: the run loop exits via _stop() which calls self._save() BEFORE
    # cache.shutdown() — a GC-time save would run after the DB is closed anyway.

    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG(f"{self.__class__.__name__}: {msg}", level)


    def _que(self, func: Callable, priority: int = 3, delay: float = 0, timer: float = 0, *args: Any, dedup_keys: Optional[set] = None, **kwargs: Any):
        self.queue.push((func, args, kwargs), priority, delay, timer, dedup_keys=dedup_keys)


    def _isPlaying(self) -> bool: #assert isPseudoTV Playing/User allows background tasks while playing.
        return bool(self.player.isPlaying() and not getattr(self.player, 'runWhilePlaying', False))    


    def hasQueued(self) -> bool:
        """True if any background queue still has consumable items."""
        return any((self.postQue, self.jsonQue, self.logoQue, self.trailerQue))

    def _cappedAdd(self, queue: set, item: Any) -> bool:
        """Add to a queue set with MAX_QUEUE_SIZE cap. Returns True if added."""
        if len(queue) >= MAX_QUEUE_SIZE:
            self.log(f"_cappedAdd, queue full ({len(queue)}), dropping {type(item).__name__}", xbmc.LOGWARNING)
            return False
        queue.add(item)
        return True
        
        
    def _save(self) -> bool:
        try:
            Globals.settings.setCacheSetting('jsonQue'   , list(self.jsonQue))
            Globals.settings.setCacheSetting('postQue'   , list(self.postQue))
            Globals.settings.setCacheSetting('logoQue'   , list(self.logoQue))
            Globals.settings.setCacheSetting('trailerQue', list(self.trailerQue))
            Globals.settings.setCacheSetting('imageCache', dict(self.imageCache))
        except Exception as e: self.log(f"_save, failed! {str(e)}", xbmc.LOGERROR)
        return True


    def _shutdown(self, wait: Optional[float] = None) -> bool:
        if wait is None: wait = SERVICE_INTERVAL
        pending_restart = Globals.properties.isPendingRestart()
        pending_state   = pending_restart or Globals.properties.isPendingShutdown() or self.monitor.waitForAbort(wait)
        if self.pendingShutdown != pending_state:
            self.pendingRestart  = pending_restart
            self.pendingShutdown = pending_state
            self.log(f"_shutdown: state={pending_state}, restart={pending_restart}, lock_delay={wait}")
        return self.pendingShutdown


    def interrupt(self) -> bool:
        pending_state = any((self.pendingRestart, self.pendingShutdown, Globals.properties.isInterruptActivity(), Globals.builtin.isScanning(), self._isPlaying()))
        if self.pendingInterrupt != pending_state:
            self.pendingInterrupt = Globals.properties.setPendingInterrupt(pending_state)
            self.log(f"interrupt boundary changed: active={self.pendingInterrupt}")
        return self.pendingInterrupt


    def suspend(self) -> bool:
        pending_state = any((Globals.properties.isSuspendActivity(), Globals.builtin.isSettingsOpened()))
        if pending_state != self.pendingSuspend:
            self.pendingSuspend = Globals.properties.setPendingSuspend(pending_state)
            self.log(f"suspend boundary changed: active={self.pendingSuspend}")
        return self.pendingSuspend
        
        
    def sleep(self, wait: float = CPU_CYCLE) -> bool:
        while not self.monitor.abortRequested():
            if   self.interrupt() or self._shutdown(wait):     break
        return True
        
        
    def _wait(self, delay=10, timeout=120):
        """Block until PVR has loaded channels or timeout reached.
        
        Shows timed notification dialogs during wait to inform user of progress.
        """
        self._que(self.tasks._client, 1)
        if not Globals.settings.hasAddon(PVR_CLIENT_ID, enable=True, notify=False):
            self.log("_wait, PVR client not installed/enabled, skipping")
            return

        notifications = {0:  f"{LANGUAGE(32054)}...", # 32054: Initializing
                         30: f"{LANGUAGE(30240)}",    # 30240: Waiting for PVR to load channels
                         60: f"{LANGUAGE(30241)}",    # 30241: Connecting to PVR backend
                         90: f"{LANGUAGE(30242)}"}    # 30242: Waiting for channel data
        last_notified = -1
        start_time = time.time()
        self.log("_wait, waiting for PVR to load channels...")
        while not self.monitor.abortRequested():
            elapsed = time.time() - start_time
            if elapsed > timeout:
                Globals.dialog.notificationDialog(f"{LANGUAGE(30243)}, {LANGUAGE(30244).lower()}", time=10) # 30243: PVR has no channels loaded, 30244: retrying channel detection
                self.log("_wait, timeout reached, PVR has no channels loaded — triggering chkPVRRefresh", xbmc.LOGWARNING)
                self._que(self.tasks.chkPVRRefresh, 2, 0, 0)
                break
            if Globals.builtin.getInfoBool('Pvr.HasTVChannels') or Globals.builtin.getInfoBool('Pvr.HasRadioChannels'):
                Globals.dialog.notificationDialog(f"{LANGUAGE(30245)}", time=10) # 30245: PVR loaded successfully
                self.log("_wait, PVR has channels, proceeding")
                break
            # Show next timed notification
            for t in sorted(notifications.keys()):
                if elapsed >= t and t > last_notified:
                    Globals.dialog.notificationDialog(notifications[t], time=10)
                    last_notified = t
            self.log("_wait, PVR not ready, waiting...", xbmc.LOGDEBUG)
            if self.monitor.waitForAbort(delay): break


    def _idle(self):
        self.monitor._onIdle()


    def _tasks(self):
        # Run chkQueTimer on the service loop (not the build queue) so periodic
        # housekeeping can't be starved by long buildChannels tasks.
        now = time.time()
        if now - getattr(self, '_lastTaskRun', 0) >= TASK_INTERVAL:
            self._lastTaskRun = now
            self.tasks.chkQueTimer()
            _idleRestart(self)


    def _start(self) -> bool:
        # Clear stale HTTP lifecycle locks from the previous service instance:
        # HTTP.run() sets them via raw setRunning (never trash-registered), and
        # window properties survive an addon disable/enable - a leftover
        # HTTP.start.Running=True makes run() silently skip binding the server
        # for the rest of the session (port 50001 never came back up).
        Globals.properties.clrEXTProperty(f'{ADDON_ID}.HTTP.start.Running')
        Globals.properties.clrEXTProperty(f'{ADDON_ID}.HTTP.run.Running')
        Globals.properties.clrEXTProperty(f'{ADDON_ID}.HTTP.pendingRestart')
        # Heal-before-serve: autotune disabled while the live keys were empty
        # (stale GC-write wipe / an unmigrated disable) — copy the recovery
        # snapshots into the user key BEFORE the HTTP render and PVR load see it,
        # otherwise the M3U/XMLTV stay at 0 channels for the whole session.
        from channels import migrateAutotuneToUser
        migrateAutotuneToUser(restart=False)
        self._que(self.tasks.chkHTTP, 1) # Start HTTP server immediately — no PVR dependency
        if not self.isClient: self._que(self.tasks._host, 1)
        self._wait() # Wait for PVR Backend to initialize.
        self._que(self.tasks.chkPVRRefresh, 2) # After PVR loaded — stale guard needs Pvr.HasTVChannels=True.
        if self.player.isPlayingPseudoTV(): self.player.onAVStarted()
        self._tasks()
        self.log("_start, service started")
        while not self.monitor.abortRequested():
            if    self._shutdown(): break
            else: self._idle()
            self._tasks()
        return self._stop(self.pendingRestart)


    def _stop(self, pendingRestart: bool = False) -> bool:
        Globals.dialog.notificationWait(LANGUAGE({False:32141,True:32124}[pendingRestart]), usethread=True)
        if self.player.isPlayingPseudoTV(): self.player.onPlayBackStopped()
        with Globals.properties.interruptActivity():
            for thread in threading.enumerate():
                if thread.name != "MainThread" and thread.is_alive():
                    if thread.name.startswith(f"{ADDON_ID}"):
                        self.log(f"_stop, Terminating Thread: {thread.name}")
                        if hasattr(thread, 'cancel'): thread.cancel()
                        try:  thread.join(timeout=0.5)
                        except Exception as e: self.log('_stop thread join failed: %s' % e, xbmc.LOGDEBUG)
        if self._save():
            self.pool.shutdown(wait=False, cancel=True)
            self.cache.shutdown()
            # Flush pending durable duration writes (buffered in the write batch)
            # before the DB goes away - parsed durations are expensive to re-earn.
            try:
                from cache import getDurationCache
                getDurationCache()._shutdown()
            except Exception as e: self.log('_stop, duration cache shutdown failed: %s' % e, xbmc.LOGDEBUG)
        _Service().pool.shutdown(wait=False, cancel=True)
        try: _Service().latentPool.shutdown(wait=False, cancel=True)
        except Exception as e: self.log(f"_stop, latentPool shutdown failed: {e}", xbmc.LOGDEBUG)
        # Module-level pool shutdown. DaemonThreadPoolExecutor ensures worker
        # threads are daemon, so they won't block interpreter exit.
        try:
            from pool import _EXECUTOR_POOL, _LATENT_POOL
            _EXECUTOR_POOL.shutdown(wait=False, cancel=True)
            _LATENT_POOL.shutdown(wait=False, cancel=True)
        except Exception as e:
            self.log(f"_stop, executor pool shutdown failed: {e}", xbmc.LOGDEBUG)
        # Give daemon executor threads a brief window to finish current I/O
        # before interpreter exit. Daemon threads are killed automatically,
        # but a short join lets clean completions finish gracefully.
        for thread in threading.enumerate():
            if thread.name.startswith('ThreadPoolExecutor-') and thread.is_alive():
                try: thread.join(timeout=2)
                except Exception as e: self.log(f"_stop, executor join failed: {e}", xbmc.LOGDEBUG)
        Globals.properties._clrTrash(Globals.properties.getProcessID())
        self.log(f"_stop, service shutdown sequence. Restart state: {pendingRestart}")
        return pendingRestart
        
        