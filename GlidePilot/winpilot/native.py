"""Windows native observation in physical, virtual-desktop pixels."""
import ctypes as c
from ctypes import wintypes as wt
import os
from pathlib import Path
import sys
import threading
import time

from PIL import ImageGrab, Image, ImageDraw
import win32api
import pywintypes
import win32con as wc
import win32gui as gui
import win32process

from core import action_position
from desktop import Frame, contains, display_for_rect, encoded
from display_map import stable, DesktopMap
from live_api import LiveError
from . import input as events
from .protocol import crop_box,panel_masks

user=events.user
dwm=c.WinDLL('dwmapi')
kernel=c.WinDLL('kernel32')
kernel.OpenProcess.restype=wt.HANDLE
user.GetAncestor.restype=wt.HWND
user.SetProcessDpiAwarenessContext.argtypes=[wt.HANDLE]
user.SetWindowDisplayAffinity.argtypes=[wt.HWND,wt.DWORD]


def initialize():
    # Tk and GDI must use the same coordinate space even on mixed-scale displays.
    user.SetProcessDpiAwarenessContext(-4)
    sys.coinit_flags=2


def protect_window(root):
    root.update_idletasks()
    hwnd=user.GetAncestor(wt.HWND(root.winfo_id()),2)
    if not hwnd or not user.SetWindowDisplayAffinity(wt.HWND(hwnd),0x11):
        raise LiveError('Windows could not exclude the GlidePilot window. Sharing is off.')


def rect(box):
    x,y,r,b=box
    return x,y,r-x,b-y


def monitors():
    result=[]
    for handle,_,box in win32api.EnumDisplayMonitors():
        info=win32api.GetMonitorInfo(handle)
        result.append((int(handle),bool(info['Flags'] & 1),rect(box)))
    return tuple(sorted(result))


def pid(hwnd):
    return win32process.GetWindowThreadProcessId(hwnd)[1] if hwnd else 0


def process_name(owner):
    handle=kernel.OpenProcess(0x1000,False,owner)
    if not handle:return ''
    try:
        size=wt.DWORD(32768)
        path=c.create_unicode_buffer(size.value)
        if kernel.QueryFullProcessImageNameW(wt.HANDLE(handle),0,path,c.byref(size)):
            return Path(path.value).stem
        return ''
    finally:
        kernel.CloseHandle(wt.HANDLE(handle))


def visible(hwnd):
    if not gui.IsWindowVisible(hwnd) or gui.IsIconic(hwnd):return False
    cloaked=wt.DWORD()
    dwm.DwmGetWindowAttribute(wt.HWND(hwnd),14,c.byref(cloaked),c.sizeof(cloaked))
    return not cloaked.value


def at(pos):
    hwnd=gui.WindowFromPoint(tuple(map(round,pos)))
    return user.GetAncestor(wt.HWND(hwnd),2) if hwnd else None


def focus_window(hwnd):
    if gui.IsIconic(hwnd):gui.ShowWindow(hwnd,wc.SW_RESTORE)
    try:gui.SetForegroundWindow(hwnd)
    except pywintypes.error:pass
    for _ in range(10):
        if gui.GetForegroundWindow()==hwnd:return True
        time.sleep(.04)
    return False


def client_rect(hwnd):
    try:
        if gui.GetWindowLong(hwnd,wc.GWL_EXSTYLE) & (wc.WS_EX_LAYERED | wc.WS_EX_TRANSPARENT):
            return None
        l,t,r,b=gui.GetClientRect(hwnd)
        return (*gui.ClientToScreen(hwnd,(l,t)),*gui.ClientToScreen(hwnd,(r,b)))
    except pywintypes.error:
        return None


class Capture:
    def __init__(self,driver,scope):
        self.driver,self.scope=driver,scope
        self.lock=threading.Lock()

    def grab(self):
        scope=self.scope
        with self.lock:
            if not stable(scope,monitors()):raise LiveError('Display changed. Sharing ended.')
            x,y,w,h=scope.bounds
            raw=ImageGrab.grab(all_screens=True,include_layered_windows=True)
            if raw.size!=(w,h) or not stable(scope,monitors()):
                raise LiveError('Display changed. Sharing ended.')
            # Always mask our own UI even when a capture backend ignores the exclusion flag.
            for l,t,r,b in panel_masks(self.driver.window_stack(),os.getpid(),client_rect):
                ImageDraw.Draw(raw).rectangle((l-x,t-y,r-x-1,b-y-1),fill='#101722')
            return raw

    def get(self):
        return self.grab().resize(self.scope.size,Image.Resampling.BILINEAR)

    def get_detail(self,crop):
        raw=self.grab()
        detail=raw.crop(crop_box(raw.size,crop))
        detail.thumbnail((1536,1024), Image.Resampling.LANCZOS)
        return raw.resize(self.scope.size,Image.Resampling.BILINEAR),detail


class WindowsDesktop:
    platform='windows'
    own_pid=os.getpid()
    separate_spaces=False
    displays=staticmethod(monitors)
    def send_pointer(self,action,pos,current):
        hwnd=at(pos)
        if not hwnd or pid(hwnd)==self.own_pid:return False
        return events.pointer(action,pos,lambda:at(pos)==hwnd and current())

    def create_controls(self,source):
        from .controls import WindowsControls
        return WindowsControls(source)

    def create_capture(self,scope):
        return Capture(self,scope)

    def input_allowed(self,owner=None,prompt=False):
        # UIPI is enforced by Windows, including on each SendInput call.
        return owner!=self.own_pid and bool(user.GetSystemMetrics(80))

    def permissions(self,owner=None):
        return bool(monitors()),self.input_allowed(owner)

    def request_permissions(self,owner=None):
        os.startfile('ms-settings:privacy-microphone')

    def window_stack(self):
        rows=[]
        def collect(hwnd,_):
            try:
                if visible(hwnd):
                    box=rect(gui.GetWindowRect(hwnd))
                    if min(box[2:])>0:
                        layer=1 if gui.GetClassName(hwnd) in ('Shell_TrayWnd','Shell_SecondaryTrayWnd','Progman','WorkerW') else 0
                        rows.append((pid(hwnd),hwnd,layer,box))
            except pywintypes.error:pass # destroyed during enumeration
            return True
        gui.EnumWindows(collect,None)
        return tuple(rows)

    def apps(self):
        from .controls import app_name
        return list(dict.fromkeys((p,app_name(p)) for p,_,layer,_ in self.window_stack()
                                  if p!=self.own_pid and layer==0))

    def foreground(self):
        owner=pid(gui.GetForegroundWindow())
        from .controls import app_name
        return owner,app_name(owner) if owner else ''

    def front_window(self,owner):
        hwnd=gui.GetForegroundWindow()
        if not hwnd or pid(hwnd)!=owner or not visible(hwnd):
            raise RuntimeError('No visible target window')
        return hwnd,rect(gui.GetWindowRect(hwnd))

    def activate(self,owner):
        if self.foreground()[0]==owner:return
        hwnd=next((h for p,h,layer,_ in self.window_stack() if p==owner and layer==0),None)
        if not hwnd or not focus_window(hwnd):raise RuntimeError('Could not focus window.')

    def escape_down(self):
        return bool(user.GetAsyncKeyState(27)&0x8000)

    def capture(self,edge,stop,**options):
        owner,name=self.foreground()
        hwnd,box=self.front_window(owner)
        layout=monitors()
        display=display_for_rect(layout,box)
        if not display or owner==self.own_pid or stop.is_set():raise RuntimeError('No visible target window')
        if options.get('expected_window') not in (None,hwnd):raise RuntimeError('Target changed')
        left,top,w,h=box
        # PrintWindow reads the requested HWND only, never a covering app.
        from .snapshot import capture_window
        image=capture_window(hwnd,w,h)
        if stop.is_set() or self.front_window(owner)!=(hwnd,box):raise RuntimeError('Window changed')
        data,size=encoded(image,edge)
        return Frame(data,size,box,owner,name,hwnd,box,display,layout)

    def guard_input(self,frame,pos):
        if self.front_window(frame.target_pid)!=(frame.window_id,frame.window_bounds) or frame.layout!=monitors():
            raise RuntimeError('Focus changed.')
        if pos and (not contains(frame.window_bounds,pos) or at(pos)!=frame.window_id):
            raise RuntimeError('Another window covers the click.')

    def execute(self,a,frame,stop):
        if a.kind=='observe':return
        pos=action_position(a,frame.bounds) if a.x is not None else None
        def current():
            if stop.is_set():return False
            self.guard_input(frame,pos)
            return True
        if not current():return
        if a.kind=='type':
            if not self.editable(frame.target_pid):raise RuntimeError('No editable field')
            events.type_text(a.text,current)
        elif a.kind=='key':events.chord(a.key)
        elif pos:events.pointer(a,pos,current)

    def control_context(self,owner,pos):
        from .access import context
        return context(owner,pos)

    def editable(self,owner):
        from .access import field
        return field(owner)

    def clicked_field(self,owner,pos,valid,cancel):
        from .access import field
        for _ in range(6):
            if not valid():return None
            token=field(owner,pos)
            if token:return token
            if cancel.wait(.03):return None

    def field_value(self,token):
        from .access import value
        return value(token)
