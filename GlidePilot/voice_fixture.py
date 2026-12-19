"""Audio-driven integration test. The existing restricted fixture owns all I/O."""
import subprocess
import tempfile
import wave
from pathlib import Path
import tkinter as tk
import numpy as np
from app import Pilot
from providers import CHATGPT_ROUTE
from speech import Decoder,Microphone

def check(ok,why):
    if not ok: raise RuntimeError(why)

class FixturePilot(Pilot):
    # Hand off to app_check instead of starting the unrestricted desktop loop.
    started=False
    permitted=None
    def observe(self):
        self.started=True
    def execute(self):
        self.permitted=self.pending
        self.set_status("ACTING")

class VoiceFixture:
    def __init__(self,log):
        self.log=log
        self.decoder=Decoder()
        root=tk.Tk(className="GlidePilot")
        root.withdraw()
        self.p=FixturePilot(root)
        self.v=self.p.speech
        self.v.replies.set(False)
        self.v.mic=Microphone() # event session only, no access request or microphone stream
        self.v.ready=True

    def hear(self,phrase):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'command.wav'
            subprocess.run(['/usr/bin/say','-v','Samantha','-o',str(path),'--file-format=WAVE',
                            '--data-format=LEI16@16000',phrase],check=True,timeout=10)
            with wave.open(str(path)) as wav:
                samples=np.pad(np.frombuffer(wav.readframes(wav.getnframes()),'<i2').astype('float32')/32768,
                               (3200,26000))
        self.decoder.reset()
        for i in range(0,len(samples),640):
            event=self.decoder.feed(samples[i:i+640],16000)
            if not event: continue
            if event[0]=='final':
                self.log('Speech recognized: '+event[1])
                check(event[1]==phrase.lower(),'Spoken phrase mismatch. No input sent.')
            self.v.receive(self.v.mic,*event,self.v.mic.revision)
            if event[0]=='final': return
        raise RuntimeError('No speech endpoint.')

    def begin(self,name,pid,d):
        p=self.p
        p.mac=d
        self.hear('target Safari' if name=='Safari' else 'target editor')
        check(p.target_pid==pid and p.route.get()==CHATGPT_ROUTE,"Incorrect target or provider.")
        self.hear('enter blue sky')
        if not self.v.challenge: self.hear('start')
        check(self.v.challenge and not p.started,"Missing sharing prompt.")
        self.hear('share window')
        check(p.started and p.active and p.driver is d and not p.continuous,'Could not start voice review. '+p.approval_label.get())
        check(p.goal=='enter blue sky' and p.config.route==CHATGPT_ROUTE,'Unexpected request.')
        return p.goal

    def review(self,action):
        p=self.p
        p.permitted=None
        p.set_pending(action)
        p.set_status("REVIEW")
        self.v.review()
        self.hear('yes')
        if action.kind=='type':
            check(self.v.challenge and not p.permitted,'Missing typing challenge.')
        if self.v.challenge:
            self.hear('confirm '+self.v.challenge.color)
        check(p.permitted is action and p.active,'Action not approved.')
        p.permitted=None
        p.set_pending(None)

    def finish(self):
        self.p.finish("DONE","Test complete")
        self.hear("mute microphone")
        check(not self.v.ready and self.v.mic is None,'Mute failed.')
