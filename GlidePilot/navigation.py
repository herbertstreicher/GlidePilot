"""Bounded, reversible navigation. No caption, URL or arbitrary key execution."""
from core import parse_action
from control_names import norm
import json

# Shared by the completed local voice request and the structured Live tool.
KEYS = {
    'page down': 'pagedown', 'page up': 'pageup',
    'go to the top': 'home', 'go to the bottom': 'end',
    'next tab': 'ctrl+tab', 'previous tab': 'ctrl+shift+tab',
    'go back': 'cmd+leftbracket', 'go forward': 'cmd+rightbracket',
}
BROWSERS = {'safari', 'googlechrome', 'firefox', 'microsoftedge', 'bravebrowser'}
if __import__('host').WINDOWS:
    KEYS.update({'go back':'option+left','go forward':'option+right'})
    BROWSERS.update({'chrome','msedge','brave'})
SCROLL = {'scroll down': -5, 'scroll up': 5}
SPEEDS = {'slow': .55, 'normal': .28, 'fast': .12}
COMMANDS = (*KEYS, *SCROLL)


def exact(text):
    # Do not strip question marks, negations, qualifiers or extra commands.
    phrase = ' '.join(text.lower().strip().rstrip('.!').split())
    phrase = phrase.removeprefix('please ')
    return phrase if phrase in COMMANDS else None


def plan(text):
    steps = text.split(',')
    if not 1 <= len(steps) <= 4 or any(step not in COMMANDS for step in steps):
        raise ValueError('Invalid navigation sequence')
    return steps


def proposal(step, app, x=500, y=500):
    if step not in COMMANDS:
        return None
    if (step.endswith(' tab') or step in ('go back', 'go forward')) and norm(app) not in BROWSERS:
        return None
    fields = (dict(kind='scroll', x=x, y=y, delta=SCROLL[step]) if step in SCROLL
              else dict(kind='key', key=KEYS[step]))
    return parse_action(json.dumps(dict(fields, reason='Requested navigation', risk='routine')))


def validate(args):
    if args['kind'] == 'navigate':
        if args['app'] != 'Frontmost' or any(args[k] for k in ('x','y','delta')):
            raise ValueError
        plan(args['text'])
    elif (args['app'] not in ('Screen','Detail') or args['text'] not in SPEEDS
          or not (0 <= args['x'] <= 1000 and 0 <= args['y'] <= 1000)
          or not 1 <= abs(args['delta']) <= 6):
        raise ValueError


def run(controls, args, cancel, deadline, valid):
    """Called inside the existing action lock. Never re-target between steps."""
    import visual_loop as visual
    from workspace_control import foreground_frame
    from display_map import pointer
    from mac_actions import validate as validate_action

    s = controls.s
    d = s.driver
    if not s.visual or not valid() or not d.input_allowed() or getattr(d,'target_only',False):
        return 'No action authorized.'
    frame = foreground_frame(d, s.did)
    if not frame or not frame.window_id or not d.input_allowed(frame.target_pid):
        return 'Focus changed. Choose a visible front window.'
    generation = s.generation
    def current():
        return (valid() and s.actions and s.generation == generation and d.input_allowed()
                and d.input_allowed(frame.target_pid) and foreground_frame(d,s.did) == frame)

    repeat = args['kind'] == 'scroll_run'
    if repeat:
        if not s.view or s.view.generation != generation:
            return 'No recent display frame. Observe the intended scroll area first.'
        scroll = dict(args, kind='scroll', text='')
        if args['app'] == 'Detail':
            if not s.view.crop:
                return 'No recent display frame. Magnify first.'
            scroll = s.view.mapped(scroll)
        steps = [scroll] * 12
    else:
        # Only front-window navigation can start from a fresh local observation.
        # Arbitrary model-provided coordinates still require an earlier tool image.
        x,y,w,h = s.did.normalized(frame.window_bounds)
        steps = []
        for step in plan(args['text']):
            action = proposal(step, frame.target_name, x+w//2, y+h//2)
            if not action:
                return 'Invalid navigation for this app. Inspect the current view.'
            steps.append(dict(kind=action.kind, app='Screen' if action.kind=='scroll' else 'Frontmost',
                              text=action.key or '', x=action.x or 0, y=action.y or 0, delta=action.delta or 0))
    # Preflight the entire batch before the first effect.
    for step in steps:
        validate_action(step)
    done = 0
    for step in steps:
        if not current():
            return f'Stopped. Window changed or cancelled after {done} steps.'
        if done or not s.view:
            view = visual.snapshot(s, step, generation, s.view)
            if not current():
                return f'Stopped. Target changed after {done} steps.'
            s.view = view
        view = s.view
        if view.generation != generation or view.keyboard != (frame.target_pid,(frame.window_id,frame.window_bounds)):
            return f'Stopped. Focus changed after {done} steps.'
        if step['kind'] == 'scroll':
            screen, pos = pointer(s.did,d.displays(),validate_action(step))
            hit = visual.hit(view.rows,pos,screen,d) if screen else None
            if not hit or hit[:2] != (frame.target_pid,frame.window_id):
                return f'Stopped. Scroll area covered after {done} steps.'
        if not current():
            return 'Cancelled.'
        result = controls.run(step, cancel, deadline)
        if not result.startswith('Delivered '):
            return f'Stopped. {done} steps delivered. {result} Check for partial effects.'
        done += 1
        if repeat and done < len(steps) and cancel.wait(SPEEDS[args['text']]):
            return 'Cancelled.'
    return f'Delivered {done} navigation steps. Verify the updated view.'
