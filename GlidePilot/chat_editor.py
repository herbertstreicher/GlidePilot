"""Bind the front chat editor to the verified native window, including web editors."""
import re
import time

from desktop import contains
from window_index import attribute, rect

NATIVE = ('AXTextArea','AXTextField')
RICH = ('AXGroup','AXWebArea','AXUnknown','AXLayoutArea')
REASONS = {
    'chat_window':'The chat window reference is missing or not a supported chat client.',
    'chat_access':'Full Mac control is unavailable for this session.',
    'chat_target':'This chat app did not authorize input. Full Mac control passed.',
    'window_geometry':'The active chat window no longer matches the checked bounds.',
    'other_foreground':'A different app is in front.',
    'window_focus':'The focused window changed.',
    'modal_sheet':'A dialog is open over the conversation.',
    'thread_pinned':'Original thread is pinned. No text or send.',
    'missing_field':'No focused editor was exposed by macOS.',
    'wrong_process':'The editor belongs to a different process.',
    'wrong_parent':'Cannot link the editor to the verified window.',
    'wrong_role':'The focused control is not a text editor.',
    'protected_editor':'The control is protected, hidden, disabled or a different input.',
    'missing_bounds':'The editor has no usable on-screen bounds.',
    'unlabeled_editor':'Unlabeled editor. Click once inside the intended message box on Screen, then pair chat_check and chat_draft on this same thread. Do not repeat the click.',
    'editor_mismatch':'The visible point is outside the focused composer.',
    'editor_covered':'The target point does not hit the focused editor.',
    'editor_changed':'A different editor now has focus.',
    'secure_input':'Secure keyboard entry is active.',
    'thread_mismatch':'Thread title differs. Check the exact visible title and window reference.',
    'thread_missing':'No named window or selected conversation verified. Inspect the visible thread. Do not guess another title.',
    'thread_conflict':'Window and Accessibility titles disagree. Inspect the intended conversation before proceeding.',
    'inactive_thread':'The active window or selected thread changed during verification.',
    'stale_editor':'The composer image changed. Inspect a fresh view before typing.',
    'unknown_value':'Unable to verify the current editor text.',
    'existing_draft':'Editor reports content. No text replaced. Do not clear the field with shortcuts.',
    'replacement_declined':'Replacement declined, expired or no longer safe. Leave the field alone.',
    'replacement_interrupted':'Replacement review interrupted. Nothing replaced.',
    'replacement_changed':'The editor changed after review. Nothing replaced.',
    'thread_separator':'Thread title separator differs. Inspect the exact title, including a possible middle dot ( · ). Retry only the same thread.',
    'draft_mismatch':'The visible draft does not match the requested message.',
    'review_locked':'Already reviewed a replacement for this request. Wait for a new request.',
    'draft_locked':'This request already wrote a draft. Inspect it and wait for a new request.',
    'prior_draft_changed':'The previous draft changed or disappeared. Do not retype or send.',
    'send_locked':'No unsent verified draft for this request. Never repeat a send.',
    'write_uncertain':'Draft write uncertain. Inspect it without retyping.',
}


def caret_at(ax,field,offset=0):
    if attribute(ax,field,'AXSelectedText') not in (None,''):return False
    span=attribute(ax,field,'AXSelectedTextRange')
    if span is None:return False
    try:
        ok,pair=ax.AXValueGetValue(span,ax.kAXValueCFRangeType,None)
        return bool(ok and tuple(pair)==(offset,0))
    except (TypeError,ValueError,AttributeError):return False


def ambiguous_hint(ax,field,text):
    # A collapsed caret alone does not prove an empty document. Treat counted
    # text as a draft unless the bridge also exposes a hint or empty structure.
    if not text or len(text)>4096 or not caret_at(ax,field):return False
    if text==attribute(ax,field,'AXPlaceholderValue'):return True
    if not text.strip('\n\r\u200b\ufeff'):return True
    count=attribute(ax,field,'AXNumberOfCharacters')
    size=len(text.encode('utf-16-le'))//2 if count is None else count
    if not isinstance(size,int) or not 0<size<=8192:return False
    try:
        span=ax.AXValueCreate(ax.kAXValueCFRangeType,(0,size))
        err,result=ax.AXUIElementCopyParameterizedAttributeValue(field,'AXStringForRange',span,None)
        if not err and isinstance(result,str):return not result.strip('\n\r\u200b\ufeff')
    except (TypeError,ValueError,AttributeError):pass
    return count is None


def placeholder(ax,field,v):
    # Chromium can expose a hint or a structural newline as the editor value.
    # Never infer emptiness from the wording or colour of an arbitrary string.
    count=attribute(ax,field,'AXNumberOfCharacters')
    if count is not None and count!=0:return False
    hint=attribute(ax,field,'AXPlaceholderValue')
    selected=attribute(ax,field,'AXSelectedText')
    if selected not in (None,''):return False
    span=attribute(ax,field,'AXSelectedTextRange')
    if span is not None:
        try:
            ok,pair=ax.AXValueGetValue(span,ax.kAXValueCFRangeType,None)
            if not ok or tuple(pair)!=(0,0):return False
        except (TypeError,ValueError,AttributeError):return False
    return ((v==hint and (count==0 or span is not None)) or
            (count==0 and (span is not None or v in ('\n','\r','\u200b','\ufeff'))))


def read_editor(ax,field):
    v=attribute(ax,field,'AXValue')
    if isinstance(v,str):
        if v and placeholder(ax,field,v):return '','placeholder'
        if not v and attribute(ax,field,'AXNumberOfCharacters') not in (None,0):
            return None,'unknown_value'
        return v,'content' if v else 'empty'
    v=range_value(ax,field,v)
    return v,('unknown_value' if v is None else 'content' if v else 'empty')


def value(ax,field):
    return read_editor(ax,field)[0]


def range_value(ax,field,v):
    count=attribute(ax,field,'AXNumberOfCharacters')
    if v is None and count==0:return ''
    # Some web accessibility bridges provide a range reader without AXValue.
    if v is None and isinstance(count,int) and 0<count<=8192:
        try:
            span=ax.AXValueCreate(ax.kAXValueCFRangeType,(0,count))
            err,text=ax.AXUIElementCopyParameterizedAttributeValue(field,'AXStringForRange',span,None)
            if not err and isinstance(text,str) and len(text.encode('utf-16-le'))==2*count:return text
        except (TypeError,ValueError,AttributeError):pass
    return None


def _unsafe(ax,node):
    sub=str(attribute(ax,node,'AXSubrole') or '').casefold()
    return ('secure' in sub or 'search' in sub or attribute(ax,node,'AXHidden')
            or attribute(ax,node,'AXEnabled')==False or attribute(ax,node,'AXProtected'))


def description(ax,field):
    return ' '.join(str(attribute(ax,field,k) or '') for k in
                    ('AXTitle','AXDescription','AXPlaceholderValue','AXIdentifier','AXDOMIdentifier','AXHelp'))


def message_label(desc):
    return re.search(r'\b(message|composer|prompt|reply|follow.up|ask|chat)\b|prompt-textarea|chatinput',desc,re.I)


def codex(d,pid):
    app=d.running.runningApplicationWithProcessIdentifier_(pid)
    return getattr(app,'bundleIdentifier',lambda:None)()=='com.openai.codex'


def identify(d,w,win,point=None,pinned=None,*,clicked=False,log=None):
    ax=d.ax
    app=ax.AXUIElementCreateApplication(w.pid)
    field=attribute(ax,app,'AXFocusedUIElement')
    if field is None and codex(d,w.pid):
        # If Codex omits application focus, accept window focus only for
        # a positively focused editor in the already verified window.
        # A missing application attribute alone never authorizes typing.
        candidate=attribute(ax,win,'AXFocusedUIElement')
        if (candidate is not None and attribute(ax,candidate,'AXRole') in NATIVE+RICH
                and attribute(ax,candidate,'AXFocused')==True):
            field=candidate
            if log:log('chat.local_focus')
    if field is None:return None,'missing_field'
    if attribute(ax,field,'AXRole') in ('AXWebArea','AXGroup') and (point or pinned is not None):
        # Chromium may expose the web document as application focus while the
        # actual editor reports AXFocused. Require both ancestry and local focus.
        if pinned is not None:
            probe=pinned
        else:
            err,probe=ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(),*point,None)
            if err:probe=None
        candidate=None
        for _ in range(10):
            if probe is None:break
            if probe==field:
                if candidate is not None:field=candidate
                break
            if _unsafe(ax,probe):return None,'protected_editor'
            if (candidate is None and attribute(ax,probe,'AXFocused') and
                    attribute(ax,probe,'AXRole') in NATIVE+RICH):
                candidate=probe
            probe=attribute(ax,probe,'AXParent')
    # Web editors sometimes focus an inner static text node. Only follow its
    # parent chain, never search sibling controls for a possible destination.
    for _ in range(5):
        if field is None:return None,'missing_field'
        if ax.AXUIElementGetPid(field,None)!=(0,w.pid):return None,'wrong_process'
        if _unsafe(ax,field):return None,'protected_editor'
        role=attribute(ax,field,'AXRole')
        if role in NATIVE:break
        if role in RICH and (attribute(ax,field,'AXEditable') or
                attribute(ax,field,'AXSelectedTextRange') is not None or
                attribute(ax,field,'AXDOMIdentifier')=='prompt-textarea'):break
        if role not in ('AXStaticText','AXGroup','AXUnknown'):return None,'wrong_role'
        field=attribute(ax,field,'AXParent')
    else:return None,'wrong_role'
    if pinned is not None and pinned!=field:return None,'editor_changed'
    owner=attribute(ax,field,'AXWindow') or attribute(ax,field,'AXTopLevelUIElement')
    if owner is None:
        owner=attribute(ax,field,'AXParent')
        for _ in range(10):
            if owner is None or owner==win or attribute(ax,owner,'AXRole')=='AXWindow':break
            owner=attribute(ax,owner,'AXWindow') or attribute(ax,owner,'AXParent')
    if owner!=win:return None,'wrong_parent'
    desc=description(ax,field)
    if re.search(r'\b(search|find|rename|password|address|filter|terminal|filename|secret|passcode|token)\b',desc,re.I):
        return None,'protected_editor'
    box=rect(ax,field)
    if not box or min(box[2:])<3:return None,'missing_bounds'
    x,y,width,height=box
    center=x+width/2,y+height/2
    if not contains(w.box,center):return None,'missing_bounds'
    if point and (not contains(box,point) or not contains(w.box,point)):return None,'editor_mismatch'
    named=message_label(desc)
    if attribute(ax,field,'AXFocused')==False:return None,'editor_changed'
    lower=center[1]>=w.box[1]+.55*w.box[3]
    sized=height<=w.box[3]*.45 and width>=80
    if log:
        log('chat.field',target=str(role),named=bool(named),pointed=point is not None,
            clicked=clicked,lower=lower,sized=sized,caret_start=caret_at(ax,field))
    if not named and pinned is None:
        # Codex's web composer can present as an unnamed single-line field.
        # Demand a verified click or a multiline caret as well as a fresh hit.
        if not point or not lower or not sized:return None,'unlabeled_editor'
        if role=='AXTextField' and not (codex(d,w.pid) and
                (clicked or (attribute(ax,field,'AXMultiline') and caret_at(ax,field)))):
            return None,'unlabeled_editor'
    err,node=ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(),*(point or center),None)
    for _ in range(8):
        if err or node is None:break
        if node==field:return field,None
        if attribute(ax,node,'AXRole') in (*NATIVE,'AXButton','AXSearchField','AXWindow') or _unsafe(ax,node):break
        node=attribute(ax,node,'AXParent')
    return None,'editor_covered'


def visual_point(s,w,args):
    if not (args.get('x') or args.get('y')):return None,None
    from display_map import pointer
    from core import Action
    from mac_actions import same_patch
    from visual_loop import hit, stack
    d,v=s.driver,s.view
    if (not v or v.generation!=s.generation or v.keyboard!=(w.pid,(w.wid,w.box))
            or time.monotonic()-v.captured>12):return None,'stale_editor'
    point=Action('point','Check composer','routine',x=args['x'],y=args['y'])
    display,pos=pointer(s.did,d.displays(),point)
    target=w.pid,w.wid,0,w.box
    if (not display or hit(v.rows,pos,display,d)!=target or hit(stack(d),pos,display,d)!=target):
        return None,'editor_covered'
    fresh=s.screen.get_detail(v.crop)[0] if v.detail is not None else s.screen.get()
    if not same_patch(v.pixels,fresh,point):return None,'stale_editor'
    return pos,None


def bind(s,w,win,args,current,cancel,*,clicked=False,local_point=None):
    from accessible_controls import expose_controls
    from visual_entry import secure_input
    if not current():return None,'inactive_thread'
    if secure_input():return None,'secure_input'
    if local_point is None:
        point,reason=visual_point(s,w,args)
        if reason:return None,reason
    else:
        point=local_point
    for attempt in range(4):
        if not current():return None,'inactive_thread'
        if secure_input():return None,'secure_input'
        field,reason=identify(s.driver,w,win,point,clicked=clicked,log=s.log)
        if reason not in ('missing_field','wrong_role','missing_bounds','wrong_parent') and not (
                clicked and reason in ('unlabeled_editor','editor_mismatch') and codex(s.driver,w.pid)):break
        if attempt==0:expose_controls(s,w.pid,current,cancel)
        if attempt<3 and cancel.wait(.035):return None,'inactive_thread'
    if not current():return None,'inactive_thread'
    return field,reason


def editor_text(ax,b,expected):
    """Read Codex's complete value, allowing only its original empty marker."""
    actual=value(ax,b.field)
    if actual==expected or not b.codex_keys:return actual
    marker=b.marker
    if marker and actual in (expected+marker,marker+expected):
        # An invisible, preexisting structural boundary must be the only
        # difference. Never trim ordinary spaces, suggestions or draft text.
        if caret_at(ax,b.field,len(expected.encode('utf-16-le'))//2):return expected
    if actual in (None,'',marker) and expected:
        # Some bridges leave the placeholder in AXValue after keyboard input.
        # Require the entire counted range and the insertion point to agree.
        if range_value(ax,b.field,None)==expected and caret_at(ax,b.field,len(expected.encode('utf-16-le'))//2):
            return expected
    return actual


def codex_text(s,b,focused,cancel,existing,guard):
    """One pass of printable key pairs to the bound PID. No clipboard or Return."""
    from visual_entry import key_pair,secure_input
    from chat_route import still_selected
    d=s.driver
    ax,q=d.ax,d.q
    app=ax.AXUIElementCreateApplication(b.pid)
    if not b.draft or not b.draft.isprintable():return 'write_uncertain'
    for offset in range(0,len(b.draft),16):
        prefix=b.draft[:offset]
        part=b.draft[offset:offset+16]
        if not focused():return 'editor_changed'
        if offset:
            if editor_text(ax,b,prefix)!=prefix:return 'draft_mismatch'
        elif value(ax,b.field)!=existing or (existing and not ambiguous_hint(ax,b.field,existing)):
            return 'replacement_changed'
        if not caret_at(ax,b.field,len(prefix.encode('utf-16-le'))//2):return 'replacement_changed'
        for char in part:
            down,up=key_pair(q,char)
            if (cancel.is_set() or not guard() or secure_input() or d.foreground()[0]!=b.pid
                    or attribute(ax,app,'AXFocusedWindow')!=b.win
                    or (attribute(ax,app,'AXFocusedUIElement')!=b.field and not focused())
                    or not still_selected(d,b.win,b.thread) or _unsafe(ax,b.field)
                    or attribute(ax,b.field,'AXSelectedText') not in (None,'') or cancel.is_set()):
                return 'editor_changed'
            q.CGEventPostToPid(b.pid,down)
            q.CGEventPostToPid(b.pid,up)
            if cancel.wait(.003):return 'editor_changed'
        expected=prefix+part
        for delay in (.015,.035,.07,.12,.2):
            if cancel.wait(delay) or not focused():return 'editor_changed'
            if editor_text(ax,b,expected)==expected:break
        else:
            actual=value(ax,b.field)
            s.log('chat.readback',ready=False,unchanged=actual==existing,
                  prefix_seen=bool(actual and actual.startswith(expected)),
                  caret_end=caret_at(ax,b.field,len(expected.encode('utf-16-le'))//2),
                  range_match=range_value(ax,b.field,None)==expected)
            return 'draft_mismatch'
    s.log('chat.readback',ready=True)
    return None


def targeted_text(s,b,focused,cancel,existing='',insert_only=False):
    """One PID-targeted text stream for read-only AX adapters. No shortcuts or replay."""
    d=s.driver
    q=d.q
    for offset in range(0,len(b.draft),16):
        part=b.draft[offset:offset+16]
        pair=[q.CGEventCreateKeyboardEvent(None,0,down) for down in (True,False)]
        for event in pair:
            if event is None:return 'write_uncertain'
            q.CGEventSetFlags(event,0)
            q.CGEventKeyboardSetUnicodeString(event,len(part.encode('utf-16-le'))//2,part)
        if not focused():return 'editor_changed'
        if value(d.ax,b.field)!=(b.draft[:offset] if offset else existing):return 'draft_mismatch'
        selected=attribute(d.ax,b.field,'AXSelectedText')
        if not insert_only and not offset and existing:
            if selected!=existing:return 'replacement_changed'
        elif selected not in (None,''):return 'replacement_changed'
        if cancel.is_set() or not focused():return 'editor_changed'
        if insert_only:
            if not offset and not ambiguous_hint(d.ax,b.field,existing):return 'replacement_changed'
            if not caret_at(d.ax,b.field,len(b.draft[:offset].encode('utf-16-le'))//2):return 'replacement_changed'
        q.CGEventPostToPid(b.pid,pair[0])
        q.CGEventPostToPid(b.pid,pair[1])
        # Wait for exact prefix acknowledgement before posting another chunk.
        for delay in (.012,.025,.05,.09):
            if cancel.wait(delay) or not focused():return 'editor_changed'
            if value(d.ax,b.field)==b.draft[:offset+len(part)]:break
        else:return 'draft_mismatch'
    return None
