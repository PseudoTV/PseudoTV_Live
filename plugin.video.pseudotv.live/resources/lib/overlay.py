# Copyright (C) 2026 Lunatixz


# This file is part of PseudoTV Live.

# PseudoTV Live is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# PseudoTV Live is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with PseudoTV Live.  If not, see <http://www.gnu.org/licenses/>.
# https://github.com/xbmc/xbmc/blob/master/xbmc/input/actions/ActionIDs.h
# https://github.com/xbmc/xbmc/blob/master/xbmc/input/Key.h

# -*- coding: utf-8 -*-
from typing import Any, Optional
from variables import *
from resources import Resources
from kodi_compat import createLabel, addControlsToGroup

def _parse_position(value: str, fallback: tuple) -> tuple:
    """Parse a '(x, y)' string into a tuple, returning fallback on failure."""
    try:    return literal_eval(value)
    except: return fallback

def _on_next_position() -> tuple:
    """Default position for on-next notification (bottom-left)."""
    WH, _ = Globals.builtin.getResolution()
    w, h = WH
    return (abs(int(w // 9)), abs(int(h // 16) - h) - 356)

def _channel_bug_position() -> tuple:
    """Default position for channel bug (bottom-right)."""
    WH, _ = Globals.builtin.getResolution()
    w, h = WH
    return (abs(int(w // 9) - w) - 128, abs(int(h // 16) - h) - 128)

class _OnNextState(object):
    """OnNext display state: visibility, send guard, per-programme cycle budget.

    One owner so budget/cooldown/visibility can't split-brain across
    showOnNext / hideOnNext / _populateOnNext.
    """
    __slots__ = ('visible', 'sending', 'cycles', 'cooldown', 'cycle_file')

    def __init__(self):
        self.visible = False
        self.sending = False
        self.resetBudget(None)

    def resetBudget(self, cycle_file):
        """Cycle budget belongs to one programme - reset when the watched item changes."""
        self.cycles     = 0
        self.cooldown   = 0.0
        self.cycle_file = cycle_file

class Busy(xbmcgui.WindowXMLDialog):
    def __init__(self, *args: Any, **kwargs: Any):
        self.isLocked = kwargs.pop('isLocked', False)
        super().__init__(*args, **kwargs)
                
    def onInit(self):
        LOG(f"Busy: onInit, isLocked = {self.isLocked}")
        
        try:
            spinner = self.getControl(41)
            diffuse_color = "0xC0FF0000" if self.isLocked else "0xFF01416b"
            spinner.setColorDiffuse(diffuse_color)
        except Exception as e:
            LOG(f"Busy: onInit, failed!\n{str(e)}", xbmc.LOGERROR)


    def setStatus(self, text: str):
        try:
            label = self.getControl(40002)
            label.setLabel(text)
        except Exception as e:
            LOG(f"Busy: setStatus failed: {e}", xbmc.LOGDEBUG)


    def onAction(self, act: xbmcgui.Action):
        actionId = act.getId()
        if actionId == 0 or not actionId: return
        LOG(f"Busy: onAction, actionId = {actionId}, isLocked = {self.isLocked}")
        if actionId in ACTION_PREVIOUS_MENU:
            if not self.isLocked:
                self.close()
            else:
                Globals.dialog.notificationDialog(LANGUAGE(32260))
                
class Background(xbmcgui.WindowXMLDialog):
    videoWindow = None
    def __init__(self, *args: Any, **kwargs: Any):
        self.service = kwargs.pop('service', None)
        super().__init__(*args, **kwargs)
        
        self.resources = Resources(self.service) if self.service else None
        self.player  = self.service.player if self.service else None
        self.monitor = (self.service.monitor if self.service else None) or xbmc.Monitor() # shared, not per-animation-step
        playing_item = self.player.playingItem if (self.player and hasattr(self.player, 'playingItem')) else {}
        self.citem   = playing_item.get('citem', {})
        self.fitem   = playing_item.get('fitem', {})
        self.nitem   = playing_item.get('nitem', {})
      
      
    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG(f"Background: {msg}", level)


    def onInit(self):
        try:
            self.log(f"onInit: citem={self.citem}\nfitem={self.fitem}\nnitem={self.nitem}")
            WH, WIN   = Globals.builtin.getResolution()
            logo      = self.citem.get('logo') or Globals.builtin.getInfoLabel('Player.Art(icon)') or LOGO
            # fresh fingerprint: stored citem logo is name-only (no ?v=), so
            # Kodi's URL-keyed image cache freezes the first art it saw
            # (usually the default). Re-resolve through the live imageCache.
            if self.resources and self.citem.get('name'):
                logo = self.resources.getLogo(self.citem, fallback=logo, lookup=False)
            chname    = self.citem.get('name') or Globals.builtin.getInfoLabel('VideoPlayer.ChannelName')
            nowTitle  = self.fitem.get('label') or Globals.builtin.getInfoLabel('VideoPlayer.Title')
            nextTitle = self.nitem.get('showlabel') or Globals.builtin.getInfoLabel('VideoPlayer.NextTitle') or chname
            onNextX, onNextY = _on_next_position()

            nextTime  = ""
            start_val = self.nitem.get('start')
            if start_val:
                try: nextTime = Globals._epochTime(start_val, tz=False).strftime('%I:%M%p')
                except Exception: 
                    self.log(f'onInit, failed to format nextTime from {start_val}', xbmc.LOGDEBUG)
                    nextTime = ""
                    
            if not nextTime: nextTime = Globals.builtin.getInfoLabel('VideoPlayer.NextStartTime')
            if not nextTime:
                self.log("onInit: Time markers missing. Aborting overlay instantiation.", xbmc.LOGDEBUG)
                self.close()
                return
                
            try:
                self.videoWindow = self.getControl(41000)
                self._shrink()
            except Exception as e:
                self.log(f"onInit videowindow: {e}", xbmc.LOGDEBUG)
                
            onNow  = nowTitle if chname in Globals._validString(nowTitle) else f"{nowTitle} on {chname}"
            onNext = f"@ {nextTime}: {nextTitle}"
            
            container_control = self.getControl(40001)
            if container_control:
                container_control.setPosition(onNextX, onNextY)
                # container_control.setVisibleCondition('[Player.Playing + !Window.IsVisible(fullscreeninfo) + Window.IsVisible(fullscreenvideo)]')
                # container_control.setAnimations([
                    # ('WindowOpen' , f'effect=zoom start=80 end=100 center={onNextX},{onNextY} delay=160 tween=back time=240 reversible=false'),
                    # ('WindowOpen' , 'effect=fade start=0 end=100 delay=160 time=240 reversible=false'),
                    # ('WindowClose', f'effect=zoom start=100 end=80 center={onNextX},{onNextY} delay=160 tween=back time=240 reversible=false'),
                    # ('WindowClose', 'effect=fade start=100 end=0 time=240 reversible=false'),
                    # ('Visible'    , f'effect=zoom start=80 end=100 center={onNextX},{onNextY} delay=160 tween=back time=240 reversible=false'),
                    # ('Visible'    , 'effect=fade end=100 time=240 reversible=false')
                # ])
            
            self.getControl(40002).setImage(LOGO_COLOR if logo.endswith('wlogo.png') else logo)
            self.getControl(40003).setText(f"{LANGUAGE(32104)} {onNow}[CR]{LANGUAGE(32116)} [B]{onNext}[B]")
            self.getControl(40004).setImage(Globals._getThumb(self.nitem))
        except Exception as e:
            self.log(f"onInit execution failed: {str(e)}", xbmc.LOGERROR)
            self.close()


    def _shrink(self):
        if self.videoWindow is None: return
        try:
            WH, _ = Globals.builtin.getResolution()
            winW, winH = WH
            targetX, targetY = _on_next_position()
            targetW, targetH = 960, 380
            
            startX, startY = 0, 0
            startW, startH = winW, winH
            steps = 20
            for i in range(1, steps + 1):
                t = i / steps
                x = int(startX + (targetX - startX) * t)
                y = int(startY + (targetY - startY) * t)
                w = int(startW + (targetW - startW) * t)
                h = int(startH + (targetH - startH) * t)
                self.videoWindow.setPosition(x, y)
                self.videoWindow.setWidth(w)
                self.videoWindow.setHeight(h)
                self.monitor.waitForAbort(0.015)
        except Exception as e:
            self.log(f"_shrink: {e}", xbmc.LOGDEBUG)


    def _expand(self):
        if self.videoWindow is None: return
        try:
            WH, _ = Globals.builtin.getResolution()
            winW, winH = WH
            startX, startY = _on_next_position()
            startW, startH = 960, 380
            
            steps = 20
            for i in range(1, steps + 1):
                t = i / steps
                x = int(startX + (0 - startX) * t)
                y = int(startY + (0 - startY) * t)
                w = int(startW + (winW - startW) * t)
                h = int(startH + (winH - startH) * t)
                self.videoWindow.setPosition(x, y)
                self.videoWindow.setWidth(w)
                self.videoWindow.setHeight(h)
                self.monitor.waitForAbort(0.015)
        except Exception as e:
            self.log(f"_expand: {e}", xbmc.LOGDEBUG)

class Replay(xbmcgui.WindowXMLDialog):
    closing = False
    
    def __init__(self, *args: Any, **kwargs: Any):
        self.service = kwargs.pop('service', None)
        super().__init__(*args, **kwargs)
        
        self.monitor = self.service.monitor if self.service else None
        self.player  = self.service.player if self.service else None
        
        playing_item = self.player.playingItem if (self.player and hasattr(self.player, 'playingItem')) else {}
        self.citem   = playing_item.get('citem', {})
        self.fitem   = playing_item.get('fitem', {})
        
    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG(f"Replay: {msg}", level)
        
    def show_dialog(self) -> bool:
        if not self.player or not self.fitem:  return False
        replay_pct = getattr(self.player, 'replayPercentage', 0)
        max_pct = getattr(self.player, 'maxProgress', 100)

        if replay_pct > 0:
            try:
                progress = self.player.getPlayerProgress()
                if replay_pct <= progress < max_pct:
                    self.log(f"show_dialog: Trigger hit. Progress: {progress}%")
                    self.doModal()
                    return True
            except Exception as e:
                self.log(f"show_dialog fallback fail: {str(e)}", xbmc.LOGERROR)
        return False
        
    def _isVisible(self, control: xbmcgui.Control) -> bool:
        try:              
            return control.isVisible()
        except Exception as e:
            self.log(f"_isVisible fallback: {e}", xbmc.LOGDEBUG)
            is_playing    = Globals.builtin.getInfoBool('Player.Playing')
            info_visible  = Globals.builtin.getInfoBool('Window.IsVisible(fullscreeninfo)')
            video_visible = Globals.builtin.getInfoBool('Window.IsVisible(fullscreenvideo)')
            return (is_playing and not info_visible) or video_visible
        
    def onInit(self):
        self.log("onInit: Initializing dialog components.")
        try:
            control = self.getControl(40000)
            control.setVisibleCondition('[Player.Playing + !Window.IsVisible(fullscreeninfo) + Window.IsVisible(fullscreenvideo)]')
            self._run(control)
        except Exception as e: 
            self.log(f"onInit failed: {str(e)}", xbmc.LOGERROR)
            self.close()


    def _run(self, control: xbmcgui.Control):
        try:
            wait = OSD_TIMER * 2
            tot  = wait
            xpos = control.getX()
            
            while not self.monitor.abortRequested():
                # _shutdown(CPU_CYCLE) is also the 16ms tick (waitForAbort inside);
                # service.sleep() loops until interrupt -> busy spin here.
                if self.service._shutdown(CPU_CYCLE) or self._isVisible(control) or self.closing: 
                    break
                    
            while not self.monitor.abortRequested():
                if self.service._shutdown(CPU_CYCLE) or wait < 0 or self.closing or not self.player.isPlayingPseudoTV(): 
                    break
                
                prog = int((abs(wait - tot) * 100) // tot)
                if prog > 0: 
                    control.setAnimations([('Conditional', f'effect=zoom start={prog-20},100 end={prog},100 time=1000 center={xpos},100 tween="out" condition=True')])
                
                wait -= CPU_CYCLE
            
            control.setAnimations([('Conditional', f'effect=fade start={prog if "prog" in locals() else 100} end=0 time=240 delay=0.240 condition=True')])
            control.setVisible(False)
            self.setFocusId(40001)
        except Exception as e:
            self.log(f"_run crashed: {str(e)}", xbmc.LOGERROR)
        finally:
            self.close()


    def onAction(self, act: xbmcgui.Action):
        actionId = act.getId()
        self.log(f"onAction: actionId = {actionId}")
        self.closing = True
        if   actionId == ACTION_MOVE_UP:       Globals.builtin.executebuiltin('AlarmClock(up,Action(up),.5,true,false)')
        elif actionId == ACTION_MOVE_DOWN:     Globals.builtin.executebuiltin('AlarmClock(down,Action(down),.5,true,false)')
        elif actionId in ACTION_PREVIOUS_MENU: Globals.builtin.executebuiltin('AlarmClock(back,Action(back),.5,true,false)')
        elif actionId in ACTION_SELECT_ITEM and self.getFocusId() == 40001: 
            if self.player.playingItem.get('isPlaylist', False): self.player.seekTime(0)
            elif self.fitem: 
                with Globals.builtin.busy_dialog():
                    liz = Globals.listitems.buildItemListItem(self.fitem)
                    liz.setProperty('sysInfo', FileAccess._encodeString(self.player.playingItem))
                    timerit(self.player.play)(0.5, *(self.fitem.get('catchup-id'), liz))
                    self.player.stop()
            else: 
                Globals.dialog.notificationDialog(LANGUAGE(30154))


    def onClose(self):
        self.log("onClose")
        self.closing = True


class Overlay(xbmcgui.WindowXMLDialog):
    """Unified fullscreen overlay: vignette + channel bug + on-next notification.
    
    Replaces old Overlay (plain class) + OnNext (separate WindowXMLDialog).
    All controls defined in XML; Python sets data and toggles visibility.
    Kodi animations handle fade/zoom natively.
    """

    def __init__(self, *args: Any, **kwargs: Any):
        self.service = kwargs.pop('service', None)
        super().__init__(*args, **kwargs)
        
        self.cntrlManager = {}
        self._closing     = False
        self.channelBug   = None
        self.vignette     = None
        self._onnext      = _OnNextState()
        
        self.monitor      = self.service.monitor if self.service else None
        self.player       = self.service.player if self.service else None
        self.jsonRPC      = self.player.jsonRPC if self.player else None
        self.resources    = Resources(self.service) if self.service else None
        self.runActions   = self.player.runActions if self.player else None
        
        playing_item = self.player.playingItem if (self.player and hasattr(self.player, 'playingItem')) else {}
        self.citem   = playing_item.get('citem', {})
        self.fitem   = playing_item.get('fitem', {})
        self.nitem   = playing_item.get('nitem', {})
        
        # Kodi Fullscreen Video
        WH, WIN     = Globals.builtin.getResolution()
        self.window = xbmcgui.Window(12005) 
        self.window_w, self.window_h = WH
        
        # Vignette
        self.enableVignette = False
        self.defaultView    = self.jsonRPC.getViewMode() if self.jsonRPC else 0
        self.vinView        = self.defaultView
        self.vinImage       = ''
        
        # Channel bug
        self.enableChannelBug = Globals.settings.getSettingBool('Enable_ChannelBug')
        self.channelBugDiffuse = Globals.settings.getSettingBool('Force_Diffuse') # named for ShowChannelBug rule read/write (was forceBugDiffuse - rule attr never matched)
        self.channelBugColor  = f"0x{Globals.settings.getSetting('ChannelBug_Color') or 'FFFFFFFF'}"
        self.channelBugFade   = Globals.settings.getSettingInt('ChannelBug_Transparency')
        self.channelBugX, self.channelBugY = _parse_position(Globals.settings.getSetting("Channel_Bug_Position_XY"), _channel_bug_position())


    def log(self, msg: str, level: int = xbmc.LOGDEBUG):
        LOG(f"Overlay: {msg}", level)


    def _hasControl(self, control: xbmcgui.Control) -> bool:
        return control in self.cntrlManager


    def _isVisible(self, control: str) -> bool:
        return self.cntrlManager.get(control, False)


    def _setVisible(self, control: xbmcgui.Control, state: bool = False) -> bool:
        if control is None: return False
        try:
            control.setVisible(state)
            return state
        except Exception as e: 
            self.log(f"_setVisible failed: {str(e)}", xbmc.LOGERROR)
            self._delControl(control)
            return False


    def _addControl(self, control: xbmcgui.Control):
        if control is None: return
        if not self._hasControl(control):
            try: 
                self.window.addControl(control)
                self.cntrlManager[control] = self._setVisible(control, True)
            except Exception as e: 
                self.log(f"_addControl failed: {str(e)}", xbmc.LOGERROR)
                self._delControl(control)
        
        
    def _delControl(self, control: xbmcgui.Control):
        if self._hasControl(control):
            try: self.window.removeControl(control)
            except Exception as e: self.log(f"_delControl context ejection failure: {str(e)}", xbmc.LOGERROR)
            self.cntrlManager.pop(control, None)  
        
        
    def _bugLogo(self) -> str:
        """Fresh channel-bug logo for the CURRENT channel.

        The stored citem logo is name-only (no ?v=), so Kodi's URL-keyed image
        cache freezes the first art it ever saw for that URL (usually the
        default). Re-resolve through the live imageCache so the URL carries the
        current ?v= fingerprint - artwork swaps bust the cache, channel changes
        swap the URL entirely."""
        logo = self.citem.get('logo') or Globals.builtin.getInfoLabel('Player.Art(icon)') or LOGO
        if self.resources and self.citem.get('name'):
            # A cold-cache setLogo stamps the DEFAULT's fingerprint (?v=md5(wlogo))
            # onto the channel; resolving against it would freeze the default under
            # a bogus version. Drop it -> plain /logos/{name} endpoint URL, which
            # the logo queue re-resolves in the background.
            if self.resources.isDefaultFingerprint(logo):
                logo = None
            logo = self.resources.getLogo(self.citem, fallback=logo, lookup=False)
        return logo


    def onInit(self):
        self.log("onInit")
        if self._closing: return  # Skip if overlay is closing — prevents race with onClose
        if self.runActions: 
            self.runActions(RULES_ACTION_OVERLAY_OPEN, self.citem, inherited=self)
            
        self.log(f"_open: enableVignette = {self.enableVignette}", xbmc.LOGDEBUG)
        if self.enableVignette:
            try:
                w_width, w_height = self.window.getWidth(), self.window.getHeight()
                self.vignette = xbmcgui.ControlImage(0, 0, w_width, w_height, ' ', aspectRatio=0)
                self._addControl(self.vignette)
                self.vignette.setImage(self.vinImage)
                if self.vinView != self.defaultView and self.jsonRPC: timerit(self.jsonRPC.setViewMode)(0.5, [self.vinView])
                self.vignette.setAnimations([('Conditional', 'effect=fade start=0 end=100 time=240 delay=160 condition=True reversible=True')])
            except Exception as e:
                self.log(f"_open: {e}", xbmc.LOGERROR)
        
        self.log(f"_open: enableChannelBug = {self.enableChannelBug}", xbmc.LOGDEBUG)
        if self.enableChannelBug:
            try:
                self.channelBug = xbmcgui.ControlImage(self.channelBugX, self.channelBugY, 128, 128, LOGO, aspectRatio=2)
                self._addControl(self.channelBug)
                
                logo = self._bugLogo()
                if   self.channelBugDiffuse:     self.channelBug.setColorDiffuse(self.channelBugColor)
                elif self.resources.isMono(logo): self.channelBug.setColorDiffuse(self.channelBugColor)
                    
                cid  = self.channelBug.getId()
                self.channelBug.setImage(logo)
                self.channelBug.setAnimations([('Conditional', f'effect=fade start=0 end=100 time=500 delay=200 condition=Control.IsVisible({cid}) reversible=false'),
                                               ('Conditional', f'effect=fade start=100 end={self.channelBugFade} time=1000 delay=3000 condition=Control.IsVisible({cid}) reversible=false'),
                                               ('Visible', f'effect=fade start={self.channelBugFade} end=100 time=2000 delay=5000 loop=true condition=Control.IsVisible({cid}) reversible=false'),
                                               ('Visible', f'effect=fade start=100 end={self.channelBugFade} time=2000 delay=7000 loop=true condition=Control.IsVisible({cid}) reversible=false')])
                self.log('_open, logo = %s, channelBugColor = %s, window = (%s,%s)'%(logo,self.channelBugColor,self.window_h, self.window_w))
            except Exception as e:
                self.log(f"_open: {e}", xbmc.LOGERROR)

        # Create OnNext controls dynamically (not XML-defined since dialog isn't shown)
        onNextX, onNextY = _on_next_position()
        try:
            self.onNextGroup = xbmcgui.ControlGroup(onNextX, onNextY, 960, 380)
            self._addControl(self.onNextGroup)
            self.onNextThumb = xbmcgui.ControlImage(0, 0, 240, 135, '', aspectRatio=2)
            self.onNextText  = createLabel(0, 140, 960, 70, '', font='font27', textColor='0xFFFFFFFF', shadowColor='0x80000000')
            if not addControlsToGroup(self.onNextGroup, [self.onNextThumb, self.onNextText]):
                # Kodi builds without ControlGroup.addControl: window-level
                # children positioned at the group origin; keep hidden until
                # showOnNext, but track for cleanup like any other control.
                self.onNextThumb.setPosition(onNextX, onNextY)
                self.onNextText.setPosition(onNextX, onNextY + 140)
                self.onNextThumb.setVisible(False)
                self.onNextText.setVisible(False)
                self.cntrlManager[self.onNextThumb] = False
                self.cntrlManager[self.onNextText] = False
                self.window.addControl(self.onNextThumb)
                self.window.addControl(self.onNextText)
        except Exception as e:
            self.log(f"_open, onNext controls: {e}", xbmc.LOGERROR)
           

    def onClose(self):
        self.log("onClose")
        self._closing = True
        self.hideOnNext()
        for control in list(self.cntrlManager.keys()):
            self._delControl(control)
        # Let overlay rules (ShowChannelBug, SetScreenVingette, MST3k) restore
        # their saved state — without this RULES_ACTION_OVERLAY_CLOSE is never
        # dispatched and the save/restore branches stay dead.
        if self.runActions:
            try: self.runActions(RULES_ACTION_OVERLAY_CLOSE, self.citem, None, inherited=self)
            except Exception as e: self.log(f"onClose, runActions failed: {e}", xbmc.LOGERROR)









    def update(self, playing_item: Optional[dict] = None):
        """Refresh overlay data when playback advances to a new program/channel.

        The overlay caches citem/fitem/nitem at construction; without this the
        channel bug logo and on-next row go stale after the playlist moves on.
        Re-applies the channel bug and, if the on-next row is visible, repopulates it.
        """
        if playing_item is None and self.player: playing_item = getattr(self.player, 'playingItem', {})
        if not playing_item: return
        self.citem = playing_item.get('citem', {})
        self.fitem = playing_item.get('fitem', {})
        self.nitem = playing_item.get('nitem', {})
        if self._onnext.visible:
            self._populateOnNext()
        # channel change: the bug image is set once in onInit - without this
        # re-apply it kept showing the PREVIOUS channel's watermark.
        if self.enableChannelBug and self.channelBug is not None:
            try:
                logo = self._bugLogo()
                if self.channelBugDiffuse or (self.resources and self.resources.isMono(logo)):
                    self.channelBug.setColorDiffuse(self.channelBugColor)
                self.channelBug.setImage(logo)
                self.log('update, channelBug logo = %s' % logo, xbmc.LOGDEBUG)
            except Exception as e:
                self.log('update, channelBug failed: %s' % e, xbmc.LOGDEBUG)


    def showOnNext(self, mode: Optional[int] = None):
        """Show on-next notification. Mode: 1=text, 2=text+thumb+sfx, 3=toggleInfo, 4=UpNext signal.

        Text modes cycle: visible ONNEXT_TIMER, sleep ONNEXT_GAP, repeat — capped
        at ONNEXT_MAX_CYCLES per programme so the popup pulses a few times before
        the conclusion instead of showing continuously.
        """
        self.log(f"showOnNext: mode = {mode}", xbmc.LOGDEBUG)
        if mode is None: mode = getattr(self.player, 'OnNextMode', None) # ShowOnNext rule override...
        if mode is None: mode = Globals.settings.getSettingInt('OnNext_Mode') # ...then global setting
        if mode == 0 or self._onnext.visible: return

        if mode == 3:
            self.player.toggleInfo()
            return

        if mode == 4:
            self._sendUpNextSignal()
            return

        # cycle budget belongs to one programme - reset when the watched item changes
        cur = self.fitem.get('file') or self.fitem.get('label', '')
        if self._onnext.cycle_file != cur: self._onnext.resetBudget(cur)
        if self._onnext.cycles >= ONNEXT_MAX_CYCLES: return
        if time.time() < self._onnext.cooldown: return

        # Modes 1, 2: populate controls
        if not self._populateOnNext():
            # overlay window not ready (closing / not yet open) — skip
            # so we don't set _onnext.visible and trip hideOnNext on dead controls.
            return

        if mode == 2:
            try: xbmc.playSFX(BING_WAV)
            except Exception as e: self.log(f"showOnNext, playSFX failed: {e}", xbmc.LOGDEBUG)
        # all text modes auto-hide; hideOnNext opens the sleep window for the next cycle
        timerit(self.hideOnNext)(float(ONNEXT_TIMER))

        self._onnext.cycles += 1
        self._onnext.visible = True



    def _populateOnNext(self) -> bool:
        """Fill on-next text/thumbnail controls from current playing item.

        Returns True on success; False if the overlay window's controls are not
        available (e.g. the window is closing or not yet open) — caller should
        then skip the on-next display.
        """
        try:
            chname    = self.citem.get('name') or Globals.builtin.getInfoLabel('VideoPlayer.ChannelName')
            nowTitle  = self.fitem.get('label') or Globals.builtin.getInfoLabel('VideoPlayer.Title')
            nextTitle = self.nitem.get('showlabel') or Globals.builtin.getInfoLabel('VideoPlayer.NextTitle') or chname
            onNextX, onNextY = _parse_position(
                getattr(self.player, 'onNextPosition', None) or Globals.settings.getSetting("OnNext_Position_XY"),
                _on_next_position()) # player attr first — ShowOnNext rule override

            try:    nextTime = Globals._epochTime(self.nitem['start'], tz=False).strftime('%I:%M%p')
            except: nextTime = Globals.builtin.getInfoLabel('VideoPlayer.NextStartTime')

            if not nextTime: return False
            onNow  = nowTitle if chname in Globals._validString(nowTitle) else f"{nowTitle} on {chname}"
            onNext = f"@ {nextTime}: {nextTitle}"

            self.onNextGroup.setPosition(onNextX, onNextY)
            self.onNextGroup.setAnimations([
                ('Visible', f'effect=slide start=100,0 end=0,0 center={onNextX},{onNextY} time=300 tween="back" reversible=false'),
                ('Hidden',  f'effect=slide start=0,0 end=100,0 center={onNextX},{onNextY} time=200 reversible=false'),
            ])
            self.onNextText.setLabel(f"{LANGUAGE(32104)} {onNow}[CR]{LANGUAGE(32116)} [B]{onNext}[B]")

            has_thumb = False
            thumb_art = Globals._getThumb(self.nitem)
            if thumb_art:
                self.onNextThumb.setImage(thumb_art)
                has_thumb = True

            # Staggered fade: thumbnail first, text 200ms later
            self.onNextGroup.setVisible(True)
            self.onNextThumb.setAnimations([('Visible', 'effect=fade start=0 end=100 time=200 delay=0 reversible=false')])
            self.onNextThumb.setVisible(has_thumb)
            self.onNextText.setAnimations([('Visible', 'effect=fade start=0 end=100 time=200 delay=200 reversible=false')])
            self.onNextText.setVisible(True)
            return True
        except Exception as e:
            # transient UI race — window closing or controls not loaded yet.
            self._onnext.visible = False
            self.log(f"_populateOnNext: {e}", xbmc.LOGDEBUG)
            return False


    def hideOnNext(self):
        if not self._onnext.visible: return
        try:
            self.onNextGroup.setVisible(False)
            self.onNextText.setVisible(False)
            self.onNextThumb.setVisible(False)
            self._onnext.visible = False
            if self._onnext.cycles < ONNEXT_MAX_CYCLES:
                self._onnext.cooldown = time.time() + ONNEXT_GAP
        except Exception as e:
            self.log(f"hideOnNext: {e}", xbmc.LOGDEBUG)


    def _sendUpNextSignal(self):
        """Send UpNext signal for external UpNext addon compatibility."""
        if self._onnext.sending: return
        self._onnext.sending = True
        try:
            data: dict = {}
            data["notification_offset"] = int(floor(self.player.getRemainingTime())) + OSD_TIMER
            def _map(item: dict) -> dict:
                return {k: item.get(k, "") for k in ["episodeid","tvshowid","title","art","season","episode","showtitle","plot","playcount","rating","firstaired","runtime"]}
            data["current_episode"] = _map(self.fitem)
            data["next_episode"]    = _map(self.nitem)
            hex_payload = binascii.hexlify(FileAccess.dumpJSON(data).encode(DEFAULT_ENCODING)).decode(DEFAULT_ENCODING)
            self.jsonRPC.notifyAll('upnext_data', hex_payload, f"{ADDON_ID}.SIGNAL")
        except Exception as e:
            self.log(f"_sendUpNextSignal: {e}", xbmc.LOGERROR)
        finally:
            self._onnext.sending = False
