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
from .overlay import ShowChannelBug, ShowOnNext, SetScreenVingette, MST3k
from .player import (DisableOverlay, ForceSubtitles, DisableTrakt, RollbackPlaycount,
                     DisableRestart, DisableOnChange, PinLockRule, SkipIntro)
from .build import (ForceRebuild, DurationOptions, IncludeOptions, PreRoll, PostRoll,
                    InterleaveValue, SeasonalRule, HandleMethodOrder, HandleLimits,
                    Dayparting, PathKeywordFilter, AudioLangPreference, RatingFilter,
                    DurationRangeFilter, ForceRandom, CommercialBreak, SpecialEventOverride)
from .schedule import (EvenShowsRule, ForceEpisodeOrder, PadScheduling, PauseRule,
                       UnwatchedFirst, SeriesMarathon, RecentFirst, GenreWeighting,
                       ProgrammeSpacing, PrimeTimeBlock, PlayLedger, GridAlign)
from .serve import (ChannelFilter, GroupHide, LogoOverride, RenumberRule,
                    GuideLabel, ExternalFeed)

class RulesList(object):


    def __init__(self, channels: Optional[list] = None):
        self.channels = channels
        self.ruleList = [BaseRule(),
                         ShowChannelBug(),
                         ShowOnNext(),
                         SetScreenVingette(),
                         MST3k(),
                         DisableOverlay(),
                         ForceSubtitles(),
                         DisableTrakt(),
                         RollbackPlaycount(),
                         DisableRestart(),
                         DisableOnChange(),
                         PinLockRule(),
                         PauseRule(),
                         ForceRebuild(),
                         DurationOptions(),
                         IncludeOptions(),
                         PreRoll(),
                         PostRoll(),
                         InterleaveValue(),
                         HandleMethodOrder(),
                         HandleLimits(),
                         Dayparting(),
                         SeasonalRule(),
                         PathKeywordFilter(),
                         AudioLangPreference(),
                         RatingFilter(),
                         DurationRangeFilter(),
                         ForceRandom(),
                         ForceEpisodeOrder(),
                         EvenShowsRule(),
                         UnwatchedFirst(),
                         SeriesMarathon(),
                         RecentFirst(),
                         GenreWeighting(),
                         PadScheduling(),
                         ProgrammeSpacing(),
                         PrimeTimeBlock(),
                         ChannelFilter(),
                         GroupHide(),
                         LogoOverride(),
                         RenumberRule(),
                         GuideLabel(),
                         ExternalFeed(),
                         SkipIntro(),
                         CommercialBreak(),
                         SpecialEventOverride(),
                         PlayLedger(),
                         GridAlign()]

        if channels: self.ruleItems = self.loadRules(channels)
        else:        self.ruleItems = {}
        self._sortedCache = {} #cid -> [myId, rule] ordered once per load, not per dispatch


    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG('%s: %s'%(self.__class__.__name__,msg),level)


    def getTemplate(self) -> dict:
        return Channels(Globals.getChannelKey()).channelRULE.copy()


    def dumpRules(self, rules: dict = None) -> dict:
        #convert rule instances to json
        if rules is None:
            rules = {}
        nrules = {}
        for myId, rule in list(rules.items()):
            ritem = {}
            myId = _intkey(myId)
            ritem[myId] = {"values":dict()}
            for idx, value in enumerate(rule.optionValues):
                idx = _intkey(idx)
                ritem[myId]["values"][idx] = value
            nrules.update(ritem)
        return nrules


    def loadRules(self, channels: Optional[list] = None, append: bool = False) -> dict:
        if channels is None: channels = Channels(Globals.getChannelKey()).getChannels()
        #load channel rules and their instances. append = full rule list.
        def __load(ruleList, citem=None):
            if citem is None:
                citem = {}
            tmpruleList = {}
            # Rule ids are ints in memory, but ANY json round-trip turns dict keys
            # into strings - and the in-memory cache tier is json-encoded while the
            # sqlite tier is pickled (cache.py:_setMEM vs _setDB), so which key type
            # you get back depends on whether the mem tier is warm. A .get(int) against
            # a str-keyed dict silently misses and drops every channel rule, so re-key
            # once here rather than trusting the caller to have normalized it.
            crules = {_intkey(k): v for k, v in (citem.get('rules') or {}).items()}
            if not append and len(crules) == 0:
                # Rule-less channel — still register an empty entry so runActions
                # finds it in ruleItems and skips the expensive per-dispatch reload.
                rules[citem.get('id')] = {}
                return None
            for rule in ruleList:
                ruleInstance = rule.copy()
                tmpritem = {"values":{}}
                for idx, value in enumerate(ruleInstance.optionValues): #load default rule as template
                    idx = _intkey(idx)
                    tmpritem["values"][idx] = value

                if crules.get(rule.myId):
                    for key, value in list(crules[rule.myId].get('values',{}).items()): #load channel rule
                        try:
                            key = _intkey(key)
                            tmpritem["values"].update({key:value}) #update default rule value with channel value.
                            ruleInstance.optionValues[key] = tmpritem["values"][key] #load values to rule instance
                        except Exception as e: log('[%s] loadRules, failed! %s\nrule = %s'%(citem['id'],e,crules[rule.myId]), xbmc.LOGERROR)
                    tmpruleList[rule.myId] = ruleInstance

                elif append: #append missing default rule values
                    tmpruleList[rule.myId] = ruleInstance

            self.log('[%s] loadRules: append = %s, rule myIds = %s'%(citem.get('id'), append,list(tmpruleList.keys())))
            rules[citem['id']] = tmpruleList

        rules    = {}
        ruleList = self.ruleList.copy()
        ruleList.pop(0) #remove boilerplate baseRule()
        [__load(ruleList,channel) for channel in channels]
        self._sortedCache = {} #per-channel sort order is stale once rules reload
        return rules


    def allRules(self) -> list:
        self.log('allRules')
        tmpruleList = self.ruleList.copy()
        tmpruleList.pop(0) #remove boilerplate baseRule()
        return [rule.copy() for rule in tmpruleList]


    def setChannelRules(self, citem: dict = None) -> dict:
        """Reload one channel's rules from its (possibly just-mutated) citem.

        Dispatch normally serves the ruleItems snapshot taken at construction, so a
        caller that injects rules mid-build - the builder's {Seasonal} holiday queries
        and the global EvenShowDistribution default - would dispatch against stale
        values, or (for an auto-created {Seasonal} channel that never persisted rule
        600) against nothing at all. Call this right after mutating citem['rules'].
        """
        if citem is None:
            citem = {}
        cid = citem.get('id', '')
        rules = (self.loadRules([citem]).get(cid) or {})
        self.ruleItems[cid] = rules
        self._sortedCache.pop(cid, None)
        self.log('[%s] setChannelRules: rule myIds = %s'%(cid, list(rules.keys())))
        return rules


    def runActions(self, action: str, citem: dict = None, parameter: Any = None, inherited: Any = None) -> Any:
        """Dispatch an action to all rules registered for it, in myId order.

        Rules are loaded lazily if not pre-cached. Each rule can transform
        the parameter before passing it to the next rule in the chain.

        Args:
            action: Action constant (e.g., RULES_ACTION_CHANNEL_START).
            citem: Channel item dict (must have 'id' key).
            parameter: Data to pass through the rule chain (file list, schedule, etc.).
            inherited: Builder or service instance with context.

        Returns:
            The parameter after all rules have processed it.
        """
        if citem is None:
            citem = {}
        if inherited is None: inherited = self
        cid = citem.get('id','')
        rules = self.ruleItems.get(cid)
        # Channels are registered by loadRules (rule-less ones as empty dicts), so
        # only genuinely unknown channels take the expensive per-channel reload —
        # and that result is memoized so a channel never pays it on every dispatch.
        if cid not in self.ruleItems:
            rules = (self.loadRules([citem]).get(cid) or {})
            self.ruleItems[cid] = rules
        # Pre-sort by myId once per loadRules call (cached per channel). Kept off
        # the per-channel dict so that dict holds real rules only - anything that
        # iterates ruleItems[cid] expecting (myId, rule) pairs must not trip over
        # a synthetic cache key carrying rule objects.
        sorted_rules = self._sortedCache.get(cid)
        if sorted_rules is None:
            sorted_rules = list(sorted(rules.items()))
            self._sortedCache[cid] = sorted_rules
        for myId, rule in sorted_rules:
            if action in rule.actions:
                self.log("[%s] runActions, %s performing channel rule: %s"%(citem.get('id'),inherited.__class__.__name__,rule.name))
                try: parameter = rule.runAction(action, citem, parameter, inherited)
                except Exception as e: log('[%s] runActions, failed! %s\nrule = %s'%(citem.get('id'),e,rule), xbmc.LOGERROR)
        return parameter


