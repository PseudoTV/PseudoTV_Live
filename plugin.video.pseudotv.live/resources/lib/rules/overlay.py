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

class ShowChannelBug(BaseRule): #OVERLAY RULES [200-202]
    """USAGE: Show a channel bug/logo on the overlay.
    PARAMS (options): [0] enable bool, [1] position XY, [2] color hex,
    [3] force-diffuse bool, [4] transparency int. runAction(actionid, citem,
    overlay, inherited) saves the overlay bug state on OVERLAY_OPEN and applies
    the options; OVERLAY_CLOSE restores it."""


    def __init__(self):
        self.myId               = 200
        self.name               = LANGUAGE(30143)
        self.description        = LANGUAGE(30144)
        self.optionLabels       = [LANGUAGE(30043),LANGUAGE(30112),LANGUAGE(30044),LANGUAGE(30208),LANGUAGE(33209)]
        self.optionValues       = [Globals.settings.getSettingBool('Enable_ChannelBug'),Globals.settings.getSetting("Channel_Bug_Position_XY"),Globals.settings.getSetting('ChannelBug_Color'),Globals.settings.getSettingBool('Force_Diffuse'),Globals.settings.getSettingInt('ChannelBug_Transparency')]
        self.optionDescriptions = [LANGUAGE(33043),LANGUAGE(33112),LANGUAGE(33044),LANGUAGE(33209),LANGUAGE(33209)]
        self.actions            = [RULES_ACTION_OVERLAY_OPEN,RULES_ACTION_OVERLAY_CLOSE]
        self.selectBoxOptions   = [[True,False],[LANGUAGE(30022),LANGUAGE(32136)],"","",list(range(15,51,5))]
        self.storedValues       = [[],[],[],[],[],[]]


    def getPosition(self, optionindex: int):
        orgvalue = self.optionValues[optionindex]
        self.onActionSelect(optionindex, LANGUAGE(32223).format(type=''))
        if self.optionValues[optionindex] == self.selectBoxOptions[optionindex][1]:
            from overlaytool import OverlayTool
            overlaytool = None # or `del` in finally raises UnboundLocalError, masking the original error
            try: overlaytool = OverlayTool(OVERLAYTOOL_XML, ADDON_PATH, "default", ADV_RULES=True, Focus_IDX=1, Channel_Bug_Position_XY=self.optionValues[optionindex], ChannelBug_Color=self.optionValues[2]) # [2]=color, [3] is Force_Diffuse bool
            except Exception as e: self.log("getPosition, failed! %s"%(e), xbmc.LOGERROR)
            finally: del overlaytool
            value = Globals.properties.getProperty("Channel_Bug_Position_XY")
            Globals.properties.clrProperty("Channel_Bug_Position_XY")
            if value: self.optionValues[optionindex] = value
            else:     self.optionValues[optionindex] = orgvalue
        elif self.optionValues[optionindex] != self.selectBoxOptions[optionindex][0]:
            self.optionValues[optionindex] = orgvalue


    def onAction(self, optionindex: int) -> Any:
        if   optionindex == 0: self.onActionToggleBool(optionindex)
        elif optionindex == 1: self.getPosition(optionindex)
        elif optionindex == 2: self.onActionPickColor(optionindex)
        elif optionindex == 3: self.onActionToggleBool(optionindex)
        elif optionindex == 4: self.onActionSelect(optionindex, LANGUAGE(33209))
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, overlay: Any) -> Any:
        if actionid == RULES_ACTION_OVERLAY_OPEN:
            self.storedValues[0] = overlay.enableChannelBug
            self.storedValues[1] = (overlay.channelBugX, overlay.channelBugY)
            self.storedValues[2] = overlay.channelBugColor
            self.storedValues[3] = overlay.channelBugDiffuse
            self.storedValues[4] = overlay.channelBugFade

            overlay.enableChannelBug   = self.optionValues[0]
            overlay.channelBugX, overlay.channelBugY = literal_eval(self.optionValues[1])
            overlay.channelBugColor    = '0x%s'%(self.optionValues[2])
            overlay.channelBugDiffuse  = self.optionValues[3]
            overlay.channelBugFade     = self.optionValues[4]
            self.log("runAction, setting enableChannelBug = %s, channelBugPosition = %s, channelBugColor = %s, channelBugDiffuse = %s, channelBugFade = %s"%(overlay.enableChannelBug,(overlay.channelBugX, overlay.channelBugY),overlay.channelBugColor,overlay.channelBugDiffuse,overlay.channelBugFade))

        elif actionid == RULES_ACTION_OVERLAY_CLOSE:
            overlay.enableChannelBug   = self.storedValues[0]
            overlay.channelBugX, overlay.channelBugY = self.storedValues[1]
            overlay.channelBugColor   = self.storedValues[2]
            overlay.channelBugDiffuse = self.storedValues[3]
            overlay.channelBugFade    = self.storedValues[4]
            self.log("runAction, restoring enableChannelBug = %s, channelBugPosition = %s, channelBugColor = %s, channelBugDiffuse = %s, channelBugFade = %s"%(overlay.enableChannelBug,(overlay.channelBugX, overlay.channelBugY),overlay.channelBugColor,overlay.channelBugDiffuse,overlay.channelBugFade))
        return parameter


# myId=100 PLAYER - on-next programme notification. START saves+applies onNext position/mode; STOP restores.
class ShowOnNext(BaseRule):
    """USAGE: On-next programme notification overlay.
    PARAMS (options): [0] enabled bool, [1] position XY, [2] mode int (0=off,
    1=info, 2=thumb, 3=full, 4=UpNext). runAction saves/applies onNext position
    and mode on PLAYER_START and restores on PLAYER_STOP."""


    def __init__(self):
        self.myId               = 100
        self.name               = LANGUAGE(30045)
        self.description        = LANGUAGE(33045)
        self.optionLabels       = [LANGUAGE(30045),LANGUAGE(32229),LANGUAGE(30196)]
        self.optionValues       = [bool(Globals.settings.getSettingInt('OnNext_Mode')),Globals.settings.getSetting("OnNext_Position_XY"),Globals.settings.getSettingInt('OnNext_Mode')]
        self.optionDescriptions = [LANGUAGE(30045),LANGUAGE(33229),LANGUAGE(30196)]
        self.actions            = [RULES_ACTION_PLAYER_START,RULES_ACTION_PLAYER_STOP]
        self.selectBoxOptions   = ["",[LANGUAGE(30022),LANGUAGE(32136)],{LANGUAGE(30021):0,LANGUAGE(30193):1,LANGUAGE(30194):2,LANGUAGE(30197):3,LANGUAGE(30195):4}]
        self.storedValues       = [[],[],[],[]]


    def getPosition(self, optionindex: int):
        orgvalue = self.optionValues[optionindex]
        self.onActionSelect(optionindex, LANGUAGE(32223).format(type=''))
        if self.optionValues[optionindex] == self.selectBoxOptions[optionindex][1]:
            from overlaytool import OverlayTool
            overlaytool = None # or `del` in finally raises UnboundLocalError, masking the original error
            # Focus_IDX=2 = the on-next control (0 is the vignette, which is what the
            # old value focused - the wrong handle got dragged around). OnNext_Color
            # was also passed but is not an OverlayTool kwarg at all, and option[2]
            # is the on-next MODE, not a colour - dropped.
            try: overlaytool = OverlayTool(OVERLAYTOOL_XML, ADDON_PATH, "default", ADV_RULES=True, Focus_IDX=2, OnNext_Position_XY=self.optionValues[optionindex])
            except Exception as e: self.log("getPosition, failed! %s"%(e), xbmc.LOGERROR)
            finally: del overlaytool
            value = Globals.properties.getProperty("OnNext_Position_XY")
            Globals.properties.clrProperty("OnNext_Position_XY")
            if value: self.optionValues[optionindex] = value
            else:     self.optionValues[optionindex] = orgvalue
        elif self.optionValues[optionindex] != self.selectBoxOptions[optionindex][0]:
            self.optionValues[optionindex] = orgvalue


    def onAction(self, optionindex: int) -> Any:
        if   optionindex == 0: self.onActionToggleBool(optionindex)
        elif optionindex == 1: self.getPosition(optionindex)
        elif optionindex == 2: self.onActionSelect(optionindex, LANGUAGE(30196))
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, player: Any) -> Any:
        if actionid == RULES_ACTION_PLAYER_START:
            # option[0] 'enabled' was never read, so toggling the rule off did nothing.
            # storedValues[0] now doubles as the applied-flag so a STOP after a skipped
            # START never writes stale values back over the player.
            if not self.optionValues[0]: return parameter
            self.storedValues[0]  = True
            self.storedValues[1]  = player.onNextPosition
            self.storedValues[2]  = player.OnNextMode # attr is OnNextMode - lowercase raised AttributeError, killing the rule
            player.onNextPosition = self.optionValues[1]
            player.OnNextMode     = self.optionValues[2]
            self.log("runAction, setting onNextPosition = %s, OnNextMode = %s"%(player.onNextPosition, player.OnNextMode))

        elif actionid == RULES_ACTION_PLAYER_STOP:
            if not self.storedValues[0]: return parameter #never applied this session
            self.storedValues[0]  = False
            player.onNextPosition = self.storedValues[1]
            player.OnNextMode     = self.storedValues[2]
            self.log("runAction, restoring onNextPosition = %s, OnNextMode = %s"%(player.onNextPosition, player.OnNextMode))
        return parameter


# myId=201 OVERLAY - fullscreen vignette. OPEN saves+applies enable/image/zoom/shift/ratio/stretch; CLOSE restores.
class SetScreenVingette(BaseRule):
    """USAGE: Fullscreen vignette effect on the overlay.
    PARAMS (options): [0] enable bool, [1] image, [2] zoom, [3] vertical shift,
    [4] pixel ratio, [5] nonlinear stretch. runAction saves/applies on
    OVERLAY_OPEN (auto-swaps _Day/_Night image by hour) and restores on CLOSE."""


    def __init__(self):
        self.myId               = 201
        self.name               = LANGUAGE(30177)
        self.description        = LANGUAGE(33177)
        self.optionLabels       = [LANGUAGE(30174),LANGUAGE(30175),LANGUAGE(30176),LANGUAGE(30178),LANGUAGE(30185),LANGUAGE(30186)]
        self.optionValues       = [False,' ',1.00,0.00,1.00,False]
        self.optionDescriptions = [LANGUAGE(33174),LANGUAGE(33175),LANGUAGE(33176),LANGUAGE(34179),LANGUAGE(33185),LANGUAGE(34186)]
        self.actions            = [RULES_ACTION_OVERLAY_OPEN,RULES_ACTION_OVERLAY_CLOSE]
        self.selectBoxOptions   = ['','',list(Globals._frange(5,21,1)),list(range(-2,3,1)),list(Globals._frange(5,21,1)),'']#[LANGUAGE(30022),LANGUAGE(32136)]]
        self.storedValues       = [[],[],[]]


    def getTitle(self) -> str:
        return '%s (%s)'%(self.name,{True:LANGUAGE(30184),False:LANGUAGE(30021)}[bool(self.optionValues[0])]) #was the raw list, unlike every other rule

            # todo set viewmode as {} response from json.


    def getPosition(self, optionindex: int):#todo vin utility to adjust zoom,vshift,pratio and nls
        Globals.dialog.notificationDialog(LANGUAGE(32020))


    def getImage(self, image: str = '') -> str:
        self.log('getImage, In image = %s'%(image))
        day    = _DAY_RE.search(image)
        night  = _NIGHT_RE.search(image)
        mytime = time.localtime()
        if mytime.tm_hour < 6 or mytime.tm_hour > 18:
            if day:
                nImage = image.replace(day.group(),'_Night')
                if FileAccess.exists(nImage): image = nImage
        else:
            if night:
                nImage = image.replace(night.group(),'_Day')
                if FileAccess.exists(nImage): image = nImage
        self.log('getImage, Out image = %s'%(image))
        return image


    def onAction(self, optionindex: int) -> Any:
        if   optionindex == 1:       self.onActionBrowse(optionindex, type=1, heading=self.optionLabels[1], mask=xbmc.getSupportedMedia('picture'), exclude=[12,13,14,15,16,17])
        elif optionindex in [0,5]:   self.onActionToggleBool(optionindex)
        elif optionindex in [2,3,4]: self.onActionSelect(optionindex, self.optionLabels[optionindex])
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, overlay: Any) -> Any:
        if actionid == RULES_ACTION_OVERLAY_OPEN:
            self.storedValues[0] = overlay.enableVignette
            self.storedValues[1] = overlay.vinImage
            self.storedValues[2] = overlay.vinView

            overlay.enableVignette = self.optionValues[0]
            overlay.vinImage      = self.getImage(self.optionValues[1])
            overlay.vinView   = {"nonlinearstretch":self.optionValues[5] ,"pixelratio":self.optionValues[4],"verticalshift":self.optionValues[3],"viewmode":"custom","zoom": self.optionValues[2]}
            self.log('runAction, setting vignette image = %s\nmode = %s'%(overlay.vinImage,overlay.vinView))

        elif actionid == RULES_ACTION_OVERLAY_CLOSE:
            overlay.enableVignette = self.storedValues[0]
            overlay.vinImage      = self.storedValues[1]
            overlay.vinView   = self.storedValues[2]
            self.log('runAction, restoring vignette image = %s\nmode = %s'%(overlay.vinImage,overlay.vinView))
        return parameter


# myId=202 OVERLAY - MST3K silhouette animation (cycles 2 gifs on a 5s self-timer via fractional action 30.1). OPEN saves, CLOSE restores.
class MST3k(BaseRule):
    """USAGE: Mystery Science Theater 3000 silhouette animation on the overlay.
    PARAMS (options): [0] enabled bool.
    HOW IT WORKS: the silhouette IS the vignette - both gifs are full-frame theater
    images stretched edge to edge (aspectRatio=0), so no extra control is needed.
    OPEN saves Overlay.enableVignette/vinImage/vinView, ENABLES the vignette so
    onInit (overlay.py:402) actually creates the ControlImage, paints frame 0, then
    arms a SERVICE_INTERVAL timer that re-enters through the fractional action
    OPEN+.1 (30.1) to swap frames. CLOSE cancels the timer and restores all three.
    Overlay dispatches rules BEFORE it creates the control (overlay.py:399 vs 405),
    so setting the attrs during OPEN is enough for frame 0; only later frames need
    the control to already exist. overlay.vinView is deliberately never touched -
    a full-frame silhouette wants the default zoom/shift."""


    def __init__(self):
        self.myId               = 202
        self.name               = "Mystery Science Theater 3K Silhouette"
        self.description        = "Animated Silhouette of MST3K"
        self.optionLabels       = ['Enable MST3K Silhouette']
        self.optionValues       = [False]
        self.optionDescriptions = ["Enable Silhouette"]
        self.actions            = [RULES_ACTION_OVERLAY_OPEN,RULES_ACTION_OVERLAY_OPEN+.1,RULES_ACTION_OVERLAY_CLOSE]
        self.storedValues       = [False,'',{}] #[0]=enableVignette [1]=vinImage [2]=vinView
        self.threadTimer        = None
        self.optionImages       = [os.path.join(MEDIA_LOC,'overlays','MST3K_1.gif'), os.path.join(MEDIA_LOC,'overlays','MST3K_2.gif')]


    def setImage(self, actionid: str, citem: dict, overlay: Any, image: str) -> str:
        # Re-arm only once the previous tick has fired - a still-live timer would
        # stack a second thread and double the frame rate each cycle.
        if self.threadTimer is None or not self.threadTimer.is_alive():
            self.threadTimer = Timer(SERVICE_INTERVAL, overlay.runActions,[actionid, citem, None, overlay])
            self.threadTimer.name = 'MST3k.setImage'
            self.threadTimer.daemon = True
            self.threadTimer.start()
        self.log('setImage, image = %s'%(image))
        return image


    def onAction(self, optionindex: int) -> Any:
        if optionindex == 0: self.onActionToggleBool(optionindex)
        return self.optionValues[optionindex]


    def runAction(self, actionid: str, citem: dict, parameter: Any, overlay: Any) -> Any:
        if actionid == RULES_ACTION_OVERLAY_OPEN:
            self.storedValues = [overlay.enableVignette, overlay.vinImage, overlay.vinView]
            overlay.enableVignette = True                   #the gate onInit checks - without this no control is ever drawn
            overlay.vinImage        = self.optionImages[0]
            self.log("runAction, enabling vignette, image %s"%(overlay.vinImage))
            self.setImage(actionid+.1, citem, overlay, overlay.vinImage)

        elif actionid == RULES_ACTION_OVERLAY_OPEN+.1:
            image = self.optionImages[1] if overlay.vinImage != self.optionImages[1] else self.optionImages[0]
            overlay.vinImage = image
            if getattr(overlay, 'vignette', None) is not None: overlay.vignette.setImage(image)
            self.log("runAction, cycling vignette image %s"%(image))
            self.setImage(actionid, citem, overlay, image)

        elif actionid == RULES_ACTION_OVERLAY_CLOSE:
            overlay.enableVignette, overlay.vinImage, overlay.vinView = self.storedValues
            self.log("runAction, restoring vignette image = %s\nmode = %s"%(overlay.vinImage,overlay.vinView))

            if self.threadTimer is not None and self.threadTimer.is_alive():
                if hasattr(self.threadTimer, 'cancel'): self.threadTimer.cancel()
                try: self.threadTimer.join()
                except Exception as e: self.log('threadTimer join failed: %s' % e, xbmc.LOGDEBUG)
            self.threadTimer = None
        return parameter


# myId=101 PLAYER - toggle the fullscreen overlay. START saves+overrides enableOverlay; STOP restores.
