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

from typing         import Any, Callable, Optional
from variables      import *
from m3u            import M3U
from xmltvs         import XMLTVS
from library        import Library
from builder        import Builder
from channels       import Channels
from multiroom      import Multiroom
from pool           import DaemonThreadPoolExecutor
from server         import HTTP, Discovery
from context_create import _autotune

_VERSION_RE = re.compile('" version="(.+?)" name="%s"'%(ADDON_NAME))

# Warm trailer durations off the serial queue thread - see chkQUES.
_TRAILER_PROBE_POOL = None


def _trailerProbePool():
    global _TRAILER_PROBE_POOL
    if _TRAILER_PROBE_POOL is None:
        _TRAILER_PROBE_POOL = DaemonThreadPoolExecutor(max_workers=min(THREAD_WORKERS, CPU_COUNT))
    return _TRAILER_PROBE_POOL


def _sortByMissingFromM3U(channels, m3u_names):
    """New-first ordering: channels absent from the M3U sort before members.

    chkChannels chunks by QUEUE_CHUNK and the queue runs FIFO — extension
    chunks need the fresh low-RSS window after a restart, while new-channel
    chunks hit the entry guard on a hot process.
    """
    return sorted(channels, key=lambda ch: not (ch.get('name') and ch['name'] not in m3u_names))

class Tasks(object):
    citems = []
    
    def __init__(self, service: Any):
        self.service   = service       
        self.pool      = service.pool
        self.jsonRPC   = service.jsonRPC
        self.player    = service.player
        self.monitor   = service.monitor
        self.cache     = service.cache


    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG(f"{self.__class__.__name__}: {msg}", level)


    def _client(self):
        """Run client-side initialization."""
        self.service._que(self.chkPVRBackend    ,1)
        self.service._que(self.chkPVRLoadSetting,1)
        # chkHTTP removed — started from _start() before _wait() for faster online
        self.service._que(self.chkDebugging     ,1)
        self.service._que(self.chkWebServer     ,1)
        self.service._que(self.chkExecutor      ,1)
        self.service._que(self.chkVersion       ,1)
        self.service._que(self.chkKodiSettings  ,1)
        self.service._que(self.chkDiscovery     ,1)
        self.service._que(self.chkMultiroomSync ,2,15)
        self.service._que(self.chkQUES          ,1)
        self.service._que(self.chkLogoWarm      ,4)
        self.log('_client, initialized')
        
        
    def _host(self):
        """Initialize host-side checks and setup."""
        self.service._que(self.chkDirs          ,1)
        self.service._que(self.chkCrash         ,1)
        self.service._que(self.chkSyncCrash     ,1)
        self.service._que(self.chkPVRSync       ,1)
        self.service._que(self.chkLibrary       ,2,0,0,*(None,False))
        self.service._que(self.chkTrailers      ,5)
        self.service._que(self._precomputeFillers,1)
        self.log('_initialize, _host...')


    def chkPVRBackend(self):
        """Check and configure PVR backend addon."""
        instanceName = Globals.properties.getFriendlyName()
        hasPVR       = Globals.settings.hasAddon(PVR_CLIENT_ID,enable=True,notify=True)
        self.log('chkPVRBackend, instanceName = %s, hasPVR = %s'%(instanceName,hasPVR))
        if hasPVR:
            Globals.settings.instances.chkInstances(instanceName)
            Globals.settings.setPVRLocal(Globals.properties.getRemoteHost(),instanceName)
            

    def chkPVRLoadSetting(self):
        """Prompt user once at startup to enable PVR auto-reload if disabled."""
        if Globals.settings.getSettingBool('Enable_PVR_RELOAD'): return
        if Globals.settings.getCacheSetting('PVR_RELOAD_PROMPTED', default=False): return
        Globals.settings.setCacheSetting('PVR_RELOAD_PROMPTED', True)
        if Globals.dialog.yesnoDialog(LANGUAGE(32278)):
            Globals.settings.setSettingBool('Enable_PVR_RELOAD', True)
            self.log('chkPVRLoadSetting, user enabled PVR auto-reload')
        else:
            self.log('chkPVRLoadSetting, user declined PVR auto-reload')
            

    def chkHTTP(self):
        """Start HTTP server instance."""
        timerit(HTTP)(0.1,self.service)
        Globals.properties.setEXTProperty(f'{ADDON_ID}.Local_Host', self.jsonRPC.getLocalHost())
        self.log('chkHTTP')


    def _precomputeFillers(self):
        """Warm filler cache before first build to avoid cold-build delay on SMB."""
        if not Globals.settings.getSettingBool('Enable_Fillers'): return
        try:
            from builder import Builder
            from fillers import Fillers
            builder = Builder(self.service)
            Fillers({}, builder)
            self.log('_precomputeFillers, filler cache warmed')
        except Exception as e:
            self.log('_precomputeFillers, failed: %s' % e, xbmc.LOGDEBUG)
        
        
    def chkDebugging(self, disable: bool = False):
        """Check and manage debug settings, optionally force disable."""
        kodi_access = Globals.settings.getSettingBool('Enable_Kodi_Access')
        self.log(f'chkDebugging, disable = {disable}, kodi access = {kodi_access}')
        if disable: Globals.settings.setSettingBool('Debug_Enable',False)
        if Globals.settings.getSettingBool('Debug_Enable'):
            if not Globals.settings.getSettingBool('Debug_Keep_Enable'):
                if Globals.dialog.yesnoDialog('%s\n%s'%(LANGUAGE(32142),LANGUAGE(32266).format(minutes=YESNO_TIMEOUT)) ,autoclose=4):
                    self.log('_chkDebugging, disabling debugging.')
                    Globals.settings.setSettingBool('Debug_Enable',False)
                else: self.service._que(self.chkDebugging,0,DEBUG_TIMEOUT,0,True) # Auto disable.
        # temp disabled - advancedsettings.xml already sets <loglevel>1</loglevel>,
        # so flipping debug.showloginfo over JSON just toggles the on-screen overlay for no
        # gain (and is UI noise to dismiss). Restore when debug moves off advancedsettings.xml.
        # if kodi_access: self.jsonRPC.toggleShowLog(Globals.settings.getSettingBool('Debug_Enable'))
                    
             
    def chkWebServer(self):
        """One-time offer to enable Kodi's web server: JSON-RPC then runs on
        the web server's own connection thread instead of marshalling onto
        Kodi's main Application thread (the API_Delay serializer exists only
        to protect that thread). Declines and enables are both remembered -
        no nagging on later starts."""
        try:
            if Globals.settings.getCacheSetting('WEB_SERVER_PROMPTED', default=False): return
            if self.jsonRPC._webServerURL(): return                       # already on
            if not Globals.settings.getSettingBool('Enable_Kodi_Access'): return
            if not Globals.dialog.yesnoDialog(LANGUAGE(32131)):           # existing notice string
                Globals.settings.setCacheSetting('WEB_SERVER_PROMPTED', True)
                return
            self.jsonRPC.setSettingValue('services.webserver', True)
            Globals.settings.setCacheSetting('WEB_SERVER_PROMPTED', True)
            if self.jsonRPC._webServerURL():
                from jsonrpc import JSONRPC
                JSONRPC._http_breaker_until   = 0.0    # activate the HTTP path now
                JSONRPC._http_breaker_failures = 0
                self.log('chkWebServer, web server enabled - JSON-RPC switched to HTTP path', xbmc.LOGINFO)
            else:
                self.log('chkWebServer, enable not accepted - enable Kodi web server manually in Kodi settings', xbmc.LOGWARNING)
        except Exception as e:
            self.log('chkWebServer failed: %s' % e, xbmc.LOGDEBUG)


    def chkExecutor(self):
        """Auto-enable the parallel executor once on capable desktops.

        Enable_Executor gates BOTH parallel paths - ExecutorPool.executor()
        (single-call dispatch, incl. the latent playback pool) and executors()
        (parallel batch) - so one setting is the whole parallel layer. Runs
        once per install (EXECUTOR_AUTOED): a later user disable is respected
        and never re-flipped. Android/SoC boxes and small boxes keep the
        serial behaviour they're stable with."""
        try:
            if Globals.settings.getSettingBool('Enable_Executor'): return
            if Globals.settings.getCacheSetting('EXECUTOR_AUTOED', default=False): return
            if IS_CONSTRAINED_SOC or xbmc.getCondVisibility('System.Platform.Android'): return
            if CPU_COUNT < EXECUTOR_AUTO_CORES or TOTAL_RAM_GB < EXECUTOR_AUTO_RAM_GB: return
            Globals.settings.setSettingBool('Enable_Executor', True)
            Globals.settings.setCacheSetting('EXECUTOR_AUTOED', True)
            self.log('chkExecutor, capable desktop detected (%d cores, %.1fGB) - parallel executor enabled'
                     % (CPU_COUNT, TOTAL_RAM_GB), xbmc.LOGINFO)
        except Exception as e:
            self.log('chkExecutor failed: %s' % e, xbmc.LOGDEBUG)


    def chkDiscovery(self):
        """Start discovery service and schedule periodic refresh."""
        multiroom = Multiroom(service=self.service)
        timerit(Discovery)(0.1,*(self.service, multiroom))
        multiroom.startPeerEvents()
        # Deliver any queued seasonal/holiday edits to remotes that are back online.
        try:
            from webpoint import WebPoint
            WebPoint(service=self.service).flushSeasonalSync()
        except Exception as e:
            self.log('chkDiscovery flushSeasonalSync failed: %s' % e, xbmc.LOGDEBUG)
        self.log('chkDiscovery')
        self.service._que(self.chkDiscovery,1,300)#5MINS

    def chkMultiroomSync(self):
        """Periodically sync M3U/XMLTV data from online enabled multiroom peers."""
        if Globals.settings.getSettingBool('Enable_Client') and not isMemPressure():
            try:
                if Multiroom(service=self.service).syncAll():
                    Globals.properties.setPropTimer('chkPVRRefresh')
            except Exception as e:
                self.log('chkMultiroomSync failed: %s' % e, xbmc.LOGDEBUG)
        self.service._que(self.chkMultiroomSync, 2, 900)  # 15 mins
         

    def chkCrash(self):
        """Check for Kodi crash data and handle recovery."""
        citem = Globals.settings.getCacheSetting('KODI.CRASH.JSONRPC.CITEM', default={})
        Globals.settings.setCacheSetting('KODI.CRASH.JSONRPC.CITEM',None)
        if citem:
            self.log('chkCrash\n%s'%(citem))


    def chkSyncCrash(self):
        """Detect Android TV channel-sync crash loops (known Kodi issue).

        5+ boots within 10 minutes = crash loop; usual culprit is Live Channels
        respawning Kodi via SyncProgramsJobService/SyncChannelJobService and
        racing its startup. Notify at most once/day with self-fix steps: a
        one-tap shortcut that opens Live Channels (UI path described in the
        message) plus the adb component commands shown for the user to run
        themselves - PseudoTV never executes adb against a user's device.
        """
        WINDOW = 600  # 10 minutes
        THRESHOLD = 5
        CACHE_KEY = 'KODI.SYNC_CRASH.TIMESTAMPS'
        NOTIFY_KEY = 'KODI.SYNC_CRASH.NOTIFIED'
        try:
            timestamps = Globals.settings.getCacheSetting(CACHE_KEY, default=[])
            if not isinstance(timestamps, list): timestamps = []
            now = time.time()
            # Prune timestamps outside the detection window
            timestamps = [t for t in timestamps if now - t < WINDOW]
            timestamps.append(now)
            Globals.settings.setCacheSetting(CACHE_KEY, timestamps,
                                             life=datetime.timedelta(hours=1))
            if len(timestamps) >= THRESHOLD:
                self.log(f'chkSyncCrash, crash loop detected ({len(timestamps)} boots in {WINDOW}s)', xbmc.LOGWARNING)
                Globals.settings.setCacheSetting(CACHE_KEY, [])  # reset
                last = Globals.settings.getCacheSetting(NOTIFY_KEY, default=0) or 0
                if now - float(last) < 86400: return  # already told them today
                Globals.settings.setCacheSetting(NOTIFY_KEY, now, life=datetime.timedelta(days=2))
                message = ('Android TV is crash-looping Kodi through channel sync\n'
                           '(SyncProgramsJobService / SyncChannelJobService).\n'
                           'PseudoTV is not affected.\n\n'
                           'Fix on this device:\n'
                           '1. Open Live Channels and remove Kodi from:\n'
                           '   Guide  Channel sources\n'
                           '2. Or run these yourself in a terminal/ADB session\n'
                           '   (PseudoTV never runs ADB for you):\n\n'
                           'adb shell pm disable-user --user 0 org.xbmc.kodi/.channels.SyncProgramsJobService\n'
                           'adb shell pm disable-user --user 0 org.xbmc.kodi/.channels.SyncChannelJobService\n\n'
                           'Re-enable later with: pm enable <component>')
                Globals.dialog.textviewer('%s, Android TV sync issue' % ADDON_NAME, message, usemono=True, autoclose=0)
                if Globals.dialog.yesnoDialog('Open Live Channels settings now?', yeslabel='Yes', nolabel='Not now'):
                    Globals.builtin.executebuiltin('StartAndroidActivity(com.google.android.tv)')
        except Exception as e:
            self.log(f'chkSyncCrash, failed: {e}', xbmc.LOGDEBUG)
  
  
    def chkQueTimer(self):
        """Check property timers and drain queued operations.

        Called directly by the service loop (services._tasks) on a time gate, so
        long buildChannels tasks in the priority queue can't starve housekeeping.
        """
        self.log('chkQueTimer')
        self._chkPropTimer('chkChannels'  , self.chkChannels  , 3)
        # priority 4 — the deferred-retry path re-queues itself directly at
        # priority 1 (see chkPVRRefresh deferral), so prop-timer pushes here are only
        # a fallback and must not collide with the higher-priority startup push.
        self._chkPropTimer('chkPVRRefresh', self.chkPVRRefresh, 4)
        
        
    def _chkPropTimer(self, key: str, func: Callable, priority: int = -1):
        """Check if a property timer is set and run the associated function."""
        state, args, kwargs = Globals.properties.getPropTimer(key)
        if state:
            self.log('_chkPropTimer, key = %s'%(key))
            Globals.properties.clrEXTProperty(key)
            self.service._que(func, priority, 0, 0, *args, **kwargs)


    def chkVersion(self):
        """Check for addon updates and show changelog if version changed."""
        try:              ONLINE_VERSION = _VERSION_RE.findall(str(self.jsonRPC.requestURL(ADDON_URL)))[0]
        except Exception as e: 
            self.log(f'chkVersion, failed to check online version: {e}', xbmc.LOGWARNING)
            ONLINE_VERSION = ADDON_VERSION
        UPDATE_AVAILABLE = False
        LAST_VERSION = Globals.settings.getCacheSetting('chkVersion.LAST_VERSION', default='0.0.0')
        if ADDON_VERSION < ONLINE_VERSION:
            UPDATE_AVAILABLE = True
            Globals.dialog.notificationDialog(LANGUAGE(30073).format(version=ONLINE_VERSION))
        elif ADDON_VERSION != LAST_VERSION:
            Globals.settings.setCacheSetting('chkVersion.LAST_VERSION', ADDON_VERSION)
            Globals.builtin.executebuiltin(f'RunScript(special://home/addons/{ADDON_ID}/resources/lib/utilities.py, Show_Changelog)')
        Globals.settings.setSetting('Update_Status',{True:'[COLOR=yellow]%s [B]v.%s[/B][/COLOR]'%(LANGUAGE(32168),ONLINE_VERSION),False:'None'}[UPDATE_AVAILABLE])
        self.log('chkVersion, installed = %s, online = %s, last = %s'%(ADDON_VERSION,ONLINE_VERSION,LAST_VERSION))
        self.service._que(self.chkVersion,1,43200)#12HRS


    def chkKodiSettings(self):
        """Check and sync Kodi settings like EPG days and OSD timer."""
        self.log('chkKodiSettings')
        Globals.settings.setSettingInt('Min_Days' ,self.jsonRPC.getSettingValue('epg.pastdaystodisplay'     ,default=1))
        Globals.settings.setSettingInt('Max_Days' ,self.jsonRPC.getSettingValue('epg.futuredaystodisplay'   ,default=3))
        Globals.settings.setSettingInt('OSD_Timer',self.jsonRPC.getSettingValue('pvrmenu.displaychannelinfo',default=5))
        self.service._que(self.chkKodiSettings,1,10800)#3HRS
         

    def chkDirs(self):
        """Create required directories if they don't exist."""
        [(self.log('chkDirs, creating [%s]'%(folder)),FileAccess.makedirs(folder)) for folder in [LOGO_LOC,FILLER_LOC,TEMP_LOC] if not FileAccess.exists(os.path.join(folder,''))]


    def chkFillers(self, channels: Optional[list] = None, silent: Optional[bool] = None):
        """Create filler folder structure for channels (bumpers, ratings, etc.)."""
        with Globals.dialog._progressDialog(f'{ADDON_NAME}, {LANGUAGE(32179)}', ADDON_NAME, silent=silent, background=True) as pDialog:
            if channels is None: channels = self.getChannels()
            if not isinstance(channels, list) or len(channels) == 0:
                self.log("chkFillers: No valid channels provided. Exiting tree scaffolding.")
                return

            def __create(idx: int, total: int, label: str, path: str) -> Any:
                FileAccess.makedirs(path)
                return Globals.dialog._updateProgress(pDialog, int((idx / max(1, total)) * 100), message=label, header=f'{ADDON_NAME}, {LANGUAGE(32179)}')

            genres = Globals._mergeDict(self.jsonRPC.getVideoGenres(type="movie"), self.jsonRPC.getVideoGenres(type="tvshow"), 'label')
            mpaas  = Globals._mergeDict(self.jsonRPC.getMPAA(type="movie"), self.jsonRPC.getMPAA(type="tvshow"), 'label')
            
            filler_len = len(FILLER_TYPES)
            for fidx, ftype in enumerate(FILLER_TYPES):
                if ftype == 'Extras': 
                    continue
                    
                ignore = {
                    'bumpers' : IGNORE_CHTYPE + MOVIE_CHTYPE, 
                    'ratings' : IGNORE_CHTYPE + TV_CHTYPE,
                    'adverts' : IGNORE_CHTYPE + MOVIE_CHTYPE, 
                    'trailers': IGNORE_CHTYPE + TV_CHTYPE
                }.get(ftype.lower(), IGNORE_CHTYPE)
                      
                fpath = os.path.join(FILLER_LOC, ftype)
                if not FileAccess.exists(fpath): 
                    pDialog = __create(fidx, filler_len, ftype, fpath)
                    
                # --- RATINGS ---
                if ftype == 'Ratings':
                    mpaas_len = len(mpaas)
                    for midx, mpaa in enumerate(mpaas):
                        mpaa_label = mpaa.get('label')
                        if mpaa_label:
                            mpath = os.path.join(fpath, mpaa_label)
                            if not FileAccess.exists(mpath): 
                                pDialog = __create(midx, mpaas_len, mpaa_label, mpath)
                    npath = os.path.join(fpath, 'NR')  # fallback for unrated items
                    if not FileAccess.exists(npath):
                        pDialog = __create(mpaas_len, mpaas_len + 1, 'NR', npath)
                    continue
                    
                # --- GENRES ---
                elif ftype in ['Bumpers', 'Adverts', 'Trailers']:
                    genres_len = len(genres)
                    for gidx, genre in enumerate(genres):
                        genre_label = genre.get('label')
                        if genre_label:
                            genre_folder_path = os.path.join(fpath, genre_label)
                            if not FileAccess.exists(genre_folder_path): 
                                pDialog = __create(gidx, genres_len, genre_label, genre_folder_path)
                                
                # --- GROUPS ---
                channels_len = len(channels)
                for cidx, channel in enumerate(channels):    
                    if channel.get('type') in ignore or channel.get('radio', False): 
                        continue
                        
                    ch_name = channel.get('name', '')
                    if not ch_name: continue
                    cpath = os.path.join(fpath, ch_name)
                    if not FileAccess.exists(cpath): 
                        pDialog = __create(cidx, channels_len, ch_name, cpath)
                            
                    if ftype in ['Bumpers', 'Adverts', 'Trailers']:
                        groups = channel.get('group', [])
                        groups_len = len(groups)
                        for gpidx, group in enumerate(groups):
                            group_folder_path = os.path.join(fpath, group)
                            if not FileAccess.exists(group_folder_path): 
                                pDialog = __create(gpidx, groups_len, group, group_folder_path)
        
        
    def chkTrailers(self, movies: Optional[list] = None, tvshows: Optional[list] = None, silent: Optional[bool] = None):
        """Check and queue trailers for movies and TV shows.

        Skipped while a build is running or media is playing — trailers flood the
        queue with SMB/JSONRPC work that can overwhelm low-power devices.
        """
        if not Globals.properties.isRunning('Tasks.chkTrailers') and Globals.settings.getSettingBool('Include_Trailers_KODI'):
            if Globals.properties.isRunning('Builder.buildChannels') or self.service._isPlaying():
                self.log("chkTrailers, deferred (build running or media playing), retrying in 5 min", xbmc.LOGDEBUG)
                self.service._que(self.chkTrailers,5,300)
                return
            with Globals.properties.chkRunning('Tasks.chkTrailers'):
                if movies is None: movies = self.jsonRPC.getMovies()
                if tvshows is None: tvshows = self.jsonRPC.getTVshows()
                if silent is None: silent = not Globals.settings.showDialog(silent)
                self.log('chkTrailers, movies = %s, tvshows = %s, silent = %s'%(len(movies),len(tvshows), silent))
                for mv in movies: self.service._cappedAdd(self.service.trailerQue, FileAccess.dumpJSON(mv, sortkey=True))
                for tv in tvshows: self.service._cappedAdd(self.service.trailerQue, FileAccess.dumpJSON(tv, sortkey=True))
                self.service._que(self.chkTrailers,5,259200)#3DAYS


    def chkLibrary(self, types: Optional[list] = None, silent: Optional[bool] = None, wait: int=3600):
        """Check and update library for specified content types."""
        if types is None: types = AUTOTUNE_TYPES
        if silent is None: silent = not Globals.settings.showDialog(silent)
        self.log("chkLibrary, types = %s, silent = %s"%(types,silent))
        complete = set()
        library  = Library(service=self.service, writable=True)
        # library.searchRecommended()
        for idx, type in enumerate(types):
            self.log("chkLibrary, processing [%d/%d] %s" % (idx+1,len(types),type))
            items = library.getLibrary(type)
            if items:
                self.log("chkLibrary, %s library found! Setting items (%s), queuing update."%(type,len(items)))
                changed = library.setLibrary(type, items)
                if changed:
                    self.log("chkLibrary, %s library changed, queuing updateLibrary."%type)
                    self.service._que(library.updateLibrary,-1,0,0,*([type],True))
                    complete.add(True)
                else:
                    self.log("chkLibrary, %s library unchanged, skipping update."%type)
            else:
                self.log("chkLibrary, %s library not found! starting update."%(type))
                complete.add(library.updateLibrary([type],silent))
            self.log("chkLibrary, %s done. complete=%s" % (type,complete))
        del library
        self.service._que(self.chkChannels,3,0,0,*(None,None))
        if not any(complete): wait = 900
        self.service._que(self.chkLibrary,2,wait,0,*(None,True))
        self.log(f"chkLibrary, complete = {any(complete)}, next check in {wait} seconds.")
        
        
    def chkChannels(self, channels: Optional[list] = None, silent: Optional[bool] = None):
        # Floor guard: after a build leg the process parks at a high RSS floor
        # (teardown + EPG reimport); full library dumps on that floor overflow
        # the kill zone. Canonical (None, silent) args collapse retries into one
        # pending task (sliced args re-queue per slice). ceiling - teardown
        # headroom: this task launches builds whose save window needs the room.
        if isMemPressure(rss_limit=RSS_PRESSURE_LIMIT - MEM_TEARDOWN_HEADROOM):
            # bounce band: queue runs but every task guard bounces — trim here
            # or the 120s retry loop never reclaims.
            try: self.log('chkChannels, memory pressure — trimMalloc -> %d bytes reclaimed, re-queueing in 120s' % trimMalloc())
            except Exception as e: self.log('chkChannels, memory pressure — trim failed: %s, re-queueing in 120s' % e)
            self.service._que(self.chkChannels,3,120,0,*(None,silent))
            return
        if channels is None:
            channels = self.getChannels()
            # Fresh-window priority — see _sortByMissingFromM3U.
            try:
                with M3U() as m3u:
                    m3u_names = {s.get('name') for s in m3u.getStations() if s.get('name')}
                channels = _sortByMissingFromM3U(channels, m3u_names)
            except Exception as e:
                self.log('chkChannels, membership sort skipped: %s' % e, xbmc.LOGDEBUG)
        if silent is None: silent = not Globals.settings.showDialog(silent)
        self.log("chkChannels, channels = %s, silent = %s"%(len(channels),silent))
        if len(channels) > 0:
            queued   = self.service.queue.get_queued_dedup_keys('build.')
            channels = [ch for ch in channels if f"build.{ch.get('id')}" not in queued]
            if not channels:
                self.log("chkChannels, all channels already queued")
                return
            if Globals.settings.getSettingBool('Build_Filler_Folders'):
                self.service._que(self.chkFillers, 3, 0, 0, channels, True)
            chunk_size = max(1, len(channels) // QUEUE_CHUNK)
            if IS_MEMORY_CAPPED:
                # Cap batch size on SoC / low-RAM devices so each buildChannels wave
                # finishes and saves before RSS climbs into the teardown/LMK ceiling.
                chunk_size = min(chunk_size, 8 if IS_CONSTRAINED_SOC else 12)
            for i in range(0, len(channels), chunk_size):
                chunk = channels[i:i + chunk_size]
                dedup_keys = {f"build.{ch['id']}" for ch in chunk if ch.get('id')}
                self.service._que(Builder(service=self.service).buildChannels, 3, 0, 0, chunk, False, silent, True, dedup_keys=dedup_keys)
            self.log(f"chkChannels, queued {len(channels)} channels")
        else:
            runAutoTune  = Globals.settings.getSettingBool('Enable_Autotune')
            hasAutoTuned = Globals.settings.hasAutotuned()
            self.log(f'chkChannels, No Channels Configured! runAutoTune = {runAutoTune}, hasAutoTuned = {hasAutoTuned}')
            if any((runAutoTune, not hasAutoTuned)):
                autotune_result = _autotune()
                if autotune_result is not None and Globals.settings.setAutotuned(autotune_result):
                    Globals.properties.setPropTimer('chkChannels')# Refresh Channel Changed!
            # Don't set chkPVRRefresh timer here — builder will write files and
            # _onDataChanged will trigger chkPVRRefresh when done.


    def resolveChannels(self, stations: list, filter_ids: set = None, add_placeholder: bool = False) -> tuple:
        """Filter M3U stations by ID, optionally write placeholder EPG, clean orphan XMLTV entries.

        Caller loads M3U stations and passes them in — this method owns the XMLTV context
        for placeholder writes and orphan cleanup.

        Args:
            stations:        Full list of M3U station dicts (caller loads and passes)
            filter_ids:      If provided, only include stations whose ID is in this set
            add_placeholder: If True, write placeholder EPG for each matched station

        Returns:
            (rebuild_list, orphan_ids)
            - rebuild_list: filtered M3U station dicts
            - orphan_ids:   XMLTV IDs not in local M3U (always computed, always cleaned)
        """
        # orphan cleanup must compare against the FULL M3U station set.
        # filter_ids narrows which stations get rebuilt/placeholder — using the
        # narrowed set here would treat every other valid channel as an orphan and
        # mass-delete the guide (wiped the XMLTV to 0 channels on a clean start).
        m3u_ids = {ch.get('id') for ch in stations if ch.get('id')}
        if filter_ids is not None:
            stations = [ch for ch in stations if ch.get('id') in filter_ids]
        with XMLTVS(writable=True) as epg:
            if add_placeholder:
                for ch in stations:
                    self.log(f"[{ch.get('id')}] resolveChannels, placeholder requested for {ch.get('name','')}, skipped", xbmc.LOGDEBUG)
            # orphan cleanup always runs — stale XMLTV entries break PVR sync
            xmltv_ids = {ch.get('id') for ch in epg.getChannels()}
            orphan_ids = list(xmltv_ids - m3u_ids)
            for ch_id in orphan_ids:
                epg.delBroadcast({'id': ch_id})
        self.log(f"resolveChannels, rebuild={len(stations)}, orphans={len(orphan_ids)}")
        return stations, orphan_ids


    # debounce removed — function has isRunning guard + 90s cooldown
    def chkPVRRefresh(self, brute: Optional[bool] = None, findings: Optional[dict] = None):
        """Refresh PVR guide data using the appropriate reload method.

        Uses updatePVRStatus data to intelligently select the refresh method.
        If findings dict is provided (from chkPVRSync), reuses it to avoid
        duplicate updatePVRStatus call. Falls back to fetching fresh status.

        Decision tree (ordered by specificity, least to most invasive):
          0. Files fresh + PVR connected            -> wait (or togglePVRReload if PVR missing channels)
          1. PVR not connected                      -> togglePVRReload (fallback: chkPVRRefresh)
          2. M3U empty + XMLTV empty                -> togglePVRBackend if stale, else chkLibrary (full rebuild)
          2b. Channels in channels.json not in M3U  -> mark changed, chkChannels
          3. M3U has channels + XMLTV empty          -> chkChannels for M3U stations
          4. M3U+XMLTV have data, PVR missing channels -> chkChannels for missing IDs + orphan cleanup
          5. M3U==XMLTV, PVR different set           -> togglePVRReload (fallback: togglePVRBackend w/ 900s cooldown)
          6. Files stale/outdated                     -> togglePVRReload (fallback: chkPVRRefresh)
          7. PVR errors                               -> togglePVRReload (fallback: chkPVRRefresh)
          8. Channels with no EPG data                -> chkChannels
          8b. EPG expiring before MIN_GUIDEDAYS       -> chkChannels
          8c/9. PVR has no channels / brute            -> togglePVRBackend
        """
        if brute is None: brute = Globals.settings.getSettingBool('Enable_PVR_RELOAD')
        self.log(f"chkPVRRefresh, called (brute={brute}, isRunning={Globals.properties.isRunning('Tasks.chkPVRRefresh')})", xbmc.LOGDEBUG)

        # Skip if a PVR reload cycle is already in progress (async togglePVRBackend)
        if Globals.properties.isPVRReloading():
            self.log("chkPVRRefresh, PVR reload already in progress, skipping", xbmc.LOGDEBUG)
            return

        # Defer PVR reloads while a build is running or media is playing —
        # toggling PVR mid-build makes pvr.iptvsimple do a heavy EPG/M3U reload
        # that collides with the build's JSONRPC and freezes the queue thread.
        # Check both the running flag AND queued build chunks (the running flag
        # briefly clears between chunks, opening a race window for a toggle).
        build_pending = (Globals.properties.isRunning('Builder.buildChannels')
                         or len(self.service.queue.get_queued_dedup_keys('build.')) > 0)
        # isMemPressure: a toggle/reload re-parses the full EPG — on a
        # post-teardown high-RSS floor that overflows the kill zone. The
        # deferred retry at priority 1 re-checks, so refreshes resume when RSS
        # falls. ceiling - teardown headroom: the reload is a heavy write window.
        if build_pending or self.service._isPlaying() or isMemPressure(rss_limit=RSS_PRESSURE_LIMIT - MEM_TEARDOWN_HEADROOM):
            self.log("chkPVRRefresh, deferred (build running, media playing, or memory pressure), retrying in 5 min", xbmc.LOGDEBUG)
            # re-queue directly at priority 1 instead of relying on the
            # prop-timer. The prop-timer pushes at priority 4, which the queue drops
            # whenever the startup push (priority 2) is still pending/running — so the
            # deferred retry never ran and stale guides stayed stale. Directly re-queuing
            # at priority 1 beats any pending instance (queue upgrades on lower priority).
            self.service._que(self.chkPVRRefresh, 1, 300)
            return

        if not Globals.properties.isRunning('Tasks.chkPVRRefresh'):
            with Globals.properties.chkRunning('Tasks.chkPVRRefresh'):
                # Cooldown: skip if we triggered a refresh within the last 90s.
                # Applied even for brute so data-change storms (every M3U/XMLTV/
                # channels save fires _onDataChanged -> chkPVRRefresh) don't trigger
                # a full PVR toggle each time.
                last_refresh = Globals.settings.getCacheSetting('chkPVRRefresh.LAST_RUN', default=0)
                if time.time() - last_refresh < 90:
                    self.log(f"chkPVRRefresh, cooldown ({int(time.time() - last_refresh)}s since last refresh), skipping", xbmc.LOGDEBUG)
                    return
                Globals.settings.setCacheSetting('chkPVRRefresh.LAST_RUN', time.time())

                # Use findings if provided, otherwise fetch fresh
                if findings is not None:
                    status = findings.get('status', {})
                else:
                    status = Globals.settings.instances.updatePVRStatus(Globals.properties.getRemoteHost(),Globals.properties.getFriendlyName())
                    findings = {'status': status, 'missing_epg': [], 'epg_expired': [], 'rebuild_ids': set(), 'pvr_no_channels': False}
                    # detect PVR no-channels state when findings not from chkPVRSync
                    has_channels = len(status['m3u'].get('channel_ids', [])) > 0
                    findings['pvr_no_channels'] = status['log'].get('pvr_connected', True) and not Globals.builtin.getInfoBool('Pvr.HasTVChannels') and not Globals.builtin.getInfoBool('Pvr.HasRadioChannels') and has_channels

                pvr_connected   = status['log'].get('pvr_connected', True)
                m3u_ids         = set(status['m3u'].get('channel_ids', []))
                xmltv_ids       = set(status['xmltv'].get('channel_ids', []))
                pvr_ids         = set(status['log'].get('pvr_channel_ids', []))
                xmltv_programs  = status['xmltv'].get('programmes', 0)
                missing_ids     = status['m3u'].get('unloaded_by_pvr', [])
                m3u_sync        = status['m3u']['sync_state']
                xmltv_sync      = status['xmltv']['sync_state']
                has_errors      = len(status['log'].get('pvr_errors', [])) > 0

                # --- local helpers (scoped to this call, no external callers) ---

                def reloadOrRetry(brute=brute, cooldown_key=None, cooldown_secs=0):
                    """Try togglePVRReload. On failure: cooldown check, brute fallback, or schedule retry."""
                    if Globals.settings.instances.togglePVRReload():
                        return True
                    if cooldown_key:
                        last = Globals.settings.getCacheSetting(cooldown_key, default=0)
                        if time.time() - last > cooldown_secs:
                            Globals.settings.setCacheSetting(cooldown_key, time.time())
                            Globals.settings.instances.togglePVRBackend()
                            return True
                    if brute:
                        Globals.settings.instances.togglePVRBackend()
                        return True
                    Globals.properties.setPropTimer('chkPVRRefresh')
                    return False

                def rebuildChannels(filter_ids, add_placeholder=False):
                    """Load M3U stations, resolve by filter, queue chkChannels if rebuild needed."""
                    try:
                        with M3U() as m3u:
                            stations = m3u.getStations()
                        rebuild, orphan_ids = self.resolveChannels(stations, filter_ids=filter_ids, add_placeholder=add_placeholder)
                        if rebuild:
                            # silent=None: same showDialog policy as the startup/
                            # new-channel builds - hardcoded True hid every feed
                            # rebuild (case 8b expiring guides) with no progressBG.
                            self.service._que(self.chkChannels, 3, 0, 0, *(rebuild, None))
                        return rebuild, orphan_ids
                    except Exception as e:
                        self.log(f"chkPVRRefresh, rebuild error: {e}", xbmc.LOGDEBUG)
                        return [], []

                def checkM3UCompleteness(writable=False):
                    """Check if channels.json has channels missing from M3U."""
                    channels = Channels(Globals.getChannelKey(), writable=writable)
                    all_channels = channels.getChannels()
                    m3u_name_map = {}
                    with M3U() as m3u:
                        for station in m3u.getStations():
                            if station.get('name'):
                                m3u_name_map[station['name']] = station.get('id')
                    missing = [ch for ch in all_channels
                               if ch.get('name') and ch['name'] not in m3u_name_map
                               and ch.get('id') and ch.get('path')]
                    return channels, all_channels, missing

                # --- end local helpers ---

                # Case 0: Files fresh + PVR connected — wait, unless channels are missing
                m3u_fresh   = m3u_sync == 'fresh'
                xmltv_fresh = xmltv_sync == 'fresh'
                if m3u_fresh and xmltv_fresh and pvr_connected:
                    unloaded = status['m3u'].get('unloaded_by_pvr', [])
                    if unloaded:
                        self.log(f"chkPVRRefresh, files fresh but PVR missing {len(unloaded)} channels, setting toggle", xbmc.LOGWARNING)
                        reloadOrRetry(brute=brute)
                        return
                    # Check if M3U is incomplete (channels in channels.json but not in M3U)
                    _, _, missing_from_m3u = checkM3UCompleteness(writable=False)
                    if missing_from_m3u:
                        self.log(f"chkPVRRefresh, files fresh but {len(missing_from_m3u)} channels missing from M3U, falling through to rebuild", xbmc.LOGWARNING)
                    else:
                        self.log("chkPVRRefresh, files fresh and PVR connected, waiting for PVR to load", xbmc.LOGDEBUG)
                        return

                # Case 1: PVR not connected — wait for reconnection
                if not pvr_connected:
                    self.log("chkPVRRefresh, #1 PVR not connected, setting toggle", xbmc.LOGWARNING)
                    reloadOrRetry()
                    return

                # Case 2: M3U empty + XMLTV empty — full rebuild needed
                if not m3u_ids and xmltv_programs <= 0:
                    # Stale PVR: our M3U is empty but Kodi's PVR database still has channels
                    # from a previous session. Disable/enable IPTV Simple to force clear.
                    if Globals.builtin.getInfoBool('Pvr.HasTVChannels') or Globals.builtin.getInfoBool('Pvr.HasRadioChannels'):
                        self.log("chkPVRRefresh, #2 M3U empty but PVR has stale channels, toggling backend", xbmc.LOGWARNING)
                        Globals.settings.instances.togglePVRBackend()
                    # M3U/XMLTV data lives in the SQLite cache now — check there (and the
                    # legacy export file) for a previously-built playlist/guide.
                    if (Globals.settings.getCacheSetting(M3U_CACHE_KEY) or Globals.settings.getCacheSetting(XMLTV_PROGRAMMES_KEY)
                            or FileAccess.exists(M3UFLEPATH) or FileAccess.exists(XMLTVFLEPATH)):
                        # A restart leaves status fields empty until the builder writes
                        # them, so this is the common boot path - and the cached playlist
                        # can be stale (ids from an older channel set). Blindly reloading
                        # it loops forever; fall through to the chkChannels rebuild when
                        # the store holds channels the playlist lacks.
                        _, _, missing_from_m3u = checkM3UCompleteness(writable=False)
                        if missing_from_m3u:
                            self.log(f"chkPVRRefresh, #2 cached playlist missing {len(missing_from_m3u)} channels, falling through to rebuild", xbmc.LOGWARNING)
                        else:
                            self.log("chkPVRRefresh, #2 status empty but data exists, triggering PVR reload", xbmc.LOGWARNING)
                            Globals.properties.setPropTimer('chkPVRRefresh')
                            return
                    # Check if channels.json already has channels (e.g. from autotune).
                    # If yes, skip chkLibrary (already complete) and queue builds directly.
                    existing_channels = Channels(Globals.getChannelKey()).getChannels()
                    if existing_channels:
                        self.log(f"chkPVRRefresh, #2 Local M3U+XMLTV empty but {len(existing_channels)} channels exist, queuing chkChannels", xbmc.LOGWARNING)
                        self.service._que(self.chkChannels, 3, 0, 0, *(None, None))
                    else:
                        self.log("chkPVRRefresh, #2 Local M3U+XMLTV empty, chkLibrary (full rebuild)", xbmc.LOGWARNING)
                        self.service._que(self.chkLibrary,2,0,0,*(None,True))
                    # Don't set prop timer — _onDataChanged triggers chkPVRRefresh when builder writes files.
                    return

                # Case 2b: Channels in channels.json but not in M3U — mark changed for rebuild
                channels, _, missing_from_m3u = checkM3UCompleteness(writable=True)
                if missing_from_m3u:
                    for ch in missing_from_m3u:
                        ch['changed'] = True
                    channels.setChannels()
                    self.log(f"chkPVRRefresh, #2b {len(missing_from_m3u)} channels missing from M3U, marking changed for rebuild", xbmc.LOGWARNING)
                    del channels
                    # skip chkChannels — its task_key dedup causes it to be ignored
                    # when a prior chkChannels is still pending. Queue buildChannels directly
                    # with per-channel dedup keys to avoid redundant builds.
                    if Globals.settings.getSettingBool('Build_Filler_Folders'):
                        self.service._que(self.chkFillers, 3, 0, 0, missing_from_m3u, True)
                    chunk_size = max(1, len(missing_from_m3u) // QUEUE_CHUNK)
                    for i in range(0, len(missing_from_m3u), chunk_size):
                        chunk = missing_from_m3u[i:i + chunk_size]
                        dedup_keys = {f"build.{ch['id']}" for ch in chunk if ch.get('id')}
                        self.service._que(Builder(service=self.service).buildChannels, 3, 0, 0, chunk, False, None, True, dedup_keys=dedup_keys)
                    self.log(f"chkPVRRefresh, #2b queued {len(missing_from_m3u)} channels for direct build", xbmc.LOGWARNING)
                    return

                # Case 3: M3U has channels + XMLTV empty — rebuild channels without programme data
                if m3u_ids and xmltv_programs <= 0:
                    self.log(f"chkPVRRefresh, #3 Local M3U has {len(m3u_ids)}ch but no XMLTV, rebuilding specific channels", xbmc.LOGWARNING)
                    rebuildChannels(m3u_ids)
                    return

                # Case 4: M3U+XMLTV have data, PVR missing some channels — rebuild missing, clean orphans
                if m3u_ids and xmltv_programs > 0 and missing_ids:
                    self.log(f"chkPVRRefresh, #4 PVR missing {len(missing_ids)} channels, chkChannels", xbmc.LOGWARNING)
                    rebuild, orphan_ids = rebuildChannels(missing_ids)
                    if not rebuild and orphan_ids:
                        # orphan_ids are already cleaned up by resolveChannels
                        Globals.properties.setPropTimer('chkPVRRefresh')
                    # if PVR has 0 channels (startup failure), force toggle
                    if findings.get('pvr_no_channels', False):
                        self.log("chkPVRRefresh, #4 PVR has 0 channels, forcing toggle", xbmc.LOGWARNING)
                        Globals.settings.instances.togglePVRBackend()
                    return

                # Case 5: M3U+XMLTV in sync, PVR has different set — brute refresh with cooldown
                if m3u_ids == xmltv_ids and pvr_ids != m3u_ids and pvr_ids:
                    self.log("chkPVRRefresh, #5 PVR set differs from M3U+XMLTV, setting toggle", xbmc.LOGWARNING)
                    reloadOrRetry(cooldown_key='brute_pvr_refresh.LAST_RUN', cooldown_secs=900)
                    return

                # Case 6: Files stale/outdated — force cache refresh
                if m3u_sync in ('outdated', 'unknown') or xmltv_sync in ('outdated', 'unknown'):
                    self.log(f"chkPVRRefresh, #6 Files outdated (m3u={m3u_sync}, xmltv={xmltv_sync}), setting toggle", xbmc.LOGWARNING)
                    reloadOrRetry()
                    return

                # Case 7: PVR errors — retry
                if has_errors:
                    self.log(f"chkPVRRefresh, #7 {len(status['log']['pvr_errors'])} PVR errors, setting toggle", xbmc.LOGWARNING)
                    reloadOrRetry()
                    return

                # Case 8: Channels with no EPG data — write placeholder + rebuild
                missing_epg = findings.get('missing_epg', [])
                if missing_epg:
                    self.log(f"chkPVRRefresh, #8 {len(missing_epg)} channels with no EPG, placeholder + rebuild", xbmc.LOGWARNING)
                    rebuild, _ = rebuildChannels(set(missing_epg), add_placeholder=True)
                    if rebuild:
                        Globals.properties.setPropTimer('chkPVRRefresh')
                    return

                # Case 8b: EPG expiring before MIN_GUIDEDAYS — rebuild to extend guide
                epg_expired = findings.get('epg_expired', [])
                if epg_expired:
                    self.log(f"chkPVRRefresh, #8b {len(epg_expired)} channels with EPG expiring soon, triggering rebuild", xbmc.LOGWARNING)
                    rebuildChannels(set(epg_expired))
                    return

                # Cases 8c/9: PVR has no channels or brute force — full backend toggle
                if findings.get('pvr_no_channels', False) or brute:
                    self.log(f"chkPVRRefresh, #8c/9 PVR no channels={findings.get('pvr_no_channels', False)}, brute={brute}, togglePVRBackend", xbmc.LOGWARNING)
                    Globals.settings.instances.togglePVRBackend()
                    return

                self.log("chkPVRRefresh, no action needed (in sync)", xbmc.LOGDEBUG)


    def _migrateAutotuneAndRestart(self):
        """Enable_Autotune changed (settings dialog): copy the autotuned set to the
        user key first (recovery-aware, no-op when nothing to copy), then reload the
        service like the old bare setPendingRestart action did."""
        from channels import migrateAutotuneToUser
        migrateAutotuneToUser(restart=False)
        Globals.properties.setPendingRestart()


    def chkSettingsChange(self, old_settings: dict = None) -> dict:
        """Check for settings changes and trigger appropriate actions.

        Clean-start settings (_runCleanup) are restored once in Service.__init__
        at boot, not here — restoring on the first onSettingsChanged would
        overwrite the user's just-made change.
        """
        #settings changed actions.
        if old_settings is None:
            old_settings = {}
        new_settings = Globals.settings.getCurrentSettings()
        for setting, old_value in list(old_settings.items()):
            new_value = new_settings.get(setting)
            actions = {'User_Folder'     :{'func':self.setUserPath ,'args':(old_value,new_value)},
                       'Debug_Enable'    :{'func':self.chkDebugging,'args':()}, # NOT (new_value,): getCurrentSettings
                                                                # returns 'true'/'false' STRINGS, both truthy to
                                                                # `if disable:` -> enabling Debug force-disabled
                                                                # itself seconds later. No-arg runs the intended
                                                                # flow: Keep-prompt + toggleShowLog sync.
                       'TCP_PORT'        :{'func':Globals.properties.setPendingRestart},
                       'Enable_Autotune' :{'func':self._migrateAutotuneAndRestart}} # copy autotune->user (recovery-aware) THEN reload
                       
            if setting in actions and old_value != new_value:
                action = actions.get(setting)
                self.log('chkSettingsChange, detected change in %s: %s => %s\naction = %s'%(setting,old_value,new_value,action))
                self.service._que(action.get('func'),1,0,0,*action.get('args',()),**action.get('kwargs',{}))
        return new_settings


    def chkQUES(self):
        """Process queued requests for URLs, JSON, logos, and trailers.

        Drains a batch per call; if consumables remain, re-schedules itself with a
        short delay so queues drain in bursts until empty. Stops re-queueing once
        idle so low-power devices aren't woken every 30s forever.
        """
        library = None
        if self.service.hasQueued():
            # Trailer lookups hit SMB/JSONRPC per item — cap per cycle on low-power
            # devices so they trickle instead of flooding the queue.
            trailer_batch = max(1, BATCH_SIZE // 2) if IS_CONSTRAINED_SOC else BATCH_SIZE
            # Slow to a single trailer per cycle on low-power devices once the
            # lighter queues (postQue/jsonQue/logoQue) are drained.
            if IS_CONSTRAINED_SOC and not any((self.service.postQue, self.service.jsonQue, self.service.logoQue)):
                trailer_batch = 1
            for i in list(range(BATCH_SIZE)):
                if len(self.service.postQue) > 0:
                    param = None
                    try:
                        param = self.service.postQue.pop()
                        # Queued as (url, params_json, payload_json, header_json, timeout, file, life)
                        url, params, payload, header, timeout, file, life = param
                        params  = FileAccess.loadJSON(params)  if params  else {}
                        payload = FileAccess.loadJSON(payload) if payload else {}
                        header  = FileAccess.loadJSON(header)  if header  else {}
                        self.service._que(self.jsonRPC.requestURL,3,0,0,url,params,payload,header,timeout,file,life)
                    except Exception as e: self.log("chkQUES failed!, queuing = %s postQue: %s\n%s"%(len(self.service.postQue),param,e))
                if len(self.service.jsonQue) > 0:
                    param = None
                    try:
                        param = FileAccess.loadJSON(self.service.jsonQue.pop(), skip_cache=True)
                        self.service._que(self.jsonRPC.sendJSON,4,0,0,param)
                    except Exception as e: self.log("chkQUES failed!, queuing = %s jsonQue: %s\n%s"%(len(self.service.jsonQue),param,e))
                if len(self.service.logoQue) > 0:
                    param = None
                    try:
                        # Share the main service so Resources.imageCache is the SAME
                        # OrderedDict the /logos/ endpoint serves (server.py MyHandler).
                        # A bare Library() builds a fresh _Service() with its own
                        # imageCache, so resolved logos landed in a cache nobody read
                        # and /logos/{name} kept returning the default.
                        if library is None: library = Library(service=self.service)
                        self.log(f"chkQUES logoQue {len(self.service.logoQue)}")
                        param = FileAccess.loadJSON(self.service.logoQue.pop(), skip_cache=True)
                        # LOGO, not getImageCache(param): that call re-queues the
                        # name on every miss (queueLogo side effect), so an
                        # unresolvable channel spins chkQUES forever instead of
                        # draining. A failed lookup now leaves the queue and is
                        # re-queued demand-driven by the next real miss.
                        self.service._que(library.resources.getLogo,5,0,0,*({'name':param},LOGO,True))
                    except Exception as e: self.log("chkQUES failed!, queuing = %s logoQue: %s\n%s"%(len(self.service.logoQue),param,e))
                if len(self.service.trailerQue) > 0 and time.time() >= getattr(self, '_trailer_pause_until', 0):
                    param = None
                    try:
                        self.log(f"chkQUES trailerQue {len(self.service.trailerQue)}")
                        batch = []
                        for _ in range(trailer_batch):
                            if not self.service.trailerQue: break
                            param = FileAccess.loadJSON(self.service.trailerQue.pop(), skip_cache=True)
                            batch.append(param)
                        # Warm trailer durations in parallel first: each YouTube probe
                        # costs ~1s of network and addTrailer below drains off the
                        # serial priority queue, so a batch of N trailers otherwise
                        # blocks the queue for ~N seconds. yt.duration.* then serves
                        # the addTrailer pass from cache (YTParser.determineLength).
                        try:
                            probed = [it for it in batch if isinstance(it, dict) and it.get('trailer')]
                            futs = [_trailerProbePool().submit(self.jsonRPC.getDuration, it.get('trailer'), None, False, False)
                                    for it in probed]
                            yt_durs = []
                            for it, f in zip(probed, futs):
                                try:    dur = f.result(timeout=30) or 0
                                except Exception: dur = 0
                                if str(it.get('trailer', '')).startswith('plugin://plugin.video.youtube'):
                                    yt_durs.append(dur)
                            self._trailerProbeResult(yt_durs)
                        except Exception as e: self.log(f"chkQUES trailer pre-probe failed: {e}", xbmc.LOGWARNING)
                        for param in batch:
                            # defer_save batches in-memory; flushTrailers writes once below
                            self.service._que(self.jsonRPC.addTrailer,5,0,0,param,defer_save=True)
                        # Write the whole batch to the trailers cache in one SQLite op.
                        self.service._que(self.jsonRPC.flushTrailers,5,0,0)
                    except Exception as e: self.log("chkQUES failed!, queuing = %s trailerQue: %s\n%s"%(len(self.service.trailerQue),param,e))
            if library: del library
        # Only keep draining while consumables remain — stop when idle.
        if self.service.hasQueued():
            self.service._que(self.chkQUES,3,30)


    def _trailerProbeResult(self, yt_durations: list) -> bool:
        """Track consecutive all-fail YouTube probe batches (bot/auth walls).

        Any success resets the streak; a full streak arms
        _trailer_pause_until so chkQUES stops invoking the YouTube addon
        against 'Sign in to confirm you're not a bot' until the pause
        expires - then one grace batch re-tests before re-arming. Returns
        True when the pause was just armed. An empty list means no YT
        trailers were probed this batch (not evidence either way)."""
        if any((d or 0) > 0 for d in yt_durations):
            self._trailer_fails = 0
            return False
        if not yt_durations: return False
        self._trailer_fails = getattr(self, '_trailer_fails', 0) + 1
        if self._trailer_fails < TRAILER_FAIL_STREAK: return False
        self._trailer_fails = 0
        self._trailer_pause_until = time.time() + TRAILER_FAIL_PAUSE
        self.log('trailer probes paused %.0fh - YouTube is blocking trailer lookups (bot/auth wall)' % (TRAILER_FAIL_PAUSE / 3600.0), xbmc.LOGWARNING)
        return True


    def chkLogoWarm(self, cursor: int = 0):
        """Background texture warmer: renders each channel's logo URL once so
        Kodi keeps a decoded copy in userdata/thumbnails - guide/OSD icons then
        appear instantly instead of fetching over HTTP on first view.

        Trampoline only: the heavy warm (texture RPCs behind the global
        API_Delay serializer) runs on a dedicated daemon thread - a JSON-RPC
        storm must never pin the priority-queue worker (chkQUES starvation).
        Self-reschedules: 30s slices while a pass is incomplete, LOGO_REFRESH
        once the whole list is warm; _logoWarm_active keeps one warm at a time."""
        try:
            # Defer during playback only: the warm runs off-queue on its own
            # daemon thread behind API_Delay, so builds don't need to starve it -
            # deferring on build meant a long build never warmed any texture and
            # guide/OSD icons kept re-fetching over HTTP on every view.
            if self.service._isPlaying():
                self.service._que(self.chkLogoWarm, 4, 120, 0, cursor)
                return
            if getattr(self, '_logoWarm_active', False):
                self.service._que(self.chkLogoWarm, 4, 60, 0, cursor)
                return
            from channels import Channels
            from resources import Resources
            urls = [c.get('logo') for c in Channels(Globals.getChannelKey()).getChannels()
                    if isinstance(c, dict) and c.get('logo')]
            if not urls:
                self.service._que(self.chkLogoWarm, 4, LOGO_REFRESH, 0)
                return
            step = 8
            start = cursor % len(urls)
            self._logoWarm_active = True

            def _warm():
                delay, nxt = LOGO_REFRESH, (start + step) % len(urls)
                try:
                    rotated = urls[start:] + urls[:start]
                    pending = Resources(self.service).precacheLogos(rotated, limit=step)
                    wrapped = (start + step) >= len(urls)
                    # 5min slices: each slice opens a hidden modal window for the
                    # warm - a 30s cadence correlated with two native Kodi crash
                    # dumps (modal-from-background-thread churn); far fewer
                    # windows at 5min keeps the feature alive safely.
                    delay = 300 if (pending or not wrapped) else LOGO_REFRESH
                    self.log('chkLogoWarm, cursor=%d pending=%d next=%ss' % (start, len(pending), delay))
                except Exception as e:
                    self.log('chkLogoWarm warm failed: %s' % e, xbmc.LOGDEBUG)
                    delay, nxt = LOGO_REFRESH, 0
                finally:
                    self._logoWarm_active = False
                    try:    self.service._que(self.chkLogoWarm, 4, delay, 0, nxt)
                    except Exception as e: self.log('chkLogoWarm requeue failed: %s' % e, xbmc.LOGDEBUG)

            Thread(target=_warm, name=f'{ADDON_ID}.logoWarm', daemon=True).start()
        except Exception as e:
            self.log('chkLogoWarm failed: %s' % e, xbmc.LOGDEBUG)
            self._logoWarm_active = False
            self.service._que(self.chkLogoWarm, 4, LOGO_REFRESH, 0)


    def setUserPath(self, old: str, new: str):
        """Copy user data folder from old path to new path."""
        self.log('setUserPath, old = %s, new = %s'%(old,new))
        if not old or not new:
            self.log('setUserPath, skipping copy (old or new is empty)')
            if new: Globals.properties.setPendingRestart()
            return
        dia = Globals.dialog.progressDialog(message='%s\n%s'%(LANGUAGE(32050),old))
        with Globals.properties.interruptActivity():
            FileAccess.copyFolder(old, new, dia)
        Globals.properties.setPendingRestart()
        Globals.dialog.progressDialog(100, dia)


    def getChannels(self) -> list:
        """Get list of configured channels."""
        return Channels(Globals.getChannelKey()).getChannels()
        
        
    def getLibrary(self, type: Optional[str] = None) -> Any:
        """Get library items for specified content type."""
        Library(service=self.service).getLibrary(type)


    def chkPVRSync(self, host=None, friendly=None) -> tuple:
        """Check if PseudoTV files are in sync with Kodi's PVR state.
        
        Pure state checker — gathers data but does NOT trigger actions.
        Returns (in_sync: bool, findings: dict) for callers to act on.
        
        findings keys:
            status        - full updatePVRStatus dict
            missing_epg   - list of channel IDs with no EPG data
            epg_expired   - list of channel IDs with EPG expiring before MIN_GUIDEDAYS
            orphan_ids    - list of XMLTV channel IDs not in local M3U
            rebuild_ids   - set of all channel IDs needing rebuild
            pvr_no_channels - bool: PVR connected but no channels loaded
        """
        if host is None: host = Globals.properties.getRemoteHost()
        if friendly is None: friendly = Globals.properties.getFriendlyName()
        findings = {'status': {}, 'missing_epg': [], 'epg_expired': [], 'orphan_ids': [], 'rebuild_ids': set(), 'pvr_no_channels': False}
        try:
            status = Globals.settings.instances.updatePVRStatus(host,friendly)
            findings['status'] = status

            m3u_synced     = status['m3u']['sync_state']    in ('fresh', 'stale')
            xmltv_synced   = status['xmltv']['sync_state']  in ('fresh', 'stale')
            has_errors     = len(status['log']['pvr_errors']) > 0
            has_channels   = status['m3u']['channels'] > 0
            has_programs   = status['xmltv']['programmes'] > 0
            pvr_connected  = status['log'].get('pvr_connected', True)
            channels_match = status['m3u']['channels'] == status['xmltv']['channels']
            in_sync        = m3u_synced and xmltv_synced and has_channels and has_programs and channels_match and not has_errors

            # Detect PVR no-channels state: PVR connected, files exist, but PVR hasn't loaded them
            pvr_has_tv = Globals.builtin.getInfoBool('Pvr.HasTVChannels')
            pvr_has_radio = Globals.builtin.getInfoBool('Pvr.HasRadioChannels')
            findings['pvr_no_channels'] = pvr_connected and not pvr_has_tv and not pvr_has_radio and has_channels
            findings['genres_exists'] = status.get('xmltv', {}).get('genres_exists', False)
            findings['genres_loaded'] = status.get('xmltv', {}).get('genres_loaded', 0)

            # rebuild_ids/EPG checks run in BOTH branches — stale guides
            # (channels whose EPG stopped hours ago) must be rebuilt even when PVR
            # is otherwise out of sync, otherwise blank guides never recover.
            rebuild_ids = set()
            rebuild_ids.update(status.get('m3u', {}).get('unloaded_by_pvr', []))
            # Channels with no EPG data — rebuild to populate guide
            missing_epg = status.get('m3u', {}).get('missing_epg', [])
            if missing_epg:
                self.log(f"chkPVRSync, {len(missing_epg)} channels with no EPG data: {missing_epg}", xbmc.LOGWARNING)
                rebuild_ids.update(missing_epg)
            findings['missing_epg'] = missing_epg
            # orphan cleanup deferred to chkPVRRefresh.resolveChannels — state checker should not write
            findings['orphan_ids'] = status.get('xmltv', {}).get('missing_from_local', [])
            # EPG coverage check — channels with stop time before MIN_GUIDEDAYS need rebuild.
            # Computed regardless of in_sync so transient PVR errors can't block stale-guide repair.
            try:
                with XMLTVS(m3u=M3U()) as epg:
                    epg_expired = []
                    min_stop = Globals._epochTime(Globals._getGMTstamp(), tz=False) + datetime.timedelta(days=int((REAL_SETTINGS.getSetting('Min_Days') or "1")))
                    min_stop_str = min_stop.strftime(DTFORMAT)
                    for ch_id, stop_ts in epg.loadStopTimes():
                        if datetime.datetime.fromtimestamp(stop_ts).strftime(DTFORMAT) < min_stop_str:
                            rebuild_ids.add(ch_id)
                            epg_expired.append(ch_id)
                    if epg_expired:
                        self.log(f"chkPVRSync, {len(epg_expired)} channels with EPG expiring before {min_stop_str}: {epg_expired}", xbmc.LOGWARNING)
                    findings['epg_expired'] = epg_expired
            except Exception as e: self.log(f"chkPVRSync, EPG expiration check error: {e}", xbmc.LOGDEBUG)
            findings['rebuild_ids'] = rebuild_ids

            if not in_sync:
                reasons = []
                if not has_channels:  reasons.append('no M3U channels')
                if not has_programs:  reasons.append('no XMLTV programmes')
                if status['m3u']['sync_state'] == 'outdated':   reasons.append('M3U outdated')
                if status['xmltv']['sync_state'] == 'outdated':  reasons.append('XMLTV outdated')
                if has_errors: reasons.append(f'{len(status["log"]["pvr_errors"])} PVR errors')
                if not pvr_connected: reasons.append('PVR client not connected')
                self.log(f"chkPVRSync, out of sync: {', '.join(reasons)}", xbmc.LOGWARNING)
            else:
                self.log(f"chkPVRSync, in sync: m3u={status['m3u']['channels']}ch, xmltv={status['xmltv']['channels']}ch/{status['xmltv']['programmes']}prog")

            return in_sync, findings
        except Exception as e:
            self.log(f"chkPVRSync, exception: {e}", xbmc.LOGDEBUG)
            return True, findings