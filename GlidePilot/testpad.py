"""A local macOS scratch form. Only its own content view is rendered for the test."""
import os, sys, json
from pathlib import Path
import AppKit as A
from Foundation import NSObject, NSMakeRect as rect, NSTimer
import tempfile
cache=Path(sys.argv[2]).resolve()
if (cache.parent != Path(tempfile.gettempdir()).resolve() or not cache.name.startswith("gp-check-")
        or not cache.is_dir() or cache.stat().st_uid != os.getuid() or list(cache.iterdir())):
    raise SystemExit("Start the test pad from GlidePilot.")
def color(r,g,b):
    return A.NSColor.colorWithSRGBRed_green_blue_alpha_(r/255,g/255,b/255,1)
ink=color(24,46,73)
slate=color(67,92,118)
green=color(0,117,93)

import objc
# The diagnostic transfers a private test token, never a file or the general pasteboard.
TOKEN='local.glidepilot.motion.sample'
class DragTile(A.NSView,protocols=[objc.protocolNamed('NSDraggingSource')]):
    def drawRect_(self,dirty):
        A.NSColor.whiteColor().setFill()
        A.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(self.bounds(),8,8).fill()
        A.NSString.stringWithString_('Drag me' if self.origin else 'Drop here').drawAtPoint_withAttributes_(
            (18,10),{A.NSFontAttributeName:A.NSFont.boldSystemFontOfSize_(14),
                     A.NSForegroundColorAttributeName:ink})
    def acceptsFirstMouse_(self,event):return True
    def mouseDown_(self,event):
        self.started=False
    def mouseDragged_(self,event):
        if not self.origin or self.started:return
        self.started=True
        writer=A.NSPasteboardItem.alloc().init()
        writer.setString_forType_(str(self.number),TOKEN)
        item=A.NSDraggingItem.alloc().initWithPasteboardWriter_(writer)
        image=A.NSImage.imageNamed_(A.NSImageNameFolder)
        item.setDraggingFrame_contents_(rect(36,3,32,32),image)
        self.beginDraggingSessionWithItems_event_source_([item],event,self)
    def draggingSession_sourceOperationMaskForDraggingContext_(self,session,context):
        return A.NSDragOperationCopy if context==A.NSDraggingContextWithinApplication else A.NSDragOperationNone
    def draggingEntered_(self,info):
        return A.NSDragOperationCopy if info.draggingSource() and not self.origin else A.NSDragOperationNone
    def prepareForDragOperation_(self,info):
        return True
    def performDragOperation_(self,info):
        if self.origin or not isinstance(info.draggingSource(),DragTile):return False
        token=info.draggingPasteboard().stringForType_(TOKEN)
        if token!=str(1-self.number) or not cache.exists():return False
        self.received.append([int(token),self.number])
        (cache/'drop.tmp').write_text(json.dumps(self.received))
        (cache/'drop.tmp').replace(cache/'drops.json')
        return True

class Form(NSObject):
    def applicationDidFinishLaunching_(self,notification):
        if cache.name.startswith('gp-check-inbox-'):
            from sample_inbox import show
            show(self)
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(0.12,self,'inbox:',None,True)
            return
        panels=cache.name.startswith('gp-check-panels-')
        if panels or cache.name.startswith('gp-check-windows-'):
            self.hits=[]
            self.received=[]
            self.fixture=[]
            self.windows=[]
            frame=A.NSScreen.screens()[0].visibleFrame()
            for i in range(2):
                loc=rect(frame.origin.x+65+i*160,frame.origin.y+95+i*80,420,220)
                if panels:
                    if len(A.NSScreen.screens())<2: A.NSApp.terminate_(None); return
                    f=A.NSScreen.screens()[i].visibleFrame()
                    loc=rect(f.origin.x+(f.size.width-420)/2,f.origin.y+(f.size.height-220)/2,420,220)
                w=A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                    loc,
                    A.NSWindowStyleMaskTitled|A.NSWindowStyleMaskClosable,A.NSBackingStoreBuffered,False)
                w.setTitle_('GlidePilot temporary window '+str(i+1))
                w.setReleasedWhenClosed_(False)
                if panels:
                    w.setBackgroundColor_(color(*[(218,51,53),(28,74,226)][i]))
                    button=A.NSButton.alloc().initWithFrame_(rect(90,80,240,60))
                    button.setTitle_('Test display '+str(i+1))
                    button.setTag_(i)
                    button.setTarget_(self)
                    button.setAction_('panelHit:')
                    w.contentView().addSubview_(button)
                    for origin,x in [(True,80),(False,230)]:
                        tile=DragTile.alloc().initWithFrame_(rect(x,149,110,38))
                        tile.origin=origin
                        tile.number=i
                        tile.received=self.received
                        if not origin:tile.registerForDraggedTypes_([TOKEN])
                        w.contentView().addSubview_(tile)
                self.fixture.append(w)
                w.makeKeyAndOrderFront_(None)
                if panels: w.setFrameOrigin_(loc.origin)
                self.windows.append(int(w.windowNumber()))
            if panels: A.NSApp.activateIgnoringOtherApps_(True)
            (cache/'info.tmp').write_text(json.dumps(dict(pid=os.getpid(),windows=self.windows)))
            (cache/'info.tmp').replace(cache/'status.json')
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(0.3,self,'watch:',None,True)
            return
        self.window=A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect(0,0,780,510),A.NSWindowStyleMaskTitled|A.NSWindowStyleMaskClosable,
            A.NSBackingStoreBuffered,False)
        self.window.setTitle_("GlidePilot Test Pad")
        self.window.setAppearance_(A.NSAppearance.appearanceNamed_(A.NSAppearanceNameAqua))
        self.window.setBackgroundColor_(color(244,248,252))
        self.window.setReleasedWhenClosed_(False)
        self.window.setLevel_(A.NSFloatingWindowLevel)
        self.view=self.window.contentView()
        self.page='start'
        self.events=[]
        self.keystrokes=0
        def count_keys(event):
            if event.window()==self.window and self.field and self.field.currentEditor() is not None:
                self.keystrokes+=1
            return event
        self.monitor=A.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(A.NSEventMaskKeyDown,count_keys)
        self.render()
        self.window.center()
        self.window.makeKeyAndOrderFront_(None)
        A.NSApp.activateIgnoringOtherApps_(True)
        self.record_('Opened')
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(0.3,self,'snapshot:',None,True)
    def label_text_size_color_(self,box,s,n,c):
        v=A.NSTextField.labelWithString_(s)
        v.setFrame_(box)
        v.setFont_(A.NSFont.systemFontOfSize_weight_(n,0.25 if n>25 else 0.1))
        v.setTextColor_(c)
        self.view.addSubview_(v)
        return v
    def button_title_action_(self,box,title,action):
        b=A.NSButton.buttonWithTitle_target_action_(title,self,action)
        b.setBezelStyle_(A.NSBezelStyleRegularSquare)
        b.setFont_(A.NSFont.systemFontOfSize_(21))
        b.setFrame_(box)
        self.view.addSubview_(b)
        return b
    def render(self):
        for v in list(self.view.subviews()):
            v.removeFromSuperview()
        lab=self.label_text_size_color_
        lab(rect(52,435,680,31),"GLIDEPILOT    /    LOCAL TEST PAD",17,green)
        lab(rect(52,35,690,32),"Temporary workspace   •   Nothing is saved or sent by this form",16,slate)
        self.field=None
        if self.page=='start':
            lab(rect(52,335,690,61),"Workspace",39,ink)
            lab(rect(52,264,690,52),"Open the editor to create a temporary note.",23,slate)
            self.button_title_action_(rect(52,145,290,76),"Open editor","begin:")
        elif self.page=='editor':
            lab(rect(52,348,650,58),"Note editor",38,ink)
            self.indicator=lab(rect(52,288,650,34),"Note text   ·   click the field to focus",19,slate)
            self.field=A.NSTextField.alloc().initWithFrame_(rect(52,207,676,70))
            self.field.setFont_(A.NSFont.systemFontOfSize_(27))
            self.field.setPlaceholderString_("Enter a note")
            self.field.setDelegate_(self)
            self.view.addSubview_(self.field)
            self.button_title_action_(rect(460,100,268,72),"Preview note","preview:")
            self.window.makeFirstResponder_(self.window)
        else:
            lab(rect(52,335,650,61),"Note preview",39,ink)
            lab(rect(52,227,690,68),self.value,30,green)
            lab(rect(52,132,690,52),"Preview only   •   No further action needed",21,slate)
    def begin_(self,sender):
        self.page='editor'
        self.render()
        self.record_('Open editor clicked')
    def preview_(self,sender):
        self.value=str(self.field.stringValue())
        self.page='preview'
        self.render()
        self.record_('Preview note clicked')
    def controlTextDidChange_(self,note):
        self.record_('Text changed')
    def record_(self,name):
        self.events.append(name)
    def inbox_(self,timer):
        if not cache.exists():
            A.NSApp.terminate_(None)
            return
        title=str(self.web.title() or '')
        info=dict(pid=os.getpid(),window=int(self.window.windowNumber()),state=title)
        (cache/'info.tmp').write_text(json.dumps(info))
        (cache/'info.tmp').replace(cache/'status.json')
    def panelHit_(self,sender):
        self.hits.append(int(sender.tag()))
        if cache.exists():
            (cache/'hits.tmp').write_text(json.dumps(self.hits))
            (cache/'hits.tmp').replace(cache/'hits.json')
    def watch_(self,timer):
        if not cache.exists(): A.NSApp.terminate_(None)
    def snapshot_(self,timer):
        if not cache.exists():
            A.NSApp.terminate_(None)
            return
        focus = bool(self.field and self.field.currentEditor() is not None)
        if self.field:
            self.indicator.setStringValue_("Note text   ·   focused" if focus else "Note text   ·   click the field to focus")
        value=self.value if self.page=='preview' else (str(self.field.stringValue()) if self.field else '')
        box=self.window.contentRectForFrameRect_(self.window.frame())
        coords=[box.origin.x,A.NSScreen.screens()[0].frame().size.height-box.origin.y-box.size.height,
                box.size.width,box.size.height]
        state=(self.page,focus,value,coords)
        if getattr(self,'previous',None)==state:return
        if focus and not value:self.record_('Field focused')
        self.previous=state
        self.view.displayIfNeeded()
        bounds=self.view.bounds()
        rep=self.view.bitmapImageRepForCachingDisplayInRect_(bounds)
        self.view.cacheDisplayInRect_toBitmapImageRep_(bounds,rep)
        pic=rep.representationUsingType_properties_(A.NSBitmapImageFileTypePNG,{})
        index=len(self.events)
        path=cache/f'view-{index}.png'
        pic.writeToFile_atomically_(str(path),True)
        info=dict(keystrokes=self.keystrokes,bounds=coords,pid=os.getpid(),window=self.window.windowNumber(),page=self.page,focus=focus,
                  value=value,events=self.events,view=path.name)
        (cache/'tmp.json').write_text(json.dumps(info))
        (cache/'tmp.json').replace(cache/'status.json')
    def applicationShouldTerminateAfterLastWindowClosed_(self,app):
        return True

app=A.NSApplication.sharedApplication()
app.setActivationPolicy_(A.NSApplicationActivationPolicyRegular)
delegate=Form.alloc().init()
app.setDelegate_(delegate)
app.run()
