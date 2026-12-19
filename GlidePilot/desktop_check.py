"""Opt-in desktop test. Only the bundled, dedicated form can receive events."""
import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from Foundation import NSRunLoop, NSDate
from PIL import Image

from core import action_position, build_prompt, parse_action
from desktop import Frame, MacDesktop, encoded, diff
from providers import CHATGPT_ROUTE, ProviderConfig, generate

TEXT = "GlidePilot live test 742"
GOAL = (f'Open the editor. Click the note field to focus it, then type exactly "{TEXT}" without quotes. '
        'Click Preview note. Once the correct text is visible on the preview page, return done with the exact text. '
        'Use only click, type and done. No other apps.')
STATES = [('start', False, ''), ('editor', False, ''), ('editor', True, ''),
          ('editor', True, TEXT), ('preview', False, TEXT)]
TARGETS = [(52,289,342,365), (52,233,728,303), None, (460,338,728,410), None]


def validate(action, step, bounds):
    expect = ['click','click','type','click','done'][step]
    if action.kind != expect or action.risk != 'routine':
        raise ValueError("Unexpected proposal. No input sent.")
    if expect in ('type','done') and action.text != TEXT:
        raise ValueError("Text mismatch.")
    if expect == 'click':
        x,y = action_position(action,(0,0,*bounds[2:]))
        l,t,r,b = TARGETS[step]
        if not (l+3 < x < r-3 and t+3 < y < b-3):
            raise ValueError("Click missed the test control.")


def tick():
    NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.08))


def run():
    with tempfile.TemporaryDirectory(prefix='gp-check-') as temp:
        folder = Path(temp)
        log_dir = Path(tempfile.mkdtemp(prefix='gp-report-'))
        def log(message):
            print(message,flush=True)
            with (log_dir/'results.txt').open('a') as f:
                print(message,file=f)
        try:
            run_test(folder, log)
        except Exception as exc:
            log('Stopped. '+str(exc))


def run_test(folder,log):
    helper=Path(__file__).resolve().parents[2]/'Helpers'/'GlidePilot Test Pad.app'
    log("Starting GlidePilot desktop check")
    subprocess.run(['/usr/bin/open','-n',str(helper),'--args',str(folder)],check=True)
    d=MacDesktop()
    d.target_only=True
    status=folder/'status.json'
    start=time.monotonic()
    while not status.is_file():
        if time.monotonic()-start > 25:
            raise RuntimeError('Test pad did not start.')
        tick()
    initial=json.loads(status.read_text())
    pid=initial['pid']
    def check_target():
        running=d.running.runningApplicationWithProcessIdentifier_(pid)
        if not running or Path(str(running.bundleURL().path())).resolve()!=helper.resolve():
            raise RuntimeError("Test pad process changed.")
        if running.bundleIdentifier()!='local.glidepilot.verificationpad':
            raise RuntimeError('Unexpected application.')
    check_target()
    if not d.input_allowed(pid):
        log("Waiting for macOS permission to control GlidePilot Test Pad only.")
        d.input_allowed(pid,True)
        deadline=time.monotonic()+600
        while not d.input_allowed(pid):
            tick()
            check_target()
            if time.monotonic()>deadline:
                raise TimeoutError("Control permission missing.")
    log("macOS reports control permission for the test pad.")
    d.activate(pid)
    for _ in range(10): tick()
    stop=threading.Event()
    history=[]
    def read(step):
        deadline=time.monotonic()+4
        while True:
            tick()
            check_target()
            if d.foreground()[0]!=pid or d.escape_down():
                raise RuntimeError('Focus changed or Escape pressed.')
            record=json.loads(status.read_text())
            if record['window']!=initial['window'] or record['pid']!=pid:
                raise RuntimeError('Test window changed.')
            state=record['page'],record['focus'],record['value']
            if state==STATES[step]:
                break
            if time.monotonic() > deadline:
                raise RuntimeError(f'Step {step} was not received as expected. Page {state[0]}, focus {state[1]}, length {len(state[2])}.')
        f=folder/Path(record['view']).name
        with Image.open(f) as pic:
            rgba=pic.convert('RGBA')
            white=Image.new('RGB',rgba.size,(244,248,252))
            white.paste(rgba,(0,0),rgba)
            jpg,size=encoded(white,1560)
        return Frame(jpg,size,tuple(record['bounds']),pid,"GlidePilot Test Pad")
    for step in range(5):
        frame=read(step)
        log(f'Confirmed state {step+1} of 5. Requesting ChatGPT decision.')
        prompt=build_prompt(GOAL,history,frame.size)
        started=time.monotonic()
        action=parse_action(generate(ProviderConfig(CHATGPT_ROUTE),prompt,frame.jpeg,stop))
        validate(action,step,frame.bounds)
        elapsed=time.monotonic()-started
        log(f"ChatGPT returned {action.kind} in {elapsed:.1f}s"+(f" at {action.x}, {action.y}" if action.x is not None else ""))
        fresh=read(step)
        if not diff(frame,fresh,action):
            raise RuntimeError('The test pad changed before input.')
        if step==4:
            record=json.loads(status.read_text())
            log(f"Test pad reported {record['events'].count('Text changed')} text updates and {record['keystrokes']} key-down events.")
            log('Passed. Native driver and ChatGPT verified '+TEXT)
            return
        log('Sending '+action.kind+' to the test pad only.')
        role=d.execute(action,fresh,stop)
        log("Native action issued via "+(role if role else "Quartz keyboard events"))
        history.append("Executed: "+action.history())
