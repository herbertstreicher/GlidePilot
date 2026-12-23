"""In-memory visual observations and coordinate input for the live desktop."""
from __future__ import annotations
import base64
import io
import json
import time
from dataclasses import dataclass, field
from PIL import Image, ImageChops
from desktop import contains, window_box, spans
from display_map import DesktopMap, pointer

POINTERS = ('click','middle_click','double_click','right_click','scroll','point')
passive_panel = None  # Only the noninteractive Mac demo surface, never the controls.
MAX_MESSAGE = 60000  # serialize the entire data channel event before enforcing this limit


def output_event(call_id, text, jpeg=None):
    content = text
    if jpeg:
        url = 'data:image/jpeg;base64,' + base64.b64encode(jpeg).decode('ascii')
        content = [dict(type='input_text', text=text),
                   dict(type='input_image', image_url=url, detail='high')]
    return {'type':'response.item.create', 'item':dict(type='function_call_output',
            call_id=call_id, output=content)}


def image_event(identity, text, image, *, limit=MAX_MESSAGE):
    # The data channel has a smaller message budget than the video connection.
    # Resize only the transmission copy. The hit check retains original pixels.
    budget = limit - len(json.dumps(output_event(identity,text,b'x'))) - 8
    for width in (1536,1152,896,672,480,320):
        tile = image
        if max(image.size)>width:
            ratio = width / max(image.size)
            tile = image.resize(tuple(max(1,round(v*ratio)) for v in image.size), Image.Resampling.LANCZOS)
        for quality in (80,53):
            buf = io.BytesIO()
            tile.convert('RGB').save(buf,format='JPEG',quality=quality)
            if 4*((buf.tell()+2)//3) <= budget:
                event = output_event(identity,text,buf.getvalue())
                if len(json.dumps(event))<=limit:
                    return event
    return None


def stack(d):
    if getattr(d,'platform',None)=='windows':
        return d.window_stack()
    # GlidePilot is omitted from the stream but must occlude input underneath it.
    return tuple((int(w['kCGWindowOwnerPID']),int(w['kCGWindowNumber']),
                  int(w['kCGWindowLayer']),window_box(w))
                 for w in d.windows() if w.get('kCGWindowAlpha',1)>0
                 and not (w['kCGWindowNumber']==passive_panel and w['kCGWindowOwnerPID']==d.own_pid))


def hit(rows, pos, display, d):
    dock = False
    for pid,wid,layer,box in rows:
        if not contains(box,pos):
            continue
        if pid==d.own_pid:
            return None
        # macOS can place a transparent desktop-sized Dock layer above windows.
        if layer==20 and box==display[2] and d._dock_layer(
                dict(kCGWindowLayer=layer,kCGWindowOwnerPID=pid,
                     kCGWindowBounds=dict(zip(('X','Y','Width','Height'),box))),display):
            dock=True
            continue
        if dock and not d._hit_target(pid,pos):
            return None
        return pid,wid,layer,box
    return None


def focus(d):
    pid,_=d.foreground()
    if not pid or pid==d.own_pid:
        return None
    try:
        return pid,d.front_window(pid)
    except RuntimeError:
        return pid,None


@dataclass(frozen=True)
class View:
    generation: int
    pixels: Image.Image
    rows: tuple
    keyboard: tuple | None
    crop: tuple | None = None
    detail: Image.Image | None = None
    targets: tuple = ()
    captured: float = field(default_factory=time.monotonic, compare=False)

    def mapped(self, args):
        if not self.crop or args['kind'] not in POINTERS:
            raise ValueError('No active detail')
        x,y,w,h=self.crop
        return dict(args, app='Screen',
                    x=min(x+w-1,x+round(args['x']*w/1000)),
                    y=min(y+h-1,y+round(args['y']*h/1000)))

    def render(self):
        if self.detail is not None:return self.detail
        if not self.crop:
            return self.pixels
        x,y,w,h=self.crop
        W,H=self.pixels.size
        return self.pixels.crop((round(x*W/1000),round(y*H/1000),
                                 round((x+w)*W/1000),round((y+h)*H/1000)))


def changed_pixels(previous, current):
    a,b=previous.render(),current.render()
    if a.size!=b.size:return None
    # Visual evidence for the model. This never approves, blocks or repeats input.
    return sum(ImageChops.difference(a,b).convert("L").histogram()[20:])


def combined_event(identity, text, view):
    """Keep Detail as the sole active view. Overview is context only."""
    main = image_event(identity, text, view.render(), limit=39000)
    if main:
        overview = image_event(identity, '', view.pixels, limit=20000)
        if overview:
            content = main['item']['output']
            content.append(dict(type='input_text', text=(
                'Read-only overview from the same capture. The first image remains the active Detail. '
                'Use its Detail coordinates, never coordinates relative to this overview.')))
            content.append(overview['item']['output'][1])
            if len(json.dumps(main)) <= MAX_MESSAGE:
                return main
    return image_event(identity, text, view.render())


def selected_crop(scope,args,generation,previous):
    if args['kind']=='magnify':
        # Keep small type legible even on a very wide pair of displays.
        W,H=scope.bounds[2:]
        w,h=min(300,round(1000000/W)),min(400,round(560000/H))
        return max(0,min(1000-w,args['x']-w//2)),max(0,min(1000-h,args['y']-h//2)),w,h
    if previous and previous.generation==generation and args['kind'] not in ('observe','open_app','open_url','focus_window','move_window','file_open','file_reveal'):
        return previous.crop
    return None


def desktop_changed(a,b):
    """A wider view may contain results even when the zoomed field is unchanged."""
    return a.pixels.size!=b.pixels.size or ImageChops.difference(a.pixels,b.pixels).getbbox() is not None


def same_region(a,b):
    # Ignore unrelated changes on other displays when checking a close-up.
    if (a.generation,a.crop,a.keyboard)!=(b.generation,b.crop,b.keyboard):return False
    x,y=a.render(),b.render()
    return x.size==y.size and ImageChops.difference(x,y).getbbox() is None


def same_view(a,b):
    # A thresholded pixel count alone can miss a small label or focus change.
    if (a.generation,a.crop,a.rows,a.keyboard)!=(b.generation,b.crop,b.rows,b.keyboard):
        return False
    def equal(x,y):
        return x.size==y.size and ImageChops.difference(x,y).getbbox() is None
    return not desktop_changed(a,b) and (not a.crop or equal(a.render(),b.render()))


def window_crop(scope,keyboard):
    if not keyboard or not keyboard[1]:
        return None
    x,y,w,h=scope.normalized(keyboard[1][1])
    if x<0 or y<0 or x+w>1000 or y+h>1000 or min(w,h)<1 or w*h>700000:
        return None
    return x,y,w,h


def snapshot(source, args, generation, previous=None, *, focus_window=False, show_cursor=True):
    """Capture after input. A later video frame cannot replace the basis of a click."""
    from display_capture import DesktopCapture
    d=source.driver
    crop=selected_crop(source.did,args,generation,previous)
    def capture():
        if not show_cursor and isinstance(source.screen,DesktopCapture):
            if crop:
                return source.screen.get_detail(crop,show_cursor=False)
            return source.screen.get(show_cursor=False),None
        if crop and (isinstance(source.screen,DesktopCapture) or getattr(d,'platform',None)=='windows'):
            return source.screen.get_detail(crop)
        return source.screen.get(),None
    rows=stack(d)
    keyboard=focus(d)
    if focus_window:
        crop=window_crop(source.did,keyboard)
    image,detail=capture()
    after=stack(d)
    if rows!=after or keyboard!=focus(d):
        rows=after
        keyboard=focus(d)
        if focus_window:crop=None
        image,detail=capture()
    return View(generation,image,rows,keyboard,crop,detail)


def mouse(source,a,valid,same_patch,ax_context,expected=None):
    """An ordinary global mouse action, including activation clicks and popup menus."""
    d=source.driver
    view=source.view
    if not view or view.generation!=source.generation:
        return 'No recent display frame. Use observe first.'
    if not isinstance(source.did,DesktopMap) or not d.input_allowed() or getattr(d,'target_only',False):
        return 'No action authorized. Full control is required.'
    display,pos=pointer(source.did,d.displays(),a)
    if not display:
        return 'Position is in a display gap. Look again.'
    target=hit(view.rows,pos,display,d)
    if not target:
        return 'Covered or missing target. Check for a panel or use a system surface.'
    pid,wid,layer,box=target
    if expected is not None and (pid,wid)!=expected:
        return 'Covered or different window at point. Check the new image.'
    if layer==0 and d.separate_spaces and spans(source.did.layout,box):
        return 'Covered by separate Spaces. Use move_window first.'
    if not d.input_allowed(pid):
        if getattr(d,'platform',None)=='windows':return 'No action authorized.'
        source.log('access.check',reason='target_access',control=True)
        return 'Target blocked. Full Mac control is granted but macOS did not authorize this specific target. Do not retry blindly.'
    chat_click=False
    direct=getattr(source,"model_chat",False) is True
    if a.kind in ('click','double_click','middle_click','right_click') and getattr(d,'platform',None)!='windows':
        from chat_route import chat_app, ROUTE
        chat_click=chat_app(d,pid)
        if chat_click and not direct and source.controls.chat.locks(pid):return ROUTE
    def unchanged():
        if not valid() or hit(stack(d),pos,display,d)!=target:return False
        role,sub,name=ax_context(d,pid,pos)
        if chat_click and not direct and name.strip().casefold().startswith(('send','submit')):return False
        return 'secure' not in sub.lower()
    if not unchanged():
        return 'Covered, protected or changed target. Check the new image.'
    # Use matching capture scales. Comparing the native detail overview with
    # a video-scaled snapshot can misclassify unchanged glyphs as movement.
    fresh=source.screen.get_detail(view.crop)[0] if view.detail is not None else source.screen.get()
    if not same_patch(view.pixels,fresh,a):
        return 'The visible target changed. No input sent.'
    if getattr(d,'platform',None)=='windows':
        source.log('input.target',kind=a.kind,display_id=display[0],target='visual')
        source.log('input.sending',kind=a.kind)
        if not d.send_pointer(a,pos,unchanged):
            return 'Stopped. Target changed or cancelled. Check for partial effects.'
        source.log('input.sent',kind=a.kind)
        return 'Delivered '+a.kind+'. Check the result.'
    q=d.q
    right=a.kind=='right_click'
    middle=a.kind=='middle_click'
    button=q.kCGMouseButtonCenter if middle else q.kCGMouseButtonRight if right else q.kCGMouseButtonLeft
    def make(kind,count=1):
        event=q.CGEventCreateMouseEvent(None,kind,pos,button)
        if event is None: raise RuntimeError('Unable to create input event.')
        q.CGEventSetIntegerValueField(event,q.kCGMouseEventClickState,count)
        return event
    def post(event):
        if event is None: raise RuntimeError('Unable to create input event.')
        q.CGEventPost(q.kCGHIDEventTap,event)
    if not unchanged():return 'Covered or changed target. Observe again.'
    if not valid(): return 'Cancelled.'
    source.log('input.target',kind=a.kind,display_id=display[0],target='visual')
    source.log('input.sending',kind=a.kind)
    post(make(q.kCGEventMouseMoved))
    if a.kind!='point':
        time.sleep(.045)
        if a.kind=='scroll':
            if not unchanged():return 'Covered or changed after hover. Look again.'
            if not valid():return 'Cancelled.'
            post(q.CGEventCreateScrollWheelEvent(None,q.kCGScrollEventUnitLine,1,a.delta))
        else:
            for i in range(1,3 if a.kind=='double_click' else 2):
                down=make(q.kCGEventOtherMouseDown if middle else q.kCGEventRightMouseDown if right else q.kCGEventLeftMouseDown,i)
                up=make(q.kCGEventOtherMouseUp if middle else q.kCGEventRightMouseUp if right else q.kCGEventLeftMouseUp,i)
                if not unchanged():
                    return 'Stopped. Target changed before the next press. Check for partial effects.'
                if not valid():return 'Cancelled.'
                if chat_click and direct and i==1:source.controls.chat.direct(source,pid,a.kind)
                post(down)
                post(up)  # a delivered press must always have its matching release
                if i==1 and a.kind=='double_click':time.sleep(.065)
    if chat_click and a.kind=='click':
        source.controls.chat.last_click=(source.generation,pid,wid,time.monotonic(),a.x,a.y)
    source.log('input.sent',kind=a.kind)
    return 'Delivered '+a.kind+'. Inspect the result. A first click may only activate a window.'


def initial_view(source, args, generation, current, samples):
    """Bind first Screen coordinates to a new local observation.

    Require two stable pre-delegation images, identical target owners, a
    fresh capture, then the normal independent visual.mouse preflight.
    Never use the stream alone to dispatch an input or infer text focus.
    """
    from mac_actions import validate, same_patch
    if not source.visual or not current() or len(samples)!=2:
        return None
    if source.delegated_at is None or time.monotonic()-source.delegated_at>6:
        return None
    first,last=samples
    if not (0 < last[0]-first[0] < .55 and 0 <= source.delegated_at-last[0] < .5):
        return None
    steps=[a for a,_ in args['groups']] if args['kind']=='sequence' else [args]
    points=[a for a in steps if a['kind'] in POINTERS]
    if not points or steps[0]['kind'] not in ('focus_window',*POINTERS):
        return None
    if any(a['app']!='Screen' for a in points):
        return None
    fresh=snapshot(source,dict(kind='observe'),generation)
    for step in points:
        if not current():return None
        action=validate(step)
        display,pos=pointer(source.did,source.driver.displays(),action)
        if not display:return None
        target=hit(fresh.rows,pos,display,source.driver)
        if not target or target[2]!=0:return None
        for _,image,rows in samples:
            if (hit(rows,pos,display,source.driver)!=target or
                    not same_patch(image,fresh.pixels,action)):
                return None
    return fresh if current() else None
