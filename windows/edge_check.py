"""Exercise the Live tool transport on a disposable, local Edge form. No account or mail."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

if os.getenv('RUNNER_ENVIRONMENT')!='github-hosted' or os.getenv('GITHUB_ACTIONS')!='true':
    raise SystemExit('Requires a disposable hosted runner.')
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root if (root/'app.py').exists() else root.parent/'GlidePilot'))
from winpilot.native import initialize,WindowsDesktop,gui,focus_window
initialize()
from winpilot import access,targets
from live_desktop import DesktopSource
from display_map import DesktopMap

HTML="""<!doctype html><title>Offline draft fixture</title>
<meta charset=utf-8>
<style>body{font:20px sans-serif;margin:30px}input,button,[contenteditable]{font:inherit;padding:9px;display:block;margin:10px;width:370px;border:1px solid}
[hidden]{display:none} [contenteditable]{height:70px}</style>
<button id="create" style="height:50px;overflow:hidden;white-space:nowrap"  onclick="panel.hidden=false;toField.focus()">New draft</button>
<div id="panel" hidden>
<input aria-label="Recipient" id="toField" oninput="names.hidden=this.value!=='River'">
<div id="names" hidden role="listbox" aria-label="Suggestions">
<div role=option onclick="choose(this)">River North</div>
<div role=option onclick="choose(this)">River South</div></div>
<input aria-label="Subject" id="subject">
<div role=textbox aria-label="Message body" contenteditable="true" id="message"></div>
<input type=password aria-label="Excluded secret">
</div>
<script>
function choose(item){toField.value=item.textContent;names.hidden=true;subject.focus()}
for(let i=0;i<150;i++){
 const a=document.createElement('button');a.textContent='Archive item '+i;document.body.append(a);
}
document.addEventListener('input',()=>{
 if(toField.value==='River South' && subject.value==='Flight plan' && message.innerText==='Hello River')
  {document.title='Draft verified'; create.textContent='Draft verified';}
 else create.textContent=JSON.stringify([toField.value,subject.value,message.innerText]);
});
</script>"""


def step(kind,text=''):
    return dict(kind=kind,app='Screen' if kind=='click' else 'Frontmost',text=text,x=0,y=0,delta=0)


async def check(hwnd):
    driver=WindowsDesktop()
    layout=DesktopMap(driver.displays())
    source=DesktopSource(driver,layout,None,True,lambda *_:None,threading.Event())
    def record(event,**data):
        if event in ('controls.scan','windows.error'):print(event,data)
        if event=='windows.error':
            import traceback
            for frame in sys._current_frames().values():
                stack=traceback.extract_stack(frame)
                if any('targets.py' in str(entry) for entry in stack):
                    print('Scan stack',[(Path(f.filename).name,f.name,f.lineno) for f in stack[-13:]],flush=True)
    source.record=record
    print('Starting preflight',flush=True)
    await asyncio.to_thread(source.prepare_desktop)
    print('Preflight loaded',flush=True)
    assert focus_window(hwnd)
    await asyncio.sleep(.45)
    assert gui.GetForegroundWindow()==hwnd
    class Channel:
        deadline=time.monotonic()+32
        def send(self,event):
            if event['type']=='response.item.create':
                content=event['item']['output']
                self.last=json.loads(content[0]['text'] if isinstance(content,list) else content)
    channel=Channel()
    async def issue(*steps):
        seq=len(source.calls)+1
        source.calls.add(seq)
        item={'name':'mac_control','arguments':json.dumps(dict(actions=steps)),'call_id':str(seq)}
        before=source.view
        await source.issue(channel,item,0,seq,source.cancel)
        if channel.last['status']=='blocked' and before:
            from winpilot.native import at
            from visual_loop import hit
            from display_map import pointer
            for t in before.targets:
                if t.ref!=steps[0]['text']:continue
                display,point=pointer(layout,driver.displays(),t)
                print('Bound target',t,'point',point,'HWND',at(point),'front',gui.GetForegroundWindow())
                print('Before',hit(before.rows,point,display,driver),'after',hit(source.view.rows,point,display,driver))
                print('New targets',[q for q in source.view.targets if q.label==t.label])
                print('At point',access.context(t.owner,point),'runtime',targets.match_at(point,t.role,t.label,t.bounds))
                print('Keyboard',before.keyboard,source.view.keyboard)
        print(seq,channel.last['result'][:100],len(source.view.targets),'visible targets',flush=True)
        assert channel.last['status'] in ('observed','delivered'),channel.last['result'][:280]
        assert 'Excluded secret' not in channel.last['image']
    def click(label):
        items=source.view.targets
        found=[t for t in items if t.label==label]
        assert len(found)==1,[(t.label,t.role) for t in items]
        assert found[0].ref in channel.last['image']
        return step('click',found[0].ref)
    print('Observing',flush=True)
    await issue(step('observe'))
    if not any(t.label=='New draft' for t in source.view.targets):
        print('First scan',channel.last['image'][:500])
        print('UIA rows',list(targets.cached_controls(hwnd))[:15])
    create=click('New draft')
    await issue(create)
    try:targets.resolve({'actions':[create]},source.view)
    except ValueError:pass
    else:raise AssertionError('An expired control ID was accepted')
    await issue(click('Recipient'),step('type','River'))
    await issue(click('River South'))
    await issue(click('Subject'),step('type','Flight plan'),click('Message body'),step('type','Hello River'))
    await asyncio.sleep(.15)
    print('Fixture result',gui.GetWindowText(hwnd),[(r[0],r[1]) for r in targets.cached_controls(hwnd)][:22])
    assert any(r[1]=='Draft verified' for r in targets.cached_controls(hwnd))
    print('Verified Edge draft, contact suggestions, subject and rich text through Live tool inputs.')


edge=next(p for folder in ('ProgramFiles(x86)','ProgramFiles') if
          (p:=Path(os.environ[folder])/'Microsoft/Edge/Application/msedge.exe').exists())
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    root=Path(folder)
    page=root/'draft.html'
    page.write_text(HTML,encoding='utf-8')
    browser=subprocess.Popen([edge,'--user-data-dir='+str(root/'profile'),'--no-first-run',
                              '--no-default-browser-check','--new-window',page.as_uri(),'--window-size=850,700'])
    try:
        for _ in range(100):
            windows=[h for _,h,_,_ in WindowsDesktop().window_stack() if 'Offline draft fixture' in gui.GetWindowText(h)]
            if windows:break
            time.sleep(.15)
        assert windows,'Edge fixture did not start'
        asyncio.run(check(windows[0]))
    finally:
        browser.terminate()
