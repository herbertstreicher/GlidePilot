"""On-demand search of earlier private GlidePilot journals. No transcript index on disk."""
from datetime import datetime, timedelta
import json
import os
import re
import stat
import time

import diagnostics
import task_memory
from host import DATA

SWITCH = DATA / 'conversation-search.txt'
MENU = 'Search past conversations'
NAME = re.compile(r'gp-(\d{8})-\d{6}-([a-f0-9]{12})\.jsonl')
MAX_RESULTS = 6
MAX_BYTES = 32 * 1024 * 1024
SKIP = set('a an and about for from history in last logs log my of on our plan plans planned the to we what did was with conversation conversations please remember'.split())


def terms(text):
    words = re.findall(r'[^\W_]+', text.casefold().replace('glide pilot', 'glidepilot'))
    return {('demo' if w in ('demos','demonstration','demonstrations') else w)
            for w in words if len(w)>1 and w not in SKIP}


def scope(query, today):
    text = ' '.join(query.casefold().split())
    match = re.search(r'\b(last night|yesterday|today|\d{4}-\d\d-\d\d)\b', text)
    if not match:
        return None, False, terms(text)
    value = match[0]
    if value == 'today':
        day = today
    elif value in ('yesterday','last night'):
        day = today - timedelta(days=1)
    else:
        day = datetime.strptime(value,'%Y-%m-%d').date()
    return day, value=='last night', terms(text[:match.start()]+' '+text[match.end():])


def search(journal, query, current, *, today=None, seconds=2.0):
    """Scan eligible rows locally. Return small dated passages, plus coverage and gaps."""
    deadline = time.monotonic() + seconds
    day, night, keys = scope(query, today or datetime.now().date())
    if len(keys)>1:keys.discard('glidepilot')
    related={'recording','record','clip','short'} if 'video' in keys else set()
    days={day.strftime('%Y%m%d')} if day else set()
    if night:days.add((day+timedelta(days=1)).strftime('%Y%m%d'))
    if not keys and not day:
        raise ValueError('Give a topic or date')
    folder = journal.folder
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or not diagnostics.owned(info) or info.st_mode & 0o077:
        raise PermissionError('Unsafe log directory')
    stats = dict(sessions=0, records=0, speech=0, unavailable=0, unfinished=0, omitted=0)
    budget = MAX_BYTES
    matches = []
    hit_count = 0
    # Use session start dates in local time, never Finder modification times.
    paths = sorted((p for p in folder.glob('gp-*.jsonl') if NAME.fullmatch(p.name)), reverse=True)
    for index,path in enumerate(paths):
        if not current():
            raise InterruptedError
        if index>=diagnostics.KEEP or time.monotonic()>=deadline:
            stats['unavailable']+=len(paths)-index
            break
        date,sid = NAME.fullmatch(path.name).groups()
        if sid == journal.id or (days and date not in days):
            continue
        turns = []
        prior = {}
        if night and ((date==min(days) and path.name[12:14]<'18') or
                      (date==max(days) and path.name[12:14]>='06')):
            continue
        complete = False
        stream = False
        try:
            with open(path,'rb',opener=lambda p,f:os.open(p,f|os.O_NOFOLLOW|os.O_NONBLOCK)) as f:
                st=os.fstat(f.fileno())
                if (not stat.S_ISREG(st.st_mode) or not diagnostics.owned(st) or st.st_nlink!=1
                        or st.st_mode & 0o077 or st.st_size>min(4*diagnostics.LIMIT,budget)):
                    raise ValueError
                budget-=st.st_size
                for n,line in enumerate(f):
                    if n%64==0:
                        if not current():raise InterruptedError
                        if time.monotonic()>=deadline:raise TimeoutError
                    row=json.loads(line)
                    if not isinstance(row,dict) or row.get('session')!=sid:raise ValueError
                    event=row['event']
                    if n==0:
                        if event!='log.start':raise ValueError
                        if row.get('mode')!='stream' or row.get('test'):break
                        stream=True
                        stats['sessions']+=1
                    stats['records']+=1
                    if event=='log.end':complete=True
                    if event!='transcript.message' or row.get('kind') not in ('input','output'):continue
                    role=row['kind']
                    stamp=datetime.fromisoformat(row['time'])
                    raw=row.get('message')
                    # Check the whole utterance before slicing it. Avoid cutting off
                    # a correction that happens to follow character 140.
                    if not task_memory.clean(raw,journal.secret) or '[redacted]' in raw.casefold():
                        stats['omitted']+=1
                        prior.clear()
                        continue
                    text=' '.join(raw.split())
                    if len(text)>420:
                        stats['omitted']+=1
                        text=text[:419]+'…'
                    stats['speech']+=1
                    # Captions from both speakers can interleave. Keep attribution and
                    # adjacent corrections, without joining distinct sessions.
                    last=prior.get(role)
                    if (last and 0<=(stamp-last[0]).total_seconds()<=30 and
                            len(turns[last[1]][2])+len(text)<420):
                        i=last[1]
                        turns[i][2]+=' '+text
                    else:
                        i=len(turns)
                        turns.append([stamp.strftime('%Y-%m-%d %H:%M:%S'),role,text])
                    prior[role]=(stamp,i)
                if not f.tell() or f.tell()>st.st_size:raise ValueError
        except InterruptedError:
            raise
        except (ValueError,KeyError,TypeError,OSError,OverflowError,RecursionError):
            stats['unavailable']+=1
        if not stream:continue
        if not complete:stats['unfinished']+=1
        if not turns:
            stats['unavailable']+=1
            continue
        for stamp,role,text in turns:
            words=terms(text)
            overlap=words&keys
            if keys and not overlap:continue
            # Related terms break ties, never displace actual query matches.
            score=4*len(overlap)+bool(words&related)
            hit_count+=1
            matches.append((score,role=='input',stamp,text))
        matches=sorted(matches,reverse=True)[:MAX_RESULTS]
    if not current():raise InterruptedError
    best=matches
    excerpts=[dict(time=stamp,speaker='user' if user else 'assistant',excerpt=text)
              for _,user,stamp,text in sorted(best,key=lambda item:item[2])]
    return dict(scope=(str(day)+' 18:00 to next day 06:00' if night else str(day or 'retained sessions')),coverage=stats,matches=hit_count,
                excerpts=excerpts,partial=bool(stats['unavailable'] or stats['unfinished'] or stats['omitted']),
                more=hit_count>len(excerpts))
