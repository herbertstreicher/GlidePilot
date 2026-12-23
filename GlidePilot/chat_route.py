"""Mac Live chat transactions and optional model-directed editing and submission."""
from collections import deque
from dataclasses import dataclass
import re
import unicodedata
import chat_editor
import time

from accessible_controls import label, hit, read
from desktop import contains
from window_index import attribute, rect, near, pending_sheet
from workspace_control import foreground_frame

KINDS = ('chat_check', 'chat_draft', 'chat_send')
ROUTE = ('Stopped. Use chat_check on the intended @window with its exact thread title and '
         'focused composer, then chat_draft and a separate chat_send. No raw chat input.')
UNKNOWN = 'Stopped. Send unconfirmed. Inspect the same thread with chat_check. Never resend.'
SEND = {'send', 'send message', 'send prompt', 'submit prompt', 'send now'}


def chat_app(d, pid, name=''):
    if getattr(d,'platform',None)=='windows':
        return False
    app=d.running.runningApplicationWithProcessIdentifier_(pid)
    return (getattr(app,'bundleIdentifier',lambda:None)() in ('com.openai.codex','com.openai.chat')
            or str(name or getattr(app,'localizedName',lambda:'')()).casefold() in ('codex','chatgpt'))


def title(value):
    text=unicodedata.normalize('NFC',' '.join(value.split())) if isinstance(value,str) else ''
    return re.sub(r'\s+[-–—|] (ChatGPT|Codex)$','',text,flags=re.I).casefold()


def nodes(ax, root, valid, budget=.32):
    """Visible UI only. Prefer the recent end of long conversations. Skip editor contents."""
    end=time.monotonic()+budget
    queue=deque([root])
    for i in range(420):
        if not queue or time.monotonic()>=end or (i%12==0 and not valid()):
            return
        node=queue.popleft()
        role=attribute(ax,node,'AXRole')
        if not role or role in ('AXTextArea','AXTextField','AXSearchField','AXMenuBar','AXImage'):
            continue
        if attribute(ax,node,'AXHidden'):
            continue
        yield node,role
        if role not in ('AXStaticText','AXButton'):
            children=attribute(ax,node,'AXVisibleChildren')
            if children is None:children=attribute(ax,node,'AXChildren')
            queue.extend(reversed(list(children or ())[-120:]))


GENERIC=('', 'chatgpt', 'codex')


def native_title(d,pid,wid):
    # WindowServer can expose a named Codex window when AX only names the app.
    # Never attach the title to the inventory, a tool result or a log.
    for row in d.windows():
        if (row.get('kCGWindowNumber')==wid and row.get('kCGWindowOwnerPID')==pid
                and row.get('kCGWindowLayer')==0 and row.get('kCGWindowAlpha',1)>0):
            name=title(row.get('kCGWindowName'))
            if name not in GENERIC:return name
    return ''


def still_selected(d,win,token):
    ax=d.ax
    name=title(attribute(ax,win,'AXTitle'))
    doc=str(attribute(ax,win,'AXDocument') or '')
    if token[0]=='native':
        _,pid,wid,expected,old_doc=token
        return (doc==old_doc and (name in GENERIC or name==expected)
                and native_title(d,pid,wid)==expected)
    if token[0]=='window':return token==('window',name,doc)
    _,node,expected,url,old_doc=token
    return (name in ('','chatgpt','codex') and doc==old_doc
            and attribute(ax,node,'AXWindow')==win and not attribute(ax,node,'AXHidden')
            and (attribute(ax,node,'AXSelected') or attribute(ax,node,'AXCurrent') in ('page',True))
            and title(label(ax,node))==expected and str(attribute(ax,node,'AXURL') or '')==url)


def identity(d,w,win,expected,valid):
    """A bare app title, editable text and arbitrary message content are never thread IDs."""
    if expected in (*GENERIC,'new chat','new thread','untitled'):
        return None,'thread_missing'
    ax=d.ax
    name=title(attribute(ax,win,'AXTitle'))
    doc=str(attribute(ax,win,'AXDocument') or '')
    native=native_title(d,w.pid,w.wid) if chat_editor.codex(d,w.pid) else ''
    if native and name not in GENERIC and name!=native:
        return None,'thread_conflict'
    if native==expected:return ('native',w.pid,w.wid,expected,doc),None
    if name==expected:return ('window',name,doc),None
    actual=native or name
    if actual not in GENERIC:
        if actual.replace(' · ',' - ')==expected.replace(' · ',' - '):
            return None,'thread_separator'
        return None,'thread_mismatch'
    for node,role in nodes(ax,win,valid):
        if role not in ('AXRow','AXLink','AXTab','AXListItem','AXButton'):continue
        if not (attribute(ax,node,'AXSelected') or attribute(ax,node,'AXCurrent') in ('page',True)):
            continue
        if title(label(ax,node))==expected:
            return ('selected',node,expected,str(attribute(ax,node,'AXURL') or ''),doc),None
    return None,'thread_missing'


def send_button(d,w,win,field,valid):
    ax=d.ax
    x,y,width,height=rect(ax,field) or (0,0,0,0)
    if not width:return None
    buttons=[]
    for node,role in nodes(ax,win,valid):
        if role!='AXButton' or title(label(ax,node)) not in SEND:continue
        item=read(ax,node,role)
        if not item:continue
        a,b=item.point
        if x<=a<=x+width+130 and y-30<=b<=y+height+110 and hit(d,w,item):
            buttons.append(item)
    return buttons[0] if len(buttons)==1 else None


def echo(ax,win,field,text,valid):
    """Require a visible message outside the draft, never a matching sidebar or editor value."""
    box=rect(ax,field)
    if not box:return False
    x,y,width,_=box
    for node,role in nodes(ax,win,valid):
        if role!='AXStaticText' or attribute(ax,node,'AXValue')!=text:continue
        bounds=rect(ax,node)
        if not bounds:continue
        a,b,w,h=bounds
        if (w>0 and h>0 and x<=a+w/2<=x+width+100 and b+h<=y
                and contains(rect(ax,win),(a+w/2,b+h/2))):
            return True
    return False


@dataclass
class Bound:
    pid:int
    wid:int
    ref:str
    win:object
    thread:tuple
    name:str
    field:object
    turn:int
    # A named thread check can renew the binding, never approval to send.
    draft_turn:int|None=None
    send_turn:int|None=None
    draft:str=''
    verified:bool=False
    attempted:bool=False
    confirmed:bool=False
    codex_keys:bool=False
    marker:str=''


class Chat:
    def __init__(self):
        self.bound=None
        self.turn=None
        self.failures=0
        self.checks=0
        self.pending_turn=None
        self.reply_point=None
        self.last_click=None
        self.focus_misses=[]
        self.review_turn=None

    def same_view(self,d,view):
        b=self.bound
        if not b or not view.keyboard or not view.keyboard[1]:return False
        pid,(wid,box)=view.keyboard
        if pid!=b.pid or wid!=b.wid:return False
        ax=d.ax
        app=ax.AXUIElementCreateApplication(pid)
        return (d.foreground()[0]==pid and attribute(ax,app,'AXFocusedWindow')==b.win
                and near(rect(ax,b.win),box) and still_selected(d,b.win,b.thread))

    def draft_only(self,turn):
        b=self.bound
        return bool(b and b.send_turn==turn and b.draft and b.verified and not b.attempted)

    def unconfirmed(self,turn):
        b=self.bound
        return self.pending_turn==turn or bool(b and b.turn==turn and (
            (b.attempted and not b.confirmed) or (b.draft and not b.verified)))

    def direct(self,source,pid,kind):
        """Raw model input makes old editor references and draft receipts stale."""
        if self.bound and self.bound.pid==pid:
            self.bound=None
            self.reply_point=None
            self.pending_turn=None
            self.failures=self.checks=0
            self.focus_misses.clear()
            if source.memory is not None:
                source.memory.chat='Direct chat input. Check the conversation for the result.'
        self.last_click=None
        source.log('chat.direct',kind=kind,generation=source.generation)

    def locks(self,pid):
        b=self.bound
        return bool(b and b.pid==pid and b.draft and not b.confirmed)

    def run(self,controls,args,cancel,valid,*,local_point=None):
        from mac_actions import matches
        from visual_entry import secure_input
        s=controls.s
        d=s.driver
        ax=d.ax
        kind=args['kind']
        direct=getattr(s,'model_chat',False) is True
        if kind=='chat_draft' and self.bound:
            self.bound.send_turn=None
        lost=None
        def blocked(reason):
            if reason=='inactive_thread' and lost:reason=lost
            s.log('chat.guard',kind=kind,reason=reason,generation=s.generation)
            prefix='Stopped. ' if reason in ('send_locked','prior_draft_changed','draft_locked','review_locked','write_uncertain','replacement_declined','replacement_interrupted','existing_draft') else 'Focus check stopped. '
            return prefix+chat_editor.REASONS[reason]
        self.reply_point=None
        if self.turn!=s.input_turn:
            self.turn=s.input_turn
            self.failures=self.checks=0
            self.focus_misses.clear()
        limit='Stopped. Chat retry limit reached. Report the blocker and wait for new speech.'
        recovery=self.failures>=2
        if kind=='chat_check' and self.checks>=4:return limit
        if recovery and (self.failures!=2 or kind!='chat_check' or not args['text'] or
                         len(self.focus_misses)!=2 or not self.last_click):return limit
        self.checks+=int(kind=='chat_check')
        self.failures+=1
        if kind=='chat_send':self.pending_turn=s.input_turn
        w=controls.windows.resolve(args['app'],matches)
        if not w or not s.visual or not valid() or not chat_app(d,w.pid,w.name):return blocked('chat_window')
        if getattr(d,'target_only',False) or not d.input_allowed():return blocked('chat_access')
        if not d.input_allowed(w.pid):return blocked('chat_target')
        anchor=(w.pid,(w.wid,w.box))
        clicked=local_point is not None
        if kind=='chat_check' and args['text'] and self.last_click:
            gen,pid,wid,when,x,y=self.last_click
            self.last_click=None
            if ((gen,pid,wid)==(s.generation,w.pid,w.wid) and s.view and
                    s.view.generation==gen and s.view.keyboard==anchor and
                    when<=s.view.captured and time.monotonic()-when<=12 and
                    (args['x'],args['y']) in ((0,0),(x,y))):
                args=dict(args,x=x,y=y)
                clicked=True
        if kind!='chat_check' and (not s.view or s.view.generation!=s.generation or s.view.keyboard!=anchor):
            return 'No recent display frame. Recheck the active thread on the refreshed view.'
        app=ax.AXUIElementCreateApplication(w.pid)
        win=attribute(ax,app,'AXFocusedWindow')
        if not win or ax.AXUIElementGetPid(win,None)!=(0,w.pid) or not near(rect(ax,win),w.box):
            return blocked('window_geometry')
        b=self.bound
        name=title(args['text']) if kind=='chat_check' and args['text'] else (b.name if b else '')
        token,reason=identity(d,w,win,name,valid)
        if not token:return blocked(reason)
        if kind=='chat_check':
            s.log('chat.identity',state=token[0],generation=s.generation)
        target=(s.generation,w.pid,w.wid,w.ref,w.box,win,token)
        if recovery:
            # Two pre-input misses earn one final check only after a newer,
            # same-target click. Never refund a failed write, review or send.
            if (not clicked or local_point is not None or
                    any(old!=target or when<=stamp for old,stamp in self.focus_misses)):return limit
            self.focus_misses.clear()
            self.failures-=1
            s.log('chat.refocus',generation=s.generation)
        def current():
            nonlocal lost
            if not valid():lost='inactive_thread'
            elif not d.input_allowed():lost='chat_access'
            elif not d.input_allowed(w.pid):lost='chat_target'
            elif d.foreground()[0]!=w.pid:lost='other_foreground'
            elif d.front_window(w.pid)!=(w.wid,w.box):lost='window_geometry'
            elif attribute(ax,app,'AXFocusedWindow')!=win:lost='window_focus'
            elif pending_sheet(ax,win):lost='modal_sheet'
            elif not still_selected(d,win,token):lost='thread_mismatch'
            elif not valid():lost='inactive_thread'
            else:lost=None
            return lost is None
        last_error=None
        def focused():
            nonlocal last_error
            if not current():last_error='inactive_thread'
            elif secure_input():last_error='secure_input'
            else:
                _,last_error=chat_editor.identify(d,w,win,pinned=b.field)
                if not last_error and not current():last_error='inactive_thread'
            return last_error is None
        same=b and (b.pid,b.wid,b.ref,b.win,b.thread)==(w.pid,w.wid,w.ref,win,token)
        if kind=='chat_check' and args['text'] and not same:
            if not direct and b and (b.turn==s.input_turn or (b.draft and not b.confirmed)):
                return blocked('thread_pinned')
            field,reason=chat_editor.bind(s,w,win,args,current,cancel,clicked=clicked,local_point=local_point)
            if reason:
                if reason in ('unlabeled_editor','missing_field','wrong_role','editor_mismatch'):
                    self.focus_misses.append((target,time.monotonic()))
                return blocked(reason)
            self.focus_misses.clear()
            b=self.bound=Bound(w.pid,w.wid,w.ref,win,token,name,field,s.input_turn)
        elif not same:
            return 'Focus changed. Check the intended thread and composer before writing.'
        if not current():return blocked('inactive_thread')
        if kind in ('chat_send','chat_check') and (b.draft or b.confirmed):
            box=rect(ax,b.field)
            if box:
                x,y,width,_=box
                u,v,_,_=s.did.normalized((x+width/2,max(w.box[1],y-180),0,0))
                self.reply_point=(max(0,min(1000,u)),max(0,min(1000,v)))
        if kind=='chat_check':
            if b.attempted and not b.confirmed:
                self.pending_turn=s.input_turn
                return self.receipt(b,ax,current,cancel)
            if not b.confirmed and not focused():
                if not direct or not args['text'] or last_error not in ('editor_changed','missing_field','wrong_role'):
                    return blocked(last_error)
                field,reason=chat_editor.bind(s,w,win,args,current,cancel,clicked=clicked)
                if reason:return blocked(reason)
                b.field=field
                b.send_turn=None
                s.log('chat.rebind',generation=s.generation)
            if b.confirmed and args['text'] and b.turn!=s.input_turn:
                self.reply_point=None
                field,reason=chat_editor.bind(s,w,win,args,current,cancel,clicked=clicked)
                if reason:return blocked(reason)
                b=self.bound=Bound(w.pid,w.wid,w.ref,win,token,name,field,s.input_turn)
            if not b.confirmed and args['text']:
                b.turn=s.input_turn
            self.failures-=1
            if b.confirmed:self.pending_turn=None
            return ('Observed original thread. Inspect the newest visible reply in this fresh view.'
                    if b.confirmed else 'Verified thread and composer. Check for an existing draft before writing.')
        if b.turn!=s.input_turn:return blocked('inactive_thread')
        if not focused():return blocked(last_error)
        if kind=='chat_draft':
            # Reserve the attempt before writing. Only a previous *verified*
            # draft can yield to a different, freshly checked spoken request.
            if b.attempted:return blocked('send_locked')
            if self.review_turn==s.input_turn:return blocked('review_locked')
            if b.draft:
                if not b.verified:return blocked('write_uncertain')
                if b.draft_turn==s.input_turn and not direct:return blocked('draft_locked')
                if b.draft==args['text']:
                    if chat_editor.editor_text(ax,b,b.draft)!=b.draft or not focused():
                        return blocked('prior_draft_changed')
                    b.draft_turn=b.send_turn=b.turn
                    self.failures-=1
                    s.log('chat.draft',state='reverified',generation=s.generation)
                    return 'Verified exact draft already present. No rewrite. Not sent. Inspect before chat_send.'
                s.log('chat.draft',state='distinct',generation=s.generation)
            existing,state=chat_editor.read_editor(ax,b.field)
            codex=chat_editor.codex(d,w.pid)
            # An exact previous draft at offset zero is still real content.
            insert_only=bool(existing and existing!=b.draft and codex and chat_editor.ambiguous_hint(ax,b.field,existing))
            s.log('chat.editor',state=state,generation=s.generation,insert_only=insert_only,
                  caret_start=chat_editor.caret_at(ax,b.field),
                  known_count=attribute(ax,b.field,'AXNumberOfCharacters') is not None,
                  hint_match=bool(existing and existing==attribute(ax,b.field,'AXPlaceholderValue')))
            if existing is None:return blocked('unknown_value')
            # Codex can accept AXSelectedText without editing its actual document.
            # Pick one writer up front. A mismatched write never triggers a replay.
            # Keep the previous transaction intact through review or cancellation.
            candidate=Bound(b.pid,b.wid,b.ref,b.win,b.thread,b.name,b.field,b.turn)
            candidate.codex_keys=bool(codex and (not existing or insert_only)
                    and attribute(ax,b.field,'AXRole') in chat_editor.NATIVE
                    and not chat_editor.message_label(chat_editor.description(ax,b.field))
                    and chat_editor.caret_at(ax,b.field))
            if candidate.codex_keys:
                raw=attribute(ax,b.field,'AXValue')
                candidate.marker=raw if raw in ('\n','\r','\r\n','\u200b','\ufeff') else ''
                key=None
            elif insert_only:
                # Never select, delete, or set AXValue when AX exposes a possible suggestion.
                key='AXSelectedText' if ax.AXUIElementIsAttributeSettable(b.field,'AXSelectedText',None)==(0,True) else None
            elif existing:
                if direct:
                    s.log('chat.draft',state='model_edit',generation=s.generation)
                else:
                    if not s.approve or len(existing)>4096:return blocked('existing_draft')
                    self.review_turn=s.input_turn
                    if not s.approve('draft',w,valid):
                        return blocked('replacement_declined' if valid() else 'replacement_interrupted')
                if not focused():return blocked(last_error)
                key='AXValue'
                if ax.AXUIElementIsAttributeSettable(b.field,key,None)!=(0,True):
                    if ax.AXUIElementIsAttributeSettable(b.field,'AXSelectedTextRange',None)!=(0,True):
                        return blocked('existing_draft')
                    key=('AXSelectedText' if ax.AXUIElementIsAttributeSettable(b.field,'AXSelectedText',None)==(0,True)
                         else None)
                    selection=ax.AXValueCreate(ax.kAXValueCFRangeType,(0,len(existing.encode('utf-16-le'))//2))
                    if (not focused() or chat_editor.value(ax,b.field)!=existing or
                            ax.AXUIElementSetAttributeValue(b.field,'AXSelectedTextRange',selection)):
                        return blocked('replacement_changed')
                    if attribute(ax,b.field,'AXSelectedText')!=existing:return blocked('replacement_changed')
            else:
                # Insert at the caret for suggestions. Never replace the entire value on a guess.
                keys=('AXSelectedText',) if state=='placeholder' or codex else ('AXSelectedText','AXValue')
                key=next((k for k in keys if ax.AXUIElementIsAttributeSettable(b.field,k,None)==(0,True)),None)
            if not focused():return blocked(last_error)
            if chat_editor.value(ax,b.field)!=existing or not valid():return blocked('replacement_changed')
            if insert_only:
                if not chat_editor.ambiguous_hint(ax,b.field,existing) or not chat_editor.caret_at(ax,b.field):
                    return blocked('replacement_changed')
            elif existing and key!='AXValue' and attribute(ax,b.field,'AXSelectedText')!=existing:
                return blocked('replacement_changed')
            if not existing and attribute(ax,b.field,'AXSelectedText') not in (None,''):
                return blocked('replacement_changed')
            if not focused():return blocked(last_error)
            candidate.draft=args['text']
            candidate.draft_turn=b.turn
            b=self.bound=candidate
            writer='codex_keys' if b.codex_keys else 'native_editor' if key else 'pid_editor'
            s.log('input.sending',kind=kind,target=writer)
            if key:
                if ax.AXUIElementSetAttributeValue(b.field,key,b.draft):return blocked('write_uncertain')
            else:
                reason=(chat_editor.codex_text(s,b,focused,cancel,existing,valid) if b.codex_keys
                        else chat_editor.targeted_text(s,b,focused,cancel,existing,insert_only))
                if reason:return blocked(last_error or reason)
            s.log('input.sent',kind=kind,chars=len(b.draft))
            for i in range(5):
                if i and cancel.wait(.035):break
                if not focused():break
                if chat_editor.editor_text(ax,b,b.draft)==b.draft and current():
                    self.failures-=1
                    b.verified=True
                    b.send_turn=b.turn
                    s.log('chat.draft',state='verified',generation=s.generation)
                    return 'Verified exact draft in the same thread. Not sent. Inspect before chat_send.'
            return blocked(last_error or 'draft_mismatch')
        if b.attempted or not b.draft or not b.verified or b.send_turn!=s.input_turn:
            return blocked('send_locked')
        button=send_button(d,w,win,b.field,valid)
        existing_echo=echo(ax,win,b.field,b.draft,valid)
        s.log('chat.submit',unique_button=bool(button),existing_echo=existing_echo,generation=s.generation)
        if existing_echo:
            return 'Stopped. Matching message already visible. Nothing submitted. Inspect the conversation.'
        if not button and not direct:
            return 'Stopped. No unique Send button. Nothing submitted.'
        frame=foreground_frame(d,s.did)
        if not frame or frame.target_pid!=w.pid or frame.window_id!=w.wid:return 'Focus changed. No send.'
        d.guard_input(frame,button.point if button else None)
        if button and (not hit(d,w,button) or read(ax,button.el)!=button):
            return 'Stopped. Send button changed. No send.'
        if not button:
            # Pick exactly one mechanism before dispatch. Never retry a press.
            from mac_keys import CODES
            pair=[d.q.CGEventCreateKeyboardEvent(None,CODES['enter'],down) for down in (True,False)]
            if any(event is None for event in pair):return 'Stopped. Return unavailable. Nothing submitted.'
            for event in pair:d.q.CGEventSetFlags(event,0)
        if not focused():return blocked(last_error)
        if chat_editor.editor_text(ax,b,b.draft)!=b.draft or not valid():return blocked('draft_mismatch')
        b.attempted=True
        method='send_button' if button else 'return_key'
        s.log('input.sending',kind=kind,target=method)
        if button:
            if ax.AXUIElementPerformAction(button.el,'AXPress'):return UNKNOWN
        else:
            for event in pair:d.q.CGEventPostToPid(w.pid,event)
        s.log('input.sent',kind=kind,target=method)
        return self.receipt(b,ax,current,cancel)

    def receipt(self,b,ax,current,cancel):
        for delay in (0,.06,.14,.24):
            if cancel.wait(delay) or not current():break
            if (chat_editor.editor_text(ax,b,'')=='' and echo(ax,b.win,b.field,b.draft,current)
                    and current()):
                b.confirmed=True
                b.draft=''
                self.pending_turn=None
                self.failures-=1
                return 'Verified outgoing message visible in the original thread and composer cleared. Check separately for a reply.'
        return UNKNOWN
