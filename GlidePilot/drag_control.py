"""One serialized gesture. Only the driver owns the pressed-button lifetime."""
from dataclasses import dataclass
import math,re,time
from desktop import contains,window_box
import host
from display_map import pointer,stable

FIELDS={
    'source':{'type':'string','description':'Window reference from observe, e.g. @2, or Desktop.'},
    'destination':{'type':'string','description':'Drop window reference, e.g. @3, Desktop or Dock. May be the source window.'},
    **{k:{'type':'integer','minimum':0,'maximum':1000} for k in ('x','y','end_x','end_y')}
}
GESTURES={'button':{'type':'string','enum':['left','middle','right']},
          'modifier':{'type':'string','enum':['none','shift','ctrl','option','cmd']}}
SCHEMA=FIELDS if host.WINDOWS else {**FIELDS,**GESTURES}
DRAG_TOOL={'name':'mac_drag','type':'function','strict':True,
    'description':'Drag a visible item from (x,y) to (end_x,end_y) and release. Use 0–1000 coordinates across the entire image for both endpoints. Expose both targets first. Inspect the result after release.',
    'parameters':{'type':'object','properties':SCHEMA,'required':list(SCHEMA),'additionalProperties':False}}

@dataclass(frozen=True)
class Point:
    x:int
    y:int

def drag_args(data):
    if not isinstance(data,dict) or set(data) not in (set(FIELDS),set(SCHEMA)):raise ValueError
    for k,prop in GESTURES.items():
        if k in data and data[k] not in prop['enum']:raise ValueError
    for k in ('x','y','end_x','end_y'):
        if type(data[k]) is not int or not 0<=data[k]<=1000:raise ValueError
    for k in ('source','destination'):
        v=data[k]
        if not isinstance(v,str) or not re.fullmatch(r'@[1-9][0-9]{0,7}|Desktop|Dock',v):raise ValueError
    if data['source']=='Dock':raise ValueError
    return dict(data,kind='drag')

def route(first,last,start,end):
    """Cross the shared edge, never a blank gap on an offset or smaller screen."""
    if first[0]==last[0]:return [start,end]
    x,y,w,h=first[2]
    X,Y,W,H=last[2]
    def shared(a,b,c,d):
        lo,hi=max(a,c),min(b,d)
        if hi-lo<2:return None
        return (lo+hi)/2
    if x+w==X or X+W==x:
        mid=shared(y,y+h,Y,Y+H)
        if mid is not None:
            seam=max(x,X)
            return [start,(seam-1 if x<X else seam,mid),(seam if x<X else seam-1,mid),end]
    if y+h==Y or Y+H==y:
        mid=shared(x,x+w,X,X+W)
        if mid is not None:
            seam=max(y,Y)
            return [start,(mid,seam-1 if y<Y else seam),(mid,seam if y<Y else seam-1),end]
    return []

def trajectory(points):
    for a,b in zip(points,points[1:]):
        length=math.dist(a,b)
        if not length:continue
        steps=max(1,min(70,math.ceil(length/36)))
        # Move through the drag threshold near the source before accelerating.
        if a==points[0] and length>14:
            yield tuple(x+(y-x)*10/length for x,y in zip(a,b))
        for i in range(1,steps+1):
            yield tuple(x+(y-x)*i/steps for x,y in zip(a,b))

def send_drag(q,points,valid,ready,drop,button_name='left',modifier='none'):
    if button_name=='middle':
        button=q.kCGMouseButtonCenter
        down,drag,up_kind=q.kCGEventOtherMouseDown,q.kCGEventOtherMouseDragged,q.kCGEventOtherMouseUp
    elif button_name=='right':
        button=q.kCGMouseButtonRight
        down,drag,up_kind=q.kCGEventRightMouseDown,q.kCGEventRightMouseDragged,q.kCGEventRightMouseUp
    else:
        button=q.kCGMouseButtonLeft
        down,drag,up_kind=q.kCGEventLeftMouseDown,q.kCGEventLeftMouseDragged,q.kCGEventLeftMouseUp
    masks={'shift':q.kCGEventFlagMaskShift,'ctrl':q.kCGEventFlagMaskControl,
           'option':q.kCGEventFlagMaskAlternate,'cmd':q.kCGEventFlagMaskCommand,'none':0}
    def event(kind,pos):
        e=q.CGEventCreateMouseEvent(None,kind,pos,button)
        if e is None:raise RuntimeError('Unable to create input event.')
        q.CGEventSetIntegerValueField(e,q.kCGMouseEventClickState,1)
        q.CGEventSetFlags(e,masks[modifier])
        return e
    def post(e):q.CGEventPost(q.kCGHIDEventTap,e)
    if not valid():return 'Cancelled.'
    if q.CGEventSourceButtonState(q.kCGEventSourceStateCombinedSessionState,button):
        return 'Stopped. Mouse button already held.'
    post(event(q.kCGEventMouseMoved,points[0]))
    time.sleep(.05)
    if not ready() or not valid():return 'Focus changed before drag. No button pressed.'
    if q.CGEventSourceButtonState(q.kCGEventSourceStateCombinedSessionState,button):
        return 'Stopped. Mouse button already held.'
    escape=[q.CGEventCreateKeyboardEvent(None,53,down) for down in (True,False)]
    if None in escape:raise RuntimeError('Unable to prepare drag cancellation.')
    release=event(up_kind,points[0])
    completed=False
    if not valid():return 'Cancelled.'
    post(event(down,points[0]))
    try:
        time.sleep(.075)
        for i,pos in enumerate(trajectory(points)):
            if not valid():return 'Cancelled.'
            up=event(up_kind,pos)
            post(event(drag,pos))
            release=up
            time.sleep(.095 if i==0 else .011)
        time.sleep(.17)
        if not valid():return 'Cancelled.'
        if not drop() or not valid():return 'Covered or moved drop target. Drag cancelled. Check the screen.'
        completed=True
    finally:
        try:
            if not completed:
                for e in escape:post(e)
                time.sleep(.045)
        finally:
            post(release)
    time.sleep(.16)
    return 'Delivered drag and release. Verify the drop was accepted on screen.'

def endpoint(d,w,display,pos,during=False):
    """Check actual stacking at a point, independently of keyboard focus."""
    if isinstance(w,str):
        ax=d.ax
        err,hit=ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(),*pos,None)
        if err or hit is None:return False
        err,pid=ax.AXUIElementGetPid(hit,None)
        if err:return False
        app=d.running.runningApplicationWithProcessIdentifier_(pid)
        if not app:return False
        if w=='Dock':return app.bundleIdentifier()=='com.apple.dock'
        if app.bundleIdentifier()!='com.apple.finder':return False
        # A Finder window is not the desktop.
        return not any(win['kCGWindowLayer']==0 and win.get('kCGWindowAlpha',1)>0
                       and contains(window_box(win),pos) for win in d.windows())
    if not contains(w.box,pos):return False
    for win in d.windows():
        if win.get('kCGWindowAlpha',1)<=0 or not contains(window_box(win),pos):continue
        if (win['kCGWindowOwnerPID'],win['kCGWindowNumber'])==(w.pid,w.wid):return True
        # AppKit puts a floating, non-interactive drag image under the cursor.
        # Never skip another document window, panel or menu.
        if (during and win['kCGWindowLayer']==d.q.CGWindowLevelForKey(d.q.kCGDraggingWindowLevelKey)
                or d._dock_layer(win,display)):
            if d._hit_target(w.pid,pos):continue
        return False
    return False

def perform_drag(controls,args,cancel,deadline,patch,matches):
    s=controls.s
    d=s.driver
    try:drag_args({k:v for k,v in args.items() if k!='kind'})
    except ValueError:return 'Invalid drag. Use exact references and 0–1000 coordinates.'
    if not s.actions or getattr(d,'target_only',False) or not d.input_allowed():
        return 'No action authorized. Full Mac control is required for a drag.'
    layout=d.displays()
    def valid():
        return (not cancel.is_set() and not s.stop.is_set() and time.monotonic()<deadline
                and d.displays()==layout and stable(s.did,layout))
    if not valid():return 'Cancelled.'
    a=Point(args['x'],args['y'])
    b=Point(args['end_x'],args['end_y'])
    src,p=pointer(s.did,layout,a)
    dst,r=pointer(s.did,layout,b)
    if not src or not dst or math.dist(p,r)<5:return 'Position outside displays or drag too short.'
    points=route(src,dst,p,r)
    if not points:return 'Position requires a shared display edge.'
    index=controls.windows
    def get(k):
        value=args[k]
        return index.resolve(value,matches) if value.startswith('@') else value
    start,end=get('source'),get('destination')
    if not start or not end:return 'Position no longer identifies both windows. Observe again.'
    if not isinstance(start,str):
        if not contains(start.box,p):return 'Position outside source window.'
        if not valid():return 'Cancelled.'
        result=index.perform('focus_window',start.ref,matches,valid)
        if not result.startswith('Verified'):return result
    def active():
        return isinstance(start,str) or (d.foreground()[0]==start.pid and
                d.front_window(start.pid)==(start.wid,start.box))
    def still(w):
        return isinstance(w,str) or index.scan().get(w.ref)==w
    def drop():
        return still(end) and endpoint(d,end,dst,r,True)
    def ready():
        return (valid() and active() and still(start) and still(end)
                and endpoint(d,start,src,p) and endpoint(d,end,dst,r))
    if not ready():return 'Covered or changed drag endpoint. Expose both and observe again.'
    before=s.latest
    if before is None or time.monotonic()-before[0]>2:return 'No recent display frame.'
    after=s.screen.get()
    if not all(patch(before[1],after,point) for point in (a,b)):
        return 'The visible drag targets changed. Observe again.'
    s.log('drag.route',kind='drag',display_id=src[0],destination_id=dst[0])
    result=send_drag(d.q,points,lambda:valid() and active(),ready,drop,
                     args.get('button','left'),args.get('modifier','none'))
    s.log('drag.release',kind='drag',result='delivered' if result.startswith('Delivered') else 'cancelled')
    return result

def placement(display,box,center):
    """Fit a window without resizing it or placing its title outside the screen."""
    x,y,w,h=display[2]
    width,height=box[2:]
    if width>w or height>h:return None
    left=round(min(max(center[0]-width/2,x),x+w-width))
    top=round(min(max(center[1]-height/2,y+min(40,h-height)),y+h-height))
    return left,top

def move_window(index,ref,point,matches,valid):
    from window_index import native_window,pending_sheet
    s=index.source
    d=s.driver
    dst,center=pointer(s.did,d.displays(),point)
    if not dst:return 'Position is outside the displays.'
    w=index.resolve(ref,matches)
    if not w:return 'Position no longer identifies the window.'
    pos=placement(dst,w.box,center)
    if not pos:return 'Position cannot fit this window. Resize it before moving.'
    if not valid():return 'Cancelled.'
    if not d.input_allowed(w.pid):return 'No action authorized.'
    el=native_window(d,w)
    if el is None or pending_sheet(d.ax,el):return 'Focus changed. Cannot identify a movable window.'
    ax=d.ax
    value=ax.AXValueCreate(ax.kAXValueCGPointType,d.q.CGPointMake(*pos))
    if not value or index.scan().get(w.ref)!=w or not valid():return 'Cancelled.'
    s.log('input.sending',kind='move_window',display_id=w.display[0],destination_id=dst[0])
    if ax.AXUIElementSetAttributeValue(el,'AXPosition',value):
        return 'Stopped. The window rejected repositioning.'
    s.log('input.sent',kind='move_window')
    for _ in range(24):
        time.sleep(.05)
        if not valid():return 'Cancelled.'
        now=index.scan().get(w.ref)
        if (now and now.display==dst and math.dist(now.box[:2],pos)<5 and
                native_window(d,now)==el):
            return 'Verified window position on display '+str(dst[0])+'.'
    return 'Stopped. Position unverified. Observe again before continuing.'
