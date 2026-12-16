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
_GUARD_LOCK        = threading.Lock()

class _BoundedOrderedDict(OrderedDict):
    """OrderedDict LRU that evicts the oldest entries to stay under a byte budget.

    Used for Properties._memory_cache so stashed window-property values (some of
    which are large dicts) can't balloon Kodi's resident set. When `owner` is
    given, the bytes are also accounted against the shared global MemoryBudget,
    so this cache combined with every other cache can never exceed the global cap.
    Accounting is kept on every put/pop/popitem/clear; the budget is a soft
    ceiling (sys.getsizeof underestimates nested containers, so trim early).
    """

    def __init__(self, max_bytes: int = 0, owner: Optional[str] = None):
        super().__init__()
        self.max_bytes = max_bytes
        self.owner     = owner
        self._bytes    = 0
        if owner:
            from cache import MemoryBudget
            MemoryBudget.instance().register(owner, max_bytes)

    @staticmethod
    def _size(value: Any) -> int:
        try: return sys.getsizeof(value)
        except Exception: return 0

    def _budget(self):
        if not self.owner: return None
        from cache import MemoryBudget
        return MemoryBudget.instance()

    def __setitem__(self, key: Any, value: Any):
        budget = self._budget()
        old = OrderedDict.get(self, key)
        old_sz = self._size(old) if old is not None else 0
        new_sz = self._size(value)
        if old_sz and budget: budget.release(self.owner, old_sz)
        if budget and not budget.acquire(self.owner, new_sz):
            if old_sz and budget: budget.acquire(self.owner, old_sz)  # restore old allocation
            return  # shared global cap reached elsewhere - refuse this stash
        self._bytes = max(0, self._bytes - old_sz + new_sz)
        OrderedDict.__setitem__(self, key, value)
        self.move_to_end(key)
        while self._bytes > self.max_bytes and len(self) > 1:
            _, oldv = OrderedDict.popitem(self, last=False)
            self._bytes -= self._size(oldv)
            if budget: budget.release(self.owner, self._size(oldv))

    def pop(self, key: Any, *args: Any) -> Any:
        old = OrderedDict.get(self, key)
        if old is not None:
            self._bytes -= self._size(old)
            b = self._budget()
            if b: b.release(self.owner, self._size(old))
        return OrderedDict.pop(self, key, *args)

    def popitem(self, last: bool = True) -> Any:
        key, value = OrderedDict.popitem(self, last=last)
        self._bytes -= self._size(value)
        b = self._budget()
        if b: b.release(self.owner, self._size(value))
        return key, value

    def clear(self):
        OrderedDict.clear(self)
        self._bytes = 0
        b = self._budget()
        if b: b.reset(self.owner)

    @property
    def membytes(self) -> int:
        return max(0, self._bytes)

class Properties(object):
    dialog = None
    def __init__(self, service: Optional[_Service] = None, winID: int = 10131):
        if service is None: service = _Service()
        self.jsonRPC    = service.jsonRPC
        self.cache      = service.cache
        self.monitor    = service.monitor
        self.winID      = winID
        self.window     = xbmcgui.Window(winID)
        self._memory_cache = _BoundedOrderedDict(PROPERTY_MEM_MAX, 'properties')
        
    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG('%s: %s'%(self.__class__.__name__,msg),level)

    def getProcessID(self) -> str:
        processID = self.getEXTProperty('%s.ProcessID'%(ADDON_ID))
        if not processID: processID = self.setProcessID()
        return processID

    def setProcessID(self) -> str:
        self._clrTrash(self.getEXTProperty('%s.ProcessID'%(ADDON_ID),None))
        return self.setEXTProperty('%s.ProcessID'%(ADDON_ID),FileAccess._getMD5(uuid4()))
        
    def _clrTrash(self, processID: Optional[str] = None):
        """Clear abandoned properties after processID change."""
        if processID:
            tmpDCT = self._getTrash()
            if processID in tmpDCT:
                self.log('_clrTrash, processID = %s'%(processID))
                tmpLST = tmpDCT.pop(processID)
                for prop in tmpLST:
                    self.clrProperty(prop)

    def _getTrash(self) -> dict:
        try:    return (FileAccess._decodeString(self.getEXTProperty('%s.TRASH'%(ADDON_ID),{})) or {})
        except Exception as e: 
            LOG('Properties: _getTrash, failed!\n%s' % e, xbmc.LOGDEBUG)
            return {}

    def _setTrash(self, key: str, processID: str):
        """Catalog instance properties that are abandoned."""
        tmpDCT = self._getTrash()
        if key not in tmpDCT.setdefault(processID,[]):
            tmpDCT.setdefault(processID,[]).append(key)
            self.setEXTProperty('%s.TRASH'%(ADDON_ID),str(FileAccess._encodeString(tmpDCT)))

    def _getKey(self, key: str, useInstance: bool = True) -> tuple:
        if not key.startswith(ADDON_ID): key = '%s.%s'%(ADDON_ID,key)
        if useInstance: 
            thid = threading.get_ident()
            pid  = self.getProcessID()
            key  = '%s.%s.%s'%(key,pid,thid)
            self._setTrash(key, pid)
            return key, thid
        return key, '-1'

    #GET
    def getProperty(self, key: str, default: str = '') -> str:
        thid = None
        try:
            key, thid = self._getKey(key)
            if key in self._memory_cache: 
                self._memory_cache.move_to_end(key)
                return self._memory_cache[key]
            value = self.window.getProperty(key)
            if not value: return default
            try: value = FileAccess._decodeString(value)
            except (ValueError, SyntaxError): pass
            self.log(f'[{self.winID}] getProperty [{thid}], key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
            self._memory_cache[key] = value
            return value
        except Exception as e: 
            self.log(f"[{self.winID}] getProperty [{thid}], failed! {e} - key = [{key}]", xbmc.LOGERROR)
            return default
            
    def getEXTProperty(self, key: str, default: Any = '') -> Any:
        try:
            if key in self._memory_cache: 
                self._memory_cache.move_to_end(key)
                return self._memory_cache[key]
            value = xbmcgui.Window(10000).getProperty(key)
            if not value: return default
            if isinstance(value, str):
                if not value.startswith(('[', '{', '(', 'True', 'False', 'None')) and not value.isdigit():
                    if not '.TRASH' in key: self.log(f'[10000] getEXTProperty, key = {key}, value = {str(value)[:128]}, type = str')
                    self._memory_cache[key] = value
                    return value
            try: value = literal_eval(value)
            except (ValueError, SyntaxError): pass
            if not '.TRASH' in key: self.log(f'[10000] getEXTProperty, key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
            self._memory_cache[key] = value
            return value
        except Exception as e: 
            self.log("[%s] getEXTProperty, failed! %s - key = %s, value = %s"%('10000', e, key, str(locals().get('value', default))[:128]), xbmc.LOGERROR)
            return default
        
    #CLEAR
    def clrProperties(self):
        self.log('clrProperties')
        self._memory_cache.clear()  # releases bytes from the shared global budget
        return self.window.clearProperties()
        
    def clrProperty(self, key: str):
        key, thid = self._getKey(key)
        self.log(f'[{self.winID}] clrProperty [{thid}], key = {key}')
        self._memory_cache.pop(key, None)
        return self.window.clearProperty(key)

    def clrEXTProperty(self, key: str):
        self.log('[%s] clrEXTProperty, key = %s'%('10000', key))
        self._memory_cache.pop(key, None)
        return xbmcgui.Window(10000).clearProperty(key)
        
    #SET
    def setProperty(self, key: str, value: Any) -> Any:
        key, thid = self._getKey(key)
        if value is None or value == '':
            self.clrProperty(key)
            return value
        try:
            encoded_str = str(FileAccess._encodeString(value))
            self.window.setProperty(key,encoded_str)
            self._memory_cache[key] = FileAccess._decodeString(encoded_str)
            self._memory_cache.move_to_end(key)
            if len(self._memory_cache) > MAX_CACHE_SIZE: oldest_key, _ = self._memory_cache.popitem(last=False)
            self.log(f'[{self.winID}] setProperty [{thid}], key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
        except Exception as e: self.log(f"[{self.winID}] setProperty [{thid}], failed! {e} - key = {key}, value = {str(value)[:128]}", xbmc.LOGERROR)
        return value
        
    def setEXTProperty(self, key: str, value: Any) -> Any:
        if value is None or value == '': return value
        self._memory_cache[key] = copy.deepcopy(value)
        self._memory_cache.move_to_end(key)
        if len(self._memory_cache) > MAX_CACHE_SIZE: oldest_key, _ = self._memory_cache.popitem(last=False)
        xbmcgui.Window(10000).setProperty(key,str(value))
        if not '.TRASH' in key: self.log(f'[10000] setEXTProperty, key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
        return value

    def setTrakt(self, state: bool = False):
        self.log('setTrakt, disable trakt = %s'%(state))
        # https://github.com/trakt/script.trakt/blob/d45f1363c49c3e1e83dabacb70729cc3dec6a815/resources/lib/kodiUtilities.py#L104
        if state: self.setEXTProperty('script.trakt.paused',state)
        else:     self.clrEXTProperty('script.trakt.paused')

    @debounceit(OSD_TIMER)
    def setPropTimer(self, key: str, state: bool = True, args: tuple = (), kwargs: dict = None) -> Any:
        if not key.startswith(ADDON_ID): key = '%s.%s'%(ADDON_ID, key)
        value = FileAccess.dumpJSON({'s': state, 'a': list(args), 'k': kwargs or {}})
        return self.setEXTProperty(key, value)

    def getPropTimer(self, key: str, state: bool = True, default: bool = False) -> tuple:
        if not key.startswith(ADDON_ID): key = '%s.%s'%(ADDON_ID, key)
        raw = self.getEXTProperty(key, default)
        if isinstance(raw, bool): return raw, [], {}
        try:
            data = FileAccess.loadJSON(raw)
            return data.get('s', default), data.get('a', []), data.get('k', {})
        except Exception:
            return raw, [], {}

    def setRemoteHost(self, value: str) -> str:
        return self.setEXTProperty('%s.Remote_Host'%(ADDON_ID),value)
        
    def getRemoteHost(self) -> str:
        remote = self.getEXTProperty('%s.Remote_Host'%(ADDON_ID))
        if not remote: remote = self.setRemoteHost('%s:%s'%(self.dialog.settings.getIP(),self.dialog.settings.getSettingInt('TCP_PORT')))
        return remote

    def setHasChannels(self, key: Optional[str] = None, channelDATA: Optional[dict] = None) -> Any:
        if key is None: key = _globals().getChannelKey()
        if channelDATA is None: channelDATA = Channels(key).channelDATA
        chanLST = self.dialog.settings.getCacheSetting('%s.has.Channels'%(ADDON_ID), default={})
        if len(channelDATA.get('channels',[])) > 0: 
            channelDATA.update({'updated': datetime.datetime.fromtimestamp(time.time()).strftime(DTFORMAT)})
            chanLST.setdefault(key,{}).update(channelDATA)
        elif key in chanLST: chanLST.pop(key)
        return self.dialog.settings.setCacheSetting('%s.has.Channels'%(ADDON_ID),chanLST,life=-1).get(key)
        
    def hasChannels(self, key: Optional[str] = None, path: Optional[str] = None) -> bool:
        if key is None: key = _globals().getChannelKey()
        if not path is None: 
            if FileAccess.exists(path): channelDATA = FileAccess.getJSON(path)
        else:                           channelDATA = self.dialog.settings.getCacheSetting('%s.has.Channels'%(ADDON_ID), default={}).get(key,{})
        return len(channelDATA.get('channels',[])) > 0
        
    def setBackup(self, key: str = CHANNEL_KEY_BACKUP, channels: Optional[list] = None) -> Any:
        backups = self.dialog.settings.getCacheSetting('%s.has.backups'%(ADDON_ID), default={})
        if channels is None: channels = Channels(key).getChannels()
        if len(channels) > 0: backups.setdefault(key,{}).update({'name':key, 'channels': channels, 'updated':(backups.get(key,{}).get('updated') or datetime.datetime.fromtimestamp(time.time()).strftime(DTFORMAT))})
        elif key in backups:  backups.pop(key)
        return self.dialog.settings.setCacheSetting('%s.has.backups'%(ADDON_ID),backups,life=-1).get(key)

    def hasBackup(self, key: str = CHANNEL_KEY_BACKUP, path: Optional[str] = None) -> Optional[dict]:
        if not path is None: 
            if FileAccess.exists(path): return FileAccess.getJSON(path)
        else:                           return self.dialog.settings.getCacheSetting('%s.has.backups'%(ADDON_ID), default={}).get(key)

    def hasBackups(self) -> bool:
        return len(list(self.dialog.settings.getCacheSetting('%s.has.backups'%(ADDON_ID), default={}).keys())) > 0

    def hasLibrary(self, type: Optional[str] = None) -> bool:
        if not type is None: return self.getEXTProperty('%s.has.%s'%(ADDON_ID,type),False)
        return any(self.getEXTProperty('%s.has.%s'%(ADDON_ID,t),False) for t in AUTOTUNE_TYPES)
        
    def setHasLibrary(self, type: str, state: bool = True) -> Any:
        return self.setEXTProperty('%s.has.%s'%(ADDON_ID,type),state)
        
    def setHasServers(self, state: bool = True) -> Any:
        return self.setEXTProperty('%s.has.Servers'%(ADDON_ID),state)
        
    def hasServers(self) -> bool:
        return self.getEXTProperty('%s.has.Servers'%(ADDON_ID),False)
        
    def setEnabledServers(self, state: bool = True) -> Any:
        return self.setEXTProperty('%s.has.Enabled_Servers'%(ADDON_ID),state)
        
    def hasEnabledServers(self) -> bool:
        return self.getEXTProperty('%s.has.Enabled_Servers'%(ADDON_ID),False)
        
    def notifyDataChanged(self, file_type: str):
        """Notify all local PseudoTV instances that data was saved."""
        try:
            friendly = self.getFriendlyName()
            self.jsonRPC.notifyAll(ADDON_NAME, {'friendly_name': friendly, 'type': file_type})
            self.log(f'notifyDataChanged, sent: {file_type} from {friendly}')
        except Exception as e:
            self.log(f'notifyDataChanged, error: {e}', xbmc.LOGDEBUG)
        
    def setPendingShutdown(self, state: bool = True) -> Any:
        return self.setEXTProperty('%s.SERVICE.pendingShutdown'%(ADDON_ID),state)
       
    def isPendingShutdown(self) -> bool:
        value = self.getEXTProperty('%s.SERVICE.pendingShutdown'%(ADDON_ID),False)
        self.clrEXTProperty(f'{ADDON_ID}.SERVICE.pendingShutdown')
        return value
        
    def setPendingRestart(self, state: bool = True) -> Any:
        return self.setEXTProperty('%s.SERVICE.pendingRestart'%(ADDON_ID),state)

    def isPendingRestart(self) -> bool:
        value = self.getEXTProperty('%s.SERVICE.pendingRestart'%(ADDON_ID),False)
        self.clrEXTProperty(f'{ADDON_ID}.SERVICE.pendingRestart')
        return value

    def setPVRReloading(self, state: bool = True) -> Any:
        """Set flag indicating a PVR backend reload cycle is in progress.
        
        Used by togglePVRBackend to prevent overlapping disable/enable cycles.
        The reload runs asynchronously via timerit, so callers check this
        flag instead of waiting for togglePVRBackend to return.
        """
        return self.setEXTProperty('%s.SERVICE.pvrReloading'%(ADDON_ID), state)

    def isPVRReloading(self) -> bool:
        """Check if a PVR backend reload cycle is currently in progress."""
        return self.getEXTProperty('%s.SERVICE.pvrReloading'%(ADDON_ID), False)

    def setLogDirty(self, state: bool = True) -> Any:
        """Mark PVR log status as needing reparse on next updatePVRStatus call."""
        return self.setEXTProperty('%s.SERVICE.logDirty'%(ADDON_ID), state)

    def isLogDirty(self) -> bool:
        """Check if PVR log needs reparse."""
        return self.getEXTProperty('%s.SERVICE.logDirty'%(ADDON_ID), False)

    @contextmanager
    def chkRunning(self, key: str) -> Iterator[bool]:
        # check-and-set is atomic and ONLY the acquirer clears -
        # the old unconditional finally-clear let a losing racer wipe the
        # winner's flag, so a third caller could enter concurrently
        # (two buildChannels loops ran at once this way, OOM-killing Kodi).
        with _GUARD_LOCK:
            acquired = not self.isRunning(key)
            if acquired: self.setRunning(key, True)
        try:
            yield not acquired
        finally:
            if acquired:
                with _GUARD_LOCK: self.setRunning(key, False)
            
    def setRunning(self, key: str, state: bool = True) -> Any:
        return self.setEXTProperty('%s.%s.Running'%(ADDON_ID,key),state)

    def isRunning(self, key: str) -> bool:
        return self.getEXTProperty('%s.%s.Running'%(ADDON_ID,key),False)

    @contextmanager
    def lockActivity(self, state: bool = True) -> Iterator[bool]:
        with _GUARD_LOCK:  # same acquire/clear race as chkRunning — only the acquirer clears
            acquired = not self.isLockActivity()
            if acquired: self.setLockActivity(True)
        try:
            yield acquired
        finally:
            if acquired:
                with _GUARD_LOCK: self.setLockActivity(False)
            
    def setLockActivity(self, state: bool = True) -> Any:
        """Context state for locking activity."""
        return self.setEXTProperty('%s.lockActivity'%(ADDON_ID),state)

    def isLockActivity(self) -> bool:
        """Context state for locking activity."""
        return self.getEXTProperty('%s.lockActivity'%(ADDON_ID),False)

    @contextmanager
    def interruptActivity(self, wait: int = -1) -> Iterator:
        """Quit background task, wait -1 runs indefinitely."""
        while not self.monitor.abortRequested() and (self.isInterruptActivity() or self.isLockActivity()) and wait > 0:
            if wait > 0: wait -= CPU_CYCLE
            if self.monitor.waitForAbort(CPU_CYCLE) or int(wait) == 0: break
        self.setPendingInterrupt(self.setInterruptActivity(True))
        try: yield
        finally: 
            self.setPendingInterrupt(self.setInterruptActivity(False))
          
    def setInterruptActivity(self, state: bool = True) -> Any:
        """Context state for interrupting activity."""
        return self.setProperty('%s.interruptActivity'%(ADDON_ID),state)
        
    def isInterruptActivity(self) -> bool:
        """Context state for interrupting activity."""
        return self.getProperty('%s.interruptActivity'%(ADDON_ID),False)

    def setPendingInterrupt(self, state: bool = True) -> Any:
        """Interrupt state."""
        return self.setEXTProperty('%s.pendingInterrupt'%(ADDON_ID),state)

    def isPendingInterrupt(self) -> bool:
        """Interrupt state."""
        return self.getEXTProperty('%s.pendingInterrupt'%(ADDON_ID),False)
        
    @contextmanager
    def suspendActivity(self, wait: int = 30) -> Iterator:
        """Pause background task, wait seconds before yielding anyway."""
        deadline = time.time() + max(wait, 0)
        while not self.monitor.abortRequested() and (self.isSuspendActivity() or self.isLockActivity()):
            if self.monitor.waitForAbort(CPU_CYCLE) or time.time() >= deadline: break
        self.setPendingSuspend(self.setSuspendActivity(True))
        try: yield
        finally: self.setPendingSuspend(self.setSuspendActivity(False))

    def setSuspendActivity(self, state: bool = True) -> Any:
        """Context state for suspend activity."""
        return self.setProperty('%s.suspendActivity'%(ADDON_ID),state)

    def isSuspendActivity(self) -> bool:
        """Context state for suspend activity."""
        return self.getProperty('%s.suspendActivity'%(ADDON_ID),False)
        
    def setPendingSuspend(self, state: bool = True) -> Any:
        """Suspend state."""
        return self.setEXTProperty('%s.pendingSuspend'%(ADDON_ID),state)
       
    def isPendingSuspend(self) -> bool:
        """Suspend state."""
        return self.getEXTProperty('%s.pendingSuspend'%(ADDON_ID),False)

    @contextmanager
    def legacy(self) -> Iterator[bool]:
        """Toggle legacy property from older pseudotv project that may still be used by third-party plugins."""
        with _GUARD_LOCK:  # same acquire/clear race as chkRunning — only the acquirer clears
            acquired = not self.isPseudoTVRunning()
            if acquired: self.setEXTProperty('PseudoTVRunning',True)
        try:
            yield acquired
        finally:
            if acquired:
                with _GUARD_LOCK: self.setEXTProperty('PseudoTVRunning',False)

    def isPseudoTVRunning(self) -> bool:
        return self.getEXTProperty('PseudoTVRunning',False)

    def getFriendlyName(self) -> str:
        friendly = self.getEXTProperty('%s.Instance_Name'%(ADDON_ID))
        if not friendly or friendly == LANGUAGE(32105):
            friendly = self.setEXTProperty('%s.Instance_Name'%(ADDON_ID), self.jsonRPC.inputFriendlyName())
        return friendly
        
    def preemptActivity(self, msg: str, func: Callable, *args: Any, **kwargs: Any) -> Any:
        """Execute a function while preempting suspend/interrupt activity states."""
        results      = None
        orgSuspend   = self.isPendingSuspend()
        orgInterrupt = self.isPendingInterrupt()
        while not self.monitor.abortRequested():
            isSuspend   = self.isPendingSuspend()
            isInterrupt = self.isPendingInterrupt()
            isBuilding  = self.isRunning('Builder.buildChannels')
            
            Dialog().notificationDialog(msg)
            self.log('preemptActivity, isInterrupt = %s, isSuspend = %s, isBuilding = %s'%(isInterrupt,isSuspend,isBuilding))
            if not isInterrupt and any((isSuspend, isBuilding)): #force interrupt.
                if isSuspend:  self.setPendingSuspend(False)   #release suspension 
                if isBuilding: self.setPendingInterrupt(True)  #interrupt building.
            elif isInterrupt and not isBuilding: self.setPendingInterrupt(False)#release interrupt.
            elif not isInterrupt and not any((isSuspend, isBuilding)):
                with self.lockActivity():
                    try: results = func(*args, **kwargs)
                    except Exception as e: self.log("preemptActivity, failed! %s"%(e), xbmc.LOGERROR)
                    break
            if self.monitor.waitForAbort(CPU_CYCLE): break
        
        self.setPendingSuspend(orgSuspend)
        self.setPendingInterrupt(orgInterrupt)
        return results

