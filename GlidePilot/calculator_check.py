"""Opt-in local integration check. Only the installed macOS Calculator is targeted."""
import asyncio, json, tempfile, threading, time
from pathlib import Path
from types import SimpleNamespace
from calculator_input import is_calculator,visible_result
from mac_actions import snapshot
from desktop import MacDesktop,display_for_rect
from live_desktop import DesktopSource

def run():
    path=Path(tempfile.mkdtemp(prefix='gp-calc-'))/'results.txt'
    def log(msg):
        with path.open('a') as f: print(msg,file=f)
    def report(k,v):
        if k=='review': raise AssertionError()
        if k in ('action','blocked'): log(k+' '+v)
        if k=='blocked': raise AssertionError('Unexpected rejection')
    async def test():
        d=MacDesktop()
        stop=threading.Event()
        s=DesktopSource(d,None,None,True,report,stop)
        c=SimpleNamespace(work=set(),deadline=time.monotonic()+15,send=lambda x:None)
        seq=0
        async def step(kind,text):
            nonlocal seq
            seq+=1
            args=dict(kind=kind,text=text,app='Calculator',risk='routine',reason='Compute the requested result',x=0,y=0,delta=0)
            item=dict(type='function_call',name='mac_control',call_id=str(seq),arguments=json.dumps(args))
            s.backend(c,dict(type='response.output_item.done',item=item))
            await asyncio.gather(*list(c.work))
        await step('open_app','')
        await asyncio.sleep(.5)
        pid,name=d.foreground()
        if name!='Calculator' or not is_calculator(d,pid): raise RuntimeError()
        win,box=d.front_window(pid)
        s.did=display_for_rect(d.displays(),box)[0]
        frame=snapshot(d,s.did,'Calculator')
        for keys,answer in [('72*49','3528'),('64*24','1536')]:
            if snapshot(d,s.did,'Calculator')!=frame:raise RuntimeError('Window changed')
            await step('key','escape')
            await step('type',keys)
            await step('key','enter')
            await asyncio.sleep(.45)
            if not frame or not visible_result(d,frame,answer):raise RuntimeError('Answer not visible')
            log('PASS visible result '+answer)
        s.close()
    try: asyncio.run(test())
    except Exception as exc: log('Stopped '+type(exc).__name__)
    log('Finished')
