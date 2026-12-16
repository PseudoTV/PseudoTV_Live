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

class ChannelFilter(BaseRule): #SERVE RULES [1100-1199]
    """USAGE: Exclude this channel from the served M3U/XMLTV guide.
    PARAMS (options): [0] enabled bool. runAction removes the channel's station
    (s['id'] == citem['id']) from the list on RULES_ACTION_M3U_FILTER /
    RULES_ACTION_XMLTV_FILTER."""
    """Exclude a channel from the served M3U/XMLTV.

    Runs on both RULES_ACTION_M3U_FILTER and RULES_ACTION_XMLTV_FILTER (the HTTP
    serve path). When enabled, the channel's station is removed from the list fed
    to pvr.iptvsimple, so it no longer appears in the guide. Serves as the
    scaffold for per-channel serve filters - expand runAction to add richer
    filtering as needed.
    """

    def __init__(self):
        self.myId               = 1100
        self.name               = LANGUAGE(32283)
        self.description        = LANGUAGE(33283)
        self.optionLabels       = [LANGUAGE(32284)]
        self.optionValues       = [False]
        self.optionDescriptions = [LANGUAGE(33283)]
        self.actions            = [RULES_ACTION_M3U_FILTER, RULES_ACTION_XMLTV_FILTER]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if actionid in self.actions and parameter is not None and self.optionValues and self.optionValues[0]:
            ch_id = citem.get('id')
            if ch_id and isinstance(parameter, list):
                before = len(parameter)
                parameter = [s for s in parameter if s.get('id') != ch_id]
                if len(parameter) != before:
                    target = 'M3U' if actionid == RULES_ACTION_M3U_FILTER else 'XMLTV'
                    self.log("[%s] ChannelFilter, excluded from served %s (%d -> %d stations)" % (ch_id, target, before, len(parameter)))
        return parameter
class GroupHide(BaseRule): #SERVE [1100-1199]
    """USAGE: Hide configured channel groups from the served guide.
    PARAMS (options): [0] groups textbox (|-separated). M3U_FILTER/XMLTV_FILTER
    remove stations whose group list intersects the configured groups."""

    def __init__(self):
        self.myId               = 1101
        self.name               = LANGUAGE(32318)
        self.description        = LANGUAGE(33318)
        self.optionLabels       = [LANGUAGE(32319)]
        self.optionValues       = ['']
        self.optionDescriptions = [LANGUAGE(33318)]
        self.actions            = [RULES_ACTION_M3U_FILTER, RULES_ACTION_XMLTV_FILTER]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionTextBox(optionindex)
        self.validateTextBox(optionindex, 500)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        groups = [g.strip().lower() for g in str(self.optionValues[0]).split('|') if g.strip()]
        if not groups or not isinstance(parameter, list):
            return parameter
        return [s for s in parameter if not any(str(g).lower() in groups for g in (s.get('group') or []))]
class LogoOverride(BaseRule): #SERVE [1100-1199]
    """USAGE: Override this channel's logo in the served guide.
    PARAMS (options): [0] image path. XMLTV_FILTER sets station['logo']."""

    def __init__(self):
        self.myId               = 1102
        self.name               = LANGUAGE(32320)
        self.description        = LANGUAGE(33320)
        self.optionLabels       = [LANGUAGE(32321)]
        self.optionValues       = ['']
        self.optionDescriptions = [LANGUAGE(33320)]
        self.actions            = [RULES_ACTION_M3U_FILTER,RULES_ACTION_XMLTV_FILTER] #M3U too, else the playlist kept the original logo while the guide showed the override
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionBrowse(optionindex, type=1, heading=self.optionLabels[optionindex], mask=xbmc.getSupportedMedia('picture'))
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        logo = self.optionValues[0]
        if not logo or not isinstance(parameter, list):
            return parameter
        for s in parameter:
            if s.get('id') == citem.get('id'):
                s['logo'] = logo
        return parameter
class RenumberRule(BaseRule): #SERVE [1100-1199]
    """USAGE: Renumber served channels from a starting value.
    PARAMS (options): [0] start number. M3U_FILTER assigns sequential tvg-chno."""

    def __init__(self):
        self.myId               = 1103
        self.name               = LANGUAGE(32322)
        self.description        = LANGUAGE(33322)
        self.optionLabels       = [LANGUAGE(32323)]
        self.optionValues       = [0]
        self.optionDescriptions = [LANGUAGE(33322)]
        self.actions            = [RULES_ACTION_M3U_FILTER]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionDigitBox(optionindex)
        self.validateDigitBox(optionindex, 0, 999, 1)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        start = int(self.optionValues[0] or 0)
        if not start or not isinstance(parameter, list):
            return parameter
        for idx, s in enumerate(parameter):
            s['number'] = start + idx
        return parameter
class GuideLabel(BaseRule): #SERVE [1100-1199]
    """USAGE: Override this channel's display name in the served guide.
    PARAMS (options): [0] name textbox. XMLTV_FILTER sets station['name']."""

    def __init__(self):
        self.myId               = 1104
        self.name               = LANGUAGE(32324)
        self.description        = LANGUAGE(33324)
        self.optionLabels       = [LANGUAGE(32325)]
        self.optionValues       = ['']
        self.optionDescriptions = [LANGUAGE(33324)]
        self.actions            = [RULES_ACTION_M3U_FILTER,RULES_ACTION_XMLTV_FILTER] #M3U too, else the playlist kept the original name while the guide showed the override
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionTextBox(optionindex)
        self.validateTextBox(optionindex, 200)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        label = self.optionValues[0]
        if not label or not isinstance(parameter, list):
            return parameter
        for s in parameter:
            if s.get('id') == citem.get('id'):
                s['name'] = label
        return parameter
class ExternalFeed(BaseRule): #FEED [1200-1299]
    """USAGE: Pull content from a remote JSON/M3U feed into the channel.
    PARAMS (options): [0] URL, [1] refresh interval minutes, [2] headers.
    REQUEST_FILELIST_PRE fetches (cached for the interval) and returns items;
    POST merges/dedupes. JSON schema: {"items":[{"file","title","duration"}]}."""

    _CACHE_KEY = 'rules.externalfeed.%s'

    def __init__(self):
        self.myId               = 1200
        self.name               = LANGUAGE(32326)
        self.description        = LANGUAGE(33326)
        self.optionLabels       = [LANGUAGE(32327),LANGUAGE(32328),LANGUAGE(32329)]
        self.optionValues       = ['',60,'']
        self.optionDescriptions = [LANGUAGE(33326),LANGUAGE(33326),LANGUAGE(33326)]
        self.actions            = [RULES_ACTION_CHANNEL_REQUEST_FILELIST_PRE, RULES_ACTION_CHANNEL_REQUEST_FILELIST_POST]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        if   optionindex in (0,2):
            self.onActionTextBox(optionindex)
            if optionindex == 0: self.validateTextBox(optionindex, 2000)
        elif optionindex == 1:
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex, 1, 1440, 60)
        return self.optionValues[optionindex]


    def _fetch(self, citem: dict) -> list:
        url = str(self.optionValues[0]).strip()
        interval = int(self.optionValues[1] or 60)
        if not url:
            return []
        cid = self._CACHE_KEY % (citem.get('id',''))
        now = time.time()
        try:
            cached = Globals.settings.getCacheSetting(cid, default={}) or {}
            if cached.get('ts') and now - cached.get('ts', 0) < (interval * 60): #optionValues[1] is MINUTES - comparing raw against epoch seconds made the default 60 read as 60s, refetching every minute
                return cached.get('items', [])
        except Exception:
            cached = {}
        try:
            import urllib.request as _urlreq
            data = None
            try:
                data = _urlreq.urlopen(url, timeout=30).read()
            except Exception:
                data = None
            if not data: return cached.get('items', [])
            items = []
            text = data.decode('utf-8','replace')
            if text.lstrip().startswith('{'):
                import json as _json
                try:
                    payload = _json.loads(text)
                    for it in (payload.get('items') or []):
                        if it.get('file'):
                            items.append({'file': it['file'], 'title': it.get('title', ''),
                                          'duration': int(it.get('duration') or 0), 'citem': citem})
                except Exception: pass
            else:
                dur = 0
                for line in text.splitlines():
                    if line.startswith('#EXTINF:'):
                        dur = 0
                        try: dur = int(line.split(':',1)[1].split(',',1)[0])
                        except Exception: pass
                    elif line.strip() and not line.startswith('#'):
                        items.append({'file': line.strip(), 'title': '', 'duration': dur, 'citem': citem})
            try:  # best-effort cache write — never discard fetched items on failure
                Globals.settings.setCacheSetting(cid, {'ts': now, 'items': items}, life=-1)
            except Exception: pass
            return items
        except Exception as e:
            self.log("ExternalFeed, fetch failed: %s"%e, xbmc.LOGDEBUG)
            return cached.get('items', [])


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if actionid == RULES_ACTION_CHANNEL_REQUEST_FILELIST_PRE:
            items = self._fetch(citem)
            return items or parameter
        elif actionid == RULES_ACTION_CHANNEL_REQUEST_FILELIST_POST:
            if isinstance(parameter, list):
                seen = set()
                out = []
                for i in parameter:
                    key = i.get('file')
                    if key and key not in seen:
                        seen.add(key); out.append(i)
                return out
        return parameter
