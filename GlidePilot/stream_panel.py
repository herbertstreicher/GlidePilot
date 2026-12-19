"""Stream, preferences, and live captions all share the Pilot main window."""
import asyncio, os, queue, threading, tkinter as tk
from live_api import Call, LiveError, DEFAULT_LIMIT, clock_text
from live_desktop import DesktopSource, displays, refresh_audio
from display_map import DesktopMap
from pilot_ui import (BG,PANEL,MUTED,MINT,LIGHT,LINE,WARN,INNER,PAD,WIDTH,HEIGHT,
                      Choice,Button,Wave,brand,font,label,rect,symbol)
import diagnostics
import live_probe

def timer_preference(value=None):
    # Separate from the session, microphone and control switches.
    from Foundation import NSUserDefaults
    prefs = NSUserDefaults.alloc().initWithSuiteName_("local.glidepilot.preferences")
    if value is not None:
        prefs.setBool_forKey_(value, "UnlimitedLiveTime")
    return bool(prefs.boolForKey_("UnlimitedLiveTime"))


class StreamPanel:
    def __init__(self,pilot):
        self.p=pilot
        self.log=diagnostics.current
        self.stop=self.source=None
        self.local=False
        self.events=queue.SimpleQueue()
        self.actions=tk.BooleanVar(value=False)
        self.unlimited=tk.BooleanVar(value=timer_preference())
        self.elapsed=False
        self.notice=''
        self.problem=False
        root=self.win=pilot.root
        self.was_compact=pilot.compact
        self.geometry=root.geometry()
        for widget in (pilot.header,pilot.toolbar,pilot.speech.bar,pilot.body,pilot.compact_panel):
            widget.pack_forget()
        root.title('GlidePilot')
        root.minsize(WIDTH,HEIGHT)
        root.resizable(False,False)
        root.geometry(f'{WIDTH}x{HEIGHT}')
        self.frame=tk.Frame(root,bg=BG)
        self.frame.pack(fill='both',expand=True)
        self.home,self.settings,self.live=[tk.Frame(self.frame,bg=BG) for _ in range(3)]
        self.page=None
        self.header(self.home)
        self.header(self.live,live=True)
        self.wave=Wave(self.home)
        self.wave.place(x=PAD,y=65)
        self.idle=label(self.home,'Muted',24,LIGHT,True,'center')
        self.idle.place(x=PAD,y=146,width=INNER,height=32)
        self.stats=label(self.home,'',12,MUTED,align='center',wraplength=INNER)
        self.stats.place(x=PAD,y=179,width=INNER,height=35)

        devices=tk.Canvas(self.home,bg=BG,highlightthickness=0,bd=0)
        devices.place(x=PAD,y=223,width=INNER,height=152)
        rect(devices,0,0,INNER,152,15,PANEL)
        for y in (51,101): devices.create_line(46,y,INNER-15,y,fill=LINE)
        self.mic=Choice(devices,'Choose a microphone','mic')
        self.mic.place(x=2,y=2)
        self.screens={}
        self.refresh_tick=0
        self.display=tk.Canvas(devices,width=INNER-4,height=48,bg=PANEL,bd=0,highlightthickness=0,takefocus=False)
        self.display.base=PANEL
        symbol(self.display,'screen',23,24,MUTED)
        self.screen_label=self.display.create_text(45,24,text='All displays',font=font(14),anchor='w',fill=LIGHT)
        self.display.create_text(INNER-22,24,text='Automatic',font=font(12),anchor='e',fill=MINT)
        self.display.place(x=2,y=52)
        self.tools=Button(devices,'Control my Mac',self.toggle_actions,INNER-4,47,icon='pointer',tail='switch',bg=PANEL)
        self.tools.place(x=2,y=103)
        self.start_btn=Button(self.home,'Start sharing',lambda:self.start(False),height=48,style='start',icon='play')
        self.start_btn.place(x=PAD,y=392)
        self.privacy=label(self.home,'OpenAI gets screens, speech and file results.',12,MUTED,align='center')
        self.privacy.place(x=PAD,y=452,width=INNER)
        self.billing=label(self.home,'',12,MUTED,align='center')
        self.billing.place(x=PAD,y=471,width=INNER)
        self.settings_page()
        self.live_page()
        self.shortcuts=[]
        # Real menu items are reachable by system Voice Control, VoiceOver and
        # switch access even when the custom canvas controls aren't exposed.
        self.old_menu=root.cget('menu')
        self.menu=tk.Menu(root,tearoff=False)
        self.session_menu=tk.Menu(self.menu,tearoff=False)
        self.menu.add_cascade(label='Session',menu=self.session_menu)
        self.session_menu.add_command(label='Start Sharing',command=self.start_sharing,accelerator='Command-Shift-Return')
        self.session_menu.add_command(label='End and Mute',command=self.end,accelerator='Escape',state='disabled')
        self.session_menu.add_separator()
        self.session_menu.add_command(label='Toggle Mac Control',command=self.toggle_actions,accelerator='Command-Shift-A')
        self.session_menu.add_checkbutton(label='No time limit', variable=self.unlimited, command=self.save_time_limit)
        self.session_menu.add_command(label='Settings',command=self.preferences,accelerator='Command-,')
        self.session_menu.add_separator()
        self.session_menu.add_command(label='Start Local Navigation',command=lambda:self.start(False,local=True))
        self.session_menu.add_command(label='All displays included',state='disabled')
        root.configure(menu=self.menu)
        seq='<Command-Shift-Return>'
        self.shortcuts.append((seq,root.bind(seq,lambda e:self.start_sharing() or 'break',add='+')))
        for key,cmd in [('M',self.ask_mic),('A',self.toggle_actions),('comma',self.preferences)]:
            for seq in (['<Command-comma>'] if key=='comma' else [f'<Command-Shift-{key}>',f'<Command-Shift-{key.lower()}>']):
                code=root.bind(seq,lambda e,fn=cmd:fn() or 'break',add='+')
                self.shortcuts.append((seq,code))
        self.devices()
        self.key_note.configure(text='Key loaded for this session.' if self.key.get() else 'Open GlidePilot Start to load your saved key.')
        self.switch(self.home)
        self.timer=root.after(80,self.poll)

    def header(self,page,live=False):
        brand(page).place(x=PAD-2,y=19)
        label(page,'GlidePilot',18,LIGHT,True).place(x=PAD+37,y=23)
        if live:
            self.clock=label(page,'Connecting…',13,MUTED,align='center')
            self.clock.place(x=WIDTH-183,y=26,width=159)
        else:
            self.gear=Button(page,'Settings',self.preferences,36,36,icon='gear',style='icon')
            self.gear.place(x=WIDTH-PAD-36,y=17)

    def settings_page(self):
        p=self.settings
        self.back=Button(p,'Back',lambda:self.switch(self.home),34,34,icon='back',style='icon')
        self.back.place(x=PAD,y=18)
        label(p,'Settings',19,LIGHT,True).place(x=PAD+48,y=22)
        label(p,'0.11.3',12,MUTED).place(x=WIDTH-PAD-44,y=28)
        label(p,'OpenAI API key',13,LIGHT,True).place(x=PAD,y=64)
        self.key=tk.Entry(p,show='•',font=font(14),relief='flat',bg=PANEL,fg=LIGHT,insertbackground=MINT,
                          highlightthickness=1,highlightbackground=LINE,highlightcolor=MINT)
        self.key.place(x=PAD,y=85,width=INNER,height=35)
        if os.getenv('OPENAI_API_KEY'): self.key.insert(0,os.environ['OPENAI_API_KEY'])
        self.key_note=label(p,'Open GlidePilot Start to load your saved key.',12,MUTED)
        self.key.bind('<KeyRelease>',lambda e:self.key_note.configure(text='Key entered for this session.' if self.key.get() else 'Enter your OpenAI project API key.',fg=MUTED))
        self.key_note.place(x=PAD,y=124,width=INNER)
        self.probe=Button(p,'Test API',lambda:self.start(True),166,39,style='secondary')
        self.probe.place(x=PAD,y=150)
        self.refresh=Button(p,'Refresh devices',lambda:self.devices(refresh=True),174,39,style='secondary')
        self.refresh.place(x=PAD+176,y=150)
        label(p,'Paid test · Generated media only · Up to 27 seconds',12,MUTED,wraplength=INNER).place(x=PAD,y=196,width=INNER)
        self.no_limit=Button(p,'No time limit',self.toggle_time_limit,tail='switch')
        self.no_limit.place(x=PAD,y=235)
        self.time_note=label(p,'',12,MUTED)
        self.time_note.place(x=PAD,y=280,width=INNER)
        self.show_time_limit()
        self.permission=Button(p,'Allow microphone',self.ask_mic,icon='mic',tail='next')
        self.permission.place(x=PAD,y=305)
        self.logs=Button(p,'Show logs',self.show_logs,icon='logs',tail='next')
        self.logs.place(x=PAD,y=351)
        self.logstate=label(p,'Local logs exclude audio, images and captions.',12,MUTED,wraplength=INNER)
        self.logstate.place(x=PAD,y=395,width=INNER,height=32)
        self.advanced=Button(p,'ChatGPT and local voice',self.previous,tail='next')
        self.advanced.place(x=PAD,y=427)
        label(p,'Use individual screenshots instead of streaming.',12,MUTED).place(x=PAD,y=473)
    def live_page(self):
        p=self.live
        self.state=label(p,'Connecting…',19,LIGHT,True,wraplength=INNER)
        self.state.place(x=PAD,y=72,width=INNER,height=47)
        self.level=tk.Canvas(p,width=100,height=38,bg=BG,highlightthickness=0,bd=0)
        self.meter=[self.level.create_line(x,18,x,20,width=3,fill=MINT,capstyle='round') for x in range(5,99,6)]
        self.levels=[0.0]*len(self.meter)
        self.details=label(p,'',12,MUTED)
        self.details.place(x=PAD,y=121,width=INNER)
        label(p,'YOU',11,MUTED,True).place(x=PAD,y=160)
        self.heard=label(p,'',14,LIGHT,wraplength=INNER)
        self.heard.configure(anchor='nw')
        self.heard.place(x=PAD,y=181,width=INNER,height=56)
        label(p,'GLIDEPILOT',11,MINT,True).place(x=PAD,y=241)
        self.answer=label(p,'',15,LIGHT,wraplength=INNER)
        self.answer.configure(anchor='nw')
        self.answer.place(x=PAD,y=263,width=INNER,height=78)
        self.action=label(p,'',13,MINT,wraplength=INNER)
        self.action.place(x=PAD,y=346,width=INNER,height=72)
        self.stop_btn=Button(p,'End & mute',self.end,height=48,style='stop',icon='stop')
        self.stop_btn.place(x=PAD,y=434)

    def switch(self,page):
        if self.page: self.page.place_forget()
        self.page=page
        page.place(x=0,y=0,relwidth=1,relheight=1)
        page.focus_set()
        self.session_menu.entryconfigure(0,state='normal' if page is self.home and self.stop is None else 'disabled')
        self.session_menu.entryconfigure(1,state='normal' if self.stop is not None else 'disabled')
        for idx in (3,4,5,7):
            self.session_menu.entryconfigure(idx,state='disabled' if self.stop is not None else 'normal')
        if page is self.home: self.hint()
        if page is self.settings:
            self.permission.effect(text='Microphone access enabled' if not self.permission_needed() else 'Allow microphone')
    def start_sharing(self):
        if self.stop is None and self.page is self.home:
            self.start(False)

    def preferences(self):
        if not self.stop: self.switch(self.settings if self.page is self.home else self.home)
    def previous(self):
        if self.stop: return
        self.close()
        if not self.p.compact:
            self.p.toggle_compact()
            self.p.full_geometry='1100x750'
    def escape(self):
        if self.stop: self.end()
        elif self.page is self.settings: self.switch(self.home)
    def hint(self):
        if self.stop: return
        self.tools.effect(on=self.actions.get())
        if self.actions.get():
            hint='Nearby speech can control apps without prompts.'
        else: hint='Ask about your screen. Mac control is off.'
        if not self.key.get().strip(): hint='Add your API key in Settings to get started.'
        if self.mic.current()<0 or not self.screens: hint='No input available. Refresh devices in Settings.'
        self.stats.configure(text=self.notice or hint,fg=WARN if self.problem else MUTED)
    def notice_text(self,value='',warning=False):
        self.notice,self.problem=value,warning
        self.hint()
    def show_time_limit(self):
        enabled=self.unlimited.get()
        self.no_limit.effect(on=enabled)
        self.time_note.configure(text='API charges continue while sharing.' if enabled else 'Sharing stops automatically after 5 minutes.', fg=WARN if enabled else MUTED)
        self.billing.configure(text='API billing  ·  No time limit' if enabled else 'API billing  ·  5 min limit', fg=WARN if enabled else MUTED)

    def save_time_limit(self):
        timer_preference(self.unlimited.get())
        self.show_time_limit()

    def toggle_time_limit(self):
        if self.stop is None:
            self.unlimited.set(not self.unlimited.get())
            self.save_time_limit()

    def toggle_actions(self):
        if self.stop is None:
            self.actions.set(not self.actions.get())
            self.notice_text()
    def refresh_screens(self):
        try: screens=displays()
        except Exception: screens={}
        n=len(screens)
        self.display.itemconfigure(self.screen_label,text=f'All {n} displays' if n>1 else '1 display' if n else 'No display')
        if self.screens!=screens:
            self.screens=screens
            self.session_menu.entryconfigure('end',label=f'All {n} displays included' if n>1 else '1 display included' if n else 'No display')
            self.hint()
    def devices(self,refresh=False):
        if self.stop is not None: return
        try:
            import sounddevice as sd
            selected=self.inputs[self.mic.current()][1] if self.mic.current()>=0 else None
            if refresh: refresh_audio(sd)
            self.refresh_screens()
            self.inputs=[(i,d['name']) for i,d in enumerate(sd.query_devices()) if d['max_input_channels']>0]
            labels=[v for _,v in self.inputs]
            index=(labels.index(selected) if labels.count(selected)==1 else -1) if selected else next(
                (n for n,(i,_) in enumerate(self.inputs) if i==sd.default.device[0]),0)
            self.mic.options(labels,index)
            if not self.inputs: raise LiveError('No microphone available.')
            diagnostics.current('devices.ready',inputs=len(self.inputs),displays=len(self.screens))
            self.notice_text()
            self.key_note.configure(text='Devices refreshed. All displays are included.',fg=MUTED)
        except Exception as exc:
            diagnostics.current('devices.error',exc=exc)
            self.mic.options([],-1)
            self.key_note.configure(text='Check your display and microphone.',fg=WARN)
            self.notice_text('Check your display and microphone.',True)
    def lock(self,busy):
        if busy:
            self.summary=''
            for text in (self.heard,self.answer,self.action):text.configure(text='')
            self.warning=False
            self.level.place_forget()
            self.levels=[0.0]*len(self.meter)
            self.clock.configure(text='Connecting…')
            self.elapsed=not self.testing and self.unlimited.get()
            mode='Live control' if self.actions.get() else 'View only'
            self.details.configure(text='Generated media only' if self.testing else mode+(' · No time limit · API billing' if self.elapsed else ' · 5 min limit'))
            if self.local:
                self.details.configure(text='On-device only · No API billing')
            self.stop_btn.effect(text='End test' if self.testing else 'End & mute')
            self.switch(self.live)
        else:
            self.switch(self.home)
            text=' '.join(self.summary.split())
            if not self.testing and not self.warning:
                text='Sharing ended. Microphone muted.'
            if len(text)>78: text=text[:75]+'…'
            self.notice_text(text or ('Test ended' if self.testing else 'Sharing ended'),self.warning)

    def show_logs(self):
        import subprocess
        directory=diagnostics.DIRECTORY
        try:
            if not directory.is_dir() or directory.is_symlink(): raise OSError
            args=['-R',str(self.log.path)] if isinstance(self.log,diagnostics.Journal) and self.log.path.exists() else [str(directory)]
            subprocess.Popen(['/usr/bin/open',*args],env={'PATH':'/usr/bin:/bin'})
        except OSError as exc:
            self.log('logs.open_error',exc=exc)
            self.logstate.configure(text='Cannot open local logs',fg='#ffcf83')

    def permission_needed(self):
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
        return AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)!=3

    def ask_mic(self):
        if self.stop: return
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
        if AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)==0:
            events=self.events
            AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio,lambda ok:events.put(('mic_grant',bool(ok))))
        else:
            self.events.put(('mic_grant',not self.permission_needed()))

    def start(self,test,*,local=False):
        if self.stop: return
        if local and (test or not self.actions.get()):
            self.switch(self.home)
            self.notice_text('Enable Control my Mac for local navigation.',True)
            return
        self.local=local
        key='' if local else self.key.get().strip()
        log=self.log=diagnostics.Journal('local' if local else 'probe' if test else 'stream',control=self.actions.get(),test=test)
        self.logstate.configure(text='Local log  ·  '+log.id,fg='#8fb3d1')
        def reject(reason):
            log('preflight.blocked',reason=reason)
            log('log.end',state='blocked')
        if not key and not local:
            reject('no_key')
            self.switch(self.settings)
            self.key_note.configure(text='Enter your OpenAI project API key.',fg=WARN)
            self.key.focus_set()
            return
        self.testing=test
        actions=self.actions.get()
        if not test:
            self.refresh_screens()
            if self.mic.current()<0 or not self.screens:
                reject('no_device')
                self.notice_text('Check your microphone and displays.',True)
                return
            import Quartz as q
            from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
            if not q.CGPreflightScreenCaptureAccess():
                reject('display')
                self.notice_text('Grant Screen Recording, then quit and reopen this build.',True)
                q.CGRequestScreenCaptureAccess()
                return
            status=AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)
            if status!=3:
                reject('microphone')
                self.notice_text('Allow microphone access, then start sharing again.',True)
                if status==0: self.ask_mic()
                return
        self.stop=threading.Event()
        self.lock(True)
        self.state.configure(text='Test card only' if test else 'Starting displays and microphone')
        def report(k,v): self.events.put((k,v))
        report.diagnostic=log
        if not test:
            try:
                driver=self.p.mac_driver()
                if local and not driver.input_allowed():
                    raise LiveError('Local navigation needs Mac control permission.')
                did=DesktopMap(driver.displays())
                mic=self.inputs[self.mic.current()]
                log('devices.selected',displays=len(did.layout),mic_index=int(mic[0]))
                self.source=DesktopSource(driver,did,mic,actions,report,self.stop)
            except Exception as exc:
                log('driver.error',exc=exc)
                log('log.end',state='failed')
                report('error','Mac control unavailable. Check permissions.')
                report('done',None)
                return
        limit=None if self.elapsed else DEFAULT_LIMIT
        def worker():
            try:
                if test:
                    check=live_probe.run_actions if actions else live_probe.run
                    check(key,report,self.stop)
                else:
                    try:
                        if local:
                            from local_navigation import LocalNavigation, load_decoder
                            report('status','Loading local speech…')
                            decoder=load_decoder()
                        if not self.stop.is_set():self.source.prepare()
                        if not self.stop.is_set():
                            if local:asyncio.run(LocalNavigation(self.source,limit).run(decoder))
                            else:asyncio.run(Call(self.source,self.stop,report,limit=limit).run(key))
                    finally: self.source.close()
            except Exception as exc:
                log('session.error',exc=exc)
                report('error',str(exc) if isinstance(exc,LiveError) else 'Session failed · '+type(exc).__name__)
                log('log.end',state='failed')
            else:
                log('log.end',state='finished')
            finally: report('done',None)
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        self.refresh_tick=(self.refresh_tick+1)%20
        if self.stop is None and self.refresh_tick==0: self.refresh_screens()
        if isinstance(self.log,diagnostics.Journal) and self.log.failed:
            self.logstate.configure(text='Local log unavailable',fg=WARN)
            if self.page is self.home and not self.problem:
                self.notice_text('Local log unavailable. Check disk space.',True)
        while not self.events.empty():
            k,v=self.events.get()
            if k=='mic_grant':
                diagnostics.current('permission.mic',approved=v)
                msg='Microphone access enabled' if v else 'Enable Microphone in Privacy & Security.'
                self.permission.effect(text=msg if v else 'Allow microphone')
                self.notice_text(msg,not v)
                self.key_note.configure(text=msg,fg=MUTED if v else WARN)
            if k=='status' and self.stop and not self.stop.is_set():
                title='Testing API' if self.testing else 'Listening' if v=='Streaming' else v
                self.state.configure(text=title)
                if title in ('Listening','Working','Local navigation'): self.level.place(x=WIDTH-PAD-100,y=77)
                else: self.level.place_forget()
            if k=='stats':
                _,seconds=v
                self.clock.configure(text=clock_text(seconds,self.elapsed))
            if k=='input': self.heard.configure(text=v.strip()[-106:])
            if k=='output': self.answer.configure(text=v.strip()[-145:])
            if k=='progress':
                self.action.configure(text=v,fg=MINT)
            if k in ('action','error','result','blocked'):
                self.summary=v
                self.warning=k in ('error','blocked')
                self.action.configure(text=v[:142],fg=WARN if self.warning else MINT)
            if k=='done':
                self.stop=self.source=None
                self.lock(False)
        if self.source and self.level.winfo_ismapped():
            self.levels=self.levels[1:]+[self.source.mic.level]
            for i,bar in enumerate(self.meter):
                h=1+min(15,self.levels[i]*42)
                self.level.coords(bar,5+i*6,19-h,5+i*6,19+h)
        self.timer=self.win.after(80,self.poll)

    def end(self):
        if self.stop and not self.stop.is_set():
            self.log('session.stop',reason='user')
            self.stop.set()
            if self.source: self.source.cancel.set()
            self.state.configure(text='Ending session…')

    def close(self):
        self.end()
        self.p.stream=None
        self.win.after_cancel(self.timer)
        for seq,code in self.shortcuts: self.win.unbind(seq,code)
        self.win.configure(menu=self.old_menu or '')
        self.menu.destroy()
        self.frame.destroy()
        self.win.resizable(True,True)
        if self.was_compact:
            self.win.minsize(455,210)
            self.p.compact_panel.pack(fill='both',expand=True)
        else:
            self.win.minsize(900,685)
            self.p.header.pack(fill='x')
            self.p.toolbar.pack(fill='x')
            self.p.speech.place()
            self.p.body.pack(fill='both',expand=True)
        self.win.geometry(self.geometry if not self.geometry.startswith('1x1') else '1100x750')
