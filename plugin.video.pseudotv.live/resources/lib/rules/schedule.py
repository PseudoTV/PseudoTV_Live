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

class EvenShowsRule(BaseRule): #BUILD_SCHEDULE RULES [700-799]
    """USAGE: Distribute shows evenly (chunk episodes, interleave movies).
    PARAMS (options): [0] even chunk size select (0-25), [1] force episode bool,
    [2] force random bool (mutually exclusive with [1]). runAction on
    CHANNEL_START/FILELIST_PRE reorders the fileList, restores on STOP."""


    def __init__(self):
        self.myId               = 701
        self.name               = LANGUAGE(30121)
        self.description        = LANGUAGE(33121)
        self.optionLabels       = [LANGUAGE(30180),LANGUAGE(30181),LANGUAGE(30182)]
        self.optionValues       = [Globals.settings.getSettingInt('Enable_Even'),Globals.settings.getSettingBool('Enable_Even_Force_Episode'),Globals.settings.getSettingBool('Enable_Even_Force_Random')]
        self.optionDescriptions = [LANGUAGE(33121),LANGUAGE(33181),LANGUAGE(30182)]
        self.actions            = [RULES_ACTION_CHANNEL_START,RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE,RULES_ACTION_CHANNEL_STOP]
        self.selectBoxOptions   = [list(range(0,26,1))]
        self.storedValues       = [[],[],[],{},[]]


    def toggle(self, optionindex: int):
        if optionindex == 1:
            if self.optionValues[2]: self.optionValues[2] = not self.optionValues[optionindex]
        elif optionindex == 2:
            if self.optionValues[1]: self.optionValues[1] = not self.optionValues[optionindex]


    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0: self.onActionSelect(optionindex,self.optionLabels[optionindex])
        else:
            self.onActionToggleBool(optionindex)
            self.toggle(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_START:
            self.storedValues[0] = builder.enableEven
            self.storedValues[1] = builder.evenEpisode
            self.storedValues[2] = builder.evenShuffle
            builder.enableEven   = bool(self.optionValues[0])
            builder.evenEpisode  = bool(self.optionValues[1])
            builder.evenShuffle  = bool(self.optionValues[2])
            self.log("runAction, setting enableEven = %s, evenEpisode = %s, evenShuffle = %s"%(builder.enableEven, builder.evenEpisode, builder.evenShuffle))

        elif actionid == RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE:
            if self.optionValues[0] and isinstance(parameter, list) and len(parameter) > 0:
                self.updateProgress(builder, LANGUAGE(32338))
                self.storedValues[3] = {}
                self.storedValues[4] = []
                showArray, movies = self._sortShows(parameter, bool(self.optionValues[1]), bool(self.optionValues[2]))
                return self._mergeShows(showArray, movies, builder)

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            builder.enableEven  = self.storedValues[0]
            builder.evenEpisode = self.storedValues[1]
            builder.evenShuffle = self.storedValues[2]
            self.storedValues   = [[],[],[],{},[]]
            self.log("runAction, restoring enableEven = %s, evenEpisode = %s, evenShuffle = %s"%(builder.enableEven, builder.evenEpisode, builder.evenShuffle))
        return parameter


    def _chunkEpisodes(self, showArray: dict = None):
        if showArray is None:
            showArray = {}
        for show, episodes in showArray.items():
            yield show, [episodes[i : i + self.optionValues[0]] for i in range(0, len(episodes), self.optionValues[0])]


    def _sortShows(self, fileItems: list, episode_order: bool = False, random_order: bool = False) -> tuple:
        """Partition file items into TV shows and movies, with optional deduplication.

        Uses a set of item IDs for O(1) dedup when episode_order=True,
        instead of O(n) 'item not in list' checks.
        """
        try:
            seen_ids = set()
            for item in fileItems:
                type    = item.get('type', '')
                title   = item.get('showtitle')
                item_id = item.get('id') or item.get('file')
                if title and type.startswith(tuple(TV_TYPES)):
                    if episode_order:
                        if item_id and item_id in seen_ids: continue
                        if item_id: seen_ids.add(item_id)
                    self.storedValues[3].setdefault(title, []).append(item)
                else:
                    if episode_order:
                        if item_id and item_id in seen_ids: continue
                        if item_id: seen_ids.add(item_id)
                    self.storedValues[4].append(item)
            if random_order:
                self.storedValues[3] = Globals._randomShuffle(self.storedValues[3])
                self.storedValues[4] = Globals._randomShuffle(self.storedValues[4])
            return dict(self._chunkEpisodes(self.storedValues[3])), self.storedValues[4]
        except Exception as e: self.log("runAction, _sortShows failed! %s"%(e), xbmc.LOGERROR)
        return {}, []


    def _mergeShows(self, shows: dict = None, movies: list = None, inherited: Any = None) -> list:
        if movies is None:
            movies = []
        if shows is None:
            shows = {}
        try:
            movie_queue = deque(movies or [])
            show_keys   = list(shows.keys())

            all_chunks  = [chunk for chunks in shows.values() for chunk in chunks]

            total_slots = len(all_chunks)
            if total_slots == 0: return list(movie_queue)
            movies_per_slot = len(movie_queue) / total_slots
            accumulator = 0.0

            nfileList   = []
            while not inherited.monitor.abortRequested() and shows:
                for show in show_keys[:]:  # Iterate over a copy of keys
                    if show not in shows: continue
                    chunks = shows[show]
                    if chunks:
                        accumulator += movies_per_slot
                        try: nfileList.extend(chunks.pop(0) if isinstance(chunks, list) else next(chunks))# If it's a list, pop(0) is still slow; if it's a generator, use next()
                        except (IndexError, StopIteration):
                            del shows[show]
                            show_keys.remove(show)

                        while not inherited.monitor.abortRequested() and accumulator >= 1.0 and movie_queue:
                            nfileList.append(movie_queue.popleft())
                            accumulator -= 1.0
                    else:
                        del shows[show]
                        show_keys.remove(show)
            nfileList.extend(movie_queue)
            return nfileList
        except Exception as e: self.log("runAction, _mergeShows failed! %s"%(e), xbmc.LOGERROR)
        return []


# myId=706 BUILD - pad the guide schedule out to Min_Days (TIME_POST cycles the fileList).
class ForceEpisodeOrder(BaseRule):
    """USAGE: Force season/episode order during the build, regardless of the order
    the playlist/folder handed the files over.
    PARAMS (options): [0] enabled bool. [B]Default:[/B] OFF - EvenShowDistribution(701)
    already interleaves, so enable this only when you want S/E order without the
    even-chunking.
    HOW IT WORKS: one FILELIST_PRE hook - the only dispatch point where an ordering
    rule may legally rewrite the list (builder.py). Stable-sorts the whole list so
    each show's episodes land in S/E order, then round-robin merges the shows with
    movies interleaved by COMPOSING EvenShowsRule's working _sortShows/_mergeShows
    rather than reimplementing them. No builder state is touched, so there is nothing
    to restore on CHANNEL_STOP. Dispatch is sorted by myId, so 700 runs before 701
    and 701 consumes 700's already-ordered output."""


    def __init__(self):
        self.myId               = 700
        self.name               = LANGUAGE(30181)
        self.description        = LANGUAGE(33181)
        self.optionLabels       = [LANGUAGE(30181)]
        self.optionValues       = [False]
        self.optionDescriptions = [LANGUAGE(33181)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.storedValues       = []


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def _sortKey(self, item: dict) -> tuple:
        # TV grouped by show then season/episode; everything else (movies, music,
        # bumpers) to the tail. int(... or 0) tolerates the '' season/episode some
        # scrapers emit - int('') would raise and abort the whole rule.
        if item.get('showtitle') and str(item.get('type','')).startswith(tuple(TV_TYPES)):
            return (0, str(item.get('showtitle')), int(item.get('season',0) or 0), int(item.get('episode',0) or 0))
        return (1, '', 0, 0, item.get('year',0))


    def runAction(self, actionid: str, citem: dict, parameter: Any, builder: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE and self.optionValues[0] \
           and isinstance(parameter, list) and parameter:
            self.updateProgress(builder, LANGUAGE(32336))
            sortedList = list(sorted(parameter, key=self._sortKey)) #stable - ties keep arrival order
            # Throwaway EvenShowsRule so its storedValues[3]/[4] partition is fresh per
            # dispatch. Chunk size 1 = classic one-episode-per-show-per-pass cadence.
            helper = EvenShowsRule()
            helper.optionValues = [1, False, False]
            shows, movies = helper._sortShows(sortedList, False, False)
            self.log('runAction, ordered %s items into %s shows + %s movies'%(len(parameter), len(shows), len(movies)))
            return helper._mergeShows(shows, movies, builder)
        return parameter


# myId=605 BUILD - force random sort. FILEARRAY_PRE sets method=random; FILELIST_PRE restores + shuffles.
class PadScheduling(BaseRule):
    """USAGE: Pad the guide schedule out to Min_Days.
    PARAMS (options): [0] enabled bool. runAction on CHANNEL_BUILD_TIME_POST
    cycles the fileList until the schedule reaches now + MIN_GUIDEDAYS,
    stamping sequential start/stop times."""


    def __init__(self):
        self.myId               = 706
        self.name               = "Pad Scheduling"
        self.description        = f"Pad EPG with duplicates to meet minimum EPG requirement [{MIN_GUIDEDAYS} days]"
        self.optionLabels       = ["Pad Scheduling"]
        self.optionValues       = [True]
        self.optionDescriptions = [""]
        self.actions            = [RULES_ACTION_CHANNEL_START, RULES_ACTION_CHANNEL_BUILD_TIME_POST,RULES_ACTION_CHANNEL_STOP]
        self.storedValues       = [[],[]]


    def onAction(self, optionindex: int) -> Any:
        # was a bare return: the single 'enabled' bool could never be toggled off
        return self.onActionToggleBool(optionindex)


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        self.log('[%s] runAction, actionid = %s,'%(citem.get('id'),actionid))
        if actionid == RULES_ACTION_CHANNEL_START:
            self.storedValues[0]    = inherited.padScheduling
            inherited.padScheduling = self.optionValues[0]
            self.log("runAction, setting padScheduling to %s"%(inherited.padScheduling))

        elif actionid == RULES_ACTION_CHANNEL_BUILD_TIME_POST:
            # Pad scheduling with duplicates to meet minimum guide requirements
            # (Min_Days). Loops the content pool so the guide never runs blank after
            # a few hours. Pre-calculates needed iterations, logs only first/last
            # to reduce log spam.
            if inherited.padScheduling and len(parameter) > 0:
                iters  = cycle(parameter)
                added  = 0
                totDur = 0
                # .get: a list not yet time-stamped by an earlier rule has no 'stop'
                # and the raw ['stop'] raised KeyError, killing the whole build step.
                start  = parameter[-1].get('stop', 0)
                idx    = len(parameter)
                now    = Globals._getGMTstamp()
                target = now + (MIN_GUIDEDAYS * 86400)
                while not inherited.monitor.abortRequested() and start < target:
                    idx    += 1
                    item    = next(iters).copy()
                    dur     = int(item.get('duration') or 0)
                    item["idx"]   = idx
                    item['start'] = start
                    item['stop']  = start + dur
                    start   = item['stop']
                    totDur += dur
                    added  += 1
                    parameter.append(item)
                    self.updateProgress(inherited, LANGUAGE(32337))
                self.log("[%s] addScheduling, padded %s items, totDur = %s"%(citem['id'],added,totDur))

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            inherited.padScheduling = self.storedValues[0]
            self.log("runAction, restoring padScheduling to %s"%(inherited.padScheduling))

        return parameter


# myId=300 BUILD/PLAYER - resume/pause state engine (cached filelist, resume URL, playlist truncation on playback).
class PauseRule(BaseRule): #PRE-BUILD RULES [300]
    """USAGE: Resume/pause state engine (cached filelist + resume URL).
    PARAMS (options): [0] enabled bool, [1] resume filelist (self-generated,
    leave blank). runAction across 13 actions maintains the cached filelist,
    truncates the resume playlist on PLAYBACK_RESUME, and persists resume
    progress on PLAYER_CHANGE/STOP."""


    def __init__(self):
        self.myId               = 300
        self.name               = LANGUAGE(32230)
        self.description        = LANGUAGE(33228)
        self.optionLabels       = [LANGUAGE(32231),"FileList"]
        self.optionValues       = [True,""]
        self.optionDescriptions = [LANGUAGE(32231),"Self Generated, Please leave blank!"]
        self.actions            = [RULES_ACTION_PLAYBACK_RESUME, RULES_ACTION_PLAYER_START, RULES_ACTION_PLAYER_CHANGE, RULES_ACTION_PLAYER_STOP, RULES_ACTION_CHANNEL_START, RULES_ACTION_CHANNEL_STOP, RULES_ACTION_CHANNEL_BUILD_FILEARRAY_PRE, RULES_ACTION_CHANNEL_BUILD_FILEARRAY_POST, RULES_ACTION_CHANNEL_BUILD_FILELIST_POST, RULES_ACTION_CHANNEL_BUILD_FILELIST_RETURN, RULES_ACTION_CHANNEL_BUILD_TIME_PRE, RULES_ACTION_CHANNEL_CITEM, RULES_ACTION_CHANNEL_TEMP_CITEM]
        self.storedValues       = [[],[],False]


    def onAction(self, optionindex: int) -> Any:
        # was a bare return: option[0] 'enabled' could never be toggled off
        return self.onActionToggleBool(optionindex)


    def _getURL(self, id: int) -> str:
        return 'http://%s/filelist/%s'%(Globals.properties.getRemoteHost(),self._getKey(id))


    def _addIDX(self, key: str):
        keys = set(Globals.settings.getCacheSetting(RESUME_INDEX, FileAccess._getMD5(RESUME_INDEX), default={}))
        keys.add(key)
        return Globals.settings.setCacheSetting(RESUME_INDEX, keys, FileAccess._getMD5(RESUME_INDEX), datetime.timedelta(days=84))


    def _delIDX(self, key: str):
        keys = set(Globals.settings.getCacheSetting(RESUME_INDEX, FileAccess._getMD5(RESUME_INDEX), default={}))
        if key in list(keys): keys.pop(key)
        return Globals.settings.setCacheSetting(RESUME_INDEX, keys, FileAccess._getMD5(RESUME_INDEX), datetime.timedelta(days=84))


    def _chkIDX(self):
        keys = set(Globals.settings.getCacheSetting(RESUME_INDEX, FileAccess._getMD5(RESUME_INDEX), default={}))
        valid = {k for k in keys if Globals.settings.getCacheSetting(k, FileAccess._getMD5(k), default={})}
        return Globals.settings.setCacheSetting(RESUME_INDEX, valid, FileAccess._getMD5(RESUME_INDEX), datetime.timedelta(days=84))


    def _getKey(self, id: int) -> str:
        return '%s.json'%(FileAccess._getMD5('%s.%s'%(Globals.properties.getFriendlyName(),id)))


    def _getTotDuration(self, id: int, filelist: list = None) -> float:
        if filelist is None:
            filelist = []
        if not hasattr(self, '_jsonrpc'): self._jsonrpc = JSONRPC()
        return self._jsonrpc.getTotDuration(filelist)


    def _buildSchedule(self, citem: dict, filelist: list, builder: Any) -> dict:
        self.log('[%s] _buildSchedule, filelist = %s'%(citem.get('id'),len(filelist)))
        self._builder = builder
        duration = self._getTotDuration(citem.get('id'), filelist)
        updated = self._getResumeData(citem.get('id')).get('updated',{})
        try:    viewed = '%s: %s (%s)'%(LANGUAGE(32250),Globals._epochTime(updated.get('time'), tz=False).strftime(BACKUP_TIME_FORMAT),updated.get('instance'))
        except Exception: viewed = LANGUAGE(32251)
        return builder.buildCells(citem, duration=duration, entries=1,
                                  info={"title":'%s (%s)'%(citem.get('name'),LANGUAGE(32145)),
                                        "episodetitle":viewed,
                                        "plot":'%s: %s\nSize: %s\nRuntime: ~%s hrs.'%(LANGUAGE(32249),Globals._epochTime(time.time(),tz=False).strftime(BACKUP_TIME_FORMAT),len(filelist),round(duration//60//60)),
                                        "art":{"thumb":LOGO,"poster":LOGO_POSTER,"fanart":LOGO_LANDSCAPE,"landscape":LOGO_LANDSCAPE,"logo":citem.get('logo',LOGO),"icon":citem.get('logo',LOGO)}})

    def _setResume(self, id: int, filelist: list = None, resume: dict = None):
        if resume is None:
            resume = {"idx": 0, "position": 0.0, "total": 0.0, "file": "", "updated": {"instance": "", "time": -1}}
        if filelist is None:
            filelist = []
        key = self._getKey(id)
        self._addIDX(key)
        self.log("[%s] runAction, _setResume: filelist = %s, resume = %s, key = %s, url = %s"%(id,len(filelist),resume,key,self.optionValues[1]))
        friendly = Globals.properties.getFriendlyName()
        if resume.get('updated',{}).get('instance') == friendly: return Globals.settings.setCacheSetting(key, {'resume':resume,'filelist':filelist}, FileAccess._getMD5(key), datetime.timedelta(days=84))
        elif self.optionValues[1]:                               return self._builder.jsonRPC.requestURL(self.optionValues[1],payload={'uuid':Globals.settings.getMYUUID(),'name':friendly,'payload':{'resume':resume,'filelist':filelist}},
                                                                                                   cache={"cache":Globals.settings.cache, "checksum":ADDON_VERSION, "life": datetime.timedelta(minutes=15)})


    def _getResumeData(self, id: int) -> dict:
        key = self._getKey(id)
        self.log("[%s] runAction, _getResumeData: key = %s, url = %s"%(id,key,self.optionValues[1]))
        if self.optionValues[1]: return self._builder.jsonRPC.requestURL(self.optionValues[1])
        else:                    return Globals.settings.getCacheSetting(key, FileAccess._getMD5(key), default={})


    def _getResume(self, id: int) -> dict:
        return (self._getResumeData(id).get('resume') or {"idx":0,"position":0.0,"total":0.0,"file":"","updated":{"instance":"","time":-1}})


    def _getFilelist(self, id: int) -> list:
        return (self._getResumeData(id).get('filelist') or [])


    def _getPlaylist(self, id: int) -> list:
        resume   = self._getResume(id)
        filelist = self._getFilelist(id)
        if len(filelist) > 0:
            for idx, item in enumerate(filelist):
                if item.get('file') == resume.get('file',-1):
                    resume.update({'idx':0})
                    item['resume'] = resume
                    filelist = filelist[idx:]
                    if self._setResume(id, filelist, resume): break
        self.log('[%s] runAction, _getPlaylist: filelist = %s, resume = %s'%(id,len(filelist),resume))
        return filelist


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        self.log('[%s] runAction, actionid = %s,'%(citem.get('id'),actionid))
        if actionid == RULES_ACTION_CHANNEL_START:
            self._chkIDX()
            self.storedValues[0]    = inherited.padScheduling
            self.storedValues[1]    = self._getFilelist(citem.get('id'))
            inherited.padScheduling = False #disable guide padding with duplicates to fill quota.
            self.log("[%s] runAction, setting padScheduling = %s"%(citem.get('id'),inherited.padScheduling))

        elif actionid == RULES_ACTION_CHANNEL_CITEM:
            try:
                parameter["rules"][self.myId]["values"].update({1:self._getURL(parameter.get('id'))})
                self.log("runAction, updated rule values = %s"%( parameter["rules"][self.myId]["values"]), xbmc.LOGERROR)
            except Exception as e:
                self.log("runAction, updated rule values failed! %s"%(e), xbmc.LOGERROR)

        # elif actionid == RULES_ACTION_CHANNEL_TEMP_CITEM:
            # parameter['resume'] = True

        elif actionid == RULES_ACTION_CHANNEL_BUILD_FILEARRAY_PRE: #load cached filelist if not outdated, else new buildFileList
            if self._getTotDuration(citem.get('id'), self.storedValues[1]) >= (MIN_GUIDEDAYS * 86400):
                self.log("[%s] runAction, returning valid cached filelist = %s"%(citem.get('id'),len(self.storedValues[1])))
                return [self.storedValues[1]]

        elif actionid == RULES_ACTION_CHANNEL_BUILD_FILEARRAY_POST: #check if cached filelist is the same as existing filelist.
            if [self.storedValues[1]] != parameter: self.storedValues[2] = True #finish building new filelist extend filelist.
            elif len(self.storedValues[1]) > 0: return True #use cached filelist

        elif actionid == RULES_ACTION_CHANNEL_BUILD_FILELIST_POST:#update cached filelist
            if self.storedValues[2] and len(parameter) > 0:
                self.log("[%s] runAction, updating fileList (%s) extending by (%s)"%(citem.get('id'),len(self.storedValues[1]),len(parameter)))
                self.storedValues[1].extend(parameter)
                self._setResume(citem.get('id'), self.storedValues[1], self._getResume(citem.get('id')))

        elif actionid == RULES_ACTION_CHANNEL_BUILD_FILELIST_RETURN:
            if parameter:
                self.log("[%s] runAction, returning fileList (%s)"%(citem.get('id'),len(self.storedValues[1])))
                return self.storedValues[1]

        elif actionid == RULES_ACTION_CHANNEL_BUILD_TIME_PRE:
            if len(parameter) > 0:
                # Builder carries no .xmltv handle, so the original
                # inherited.xmltv.clrProgrammes() raised AttributeError on every build
                # and was eaten by runActions' blanket except - the paused channel's
                # single-entry schedule never got built. Guarded now so the gap is
                # explicit instead of a silent crash.
                clrProgrammes = getattr(getattr(inherited, 'xmltv', None), 'clrProgrammes', None)
                if clrProgrammes is not None and clrProgrammes(citem):
                    self.updateProgress(inherited, LANGUAGE(32352))
                    return self._buildSchedule(citem, parameter, inherited)
                self.log("[%s] runAction, no xmltv handle to clear programmes - paused schedule skipped"%(citem.get('id')), xbmc.LOGDEBUG)

        elif actionid == RULES_ACTION_CHANNEL_STOP:
            inherited.padScheduling = self.storedValues[0]
            self.storedValues[1] = []
            self.log("[%s] runAction, restoring padScheduling = %s"%(citem.get('id'),inherited.padScheduling))

        elif actionid == RULES_ACTION_PLAYBACK_RESUME:
            return self._getPlaylist(citem.get('id'))

        elif actionid == RULES_ACTION_PLAYER_START:
            self.storedValues[1] = self._getFilelist(citem.get('id'))

        elif actionid in [RULES_ACTION_PLAYER_CHANGE, RULES_ACTION_PLAYER_STOP]:
            # 'resume' only exists once a checkpoint has run - a bare .get().get()
            # chain raised AttributeError on the first change/stop of a session.
            resume = (parameter or {}).get('resume') or {}
            if resume.get('updated'):
                self.log("[%s] runAction, updating resume = %s"%(citem.get('id'),resume))
                self._setResume(citem.get('id'),self.storedValues[1],resume)

        return parameter

# myId=1100 SERVE - exclude this channel from the served M3U/XMLTV (M3U_FILTER/XMLTV_FILTER).
class UnwatchedFirst(BaseRule): #BUILD_SCHEDULE [700-799]
    """USAGE: Play unwatched programmes first.
    PARAMS (options): [0] enabled bool. FILELIST_PRE stable-partitions items
    with playcount==0 to the front, applied after ordering rules."""

    def __init__(self):
        self.myId               = 702
        self.name               = LANGUAGE(32302)
        self.description        = LANGUAGE(33302)
        self.optionLabels       = [LANGUAGE(32303)]
        self.optionValues       = [False]
        self.optionDescriptions = [LANGUAGE(33302)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if self.optionValues and self.optionValues[0] and isinstance(parameter, list):
            self.updateProgress(inherited, LANGUAGE(32343))
            unwatched = [i for i in parameter if not (i.get('playcount') or 0)]
            watched   = [i for i in parameter if (i.get('playcount') or 0)]
            parameter = unwatched + watched
        return parameter
class SeriesMarathon(BaseRule): #BUILD_SCHEDULE [700-799]
    """USAGE: Play a limited run of episodes from one show before switching.
    PARAMS (options): [0] max episodes per run select (1-25). FILELIST_PRE
    caps consecutive same-show items by deferring the excess to the end."""

    def __init__(self):
        self.myId               = 703
        self.name               = LANGUAGE(32304)
        self.description        = LANGUAGE(33304)
        self.optionLabels       = [LANGUAGE(32305)]
        self.optionValues       = [0]
        self.optionDescriptions = [LANGUAGE(33304)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.selectBoxOptions   = [{LANGUAGE(30021):0, **{str(i):i for i in range(1,26)}}] #Off must be selectable, otherwise the cap could be set but never cleared
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionSelect(optionindex, LANGUAGE(32305))
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        cap = int(self.optionValues[0] or 0)
        if not cap or not isinstance(parameter, list):
            return parameter
        self.updateProgress(inherited, LANGUAGE(32344))
        ordered, deferred = [], []
        cur_show, run = None, 0
        for item in parameter:
            show = item.get('showtitle') or item.get('tvshowid') or ''
            if show == cur_show and show:
                run += 1
                if run > cap:
                    deferred.append(item)
                    continue
            else:
                cur_show, run = show, 1
            ordered.append(item)
        return ordered + deferred
class RecentFirst(BaseRule): #BUILD_SCHEDULE [700-799]
    """USAGE: Pull recently added programmes to the front.
    PARAMS (options): [0] recent days (0-365). FILELIST_PRE partitions items
    whose dateadded is within N days to the front."""

    def __init__(self):
        self.myId               = 704
        self.name               = LANGUAGE(32306)
        self.description        = LANGUAGE(33306)
        self.optionLabels       = [LANGUAGE(32307)]
        self.optionValues       = [0]
        self.optionDescriptions = [LANGUAGE(33306)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionDigitBox(optionindex)
        self.validateDigitBox(optionindex, 0, 365, 0)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        days = int(self.optionValues[0] or 0)
        if not days or not isinstance(parameter, list):
            return parameter
        self.updateProgress(inherited, LANGUAGE(32345))
        cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
        recent, rest = [], []
        for item in parameter:
            try:
                added = Globals._strpTime(str(item.get('dateadded','')), '%Y-%m-%d %H:%M:%S')
            except Exception:
                added = None
            (recent if (added and added >= cutoff) else rest).append(item)
        return recent + rest
class GenreWeighting(BaseRule): #BUILD_SCHEDULE [700-799]
    """USAGE: Give matching genres extra airtime.
    PARAMS (options): [0] genre keyword, [1] boost select (1-3x). FILELIST_PRE
    appends extra copies of matching items to increase their presence."""

    def __init__(self):
        self.myId               = 705
        self.name               = LANGUAGE(32308)
        self.description        = LANGUAGE(33308)
        self.optionLabels       = [LANGUAGE(32309),LANGUAGE(32310)]
        self.optionValues       = ['',1]
        self.optionDescriptions = [LANGUAGE(33308),LANGUAGE(33308)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE]
        self.selectBoxOptions   = ["",list(range(1,4,1))]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        if   optionindex == 0:
            self.onActionTextBox(optionindex)
            self.validateTextBox(optionindex, 100)
        elif optionindex == 1: self.onActionSelect(optionindex, LANGUAGE(32310))
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        kw = str(self.optionValues[0]).lower()
        boost = int(self.optionValues[1] or 1)
        if not kw or boost <= 1 or not isinstance(parameter, list):
            return parameter
        self.updateProgress(inherited, LANGUAGE(32346))
        extra = []
        for item in parameter:
            if any(kw in str(g).lower() for g in (item.get('genre') or [])):
                # Copies, not the same dict object: builder stamps start/stop/idx in
                # place per list position, so appended aliases would overwrite each
                # other's timestamps and the boost would never materialize (one hole
                # plus two overlapping entries at the tail).
                extra.extend([dict(item) for _ in range(boost - 1)])
        return parameter + extra
class ProgrammeSpacing(BaseRule): #BUILD_SCHEDULE [700-799]
    """USAGE: Insert a bumper at regular intervals.
    PARAMS (options): [0] interval minutes, [1] bumpers folder. TIME_POST re-stamps
    the schedule, inserting a short bumper item every N minutes of content."""

    def __init__(self):
        self.myId               = 707
        self.name               = LANGUAGE(32311)
        self.description        = LANGUAGE(33311)
        self.optionLabels       = [LANGUAGE(32312),LANGUAGE(32313)]
        self.optionValues       = [0,'']
        self.optionDescriptions = [LANGUAGE(33311),LANGUAGE(33311)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_TIME_POST]
        self.selectBoxOptions   = [list(range(0,121,5))]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        if   optionindex == 0: self.onActionSelect(optionindex, LANGUAGE(32312))
        elif optionindex == 1: self.onActionBrowse(optionindex, type=0, heading=self.optionLabels[optionindex], mask=xbmc.getSupportedMedia('video'))
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        interval = int(self.optionValues[0] or 0) * 60
        bumper_dir = self.optionValues[1]
        if not interval or not bumper_dir or not isinstance(parameter, list):
            return parameter
        self.updateProgress(inherited, LANGUAGE(32347))
        # Re-stamp: insert a bumper after every `interval` seconds of content.
        result, elapsed, idx = [], 0, 0
        start = float(parameter[0].get('start', 0)) if parameter and parameter[0].get('start') else 0
        for item in parameter:
            dur = int(item.get('duration') or 0)
            if not dur: continue #zero-length item would stamp start == stop and never advance elapsed
            if elapsed and elapsed // interval > (elapsed - dur) // interval:
                # Build through buildCells exactly like fillers.py does. The previous
                # hand-rolled dict had no label/type/genre/art and used the bumper
                # FOLDER as its file, so it rendered as a blank EPG entry pointing at
                # something unplayable.
                info = {'title':'Bumper','label':'Bumper','episodetitle':'Bumper',
                        'genre':['Fillers','Bumper'],'path':bumper_dir,'plot':bumper_dir,
                        'art':{"thumb":LOGO,"poster":LOGO_POSTER,"fanart":LOGO_LANDSCAPE,"landscape":LOGO_LANDSCAPE,"logo":LOGO,"icon":LOGO}}
                cells = inherited.buildCells(citem, 20, type='video', entries=1, info=info) if getattr(inherited, 'buildCells', None) else []
                for cell in cells:
                    cell.update({'start':start, 'stop':start + 20, 'idx':idx, 'filler':True})
                    result.append(cell)
                    start += 20
                    idx += 1
                    elapsed += 20 #count the bumper too, otherwise spacing drifts 20s every insert
            item['start'] = start
            item['stop'] = start + dur
            item['idx'] = idx
            start += dur
            elapsed += dur
            idx += 1
            result.append(item)
        return result
class PrimeTimeBlock(BaseRule): #BUILD_SCHEDULE [700-799]
    """USAGE: Reserve a time window for a chosen content type.
    PARAMS (options): [0] start HH:MM, [1] end HH:MM, [2] target keyword (genre/
    title/type). TIME_PRE reorders the queue so matching items land in the window."""

    def __init__(self):
        self.myId               = 708
        self.name               = LANGUAGE(32314)
        self.description        = LANGUAGE(33314)
        self.optionLabels       = [LANGUAGE(32315),LANGUAGE(32316),LANGUAGE(32317)]
        self.optionValues       = ['20:00','23:00','']
        self.optionDescriptions = [LANGUAGE(33314),LANGUAGE(33314),LANGUAGE(33314)]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_TIME_PRE]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        if   optionindex in (0,1):
            self.onActionTimeBox(optionindex)
            self.validateTimeBox(optionindex)
        elif optionindex == 2:
            self.onActionTextBox(optionindex)
            self.validateTextBox(optionindex, 200)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if not isinstance(parameter, list) or len(parameter) < 2:
            return parameter
        kw = str(self.optionValues[2]).lower()
        if not kw: return parameter
        matches, rest = [], []
        for i in parameter:
            if kw in str(i.get('title','')).lower() or any(kw in str(g).lower() for g in (i.get('genre') or [])):
                matches.append(i)
            else: rest.append(i)
        if not matches: return parameter
        self.updateProgress(inherited, LANGUAGE(32348))
        # [0]=start HH:MM was previously read by onAction but never applied here - the
        # rule only keyword-front-moved, so the time window was pure decoration. Rotate
        # the non-matching content so the match block begins at the first slot at/after
        # the configured start time. [1]=end is informational: stop times are owned by
        # the schedule re-stamp, not by a pre-reorder.
        try:
            hh, mm = str(self.optionValues[0]).split(':')
            anchor = int(hh) * 3600 + int(mm) * 60
        except Exception:
            anchor = None
        if anchor is None: return matches + rest
        now     = float(parameter[0].get('start') or 0) or Globals._getGMTstamp()
        offset  = (anchor - (now % 86400)) % 86400 #seconds from now until the next occurrence of start HH:MM
        pre, post, cursor = [], [], 0
        for i in rest:
            (pre if cursor < offset else post).append(i)
            cursor += int(i.get('duration') or 0)
        self.log('[%s] runAction, placing %d match(es) at +%ss of a %ss schedule'%(citem.get('id'),len(matches),offset,cursor))
        return pre + matches + post
class PlayLedger(BaseRule): #BUILD_SCHEDULE RULES [700-799]
    """USAGE: Track recently scheduled items per channel and push repeats to the back.
    PARAMS (options): [0] Cooldown hours before repeating (int)."""

    _CACHE_KEY = 'rules.playledger.%s'

    def __init__(self):
        self.myId               = 709
        self.name               = 'Play Ledger (No-Repeat)'
        self.description        = 'Demote items that were scheduled recently so channels stay fresh.'
        self.optionLabels       = ['Repeat Cooldown (Hours)']
        self.optionValues       = [24]
        self.optionDescriptions = [self.description]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE, RULES_ACTION_CHANNEL_BUILD_TIME_POST]
        self.storedValues       = [[]]

    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0:
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex, 1, 720, 24)
        return self.optionValues[optionindex]

    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if not isinstance(parameter, list) or not parameter:
            return parameter
        key = self._CACHE_KEY % (citem.get('id', ''))
        now = time.time()
        if actionid == RULES_ACTION_CHANNEL_BUILD_FILELIST_PRE:
            cooldown = int(self.optionValues[0] or 24) * 3600
            ledger = Globals.settings.getCacheSetting(key, default={}) or {}
            fresh, recent = [], []
            for item in parameter:
                f = item.get('file') if isinstance(item, dict) else None
                ts = ledger.get(f, 0) if f else 0
                if ts and (now - ts) < cooldown:
                    recent.append(item)
                else:
                    fresh.append(item)
            return fresh + recent
        elif actionid == RULES_ACTION_CHANNEL_BUILD_TIME_POST:
            try:
                ledger = Globals.settings.getCacheSetting(key, default={}) or {}
                for item in parameter:
                    f = item.get('file') if isinstance(item, dict) else None
                    if f: ledger[f] = now
                if len(ledger) > 500:
                    sorted_entries = sorted(ledger.items(), key=lambda kv: kv[1], reverse=True)[:500]
                    ledger = dict(sorted_entries)
                Globals.settings.setCacheSetting(key, ledger, life=datetime.timedelta(days=7))
            except Exception:
                pass
        return parameter
class GridAlign(BaseRule): #BUILD_SCHEDULE RULES [700-799]
    """USAGE: Align programme start/stop boundaries to clean clock intervals (e.g. 15/30 min).
    PARAMS (options): [0] Grid interval minutes (int)."""

    def __init__(self):
        self.myId               = 710
        self.name               = 'Grid Align'
        self.description        = 'Snap schedule slots to clean clock boundaries (e.g. 15 or 30 minutes).'
        self.optionLabels       = ['Grid Interval (Minutes)']
        self.optionValues       = [30]
        self.optionDescriptions = [self.description]
        self.actions            = [RULES_ACTION_CHANNEL_BUILD_TIME_POST]
        self.storedValues       = [[]]

    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0:
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex, 5, 120, 30)
        return self.optionValues[optionindex]

    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_BUILD_TIME_POST and isinstance(parameter, list) and parameter:
            grid = max(60, int(self.optionValues[0] or 30) * 60)
            cursor = None
            for item in parameter:
                if not isinstance(item, dict) or item.get('start') is None or item.get('stop') is None:
                    continue
                if cursor is not None:
                    dur = max(1, item['stop'] - item['start'])
                    item['start'] = cursor
                    item['stop']  = cursor + dur
                gap = (grid - (item['stop'] % grid)) % grid
                if 0 < gap <= 300:
                    item['stop'] += gap
                    item['duration'] = int(item['stop'] - item['start'])
                cursor = item['stop']
        return parameter
