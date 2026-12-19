"""Read-only offline summary. Prints aggregate counts and times, never payloads."""
from collections import Counter, defaultdict
import argparse
import json
from pathlib import Path
from statistics import median


def summarize(rows):
    counts=Counter()
    times=defaultdict(list)
    start=returned=first=sent=None
    generation=None
    active={}
    for row in rows:
        event=row.get('event')
        now=row.get('ms')
        if type(now) is not int:continue
        if event=='navigation.first_input' and start is None and type(row.get('duration_ms')) is int:
            times['recognition to local input'].append(row['duration_ms'])
        elif event=='delegation.created':
            if type(row.get('last_input_ms')) is int:
                times['last caption to delegation'].append(row['last_input_ms'])
            generation=row.get('generation')
            start=now
            first=sent=returned=None
            counts['delegations']+=1
        elif event=='tool.received' and row.get('generation')==generation:
            active[row.get('seq')]=(generation,now)
            counts['calls']+=1
            if first is None and start is not None:
                first=now
                times['first tool'].append(now-start)
            if returned is not None:
                times['between tools'].append(now-returned)
                returned=None
        elif event=='tool.returned':
            owner,received=active.pop(row.get('seq'),(None,None))
            if received is not None and owner==generation:
                times['local tool'].append(now-received)
                returned=now
        elif event=='input.sent' and start is not None and sent is None:
            sent=now
            times['first input'].append(now-start)
        elif event=='action.plan':
            kind=row.get('kind')
            if kind in ('observe','magnify'):counts['visual inspections']+=1
            if kind in ('task_blocked','finish_task') and start is not None:
                counts['reported complete' if kind=='finish_task' else 'reported blocked']+=1
                times['task end'].append(now-start)
        elif event=='action.result' and row.get('result')=='blocked':
            counts['blocked results']+=1
        elif event in ('speech.interrupt','model.fallback','visual.reused'):
            counts[event]+=1
    return dict(counts),{k:{'n':len(v),'median_ms':median(v)} for k,v in times.items()}


def read_rows(file):
    for line in file:
        try:row=json.loads(line)
        except ValueError:continue  # active session can have an incomplete final line
        if isinstance(row,dict):yield row


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('journals',nargs='+',type=Path)
    for n,path in enumerate(parser.parse_args().journals,1):
        with path.open() as stream:
            counts,timings=summarize(read_rows(stream))
        print(json.dumps(dict(sample=n,counts=counts,timings=timings),indent=2))
