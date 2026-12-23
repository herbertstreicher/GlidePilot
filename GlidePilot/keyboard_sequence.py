"""One model-selected, non-branching keyboard sequence in a single front window."""
from window_index import attribute
from workspace_control import foreground_frame, system_key
from accessible_controls import FIELDS, expose_controls
import visual_loop

KEYBOARD_TOOL = {
    'type': 'function', 'name': 'mac_keyboard', 'strict': True,
    'description': ('Send known keystrokes together in one front window, then see the result. '
                    'Example: keys ["cmd+f","cmd+a"], text "blue", submit true. '
                    'Use separate calls if the next step depends on the result.'),
    'parameters': {
        'type': 'object', 'additionalProperties': False,
        'properties': {
            'app': {'type':'string','description':'Unique active app name or @window ref. Frontmost requires a previous tool view.'},
            'keys': {'type':'array','items':{'type':'string'},
                     'description':'0–6 ordered key chords before the text, e.g. ["down","down","right"]. No window switches.'},
            'text': {'type':'string','description':'Optional literal text for a focused editable field. Empty for keys only.'},
            'submit': {'type':'boolean','description':'Press Return only after verifying the field equals text. False for keys only.'},
        }, 'required':['app','keys','text','submit'],
    },
}


def keyboard_args(raw):
    from mac_actions import validate
    if not isinstance(raw,dict) or set(raw)!=set(KEYBOARD_TOOL['parameters']['required']):
        raise ValueError
    app,keys,text,submit=(raw[k] for k in ('app','keys','text','submit'))
    if (not isinstance(keys,list) or len(keys)>6 or type(submit) is not bool or
            not isinstance(text,str) or (not text and (not keys or submit))):
        raise ValueError
    steps=[]
    for kind,value in [('key',k) for k in keys]+([('type',text)] if text else []):
        step=dict(kind=kind,app=app,text=value,x=0,y=0,delta=0)
        action=validate(step)
        if system_key(action) or action.key in ('cmd+tab','cmd+shift+tab'):
            raise ValueError
        steps.append(dict(step,app='Frontmost'))
    if submit:
        steps.append(dict(kind='key',app='Frontmost',text='enter',x=0,y=0,delta=0))
    return dict(kind='keyboard',app=app,steps=steps,submit=submit)


def editable(d,pid):
    if getattr(d,'platform',None)=='windows':
        return d.editable(pid)
    ax=d.ax
    field=attribute(ax,ax.AXUIElementCreateApplication(pid),'AXFocusedUIElement')
    if (field is None or ax.AXUIElementGetPid(field,None)!=(0,pid) or
            attribute(ax,field,'AXRole') not in FIELDS or
            'secure' in str(attribute(ax,field,'AXSubrole') or '').lower() or
            attribute(ax,field,'AXHidden') or attribute(ax,field,'AXEnabled')==False):
        return None
    return field


def ready_field(s,pid,valid,cancel):
    field=editable(s.driver,pid)
    if getattr(s.driver,'platform',None)=='windows':
        for _ in range(5):
            if field is not None or not valid() or cancel.wait(.03):break
            field=editable(s.driver,pid)
        return field
    if field is None and expose_controls(s,pid,valid,cancel):
        for attempt in range(6):
            if not valid():return None
            field=editable(s.driver,pid)
            if field is not None or attempt==5 or cancel.wait(.025):break
    return field


def field_value(d,field):
    if getattr(d,'platform',None)=='windows':return d.field_value(field)
    return attribute(d.ax,field,'AXValue')


def run(controls,args,cancel,deadline,valid,*,bound_window=None):
    from mac_actions import matches
    s=controls.s
    d=s.driver
    generation=s.generation
    if not s.visual or not valid() or not d.input_allowed() or getattr(d,'target_only',False):
        return 'No action authorized.'
    frame=foreground_frame(d,s.did)
    if not frame or not frame.window_id:
        return 'Focus changed. A front window is required.'
    anchor=(frame.target_pid,(frame.window_id,frame.window_bounds))
    named=args['app']!='Frontmost'
    if named:
        w=controls.windows.resolve(args['app'],matches)
        if not w or (w.pid,(w.wid,w.box))!=anchor:
            return 'Focus changed. Use the visible front window reference.'
    def current():
        return (valid() and generation==s.generation and d.input_allowed() and
                d.input_allowed(frame.target_pid) and foreground_frame(d,s.did)==frame)
    if bound_window is not None and bound_window!=anchor:
        return 'Focus changed. No keys sent.'
    if bound_window is None and s.view is None and named and current():
        # Only bind a named, unique, foreground target. Never use streamed
        # video or an earlier delegation as the basis for a pointer event.
        view=visual_loop.snapshot(s,args,generation)
        if not current() or view.keyboard!=anchor:return 'Focus changed. No keys sent.'
        s.view=view
    if bound_window is None and (not s.view or s.view.generation!=generation or s.view.keyboard!=anchor):
        return 'No recent display frame. Inspect the front window first.'
    # Calculator has no editable field. Use its PID-bound keypad only for
    # the exact clear, arithmetic, evaluate operation the model requested.
    steps=args['steps']
    if (getattr(d,'platform',None)!='windows' and args['submit'] and
            [a['kind'] for a in steps]==['key','type','key'] and
            steps[0]['text']=='escape' and steps[2]['text']=='enter'):
        from calculator_input import calculate,is_calculator
        from direct_actions import expression
        value=steps[1]['text']
        if value and expression(value)==value and is_calculator(d,frame.target_pid):
            if not current():return 'Focus changed. No keys sent.'
            try:
                calculate(d,frame,value,current)
            except Exception as exc:
                s.log('action.exception',exc=exc)
                return 'Stopped. Calculator input uncertain. Inspect the display before continuing.'
            s.log('keyboard.sequence',count=len(steps))
            return 'Delivered Calculator keypad sequence. Verify the displayed result.'
    field=None
    for i,step in enumerate(args['steps']):
        def interrupted(reason):
            return f'Stopped. {i} keyboard steps delivered. {reason} Check the result before continuing.'
        if not current():return interrupted('Window changed or cancelled.')
        typing=step['kind']=='type'
        advancing=args.get('advance',False)
        submitting=(args['submit'] or advancing) and i==len(args['steps'])-1
        final_key='Tab' if advancing else 'Return'
        if typing:
            field=ready_field(s,frame.target_pid,current,cancel)
            if field is None:return interrupted('No verified editable field. No text sent.')
            # Only the local MCP adapter can add this precondition. Check
            # before the first chunk, then keep checking the field identity.
            if 'expected' in args and field_value(d,field)!=args['expected']:
                return interrupted('Field contents changed. No text sent.')
        if submitting:
            expected=args['steps'][i-1]['text']
            # Some AX providers publish the edited value a few frames late.
            for attempt in range(6):
                if not current() or editable(d,frame.target_pid)!=field:
                    return interrupted(f'Field changed. {final_key} withheld.')
                if field_value(d,field)==expected:break
                if attempt==5 or cancel.wait(.025):
                    return interrupted(f'Text unverified. {final_key} withheld.')
        def guard():
            return (current() and (not (typing or submitting) or editable(d,frame.target_pid)==field)
                    and (not submitting or field_value(d,field)==expected))
        try:
            result=controls.run_step(step,cancel,deadline,guard,keyboard_anchor=bound_window)
        except Exception as exc:
            s.log('action.exception',exc=exc)
            return interrupted('Last step uncertain.')
        if not result.startswith('Delivered '):return interrupted(result)
    s.log('keyboard.sequence',count=len(args['steps']))
    return f"Delivered {len(args['steps'])} keyboard steps. Verify the updated view."
