"""Win32 input. Submit paired events and release outstanding buttons on cancellation."""
import ctypes as c
from ctypes import wintypes as w
import time
from .protocol import utf16_units

user=c.WinDLL('user32',use_last_error=True)


class Mouse(c.Structure):
    _fields_=[('dx',w.LONG),('dy',w.LONG),('data',w.DWORD),('flags',w.DWORD),
              ('time',w.DWORD),('extra',c.c_size_t)]


class Keyboard(c.Structure):
    _fields_=[('vk',w.WORD),('scan',w.WORD),('flags',w.DWORD),('time',w.DWORD),('extra',c.c_size_t)]


class Payload(c.Union):
    _fields_=[('mouse',Mouse),('key',Keyboard)]


class Input(c.Structure):
    _fields_=[('kind',w.DWORD),('data',Payload)]


user.SendInput.argtypes=[w.UINT,c.POINTER(Input),c.c_int]
user.SendInput.restype=w.UINT
KEYS=dict(enter=13,tab=9,escape=27,backspace=8,delete=46,space=32,up=38,down=40,
          left=37,right=39,home=36,end=35,pageup=33,pagedown=34,plus=187,minus=189,
          leftbracket=219,rightbracket=221,comma=188,period=190,slash=191,insert=45,
          printscreen=44,ctrl=17,cmd=17,shift=16,option=18,alt=18,win=91)
KEYS.update({f'f{i}':111+i for i in range(1,25)})
KEYS.update({ch:ord(ch.upper()) for ch in 'abcdefghijklmnopqrstuvwxyz0123456789'})


def send(events):
    batch=(Input*len(events))(*events)
    count=user.SendInput(len(batch),batch,c.sizeof(Input))
    if count!=len(events):
        if count:
            # Input injection can be interrupted by a desktop switch.
            for e in reversed(events[:count]):
                if e.kind==1 and not e.data.key.flags & 2:
                    release=Input.from_buffer_copy(e)
                    release.data.key.flags |= 2
                    user.SendInput(1,c.byref(release),c.sizeof(Input))
        raise RuntimeError('Windows rejected input. Verify the destination.')


def key(vk=0,unit=0,up=False):
    flags=(4 if unit else 1 if vk in (*range(33,41),44,45,46,91) else 0) | (2 if up else 0)
    return Input(1,Payload(key=Keyboard(vk,unit,flags,0,0)))


def chord(spec):
    keys=[KEYS[k] for k in spec.split('+')]
    send([key(v) for v in keys]+[key(v,up=True) for v in reversed(keys)])


def type_text(text,current):
    for start in range(0,len(text),32):
        if not current():return False
        send([key(unit=u,up=up) for u in utf16_units(text[start:start+32]) for up in (False,True)])
    return True


def move(pos):
    point=tuple(map(round,pos))
    if not user.SetCursorPos(*point):raise RuntimeError('Pointer move failed')
    actual=w.POINT()
    if not user.GetCursorPos(c.byref(actual)) or (actual.x,actual.y)!=point:
        raise RuntimeError('Pointer destination unavailable')


def mouse(flags,data=0):
    send([Input(0,Payload(mouse=Mouse(0,0,data & 0xffffffff,flags,0,0)))])


def pointer(action,pos,current):
    if not current():return False
    move(pos)
    if action.kind=='point':return True
    time.sleep(.035)
    for i in range(2 if action.kind=='double_click' else 1):
        if i:time.sleep(.055)
        if not current():return False
        move(pos)
        if action.kind=='scroll':
            mouse(0x800,120*action.delta)
        else:
            right=action.kind=='right_click'
            try:mouse(8 if right else 2)
            finally:mouse(16 if right else 4)
    return True


def drag(points,valid,cancel):
    from drag_control import trajectory
    if not valid():return False
    move(points[0])
    if cancel.wait(.08) or not valid():return False
    try:
        mouse(2)
        for pt in trajectory(points):
            if cancel.wait(.012) or not valid():
                chord('escape')
                return False
            move(pt)
        return True
    except Exception:
        chord('escape')
        raise
    finally:
        mouse(4)
