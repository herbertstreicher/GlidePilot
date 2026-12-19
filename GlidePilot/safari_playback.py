"""Live Safari regression. Uses the original transcript and public candidate links."""
import threading,tempfile
from pathlib import Path
from desktop import MacDesktop
from video_route import select,metadata,playback
from safari_window import verified_url as verify,WindowChanged
from context_actions import search_url

TEST_QUERY="dan murrell avengers doomsday movie review"
TRANSCRIPT="play the domesday movie review"
# Real public links observed during the original test. The model sees only the live
# results crop, not this list. Validate its title & channel against YouTube oEmbed.
CANDIDATES=('rS-MpDztZPE','7E26JaRkdxA','cWt1pQywfVE')

def verified_url(window,get):
    try: return verify(window,get,TEST_QUERY)
    except WindowChanged: return None

def choices():
    options=[]
    for vid in CANDIDATES:
        try: options.append(metadata('https://www.youtube.com/watch?v='+vid))
        except (OSError,ValueError,KeyError): pass
    if not options: raise RuntimeError('Cannot verify public candidates.')
    return options

def run():
    path=Path(tempfile.mkdtemp(prefix='gp-playback-'))/'check.txt'
    def log(t):
        print(t,flush=True)
        with path.open('a') as f: print(t,file=f)
    try: replay(log)
    except Exception as exc:
        log('FAILED: '+str(exc)[:160])
        raise

def replay(log):
    d=MacDesktop()
    stop=threading.Event()
    options=choices()
    log('Public video metadata verified for '+str(len(options))+' candidates.')
    selected=select(d,TEST_QUERY,TRANSCRIPT,options,stop,log,history=['The previous playback in this task was the Dan Murrell review. The user wants that same review again.'])
    playback(d,TEST_QUERY,selected,stop,log)

if __name__=='__main__': run()
