"""Installed check with an isolated, disposable pair of windows. No media or API."""
import json,subprocess,tempfile,time,threading,traceback
from pathlib import Path
from desktop import MacDesktop
from desktop_check import tick
from live_desktop import DesktopSource

def run():
    out=Path(tempfile.mkdtemp(prefix='gp-window-report-'))/'results.txt'
    def log(line):
        with out.open('a') as f: print(line,file=f)
    try:
        d=MacDesktop()
        if not d.input_allowed(): raise RuntimeError('Full control is unavailable.')
        helper=Path(__file__).resolve().parents[2]/'Helpers'/'GlidePilot Test Pad.app'
        with tempfile.TemporaryDirectory(prefix='gp-check-windows-') as tmp:
            subprocess.run(['/usr/bin/open','-n',str(helper),'--args',tmp],check=True)
            status=Path(tmp)/'status.json'
            until=time.monotonic()+10
            while not status.exists() and time.monotonic()<until: tick()
            info=json.loads(status.read_text())
            pid=info['pid']
            app=d.running.runningApplicationWithProcessIdentifier_(pid)
            if (not app or str(app.bundleIdentifier())!='local.glidepilot.verificationpad'
                or Path(str(app.bundleURL().path())).resolve()!=helper.resolve()): raise ValueError('Unknown helper')
            original=d.windows
            d.windows=lambda:[win for win in original() if win['kCGWindowOwnerPID']==pid and win['kCGWindowNumber'] in info['windows']]
            did=next(id for id,_,box in d.displays() if box[:2]==(0,0))
            s=DesktopSource(d,did,None,True,lambda *a:None,threading.Event())
            index=s.controls.windows
            stable=0
            previous={}
            for i in range(35):
                tick()
                rows=index.scan()
                stable=stable+1 if len(rows)==2 and rows==previous else 0
                if stable>=4: break
                previous=rows
            s.log=lambda event,**kw:log(event+' '+str(kw))
            if len(rows)!=2: raise RuntimeError('Missing fixture windows.')
            log('PASS matched both test windows. PID and app path verified.')
            args=dict(kind='close_window',app=','.join(rows),x=0,y=0,text='',delta=0,risk='routine',reason='Close both windows')
            result=s.controls.run(args,threading.Event(),time.monotonic()+10)
            log(result)
            if not result.startswith('Verified') or index.scan(): raise RuntimeError('Change not verified.')
            log('PASS verified both closed.')
    except Exception:
        log(traceback.format_exc())
    finally: log('Finished')
