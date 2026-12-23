"""One ordered model decision, local target checks, one visual result.

The model supplies every action. Never infer an action from captions or pixels.
A coordinate stays bound to the image the model actually received, even when
an earlier step changes the foreground window.
"""
import time
import host
import visual_loop as visual
from chat_route import KINDS as CHAT_KINDS
from display_map import pointer
from keyboard_sequence import keyboard_args, editable, ready_field
from window_index import rect
from desktop import contains
from mac_actions import RECORDING, PROPS, TASK_ENDS, matches, validate, key_name

LIMIT = 8
LOOK = ('observe', 'magnify')
FOCUS = ('open_app', 'focus_window')
KEYS = ('key', 'type')
# These actions can return their own evidence with one optional final view.
WITH_LOOK = ('activate_control','search_field','inspect_controls','navigate','scroll_run')
CLICK = ('click', 'double_click')
LAST = ('search_field','activate_control','inspect_controls','open_url','navigate',
        'scroll_run','move_window','close_window','minimize_window','reveal_app')


def correction(raw):
    """Describe a structural error without echoing the user's data."""
    steps=raw.get('actions') if isinstance(raw,dict) else None
    if isinstance(steps,list) and all(isinstance(a,dict) for a in steps):
        kinds=[a.get('kind') for a in steps]
        if len(kinds)>1 and kinds[0]=='observe':
            return 'Use observe alone before input, or act on a current view without a leading observe.'
        for i,kind in enumerate(kinds[:-1]):
            if kind in WITH_LOOK:
                return 'End after the control or navigation action. Only a final observe or magnify may follow.'
            if kind=='type':
                return 'After type use only one plain key tab or enter. Split other shortcuts into another call.'
        if any(k in TASK_ENDS for k in kinds if isinstance(k,str)):
            return 'Task status must be the only step.'
    return 'Check the tool schema and use empty text and zero for unused fields.'


def parse(raw):
    # Flat calls are kept for old recordings and the local simulation harness.
    if not isinstance(raw, dict) or 'actions' not in raw:
        validate(raw)
        return raw
    steps = raw['actions']
    if set(raw) != {'actions'} or not isinstance(steps, list) or not 1 <= len(steps) <= LIMIT:
        raise ValueError
    for step in steps:
        if (not isinstance(step, dict) or set(step) != set(PROPS)
                or step['kind'] not in PROPS['kind']['enum']):
            raise ValueError
        validate(step)
    if len(steps) == 1:
        return steps[0]
    # A paired overview and detail can share the post-action capture.
    # Strip the redundant look only after validating the complete array.
    overview = not host.WINDOWS and [s['kind'] for s in steps[-2:]] == ['observe','magnify']
    if overview:
        steps = steps[:-2] + steps[-1:]
        if len(steps) == 1:
            return dict(steps[0],overview=True)
    if [step['kind'] for step in steps]==['goal_check','observe']:
        return dict(steps[0],with_view=True)
    if [step['kind'] for step in steps]==['session_log','observe']:
        return dict(kind='log_view',log=steps[0],view=steps[1])
    # One round trip for validation and staging. Submission always requires
    # another decision after the model has received the draft image.
    kinds=[step['kind'] for step in steps]
    if kinds in (['chat_check','chat_draft'],['focus_window','chat_check','chat_draft']):
        check,draft=steps[-2:]
        if not check['text'].strip() or check['app']!=draft['app']:raise ValueError
        plan=dict(kind='chat_prepare',check=check,draft=draft)
        if len(steps)==3:
            # Focus invalidates every point from the earlier view.
            if steps[0]['app']!=check['app'] or check['x'] or check['y']:raise ValueError
            plan['focus']=steps[0]
        return plan
    # Validate the entire decision before sending even the first event.
    groups = []
    i = 0
    while i < len(steps):
        step = steps[i]
        kind = step['kind']
        if kind in ('visual_type','session_log','goal_check','recall_history','project_lookup','project_note',*CHAT_KINDS,*RECORDING) or kind in TASK_ENDS:
            raise ValueError
        if kind in LOOK + LAST and i != len(steps)-1:
            if (host.WINDOWS or kind not in WITH_LOOK or i!=len(steps)-2
                    or steps[-1]['kind'] not in LOOK):
                raise ValueError
        if kind == 'open_app' and i != 0:
            raise ValueError
        if kind in visual.POINTERS and step['app'] not in ('Screen','Detail'):
            raise ValueError
        if kind in KEYS:
            start = i
            while i < len(steps) and steps[i]['kind'] in KEYS:
                i += 1
            group = steps[start:i]
            targets = {s['app'] for s in group if s['app'] != 'Frontmost'}
            if len(targets) > 1:
                raise ValueError
            app = next(iter(targets), 'Frontmost')
            chords = []
            text = ''
            tail = None
            for k in group:
                if text:
                    if k['kind'] != 'key' or tail is not None:
                        raise ValueError
                    tail = key_name(k['text'])
                    if tail!='enter' and (host.WINDOWS or tail!='tab'):
                        raise ValueError
                elif k['kind'] == 'type':
                    text = k['text']
                else:
                    chords.append(k['text'])
            group_args=keyboard_args(dict(app=app,keys=chords,text=text,submit=tail=='enter'))
            if tail=='tab':
                # Internal only. Keep mac_keyboard's public submit flag Return-only.
                group_args['steps'].append(dict(group[-1],app='Frontmost',text='tab'))
                group_args['advance']=True
            groups.append((group_args,len(group)))
            continue
        groups.append((step,1))
        i += 1
    result = dict(kind='sequence', groups=groups, count=len(steps))
    if overview:
        result['overview'] = True
    return result


def target(source, view, step):
    """Resolve against original pixels. visual.mouse rechecks owner and patch at dispatch."""
    if not view or view.generation != source.generation:
        return None
    if step['app'] == 'Detail':
        if not view.crop:
            return None
        step = view.mapped(step)
    display, pos = pointer(source.did, source.driver.displays(), validate(step))
    if not display:
        return None
    hit = visual.hit(view.rows, pos, display, source.driver)
    if hit and hit[2] == 0:
        return (hit[0], (hit[1],hit[3])), pos


def clicked_field(s, pid, pos, valid, cancel):
    # An activation click may raise a window without moving its insertion point.
    # Never select and replace text in a different field in that same window.
    d = s.driver
    if getattr(d,'platform',None)=='windows':
        return d.clicked_field(pid,pos,valid,cancel)
    field = ready_field(s,pid,valid,cancel)
    if field is None:
        return None
    ax = d.ax
    error,hit = ax.AXUIElementCopyElementAtPosition(ax.AXUIElementCreateSystemWide(),*pos,None)
    if not error and hit == field:
        return field
    bounds = rect(ax,field)
    if bounds and contains(bounds,pos):
        return field
    return None
    return None


def anchor_for(controls, app):
    w = controls.windows.resolve(app,matches)
    if w:
        return w.pid, (w.wid,w.box)


def run(controls, args, cancel, deadline, valid):
    from live_desktop import outcome_for
    s = controls.s
    gen = s.generation
    view = s.view
    groups = args['groups']
    total = args['count']
    done = 0
    anchor = None
    position = None
    last = ''
    def active():
        return s.generation == gen and valid()
    def partial(reason):
        return (f'Stopped. {done}/{total} steps completed. Step {done+1}: {reason} '
                'Partial effects possible. Inspect the result before continuing.')
    if not s.visual or not s.driver.input_allowed() or getattr(s.driver,'target_only',False):
        return 'No action authorized.'
    # Reject missing coordinate evidence before a leading focus can change anything.
    for step,_ in groups:
        if step['kind'] in visual.POINTERS:
            if not view or view.generation != gen or (step['app']=='Detail' and not view.crop):
                return 'No recent display frame. Observe first, then group visible inputs.'
    for ix,(step,count) in enumerate(groups):
        if not active():
            return 'Cancelled.'
        kind = step['kind']
        start = time.monotonic()
        if kind in LOOK:
            # The normal post-action capture provides this observation.
            break
        if kind != 'keyboard':
            position = None
        if kind == 'focus_window':
            anchor = anchor_for(controls,step['app'])
            if not anchor:
                return partial('No unique target window.')
        elif kind in visual.POINTERS:
            clicked,position = target(s,view,step) or (None,None)
            if anchor and clicked != anchor:
                return partial('The next point is outside the selected window.')
            if ix+1 < len(groups) and groups[ix+1][0]['kind']=='keyboard':
                if not clicked or kind not in CLICK:
                    return partial('Cannot bind the following keys to this point.')
                anchor = clicked
            else:
                anchor = None
        elif kind == 'keyboard' and ix and not anchor:
            return partial('No verified keyboard destination.')
        if not active():
            return 'Cancelled.'
        guard = active
        if kind == 'keyboard' and position and any(k['kind']=='type' for k in step['steps']):
            if visual.focus(s.driver)!=anchor:
                return partial('Window focus changed after click.')
            field = clicked_field(s,anchor[0],position,
                                  lambda:active() and visual.focus(s.driver)==anchor,cancel)
            if field is None:
                return partial('Click did not focus a verified editable field at this point.')
            def guard():
                return active() and editable(s.driver,anchor[0]) == field
        try:
            result = controls.run_step(step,cancel,deadline,guard,keyboard_anchor=anchor)
        except Exception as exc:
            s.log('action.exception',exc=exc)
            return partial('Input uncertain.')
        outcome,reason = outcome_for(result)
        s.log('sequence.step',kind=kind,step=done+1,count=count,result=outcome,
              reason=reason,duration_ms=int((time.monotonic()-start)*1000),generation=gen)
        if outcome == 'blocked':
            return partial(result)
        done += count
        last = result
        if not active():
            return 'Cancelled.'
        if kind == 'open_app' and ix+1 < len(groups):
            if outcome != 'app_active':
                return partial('App has no verified front window.')
            anchor = anchor_for(controls,step['app'])
            if not anchor:
                return partial('New window is missing or ambiguous.')
        if kind in FOCUS and anchor and visual.focus(s.driver) != anchor:
            return partial('Window focus changed.')
        if (kind in CLICK and ix+1 < len(groups) and
                (host.WINDOWS or groups[ix+1][0]['kind'] not in LOOK)):
            # Give the app a chance to apply the click and expose its focused field.
            if cancel.wait(.065) or not active():
                return 'Cancelled.'
        if kind == 'keyboard':
            anchor = None
    if len(groups)==2 and groups[0][0]['kind'] in WITH_LOOK and groups[-1][0]['kind'] in LOOK:
        return last
    return f'Delivered {done} steps in order. {last} Verify the final state.'
