"""Single-line entry in a custom editor that has no native text-field object."""
from functools import lru_cache
import time

from core import Action
from display_map import DesktopMap, pointer
from mac_keys import CODES
import visual_loop as visual
from workspace_control import foreground_frame


# This route is only for opaque application surfaces. Native fields, password
# controls, buttons and other identifiable widgets keep their usual checks.
SURFACES = {'', 'AXUnknown', 'AXApplication', 'AXWindow', 'AXGroup', 'AXScrollArea',
            'AXLayoutArea', 'AXSplitGroup', 'AXCanvas', 'AXWebArea', 'AXDocument'}


@lru_cache(maxsize=1)
def _secure_check():
    import ctypes
    fn = ctypes.CDLL('/System/Library/Frameworks/Carbon.framework/Carbon').IsSecureEventInputEnabled
    fn.argtypes = []
    fn.restype = ctypes.c_bool
    return fn


def secure_input():
    try:
        return _secure_check()()
    except (OSError, AttributeError):
        return True


# Some custom event loops consume only the first character in each key event.
# Supply a physical key where available plus the actual Unicode character.
PLAIN = dict(zip(" -=[];',./" + chr(92) + chr(96),
                 ('space','minus','equal','leftbracket','rightbracket','semicolon',
                  'quote','comma','period','slash','backslash','grave')))
SHIFTED = dict(zip('!@#$%^&*()_+{}:"<>?|~', '1234567890-=[];\',./' + chr(92) + chr(96)))


def key_pair(q, char):
    base = SHIFTED.get(char, char.lower())
    code = CODES.get(PLAIN.get(base, base), 0)
    flags = q.kCGEventFlagMaskShift if char in SHIFTED or 'A'<=char<='Z' else 0
    pair = tuple(q.CGEventCreateKeyboardEvent(None,code,down) for down in (True,False))
    for event in pair:
        if event is None:
            raise RuntimeError('Unable to create text event.')
        q.CGEventSetFlags(event,flags)
        q.CGEventKeyboardSetUnicodeString(event,len(char.encode('utf-16-le'))//2,char)
    return pair


def enter_text(s,args,action,valid,same_patch,context):
    """Use the model's *post-focus* view. Never click, replace or press Return."""
    d,view = s.driver,s.view
    if (not s.visual or not isinstance(s.did,DesktopMap) or getattr(d,'platform',None)=='windows'
            or getattr(d,'target_only',False) or not d.input_allowed() or not valid()):
        return 'No action authorized.'
    if not view or view.generation!=s.generation or not view.keyboard:
        return 'No recent display frame. Inspect the focused editor first.'
    point = dict(args,kind='point')
    if args['app']=='Detail':
        if not view.crop:return 'No recent detail. Magnify the editor first.'
        point = view.mapped(point)
    elif view.crop:
        return 'Position requires Detail coordinates in this magnified view. Observe for Screen.'
    probe = Action('point','Check editor','routine',x=point['x'],y=point['y'])
    display,pos = pointer(s.did,d.displays(),probe)
    if not display:return 'Position is outside the displays.'
    frame = foreground_frame(d,s.did)
    if not frame or not frame.window_id or view.keyboard!=(frame.target_pid,(frame.window_id,frame.window_bounds)):
        return 'Focus changed. Inspect the front window before typing.'
    pid = frame.target_pid
    from chat_route import chat_app, ROUTE
    chat=chat_app(d,pid,frame.target_name)
    if chat and getattr(s,'model_chat',False) is not True:return ROUTE
    target = (pid,frame.window_id,0,frame.window_bounds)
    if visual.hit(view.rows,pos,display,d)!=target:
        return 'Covered or different window at the editor. No text sent.'
    def contexts():
        return context(d,pid,None),context(d,pid,pos)
    original = contexts()
    if secure_input() or any('secure' in (role+sub).lower() for role,sub,_ in original):
        return 'Secure input. Enter credentials yourself.'
    if any(role not in SURFACES for role,_,_ in original):
        return 'Focus belongs to a native control. Use verified native input.'
    def stable():
        return (valid() and s.view is view and s.generation==view.generation and
                d.input_allowed() and d.input_allowed(pid) and foreground_frame(d,s.did)==frame and
                visual.hit(visual.stack(d),pos,display,d)==target and contexts()==original)
    if not stable():return 'Focus changed. No text sent.'
    d.guard_input(frame,pos)
    fresh = s.screen.get_detail(view.crop)[0] if view.detail is not None else s.screen.get()
    if not same_patch(view.pixels,fresh,probe):
        return 'The visible editor changed. Inspect its focus before typing.'
    q=d.q
    sent=0
    s.log('input.target',kind='visual_type',target='visual',display_id=display[0])
    try:
        for i,char in enumerate(action.text):
            if i%12==0 and not stable():break
            down,up=key_pair(q,char)
            if (not valid() or secure_input() or d.foreground()[0]!=pid
                    or d.front_window(pid)!=(frame.window_id,frame.window_bounds)):break
            if not sent:
                if chat:s.controls.chat.direct(s,pid,'visual_type')
                s.log('input.sending',kind='visual_type')
            q.CGEventPost(q.kCGHIDEventTap,down)
            q.CGEventPost(q.kCGHIDEventTap,up)
            sent+=1
            time.sleep(.003)
    except Exception as exc:
        s.log('action.exception',exc=exc)
    if sent:
        s.log('input.sent',kind='visual_type',chars=sent)
    if sent!=len(action.text):
        return f'Stopped. {sent} characters dispatched. Check for partial input before continuing.'
    return f'Delivered {sent} characters without Return. Inspect the visible text before continuing.'
