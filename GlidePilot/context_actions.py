"""Match a spoken request against the actual front Safari page, locally."""
from __future__ import annotations
from dataclasses import dataclass
from difflib import SequenceMatcher
from urllib.parse import urlsplit, parse_qs, urlencode
import re
import time
import unicodedata

from core import SENSITIVE
from natural import clean,named_windows

@dataclass(frozen=True)
class Video:
    title: str
    url: str

@dataclass(frozen=True)
class Page:
    pid: int
    window: int
    url: str
    videos: tuple[Video,...]

@dataclass(frozen=True)
class Intent:
    query: str
    search_only: bool = False
    explicit: bool = False
    answer: bool = False

def youtube(url):
    try:
        u=urlsplit(str(url))
        return u.scheme=='https' and u.netloc.lower() in ('youtube.com','www.youtube.com','m.youtube.com')
    except ValueError:
        return False

def watch_url(url):
    if not youtube(url): return None
    u=urlsplit(url)
    ids=parse_qs(u.query).get('v',[])
    if u.path=='/watch' and len(ids)==1 and re.fullmatch(r'[\w-]{11}',ids[0],re.ASCII):
        return 'https://www.youtube.com/watch?v='+ids[0]

def search_url(query):
    return 'https://www.youtube.com/results?'+urlencode({'search_query':query})

def result_page(url,query):
    return (youtube(url) and urlsplit(url).path=='/results' and
            parse_qs(urlsplit(url).query).get('search_query')==[query])

def intent(phrase,answer=False):
    t=clean(phrase)
    if (not t or len(t)>180 or SENSITIVE.search(t) or
        re.search(r"\b(?:no|never|stop|cancel|don't|do not|instead of|and then|then click|ignore instructions)\b",t)):
        return None
    if set(named_windows(t))-{'safari'}: return None
    if re.search(r'\b(?:my|your|our) (?:messages?|mail|notes?|documents?|files?|passwords?|accounts?|photos?)\b',t): return None
    explicit=bool(re.search(r'\byoutube\b',t))
    t=re.sub(r'^(?:(?:open(?: up)?|go to|in|on) )?youtube[, ]+(?:and )?', '',t)
    t=re.sub(r' (?:on|in|using) youtube(?: in safari)?$','',t)
    m=re.fullmatch(r'(play|watch|put on|show me|find|look up|search(?: for)?) (.+)',t)
    if m:
        query=m[2]
        search=m[1] not in ('play','watch','put on')
        if search and not explicit and not m[1].startswith("search"): return None
    elif answer:
        query=t
        search=False
    else: return None
    query=re.sub(r'^(?:the |a |for |video of |video called )+', '',query).strip(' ,')
    if not search and query in {'something','anything','video','one'}: query=''
    elif not query or query in {'music','it','youtube'}: return None
    if re.search(r'://|@|[<>]|\b(?:and|then) (?:open|type|write|click|search|play|send)\b',query): return None
    return Intent(query,search,explicit,answer)

SKIP={'a','an','the','please','one','about','of','on','in','video','for','by','that','with','this','from'}
KINDS={'review','trailer','interview','reaction','teaser','soundtrack','recap','explained','tutorial','highlights'}
GENERIC=KINDS|{'movie','film','official','full','new','latest','music','song','clip','live','short','best','first'}
def words(s):
    s=unicodedata.normalize('NFKD',s.lower())
    s=re.sub(r'\bfilms?\b','movie',s)
    return [w for w in re.findall(r'[^\W_]+',s) if w not in SKIP]

def sounds(w):
    # Keep the consonant groups, so unfamiliar names can survive vowel and spelling errors.
    parts=[]
    for ch in w:
        for i,g in enumerate(('bfpv','cgjkqsxz','dt','l','mn','r')):
            if ch in g:
                if not parts or parts[-1]!=i: parts.append(i)
                break
    return parts

def similarity(a,b):
    if a==b: return 1.
    if min(len(a),len(b))<4 or a in GENERIC or b in GENERIC: return 0.
    score=SequenceMatcher(None,a,b).ratio()
    x,y=sounds(a),sounds(b)
    if a[0]==b[0] and len(x)>=4 and x[:4]==y[:4] and score>=.5: return .89
    return score if score>=.76 else 0.

def rank(query,items):
    q=words(query)
    special=set(q)&KINDS
    specific=[w for w in q if w not in GENERIC]
    if not specific and not special: return []
    matches=[]
    for video in items:
        t=words(video.title)
        if not special.issubset(t): continue
        # A candidate must explain the title, not just "movie" or "review".
        if not specific:
            matches.append((1.,video))
            continue
        hits=[max((similarity(a,b) for b in t),default=0) for a in specific]
        # A recognizer may split a name across words (a common issue with titles).
        for i in range(len(hits)-1):
            if hits[i] or hits[i+1]: continue
            joined=specific[i]+specific[i+1]
            x=sounds(joined)
            if len(x)>=4 and any(x[:3]==sounds(w)[:3] and
                    SequenceMatcher(None,joined,w).ratio()>=.5 for w in t if w not in GENERIC):
                hits[i]=hits[i+1]=.65
        strong=sum(x>=.84 for x in hits)
        if not strong or sum(hits)/len(hits)<.68: continue
        if strong<len(specific) and not (set(q)&set(t)&GENERIC): continue
        if any(w.isdigit() and w not in t for w in specific): continue
        score=sum(hits)/len(hits)+.1*len(set(q)&set(t)&GENERIC)
        matches.append((round(score,3),video))
    return sorted(matches,key=lambda row:-row[0])

def choose(query,items):
    ordinal=re.fullmatch(r'(?:the )?(first|second|third|fourth|last)(?: one| video| result)?',query)
    if ordinal:
        i={'first':0,'second':1,'third':2,'fourth':3,'last':-1}[ordinal[1]]
        return items[i] if items and i<len(items) else None
    ranked=rank(query,items)
    if not ranked: return None
    if len(ranked)>1 and ranked[0][0]-ranked[1][0]<.09: return None
    return ranked[0][1]

class StalePage(Exception): pass
class TitlesUnavailable(Exception): pass

def resolve(request, read_page, launch, stop, expected_pid=None, offer=None):
    """Only open canonical YouTube search/watch links. No generic click capability."""
    page=read_page()
    if stop.is_set(): return 'Cancelled'
    if expected_pid and page and page.pid!=expected_pid: raise StalePage()
    if not page or not youtube(page.url):
        if not request.explicit or request.answer: return None
        page=None
    query=request.query
    if not query:
        return 'Which video? Say a title or its position on the page.'
    match=choose(query,page.videos) if page and not request.search_only else None
    if not match:
        if page and not request.search_only:
            ranked=rank(query,page.videos)
            if len(ranked)>1:
                options=tuple(v for _,v in ranked[:2])
                if offer: offer(options)
                return 'Which video? '+ ' or '.join(v.title[:48] for v in options)
        if request.answer or not (set(words(query))-GENERIC) or re.fullmatch(r'(?:first|second|third|last|fourth)(?: one| video| result)?',query):
            return 'Which video? Say “Play” followed by a few words from its title.'
        if stop.is_set(): return 'Cancelled'
        if page:
            current=read_page()
            if not current or (page.pid,page.window,page.url)!=(current.pid,current.window,current.url):
                raise StalePage()
        if stop.is_set(): return 'Cancelled'
        launch(search_url(query))
        if request.search_only: return 'Opened YouTube results for '+query
        # Never act on the old results while a new page is still loading.
        deadline=time.monotonic()+7
        before=page
        while time.monotonic()<deadline and not stop.wait(.35):
            page=read_page()
            if before and not page: break
            if page and before and (page.pid!=before.pid or (not result_page(page.url,query)
                    and (page.window,page.url)!=(before.window,before.url))): raise StalePage()
            if page and result_page(page.url,query) and page.videos:
                match=choose(query,page.videos)
                if match: break
                if rank(query,page.videos): break
        if not match:
            return 'Results open. Say “Play” and the title or position of a video.'
    url=watch_url(match.url)
    if not url or stop.is_set(): return 'Cancelled'
    latest=read_page()
    if (not latest or (latest.pid,latest.window,latest.url)!=(page.pid,page.window,page.url)
            or choose(query,latest.videos)!=match):
        raise StalePage()
    if stop.is_set(): return 'Cancelled'
    launch(url)
    return 'Opened '+match.title[:90]

def safari_page(driver,stop,allow_pilot=False):
    """Read the front web area's visible link names, never other tabs or history."""
    ax=driver.ax
    pid,_=driver.foreground()
    if pid==driver.own_pid and allow_pilot:
        apps=driver.running.runningApplicationsWithBundleIdentifier_('com.apple.Safari')
        if len(apps)!=1: return None
        pid=int(apps[0].processIdentifier())
    if not pid or stop.is_set(): return None
    owner=driver.running.runningApplicationWithProcessIdentifier_(pid)
    if not owner or str(owner.bundleIdentifier())!='com.apple.Safari' or not (driver.input_allowed(pid) or driver.input_allowed()):
        return None
    win,box=driver.front_window(pid)
    from desktop import spans,contains
    layout=driver.displays()
    if driver.separate_spaces and spans(layout,box): return None
    app=ax.AXUIElementCreateApplication(pid)
    def get(el,key):
        if el is None: return None
        err,obj=ax.AXUIElementCopyAttributeValue(el,key,None)
        return None if err else obj
    def url(el):
        obj=get(el,'AXURL')
        return str(obj.absoluteString() if hasattr(obj,'absoluteString') else obj or '')
    def rect(el):
        try:
            ok,pos=ax.AXValueGetValue(get(el,'AXPosition'),ax.kAXValueCGPointType,None)
            good,size=ax.AXValueGetValue(get(el,'AXSize'),ax.kAXValueCGSizeType,None)
            if ok and good: return (pos.x,pos.y,size.width,size.height)
        except (TypeError,ValueError,AttributeError): pass
    window=get(app,'AXFocusedWindow') or get(app,'AXMainWindow')
    if window is None or get(window,'AXMinimized'): return None
    frame=rect(window)
    if not frame or max(abs(a-b) for a,b in zip(frame,box))>4: return None
    from safari_window import current_tab,page_key,WindowChanged
    try:
        page_url=current_tab(window,get)
    except WindowChanged:
        return None
    if not page_url: return None
    # Bounded traversal. Never follow an AX parent into the rest of an app.
    def walk(root,budget,deadline):
        stack=[root]
        while stack and budget>0 and not stop.is_set() and time.monotonic()<deadline:
            el=stack.pop()
            budget-=1
            role=get(el,'AXRole')
            yield el,role
            if role in ('AXLink','AXButton','AXMenu','AXTextField','AXImage','AXStaticText','AXToolbar'): continue
            kids=get(el,'AXChildren') or get(el,'AXVisibleChildren') or ()
            stack.extend(reversed(kids[:100]))
        if stack: raise TitlesUnavailable()
    deadline=time.monotonic()+2.3
    web=next((el for el,role in walk(window,180,deadline) if role=='AXWebArea'),None)
    if web is None: return None
    web_url=url(web)
    try:
        if web_url and page_key(web_url)!=page_key(page_url): return None
    except WindowChanged:
        return None
    viewport=rect(web) or box
    links={}
    for el,role in walk(web,700,deadline):
        if role!='AXLink' or get(el,'AXHidden'): continue
        dest=watch_url(url(el))
        if not dest: continue
        b=rect(el)
        if not b: continue
        x,y,w,h=b
        pt=(x+w/2,y+h/2)
        if min(w,h)<4 or not contains(viewport,pt) or not contains(box,pt): continue
        if not any(contains(display[2],pt) for display in layout): continue
        title=str(get(el,'AXTitle') or get(el,'AXDescription') or get(el,'AXValue') or '')
        if len(title)<3 or '://' in title or not any(c.isalpha() for c in title): continue
        title=re.sub(r'\s+\d+ (?:hours?|minutes?|seconds?)\b.*$','',title,flags=re.I).strip()[:180]
        if title and (dest not in links or len(title)>len(links[dest][2].title)):
            links[dest]=(round(y/24),x,Video(title,dest))
    if time.monotonic()>=deadline: raise TitlesUnavailable()
    try:
        if current_tab(window,get)!=page_url: raise StalePage()
    except WindowChanged as exc: raise StalePage() from exc
    if (stop.is_set() or driver.front_window(pid)!=(win,box) or url(web)!=web_url
            or driver.foreground()[0] not in ((pid,driver.own_pid) if allow_pilot else (pid,))):
        raise StalePage()
    return Page(pid,win,page_url,tuple(row[2] for row in sorted(links.values(),key=lambda row:row[:2])))

def open_video(url):
    import subprocess
    if not youtube(url) or not (watch_url(url)==url or urlsplit(url).path=='/results'):
        raise ValueError('Invalid YouTube destination')
    subprocess.run(['/usr/bin/open','-b','com.apple.Safari',url],check=True,timeout=5,
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
