#   Copyright (C) 2026 Lunatixz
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
from typing import Any, Optional
from variables import *
from jsonrpc import JSONRPC
from channels import Channels
import ratings
from .base import BaseRule, _intkey, _parseEDL, _DAY_RE, _NIGHT_RE

class ForceRebuild(BaseRule):
    """USAGE: Force this channel to rebuild on every build cycle.
    PARAMS (options): [0] enabled bool. runAction sets parameter['changed']=True
    on CHANNEL_CITEM so the builder treats it as modified."""


    def __init__(self):
        self.myId               = 400
        self.name               = "Force Rebuild"
        self.description        = "Force Rebuild All Channel Content."
        self.optionLabels       = ["Force Rebuild Channel"]
        self.optionValues       = [False]
        self.optionDescriptions = ["Always Force Rebuild Channel"]
        self.actions            = [RULES_ACTION_CHANNEL_CITEM]
        self.storedValues       = []


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,{True:LANGUAGE(30184),False:LANGUAGE(30021)}[bool(self.optionValues[0])]) #was the raw list, '[False]', unlike every other rule


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_CITEM:
            if self.optionValues[0]: parameter['changed'] = True
            self.log("runAction, setting changed = %s"%(self.optionValues[0]))
        return parameter


# myId=500 BUILD - duration accuracy options. START saves+overrides accurate/save/minDuration; STOP restores.
class DurationOptions(BaseRule): #BUILD_SOURCE RULES [500-507]
    """USAGE: Duration accuracy and storage options for the build.
    PARAMS (options): [0] duration type select, [1] store duration bool,
    [2] seek tolerance digit. runAction saves/overrides builder
    accurate/saveDuration/minDuration on CHANNEL_START and restores on STOP."""


    def __init__(self):
        self.myId               = 500
        self.name               = "Duration Options"
        self.description        = "Duration Options"
        self.optionLabels       = [LANGUAGE(30049),LANGUAGE(30052),LANGUAGE(32233)]
        self.optionValues       = [Globals.settings.getSettingInt('Duration_Type'),Globals.settings.getSettingBool('Store_Duration'),Globals.settings.getSettingInt('Seek_Tolerance')]
        self.optionDescriptions = [LANGUAGE(33049),LANGUAGE(33052),LANGUAGE(32233)] #one per label - a 4th entry here was read against a 3-option rule
        self.actions            = [RULES_ACTION_CHANNEL_START,RULES_ACTION_CHANNEL_STOP]
        self.selectBoxOptions   = [{LANGUAGE(30050):0,LANGUAGE(30051):1},[],list(range(0,900,5))]
        self.storedValues       = [[],[],[]]


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,self.optionValues)


    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0:
            self.onActionSelect(optionindex, LANGUAGE(30049))
            self.validateRange(optionindex, 0, 1, 0)
        elif optionindex == 2:
            self.onActionSelect(optionindex) #minDuration is an int from selectBoxOptions, not a bool - toggling turned 150 into False
        else:
            self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_START:
            self.storedValues[0] = inherited.accurateDuration
            self.storedValues[1] = inherited.saveDuration
            self.storedValues[2] = inherited.minDuration
            inherited.accurateDuration = self.optionValues[0]
            inherited.saveDuration     = self.optionValues[1]
            inherited.minDuration      = self.optionValues[2]
            self.log("runAction, setting accurateDuration = %s, saveDuration = %s, minDuration = %s"%(inherited.accurateDuration,inherited.saveDuration,inherited.minDuration))

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            inherited.accurateDuration = self.storedValues[0]
            inherited.saveDuration     = self.storedValues[1]
            inherited.minDuration      = self.storedValues[2]
            self.log("runAction, restoring accurateDuration = %s, saveDuration = %s, minDuration = %s"%(inherited.accurateDuration,inherited.saveDuration,inherited.minDuration))
        return parameter


# myId=501 BUILD - include extras/strm/3D/stream-details. START saves+overrides include flags; STOP restores.
class IncludeOptions(BaseRule):
    """USAGE: What file types to include when building the channel.
    PARAMS (options): [0] extras, [1] strm, [2] 3D, [3] stream-details (bools).
    runAction saves/overrides the builder include flags on CHANNEL_START,
    restores on CHANNEL_STOP."""


    def __init__(self):
        self.myId               = 501
        self.name               = "Include Options"
        self.description        = "Include Options"
        self.optionLabels       = [LANGUAGE(30053),LANGUAGE(30054),LANGUAGE(30055),LANGUAGE(30225)]
        self.optionValues       = [Globals.settings.getSettingBool('Enable_Extras'),Globals.settings.getSettingBool('Enable_Strms'),Globals.settings.getSettingBool('Enable_3D'),Globals.settings.getSettingBool('Enable_Details')]
        self.optionDescriptions = [LANGUAGE(33053),LANGUAGE(33054),LANGUAGE(33055),LANGUAGE(33225)]
        self.actions            = [RULES_ACTION_CHANNEL_START,RULES_ACTION_CHANNEL_STOP]
        self.storedValues       = [[],[],[],[]]


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,self.optionValues)


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_START:
            self.storedValues[0]   = builder.incExtras
            self.storedValues[1]   = builder.incStrms
            self.storedValues[2]   = builder.inc3D
            self.storedValues[3]   = builder.incStrmDetails
            builder.incExtras      = self.optionValues[0]
            builder.incStrms       = self.optionValues[1]
            builder.inc3D          = self.optionValues[2]
            builder.incStrmDetails = self.optionValues[3]
            self.log("runAction, setting incExtras = %s, incStrms = %s, inc3D = %s"%(builder.incExtras,builder.incStrms,builder.inc3D))

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            builder.incExtras      = self.storedValues[0]
            builder.incStrms       = self.storedValues[1]
            builder.inc3D          = self.storedValues[2]
            builder.incStrmDetails = self.storedValues[3]
            self.log("runAction, restoring incExtras = %s, incStrms = %s, inc3D = %s"%(builder.incExtras,builder.incStrms,builder.inc3D))
        return parameter


# myId=502 BUILD - pre-roll bumpers/ratings. START updates bctTypes[bumpers/ratings] (max/auto/chance/sources); STOP restores.
class PreRoll(BaseRule):
    """USAGE: Insert pre-roll bumpers/ratings before channel content.
    PARAMS (options): [0] enable (-1 auto/0 off), [1] chance %, [2]/[3] bumpers
    resource + folder, [4]/[5] ratings resource + folder. runAction updates
    builder.bctTypes['bumpers'/'ratings'] on CHANNEL_START, restores on STOP."""


    def __init__(self):
        self.myId               = 502
        self.name               = "Pre-Roll"
        self.description        = "Pre-Roll Options"
        self.optionLabels       = [LANGUAGE(30017),LANGUAGE(30139),LANGUAGE(30029),LANGUAGE(30028),"Bumpers Folder","Ratings Folder"]
        self.optionValues       = [Globals.settings.getSettingInt('Enable_Preroll'),Globals.settings.getSettingInt('Random_Pre_Chance'),Globals.settings.getSetting('Resource_Bumpers'),Globals.settings.getSetting('Resource_Ratings'),[os.path.join(FILLER_LOC,'Bumpers','')],[os.path.join(FILLER_LOC,'Ratings','')]]
        self.optionDescriptions = [LANGUAGE(33017),LANGUAGE(33139),LANGUAGE(33029),LANGUAGE(33028),"",""]
        self.actions            = [RULES_ACTION_CHANNEL_START,RULES_ACTION_CHANNEL_STOP]
        self.selectBoxOptions   = [{LANGUAGE(30022):-1,LANGUAGE(30021):0},list(range(0,101,1)),"","","",""]
        self.storedValues       = [{},{}]


    def onAction(self, optionindex: int) -> Any:
        if   optionindex in [0,1]: self.onActionSelect(optionindex)
        elif optionindex in [2,3]: self.onActionResources(optionindex, ftype={2:"bumpers",3:"ratings"}[optionindex])
        elif optionindex in [4,5]: self.onActionMultiBrowse(optionindex, header="%s for %s"%(LANGUAGE(32080), {4:"Bumpers",5:"Ratings"}[optionindex]), exclude=[12,13,14,15,16,21,22])
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_START:
            # dict() copies: .get() hands back the LIVE sub-dict, so the update()
            # below mutated the snapshot in place and the STOP restore was a no-op.
            # bctTypes is shared across every channel in a build, so per-channel
            # preroll overrides used to leak into all later channels.
            self.storedValues[0] = dict(builder.bctTypes.get('bumpers',{}))
            self.storedValues[1] = dict(builder.bctTypes.get('ratings',{}))
            builder.bctTypes['bumpers'].update({"max":self.optionValues[0], "auto":self.optionValues[0] == -1, "enabled":bool(self.optionValues[0]), "chance":self.optionValues[1],"sources":{"ids":self.optionValues[2].split('|'),"paths":self.optionValues[4]}})
            builder.bctTypes['ratings'].update({"max":self.optionValues[0], "auto":self.optionValues[0] == -1, "enabled":bool(self.optionValues[0]), "chance":self.optionValues[1],"sources":{"ids":self.optionValues[3].split('|'),"paths":self.optionValues[5]}})
            self.log("runAction, setting bctTypes = %s"%(builder.bctTypes))

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            builder.bctTypes['bumpers'] = self.storedValues[0]
            builder.bctTypes['ratings'] = self.storedValues[1]
            self.log("runAction, restoring bctTypes = %s"%(builder.bctTypes))
        return parameter


# myId=503 BUILD - post-roll adverts/trailers (+extras). START updates bctTypes; STOP restores.
class PostRoll(BaseRule):
    """USAGE: Insert post-roll adverts/trailers (+ extras) after content.
    PARAMS (options): [0] enable (-1/0/1/2/3), [1] chance %, [2]/[3] adverts
    resource + folder, [4]/[5] trailers resource + folder, [6]/[7] include
    KODI trailers/extras bools. runAction updates builder.bctTypes on
    CHANNEL_START, restores on CHANNEL_STOP."""


    def __init__(self):
        self.myId               = 503
        self.name               = "Post-Roll"
        self.description        = "Post-Roll Options"
        self.optionLabels       = [LANGUAGE(30019),LANGUAGE(30134),LANGUAGE(30030),"Adverts Folder",LANGUAGE(30031),"Trailers Folder",LANGUAGE(30126),LANGUAGE(30053)]
        self.optionValues       = [Globals.settings.getSettingInt('Enable_Postroll'),Globals.settings.getSettingInt('Random_Post_Chance'),Globals.settings.getSetting('Resource_Adverts'),[os.path.join(FILLER_LOC,'Adverts','')],Globals.settings.getSetting('Resource_Trailers'),[os.path.join(FILLER_LOC,'Trailers','')],Globals.settings.getSettingBool('Include_Trailers_KODI'),Globals.settings.getSettingBool('Include_Extras_KODI')]
        self.optionDescriptions = [LANGUAGE(33019),LANGUAGE(33139),LANGUAGE(33030),"",LANGUAGE(33031),"",LANGUAGE(33126),LANGUAGE(33233)]
        self.actions            = [RULES_ACTION_CHANNEL_START,RULES_ACTION_CHANNEL_STOP]
        self.selectBoxOptions   = [{LANGUAGE(30022):-1,LANGUAGE(30021):0,LANGUAGE(30026):1,LANGUAGE(30024):2,LANGUAGE(30025):3},list(range(0,101,1)),[]]
        self.storedValues       = [{},{},{}] #[0]=adverts [1]=trailers [2]=extras - extras is mutated by runAction and must be restorable too


    def onAction(self, optionindex: int) -> Any:
        if   optionindex in [0,1]: self.onActionSelect(optionindex)
        elif optionindex in [2,4]: self.onActionResources(optionindex, ftype={2:"adverts",4:"trailers"}[optionindex])
        elif optionindex in [3,5]: self.onActionMultiBrowse(optionindex, header="%s for %s"%(LANGUAGE(32080),{3:"Adverts",5:"Trailers"}[optionindex]), exclude=[12,13,14,15,16,21,22])
        elif optionindex in [6,7]: self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_START:
            # dict() copies - see PreRoll: .get() aliases the live sub-dict, so the
            # update() below mutated the snapshot and STOP restored nothing.
            self.storedValues[0] = dict(builder.bctTypes.get('adverts',{}))
            self.storedValues[1] = dict(builder.bctTypes.get('trailers',{}))
            self.storedValues[2] = dict(builder.bctTypes.get('extras',{})) #extras is mutated below but had no snapshot at all, so its changes persisted for the rest of the build
            builder.bctTypes['adverts'].update({"min":self.optionValues[0] , "max":builder.limit, "auto":self.optionValues[0] == -1, "enabled":bool(self.optionValues[0]), "chance":self.optionValues[1],"sources":{"ids":self.optionValues[2].split('|'),"paths":self.optionValues[3]}})
            builder.bctTypes['trailers'].update({"min":self.optionValues[0], "max":builder.limit, "auto":self.optionValues[0] == -1, "enabled":bool(self.optionValues[0]), "chance":self.optionValues[1],"sources":{"ids":self.optionValues[4].split('|'),"paths":self.optionValues[5]},"incKODI":self.optionValues[6]})
            builder.bctTypes['extras'].update({"min":self.optionValues[0]  , "max":builder.limit, "auto":self.optionValues[0] == -1, "enabled":bool(self.optionValues[0]), "chance":self.optionValues[1],"sources":{"ids":[]                             ,"paths":[]}                  ,"incKODI":self.optionValues[7]})
            self.log("runAction, setting bctTypes = %s"%(builder.bctTypes))

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            builder.bctTypes['adverts'].update(self.storedValues[0])
            builder.bctTypes['trailers'].update(self.storedValues[1])
            builder.bctTypes['extras'].update(self.storedValues[2])
            self.log("runAction, restoring bctTypes = %s"%(builder.bctTypes))
        return parameter


# myId=504 BUILD - interleave set size + repeat. START saves+overrides interleaveSet/Repeat; STOP restores.
class InterleaveValue(BaseRule):
    """USAGE: Interleave content across sources.
    PARAMS (options): [0] interleave set select (0-25), [1] repeat bool.
    runAction saves/overrides builder.interleaveSet/Repeat on CHANNEL_START,
    restores on CHANNEL_STOP."""


    def __init__(self):
        self.myId               = 504
        self.name               = LANGUAGE(30192)
        self.description        = LANGUAGE(34179)
        self.optionLabels       = [LANGUAGE(30179),LANGUAGE(30211)]
        self.optionValues       = [Globals.settings.getSettingInt('Interleave_Set'), Globals.settings.getSettingBool('Interleave_Repeat')]
        self.optionDescriptions = [LANGUAGE(34179),LANGUAGE(33211)]
        self.actions            = [RULES_ACTION_CHANNEL_START,RULES_ACTION_CHANNEL_STOP]
        self.selectBoxOptions   = [list(range(0,26,1))]
        self.storedValues       = [[],[]]


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,self.optionValues[0])


    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0: self.onActionSelect(optionindex)
        else:                self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_START:
            self.storedValues[0] = builder.interleaveSet
            self.storedValues[1] = builder.interleaveRepeat
            builder.interleaveSet    = self.optionValues[0]
            builder.interleaveRepeat = self.optionValues[1]
            self.log("runAction, setting interleaveSet = %s, interleaveRepeat = %s"%(builder.interleaveSet, builder.interleaveRepeat))

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            builder.interleaveSet    = self.storedValues[0]
            builder.interleaveRepeat = self.storedValues[1]
            self.log("runAction, restoring interleaveSet = %s, interleaveRepeat = %s"%(builder.interleaveSet, builder.interleaveRepeat))

        return parameter


# myId=600 BUILD - seasonal/holiday content injection (FILEARRAY_PRE builds a fileArray from holiday queries).
class SeasonalRule(BaseRule): #BUILD_SELECT RULES [600-699]
    """USAGE: Seasonal/holiday content injection during the build.
    PARAMS (options): [0] internal holiday query list (path/method/enum/limits/
    sort/filter/holiday). runAction on BUILD_FILEARRAY_PRE builds a fileArray
    from the queries (cached per path) and sets the channel's holiday logo."""
    """
    SeasonalRule
    """


    def __init__(self):
        self.myId               = 600
        self.name               = "Seasonal"
        self.description        = "Automatically Populate Channels with Seasonal Media."
        self.optionLabels       = ["Holiday"]
        self.optionValues       = [[{"path":"","method":"","enum":"","limits":{},"sort":{},"filter":{},"holiday":{}}]]
        self.optionDescriptions = ["INTERNAL USE ONLY!"]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILEARRAY_PRE]
        self.storedValues       = [[]]


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,self.optionValues[0][0].get('holiday',{}).get('name','None'))


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_BUILD_FILEARRAY_PRE:
            if self.optionValues[0][0].get('holiday',{}):
                try:
                    if builder.pDialog: self.updateProgress(builder, LANGUAGE(32335))
                    self.log(f"[{citem['id']}] runAction, {self.optionValues[0][0]['holiday']['name']}")
                    for query in self.optionValues[0]:
                        citem['logo'] = (query.get('holiday',{}).get('logo') or LOGO_SEASONAL)
                        if query["key"].startswith(tuple(TV_TYPES)): #filter out extras/specials
                            if not builder.incExtras:
                                # If filter is a single rule (has 'field'), wrap in 'and' first
                                if query["filter"].get("field") and not query["filter"].get("and"):
                                    query["filter"] = {"and": [query["filter"]]}
                                query["filter"].setdefault("and",[]).extend([{"field":"season" ,"operator":"greaterthan","value":"0"},
                                                                             {"field":"episode","operator":"greaterthan","value":"0"}])
                            else:
                                query['filter']['and'] = [r for r in query['filter'].get("and", []) if not (('season' in r or 'episode' in r) and r.get("value") == "0")]
                                query['filter']['and'] = Globals._setDictLST(query['filter']['and'])
                        # Cache buildFileList result per path to avoid repeated JSONRPC calls
                        path = query.get('path','')
                        cache_key = f'seasonal.{citem["id"]}.{FileAccess._getMD5(path)}'
                        cached = builder.jsonRPC.cache.get(cache_key)
                        if cached is not None:
                            self.storedValues[0].append(cached)
                        else:
                            result = builder.buildFileList(citem, path, 'video', (query.get('limit') or builder.limit), query.get('sort',{}), builder.limits, query)
                            if result: builder.jsonRPC.cache.set(cache_key, result, expiration=datetime.timedelta(hours=1))
                            self.storedValues[0].append(result)
                    return [fileList for fileList in self.storedValues[0] if fileList] #fileArray
                except Exception as e: self.log(f"[{citem['id']}] runAction, failed! {e}", xbmc.LOGERROR)
                return []
        return parameter


# myId=505 BUILD - sort method/order (List.Sort enums, class-cached). START overrides builder.sort; STOP restores.
class HandleMethodOrder(BaseRule):
    """USAGE: Sort method/order for the channel's file list.
    PARAMS (options): [0] method (List.Sort enum), [1] order, [2] ignore
    articles bool, [3] use artist sort bool. runAction saves/overrides
    builder.sort on CHANNEL_START, restores on CHANNEL_STOP."""
    """Rule 505: Override sort method and order for channel builds.

    Caches sort/order enum lookups at class level to avoid repeated JSONRPC
    Introspect calls on every instantiation (allRules → copy → __init__).
    """

    _cached_sort  = None
    _cached_order = None

    def __init__(self):
        self.myId               = 505
        self.name               = LANGUAGE(32232)
        self.description        = LANGUAGE(33232)
        self.optionLabels       = ['Method','Order','Ignore Articles','Ignore Artist Sort Name']
        self.optionValues       = ['random','ascending',True,True]
        self.optionDescriptions = ["","","",""]
        self.actions            = [RULES_ACTION_CHANNEL_START,RULES_ACTION_CHANNEL_STOP]
        self.selectBoxOptions   = [self.getSort(), self.getOrder()]
        self.storedValues       = [[],[],[],[],[]]


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,self.optionValues)


    def getSort(self) -> list:
        if HandleMethodOrder._cached_sort is None:
            HandleMethodOrder._cached_sort = JSONRPC().getEnums("List.Sort",type="method")
        return HandleMethodOrder._cached_sort


    def getOrder(self) -> list:
        if HandleMethodOrder._cached_order is None:
            HandleMethodOrder._cached_order = JSONRPC().getEnums("List.Sort",type="order")
        return HandleMethodOrder._cached_order


    def onAction(self, optionindex: int) -> Any:
        if optionindex in [2,3]: self.onActionToggleBool(optionindex)
        else:                    self.onActionSelect(optionindex, self.optionLabels[optionindex])
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_START:
            # snapshot, never alias: builder.sort is shared across channels,
            # an in-place update would leak this override into every later build.
            self.storedValues[0] = dict(builder.sort)
            builder.sort.update({"method":self.optionValues[0],"order":self.optionValues[1],"ignorearticle":self.optionValues[2],"useartistsortname":self.optionValues[3]})
            self.log("runAction, setting sort to %s"%(builder.sort))

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            builder.sort = dict(self.storedValues[0])
            self.log("runAction, restoring sort to %s"%(builder.sort))

        return parameter


# myId=506 BUILD - list limit/end/start. START overrides builder.limit+limits; STOP restores.
class HandleLimits(BaseRule):
    """USAGE: Pagination limits for the channel's content query.
    PARAMS (options): [0] limit select, [1] end, [2] start (digits).
    runAction saves/overrides builder.limit and builder.limits on CHANNEL_START,
    restores on CHANNEL_STOP."""


    def __init__(self):
        self.myId               = 506
        self.name               = LANGUAGE(32263)
        self.description        = LANGUAGE(33015)
        self.optionLabels       = ['Limit','Limits End','Limits Start']
        self.optionValues       = [Globals.settings.getSettingInt('Page_Limit'),-1,0]
        self.optionDescriptions = [f"Force Limit [{Globals.settings.getSettingInt('Page_Limit')}:Default]","Force End [-1:Auto, 0:Unlimited]","Force Start [-1:Unlimited, 0:Auto]"]
        self.actions            = [RULES_ACTION_CHANNEL_START,RULES_ACTION_CHANNEL_STOP]
        self.selectBoxOptions   = [[0,10,25,50,100,250,500,1000]]
        self.storedValues       = [[],{}]


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,self.optionValues)


    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0: self.onActionSelect(optionindex)
        else:
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex,-1,self.selectBoxOptions[0][-1] if self.storedValues[1].get('total',0) == 0 else self.storedValues[1].get('total'),25)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_START:
            self.storedValues[0] = builder.limit
            self.storedValues[1] = dict(builder.limits) #copy - builder.limits is a shared dict the update() below would otherwise mutate in place, making the restore a no-op and leaking end/start into later channels
            builder.limit = self.optionValues[0]
            builder.limits.update({"end":self.optionValues[1],"start":self.optionValues[2]})
            self.log("runAction, setting limit to %s, limits to %s"%(builder.limit,builder.limits))

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            builder.limit = self.storedValues[0]
            builder.limits.update(self.storedValues[1])
            self.log("runAction, restoring limit to %s, limits to %s"%(builder.limit,builder.limits))

        return parameter


# myId=700 BUILD - force season/episode order on the interleaved filelist.
class Dayparting(BaseRule): #BUILD_SOURCE [500-507]
    """USAGE: Use different content sources by time of day.
    PARAMS (options): [0] day path, [1] night path, [2] night start hour,
    [3] night end hour. CHANNEL_START swaps citem['path'] to the day/night
    source by local hour; CHANNEL_STOP restores the original path."""

    def __init__(self):
        self.myId               = 507
        self.name               = LANGUAGE(32285)
        self.description        = LANGUAGE(33285)
        self.optionLabels       = [LANGUAGE(32286),LANGUAGE(32287),LANGUAGE(32288),LANGUAGE(32289)]
        self.optionValues       = ['','',22,6]
        self.optionDescriptions = [LANGUAGE(33285),LANGUAGE(33285),LANGUAGE(33285),LANGUAGE(33285)]
        self.actions            = [RULES_ACTION_CHANNEL_START,RULES_ACTION_CHANNEL_STOP]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        if   optionindex in (0,1): self.onActionBrowse(optionindex, type=0, heading=self.optionLabels[optionindex], mask=xbmc.getSupportedMedia('video'))
        elif optionindex in (2,3):
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex, 0, 23, 22)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_START:
            self.storedValues[0] = citem.get('path', [])
            hour = int(datetime.datetime.now().strftime('%H'))
            ns, ne = int(self.optionValues[2]), int(self.optionValues[3])
            # Wrap-around (ns > ne, e.g. 22->6) must cover BOTH sides of midnight.
            # The old `(hour >= ns) if ns > ne else ...` left 00:00-05:59 as daytime.
            night = (hour >= ns or hour < ne) if ns > ne else (ns <= hour < ne)
            path = self.optionValues[1] if night else self.optionValues[0]
            if path:
                self.updateProgress(inherited, LANGUAGE(32351))
                citem['path'] = [path] if isinstance(path, str) else path
        elif actionid == RULES_ACTION_CHANNEL_STOP:
            if self.storedValues[0]:
                citem['path'] = self.storedValues[0]
        return parameter
class PathKeywordFilter(BaseRule): #BUILD_SELECT [600-699]
    """USAGE: Include or exclude files whose path contains given keywords.
    PARAMS (options): [0] mode select (Include|Exclude), [1] keywords textbox
    (|-separated). FILELIST_PRE filters the flat file list before ordering."""

    def __init__(self):
        self.myId               = 601
        self.name               = LANGUAGE(32290)
        self.description        = LANGUAGE(33290)
        self.optionLabels       = [LANGUAGE(32291),LANGUAGE(32292)]
        self.optionValues       = [0,'']
        self.optionDescriptions = [LANGUAGE(33290),LANGUAGE(33290)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.selectBoxOptions   = [{'Exclude':0,'Include':1}] #was Disabled/Enabled - this is a mode, not a toggle (runAction: 1=keep matches, 0=drop them)
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        if   optionindex == 0: self.onActionSelect(optionindex, LANGUAGE(32291))
        elif optionindex == 1:
            self.onActionTextBox(optionindex)
            self.validateTextBox(optionindex, 500)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        keywords = [k.strip().lower() for k in str(self.optionValues[1]).split('|') if k.strip()]
        if parameter and keywords and isinstance(parameter, list):
            self.updateProgress(inherited, LANGUAGE(32339))
            def _match(item):
                fle = str(item.get('file','')).lower()
                return any(k in fle for k in keywords)
            keep = _match if self.optionValues[0] == 1 else (lambda i: not _match(i))
            parameter = [i for i in parameter if keep(i)]
        return parameter
class AudioLangPreference(BaseRule): #BUILD_SELECT [600-699]
    """USAGE: Prefer files whose name or stream carries a language tag.
    PARAMS (options): [0] audio lang textbox, [1] sub lang textbox (e.g. eng,
    jpn; [ENG], .eng., multi). Defaults to the current Kodi language.
    FILELIST_PRE keeps matching items (by filename tag OR stream language)
    when any match."""


    def __init__(self):
        self.myId               = 602
        self.name               = LANGUAGE(32293)
        self.description        = LANGUAGE(33293)
        self.optionLabels       = [LANGUAGE(32294),LANGUAGE(32295)]
        self.optionValues       = [self._defaultLang(),'']
        self.optionDescriptions = [LANGUAGE(33293),LANGUAGE(33293)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.storedValues       = [[]]


    @staticmethod
    def _defaultLang() -> str:
        """Current Kodi language code ('eng', 'deu', ...) as a sensible default."""
        try:
            lang = xbmc.getLanguage(xbmc.ISO_639_2)  # 3-letter ISO code
            if isinstance(lang, str) and re.match(r'^[a-z]{2,3}$', lang.strip(), re.I):
                return lang.strip().lower()
        except Exception:
            pass
        try:
            lang = str(Globals._getLanguage()).replace('_', '-').split('-')[0].lower()
            if re.match(r'^[a-z]{2,3}$', lang):
                return lang
        except Exception:
            pass
        return ''


    @staticmethod
    def _streamMatch(item: dict, lang: str, streamkey: str = 'audio') -> bool:
        """True if any stream of streamkey (audio/subtitle) matches the language."""
        lang = (lang or '').lower()
        if not lang: return False
        want = lang[:3]
        for track in (item.get('streamdetails', {}).get(streamkey) or []):
            sl = str(track.get('language', '') or '').lower()
            if sl and (sl == lang or (want and sl[:3] == want)):
                return True
        return False


    def _matches(self, item: dict, lang: str, streamkey: str) -> bool:
        lang = (lang or '').lower()
        if not lang: return False
        fle = str(item.get('file', '')).lower()
        if any(t in fle for t in (lang, '[%s]' % lang, '.%s.' % lang, 'multi')):
            return True
        return self._streamMatch(item, lang, streamkey)


    def onAction(self, optionindex: int) -> Any:
        self.onActionTextBox(optionindex)
        self.validateTextBox(optionindex, 32)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if not parameter or not isinstance(parameter, list):
            return parameter
        if not (str(self.optionValues[0] or '').strip() or str(self.optionValues[1] or '').strip()):
            return parameter
        self.updateProgress(inherited, LANGUAGE(32340))
        matches = [i for i in parameter
                   if self._matches(i, self.optionValues[0], 'audio')
                   or self._matches(i, self.optionValues[1], 'subtitle')]
        return matches if matches else parameter
class RatingFilter(BaseRule): #BUILD_SELECT [600-699]
    """USAGE: Skip programmes rated above a threshold or matching a genre.
    PARAMS (options): [0] max MPAA select, [1] genre deny textbox (|-separated).
    FILELIST_PRE drops over-rated / denied-genre items before ordering.
    Item ratings from any system (FSK, BBFC, ...) are interpreted to MPAA
    severity via ratings.rank()."""

    def __init__(self):
        self.myId               = 603
        self.name               = LANGUAGE(32296)
        self.description        = LANGUAGE(33296)
        self.optionLabels       = [LANGUAGE(32297),LANGUAGE(32298)]
        self.optionValues       = [0,'']
        self.optionDescriptions = [LANGUAGE(33296),LANGUAGE(33296)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.selectBoxOptions   = [{'Off':0,'G':1,'PG':2,'PG-13':3,'R':4,'NC-17':5}]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        if   optionindex == 0: self.onActionSelect(optionindex, LANGUAGE(32297))
        elif optionindex == 1:
            self.onActionTextBox(optionindex)
            self.validateTextBox(optionindex, 500)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if not parameter or not isinstance(parameter, list):
            return parameter
        maxrank = int(self.optionValues[0] or 0)
        denied = [g.strip().lower() for g in str(self.optionValues[1]).split('|') if g.strip()]
        if not maxrank and not denied:
            return parameter
        self.updateProgress(inherited, LANGUAGE(32341))
        out = []
        for item in parameter:
            if maxrank and ratings.rank(item.get('mpaa','')) > maxrank:
                continue
            if denied:
                genres = [str(g).lower() for g in (item.get('genre') or [])]
                if any(g in genres for g in denied):
                    continue
            out.append(item)
        return out
class DurationRangeFilter(BaseRule): #BUILD_SELECT [600-699]
    """USAGE: Keep only programmes within a duration range.
    PARAMS (options): [0] min minutes, [1] max minutes (0 = no limit).
    FILELIST_PRE drops items outside the range before ordering."""

    def __init__(self):
        self.myId               = 604
        self.name               = LANGUAGE(32299)
        self.description        = LANGUAGE(33299)
        self.optionLabels       = [LANGUAGE(32300),LANGUAGE(32301)]
        self.optionValues       = [0,0]
        self.optionDescriptions = [LANGUAGE(33299),LANGUAGE(33299)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionDigitBox(optionindex)
        self.validateDigitBox(optionindex, 0, 600, 0)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if not parameter or not isinstance(parameter, list):
            return parameter
        lo = int(self.optionValues[0] or 0) * 60
        hi = int(self.optionValues[1] or 0) * 60
        if not lo and not hi:
            return parameter
        self.updateProgress(inherited, LANGUAGE(32342))
        out = []
        for item in parameter:
            dur = int(item.get('duration') or item.get('runtime') or 0)
            if lo and dur < lo: continue
            if hi and dur > hi: continue
            out.append(item)
        return out
class ForceRandom(BaseRule):
    """USAGE: Force random ordering of the channel's content.
    PARAMS (options): [0] enabled bool. runAction sets method=random on
    FILEARRAY_PRE and shuffles the fileList on FILELIST_PRE."""


    def __init__(self):
        self.myId               = 605
        self.name               = LANGUAGE(30182)
        self.description        = LANGUAGE(33183)
        self.optionLabels       = [LANGUAGE(30182)]
        self.optionValues       = [True]
        self.optionDescriptions = [LANGUAGE(33183)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILEARRAY_PRE,RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        # was a bare return: the 'enabled' bool could never be toggled off
        return self.onActionToggleBool(optionindex)


    def runAction(self, actionid: str, citem: dict, fileList: Any, builder: Any) -> Any:
        if not self.optionValues[0]: return fileList #option[0] was never read, so toggling the rule off did nothing
        if actionid == RULES_ACTION_CHANNEL_BUILD_FILEARRAY_PRE:
            self.updateProgress(builder, LANGUAGE(32349))
            self.storedValues[0] = dict(builder.sort) # copy, not alias - see rule 505
            builder.sort.update({"method":"random"})
            self.log("runAction, setting sort to %s"%(builder.sort))

        elif actionid == RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE:
            self.updateProgress(builder, LANGUAGE(32350))
            builder.sort = dict(self.storedValues[0])
            self.log("runAction, restoring sort and forcing random shuffle of %s items"%(len(fileList)))
            return Globals._randomShuffle(fileList)
        return fileList


# myId=701 BUILD - even show distribution (chunk episodes + interleave movies). START sets even flags; FILELIST_PRE reorders; STOP restores.
class CommercialBreak(BaseRule): #BUILD_SOURCE RULES [500-508]
    """USAGE: Split long programmes at EDL commercial markers or midpoint for mid-roll fillers.
    PARAMS (options): [0] Minimum programme minutes to split (int)."""

    def __init__(self):
        self.myId               = 508
        self.name               = 'Commercial Break Split'
        self.description        = 'Split long programmes into act segments so mid-roll fillers can be injected.'
        self.optionLabels       = ['Minimum Duration (min)']
        self.optionValues       = [45]
        self.optionDescriptions = [self.description]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_POST]
        self.storedValues       = [[]]

    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0:
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex, 15, 360, 45)
        return self.optionValues[optionindex]

    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_BUILD_FILELIST_POST and isinstance(parameter, list):
            min_secs = int(self.optionValues[0] or 45) * 60
            out = []
            for item in parameter:
                dur = int(item.get('duration', 0) or 0) if isinstance(item, dict) else 0
                if dur < min_secs or item.get('media') == 'music':
                    out.append(item)
                    continue
                edl = [e for e in _parseEDL(item.get('file', '')) if e[2] == 3 and 60 < e[0] < (dur - 60)]
                split_at = int(edl[0][0]) if edl else (dur // 2)
                part1 = dict(item, duration=split_at)
                part2 = dict(item, duration=dur - split_at, seek=split_at)
                out.extend((part1, part2))
            return out
        return parameter
class SpecialEventOverride(BaseRule): #BUILD_SELECT RULES [600-699]
    """USAGE: Override channel path during a scheduled date/hour window (special events/marathons).
    PARAMS (options): [0] Month (0=any), [1] Day (0=any), [2] Start Hour, [3] End Hour, [4] Override Path."""

    def __init__(self):
        self.myId               = 606
        self.name               = 'Special Event Override'
        self.description        = 'Temporarily override the channel path during a specific date and hour window.'
        self.optionLabels       = ['Month (0=Any)', 'Day (0=Any)', 'Start Hour (0-23)', 'End Hour (0-23)', 'Override Path']
        self.optionValues       = [0, 0, 0, 24, '']
        self.optionDescriptions = [self.description] * 5
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_PATH]
        self.storedValues       = [[]]

    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0:
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex, 0, 12, 0)
        elif optionindex == 1:
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex, 0, 31, 0)
        elif optionindex in (2, 3):
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex, 0, 24, 0 if optionindex == 2 else 24)
        elif optionindex == 4:
            self.onActionTextBox(optionindex)
            self.validateTextBox(optionindex, 2000)
        return self.optionValues[optionindex]

    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_BUILD_PATH and str(self.optionValues[4]).strip():
            now = datetime.datetime.now()
            m, d, sh, eh = int(self.optionValues[0] or 0), int(self.optionValues[1] or 0), int(self.optionValues[2] or 0), int(self.optionValues[3] or 24)
            if (m == 0 or now.month == m) and (d == 0 or now.day == d) and (sh <= now.hour < eh):
                self.log('[%s] SpecialEventOverride active -> %s' % (citem.get('id'), self.optionValues[4]))
                return str(self.optionValues[4]).strip()
        return parameter
