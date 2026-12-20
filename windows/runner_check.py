"""Exercise native capture and input only on a disposable GitHub-hosted Windows desktop."""
from pathlib import Path
import os, sys, threading, time, subprocess
if os.getenv('RUNNER_ENVIRONMENT')!='github-hosted' or os.getenv('GITHUB_ACTIONS')!='true':
    raise SystemExit('Requires a disposable hosted runner.')
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root if (root/'app.py').exists() else root.parent/'GlidePilot'))
from winpilot.native import initialize,WindowsDesktop,gui,pid,focus_window
initialize()
from winpilot import input as events, access
from live_desktop import DesktopSource
from display_map import DesktopMap
from action_sequence import parse
from visual_loop import snapshot
from mac_actions import matches
import win32con as wc
import win32api

if '--child' in sys.argv:
    h=gui.CreateWindowEx(0,'Edit','',wc.WS_OVERLAPPEDWINDOW|wc.WS_VISIBLE|wc.ES_MULTILINE,
                         55,55,560,350,0,0,win32api.GetModuleHandle(None),None)
    gui.ShowWindow(h,wc.SW_SHOW)
    gui.SetFocus(h)
    print(h,flush=True)
    gui.PumpMessages()
    raise SystemExit

with subprocess.Popen([sys.executable,'-I',__file__,'--child'],stdout=subprocess.PIPE,text=True) as child:
    try:
        h=int(child.stdout.readline())
        assert pid(h)==child.pid
        d=WindowsDesktop()
        did=DesktopMap(d.displays())
        s=DesktopSource(d,did,None,True,lambda *_:None,threading.Event())
        s.screen=d.create_capture(did)
        s.visual=True
        assert focus_window(h)
        time.sleep(.2)
        # A panel behind the editor must be masked only where it is visible.
        panel=gui.CreateWindowEx(wc.WS_EX_NOACTIVATE,'Static','Panel',wc.WS_POPUP,
                                 120,100,600,220,0,0,win32api.GetModuleHandle(None),None)
        try:
            gui.SetWindowPos(panel,h,120,100,600,220,wc.SWP_NOACTIVATE|wc.SWP_SHOWWINDOW)
            time.sleep(.12)
            raw=s.screen.grab()
            left,top=did.bounds[:2]
            mask=(16,23,34)
            assert raw.getpixel((210-left,180-top))!=mask,'Foreground control was masked'
            assert raw.getpixel((680-left,180-top))==mask,'Exposed panel was not masked'
            print('Verified visible editor and masked panel in the same capture')
        finally:
            gui.DestroyWindow(panel)
        time.sleep(.12)
        s.view=snapshot(s,{'kind':'observe'},0)
        assert s.view.pixels.size==did.size
        target=next(w for w in s.controls.windows.scan().values() if w.wid==h)
        assert s.controls.windows.resolve(target.ref,matches)==target
        assert s.screen.get_detail((0,0,200,200))[1].width
        print('Captured a display and a detail image in memory, identified the fixture window')
        assert gui.GetForegroundWindow()==h
        x,y,_,_=did.normalized((210,180,1,1))
        def step(kind,text='',x=0,y=0):
            return dict(kind=kind,app='Screen' if kind=='click' else 'Frontmost',text=text,x=x,y=y,delta=0)
        plan=parse(dict(actions=[step('click',x=x,y=y),step('type','Blue Kite'),step('key','enter')]))
        result=s.controls.run(plan,threading.Event(),time.monotonic()+10)
        print(result)
        assert result.startswith('Delivered')
        # GetWindowText only returns captions for foreign processes. Read this
        # disposable fixture with the same UIA value check used before Enter.
        token=access.field(child.pid)
        assert token
        text=access.value(token)
        assert text and text.strip()=='Blue Kite' and text.endswith(('\r','\n')),repr(text)
        print('Verified pointer, text and Enter on a disposable edit control')
        fixture=threading.Event()
        cancel_at=time.monotonic()+12
        inspect=s.controls.run(dict(step('inspect_controls'),app=target.ref),fixture,cancel_at)
        assert inspect.startswith('Observed'),inspect
        move=dict(step('move_window',x=500,y=500),app=target.ref)
        assert s.controls.run(move,fixture,cancel_at).startswith('Verified')
        assert s.controls.run(dict(step('minimize_window'),app=target.ref),fixture,cancel_at).startswith('Verified')
        print('Verified window move and minimize')
    finally:
        child.terminate()


# Use a throwaway credential name only on this disposable Windows VM.
import uuid
from winpilot import settings
settings.TARGET='GlidePilotTest/'+str(uuid.uuid4())
try:
    assert not settings.read_key()
    settings.write_key('test-value')
    assert settings.read_key()=='test-value'
finally:
    settings.write_key('')
assert not settings.read_key()
print('Verified save, read and removal of a synthetic Windows credential')
