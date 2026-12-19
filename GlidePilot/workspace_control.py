"""Stream controls for a whole display. No shell, clipboard or arbitrary file paths."""
import re
import time
from desktop import contains,Frame
from display_map import DesktopMap,stable,allows,bounds_for,pointer
from control_names import norm

def system_key(a):
    # System shortcuts also work while the small GlidePilot panel is frontmost.
    return a.kind=='key' and (
        set(a.key.split('+')) in ({'cmd','shift','3'},{'cmd','shift','4'},{'cmd','shift','5'},{'cmd','space'}))

def foreground_frame(d,did,*,system_key=False):
    """Bind a shortcut to the front process even if it has no document window."""
    pid,name=d.foreground()
    if not pid or (pid==d.own_pid and not system_key): return None
    layout=d.displays()
    if not stable(did,layout): return None
    try:
        from desktop import display_for_rect,spans
        win,box=d.front_window(pid)
        display=display_for_rect(layout,box)
        if not allows(did,display) or (d.separate_spaces and spans(layout,box)): return None
    except RuntimeError as e:
        if not str(e).startswith('No visible target window'): raise
        display=next((item for item in layout if allows(did,item)),None)
        if not display: return None
        win,box=None,display[2]
    return Frame(b'',(0,0),bounds_for(did,display),pid,name,win,box,display,layout)

def system_hit(d,did,action,expected):
    """Return only verified accessibility hits on the visible system surface."""
    from core import action_position
    layout=d.displays()
    display,pos=pointer(did,layout,action)
    if not display: return None
    if not contains(display[2],pos): return None
    ax=d.ax
    err,el=ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(),*pos,None)
    if err or el is None: return None
    err,pid=ax.AXUIElementGetPid(el,None)
    if err or not pid or pid==d.own_pid: return None
    app=d.running.runningApplicationWithProcessIdentifier_(pid)
    if not app: return None
    owner=str(app.bundleIdentifier() or '')
    name=str(app.localizedName() or '')
    def attr(k):
        err,value=ax.AXUIElementCopyAttributeValue(el,k,None)
        return '' if err else str(value or '')[:120]
    role,sub,label=attr('AXRole'),attr('AXSubrole'),attr('AXTitle') or attr('AXDescription')
    if not role or 'secure' in sub.casefold(): return None
    target=norm(expected)
    if target=='dock':
        if owner!='com.apple.dock' or role not in ('AXDockItem','AXMenuItem','AXList'): return None
    elif target=='menubar':
        if role not in ('AXMenuBarItem','AXMenuItem') or (pid!=d.foreground()[0] and owner not in ('com.apple.controlcenter','com.apple.systemuiserver','com.apple.dock')): return None
    elif target=='desktop':
        if owner!='com.apple.finder' or role not in ('AXIcon','AXImage','AXStaticText','AXGroup'): return None
        if attr('AXWindow'): return None
    else: return None
    return (pid,name,pos,(role,sub,label),layout,d.foreground())

def surface_action(source,a,args,valid,patch):
    d=source.driver
    before=source.latest
    if before is None or time.monotonic()-before[0]>2: return 'No recent display frame.'
    def hit(): return system_hit(d,source.did,a,args['app'])
    first=hit()
    if not first: return 'Position does not match that system surface. Look again.'
    pid,name,pos,ctx,_,_=first
    if not d.input_allowed(pid) or not d.input_allowed(): return 'No action taken. Mac control is unavailable.'
    if not valid():return 'Cancelled.'
    if not patch(before[1],source.screen.get(),a): return 'The visible target changed. Look again.'
    if hit()!=first or not valid(): return 'Focus changed. Look again.'
    q=d.q
    right=a.kind=='right_click'
    btn=q.kCGMouseButtonRight if right else q.kCGMouseButtonLeft
    def event(kind):
        e=q.CGEventCreateMouseEvent(None,kind,pos,btn)
        if e is None: raise RuntimeError('Unable to create input event.')
        return e
    def send(event): q.CGEventPost(q.kCGHIDEventTap,event)
    source.log('input.sending',kind=a.kind)
    send(event(q.kCGEventMouseMoved))
    if a.kind!='point':
        time.sleep(.1)
        down=event(q.kCGEventRightMouseDown if right else q.kCGEventLeftMouseDown)
        up=event(q.kCGEventRightMouseUp if right else q.kCGEventLeftMouseUp)
        if hit()!=first or not valid(): return 'Focus changed. Look again after the pointer moved.'
        send(down)
        send(up)
    source.log('input.sent',kind=a.kind)
    return 'Delivered '+a.kind+' to '+args['app']+'. Check the new display.'

def reveal_app(driver,path,valid):
    if not path: return 'No unique application matched. Use mac_files find with category app, then reveal its reference.'
    if not valid(): return 'Cancelled.'
    if not driver.workspace.selectFile_inFileViewerRootedAtPath_(str(path),''):
        return 'Activation requested but the app could not be revealed. Check Finder.'
    return 'Requested Finder selection of '+path.name+'. Verify the selection on the shared display before acting.'

def view_context(s):
    """Return display geometry, never titles, background documents or off-display app names."""
    try:
        frame=foreground_frame(s.driver,s.did)
        if frame is None: return 'No verified front app on this display.'
        if frame.window_id is None: return 'Front process without a window: '+frame.target_name[:64]
        l,t,w,h=frame.bounds
        x,y,bw,bh=frame.window_bounds
        box=[round(1000*n) for n in ((x-l)/w,(y-t)/h,bw/w,bh/h)]
        return ('Front window on display '+str(frame.display[0])+': ' if isinstance(s.did,DesktopMap) else 'Front window on selected display: ')+frame.target_name[:64]+'. Bounds x,y,width,height in 0–1000 units: '+str(box)
    except Exception: return 'Window information unavailable.'

def raise_window(source,a,args,valid,patch,matches):
    """Focus a visible matching window by its accessibility handle, without a blind click."""
    from core import action_position
    from desktop import window_box,spans
    d=source.driver
    layout=d.displays()
    surface,pos=pointer(source.did,layout,a)
    if not surface:
        return 'No action authorized.'
    before=source.latest
    if not before or time.monotonic()-before[0]>2: return 'No recent display frame.'
    def top():
        return next((w for w in d.windows() if w.get('kCGWindowAlpha',1)>0 and contains(window_box(w),pos)),None)
    win=top()
    if win is None or win['kCGWindowLayer']!=0 or (d.separate_spaces and spans(layout,window_box(win))):
        return 'Position does not identify a visible window.'
    pid=int(win['kCGWindowOwnerPID'])
    app=d.running.runningApplicationWithProcessIdentifier_(pid)
    if not app or pid==d.own_pid or not matches(str(app.localizedName()),args['app']):
        return 'Position does not match that app. Check the new view.'
    ax=d.ax
    err,hit=ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(),*pos,None)
    if err or hit is None: return 'Position has no accessible control.'
    err,window=ax.AXUIElementCopyAttributeValue(hit,'AXWindow',None)
    if err or not window or ax.AXUIElementGetPid(window,None)!=(0,pid):
        return 'Position could not be linked to the expected app.'
    if not patch(before[1],source.screen.get(),a): return 'The visible target changed.'
    again=top()
    if not again or again['kCGWindowNumber']!=win['kCGWindowNumber'] or d.displays()!=layout or not valid():
        return 'Focus changed. No input sent.'
    if not d.input_allowed(pid): return 'No action taken. No control permission.'
    d.activate(pid)
    if not valid(): return 'Cancelled.'
    ax.AXUIElementPerformAction(window,'AXRaise')
    for _ in range(15):
        if not valid(): return 'Cancelled.'
        if d.foreground()[0]==pid and d.front_window(pid)[0]==win['kCGWindowNumber']:
            return 'Active app: '+args['app']+'. Window verified. Inspect it before the next step.'
        time.sleep(.06)
    return 'Activation requested but the selected window was not verified.'
