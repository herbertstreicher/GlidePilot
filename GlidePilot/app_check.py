"""Explicit live integration checks for two disposable local fixtures."""
import tempfile
import threading
from pathlib import Path

from PIL import ImageChops
from core import action_position, build_prompt, parse_action
from desktop import ClippedWindow, MacDesktop, diff, display_for_rect, contains
from desktop_check import tick
from providers import CHATGPT_ROUTE, ProviderConfig, generate


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def crop(img, safari, width, height):
    sx, sy = img.width / width, img.height / height
    if safari:
        red, green, blue = img.convert('RGB').split()
        mask = ImageChops.multiply(red.point(lambda n: 255 if n < 116 else 0),
                                   green.point(lambda n: 255 if n > 160 else 0))
        mask = ImageChops.multiply(mask, blue.point(lambda n: 255 if n > 115 else 0))
        mask.paste(0, (0, 0, img.width, int(84*sy)))
        box = mask.getbbox()
        require(box, 'Test form border missing.')
        x, y, r, b = box
        require(310 < (r-x)/sx < 820 and 125 < (b-y)/sy < 620 and
                all(mask.getpixel((i,j)) for i in (x+6,r-7) for j in (y+6,b-7)),
                'Test form border incomplete or outside expected bounds.')
    else:
        x, y, r, b = 0, int(90*sy), min(img.width,int(690*sx)), min(img.height,int(340*sy))
    return img.crop((x,y,r,b)), (x/sx, y/sy, (r-x)/sx, (b-y)/sy)


def adjacent(layout):
    """Find side-by-side screens without assuming the main screen is on the left."""
    for left in layout:
        for right in layout:
            x,y,w,h=left[2]
            rx,ry,rw,rh=right[2]
            if x+w==rx and min(y+h,ry+rh)-max(y,ry)>=480:
                return left,right
    raise RuntimeError('This check requires side-by-side displays with a common edge.')


def placement(screens,width,height,safari):
    left,right=screens
    lx,ly,lw,lh=left[2]
    rx,ry,rw,rh=right[2]
    y=max(ly,ry)+38
    # The field centre and preview button lie about 177 points apart.
    # Split the document inside the line of text that will be typed.
    x=round(rx-width/2+85) if safari else rx-184
    require(lx<=x<rx<x+width<=rx+rw and y+height<=min(ly+lh,ry+rh)+50,
            'Test window does not fit the shared display area.')
    return x,y


def span_info(screens,box,allow_chrome=False):
    left,right=screens
    x,y,w,h=box
    seam=right[2][0]
    require(x<seam<x+w,'The test window must cross the display boundary.')
    bottom=y+h-1-(50 if allow_chrome else 0)
    require(all(contains(s[2],(u,v)) for s,u in zip(screens,(x,x+w-1)) for v in (y,bottom)),
            'Keep the test area on the two displays.')
    return seam-x,x+w-seam


def place_fixture(d,app,window,initial,verify,safari,log):
    # This is test setup only. The planner has no window-moving command.
    ax=d.ax
    screens=adjacent(d.displays())
    x,y=placement(screens,initial['Width'],initial['Height'],safari)
    verify(0)
    err,focused=ax.AXUIElementCopyAttributeValue(app,'AXFocusedWindow',None)
    require(not err and focused is not None,'No focused fixture.')
    position=ax.AXValueCreate(ax.kAXValueCGPointType,(x,y))
    status=ax.AXUIElementSetAttributeValue(focused,ax.kAXPositionAttribute,position)
    require(not status,f'Unable to position the fixture ({status}).')
    for _ in range(8): tick()
    bounds=verify(0)
    box=tuple(bounds[k] for k in ('X','Y','Width','Height'))
    widths=span_info(screens,box,allow_chrome=True)
    require(abs(box[0]-x)<=4,'Window placement was adjusted by macOS.')
    for side,screen,amount in zip(('Left','Right'),screens,widths):
        log(f"{side} display {'built-in' if screen[1] else 'external'} ID {screen[0]} bounds {screen[2]} / window width {amount:.0f} pt")
    log(f'Seam x={screens[1][2][0]:.0f} / window {window} across both displays')
    return screens,box


def run(name,span=False,voice=False):
    folder = Path(tempfile.mkdtemp(prefix='gp-apps-'))
    def log(message):
        with (folder/'results.txt').open('a') as f:
            print(message, file=f)
    log('GlidePilot 0.11.3 / '+name)
    session=None
    try:
        if voice:
            require(not span and name in ("Safari","TextEdit"),"Unsupported voice check.")
            from voice_fixture import VoiceFixture
            session=VoiceFixture(log)
        d = MacDesktop()
        screen, control = d.permissions()
        log(f'Screen access {screen}, full control {control}')
        if name == 'Permissions':
            log(f'General accessibility {d.ax.AXIsProcessTrusted()}')
            from AVFoundation import AVCaptureDevice,AVMediaTypeAudio
            log("Microphone authorized "+str(AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)==3))
            return
        if not screen or not control:
            log(f'General accessibility {d.ax.AXIsProcessTrusted()}')
            require(False, 'Permissions missing.')
        test(d, name, folder, log, span,session)
    except Exception as exc:
        log('Stopped. '+type(exc).__name__+' '+str(exc)[:300])


    finally:
        if session: session.p.close()

def test(d, name, folder, log, span,session=None):
    require(name in ('Safari','TextEdit'), 'Unknown target.')
    safari = name == 'Safari'
    title = 'GlidePilot '+name+' Check 742'+('' if safari else '.rtf')
    if session and not safari: title='GlidePilot TextEdit Voice 731.rtf'
    phrase = 'GlidePilot '+name+' 742'
    initial = title.removesuffix('.rtf')+'\n\nNote: '
    actions = ['click','type','click','done'] if safari else ['click','type','done']
    q, ax = d.q, d.ax
    apps = d.running.runningApplicationsWithBundleIdentifier_('com.apple.'+name)
    require(len(apps)==1, 'Expected one running target.')
    pid = int(apps[0].processIdentifier())
    app = ax.AXUIElementCreateApplication(pid)
    def attr(el,key):
        err, val = ax.AXUIElementCopyAttributeValue(el,key,None)
        require(not err, f'Cannot verify {key} ({err})')
        return val
    def windows():
        return q.CGWindowListCopyWindowInfo(q.kCGWindowListOptionOnScreenOnly |
                                            q.kCGWindowListExcludeDesktopElements, 0)
    def target():
        # macOS may put a small, untitled overlay ahead of a normal window.
        for w in windows():
            if w['kCGWindowOwnerPID']!=pid or w['kCGWindowLayer']!=0:
                continue
            bounds=w['kCGWindowBounds']
            if bounds['Width']<310 or bounds['Height']<180:
                continue
            require(str(w.get('kCGWindowName','')).split(' — ')[0]==title,
                    'The front window is not the test fixture.')
            return w
        raise RuntimeError('Test window is not visible.')
    window = target()['kCGWindowNumber']
    if session:
        spoken=session.begin(name,pid,d)
        phrase=spoken.removeprefix('enter ')
        require(phrase=='blue sky','Unexpected test input.')
    goal = (('Click the note text field and type exactly "'+phrase+
             '" without quotes. Then click Preview note. When Note preview and the exact text are visible, ')
            if safari else ('Click the blank space on the same line about 150 pixels right of Note: '
                            'to place the caret at the end. Type exactly "'+phrase+
                            '" without quotes or newlines. When that text follows Note: on screen, '))
    goal += 'return done with exactly "'+phrase+'" as text. Use only click, type or done.'
    if session:
        goal='Spoken task: '+spoken+'. Test instructions: '+goal
        log('Using ChatGPT via Codex with fixture crops and local synthesized speech.')

    d.activate(pid)
    for attempt in range(36):
        tick()
        if attempt>=9 and d.foreground()[0]==pid: break
        if attempt in (11,23): d.activate(pid)
    def verify(step):
        tick()
        require(not apps[0].isTerminated() and d.foreground()[0]==pid and not d.escape_down(),
                'Focus changed or stopped.')
        win = target()
        require(win['kCGWindowNumber']==window, 'Window changed.')
        focused = attr(app,'AXFocusedWindow')
        require(str(attr(focused,'AXTitle')).split(' — ')[0]==title, 'Window title changed.')
        if safari:
            err,url=ax.AXUIElementCopyAttributeValue(focused,'AXDocument',None)
            if not err and url:
                require(str(url)=='http://127.0.0.1:49274/check', 'Wrong test URL.')
            if step==1:
                field=attr(app,'AXFocusedUIElement')
                require(attr(field,'AXRole')=='AXTextField' and attr(field,'AXValue')=='',
                        'Empty field did not receive focus.')
        else:
            editor = attr(app,'AXFocusedUIElement')
            require(attr(editor,'AXRole')=='AXTextArea', 'Editor is not focused.')
            value = str(attr(editor,'AXValue')).rstrip('\n')
            require(value == initial + (phrase if step>=2 else ''),
                    f'Document differs from fixture (length {len(value)}).')
        return win['kCGWindowBounds']
    if span:
        if safari:
            goal=goal.replace("Click the note text field","Click the exact centre of the note text field")
        initial_bounds=verify(0)
        if safari:
            # Safari can omit AXDocument. Verify the page's unique border and
            # toolbar-free form geometry before moving the named test window.
            d.capture(1500,threading.Event(),crop=lambda im,w,h:crop(im,True,w,h),expected_window=window)
            verify(0)
        screens,locked=place_fixture(d,app,window,initial_bounds,verify,safari,log)
    def read(step):
        bounds=verify(step)
        frame=d.capture(1500,stop,crop=lambda im,w,h:crop(im,safari,w,h),expected_window=window)
        require(verify(step)==bounds, 'Window moved.')
        if span:
            require(frame.window_bounds==locked and adjacent(frame.layout)==screens,
                    'Test window or display configuration changed.')
            span_info(screens,frame.bounds)
        else:
            require(frame.display==display_for_rect(frame.layout,frame.bounds),'Move test onto one display.')
        return frame
    history=[]
    stop=threading.Event()
    if span:
        require(d.separate_spaces, 'Hidden-click checks require separate Spaces. Stopped without input.')
        # No input method is called on this branch, even if the guard fails.
        frame=read(0)
        log('Separate Spaces enabled. Checking the input guard without event delivery.')
        left,right=span_info(screens,frame.bounds)
        log(f'Frame 0 split {left:.1f} + {right:.1f} pt')
        log(f'Window {window} bounds {frame.window_bounds}')
        require(frame.display==screens[1], 'Expected the larger part on the right.')
        try:
            d.capture(1500,stop,expected_window=window)
        except ClippedWindow:
            log('Normal session capture blocked before sharing the window.')
        else:
            raise RuntimeError('Interactive capture guard did not fire.')
        (folder/'0.jpg').write_bytes(frame.jpeg)
        instruction=('Click the centre of the Preview note button once. This local preview works with an empty field.'
                     if safari else 'Click the centre of the word Note in the Note: label to position the caret.')
        prompt=build_prompt(instruction+' Return a single routine click.',[],frame.size)
        log('Sending the isolated test crop to ChatGPT. No desktop pixels are sent.')
        action=parse_action(generate(ProviderConfig(CHATGPT_ROUTE),prompt,frame.jpeg,stop))
        require(action.kind=='click' and action.risk=='routine','Expected a routine click.')
        fresh=read(0)
        require(diff(frame,fresh,action),'Fixture changed while planning.')
        pos=action_position(action,fresh.bounds)
        log(f'ChatGPT proposed click at {action.x}, {action.y}')
        log(f'Global click point {pos[0]:.1f}, {pos[1]:.1f}')
        require(contains(screens[0][2],pos),'Proposed point was not on the clipped side.')
        # Compare only in memory. Do not send or save the underlying screen.
        require(not d._visible_patch(fresh,pos),'Point unexpectedly matches the visible display.')
        log('The underlying display did not match the window image at this point.')
        verify(0)
        try:
            d.guard_input(fresh,pos)
        except ClippedWindow as exc:
            log('Input blocked. '+str(exc))
            log('Passed. Hidden click blocked. Zero event deliveries.')
            return
        raise RuntimeError('Input guard failed. Event delivery disabled.')
    for step, expected in enumerate(actions):
        frame=read(step)
        if step==0:
            tested=frame.display
            log(f"Display {'built-in' if tested[1] else 'external'} ID {tested[0]} bounds {tested[2]}")
            log(f"Window {window} bounds {frame.window_bounds}")
        require(frame.display==tested,'Display changed.')
        if span:
            left,right=span_info(screens,frame.bounds)
            log(f'Frame {step} split {left:.1f} + {right:.1f} pt')
        (folder/f'{step}.jpg').write_bytes(frame.jpeg)
        log(f'Checked fixture {step+1}. Sending {frame.size} crop to ChatGPT.')
        hint='The field has focus. Type the requested phrase now.' if step==1 else ''
        prompt=build_prompt(goal,history,frame.size,hint)
        action=parse_action(generate(ProviderConfig(CHATGPT_ROUTE),prompt,frame.jpeg,stop))
        log(f'ChatGPT proposed {action.kind}'+(f' at {action.x}, {action.y}' if action.kind=='click' else ''))
        require(action.kind==expected and action.risk=='routine','Unexpected action.')
        if expected in ('type','done'):
            require(action.text==phrase, 'Phrase mismatch.')
        if session and expected!='done': session.review(action)
        fresh=read(step)
        require(diff(frame,fresh,action), 'Content changed.')
        if expected=='done':
            if session: session.finish()
            log('Passed. Verified '+phrase)
            return
        if expected=='click':
            if safari:
                limits=(92,390,908,620) if step==0 else (95,650,395,810)
            else:
                limits=(95,202,945,388)
            l,t,r,b=limits
            require(l<action.x<r and t<action.y<b,'Outside expected control.')
            x,y=action_position(action,fresh.bounds)
            if span:
                on=next((s for s in screens if contains(s[2],(x,y))),None)
                require(on is not None,'Click outside the displays.')
                if safari:
                    require(on==screens[1 if step==0 else 0],'Safari controls must be clicked on opposite sides.')
                log(f"Click display {'built-in' if on[1] else 'external'} ID {on[0]}")
            else:
                require(contains(tested[2],(x,y)), 'Test click outside display.')
            log(f'Global click point {x:.1f}, {y:.1f}')
        verify(step)
        d.execute(action,fresh,stop)
        history.append('Executed: '+action.history())
        if expected=='click': log(d.last_guard)
        log('Sent Quartz '+expected)
        for _ in range(5):
            tick()


def request_permission(kind):
    """Offer exactly one native macOS prompt. Never capture or start a session."""
    from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
    from Foundation import NSRunLoop, NSDate
    import time
    application=NSApplication.sharedApplication()
    application.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    application.activateIgnoringOtherApps_(True)
    if kind=='microphone':
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
        if AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)!=0:return
        done=threading.Event()
        AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio,lambda allowed:done.set())
        ready=done.is_set
    elif kind=='screen':
        import Quartz
        if Quartz.CGPreflightScreenCaptureAccess():return
        Quartz.CGRequestScreenCaptureAccess()
        ready=Quartz.CGPreflightScreenCaptureAccess
    elif kind=='control':
        desktop=MacDesktop()
        if desktop.input_allowed(prompt=True):return
        ready=desktop.input_allowed
    else:
        raise ValueError('Unknown permission')
    end=time.monotonic()+90
    while time.monotonic()<end and not ready():
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(.2))


def entry_indicator():
    """A visible, non-key window for ScreenCaptureKit to exclude, like panel_check."""
    import AppKit as A
    f=A.NSScreen.screens()[0].visibleFrame()
    window=A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        A.NSMakeRect(f.origin.x+48,f.origin.y+100,270,36),
        A.NSWindowStyleMaskTitled,A.NSBackingStoreBuffered,False)
    window.setTitle_('GlidePilot · Local input check')
    window.orderFrontRegardless()
    tick()
    return window


def check_entry(bundle,x,y):
    """Offline preflight at window-relative 0..1000 coordinates. No event leaves the process."""
    import time
    from display_map import DesktopMap
    from live_desktop import DesktopSource
    from visual_loop import snapshot
    path=Path(tempfile.mkdtemp(prefix='gp-apps-'))/'results.txt'
    source=indicator=None
    try:
        d=MacDesktop()
        # Keep real event creation, geometry, capture and permission checks.
        quartz=d.q
        class DryRun:
            count=0
            def CGEventPost(self,tap,event):
                self.count+=1
            def __getattr__(self,key):
                return getattr(quartz,key)
        d.q=DryRun()
        require(all(d.permissions()),'Permission missing')
        pid=d.foreground()[0]
        app=d.running.runningApplicationWithProcessIdentifier_(pid)
        if not app or app.bundleIdentifier()!=bundle:
            path.write_text('Requested app is not frontmost.')
            return
        scope=DesktopMap(d.displays())
        source=DesktopSource(d,scope,None,True,lambda *args:None,threading.Event())
        indicator=entry_indicator()
        source.prepare_desktop()
        source.view=snapshot(source,dict(kind='observe'),source.generation)
        owner,(window,(l,t,w,h))=source.view.keyboard
        require(pid==owner and window and all(0<=int(n)<=1000 for n in (x,y)),'Invalid target')
        u,v,_,_=scope.normalized((l+w*int(x)/1000,t+h*int(y)/1000,0,0))
        args=dict(kind='visual_type',app='Screen',x=u,y=v,delta=0,text='cube')
        result=source.controls.run(args,source.cancel,time.monotonic()+5)
        count=d.q.count
        status='Passed' if result.startswith('Delivered') and count==8 else 'Blocked: '+result
        path.write_text(f'Visual input preflight. {status}. {count} simulated events. No keys posted.')
    except Exception as exc:
        from live_api import LiveError
        reason=str(exc) if isinstance(exc,LiveError) else type(exc).__name__
        path.write_text('Preflight stopped. '+reason)
    finally:
        if indicator is not None:indicator.orderOut_(None)
        if source:source.close()
