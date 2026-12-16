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

_DAY_RE   = re.compile(r'\_Day(.*?)', re.IGNORECASE)
_NIGHT_RE = re.compile(r'\_Night(.*?)', re.IGNORECASE)

def _intkey(k: Any) -> Any:
    # json round-trips dict keys to strings; digit-strings become ints again so
    # .get(int) lookups against in-memory (json) and sqlite (pickle) tiers match.
    return int(k) if isinstance(k, str) and k.isdigit() else k



def _parseEDL(media_path: str) -> list:
    """Parse a Kodi-format .edl sidecar file for `media_path` -> [(start, stop, action)]."""
    if not media_path or not isinstance(media_path, str):
        return []
    base, _ = os.path.splitext(media_path)
    edl_path = f'{base}.edl'
    if not FileAccess.exists(edl_path):
        return []
    entries = []
    try:
        with FileAccess.open(edl_path, 'r') as fle:
            for line in fle.read().splitlines():
                parts = line.strip().split()
                if len(parts) < 3:
                    continue
                try:
                    start, stop, action = float(parts[0]), float(parts[1]), int(parts[2])
                    if stop > start >= 0:
                        entries.append((start, stop, action))
                except (ValueError, TypeError):
                    continue
    except Exception:
        return []
    return entries



class BaseRule(object):

    def __init__(self):
        self.myId               = 0
        self.name               = ""
        self.description        = ""
        self.optionLabels       = []
        self.optionValues       = []
        self.optionDescriptions = []
        self.actions            = []
        self.selectBoxOptions   = []
        self.storedValues       = []


    def getTitle(self) -> str:
        # bool-option rules show their enabled state; everything else shows the name
        if self.optionValues and isinstance(self.optionValues[0], bool):
            return '%s (%s)'%(self.name,{True:LANGUAGE(30184),False:LANGUAGE(30021)}[self.optionValues[0]])
        return self.name


    def onAction(self, optionindex: int) -> Any:
        return ''


    def getId(self) -> int:
        return self.myId


    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        return parameter


    def copy(self) -> 'BaseRule':
        return type(self)()


    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG('%s: %s'%(self.__class__.__name__,msg),level)


    def validate(self):
        pass


    def reset(self):
        self.__init__()


    def validateTextBox(self, optionindex: int, length: int):
        if len(self.optionValues[optionindex]) > length:
            self.optionValues[optionindex] = self.optionValues[optionindex][:length]


    def validateTimeBox(self, optionindex: int):
        values = []
        broken = False

        try:
            values.append(int(self.optionValues[optionindex][0]))
            values.append(int(self.optionValues[optionindex][1]))
            values.append(int(self.optionValues[optionindex][3]))
            values.append(int(self.optionValues[optionindex][4]))
        except Exception:
            self.optionValues[optionindex] = "00:00"
            return

        if values[0] > 2:
            broken = True

        if values[0] == 2 and values[1] > 3:
            broken = True

        if values[2] > 5:
            broken = True

        if broken:
            self.optionValues[optionindex] = "00:00"
            return


    def validateDaysofWeekBox(self, optionindex: int):
        self.log("validateDaysofWeekBox")
        daysofweek = "UMTWHFS"
        newstr = ''
        for day in daysofweek:
            loc = self.optionValues[optionindex].find(day)
            if loc != -1: newstr += day
        self.optionValues[optionindex] = newstr


    def validateRange(self, optionindex: int, minimum: int, maximum: int, default: int):
        if int(self.optionValues[optionindex]) < minimum:
            self.log("Invalid minimum range")
            Globals.dialog.notificationDialog(LANGUAGE(32077).format(name=self.optionLabels[optionindex]))
            self.optionValues[optionindex] = default
            return
        elif int(self.optionValues[optionindex]) > maximum:
            self.log("Invalid maximum range")
            Globals.dialog.notificationDialog(LANGUAGE(32077).format(name=self.optionLabels[optionindex]))
            self.optionValues[optionindex] = default
            return


    def validateDigitBox(self, optionindex: int, minimum: int, maximum: int, default: int):
        try:
            val = int(str(self.optionValues[optionindex]).strip())
        except Exception as e:
            self.log('validateDigitBox failed: %s' % e, xbmc.LOGDEBUG)
            Globals.dialog.notificationDialog(LANGUAGE(32077).format(name=self.optionLabels[optionindex]))
            self.optionValues[optionindex] = default
            return
        if val == 0: #preserve 0 as disabled/no-limit convention
            self.optionValues[optionindex] = 0
            return
        if val < minimum or val > maximum:
            self.log('validateDigitBox out of range: %s [%s-%s]' % (val, minimum, maximum), xbmc.LOGDEBUG)
            Globals.dialog.notificationDialog(LANGUAGE(32077).format(name=self.optionLabels[optionindex]))
            self.optionValues[optionindex] = default
            return
        self.optionValues[optionindex] = val


    def updateProgress(self, builder: Any, action: str = ''):
        """Uniform build-progress update. No-op unless a progress dialog is active.

        Message: "Applying Rule: <rule name> - <action>" (action optional).
        """
        if not getattr(builder, 'pDialog', None): return
        message = '%s: %s%s'%(LANGUAGE(32209), self.name, (' - %s'%action) if action else '')
        builder.pDialog = Globals.dialog._updateProgressThrottled(builder.pDialog, getattr(builder, 'pCount', 0), message=message, header='%s, %s'%(ADDON_NAME, getattr(builder, 'pMSG', '')))


    def onActionToggleBool(self, optionindex: int):
        self.log("onActionToggleBool")
        self.optionValues[optionindex] = not self.optionValues[optionindex]


    def onActionFunction(self, optionindex: int):
        self.log("onActionFunction")
        value = self.selectBoxOptions[optionindex]()
        if value: self.optionValues[optionindex] = value


    def onActionPickColor(self, optionindex: int, colorlist: list = None, colorfile: str = ""):
        if colorlist is None:
            colorlist = []
        self.log("onActionPickColor")
        value = Globals.dialog.colorDialog(colorlist, self.optionValues[optionindex], colorfile, self.name)
        if value: self.optionValues[optionindex] = value


    def onActionTextBox(self, optionindex: int):
        self.log("onActionTextBox")
        value = Globals.dialog.inputDialog(self.name, default=self.optionValues[optionindex], key=xbmcgui.INPUT_ALPHANUM)
        if value: self.optionValues[optionindex] = value


    def onActionDigitBox(self, optionindex: int):
        self.log("onActionDigitBox")
        info =  Globals.dialog.inputDialog(self.optionLabels[optionindex], default=self.optionValues[optionindex], key=xbmcgui.INPUT_NUMERIC)
        if info is not None: self.optionValues[optionindex] = info


    def onActionTimeBox(self, optionindex: int):
        self.log("onActionTimeBox")
        info = Globals.dialog.inputDialog(self.optionLabels[optionindex], default=self.optionValues[optionindex], key=xbmcgui.INPUT_NUMERIC)
        if info is not None:
            if info[0] == ' ': info = info[1:]
            if len(info) == 4: info = "0" + info
            self.optionValues[optionindex] = info


    def onActionSelect(self, optionindex: int, header: Optional[str] = None, preselect: Any = None, useDetails: bool = False, autoclose: int = SELECT_DELAY, multi: bool = False):
        self.log("onActionSelect")
        if header is None:
            if multi: header = '%s - %s'%(ADDON_NAME,LANGUAGE(32017).format(type=''))
            else:     header = '%s - %s'%(ADDON_NAME,LANGUAGE(32223).format(type=''))

        so     = self.selectBoxOptions[optionindex]
        keys   = list(so.keys())   if isinstance(so, dict) else so
        values = list(so.values()) if isinstance(so, dict) else so  # parallel to items
        items  = [str(v).title() for v in keys]
        if preselect is None: preselect = Globals._findItemsInLST(values, self.optionValues[optionindex])
        select = Globals.dialog.selectDialog(items, header, preselect, useDetails, autoclose, multi)
        if not select is None:
            if   isinstance(select,list): self.optionValues[optionindex] = [values[idx] for idx in select]
            elif select < len(values):    self.optionValues[optionindex] = values[select]
            elif select:                  self.optionValues[optionindex] = select


    def onActionBrowse(self, optionindex: int, type: int = 0, heading: str = ADDON_NAME, shares: str = '', mask: str = '', useThumbs: bool = True, treatAsFolder: bool = False, multi: bool = False, monitor: bool = False, options: list = None, exclude: list = None):
        if exclude is None:
            exclude = []
        if options is None:
            options = []
        self.log("onActionBrowse")
        info = Globals.dialog.browseSources(type, heading, self.optionValues[optionindex], shares, mask, useThumbs, treatAsFolder, multi, monitor, options, exclude)
        if info is not None: self.optionValues[optionindex] = info


    def onActionMultiBrowse(self, optionindex: int, header: str = ADDON_NAME, exclude: list = None, monitor: bool = True):
        if exclude is None:
            exclude = []
        self.log("onActionMultiBrowse")
        info = Globals.dialog.multiBrowse(self.optionValues[optionindex], header, exclude, monitor)
        if info is not None: self.optionValues[optionindex] = info


    def onActionResources(self, optionindex: int, ftype: str = ''):
        LOG("onActionResources")
        info = Globals.dialog.browseResources(self.optionValues[optionindex].split('|'), ftype=ftype)
        if not info is None: self.optionValues[optionindex] = '|'.join(info)

#Rules apply sequentially by myId
# myId=200 OVERLAY - channel bug/logo on the overlay. OPEN saves overlay bug state + applies logo/pos/color/diffuse/fade; CLOSE restores.
