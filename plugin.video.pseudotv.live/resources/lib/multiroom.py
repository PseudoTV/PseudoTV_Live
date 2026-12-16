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

from typing import Any, Optional
from variables   import *
from _services   import _Service

class Multiroom(object):
    _default_data = None   # memoized static default template (SERVERFLE_DEFAULT)
    _listeners    = {}     # server name -> PeerEvents; class-wide so listeners outlive instances

    def __init__(self, sysARG: list = sys.argv, service: Optional[_Service] = None):
        if service is None: service = _Service()
        self.log('__init__, sysARG = %s'%(sysARG))
        self.sysARG     = sysARG
        self.service    = service
        self.jsonRPC    = service.jsonRPC
        self.cache      = service.cache
        if Multiroom._default_data is None:
            Multiroom._default_data = FileAccess.getJSON(SERVERFLE_DEFAULT)
        # Deep-copy the memoized template: _load()/addServer() mutate this
        # instance's structure and must never alias the shared copy.
        import copy
        self.serverData = copy.deepcopy(Multiroom._default_data)
        self.serverKEY  = f'{SERVERS_KEY}.{self.serverData.get("version","0.0.0")}'
        # Registry file in addon_data: cache.db expiry/VACUUM wipes must never
        # eat the user's server list (cache.db is now vacuumed periodically).
        self.serverFLE  = os.path.join(CACHE_LOC, SERVERFLE)
        self.serverData.update(self._load())


    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG(f"{self.__class__.__name__}: {msg}", level)


    def _getStatus(self) -> bool:
        self.log('_getStatus')
        return self.jsonRPC.getSettingValue("services.zeroconf",default=False,cache=True)


    def _load(self) -> dict:
        servers = FileAccess.getJSON(self.serverFLE) if FileAccess.exists(self.serverFLE) else {}
        if not servers:
            # legacy store: the registry lived in cache.db, where expiry/VACUUM
            # wipes could eat the user's server list. One-time migration to file.
            servers = Globals.settings.getCacheSetting(self.serverKEY, FileAccess._getMD5(self.serverKEY), default=self.serverData)
            if servers: FileAccess.setJSON(self.serverFLE, servers)
        Globals.properties.setHasServers(len(servers.get('servers',{})) > 0)
        Globals.settings.setSetting('Select_server','|'.join([LANGUAGE(32211).format(color={True:'green',False:'red'}[server.get('online',False)],text=server.get('name')) for server in self.getEnabled(servers.get('servers',{}))]))
        self.log('_load, servers = %s'%(len(servers.get('servers',{}))))
        return servers

       
    def _save(self) -> bool:
        self.log('_save, servers = %s'%(len(self.serverData.get('servers',{}))))
        if FileAccess.setJSON(self.serverFLE, self.serverData): return True
        # file write failed - fall back to the legacy cache store so saves aren't lost
        return Globals.settings.setCacheSetting(self.serverKEY, self.serverData, FileAccess._getMD5(self.serverKEY), -1)
            
            
    def _toastServer(self, server, online=False):
        Globals.dialog.notificationDialog('%s: %s'%(server['name'],LANGUAGE(32211).format(color={True:'green',False:'red'}[online],text={True:LANGUAGE(32158),False:LANGUAGE(32253)}[online])))
            
            
    def _setServers(self, servers: Optional[dict] = None) -> bool:
        if servers is None: servers = self.serverData['servers']
        self.serverData["servers"] = servers
        Globals.properties.setHasServers(len(servers) > 0)
        Globals.settings.setSetting('Select_server','|'.join([LANGUAGE(32211).format(color={True:'green',False:'red'}[server.get('online',False)],text=server.get('name')) for server in self.getEnabled(servers)]))
        self.log('_setServers, servers = %s'%(len(servers)))
        return self._save()
            
            
    def getEnabled(self, servers: Optional[dict] = None) -> list:
        if servers is None: servers = self.serverData.get('servers',{})
        enabled = [server for server in list(servers.values()) if server.get('enabled',False)]
        Globals.properties.setEnabledServers(len(enabled) > 0)
        self.log('getEnabled = %s'%(len(enabled)))
        return enabled
            

    def startPeerEvents(self):
        """(Re)start one event-stream listener per enabled remote.

        Called from chkDiscovery (5min, self-healing): stops listeners whose
        server was removed, disabled, or whose host changed; starts missing ones."""
        self_host = Globals.properties.getRemoteHost()
        enabled   = {srv.get('name'): srv.get('host') for srv in self.getEnabled() if srv.get('name') and srv.get('host')}
        for name in list(Multiroom._listeners):
            listener = Multiroom._listeners.get(name)
            host = enabled.get(name)
            if host is None or host == self_host or (listener is not None and host != getattr(listener, 'host', None)):
                if listener is not None:
                    listener.stop()
                Multiroom._listeners.pop(name, None)
        for name, host in enabled.items():
            if host == self_host: continue
            listener = Multiroom._listeners.get(name)
            if listener is not None and listener.is_alive(): continue
            listener = PeerEvents(self.service, name, host)
            Multiroom._listeners[name] = listener
            listener.start()
        self.log('startPeerEvents, listeners = %s'%(list(Multiroom._listeners) or 'none'))
            

    def getRemote(self, remote: str) -> Any:
        self.log("getRemote, remote = %s"%(remote))
        return self.jsonRPC.requestURL(remote, header={'Accept':'application/json'})

    @staticmethod
    def _bumpMultiroomVersion():
        old_meta = Globals.settings.getCacheSetting(MULTIROOM_META_KEY) or {}
        Globals.settings.setCacheSetting(
            MULTIROOM_META_KEY,
            {'updated': time.time(), 'version': (old_meta.get('version', 0) or 0) + 1},
            life=-1,
        )

    def clearServerCache(self, name: str):
        if name:
            Globals.settings.clrCacheSetting(f'{MULTIROOM_CACHE_PREFIX}{name}')
            self._bumpMultiroomVersion()

    def syncServer(self, server: dict) -> bool:
        """Fetch and cache M3U/XMLTV data from an online enabled remote server.

        When the remote is offline or unreachable, existing cached data is
        preserved untouched so channels remain playable/viewable locally.
        """
        if not isinstance(server, dict) or not server.get('enabled', False):
            return False
        name = server.get('name', '')
        host = server.get('host', '')
        if not name or not host:
            return False
        if host == Globals.properties.getRemoteHost() or name == Globals.properties.getFriendlyName():
            return False

        try:
            m3u_resp = requests.get(f'http://{host}/{M3UFLE}', timeout=(5, 15))
            xml_resp = requests.get(f'http://{host}/{XMLTVFLE}', timeout=(5, 15))
            if m3u_resp.status_code != 200 or xml_resp.status_code != 200:
                self.log(f'syncServer [{name}] HTTP {m3u_resp.status_code}/{xml_resp.status_code}, keeping cached data', xbmc.LOGDEBUG)
                return False
            m3u_text   = m3u_resp.text or ''
            xmltv_text = xml_resp.text or ''
        except Exception as e:
            self.log(f'syncServer [{name}] unreachable ({e}), keeping cached data', xbmc.LOGDEBUG)
            return False

        data_hash = FileAccess._getMD5(m3u_text + '\n' + xmltv_text)
        cache_key = f'{MULTIROOM_CACHE_PREFIX}{name}'
        existing  = Globals.settings.getCacheSetting(cache_key) or {}
        if existing.get('hash') == data_hash:
            return False

        import io, xmltv
        from m3u import M3U
        stations = M3U.parseText(m3u_text)
        for st in stations:
            st['provider']      = f'{ADDON_NAME} ({name})'
            st['provider-type'] = 'iptv'
        try:
            channels   = xmltv.read_channels(io.StringIO(xmltv_text)) or []
            programmes = xmltv.read_programmes(io.StringIO(xmltv_text)) or []
        except Exception as e:
            self.log(f'syncServer [{name}] XMLTV parse failed: {e}', xbmc.LOGWARNING)
            return False

        Globals.settings.setCacheSetting(
            cache_key,
            {'hash': data_hash, 'name': name, 'host': host,
             'stations': stations, 'channels': channels, 'programmes': programmes,
             'updated': time.time()},
            life=-1,
        )
        self._bumpMultiroomVersion()
        self.log(f'syncServer [{name}] cached {len(stations)} stations, {len(programmes)} programmes', xbmc.LOGINFO)
        return True

    def syncAll(self) -> bool:
        """Sync all enabled online remote servers. Returns True if any updated."""
        self_host = Globals.properties.getRemoteHost()
        self_name = Globals.properties.getFriendlyName()
        updated = False
        for srv in self.getEnabled():
            if srv.get('host') == self_host or srv.get('name') == self_name:
                continue
            if self.syncServer(srv):
                updated = True
        return updated

    def getCachedRemoteData(self, local_ids: Optional[set] = None) -> tuple:
        """Return (stations, channels, programmes) from cached enabled remotes.

        Local channel IDs take priority; duplicate channel IDs across remotes
        are ignored.
        """
        self_host = Globals.properties.getRemoteHost()
        self_name = Globals.properties.getFriendlyName()
        seen_ids  = set(local_ids or ())
        out_stations, out_channels, out_programmes = [], [], []
        for srv in self.getEnabled():
            name = srv.get('name', '')
            host = srv.get('host', '')
            if not name or host == self_host or name == self_name:
                continue
            cached = Globals.settings.getCacheSetting(f'{MULTIROOM_CACHE_PREFIX}{name}') or {}
            if not cached:
                continue
            srv_ids = set()
            for st in cached.get('stations', []):
                cid = st.get('id')
                if not cid or cid in seen_ids:
                    continue
                seen_ids.add(cid)
                srv_ids.add(cid)
                st_copy = dict(st)
                st_copy['provider']      = f'{ADDON_NAME} ({name})'
                st_copy['provider-type'] = 'iptv'
                out_stations.append(st_copy)
            if not srv_ids:
                continue
            out_channels.extend(ch for ch in cached.get('channels', []) if ch.get('id') in srv_ids)
            out_programmes.extend(p for p in cached.get('programmes', []) if p.get('channel') in srv_ids)
        return out_stations, out_channels, out_programmes

    def addServer(self, payload: dict = None):
        if payload is None:
            payload = {}
        if isinstance(payload,dict) and payload.get('name') and payload.get('host'):
            name = payload.get('name')
            host = payload.get('host')
            if name == Globals.properties.getFriendlyName() and host != Globals.properties.getRemoteHost():
                self.log('addServer, ignoring duplicate friendly name %s (%s)' % (name, host), xbmc.LOGWARNING)
                return
            payload['online'] = True
            servers = self.serverData.get('servers',{})
            server  = servers.get(name,{})
            if not server:
                #New Instance
                servers[name] = payload
                self.log('addServer, adding server = %s'%(payload))
                if host != Globals.properties.getRemoteHost():
                    if Globals.settings.getSettingBool('Auto_Allow_Servers') or Globals.dialog.yesnoDialog('[B]%s:[/B] %s\n%s'%(LANGUAGE(32047),name,LANGUAGE(30129))):
                        payload['enabled'] = True
                        if hasattr(self.service, '_que'): self.service._que(self.syncServer, 2, 0, 0, payload)
                    else: payload['enabled'] = False
                else: payload['enabled'] = True
            else:
                #Existing Instance
                payload['enabled'] = server.get('enabled',False)
                has_cache = bool(Globals.settings.getCacheSetting(f'{MULTIROOM_CACHE_PREFIX}{name}'))
                if not has_cache or (payload.get('md5') != server.get('md5',str(random.random()))):#something changed!
                    if payload['enabled']:
                        if payload['online'] != server.get('online',False): self._toastServer(payload, payload['online'])
                        if hasattr(self.service, '_que'): self.service._que(self.syncServer, 2, 0, 0, payload)

                        if payload.get('settings') != server.get('settings'):
                            [Globals.settings.hasAddon(id) for _,addons in list(payload.get('settings',{}).items()) for id in addons if id.startswith(('resource','plugin'))]

                        if payload.get('resume') != server.get('resume'):
                            [self.getRemote(url) for url in payload.get('resume',[])]

                    else:
                        self.clearServerCache(name)
                    servers[name] = payload
                    self.log('addServer, updating server = %s'%(payload))
            self._setServers(servers)


    def _delServer(self, servers: dict = None):
        if servers is None:
            servers = {}
        self.log('_delServer')
        def __buildMenuItem(payload):
            idx = list(servers.values()).index(payload)
            return Globals.listitems.buildMenuListItem(payload.get('name'),'%s - %s: Channels (%s)'%(LANGUAGE(32211).format(color={True:'green',False:'red'}[payload.get('online',False)],text={True:LANGUAGE(32158),False:LANGUAGE(32253)}[payload.get('online',False)]),payload.get('host'),len(payload.get('channels',[]))),icon=Globals._getDummyIcon(str(idx+1)),url=FileAccess.dumpJSON(payload))
      
        with Globals.builtin.busy_dialog():
            if not servers: servers = self.serverData.get('servers',{})
            lizLST = poolit(__buildMenuItem)(list(servers.values()))

        selects = Globals.dialog.selectDialog(lizLST,LANGUAGE(32183))
        if not selects is None:
            with Globals.builtin.busy_dialog():
                keys = list(servers.keys())
                removed = [k for i, k in enumerate(keys) if i in selects]
                remaining = {k: servers[k] for i, k in enumerate(keys) if i not in selects}
                for name in removed:
                    self.clearServerCache(name)
                if self._setServers(remaining):
                    if removed: Globals.properties.setPropTimer('chkPVRRefresh')
                    return Globals.dialog.notificationDialog(LANGUAGE(30046))


    def _selServer(self):
        self.log('_selServer')
        def __buildMenuItem(payload): #build menu item
            return Globals.listitems.buildMenuListItem(payload.get('name'),'%s - %s: Channels (%s)'%(LANGUAGE(32211).format(color={True:'green',False:'red'}[payload.get('online',False)],text={True:LANGUAGE(32158),False:LANGUAGE(32253)}[payload.get('online',False)]),payload.get('host'),len(payload.get('channels',[]))),icon=Globals._getDummyIcon(str(list(servers.values()).index(payload)+1)),url=FileAccess.dumpJSON(payload))
      
        with Globals.builtin.busy_dialog():
            friendly = Globals.properties.getFriendlyName()
            servers  = self.serverData.get('servers',{})
            if friendly in servers: servers.pop(friendly)
            lizLST = []
            lizLST.extend(poolit(__buildMenuItem)(list(servers.values())))
            if len(lizLST) > 0: lizLST.insert(0,Globals.listitems.buildMenuListItem('[COLOR=white][B]- %s[/B][/COLOR]'%(LANGUAGE(30046)),LANGUAGE(33046))) #remove server menu item
            else: return
            
        if not Globals.properties.isRunning('Multiroom._selServer'):
            with Globals.properties.chkRunning('Multiroom._selServer'):
                selects = Globals.dialog.selectDialog(lizLST,LANGUAGE(30130),preselect=[idx for idx, listitem in enumerate(lizLST) if FileAccess.loadJSON(listitem.getPath(), skip_cache=True).get('enabled',False)])
                if not selects is None:
                    if 0 in selects: return self._delServer(servers)
                    else:
                        changed = False
                        for idx, liz in enumerate(lizLST):
                            with Globals.builtin.busy_dialog():
                                if   idx == 0: continue
                                elif idx in selects:
                                    name = liz.getLabel()
                                    if not servers[name].get('enabled',False):
                                        changed = True
                                        servers[name]['enabled'] = True
                                        Globals.dialog.notificationDialog(LANGUAGE(30099).format(name=name))
                                        if hasattr(self.service, '_que'): self.service._que(self.syncServer, 2, 0, 0, servers[name])
                                        Globals.properties.setPropTimer('chkPVRRefresh')
                                else:
                                    name = liz.getLabel()
                                    if servers[name].get('enabled',False):
                                        changed = True
                                        servers[name]['enabled'] = False
                                        Globals.dialog.notificationDialog(LANGUAGE(30100).format(name=name))
                                        self.clearServerCache(name)
                                        Globals.properties.setPropTimer('chkPVRRefresh')
                        if changed: self._setServers(servers)


    def _chkZeroConf(self):
        self.log('_chkZeroConf')
        if Globals.settings.getSetting('ZeroConf_Status') == '[COLOR=red][B]%s[/B][/COLOR]'%(LANGUAGE(32253)):
            if Globals.builtin.getInfoLabel('System.Platform.Windows'): #prompt windows users to dl bonjour service.
                Globals.builtin.executebuiltin(f'RunScript(special://home/addons/{ADDON_ID}/resources/lib/utilities.py, Show_ZeroConf_QR)')
            if Globals.dialog.yesnoDialog(message=LANGUAGE(30129)):
                if self.jsonRPC.setSettingValue("services.zeroconf",True,queue=False):
                    Globals.dialog.notificationDialog(LANGUAGE(32219).format(name=LANGUAGE(30035)))
                    self.service._que(self.service.tasks.chkDiscovery, 1)
        else: Globals.dialog.notificationDialog(LANGUAGE(32219).format(name=LANGUAGE(30034)))
                            
        
    def _run(self) -> Any:
        try:    param = self.sysARG[1]
        except Exception: param = None
        if param == 'Enable_ZeroConf': 
            ctl = (4,6)  # sharing -> ZeroConf_Status
            self._chkZeroConf()
        elif param == 'Select_Servers': 
            ctl = (4,7)  # sharing -> Select_server
            Globals.settings.setSettingBool('Enable_Client',True)
            self._selServer()
        return Globals._openSettings(ctl)

class PeerEvents(Thread):
    """SSE subscription to one remote instance's /api/events stream.

    Replaces zeroconf re-discovery for change detection: peer saves arrive as
    events within seconds instead of the next browse cycle. The stream also
    doubles as the liveness probe - the server pings every 10s, so silence
    past the read timeout means the peer is gone: mark it offline (toast on
    transition, keeps the server menu colors honest), reconnect with backoff,
    and on every (re)connect re-apply the bonjour payload (addServer's md5
    diff applies only real changes) and flush queued seasonal pushes, covering
    anything missed while either side was down."""

    CONNECT_TIMEOUT = (5, 30)  # (connect, read) seconds; read > server's 10s ping gap
    BACKOFF_MIN     = 5.0
    BACKOFF_MAX     = 60.0

    def __init__(self, service, name: str, host: str):
        Thread.__init__(self)
        self.daemon   = True
        self.service  = service
        self.monitor  = service.monitor
        self.name     = name
        self.host     = host
        self._resp    = None
        self._stopped = Event()

    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG(f"{self.__class__.__name__}: {msg}", level)

    def stop(self):
        self._stopped.set()
        resp = self._resp
        if resp is not None:
            try: resp.close()   # unblocks a pending iter_lines() read
            except Exception: pass

    def run(self):
        url = 'http://%s/api/%s' % (self.host, 'events')
        backoff = self.BACKOFF_MIN
        while not self._stopped.is_set() and not self.monitor.abortRequested():
            resp = None
            try:
                resp = requests.get(url, stream=True, timeout=self.CONNECT_TIMEOUT)
                self._resp = resp
                backoff = self.BACKOFF_MIN
                self._connected()
                for raw in resp.iter_lines():
                    if self._stopped.is_set() or self.monitor.abortRequested(): break
                    line = raw.decode(DEFAULT_ENCODING, 'ignore').strip() if isinstance(raw, bytes) else str(raw).strip()
                    if not line.startswith('data:'): continue
                    event = FileAccess.loadJSON(line[5:], skip_cache=True)
                    if event: self._dispatch(event)
            except Exception as e:
                self.log('stream to %s lost: %s' % (self.host, e), xbmc.LOGDEBUG)
            finally:
                self._resp = None
                if resp is not None:
                    try: resp.close()
                    except Exception: pass
            if self._stopped.is_set() or self.monitor.abortRequested(): break
            self._setOnline(False)
            if self.monitor.waitForAbort(backoff): break
            backoff = min(backoff * 2, self.BACKOFF_MAX)

    def _connected(self):
        """Connection established: mark online, then catch up missed state."""
        self._setOnline(True)
        self._refreshPayload()
        try:
            from webpoint import WebPoint   # runtime import: webpoint imports this module's package
            WebPoint(service=self.service).flushSeasonalSync()
        except Exception as e:
            self.log('_connected flushSeasonalSync failed: %s' % e, xbmc.LOGDEBUG)

    def _dispatch(self, event: dict):
        etype = (event or {}).get('type', '')
        if etype in ('channels.saved', 'channel.updated'):
            # peer rewrote its guide: sync its cached data and nudge PVR refresh
            svc = getattr(self, 'service', None)
            if hasattr(svc, '_que'):
                try:
                    mr = Multiroom(service=svc)
                    srv = mr.serverData.get('servers', {}).get(self.name)
                    if srv: svc._que(mr.syncServer, 2, 0, 0, srv)
                except Exception as e:
                    self.log('_dispatch syncServer failed: %s' % e, xbmc.LOGDEBUG)
            Globals.properties.setPropTimer('chkPVRRefresh')
        elif etype in ('settings.updated', 'action'):
            self._refreshPayload()
        # seasons/holidays: the peer already POSTs those payloads directly
        # (syncSeasonalToRemotes with its own offline queue) - nothing to pull.

    def _refreshPayload(self):
        """Re-fetch the peer's bonjour payload; addServer's md5 diff applies changes."""
        try:
            mr = Multiroom(service=self.service)
            servers = mr.serverData.get('servers', {})
            if self.name not in servers:
                self.stop()   # removed while listening
                return
            payload = mr.jsonRPC.requestURL('http://%s/api/%s' % (self.host, BONJOURFLE),
                                            header={'Accept': 'application/json'})
            if payload and payload.get('name'): mr.addServer(payload)
        except Exception as e:
            self.log('_refreshPayload failed: %s' % e, xbmc.LOGDEBUG)

    def _setOnline(self, online: bool) -> bool:
        """Persist reachability (server menu colors) and toast on change only.

        Returns True when this call flipped the stored state."""
        try:
            mr = Multiroom(service=self.service)   # fresh load: concurrent edits stay authoritative
            servers = mr.serverData.get('servers', {})
            server  = servers.get(self.name)
            if server is None:
                self.stop()   # removed while listening
                return False
            if bool(server.get('online', False)) == online: return False
            server['online'] = online
            mr._toastServer(server, online)
            mr._setServers(servers)
            return True
        except Exception as e:
            self.log('_setOnline failed: %s' % e, xbmc.LOGDEBUG)
            return False


if __name__ == '__main__': Multiroom(sys.argv,None)._run()
    