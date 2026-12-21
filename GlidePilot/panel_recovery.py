"""Recover GlidePilot's own controls in Cocoa points, including offset displays."""


def placement(frame,screens,avoid=None):
    x,y,w,h=frame
    def score(item):
        did,(left,bottom,width,height)=item
        area=max(0,min(x+w,left+width)-max(x,left))*max(0,min(y+h,bottom+height)-max(y,bottom))
        return (width>=w and height>=h,did!=avoid,area)
    did,(left,bottom,width,height)=max(screens,key=score)
    right,top=left+width,bottom+height
    # A removed monitor should leave the panel in an easy-to-find corner.
    if x>=right or y>=top or x+w<=left or y+h<=bottom:
        x,y=right-w-24,top-h-24
    return did,(max(left,min(x,right-w)),min(top-h,max(y,bottom)))


def displays():
    import AppKit as A
    return [(int(s.deviceDescription()['NSScreenNumber']),bounds(s.visibleFrame()))
            for s in A.NSScreen.screens()]


def bounds(rect):
    return (*rect.origin,*rect.size)


def controls():
    import AppKit as A
    return next(w for w in A.NSApplication.sharedApplication().windows() if w.title()=='GlidePilot')


def restore(root,floating,activate,avoid=None):
    import AppKit as A
    app=A.NSApplication.sharedApplication()
    root.attributes('-alpha',1.0)
    root.attributes('-topmost',floating)
    if app.isHidden():app.unhideWithoutActivation()
    if root.state()!='normal':root.deiconify()
    root.update_idletasks()
    w=controls()
    if w.isMiniaturized():w.deminiaturize_(None)
    flags=w.collectionBehavior()
    if not flags & A.NSWindowCollectionBehaviorCanJoinAllSpaces:
        flags|=A.NSWindowCollectionBehaviorMoveToActiveSpace
    flags&=~(A.NSWindowCollectionBehaviorFullScreenPrimary|A.NSWindowCollectionBehaviorFullScreenNone)
    w.setCollectionBehavior_(flags|A.NSWindowCollectionBehaviorFullScreenAuxiliary)
    did,origin=placement(bounds(w.frame()),displays(),avoid)
    w.setFrameOrigin_(origin)
    w.setAlphaValue_(1.0)
    if floating:w.setLevel_(A.NSFloatingWindowLevel)
    if activate:
        app.activateIgnoringOtherApps_(True)
        w.makeKeyAndOrderFront_(None)
    else:
        w.orderFrontRegardless()
    return did,bool(w.isVisible() and not w.isMiniaturized() and w.isOnActiveSpace())
