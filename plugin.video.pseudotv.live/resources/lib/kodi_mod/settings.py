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
_GUARD_LOCK        = threading.Lock()

class Settings(object):
    dialog = None
    def __init__(self, service: Optional[_Service] = None):
        if service is None: service = _Service()
        self.cache     = service.cache
        self.jsonRPC   = service.jsonRPC
        self.monitor   = service.monitor
        self.instances = Instances(settings=self)
        
    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG('%s: %s'%(self.__class__.__name__,msg),level)
        
    def _getRealSettings(self, id: str = ADDON_ID) -> Any:
        # Fresh handle per access (forum thread 356746): an Addon object snapshots
        # settings when constructed. With <reuselanguageinvoker> that object lives
        # for the whole invoker session, so (a) reads never see settings changed
        # via Kodi's settings dialog, and (b) ANY setSetting through it flushes the
        # stale snapshot over settings.xml, reverting the newer changes - the old
        # "Enable_Autotune turns back on" bug. Callers use the handle transiently
        # (read-now / write-one-key-now), so no two live handles ever diverge.
        return xbmcaddon.Addon(id=id)

    #GET
    def _getSetting(self, func: Callable, key: str) -> Any:
        # Cache reads with a short TTL — Builder/Rules/Resources constructors read
        # dozens of settings each, and every getSetting hits Kodi's C++ API.
        import sys
        _SETTINGS_CACHE = sys.modules['constants']._SETTINGS_CACHE
        _SETTINGS_CACHE_TTL = sys.modules['constants']._SETTINGS_CACHE_TTL
        _now = time.time()
        cache_key = (getattr(func, '__name__', 'getSetting'), key)  # type-safe: getSetting vs getSettingBool differ
        cached = _SETTINGS_CACHE.get(cache_key)
        if cached and (_now - cached[1]) < _SETTINGS_CACHE_TTL:
            return cached[0]
        try: 
            value = func(key)
            _SETTINGS_CACHE[cache_key] = (value, _now)
            if len(_SETTINGS_CACHE) > SETTINGS_CACHE_MAX:  # bound unbounded growth
                _SETTINGS_CACHE.clear()
            _LOG_SETTINGS = sys.modules['constants']._LOG_SETTINGS
            if _LOG_SETTINGS['enable']:
                self.log(f'[{ADDON_ID}] {func.__name__}, key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
            return value
        except Exception:
            # Kodi 22 Beta's CAddonSettings model can lose a setting's type
            # (throws "Invalid setting type" despite a valid settings.xml). Coerce the
            # string form instead of surfacing the error each read. Upstream Kodi fix
            # is the real cure; this keeps the addon working meanwhile.
            try:
                raw = self._getRealSettings().getSetting(key)
                if raw in (None, ''):
                    # empty/unknown value -> safe typed default so callers get a
                    # usable result instead of None; avoids per-read log spam.
                    if   cache_key[0] == 'getSettingBool':   value = False
                    elif cache_key[0] == 'getSettingInt':    value = 0
                    elif cache_key[0] == 'getSettingNumber': value = 0.0
                    else: value = ''
                elif cache_key[0] == 'getSettingBool':   value = str(raw).lower() == 'true'
                elif cache_key[0] == 'getSettingInt':    value = int(float(raw))
                elif cache_key[0] == 'getSettingNumber': value = float(raw)
                else: value = str(raw)
                _SETTINGS_CACHE[cache_key] = (value, _now)
                return value
            except Exception as e:
                self.log("_getSetting, failed! %s - key = %s"%(e,key), xbmc.LOGERROR)
      
    def getSetting(self, key: str) -> str:
        return self._getSetting(self._getRealSettings().getSetting,key)
       
    def getSettingBool(self, key: str) -> bool:
        return self._getSetting(self._getRealSettings().getSettingBool,key)

    def getSettingInt(self, key: str) -> int:
        return self._getSetting(self._getRealSettings().getSettingInt,key)
              
    def getSettingNumber(self, key: str) -> float:
        return self._getSetting(self._getRealSettings().getSettingNumber,key)
        
    def getSettingString(self, key: str) -> str:
        return self._getSetting(self._getRealSettings().getSettingString,key)
        
    def getSettingFloat(self, key: str) -> float:
        return float(self.getSetting(key))
              
    def getSettingList(self, key: str) -> list:
        return [value for value in self.getSetting(key).split('|')]
       
    def getSettingBoolList(self, key: str) -> list:
        return [value.lower() == "true" for value in self.getSetting(key).split('|')]
        
    def getSettingIntList(self, key: str) -> list:
        return [int(value) for value in self.getSetting(key).split('|') if isinstance(value,int)]
        
    def getSettingNumberList(self, key: str) -> list:
        return [literal_eval(value) for value in self.getSetting(key).split('|')]

    def getSettingFloatList(self, key: str) -> list:
        return [float(value) for value in self.getSetting(key).split('|') if isinstance(value,float)]
        
    def getSettingDict(self, key: str) -> dict:
        return FileAccess._decodeString(self.getSetting(key))
       
    def getCacheSetting(self, key: str, checksum: Optional[str] = None, default: Any = None) -> Any:
        if checksum is None: checksum = ADDON_VERSION
        value = self.cache.get(key, checksum)
        self.log(f'[{ADDON_ID}] getCacheSetting, key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
        # Only a None from Cache.get means "absent" (miss/expired/checksum-mismatch).
        # A legitimately cached 0/False/[]/'' must come back as itself, not default.
        return default if value is None else value
        
    def getEXTSetting(self, id: str, key: str) -> str:
        value = xbmcaddon.Addon(id).getSetting(key)
        self.log(f'[{ADDON_ID}] getEXTSetting, key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
        return value
        
    #CLR
    def clrCacheSetting(self, key: str):
        self.cache.clear(key)
    
    #SET
    def _setSetting(self, func: Callable, key: str, value: Any):
        try:
            # Skip a write Kodi already holds. setSetting() rewrites ALL of
            # settings.xml, and a reader parsing that file mid-write is what the
            # "failed to load addon settings" bursts were - ~9 of the 10 settings
            # writes in a run were no-ops (Remote_*, Select_server, Update_Status).
            # Read from the same transient handle this call is about to write
            # through (_getRealSettings: fresh Addon, read-now/write-one-key),
            # never the TTL read cache, so a stale cache cannot skip a write that
            # is still needed. Uncertain (read failed, or func is not a handle's
            # bound method) -> fall through and write, the old behaviour.
            try:
                owner = getattr(func, '__self__', None)
                stored = str(owner.getSetting(key)) if hasattr(owner, 'getSetting') else None
            except Exception:
                stored = None
            if stored is not None:
                same = str(value).lower() == stored.lower() if isinstance(value, bool) else str(value) == stored
                if same:
                    self.log(f'[{ADDON_ID}] {func.__name__}, key = {key} unchanged; write skipped')
                    return
            func(key, value)
            # Invalidate the read cache so subsequent reads see the new value.
            import sys
            _SETTINGS_CACHE = sys.modules['constants']._SETTINGS_CACHE
            for cache_key in [k for k in _SETTINGS_CACHE if k[1] == key]:
                _SETTINGS_CACHE.pop(cache_key, None)
            self.log(f'[{ADDON_ID}] {func.__name__}, key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
        except Exception as e: self.log("_setSetting, failed! %s - key = %s"%(e,key), xbmc.LOGERROR)
            
    def setSetting(self, key: str, value: str = "") -> str:
        self._setSetting(self._getRealSettings().setSetting,key,str(value))
        return value
            
    def setSettingBool(self, key: str, value: bool):
        return self._setSetting(self._getRealSettings().setSettingBool,key,value)
        
    def setSettingInt(self, key: str, value: int):
        return self._setSetting(self._getRealSettings().setSettingInt,key,value)
                   
    def setSettingNumber(self, key: str, value: float):
        return self._setSetting(self._getRealSettings().setSettingNumber,key,value)
        
    def setSettingString(self, key: str, value: str):
        return self._setSetting(self._getRealSettings().setSettingString,key,value)

    def setSettingBoolList(self, key: str, value: list) -> str:
        return self.setSetting(key,('|').join(value))
        
    def setSettingIntList(self, key: str, value: list) -> str:
        return self.setSetting(key,('|').join(value))
         
    def setSettingNumberList(self, key: str, value: list) -> str:
        return self.setSetting(key,('|').join(value))
        
    def setSettingList(self, key: str, values: list) -> str:
        return self.setSetting(key,('|').join(values))
                   
    def setSettingFloat(self, key: str, value: float) -> str:
        return self.setSetting(key,value)
        
    def setSettingDict(self, key: str, values: dict) -> str:
        return self.setSetting(key,FileAccess._encodeString(values))
            
    def setCacheSetting(self, key: str, value: Any = None, checksum: Optional[str] = None, life: datetime.timedelta = datetime.timedelta(days=28)) -> bool:
        if checksum is None: checksum = ADDON_VERSION
        self.log(f'[{ADDON_ID}] setCacheSetting, key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
        return self.cache.set(key, value, checksum, life)
  
    def setEXTSetting(self, id: str, key: str, value: str):
        self.log(f'[{ADDON_ID}] setEXTSetting, key = {key}, value = {str(value)[:128]}, type = {type(value).__name__}')
        return xbmcaddon.Addon(id).setSetting(key,value)

    @cacheit(expiration=datetime.timedelta(minutes=15))
    def getIP(self, default: str = '0.0.0.0') -> str:
        IP = (xbmc.getIPAddress() or gethostbyname(gethostname()) or default)
        self.log('getIP, IP = %s'%(IP))
        return IP
    
    def hasAddon(self, id: str, install: Optional[bool] = None, enable: Optional[bool] = None, force: Optional[bool] = None, notify: bool = False) -> bool:
        def __getIDbyPath(url: str) -> str:
            try:
                if   url.startswith('special://profile/addon_data/'):      return _ADDON_DATA_RE.search(url).group(1)
                elif url.startswith('special://home/addons/'):             return _ADDON_HOME_RE.search(url).group(1)
                elif url.startswith(('plugin://','resource://','pvr://')): return _ADDON_PROTO_RE.search(url).group(2)
            except Exception as e: self.log('__getIDbyPath regex failed: %s' % e, xbmc.LOGDEBUG)
            return url
            
        def __hasADDON(id: str) -> bool:
            if not id: return False
            hasAddon  = self.dialog.builtin.getInfoBool('System.HasAddon(%s)'%(id))
            isEnabled = self.dialog.builtin.getInfoBool('System.AddonIsEnabled(%s)'%(id))
            self.log(f'[{id}] hasAddon = {hasAddon}, isEnabled = {isEnabled}, Kodi Override = {bypass}')
            if hasAddon:
                if isEnabled: return True
                elif enable:
                    if not force:
                        if not self.dialog.yesnoDialog(message=LANGUAGE(32156).format(name=id)):
                            self.log('[%s] hasAddon, (Not Enabled!)'%(id))
                            return isEnabled
                    # wait=False - EnableAddon(pvr.*) with wait=True holds
                    # this lock while Kodi's main thread enables the PVR client, whose
                    # callbacks re-enter the same lock: deadlock. Enable proceeds
                    # async; callers only re-check HasAddon, and PVR readiness is
                    # polled elsewhere (togglePVRBackend phase 2).
                    self.dialog.builtin.executebuiltin(f'EnableAddon({id})',wait=False)
                elif notify: self.dialog.notificationDialog(LANGUAGE(32264).format(name=id))
            elif install:
                # wait=False - a blocking InstallAddon wedged the builtin
                # lock, CustomQueue and HTTP when no repo could satisfy a binary
                # addon; callers already tolerate the False re-check below.
                self.dialog.builtin.executebuiltin(f'InstallAddon({id})',wait=False)
            elif notify:  self.dialog.notificationDialog(LANGUAGE(32034).format(name=id))
            return self.dialog.builtin.getInfoBool(f'System.HasAddon({id})')
        
        bypass = self.getSettingBool('Enable_Kodi_Access')
        if install is None: install = bypass
        if enable  is None: enable  = bypass
        if force   is None: force   = bypass
        if '://' in id: id = __getIDbyPath(id)
        return __hasADDON(id)
            
    @cacheit(expiration=datetime.timedelta(minutes=15))
    def getAddonDetails(self, id: str = ADDON_ID) -> dict:
        try:
            if not id: raise Exception("Missing ID")
            addon = xbmcaddon.Addon(id)
            properties = ['name', 'version', 'summary', 'description', 'path', 'author', 'icon', 'disclaimer', 'fanart', 'changelog', 'id', 'profile', 'stars', 'type']
            return dict([(property,addon.getAddonInfo(property)) for property in properties])
        except Exception:
            return self.jsonRPC.getAddonDetails(id)

    def getMYUUID(self) -> str:
        def __genUUID(seed: Optional[str] = None) -> str:
            if seed:
                m = hashlib.md5()
                m.update(seed.encode(DEFAULT_ENCODING))
                return str(UUID(m.hexdigest()))
            return str(uuid1(clock_seq=70420))
            
        friendly = self.dialog.properties.getFriendlyName()
        uuid = self.getCacheSetting('MY_UUID', checksum=friendly, default=None)
        if not uuid: uuid = self.setCacheSetting('MY_UUID', __genUUID(seed=self.dialog.properties.getFriendlyName()), checksum=friendly)
        return uuid

    def getBonjour(self) -> dict:
        def __getResumeURLs(remote: str) -> list:
            keys = self.getCacheSetting(RESUME_INDEX, FileAccess._getMD5(RESUME_INDEX), default={})
            return ['http://%s/filelist/%s'%(remote,key) for key in keys]
            
        host    = self.dialog.properties.getRemoteHost()
        payload = {'id'       :ADDON_ID,
                   'host'     :host,
                   'uuid'     :self.getMYUUID(),
                   'name'     :self.dialog.properties.getFriendlyName(),
                   'version'  :ADDON_VERSION,
                   'machine'  :platform.machine(),
                   'platform' :self.dialog.builtin.getInfoLabel('System.OSVersionInfo',retries=3),
                   'build'    :self.dialog.builtin.getInfoLabel('System.BuildVersion',retries=3),
                   'python'   :platform.python_version(),
                   'remotes'  : {'m3u'     :'http://%s/%s'%(host,M3UFLE),
                                 'xmltv'   :'http://%s/%s'%(host,XMLTVFLE),
                                 'genre'   :'http://%s/%s'%(host,GENREFLE),
                                 'seasons' :'http://%s/%s'%(host,SEASONFLE),
                                 'holidays':'http://%s/%s'%(host,HOLIDAYFLE),
                                 'bonjour' :'http://%s/api/%s'%(host,BONJOURFLE),
                                 'servers' :'http://%s/api/%s'%(host,SERVERFLE),
                                 'library' :'http://%s/api/%s'%(host,LIBRARYFLE),
                                 'channels':'http://%s/api/%s'%(host,CHANNELFLE),
                                 'pvr'     :'http://%s/api/%s'%(host,PVRFLE),
                                 'logs'    :'http://%s/api/%s'%(host,LOGSFLE),
                                 'resume'  : __getResumeURLs(host)},
                                 'settings' : {'Resource_Logos'    :self.getSetting('Resource_Logos').split('|'),
                                  'Resource_Bumpers'  :self.getSetting('Resource_Bumpers').split('|'),
                                  'Resource_Ratings'  :self.getSetting('Resource_Ratings').split('|'),
                                  'Resource_Adverts'  :self.getSetting('Resource_Adverts').split('|'),
                                  'Resource_Trailers' :self.getSetting('Resource_Trailers').split('|')}}
                   
        # MD5 from stable fields only (exclude volatile 'md5', 'updated', 'resume')
        payload['md5']     = FileAccess._getMD5(FileAccess.dumpJSON({k: v for k, v in payload.items() if k not in ('md5', 'updated')}))
        payload['updated'] = datetime.datetime.fromtimestamp(time.time()).strftime(DTFORMAT)
        self.log("getBonjour:\npayload = %s"%(payload))
        return payload

    @cacheit(expiration=datetime.timedelta(minutes=5))
    def getPayload(self, inclDebug: bool=False):
        self.log("getPayload, inclDebug! %s"%(inclDebug))
        def __getMeta(payload):
            from m3u         import M3U
            from xmltvs      import XMLTVS
            from library     import Library
            from multiroom   import Multiroom
            xmltv = XMLTVS()
            payload.pop('updated')
            payload.pop('md5')
            payload['m3u'] = M3U().getM3U()
            stations = xmltv.getChannels()
            recordings = xmltv.getRecordings()
            payload['xmltv']   = {'stations'  :[{'id':station.get('id'),'display-name':station.get('display-name',[['','']])[0][0],'icon':station.get('icon',[{'src':LOGO}])[0].get('src',LOGO)} for station in stations],
                                  'recordings':[{'id':recording.get('id'),'display-name':recording.get('display-name',[['','']])[0][0],'icon':recording.get('icon',[{'src':LOGO}])[0].get('src',LOGO)} for recording in recordings], 
                                  'programmes':[{'id':key,'end-time':_globals()._epochTime(time.time(),tz=False).strftime(DTFORMAT)} for key, value in list(dict(xmltv.loadStopTimes()).items())]}
            payload['library'] = Library().getLibrary()
            payload['servers'] = Multiroom().serverData
            del xmltv
            return payload

        payload = __getMeta(self.getBonjour())
        if inclDebug: payload['debug'] = FileAccess.loadJSON(self.property.getProperty('debug.log')).get('DEBUG',{})
        payload['updated'] = datetime.datetime.fromtimestamp(time.time()).strftime(DTFORMAT)
        payload['md5']     = FileAccess._getMD5(FileAccess.dumpJSON(payload))
        return payload

    @cacheit(expiration=datetime.timedelta(minutes=5))
    def getPayloadUI(self):
        return self.getPayload(inclDebug=True)

    def hasAutotuned(self) -> bool:
        return self.dialog.properties.setProperty('has.Autotuned',self.getCacheSetting('has.Autotuned', default=False))
        
    def setAutotuned(self, state: bool = True) -> bool:
        return self.dialog.properties.setProperty('has.Autotuned',self.setCacheSetting('has.Autotuned', state, life=datetime.timedelta(days=MAX_GUIDEDAYS)))

    def getPVRSettings(self, instanceName: str = ADDON_NAME):
        settings  = self.instances.getSettings(instanceName)
        nsettings = {'kodi_addon_instance_name'   :'',
                     'kodi_addon_instance_enabled':'',
                     'm3uPathType'                :'',
                     'm3uPath'                    :'',
                     'm3uCache'                   :'',
                     'epgPathType'                :'',
                     'epgPath'                    :'',
                     'epgCache'                   :'',
                     'genresPathType'             :'',
                     'genresPath'                 :'',
                     'logoPathType'               :'',
                     'logoPath'                   :''}
        settings.update(self.instances.IPTV_SIMPLE_SETTINGS())
        settings.update(nsettings)
        return settings.copy()

    def setPVRPath(self, path: str, instanceName: str = ADDON_NAME):
        settings  = self.instances.getSettings(instanceName)
        nsettings = {'kodi_addon_instance_name'   : '%s - %s'%(ADDON_NAME,instanceName),
                     'kodi_addon_instance_enabled':'true',
                     'm3uPathType'                :'0',
                     'm3uPath'                    :os.path.join(path,M3UFLE),
                     'm3uCache'                   :'false',
                     'epgPathType'                :'0',
                     'epgPath'                    :os.path.join(path,XMLTVFLE),
                     'epgCache'                   :'false',
                     'genresPathType'             :'0',
                     'genresPath'                 :os.path.join(path,GENREFLE),
                     'logoPathType'               :'0',
                     'logoPath'                   :os.path.join(path,'logos')}
        settings.update(self.instances.IPTV_SIMPLE_SETTINGS())
        settings.update(nsettings)
        if self.chkPVRChanges(instanceName, settings.copy()):
            self.log('[%s] setPVRPath, %s settings = %s'%(PVR_CLIENT_ID, instanceName, nsettings))
            return self.instances.setSettings(instanceName, settings)
        
    def setPVRLocal(self, host: str, instanceName: str = ADDON_NAME):
        settings  = self.instances.getSettings(instanceName)
        nsettings = {'kodi_addon_instance_name'   : '%s - %s'%(ADDON_NAME,instanceName),
                     'kodi_addon_instance_enabled':'true',
                     'm3uPathType'                :'1',
                     # 'm3uUrl'                     :'http://%s/%s.%s'%(host,M3UFLE,processID),
                     'm3uUrl'                     :'http://%s/%s'%(host,M3UFLE),
                     'm3uCache'                   :'false',
                     'epgPathType'                :'1',
                     'epgUrl'                     :'http://%s/%s'%(host,XMLTVFLE),
                     'epgCache'                   :'false',
                     'genresPathType'             :'1',
                     'genresUrl'                  :'http://%s/%s'%(host,GENREFLE),
                     'logoPathType'               :'1',
                     'logoBaseUrl'                :'http://%s/logos'%(host)}
        settings.update(self.instances.IPTV_SIMPLE_SETTINGS())
        settings.update(nsettings)
        if self.chkPVRChanges(instanceName, settings.copy()):
            self.log('[%s] setPVRLocal, %s settings = %s'%(PVR_CLIENT_ID, instanceName, nsettings))
            return self.instances.setSettings(instanceName, settings)
       
    def chkPVRChanges(self, instanceName: str = ADDON_NAME, nsettings: dict = None, prompt: Optional[bool] = None) -> bool:
        if nsettings is None:
            nsettings = {}
        if prompt is None: prompt = not bool(self.getSettingBool('Enable_Kodi_Access'))
        changes = []
        if self.instances.hasPVRInstance(instanceName):
            xsettings = self.instances.getSettings(instanceName)
            for setting, value in list(nsettings.items()):
                if    str(value).lower() == str(xsettings.get(setting,'')).lower(): nsettings.pop(setting)
                else: changes.append('%s: [COLOR=dimgray][B]%s[/B][/COLOR] => [COLOR=green][B]%s[/B][/COLOR]'%(setting,str(xsettings.get(setting)),str(value)))

        if len(nsettings) > 0:
            if prompt:
                self.dialog.textviewer('%s\n\n%s'%(LANGUAGE(32035).format(name=PVR_CLIENT_NAME),'[CR]'.join(changes)))
                if not self.dialog.yesnoDialog((LANGUAGE(32036).format(name=addon.getAddonInfo('name')))):
                    self.dialog.notificationDialog(LANGUAGE(32046))
                    return False
            self.log('[%s] chkPVRChanges, instanceName = %s, prompt = %s, changes = %s'%(PVR_CLIENT_ID,instanceName,prompt,nsettings))
            return True
        self.log('[%s] chkPVRChanges, no changes detected!'%(PVR_CLIENT_ID))
        return False

    def getCurrentSettings(self) -> dict:
        # API key excluded — this is served on unauthenticated GET /api/settings
        settings = ['User_Folder', 'Debug_Enable', 'TCP_PORT', 'Enable_Autotune', 'Enable_Kodi_Access']
        return dict([(setting,self.getSetting(setting)) for setting in settings])
              
    def restoreSettings(self, settings: dict = None) -> bool:
        if settings is None:
            settings = {}
        return any(self.setSetting(k,v) for k,v in list(settings.items()))

    def getFileCRC(self, file: str) -> bool:
        try:
            with FileAccess.stream(file, 'r') as fle:
                crc = binascii.crc32(fle.read().encode(DEFAULT_ENCODING))
        except Exception as e:
            self.log("getFileCRC, failed! %s %s"%(file,e), xbmc.LOGERROR)
            return False
        name  = 'getFileCRC.%s'%(FileAccess._getMD5(file))
        cache = self.getCacheSetting(name, checksum=crc)
        if not cache or cache != crc:
            self.setCacheSetting(name, crc, checksum=crc)
            return True
        return False


    def getStringCRC(self, key: str, data: str) -> bool:
        """True when data changed since last seen under a stable caller key.

        Mirrors getFileCRC for content that has no file to read - notably inline
        DXSP channels (videodb://...?xsp={json}), where the ?xsp= payload IS the
        playlist definition. Keyed by a stable id because the data itself is the
        varying half, so keying by content would never compare against the old one.
        """
        try:
            crc = binascii.crc32(data.encode(DEFAULT_ENCODING))
        except Exception as e:
            self.log("getStringCRC, failed! %s %s"%(key,e), xbmc.LOGERROR)
            return False
        cache = self.getCacheSetting(key, checksum=crc)
        if not cache or cache != crc:
            self.setCacheSetting(key, crc, checksum=crc)
            return True
        return False
            
    def getLogs(self, time: Optional[datetime.datetime] = None) -> dict:
        if time is None: time = datetime.datetime.fromtimestamp(time.time())
        return self.getCacheSetting('LOGS', FileAccess._getMD5(time.strftime('%Y%m%d')), default={})
        
    def setLogs(self, key: str, event: str):
        time = datetime.datetime.fromtimestamp(time.time())
        logs = self.getLogs(time)
        logs.setdefault(key,[]).append(f'{time.strftime(DTFORMAT)} - {event}')
        self.setCacheSetting('LOGS', logs, FileAccess._getMD5(time.strftime('%Y%m%d')), datetime.timedelta(days=2))
            
    def showDialog(self, silent: Optional[bool] = None) -> bool:
        #True Show/False Silent
        if self.getSettingBool('Debug_Enable'): return True
        if silent: return False
        if not self.dialog.builtin.isPlaying(): return True
        return self.getSettingBool('Notify_While_Playing')
            
            
