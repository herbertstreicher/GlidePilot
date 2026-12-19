"""Session-scoped voice steering. No audio, screenshots or transcripts persisted."""
from __future__ import annotations
import re
import time
import os
from providers import CHATGPT_ROUTE
from natural import clean,understand,route
import navigation

DIRECTION=re.compile(r"^(?:play|watch|put on|find|search|scroll|go|show|open|close|read|describe|select|click|type|write|enter|fill|make|check|summari[sz]e|explain|move|change|switch|navigate|look|tell|choose|highlight|point|press|bring|take|zoom|edit|add|create|insert|replace|remove|sort|filter|compare|go back|what|where|which|how|why|who|when|can|could|let's|i want|i need)\b")
FOLLOW=re.compile(r"^(?:the |that |this |those |these |no[, ]|instead |actually |other |next\b|previous\b|first\b|second\b|third\b|last\b|more\b|less\b|further\b|a bit\b|again\b|back\b|up\b|down\b|left\b|right\b|now |and )")
def useful(text,recent=False):
    t=clean(text)
    if not t or len(t)>600 or re.search(r"^(?:never|don't|do not|ignore|nothing|cancel|stop)\b",t): return False
    return bool(navigation.exact(text) or DIRECTION.match(t) or (recent and FOLLOW.match(t)))

class Session:
    def __init__(self,voice):
        self.v=voice
        self.p=voice.p
        self.on=False
        self.pending_speech=False
        self.last=None
        self.focus=None
        self.deadline=0.
        self.mouse=None

    def clear(self):
        self.on=False
        self.pending_speech=False
        self.focus=self.last=self.mouse=None
        self.v.live_label.set("Live")
        self.v.live_note.set("Live sends the front window to ChatGPT and acts directly")

    def toggle(self):
        if self.on:
            self.v.disable()
            return
        p=self.p
        if p.active or self.v.challenge or p.route.get()!=CHATGPT_ROUTE or p.settings.winfo_viewable():
            self.v.feedback("Finish the current task and select ChatGPT via Codex first.",warning=True)
            return
        self.v.invalidate()
        self.on=True
        self.v.replies.set(False)
        self.v.silence()
        self.v.live_label.set("End live")
        self.v.live_note.set("LIVE   ·   ChatGPT sees the active window on request")
        self.v.feedback("Speak about the window in front. Mute to end.")
        if not self.v.mic: self.v.toggle()
        if self.on and not p.compact: p.toggle_compact()

    def foreground(self):
        try:
            pid,title=self.p.mac_driver().foreground()
            if pid and pid!=os.getpid():
                return (pid,title)
        except Exception: pass
        return None

    def voice_start(self):
        if not self.on: return
        p=self.p
        self.focus=self.foreground()
        self.v.cancel_media_lookup()
        if p.active and p.status.get() in ("OBSERVING","THINKING","ACTING"):
            # Stop old work immediately. Keep the current audio revision until final.
            p.stop.set()
            p.run_id+=1
            p.set_pending(None)
            self.pending_speech=True
            p.status.set("PAUSED")
            p.approval_label.set("Listening for a correction…")
            p.show()
            self.v.feedback("Listening…")

    def remember(self,status):
        p=self.p
        if self.on and status=="DONE":
            self.last=(p.target_pid,p.goal[:220],p.correction[:180])
            self.deadline=time.monotonic()+45
        else: self.last=None

    def dispatch(self,transcript,name,arg):
        p=self.p
        if not self.on or name not in ("draft","answer","task"): return False
        if p.settings.winfo_viewable() or p.root.grab_current() or p.selecting: return True
        t=clean(arg if name!="draft" else transcript)
        question=p.active and p.status.get()=="QUESTION" and p.answering and time.monotonic()<self.v.reply_until
        recent=p.active or bool(self.last and time.monotonic()<self.deadline)
        if not (question or name in ("answer","task") or useful(t,recent)):
            self.v.feedback("Paused   ·   Speak to steer or say Resume." if self.pending_speech else "Listening")
            return True
        if re.match(r"^(?:don't|never|do not|stop|cancel)\b",t):
            p.stop_now()
            return True
        if re.search(r"\b(?:password|passcode|verification code|secret key|api key|credit card|recovery seed|one.time code)\b",t):
            self.v.feedback("Handle private credentials yourself.",warning=True)
            return True
        current=self.foreground()
        if self.focus and self.focus!=current and not (p.active and not current and p.mac_driver().foreground()[0]==os.getpid()):
            self.v.feedback("The front app changed while you spoke. No request sent.",warning=True)
            return True
        self.focus=None
        self.pending_speech=False
        direct=understand(t)
        if direct:
            if p.active: p.stop_now()
            self.last=None
            self.v.direct(direct,t)
            return True
        if p.active:
            if not current and p.mac_driver().foreground()[0]!=os.getpid():
                p.stop_now()
                self.v.feedback("The selected app is no longer in front.",warning=True)
                return True
            if current and current[0]!=p.target_pid:
                p.stop_now()
            else:
                if p.status.get()=="ACTING":
                    p.stop.set()
                    p.run_id+=1
                    p.status.set("PAUSED")
                self.v.invalidate()
                self.v.draft(t)
                self.v.feedback("Updating   ·   "+t)
                p.redirect()
                return True
        if not current or current not in self.v.apps():
            self.v.feedback("Bring the window you want to use to the front.",warning=True)
            return True
        named=route(t)
        if named and named[0].casefold()!=current[1].casefold():
            self.v.feedback("Bring "+named[0]+" forward before sharing it.",warning=True)
            return True
        self.v.invalidate()
        self.v.select(current,announce=False)
        self.v.draft(t)
        self.v.feedback(current[1]+"   ·   "+t)
        p.start(voice_confirmed=True)
        return True

    def take_over(self):
        p=self.p
        if not self.on or not p.active or p.status.get()!="THINKING": return
        try:
            d=p.mac_driver()
            pid=d.foreground()[0]
            windows=getattr(d,'platform',None)=='windows'
            if windows:
                import win32api
                new=win32api.GetCursorPos()
            else:
                xy=d.q.CGEventGetLocation(d.q.CGEventCreate(None))
                new=(float(xy.x),float(xy.y))
            previous=self.mouse
            self.mouse=new
            typing=(any(win32api.GetAsyncKeyState(k)&0x8000 for k in range(8,256)) if windows else hasattr(d.q,"CGEventSourceSecondsSinceLastEventType") and
                    d.q.CGEventSourceSecondsSinceLastEventType(d.q.kCGEventSourceStateHIDSystemState,d.q.kCGEventKeyDown)<.12)
            if previous and (pid not in (p.target_pid,os.getpid()) or typing or
                    sum((a-b)**2 for a,b in zip(new,previous))>64):
                p.stop.set()
                p.run_id+=1
                p.set_pending(None)
                p.set_status("PAUSED")
                p.show()
                self.v.feedback("Paused for you. Say Resume or give a new direction.")
        except Exception: pass
