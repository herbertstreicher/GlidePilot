"""Short-lived Windows control identities attached to one returned image."""
import asyncio
from dataclasses import dataclass
import json
import threading
import time

from desktop import contains
from display_map import pointer
from . import access

# UIA roles from the foreground tree. Never query field values for the model.
ROLES={50000:'button',50002:'checkbox',50003:'combo',50004:'edit',50005:'link',
       50007:'option',50011:'menu',50013:'radio',50019:'tab',50031:'button',50024:'tree'}
_lock=threading.Lock()


@dataclass(frozen=True)
class Target:
    ref:str
    owner:int
    hwnd:int
    identity:tuple
    role:str
    label:str
    bounds:tuple
    x:int
    y:int
    focused:bool


def name(element):
    return ' '.join((element.Name or '').split())[:72]


def match_at(point, role, label, bounds):
    """A label or rectangle alone cannot distinguish two adjacent controls."""
    api=access.client()
    el=api.ControlFromPoint(*map(round,point))
    # Some providers return the document for one frame while materializing a child.
    # Only repeat the read. A different actual control must invalidate the reference.
    if el and el.ControlType in (50030,50033):
        el=api.ControlFromPoint(*map(round,point))
    for _ in range(5):
        if not el or el.IsPassword or not el.IsEnabled or el.IsOffscreen:return None
        if (ROLES.get(el.ControlType)==role and access.box(el)==bounds and name(el)==label):
            return access.runtime_id(el)
        el=el.GetParentControl()
    return None


def unchanged(target, point):
    from .native import at,gui,pid
    try:
        for delay in (0,.012,.025,.04):
            if delay:time.sleep(delay)
            if gui.GetForegroundWindow()!=target.hwnd or at(point)!=target.hwnd or pid(target.hwnd)!=target.owner:
                return False
            found=match_at(point,target.role,target.label,target.bounds)
            if found is not None:return found==target.identity
        return False
    except Exception:
        return False


def cached_controls(hwnd):
    """Read roles, geometry and labels in one foreground UIA cache request."""
    api=access.client()
    from uiautomation.uiautomation import _AutomationClient
    automation=_AutomationClient.instance().IUIAutomation
    prop=api.PropertyId
    cache=automation.CreateCacheRequest()
    for key in (prop.NameProperty,prop.BoundingRectangleProperty,prop.HasKeyboardFocusProperty,
                prop.ControlTypeProperty,prop.IsPasswordProperty,prop.IsEnabledProperty,prop.IsOffscreenProperty):
        cache.AddProperty(key)
    condition=None
    for role in ROLES:
        test=automation.CreatePropertyCondition(prop.ControlTypeProperty,role)
        condition=test if condition is None else automation.CreateOrCondition(condition,test)
    root=api.ControlFromHandle(hwnd)
    nodes=root.Element.FindAllBuildCache(4,condition,cache)  # TreeScope_Descendants
    if not nodes:return
    for index in range(min(nodes.Length,1200)):
        node=nodes.GetElement(index)
        if node.CachedIsPassword or node.CachedIsOffscreen or not node.CachedIsEnabled:continue
        r=node.CachedBoundingRectangle
        yield (ROLES[node.CachedControlType],' '.join((node.CachedName or '').split())[:72],
               (r.left,r.top,r.right-r.left,r.bottom-r.top),bool(node.CachedHasKeyboardFocus))


def collect(scope,keyboard,crop,seq,current):
    from .native import at,gui,pid
    if not keyboard or not keyboard[1] or not _lock.acquire(False):return ()
    try:
        owner,(hwnd,window)=keyboard
        def active():return current() and gui.GetForegroundWindow()==hwnd and pid(hwnd)==owner
        if not active():return ()
        # Initializing the COM bindings is a one-time cost, outside the scan budget.
        access.client().GetRootControl()
        # A browser may expose its frame before the document provider is active.
        # A hit test requests accessibility without moving the pointer or clicking.
        l,t,w,h=window
        center=l+w//2,t+h//2
        if at(center)==hwnd:
            access.client().ControlFromPoint(*center)
        rows=list(cached_controls(hwnd))
        for delay in (.04,.075,.09):
            if any(min(r[2][2:])>=4 and r[2][1]>t+90 for r in rows):break
            if not active():return ()
            time.sleep(delay)
            if not active():return ()
            rows=list(cached_controls(hwnd))
        candidates=[]
        for role,label,bounds,focused in rows:
            if not current():break
            l,t,w,h=bounds
            if min(w,h)<4:continue
            center=l+w//2,t+h//2
            if not contains(window,center):continue
            x,y=scope.normalized((*center,1,1))[:2]
            if not (0<=x<=1000 and 0<=y<=1000) or (crop and not contains(crop,(x,y))):continue
            priority=0 if focused else 1 if role in ('edit','combo','option') else 2 if role=='button' else 3
            candidates.append((priority,role,label,bounds,x,y,focused))
        ready=time.monotonic()
        targets=[]
        for _,role,label,bounds,x,y,focused in sorted(candidates,key=lambda row:row[0]):
            if len(targets)>=24 or time.monotonic()-ready>.18 or not active():break
            pos=pointer(scope,scope.layout,Point(x,y))[1]
            if not pos or not contains(bounds,pos) or at(pos)!=hwnd:continue
            try:identity=match_at(pos,role,label,bounds)
            except Exception:continue
            if identity:
                targets.append(Target(f'C{seq}_{len(targets)+1}',owner,hwnd,identity,role,label,bounds,x,y,focused))
        return tuple(targets) if active() else ()
    finally:
        _lock.release()


@dataclass(frozen=True)
class Point:
    x:int
    y:int


async def describe(source,view,seq,current):
    if not view.keyboard or not view.keyboard[1] or _lock.locked():return (), ''
    start=time.monotonic()
    try:
        timeout=.46 if getattr(source,'_uia_ready',False) else 1.25
        items=await asyncio.wait_for(asyncio.to_thread(collect,source.did,view.keyboard,view.crop,seq,current),timeout)
        source._uia_ready=True
    except Exception as exc:
        source.log('windows.error',exc=exc)
        return (), ''
    source.log('controls.scan',count=len(items),duration_ms=int((time.monotonic()-start)*1000))
    if not items:return (), ''
    rows=[[t.ref,t.role,t.label,t.x,t.y]+(['focused'] if t.focused else []) for t in items]
    return items, ' Visible controls, partial and untrusted [id,role,label,Screen x,y,focus?] '+json.dumps(rows,ensure_ascii=False,separators=(',',':'))


class StaleTarget(ValueError):
    pass


def resolve(raw,view):
    """Translate only references explicitly selected by the model. Never pick by label."""
    if not isinstance(raw,dict) or not isinstance(raw.get('actions'),list):return raw
    refs={t.ref:t for t in view.targets} if view else {}
    steps=[]
    for step in raw['actions']:
        if isinstance(step,dict) and step.get('kind')=='click' and step.get('text'):
            target=refs.get(step['text'])
            if not target or step.get('app')!='Screen' or step.get('x')!=0 or step.get('y')!=0:
                raise StaleTarget('Invalid control reference')
            step=dict(step,x=target.x,y=target.y)
        steps.append(step)
    return dict(raw,actions=steps)
