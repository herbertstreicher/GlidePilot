"""Windows implementations of the desktop actions. Shared parser, sequencing and cancellation."""
import os
import time
from pathlib import Path
import threading

import win32con as wc
import win32gui as gui

import action_sequence
import keyboard_sequence
import navigation
import visual_loop as visual
from accessible_controls import KINDS
from desktop import display_for_rect,contains
from display_map import stable,pointer
from drag_control import Point,route
from file_service import FileService
from mac_actions import Controls, matches, validate, ax_context, same_patch
from window_index import WindowIndex,Window,OPS
from workspace_control import view_context
from .native import at,focus_window,process_name,pid
from . import access, input as events

# Executable display names, not a list of supported apps.
ALIASES={'msedge':'Microsoft Edge','explorer':'File Explorer','chrome':'Google Chrome',
         'winword':'Microsoft Word','code':'Visual Studio Code','mspaint':'Paint',
         'calculatorapp':'Calculator','systemsettings':'Settings'}


def app_name(owner):
    name=process_name(owner)
    return ALIASES.get(name.lower(),name)


def installed(name,valid):
    from win32com.client import Dispatch
    access.client()
    items=Dispatch('Shell.Application').NameSpace('shell:AppsFolder').Items()
    found=[]
    for item in items:
        if not valid():return None
        if matches(str(item.Name),name):found.append(item)
    return found[0] if len(found)==1 else None


def launch(name,valid,reveal=False):
    item=installed(name,valid)
    if item is None:return False
    if not valid():return False
    if reveal:
        from .files import reveal_item
        path=Path(item.Path)
        if not path.is_absolute() or not path.exists():return False
        reveal_item(path)
    else:
        item.InvokeVerb()
    return True


class WindowsIndex(WindowIndex):
    def scan(self):
        d=self.source.driver
        layout=d.displays()
        current={}
        if stable(self.source.did,layout):
            names={}
            for owner,hwnd,layer,box in d.window_stack():
                if layer or owner==d.own_pid or min(box[2:])<24:continue
                display=display_for_rect(layout,box)
                if not display:continue
                if owner not in names:names[owner]=app_name(owner)
                name=names[owner]
                if not name:continue
                prior=self.active.get((owner,hwnd))
                if prior and prior.name==name:ref=prior.ref
                else:
                    self.counter+=1
                    ref='@'+str(self.counter)
                current[owner,hwnd]=Window(ref,owner,hwnd,name,box,display)
        self.active=current
        return {w.ref:w for w in current.values()}

    def one(self,kind,w,valid):
        h=w.wid
        if not gui.IsWindow(h) or pid(h)!=w.pid:return 'changed_window'
        if not gui.IsWindowEnabled(h):return 'dialog'
        if not valid():return 'cancelled'
        if kind=='focus_window':return 'ok' if focus_window(h) else 'unverified'
        if kind=='close_window':gui.PostMessage(h,wc.WM_CLOSE,0,0)
        elif kind=='minimize_window':gui.ShowWindow(h,wc.SW_MINIMIZE)
        else:return 'unsupported_control'
        for _ in range(15):
            if not gui.IsWindow(h) or not gui.IsWindowVisible(h) or (kind=='minimize_window' and gui.IsIconic(h)):
                return 'ok'
            if not gui.IsWindowEnabled(h):return 'dialog'
            if not valid():return 'cancelled'
            time.sleep(.04)
        return 'unverified'

    def open(self,name,valid,cancel):
        running=[w for w in self.scan().values() if matches(w.name,name)]
        if len(running)>1:return 'More than one window. Use a window reference.'
        if not valid():return 'Cancelled.'
        if running:
            if focus_window(running[0].wid):return 'Active app: '+running[0].name
            return 'Focus changed. Check the front window.'
        if not launch(name,valid):return 'No unique application. Inspect the Start menu.'
        for _ in range(18):
            if cancel.wait(.09) or not valid():return 'Cancelled.'
            owner,_=self.source.driver.foreground()
            if owner and matches(app_name(owner),name):return 'Active app: '+name
        return 'Requested application launch. Verify the new foreground window before continuing.'

    def move(self,name,action,valid):
        target=self.resolve(name,matches)
        screen,pos=pointer(self.source.did,self.source.driver.displays(),action)
        if not target or not screen:return 'Position or window not found.'
        if not valid() or pid(target.wid)!=target.pid:return 'Cancelled.'
        if gui.GetWindowPlacement(target.wid)[1]==wc.SW_SHOWMAXIMIZED:
            gui.ShowWindow(target.wid,wc.SW_RESTORE)
        l,t,w,h=screen[2]
        width,height=min(target.box[2],w),min(target.box[3],h)
        x=max(l,min(l+w-width,round(pos[0]-width/2)))
        y=max(t,min(t+h-height,round(pos[1]-height/2)))
        if not valid() or pid(target.wid)!=target.pid:return 'Cancelled.'
        gui.SetWindowPos(target.wid,0,x,y,width,height,wc.SWP_NOACTIVATE|wc.SWP_NOZORDER)
        new=self.scan().get(target.ref)
        if new and new.display==screen:return 'Verified window on destination display.'
        return 'Stopped. Window movement unverified.'


class WindowsControls(Controls):
    def __init__(self,source):
        self.s=source
        self.windows=WindowsIndex(source)
        self.files=FileService(source)

    def run_step(self,args,cancel,deadline,guard,*,keyboard_anchor=None):
        s=self.s
        d=s.driver
        generation=s.generation
        def valid():
            return (s.actions and not s.closed and not cancel.is_set() and not s.stop.is_set()
                    and generation==s.generation and time.monotonic()<deadline
                    and stable(s.did,d.displays()) and guard())
        if not s.actions:return 'No action authorized.'
        if not valid():return 'Cancelled.'
        k=args['kind']
        if k.startswith('file_'):return self.files.run(args,cancel,deadline)
        if k=='sequence':return action_sequence.run(self,args,cancel,deadline,valid)
        if k=='keyboard':
            return keyboard_sequence.run(self,args,cancel,deadline,valid,bound_window=keyboard_anchor)
        if k=='drag':return self.drag(args,cancel,valid)
        a=validate(args)
        name=args['app']
        if k in ('navigate','scroll_run'):return navigation.run(self,args,cancel,deadline,valid)
        if k=='observe':return 'Observed current desktop. '+view_context(s)+' '+self.windows.summary()
        if k=='magnify':return 'Observed detail from the shared desktop.'
        if k in KINDS:return access.operate(self,args,valid,cancel)
        if k in OPS:return self.windows.perform(k,name,matches,valid)
        if k=='move_window':return self.windows.move(name,a,valid)
        if k=='open_app':return self.windows.open(name,valid,cancel)
        if k=='reveal_app':
            if launch(name,valid,True):return 'Requested File Explorer selection.'
            return 'No unique application with a visible file location.'
        if k=='open_url':
            if not valid():return 'Cancelled.'
            os.startfile(args['text'])
            return 'Requested HTTPS navigation. Verify the result.'
        if k in visual.POINTERS:
            expected=None
            if k=='click' and args['text']:
                from .targets import unchanged
                target=next((t for t in s.view.targets if t.ref==args['text']),None) if s.view else None
                if not target or (target.x,target.y)!=(a.x,a.y) or name!='Screen':
                    return 'No recent control reference. Use observe.'
                expected=target.owner,target.hwnd
                pos=pointer(s.did,d.displays(),a)[1]
                return visual.mouse(s,a,lambda:valid() and unchanged(target,pos) and valid(),same_patch,ax_context,expected)
            if name=='Detail':
                if not s.view or not s.view.crop:return 'No recent detail view.'
                a=validate(s.view.mapped(args))
            elif name not in ('Screen','Frontmost','Desktop','Taskbar','Menu Bar'):
                w=self.windows.resolve(name,matches)
                if not w:return 'Position does not identify a unique window.'
                expected=(w.pid,w.wid)
            return visual.mouse(s,a,valid,same_patch,ax_context,expected)
        if k not in ('key','type'):return 'Invalid desktop action.'
        anchor=keyboard_anchor or (s.view.keyboard if s.view and s.view.generation==generation else None)
        if not anchor and name!='Frontmost':anchor=action_sequence.anchor_for(self,name)
        if not anchor or visual.focus(d)!=anchor:return 'Focus changed. Observe the front window.'
        if name!='Frontmost' and action_sequence.anchor_for(self,name)!=anchor:return 'Focus changed.'
        owner=anchor[0]
        def current():
            return valid() and visual.focus(d)==anchor
        if 'secure' in d.control_context(owner,None)[1]:return 'Secure field. No input sent.'
        token=d.editable(owner) if k=='type' else None
        if k=='type' and not token:return 'Focus changed. No verified editable field.'
        if not current():return 'Cancelled.'
        s.log('input.sending',kind=k)
        if k=='type':
            if not events.type_text(a.text,lambda:current() and d.editable(owner)==token):
                return 'Stopped. Text may be partial.'
        else:events.chord(a.key)
        s.log('input.sent',kind=k)
        cancel.wait(.065)
        return 'Delivered '+k+'. Inspect the result.'

    def drag(self,args,cancel,valid):
        s=self.s
        d=s.driver
        view=s.view
        if not view or view.generation!=s.generation or view.crop:
            return 'No recent full desktop view. Observe first.'
        endpoints=[]
        for key,prefix in [('source',''),('destination','end_')]:
            point=Point(args[prefix+'x'],args[prefix+'y'])
            display,pos=pointer(s.did,d.displays(),point)
            if not display:return 'Position is outside the desktop.'
            hit=visual.hit(view.rows,pos,display,d)
            if not hit or hit[1]!=at(pos):return 'Covered drag target.'
            name=args[key]
            if name.startswith('@'):
                window=self.windows.resolve(name,matches)
                if not window or hit[:2]!=(window.pid,window.wid):return 'Covered drag target.'
            elif gui.GetClassName(hit[1]) not in (('Progman','WorkerW') if name=='Desktop' else ('Shell_TrayWnd','Shell_SecondaryTrayWnd')):
                return 'Position does not match the system surface.'
            endpoints.append((display,pos,point,hit))
        a,b=endpoints
        points=route(a[0],b[0],a[1],b[1])
        if not points:return 'Position cannot be reached across a display gap.'
        fresh=s.screen.get()
        for display,pos,point,hit in endpoints:
            if not same_patch(view.pixels,fresh,point) or at(pos)!=hit[1]:
                return 'The visible target changed.'
        if not events.drag(points,valid,cancel):return 'Stopped. Drag interrupted.'
        return 'Delivered drag. Inspect the destination.'
