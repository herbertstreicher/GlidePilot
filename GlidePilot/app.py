"""GlidePilot native desktop supervisor. All widget operations are on Tk's main thread."""
from __future__ import annotations
import io, json, os, platform, queue, threading, time, tkinter as tk
import navigation
import host
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from PIL import Image, ImageDraw, ImageTk
from core import Action, parse_action, approval_required, build_prompt
from desktop import DemoDesktop, MacDesktop, Frame, diff
from vision_check import challenge
from voice_ui import VoicePanel
from providers import LOCAL_ROUTES, STUDIO_ROUTE, OLLAMA_ROUTE, discover, validate_config, is_loopback
from providers import ProviderConfig, ROUTES, CLI_ROUTE, CHATGPT_ROUTE, DEMO_ROUTE, generate, Cancelled

BG="#101722"; PANEL="#172230"; FIELD="#202e3d"; FG="#e9eff4"; MUTED="#9cb0c2"; ACCENT="#54d9ba"; WARN="#f4c477"; RED="#fc8987"
def ui_text(parent,text="",size=11,color=FG,weight="normal",**kw):
    return tk.Label(parent,text=text,font=("Helvetica",size,weight),fg=color,bg=kw.pop("bg",PANEL),anchor=kw.pop("anchor","w"),**kw)
def button(parent,text,command,primary=False,**kw):
    if platform.system() == "Darwin":
        return ttk.Button(parent, text=text, command=command, width=0, **kw)
    return tk.Button(parent,text=text,command=command,fg=BG if primary else FG,bg=ACCENT if primary else FIELD,
                     activebackground="#9ce8d7" if primary else "#33495e",activeforeground=BG if primary else FG,
                     font=("Helvetica",11,"bold"),padx=12,pady=7,borderwidth=0,highlightthickness=0,**kw)
def entry(parent,var,show=None):
    return tk.Entry(parent,textvariable=var,bg=FIELD,fg=FG,insertbackground=FG,relief="flat",
                    font=("Helvetica",12),highlightthickness=1,highlightbackground="#34495a",show=show)
def section(parent,title):
    frame=tk.Frame(parent,bg=PANEL,padx=14,pady=12)
    ui_text(frame,title,11,MUTED,"bold").pack(anchor="w",pady=(0,8))
    return frame

import diagnostics

class Pilot:
    def __init__(self,root:tk.Tk):
        self.root=root; root.title("GlidePilot  •  Desktop copilot")
        root.geometry("1100x778");root.minsize(900,685);root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.bind("<Escape>",lambda e:self.stream.escape() if self.stream else self.escape())
        self.events=queue.Queue();self.run_id=0;self.stop=threading.Event();self.active=False
        self.busy=False;self.step=0;self.total=0;self.history=[];self.journal=[];self.goal="";self.correction=""
        self.frame=None;self.pending=None;self.photo=None;self.target_pid=None;self.target_name="No window selected"
        self.mac=None;self.driver=None;self.last_route=None;self.config=None;self.last_escape=0;self.escape_held=False
        self.answering=False;self.run_started=0;self.selecting=False;self.speaker=None
        self.compact=False;self.full_geometry=None;self.stream=None
        self.route=tk.StringVar(value=DEMO_ROUTE);self.model=tk.StringVar();self.endpoint=tk.StringVar();self.api_key=tk.StringVar()
        self.auto=tk.BooleanVar(value=False);self.top=tk.BooleanVar(value=True);self.voice=tk.BooleanVar(value=False)
        self.limit=tk.IntVar(value=20);self.res=tk.StringVar(value="1600");self.status=tk.StringVar(value="READY")
        self.target_label=tk.StringVar(value=self.target_name);self.metric=tk.StringVar(value="0 steps  •  0.0s")
        self.approval_label=tk.StringVar(value="No action proposed")
        self.check_id=0
        self.check_stop=threading.Event()
        self.check_note=tk.StringVar()
        self.short_note=tk.StringVar()
        self.route_summary=tk.StringVar()
        self._build()
        self.approval_label.trace_add("write", self.review_text)
        self.review_text()
        self.route_changed()
        self.root.after(50,self.poll)
        self.root.after(250,self.track)
        self.root.after(40,self.escape_poll)
        if platform.system()=='Darwin':
            root.createcommand('::tk::mac::ReopenApplication',lambda *args:root.after_idle(self.reopen))

    def reopen(self):
        if self.root.grab_current():
            self.root.grab_current().winfo_toplevel().lift()
        elif self.stream:
            self.stream.restore_controls('dock')
        elif not self.active and not self.selecting:
            self.show()

    def _build(self):
        header=tk.Frame(self.root,bg=BG,padx=18,pady=9);header.pack(fill="x");self.header=header
        ui_text(header,"GLIDEPILOT",19,FG,"bold",bg=BG).pack(side="left")
        ui_text(header,"  /  desktop control    0.11.3",12,MUTED,bg=BG).pack(side="left",padx=5)
        self.status_badge=ui_text(header,textvariable=self.status,size=11,color=ACCENT,weight="bold",bg=BG)
        self.status_badge.pack(side="right",padx=(12,0))
        ui_text(header,textvariable=self.metric,size=11,color=MUTED,bg=BG).pack(side="right")
        toolbar=tk.Frame(self.root,bg=BG,padx=18,pady=0);toolbar.pack(fill="x");self.toolbar=toolbar
        ui_text(toolbar,textvariable=self.target_label,size=12,color=FG,bg=BG).pack(side="left",fill="x",expand=True)
        button(toolbar,"Stream",self.open_stream).pack(side="left",padx=4)
        button(toolbar,"Choose target",self.choose_target).pack(side="left",padx=4)
        button(toolbar,"Permissions",self.permissions).pack(side="left",padx=4)
        button(toolbar,"Compact view",self.toggle_compact).pack(side="left",padx=4)
        tk.Checkbutton(toolbar,text="Float",variable=self.top,command=self.float_changed,bg=BG,fg=FG,selectcolor=FIELD,activebackground=BG).pack(side="left",padx=6)
        self.speech=VoicePanel(self)
        body=tk.Frame(self.root,bg=BG,padx=18,pady=12);body.pack(fill="both",expand=True);self.body=body
        body.grid_columnconfigure(0,weight=5,minsize=410);body.grid_columnconfigure(1,weight=3,minsize=390)
        body.grid_rowconfigure(0,weight=1)
        left=tk.Frame(body,bg=BG);left.grid(row=0,column=0,sticky="nsew",padx=(0,12))
        right=tk.Frame(body,bg=BG);right.grid(row=0,column=1,sticky="nsew")
        preview=section(left,"CURRENT OBSERVATION");preview.pack(fill="both",expand=True)
        self.preview=tk.Label(preview,bg="#0b1018",fg=MUTED,text="Voice starts muted\n\nTurn on Listen and say “Open up YouTube”.\nThen ask for a video by title or position.",font=("Helvetica",13),compound="center")
        self.preview.pack(fill="both",expand=True)
        self.preview.bind("<Configure>",lambda e:self.draw_preview())
        self.frame_note=ui_text(preview,"Demo  ·  No screen capture or live input",10,MUTED,wraplength=375)
        self.frame_note.pack(fill="x",pady=(7,0))
        log=section(left,"SESSION LOG");log.pack(fill="both",pady=(12,0))
        self.log=tk.Text(log,height=6,width=1,bg=FIELD,fg=FG,font=("Menlo",10),relief="flat",wrap="word",state="disabled",padx=8,pady=7)
        self.log.pack(fill="both",expand=True)
        button(log,"Export audit log",self.export).pack(anchor="e",pady=(7,0))
        task=section(right,"TASK");task.pack(fill="x")
        self.task=tk.Text(task,height=3,width=1,font=("Helvetica",13),bg=FIELD,fg=FG,insertbackground=FG,relief="flat",wrap="word",padx=8,pady=7)
        self.task.pack(fill="x");self.task.insert("1.0","Show me where a document is and select it.")
        ui_text(task,"Say “Open up YouTube” or “Write hello in TextEdit”.",10,MUTED,wraplength=345).pack(fill="x",pady=6)
        actionrow=tk.Frame(task,bg=PANEL);actionrow.pack(fill="x")
        self.run_btn=button(actionrow,"Start",self.start,True);self.run_btn.pack(side="left",fill="x",expand=True)
        self.stop_btn=button(actionrow,"Stop",self.stop_now);self.stop_btn.pack(side="left",padx=4,fill="x",expand=True)
        button(actionrow,"Redirect",self.redirect).pack(side="left",fill="x",expand=True)
        ui_text(task,"Double Esc stops. Redirect uses the edited task.",10,MUTED,wraplength=345).pack(fill="x",pady=(7,0))
        summary=tk.Frame(right,bg=PANEL,padx=14,pady=10)
        summary.pack(fill="x",pady=(10,0))
        self.settings_btn=button(summary,"Model settings",self.open_settings)
        self.settings_btn.pack(side="right")
        ui_text(summary,textvariable=self.route_summary,size=11,color=ACCENT,weight="bold",justify="left",wraplength=215).pack(side="left")
        self.settings=tk.Toplevel(self.root)
        self.settings.withdraw()
        self.settings.title("GlidePilot  •  Model settings")
        self.settings.protocol("WM_DELETE_WINDOW",self.close_settings)
        self.settings.bind("<Escape>",lambda event:self.close_settings())
        self.settings.configure(bg=PANEL)
        self.settings.resizable(False,False)
        cfg=section(self.settings,"MODEL ROUTE")
        cfg.pack(fill="both",expand=True)
        self.route_box=ttk.Combobox(cfg,textvariable=self.route,values=list(ROUTES),width=48,state="readonly",font=("Helvetica",11))
        self.route_box.pack(fill="x");self.route_box.bind("<<ComboboxSelected>>",lambda e:self.route_changed())
        self.model_lab=ui_text(cfg,"Vision model ID / alias",10,MUTED);self.model_lab.pack(fill="x",pady=(8,3))
        models=tk.Frame(cfg,bg=PANEL)
        models.pack(fill="x")
        self.list_btn=button(models,"Find models",lambda:self.check(True))
        self.list_btn.pack(side="right",padx=(6,0))
        self.model_ent=ttk.Combobox(models,textvariable=self.model)
        self.model_ent.pack(side="left",fill="x",expand=True)
        self.endpoint_lab=ui_text(cfg,"Base URL",10,MUTED);self.endpoint_lab.pack(fill="x",pady=(7,3))
        self.endpoint_ent=entry(cfg,self.endpoint);self.endpoint_ent.pack(fill="x",ipady=4)
        self.key_lab=ui_text(cfg,"API key (optional, memory only)",10,MUTED);self.key_lab.pack(fill="x",pady=(7,3))
        self.key_ent=entry(cfg,self.api_key,show="•");self.key_ent.pack(fill="x",ipady=4)
        self.route_hint=ui_text(cfg,"",10,MUTED,wraplength=410,justify="left");self.route_hint.pack(fill="x",pady=(7,0))
        controls=tk.Frame(cfg,bg=PANEL);controls.pack(fill="x",pady=(7,0))
        ui_text(controls,"Limit",10,MUTED).pack(side="left")
        ttk.Spinbox(controls,textvariable=self.limit,from_=1,to=100,width=4).pack(side="left",padx=5)
        ui_text(controls,"Max image edge",10,MUTED).pack(side="left",padx=(9,3))
        ttk.Combobox(controls,textvariable=self.res,values=["1024","1280","1600","1920","2560"],width=5,state="readonly").pack(side="left")
        self.auto_control=tk.Checkbutton(cfg,text="Act on requests without step prompts",variable=self.auto,bg=PANEL,fg=FG,activebackground=PANEL,selectcolor=FIELD,anchor="w")
        self.auto_control.pack(fill="x",pady=(6,0))
        tk.Checkbutton(cfg,text="Speak completion locally",variable=self.voice,bg=PANEL,fg=FG,activebackground=PANEL,selectcolor=FIELD,anchor="w").pack(fill="x")
        ui_text(cfg,textvariable=self.check_note,wraplength=410,justify="left",height=3,color=WARN).pack(fill="x",pady=5)
        footer=tk.Frame(cfg,bg=PANEL)
        footer.pack(fill="x")
        self.check_btn=button(footer,"Test vision",lambda:self.check(False))
        self.check_btn.pack(side="left")
        button(footer,"Done",self.close_settings,True).pack(side="right")
        self.endpoint.trace_add("write",lambda *_:self.model_ent.configure(values=()))
        for var in (self.model,self.endpoint,self.api_key,self.auto):
            var.trace_add("write",self.invalidate_check)
        proposal=section(right,"ACTION REVIEW");proposal.pack(fill="both",expand=True,pady=(12,0))
        buttons=tk.Frame(proposal,bg=PANEL)
        buttons.pack(side="bottom",fill="x",pady=(8,0))
        self.proposal=tk.Text(proposal,height=3,width=1,wrap="word",bg=PANEL,fg=WARN,
                              font=("Helvetica",12),relief="flat",state="disabled")
        scroll=ttk.Scrollbar(proposal,command=self.proposal.yview)
        scroll.pack(side="right",fill="y")
        self.proposal.configure(yscrollcommand=scroll.set)
        self.proposal.pack(fill="both",expand=True)
        self.approve_btn=button(buttons,"Approve",self.approve,True,state="disabled");self.approve_btn.pack(side="left",fill="x",expand=True)
        self.reject_btn=button(buttons,"Reject",self.reject,state="disabled");self.reject_btn.pack(side="left",padx=(4,0),fill="x",expand=True)
        self.compact_panel=tk.Frame(self.root,bg=PANEL,padx=12,pady=10)
        bar=tk.Frame(self.compact_panel,bg=PANEL);bar.pack(fill="x")
        ui_text(bar,"GLIDEPILOT",13,FG,"bold").pack(side="left")
        ui_text(bar,textvariable=self.status,size=11,color=ACCENT,weight="bold").pack(side="left",padx=8)
        button(bar,"Stream",self.open_stream).pack(side="right",padx=4)
        button(bar,"Expand",self.toggle_compact).pack(side="right")
        button(bar,"Stop",self.stop_now).pack(side="right",padx=4)
        self.speech.compact(self.compact_panel)
        ui_text(self.compact_panel,textvariable=self.short_note,size=10,color=FG,wraplength=405,justify="left").pack(fill="x",pady=(7,6))
        compact_actions=tk.Frame(self.compact_panel,bg=PANEL);compact_actions.pack(fill="x")
        self.compact_approve=button(compact_actions,"Review screenshot",self.toggle_compact,True,state="disabled")
        self.compact_approve.pack(side="left",fill="x",expand=True)
        self.compact_reject=button(compact_actions,"Reject",self.reject,state="disabled")
        self.compact_reject.pack(side="left",padx=(5,0),fill="x",expand=True)
        self.float_changed()

    def review_text(self,*_):
        value=self.approval_label.get()
        self.short_note.set(" ".join(value.split())[:112])
        self.proposal.configure(state="normal")
        self.proposal.delete("1.0","end")
        self.proposal.insert("1.0",value)
        self.proposal.yview_moveto(0)
        self.proposal.configure(state="disabled")

    def open_settings(self):
        if self.speech.live.on: self.speech.disable()
        self.speech.invalidate()
        if self.active:
            return
        self.settings.transient(self.root)
        self.settings.attributes("-topmost", self.top.get())
        self.settings.deiconify()
        self.settings.lift()
        self.settings.grab_set()
        self.settings.focus_set()

    def close_settings(self):
        self.invalidate_check()
        self.settings.grab_release()
        self.settings.withdraw()

    def provider_config(self):
        return ProviderConfig(self.route.get(),self.model.get().strip(),self.endpoint.get().strip(),self.api_key.get().strip())

    def invalidate_check(self,*_):
        self.check_id+=1
        self.check_stop.set()
        route=self.route.get()
        self.list_btn.configure(state="normal" if route in LOCAL_ROUTES else "disabled")
        self.check_btn.configure(state="disabled" if route==DEMO_ROUTE else "normal")
        self.check_note.set("Test vision uses a sample image and one model request." if route!=DEMO_ROUTE else "Simulation only. No connection needed.")
        model=self.model.get().strip()
        name=route if len(route)<30 else "Compatible endpoint"
        mode="Direct" if self.auto.get() else "Review"
        self.route_summary.set(name+"\n"+mode+("  ·  "+model[:13] if model else ""))

    def check(self,listing,*,requested_test=False):
        if self.active:
            return
        cfg=self.provider_config()
        if not listing:
            try:
                validate_config(cfg)
            except Exception as e:
                self.check_note.set(str(e))
                if requested_test: print("Check failed:",str(e),flush=True)
                return
            destination=cfg.endpoint or cfg.route
            if not (requested_test and cfg.route==CHATGPT_ROUTE) and not messagebox.askokcancel("Check vision",f"Send a generated three-color image and test prompt to {destination}? This may use quota or credits. Your task and desktop are excluded.",parent=self.settings):
                return
        self.invalidate_check()
        self.check_stop=stop=threading.Event()
        ticket=self.check_id
        self.list_btn.configure(state="disabled")
        self.check_btn.configure(state="disabled")
        self.check_note.set("Looking for models…" if listing else "Checking image recognition and action format…")
        def work():
            try:
                result=discover(cfg.route,cfg.endpoint,cfg.api_key) if listing else challenge(cfg,stop)
            except Cancelled:
                return
            except Exception as exc:
                result="Check failed  ·  "+str(exc)
            self.events.put((ticket,"diagnostic",result))
        threading.Thread(target=work,daemon=True).start()

    def check_result(self,ticket,result):
        if self.active or ticket!=self.check_id:
            return
        self.invalidate_check()
        if isinstance(result,list):
            self.model_ent.configure(values=result)
            if not result:
                self.check_note.set("No models found. Load a vision model in the local server.")
                return
            if not self.model.get():
                self.model.set(result[0])
            self.check_note.set(f"Found {len(result)} model(s). Choose a vision model from the list.")
        else:
            self.check_note.set(result[:160])
            if self.route.get()==CHATGPT_ROUTE:
                self.add_log("ChatGPT via Codex  ·  "+result[:160])
                print(result[:160],flush=True)

    def open_stream(self):
        if self.stream:
            self.stream.restore_controls('menu')
            return
        if self.speech.mic or self.active or self.settings.winfo_viewable() or self.selecting:
            self.approval_label.set("Mute local voice and finish the current task before streaming.")
            return
        from stream_panel import StreamPanel
        try:
            self.stream=StreamPanel(self)
        except Exception as exc:
            diagnostics.current('ui.exception',exc=exc)
            self.root.resizable(True,True)
            for widget in self.root.pack_slaves(): widget.pack_forget()
            self.compact=False
            self.toggle_compact()
            self.approval_label.set('Stream could not open. Check the local diagnostics log.')

    def toggle_compact(self):
        if not self.compact:
            self.full_geometry=self.root.geometry();self.compact=True
            for w in (self.header,self.toolbar,self.speech.bar,self.body):w.pack_forget()
            self.root.minsize(455,210);self.root.geometry(f"530x272+{max(10,self.root.winfo_screenwidth()-555)}+45")
            self.compact_panel.pack(fill="both",expand=True)
        else:
            self.compact=False;self.compact_panel.pack_forget()
            self.root.minsize(900,685);self.root.geometry(self.full_geometry or "1100x750")
            self.header.pack(fill="x");self.toolbar.pack(fill="x");self.speech.place();self.body.pack(fill="both",expand=True)
            self.root.after(80,self.draw_preview)

    def set_status(self,s):
        diagnostics.current("task.state",state=s.lower(),step=self.step)
        self.speech.invalidate()
        self.speech.live.mouse=None
        self.status.set(s)
        self.status_badge.configure(fg=RED if s in {"STOPPED","ERROR"} else WARN if s in {"REVIEW","QUESTION"} else ACCENT)
        self.metric.set(f"{self.total} model steps  •  {time.monotonic()-self.run_started:.1f}s" if self.run_started else "0 steps  •  0.0s")
    def add_log(self,s):
        self.journal.append({"time":time.strftime("%Y-%m-%d %H:%M:%S"),"message":s})
        self.log.configure(state="normal");self.log.insert("end",time.strftime("%H:%M:%S")+"  "+s+"\n")
        self.log.see("end");self.log.configure(state="disabled")
    def float_changed(self):
        try:self.root.attributes("-topmost",self.top.get())
        except tk.TclError:pass
    def show(self):
        if self.speech.live.on and self.root.state()=="normal":
            self.root.attributes("-alpha",1.0)
            return
        if self.speech.live.on: self.root.attributes("-alpha",1.0)
        self.root.deiconify()
        if not self.speech.live.on: self.root.lift()
        self.float_changed()
    def route_changed(self):
        self.speech.invalidate()
        route=self.route.get()
        if self.active:
            self.route.set(self.last_route);messagebox.showinfo("Run active","Stop or redirect the task before changing the provider.");return
        previous=self.last_route
        self.last_route=route;model,endpoint,_=ROUTES[route]
        if route==DEMO_ROUTE:
            self.target_label.set("Target  ·  Demo workspace")
        elif previous==DEMO_ROUTE:
            self.target_pid=None;self.target_name="No window selected";self.target_label.set("Target  ·  No window selected")
        self.model_ent.configure(values=())
        self.model.set(model);self.endpoint.set(endpoint);self.api_key.set("")
        self.auto.set(route!=DEMO_ROUTE)
        self.frame_note.configure(text="Demo  ·  No screen capture or live input" if route==DEMO_ROUTE else "Live sessions share the target app’s front window with the selected route.")
        no_api=route in {CLI_ROUTE,CHATGPT_ROUTE,DEMO_ROUTE}
        self.model_ent.configure(state="disabled" if route==DEMO_ROUTE else "normal")
        self.endpoint_ent.configure(state="disabled" if no_api or ROUTES[route][2] else "normal")
        self.key_ent.configure(state="disabled" if no_api else "normal")
        hints={CHATGPT_ROUTE:"Uses your ChatGPT sign-in and Codex quota. Leave the model blank for the default. No API key needed.",
               OLLAMA_ROUTE:"Start Ollama on this computer, then find models. Choose a local vision model. Cloud models may forward data.",
               STUDIO_ROUTE:"Start the LM Studio server on this computer. Find models, then choose a vision model.",
               CLI_ROUTE:"Uses your official Claude Code login and its quota. Requires current CLI. No API key is read.",
               DEMO_ROUTE:"Safe simulation. No account, network or native input.",
               "LM Studio / Ollama / OpenAI-compatible":"Use a vision model loaded in LM Studio. Ollama: http://127.0.0.1:11434/v1. Remote HTTPS endpoints also supported.",
               "Anthropic API":"API billing; Claude plan may include eligible API credits.",
               "Google Gemini API":"Use an AI Studio API key and a current vision model ID.",
               "OpenAI API":"Use an API key and vision-capable Chat Completions model. Separate API billing."}
        self.route_hint.configure(text=hints[route])
        self.invalidate_check()
    def mac_driver(self):
        if self.mac is None:self.mac=host.driver()
        return self.mac
    def permissions(self):
        if host.WINDOWS:
            messagebox.showinfo("Windows access","Use a regular desktop session. Enable desktop microphone access in Windows Settings. Elevated windows and the secure desktop are outside GlidePilot’s control.")
            return
        try:
            d=self.mac_driver();s,a=d.permissions(self.target_pid)
            if s and a: messagebox.showinfo("Permissions","Screen Recording and Accessibility are enabled.");return
            if messagebox.askyesno("macOS permissions","Screen Recording and control of the selected app are required. On macOS 27.3 check System & App Protection Override in Privacy & Security. Open the native permission prompts? You may need to quit/relaunch."):
                d.request_permissions(self.target_pid)
        except Exception as e:messagebox.showerror("Permissions",str(e))
    def track(self):
        if self.active:self.metric.set(f"{self.total} model steps  •  {time.monotonic()-self.run_started:.1f}s")
        self.root.after(250,self.track)
    def choose_target(self):
        if self.active:return
        if self.speech.live.on: self.speech.disable()
        self.speech.invalidate()
        if self.route.get()==DEMO_ROUTE:
            self.target_label.set("Target  ·  Demo workspace");return
        try:d=self.mac_driver()
        except Exception as e:messagebox.showerror("Target",str(e));return
        if not messagebox.askokcancel("Choose target","GlidePilot will hide for 3 seconds. Switch to the app you want to operate on either display."):return
        self.selecting=True;self.root.withdraw()
        def select():
            try:
                pid,name=d.foreground()
                self.target_pid=pid if pid and pid!=os.getpid() else None
                self.target_name=name if self.target_pid else "No window selected"
                self.target_label.set("Target  ·  "+self.target_name)
            finally:
                self.selecting=False
                self.show()
        self.root.after(3000,select)
    def escape(self):
        now=time.monotonic()
        if now-self.last_escape<.09:return  # deduplicate local + global detection
        if now-self.last_escape<1.0:self.stop_now();self.last_escape=0
        else:self.last_escape=now
    def escape_poll(self):
        if self.mac is not None and ((self.active and self.driver is self.mac) or self.speech.media_stop or self.stream):
            try:
                held=self.mac.escape_down()
                if held and not self.escape_held:self.escape()
                self.escape_held=held
            except Exception:pass
        self.root.after(40,self.escape_poll)
    def draw_preview(self):
        if self.frame is None or self.compact:return
        im=Image.open(io.BytesIO(self.frame.jpeg)).convert("RGB")
        a=self.pending
        if a and a.x is not None:
            d=ImageDraw.Draw(im); x=min(im.width-1,im.width*a.x/1000);y=min(im.height-1,im.height*a.y/1000)
            radius=max(12,im.width//75);d.ellipse((x-radius,y-radius,x+radius,y+radius),outline="#ff785e",width=5)
            d.line((x-5,y,x+5,y),fill="#ff785e",width=3);d.line((x,y-5,x,y+5),fill="#ff785e",width=3)
        w=self.preview.winfo_width();h=self.preview.winfo_height()
        if w<20 or h<20:return
        im.thumbnail((w-8,h-8),Image.Resampling.LANCZOS)
        self.photo=ImageTk.PhotoImage(im);self.preview.configure(image=self.photo,text="")
    def set_pending(self,a):
        self.pending=a
        self.approve_btn.configure(state="normal" if a else "disabled")
        self.reject_btn.configure(state="normal" if a else "disabled")
        self.compact_approve.configure(state="normal" if a else "disabled")
        self.compact_reject.configure(state="normal" if a else "disabled")
        self.draw_preview()
    def worker(self,kind,fn,run):
        def work():
            try:result=fn(); self.events.put((run,kind,result))
            except Cancelled:self.events.put((run,"cancelled",None))
            except Exception as e:
                diagnostics.current("task.exception",exc=e)
                self.events.put((run,"error",str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll(self):
        while True:
            try:run,kind,data=self.events.get_nowait()
            except queue.Empty:break
            if kind=="diagnostic":
                self.check_result(run,data)
                continue
            if run!=self.run_id or not self.active:continue
            if kind=="error":
                self.finish("ERROR",data);continue
            if kind=="cancelled":self.finish("STOPPED","Stopped.");continue
            if kind=="frame":
                if self.speech.live.on and self.driver.foreground()[0]!=data.target_pid:
                    self.finish("STOPPED","Focus changed before sharing.")
                    continue
                self.show();self.frame=data;self.target_pid=data.target_pid;self.target_name=data.target_name
                self.target_label.set("Target  ·  "+data.target_name)
                if data.display:
                    label=("Primary" if data.display[1] else "Secondary") if host.WINDOWS else ("Built-in" if data.display[1] else "External")
                    from desktop import display_for_rect
                    count=sum(display_for_rect((screen,),data.window_bounds) is not None for screen in data.layout)
                    label=f"Across {count} displays" if count>1 else label+" display"
                    self.frame_note.configure(text=f"{label}  ·  {data.target_name}  ·  Front window only")
                self.draw_preview();self.set_status("THINKING")
                # Completed requests only. Keep the proposal, review, recapture,
                # focus, credential, interruption and delivery checks unchanged.
                self.local_step=None
                if self.driver is not self.demo and self.step==0 and not self.correction and self.route.get()==CHATGPT_ROUTE:
                    self.local_step=navigation.proposal(navigation.exact(self.goal),data.target_name)
                    if self.local_step:
                        self.total+=1
                        self.events.put((run,'proposal',(self.local_step,0.0)))
                        continue
                prompt=build_prompt(self.goal,self.history,data.size,self.correction,data.target_name)
                config=self.config;stop=self.stop;step=self.step;photo=data.jpeg
                self.total+=1
                def model():
                    t=time.monotonic()
                    raw=generate(config,prompt,photo,stop,step)
                    return parse_action(raw),time.monotonic()-t
                self.worker("proposal",model,run)
            elif kind=="proposal":
                a,latency=data;self.set_pending(a)
                self.add_log(f"Proposed {a.kind} · {latency:.2f}s — {a.reason}")
                self.approval_label.set(a.describe())
                if a.kind in {"done","ask"}:
                    if a.kind=="done":self.finish("DONE",a.text or a.reason,spoken=True)
                    else:
                        self.set_pending(None);self.answering=True
                        self.set_status("QUESTION");self.approval_label.set(a.text or a.reason)
                        self.history.append("Assistant asked (context only): "+(a.text or a.reason)[:400])
                        self.add_log("Model asks: "+(a.text or a.reason))
                        self.task.delete("1.0","end")
                        if self.speech.ready: self.speech.follow("answer",a.text or a.reason,a.text or a.reason)
                    continue
                if a.kind=="observe":
                    self.history.append("Observed again: "+a.reason);self.step+=1;self.set_pending(None)
                    self.schedule_observe(220);continue
                if not self.continuous and approval_required(a,False,self.goal+" "+self.correction):
                    self.set_status("REVIEW")
                    self.speech.review()
                else:
                    self.approve_btn.configure(state="disabled");self.reject_btn.configure(state="disabled")
                    self.execute()
            elif kind=="action":
                a,new_frame,stale=data;self.show()
                if stale:
                    self.add_log("Screen changed before execution; no action taken. Re-observing.")
                    self.history.append("Host discarded stale proposal, screen changed.")
                else:
                    self.history.append("Executed: "+a.history());self.add_log("Executed: "+a.history());self.step+=1
                    if self.driver is not self.demo and new_frame.target_pid!=self.target_pid:
                        self.target_pid=None
                        self.target_label.set("Target  ·  No window selected")
                        self.finish("STOPPED","The foreground app changed after the action. Choose a target before continuing.")
                        continue
                    if a is self.local_step:
                        self.finish("DONE","Navigation input delivered. Check the result.")
                        continue
                self.set_pending(None);self.frame=None;self.schedule_observe(250)
        self.root.after(50,self.poll)
    def start(self,*,voice_confirmed=False):
        if self.active:return
        if self.speech.live.on and not voice_confirmed:
            self.speech.feedback("Use your voice in Live or mute to start a manual task.")
            return
        live=self.speech.live.on and voice_confirmed
        self.speech.cancel_media()
        goal=self.task.get("1.0","end").strip()
        if not goal:messagebox.showwarning("Task","Enter a task first.");return
        route=self.route.get()
        try:
            self.max_steps=self.limit.get()
            if not 1<=self.max_steps<=100:raise ValueError("Model-step limit must be 1–100.")
            self.edge=int(self.res.get())
            config=self.provider_config()
            validate_config(config)
            self.demo=DemoDesktop()
            self.driver=self.demo if route==DEMO_ROUTE else self.mac_driver()
            if route!=DEMO_ROUTE:
                s,a=self.driver.permissions(self.target_pid)
                if not(s and a):raise RuntimeError("Select a target and enable Screen Recording and control for that app, then relaunch GlidePilot.")
                if not self.target_pid or self.target_pid==os.getpid():raise RuntimeError("Choose a target app before starting.")
                if voice_confirmed and (route!=CHATGPT_ROUTE or not self.speech.ready):
                    raise RuntimeError("Voice session settings changed. Start again.")
            self.config=config
        except Exception as e:
            if voice_confirmed:
                self.approval_label.set(str(e))
                self.speech.feedback(str(e),str(e),warning=True)
            else: messagebox.showerror("Cannot start",str(e))
            return
        self.run_id+=1;self.stop=threading.Event();self.active=True;self.answering=False;self.step=0;self.total=0
        self.settings_btn.configure(state="disabled");self.continuous=live or self.auto.get();self.auto_control.configure(state="disabled")
        self.local_step=None
        self.goal=goal;self.correction="";self.history=[];self.run_started=time.monotonic();self.frame=None
        if live:
            prior=self.speech.live.last
            if prior and prior[0]==self.target_pid and time.monotonic()<self.speech.live.deadline:
                self.history.append("Recent completed request in same app (context only): "+" ".join(prior[1:]))
            self.speech.live.last=None
        self.photo=None;self.preview.configure(image="",text="Capturing…")
        self.route_box.configure(state="disabled");self.run_btn.configure(state="disabled");self.set_pending(None)
        self.approval_label.set("Starting session")
        self.add_log("Task started using "+route+" · "+(self.config.model or "default"))
        self.observe()
    def activate_and_hide(self,callback):
        if self.driver is self.demo:callback();return
        if self.speech.live.on and self.driver.foreground()[0] not in (self.target_pid,os.getpid()):
            self.finish("STOPPED","Front app changed. Say what you want to do next.")
            return
        try:
            if self.speech.live.on and self.root.state()=="normal":
                self.root.attributes("-alpha",0.0)
            else:
                self.root.withdraw()
            self.driver.activate(self.target_pid)
        except Exception as e:self.finish("ERROR",str(e));return
        # Let the window server remove our control panel and focus the target.
        run=self.run_id
        self.root.after(380,lambda:callback() if self.active and self.run_id==run else None)
    def schedule_observe(self,delay=250):
        run=self.run_id
        self.root.after(delay,lambda:self.observe() if self.active and self.run_id==run else None)
    def observe(self):
        if not self.active:return
        if self.total>=self.max_steps:
            self.finish("LIMIT","Step budget reached; completion is not verified. Start a new task to continue.");return
        self.set_status("OBSERVING");self.approval_label.set("Capturing the current screen…");self.set_pending(None)
        run=self.run_id;d=self.driver;stop=self.stop;edge=self.edge;expected=self.target_pid
        def capture():
            f=d.capture(edge,stop)
            if d is not self.demo and f.target_pid!=expected:raise RuntimeError("Target focus changed. Choose the intended app before retrying.")
            return f
        self.activate_and_hide(lambda:self.worker("frame",capture,run))
    def approve(self):
        if self.active and self.status.get()=="REVIEW" and self.pending:
            self.execute()
    def execute(self):
        if not self.active or not self.pending or not self.frame:return
        a=self.pending;original=self.frame;run=self.run_id;d=self.driver;stop=self.stop;edge=self.edge
        self.set_status("ACTING");self.approve_btn.configure(state="disabled");self.reject_btn.configure(state="disabled")
        self.compact_approve.configure(state="disabled");self.compact_reject.configure(state="disabled")
        self.approval_label.set("Executing: "+a.describe())
        direct=self.continuous and d is not self.demo
        request=self.correction or self.goal
        def act():
            current=d.capture(edge,stop)
            if not diff(original,current,a):return a,current,True
            if stop.is_set():raise Cancelled()
            if direct:
                from mac_actions import ax_context
                from direct_actions import block_reason
                from core import action_position
                if current.target_pid!=original.target_pid or current.window_id!=original.window_id:
                    raise RuntimeError('The front window changed.')
                pos=action_position(a,current.bounds) if a.x is not None else None
                d.guard_input(current,pos)
                ctx=ax_context(d,current.target_pid,pos)
                why=block_reason(a,request,current.target_name,ctx,
                                 search_enter='search' in ' '.join(ctx).lower() and
                                 any(w in request.lower() for w in ('search','find','look up')))
                if why: raise RuntimeError(why)
                if ax_context(d,current.target_pid,pos)!=ctx: raise RuntimeError('The focused control changed.')
            d.execute(a,current,stop)
            # Capture target identity after the action without exposing another screenshot.
            pid,name=d.foreground()
            return a,Frame(current.jpeg,current.size,current.bounds,pid,name),False
        self.activate_and_hide(lambda:self.worker("action",act,run))
    def reject(self):
        if not self.active or self.status.get()!="REVIEW" or not self.pending:return
        self.history.append("Human rejected proposal: "+self.pending.history())
        self.add_log("User rejected proposed action; waiting for redirection.")
        self.set_pending(None);self.answering=True;self.set_status("QUESTION")
        self.approval_label.set("Rejected. Edit the task text and choose Redirect, or Stop.")
    def redirect(self):
        if not self.active:
            self.start();return
        if self.status.get()=="ACTING":
            messagebox.showinfo("Action in progress","Use Stop to interrupt; then start the revised task.");return
        new=self.task.get("1.0","end").strip()
        if not new:messagebox.showwarning("Redirect","Enter a direction or answer in Task.");return
        self.stop.set();self.run_id+=1;self.stop=threading.Event();self.answering=False
        if self.correction:
            self.history.append("Earlier human direction (superseded): "+self.correction[:400])
        self.correction=new
        self.set_pending(None);self.show();self.add_log("Task redirected by user.")
        self.observe()
    def finish(self,status,msg,spoken=False):
        diagnostics.current("task.finish",state={"ERROR":"error","STOPPED":"stopped","DONE":"completed"}.get(status,"finished"),step=self.step)
        self.speech.live.remember(status)
        self.stop.set();self.active=False;self.answering=False;self.run_id+=1;self.set_pending(None)
        self.show();self.set_status(status);self.approval_label.set(msg);self.add_log(msg)
        self.settings_btn.configure(state="normal");self.route_box.configure(state="readonly");self.run_btn.configure(state="normal");self.auto_control.configure(state="normal")
        if self.speech.ready:
            self.speech.follow("next",msg,None if status=="STOPPED" else msg if spoken else status.lower()+". "+msg[:130])
        elif spoken and self.voice.get() and platform.system() in ("Darwin","Windows"):
            import subprocess
            if host.WINDOWS:
                self.speaker=subprocess.Popen(host.say(),stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
                self.speaker.stdin.write(msg[:500].encode())
                self.speaker.stdin.close()
                return
            self.speaker=subprocess.Popen(["/usr/bin/say","--",msg[:500]],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def stop_now(self):
        if self.stream: self.stream.end()
        self.speech.silence()
        self.speech.invalidate()
        if self.speaker and self.speaker.poll() is None:self.speaker.terminate()
        if not self.active:return
        self.finish("STOPPED","Stopped by user. Previously completed actions are not undone.")
    def export(self):
        path=filedialog.asksaveasfilename(defaultextension=".json",initialfile="GlidePilot-audit.json",filetypes=[("JSON","*.json")])
        if path:
            Path(path).write_text(json.dumps({"entries":self.journal},indent=2),encoding="utf-8")
            self.add_log("Audit exported (no screenshots).")
    def close(self):
        if self.stream: self.stream.close()
        self.speech.close()
        self.check_stop.set()
        self.stop.set()
        if self.speaker and self.speaker.poll() is None:self.speaker.terminate()
        diagnostics.current("log.end")
        self.root.destroy()

def main(check_chatgpt=False,select_chatgpt=True):
    host.startup()
    root=tk.Tk(className="GlidePilot")
    root.withdraw()
    diagnostics.install(root,diagnostics.Journal("app"))
    app=Pilot(root)
    if check_chatgpt or select_chatgpt:
        app.route.set(CHATGPT_ROUTE)
        app.route_changed()
        app.task.delete("1.0","end")
        app.approval_label.set("Stream uses GPT-Live-1.2 with API billing. Live uses your ChatGPT sign-in and individual screenshots.")
        if select_chatgpt and not check_chatgpt:
            app.open_stream()
            from pilot_ui import WIDTH,HEIGHT
            root.geometry(f"{WIDTH}x{HEIGHT}+{max(10,root.winfo_screenwidth()-WIDTH-40)}+65")
    if check_chatgpt:
        root.deiconify()
        app.open_settings()
        root.after(200, lambda:app.check(False,requested_test=True))
    root.deiconify()
    root.mainloop()
if __name__=="__main__":main()
