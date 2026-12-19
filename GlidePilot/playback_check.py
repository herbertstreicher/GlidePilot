"""Replay the headset transcript in a sandboxed video grid using the real planner."""
import io, time, tkinter as tk
from PIL import Image,ImageDraw,ImageFont
from app import Pilot
from desktop import Frame
from providers import CHATGPT_ROUTE
from speech import Microphone
from unittest.mock import patch

class VideoGrid:
    def __init__(self):
        self.playing=False
        self.steps=[]
    def foreground(self): return 750000,"Safari"
    def permissions(self,*_): return True,True
    def activate(self,pid): assert pid==750000
    def escape_down(self): return False
    def capture(self,edge,stop):
        image=Image.new("RGB",(1200,780),'#181818')
        d=ImageDraw.Draw(image)
        def label(x,y,s,size=22):
            d.text((x,y),s,font=ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc',size),fill='white')
        label(30,27,'YouTube',30)
        d.rounded_rectangle((300,20,910,68),radius=20,outline='gray')
        label(330,31,'Search')
        title="Avengers: Doomsday - Movie Review"
        if not self.playing:
            for i,name in enumerate(['How to set up a Mac','Avengers: Doomsday - Official Trailer','ChatGPT model review',title]):
                x,y=35+580*(i%2),105+330*(i//2)
                d.rounded_rectangle((x,y,x+540,y+223),radius=16,fill=['#414455','#403643','#345055','#423c31'][i])
                d.polygon([(x+254,y+98),(x+254,y+134),(x+286,y+116)], fill='white')
                label(x,y+235,name,25)
                label(x,y+272,'Dan Murrell' if i==3 else 'Video channel',18)
        else:
            d.rounded_rectangle((30,100,1170,640),radius=12,fill='#324752')
            label(54,575,'Ⅱ    Pause     0:04 / 15:07     Playing',26)
            label(50,666,title,32)
            label(50,713,'Dan Murrell')
        photo=io.BytesIO()
        image.save(photo,'JPEG',quality=92)
        return Frame(photo.getvalue(),image.size,(0,0,*image.size),*self.foreground())
    def execute(self,a,frame,stop):
        self.steps.append(a.kind)
        if a.kind!='click' or not (510<=a.x<=965 and 550<=a.y<=900):
            raise RuntimeError('Unexpected action in test video grid: '+a.describe())
        self.playing=True
        print("Test grid received the review click",a.x,a.y,flush=True)

def run():
    root=tk.Tk(className='GlidePilot')
    root.attributes("-alpha",0.0)
    p=Pilot(root)
    p.show=lambda: None
    v=p.speech
    grid=VideoGrid()
    try:
        p.route.set(CHATGPT_ROUTE)
        p.route_changed()
        p.limit.set(4)
        p.mac=grid
        v.mic=Microphone()
        v.ready=True
        v.live.on=True
        p.toggle_compact()
        with patch.object(v,'apps',return_value=[grid.foreground()]),patch('context_actions.safari_page',return_value=None),patch('context_actions.open_video',side_effect=AssertionError("No external navigation in fixture")),patch('app.messagebox.askyesno',side_effect=AssertionError('Unexpected confirmation')):
            for kind,text in [('partial','…'),('final','play the domesday movie review')]:
                v.receive(v.mic,kind,text,v.mic.revision)
            deadline=time.monotonic()+115
            state=''
            while time.monotonic()<deadline:
                root.update()
                if state!=p.status.get():
                    state=p.status.get()
                    print(state,p.approval_label.get()[:150],flush=True)
                if state in ('ERROR','REVIEW','QUESTION','LIMIT','DONE','STOPPED') or v.challenge: break
                time.sleep(.025)
            assert grid.steps==['click'] and grid.playing and state=='DONE' and not v.challenge, (state,v.caption.get(),grid.steps)
            print('PASS: real ChatGPT plan, simulated target and playback, no microphone or Safari access.',flush=True)
    finally: p.close()
