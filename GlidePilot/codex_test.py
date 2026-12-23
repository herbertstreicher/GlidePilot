"""User-initiated Mac composer check. No API, screen capture, microphone or send."""
import time
from types import SimpleNamespace

import chat_editor
from chat_route import Chat, native_title
from display_map import DesktopMap, stable
from visual_loop import focus, hit, stack
from window_index import WindowIndex, attribute

MENU='Test Codex typing…'
TEXT='GlidePilot test'


def check(driver,point,cancel,log,deadline):
    """Use the same thread check, binding, writer and read-back as Live."""
    d=driver
    keyboard=focus(d)
    if not keyboard or not keyboard[1]:return 'No active Codex window.'
    pid,(wid,box)=keyboard
    if not chat_editor.codex(d,pid):return 'The active app is not Codex.'
    if not d.input_allowed() or not d.input_allowed(pid):return 'Check full Mac control permission.'
    scope=DesktopMap(d.displays())
    source=SimpleNamespace(driver=d,did=scope,log=log,visual=True,generation=1,input_turn=1,
                           approve=None,view=SimpleNamespace(generation=1,keyboard=keyboard))
    index=WindowIndex(source)
    index.scan()
    w=index.active.get((pid,wid))
    if not w or w.box!=box:return 'Unable to verify the active Codex window.'
    def valid():
        return (not cancel.is_set() and time.monotonic()<deadline and stable(scope,d.displays())
                and focus(d)==keyboard and hit(stack(d),point,w.display,d)==(pid,wid,0,box))
    if not valid():return 'Keep the message box visible and uncovered.'
    ax=d.ax
    win=attribute(ax,ax.AXUIElementCreateApplication(pid),'AXFocusedWindow')
    name=native_title(d,pid,wid) or attribute(ax,win,'AXTitle')
    if not name:return 'No conversation title available.'
    controls=SimpleNamespace(s=source,windows=index)
    chat=Chat()
    result=chat.run(controls,dict(kind='chat_check',app=w.ref,text=name,x=0,y=0),
                    cancel,valid,local_point=point)
    if not result.startswith('Verified thread and composer.'):
        if result.endswith(chat_editor.REASONS['unlabeled_editor']):return 'Cannot verify this input as the Codex message box.'
        return result
    field=chat.bound.field
    existing,_=chat_editor.read_editor(ax,field)
    if existing is None:return 'Cannot verify that the message box is empty.'
    if (existing and not chat_editor.ambiguous_hint(ax,field,existing)) or attribute(ax,field,'AXSelectedText') not in (None,''):
        return 'The editor reports text. Use an empty message box.'
    result=chat.run(controls,dict(kind='chat_draft',app=w.ref,text=TEXT),cancel,valid)
    if chat.bound.verified:return 'Verified test draft in Codex. Nothing sent.'
    if chat.bound.draft:return 'Check the draft in Codex. Input unverified. Nothing sent.'
    return result


def wait_for_click(driver,cancel,log,timeout=20):
    """Require a new physical click with the pointer left in the focused box."""
    q=driver.q
    start=time.monotonic()
    deadline=start+timeout
    def age(kind):
        return q.CGEventSourceSecondsSinceLastEventType(q.kCGEventSourceStateHIDSystemState,kind)
    while time.monotonic()<deadline and not cancel.wait(.075):
        up=age(q.kCGEventLeftMouseUp)
        if not .12<=up<min(.7,time.monotonic()-start):continue
        if age(q.kCGEventLeftMouseDown)<up or age(q.kCGEventKeyDown)<up:continue
        pid=driver.foreground()[0]
        if not pid or pid==driver.own_pid or not chat_editor.codex(driver,pid):continue
        pos=q.CGEventGetLocation(q.CGEventCreate(None))
        # The click has its own deadline. Give the short read-back time to
        # finish even when the user clicks near the end of the countdown.
        return check(driver,(pos.x,pos.y),cancel,log,time.monotonic()+6)
    return 'Typing test cancelled.' if cancel.is_set() else 'Timed out waiting for a click in Codex.'
