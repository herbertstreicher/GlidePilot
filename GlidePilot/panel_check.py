"""Installed check with an isolated, disposable pair of windows. Local screen capture, no audio, disk images or API."""
import json,subprocess,tempfile,time,threading,traceback
from pathlib import Path
from desktop import MacDesktop
from desktop_check import tick
from live_desktop import DesktopSource

def run():
    out=Path(tempfile.mkdtemp(prefix='gp-panels-report-'))/'results.txt'
    def log(line):
        with out.open('a') as f: print(line,file=f)
    try:
        d=MacDesktop()
        if not d.input_allowed(): raise RuntimeError('Full control is unavailable.')
        # Give the screen capture exclusion filter a visible app to exclude,
        # just like the normal Stream panel. Keep it clear of the test buttons.
        import AppKit as A
        f=A.NSScreen.screens()[0].visibleFrame()
        indicator=A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            A.NSMakeRect(f.origin.x+48,f.origin.y+100,270,36),A.NSWindowStyleMaskTitled,A.NSBackingStoreBuffered,False)
        indicator.setTitle_('GlidePilot · Local display check')
        indicator.orderFrontRegardless()
        tick()
        helper=Path(__file__).resolve().parents[2]/'Helpers'/'GlidePilot Test Pad.app'
        with tempfile.TemporaryDirectory(prefix='gp-check-panels-') as tmp:
            subprocess.run(['/usr/bin/open','-n',str(helper),'--args',tmp],check=True)
            status=Path(tmp)/'status.json'
            until=time.monotonic()+10
            while not status.exists() and time.monotonic()<until: tick()
            info=json.loads(status.read_text())
            pid=info['pid']
            app=d.running.runningApplicationWithProcessIdentifier_(pid)
            if (not app or str(app.bundleIdentifier())!='local.glidepilot.verificationpad'
                or Path(str(app.bundleURL().path())).resolve()!=helper.resolve()): raise ValueError('Unknown helper')
            from display_map import DesktopMap
            from display_capture import DesktopCapture
            d.target_only=True
            did=DesktopMap(d.displays())
            if len(did.layout)<2: raise RuntimeError('Two displays required.')
            s=DesktopSource(d,did,None,True,lambda *a:None,threading.Event())
            index=s.controls.windows
            def fixtures():
                return {ref:w for ref,w in index.scan().items() if w.pid==pid and w.wid in info['windows']}
            stable=0
            previous={}
            for i in range(35):
                tick()
                rows=fixtures()
                stable=stable+1 if len(rows)==2 and rows==previous else 0
                if stable>=4: break
                previous=rows
            s.log=lambda event,**kw:log(event+' '+str(kw))
            if len(rows)!=2: raise RuntimeError('Missing fixture windows.')
            log('PASS matched both test windows. PID and app path verified.')
            if len({w.display[0] for w in rows.values()})!=2: raise RuntimeError('Fixtures on same display.')
            s.screen=DesktopCapture(d,did)
            image=s.picture()
            l,t,W,H=did.bounds
            for w in rows.values():
                i=info['windows'].index(w.wid)
                x,y,bw,bh=w.box
                r,g,b=image.getpixel((round((x+50-l)*image.width/W),round((y+bh-45-t)*image.height/H)))
                if (r-b if i==0 else b-r)<60: raise RuntimeError('Missing display marker '+str(i))
            log('PASS both markers in a single frame '+str(image.size))
            hits=[]
            for w in sorted(rows.values(),key=lambda w:info['windows'].index(w.wid)):
                i=info['windows'].index(w.wid)
                def step(kind,x=0,y=0):
                    args=dict(kind=kind,app=w.ref,x=x,y=y,text='',delta=0,risk='routine',reason='Activate the test button')
                    result=s.controls.run(args,threading.Event(),time.monotonic()+8)
                    log(result)
                    return result
                if not step('focus_window').startswith('Verified'): raise RuntimeError('Focus failed.')
                for _ in range(4): tick()
                if fixtures().get(w.ref)!=w: raise RuntimeError('Test window moved.')
                x,y,bw,bh=w.box
                # Pin the test input to the verified helper window while exercising
                # the same pixels, window stack and pointer dispatch as Live.
                import visual_loop
                s.visual=True
                cx,cy=round(1000*(x+bw/2-l)/W),round(1000*(y+bh-110-t)/H)
                first=visual_loop.snapshot(s,dict(kind='magnify',x=cx,y=cy),s.generation)
                s.view=visual_loop.snapshot(s,dict(kind='click'),s.generation,first)
                if s.view.detail is None or first.crop!=s.view.crop:
                    raise RuntimeError('Detail view did not persist.')
                log('PASS retained high resolution detail '+str(s.view.detail.size))
                d.target_only=False
                try:
                    if not step('click',round(1000*(x+bw/2-l)/W),round(1000*(y+bh-110-t)/H)).startswith('Delivered'):
                        raise RuntimeError('Visual button action failed.')
                finally:
                    s.view=None
                    d.target_only=True
                hits.append(i)
                path=Path(tmp)/'hits.json'
                for _ in range(15):
                    tick()
                    if path.exists() and json.loads(path.read_text())==hits: break
                else: raise RuntimeError('Button did not register.')
                log('PASS focus and visual button press on display '+str(w.display[0]))
            from drag_control import drag_args
            # Exercise the same tool path as Live. The only source is a private
            # intra-app drag token. Both endpoint windows must still belong to the pad.
            pair=sorted(rows.values(),key=lambda w:info['windows'].index(w.wid))
            drops=[]
            for i in (0,1):
                a,b=pair[i],pair[1-i]
                for target in (b,a,b,a):
                    result=index.perform('focus_window',target.ref,None,lambda:True)
                    if not result.startswith('Verified'):raise RuntimeError('Focus cycle failed: '+result)
                    if d.foreground()[0]!=pid or d.front_window(pid)!=(target.wid,target.box):
                        raise RuntimeError('Focus mismatch after switch.')
                log('PASS four consecutive focus switches')
                if fixtures()!=rows:raise RuntimeError('Test window moved.')
                def point(w,offset):
                    x,y,bw,bh=w.box
                    return round(1000*(x+offset-l)/W),round(1000*(y+bh-168-t)/H)
                x,y=point(a,135)
                ex,ey=point(b,285)
                s.picture()
                d.target_only=False
                try:
                    args=drag_args(dict(source=a.ref,destination=b.ref,x=x,y=y,end_x=ex,end_y=ey))
                    result=s.controls.run(args,threading.Event(),time.monotonic()+8)
                finally:d.target_only=True
                log(result)
                if not result.startswith('Delivered'):raise RuntimeError('Drag dispatch failed.')
                drops.append([i,1-i])
                path=Path(tmp)/'drops.json'
                for _ in range(24):
                    tick()
                    if path.exists() and json.loads(path.read_text())==drops:break
                else:raise RuntimeError('Native destination did not receive the token.')
                log('PASS accepted native drag from display '+str(a.display[0])+' to '+str(b.display[0]))
            # Move a whole window to the other display and back without a
            # title-bar click or changing Spaces. Verify the exact window ID.
            w=pair[0]
            for target in (pair[1],pair[0]):
                x,y,bw,bh=target.box
                args=dict(kind='move_window',app=w.ref,text='',x=round(1000*(x+bw/2-l)/W),
                          y=round(1000*(y+bh/2-t)/H),delta=0)
                if target==pair[1]:args['y']-=100
                result=s.controls.run(args,threading.Event(),time.monotonic()+6)
                log(result)
                if not result.startswith('Verified'):raise RuntimeError('Window relocation failed.')
            log('PASS moved the same window across displays and back')
            args=dict(kind='close_window',app=','.join(rows),x=0,y=0,text='',delta=0,risk='routine',reason='Close both windows')
            result=s.controls.run(args,threading.Event(),time.monotonic()+10)
            log(result)
            if not result.startswith('Verified') or fixtures(): raise RuntimeError('Change not verified.')
            log('PASS verified both closed.')
    except Exception:
        log(traceback.format_exc())
    finally: log('Finished')
