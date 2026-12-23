"""Parallel ScreenCaptureKit snapshots in one media frame, with no disk capture."""
import threading,queue,time,os
from PIL import Image
from display_map import DesktopMap,stable
from live_api import LiveError

class DesktopCapture:
    def __init__(self,driver,scope):
        import ScreenCaptureKit as sc
        import Quartz as q
        self.driver,self.scope=driver,scope
        self.lock=threading.Lock()
        if not q.CGPreflightScreenCaptureAccess():
            raise LiveError('Screen recording access is required.')
        self.validate()
        result=queue.Queue()
        sc.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            False,True,lambda content,err:result.put(content if err is None else None))
        try: content=result.get(timeout=4)
        except queue.Empty: content=None
        if content is None: raise LiveError('Desktop capture is unavailable.')
        available={int(d.displayID()):d for d in content.displays()}
        exclude=[a for a in content.applications() if a.processID()==os.getpid()]
        if not exclude: raise LiveError('Cannot exclude GlidePilot from capture.')
        self.streams={}
        for item in scope.layout:
            did=item[0]
            if did not in available: raise LiveError('Display changed. Sharing ended.')
            view=sc.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(available[did],exclude,[])
            cfg=sc.SCStreamConfiguration.alloc().init()
            left,top,right,bottom=scope.tile(item)
            cfg.setWidth_(max(2,right-left))
            cfg.setHeight_(max(2,bottom-top))
            cfg.setShowsCursor_(True)
            cfg.setPixelFormat_(0x42475241)
            self.streams[did]=(view,cfg)

    def validate(self):
        if not stable(self.scope,self.driver.displays()):
            raise LiveError('Display changed. Sharing ended.')

    def get(self, *, show_cursor=True):
        return self._capture(None, show_cursor)[0]

    def get_detail(self,crop, *, show_cursor=True):
        return self._capture(crop, show_cursor)

    def _capture(self,crop,show_cursor):
        import objc, Quartz as q, ScreenCaptureKit as sc
        with self.lock,objc.autorelease_pool():
            self.validate()
            pending=queue.Queue()
            def callback(did):
                def done(pic,err):
                    pending.put((did,pic if err is None else None))
                return done
            end=time.monotonic()+3
            detail_tiles=regions(self.scope,crop) if crop else {}
            configs=[]
            for did,(view,cfg) in self.streams.items():
                if did in detail_tiles or not show_cursor:
                    # Capture one pixel per Mac point before making the small
                    # overview. The close-up and the hit check use the same instant.
                    # Cursor-free comparisons must never mutate the shared config.
                    if did in detail_tiles:
                        _,_,width,height=detail_tiles[did]
                    else:
                        width,height=cfg.width(),cfg.height()
                    cfg=sc.SCStreamConfiguration.alloc().init()
                    cfg.setWidth_(int(width))
                    cfg.setHeight_(int(height))
                    cfg.setShowsCursor_(show_cursor)
                    cfg.setPixelFormat_(0x42475241)
                    configs.append(cfg)
                sc.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(view,cfg,callback(did))
            tiles={}
            for _ in self.streams:
                try: did,pic=pending.get(timeout=max(0,end-time.monotonic()))
                except queue.Empty: raise LiveError('A display did not respond. Sharing ended.')
                if pic is None or q.CGImageGetBitsPerPixel(pic)!=32:
                    raise LiveError('Display capture failed. Check Screen Recording access and the display.')
                pixels=q.CGDataProviderCopyData(q.CGImageGetDataProvider(pic))
                size=q.CGImageGetWidth(pic),q.CGImageGetHeight(pic)
                tiles[did]=Image.frombytes('RGB',size,bytes(pixels),'raw','BGRX',q.CGImageGetBytesPerRow(pic),1)
            self.validate()
            return self.scope.compose(tiles), (detail_image(self.scope,crop,tiles) if crop else None)


def region(scope,crop):
    x,y,w,h=crop
    l,t,W,H=scope.bounds
    return round(l+x*W/1000),round(t+y*H/1000),round(l+(x+w)*W/1000),round(t+(y+h)*H/1000)


def regions(scope,crop):
    l,t,r,b=region(scope,crop)
    return {i:box for i,_,box in scope.layout
            if box[0]<r and box[1]<b and box[0]+box[2]>l and box[1]+box[3]>t}


def detail_image(scope,crop,tiles):
    l,t,r,b=region(scope,crop)
    output=Image.new('RGB',(r-l,b-t),(22,25,32))
    for did,(x,y,w,h) in regions(scope,crop).items():
        tile=tiles[did]
        size=round(w),round(h)
        if tile.size!=size:tile=tile.resize(size,Image.Resampling.BILINEAR)
        output.paste(tile,(round(x-l),round(y-t)))
    return output
