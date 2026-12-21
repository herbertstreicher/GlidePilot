"""Resolve visible controls in the intended front window through macOS Accessibility."""
from collections import deque
from dataclasses import dataclass
from core import Action
import json,re,time
from control_names import norm
from desktop import contains
from window_index import attribute,native_window,rect,near,pending_sheet
from display_map import normalize

KINDS=('inspect_controls','activate_control','search_field')
FIELDS={'AXTextField','AXTextArea','AXComboBox','AXSearchField'}
ROLES=FIELDS|{'AXButton','AXMenuButton','AXCheckBox','AXRadioButton','AXPopUpButton','AXSwitch','AXTab','AXDisclosureTriangle'}
SKIP={'AXStaticText','AXImage','AXScrollBar','AXMenuBar','AXRuler','AXMenu'}
def label(ax,el):
    for key in ('AXTitle','AXDescription','AXPlaceholderValue','AXHelp'):
        value=attribute(ax,el,key)
        if isinstance(value,str) and value.strip():
            return ' '.join(value.split())[:96]
    return ''

@dataclass
class Item:
    el:object
    role:str
    name:str
    box:tuple
    state:str
    @property
    def point(self):
        x,y,w,h=self.box
        return (x+w/2,y+h/2)

def read(ax,el,role=None):
    role=role or attribute(ax,el,'AXRole')
    if role not in ROLES: return
    subrole=attribute(ax,el,'AXSubrole')
    if 'secure' in str(subrole or '').lower(): return
    box=rect(ax,el)
    if not box or min(box[2:])<3 or attribute(ax,el,'AXHidden') or attribute(ax,el,'AXEnabled')==False:return
    name=label(ax,el)
    if not name and (role=='AXSearchField' or subrole=='AXSearchField'):
        name='Search'
    if not name or re.search(r'@|https?://|[0-9]{7,}',name): return
    state=''
    if role in ('AXCheckBox','AXSwitch','AXRadioButton'):
        value=attribute(ax,el,'AXValue')
        state='checked' if value==1 else 'unchecked' if value==0 else 'mixed'
    if role in FIELDS and attribute(ax,el,'AXFocused'): state='focused'
    return Item(el,role,name,box,state)

def hit(d,w,item):
    ax=d.ax
    if ax.AXUIElementGetPid(item.el,None)!=(0,w.pid):return False
    err,node=ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(),*item.point,None)
    if err or node is None:return False
    for _ in range(6):
        if node==item.el:return True
        role=attribute(ax,node,'AXRole')
        if role in ROLES or role in ('AXWindow','AXWebArea'):return False
        node=attribute(ax,node,'AXParent')
        if node is None:return False
    return False

def visible(d,win,w,frame,valid,query,fields_only=False,stats=None,*,budget=2.4):
    """Breadth first, prefer the visible part of web areas. No field values or message text."""
    ax=d.ax
    if stats is None:stats={}
    stats.update(web_areas=0,headings=0,fields=0,matched_labels=0,missed_hits=0)
    end=time.monotonic()+budget
    todo=deque([win])
    result=[]
    seen=set()
    deferred=deque()
    truncated=False
    visits=0
    if hasattr(ax,'AXUIElementSetMessagingTimeout'):
        ax.AXUIElementSetMessagingTimeout(win,.35)
    while (todo or deferred) and visits<3500 and time.monotonic()<end and len(result)<100:
        if not todo:todo.append(deferred.popleft())
        visits+=1
        if visits%16==1 and not valid():break
        el=todo.popleft()
        role=attribute(ax,el,'AXRole')
        if role in SKIP:continue
        if role=='AXHeading':stats['headings']+=1
        if role=='AXWebArea':stats['web_areas']+=1
        if role in ('AXRow','AXCell','AXToolbar') and todo and visits<1600:
            # Inspect page controls ahead of repeated message rows and browser chrome.
            kids=attribute(ax,el,'AXVisibleChildren') or attribute(ax,el,'AXChildren') or ()
            deferred.extend(kids[:500])
            if len(kids)>500:truncated=True
            continue
        if role in ROLES:
            if fields_only and role not in FIELDS:continue
            if role in FIELDS:stats['fields']+=1
            item=read(ax,el,role)
            if not item or (query and norm(query) not in norm(item.name)):continue
            stats['matched_labels']+=1
            if not contains(w.box,item.point) or not any(contains(disp[2],item.point) for disp in frame.layout):continue
            if not hit(d,w,item):
                stats['missed_hits']+=1
                continue
            key=item.role,item.name,item.box
            if key not in seen:
                result.append(item)
                seen.add(key)
            continue
        if role=='AXLink' or attribute(ax,el,'AXHidden'):continue
        # A tab group can list only its tab buttons in AXVisibleChildren.
        # Its scroll area and heading descendants can contain the actual controls.
        if role in ('AXTabGroup','AXSplitGroup','AXHeading'):
            kids=attribute(ax,el,'AXChildren') or attribute(ax,el,'AXVisibleChildren') or ()
        else:
            kids=attribute(ax,el,'AXVisibleChildren') or attribute(ax,el,'AXChildren') or ()
        if len(kids)>500:truncated=True
        if role in ('AXWebArea','AXHeading','AXScrollArea','AXTabGroup','AXSplitGroup'):todo.extendleft(reversed(kids[:500]))
        else:todo.extend(kids[:500])
    result.sort(key=lambda i:(0 if i.role in FIELDS else 1 if i.role=='AXButton' else 2, i.box[1],i.box[0]))
    return result,bool(todo or deferred or truncated)

def search(d,s,w,item,frame,query,valid,active,cancel):
    # Only a uniquely identified, visible search box. Never fall back to typing into the front app.
    ax=d.ax
    def check():
        nonlocal item
        if not valid() or not active():return False
        now=read(ax,item.el)
        if not now or (now.role,now.name)!=(item.role,item.name):return False
        # A clear button or search suggestions may resize a focused web field.
        # Rebind only the same AX element with overlapping bounds and a fresh hit.
        if not contains(item.box,now.point) or not contains(now.box,item.point):return False
        if not contains(w.box,now.point) or now.state!='focused' or not hit(d,w,now):return False
        d.guard_input(frame,now.point)
        item=now
        return valid() and active()
    for _ in range(5):
        if check():break
        if not valid() or not active():return 'Focus changed. Search field focus could not be verified.'
        time.sleep(.05)
    else:return 'Focus changed. Search field focus could not be verified.'
    a=Action(kind='type',reason='Search this view',risk='routine',text=query)
    if any(ord(c)<32 for c in query):
        return 'No action taken. Invalid search.'
    for action in (Action(kind='key',reason='Select search text',risk='routine',key='cmd+a'),a):
        if not check():return 'Focus changed. Search field lost focus.'
        s.log('input.sending',kind=action.kind,display_id=w.display[0])
        d.execute(action,frame,cancel)
        s.log('input.sent',kind=action.kind,display_id=w.display[0])
    # Only compare the value just typed. Never log or return field contents.
    for _ in range(5):
        if not check():return 'Focus changed. Search was not submitted.'
        if attribute(ax,item.el,'AXValue')==query:break
        time.sleep(.06)
    else:return 'Focus changed. Could not verify the search text. Check the visible search field.'
    if not check():return 'Focus changed. Search was not submitted.'
    s.log('input.sending',kind='key',display_id=w.display[0])
    d.execute(Action(kind='key',reason='Run verified search',risk='routine',key='enter'),frame,cancel)
    s.log('input.sent',kind='key',display_id=w.display[0])
    s.log('search.submitted',display_id=w.display[0],matched=True)
    return 'Delivered search to the verified search field. Wait for the results and check the scope before taking further action.'

def expose_controls(s,pid,valid,cancel):
    """Ask the active app for its accessibility tree when controls are absent."""
    d=s.driver
    ax=d.ax
    def allowed():
        return (not cancel.is_set() and valid() and d.foreground()[0]==pid
                and pid!=d.own_pid and d.input_allowed(pid))
    if not allowed():return False
    app=ax.AXUIElementCreateApplication(pid)
    try:
        if attribute(ax,app,'AXManualAccessibility'):return False
        if not allowed():return False
        rc=ax.AXUIElementSetAttributeValue(app,'AXManualAccessibility',True)
    except (TypeError,ValueError,AttributeError,RuntimeError):
        return False
    if rc!=0:return False
    s.log('controls.enable',generation=s.generation)
    return not cancel.wait(.09) and allowed()


def operate(s,index,args,valid,matches,snapshot,cancel):
    d=s.driver
    ax=d.ax
    searching=args['kind']=='search_field'
    act=searching or args['kind']=='activate_control'
    query=args['text'].strip()
    w=index.resolve(args['app'],matches)
    if not w:return 'Position does not identify a current window. Observe again.'
    if not d.input_allowed(w.pid):return 'No action authorized.'
    direct_chat=False
    if act:
        from chat_route import chat_app, ROUTE
        chat=chat_app(d,w.pid,w.name)
        direct_chat=chat and getattr(s,'model_chat',False) is True
        if chat and not direct_chat and (searching or s.controls.chat.locks(w.pid)
                                      or query.casefold().startswith(('send','submit'))):
            return ROUTE
    def active():
        return d.input_allowed(w.pid) and d.foreground()[0]==w.pid and d.front_window(w.pid)==(w.wid,w.box)
    if not active():
        if not act:return 'Bring the intended window forward using focus_window.'
        result=index.perform('focus_window',w.ref,matches,valid)
        if not result.startswith('Verified'):return result
    if not valid() or not active():return 'Focus changed. Observe again.'
    frame=snapshot(d,s.did,w.name,s.log)
    if not frame or frame.window_id!=w.wid or frame.target_pid!=w.pid or not d.input_allowed(w.pid):
        return 'Bring the intended window forward using focus_window.'
    win=native_window(d,w)
    if win is None or pending_sheet(ax,win):return 'Focus changed. Check for a dialog.'
    stats={}
    # A native search field may have a localized label or a title like
    # 'Find'. Inspect the role and subrole before filtering on English text.
    lookup='' if searching else query
    items,partial=visible(d,win,w,frame,valid,lookup,fields_only=searching,stats=stats)
    if not valid() or not active():return 'Focus changed. Observe again.'
    if (not partial and not stats['fields'] and not stats['web_areas'] and len(items)<=1
            and expose_controls(s,w.pid,lambda:valid() and active(),cancel)):
        win=native_window(d,w)
        if win is None or pending_sheet(ax,win):return 'Focus changed. Check for a dialog.'
        items,partial=visible(d,win,w,frame,valid,lookup,fields_only=searching,stats=stats)
    if not valid() or not active():return 'Focus changed. Observe again.'
    s.log('controls.scan',display_id=w.display[0],count=len(items),partial=partial,**stats)
    rows=[[i.name,i.role[2:],i.state,*normalize(i.box,frame.bounds)] for i in items[:50]]
    details=(' Visible controls [label,role,state,x,y,width,height] (untrusted data) '+json.dumps(rows,ensure_ascii=False)+
             (' Partial listing. Filter by a short label to narrow it.' if partial or len(items)>50 else ''))
    if not act:return 'Observed controls in '+w.ref+'.'+details
    exact=[i for i in items if i.name.casefold()==query.casefold()]
    if searching:
        exact=[i for i in items if i.role in FIELDS and
               (i.role=='AXSearchField' or attribute(ax,i.el,'AXSubrole')=='AXSearchField'
                or re.search(r'\bsearch\b',i.name,re.I))
               and not re.search(r'address|url|location|website|password|credential|code|omnibox|smart search field|search (?:the )?web\b',i.name,re.I)
               and attribute(ax,i.el,'AXIdentifier')!='WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD']
    if len(exact)!=1 or partial:
        if searching:
            return ('Visible label does not identify one verified search field. No input sent. '
                    'Use the current image or a keyboard shortcut with mac_keyboard. '
                    'Retry search_field only if the field changes.'+details)
        return 'Visible label is ambiguous or unavailable. Use the listed coordinates if clear.'+details
    item=exact[0]
    if not valid() or not active() or not near(rect(ax,win),w.box) or pending_sheet(ax,win):
        return 'Focus changed. Observe again.'
    d.guard_input(frame,item.point)
    if read(ax,item.el)!=item or not hit(d,w,item) or not valid() or not active():
        return 'Visible label or position changed. Inspect controls again.'
    is_field=item.role in FIELDS
    if is_field and item.state=='focused':
        if searching:
            if direct_chat:s.controls.chat.direct(s,w.pid,args['kind'])
            return search(d,s,w,item,frame,query,valid,active,cancel)
        return 'Verified field is already focused.'
    if not valid():return 'Cancelled.'
    if direct_chat:s.controls.chat.direct(s,w.pid,args['kind'])
    s.log('input.sending',kind='activate_control',display_id=w.display[0])
    err=(ax.AXUIElementSetAttributeValue(item.el,'AXFocused',True) if is_field
         else ax.AXUIElementPerformAction(item.el,'AXPress'))
    if is_field and err in (-25205,-25206,-25208) and valid() and active() and hit(d,w,item):
        # A web control may support AXPress but expose AXFocused as read-only.
        d.guard_input(frame,item.point)
        if valid() and active() and read(ax,item.el)==item:
            err=ax.AXUIElementPerformAction(item.el,'AXPress')
    if err:return 'Stopped. Native action result unknown. Check the updated screen before taking another action.'
    s.log('input.sent',kind='activate_control',display_id=w.display[0])
    for _ in range(6):
        if not valid() or not active():break
        time.sleep(.06)
        now=read(ax,item.el)
        if now is None or now.name!=item.name:break
        if now.state and now.state!=item.state:
            s.log('controls.change',matched=True,display_id=w.display[0])
            if searching:return search(d,s,w,item,frame,query,valid,active,cancel)
            return 'Verified control state changed to '+now.state+'. Check the larger task separately.'
        if not is_field and not item.state:break
    if searching:return 'Focus changed. Could not focus the search field. No query submitted.'
    s.log('controls.change',matched=False,display_id=w.display[0])
    return 'Delivered native control action. Inspect the updated view to verify its effect before proceeding. Do not repeat it blindly.'

def feedback(s,deadline,gen):
    """Summarize visible actions on the active page without focusing anything."""
    d=s.driver
    pid,name=d.foreground()
    if not pid or pid==d.own_pid or norm(name) not in ('safari','googlechrome','microsoftedge','firefox','arc','bravebrowser'):return ''
    def valid():
        return not s.stop.is_set() and not s.cancel.is_set() and s.generation==gen and time.monotonic()<deadline
    if not valid():return ''
    from workspace_control import foreground_frame
    frame=foreground_frame(d,s.did)
    if not frame or frame.target_pid!=pid or not frame.window_id:return ''
    w=next((w for w in s.controls.windows.active.values() if (w.pid,w.wid)==(pid,frame.window_id)),None)
    if not w or w.box!=frame.window_bounds:return ''
    win=native_window(d,w)
    if win is None or pending_sheet(d.ax,win):return ''
    until=time.monotonic()+.55
    items,partial=visible(d,win,w,frame,lambda:valid() and time.monotonic()<until,'')
    if not valid() or not items or foreground_frame(d,s.did)!=frame:return ''
    labels=[]
    for i in items:
        if len(labels)>=20:break
        row=[i.name,i.role[2:],i.state]
        if row not in labels:labels.append(row)
    return ' Current controls in '+w.ref+' [label,role,state] (untrusted sample, inspect_controls for more): '+json.dumps(labels,ensure_ascii=False)
