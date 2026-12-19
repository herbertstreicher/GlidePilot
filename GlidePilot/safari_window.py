"""Safari identity and tab verification for GlidePilot's video route."""
from dataclasses import dataclass
import time
from urllib.parse import urlsplit,parse_qs
from context_actions import youtube, result_page, search_url, watch_url

class WindowChanged(RuntimeError): pass

def ax_url(window,get):
    """Read the top-level document and browser chrome. Don't descend into web frames."""
    def string(v):
        return str(v.absoluteString() if hasattr(v,'absoluteString') else v or '')
    urls=[]
    doc=string(get(window,'AXDocument'))
    if doc: urls.append(doc)
    stack=[window]
    for _ in range(260):
        if not stack: break
        el=stack.pop()
        role=get(el,'AXRole')
        if role=='AXWebArea':
            address=string(get(el,'AXURL'))
            if address: urls.append(address)
            continue
        if role in ('AXTextField','AXComboBox'):
            if get(el,'AXIdentifier')=='WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD':
                if get(el,'AXFocused'): raise WindowChanged('Safari is editing the address.')
                address=string(get(el,'AXValue'))
                if address.startswith(('https://','http://')): urls.append(address)
            continue
        if role in ('AXLink','AXButton','AXMenu','AXImage','AXStaticText'): continue
        stack.extend(reversed((get(el,'AXChildren') or ())[:80]))
    return urls

def page_key(url):
    if not youtube(url): raise WindowChanged("Expected a YouTube page.")
    parsed=urlsplit(url)
    if parsed.path=='/results':
        terms=parse_qs(parsed.query).get('search_query',[])
        if len(terms)!=1: raise WindowChanged("Conflicting search terms.")
        return ('results',terms[0])
    if parsed.path=='/watch':
        watch=watch_url(url)
        if not watch: raise WindowChanged("Missing video identity.")
        return ('watch',watch)
    return ('page',parsed.netloc.lower(),parsed.path.rstrip('/'),parsed.query)

def current_tab(window,get):
    """Identify the top-level URL, tolerating Safari's different encodings."""
    urls=ax_url(window,get)
    if not urls: return None
    identity=page_key(urls[0])
    if not all(page_key(v)==identity for v in urls[1:]):
        raise WindowChanged("Safari tab is changing.")
    return urls[0]

def verified_url(window,get,query):
    urls=ax_url(window,get)
    if not urls: return None
    if any(not youtube(url) for url in urls): raise WindowChanged('Unexpected page origin.')
    if all(result_page(url,query) for url in urls): return search_url(query)
    watch=watch_url(urls[0])
    if watch and all(watch_url(url)==watch for url in urls): return watch
    raise WindowChanged('Waiting for consistent Safari addresses.')

def key(t):
    return ' '.join(str(t).casefold().split())

@dataclass(frozen=True)
class Window:
    pid:int
    wid:int
    box:tuple
    title:str
    address:str|None

def safari_window(driver,query):
    pid,_=driver.foreground()
    app=driver.running.runningApplicationWithProcessIdentifier_(pid) if pid else None
    if not app or str(app.bundleIdentifier())!='com.apple.Safari':
        raise WindowChanged('Safari is not in front.')
    wid,box=driver.front_window(pid)
    info=next((w for w in driver.windows() if w['kCGWindowNumber']==wid and w['kCGWindowOwnerPID']==pid),None)
    if info is None: raise WindowChanged('Safari window moved.')
    title=str(info.get('kCGWindowName',''))
    address=None
    if driver.input_allowed(pid) or driver.input_allowed():
        ax=driver.ax
        def get(el,k):
            if el is None: return None
            err,val=ax.AXUIElementCopyAttributeValue(el,k,None)
            return None if err else val
        win=get(ax.AXUIElementCreateApplication(pid),'AXFocusedWindow')
        if win is None: raise WindowChanged('No focused Safari window.')
        name=str(get(win,'AXTitle') or '')
        if name and title and key(name)!=key(title):
            raise WindowChanged('Front and focused window titles differ.')
        title=name or title
        address=verified_url(win,get,query)
    if not title: raise WindowChanged('Safari window title unavailable.')
    if driver.foreground()[0]!=pid or driver.front_window(pid)!=(wid,box):
        raise WindowChanged('Window changed while reading Safari.')
    return Window(pid,wid,box,title,address)

def valid_window(w,expected_title,expected_url):
    if not youtube(expected_url) or key(w.title)!=key(expected_title): return False
    return w.address is None or w.address==expected_url

def wait_window(driver,query,title,url,stop,timeout=16):
    from desktop_check import tick
    deadline=time.monotonic()+timeout
    first=None
    reason='No matching window.'
    while not stop.is_set() and time.monotonic()<deadline:
        tick()
        try:
            current=safari_window(driver,query)
            if valid_window(current,title,url):
                if first and current==first[0] and time.monotonic()-first[1]>.65:
                    return current
                if not first or first[0]!=current: first=(current,time.monotonic())
                continue
            reason='Window title does not match the expected YouTube page.' if key(title)!=key(current.title) else 'Unexpected tab address.'
        except WindowChanged as exc: reason=str(exc)
        first=None
    raise WindowChanged(reason)

def check_window(driver,query,expected):
    from desktop_check import tick
    tick()
    if safari_window(driver,query)!=expected:
        raise WindowChanged('Safari tab, focus or window changed. Action cancelled.')

def capture_window(driver,query,expected,stop,crop,edge=1650):
    check_window(driver,query,expected)
    frame=driver.capture(edge,stop,crop=crop,expected_window=expected.wid)
    if frame.target_pid!=expected.pid or frame.window_bounds!=expected.box:
        raise WindowChanged('Captured a different window.')
    check_window(driver,query,expected)
    return frame
