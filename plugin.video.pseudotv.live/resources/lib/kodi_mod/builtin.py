# -*- coding: utf-8 -*-
import threading
from variables   import *
from _services   import _Service
from fileaccess  import FileAccess
from cache       import cacheit
from pool        import debounceit, timerit, poolit, threadit
from instances   import Instances
from typing      import Any, Optional, Union, Iterator, Callable

_Globals = None
def _globals() -> Any:
    global _Globals
    if _Globals is None:
        from variables import Globals as _Globals
    return _Globals

_ADDON_DATA_RE     = re.compile(r'special://profile/addon_data/(.*?)', re.IGNORECASE)
_ADDON_HOME_RE     = re.compile(r'special://home/addons/(.*?)/resources', re.IGNORECASE)
_ADDON_PROTO_RE    = re.compile(r'(.*)://(.*?)/', re.IGNORECASE)
_PROGRESS_RE       = re.compile(r'(.*?):\s+(\d+)\%', re.IGNORECASE)
_PROGRESS_THROTTLE = {}
from kodi_mod.settings   import Settings
from kodi_mod.properties import Properties
_GUARD_LOCK        = threading.Lock()

class Builtin(object):
    dialog = None
    def __init__(self, service: Optional[_Service] = None):
        if service is None: service = _Service()
        self.lock       = Lock()
        self.busy       = None
        self.jsonRPC    = service.jsonRPC
        self.cache      = service.cache
        self.monitor    = service.monitor
        
    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG('%s: %s'%(self.__class__.__name__,msg),level)
                  
    def hasPVR(self) -> bool:
        return self.getInfoBool('Pvr.HasTVChannels')
        
    def hasRadio(self) -> bool:
        return self.getInfoBool('Pvr.HasRadioChannels')

    def hasMusic(self) -> bool:
        return self.getInfoBool('Library.HasContent(Music)')
       
    def hasTV(self) -> bool:
        return self.getInfoBool('Library.HasContent(TVShows)')
      
    def hasMovie(self) -> bool:
        return self.getInfoBool('Library.HasContent(Movies)')
                
    def hasMedia(self) -> bool:
        return self.getInfoBool('Player.hasMedia')

    def hasGame(self) -> bool:
        return self.getInfoBool('Player.HasGame')

    def hasDuration(self) -> bool:
        return self.getInfoBool('Player.HasDuration')

    def hasEPG(self) -> bool:
        return self.getInfoBool('VideoPlayer.HasEpg','')

    def hasSubtitle(self) -> bool:
        return self.getInfoBool('VideoPlayer.HasSubtitles')

    def isSubtitle(self) -> bool:
        return self.getInfoBool('VideoPlayer.SubtitlesEnabled')

    def isPlaylistRandom(self) -> bool:
        return self.getInfoLabel('Playlist.Random').lower() == 'on' # Disable auto playlist shuffling if it's on
        
    def isPlaylistRepeat(self) -> bool:
        return self.getInfoLabel('Playlist.IsRepeat').lower() == 'true' # Disable auto playlist repeat if it's on #todo

    def isPaused(self) -> bool:
        return self.getInfoBool('Player.Paused')
                
    def isRecording(self) -> bool:
        return self.getInfoBool('Pvr.IsRecording')
        
    def isScanning(self) -> bool:
        return (self.getInfoBool('Library.IsScanningVideo') & self.getInfoBool('Library.IsScanningMusic'))
          
    def isSettingsOpened(self) -> bool:
        return any((self.getInfoBool('Window.IsVisible(addonsettings)'),self.getInfoBool('Window.IsVisible(selectdialog)')))

    def isPlaying(self) -> bool:
        return self.getInfoBool('Player.Playing')

    def isPVRPlaying(self) -> bool:
        return any((self.getInfoBool('Pvr.IsPlayingTv'),self.getInfoBool('Pvr.IsPlayingRadio'),self.getInfoBool('Pvr.IsPlayingRecording'),self.getInfoBool('Pvr.IsPlayingActiveRecording')))

    def isBusyDialog(self) -> bool:
        return any((self.dialog.properties.isRunning('BUSY_OVERLAY'),self.getInfoBool('Window.IsActive(busydialognocancel)'),self.getInfoBool('Window.IsActive(busydialog)')))
       
    def _isScanning(self) -> bool:
        return (self.getInfoBool('Library.IsScanningVideo') &  self.getInfoBool('Library.IsScanningMusic'))

    def _isSettingsOpened(self) -> bool:
        return any((self.getInfoBool('Window.IsVisible(addonsettings)'), self.getInfoBool('Window.IsVisible(selectdialog)')))

    def closeBusyDialog(self):
        if hasattr(self.busy, 'close'):
            self.busy = self.busy.close()
        elif self.getInfoBool('Window.IsActive(busydialognocancel)'):
            self.executebuiltin('Dialog.Close(busydialognocancel)')
        elif self.getInfoBool('Window.IsActive(busydialog)'):
            self.executebuiltin('Dialog.Close(busydialog)')

    @contextmanager
    def busyDialog(self, cancel: bool = False, lock: bool = False) -> Iterator:
        if not self.isBusyDialog() and not cancel:
            try: 
                if self.busy is None:
                    from overlay import Busy
                    try:               self.busy = Busy(BUSY_XML, ADDON_PATH, "default", isLocked=lock)
                    except Exception:  self.busy = None
                    finally:
                        if hasattr(self.busy, 'show'): 
                            self.busy.show()
                elif cancel and hasattr(self.busy, 'close'):
                    self.busy = self.busy.close()
                yield
            finally:
                if hasattr(self.busy, 'close'):
                    self.busy = self.busy.close()
        else: yield

    busy_dialog = busyDialog
    @contextmanager
    def _locked(self, timeout: float = 3.0):
        """Acquire the Kodi API lock with a timeout so one stuck GUI call can't
        wedge every other thread (HTTP endpoints included) forever. Yields False
        and skips the body when the lock can't be obtained in time."""
        acquired = self.lock.acquire(timeout=timeout)
        if not acquired:
            self.log('_locked, lock busy for %.1fs, returning degraded result' % timeout, xbmc.LOGWARNING)
        try:
            yield acquired
        finally:
            if acquired:
                self.lock.release()

    def getIdle(self) -> int:
        with self._locked() as ok:
            if not ok: return 0
            try:              return int(xbmc.getGlobalIdleTime() or '0')
            except Exception: return 0
            
    def getInfoLabel(self, key: str, default: str = '', retries: int = 5) -> str:
        with self._locked() as ok:
            if not ok: return default
            value   = None
            pattern = r"^[a-zA-Z0-9]+\.[a-zA-Z0-9]+(?:\(.*\))?$"
            if re.match(pattern, key):
                for attempt in range(retries):
                    value = xbmc.getInfoLabel(key)
                    if value != "Busy": break
                    self.log('getInfoLabel, key = %s, busy (attempt %d/%d)'%(key,attempt+1,retries))
                    if self.monitor.waitForAbort(0.5): break
                self.log('getInfoLabel, key = %s, value = %s'%(key,value))
            else: self.log('getInfoLabel failed!, key = %s'%(key))
            return (value or default)

    def getInfoBool(self, key: str) -> bool:
        with self._locked() as ok:
            if not ok: return False
            value   = False
            pattern = r"^[a-zA-Z0-9]+\.[a-zA-Z0-9]+(?:\(.*\))?$"
            if re.match(pattern, key):
                value = xbmc.getCondVisibility(key)
                self.log('getInfoBool, key = %s, value = %s'%(key,value))
            else: self.log('getInfoBool failed!, key = %s'%(key))
            return value or False
        
    def executewindow(self, key: str, wait: bool = False, delay: bool = False, condition: Optional[Callable] = None) -> Any:
        with self._locked() as ok:
            if not ok: return False
            return self.executebuiltin(key,wait,delay,condition)
        
    def executebuiltin(self, key: str, wait: bool = False, delay: Optional[float] = None, condition: Optional[Callable] = None) -> Any:
        if not condition is None and not condition(): return False
        with self._locked() as ok:
            if not ok: return False
            self.log('executebuiltin, key = %s, wait = %s, delay = %s, condition = %s):'%(key,wait,delay,condition))
            if delay is None: return xbmc.executebuiltin('%s'%(key),wait)
            return timerit(xbmc.executebuiltin)(delay,*(key,wait,None,condition))
        
    def executescript(self, path: str, condition: Optional[Callable] = None) -> bool:
        if not condition is None and not condition(): return False
        with self._locked() as ok:
            if not ok: return False
            self.log('executescript, path = %s'%(path))
            xbmc.executescript('%s'%(path))
            return True

    def executeJSONRPC(self, request: dict) -> str:
        with self._locked() as ok:
            if not ok: return ''
            response = xbmc.executeJSONRPC(FileAccess.dumpJSON(request))
            self.log('executeJSONRPC\nrequest = %s'%(request))
        # Throttle outside the lock: the RPC itself can block when Kodi's JSON-RPC
        # worker is busy (e.g. EPG grid render), so holding the lock across the
        # API_Delay sleep would wedge every other Builtin caller.
        self.monitor.waitForAbort(float(_globals().settings.getSetting('API_Delay')))
        return response
    
    def getResolution(self) -> tuple:
        # Kodi positions ALL controls (XML and dynamic) in the skin's GUI
        # DESIGN space - the renderer scales that to the real output. Math on
        # System.ScreenResolution (display mode, e.g. "1280x720 - Windowed")
        # double-scales and dropped the channel bug mid-screen. Fullscreen
        # video window size IS the GUI space; 1080i is the standard fallback.
        try:
            win = xbmcgui.Window(12005)
            w, h = win.getWidth(), win.getHeight()
            if w > 0 and h > 0: return (w, h), ''
        except Exception:
            pass
        return (1920, 1080), ''

    def parseKodiLog(self, lines: int = 500) -> dict:
        """Parse Kodi log file into a compact, deduped snapshot for the UI.

        Returns:
            project : addon log lines as '[HH:MM:SS] [LEVEL] message' (prefix stripped)
            errors  : error/fatal lines (addon + system), deduped
            system  : environment info
            summary : accurate error/warning counts + last modified
        """
        log_path = FileAccess.translatePath('special://logpath/kodi.log')
        result = {'project': [], 'errors': [], 'system': {}, 'summary': {}}
        if not FileAccess.exists(log_path):
            self.log('parseKodiLog, log file not found: %s' % log_path, xbmc.LOGWARNING)
            return result
        try:
            with FileAccess.open(log_path, 'r') as fle:
                all_lines = fle.readlines()[-lines:]
        except Exception as e:
            self.log('parseKodiLog, failed to read log: %s' % e, xbmc.LOGERROR)
            return result

        line_re = re.compile(r'^(?:\d{4}-\d{2}-\d{2} )?(\d{2}:\d{2}:\d{2})\.\d{3}\s+T:\d+\s+(\w+)\s+<[^>]*>:\s?(.*)$')
        ansi_re = re.compile(r'\x1b\[[0-9;]*m')
        # Redact secrets before they reach the UI / forum posts
        uuid_re  = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.IGNORECASE)
        bearer_re = re.compile(r'Bearer\s+\S+')
        # Log lines read '{ADDON_ID}-{ADDON_VERSION}-{Module}: msg' — strip the
        # addon id + version prefix so the module/message remains.
        project_prefix = re.compile(r'^%s-%s-' % (re.escape(ADDON_ID), re.escape(ADDON_VERSION)))
        level_short = {'debug': 'DBG', 'info': 'INF', 'notice': 'NTF', 'warning': 'WRN',
                       'error': 'ERR', 'severe': 'SEV', 'fatal': 'FTL'}
        proj_seen, err_seen = set(), set()
        proj, errs = [], []
        err_total = warn_total = 0

        for raw in all_lines:
            line = ansi_re.sub('', raw.strip())
            if not line:
                continue
            line = uuid_re.sub('[REDACTED-UUID]', line)
            line = bearer_re.sub('Bearer [REDACTED]', line)
            m = line_re.match(line)
            if m:
                ts, lvl, msg = m.groups()
                lvl = lvl.lower()
            else:
                ts, lvl, msg = None, 'info', line
            tag = level_short.get(lvl, '???')
            if lvl in ('error', 'severe', 'fatal'):
                err_total += 1
            elif lvl == 'warning':
                warn_total += 1

            is_addon = project_prefix.search(msg)
            if is_addon:
                msg = project_prefix.sub('', msg, count=1)
                entry = '[%s] [%s] %s' % (ts or '--:--:--', tag, msg)
                if entry not in proj_seen:
                    proj_seen.add(entry)
                    proj.append(entry)
                if lvl in ('error', 'severe', 'fatal'):
                    if entry not in err_seen:
                        err_seen.add(entry)
                        errs.append(entry)
            elif lvl in ('error', 'severe', 'fatal'):
                entry = '[%s] [%s] %s' % (ts or '--:--:--', tag, msg[-220:])
                if entry not in err_seen:
                    err_seen.add(entry)
                    errs.append(entry)

        result['project'] = proj[-300:]
        result['errors'] = errs[-200:]
        result['system'] = {
               'version': ADDON_VERSION,
               'build': self.getInfoLabel('System.BuildVersion'),
               'os': self.getInfoLabel('System.OSVersionInfo'),
               'memory_free': self.getInfoLabel('System.FreeMemory'),
               'cpu_count': os.cpu_count(),
               'python': platform.python_version(),
               'platform': platform.machine(),
               'log_path': log_path,
               'log_lines': len(all_lines)
               }

        result['summary'] = {
               'project_logs': len(proj),
               'total_errors': err_total,
               'total_warnings': warn_total,
               'error_lines': len(errs),
               'last_modified': datetime.datetime.fromtimestamp(os.path.getmtime(log_path)).strftime(DTFORMAT) if FileAccess.exists(log_path) else None
               }
        self.log('parseKodiLog, project=%d, errors=%d, warnings=%d, lines=%d' % (len(proj), err_total, warn_total, len(all_lines)))
        return result

