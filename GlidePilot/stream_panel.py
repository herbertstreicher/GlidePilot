"""Stream, preferences, and live captions all share the Pilot main window."""
import asyncio, os, queue, threading, tkinter as tk
from live_api import Call, LiveError, DEFAULT_LIMIT, clock_text, video_cost
from live_desktop import DesktopSource, displays, refresh_audio, action_model
import action_models
import live_cost
import quick_decisions
import local_flags
import reply_audio
import log_details
import task_memory
import project_memory
from project_panel import ProjectPanel
import conversation_recall
import app_version
import window_recording
import demo_panel
import codex_test
from display_map import DesktopMap
from pilot_ui import (BG,PANEL,MUTED,MINT,LIGHT,LINE,WARN,INNER,PAD,WIDTH,HEIGHT,
                      Choice,Button,Wave,brand,font,label,rect,symbol)
import diagnostics
import host
import custom_instructions as instructions
import live_probe

CHAT_SWITCH=host.DATA/'model-chat.txt'
CHAT_MENU='Let the model edit and send chats directly'

TIME_OPTIONS = {5:'5 min', 10:'10 min', 20:'20 min', 0:'No time limit'}


def timer_preference(value=None, *, prefs=None):
    # Preserve the old switch for upgrades and for users returning to build 40.
    if prefs is None and host.WINDOWS:
        from winpilot.settings import timer
        return timer(value,TIME_OPTIONS,DEFAULT_LIMIT//60)
    if prefs is None:
        from Foundation import NSUserDefaults
        prefs = NSUserDefaults.alloc().initWithSuiteName_("local.glidepilot.preferences")
    key = "SessionLimitMinutes"
    if value is not None:
        if type(value) is not int or value not in TIME_OPTIONS:
            raise ValueError('Unsupported session length')
        prefs.setInteger_forKey_(value,key)
        prefs.setBool_forKey_(value==0,"UnlimitedLiveTime")
        return value
    if prefs.boolForKey_("UnlimitedLiveTime"):
        return 0
    minutes = prefs.integerForKey_(key)
    return minutes if minutes and minutes in TIME_OPTIONS else DEFAULT_LIMIT//60


class StreamPanel:
    def __init__(self,pilot):
        self.p=pilot
        self.log=diagnostics.current
        self.stop=self.source=None
        self.agent=None
        self.local=False
        self.events=queue.SimpleQueue()
        self.actions=tk.BooleanVar(value=False)
        self.spoken=tk.BooleanVar(value=reply_audio.enabled())
        self.detailed=tk.BooleanVar(value=log_details.enabled())
        self.minutes=tk.IntVar(value=timer_preference())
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
        self.backend=tk.StringVar(value=action_model())
        self.wave=Wave(self.home,height=87 if host.WINDOWS else 48)
        self.wave.place(x=PAD,y=65 if host.WINDOWS else 56)
        self.idle=label(self.home,'Muted',24,LIGHT,True,'center')
        self.idle.place(x=PAD,y=146 if host.WINDOWS else 103,width=INNER,height=32)
        self.stats=label(self.home,'',12,MUTED,align='center',wraplength=INNER)
        self.stats.place(x=PAD,y=179 if host.WINDOWS else 135,width=INNER,height=35)
        self.model_buttons={}
        if not host.WINDOWS:
            self.intelligence_label=label(self.home,'Intelligence',13,LIGHT,True)
            self.intelligence_label.place(x=PAD,y=176,width=90,height=35)
            for i,model in enumerate(action_models.MENU_CHOICES):
                button=Button(self.home,action_models.short_name(model),lambda m=model:self.choose_model(m),
                              61,35,style='secondary')
                button.place(x=PAD+94+i*65,y=176)
                self.model_buttons[model]=button

        devices=tk.Canvas(self.home,bg=BG,highlightthickness=0,bd=0)
        devices.place(x=PAD,y=223,width=INNER,height=202)
        rect(devices,0,0,INNER,202,15,PANEL)
        for y in (51,101,151): devices.create_line(46,y,INNER-15,y,fill=LINE)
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
        self.speech_switch=Button(devices,'Spoken responses',self.toggle_spoken,INNER-4,48,
                                  icon='speaker',tail='switch',bg=PANEL)
        self.speech_switch.place(x=2,y=102)
        self.tools=Button(devices,host.CONTROL,self.toggle_actions,INNER-4,47,icon='pointer',tail='switch',bg=PANEL)
        self.tools.place(x=2,y=153)
        self.start_btn=Button(self.home,'Start sharing',lambda:self.start(False),height=48,style='start',icon='play')
        self.start_btn.place(x=PAD,y=442)
        privacy=('OpenAI gets screens, labels, speech, file results and prefs.' if host.WINDOWS
                 else 'OpenAI gets screens, speech, file results and prefs.')
        self.privacy=label(self.home,privacy,11 if host.WINDOWS else 12,MUTED,align='center')
        self.privacy.place(x=PAD,y=502,width=INNER)
        self.billing=label(self.home,'',12,MUTED,align='center')
        self.billing.place(x=PAD,y=521,width=INNER)
        self.editor=tk.Frame(self.frame,bg=BG)
        self.review=None
        self.typing_cancel=None
        self.typing_page=None
        self.clip_result=''
        self.demo=None
        self.rehearsing=False
        self.clip_name=None
        self.memory_error=''
        self.projects_page=None
        self.history=None
        if not host.WINDOWS:
            self.remember=tk.BooleanVar(value=task_memory.enabled())
            self.search_history=tk.BooleanVar(value=local_flags.enabled(conversation_recall.SWITCH))
            self.history=tk.Frame(self.frame,bg=BG)
            self.memory_page()
            self.projects_page=ProjectPanel(self)
            p=self.typing_page=tk.Frame(self.frame,bg=BG)
            label(p,'Test Codex typing',19,LIGHT,True).place(x=PAD,y=45)
            label(p,'Click inside an empty message box in Codex within 20 seconds. Leave the pointer there.',
                  15,LIGHT,wraplength=INNER).place(x=PAD,y=115,width=INNER,height=95)
            label(p,'GlidePilot will type “GlidePilot test” once and leave it unsent. Sharing stays off.',
                  14,MUTED,wraplength=INNER).place(x=PAD,y=225,width=INNER,height=90)
            Button(p,'Cancel test',self.escape,style='secondary').place(x=PAD,y=440)
        self.settings_page()
        self.editor_page()
        self.live_page()
        self.log_badge=label(self.home,'',11,WARN,True)
        self.log_badge.configure(anchor='e')
        self.log_badge.place(x=173,y=28,width=154)
        self.live_log_badge=label(self.live,'',11,WARN,True)
        self.live_log_badge.configure(anchor='e')
        self.live_log_badge.place(x=194,y=241,width=180)
        self.render_detail()
        self.shortcuts=[]
        # Real menu items are reachable by system Voice Control, VoiceOver and
        # switch access even when the custom canvas controls aren't exposed.
        self.old_menu=root.cget('menu')
        self.menu=tk.Menu(root,tearoff=False)
        self.session_menu=tk.Menu(self.menu,tearoff=False)
        self.menu.add_cascade(label='Session',menu=self.session_menu)
        self.session_menu.add_command(label='Start Sharing',command=self.start_sharing,accelerator=host.shortcut('Command-Shift-Return'))
        self.session_menu.add_command(label='End and Mute',command=self.end,accelerator='Escape',state='disabled')
        self.session_menu.add_separator()
        self.session_menu.add_command(label='Toggle Desktop Control',command=self.toggle_actions,accelerator=host.shortcut('Command-Shift-A'))
        self.time_menu=tk.Menu(self.session_menu,tearoff=False)
        for minutes,name in TIME_OPTIONS.items():
            self.time_menu.add_radiobutton(label=name,variable=self.minutes,value=minutes,
                                           command=lambda m=minutes:self.set_limit(m))
        self.session_menu.add_cascade(label='Session length',menu=self.time_menu)
        self.session_menu.add_command(label='Settings',command=self.preferences,accelerator=host.shortcut('Command-,'))
        self.session_menu.add_separator()
        self.session_menu.add_command(label='Start Local Navigation',command=lambda:self.start(False,local=True))
        self.model_menu=tk.Menu(self.session_menu,tearoff=False)
        choices={m:action_models.LABELS[m] for m in action_models.MENU_CHOICES}
        if self.backend.get() not in choices:choices[self.backend.get()]=self.backend.get()
        for model,name in choices.items():
            self.model_menu.add_radiobutton(label=name,value=model,variable=self.backend,command=self.choose_model)
        self.session_menu.add_cascade(label='Live action model' if host.WINDOWS else 'Intelligence model',
                                      menu=self.model_menu)
        self.session_menu.add_command(label='Custom instructions',command=self.edit_preferences)
        self.session_menu.add_checkbutton(label='Spoken responses',variable=self.spoken,
                                          command=self.apply_spoken,accelerator=host.shortcut('Command-Shift-R'))
        self.session_menu.add_checkbutton(label='Detailed local logs',variable=self.detailed,command=self.apply_detail)
        if not host.WINDOWS:
            self.session_menu.add_command(label='Stop recording',command=self.stop_clip,state='disabled')
            self.session_menu.add_checkbutton(label=task_memory.MENU,variable=self.remember,command=self.apply_memory)
            self.session_menu.add_checkbutton(label=conversation_recall.MENU,variable=self.search_history,
                                               command=self.apply_search)
            self.session_menu.add_command(label='Review task memory',command=self.review_memory)
            self.model_chat=tk.BooleanVar(value=local_flags.enabled(CHAT_SWITCH))
            self.session_menu.add_checkbutton(label=CHAT_MENU,variable=self.model_chat,command=self.apply_model_chat)
            self.quick=tk.BooleanVar(value=quick_decisions.enabled())
            self.session_menu.add_checkbutton(label=quick_decisions.MENU,variable=self.quick,command=self.apply_quick)
            self.session_menu.add_command(label=codex_test.MENU,command=self.test_codex)
            self.session_menu.add_command(label='Show Controls',command=lambda:self.restore_controls('menu'))
            self.demo_on=tk.BooleanVar(value=False)
            self.demo_corner=tk.StringVar(value=demo_panel.CORNERS[0])
            self.session_menu.add_checkbutton(label=demo_panel.MENU,variable=self.demo_on,command=self.apply_demo)
            corners=tk.Menu(self.session_menu,tearoff=False)
            self.session_menu.add_cascade(label='Demo corner',menu=corners)
            for name in demo_panel.CORNERS:
                corners.add_radiobutton(label=name,variable=self.demo_corner,value=name,command=self.move_demo)
            self.session_menu.add_command(label=demo_panel.TEST,command=self.test_demo)
            self.start_btn.configure(width=236)
            self.start_btn.effect(w=236)
            self.demo_btn=Button(self.home,'Demo mode',self.toggle_demo,104,48,style='secondary')
            self.demo_btn.place(x=PAD+246,y=442)
        if not host.WINDOWS:
            from mcp_panel import MENU
            self.session_menu.add_command(label=MENU,command=self.start_agent)
            self.spend_alert=tk.BooleanVar(value=local_flags.enabled(live_cost.ALERT_FILE))
            self.session_menu.add_checkbutton(label=live_cost.ALERT_MENU,variable=self.spend_alert,
                                              command=self.apply_spend_alert)
        self.session_menu.add_command(label='Mute microphone',command=self.toggle_mic,state='disabled')
        self.mute_index=self.session_menu.index('end')
        self.session_menu.add_command(label='All displays included',state='disabled')
        self.show_time_limit()
        root.configure(menu=self.menu)
        seq=host.shortcut('<Command-Shift-Return>')
        self.shortcuts.append((seq,root.bind(seq,lambda e:self.start_sharing() or 'break',add='+')))
        for key,cmd in [('M',self.ask_mic),('A',self.toggle_actions),('R',self.toggle_spoken),('comma',self.preferences)]:
            for seq in (['<Command-comma>'] if key=='comma' else [f'<Command-Shift-{key}>',f'<Command-Shift-{key.lower()}>']):
                seq=host.shortcut(seq)
                code=root.bind(seq,lambda e,fn=cmd:fn() or 'break',add='+')
                self.shortcuts.append((seq,code))
        self.devices()
        if host.WINDOWS:
            from winpilot.settings import read_key
            if not self.key.get():
                self.key.insert(0,read_key())
            self.save_key_btn=Button(self.settings,'Save key',self.store_key,94,35,style='secondary')
            self.save_key_btn.place(x=PAD+256,y=85)
            self.key.place_configure(width=246)
            self.key_note.configure(text='Key loaded. Clear and save to forget.' if self.key.get() else 'Save key uses Windows Credential Manager.')
        else: self.key_note.configure(text='Key loaded for this session.' if self.key.get() else 'Open GlidePilot Start to load your saved key.')
        self.switch(self.home)
        self.timer=root.after(80,self.poll)

    def store_key(self):
        from winpilot.settings import write_key
        try:
            write_key(self.key.get().strip())
        except Exception:
            self.key_note.configure(text='Windows could not update the saved key.',fg=WARN)
        else:
            self.key_note.configure(text='Saved in Windows Credential Manager.' if self.key.get().strip() else 'Removed the saved key.',fg=MINT)

    def header(self,page,live=False):
        brand(page).place(x=PAD-2,y=19)
        label(page,'GlidePilot',18,LIGHT,True).place(x=PAD+37,y=23)
        if live:
            self.clock=label(page,'Connecting…',12,MUTED)
            self.clock.configure(anchor='e')
            self.clock.place(x=158,y=26,width=142)
            self.cost=label(page,'',12,MINT,True)
            self.cost.configure(anchor='e')
            self.cost.place(x=303,y=26,width=WIDTH-PAD-303)
        else:
            self.gear=Button(page,'Settings',self.preferences,36,36,icon='gear',style='icon')
            self.gear.place(x=WIDTH-PAD-36,y=17)

    def settings_page(self):
        p=self.settings
        self.back=Button(p,'Back',lambda:self.switch(self.home),34,34,icon='back',style='icon')
        self.back.place(x=PAD,y=18)
        label(p,'Settings',19,LIGHT,True).place(x=PAD+48,y=22)
        label(p,f'{app_version.VERSION} · {app_version.WINDOWS_BUILD if host.WINDOWS else app_version.MAC_BUILD}',12,MUTED).place(x=WIDTH-PAD-67,y=28)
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
        label(p,'Session length',13,LIGHT,True).place(x=PAD,y=219)
        self.limits={}
        x=PAD
        for (minutes,name),width in zip(TIME_OPTIONS.items(),(66,74,74,118)):
            button=Button(p,name,lambda m=minutes:self.set_limit(m),width,34,style='secondary')
            button.place(x=x,y=241)
            self.limits[minutes]=button
            x+=width+6
        self.time_note=label(p,'',12,MUTED)
        self.time_note.place(x=PAD,y=280,width=INNER)
        self.personalize=Button(p,'Custom instructions',self.edit_preferences,INNER if host.WINDOWS else 206,tail='next')
        if not host.WINDOWS:
            self.memory_button=Button(p,'Memory',self.review_memory,134,style='secondary')
            self.memory_button.place(x=PAD+216,y=302)
            self.render_memory()
        self.personalize.place(x=PAD,y=302)
        self.permission=Button(p,'Allow microphone',self.ask_mic,INNER if host.WINDOWS else 234,
                               icon='mic' if host.WINDOWS else '',tail='next')
        self.permission.place(x=PAD,y=348)
        self.logs=Button(p,'Show logs',self.show_logs,INNER if host.WINDOWS else 106,
                         icon='logs' if host.WINDOWS else '',tail='next' if host.WINDOWS else '',
                         style='row' if host.WINDOWS else 'secondary')
        self.logs.place(x=PAD if host.WINDOWS else PAD+244,y=394 if host.WINDOWS else 348)
        self.detail_switch=Button(p,'Detailed local logs',self.toggle_detail,tail='switch')
        self.detail_switch.place(x=PAD,y=440 if host.WINDOWS else 392)
        self.logstate=label(p,'',11,MUTED,wraplength=INNER)
        self.logstate.place(x=PAD,y=482 if host.WINDOWS else 433,width=INNER,height=20)
        if not host.WINDOWS:
            self.mcp_switch=Button(p,'MCP · Auto-approve until quit',lambda:self.start_agent(auto=True),
                                   height=34,tail='switch')
            self.mcp_switch.place(x=PAD,y=453)
            label(p,'Any app running as you can control this Mac.',11,WARN).place(
                x=PAD,y=487,width=INNER,height=16)
        self.advanced=Button(p,'ChatGPT and local voice',self.previous,tail='next')
        self.advanced.place(x=PAD,y=503)

    def memory_page(self):
        p=self.history
        Button(p,'Back',lambda:self.switch(self.settings),34,34,icon='back',style='icon').place(x=PAD,y=18)
        label(p,'Task memory',19,LIGHT,True).place(x=PAD+48,y=22)
        self.memory_switch=Button(p,task_memory.MENU,self.toggle_memory,tail='switch')
        self.memory_switch.place(x=PAD,y=67)
        self.search_switch=Button(p,conversation_recall.MENU,self.toggle_search,tail='switch')
        self.search_switch.place(x=PAD,y=114)
        self.memory_note=label(p,'Live shares up to 50 notes with OpenAI. Search also shares matching excerpts from detailed logs on request. Both require task memory.',
                               12,MUTED,wraplength=INNER)
        self.memory_note.place(x=PAD,y=160,width=INNER,height=62)
        self.memory_status=label(p,'',12,MINT,True)
        self.memory_status.place(x=PAD,y=227,width=INNER)
        box=tk.Frame(p,bg=PANEL)
        box.place(x=PAD,y=251,width=INNER,height=224)
        field=self.memory_text=tk.Text(box,font=font(14),wrap='word',relief='flat',state='disabled',
            bg=PANEL,fg=LIGHT,padx=12,pady=10,spacing2=2,highlightthickness=0)
        scroll=tk.Scrollbar(box,command=field.yview,takefocus=False)
        field.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        field.pack(fill='both',expand=True)
        field.bind('<Tab>',lambda e:self.clear_button.focus_set() or 'break')
        self.clear_button=Button(p,'Clear task memory',self.clear_memory,195,style='secondary')
        self.clear_button.place(x=PAD,y=493)
        self.projects_button=Button(p,'Projects',lambda:self.projects_page.open(),145,style='secondary')
        self.projects_button.place(x=PAD+205,y=493)

    def render_memory(self):
        on=self.remember.get()
        self.memory_switch.effect(on=on)
        self.search_switch.effect(on=self.search_history.get())
        self.memory_button.effect(text='Memory '+('on' if on else 'off'))
        self.privacy.configure(text='OpenAI gets screens, speech, files, prefs and memory.' if on else
                               'OpenAI gets screens, speech, file results and prefs.')

    def toggle_search(self):
        if self.stop:return
        self.search_history.set(not self.search_history.get())
        self.apply_search()

    def apply_search(self):
        if self.stop:return
        try:
            local_flags.save(conversation_recall.SWITCH,self.search_history.get())
        except OSError:
            self.search_history.set(local_flags.enabled(conversation_recall.SWITCH))
            self.review_memory()
            self.memory_status.configure(text='Could not save search preference.',fg=WARN)
        self.render_memory()

    def toggle_memory(self):
        if self.stop:return
        self.remember.set(not self.remember.get())
        self.apply_memory()

    def apply_memory(self):
        if self.stop:return
        try:
            local_flags.save(task_memory.SWITCH,self.remember.get())
        except OSError:
            self.remember.set(task_memory.enabled())
            self.review_memory()
            self.memory_status.configure(text='Could not save the memory setting.',fg=WARN)
        self.render_memory()

    def review_memory(self):
        if self.stop or self.page is self.editor:return
        self.switch(self.history)
        try:
            rows=task_memory.load()
            text='\n\n'.join(r['when']+'  ·  '+r['status']+'\n'+r['note'] for r in reversed(rows))
            self.memory_status.configure(text=f'{len(rows)} of {task_memory.LIMIT} tasks · Newest first',fg=MINT)
        except (ValueError,OSError):
            self.memory_status.configure(text='Task memory unavailable',fg=WARN)
            text='Check file permissions or clear the saved notes.'
        self.memory_text.configure(state='normal')
        self.memory_text.delete('1.0','end')
        self.memory_text.insert('1.0',text or 'No tasks saved yet.')
        self.memory_text.yview_moveto(0)
        self.memory_text.configure(state='disabled')
        self.memory_switch.focus_set()

    def clear_memory(self):
        if self.stop or self.page is not self.history:return
        from tkinter import messagebox
        if not messagebox.askyesno('Clear task memory?', 'Permanently remove all saved task summaries from this Mac? Detailed logs are separate.',parent=self.win,default='no'):return
        try:
            task_memory.History.clear()
        except OSError:
            self.memory_status.configure(text='Unable to clear task memory.',fg=WARN)
            return
        self.review_memory()

    def editor_page(self):
        p=self.editor
        label(p,'Custom instructions',20,LIGHT,True).place(x=PAD,y=22)
        label(p,'Tell GlidePilot who you mean by a nickname or which apps you prefer.',
              14,MUTED,wraplength=INNER).place(x=PAD,y=61,width=INNER,height=46)
        box=tk.Frame(p,bg=PANEL)
        box.place(x=PAD,y=119,width=INNER,height=236)
        field=self.instructions=tk.Text(box,font=font(15),wrap='word',undo=True,relief='flat',
            bg=PANEL,fg=LIGHT,insertbackground=MINT,padx=12,pady=10,spacing2=3,
            highlightthickness=1,highlightbackground=LINE,highlightcolor=MINT,takefocus=True)
        scroll=tk.Scrollbar(box,command=field.yview,takefocus=False)
        field.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        field.pack(fill='both',expand=True)
        field.bind('<<Modified>>',self.update_count)
        self.count=label(p,'',12,MUTED)
        self.count.place(x=PAD,y=362,width=INNER)
        label(p,'Saved locally. Shared with OpenAI every Live session. Leave out passwords and API keys.',
              12,MUTED,wraplength=INNER).place(x=PAD,y=387,width=INNER,height=38)
        self.save_button=Button(p,'Save',self.save_preferences,174,44,style='start')
        self.save_button.place(x=PAD+176,y=437)
        self.cancel_button=Button(p,'Cancel',self.cancel_preferences,166,44,style='secondary')
        self.cancel_button.place(x=PAD,y=437)
        field.bind('<Tab>',lambda e:self.save_button.focus_set() or 'break')
        field.bind('<Shift-Tab>',lambda e:self.cancel_button.focus_set() or 'break')
        for widget in (field,self.cancel_button,self.save_button):
            widget.bind(host.shortcut('<Command-s>'),lambda e:self.save_preferences() or 'break')

    def update_count(self,event=None):
        field=self.instructions
        if event and not field.edit_modified():return
        field.edit_modified(False)
        n=len(field.get('1.0','end-1c'))
        self.count.configure(text=f'{n:,} / {instructions.MAX_CHARS:,} characters',
                             fg=WARN if n>instructions.MAX_CHARS else MUTED)

    def edit_preferences(self):
        if self.stop or self.page is self.editor:return
        try:
            text=instructions.load()
        except (OSError,ValueError):
            self.switch(self.home)
            self.notice_text('Could not read your custom instructions on this computer.',True)
            return
        self.switch(self.editor)
        self.instructions.insert('1.0',text)
        self.instructions.edit_reset()
        self.update_count()
        self.instructions.focus_set()

    def cancel_preferences(self):
        self.instructions.delete('1.0','end')
        self.instructions.edit_reset()
        self.switch(self.settings)
        self.personalize.focus_set()

    def save_preferences(self):
        if self.page is not self.editor:return
        text=self.instructions.get('1.0','end-1c')
        try:
            instructions.save(text)
        except ValueError:
            self.count.configure(text=f'Use up to {instructions.MAX_CHARS:,} valid characters.',fg=WARN)
            return
        except OSError:
            self.count.configure(text='Could not save on this computer. Try again.',fg=WARN)
            return
        self.cancel_preferences()
        self.notice_text('Custom instructions saved.' if text.strip() else 'Custom instructions cleared.')
        self.personalize.effect(text='Custom instructions  ·  Saved' if text.strip() else 'Custom instructions')


    def live_page(self):
        p=self.live
        self.state=label(p,'Connecting…',19,LIGHT,True,wraplength=INNER)
        self.state.place(x=PAD,y=69,width=INNER,height=43)
        self.level=tk.Canvas(p,width=100,height=38,bg=BG,highlightthickness=0,bd=0)
        self.meter=[self.level.create_line(x,18,x,20,width=3,fill=MINT,capstyle='round') for x in range(5,99,6)]
        self.levels=[0.0]*len(self.meter)
        self.details=label(p,'',12,MUTED)
        self.details.place(x=PAD,y=114,width=INNER)
        self.fees=label(p,'',11,MUTED)
        self.fees.place(x=PAD,y=133,width=INNER)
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
        self.live_speech=Button(p,'Spoken responses',self.toggle_spoken,height=42,icon='speaker',tail='switch')
        self.render_spoken()
        self.mute_btn=Button(p,'Mute mic',self.toggle_mic,160,48,style='secondary',icon='mic')
        self.mute_badge=label(p,'Mic muted',13,WARN,True)
        self.stop_btn=Button(p,'End & mute',self.end,INNER-170,48,style='stop',icon='stop')
        self.stop_btn.place(x=PAD+170,y=484)

        if not host.WINDOWS:
            self.review_box=tk.Frame(p,bg=PANEL)
            self.review_label=label(self.review_box,'',14,LIGHT,wraplength=INNER-24,bg=PANEL)
            self.review_label.place(x=12,y=6,width=INNER-24,height=112)
            self.decline=Button(self.review_box,'Cancel',lambda:self.answer_review(False),122,42,style='secondary')
            self.decline.place(x=12,y=126)
            self.accept=Button(self.review_box,'Confirm',lambda:self.answer_review(True),192,42,style='start')
            self.accept.place(x=146,y=126)
            self.stop_video=Button(p,'Stop recording',self.stop_clip,164,40,style='stop')
            self.recording_label=label(p,'',12,WARN,True,wraplength=174)
            self.recording_label.configure(anchor='w')

    def toggle_demo(self):
        self.demo_on.set(not self.demo_on.get())
        self.apply_demo()

    def apply_demo(self):
        if self.rehearsing:
            self.demo_on.set(True)
            return
        if not self.demo_on.get() and self.demo:
            self.demo.close()
            self.demo=None
        if self.demo_on.get() and not self.demo:
            try:
                self.demo=demo_panel.DemoPanel(self.demo_corner.get())
            except Exception as exc:
                self.demo_failed(exc)
                return
        self.demo_btn.effect(text='Demo on' if self.demo else 'Demo mode',
                             style='start' if self.demo else 'secondary')
        self.log('demo.enabled',enabled=bool(self.demo))
        if self.demo:
            self.restore_controls('menu',self.demo.did)
            self.notice_text('Demo on · Built-in display · Captions visible')
        else:self.notice_text()

    def move_demo(self):
        if self.demo:
            self.demo.corner=self.demo_corner.get()
            self.update_demo(True)

    def demo_failed(self,exc):
        self.log('demo.error',exc=exc)
        if self.demo:
            self.demo.close()
            self.demo=None
        self.demo_on.set(False)
        self.demo_btn.effect(text='Demo mode',style='secondary')
        message='Demo unavailable. Check the built-in display.'
        if self.stop:
            if self.rehearsing:self.end()
            self.action.configure(text=message,fg=WARN)
        else:self.notice_text(message,True)

    def update_demo(self,force=False):
        if not self.demo:return
        try:
            if self.demo.maintain(force):
                self.log('demo.restored',display_id=self.demo.did)
            if not self.stop:
                self.demo.render('Muted',0,'','','Built-in display',False)
                return
            if self.rehearsing:
                self.demo.render('Offline test  ·  Mic off',0,'','',
                                 'Recording built-in display' if self.clip_name else 'Waiting for confirmation',
                                 bool(self.clip_name))
                if self.clip_name:self.demo.publish()
                return
            muted=bool(self.mute_badge.place_info())
            level=self.source.mic.level if self.source and not muted else 0
            self.demo.render('Mic muted' if muted else self.state['text'],level,
                             self.heard['text'],self.answer['text'],self.action['text'],bool(self.clip_name))
            if self.clip_name and getattr(self.source,'demo_layer',None) is self.demo.video:
                self.demo.publish()
        except Exception as exc:self.demo_failed(exc)

    def test_demo(self):
        if self.stop or self.typing_cancel or self.page is not self.home:return
        import Quartz as q
        if not q.CGPreflightScreenCaptureAccess():
            self.notice_text('Allow screen recording and reopen GlidePilot.',True)
            return
        if not self.demo:self.toggle_demo()
        if not self.demo:return
        try:
            driver=self.p.mac_driver()
            scope=DesktopMap(driver.displays())
        except Exception:
            self.notice_text('Display unavailable.',True)
            return
        from types import SimpleNamespace
        did=self.demo.did
        self.stop=stop=threading.Event()
        self.log=diagnostics.Journal('probe',control=False,test=True,detailed=False)
        self.testing=self.rehearsing=True
        self.local=False
        self.lock(True)
        self.session_menu.entryconfigure(demo_panel.MENU,state='disabled')
        self.state.configure(text='Local demo test')
        self.details.configure(text='Built-in display · Video only · Up to 45 seconds')
        self.fees.configure(text='No sharing, microphone or API charges')
        self.clock.configure(text='Offline')
        self.cost.configure(text='')
        def report(k,v):self.events.put((k,v))
        self.source=s=SimpleNamespace(driver=driver,did=scope,stop=stop,closed=False,
            actions=True,report=report,log=self.log,cancel=threading.Event(),mic=SimpleNamespace(level=0))
        s.approve=lambda kind,w,valid:window_recording.request(s,kind,w,valid)
        s.recording=rec=window_recording.Recorder(s)
        def run():
            try:
                result=rec.rehearsal(did,lambda:not stop.is_set())
                if rec.thread is None:
                    report('blocked',result)
                    return
                rec.thread.join(45)
            except Exception as exc:
                s.log('demo.error',exc=exc)
                report('blocked','Could not run the local recording test.')
            finally:
                rec.finish()
                report('done',None)
        threading.Thread(target=run,daemon=True).start()

    def restore_controls(self,reason,avoid=None,retry=True):
        if self.p.stream is not self:return
        if host.WINDOWS:
            self.win.lift()
            return
        import panel_recovery
        if self.demo:
            self.update_demo(True)
            if self.demo and avoid is None:avoid=self.demo.did
        try:
            did,ready=panel_recovery.restore(self.win,self.p.top.get(),reason in ('dock','menu'),avoid)
        except Exception as exc:
            self.log('panel.restore',reason=reason,ready=False,exc=exc)
            self.win.deiconify()
            self.win.lift()
        else:
            self.log('panel.restore',reason=reason,display_id=did,ready=ready)
            if ready:return
        if retry:
            self.win.after(250,lambda:self.restore_controls(reason,avoid,False))

    def show_review(self,review):
        if self.review or not self.stop or self.stop.is_set() or review.done.is_set() or self.page is not self.live:
            review.answer(False)
            return
        self.review=review
        w=review.target
        target=w.label if review.kind=='record_display' else f'{w.name[:28]} · {w.ref} · Display {w.display[0]}'
        if review.kind=='record':
            note='Record this window, including tab changes? Video only. Saved in Movies/GlidePilot. Ends when sharing stops.'
            action='Start recording'
        elif review.kind=='record_display':
            note='Record this entire display, including notifications and private windows? Video only. Saved in Movies/GlidePilot.'
            action='Start recording'
        else:
            note='This editor reports text. It may be a suggestion or a real draft. Allow replacement once in the checked conversation?'
            action='Replace once'
        if review.kind=='record_display' and self.demo and w.display[0]==self.demo.did:
            note='Record this whole display with GlidePilot captions, alerts and private windows? Video only. Saved in Movies/GlidePilot.'
        self.review_label.configure(text=target+'\n'+note)
        self.accept.effect(text=action)
        self.review_box.place(x=PAD,y=157,width=INNER,height=181)
        self.review_box.lift()
        self.decline.focus_set()
        self.restore_controls('review',w.display[0])

    def answer_review(self,approved):
        if self.review is None:return
        review,self.review=self.review,None
        self.review_box.place_forget()
        if approved and review.kind=='record_display' and self.source:
            self.source.demo_layer=None
            if self.demo and review.target.display[0]==self.demo.did:
                try:self.source.demo_layer=self.demo.publish()
                except Exception as exc:
                    approved=False
                    self.demo_failed(exc)
        review.answer(approved and self.stop is not None and not self.stop.is_set())

    def show_recording(self,name):
        if host.WINDOWS:return
        self.clip_name=name
        self.session_menu.entryconfigure('Stop recording',state='normal' if name else 'disabled')
        if name:
            self.action.place_forget()
            self.recording_label.configure(text='● Recording · Video only\n'+name[:25])
            self.recording_label.place(x=PAD,y=349,width=174,height=67)
            self.stop_video.place(x=PAD+186,y=362)
        else:
            self.recording_label.place_forget()
            self.stop_video.place_forget()
            self.action.place(x=PAD,y=346,width=INNER,height=72)

    def stop_clip(self):
        if self.source and self.source.recording:
            self.source.recording.stop_now()
            self.recording_label.configure(text='Saving recording…')

    def test_codex(self):
        if self.stop or self.typing_cancel or self.page is not self.home:return
        if not self.actions.get():
            self.notice_text('Enable Control my Mac to test typing while muted.',True)
            return
        from tkinter import messagebox
        if not messagebox.askokcancel('Test Codex typing',
                'After clicking OK, click an empty Codex message box within 20 seconds. '
                'GlidePilot will type “GlidePilot test” once. Nothing will be sent. '
                'Sharing stays off.',parent=self.win,default='cancel'):return
        if self.stop or self.page is not self.home or not self.actions.get():return
        driver=self.p.mac_driver()
        cancel=self.typing_cancel=threading.Event()
        self.switch(self.typing_page)
        log=diagnostics.Journal('codex_test')
        def worker():
            try:
                msg=codex_test.wait_for_click(driver,cancel,log)
                log('chat.test',ready=msg.startswith('Verified'))
            except Exception as exc:
                log('chat.test',ready=False,exc=exc)
                msg='Typing test stopped. Inspect Codex before retrying.'
            finally:log('log.end',state='finished')
            self.events.put(('typing_result',(cancel,msg)))
        threading.Thread(target=worker,daemon=True).start()

    def cancel_typing(self):
        if self.typing_cancel:
            self.typing_cancel.set()
            self.typing_cancel=None

    def switch(self,page):
        if self.agent:return
        if page is not self.typing_page:self.cancel_typing()
        if self.history is not None and self.page is self.history:
            self.memory_text.configure(state='normal')
            self.memory_text.delete('1.0','end')
            self.memory_text.configure(state='disabled')
        if self.projects_page is not None and self.page is self.projects_page.frame:
            self.projects_page.hide()
        if self.page: self.page.place_forget()
        self.page=page
        page.place(x=0,y=0,relwidth=1,relheight=1)
        page.focus_set()
        self.session_menu.entryconfigure(0,state='normal' if page is self.home and self.stop is None else 'disabled')
        self.session_menu.entryconfigure(1,state='normal' if self.stop is not None else 'disabled')
        for idx in (3,4,5,7,8,9):
            self.session_menu.entryconfigure(idx,state='disabled' if self.stop is not None or page is self.editor else 'normal')
        if not host.WINDOWS:
            self.session_menu.entryconfigure('MCP Server',state='normal' if page is self.home and not self.stop else 'disabled')
            self.session_menu.entryconfigure(demo_panel.TEST,state='normal' if page is self.home and not self.stop else 'disabled')
            self.session_menu.entryconfigure(codex_test.MENU,state='normal' if page is self.home and not self.stop else 'disabled')
            for item in (live_cost.ALERT_MENU,task_memory.MENU,conversation_recall.MENU,'Review task memory'):
                self.session_menu.entryconfigure(item,state='disabled' if self.stop or page is self.editor else 'normal')
            self.session_menu.entryconfigure(CHAT_MENU,state='disabled' if self.stop is not None else 'normal')
            self.session_menu.entryconfigure(quick_decisions.MENU,state='disabled' if self.stop is not None else 'normal')
        self.session_menu.entryconfigure('Spoken responses',state='normal' if self.can_toggle_spoken() else 'disabled')
        self.session_menu.entryconfigure('Detailed local logs',state='disabled' if self.stop and self.testing else 'normal')
        if page is self.home: self.hint()
        if page is self.settings:
            self.permission.effect(text='Microphone privacy settings' if host.WINDOWS else 'Microphone access enabled' if not self.permission_needed() else 'Allow microphone')
    def start_agent(self, *, auto=False):
        if host.WINDOWS or self.stop or self.agent or self.typing_cancel:return
        if self.page is not (self.settings if auto else self.home):return
        from mcp_panel import AgentPanel
        driver=self.p.mac_driver()
        if not all(driver.permissions()):
            if auto:self.switch(self.home)
            self.notice_text('MCP needs screen access and full Mac control.',True)
            return
        agent=AgentPanel(self,driver,auto=auto)
        try:
            agent.start()
        except Exception:
            agent.stop()
            agent.dispose()
            self.win.configure(menu=self.menu)
            self.switch(self.home)
            self.notice_text('Cannot open the local MCP server. Check for another session.',True)
            return
        self.agent=agent
        self.mcp_switch.effect(on=auto)

    def start_sharing(self):
        if self.stop is None and self.page is self.home:
            self.start(False)

    def preferences(self):
        if self.page is self.editor:return
        if not self.stop: self.switch(self.settings if self.page is self.home else self.home)
    def previous(self):
        if self.stop: return
        self.close()
        if not self.p.compact:
            self.p.toggle_compact()
            self.p.full_geometry='1100x750'
    def escape(self):
        if self.agent:return self.agent.stop()
        if self.stop: self.end()
        elif self.typing_cancel:self.switch(self.home)
        elif self.page is self.editor: self.cancel_preferences()
        elif self.projects_page is not None and self.page is self.projects_page.frame:self.review_memory()
        elif self.page is self.history:self.switch(self.settings)
        elif self.page is self.settings: self.switch(self.home)
    def hint(self):
        if self.stop: return
        self.tools.effect(on=self.actions.get())
        if not host.WINDOWS:
            mode='with control' if self.actions.get() else 'view only'
            self.start_btn.effect(text='Start sharing · '+mode)
            self.session_menu.entryconfigure(0,label='Start Sharing · '+mode)
        if self.actions.get():
            hint=('Model can replace and send chats directly.' if not host.WINDOWS and self.model_chat.get()
                  else 'Nearby speech can control apps without prompts.')
        else: hint='Ask about your screen. Desktop control is off.'
        if not self.key.get().strip(): hint='Add your API key in Settings to get started.'
        if self.mic.current()<0 or not self.screens: hint='No input available. Refresh devices in Settings.'
        self.stats.configure(text=self.notice or hint,fg=WARN if self.problem else MUTED)
    def notice_text(self,value='',warning=False):
        self.notice,self.problem=value,warning
        self.hint()
    def apply_model_chat(self):
        try:local_flags.save(CHAT_SWITCH,self.model_chat.get())
        except OSError:
            self.model_chat.set(local_flags.enabled(CHAT_SWITCH))
            self.notice_text('Could not save chat control preference.',True)
            return
        self.notice_text()

    def apply_quick(self):
        try:local_flags.save(quick_decisions.DISABLED,not self.quick.get())
        except OSError:
            self.notice_text('Quick decisions changed for this launch only. Could not save preference.',True)

    def apply_spend_alert(self):
        try:local_flags.save(live_cost.ALERT_FILE,self.spend_alert.get())
        except OSError:
            self.spend_alert.set(local_flags.enabled(live_cost.ALERT_FILE))
            self.notice_text('Could not save spending alert.',True)

    def choose_model(self,model=None):
        if self.stop is not None:return
        if model is not None:self.backend.set(model)
        model=self.backend.get()
        if model in action_models.MENU_CHOICES:
            try:action_models.save(model)
            except OSError:
                self.notice_text('Model selected for this session only. Could not save the preference.',True)
        self.show_time_limit()

    def show_time_limit(self):
        minutes=self.minutes.get()
        for value,button in self.limits.items():
            button.effect(style='start' if value==minutes else 'secondary')
        rate=video_cost(60)+'/min'
        estimate=video_cost(minutes*60) if minutes else rate
        self.time_note.configure(text=f'Live video ≈ {estimate} · Model and tools extra',fg=MUTED if minutes else WARN)
        selected=self.backend.get()
        for value,button in self.model_buttons.items():
            button.effect(style='start' if value==selected else 'secondary')
        model=action_models.short_name(selected) if host.WINDOWS else action_models.LABELS.get(selected,'Custom')
        self.billing.configure(text=f'{TIME_OPTIONS[minutes]} · {rate} + {model} and tools',fg=MUTED if minutes else WARN)

    def set_limit(self,minutes):
        if self.stop is not None:return
        timer_preference(minutes)
        self.minutes.set(minutes)
        self.show_time_limit()

    def render_detail(self):
        on=self.detailed.get()
        self.detail_switch.effect(on=on)
        self.logstate.configure(text='Saves speech as text, typed text, paths and tool results.' if on
                                else 'Only timing, counts and diagnostic categories are saved.',fg=WARN if on else MUTED)
        self.log_badge.configure(text='Detailed logs on' if on else '')
        self.live_log_badge.configure(text='Detailed logs on' if on and not getattr(self,'testing',False) else '')

    def toggle_detail(self):
        self.detailed.set(not self.detailed.get())
        self.apply_detail()

    def apply_detail(self):
        on=self.detailed.get()
        if self.stop and isinstance(self.log,diagnostics.Journal):
            self.log.set_detail(on)
        self.render_detail()
        try:
            log_details.save(on)
        except OSError:
            message='Log choice not saved. Check it next launch.'
            self.logstate.configure(text=message,fg=WARN)
            if self.stop:self.live_log_badge.configure(text='Log choice not saved',fg=WARN)
            elif self.page is self.home:self.notice_text(message,True)
        else:
            if on and self.page is self.home:self.notice_text('Logs include private speech, typed text and paths.',True)
            elif self.page is self.home:self.notice_text()

    def can_toggle_spoken(self):
        return self.page is not self.editor and (self.stop is None or not (self.testing or self.local))

    def render_spoken(self,failed=False):
        self.speech_switch.effect(on=self.spoken.get())
        self.live_speech.effect(on=self.spoken.get(),text='Output unavailable · Retry' if failed else 'Spoken responses')

    def toggle_spoken(self):
        if self.can_toggle_spoken():
            self.spoken.set(not self.spoken.get())
            self.apply_spoken()

    def apply_spoken(self,failed=False):
        on=self.spoken.get()
        if self.source is not None and not failed:
            self.source.speaker.enable(on)
            self.log("speaker.setting",enabled=on)
        self.render_spoken(failed)
        try:
            reply_audio.save(on)
        except OSError:
            message='Could not save spoken responses. Check the switch next launch.'
            if self.stop is None: self.notice_text(message,True)
            else: self.fees.configure(text='Could not save audio choice for next launch.',fg=WARN)
        else:
            if self.stop is None:
                self.notice_text('Use headphones to keep replies out of your mic.' if on else '')

    def toggle_actions(self):
        if self.typing_cancel:self.switch(self.home)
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
            self.inputs=[(i,host.microphone_name(d)) for i,d in enumerate(sd.query_devices()) if d['max_input_channels']>0]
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
    def show_status(self,title):
        self.live_status=title
        muted=bool(self.mute_badge.place_info())
        if muted and title=='Listening':
            title='Local navigation' if self.local else 'Sharing'
        self.state.configure(text=title)
        if title in ('Listening','Working','Local navigation') and not muted:
            self.level.place(x=WIDTH-PAD-100,y=77)
        else:
            self.level.place_forget()

    def render_mic(self,muted):
        self.mute_btn.effect(text='Unmute mic' if muted else 'Mute mic',
                             style='start' if muted else 'secondary')
        self.session_menu.entryconfigure(self.mute_index,label='Unmute microphone' if muted else 'Mute microphone',
            state='normal' if self.stop and not self.testing and not self.stop.is_set() else 'disabled')
        if muted:
            self.levels=[0.0]*len(self.meter)
            self.mute_badge.place(x=WIDTH-PAD-100,y=77,width=100,height=38)
            self.mute_badge.lift()
        else:
            self.mute_badge.place_forget()
        self.show_status(self.live_status)

    def toggle_mic(self):
        if self.testing or not self.source or not self.stop or self.stop.is_set():return
        mic=self.source.mic
        mic.set_muted(not mic.muted)
        self.render_mic(mic.muted)

    def lock(self,busy):
        self.live_status='Connecting…'
        self.render_mic(False)
        if busy:
            self.clip_result=''
            self.summary=''
            for text in (self.heard,self.answer,self.action):text.configure(text='')
            self.warning=False
            self.level.place_forget()
            self.levels=[0.0]*len(self.meter)
            self.clock.configure(text='Connecting…')
            self.session_limit=27 if self.testing else (self.minutes.get()*60 or None)
            self.elapsed=self.session_limit is None
            self.estimate_partial=None
            self.cost.configure(text='$0.00' if self.local else '≈$0.00')
            mode='Live control' if self.actions.get() else 'View only'
            if self.local: mode='On-device only'
            detail=('Generated media only' if self.testing else mode+' · '+TIME_OPTIONS[self.minutes.get()])
            if not self.local and not self.testing and self.actions.get():
                self.live_detail=detail
                detail+=' · '+action_models.short_name(self.backend.get())
            self.details.configure(text=detail)
            self.render_spoken()
            self.render_detail()
            if self.testing or self.local:
                self.live_speech.place_forget()
            else:
                self.live_speech.place(x=PAD,y=430)
            self.fees.configure(fg=MUTED,text='No API charges' if self.local else 'Est. video cost · Model and tool charges extra')
            if self.testing:
                self.mute_btn.place_forget()
            else:
                self.mute_btn.place(x=PAD,y=484)
            width=INNER if self.testing else INNER-170
            self.stop_btn.configure(width=width)
            self.stop_btn.effect(w=width,text='End test' if self.testing else 'End & mute')
            self.stop_btn.place(x=WIDTH-PAD-width,y=484)
            self.switch(self.live)
        else:
            self.switch(self.home)
            text=' '.join(self.summary.split())
            if not self.testing and not self.warning:
                text='Microphone muted.' if self.local else 'Muted · Video '+self.cost['text']+' + model and tools'
                if getattr(self,'estimate_partial',None) is not None:
                    text=('Muted · '+('Partial ' if self.estimate_partial else '')+
                          'estimate '+self.cost['text']+' · Tools and Decisions extra')
            if len(text)>78: text=text[:75]+'…'
            if self.clip_result and not self.warning:
                text='Clip saved in Movies/GlidePilot.' if self.clip_result.startswith('Verified') else 'Could not verify a saved clip.'
            self.notice_text(text or ('Test ended' if self.testing else 'Sharing ended'),self.warning)

    def show_logs(self):
        import subprocess
        directory=diagnostics.DIRECTORY
        try:
            if not directory.is_dir() or directory.is_symlink(): raise OSError
            if host.WINDOWS:
                os.startfile(directory)
                return
            args=['-R',str(self.log.path)] if isinstance(self.log,diagnostics.Journal) and self.log.path.exists() else [str(directory)]
            subprocess.Popen(['/usr/bin/open',*args],env={'PATH':'/usr/bin:/bin'})
        except OSError as exc:
            self.log('logs.open_error',exc=exc)
            self.logstate.configure(text='Cannot open local logs',fg='#ffcf83')

    def permission_needed(self):
        if host.WINDOWS:return False
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
        return AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)!=3

    def ask_mic(self):
        if host.WINDOWS:
            if not self.stop:os.startfile('ms-settings:privacy-microphone')
            return
        if self.stop: return
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
        if AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)==0:
            events=self.events
            AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio,lambda ok:events.put(('mic_grant',bool(ok))))
        else:
            self.events.put(('mic_grant',not self.permission_needed()))

    def start(self,test,*,local=False):
        if self.agent:return
        if self.stop or self.typing_cancel:return
        if self.page is self.editor:return
        if local and (test or not self.actions.get()):
            self.switch(self.home)
            self.notice_text(f'Enable {host.CONTROL} for local navigation.',True)
            return
        self.local=local
        key='' if local else self.key.get().strip()
        log=self.log=diagnostics.Journal('local' if local else 'probe' if test else 'stream',
            control=self.actions.get(),test=test,detailed=self.detailed.get(),secret=key)
        self.logs.effect(text='Show logs  ·  '+log.id)
        def reject(reason):
            log('preflight.blocked',reason=reason)
            log('log.end',state='blocked')
        if not key and not local:
            reject('no_key')
            self.switch(self.settings)
            self.key_note.configure(text='Enter your OpenAI project API key.',fg=WARN)
            self.key.focus_set()
            return
        try:
            preferences='' if test or local else instructions.load()
        except (OSError,ValueError):
            reject('preferences')
            self.switch(self.home)
            self.notice_text('Could not read custom instructions. Sharing is off.',True)
            return
        self.memory_error=''
        memory=None
        if not (host.WINDOWS or test or local) and self.remember.get():
            try:
                memory=task_memory.History(lambda k,v:self.events.put((k,v)))
            except (OSError,ValueError):
                self.memory_error='Task memory unavailable. Check Settings.'
        self.testing=test
        actions=self.actions.get()
        if not test:
            self.refresh_screens()
            if self.mic.current()<0 or not self.screens:
                reject('no_device')
                self.notice_text('Check your microphone and displays.',True)
                return
            if not host.WINDOWS:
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
        if host.WINDOWS and not (test or local):
            from winpilot.native import protect_window
            try:protect_window(self.win)
            except LiveError as exc:
                reject('display')
                self.notice_text(str(exc),True)
                return
        self.stop=threading.Event()
        self.lock(True)
        self.show_status('Test card only' if test else 'Starting displays and microphone')
        def report(k,v):
            log.panel(k,v)
            self.events.put((k,v))
        report.diagnostic=log
        if not test:
            try:
                driver=self.p.mac_driver()
                if local and not driver.input_allowed():
                    raise LiveError('Local navigation needs desktop control permission.')
                did=DesktopMap(driver.displays())
                mic=self.inputs[self.mic.current()]
                log('devices.selected',displays=len(did.layout),mic_index=int(mic[0]))
                self.source=DesktopSource(driver,did,mic,actions,report,self.stop)
                if not local:
                    self.source.speaker.enable(self.spoken.get())
                    log('speaker.setting',enabled=self.spoken.get())
                self.source.action_model=self.backend.get()
                if not host.WINDOWS:
                    self.source.use_quick=self.quick.get() and not local
                    self.source.spend_alert=self.spend_alert.get()
                self.source.custom_instructions=preferences
                self.source.memory=memory
                if memory is not None and local_flags.enabled(project_memory.SWITCH):
                    self.source.projects=project_memory.Projects(report,key,
                        writable=not local_flags.enabled(project_memory.PAUSED))
                self.source.search_history=bool(memory and actions and self.search_history.get())
                if actions and not host.WINDOWS and not local:
                    source=self.source
                    source.model_chat=self.model_chat.get()
                    if self.demo:source.demo_display=self.demo.did
                    log('chat.mode',enabled=source.model_chat)
                    source.approve=lambda kind,w,valid:window_recording.request(source,kind,w,valid)
                    source.recording=window_recording.Recorder(source)
            except Exception as exc:
                log('driver.error',exc=exc)
                report('error','Desktop control unavailable. Check permissions.')
                log('log.end',state='failed')
                report('done',None)
                return
        limit=self.session_limit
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
        if self.agent:self.agent.poll()
        self.refresh_tick=(self.refresh_tick+1)%20
        if self.stop is None and self.refresh_tick==0: self.refresh_screens()
        if isinstance(self.log,diagnostics.Journal) and self.log.failed:
            self.logstate.configure(text='Local log unavailable',fg=WARN)
            self.live_log_badge.configure(text='Log unavailable')
            self.log_badge.configure(text='Log unavailable')
            if self.page is self.home and not self.problem:
                self.notice_text('Local log unavailable. Check disk space.',True)
        while not self.events.empty():
            k,v=self.events.get()
            if k=='typing_result':
                token,message=v
                if token is self.typing_cancel:
                    self.switch(self.home)
                    self.notice_text(message.removeprefix('Focus check stopped. '),not message.startswith('Verified'))
            if k=='mic_grant':
                diagnostics.current('permission.mic',approved=v)
                msg='Microphone access enabled' if v else 'Enable Microphone in Privacy & Security.'
                self.permission.effect(text=msg if v else 'Allow microphone')
                self.notice_text(msg,not v)
                self.key_note.configure(text=msg,fg=MUTED if v else WARN)
            if k=='status' and self.stop and not self.stop.is_set():
                title='Testing API' if self.testing else 'Listening' if v=='Streaming' else v
                self.show_status(title)
            if k=='speaker_error' and self.source and self.source.speaker.request is None and self.spoken.get():
                self.spoken.set(False)
                self.apply_spoken(failed=True)
            if k=='route':
                self.details.configure(text=self.live_detail+' · '+v)
            if k=='model_fallback':
                self.details.configure(text=self.live_detail+' · '+action_models.short_name(v))
            if k=='stats':
                counts,seconds=v
                self.clock.configure(text=clock_text(seconds,self.elapsed))
                if 'estimate' in counts and not self.local:
                    self.estimate_partial=counts['partial']
                    self.cost.configure(text=counts['estimate'])
                    prefix='Partial' if counts['partial'] else 'Est.'
                    note=prefix+' Live + reported models · Tools and Decisions extra'
                    if counts['alert']:note='$2 alert · '+prefix+' total · Tools and Decisions extra'
                    self.fees.configure(text=note,fg=WARN if counts['alert'] else MUTED)
                elif not self.local:
                    self.cost.configure(text='≈'+video_cost(counts.get('video_seconds',0)))
            if k=='input': self.heard.configure(text=v.strip()[-106:])
            if k=='output': self.answer.configure(text=v.strip()[-145:])
            if k=='progress':
                self.action.configure(text=v,fg=MINT)
            if k in ('action','error','result','blocked'):
                self.summary=v
                self.warning=k in ('error','blocked')
                self.action.configure(text=v[:142],fg=WARN if self.warning else MINT)
            if k=='local_review':self.show_review(v)
            if k=='review_closed' and v is self.review:self.answer_review(False)
            if k=='recording':self.show_recording(v)
            if k=='clip_result':
                self.clip_result=v
                self.restore_controls('clip_end')
                self.action.configure(text=v,fg=MINT if v.startswith('Verified') else WARN)
            if k=='memory_error':self.memory_error=v
            if k=='done':
                self.answer_review(False)
                self.show_recording(None)
                if self.rehearsing:
                    self.log('log.end',state='finished')
                    self.rehearsing=False
                    self.session_menu.entryconfigure(demo_panel.MENU,state='normal')
                self.stop=self.source=None
                self.lock(False)
                if self.memory_error:self.notice_text(self.memory_error,True)
        if self.source and self.level.winfo_ismapped():
            self.levels=self.levels[1:]+[self.source.mic.level]
            for i,bar in enumerate(self.meter):
                h=1+min(15,self.levels[i]*42)
                self.level.coords(bar,5+i*6,19-h,5+i*6,19+h)
        self.update_demo()
        self.timer=self.win.after(80,self.poll)

    def end(self):
        if self.agent:self.agent.stop()
        if self.stop and not self.stop.is_set():
            self.answer_review(False)
            self.log('session.stop',reason='user')
            self.stop.set()
            if self.source: self.source.cancel.set()
            self.session_menu.entryconfigure(self.mute_index,state='disabled')
            self.state.configure(text='Ending session…')

    def close(self):
        self.cancel_typing()
        self.end()
        if self.demo:
            self.demo.close()
            self.demo=None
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
