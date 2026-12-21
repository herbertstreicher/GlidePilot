"""Metered API check with generated content. No Mac capture, mic or action tools."""
import asyncio, threading, wave, time, secrets, re
from pathlib import Path
import tempfile
from PIL import Image, ImageDraw
from live_api import Call, LiveError

class Probe:
    def __init__(self,fixture="live_question.wav"):
        self.words=secrets.choice(['BLUE','PINK','GOLD','RED','GREEN'])+' '+secrets.choice(['MOON','APPLE','CHAIR','FISH','BOAT'])
        self.at=0
        self.start=None
        self.hit=None
        root = Path(__file__).parent
        with tempfile.TemporaryDirectory() as temp:
            path = root / 'tests' / 'fixtures' / fixture
            if __import__('sys').platform=='win32':
                from winpilot.fixture import generate
                path=Path(temp)/fixture
                generate(path)
            elif (root / 'make_fixtures.py').is_file():
                from make_fixtures import prepare
                prepare(Path(temp))
                path = Path(temp) / fixture
            with wave.open(str(path)) as f:
                assert (f.getframerate(),f.getsampwidth(),f.getnchannels())==(48000,2,1)
                self.voice=f.readframes(f.getnframes())

    def session(self):
        return dict(model='gpt-live-1.2',instructions='Wait for a spoken question. Answer from the video in only two words. Never greet or delegate.',delegation={'type':'client'})

    def picture(self):
        im=Image.new('RGB',(960,540),'#102238')
        d=ImageDraw.Draw(im)
        d.text((480,270),self.words,fill='white',font_size=100,anchor='mm')
        d.ellipse((30+self.at%850,470,50+self.at%850,490),fill='#53dfcd')
        return im

    def connected(self): self.start=time.monotonic()
    def pcm(self):
        if self.start is None or time.monotonic()-self.start<1.6: return bytes(1920)
        self.at+=1
        return self.voice[(self.at-1)*1920:self.at*1920].ljust(1920,b'\0')
    def output(self,frame): pass
    def transcript(self,who,delta): pass
    def backend(self,c,e): pass
    def close(self): pass
    async def tick(self,c):
        if self.success(c):
            if not self.hit: self.hit=time.monotonic()
            if time.monotonic()-self.hit>1.5: c.stop.set()
    def success(self,c):
        return (self.at>=90 and c.count['video']>=5 and c.count['received']>0 and
                bool(re.search(r'\b(words?|screen|say)\b',c.transcripts['input'],re.I))
                and self.words in ' '.join(re.findall('[A-Z]+',c.transcripts['output'].upper())))

def run(key,report,stop):
    source=Probe()
    c=Call(source,stop,report,limit=27)
    asyncio.run(c.run(key))
    report('expected',source.words)
    report('frames',c.count)
    if not source.success(c): raise LiveError('Could not verify both speech and screen content.')
    report('result','PASS · Heard the question and read the changing test screen.')

class ActionProbe(Probe):
    """Use the production config and dispatch checks with generated media and no desktop."""
    def __init__(self,report,stop):
        from live_desktop import DesktopSource
        super().__init__('action_question.wav')
        self.words='TEST CARD'
        self.dispatched=False
        self.brain=DesktopSource(None,None,None,True,report,stop)
        # Entire actuator is replaced, including URL and application launch.
        def simulate(args,cancel,deadline):
            groups=args['groups'] if args['kind']=='sequence' else [(args,1)]
            for part,_ in groups:
                for step in part.get('steps',[part]):
                    if step['kind']=='type' and step['text'].strip().casefold()=='green apple':
                        self.dispatched=True
            return 'Simulated '+args['kind']+' in a blank TextEdit note.'
        self.brain.controls.run=simulate

    def session(self):
        config=self.brain.session()
        config['delegation']['responses']['instructions']+=' This is a simulated blank TextEdit note. Use type to enter dictated text.'
        return config
    def delegated(self): self.brain.delegated()
    def backend(self,c,e): self.brain.backend(c,e)
    def success(self,c): return self.dispatched and c.count['video']>=3 and c.count['received']>0
    def close(self): self.brain.cancel.set()

def run_actions(key,report,stop):
    source=ActionProbe(report,stop)
    c=Call(source,stop,report,limit=25)
    asyncio.run(c.run(key))
    report('frames',c.count)
    if not source.success(c): raise LiveError('TextEdit action could not be verified. No desktop action ran.')
    report('result','PASS · Live delivered a verified simulated TextEdit note.')
