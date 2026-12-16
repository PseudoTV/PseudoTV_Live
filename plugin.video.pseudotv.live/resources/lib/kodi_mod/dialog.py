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
from kodi_mod.listitems  import ListItems
from kodi_mod.builtin    import Builtin
_GUARD_LOCK        = threading.Lock()

class Dialog(object):
    _dialog_count = 0
    _dialog_lock  = Lock()
    _update_lock  = Lock()
    _count_lock   = Lock()
    dialog        = xbmcgui.Dialog()
    
    def __init__(self, service: Optional[_Service] = None):
        if service is None: service = _Service()
        self.service    = service
        self.jsonRPC    = service.jsonRPC
        self.cache      = service.cache
        self.monitor    = service.monitor
        self.settings   = Settings(service)
        self.properties = Properties(service)
        self.listitems  = ListItems(service)
        self.builtin    = Builtin(service)

        self.settings.dialog   = self
        self.properties.dialog = self
        self.listitems.dialog  = self
        self.builtin.dialog    = self

    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG('%s: %s'%(self.__class__.__name__,msg),level)

    def toggleInfoMonitor(self, state: bool = False, wait: float = 0.5):
        self.log('toggleInfoMonitor, state = %s'%(state))
        self.properties.setRunning('Kodi.toggleInfoMonitor',state)
        if state: timerit(self.doInfoMonitor)(0.1)
            
    def doInfoMonitor(self):
        self.properties.clrEXTProperty('%s.montiorList'%(ADDON_ID))
        while not self.monitor.abortRequested() and self.properties.isRunning('Kodi.toggleInfoMonitor'):
            if self.monitor.waitForAbort(float(_globals().settings.getSetting('API_Delay'))): break
            self.fillInfoMonitor()

    def fillInfoMonitor(self, type: str = 'ListItem'):
        try:
            item = {'label'       :self.builtin.getInfoLabel('%s.Label'%type),
                    'label2'      :self.builtin.getInfoLabel('%s.Label2'%type),
                    'set'         :self.builtin.getInfoLabel('%s.Set'%type),
                    'path'        :self.builtin.getInfoLabel('%s.Path'%type),
                    'genre'       :self.builtin.getInfoLabel('%s.Genre'%type),
                    'studio'      :self.builtin.getInfoLabel('%s.Studio'%type),
                    'title'       :self.builtin.getInfoLabel('%s.Title'%type),
                    'tvshowtitle' :self.builtin.getInfoLabel('%s.TVShowTitle'%type),
                    'plot'        :self.builtin.getInfoLabel('%s.Plot'%type),
                    'addonname'   :self.builtin.getInfoLabel('%s.AddonName'%type),
                    'artist'      :self.builtin.getInfoLabel('%s.Artist'%type),
                    'album'       :self.builtin.getInfoLabel('%s.Album'%type),
                    'albumartist' :self.builtin.getInfoLabel('%s.AlbumArtist'%type),
                    'foldername'  :self.builtin.getInfoLabel('%s.FolderName'%type),
                    'logo'        :(self.builtin.getInfoLabel('%s.Art(tvshow.clearlogo)'%type) or  self.builtin.getInfoLabel('%s.Art(clearlogo)'%type) or
                                    self.builtin.getInfoLabel('%s.Icon'%type) or self.builtin.getInfoLabel('%s.Thumb'%type))}
            if item.get('label'):
                montiorList = self.getInfoMonitor()
                if item.get('label') not in montiorList: montiorList.insert(0,item)
                self.setInfoMonitor(montiorList)
        except Exception as e: self.log("fillInfoMonitor, failed! %s"%(e), xbmc.LOGERROR)

    def getInfoMonitor(self) -> list:
        return self.properties.getEXTProperty('%s.montiorList'%(ADDON_ID),{}).get('info',[])
    
    def setInfoMonitor(self, items: list) -> Any:
        return self.properties.setEXTProperty('%s.montiorList'%(ADDON_ID),{'info':list(_globals()._setDictLST(items))})

    def colorDialog(self, colorlist: list = None, preselect: str = "", colorfile: str = "", heading: str = ADDON_NAME) -> Any:
        if colorlist is None:
            colorlist = []
        return self.dialog.colorpicker(heading, preselect, colorfile, colorlist)
    
    def _closeOkDialog(self):
        if self.builtin.getInfoBool('Window.IsActive(okdialog)'):
            self.builtin.executebuiltin('Dialog.Close(okdialog)')
        
    def _okDialog(self, msg: str, heading: str, autoclose: int) -> Any:
        return timerit(self.okDialog)(0.1,*(msg, heading, autoclose))

    def okDialog(self, msg: str, heading: str = ADDON_NAME, autoclose: int = AUTOCLOSE_DELAY, usethread: bool = False) -> bool:
        if usethread: return self._okDialog(msg, heading, autoclose)
        else:
            if autoclose > 0: timerit(self._closeOkDialog)(autoclose)
            return self.dialog.ok(heading, msg)
            
    def qrDialog(self, url: str, msg: str, heading: str = '%s - %s'%(ADDON_NAME,LANGUAGE(30158)), autoclose: int = AUTOCLOSE_DELAY) -> Optional[bool]:
        class QRCode(xbmcgui.WindowXMLDialog):
            def __init__(self, *args: Any, **kwargs: Any):
                self.header    = kwargs.pop("header", '')
                self.image     = kwargs.pop("image", '')
                self.text      = kwargs.pop("text", '')
                atclose        = kwargs.pop("atclose", AUTOCLOSE_DELAY)
                super().__init__(*args, **kwargs) # required or the window/XML never initializes
                self.acThread  = Timer(atclose, self.onClose)

            def log(self, msg: str, level: int = xbmc.LOGDEBUG):
                LOG('QRCode: %s' % msg, level)

            def onInit(self):
                self.getControl(40000).setLabel(self.header)
                self.getControl(40001).setImage(self.image)
                self.getControl(40002).setText(self.text)
                self.getControl(40003).setLabel(LANGUAGE(32062))
                self.setFocus(self.getControl(40003))
                self.acThread.name = "acThread"
                self.acThread.daemon=True
                self.acThread.start()

            def onClick(self, controlId: int):
                if controlId == 40003:
                    self.onClose()

            def onClose(self):
                if self.acThread.is_alive():
                    if hasattr(self.acThread, 'cancel'): self.acThread.cancel()
                    try: self.acThread.join()
                    except Exception as e: self.log('onClose thread join failed: %s' % e, xbmc.LOGDEBUG)
                self.close()

        if not self.properties.isRunning('Dialog.qrDialog'):
            with self.properties.chkRunning('Dialog.qrDialog'):
                with self.builtin.busyDialog():
                    imagefile = os.path.join(FileAccess.translatePath(TEMP_LOC),'%s.png'%(FileAccess._getMD5(str(url.split('/')[-1]))))
                    if not FileAccess.exists(imagefile):
                        qrIMG = pyqrcode.create(url)
                        qrIMG.png(imagefile, scale=10)
                        
            qr = QRCode( "plugin.video.pseudotv.live.qrcode.xml" , ADDON_PATH, "default", image=imagefile, text=msg, header=heading, atclose=autoclose)
            qr.doModal()
            del qr
            return True

    def _closeTextViewer(self):
        if self.builtin.getInfoBool('Window.IsActive(textviewer)'):
            self.builtin.executebuiltin('Dialog.Close(textviewer)')

    def _textViewer(self, msg: str, heading: str, usemono: bool, autoclose: int) -> Any:
        return timerit(self.textviewer)(0.1,*(msg, heading, usemono, autoclose))
        
    def textviewer(self, msg: str, heading: str = ADDON_NAME, usemono: bool = False, autoclose: int = AUTOCLOSE_DELAY, usethread: bool = False) -> bool:
        # short text doesn't need the scrollable viewer - an ok dialog is friendlier
        if len(msg or '') <= TEXTVIEWER_MIN:
            return self.okDialog(msg, heading, autoclose, usethread)
        if usethread: return self._textViewer(msg, heading, usemono, autoclose)
        else:
            if autoclose > 0: timerit(self._closeTextViewer)(autoclose)
            self.dialog.textviewer(heading, msg, usemono)
            return True
            
    def yesnoDialog(self, message: str, heading: str = ADDON_NAME, nolabel: str = '', yeslabel: str = '', customlabel: str = '', autoclose: int = YESNO_TIMEOUT) -> Union[int, bool]:
        if customlabel:
            # Returns the integer value for the selected button (-1:cancelled, 0:no, 1:yes, 2:custom)
            return self.dialog.yesnocustom(heading, message, customlabel, nolabel, yeslabel, (autoclose*1000))
        else: 
            # Returns True if 'Yes' was pressed, else False.
            return self.dialog.yesno(heading, message, nolabel, yeslabel, (autoclose*1000))

    def notificationWait(self, message: str, header: str = ADDON_NAME, wait: int = 4, silent: Optional[bool] = None, usethread: bool = False) -> bool:
        if silent is None: silent = not self.settings.showDialog(silent)
        if usethread: return timerit(self.notificationWait)(0.1, *(message, header, wait))
        status = True
        with self._progressDialog(message, header, silent) as pDialog:
            if pDialog is None: return
            remaning = int(wait)
            while not self.monitor.abortRequested() and remaning > 0:
                self._updateProgress(pDialog, int((abs(wait - remaning) * 100) // wait))
                if self.monitor.waitForAbort(1.0): 
                    status = False
                    break
                if isinstance(pDialog, xbmcgui.DialogProgress) and pDialog.iscanceled(): 
                    status = False
                    break
                if isinstance(pDialog, xbmcgui.DialogProgressBG) and pDialog.isFinished(): 
                    status = False
                    break
                remaning -= 1
            if hasattr(pDialog, 'close'): 
                pDialog.close()
        return status

    @contextmanager
    def _progressDialog(self, message: str = '', header: str = ADDON_NAME, silent: Optional[bool] = None, background: bool = True) -> Iterator:
        if silent is None: silent = not self.settings.showDialog(silent)
        dlg = None
        if not silent and dlg is None:
            with self._count_lock:
                Dialog._dialog_count += 1
                self.properties.setRunning('_progressDialog', True)
            try:
                if background: dlg = xbmcgui.DialogProgressBG()
                else:          dlg = xbmcgui.DialogProgress()
                dlg.create(header, message)
                if threading.current_thread() is not threading.main_thread():
                    self.monitor.waitForAbort(0.1)
                self.log(f'_progressDialog [0% - {dlg}] silent = {silent}\nheader = {header}\nmessage = {message}')
            except Exception as e:
                self.log(f'_progressDialog, failed! to create dialog: {e}')
                dlg = None
        try:
            if not dlg is None: yield dlg
            else:               yield True
        except Exception as e: self.log(f'_progressDialog, failed! {e}\n{traceback.format_exc()}')
        finally:
            if hasattr(dlg, 'close'): dlg.close()
            self.log(f'_progressDialog [100% - {dlg}] silent = {silent}\nheader = {header}\nmessage = {message}')
            with self._count_lock:
                Dialog._dialog_count = max(0, Dialog._dialog_count - 1)
                if Dialog._dialog_count <= 0:
                    Dialog._dialog_count = 0
                    self.properties.setRunning('_progressDialog', False)

    def _updateProgress(self, dlg: Optional[Any] = None, percent: int = 1, message: str = '', header: str = ADDON_NAME, wait: int = 0) -> Optional[Any]:
        """Update a progress dialog with the given percentage and message.
        
        Args:
            dlg: DialogProgressBG or DialogProgress instance, or None/bool to skip.
            percent: 0-100 progress value.
            message: Status message to display.
            header: Dialog title/header text.
            wait: Unused (legacy parameter).
        
        Returns:
            The dialog instance on success, or None if dialog is None/bool/failed.
            Always calls update() for DialogProgressBG — isFinished() can return True
            immediately after create() on some platforms.
        
        Example:
            self.pDialog = _globals().dialog._updateProgress(self.pDialog, 50, "Halfway done")
        """
        if dlg is None or isinstance(dlg, bool): return dlg
        try:
            if isinstance(dlg, xbmcgui.DialogProgressBG):
                if hasattr(dlg, 'update'):
                    self.log(f'_updateProgress [BG {percent}%] {header}: {message}', xbmc.LOGDEBUG)
                    dlg.update(percent, header, message)
                    # Yield to Kodi's UI thread so the dialog actually renders.
                    # Without this, update() calls from non-main threads are queued
                    # but never processed, resulting in a stuck 0% → 100% jump.
                    self.monitor.waitForAbort(0.1)
                    
            elif isinstance(dlg, xbmcgui.DialogProgress):
                if dlg.iscanceled(): return None
                elif hasattr(dlg, 'update'):
                    try:
                        match = _PROGRESS_RE.search(message)
                        if match:
                            message = '%s: %s' % (header.replace('%s, ' % (ADDON_NAME), ''), match.group(1))
                            percent = int(match.group(2))
                    except Exception:
                        pass
                    self.log(f'_updateProgress [FG {percent}%] {message}', xbmc.LOGDEBUG)
                    dlg.update(percent, message)
                    self.monitor.waitForAbort(0.1)
        except Exception:
            return None
        return dlg
        
    def _updateProgressThrottled(self, dlg: Optional[Any] = None, percent: int = 1, message: str = '', header: str = ADDON_NAME, min_interval: float = 0.05) -> Optional[Any]:
        """Throttled version of _updateProgress — skips updates faster than min_interval.
        
        Prevents excessive UI updates during rapid loops (e.g., per-file buildFiles).
        Each dialog is tracked independently by id(dlg).
        
        Args:
            dlg: DialogProgressBG or DialogProgress instance.
            percent: 0-100 progress value.
            message: Status message to display.
            header: Dialog title/header text.
            min_interval: Minimum seconds between updates (default 0.05 = 50ms).
        
        Returns:
            The dialog instance (always, even on throttle skip — never returns None).
        
        Example:
            # Inside a fast loop — only updates UI every 50ms
            self.pDialog = _globals().dialog._updateProgressThrottled(self.pDialog, self.pCount, "Processing...")
        """
        if dlg is None or isinstance(dlg, bool): return dlg
        now = time.time()
        dlg_id = id(dlg)
        last = _PROGRESS_THROTTLE.get(dlg_id, 0)
        if (now - last) >= min_interval:
            if len(_PROGRESS_THROTTLE) > THROTTLE_MAX:  # bound unbounded dlg-id growth
                _PROGRESS_THROTTLE.clear()
            _PROGRESS_THROTTLE[dlg_id] = now
            return self._updateProgress(dlg, percent, message, header)
        return dlg
        
    def progressDialog(self, percent: int = 0, control: Optional[xbmcgui.DialogProgress] = None, message: str = '', header: str = ADDON_NAME) -> Optional[xbmcgui.DialogProgress]:
        if control is None and int(percent) == 0:
            control = xbmcgui.DialogProgress()
            control.create(header, message)  
        elif control:
            with self._update_lock:
                try:
                    if int(percent) == 100 or control.iscanceled(): 
                        control.close()
                        return None
                    elif hasattr(control, 'update'): 
                        control.update(int(percent), message)
                except Exception:
                    return None
        return control
        
    def progressBGDialog(self, percent: int = 0, control: Optional[xbmcgui.DialogProgressBG] = None, message: str = '', header: str = ADDON_NAME) -> Optional[xbmcgui.DialogProgressBG]:
        if control is None and int(percent) == 0:
            control = xbmcgui.DialogProgressBG()
            control.create(header, message)
        elif control:
            with self._update_lock:
                try:
                    if int(percent) == 100 or control.isFinished(): 
                        control.close()
                        return None
                    elif hasattr(control, 'update'): 
                        control.update(int(percent), header, message)
                except Exception:
                    return None
        return control

    def infoDialog(self, listitem: xbmcgui.ListItem):
        self.dialog.info(listitem)
        
    def _notificationDialog(self, message: str, header: str, sound: bool, time: int, icon: str, silent: bool):
        threadit(self.notificationDialog)(message, header, sound, time, icon, silent)

    def notificationDialog(self, message: str, header: str = ADDON_NAME, sound: bool = False, time: int = PROMPT_DELAY, icon: str = LOGO_COLOR, silent: Optional[bool] = None, usethread: bool = False) -> bool:
        if silent is None: silent = not self.settings.showDialog(silent)
        self.log('notificationDialog: %s, silent = %s'%(message,silent))
        if not silent:
            if usethread: self._notificationDialog(message, header, sound, time, icon, silent)
            else:
                ## - Builtin Icons:
                ## - xbmcgui.NOTIFICATION_INFO
                ## - xbmcgui.NOTIFICATION_WARNING
                ## - xbmcgui.NOTIFICATION_ERROR
                try: self.dialog.notification(header, message, icon, time*1000, sound=False)
                except Exception: self.builtin.executebuiltin("Notification(%s, %s, %d, %s)" % (header, message, time*1000, icon))
        return True
             
    def customSelect(self, items: list, header: str, preselect: Any, useDetails: bool, autoclose: int, multi: bool):
        """Custom select dialog placeholder (todo)."""
        class DialogSelect(xbmcgui.WindowXMLDialog):
            def __init__(self, *args: Any, **kwargs: Any):
                xbmcgui.WindowXMLDialog.__init__(self, *args, **kwargs)

            def onInit(self):
                LOG("DialogSelect: onInit")
                #todo get list control, convert items to listitems, additems to list control.
               
            def onAction(self, act: Any):
                actionId = act.getId()
                LOG('DialogSelect: onAction, actionId = %s'%(actionId))
                if actionId in ACTION_PREVIOUS_MENU: self.close()
                else: pass
                
        if not self.properties.isRunning('SELECT_OVERLAY'):
            dialogSelect = DialogSelect(DIALOG_SELECT, ADDON_PATH, "default")
            dialogSelect.doModal()
            del dialogSelect
        
    def selectDialog(self, items: list, header: str = ADDON_NAME, preselect: Optional[Any] = None, useDetails: bool = True, autoclose: int = SELECT_DELAY, multi: bool = True, custom: bool = False) -> Optional[Union[int, list]]:
        self.log('selectDialog, items = %s, header = %s, preselect = %s, useDetails = %s, autoclose = %s, multi = %s, custom = %s'%(len(items),header,preselect,useDetails,autoclose,multi,custom))
        if custom: return self.customSelect(items, header, preselect, useDetails, autoclose, multi)
        elif multi:
            if not preselect: preselect = [-1]
            with self._dialog_lock:
                select = self.dialog.multiselect(header, items, (autoclose*1000), preselect, useDetails)
            if select == [-1]: return
        else:
            if not preselect: preselect = -1
            elif isinstance(preselect,list) and len(preselect) > 0: preselect = preselect[0]
            with self._dialog_lock:
                select = self.dialog.select(header, items, (autoclose*1000), preselect, useDetails)
            if select == -1: return
        return select
      
    def inputDialog(self, message: str, default: str = '', key: int = xbmcgui.INPUT_ALPHANUM, opt: int = 0, close: int = 0) -> str:
        ## - key: xbmcgui.INPUT_ALPHANUM (standard keyboard)
        ## - key: xbmcgui.INPUT_NUMERIC (format: #)
        ## - key: xbmcgui.INPUT_DATE (format: DD/MM/YYYY)
        ## - key: xbmcgui.INPUT_TIME (format: HH:MM)
        ## - key: xbmcgui.INPUT_IPADDRESS (format: #.#.#.#)
        ## - key: xbmcgui.INPUT_PASSWORD (return md5 hash of input, input is masked)
        ## - opt: xbmcgui.PASSWORD_VERIFY (verifies an existing (default) md5 hashed password)
        ## - opt: xbmcgui.ALPHANUM_HIDE_INPUT (masks input)
        with self._dialog_lock:
            return self.dialog.input(message, default, key, opt, close)
        
    def importSTRM(self, strm: str) -> Optional[str]:
        try:
            with self.builtin.busyDialog():
                fle   = FileAccess.open(strm,'r')
                lines = fle.readlines()
                fle.close()
                paths = [line for line in lines if not line.startswith('#') and '://' in line]
                if len(paths) == 0: return self.notificationDialog(LANGUAGE(32018).format(type=LANGUAGE(30047)))
            select = self.selectDialog(paths, LANGUAGE(32080), useDetails=False, multi=False)
            self.log("importSTRM, strm = %s paths = %s"%(strm,paths))
            if not select is None: return paths[select]
        except Exception as e: self.log("importSTRM, failed! %s\n%s"%(e,strm), xbmc.LOGERROR)
             
               
    def _resourcePath(self, id: list = None, content: str = 'videos', ftype: str = '') -> str:
        if id is None:
            id = []
        if not id: id = self.browseResources(id, content, ftype, multi=False)
        path = 'special://home/addons/%s/resources/'%(id)
        self.log("_resourcePath [%s], content = %s, ftype = %s, path = %s"%(id, content, ftype,path))
        return path
        
    def browseResources(self, ids: list = None, content: str = 'videos', ftype: str = '', multi: bool = True) -> Optional[Union[str, list]]:
        #todo when no resources avail take user to Image Collections repo.
        if ids is None:
            ids = []
        self.log("browseResources, ids = %s, content = %s, ftype = %s, multi = %s"%(ids, content, ftype, multi))
        #todo selectDialog content and ftype.
        def __buildMenuItem(resource: dict) -> xbmcgui.ListItem:
            return self.listitems.buildMenuListItem(resource['name'],resource['description'],resource['thumbnail'],url=resource['addonid'])
             
        def __getResources() -> list:
            return self.jsonRPC.getAddons({"enabled":True})
        
        lizLST  = []
        with self.builtin.busyDialog():
            lizLST.extend(poolit(__buildMenuItem)([result for result in __getResources() if result.get('addonid').startswith('resource.%s.%s'%(content,ftype))]))

        selects = self.selectDialog(lizLST, LANGUAGE(30237), preselect=_globals()._findItemsInLST(lizLST,ids,'getPath'), multi=multi)
        if selects is None:                return
        elif not isinstance(selects,list): return lizLST[selects].getPath()
        else:                              return [lizLST[select].getPath() for select in selects]

    def browseSources(self, type: int = 0, heading: str = ADDON_NAME, default: str = '', shares: str = '', mask: str = '', useThumbs: bool = True, treatAsFolder: bool = False, multi: bool = False, monitor: bool = False, include: list = None, exclude: list = None) -> Optional[str]:
        if exclude is None:
            exclude = []
        if include is None:
            include = []
        self.log('browseSources, type = %s, heading= %s, shares= %s, useThumbs= %s, treatAsFolder= %s, default= %s, mask= %s, include= %s, exclude= %s'%(type,heading,shares,useThumbs,treatAsFolder,default,mask,len(include),exclude))
        def __buildMenuItem(option: dict) -> xbmcgui.ListItem:
            return self.listitems.buildMenuListItem(option['label'],option['label2'],_globals()._getDummyIcon(str(option['idx'])))

        with self.builtin.busyDialog():
            optlabel = "%s"%({'0':'Folders','1':'Files'}[str(type)]) if multi else "%s"%({'0':'Folder','1':'File'}[str(type)])
            opts = [{"idx":10, "label":'%s %s'%(LANGUAGE(32196),optlabel) , "label2":"library://video/"                      , "default":"library://video/"                   , "shares":"video"   , "mask":xbmc.getSupportedMedia('video')   , "type":0    , "multi":multi},
                    {"idx":11, "label":'%s %s'%(LANGUAGE(32207),optlabel) , "label2":"library://music/"                      , "default":"library://music/"                   , "shares":"music"   , "mask":xbmc.getSupportedMedia('music')   , "type":0    , "multi":multi},
                    {"idx":12, "label":LANGUAGE(32191)                    , "label2":"special://profile/playlists/video/"    , "default":"special://profile/playlists/video/" , "shares":""        , "mask":".xsp"                            , "type":1    , "multi":False},
                    {"idx":13, "label":LANGUAGE(32192)                    , "label2":"special://profile/playlists/music/"    , "default":"special://profile/playlists/music/" , "shares":""        , "mask":".xsp"                            , "type":1    , "multi":False},
                    {"idx":15, "label":LANGUAGE(32195)                    , "label2":"Dynamic SmartPlaylists"                , "default":""                                   , "shares":""        , "mask":""                                , "type":1    , "multi":False},
                    {"idx":16, "label":'STRM %s'%(LANGUAGE(32194))        , "label2":"Import paths from STRM file"           , "default":""                                   , "shares":"files"   , "mask":".strm"                           , "type":1    , "multi":False},
                    {"idx":17, "label":LANGUAGE(32206)                    , "label2":"Import files from Basic Playlist"      , "default":""                                   , "shares":""        , "mask":"|".join(BASIC_PLAYLISTS)         , "type":1    , "multi":False},
                    {"idx":18, "label":'%s %s'%(LANGUAGE(32198),optlabel) , "label2":""                                      , "default":""                                   , "shares":"files"   , "mask":mask                              , "type":type , "multi":multi},
                    {"idx":19, "label":'%s %s'%(LANGUAGE(32199),optlabel) , "label2":""                                      , "default":""                                   , "shares":"local"   , "mask":mask                              , "type":type , "multi":multi},
                    {"idx":20, "label":'%s %s'%(LANGUAGE(32200),optlabel) , "label2":""                                      , "default":""                                   , "shares":shares    , "mask":mask                              , "type":type , "multi":multi},
                    {"idx":21, "label":LANGUAGE(32201)                    , "label2":""                                      , "default":""                                   , "shares":"pictures", "mask":xbmc.getSupportedMedia('picture') , "type":1    , "multi":False},
                    {"idx":22, "label":LANGUAGE(32202)                    , "label2":"Image & Video Resources"               , "default":""                                   , "shares":shares    , "mask":mask                              , "type":type , "multi":multi}]

            options = include.copy()
            options.extend([opt for opt in opts if not opt.get('idx',-1) in exclude])
            options = _globals()._setDictLST(options)
            if default: options.insert(0,{"idx":0, "label":LANGUAGE(32203), "label2":default, "default":default, "shares":shares, "mask":mask, "type":type, "multi":multi})
            
            lizLST = []
            lizLST.extend(poolit(__buildMenuItem)(sorted(options, key=itemgetter('idx'))))
        select = self.selectDialog(lizLST, LANGUAGE(32089), multi=False)
        if select is None: return
        default = options[select]['default']
        shares  = options[select]['shares']
        mask    = options[select]['mask']
        type    = options[select]['type']
        multi   = options[select]['multi']
        if type == 0:
            if   "resource." in default or options[select]["idx"] == 22: return self._resourcePath(default, {xbmc.getSupportedMedia('video'):'videos',xbmc.getSupportedMedia('picture'):'images'}.get(mask,xbmc.getSupportedMedia('video')))
        elif type == 1:
            if   "?xsp="     in default or options[select]["idx"] == 15: return self.buildDXSP(default)
            elif ".strm"     in default or options[select]["idx"] == 16: return self.importSTRM(default)
            elif "resource." in default or options[select]["idx"] == 22: default = self._resourcePath(default, {xbmc.getSupportedMedia('video'):'videos',xbmc.getSupportedMedia('picture'):'images'}.get(mask,xbmc.getSupportedMedia('video')))
        return self.browseDialog(type, heading, default, shares, mask, useThumbs, treatAsFolder, multi, monitor)
            
    def browseDialog(self, type: int = 0, heading: str = ADDON_NAME, default: str = '', shares: str = '', mask: str = '', useThumbs: bool = True, treatAsFolder: bool = False, multi: bool = False, monitor: bool = False) -> Optional[str]:
        self.log('browseDialog, type = %s, heading= %s, shares= %s, useThumbs= %s, treatAsFolder= %s, default= %s\nmask= %s'%(type,heading,shares,useThumbs,treatAsFolder,default,mask))
        # https://xbmc.github.io/docs.kodi.tv/master/kodi-base/d6/de8/group__python___dialog.html#ga856f475ecd92b1afa37357deabe4b9e4
        # https://xbmc.github.io/docs.kodi.tv/master/kodi-base/d6/de8/group__python___dialog.html#gafa1e339e5a98ae4ea4e3d3bb3e1d028c
        self.toggleInfoMonitor(monitor)
        with self._dialog_lock:
            if multi and type > 0:  retval = self.dialog.browseMultiple(type, heading, shares, mask, useThumbs, treatAsFolder, default)
            else:                           retval = self.dialog.browseSingle(type, heading, shares, mask, useThumbs, treatAsFolder, default)
        self.toggleInfoMonitor(False)
        if not retval is None and retval != default:
            return retval
       
    def multiBrowse(self, paths: list = None, header: str = ADDON_NAME, exclude: list = None, monitor: bool = True) -> list:
        if exclude is None:
            exclude = []
        if paths is None:
            paths = []
        self.log('multiBrowse, IN paths = %s'%(paths))
        def __buildListItem(item: str) -> xbmcgui.ListItem:
            idx = pathLST.index(item)
            return self.listitems.buildMenuListItem('%s|'%(idx+1), item, _globals()._getDummyIcon(str(idx+1)), url='|'.join(item), props={'idx':idx+1})

        select  = -1
        epaths  = paths.copy()
        pathLST = list([_f for _f in paths if _f])
        lastOPT = None
        while not self.monitor.abortRequested() and not select is None:
            with self.builtin.busyDialog():
                npath  = None
                lizLST = poolit(__buildListItem)(pathLST)
                lizLST.insert(0,__buildListItem(f'[COLOR=white][B]{LANGUAGE(34067)}[/B][/COLOR]','',icon=ICON,items={'key':'add','idx':0}))
                if len(pathLST) > 0 and epaths != pathLST: lizLST.insert(1,__buildListItem('[B]%s[/B]'%(LANGUAGE(32059)),LANGUAGE(33114),icon=ICON,items={'key':'save'}))
            
            select = self.selectDialog(lizLST, header, preselect=lastOPT, multi=False)
            if not select is None:
                key, path = lizLST[select].getProperty('key'), lizLST[select].getPath()
                try:    lastOPT = int(lizLST[select].getProperty('idx'))
                except Exception: lastOPT = -1
                if key == 'add': 
                    with self.builtin.busyDialog():
                        npath = self.browseSources(heading=LANGUAGE(32080), exclude=exclude, monitor=monitor)
                        if npath: pathLST.append(npath)
                elif key == 'save': 
                    paths = pathLST
                    break
                elif path in pathLST:
                    retval = self.yesnoDialog(LANGUAGE(32102), customlabel=LANGUAGE(32103))
                    if retval in [1,2]: pathLST.pop(pathLST.index(path))
                    if retval == 2:
                        with self.builtin.busyDialog():
                            npath = self.browseSources(heading=LANGUAGE(32080), default=path, monitor=monitor, exclude=exclude)
                            pathLST.append(npath)
        self.log('multiBrowse, OUT paths = %s'%(paths))
        return paths
           
    def buildDXSP(self, path: str = '') -> Optional[str]:
        # https://github.com/xbmc/xbmc/blob/master/xbmc/playlists/SmartPlayList.cpp
        
        def __mtype(params: dict = None) -> tuple:
            if params is None: params = {"type":"","rules":{"and":[],"or":[]},"order":{"direction":"ascending","method":"random","ignorearticle":True,"useartistsortname":True}}
            path    = ''
            enumLST = list(sorted(["albums", "artists", "episodes", "mixed", "movies", "musicvideos", "songs", "tvshows"]))
            enumSEL = self.selectDialog(list(sorted([l.title() for l in enumLST])),header="Select Media Type",preselect=(enumLST.index(params.get('type','')) if params.get('type') else -1),useDetails=False, multi=False)
            if not enumSEL is None:
                params['type'] = enumLST[enumSEL]
                db = 'musicdb' if params['type'] in MUSIC_TYPES else 'videodb'
                
                if   params['type'] == 'episodes':                         path = f"{db}://tvshows//titles/-1/-1/-1/"
                elif params['type'] in ['movies','tvshows','musicvideos']: path = f"{db}://{params['type']}/titles/"
                elif params['type'] in ['albums','artists','songs']:       path = f"{db}://songs/"
                else:                                                      path = ''
            return path, params
            
        def __order(params: dict = None) -> Optional[str]:
            if params is None:
                params = {}
            enums   = self.jsonRPC.getEnums("List.Sort",type="order") 
            enumLST = list(sorted([_f for _f in enums if _f]))
            enumSEL = self.selectDialog(list(sorted([l.title() for l in enumLST])),header="Select order",preselect=enumLST.index(params.get('order',{}).get('direction','ascending')),useDetails=False, multi=False)
            if not enumSEL is None: return enumLST[enumSEL]
            
        def __method(params: dict = None) -> Optional[str]:
            if params is None:
                params = {}
            enums   = self.jsonRPC.getEnums("List.Sort",type="method") 
            enumLST = list(sorted([_f for _f in enums if _f]))
            enumSEL = self.selectDialog(list(sorted([l.title() for l in enumLST])),header="Select method",preselect=enumLST.index(params.get('order',{}).get('method','random')),useDetails=False, multi=False)
            if not enumSEL is None: return enumLST[enumSEL]
            
        def __field(params: dict = None, rule: dict = None) -> Optional[str]:
            if rule is None:
                rule = {}
            if params is None:
                params = {}
            if   params.get('type') == 'songs':       enums = self.jsonRPC.getEnums("List.Filter.Fields.Songs"   , type='items')
            elif params.get('type') == 'albums':      enums = self.jsonRPC.getEnums("List.Filter.Fields.Albums"  , type='items')
            elif params.get('type') == 'artists':     enums = self.jsonRPC.getEnums("List.Filter.Fields.Artists" , type='items')
            elif params.get('type') == 'tvshows':     enums = self.jsonRPC.getEnums("List.Filter.Fields.TVShows" , type='items')
            elif params.get('type') == 'episodes':    enums = self.jsonRPC.getEnums("List.Filter.Fields.Episodes", type='items')
            elif params.get('type') == 'movies':      enums = self.jsonRPC.getEnums("List.Filter.Fields.Movies"  , type='items')
            elif params.get('type') == 'musicvideos': enums = self.jsonRPC.getEnums("List.Filter.Fields.MusicVideos", type='items')
            elif params.get('type') == 'mixed':       enums = self.jsonRPC.getEnums("List.Filter.Fields.Movies"  , type='items')
            else: return
            enumLST = list(sorted([_f for _f in enums if _f]))
            enumSEL = self.selectDialog(list(sorted([l.title() for l in enumLST])),header="Select Filter",preselect=(enumLST.index(rule.get('field')) if rule.get('field') else -1),useDetails=False, multi=False)
            if not enumSEL is None: return enumLST[enumSEL]

        def __operator(params: dict = None, rule: dict = None) -> Optional[str]:
            if rule is None:
                rule = {}
            if params is None:
                params = {}
            enumLST = sorted(self.jsonRPC.getEnums("List.Filter.Operators"))
            date_fields = ['lastplayed','dateadded','datemodified','datenew','airdate','time']
            if rule.get("field") not in date_fields:
                if 'inthelast'    in enumLST: enumLST.remove('inthelast')
                if 'notinthelast' in enumLST: enumLST.remove('notinthelast')
            enumSEL = self.selectDialog(list(sorted([l.title() for l in enumLST])),header="Select Operator",preselect=(enumLST.index(rule.get('operator')) if rule.get('operator') else -1),useDetails=False, multi=False)
            if not enumSEL is None: return enumLST[enumSEL]

        def __value(params: dict = None, rule: dict = None) -> Optional[list]:
            if rule is None:
                rule = {}
            if params is None:
                params = {}
            return self.getValue(params, rule)
            
        def __getRule(params: dict = None, rule: dict = None) -> Optional[dict]:
            if rule is None:
                rule = {"field": "", "operator": "", "value": []}
            if params is None:
                params = {}
            enumSEL = -1
            while not self.monitor.abortRequested() and not enumSEL is None:
                enumLST = [self.listitems.buildMenuListItem(key.title(),str(value),icon=_globals()._getDummyIcon(_globals()._getAbbr(key.title())),props={'key':key,'value':value}) for key, value in list(rule.items())]
                enumSEL = self.selectDialog(enumLST,header="Select method",preselect=-1, multi=False)
                if not enumSEL is None: rule.update({enumLST[enumSEL].getProperty('key'):({"field":__field,"operator":__operator,"value":__value}[enumLST[enumSEL].getProperty('key')])(params,rule)})
            return rule if rule.get('field') else None
            
        def __getRules(params: dict = None) -> dict:
            if params is None:
                params = {}
            enumSEL = -1
            eparams = params.copy()
            while not self.monitor.abortRequested() and not enumSEL is None:
                enumLST = [self.listitems.buildMenuListItem(key.title(),FileAccess.dumpJSON(params.get('rules',{}).get(key,[])),icon=_globals()._getDummyIcon(_globals()._getAbbr(key.title())),props={'key':key}) for key in ["and","or"]]
                enumSEL = self.selectDialog(enumLST,header="Edit Rules",multi=False)
                if not enumSEL is None:
                    if enumLST[enumSEL].getLabel() in ['And','Or']:
                        CONSEL  = -1
                        CONLKEY = enumLST[enumSEL].getProperty('key')
                        ruleLST = params.get('rules',{}).get(CONLKEY,[])
                        while not self.monitor.abortRequested() and not CONSEL is None:
                            andLST = []
                            for idx, value in enumerate(ruleLST):
                                andLST.append(self.listitems.buildMenuListItem('%s|'%(idx+1),FileAccess.dumpJSON(value),icon=_globals()._getDummyIcon(str(idx+1)),props={'idx':str(idx)}))
                                andLST.append(self.listitems.buildMenuListItem('  %s'%(LANGUAGE(32280)),"",icon=ICON,props={'key':'edit','idx':str(idx),'label2':FileAccess.dumpJSON(value)}))
                                andLST.append(self.listitems.buildMenuListItem('  %s'%(LANGUAGE(32281)),"",icon=ICON,props={'key':'delete','idx':str(idx)}))
                            andLST.insert(0,self.listitems.buildMenuListItem('[COLOR=white][B]%s[/B][/COLOR]'%(LANGUAGE(32173)),"",icon=ICON,props={'key':'add'}))
                            if len(ruleLST) > 0 and eparams != params: andLST.insert(1,self.listitems.buildMenuListItem('[COLOR=white][B]%s[/B][/COLOR]'%(LANGUAGE(32174)),"",icon=ICON,props={'key':'save'}))
                            CONSEL = self.selectDialog(andLST,header="Edit Rules",multi=False)
                            if not CONSEL is None:
                                if   andLST[CONSEL].getProperty('key') == 'add':
                                    rule = __getRule(params,{"field":"","operator":"","value":[]})
                                    if rule: ruleLST.append(rule)
                                elif andLST[CONSEL].getProperty('key') == 'save': 
                                    params.setdefault('rules',{})[CONLKEY] = ruleLST
                                    break
                                elif andLST[CONSEL].getProperty('key') == 'edit':
                                    idx  = int(andLST[CONSEL].getProperty('idx'))
                                    rule = __getRule(params,FileAccess.loadJSON(andLST[CONSEL].getProperty('label2')))
                                    if rule:
                                        ruleLST.pop(idx)
                                        ruleLST.insert(idx, rule)
                                elif andLST[CONSEL].getProperty('key') == 'delete':
                                    ruleLST.pop(int(andLST[CONSEL].getProperty('idx')))
            return params

        def __getOrder(params: dict = None) -> dict:
            if params is None:
                params = {}
            enumSEL = -1
            while not self.monitor.abortRequested() and not enumSEL is None:
                enumLST = [self.listitems.buildMenuListItem(key.title(),str(value).title(),icon=_globals()._getDummyIcon(_globals()._getAbbr(key.title()))) for key, value in list(params.get('order',{}).items())]
                enumLST.insert(0,self.listitems.buildMenuListItem(f'[COLOR=white][B]{LANGUAGE(32174)}[/B][/COLOR]',"",icon=ICON,props={'key':'save'}))
                enumSEL = self.selectDialog(enumLST,header="Edit Selection",preselect=-1,multi=False)
                if not enumSEL is None:
                    if   enumLST[enumSEL].getLabel() == 'Direction': params['order'].update({'direction':__order(params)})
                    elif enumLST[enumSEL].getLabel() == 'Method':    params['order'].update({'method':__method(params)})
                    elif enumLST[enumSEL].getProperty('key') == 'save': break
                    else: params['order'].update({enumLST[enumSEL].getLabel().lower(): not enumLST[enumSEL].getLabel2() == 'True'})
            return params

        try:
            path, params = path.split('?xsp=')
            params = FileAccess.loadJSON(params)
        except Exception:
            path, params = __mtype()
        self.log('buildDXSP, path = %s, params = %s'%(path,params))
        
        enumSEL = -1
        while not self.monitor.abortRequested() and not enumSEL is None:
            enumLST = [self.listitems.buildMenuListItem('Path',path,icon=ICON),self.listitems.buildMenuListItem('Order',FileAccess.dumpJSON(params.get('order',{})),icon=ICON),self.listitems.buildMenuListItem('Rules',FileAccess.dumpJSON(params.get('rules',{})),icon=ICON)]
            enumSEL = self.selectDialog(enumLST,header="Edit Dynamic Path", multi=False)
            if not enumSEL is None:
                if   enumLST[enumSEL].getLabel() == 'Path':  path, params = __mtype(params)
                elif enumLST[enumSEL].getLabel() == 'Order': params = __getOrder(params)
                elif enumLST[enumSEL].getLabel() == 'Rules': params = __getRules(params)
        
        rules = params.get('rules', {})
        if len(rules.get('and', [])) > 0 or len(rules.get('or', [])) > 0:
            url = '%s?xsp=%s'%(path,FileAccess.dumpJSON(params))
            self.log('buildDXSP, returning %s'%(url))
            return url

    def getValue(self, params: dict = None, rule: dict = None) -> Optional[list]:
        if rule is None:
            rule = {}
        if params is None:
            params = {}
        def __getInput() -> str:  return self.inputDialog("Enter Value\nSeparate by ',' ex. Action,Comedy",','.join([_globals()._unquoteString(value) for value in rule.get('value',[])]))
        def __getBrowse() -> str: return self.browseSources(default='|'.join([_globals()._unquoteString(value) for value in rule.get('value',[])]))
        enumLST = sorted(['Enter', 'Browse'])
        enumKEY = {'Enter':{'func':__getInput},'Browse':{'func':__getBrowse}}
        enumSEL = self.selectDialog(enumLST,header="Select Input",useDetails=False, multi=False)
        if not enumSEL is None: return [_globals()._quoteString(value) for value in (enumKEY[enumLST[enumSEL]].get('func')()).split(',')]
        
