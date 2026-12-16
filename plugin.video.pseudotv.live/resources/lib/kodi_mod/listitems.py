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
from kodi_mod.properties import Properties
_GUARD_LOCK        = threading.Lock()

class ListItems(object):
    dialog = None
    # =========================================================================
    # Listitem InfoTag Type Definitions
    # Maps ListItem property names to their expected Python types.
    # Used by cleanInfo() to validate and coerce metadata before set_info().
    # =========================================================================
    class ListitemTypes:
        """Kodi ListItem InfoTag type validation maps."""
        
        MUSIC = {'tracknumber'             : (int,),  #integer (8)
                 'discnumber'              : (int,),  #integer (2)
                 'duration'                : (int,),  #integer (245) - duration in seconds
                 'year'                    : (int,),  #integer (1998)
                 'genre'                   : (tuple,list),  
                 'album'                   : (str,),  
                 'artist'                  : (str,),  
                 'title'                   : (str,),  
                 'rating'                  : (float,),#float - range is between 0 and 10
                 'userrating'              : (int,),  #integer - range is 1..10
                 'lyrics'                  : (str,),
                 'playcount'               : (int,),  #integer (2) - number of times this item has been played
                 'lastplayed'              : (str,),  #string (Y-m-d h:m:s = 2009-04-05 23:16:04)
                 'mediatype'               : (str,),  #string - "music", "song", "album", "artist"
                 'dbid'                    : (int,),  #integer (23) - Only add this for items which are part of the local db. You also need to set the correct 'mediatype'!
                 'listeners'               : (int,),  #integer (25614)
                 'musicbrainztrackid'      : (str,list),
                 'musicbrainzartistid'     : (str,list),
                 'musicbrainzalbumid'      : (str,list),
                 'musicbrainzalbumartistid': (str,list),
                 'comment'                 : (str,),  
                 'count'                   : (int,),  #integer (12) - can be used to store an id for later, or for sorting purposes
                 # 'size'                    : (int,), #long (1024) - size in bytes
                 'date'                    : (str,),} #string (d.m.Y / 01.01.2009) - file date

        VIDEO = {'genre'                   : (tuple,list),
                 'country'                 : (str,list),
                 'year'                    : (int,),  #integer (2009)
                 'episode'                 : (int,),  #integer (4)
                 'season'                  : (int,),  #integer (1)
                 'sortepisode'             : (int,),  #integer (4)
                 'sortseason'              : (int,),  #integer (1)
                 'episodeguide'            : (str,),
                 'showlink'                : (str,list),
                 'top250'                  : (int,),  #integer (192)
                 'setid'                   : (int,),  #integer (14)
                 'tracknumber'             : (int,),  #integer (3)
                 'rating'                  : (float,),#float (6.4) - range is 0..10
                 'userrating'              : (int,),  #integer (9) - range is 1..10 (0 to reset)
                 'playcount'               : (int,),  #integer (2) - number of times this item has been played
                 'overlay'                 : (int,),  #integer (2) - range is 0..7. See Overlay icon types for values
                 'cast'                    : (list,),
                 'castandrole'             : (list,tuple),
                 'director'                : (str,list),
                 'mpaa'                    : (str,),
                 'plot'                    : (str,),
                 'plotoutline'             : (str,),
                 'title'                   : (str,),
                 'originaltitle'           : (str,),
                 'sorttitle'               : (str,),
                 'duration'                : (int,),  #integer (245) - duration in seconds
                 'studio'                  : (str,list),
                 'tagline'                 : (str,),
                 'writer'                  : (str,list),
                 'tvshowtitle'             : (str,list),
                 'premiered'               : (str,),  #string (2005-03-04)
                 'status'                  : (str,),
                 'set'                     : (str,),
                 'setoverview'             : (str,),
                 'tag'                     : (str,list),
                 'imdbnumber'              : (str,),  #string (tt0110293) - IMDb code
                 'code'                    : (str,),  #string (101) - Production code
                 'aired'                   : (str,),  #string (2008-12-07) 
                 'credits'                 : (str,list),
                 'lastplayed'              : (str,),  #string (Y-m-d h:m:s = 2009-04-05 23:16:04)
                 'album'                   : (str,),
                 'artist'                  : (list,),
                 'votes'                   : (str,),
                 'path'                    : (str,),
                 'trailer'                 : (str,),
                 'dateadded'               : (str,),  #string (Y-m-d h:m:s = 2009-04-05 23:16:04)
                 'mediatype'               : (str,),  #mediatype	string - "video", "movie", "tvshow", "season", "episode" or "musicvideo"
                 'dbid'                    : (int,),  #integer (23) - Only add this for items which are part of the local db. You also need to set the correct 'mediatype'!
                 'count'                   : (int,),  #integer (12) - can be used to store an id for later, or for sorting purposes
                 # 'size'                    : (int,),  #long (1024) - size in bytes
                 'date'                    : (str,),} #string (d.m.Y / 01.01.2009) - file date
    
    def __init__(self, service: Optional[_Service] = None):
        if service is None: service = _Service()
        self.jsonRPC    = service.jsonRPC
        self.cache      = service.cache
        self.monitor    = service.monitor

    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG('%s: %s'%(self.__class__.__name__,msg),level)
    
    def getListItem(self, label: str = '', label2: str = '', path: str = '', offscreen: bool = False) -> xbmcgui.ListItem:
        return xbmcgui.ListItem(label,label2,path,offscreen)

    def infoTagVideo(self, offscreen: bool = False) -> xbmc.InfoTagVideo:
        return xbmc.InfoTagVideo(offscreen)

    def InfoTagMusic(self, offscreen: bool = False) -> xbmc.InfoTagMusic:
        return xbmc.InfoTagMusic(offscreen)

    def buildDictListItem(self, listitem: xbmcgui.ListItem) -> dict:
        item = {'label'       : listitem.getLabel(),
                'label2'      : listitem.getLabel2(),
                'file'        : listitem.getPath(),
                'isFolder'    : listitem.isFolder(),
                'isSelected'  : listitem.isSelected(),
                'dateadded'   : listitem.getDateTime(),
                'videoInfoTag': listitem.getVideoInfoTag(),#todo expand
                'musicInfoTag': listitem.getMusicInfoTag(),#todo expand
                'uniqueid '   : {},
                'art'         : {},
                'rating'      : {},
                'votes'       : {},
                'properties'  : {}}
                      
        for key in ['imdb','tvdb','tmdb','anidb']:
            uid = listitem.getUniqueID(key)
            if uid: item['uniqueID'][key] = uid
            rat = listitem.getRating(key)
            if rat: item['rating'][key] = rat
            vot = listitem.getVotes(key)
            if vot: item['votes'][key] = vot
            
        for key in  ['thumb', 'poster', 'banner', 'fanart', 'clearart', 'clearlogo', 'landscape', 'icon']:
            val = listitem.getArt(key)
            if val: item['art'][key] = val
                
        for key in self.getEnums("List.Fields.Files", type='items') + ['citem','catchup-id','stop','start','idx','friendly','plot','customproperties','runtime','originalpath','remote']:
            val = listitem.getProperty(key)
            if val: item[key] = val
            
        for prop in ['StartOffset', 'IsPlayable', 'AspectRatio']:
            val = listitem.getProperty(prop)
            if val: item['properties'][prop] = val
                
        # item['fitem'] = _globals()._decodePlot(item.get('Plot'))
        return item

    def buildItemListItem(self, item: dict, media: str = 'video', offscreen: bool = False, playable: bool = True) -> Optional[xbmcgui.ListItem]:
        try:
            info       = item.copy()
            art        = (info.pop('art'              ,{}) or {})
            cast       = (info.pop('cast'             ,[]) or [])
            uniqueid   = (info.pop('uniqueid'         ,{}) or {})
            streamInfo = (info.pop('streamdetails'    ,{}) or {})
            properties = (info.pop('customproperties' ,{}) or {})
            if 'citem'   in info: properties.update({'citem'  :info.pop('citem')})   # write dump to single key
            if 'pvritem' in info: properties.update({'pvritem':info.pop('pvritem')}) # write dump to single key
          
            if media != 'video': #unify default artwork for music.
                art['poster'] = _globals()._getThumb(info,opt=1)
                art['fanart'] = _globals()._getThumb(info)
                
            listitem = self.getListItem(info.pop('label',''), info.pop('label2',''), info.pop('file',''), offscreen=offscreen)
            listitem.setArt(art)
            
            infoTag = ListItemInfoTag(listitem, media)
            info, properties = self.cleanInfo(info,media,properties)
            infoTag.set_info(info)
            if not media.lower() == 'music': 
                infoTag.set_cast(cast)
                if isinstance(uniqueid, dict):
                    infoTag.set_unique_ids(uniqueid)
                
            for ainfo in streamInfo.get('audio',[]):    infoTag.add_stream_info('audio'   , ainfo)
            for vinfo in streamInfo.get('video',[]):    infoTag.add_stream_info('video'   , vinfo)
            for sinfo in streamInfo.get('subtitle',[]): infoTag.add_stream_info('subtitle', sinfo)
            
            for key, pvalue in list(properties.items()): listitem.setProperty(key, self.cleanProp(pvalue))
            if playable: listitem.setProperty("IsPlayable","true")
            else:        listitem.setIsFolder(True)
            return listitem
        except Exception as e: LOG("ListItems: buildItemListItem, failed!\n%s\n%s"%(e,item), xbmc.LOGERROR)
            
    def buildMenuListItem(self, label: str = "", label2: str = "", icon: str = ICON, url: str = "", info: dict = None, art: dict = None, props: dict = None, offscreen: bool = False, media: str = 'video') -> xbmcgui.ListItem:
        if props is None:
            props = {}
        if art is None:
            art = {}
        if info is None:
            info = {}
        if not art: art = {'thumb':icon,'logo':icon,'icon':icon}
        listitem = self.getListItem(label, label2, url, offscreen=offscreen)
        listitem.setIsFolder(True)
        listitem.setPath(url)
        listitem.setArt(art)
        if info:
            infoTag = ListItemInfoTag(listitem, media)
            info, _ = self.cleanInfo(info,media)
            infoTag.set_info(info)
        [listitem.setProperty(key, self.cleanProp(pvalue)) for key, pvalue in list(props.items())]
        return listitem
          
    def cleanInfo(self, ninfo: dict, media: str = 'video', properties: Optional[dict] = None) -> tuple:
        """Validate and coerce info dict values to match Kodi InfoTag type schema.
        
        Unknown keys are moved to properties (custom listitem properties).
        Known keys with wrong types are converted when possible.
        None values are stripped (Kodi set_info ignores them).
        Nested dicts/lists of dicts are recursed.
        
        Args:
            ninfo:   dict of info metadata (modified in-place and returned)
            media:   'video' or 'music' — selects the ListitemTypes schema
            properties: dict to collect custom properties (created on first call)
        
        Returns:
            (ninfo, properties) tuple
        """
        if properties is None: properties = {}
        schema = ListItems.ListitemTypes.MUSIC if media == 'music' else ListItems.ListitemTypes.VIDEO
        keys_to_pop = []
        for key, value in list(ninfo.items()):
            types = schema.get(key)
            if types is None: # unknown key — move to custom properties
                keys_to_pop.append(key)
                properties[key] = value
                continue
            if value is None: # Kodi set_info ignores None; strip it
                keys_to_pop.append(key)
                continue
            if isinstance(value, types): # already correct type
                pass
            else: # attempt type coercion — try each type in schema order
                converted = False
                for typ in types:
                    try:
                        ninfo[key] = typ(value)
                        converted = True
                        break
                    except (ValueError, TypeError):
                        continue
                if not converted: # could not coerce — strip bad value
                    self.log("cleanInfo, type coercion failed: key=%s, value=%s, types=%s"%(key, repr(value), types), xbmc.LOGDEBUG)
                    keys_to_pop.append(key)
                    continue
            # recurse into nested structures
            if isinstance(ninfo[key], dict):
                ninfo[key], properties = self.cleanInfo(ninfo[key], media, properties)
            elif isinstance(ninfo[key], list):
                for idx, item in enumerate(ninfo[key]):
                    if isinstance(item, dict):
                        ninfo[key][idx], properties = self.cleanInfo(item, media, properties)
        for key in keys_to_pop: ninfo.pop(key, None)
        return ninfo, properties

    def cleanProp(self, pvalue: Any) -> str:
        if       isinstance(pvalue,dict): return FileAccess.dumpJSON(pvalue)
        elif     isinstance(pvalue,list): return '|'.join(map(str, pvalue))
        elif not isinstance(pvalue,str):  return str(pvalue)
        else:                             return pvalue
          
