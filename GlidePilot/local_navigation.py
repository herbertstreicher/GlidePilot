"""A separate, explicitly started session. Never send local speech to Live."""
import asyncio
import hashlib
import math
from pathlib import Path
import threading
import time

import numpy as np

import navigation
import visual_loop
from intent import boundary
from live_api import LiveError
from live_desktop import outcome_for, status_text
from speech import Decoder, MODEL

INSTALLED = Path('/Applications/GlidePilot/GlidePilot.app/Contents/Resources/pilot/speech_model')
APPS = {'safari':'Safari', 'finder':'Finder', 'mail':'Mail', 'notes':'Notes',
        'outlook':'Microsoft Outlook', 'chrome':'Google Chrome', 'text edit':'TextEdit',
        'calendar':'Calendar', 'preview':'Preview', 'messages':'Messages'}


if __import__('host').WINDOWS:
    APPS = {'notepad':'Notepad','file explorer':'File Explorer','edge':'Microsoft Edge',
            'chrome':'Google Chrome','outlook':'Outlook','calculator':'Calculator',
            'settings':'Settings','paint':'Paint','word':'Word','firefox':'Firefox'}

def load_decoder():
    # Source checkouts omit weights. Only use installed data matching the
    # checkout manifest. No downloads, imports from bundles or second mic.
    if all((MODEL/name).is_file() for name in
           ('encoder.int8.onnx','decoder.int8.onnx','joiner.int8.onnx','silero_vad.onnx')):
        return Decoder()
    manifest=MODEL.parents[1]/'speech-model.sha256'
    if manifest.is_file() and (INSTALLED/'tokens.txt').is_file() and (
            INSTALLED/'tokens.txt').read_bytes()==(MODEL/'tokens.txt').read_bytes():
        hashes=dict((Path(name).name,digest) for digest,name in
                    (line.split() for line in manifest.read_text().splitlines()))
        if set(hashes)=={'encoder.int8.onnx','decoder.int8.onnx','joiner.int8.onnx','silero_vad.onnx'}:
            for name,digest in hashes.items():
                if not (INSTALLED/name).is_file():break
                with (INSTALLED/name).open('rb') as stream:
                    if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:break
            else:
                return Decoder(INSTALLED)
    raise LiveError('Install the optional English speech weights for local navigation.')


def command(text):
    """Only completed, standalone phrases. Never infer a target from a fragment."""
    if boundary(text):
        return None
    step=navigation.exact(text)
    args=dict(kind='navigate',app='Frontmost',text=step,x=0,y=0,delta=0)
    if step:
        return args
    for prefix in ('open ', 'switch to '):
        if text.startswith(prefix) and text[len(prefix):] in APPS:
            return dict(args,kind='open_app',app=APPS[text[len(prefix):]],text='')
    for direction,delta in [('down',-4),('up',4)]:
        if text=='keep scrolling '+direction or (direction=='down' and text=='keep scrolling'):
            return dict(args,kind='scroll_run',app='Screen',text='normal',delta=delta)
    return None


class LocalNavigation:
    def __init__(self,source,limit):
        self.s=source
        self.limit=limit
        self.deadline=0
        self.task=None
        self.anchor=None
        self.scrolling=None
        self.previous=None

    def interrupt(self):
        self.s.cancel.set()
        self.previous=self.scrolling
        self.scrolling=None
        self.anchor=None

    async def execute(self,args,anchor,token):
        s=self.s
        def current():
            return (s.actions and not s.closed and not s.stop.is_set() and not token.is_set()
                    and time.monotonic()<self.deadline)
        async with s.action_lock:
            if not current():return
            try:
                result=await asyncio.to_thread(self.deliver,args,anchor,token)
                if not current():return
                outcome,reason=outcome_for(result)
                s.log('action.result',kind=args['kind'],result=outcome,reason=reason)
                s.report('blocked' if outcome=='blocked' else 'action',status_text(outcome,reason,result)
                         if outcome!='delivered' else 'Navigation input delivered. Check the result.')
            except Exception as exc:
                s.log('action.exception',exc=exc)
                if current():s.report('blocked','Cannot verify navigation. Check the window.')
            finally:
                if s.cancel is token:self.scrolling=None

    def deliver(self,args,anchor,token):
        s=self.s
        d=s.driver
        if not s.actions or not d.input_allowed() or getattr(d,'target_only',False):
            return 'No action authorized.'
        if args['kind']!='open_app':
            if not anchor or not anchor[1] or not d.input_allowed(anchor[0]):
                return 'Focus changed. Bring a window forward.'
            view=visual_loop.snapshot(s,args,s.generation)
            if token.is_set() or view.keyboard!=anchor or visual_loop.focus(d)!=anchor:
                return 'Focus changed. Request navigation again.'
            s.view=view
            if args['kind']=='scroll_run':
                x,y,w,h=s.did.normalized(anchor[1][1])
                args=dict(args,x=x+w//2,y=y+h//2)
        if token.is_set() or s.stop.is_set() or time.monotonic()>=self.deadline:
            return 'Cancelled.'
        return s.controls.run(args,token,self.deadline)

    def receive(self,event):
        s=self.s
        kind,value=event
        if kind!='final':
            self.interrupt()
            if kind=='partial' and value:
                try:self.anchor=visual_loop.focus(s.driver)
                except RuntimeError:pass
            else:
                self.previous=None
            return
        anchor,self.anchor=self.anchor,None
        previous,self.previous=self.previous,None
        self.interrupt()
        s.report('input',value)
        halt=boundary(value)
        if halt in ('stop','mute'):
            if halt=='mute':s.stop.set()
            s.report('action','Stopped')
            return
        args=command(value)
        if previous and value in ('faster','slower') and previous[1]==anchor:
            args=dict(previous[0],text='fast' if value=='faster' else 'slow')
        if not args:
            s.report('blocked','Use a navigation command. For other requests, end this session and start sharing.')
            return
        if not s.actions or s.closed or s.stop.is_set() or time.monotonic()>=self.deadline:return
        if self.task and not self.task.done():
            s.report('blocked','Previous action stopping. Repeat the command.')
            return
        s.cancel=threading.Event()
        s.generation+=1
        s.delegated_at=time.monotonic()
        s.first_input=False
        s.log('action.plan',kind=args['kind'],generation=s.generation)
        if args['kind']=='scroll_run':
            self.scrolling=(args,anchor)
            s.report('progress','Scrolling · Speak to interrupt')
        self.task=asyncio.create_task(self.execute(args,anchor,s.cancel))

    async def run(self,decoder):
        s=self.s
        if not s.actions or not s.visual:raise LiveError('Enable desktop control first.')
        start=time.monotonic()
        self.deadline=start+self.limit if self.limit else float('inf')
        s.connected()
        s.report('status','Local navigation')
        s.report('output','Try “Open Safari”, “Page down” or “Keep scrolling”. Say “Stop” to interrupt.')
        mic=s.mic
        def epoch():return (mic.dropped,mic.overflows,mic.generation,mic.mute_epoch)
        seen=epoch()
        next_tick=start
        quiet=0
        try:
            while not s.stop.is_set() and time.monotonic()<self.deadline:
                now=time.monotonic()
                if now>=next_tick:
                    s.report('stats',({},math.ceil(self.deadline-now) if self.limit else int(now-start)))
                    next_tick=now+1
                if now-mic.last>=.35:
                    # Reconnection must not join speech from opposite sides of
                    # an input outage, even before the three-second retry.
                    self.interrupt()
                    if not quiet:
                        decoder.reset()
                        quiet=33
                await mic.check()
                with mic.capture_lock:
                    current=epoch()
                    if seen!=current:
                        mic.frames.clear()
                    samples=mic.frames.popleft() if mic.frames and not mic.muted else None
                    if samples is not None:mic.level=float(np.max(np.abs(samples)))
                if seen!=current:
                    self.interrupt()
                    self.previous=None
                    decoder.reset()
                    # A deliberate unmute can accept fresh speech immediately.
                    quiet=33 if seen[:3]!=current[:3] else 0
                    seen=current
                if samples is None:
                    await asyncio.sleep(.008)
                    continue
                if quiet:
                    quiet=quiet-1 if np.mean(samples*samples)<.015**2 else 33
                    continue
                event=await asyncio.to_thread(decoder.feed,samples,mic.rate)
                if event and seen==epoch() and not s.stop.is_set():self.receive(event)
        finally:
            self.interrupt()
            if self.task:await self.task
