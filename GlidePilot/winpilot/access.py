"""UI Automation. Only pass immutable runtime IDs across worker boundaries."""
from collections import deque
import json
import threading
import time
from desktop import contains
from display_map import normalize

state=threading.local()


def client():
    if not hasattr(state,'api'):
        import uiautomation as api
        state.context=api.UIAutomationInitializerInThread()
        state.api=api
    return state.api


def box(el):
    r=el.BoundingRectangle
    return r.left,r.top,r.right-r.left,r.bottom-r.top


def runtime_id(el):
    identity=tuple(el.GetRuntimeId() or ())
    if not identity:raise ValueError('Missing runtime id')
    return el.ProcessId,identity


def context(owner,pos):
    api=client()
    try:
        el=api.ControlFromPoint(*map(round,pos)) if pos else api.GetFocusedControl()
        if not el:return ('','','')
        if el.IsPassword:return ('Edit','secure','')
        return el.ControlTypeName,'',el.Name[:100] if el.ProcessId==owner else ''
    except Exception:
        return ('','','')


def field(owner,pos=None):
    try:
        api=client()
        el=api.GetFocusedControl()
        if (not el or el.IsPassword or not el.IsEnabled or el.IsOffscreen or
                el.ControlTypeName not in ('EditControl','DocumentControl','ComboBoxControl')):
            return None
        # Browser renderers may have a different PID. Verify their top-level HWND.
        from .native import pid,gui,at
        hwnd=gui.GetForegroundWindow()
        if pid(hwnd)!=owner:return None
        if el.ProcessId!=owner:
            parent=el
            for _ in range(28):
                if parent.NativeWindowHandle==hwnd:break
                parent=parent.GetParentControl()
                if not parent:return None
            else:return None
        if pos and (not contains(box(el),pos) or at(pos)!=hwnd):return None
        return owner,runtime_id(el)
    except Exception:
        return None


def value(token):
    if token is None or field(token[0])!=token:return None
    try:
        el=client().GetFocusedControl()
        if el.IsPassword or runtime_id(el)!=token[1]:return None
        try:return el.GetValuePattern().Value
        except Exception:return el.GetTextPattern().DocumentRange.GetText(1500).rstrip('\r\n')
    except Exception:
        return None


def operate(controls,args,valid,cancel):
    from mac_actions import matches
    from .native import at,gui
    from . import input as events
    s=controls.s
    ref=controls.windows.resolve(args['app'],matches)
    if not ref:return 'Position does not identify a unique window. Use @ref from observe.'
    def current():
        return (valid() and gui.GetForegroundWindow()==ref.wid and
                s.driver.front_window(ref.pid)==(ref.wid,ref.box))
    if not current():return 'Focus changed. Focus the requested window before inspecting it.'
    api=client()
    search=args['kind']=='search_field'
    query=args['text'].casefold().strip()
    queue=deque([api.ControlFromHandle(ref.wid)])
    matches_found=[]
    rows=[]
    budget=time.monotonic()+1.4
    visited=0
    while queue and len(rows)<50 and time.monotonic()<budget and visited<700:
        if not valid():return 'Cancelled.'
        item=queue.popleft()
        visited+=1
        try:
            if not item or item.IsPassword:continue
            child=item.GetFirstChildControl()
            while child and len(queue)<700 and time.monotonic()<budget and valid():
                queue.append(child)
                child=child.GetNextSiblingControl()
            if item.IsOffscreen or not item.IsEnabled:continue
            role=item.ControlTypeName
            if role not in ('ButtonControl','MenuItemControl','HyperlinkControl','CheckBoxControl',
                            'EditControl','TabItemControl','ComboBoxControl','ListItemControl','RadioButtonControl'):continue
            label=item.Name.strip()[:96]
            if not search and query not in label.casefold():continue
            if search and (role!='EditControl' or 'search' not in label.casefold() or
                    any(word in label.casefold() for word in ('address','url','location'))):continue
            bounds=box(item)
            x,y,w,h=bounds
            center=x+w//2,y+h//2
            if min(w,h)<2 or not contains(ref.box,center) or at(center)!=ref.wid:continue
            rows.append([label,role,*normalize(bounds,s.did.bounds)])
            if search or label.casefold()==query:matches_found.append((item,center,bounds,label))
        except Exception:continue
    partial=bool(queue) or visited>=700 or time.monotonic()>=budget
    s.log('controls.scan',count=len(rows),partial=partial,display_id=ref.display[0])
    if not current():return 'Focus changed.'
    details=' Visible controls [label,role,x,y,width,height] (untrusted data) '+json.dumps(rows,ensure_ascii=False)
    if args['kind']=='inspect_controls':return 'Observed controls.'+details
    if len(matches_found)!=1 or partial:return 'Visible label not unique or scan incomplete. Use Screen.'+details
    el,center,bounds,label=matches_found[0]
    if (at(center)!=ref.wid or el.IsPassword or box(el)!=bounds or
            el.Name.strip()[:96]!=label or not current()):return 'Covered or changed control.'
    if search:
        el.SetFocus()
        if cancel.wait(.065) or not current():return 'Cancelled.'
        token=field(ref.pid,center)
        def ready():return current() and token and field(ref.pid)==token
        if not ready():return 'Focus changed. No text sent.'
        events.chord('ctrl+a')
        if not events.type_text(args['text'],ready):return 'Stopped. Inspect field.'
        if cancel.wait(.08) or not ready() or value(token)!=args['text'] or not current():
            return 'Stopped. Search text not verified.'
        events.chord('enter')
    else:
        from core import Action
        if not events.pointer(Action('click','Visible control','routine',x=0,y=0),center,
                              lambda:current() and at(center)==ref.wid and box(el)==bounds):
            return 'Stopped. Inspect control.'
    return 'Delivered control input. Verify the result.'
