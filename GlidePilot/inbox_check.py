"""Exercise the production window, control and keyboard paths only in a local Test Pad."""
import json,subprocess,tempfile,time,threading,traceback
from pathlib import Path
from desktop import MacDesktop
from desktop_check import tick
from display_map import DesktopMap
from live_desktop import DesktopSource

def run():
    out=Path(tempfile.mkdtemp(prefix='gp-inbox-report-'))/'results.txt'
    def log(line):
        with out.open('a') as f: print(line,file=f)
    try:
        d=MacDesktop()
        d.target_only=True
        if not d.input_allowed():raise RuntimeError('Full control not enabled.')
        helper=Path(__file__).resolve().parents[2]/'Helpers'/'GlidePilot Test Pad.app'
        with tempfile.TemporaryDirectory(prefix='gp-check-inbox-') as tmp:
            subprocess.run(['/usr/bin/open','-n',str(helper),'--args',tmp],check=True)
            status=Path(tmp)/'status.json'
            def state():
                return json.loads(status.read_text()) if status.exists() else {}
            def wait_for(value,seconds=4):
                end=time.monotonic()+seconds
                while time.monotonic()<end:
                    tick()
                    if state().get('state')==value:return
                raise RuntimeError('Expected test state '+value)
            wait_for('ready',9)
            info=state()
            pid,wid=info['pid'],info['window']
            app=d.running.runningApplicationWithProcessIdentifier_(pid)
            if (not app or str(app.bundleIdentifier())!='local.glidepilot.verificationpad' or
                Path(str(app.bundleURL().path())).resolve()!=helper.resolve()):raise ValueError('Unknown helper')
            for _ in range(5):tick()
            s=DesktopSource(d,DesktopMap(d.displays()),None,True,lambda *a:None,threading.Event())
            s.log=lambda event,**kw:log(event+' '+str(kw))
            index=s.controls.windows
            ref=next(w.ref for w in index.scan().values() if (w.pid,w.wid)==(pid,wid))
            def step(kind,text=''):
                w=index.scan().get(ref)
                if not w or (w.pid,w.wid)!=(pid,wid):raise RuntimeError('Fixture changed')
                args=dict(kind=kind,app='Frontmost' if kind=='observe' else ref,text=text,x=0,y=0,delta=0,risk='confirm' if text=='Archive' else 'routine',reason='Operate the offline sample inbox')
                result=s.controls.run(args,threading.Event(),time.monotonic()+9)
                log(kind+' '+(result.split(' Visible controls')[0][:150] if kind!='observe' else 'Current window inventory refreshed'))
                if not result.startswith(('Observed','Delivered','Verified')):raise RuntimeError('Step failed at '+kind)
                for _ in range(2):tick()
                return result
            step('focus_window')
            def inspect(label):
                for _ in range(4):
                    if '"'+label+'"' in step('inspect_controls',label):return
                    tick()
                raise RuntimeError('Expected control missing: '+label)
            # Warm up WebKit accessibility. Now replay the seven Live decisions on the fixture.
            inspect('Search mail')
            step('observe')
            step('search_field','in:inbox category:promotions older_than:90d')
            wait_for('results 2')
            log('PASS verified search field and filtered to two old promotions')
            step('observe')
            if 'Select all results' not in step('inspect_controls'):raise RuntimeError('Results unavailable')
            step('activate_control','Select all results')
            wait_for('selected 2')
            log('PASS selected only filtered results')
            step('activate_control','Archive')
            step('observe')
            end=time.monotonic()+4
            while time.monotonic()<end:
                tick()
                title=state()['state']
                if title.startswith('{'):break
            if json.loads(title)!=dict(archived=['Sale','Travel offer'],remaining=['New promotion','Family news']):
                raise RuntimeError('Incorrect sample archive')
            log('PASS archived only the old promotions. Both other sample messages remained.')
    except Exception:
        log(traceback.format_exc())
    finally:log('Finished')
