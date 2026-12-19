"""One geometry transform shared by capture, window discovery and desktop input."""
from dataclasses import dataclass
from math import sqrt
from host import WINDOWS
from PIL import Image
from desktop import contains,display_for_rect
from core import action_position

@dataclass(frozen=True)
class DesktopMap:
    layout:tuple

    def __post_init__(self):
        layout=tuple(sorted(((int(i),bool(b),tuple(rect)) for i,b,rect in self.layout),key=lambda row:row[0]))
        if not layout or len({i for i,_,_ in layout})!=len(layout) or any(min(r[2:])<=0 for _,_,r in layout):
            raise ValueError('Invalid desktop layout')
        object.__setattr__(self,'layout',layout)

    @property
    def bounds(self):
        boxes=[row[2] for row in self.layout]
        l=min(x for x,y,w,h in boxes)
        t=min(y for x,y,w,h in boxes)
        return l,t,max(x+w for x,y,w,h in boxes)-l,max(y+h for x,y,w,h in boxes)-t

    @property
    def size(self):
        _,_,w,h=self.bounds
        scale=min(1,2304/max(w,h),sqrt(2073600/(w*h)))
        return tuple(max(2,round(side*scale/2)*2) for side in (w,h))

    def normalized(self,rect):
        return normalize(rect,self.bounds)

    def tile(self,display):
        l,t,w,h=self.bounds
        W,H=self.size
        x,y,bw,bh=display[2]
        return (round((x-l)*W/w),round((y-t)*H/h),round((x+bw-l)*W/w),round((y+bh-t)*H/h))

    def compose(self,images):
        result=Image.new('RGB',self.size,(22,25,32))
        for item in self.layout:
            x,y,right,bottom=self.tile(item)
            tile=images[item[0]]
            if tile.size!=(right-x,bottom-y):
                tile=tile.resize((right-x,bottom-y),Image.Resampling.BILINEAR)
            result.paste(tile,(x,y))
        return result

    def describe(self):
        return ' '.join((('Primary' if builtin else 'Secondary') if WINDOWS else ('Built-in' if builtin else 'External'))+' display '+str(did)+' '+str(self.normalized(rect))
                        for did,builtin,rect in self.layout)

def normalize(rect,bounds):
    l,t,w,h=bounds
    x,y,bw,bh=rect
    return [round(1000*n) for n in ((x-l)/w,(y-t)/h,bw/w,bh/h)]

def stable(scope,layout):
    return not isinstance(scope,DesktopMap) or DesktopMap(layout)==scope

def allows(scope,display):
    return bool(display and (display in scope.layout if isinstance(scope,DesktopMap) else display[0]==scope))

def bounds_for(scope,display):
    return scope.bounds if isinstance(scope,DesktopMap) else display[2]

def pointer(scope,layout,action):
    if not stable(scope,layout):return None,None
    if isinstance(scope,DesktopMap):
        pos=action_position(action,scope.bounds)
        return next((d for d in layout if contains(d[2],pos)),None),pos
    display=next((d for d in layout if d[0]==scope),None)
    return (display,action_position(action,display[2])) if display else (None,None)
