"""Native macOS observation and bounded input; no shell string execution."""
from __future__ import annotations
from dataclasses import dataclass
import io, os, platform, subprocess, tempfile, threading, time
from PIL import Image, ImageChops, ImageDraw, ImageStat
from core import Action, action_position
from providers import Cancelled

@dataclass(frozen=True)
class Frame:
    jpeg: bytes
    size: tuple[int,int]
    bounds: tuple[float,float,float,float]
    target_pid: int | None
    target_name: str
    window_id: int | None = None
    window_bounds: tuple | None = None
    display: tuple | None = None
    layout: tuple = ()

def window_box(win):
    return tuple(float(win['kCGWindowBounds'][k]) for k in ('X','Y','Width','Height'))

def contains(box,pos):
    x,y,w,h=box
    return x<=pos[0]<x+w and y<=pos[1]<y+h

def display_for_rect(layout,box):
    x,y,w,h=box
    def area(entry):
        l,t,dw,dh=entry[2]
        return max(0,min(x+w,l+dw)-max(x,l))*max(0,min(y+h,t+dh)-max(y,t))
    largest=max(layout,key=area,default=None)
    return largest if largest and area(largest)>0 else None

def matching_patch(visible,window):
    if visible.width!=visible.height or min(visible.size)<24: return False
    a,b=visible.resize((48,48)),window.resize((48,48))
    delta=ImageChops.difference(a,b)
    return (max(ImageStat.Stat(delta).mean)<5 and
            max(ImageStat.Stat(delta.crop((19,19,29,29))).mean)<6 and
            max(ImageStat.Stat(b).stddev)>5)


def encoded(im: Image.Image, edge: int) -> tuple[bytes,tuple[int,int]]:
    im=im.convert("RGB")
    im.thumbnail((edge,edge),Image.Resampling.LANCZOS)
    buf=io.BytesIO(); im.save(buf,"JPEG",quality=84,optimize=True)
    return buf.getvalue(),im.size

def diff(old: Frame,new: Frame,action: Action) -> bool:
    """False means changed enough that a proposed action must be discarded."""
    if old.window_id!=new.window_id or old.layout!=new.layout or old.window_bounds!=new.window_bounds: return False
    if old.target_pid != new.target_pid or old.bounds != new.bounds or old.size != new.size: return False
    a=Image.open(io.BytesIO(old.jpeg)).convert("RGB"); b=Image.open(io.BytesIO(new.jpeg)).convert("RGB")
    if sum(ImageStat.Stat(ImageChops.difference(a.resize((160,100)),b.resize((160,100)))).mean)/(255*3) > .025: return False
    if action.x is not None and action.y is not None:
        w,h=a.size; x=min(w-1,int(w*action.x/1000)); y=min(h-1,int(h*action.y/1000))
        r=(max(0,x-75),max(0,y-75),min(w,x+75),min(h,y+75))
        if sum(ImageStat.Stat(ImageChops.difference(a.crop(r),b.crop(r))).mean)/(255*3) > .035: return False
    return True

class DemoDesktop:
    def __init__(self): self.step=0
    def permissions(self): return True,True
    def request_permissions(self): return
    def foreground(self): return 0,"Demo workspace"
    def activate(self,pid): return
    def escape_down(self): return False
    def capture(self, edge, stop):
        if stop.is_set(): raise Cancelled()
        im=Image.new("RGB",(1440,900),"#dbe6f2")
        d=ImageDraw.Draw(im)
        def text(x,y,label,size=30,color="#18324a"):
            d.text((x,y),label,font_size=size,fill=color)
        d.rounded_rectangle((96,90,1356,824),32,fill="#c4d3e3")
        d.rounded_rectangle((90,78,1350,810),32,fill="#ffffff")
        for i,c in enumerate(["#fd665e","#f4bd4f","#48bf65"]):
            d.ellipse((140+i*38,121,161+i*38,142),fill=c)
        text(586,112,"Project workspace",36)
        d.line((90,185,1350,185),fill="#ced9e3",width=3)
        d.line((396,185,396,810),fill="#ced9e3",width=3)
        text(138,248,"LIBRARY",24,"#577287")
        d.rounded_rectangle((115,301,365,369),15,fill="#e4eef8")
        text(140,316,"Documents")
        text(140,410,"Recent",color="#607389")
        text(140,493,"Archive",color="#607389")
        text(460,228,"Documents",42)
        selected=self.step>=2
        d.rounded_rectangle((460,307,1270,400),18,fill="#d4f5eb" if selected else "#f3f6fa",
                            outline="#199b7e" if selected else "#d3dfea",width=4)
        d.rounded_rectangle((495,328,531,375),5,fill="#25977e")
        for y in (340,350,360):
            d.line((503,y,522,y),fill="white",width=3)
        text(560,334,"Sample document",32)
        text(1090,334,"Selected" if selected else "Today",28,"#157661" if selected else "#607389")
        text(460,710,"Offline demo   /   Simulated files",27,"#607389")
        jpg,size=encoded(im,edge)
        return Frame(jpg,size,(0,0,1440,900),0,"Demo workspace")
    def execute(self,action,frame,stop):
        if stop.is_set(): raise Cancelled()
        self.step+=1
        time.sleep(.1)

class ClippedWindow(RuntimeError):
    """The window server reports bounds that include an invisible region."""

def spans(layout,box):
    return sum(display_for_rect((screen,),box) is not None for screen in layout)>1

class MacDesktop:
    def __init__(self):
        if platform.system()!="Darwin": raise RuntimeError("Real desktop control is available on macOS only.")
        import Quartz as Q
        from AppKit import NSWorkspace, NSRunningApplication, NSApplicationActivateIgnoringOtherApps
        import ApplicationServices as AX
        # Without an AppKit application, headless checks can report False
        # even while the logged-in user has separate Spaces enabled.
        from AppKit import NSApplication, NSScreen
        NSApplication.sharedApplication()
        self.separate_spaces=bool(NSScreen.screensHaveSeparateSpaces())
        self.q=Q; self.ax=AX; self.workspace=NSWorkspace.sharedWorkspace()
        self.running=NSRunningApplication; self.activate_flag=NSApplicationActivateIgnoringOtherApps
        self.own_pid=os.getpid()
    def input_allowed(self,pid=None,prompt=False):
        ax=self.ax
        if not hasattr(ax,"kAXTrustedCheckTargetAllApplications") and ax.AXIsProcessTrusted():
            return True
        opts={ax.kAXTrustedCheckOptionPrompt:prompt}
        if pid and hasattr(ax,"kAXTrustedCheckOptionTargetBundleIdentifier"):
            app=self.running.runningApplicationWithProcessIdentifier_(pid)
            if not app or not app.bundleIdentifier():
                return False
            opts[ax.kAXTrustedCheckOptionTargetBundleIdentifier]=str(app.bundleIdentifier())
        elif hasattr(ax,"kAXTrustedCheckTargetAllApplications"):
            opts[ax.kAXTrustedCheckOptionTargetBundleIdentifier]=ax.kAXTrustedCheckTargetAllApplications
        elif not prompt:
            return False
        return bool(ax.AXIsProcessTrustedWithOptions(opts))

    def permissions(self,pid=None):
        return bool(self.q.CGPreflightScreenCaptureAccess()),self.input_allowed(pid)

    def request_permissions(self,pid=None):
        self.q.CGRequestScreenCaptureAccess()
        self.input_allowed(pid,True)
    def foreground(self):
        # On the Live worker NSWorkspace can lag behind the window server.
        # Ask the accessibility server directly, falling back for untrusted/view mode.
        ax=self.ax
        if ax.AXIsProcessTrusted():
            err,focused=ax.AXUIElementCopyAttributeValue(ax.AXUIElementCreateSystemWide(),'AXFocusedApplication',None)
            if not err and focused is not None:
                err,pid=ax.AXUIElementGetPid(focused,None)
                if not err and pid>0:
                    app=self.running.runningApplicationWithProcessIdentifier_(pid)
                    if app: return int(pid),str(app.localizedName() or "Unknown app")
        app=self.workspace.frontmostApplication()
        if app is None: return None,"Unknown app"
        return int(app.processIdentifier()),str(app.localizedName() or "Unknown app")
    def activate(self,pid):
        if pid is None or pid==self.own_pid: raise RuntimeError("No target app selected. Choose a desktop app first.")
        if self.foreground()[0] == pid: return
        app=self.running.runningApplicationWithProcessIdentifier_(pid)
        if not app: raise RuntimeError("Target app is no longer running.")
        app.activateWithOptions_(self.activate_flag)
        # Background activation can be declined even when AXRaise succeeds.
        # AXFrontmost requests app activation independently of raising a window.
        if self.foreground()[0]!=pid and self.input_allowed(pid):
            self.ax.AXUIElementSetAttributeValue(self.ax.AXUIElementCreateApplication(pid),'AXFrontmost',True)
    def escape_down(self):
        return bool(self.q.CGEventSourceKeyState(self.q.kCGEventSourceStateCombinedSessionState,53))
    def windows(self):
        q=self.q
        return q.CGWindowListCopyWindowInfo(q.kCGWindowListOptionOnScreenOnly |
                                            q.kCGWindowListExcludeDesktopElements,0)

    def displays(self):
        q=self.q
        error,ids,count=q.CGGetActiveDisplayList(64,None,None)
        if error or not count:
            raise RuntimeError("Cannot determine active displays.")
        result=[]
        for did in ids:
            rect=q.CGDisplayBounds(did)
            result.append((int(did),bool(q.CGDisplayIsBuiltin(did)),
                           (rect.origin.x,rect.origin.y,rect.size.width,rect.size.height)))
        return tuple(result)

    def front_window(self,pid):
        # Window-server stacking order across screens can differ from keyboard focus.
        def visible():
            rows=[]
            for win in self.windows():
                if win['kCGWindowOwnerPID']!=pid or win['kCGWindowLayer']!=0 or win.get('kCGWindowAlpha',1)<=0:
                    continue
                box=window_box(win)
                if box[2]>=85 and box[3]>=45:
                    rows.append((int(win['kCGWindowNumber']),box))
            return rows

        candidates=visible()
        if not candidates:raise RuntimeError("No visible target window. Bring it forward and try again.")
        if len(candidates)==1:return candidates[0]
        from window_index import attribute,rect,near
        ax=self.ax
        app=ax.AXUIElementCreateApplication(pid)
        focused=attribute(ax,app,'AXFocusedWindow')
        if focused is None or ax.AXUIElementGetPid(focused,None)!=(0,pid):
            return candidates[0]
        bounds=rect(ax,focused)
        if not bounds:return candidates[0]
        original={wid for wid,_ in candidates}
        for attempt in range(2):
            if attempt:
                # AX and the window server can publish a move in different
                # frames. Re-read both, never retarget a different element.
                time.sleep(.045)
                candidates=visible()
                again=attribute(ax,app,'AXFocusedWindow')
                if again!=focused or ax.AXUIElementGetPid(again,None)!=(0,pid):break
                bounds=rect(ax,again)
            matches=[pair for pair in candidates if near(bounds,pair[1])]
            if len(matches)==1 and matches[0][0] in original:return matches[0]
        raise RuntimeError("The selected window changed.")

    def capture(self,edge,stop,*,crop=None,expected_window=None):
        if stop.is_set(): raise Cancelled()
        pid,name=self.foreground()
        if pid is None or pid==self.own_pid:
            raise RuntimeError("Choose a target app before taking a screenshot.")
        wid,box=self.front_window(pid)
        if expected_window is not None and wid!=expected_window:
            raise RuntimeError("The selected window changed.")
        displays=self.displays()
        display=display_for_rect(displays,box)
        if not display: raise RuntimeError("Target window is off screen.")
        if self.separate_spaces and spans(displays,box) and crop is None:
            raise ClippedWindow("macOS clips this window at the display edge. Move it onto one screen and retry.")
        x,y,w,h=box
        with tempfile.TemporaryDirectory(prefix="glidepilot-shot-") as folder:
            path=os.path.join(folder,"window.png")
            result=subprocess.run(["/usr/sbin/screencapture","-x","-o","-l",str(wid),path],
                                  capture_output=True,timeout=10)
            if result.returncode or not os.path.isfile(path):
                raise RuntimeError("Window capture failed. Check screen recording access and retry.")
            if stop.is_set(): raise Cancelled()
            with Image.open(path) as im:
                if abs(im.width/w-im.height/h)>.04:
                    raise RuntimeError("Captured window dimensions changed. Reposition the window and retry.")
                if crop is not None:
                    im,(dx,dy,w,h)=crop(im,w,h)
                    x+=dx
                    y+=dy
                jpg,size=encoded(im,edge)
        if self.foreground()[0]!=pid or self.front_window(pid)!=(wid,box) or self.displays()!=displays:
            raise RuntimeError("Window or display changed during capture. Retry.")
        return Frame(jpg,size,(x,y,w,h),pid,name,wid,box,display,displays)

    def _dock_layer(self,win,display):
        if win['kCGWindowLayer']!=20 or window_box(win)!=display[2]:
            return False
        owner=self.running.runningApplicationWithProcessIdentifier_(win['kCGWindowOwnerPID'])
        return bool(owner and owner.bundleIdentifier()=='com.apple.dock')

    def _hit_target(self,pid,pos):
        ax=self.ax
        err,hit=ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(),*pos,None)
        if err or hit is None: return False
        err,owner=ax.AXUIElementGetPid(hit,None)
        if not err and owner==pid: return True
        # Web content can have a separate process. Check the containing window.
        err,window=ax.AXUIElementCopyAttributeValue(hit,ax.kAXWindowAttribute,None)
        if err or window is None: return False
        err,owner=ax.AXUIElementGetPid(window,None)
        return not err and owner==pid

    def _visible_patch(self,frame,pos):
        # Some controls have no accessibility hit. Compare the visible pointer
        # neighbourhood with the same part of the named window locally.
        x,y=map(int,pos)
        left,top,width,height=frame.window_bounds
        if not (left+25<=x<left+width-25 and top+25<=y<top+height-25):
            return False
        with tempfile.TemporaryDirectory(prefix="gp-hit-") as folder:
            def grab(args):
                path=os.path.join(folder,"check.png")
                subprocess.run(["/usr/sbin/screencapture","-x","-o",*args,path],
                               capture_output=True,timeout=6,check=True)
                with Image.open(path) as im:
                    result=im.convert('RGB')
                os.unlink(path)
                return result
            vis=grab(["-R",f"{x-24},{y-24},48,48"])
            src=grab(["-l",str(frame.window_id)])
            sx,sy=src.width/width,src.height/height
            part=src.crop(tuple(round(n) for n in ((x-left-24)*sx,(y-top-24)*sy,
                                                    (x-left+24)*sx,(y-top+24)*sy)))
            return matching_patch(vis,part)

    def guard_input(self,frame,pos):
        if frame.window_id is None: return
        if self.displays()!=frame.layout or self.front_window(frame.target_pid)!=(frame.window_id,frame.window_bounds):
            raise RuntimeError("Window or display moved before input.")
        crossing=spans(frame.layout,frame.window_bounds)
        if crossing and self.separate_spaces:
            raise ClippedWindow("Separate Spaces hides part of this window. Move it onto one display before input.")
        if pos is None: return
        display=next((d for d in frame.layout if contains(d[2],pos)),None)
        if display is None: raise RuntimeError("Point is outside the active displays.")
        if crossing and not self._visible_patch(frame,pos):
            raise ClippedWindow("The point does not match the visible display. No input sent.")
        dock=False
        for win in self.windows():
            if win.get('kCGWindowAlpha',1)<=0 or not contains(window_box(win),pos):
                continue
            if win['kCGWindowNumber']==frame.window_id and win['kCGWindowOwnerPID']==frame.target_pid:
                if dock:
                    if self._hit_target(frame.target_pid,pos):
                        self.last_guard="Dock layer checked by macOS hit testing"
                    elif self._visible_patch(frame,pos):
                        self.last_guard="Dock layer checked against visible pixels"
                    else:
                        raise RuntimeError("Could not verify the control beneath the Dock layer.")
                else:
                    self.last_guard="Target window at point"
                return
            if not self._dock_layer(win,display): break
            dock=True
        raise RuntimeError("Another window covers the click. Bring the target to the front.")

    def press_control(self,pid,pos,stop):
        """Invoke only a native element belonging to the approved destination."""
        ax=self.ax
        app=ax.AXUIElementCreateApplication(pid)
        error,element=ax.AXUIElementCopyElementAtPosition(app,*pos,None)
        if error or element is None:
            raise RuntimeError(f"No native target at the proposed point ({error}).")
        error,owner=ax.AXUIElementGetPid(element,None)
        if error or owner!=pid:
            raise RuntimeError("Control belongs to another application.")
        error,role=ax.AXUIElementCopyAttributeValue(element,ax.kAXRoleAttribute,None)
        if error: raise RuntimeError("Cannot determine control type.")
        if stop.is_set(): raise Cancelled()
        if self.foreground()[0]!=pid:
            raise RuntimeError("Focus changed before native click.")
        if role in (ax.kAXTextFieldRole,ax.kAXTextAreaRole):
            error=ax.AXUIElementSetAttributeValue(element,ax.kAXFocusedAttribute,True)
        else:
            error=ax.AXUIElementPerformAction(element,ax.kAXPressAction)
        if error:
            raise RuntimeError(f"The native control rejected the action ({role}, {error}).")
        return str(role)

    def execute(self,a,frame,stop,*,guard=None):
        Q=self.q
        if stop.is_set(): raise Cancelled()
        if self.foreground()[0] != frame.target_pid: raise RuntimeError("Foreground app changed; action blocked.")
        if not self.input_allowed(frame.target_pid):
            raise RuntimeError("Permission to control this app is missing.")
        scoped = getattr(self, "target_only", False) or not self.input_allowed()
        def deliver(event):
            if scoped or a.kind=='type':
                Q.CGEventPostToPid(frame.target_pid,event)
            else:
                Q.CGEventPost(Q.kCGHIDEventTap,event)
        pos=action_position(a,frame.bounds) if a.x is not None else None
        self.guard_input(frame,pos)
        if scoped and a.kind=="click":
            return self.press_control(frame.target_pid,pos,stop)
        if scoped and a.kind in {"double_click","right_click","scroll","point"}:
            raise RuntimeError("This action is unavailable in app-specific control mode.")
        def post(event):
            if stop.is_set() or (guard is not None and not guard()): raise Cancelled()
            if event is None: raise RuntimeError("Unable to create input event.")
            if self.foreground()[0] != frame.target_pid:
                raise RuntimeError("Foreground changed before input. Stopped.")
            deliver(event)
        def mouse(kind,point,button,click_count=1):
            event=Q.CGEventCreateMouseEvent(None,kind,point,button)
            Q.CGEventSetIntegerValueField(event,Q.kCGMouseEventClickState,click_count)
            post(event)
        if a.kind in {"point","click","double_click","right_click","scroll"}:
            # Quartz uses global points, including negative screen origins.
            mouse(Q.kCGEventMouseMoved,pos,Q.kCGMouseButtonLeft)
            time.sleep(.035)
            if a.kind!="point": self.guard_input(frame,pos)
        if a.kind in {"click","double_click","right_click"}:
            right=a.kind=="right_click"
            button=Q.kCGMouseButtonRight if right else Q.kCGMouseButtonLeft
            down=Q.kCGEventRightMouseDown if right else Q.kCGEventLeftMouseDown
            up=Q.kCGEventRightMouseUp if right else Q.kCGEventLeftMouseUp
            for i in range(2 if a.kind=="double_click" else 1):
                # Always issue the matching release to avoid leaving a button held on stop.
                mouse(down,pos,button,i+1)
                event=Q.CGEventCreateMouseEvent(None,up,pos,button)
                Q.CGEventSetIntegerValueField(event,Q.kCGMouseEventClickState,i+1)
                deliver(event)
                time.sleep(.075)
        elif a.kind=="scroll":
            post(Q.CGEventCreateScrollWheelEvent(None,Q.kCGScrollEventUnitLine,1,a.delta))
        elif a.kind=="key":
            from mac_keys import CODES
            flags={"cmd":Q.kCGEventFlagMaskCommand,"ctrl":Q.kCGEventFlagMaskControl,
                   "shift":Q.kCGEventFlagMaskShift,"option":Q.kCGEventFlagMaskAlternate}
            parts=a.key.split("+"); mask=0
            for mod in parts[:-1]: mask|=flags[mod]
            if parts[-1]=="plus": mask|=flags["shift"]
            code=CODES[parts[-1]]
            if parts[-1].startswith('numpad'): mask|=Q.kCGEventFlagMaskNumericPad
            if parts[-1].startswith('f') and parts[-1][1:].isdigit(): mask|=Q.kCGEventFlagMaskSecondaryFn
            down=Q.CGEventCreateKeyboardEvent(None,code,True); up=Q.CGEventCreateKeyboardEvent(None,code,False)
            Q.CGEventSetFlags(down,mask);Q.CGEventSetFlags(up,mask);post(down);deliver(up)
        elif a.kind=="type":
            # Inject Unicode without reading or modifying the user's clipboard.
            for offset in range(0,len(a.text),20):
                if stop.is_set(): raise Cancelled()
                if self.foreground()[0]!=frame.target_pid: raise RuntimeError("Target changed during typing; stopped.")
                chunk=a.text[offset:offset+20]
                count=len(chunk.encode("utf-16-le"))//2
                down=Q.CGEventCreateKeyboardEvent(None,0,True);up=Q.CGEventCreateKeyboardEvent(None,0,False)
                # Never inherit Command/Option flags from a recent shortcut.
                Q.CGEventSetFlags(down,0)
                Q.CGEventSetFlags(up,0)
                Q.CGEventKeyboardSetUnicodeString(down,count,chunk)
                Q.CGEventKeyboardSetUnicodeString(up,count,chunk)
                post(down);deliver(up)
                time.sleep(.03)
        # observe, point have no other effect
        time.sleep(.15)
