"""Small reusable controls for the single-window Stream view."""
import math
from host import WINDOWS
import tkinter as tk
from tkinter import font as tkfont
from PIL import Image, ImageDraw, ImageTk

BG='#101722'
PANEL='#1b2635'
LINE='#2a3949'
LIGHT='#eff5fa'
MUTED='#a6b7ca'
MINT='#68e5c6'
WARN='#ffca84'
STOP='#ffaca1'
WIDTH=398
HEIGHT=554
PAD=24
INNER=WIDTH-2*PAD

def font(size,bold=False):
    return ('Segoe UI' if WINDOWS else 'Helvetica Neue',-round(size*1.09),'bold' if bold else 'normal')

def label(p,text='',size=13,fg=LIGHT,bold=False,align='left',**kw):
    return tk.Label(p,text=text,font=font(size,bold),bg=kw.pop('bg',BG),fg=fg,
                    anchor='center' if align=='center' else 'w',justify=align,
                    bd=0,padx=0,pady=0,highlightthickness=0,**kw)

def rect(c,x,y,w,h,r,color):
    r=min(r,h/2,w/2)
    for cx in (x+r,x+w-r):
        for cy in (y+r,y+h-r):
            c.create_oval(cx-r,cy-r,cx+r,cy+r,fill=color,outline=color,width=0)
    c.create_rectangle(x+r,y,x+w-r,y+h,fill=color,outline=color,width=0)
    c.create_rectangle(x,y+r,x+w,y+h-r,fill=color,outline=color,width=0)

def symbol(c,kind,x,y,col):
    def line(*points,width=1.6):
        c.create_line(*[v+(x if n%2==0 else y) for n,v in enumerate(points)],
                      width=width,fill=col,capstyle='round',joinstyle='round')
    if kind=='mic':
        rect(c,x-4,y-10,8,14,4,col)
        rect(c,x-2.4,y-8.4,4.8,10.8,2.5,c.base)
        c.create_arc(x-7,y-6,x+7,y+7,start=180,extent=180,outline=col,width=1.6,style='arc')
        line(0,7,0,10)
        line(-3,10,3,10)
    elif kind=='speaker':
        line(-10,-3,-6,-3,0,-8,0,8,-6,3,-10,3,-10,-3)
        for r in (5,9):
            c.create_arc(x-r,y-r,x+r,y+r,start=-52,extent=104,outline=col,width=1.7,style='arc')
    elif kind=='screen':
        rect(c,x-10,y-8,20,14,3,col)
        rect(c,x-8.4,y-6.4,16.8,10.8,1.6,c.base)
        line(0,6,0,9)
        line(-5,9,5,9)
    elif kind=='pointer':
        line(-8,-9,9,-2,2,1,6,7,3,9,-1,3,-4,9,-8,-9)
    elif kind=='gear':
        for i in range(8):
            a=i*math.pi/4
            line(7*math.cos(a),7*math.sin(a),9.3*math.cos(a),9.3*math.sin(a),width=2.8)
        c.create_oval(x-7.6,y-7.6,x+7.6,y+7.6,width=1.9,outline=col)
        c.create_oval(x-2.5,y-2.5,x+2.5,y+2.5,width=1.7,outline=col)
    elif kind=='back': line(2,-6,-4,0,2,6,width=2)
    elif kind=='next': line(-2,-4,2,0,-2,4)
    elif kind=='down': line(-4,-2,0,2,4,-2)
    elif kind=='play': c.create_polygon(x-4,y-7,x+7,y,x-4,y+7,fill=col,outline=col)
    elif kind=='stop': rect(c,x-6,y-6,12,12,2,col)
    elif kind=='logs':
        rect(c,x-7,y-9,14,18,2,col)
        rect(c,x-5.5,y-7.5,11,15,1,c.base)
        for n in [-4,0,4]: line(-2.8,n,2.8,n,width=1.2)

class Button(tk.Canvas):
    """Focusable button with hover, focus ring, Return and Space activation."""
    def __init__(self,p,text,command,width=INNER,height=42,*,icon='',style='row',tail='',bg=BG):
        super().__init__(p,width=width,height=height,bg=bg,bd=0,highlightthickness=0,
                         takefocus=True,cursor='pointinghand' if p.tk.call('tk','windowingsystem')=='aqua' else 'hand2')
        self.w,self.h=width,height
        self.text,self.command,self.icon,self.style,self.tail=text,command,icon,style,tail
        self.hover=self.focused=self.on=False
        self.bind('<Enter>',lambda e:self.effect(hover=True))
        self.bind('<Leave>',lambda e:self.effect(hover=False))
        self.bind('<FocusIn>',lambda e:self.effect(focused=True))
        self.bind('<FocusOut>',lambda e:self.effect(focused=False))
        self.pressed=False
        self.bind('<ButtonPress-1>',lambda e:setattr(self,'pressed',True))
        self.bind('<ButtonRelease-1>',self.release)
        for key in ('<space>','<Return>','<KP_Enter>'):
            self.bind(key,lambda e:self.invoke() or 'break')
        self.paint()
    def release(self,e):
        pressed,self.pressed=self.pressed,False
        if pressed and 0<=e.x<self.w and 0<=e.y<self.h: self.invoke()
    def invoke(self):
        if self.winfo_exists() and self['state']!='disabled': self.command()
    def effect(self,**kw):
        vars(self).update(kw)
        self.paint()
    def paint(self):
        self.delete('all')
        w,h=self.w,self.h
        mid=h/2
        filled=self.style in ('start','stop')
        base,hover,fg={
            'row':(PANEL,'#26374a',LIGHT),'icon':(PANEL,'#314255',LIGHT),
            'quiet':(BG,PANEL,MUTED),'start':(MINT,'#92f3d9','#0c302c'),
            'stop':(STOP,'#ffc2ba','#491916'),'secondary':(PANEL,'#26374a',LIGHT)
        }[self.style]
        self.base=hover if self.hover or self.focused else base
        if self.style=='row' and self['bg']==PANEL:
            self.create_rectangle(0,0,w,h,outline='',fill=BG)
            if self.icon=='mic': self.create_rectangle(0,h/2,w,h,outline='',fill=PANEL)
            elif self.icon=='pointer': self.create_rectangle(0,0,w,h/2,outline='',fill=PANEL)
            else: self.create_rectangle(0,0,w,h,outline='',fill=PANEL)
        if self.focused: rect(self,0,0,w,h,13,LIGHT)
        border=2 if self.focused else 0
        rect(self,border,border,w-2*border,h-2*border,12,self.base)
        if self.style=='icon':
            symbol(self,self.icon,w/2,mid,fg)
            return
        if self.style in ('secondary','quiet') or filled:
            f=font(15 if filled else 13,True)
            width=tkfont.Font(font=f).measure(self.text)
            if self.icon: symbol(self,self.icon,w/2-width/2-10,mid,fg)
            self.create_text(w/2+(10 if self.icon else 0),mid,text=self.text,fill=fg,font=f)
            return
        if self.icon: symbol(self,self.icon,24,mid,MINT if self.on else MUTED)
        if self.tail=='switch':
            rect(self,w-53,mid-11,37,22,11,MINT if self.on else '#49596a')
            x=w-27 if self.on else w-42
            self.create_oval(x-8,mid-8,x+8,mid+8,fill='#0b302b' if self.on else LIGHT,outline='')
        elif self.tail: symbol(self,self.tail,w-21,mid,MUTED)
        left=47 if self.icon else 16
        text=self.text
        f=tkfont.Font(font=font(14))
        while text and f.measure(text)>w-left-60: text=text[:-1]
        self.create_text(left,mid,text=text+('…' if text!=self.text else ''),fill=fg,font=font(14),anchor='w')

class Choice(Button):
    def __init__(self,p,placeholder,icon):
        self.values=[]
        self.index=-1
        self.placeholder=placeholder
        super().__init__(p,placeholder,self.popup,INNER-4,48,icon=icon,tail='down',bg=PANEL)
    def options(self,labels,index):
        self.values=labels
        self.current(index)
    def current(self,index=None):
        if index is None: return self.index
        self.index=index if 0<=index<len(self.values) else -1
        self.effect(text=self.values[self.index] if self.index>=0 else self.placeholder)
    def popup(self):
        if not self.values: return
        menu=tk.Menu(self,tearoff=False)
        for n,v in enumerate(self.values):
            menu.add_command(label=('✓   ' if n==self.index else '     ')+v,command=lambda i=n:self.current(i))
        try: menu.tk_popup(self.winfo_rootx()+6,self.winfo_rooty()+self.h)
        finally: menu.destroy()

def brand(parent):
    mark=tk.Canvas(parent,width=32,height=32,bd=0,highlightthickness=0,bg=BG)
    mark.create_polygon(1,14,30,3,19,30,14,19,fill=MINT,outline=MINT)
    mark.create_polygon(1,14,30,3,12,18,fill='#c5fff2',outline='#c5fff2')
    mark.create_polygon(12,18,30,3,15,20,12,26,fill='#2d9588',outline='#2d9588')
    return mark

class Wave(tk.Canvas):
    """Static waveform illustration for the muted state."""
    def __init__(self,p,height=87):
        self.center=height//2
        super().__init__(p,bg=BG,bd=0,highlightthickness=0,width=INNER,height=height)
        bg=Image.new('RGB',(INNER,87),BG)
        d=ImageDraw.Draw(bg)
        for x in range(INNER):
            for y in range(87):
                t=math.exp(-((x-INNER/2)/90)**2-((y-43)/36)**2)
                if t>.02: d.point((x,y),(16,23+int(22*t),34+int(22*t)))
        if height!=87:bg=bg.resize((INNER,height),Image.Resampling.LANCZOS)
        self.halo=ImageTk.PhotoImage(bg)
        self.create_image(0,0,image=self.halo,anchor='nw')
        self.bars=[]
        for j in range(-22,23):
            x=INNER/2+j*7
            t=1-(abs(j)/23)**1.5
            col='#%02x%02x%02x'%(int(38+65*t),int(68+161*t),int(85+113*t))
            self.bars.append(self.create_line(x,self.center-1,x,self.center+1,width=3.5,fill=col,capstyle='round'))
        self.draw()
    def draw(self,level=None,phase=0):
        for i,bar in enumerate(self.bars):
            j=i-22
            x=INNER/2+j*7
            a=math.exp(-(j/9)**2)*(.28+.72*math.cos(j*.39+phase)**2)
            h=1+(.55+.45*math.sin(1.93*j+2+phase)**2)*(32 if level is None else 3+34*level)*a
            h*=self.center/43
            self.coords(bar,x,self.center-h,x,self.center+h)
