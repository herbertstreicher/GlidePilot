"""Voice is another input surface for Pilot. It has no desktop event API."""
from __future__ import annotations
import natural
import host
from live_session import Session
import threading
import context_actions as media
import os
import queue
import re
import subprocess
import time
import tkinter as tk
from tkinter import ttk
from providers import CHATGPT_ROUTE, DEMO_ROUTE
from speech import Microphone
from voice_commands import Challenge, command, match_app, addressed, normal
from core import SENSITIVE

NAVY="#102539"
SEA="#67e0c6"
WHITE="#edf7ff"
PALE="#a9c3d5"
ORANGE="#ffcf83"

GUIDE=[
    ("Play a video","Play the movie review   /   Play the second one","In Safari on YouTube, GlidePilot checks visible titles first. Include a few words from the title."),
    ("Open a website","Open up YouTube   /   Take me to Google Maps","Recognized sites open in Safari. No screenshot or model request."),
    ("Open an app","Bring up Safari   /   Open TextEdit","GlidePilot can launch common apps by name."),
    ("Make a note","Write green apple in TextEdit","Creates a fresh temporary text file. Use Save As to keep it."),
    ("Use a window","In Safari, enter green apple in the note","Check the task and front window. Say “Share this window” for ChatGPT."),
    ("Review","Yes   /   No   /   Approve   /   Reject","Only used in the demo or when direct actions are disabled."),
    ("Change direction","Instead open the other folder","Review the revised text, then say “Continue”."),
    ("Answer a question","The second one   /   Answer the second one","Your answer stays local until you say “Continue”."),
    ("Control the run","Pause   /   Resume   /   Stop","Double Escape also stops a task. It leaves voice on."),
    ("Hear feedback","Status   /   Read task   /   Quiet   /   Speak","Say “Compact” or “Expand” to change views."),
    ("Change mode","Use chat   /   Switch to demo","The demo only simulates actions."),
    ("Turn the mic off","Mute microphone   /   Stop listening","Turn it back on with the mic button or ⌘⇧V in GlidePilot.")]


class VoicePanel:
    def __init__(self,p):
        self.p=p
        self.mic=None
        self.ready=False
        self.challenge=None
        self.spoken=None
        self.guide=None
        self.undo=None
        self.turn=None
        self.reply_until=0.
        self.message_id=0
        self.replies=tk.BooleanVar(value=False)
        self.live_label=tk.StringVar(value="Live")
        self.live_note=tk.StringVar(value="Live sends the front window to ChatGPT and acts directly")
        self.live=Session(self)
        self.recent_open=None
        self.media_stop=None
        self.media_results=queue.SimpleQueue()
        self.media_until=0.
        self.media_page=None
        self.media_options=()
        self.caption=tk.StringVar(value="Start Live to speak about what’s on screen.")
        self.label=tk.StringVar(value="Muted · Listen")
        self.bar=tk.Frame(p.root,bg=NAVY,padx=12,pady=6,highlightthickness=1,highlightbackground="#284b60")
        self.place()
        self.meter=tk.Canvas(self.bar,width=35,height=22,highlightthickness=0,bg=NAVY)
        self.meter.pack(side="left",padx=(0,6))
        self.bars=[self.meter.create_line(x,9,x,13,width=3,capstyle="round",fill=PALE) for x in (4,10,16,22,28)]
        self.button=ttk.Button(self.bar,textvariable=self.label,command=self.toggle,width=15)
        self.button.pack(side="left")
        ttk.Button(self.bar,textvariable=self.live_label,command=self.live.toggle,width=8).pack(side="left",padx=4)
        ttk.Button(self.bar,text="Commands",command=self.help).pack(side="right")
        tk.Checkbutton(self.bar,text="Spoken replies",variable=self.replies,command=self.reply_change,
                       bg=NAVY,fg=WHITE,activebackground=NAVY,selectcolor=NAVY,font=("Helvetica",12)).pack(side="right",padx=9)
        self.note=tk.Label(self.bar,textvariable=self.caption,fg=PALE,bg=NAVY,anchor="w",
                           justify="left",font=("Helvetica",12),height=2)
        self.note.pack(side="left",fill="x",expand=True,padx=10)
        self.note.bind("<Configure>",lambda e:self.note.configure(wraplength=max(160,e.width-4)))
        for key in ("<Command-Shift-v>","<Command-Shift-V>"):
            p.root.bind(key,lambda e:self.toggle() or "break")
        p.root.after(65,self.poll)

    def place(self):
        self.bar.pack(fill="x",padx=18,pady=(9,0))

    def compact(self,parent):
        row=tk.Frame(parent,bg=NAVY,padx=6,pady=4)
        row.pack(fill="x",pady=(5,0))
        tk.Label(parent,textvariable=self.live_note,font=("Helvetica",11,"bold"),bg=NAVY,fg=SEA,anchor="w",padx=8,pady=4).pack(fill="x")
        ttk.Button(row,textvariable=self.live_label,command=self.live.toggle,width=9).pack(side="right",padx=(4,0))
        ttk.Button(row,textvariable=self.label,command=self.toggle).pack(side="right")
        tk.Label(row,textvariable=self.caption,font=("Helvetica",10),justify="left",anchor="w",
                 wraplength=265,height=2,bg=NAVY,fg=SEA).pack(side="left",fill="x",expand=True)

    def help(self):
        if self.guide and self.guide.winfo_exists():
            self.guide.lift()
            return
        win=self.guide=tk.Toplevel(self.p.root)
        win.title("GlidePilot  •  Voice commands")
        win.configure(bg=NAVY)
        win.attributes("-topmost",self.p.top.get())
        win.bind("<Escape>",lambda e:win.destroy())
        def text(parent,words,color,size,bold=False):
            tk.Label(parent,bg=parent.cget("bg"),fg=color,text=words,anchor="w",justify="left",wraplength=560,
                     font=("Helvetica",size,"bold" if bold else "normal")).pack(fill="x")
        top=tk.Frame(win,bg=NAVY,padx=18,pady=11)
        top.pack(fill="x")
        text(top,"Voice commands",WHITE,19,True)
        text(top,"While listening, speak naturally. No wake word.",SEA,12)
        for i,(action,phrase,detail) in enumerate(GUIDE):
            row=tk.Frame(win,bg=("#172d42" if i%2==0 else NAVY),padx=18,pady=4)
            row.pack(fill="x")
            tk.Label(row,text=action,fg=PALE,bg=row.cget("bg"),width=20,anchor="w",
                     font=("Helvetica",12)).pack(side="left")
            body=tk.Frame(row,bg=row.cget("bg"))
            body.pack(side="left",fill="x",expand=True)
            text(body,phrase,WHITE,12,True)
            text(body,detail,PALE,11)
        foot=tk.Frame(win,bg=NAVY,padx=18,pady=10)
        foot.pack(fill="x")
        text(foot,"Anyone nearby can give commands. Keep passwords out of speech. Audio is processed locally. A live task shares the task text and window with your chosen provider.",ORANGE,11)
        ttk.Button(foot,text="Done",command=win.destroy).pack(side="right",pady=(7,0))
        ttk.Button(foot,textvariable=self.label,command=self.toggle).pack(side="left",pady=(7,0))

    def hide(self):
        if self.guide and self.guide.winfo_exists(): self.guide.destroy()

    def reply_change(self):
        if not self.replies.get(): self.silence()

    def silence(self):
        if self.spoken and self.spoken.poll() is None:
            self.spoken.terminate()
        self.spoken=None
        if self.mic: self.mic.invalidate(.18)

    def feedback(self,caption,spoken=None,*,warning=False):
        self.message_id+=1
        self.caption.set(caption[:173])
        self.note.configure(fg=ORANGE if warning else SEA)
        if not (self.ready and self.replies.get() and spoken): return
        self.silence()
        if self.mic: self.mic.invalidate()
        self.label.set("Listening · Mute")
        try:
            self.spoken=subprocess.Popen(host.say(),
                stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.spoken.stdin.write((" ".join(spoken.split())[:420]+"\n").encode())
            self.spoken.stdin.close()
        except OSError:
            self.silence()
            self.label.set("Listening · Mute")

    def toggle(self):
        if getattr(self.p,"stream",None): return
        if self.mic:
            self.disable()
            return
        if self.p.active and self.p.continuous:
            self.feedback("End continuous navigation before turning on voice review.",warning=True)
            return
        if self.p.speaker and self.p.speaker.poll() is None: self.p.speaker.terminate()
        self.mic=Microphone()
        self.label.set("Cancel mic")
        self.feedback("Waiting for microphone access. Audio is processed on this computer.")
        try: self.mic.request()
        except Exception as exc: self.disable("Cannot open the microphone. "+str(exc)[:105],True)

    def disable(self,message="Microphone off   ·   Start listening to use voice commands.",error=False):
        if self.challenge:
            self.p.approval_label.set(self.p.pending.describe() if self.p.pending else "Voice confirmation cancelled")
        was_live=self.live.on
        if was_live and self.p.active: self.p.root.attributes("-alpha",1.0)
        self.live.clear()
        self.cancel_media()
        if self.mic: self.mic.close()
        self.mic=None
        self.ready=False
        self.challenge=None
        self.turn=None
        self.silence()
        self.label.set("Muted · Listen")
        if error:
            import diagnostics
            diagnostics.current("local.mic_error")
        self.feedback(message,warning=error)
        if self.p.active and (error or was_live or self.p.continuous): self.p.stop_now()

    def close(self):
        self.disable()
        self.hide()

    def poll(self):
        try:
            if self.spoken and self.spoken.poll() is not None:
                self.silence()
                if self.ready: self.label.set("Listening · Mute")
            if self.challenge and self.challenge.expires<time.monotonic():
                self.challenge=None
                self.p.approval_label.set(self.p.pending.describe() if self.p.pending else "Voice confirmation expired")
                self.feedback("Confirmation expired. Repeat the original command.",warning=True)
            self.live.take_over()
            self.finish_media()
            m=self.mic
            level=m.level if m else 0
            for i,bar in enumerate(self.bars):
                h=min(9,(2,4,6,4,2)[i]*(1+level)) if self.ready else 1.8
                self.meter.coords(bar,4+i*6,11-h,4+i*6,11+h)
                self.meter.itemconfigure(bar,fill=SEA if self.ready else PALE)
            while m and self.mic is m:
                try: kind,value,revision=m.events.get_nowait()
                except queue.Empty: break
                self.receive(m,kind,value,revision)
        except Exception as exc:
            self.disable("Voice stopped. "+str(exc)[:125],True)
        finally:
            self.p.root.after(65,self.poll)

    def receive(self,m,kind,value,revision):
        if m is not self.mic: return
        if kind=="permission":
            if not value:
                self.disable("Allow GlidePilot in System Settings → Privacy & Security → Microphone, then try again.",True)
                return
            self.feedback("Loading English recognition on this computer…")
            m.start()
        elif kind=="ready":
            self.ready=True
            self.label.set("Listening · Mute")
            if self.live.on:
                self.feedback("Listening   ·   Tell me what you want to do.")
            else:
                self.live_note.set("Listening   ·   Review mode")
                self.feedback("Listening   ·   Try “Open up YouTube”.","Listening.")
        elif kind=="error": self.disable("Microphone unavailable. "+value,True)
        elif not self.ready or revision!=m.revision: return
        elif self.spoken:
            # During playback, only allow interruptions that stop speech or input.
            if (kind=="final" and command(value) in (("stop",""),("mute",""))) or (kind=="partial" and normal(value) in ("stop now","mute microphone","stop listening")):
                self.handle(value)
            return
        elif kind=="gap":
            self.feedback("Missed part of that phrase. Please repeat it.",warning=True)
            marker=self.message_id
            def clear():
                if self.mic is m and self.ready and marker==self.message_id:
                    self.feedback("Listening   ·   Say “Status” or “Show commands”.")
            self.p.root.after(3000,clear)
        elif kind=="partial":
            if value in ("stop now","emergency stop") and self.p.active:
                self.handle("stop")
            elif value:
                self.live.voice_start()
                self.message_id+=1
                self.caption.set("Listening…" if value=="…" else "Hearing   ·   "+value[:130])
        elif kind=="final": self.handle(value)

    def cancel_media_lookup(self):
        if self.media_stop: self.media_stop.set()
        self.media_stop=None

    def cancel_media(self):
        self.cancel_media_lookup()
        self.media_until=0.
        self.media_page=None
        self.media_options=()

    def invalidate(self):
        self.cancel_media()
        self.challenge=None
        if self.mic: self.mic.invalidate()
        self.turn=None

    def context(self):
        p=self.p
        return (p.run_id,p.status.get(),p.pending,p.target_pid,p.target_name,p.provider_config(),
                p.task.get("1.0","end").strip(),p.auto.get())

    def ask(self,purpose,summary):
        self.challenge=Challenge.new(purpose,self.context())
        phrase="Share this window" if purpose=="start" else "Confirm "+self.challenge.color
        self.p.approval_label.set(summary+"\n\nSay “"+phrase+"” within 40 seconds, or say “Cancel”.")
        self.feedback(summary[:82]+"   ·   Say “"+phrase+"”",summary[:180]+". Say "+phrase+".",warning=True)

    def follow(self,turn,caption,spoken):
        self.turn=(turn,self.context())
        self.reply_until=time.monotonic()+30
        self.feedback(caption,spoken)

    def select(self,result,announce=True):
        p=self.p
        if p.route.get()==DEMO_ROUTE:
            p.route.set(CHATGPT_ROUTE)
            p.route_changed()
        p.target_pid,p.target_name=result
        p.target_label.set("Target  ·  "+p.target_name)
        if announce: self.feedback(p.target_name+" selected",p.target_name+" selected.")

    def review(self):
        p=self.p
        if not self.ready: return
        a=p.pending
        note=a.describe() if a else p.approval_label.get()
        self.follow("review","Review   ·   Say “Yes”, “No”, “Status” or “Instead …”.",note[:145]+". Go ahead?")

    def apps(self):
        if host.WINDOWS:
            return self.p.mac_driver().apps()
        from AppKit import NSWorkspace
        return [(int(a.processIdentifier()),str(a.localizedName())) for a in
                NSWorkspace.sharedWorkspace().runningApplications()
                if a.activationPolicy()==0 and a.localizedName() and not a.isTerminated()
                and a.processIdentifier()!=os.getpid() and a.bundleIdentifier()!="local.glidepilot.desktop"]

    def draft(self,value):
        p=self.p
        old=p.task.get("1.0","end").strip()
        self.undo=old
        p.task.delete("1.0","end")
        p.task.insert("1.0",value)
        cue="   ·   Say “Continue”" if p.active else ""
        self.follow("answer" if p.active else "draft","Draft   ·   "+value[:110]+cue,None)

    def direct(self,req,transcript):
        p=self.p
        now=time.monotonic()
        if self.recent_open and self.recent_open[0]==req and now-self.recent_open[1]<3:
            self.feedback("Already opened")
            return
        self.invalidate()
        self.hide()
        try:
            dest,caption=natural.run(req)
        except Exception:
            self.feedback("Could not open that destination. Check the app is installed.",warning=True)
            return
        self.recent_open=(req,now)
        p.target_pid=None
        p.target_name=dest
        p.target_label.set("Target  ·  "+dest)
        p.approval_label.set(caption)
        p.add_log("Voice   ·   "+caption)
        self.feedback(caption)
        def bind(attempt=0):
            if p.active or self.recent_open!=(req,now) or p.target_name!=dest or p.target_pid: return
            match=match_app(dest,self.apps())
            if match: self.select(match,announce=False)
            elif attempt<6: p.root.after(240,lambda:bind(attempt+1))
        bind()

    def try_media(self,transcript,idle,turn):
        p=self.p
        ongoing=(p.active and p.status.get() in ("QUESTION","REVIEW")
                 and p.target_name=="Safari" and not self.challenge and not p.root.grab_current()
                 and re.search(r"\b(play|watch|put on)\b",natural.clean(p.goal))
                 and not SENSITIVE.search(p.goal))
        if not idle and not ongoing: return False
        answer=bool((ongoing and turn=="answer" and p.answering and p.status.get()=="QUESTION"
                    and re.search(r"\b(which|what)\b",p.approval_label.get(),re.I))
                    or (idle and time.monotonic()<self.media_until))
        if host.WINDOWS:return False
        req=media.intent(transcript,answer)
        if not req: return False
        try: driver=p.mac_driver()
        except Exception: return False
        expected=p.target_pid if ongoing else None
        live=self.live.on
        window=getattr(p.frame,"window_id",None) if ongoing else None
        bound=self.media_page if answer else None
        options=self.media_options if bound else ()
        if ongoing and p.pending:
            p.set_pending(None)
            p.answering=True
            p.set_status("QUESTION")
            p.approval_label.set("Checking the video request locally.")
        self.invalidate()
        stop=self.media_stop=threading.Event()
        ctx=self.context()
        self.feedback("Checking the visible video titles…")
        def worker():
            identity=None
            offered=[]
            def read():
                nonlocal identity
                page=media.safari_page(driver,stop,allow_pilot=bool(expected))
                if page:
                    if live and not page.videos and not req.search_only:
                        raise media.TitlesUnavailable()
                    key=(page.pid,page.window,page.url)
                    if identity is None and ((window and window!=page.window) or (bound and bound!=key)):
                        raise media.StalePage()
                    identity=key
                    if options:
                        if not all(v in page.videos for v in options): raise media.StalePage()
                        page=media.Page(*key,options)
                return page
            try:
                result=media.resolve(req,read,media.open_video,stop,expected,offered.extend)
            except media.TitlesUnavailable:
                result=None
            except media.StalePage:
                result="Safari changed. Please repeat the request."
            except Exception:
                result="Couldn’t check Safari. Bring YouTube to the front and try again."
            self.media_results.put((stop,ctx,result,transcript,req.answer,identity,tuple(offered)))
        threading.Thread(target=worker,daemon=True).start()
        return True

    def finish_media(self):
        while True:
            try: stop,ctx,msg,transcript,answer,identity,offered=self.media_results.get_nowait()
            except queue.Empty: return
            if stop is not self.media_stop: continue
            self.media_stop=None
            if stop.is_set() or not self.ready or ctx!=self.context(): continue
            if self.live.on and (msg is None or msg.startswith("Couldn’t check Safari")):
                self.handle(transcript,skip_media=True)
                continue
            if msg is None:
                if self.p.active:
                    self.draft(transcript)
                elif answer:
                    self.feedback("Bring the YouTube page forward and repeat the title.")
                else:
                    self.handle(transcript,skip_media=True)
                continue
            if self.p.active:
                self.p.finish("DONE" if msg.startswith("Opened ") else "STOPPED",msg)
            else:
                self.p.approval_label.set(msg)
                self.p.add_log("Voice   ·   "+msg)
            if identity and msg.startswith(("Which video?", "Results open.")):
                self.media_page=identity
                self.media_options=offered
                self.media_until=time.monotonic()+30
            self.feedback(msg)

    def handle(self,transcript,skip_media=False):
        parsed=command(transcript)
        if not parsed or not self.ready: return
        name,arg=parsed
        p=self.p
        say=self.feedback
        def warn(text): say(text,warning=True)
        previous=self.challenge
        if (previous and previous.purpose=="start" and not p.active and
                name=="draft" and natural.route(transcript) and
                previous.context==self.context()):
            # A rephrased request replaces a pending share, never confirms it.
            self.invalidate()
            p.approval_label.set("Previous sharing request cancelled")
            previous=None
        turn=self.turn[0] if self.turn and self.turn[1]==self.context() and time.monotonic()<self.reply_until else None
        idle=not (p.active or previous or p.selecting or p.settings.winfo_viewable() or p.root.grab_current())
        if self.live.on and self.live.focus and idle and self.live.foreground()!=self.live.focus:
            if name in ("draft","answer","task"):
                return warn("App changed during speech. No action taken.")
        if (name=="draft" or (name=="answer" and p.active)) and (not skip_media and p.route.get()==CHATGPT_ROUTE
                and self.try_media(arg if name=="answer" else transcript,idle,turn)):
            return
        if self.live.on and name in ("target","demo","chat","start","continue","speak"):
            return warn("Live follows the front window. Mute to switch modes.")
        if not previous and self.live.dispatch(transcript,name,arg): return
        if idle and p.route.get()==CHATGPT_ROUTE:
            req=natural.understand(transcript)
            if req:
                self.direct(req,transcript)
                return
            addressed_request=natural.route(transcript)
            if addressed_request:
                title,goal=addressed_request
                result=match_app(title,self.apps())
                if not result:
                    return warn("Open "+title+" before sharing its window.")
                self.invalidate()
                self.select(result,announce=False)
                self.draft(goal)
                return self.handle("start")
            if name=="draft":
                goal=natural.clean(arg)
                if natural.named_windows(goal):
                    self.invalidate()
                    p.target_pid=None
                    p.target_name=""
                    p.target_label.set("Target  ·  No window selected")
                    self.draft(goal)
                    return warn("I couldn't identify one window. Try “Read the note in TextEdit”.")
                if re.match(r"^(?:find|write|type|enter|click|select|scroll|show|search|look|read|tell|describe|explain|what|where|how|go|play|add|insert|summarize|summarise|change|move|check|open|close|create|make|navigate|fill|press)\b",goal):
                    if re.match(r"^(?:what|where|how)\b",goal) and not re.search(
                            r"\b(?:screen|page|note|document|window|selection|file|button|field|tab)\b",goal):
                        self.feedback("Listening   ·   "+transcript[:110])
                        return
                    # Do not reuse a stale target if the foreground check fails.
                    p.target_pid=None
                    try:
                        pid,title=p.mac_driver().foreground()
                        if pid!=os.getpid() and (pid,title) in self.apps():
                            self.select((pid,title),announce=False)
                    except Exception: pass
                    self.draft(goal)
                    if p.target_pid: return self.handle("start")
                    self.feedback("Draft ready   ·   Name the app in your request.")
                else:
                    self.feedback("Listening   ·   "+transcript[:110])
                return
        if name=="status" and previous:
            if previous.context==self.context() and previous.expires>=time.monotonic():
                msg=p.approval_label.get()
                say(msg,msg)
                return
        if previous and name in ("draft","unknown") and previous.context==self.context():
            cue="Share this window" if previous.purpose=="start" else "Confirm "+previous.color
            self.feedback("Heard “"+transcript[:40]+"”   ·   Waiting for “"+cue+"” or “Cancel”.",warning=True)
            return
        self.invalidate()
        if name=="cancel" or (previous and name=="reject"):
            if previous:
                p.approval_label.set(p.pending.describe() if p.pending else "Voice confirmation cancelled")
                say("Confirmation cancelled.","Cancelled.")
                return
            name="stop"
        if name=="stop":
            self.live.pending_speech=False
            self.live.last=None
            self.silence()
            p.stop_now()
            say("Task stopped   ·   Microphone still listening.")
            return
        if previous and name not in ("confirm","share"):
            p.approval_label.set(p.pending.describe() if p.pending else "Confirmation cancelled")
            if name in ("yes","approve"):
                return warn("Confirmation cancelled. Repeat the original command.")
        if name=="mute":
            self.disable()
            return
        if name in ("quiet","speak"):
            self.replies.set(name=="speak")
            self.reply_change()
            say("Spoken replies "+("on" if self.replies.get() else "off"),"Spoken replies on.")
            return
        if name=="help":
            self.help()
            say("Say “Hide help” to close the guide.","Describe your task. Say hide help to close this guide.")
            return
        if name=="hide":
            self.hide()
            say("Commands closed.")
            return
        if p.selecting or p.settings.winfo_viewable() or p.root.grab_current():
            warn("Finish the open dialog first.")
            return
        if name in ("compact","expand"):
            if p.compact!=(name=="compact"): p.toggle_compact()
            say("Voice is on   ·   Say “Status” to hear the current step.")
            return
        if name=="read":
            text=p.task.get("1.0","end").strip() or "The task is empty."
            say(text,text)
            return
        if name=="status":
            msg=p.status.get().lower()+". "+p.approval_label.get()
            say(msg,msg)
            return
        if name in ("confirm","share"):
            if not previous or (name=="share")!=(previous.purpose=="start") or not previous.matches(arg,self.context()):
                p.approval_label.set(p.pending.describe() if p.pending else "Confirmation expired or did not match")
                warn("Confirmation did not match. Repeat the original command.")
                return
            if previous.purpose=="start" and not p.active:
                self.hide()
                say("Sharing approved   ·   Starting task.")
                p.start(voice_confirmed=True)
            elif previous.purpose=="approve" and p.active and p.pending and p.status.get()=="REVIEW":
                p.approval_label.set(p.pending.describe())
                say("Approved   ·   Checking the target again.")
                p.approve()
            return
        if name in ("demo","chat","target","list"):
            if p.active:
                warn("Stop the current task before changing target or mode.")
                return
            if name=="list":
                msg=", ".join(title for pid,title in self.apps()) or "No other apps open."
                say(msg,msg)
                return
            if name=="target":
                result=match_app(arg,self.apps())
                if not result:
                    warn("No unique running app matched. Say list apps.")
                    return
                self.select(result)
                return
            dest=CHATGPT_ROUTE if name=="chat" else DEMO_ROUTE
            if p.route.get()!=dest:
                if p.api_key.get():
                    warn("Changing modes clears your key. Use Model settings.")
                    return
                p.route.set(dest)
                p.route_changed()
            say(dest,"Chat GPT selected. Name your target." if name=="chat" else "Demo selected.")
            return
        if name=="pause":
            if not p.active: return warn("No task running.")
            if p.status.get()=="ACTING": return warn("Input in progress. Say stop to cancel.")
            if p.status.get()!="PAUSED":
                p.stop.set()
                p.run_id+=1
                p.set_pending(None)
                p.show()
                p.set_status("PAUSED")
                p.approval_label.set("Paused. Resume to take a fresh observation or redirect to change the task.")
            say("Paused   ·   Say “resume” or “instead …”.","Paused.")
            return
        if name=="resume" or (name=="continue" and p.status.get()=="PAUSED"):
            if not p.active or p.status.get()!="PAUSED": return warn("No paused task.")
            import threading
            p.stop=threading.Event()
            p.run_id+=1
            p.answering=False
            say("Resuming with a fresh observation.")
            p.observe()
            return
        if name=="yes":
            if turn!="review": return warn("No recent review. Say approve to review the current step.")
            name="approve"
        if name in ("approve","reject"):
            if not (p.active and p.status.get()=="REVIEW" and p.pending):
                return warn("No action awaiting review.")
            if name=="reject":
                p.reject()
                say("Rejected   ·   Say “instead” followed by a correction.","Rejected. What should I do instead?")
            elif p.driver is p.demo or (p.pending.kind=="click" and p.pending.risk=="routine"
                    and not SENSITIVE.search(" ".join((p.pending.reason,p.goal,p.correction)))):
                p.approve()
                say("Approved   ·   Checking the target again.")
            else:
                self.ask("approve",p.pending.describe())
            return
        if name=="start":
            if p.active: return warn("A task is already running.")
            if not p.task.get("1.0","end").strip(): return warn("Dictate a task first.")
            if p.route.get()==DEMO_ROUTE:
                self.hide()
                say("Starting the offline demo.")
                p.start()
                return
            if not p.target_pid: return warn("Include an app in your request. Try “Open up YouTube”.")
            if p.route.get()!=CHATGPT_ROUTE:
                return warn("Use Start to review the configured provider, or say chat.")
            if p.auto.get():
                self.invalidate()
                p.start(voice_confirmed=True)
            else:
                self.ask("start",f"Share {p.target_name} and task with ChatGPT? Review clicks.")
            return
        if name=="continue":
            if not p.active or p.status.get() not in ("QUESTION","PAUSED"):
                return warn("No answer waiting. Say instead, followed by your correction.")
            if not p.task.get("1.0","end").strip(): return warn("Say answer and your reply.")
            say("Direction sent. Checking the target.")
            p.redirect()
            return
        if name=="draft" and not p.active and arg.split()[0] in ("in","open","using","on"):
            target=addressed(arg,self.apps())
            if target:
                result,arg=target
                self.select(result)
                if not arg: return
        if name=="draft" and p.active and p.status.get()!="QUESTION":
            say("Task running   ·   Say “Instead …” to change direction, or “Stop”.")
            return
        if name in ("task","answer","append","draft","undo","clear"):
            if p.active and p.status.get()=="ACTING": return warn("Wait for the action or say stop.")
            if name=="undo" and self.undo is None: return warn("No previous draft.")
            if name=="answer" and not p.active: return warn("No active task to redirect.")
            if p.active and p.status.get()!="QUESTION":
                p.stop.set()
                p.run_id+=1
                p.set_pending(None)
                p.show()
                p.set_status("QUESTION")
                p.approval_label.set("Check the revised direction. Say “continue” or click Redirect.")
            if name=="clear": arg=""
            if name=="undo": arg=self.undo
            if name=="append": arg=(p.task.get("1.0","end").strip()+" "+arg).strip()
            self.draft(arg)
            return
        warn("Command unclear. No action taken.")
