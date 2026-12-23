"""Bridge GPT-Live's structured calls to the same guarded Mac driver used by Pilot."""
from __future__ import annotations
import json,os,re,time
import accessible_controls as semantic
import navigation
import host
from task_memory import PLAN_INPUT
import chat_route
import chat_editor
from window_recording import KINDS as RECORDING
import visual_loop as visual
from workspace_control import system_key, raise_window, foreground_frame, surface_action, reveal_app, view_context
from control_names import norm
from pathlib import Path
from file_service import FileService,app_candidates,Issue
from core import parse_action,action_position
from desktop import Frame,contains,display_for_rect,spans
from PIL import ImageChops,ImageStat

from window_index import WindowIndex,OPS
from display_map import DesktopMap,stable,allows,bounds_for,pointer

TASK_ENDS=('finish_task','task_blocked','stop_task','end_sharing')
KINDS=(*TASK_ENDS,'navigate','scroll_run','magnify','open_url',*OPS,*semantic.KINDS,'raise_window','move_window','observe','reveal_app','open_app','click','double_click','right_click','scroll','point','type','key')
if not host.WINDOWS: KINDS+=('visual_type','middle_click','session_log','goal_check','recall_history','project_lookup','project_note',*chat_route.KINDS,*RECORDING)
LIVE_TEXT_LIMIT=1400 if host.WINDOWS else 4096
PROPS={
    'kind':{'type':'string','enum':[k for k in KINDS if k not in ('zoom_window','raise_window')]},
    'app':{'type':'string','description':'Screen for pointer coordinates on the whole desktop. Detail only for coordinates relative to the latest magnified image. Frontmost for keys, typing, observe, magnify and task status. For window operations use @ref from observe. For open_app or reveal_app use an app name. Dock, Desktop or Menu Bar are also available.'},
    'text':{'type':'string','description':'Verbatim text for type. One chord like cmd+n for key. Absolute HTTPS URL for open_url. Brief visible evidence for finish_task or obstacle for task_blocked (140 characters). For inspect_controls use a label filter or empty, activate_control an exact label, search_field a query. For navigate use 1-4 comma-separated steps without spaces after commas from: '+', '.join(navigation.COMMANDS)+'. For scroll_run use slow, normal or fast. Empty otherwise.'},
    'x':{'type':'integer','description':'Horizontal position across the selected image (Screen or Detail), left 0 to right 1000. Also used for magnify and move_window. Zero when unused.'},
    'y':{'type':'integer','description':'Vertical position from selected image top 0 to bottom 1000. Also used for magnify and move_window. Zero when unused.'},
    'delta':{'type':'integer','description':'Scroll or scroll_run lines per step from -6 down to +6 up. Otherwise 0.'},
}
if not host.WINDOWS:
    PROPS['text']['description']+=(' Use record_window alone on an active @window to request local video-only capture. '
        'Use record_display alone with app "Display N" for one entire display. N must be its actual display ID. '
        'Use recording_status or stop_recording alone with Frontmost. All recording calls take empty text and zero numbers. '
        ' Chat uses @window, zeros. Pair chat_check + chat_draft, optionally prefixed by focus_window on that ref. Without focus, chat_check may specify Screen x,y inside the visibly focused composer. '
        'chat_check takes exact visible thread title or empty to refresh a pinned thread. '
        'chat_draft takes a new message, chat_send takes empty text. session_log uses Frontmost and empty text, alone or followed by observe.'
        ' recall_history alone uses Frontmost, zero numbers and up to 140 characters of topic keywords, '
        'optionally with last night, yesterday, today or YYYY-MM-DD. Only for requested conversation recall.'
        ' goal_check alone or followed by observe uses Frontmost, zero numbers and empty text to recall a session goal, or up to 140 characters '
        'to update the objective and limits. Omit private details, message bodies and commands.'
        ' For type, chat_draft and visual_type use 1–4096 printable characters on one line. '
        'visual_type must be the only action. Set x,y inside the visibly focused custom editor on Screen or Detail. '
        'No automatic click or submission. For key use f1–f20, numpad0–numpad9, numpadenter, grave, semicolon, quote, equal or backslash as needed.')
STEP_SCHEMA={'type':'object','properties':PROPS,'required':list(PROPS),'additionalProperties':False}
MAC_TOOL={'name':'mac_control','type':'function','strict':True,
          'description':'Observe and operate the Mac. Use finish_task only after confirming the goal, task_blocked only for a real blocker, stop_task on a stop request, end_sharing to disconnect and mute. Use Frontmost for these. Send 1–8 ordered actions per call. Combine known steps, such as focus_window, click, key, type, key. Return one image at the end. Stop and finish actions must stand alone. navigate runs bounded navigation in the front window. scroll_run repeats up to 12 times at a visible front window point.',
          'parameters':{'type':'object','properties':{'actions':{'type':'array','items':STEP_SCHEMA}},
                        'required':['actions'],'additionalProperties':False}}

def key_name(text):
    text=text.strip().lower().replace('⌘','cmd+').replace('⇧','shift+').replace('⌥','option+').replace('⌃','ctrl+')
    text=re.sub(r'^(command|cmd|control|ctrl|alt|option|shift)[- ](?=[a-z0-9])',r'\1+',text)
    names={'↩':'enter','newline':'enter','page down':'pagedown','page up':'pageup','return':'enter','escape':'escape','esc':'escape','control':'ctrl','alt':'option','command':'cmd','spacebar':'space'}
    if not host.WINDOWS:
        names.update({'numpadperiod':'numpaddecimal','numpaddot':'numpaddecimal',
                      'numpad.':'numpaddecimal','numpadreturn':'numpadenter',
                      '=':'equal',';':'semicolon',"'":'quote','`':'grave','backtick':'grave',
                      chr(92):'backslash',',':'comma','.':'period','/':'slash',
                      '[':'leftbracket',']':'rightbracket','-':'minus'})
    return '+'.join(names.get(part.strip(),part.strip()) for part in text.casefold().split('+'))

def validate(a):
    if not isinstance(a,dict) or set(a)-{'risk','reason'}!=set(PROPS) or a['kind'] not in KINDS: raise ValueError
    # Older local fixtures include unused metadata. Never evaluate model rationale.
    a=dict(a,risk='routine',reason='Live tool call')
    for k,n in [('app',96),('text',LIVE_TEXT_LIMIT if a['kind'] in ('type','visual_type','chat_draft') else 1400),('reason',180)]:
        if not isinstance(a[k],str) or len(a[k])>n or not a[k].isprintable() and a[k]: raise ValueError
    if not norm(a['app']) or re.search(r'[/\\:]|^[-.]|\.\.',a['app']) or norm(a['app'])=='glidepilot': raise ValueError
    for k in ('x','y','delta'):
        if type(a[k])!=int: raise ValueError
    k=a['kind']
    if k in RECORDING:
        if a['text'] or a['delta'] or a['x'] or a['y']:raise ValueError
        if k=='record_window':
            if not re.fullmatch(r'@[1-9][0-9]*',a['app']):raise ValueError
        elif k=='record_display':
            if not re.fullmatch(r'Display [1-9][0-9]{0,9}',a['app']):raise ValueError
        elif a['app']!='Frontmost':raise ValueError
        return parse_action(json.dumps(dict(kind='observe',reason=a['reason'],risk=a['risk'])))
    if k in (*chat_route.KINDS,'session_log','goal_check','recall_history','project_lookup','project_note'):
        if a['delta']:raise ValueError
        if a['x'] or a['y']:
            if k!='chat_check' or not a['text'].strip() or not (0<a['x']<=1000 and 0<a['y']<=1000):raise ValueError
        if k in ('project_lookup','project_note'):
            if a['app']!='Frontmost' or len(a['text'])>(140 if k=='project_lookup' else 512):raise ValueError
            if k=='project_note':
                entries=a['text'].split(' || ')
                if len(entries)>3 or any(entry.count('|')!=3 for entry in entries):raise ValueError
        elif k in ('goal_check','recall_history'):
            if k=='recall_history' and not a['text'].strip():raise ValueError
            if a['app']!='Frontmost':raise ValueError
            if k=='recall_history' and len(a['text'])>140:raise ValueError
            if k=='goal_check' and len(a['text'])>PLAN_INPUT:raise ValueError
        elif k=='session_log':
            if a['app']!='Frontmost' or a['text']:raise ValueError
        elif not re.fullmatch(r'@[1-9][0-9]*',a['app']):raise ValueError
        if k=='chat_check' and len(a['text'])>256:raise ValueError
        if k=='chat_draft' and not a['text'].strip():raise ValueError
        if k=='chat_send' and a['text']:raise ValueError
        return parse_action(json.dumps(dict(kind='observe',reason=a['reason'],risk=a['risk'])))
    if k in ('visual_type','middle_click'):
        if a['app'] not in ('Screen','Detail') or a['delta'] or not (0<=a['x']<=1000 and 0<=a['y']<=1000):
            raise ValueError
        if k=='visual_type':
            return parse_action(json.dumps(dict(kind='type',text=a['text'],reason=a['reason'],risk=a['risk'])),
                                type_limit=LIVE_TEXT_LIMIT)
        if a['text']: raise ValueError
        from core import Action
        return Action(k,a['reason'],a['risk'],x=a['x'],y=a['y'])
    if k in ('navigate','scroll_run'):
        navigation.validate(a)
        return parse_action(json.dumps(dict(kind='observe',reason=a['reason'],risk=a['risk'])))
    if k=='magnify':
        if a['text'] or a['delta'] or not (0<=a['x']<=1000 and 0<=a['y']<=1000): raise ValueError
        return parse_action(json.dumps(dict(kind='observe',reason=a['reason'],risk=a['risk'])))
    if k in semantic.KINDS:
        if (a['x'] or a['y'] or a['delta'] or len(a['text'])>(300 if k=='search_field' else 96) or
            (k!='inspect_controls' and not a['text'].strip())): raise ValueError
        return parse_action(json.dumps(dict(kind='observe',reason=a['reason'],risk=a['risk'])))
    if k=='open_url':
        from urllib.parse import urlsplit
        url=urlsplit(a['text'])
        if (a['x'] or a['y'] or a['delta'] or url.scheme!='https' or not url.hostname or url.username is not None
            or url.password is not None or '\\' in a['text'] or any(c.isspace() for c in a['text'])):raise ValueError
        _=url.port
        return parse_action(json.dumps(dict(kind='observe',reason=a['reason'],risk=a['risk'])))
    if k in ('finish_task','task_blocked'):
        if a['x'] or a['y'] or a['delta'] or len(a['text'])>140 or (k=='task_blocked' and not a['text'].strip()):raise ValueError
        return parse_action(json.dumps(dict(kind='observe',reason=a['reason'],risk=a['risk'])))
    if k in OPS or k in ('stop_task','end_sharing'):
        if a['x'] or a['y'] or a['text'] or a['delta']: raise ValueError
        return parse_action(json.dumps(dict(kind='observe',reason=a['reason'],risk=a['risk'])))
    if k!='scroll' and a['delta']!=0: raise ValueError
    if k in ('key','type','observe','reveal_app','open_app') and (a['x'] or a['y']): raise ValueError
    if k in ('open_app','observe','reveal_app') and a['text']: raise ValueError
    fields=dict(kind='observe' if k in ('observe','open_app','reveal_app') else k,reason=a['reason'],risk=a['risk'])
    if k in ('type','key'): fields['text' if k=='type' else 'key']=a['text'] if k=='type' else key_name(a['text'])
    elif k not in ('open_app','observe','reveal_app'):
        if k in ('raise_window','move_window'): fields['kind']='point'
        fields.update(x=a['x'],y=a['y'])
        if k=='scroll': fields['delta']=a['delta']
    return parse_action(json.dumps(fields),type_limit=LIVE_TEXT_LIMIT)

def clean_app(name):
    return re.sub(r'(?i)\.app$', '', name.strip())

def matches(actual,expected):
    actual,expected=clean_app(actual),clean_app(expected)
    aliases={'googlechrome':'chrome','microsoftword':'word','microsoftexcel':'excel',
             'microsoftpowerpoint':'powerpoint','microsoftoutlook':'outlook','visualstudiocode':'vscode'}
    return aliases.get(norm(actual),norm(actual))==aliases.get(norm(expected),norm(expected))

def resolve_app(driver,name,check=lambda:True):
    # Prefer standard installation locations. Fall back to a unique discovered bundle.
    name=clean_app(name)
    if not name.strip() or '/' in name or ':' in name or name.startswith(('-', '.')): return None
    roots=[Path('/Applications'),Path('/System/Applications'),Path('/System/Library/CoreServices'),Path.home()/'Applications']
    paths=set()
    for root in roots:
        for folder in (root,root/'Utilities'):
            try: entries=list(folder.glob('*.app'))
            except OSError: continue
            for p in entries:
                if matches(p.stem,name): paths.add(p.resolve())
    if not paths:
        path=driver.workspace.fullPathForApplication_(name)
        if isinstance(path,str) and matches(Path(path).stem,name): paths.add(Path(path).resolve())
    allowed=[p for p in paths if p.is_dir() and p.suffix=='.app' and any(p.is_relative_to(r) for r in roots)]
    if allowed:return allowed[0] if len(allowed)==1 else None
    if not check():return None
    try:found=app_candidates(name,check)
    except Issue:return None
    return found[0] if len(found)==1 else None

def open_app(driver,name,cancel,check):
    running=[a for a in driver.workspace.runningApplications()
             if a.activationPolicy()==0 and matches(str(a.localizedName() or ''),name)
             and int(a.processIdentifier())!=driver.own_pid]
    if len(running)>1: return 'More than one running app matches. Please choose the window.'
    path=None if running else resolve_app(driver,name,check)
    # Reopen an app with no windows (activate alone may do nothing).
    if running and not any(win.get('kCGWindowOwnerPID')==int(running[0].processIdentifier())
                           and win.get('kCGWindowLayer')==0 for win in driver.windows()):
        path=resolve_app(driver,name,check)
        if path:running=[]
    if not running and not path: return 'No unique application matched. Use mac_files find with category app, then open its reference.'
    if cancel.is_set() or not check(): return 'Cancelled.'
    if running:
        driver.activate(int(running[0].processIdentifier()))
    else:
        import subprocess
        subprocess.run(['/usr/bin/open',str(path)],timeout=5,check=True,env={'PATH':'/usr/bin:/bin','HOME':str(Path.home())},
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if path:
        import plistlib
        try:
            with (path/'Contents'/'Info.plist').open('rb') as f: info=plistlib.load(f)
            if info.get('LSUIElement') or info.get('LSBackgroundOnly'):
                return 'Requested launch of a background utility. Inspect the display for its controls. Do not assume it is a window.'
        except (OSError,ValueError,plistlib.InvalidFileException): pass
    for poll in range(25):
        if cancel.is_set() or not check():return 'Cancelled.'
        if matches(driver.foreground()[1],name): return 'Active app: '+name+'. Wait for its window before using controls.'
        if poll < 24 and cancel.wait(.1): break
    return 'Activation requested but focus is unverified. Inspect the new display before replanning.'

def snapshot(driver,did,expected,log=None):
    pid,name=driver.foreground()
    if not pid or pid==driver.own_pid or not matches(name,expected):
        if log: log('target.rejected',reason='wrong_app')
        return None
    layout=driver.displays()
    win,box=driver.front_window(pid)
    display=display_for_rect(layout,box)
    if not stable(did,layout) or not allows(did,display) or (driver.separate_spaces and spans(layout,box)):
        if log: log('target.rejected',reason='no_display' if not display else 'wrong_display' if not allows(did,display) else 'clipped',
                    display_id=display[0] if display else -1)
        return None
    if log: log('target.matched',display_id=display[0])
    return Frame(b'',(0,0),bounds_for(did,display),pid,name,win,box,display,layout)

def ax_context(d,pid,point):
    """Read labels and roles only. No field values, clipboard or document content."""
    if getattr(d,'platform',None)=='windows':
        return d.control_context(pid,point)
    ax=d.ax
    if point:
        err,obj=ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(),*point,None)
    else:
        err,obj=ax.AXUIElementCopyAttributeValue(ax.AXUIElementCreateApplication(pid),'AXFocusedUIElement',None)
    if err or obj is None: return ('','','')
    def attr(k):
        err,value=ax.AXUIElementCopyAttributeValue(obj,k,None)
        return '' if err else str(value or '')[:120]
    return (attr('AXRole'),attr('AXSubrole'),attr('AXTitle') or attr('AXDescription'))

def same_patch(before,after,action):
    if before.size!=after.size: return False
    x,y=action_position(action,(0,0,*before.size))
    box=(max(0,int(x)-36),max(0,int(y)-28),min(before.width,int(x)+36),min(before.height,int(y)+28))
    return max(ImageStat.Stat(ImageChops.difference(before.crop(box),after.crop(box))).mean)<7

class Controls:
    def __init__(self,source):
        self.s=source
        self.chat=chat_route.Chat()
        self.windows=WindowIndex(source)
        self.files=FileService(source)

    def access_summary(self):
        s=self.s
        if not s.actions:return 'View-only session. Desktop control is off.'
        try:
            screen,control=s.driver.permissions()
        except Exception:
            return 'Mac permission status unavailable. Do not infer denial.'
        s.log('access.check',control=bool(control),ready=bool(screen))
        return ('Mac session control enabled. Screen recording '+('granted' if screen else 'unavailable')+
                '. Full Mac control '+('granted' if control else 'unavailable')+
                '. Protected targets and focus checks can still block individual actions.')

    def run(self,args,cancel,deadline):
        return self.run_step(args,cancel,deadline,lambda:True)

    def run_step(self,args,cancel,deadline,guard,*,keyboard_anchor=None):
        s=self.s
        d=s.driver
        if isinstance(args,dict) and str(args.get('kind','')).startswith('file_'):
            return self.files.run(args,cancel,deadline)
        if isinstance(args,dict) and args.get('kind')=='drag':
            from drag_control import perform_drag
            return perform_drag(self,args,cancel,deadline,same_patch,matches)
        def valid():
            return (s.actions and not s.closed and not cancel.is_set() and not s.stop.is_set()
                    and time.monotonic()<deadline and (not isinstance(s.did,DesktopMap)
                    or stable(s.did,d.displays())) and guard())
        if isinstance(args,dict) and args.get('kind')=='log_view':
            return self.run_step(args['log'],cancel,deadline,guard)
        if isinstance(args,dict) and args.get('kind')=='chat_prepare':
            check,draft=args['check'],args['draft']
            if self.chat.bound:self.chat.bound.send_turn=None
            if not valid() or not s.visual:return 'No action authorized.'
            gen=s.generation
            target=self.windows.resolve(check['app'],matches)
            if not target or not chat_route.chat_app(d,target.pid,target.name):
                return 'Focus changed. Observe the intended chat window again.'
            anchor=(target.pid,(target.wid,target.box))
            if 'focus' in args:
                if not d.input_allowed() or getattr(d,'target_only',False):return 'No action authorized.'
                result=self.run_step(args['focus'],cancel,deadline,guard)
                if not result.startswith('Verified focus window'):return result
            if not valid() or s.generation!=gen or visual.focus(d)!=anchor:
                return 'No recent display frame. Focus the intended window first.'
            if (not s.view or s.view.generation!=gen or s.view.keyboard!=anchor
                    or time.monotonic()-s.view.captured>12 or 'focus' in args):
                # A named, coordinate-free transaction can refresh locally.
                # Never transfer a point or click receipt across the refresh.
                if check['x'] or check['y']:
                    return 'No recent display frame. Recheck the visible editor point.'
                self.chat.last_click=None
                fresh=visual.snapshot(s,dict(kind='observe'),gen,focus_window=True)
                if not valid() or s.generation!=gen or fresh.keyboard!=anchor or visual.focus(d)!=anchor:
                    return 'Focus changed. No draft prepared.'
                s.view=fresh
            result=self.run_step(check,cancel,deadline,guard)
            if result.startswith('Verified outgoing message'):
                return 'Stopped. Confirmed the previous outgoing message only. No new draft prepared.'
            if not result.startswith('Verified thread and composer.'):return result
            return self.run_step(draft,cancel,deadline,guard)
        if isinstance(args,dict) and args.get('kind')=='sequence':
            import action_sequence
            return action_sequence.run(self,args,cancel,deadline,valid)
        if isinstance(args,dict) and args.get('kind')=='keyboard':
            import keyboard_sequence
            return keyboard_sequence.run(self,args,cancel,deadline,valid,bound_window=keyboard_anchor)
        try: a=validate(args)
        except (ValueError,TypeError):
            if isinstance(args,dict) and args.get('kind')=='key':
                return 'Invalid key. Use one key like enter, tab or escape or one chord such as cmd+a in text. Set x, y and delta to 0.'
            return 'Invalid Mac action. No input sent.'
        app=args['app']
        if not s.actions: return 'No action authorized.'
        if not valid(): return 'Cancelled.'
        if args['kind'] in RECORDING:
            if not s.recording or not s.visual:return 'Stopped. Recording is available only in Live Mac control.'
            return s.recording.run(args,valid)
        if args['kind']=='session_log':
            from diagnostics import Journal
            if isinstance(s.record,Journal):return s.record.summary()+' '+self.access_summary()
            return 'Stopped. No active local GlidePilot journal.'
        if args['kind'] in chat_route.KINDS:
            return self.chat.run(self,args,cancel,valid)
        if args['kind']=='visual_type':
            from visual_entry import enter_text
            return enter_text(s,args,a,valid,same_patch,ax_context)
        if args['kind'] in ('navigate','scroll_run'):
            return navigation.run(self,args,cancel,deadline,valid)
        if args['kind']=='open_url':
            import subprocess
            if not valid():return 'Cancelled.'
            subprocess.run(['/usr/bin/open',args['text']],check=True,timeout=5,env={'PATH':'/usr/bin:/bin','HOME':str(Path.home())},
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            return 'Requested HTTPS navigation in the default browser. Verify the page.'
        if args['kind'] in ('finish_task','end_sharing'):return 'Observed end of task.'
        if args['kind']=='magnify':
            return 'Observed detail from the shared desktop.'
        if args['kind']=='observe':
            return 'Observed current display. '+view_context(s)+' '+self.windows.summary()
        if args['kind'] in semantic.KINDS:
            return semantic.operate(s,self.windows,args,valid,matches,snapshot,cancel)
        if args['kind'] in OPS:
            return self.windows.perform(args['kind'],app,matches,valid)
        if args['kind'] in ('open_app','reveal_app'):
            if args['kind']=='reveal_app': return reveal_app(d,resolve_app(d,app,valid),valid)
            return open_app(d,app,cancel,valid)
        if args['kind']=='move_window':
            from drag_control import move_window
            return move_window(self.windows,app,a,matches,valid)
        if args['kind']=='raise_window':
            return raise_window(s,a,args,valid,same_patch,matches)
        if a.kind in visual.POINTERS and norm(app) in ('screen','detail','frontmost'):
            if norm(app)=='detail':
                if not s.view or not s.view.crop: return 'No recent display frame. Request magnify first.'
                a=validate(s.view.mapped(args))
            return visual.mouse(s,a,valid,same_patch,ax_context)
        if norm(app) in ('dock','menubar','desktop'):
            if a.kind not in ('click','right_click','point'): return 'Invalid action for this system surface.'
            return surface_action(s,a,args,valid,same_patch)
        if s.visual and a.kind in visual.POINTERS:
            target=self.windows.resolve(app,matches)
            if not target:return 'Position does not identify a unique window. Use Screen for visual input.'
            return visual.mouse(s,a,valid,same_patch,ax_context,(target.pid,target.wid))
        front=norm(app)=='frontmost' and a.kind in ('key','type')
        ref=None
        if app.startswith('@'):
            ref=self.windows.resolve(app,matches)
            if not ref: return 'Position does not identify a current window. Observe again.'
            app=ref.name
        global_key=system_key(a)
        def current(): return foreground_frame(d,s.did,system_key=global_key) if front else snapshot(d,s.did,app,s.log)
        frame=current()
        if s.visual and a.kind in ('key','type') and not front and not frame:
            return 'Focus changed. Inspect the new window before typing.'
        if isinstance(s.did,DesktopMap) and not front:
            pos=None
            if a.x is not None:
                screen,pos=pointer(s.did,d.displays(),a)
                if not screen: return 'Position is outside the active displays. Observe again.'
            if not ref and (not frame or (pos and not contains(frame.window_bounds,pos))):
                candidates=[w for w in self.windows.scan().values() if matches(w.name,app) and
                            (not pos or contains(w.box,pos))]
                if len(candidates)==1: ref=candidates[0]
            if ref and (not frame or (frame.target_pid,frame.window_id)!=(ref.pid,ref.wid)):
                if pos and not contains(ref.box,pos): return 'Position is outside the target window.'
                result=self.windows.perform('focus_window',ref.ref,matches,valid)
                if not result.startswith('Verified'): return result
                frame=current()
        if ref and (not frame or (frame.target_pid,frame.window_id)!=(ref.pid,ref.wid)):
            return 'Bring that window forward with focus_window first.'
        if frame and front: app=frame.target_name
        chat=bool(frame and s.visual and a.kind in ('type','key') and not host.WINDOWS
                  and chat_route.chat_app(d,frame.target_pid,frame.target_name))
        direct_chat=chat and getattr(s,'model_chat',False) is True
        if chat and not direct_chat:
            # A conversation is not identified by the foreground PID or window.
            if a.kind=='type' or a.key not in ('escape','up','down','pageup','pagedown','home','end','cmd+f','cmd+c'):
                return chat_route.ROUTE
        if s.visual and a.kind in ('type','key') and not global_key:
            if keyboard_anchor is None and (not s.view or s.view.generation!=s.generation or not s.view.keyboard):
                return 'No recent display frame. Observe the input destination first.'
            if (keyboard_anchor or s.view.keyboard)!=visual.focus(d):
                return 'Focus changed. Inspect the current destination before typing.'
        if frame:
            s.log('input.target',display_id=frame.display[0],kind=a.kind,
                  target=norm(app) if norm(app) in ('safari','terminal','finder','calculator','textedit') else 'other')
        if not frame: return 'Bring '+app+' forward with focus_window or open_app. No input sent.'
        pos=action_position(a,frame.bounds) if a.x is not None else None
        if pos and not contains(frame.window_bounds,pos): return 'Position is outside the target window.'
        d.guard_input(frame,pos)
        ctx=ax_context(d,frame.target_pid,pos)
        if 'secure' in ctx[1].lower(): return 'Secure field. Enter credentials yourself.'
        if pos:
            before=s.latest
            if before is None or time.monotonic()-before[0]>2: return 'No recent display frame.'
        if not valid() or current()!=frame: return 'Focus changed. No input sent.'
        if pos and not same_patch(before[1],s.screen.get(),a): return 'The visible target changed. No input sent.'
        if ax_context(d,frame.target_pid,pos)!=ctx or not valid(): return 'Focus changed. No input sent.'
        if a.kind=='key':
            mods=set(a.key.split('+'))
            category='global' if {'cmd','shift'}<=mods else 'shortcut' if len(mods)>1 else 'single'
            s.log('keyboard.route',kind=category)
        if not valid():return 'Cancelled.'
        from desktop import MacDesktop
        if direct_chat:
            from visual_entry import secure_input
            if secure_input():return 'Secure input. Enter credentials yourself.'
            self.chat.direct(s,frame.target_pid,a.kind)
        if isinstance(d,MacDesktop) and s.visual and a.kind in ('type','key'):
            from keyboard_sequence import editable
            from visual_entry import secure_input
            field=editable(d,frame.target_pid) if a.kind=='type' else None
            if a.kind=='type' and field is None:
                return 'Stopped. No verified editable field. No text sent.'
            def recheck():
                return (valid() and current()==frame and d.input_allowed(frame.target_pid) and
                        (field is None or (not secure_input() and editable(d,frame.target_pid)==field)))
            if not recheck():return 'Focus changed. Input stopped.'
            s.log('input.sending',kind=a.kind)
            if direct_chat and a.kind=='type' and chat_editor.codex(d,frame.target_pid):
                # Electron may ignore multi-character text events.
                from visual_entry import key_pair
                for char in a.text:
                    down,up=key_pair(d.q,char)
                    if not recheck():return 'Stopped. Check for partial typing before continuing.'
                    d.q.CGEventPostToPid(frame.target_pid,down)
                    d.q.CGEventPostToPid(frame.target_pid,up)
            else:
                d.execute(a,frame,cancel,guard=recheck)
        else:
            s.log('input.sending',kind=a.kind)
            d.execute(a,frame,cancel)
        s.log('input.sent',kind=a.kind)
        return 'Delivered '+a.kind+' to '+app+'. Check the updated display before claiming completion.'
