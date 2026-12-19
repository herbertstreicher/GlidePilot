"""GlidePilot's visual YouTube selection path. Never follows a model-supplied URL."""
import io,json,re,ssl,urllib.request,urllib.parse
from dataclasses import dataclass
from PIL import Image,ImageChops
from context_actions import watch_url,search_url,open_video
from safari_window import wait_window,capture_window,check_window,WindowChanged
from core import parse_action,build_prompt
from providers import generate,ProviderConfig,CHATGPT_ROUTE
from desktop import encoded

@dataclass(frozen=True)
class Choice:
    title:str
    channel:str
    url:str

def metadata(candidate):
    url=watch_url(candidate)
    if not url: raise ValueError('Not a YouTube watch URL.')
    endpoint='https://www.youtube.com/oembed?'+urllib.parse.urlencode(dict(format='json',url=url))
    with urllib.request.urlopen(endpoint,timeout=8,context=ssl.create_default_context(cafile='/etc/ssl/cert.pem')) as response:
        data=json.loads(response.read(65536))
    return Choice(data['title'],data['author_name'],url)

def slice_window(l,t,r,b):
    def crop(im,w,h):
        a,b0,c,d=round(l*im.width),round(t*im.height),round(r*im.width),round(b*im.height)
        return im.crop((a,b0,c,d)), (l*w,t*h,(r-l)*w,(b-t)*h)
    return crop

RESULTS=slice_window(.195,.103,.855,.60)
PLAYER=slice_window(.115,.155,.67,.68)

def normal(t):
    return ' '.join(re.findall(r'\w+',t.casefold()))

def match_choice(action,options):
    if action.kind!='done' or action.risk!='routine' or not action.text: return None
    matches=[v for v in options if normal(action.text)==normal(v.title+' '+v.channel) and watch_url(v.url)==v.url]
    return matches[0] if len(matches)==1 else None

def ask(task,frame,stop,history=()):
    raw=generate(ProviderConfig(CHATGPT_ROUTE),build_prompt(task,list(history),frame.size,'','Safari'),frame.jpeg,stop)
    return parse_action(raw)

def select(driver,query,words,options,stop,log,history=()):
    if stop.is_set(): raise RuntimeError('Cancelled.')
    if not driver.permissions()[0]: raise RuntimeError('Screen access is required.')
    url=search_url(query)
    title=query+' - YouTube'
    from safari_window import safari_window,valid_window
    try:
        initial=safari_window(driver,query)
        present=initial.address is not None and valid_window(initial,title,url)
    except WindowChanged:
        present=False
    if not present:
        if stop.is_set(): raise RuntimeError('Cancelled.')
        open_video(url)
        log('GlidePilot requested the public YouTube search in Safari.')
    page=wait_window(driver,query,title,url,stop)
    log('Safari results verified by '+('URL, ' if page.address else '')+'foreground app, window ID and exact title.')
    if stop.wait(1.35): raise RuntimeError('Cancelled.')
    frame=capture_window(driver,query,page,stop,RESULTS)
    log('Verified results crop: '+str(frame.size)+'. Asking ChatGPT via Codex.')
    task=('Identify the visible video matching this spoken playback request: '+json.dumps(words)+
          '. Read only the shown YouTube search results. Prefer a direct movie review to commentary about reviews. '
          'Return kind done and risk routine with text consisting only of the exact visible title, a vertical bar, and the channel name. '
          'Exclude verification icons, duration, badges and view counts. Do not click. If unclear return ask.')
    a=ask(task,frame,stop,history)
    chosen=match_choice(a,options)
    if not chosen:
        log('No unique metadata match. Model suggestion: '+(a.text or a.kind)[:115])
        raise RuntimeError('No verified video selection.')
    log('ChatGPT selected '+chosen.title+' by '+chosen.channel+'.')
    check_window(driver,query,page)
    if stop.is_set(): raise RuntimeError('Cancelled.')
    open_video(chosen.url)
    log('GlidePilot opened '+chosen.url)
    return chosen

def player_motion(frames):
    """Measure broad changes within the main video, excluding the progress bar and rail."""
    images=[]
    for frame in frames:
        im=Image.open(io.BytesIO(frame.jpeg)).convert('RGB').resize((240,140))
        images.append(im.crop((38,24,195,100)))
    def delta(left,right):
        change=ImageChops.difference(left,right).convert('L')
        return round(sum(change.histogram()[13:])/(change.width*change.height),4)
    return [delta(a,b) for a,b in zip(images,images[1:])]

def playback(driver,query,choice,stop,log):
    from dataclasses import replace
    page=wait_window(driver,query,choice.title+' - YouTube',choice.url,stop)
    log('Safari watch window matched the selected review title.')
    frames=[]
    for i in range(3):
        if stop.wait(1.7): raise RuntimeError('Stopped.')
        frames.append(capture_window(driver,query,page,stop,PLAYER,edge=990))
    changes=player_motion(frames)
    log('Player motion fractions: '+str(changes))
    if min(changes)<.003: raise RuntimeError('No reliable motion in the player.')
    photos=[Image.open(io.BytesIO(f.jpeg)).convert('RGB') for f in frames]
    w,h=photos[0].size
    sequence=Image.new('RGB',(w,h*3))
    for i,im in enumerate(photos): sequence.paste(im,(0,i*h))
    jpeg,size=encoded(sequence,2000)
    frame=replace(frames[-1],jpeg=jpeg,size=size)
    task=('Verify playback from three successive real captures of the same Safari player in chronological order, top to bottom. '
          'Assess only the main video content. Return kind done with text PLAYING if the movie review video is visibly advancing '
          'across these frames. Return kind ask if paused, buffering, an ad, thumbnails, loading or uncertain. '
          'Give the visible evidence in the reason. Do not propose any input.')
    result=ask(task,frame,stop)
    log('ChatGPT playback assessment: '+result.reason[:280])
    if result.kind!='done' or result.text.strip().upper()!='PLAYING':
        raise RuntimeError('Playback could not be verified from the video frames.')
    check_window(driver,query,page)
    log('PASS: selected review advancing in Safari.')
