"""Explicit commands and free-form, local drafts. There is no wake phrase."""
from __future__ import annotations
import re
import time
import secrets
from dataclasses import dataclass

COLORS=("red","yellow","blue","green")
WORDS={
    "stop":"stop","stop now":"stop","emergency stop":"stop","stop task":"stop","cancel task":"stop",
    "cancel":"cancel","stop listening":"mute","mute":"mute","mute microphone":"mute",
    "mute the microphone":"mute","microphone off":"mute","go to sleep":"mute",
    "start":"start","start task":"start","get started":"start","run task":"start","run it":"start",
    "approve":"approve","approve action":"approve","yes":"yes","go ahead":"yes","do it":"yes",
    "reject":"reject","no":"reject","reject action":"reject","no thanks":"reject",
    "pause":"pause","hold on":"pause","wait":"pause","resume":"resume",
    "continue":"continue","send answer":"continue","help":"help","show help":"help",
    "show commands":"help","commands":"help","hide help":"hide","hide commands":"hide",
    "close help":"hide","status":"status","repeat":"status","read the task":"read",
    "read task":"read","read action":"status","compact":"compact","expand":"expand",
    "quiet":"quiet","quiet mode":"quiet","speak":"speak","spoken replies":"speak",
    "chatgpt":"chat","use chatgpt":"chat","chat":"chat","chat mode":"chat","use chat":"chat","chat g p t":"chat","use chat g p t":"chat",
    "demo":"demo","demo mode":"demo","switch to demo":"demo","use demo":"demo",
    "clear":"clear","clear task":"clear","list apps":"list","what can i say":"help",
    "undo":"undo","undo draft":"undo","share window":"share","share the window":"share","share my window":"share",
    "share this window":"share","please share this window":"share",
    "please share the window":"share","share the window please":"share"
}
ALIASES={"browser":"safari","the browser":"safari","editor":"textedit","the editor":"textedit",
         "text edit":"textedit","text":"textedit","google chrome":"googlechrome","chat g p t":"chatgpt",
         "visual studio code":"code"}
def normal(text):
    return " ".join(text.lower().strip(" .,?!").split())

def command(text):
    words=normal(text)
    if not words: return None
    if words in WORDS: return WORDS[words],""
    if words in ("confirm "+c for c in COLORS): return "confirm",words.split()[-1]
    for head,kind in (("target","target"),("switch to","target"),("use","target"),("new task","task"),
                      ("task","task"),("answer","answer"),("redirect","answer"),
                      ("no instead","answer"),("instead","answer"),("append","append")):
        if words.startswith(head+" "):
            return kind,words[len(head)+1:].strip(" ,")
    if words.split()[0] in {"approve","confirm","reject","start","target","stop","cancel","yes","share","mute"}:
        return "unknown",""
    return "draft",words

def app_key(name):
    value=normal(name)
    return re.sub(r"[^\w]","",ALIASES.get(value,value))

def match_app(name,apps):
    matches=[(pid,title) for pid,title in apps if app_key(title)==app_key(name)]
    return matches[0] if len(matches)==1 else None

def addressed(text,apps):
    """Recognize 'in Safari find ...' or 'open TextEdit and ...' against running apps."""
    prefix,_,tail=text.partition(" ")
    if prefix not in ("in","open","using","on"): return None
    parts=tail.split()
    for length in range(min(6,len(parts)),0,-1):
        result=match_app(" ".join(parts[:length]),apps)
        if result:
            rest=" ".join(parts[length:]).removeprefix("and ")
            return result,rest
    return None

@dataclass(frozen=True)
class Challenge:
    purpose: str
    color: str
    context: tuple
    expires: float

    @classmethod
    def new(cls,purpose,context):
        return cls(purpose,"" if purpose=="start" else secrets.choice(COLORS),context,time.monotonic()+40.)

    def matches(self,color,context):
        return self.color==color and time.monotonic()<self.expires and self.context==context
