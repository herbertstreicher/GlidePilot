"""Local, full-utterance actions. Never interpret speech as a shell command or URL."""
import re
import subprocess
import tempfile
from pathlib import Path
from dataclasses import dataclass
from voice_commands import normal
from host import WINDOWS

SITES={
    'youtube':('YouTube','https://www.youtube.com/'),
    'youtube music':('YouTube Music','https://music.youtube.com/'),
    'google':('Google','https://www.google.com/'),
    'google maps':('Google Maps','https://maps.google.com/'),
    'gmail':('Gmail','https://mail.google.com/'),
    'wikipedia':('Wikipedia','https://www.wikipedia.org/'),
    'github':('GitHub','https://github.com/'),
    'chatgpt':('ChatGPT','https://chatgpt.com/'),
}
APPS={'safari':('Safari','com.apple.Safari'),'textedit':('TextEdit','com.apple.TextEdit'),
      'finder':('Finder','com.apple.finder'),'notes':('Notes','com.apple.Notes'),
      'calendar':('Calendar','com.apple.iCal'),'calculator':('Calculator','com.apple.calculator'),
      'mail':('Mail','com.apple.mail'),'music':('Music','com.apple.Music'),
      'maps':('Maps','com.apple.Maps'),'chrome':('Google Chrome','com.google.Chrome')}
if WINDOWS:
    APPS.update({name.casefold():(name,None) for name in ('Notepad','Microsoft Edge','Paint','File Explorer','Firefox','Outlook')})
    APPS.update({'textedit':('Notepad',None),'finder':('File Explorer',None),'safari':('Microsoft Edge',None),
                 'edge':('Microsoft Edge',None)})

@dataclass(frozen=True)
class Request:
    kind: str
    key: str
    text: str=''

def clean(text):
    t=normal(text).replace('’',"'")
    t=re.sub(r'^(?:(?:hey|okay|ok|please|now)[, ]+)*(?:(?:(?:can|could|would|will) you|i want (?:you )?to|i(?: would|\'d) like (?:you )?to) (?:please )?)?', '',t)
    t=re.sub(r'(?:,? please| for me)+$','',t.strip(' ,'))
    for pat,repl in ((r'\byou[ -]tube\b','youtube'),(r'\btext[ -]edit\b','textedit'),
                     (r'\bchat g ?p ?t\b','chatgpt'),(r'\bgoogle chrome\b','chrome'),
                     (r'\b(?:my |the )?browser\b','safari')):
        t=re.sub(pat,repl,t)
    # Some English voices reduce "in TextEdit" to "and TextEdit".
    if re.match(r"^(?:write|type|enter|put|open a new document|create a new document) ",t):
        t=re.sub(r' and textedit$', ' in textedit', t)
    return t.strip(' ,')

def understand(text):
    if WINDOWS:text=re.sub(r'(?i)\bnotepad\b','textedit',text)
    t=clean(text)
    # Only exact, affirmative requests can trigger a local action.
    m=re.fullmatch(r'(?:open(?: up)?|bring up|go to|take me to|pull up|launch|start|show me|switch to|visit|navigate to|let\'s open) (?:the )?(.+?)(?: in (?:a new tab in )?safari| on safari| in a new tab)?',t)
    if m:
        key=m[1].removesuffix(' website').removesuffix(' app')
        key={'youtube.com':'youtube','www.youtube.com':'youtube','youtube home page':'youtube','youtube homepage':'youtube'}.get(key,key)
        # Only repair the observed homophone in explicit opening requests.
        if key=='your tube' and t.startswith(('open ', 'go to ', 'take me to ')):
            key='youtube'
        if key in SITES: return Request('site',key)
        if key in APPS: return Request('app',key)
    if re.fullmatch(r'(?:open|create|make|start)(?: up)? (?:a )?(?:new |blank )?(?:textedit (?:document|file|note)|(?:document|file|note) in textedit)',t):
        return Request('note','textedit')
    # Local dictation creates an isolated new document. It never edits or replaces an existing file.
    m=re.fullmatch(r'(?:(?:open(?: up)?|launch|start) textedit,? (?:and |then )?|in textedit,? |(?:create|open) a new (?:document|note) in textedit and )(?:type|write|enter|put)(?: the words?)? (.+)',t)
    if not m:
        m=re.fullmatch(r'(?:write|type|enter|put)(?: the words?)? (.+?) (?:in|into) (?:a new (?:document in )?)?textedit',t)
    if m and len(m[1])<=600 and not re.search(r'\b(?:and then|and (?:send|save|email|click|open|delete|share|post|submit|publish))\b',m[1]):
        return Request('note','textedit',m[1].strip(' "“”'))
    return None

def named_windows(text):
    t=clean(text)
    return [key for key in ('textedit','safari','finder','calendar','chrome','notes')
            if re.search(r'\b'+key+r'\b', t) and
            (key!='notes' or re.search(r'(?:^|\b(?:in|using|on|with) )notes(?:$|[, ])', t))]

def route(text):
    """Extract a window request without executing it or uploading any speech."""
    t=clean(text)
    if not t or re.match(r"^(?:don't|do not|never|stop|cancel|no)\b",t): return None
    named=named_windows(t)
    if len(named)>1: return None
    # A headset can merge "say in" into "saying" or omit a preposition.
    if named==['textedit'] and re.fullmatch(r'what (?:is|does) (?:the |this )?notes? (?:say|saying),? textedit', t):
        return ('TextEdit','what does the note say')
    if len(named)==1 and named[0]!='notes':
        m=re.fullmatch(r'((?:what|read|describe|summari[sz]e|show|tell) .+?),? '+named[0],t)
        if m and not re.search(r'\b(?:in|into|on|with|using)$',m[1]):
            return (APPS[named[0]][0],m[1])
    for app in (tuple(APPS) if WINDOWS else ('safari','textedit','finder','notes','calendar','chrome')):
        # Resolve app at either end or in a phrase such as 'find X in Safari and ...'.
        m=re.fullmatch(r'(?:(?:open(?: up)?|use|using|in|on|with|go to|switch to) )?'+app+r'[, ]+(?:(?:and|then) )?(.+)',t)
        if m: return (APPS[app][0],m[1].lstrip(', '))
        m=re.fullmatch(r'(.+?) (?:in|into|using|on|with) '+app+r'(?: (and .+))?',t)
        if m: return (APPS[app][0],m[1]+(' '+m[2] if m[2] else ''))
    if re.match(r'(?:search|find|look up|play|show me|open|go to)\b',t) and re.search(r'\b(?:youtube|google|wikipedia)\b',t):
        return ('Safari',t)
    return None

def run(req):
    if WINDOWS:
        import os
        from winpilot.controls import launch
        if req.kind=='site':
            name,url=SITES[req.key]
            os.startfile(url)
            return 'Browser','Opened '+name
        if req.kind=='note':
            path=Path(tempfile.mkdtemp(prefix='GlidePilot-'))/'GlidePilot note.txt'
            path.write_text(req.text,encoding='utf-8')
            os.startfile(path)
            return 'Notepad','Opened a new note. Use Save As to keep it.'
        if req.kind=='app':
            app=APPS[req.key][0]
            if launch(app,lambda:True):return app,'Opened '+app
        raise ValueError('Cannot launch destination')
    if req.kind=='site':
        name,url=SITES[req.key]
        # Safari is explicit so an unrelated default URL handler cannot receive commands.
        args=['-b',APPS['safari'][1],url]
        dest='Safari'
        caption='Opened '+name+' in Safari'
    elif req.kind=='app':
        dest,bundle=APPS[req.key]
        args=['-b',bundle]
        caption='Opened '+dest
    elif req.kind=='note' and req.key=='textedit':
        dest='TextEdit'
        path=Path(tempfile.mkdtemp(prefix='GlidePilot-'))/'GlidePilot note.txt'
        with path.open('x',encoding='utf-8') as f: f.write(req.text)
        args=['-b',APPS['textedit'][1],str(path)]
        caption='New TextEdit note   ·   Use Save As to keep it'
    else: raise ValueError('Unknown action')
    subprocess.run(['/usr/bin/open',*args],check=True,timeout=5,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return dest,caption
