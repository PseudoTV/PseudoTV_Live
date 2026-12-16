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

class DisableOverlay(BaseRule): #PLAYER RULES [100-199]
    """USAGE: Disable the fullscreen overlay for this channel.
    PARAMS (options): [0] enabled bool. runAction saves/overrides
    player.enableOverlay on PLAYER_START and restores on PLAYER_STOP."""


    def __init__(self):
        self.myId               = 101
        self.name               = LANGUAGE(30042)
        self.description        = LANGUAGE(33042)
        self.optionLabels       = [LANGUAGE(30042)]
        self.optionValues       = [Globals.settings.getSettingBool('Overlay_Enable')]
        self.optionDescriptions = [LANGUAGE(33042)]
        self.actions            = [RULES_ACTION_PLAYER_START,RULES_ACTION_PLAYER_STOP]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, player: Any) -> Any:
        if actionid == RULES_ACTION_PLAYER_START:
            self.storedValues[0] = player.enableOverlay
            player.enableOverlay = self.optionValues[0]
            self.log("runAction, setting enableOverlay = %s"%(player.enableOverlay))

        elif actionid == RULES_ACTION_PLAYER_STOP:
            player.enableOverlay = self.storedValues[0]
            self.log("runAction, restore enableOverlay = %s"%(player.enableOverlay))
        return parameter


# myId=102 PLAYER - force subtitles on/off. START saves+overrides lastSubState; STOP restores.
class ForceSubtitles(BaseRule):
    """USAGE: Force subtitles on/off for this channel.
    PARAMS (options): [0] enabled bool. runAction saves/overrides
    player.lastSubState on PLAYER_START and restores on PLAYER_STOP."""


    def __init__(self):
        self.myId               = 102
        self.name               = "Force Subtitles"
        self.description        = "Show Subtitles"
        self.optionLabels       = ['Force Subtitles?']
        self.optionValues       = [Globals.builtin.isSubtitle()]
        self.optionDescriptions = [""]
        self.actions            = [RULES_ACTION_PLAYER_START,RULES_ACTION_PLAYER_STOP]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, pvritem: Any, player: Any) -> Any:
        if actionid == RULES_ACTION_PLAYER_START:
            self.storedValues[0] = player.lastSubState
            player.lastSubState  = self.optionValues[0]
            self.log("runAction, setting lastSubState = %s"%(player.lastSubState))

        elif actionid == RULES_ACTION_PLAYER_STOP:
            player.lastSubState = self.storedValues[0]
            self.log("runAction, restoring lastSubState = %s"%(player.lastSubState))
        return pvritem


# myId=103 PLAYER - disable Trakt scrobbling. START saves+overrides disableTrakt; STOP restores.
class DisableTrakt(BaseRule):
    """USAGE: Disable Trakt scrobbling for this channel.
    PARAMS (options): [0] enabled bool. runAction saves/overrides
    player.disableTrakt on PLAYER_START and restores on PLAYER_STOP."""


    def __init__(self):
        self.myId               = 103
        self.name               = "Trakt scrobbling"
        self.description        = "Disable Trakt scrobbling."
        self.optionLabels       = [LANGUAGE(30131)]
        self.optionValues       = [Globals.settings.getSettingBool('Disable_Trakt')]
        self.optionDescriptions = [LANGUAGE(33131)]
        self.actions            = [RULES_ACTION_PLAYER_START,RULES_ACTION_PLAYER_STOP]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, player: Any) -> Any:
        if actionid == RULES_ACTION_PLAYER_START:
            self.storedValues[0] = player.disableTrakt
            player.disableTrakt = self.optionValues[0]
            self.log("runAction, setting disableTrakt = %s"%(player.disableTrakt))

        elif actionid == RULES_ACTION_PLAYER_STOP:
            player.disableTrakt = self.storedValues[0]
            self.log("runAction, restoring disableTrakt = %s"%(player.disableTrakt))
        return parameter


# myId=104 PLAYER - rollback watched/playcount. START saves+overrides rollbackPlaycount; STOP restores.
class RollbackPlaycount(BaseRule):
    """USAGE: Roll back watched/playcount for this channel's items.
    PARAMS (options): [0] enabled bool. runAction saves/overrides
    player.rollbackPlaycount on PLAYER_START and restores on PLAYER_STOP."""


    def __init__(self):
        self.myId               = 104
        self.name               = "Rollback Playcount"
        self.description        = "Passive Playback w/o playcount & progress tracking."
        self.optionLabels       = [LANGUAGE(30132)]
        self.optionValues       = [Globals.settings.getSettingBool('Rollback_Watched')]
        self.optionDescriptions = [LANGUAGE(33132)]
        self.actions            = [RULES_ACTION_PLAYER_START,RULES_ACTION_PLAYER_STOP]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, player: Any) -> Any:
        if actionid == RULES_ACTION_PLAYER_START:
            self.storedValues[0] = player.rollbackPlaycount
            player.rollbackPlaycount = self.optionValues[0]
            self.log("runAction, setting rollbackPlaycount = %s"%(player.rollbackPlaycount))

        elif actionid == RULES_ACTION_PLAYER_STOP:
            player.rollbackPlaycount = self.storedValues[0]
            self.log("runAction, restoring rollbackPlaycount = %s"%(player.rollbackPlaycount))
        return parameter


# myId=105 PLAYER - restart/replay button behaviour. START saves+overrides replayPercentage; STOP restores.
class DisableRestart(BaseRule):
    """USAGE: Control the restart/replay button behaviour.
    PARAMS (options): [0] replay percentage select (25-95). runAction
    saves/overrides player.replayPercentage on PLAYER_START, restores on STOP."""


    def __init__(self):
        self.myId               = 105
        self.name               = "Restart Button"
        self.description        = LANGUAGE(33153)
        self.optionLabels       = [LANGUAGE(30153)]
        self.optionValues       = [Globals.settings.getSettingInt('Replay_Percentage')]
        self.optionDescriptions = [LANGUAGE(33153)]
        self.actions            = [RULES_ACTION_PLAYER_START,RULES_ACTION_PLAYER_STOP]
        self.selectBoxOptions   = [list(range(25,100,5))]
        self.storedValues       = [[]]


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,self.optionValues[0])


    def onAction(self, optionindex: int) -> Any:
        self.onActionSelect(optionindex, self.optionLabels[optionindex])
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, player: Any) -> Any:
        if actionid == RULES_ACTION_PLAYER_START:
            self.storedValues[0] = player.replayPercentage
            player.replayPercentage = self.optionValues[0]
            self.log("runAction, setting replayPercentage = %s"%(player.replayPercentage))

        elif actionid == RULES_ACTION_PLAYER_STOP:
            player.replayPercentage = self.storedValues[0]
            self.log("runAction, restoring replayPercentage = %s"%(player.replayPercentage))
        return parameter


# myId=106 PLAYER - info-on-change behaviour. START saves+overrides infoOnChange; STOP restores.
class DisableOnChange(BaseRule):
    """USAGE: Control info-on-change behaviour for this channel.
    PARAMS (options): [0] enabled bool. runAction saves/overrides
    player.infoOnChange on PLAYER_START and restores on PLAYER_STOP."""


    def __init__(self):
        self.myId               = 106
        self.name               = LANGUAGE(30170)
        self.description        = LANGUAGE(33170)
        self.optionLabels       = [LANGUAGE(30170)]
        self.optionValues       = [Globals.settings.getSettingBool('Enable_OnInfo')]
        self.optionDescriptions = [LANGUAGE(33170)]
        self.actions            = [RULES_ACTION_PLAYER_START,RULES_ACTION_PLAYER_STOP]
        self.storedValues       = [[]]


    def onAction(self, optionindex: int) -> Any:
        self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, player: Any) -> Any:
        if actionid == RULES_ACTION_PLAYER_START:
            self.storedValues[0] = player.infoOnChange
            player.infoOnChange = self.optionValues[0]
            self.log("runAction, setting infoOnChange = %s"%(player.infoOnChange))

        elif actionid == RULES_ACTION_PLAYER_STOP:
            player.infoOnChange = self.storedValues[0]
            self.log("runAction, restoring infoOnChange = %s"%(player.infoOnChange))
        return parameter


# myId=107 PLAYER - parental pin lock. PLAYER_START gates locked channels/ratings behind a PIN.
class PinLockRule(BaseRule): #PLAYER RULES [100-199]
    """USAGE: Parental PIN lock for channels or ratings.
    PARAMS (options): [0] PIN, [1] lock this channel bool, [2] lock rating
    select (programmes at/above this MPAA severity — any rating system is
    interpreted to MPAA). On PLAYER_START a locked programme prompts for the
    PIN: correct plays, wrong leaves current playback untouched, and with
    nothing playing opens the channel list. Approval is per-channel and
    resets on PLAYER_STOP (and CHANNEL_STOP)."""


    def __init__(self):
        self.myId               = 107
        self.name               = LANGUAGE(32330)
        self.description        = LANGUAGE(32331)
        self.optionLabels       = [LANGUAGE(32332),LANGUAGE(32333),LANGUAGE(32334)]
        self.optionValues       = ['',False,0]
        self.optionDescriptions = [LANGUAGE(32331),LANGUAGE(32331),LANGUAGE(32331)]
        # PLAYER_STOP too: approval is granted at playback time, but the reset used
        # to live only on CHANNEL_STOP (build time). A channel that never rebuilds
        # stayed unlocked forever after a single PIN entry.
        self.actions            = [RULES_ACTION_PLAYER_START,RULES_ACTION_PLAYER_STOP,RULES_ACTION_CHANNEL_STOP]
        self.selectBoxOptions   = ["",'',{'Off':0,'G':1,'PG':2,'PG-13':3,'R':4,'NC-17':5}]
        self.storedValues       = [False]


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,{True:LANGUAGE(30184),False:LANGUAGE(30021)}[self._isEnabled()])


    def _isEnabled(self) -> bool:
        return bool(self.optionValues[1] or int(self.optionValues[2] or 0))


    def _isLocked(self, parameter: Any) -> bool:
        if self.optionValues[1]: return True
        threshold = int(self.optionValues[2] or 0)
        if not threshold: return False
        fitem = parameter.get('fitem', parameter) if isinstance(parameter, dict) else parameter
        if not isinstance(fitem, dict): return False
        return ratings.rank(fitem.get('mpaa','')) >= threshold


    def _promptPIN(self) -> Optional[str]:
        try: return Globals.dialog.inputDialog(self.name, key=xbmcgui.INPUT_NUMERIC)
        except Exception as e: self.log('_promptPIN, failed! %s'%(e), xbmc.LOGERROR)
        return None


    def onAction(self, optionindex: int) -> Any:
        if   optionindex == 0:
            self.onActionTextBox(optionindex)
            self.validateTextBox(optionindex, 32)
        elif optionindex == 1: self.onActionToggleBool(optionindex)
        elif optionindex == 2: self.onActionSelect(optionindex, LANGUAGE(32334))
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, player: Any) -> Any:
        if actionid in [RULES_ACTION_PLAYER_STOP, RULES_ACTION_CHANNEL_STOP]:
            self.storedValues[0] = False  # reset per-channel approval
            return parameter
        if actionid != RULES_ACTION_PLAYER_START:
            return parameter
        if not self._isEnabled() or not self._isLocked(parameter):
            return parameter
        if self.storedValues and self.storedValues[0]:
            return parameter  # already approved this channel
        self.log('[%s] PinLock, locked programme, prompting for PIN'%(citem.get('id')))
        pin = self._promptPIN()
        if pin is not None and str(pin).strip() == str(self.optionValues[0]).strip():
            self.storedValues[0] = True
            self.log('[%s] PinLock, correct PIN, unlocking'%(citem.get('id')))
            return parameter
        self.log('[%s] PinLock, incorrect PIN'%(citem.get('id')))
        if player.isPlaying():
            self.log('[%s] PinLock, already playing - nothing happens'%(citem.get('id')))
        else:
            self.log('[%s] PinLock, not playing - opening channel list'%(citem.get('id')))
            try: Globals.builtin.executewindow('ActivateWindow(10025, "plugin://%s/")'%(ADDON_ID))
            except Exception as e: self.log('PinLock, executewindow failed! %s'%(e), xbmc.LOGERROR)
        return parameter


# myId=400 CHANNEL - force a channel rebuild on every build cycle (sets changed=True on CHANNEL_CITEM).
class SkipIntro(BaseRule): #PLAYER RULES [100-199]
    """USAGE: Auto-skip intro/commercial segments defined in .edl sidecar files.
    PARAMS (options): [0] Enable EDL skip (bool), [1] Max intro window seconds (int)."""

    def __init__(self):
        self.myId               = 108
        self.name               = 'Skip Intro (EDL)'
        self.description        = 'Automatically skip intro or commercial segments defined in .edl sidecar files.'
        self.optionLabels       = ['Enable EDL Auto-Skip', 'Max Intro Window (s)']
        self.optionValues       = [True, 300]
        self.optionDescriptions = [self.description, self.description]
        self.actions            = [RULES_ACTION_PLAYER_START]
        self.storedValues       = [[]]

    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0:
            self.onActionToggleBool(optionindex)
        elif optionindex == 1:
            self.onActionDigitBox(optionindex)
            self.validateDigitBox(optionindex, 0, 3600, 300)
        return self.optionValues[optionindex]

    def runAction(self, actionid: str, citem: dict, parameter: Any, inherited: Any) -> Any:
        if actionid == RULES_ACTION_PLAYER_START and isinstance(parameter, dict) and self.optionValues[0]:
            fitem = parameter.get('fitem', {})
            max_win = int(self.optionValues[1] or 0)
            edl = _parseEDL(fitem.get('file', ''))
            if max_win > 0:
                edl = [e for e in edl if e[0] <= max_win]
            if edl:
                parameter['_edl'] = edl
                self.log('[%s] SkipIntro, loaded %d EDL segments' % (citem.get('id'), len(edl)))
        return parameter
