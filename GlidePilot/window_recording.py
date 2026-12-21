"""Local Mac Live clips. Pin one confirmed window or display. Never sample the composite stream."""
from dataclasses import dataclass
from fractions import Fraction
import os
from pathlib import Path
import queue
import tempfile
import threading
import time

from display_map import DesktopMap, stable
from visual_loop import focus, stack

KINDS=('record_window','record_display','recording_status','stop_recording')
FOLDER=Path.home()/'Movies'/'GlidePilot'
FPS=12


@dataclass(frozen=True)
class DisplayTarget:
    display:tuple

    @property
    def name(self):
        return f"Entire display {self.display[0]}"

    @property
    def label(self):
        did,builtin,(_,_,w,h)=self.display
        return f"{'Built-in' if builtin else 'External'} display {did} · {int(w)} × {int(h)}"


class Review:
    """In-process only. No API response, caption or tool can approve a request."""
    def __init__(self,kind,window):
        self.kind=kind
        self.target=window
        self.done=threading.Event()
        self.accepted=False

    def answer(self,yes):
        if not self.done.is_set():
            self.accepted=yes is True
            self.done.set()


def request(source,kind,window,valid,timeout=30):
    if not valid() or not source.actions:return False
    review=Review(kind,window)
    end=time.monotonic()+timeout
    outcome='interrupted'
    source.log('review.request',kind=kind,display_id=window.display[0])
    source.report('local_review',review)
    try:
        while not review.done.wait(.08):
            if not valid():return False
            if time.monotonic()>=end:
                outcome='expired'
                return False
        if not valid():return False
        if time.monotonic()>=end:
            outcome='expired'
            return False
        if not review.accepted:
            outcome='declined'
            return False
        outcome='accepted'
        if isinstance(window,DisplayTarget):
            # A display does not belong to any one app. Never activate a window.
            return valid() and stable(source.did,source.driver.displays()) and window.display in source.did.layout
        # Clicking the prompt can activate GlidePilot. Never steal focus from another app.
        d=source.driver
        if d.foreground()[0]==d.own_pid:
            if not valid():return False
            d.activate(window.pid)
            for _ in range(15):
                if d.foreground()[0]!=d.own_pid or not valid():break
                time.sleep(.04)
        return valid() and focus(d)==(window.pid,(window.wid,window.box))
    finally:
        review.answer(False)
        source.report('review_closed',review)
        source.log('review.result',kind=kind,state=outcome)


def shareable(exclude_desktop):
    import ScreenCaptureKit as sc
    response=queue.Queue()
    sc.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
        exclude_desktop,True,lambda c,e:response.put(c if e is None else None))
    content=response.get(timeout=3)
    if content is None:raise RuntimeError('Capture targets unavailable')
    return content


def capture_display(target,layer=None):
    """Use the native ID, never a display index, union of screens or front window."""
    import ScreenCaptureKit as sc
    did,_,box=target.display
    content=shareable(False)
    matches=[d for d in content.displays() if d.displayID()==did]
    if len(matches)!=1:raise RuntimeError('Display missing or ambiguous')
    excluded=[]
    if layer is not None:
        if not target.display[1] or did!=layer.did:raise RuntimeError('Wrong demo display')
        excluded=[w for w in content.windows() if w.windowID()==layer.wid
                  and w.owningApplication() and w.owningApplication().processID()==os.getpid()]
        if len(excluded)!=1:raise RuntimeError('Demo panel not found')
    selected=sc.SCContentFilter.alloc().initWithDisplay_excludingWindows_(matches[0],excluded)
    grab=frame_reader(selected,box)
    if layer is None:return grab
    return lambda:layer.composite(grab())


def capture_window(window):
    """Resolve only the approved CG window number and owning process."""
    import ScreenCaptureKit as sc
    content=shareable(True)
    matches=[w for w in content.windows() if w.windowID()==window.wid and w.isOnScreen()
             and w.owningApplication() and w.owningApplication().processID()==window.pid and w.windowLayer()==0]
    if len(matches)!=1:raise RuntimeError('Window missing')
    selected=sc.SCContentFilter.alloc().initWithDesktopIndependentWindow_(matches[0])
    return frame_reader(selected,window.box)


def frame_reader(selected,box):
    import ScreenCaptureKit as sc
    if not selected:raise RuntimeError('Capture filter unavailable')
    cfg=sc.SCStreamConfiguration.alloc().init()
    w,h=box[2:]
    scale=min(1,1920/max(w,h))
    width,height=[max(2,2*int(side*scale/2)) for side in (w,h)]
    cfg.setWidth_(width)
    cfg.setHeight_(height)
    cfg.setShowsCursor_(True)
    cfg.setPixelFormat_(0x42475241)
    def grab():
        import Quartz as q
        import objc
        from PIL import Image
        with objc.autorelease_pool():
            result=queue.Queue()
            sc.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(
                selected,cfg,lambda pic,e:result.put(pic if e is None else None))
            pic=result.get(timeout=2)
            if (pic is None or q.CGImageGetBitsPerPixel(pic)!=32 or
                    (q.CGImageGetWidth(pic),q.CGImageGetHeight(pic))!=(width,height)):
                raise RuntimeError('Invalid frame')
            data=q.CGDataProviderCopyData(q.CGImageGetDataProvider(pic))
            return Image.frombytes('RGB',(width,height),bytes(data),'raw','BGRX',q.CGImageGetBytesPerRow(pic),1)
    return grab


def encode(frames,started):
    """Atomically publish only a decodable, video-only movie with a private mode."""
    import av
    FOLDER.mkdir(parents=True,exist_ok=True,mode=0o700)
    if FOLDER.is_symlink() or FOLDER.stat().st_uid!=os.getuid():raise OSError
    with tempfile.NamedTemporaryFile(prefix='.clip-',suffix='.mp4',dir=FOLDER,delete=False) as file:
        path=Path(file.name)
    try:
        count=0
        with av.open(str(path),'w',format='mp4') as movie:
            track=movie.add_stream('libx264',rate=FPS)
            track.codec_context.pix_fmt='yuv420p'
            track.codec_context.options={'preset':'veryfast','crf':'19','tune':'zerolatency'}
            for stamp,picture in frames:
                if count==0:
                    track.codec_context.width,track.codec_context.height=picture.size
                if picture.size!=(track.codec_context.width,track.codec_context.height):raise ValueError('Frame resized')
                frame=av.VideoFrame.from_image(picture)
                frame.pts=stamp
                frame.time_base=Fraction(1,FPS)
                for packet in track.encode(frame):movie.mux(packet)
                count+=1
                if count==1:started()
            if not count:raise ValueError('No frames')
            for packet in track.encode():movie.mux(packet)
        with av.open(str(path)) as check:
            if (len(check.streams)!=1 or not check.streams.video or
                    next(check.decode(video=0),None) is None):raise ValueError('Invalid clip')
        final=FOLDER/(time.strftime('GlidePilot-%Y%m%d-%H%M%S-')+path.stem[6:]+'.mp4')
        os.link(path,final)
        return final
    finally:
        path.unlink(missing_ok=True)


class Recorder:
    def __init__(self,source):
        self.source=source
        self.thread=None
        self.stop=threading.Event()
        self.ready=threading.Event()
        self.status='Observed recording off.'
        self.target=None

    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def stop_now(self):
        self.stop.set()

    def finish(self):
        self.stop_now()
        if self.thread:self.thread.join(6)
        return 'Stopped. Recording is still finalizing. Check status.' if self.active() else self.status

    def run(self,args,valid):
        s=self.source
        if args['kind']=='recording_status':return self.status
        if args['kind']=='stop_recording':return self.finish()
        if self.active():return 'Stopped. Already recording or finishing. Check recording_status.'
        view=s.view
        if (not valid() or not s.actions or not s.approve or not view or
                view.generation!=s.generation or time.monotonic()-view.captured>12):
            return 'No recent display frame. Observe before selecting a recording target.'
        if args['kind']=='record_display':
            if not isinstance(s.did,DesktopMap) or not stable(s.did,s.driver.displays()):
                return 'Stopped. Display layout changed or unavailable.'
            matches=[row for row in s.did.layout if args['app']==f'Display {row[0]}']
            if len(matches)!=1:return 'Stopped. Select one active display by its exact ID.'
            w=DisplayTarget(matches[0])
            if not s.approve('record_display',w,valid):
                return 'Stopped. Display recording not approved. Do not retry without a new request.'
            if not valid() or not stable(s.did,s.driver.displays()) or w.display not in s.did.layout:
                return 'Stopped. Display changed. Recording did not start.'
        elif args['kind']=='record_window':
            w=s.controls.windows.resolve(args['app'],lambda *_:False)
            if (not w or w.pid==s.driver.own_pid or not s.driver.input_allowed(w.pid)
                    or view.keyboard!=(w.pid,(w.wid,w.box)) or focus(s.driver)!=view.keyboard
                    or (w.pid,w.wid,0,w.box) not in view.rows):
                return 'Focus changed. Observe the intended front window and check its reference.'
            if not s.approve('record',w,valid):
                return 'Stopped. Recording not approved or target changed. Do not retry without a new request.'
            if not valid() or focus(s.driver)!=view.keyboard or not s.driver.input_allowed(w.pid):
                return 'Focus changed. Recording did not start.'
        else:return 'Stopped. Unknown recording target.'
        return self.start_verified(w,valid)

    def rehearsal(self,did,valid):
        # No model, microphone, Live stream or window control. Use the same
        # confirmation, display filter, encoder and stop path as a Live clip.
        s=self.source
        matches=[row for row in s.did.layout if row[0]==did and row[1]]
        if self.active() or not valid() or len(matches)!=1 or not stable(s.did,s.driver.displays()):
            return 'Stopped. Check the built-in display.'
        w=DisplayTarget(matches[0])
        if not s.approve('record_display',w,valid):
            return 'Stopped. Recording cancelled.'
        if not valid() or not stable(s.did,s.driver.displays()):
            return 'Stopped. Display changed.'
        return self.start_verified(w,valid)

    def start_verified(self,w,valid):
        self.target=w
        self.status='Observed recording starting. Not yet verified.'
        self.stop.clear()
        self.ready.clear()
        self.thread=threading.Thread(target=self.worker,name='GlidePilot local recording',daemon=False)
        self.thread.start()
        deadline=time.monotonic()+6
        while not self.ready.wait(.05):
            if not valid() or time.monotonic()>=deadline:
                self.finish()
                return 'Stopped. Recording start interrupted. Check recording_status.'
        return self.status

    def same_target(self):
        w,s=self.target,self.source
        if s.closed or s.stop.is_set() or self.stop.is_set() or not stable(s.did,s.driver.displays()):
            return False
        if isinstance(w,DisplayTarget):return w.display in s.did.layout
        return (w.pid,w.wid,0,w.box) in stack(s.driver)

    def frames(self,grab):
        start=time.monotonic()
        stamp=0
        while self.same_target():
            image=grab()
            if not self.same_target():break
            yield stamp,image
            stamp=max(stamp+1,round((time.monotonic()-start)*FPS))
            if self.stop.wait(max(0,start+stamp/FPS-time.monotonic())):break

    def worker(self):
        s,w=self.source,self.target
        display=isinstance(w,DisplayTarget)
        kind='record_display' if display else 'record_window'
        def started():
            description=w.name if display else f'{w.ref} on display {w.display[0]}'
            self.status=f'Verified recording video only for {description}.'
            s.log('recording.state',kind=kind,state='recording',display_id=w.display[0])
            s.report('recording',w.name)
            self.ready.set()
        try:
            if not self.same_target():raise RuntimeError('Recording target changed')
            layer=getattr(s,'demo_layer',None)
            if display and layer is not None and w.display[1] and w.display[0]==layer.did:
                grab=capture_display(w,layer)
            else:grab=capture_display(w) if display else capture_window(w)
            if not self.same_target() or (not display and focus(s.driver)!=(w.pid,(w.wid,w.box))):
                raise RuntimeError('Recording target changed')
            path=encode(self.frames(grab),started)
            self.status='Verified recording stopped. Saved video only to ~/Movies/GlidePilot/'+path.name
            s.log('recording.state',kind=kind,state='saved',display_id=w.display[0])
        except Exception as exc:
            self.status='Stopped. Unable to verify a saved recording. Check the target, Movies folder and screen permission.'
            s.log('recording.state',kind=kind,state='failed',exc=exc)
        finally:
            s.report('recording',None)
            s.report('clip_result',self.status)
            self.ready.set()
