"""Mac-only, passive presentation window. All AppKit work stays on the UI thread."""
import time

WIDTH, HEIGHT = 332, 154
MARGIN = 18
MENU = 'Demo mode · Built-in display'
TEST = 'Test demo recording…'
CORNERS = ('Top right', 'Top left', 'Bottom right', 'Bottom left')


def position(frame, visible, corner):
    """Cocoa points, including displays to the left of or above the primary."""
    if corner not in CORNERS:raise ValueError('Unknown corner')
    x,y,w,h=visible
    if w<WIDTH+2*MARGIN or h<HEIGHT+2*MARGIN:raise ValueError('Display too small')
    # Keep the top edge stable when full-screen mode hides the menu bar.
    top=min(y+h,frame[1]+frame[3]-42)
    return (round(x+MARGIN if corner.endswith('left') else x+w-WIDTH-MARGIN),
            round(max(y+MARGIN,top-HEIGHT-MARGIN) if corner.startswith('Top') else y+MARGIN))


def builtin():
    import AppKit as A, Quartz as q
    screens=[(int(s.deviceDescription()['NSScreenNumber']),s) for s in A.NSScreen.screens()]
    matches=[(did,s) for did,s in screens if q.CGDisplayIsBuiltin(did)]
    if len(matches)!=1:raise ValueError('A single built-in display is required')
    return matches[0]


def short(text,limit):
    line=' '.join(text.split())
    return '…'+line[-(limit-1):] if len(line)>limit else line


class VideoLayer:
    """Publish immutable snapshots from AppKit to the video thread."""
    def __init__(self,did,wid):
        self.did,self.wid=did,wid
        self.snapshot=None

    def composite(self,image):
        snapshot=self.snapshot
        if snapshot is None:return image
        tile,x,y,w,h=snapshot
        sx,sy=image.width/w,image.height/h
        size=(round(WIDTH*sx),round(HEIGHT*sy))
        if size!=tile.size:tile=tile.resize(size)
        image.paste(tile,(round(x*sx),round(y*sy)),tile)
        return image


class DemoPanel:
    def __init__(self,corner):
        import AppKit as A
        import visual_loop
        self.did,screen=builtin()
        self.corner=corner
        self.last_check=0
        self.last_values=None
        mask=A.NSWindowStyleMaskBorderless | A.NSWindowStyleMaskNonactivatingPanel
        self.window=w=A.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            A.NSMakeRect(*self.origin(screen),WIDTH,HEIGHT),mask,A.NSBackingStoreBuffered,False)
        w.setReleasedWhenClosed_(False)
        w.setTitle_('GlidePilot Demo')
        w.setHidesOnDeactivate_(False)
        w.setFloatingPanel_(True)
        w.setBecomesKeyOnlyIfNeeded_(True)
        w.setIgnoresMouseEvents_(True)
        w.setExcludedFromWindowsMenu_(True)
        w.setAnimationBehavior_(A.NSWindowAnimationBehaviorNone)
        self.level=A.NSFloatingWindowLevel+1
        self.behavior=(A.NSWindowCollectionBehaviorCanJoinAllSpaces |
                       A.NSWindowCollectionBehaviorFullScreenAuxiliary |
                       A.NSWindowCollectionBehaviorCanJoinAllApplications |
                       A.NSWindowCollectionBehaviorStationary |
                       A.NSWindowCollectionBehaviorIgnoresCycle)
        w.setCollectionBehavior_(self.behavior)
        w.setLevel_(self.level)
        w.setOpaque_(False)
        w.setBackgroundColor_(A.NSColor.clearColor())
        w.setHasShadow_(True)
        body=w.contentView()
        body.setWantsLayer_(True)
        def color(value):
            return A.NSColor.colorWithSRGBRed_green_blue_alpha_(
                *(int(value[i:i+2],16)/255 for i in (0,2,4)),1)
        self.mint=color('68e5c6')
        self.red=color('ff928a')
        ink=color('eff5fa')
        muted=color('afc2d5')
        layer=body.layer()
        layer.setBackgroundColor_(color('101722').CGColor())
        layer.setCornerRadius_(16)
        layer.setBorderWidth_(1)
        layer.setBorderColor_(color('395567').CGColor())
        def label(x,y,width,height,size,shade,bold=False,value=''):
            v=A.NSTextField.labelWithString_(value)
            v.setFrame_(A.NSMakeRect(x,HEIGHT-y-height,width,height))
            v.setFont_((A.NSFont.boldSystemFontOfSize_ if bold else A.NSFont.systemFontOfSize_)(size))
            v.setTextColor_(shade)
            v.setLineBreakMode_(A.NSLineBreakByTruncatingTail)
            v.setSelectable_(False)
            body.addSubview_(v)
            return v
        label(16,12,116,23,17,self.mint,True,'◢  GlidePilot')
        self.meter=label(137,14,66,18,12,self.mint,True)
        self.badge=label(201,14,115,18,11,self.mint,True)
        self.badge.setAlignment_(A.NSTextAlignmentRight)
        label(16,45,60,17,10,muted,True,'YOU')
        self.input=label(76,42,240,21,13,ink)
        label(16,73,60,17,10,self.mint,True,'PILOT')
        self.output=label(76,70,240,21,13,ink)
        for v in (self.input,self.output):
            v.setLineBreakMode_(A.NSLineBreakByTruncatingHead)
        self.activity=label(16,101,300,19,12,muted)
        self.status=label(16,123,300,19,12,self.mint,True)
        self.render('Muted',0,'','','Built-in display',False)
        w.orderFrontRegardless()
        visual_loop.passive_panel=int(w.windowNumber())
        self.video=VideoLayer(self.did,visual_loop.passive_panel)
        self.cached_values=None

    def publish(self):
        # A Space animation translates the actual NSPanel, even with Stationary.
        # Rasterize only our own view at its intended position on the main thread.
        import AppKit as A
        import io
        from PIL import Image
        from panel_recovery import bounds
        if A.NSApplication.sharedApplication().isHidden():
            self.video.snapshot=None
            return
        did,screen=builtin()
        if did!=self.did:raise ValueError('Display changed')
        left,bottom,width,height=bounds(screen.frame())
        x,y=self.origin(screen)
        if self.cached_values!=self.last_values:
            view=self.window.contentView()
            view.displayIfNeeded()
            bitmap=view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
            view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(),bitmap)
            data=bitmap.representationUsingType_properties_(A.NSBitmapImageFileTypePNG,{})
            with Image.open(io.BytesIO(bytes(data))) as image:
                self.tile=image.convert('RGBA').resize((WIDTH,HEIGHT),Image.Resampling.LANCZOS)
            self.cached_values=self.last_values
        self.video.snapshot=(self.tile,x-left,bottom+height-y-HEIGHT,width,height)
        return self.video

    def origin(self,screen):
        from panel_recovery import bounds
        return position(bounds(screen.frame()),bounds(screen.visibleFrame()),self.corner)

    def render(self,status,level,heard,reply,action,recording):
        values=(status,min(8,max(0,int(level*16))),heard,reply,action,recording)
        if self.last_values==values:return
        self.last_values=values
        self.meter.setStringValue_('▮'*values[1])
        self.badge.setTextColor_(self.red if recording else self.mint)
        self.badge.setStringValue_('● REC   VIDEO' if recording else 'DEMO')
        self.input.setStringValue_(short(heard,32) or '—')
        self.output.setStringValue_(short(reply,32) or '—')
        self.activity.setStringValue_(short(action,43) or 'Built-in display')
        self.status.setStringValue_(short(status,40))

    def maintain(self,force=False):
        """Never activate the app, take focus or switch desktops to repair the panel."""
        import AppKit as A
        now=time.monotonic()
        if not force and now-self.last_check<.25:return False
        self.last_check=now
        did,screen=builtin()
        if did!=self.did:raise ValueError('Built-in display changed')
        w=self.window
        if A.NSApplication.sharedApplication().isHidden():return False
        pos=self.origin(screen)
        moved=tuple(w.frame().origin)!=pos
        if moved:w.setFrameOrigin_(pos)
        changed=w.level()!=self.level or w.collectionBehavior()!=self.behavior
        if changed:
            w.setCollectionBehavior_(self.behavior)
            w.setLevel_(self.level)
        if (force or changed or moved or not w.isVisible() or not w.isOnActiveSpace()
                or not w.occlusionState() & A.NSWindowOcclusionStateVisible):
            w.orderFrontRegardless()
            return True
        return False

    def close(self):
        import visual_loop
        self.video.snapshot=None
        visual_loop.passive_panel=None
        self.window.orderOut_(None)
        self.window.close()
