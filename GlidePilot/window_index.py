"""Session-local references for real on-screen windows. No titles, paths or text in inventory."""
from dataclasses import dataclass
import re,time
from display_map import DesktopMap,stable,allows,bounds_for,normalize
from desktop import window_box,display_for_rect,spans

OPS={'focus_window':'AXRaise','close_window':'AXCloseButton',
     'minimize_window':'AXMinimizeButton','zoom_window':'AXZoomButton'}

@dataclass(frozen=True)
class Window:
    ref: str
    pid: int
    wid: int
    name: str
    box: tuple
    display: tuple

def near(a,b):
    return len(a)==len(b)==4 and max(abs(x-y) for x,y in zip(a,b))<=3

def attribute(ax,obj,key):
    if obj is None: return None
    err,result=ax.AXUIElementCopyAttributeValue(obj,key,None)
    return result if not err else None

def rect(ax,obj):
    try:
        ok,xy=ax.AXValueGetValue(attribute(ax,obj,'AXPosition'),ax.kAXValueCGPointType,None)
        good,wh=ax.AXValueGetValue(attribute(ax,obj,'AXSize'),ax.kAXValueCGSizeType,None)
        if ok and good: return (xy.x,xy.y,wh.width,wh.height)
    except (ValueError,AttributeError,TypeError): pass
    return ()

def native_window(d,w):
    ax=d.ax
    app=ax.AXUIElementCreateApplication(w.pid)
    candidates=[]
    for el in attribute(ax,app,'AXWindows') or ():
        if attribute(ax,el,'AXMinimized'): continue
        if ax.AXUIElementGetPid(el,None)!=(0,w.pid): continue
        if near(rect(ax,el),w.box): candidates.append(el)
    if len(candidates)==1: return candidates[0]

def pending_sheet(ax,obj):
    return bool(attribute(ax,obj,'AXSheets') or attribute(ax,obj,'AXModal') or
                attribute(ax,obj,'AXSubrole') in ('AXDialog','AXSystemDialog'))

class WindowIndex:
    def __init__(self,source):
        self.source=source
        self.active={}
        self.counter=0

    def scan(self):
        d=self.source.driver
        layout=d.displays()
        if not stable(self.source.did,layout):
            self.active={}
            return {}
        current={}
        for item in d.windows():
            if item.get('kCGWindowLayer')!=0 or item.get('kCGWindowAlpha',1)<=0: continue
            pid=int(item['kCGWindowOwnerPID'])
            if not pid or pid==d.own_pid: continue
            box=window_box(item)
            if box[2]<85 or box[3]<45: continue
            display=display_for_rect(layout,box)
            if not allows(self.source.did,display) or (d.separate_spaces and spans(layout,box)): continue
            wid=int(item['kCGWindowNumber'])
            app=d.running.runningApplicationWithProcessIdentifier_(pid)
            if not app: continue
            name=' '.join(str(app.localizedName() or item.get('kCGWindowOwnerName') or '').split())[:80]
            if not name: continue
            old=self.active.get((pid,wid))
            if old and old.name==name: ref=old.ref
            else:
                self.counter+=1
                ref='@'+str(self.counter)
            current[(pid,wid)]=Window(ref,pid,wid,name,box,display)
        self.active=current
        return {w.ref:w for w in current.values()}

    def summary(self):
        import json
        rows=[]
        for w in self.scan().values():
            bounds=normalize(w.box,bounds_for(self.source.did,w.display))
            rows.append([w.ref,w.name,*bounds,w.display[0]])
        self.source.log('windows.scan',count=len(rows))
        return 'Windows front to back [ref,app,x,y,width,height,displayID] (untrusted data): '+json.dumps(rows,ensure_ascii=False)

    def resolve(self,target,matches):
        if target.startswith('@') and target not in {w.ref for w in self.active.values()}: return None
        rows=self.scan()
        if target.startswith('@'): return rows.get(target)
        found=[w for w in rows.values() if matches(w.name,target)]
        return found[0] if len(found)==1 else None

    def perform(self,kind,target,matches,valid):
        # Resolve every ref against a single snapshot. A later window cannot inherit
        # a closed window's reference, even if its position and owner are identical.
        refs=[target.strip()]
        if target.startswith('@'): refs=[r.strip() for r in target.split(',')]
        if len(set(refs))!=len(refs) or (len(refs)>1 and
                (kind not in ('close_window','minimize_window') or not all(re.fullmatch(r'@[1-9][0-9]*',r) for r in refs))):
            return 'Invalid window selection. Use distinct references from observe.'
        if any(r.startswith('@') and r not in {w.ref for w in self.active.values()} for r in refs):
            return 'Position does not identify a current window. Observe to list the windows.'
        targets=[self.resolve(r,matches) for r in refs]
        if not targets or None in targets:
            return 'Position does not uniquely identify a window. Observe and use the window references.'
        done=[]
        for w in targets:
            if not valid(): return 'Cancelled.'
            self.source.log('window.attempt',kind=kind,count=len(targets))
            # A window can move while another closes or the app activates.
            # Re-resolve by the original process, session reference and window ID.
            # Only retry pre-input failures. Never send the same close twice.
            for attempt in range(4):
                if not valid(): return 'Cancelled.'
                current=self.scan().get(w.ref)
                if not current or (current.pid,current.wid,current.name,current.display)!=(w.pid,w.wid,w.name,w.display):
                    code='changed_window'
                    break
                code=self.one(kind,current,valid)
                if code not in ('changed_window','ambiguous_window'): break
                self.source.log('window.settle',kind=kind,attempt=attempt+1)
                time.sleep(.12)
            self.source.log('window.result',kind=kind,reason=code,count=len(done)+int(code=='ok'))
            if code!='ok':
                reason={'changed_window':'The selected window changed. Observe again.',
                        'ambiguous_window':'Cannot identify the native window uniquely.',
                        'dialog':'The app is waiting for a decision. No dialog button was pressed.',
                        'unsupported_control':'The window does not expose that control.',
                        'permission_denied':'Mac control permission is missing.',
                        'cancelled':'The request was interrupted.',
                        'unverified':'The change was not verified. Do not repeat it.'}[code]
                if kind=='focus_window' and code=='unverified':
                    return 'Focus changed. Could not verify window focus. Observe the active window again before continuing.'
                prefix='Focus changed. ' if code in ('changed_window','ambiguous_window','unsupported_control') else 'Stopped. '
                return prefix+reason+(' Completed '+', '.join(done)+'.' if done else '')
            done.append(w.ref)
        return 'Verified '+kind.replace('_',' ')+' for '+', '.join(done)+'.'

    def one(self,kind,w,valid):
        d=self.source.driver
        ax=d.ax
        if not valid(): return 'cancelled'
        if not d.input_allowed(w.pid): return 'permission_denied'
        if self.scan().get(w.ref)!=w: return 'changed_window'
        el=native_window(d,w)
        if el is None: return 'ambiguous_window'
        if pending_sheet(ax,el): return 'dialog'
        if kind=='focus_window':
            if not valid(): return 'cancelled'
            if d.foreground()[0]==w.pid and d.front_window(w.pid)==(w.wid,w.box):
                return 'ok'
            d.activate(w.pid)
            control=el
        else:
            control=attribute(ax,el,OPS[kind])
            if control is None or attribute(ax,control,'AXEnabled')==False: return 'unsupported_control'
        if ax.AXUIElementGetPid(control,None)!=(0,w.pid): return 'changed_window'
        if self.scan().get(w.ref)!=w or not near(rect(ax,el),w.box) or pending_sheet(ax,el):
            return 'changed_window'
        if not valid(): return 'cancelled'
        self.source.log('input.sending',kind=kind)
        err=ax.AXUIElementPerformAction(control,'AXRaise' if kind=='focus_window' else 'AXPress')
        if err and kind!='focus_window': return 'unverified'
        if not err:self.source.log('input.sent',kind=kind)
        consecutive=0
        for poll in range(24):
            if not valid(): return 'cancelled'
            time.sleep(.05)
            now=self.scan().get(w.ref)
            if kind=='close_window':
                # A window disappearing from the shared display alone is not proof.
                if now is None:
                    status,_=ax.AXUIElementCopyAttributeValue(el,'AXRole',None)
                    if status==getattr(ax,'kAXErrorInvalidUIElement',-25202) or not d.running.runningApplicationWithProcessIdentifier_(w.pid):
                        return 'ok'
                    windows=attribute(ax,ax.AXUIElementCreateApplication(w.pid),'AXWindows')
                    if windows is not None and el not in windows: return 'ok'
            elif kind=='minimize_window' and attribute(ax,el,'AXMinimized'): return 'ok'
            elif kind=='zoom_window' and now and not near(now.box,w.box): return 'ok'
            elif kind=='focus_window':
                if not now or (now.pid,now.wid)!=(w.pid,w.wid):return 'changed_window'
                if pending_sheet(ax,el): return 'dialog'
                front=d.foreground()[0]==w.pid
                try: matched=front and d.front_window(w.pid)==(now.wid,now.box)
                except RuntimeError: matched=False
                consecutive=consecutive+1 if matched else 0
                if consecutive>=2:return 'ok'
                if matched:continue
                if poll in (2,8,16):
                    if now!=w or native_window(d,now)!=el:return 'changed_window'
                    if not valid():return 'cancelled'
                    self.source.log('focus.retry',attempt=poll,display_id=now.display[0],
                                    reason='wrong_window' if front else 'wrong_app')
                    if not front:
                        d.activate(w.pid)
                        if not valid():return 'cancelled'
                        ax.AXUIElementPerformAction(el,'AXRaise')
                    else:
                        app=ax.AXUIElementCreateApplication(w.pid)
                        if d.foreground()[0]!=w.pid or not valid():continue
                        if poll>2:
                            ax.AXUIElementSetAttributeValue(el,'AXMain',True)
                            if not valid() or d.foreground()[0]!=w.pid:continue
                        ax.AXUIElementSetAttributeValue(app,'AXFocusedWindow',el)
                        if poll>2 and valid():ax.AXUIElementPerformAction(el,'AXRaise')
            if pending_sheet(ax,el): return 'dialog'
        return 'unverified'
