"""Portable Sentinel 01 field check. All output stays in the new run directory."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys
import tempfile
import time

if Path(__file__).is_file():
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from sentinel_watch import (connection,encode,load,preview_counts,require,t,update,watch)
import sentinel_capture


def clocks(pairs):
    """Label measurement age separately from collection time. Ignore rejected clock updates."""
    last=high=None
    for poll,stamp in pairs:
        flags=[]
        late=last is not None and poll<last
        if late:
            flags.append('backward_poll')
        elif last is not None and poll-last>2*t.SCRAPE_S:
            flags.append('long_gap')
        if stamp is None:
            flags.append('missing')
        else:
            if stamp>poll:
                flags.append('future')
            if high is not None and stamp<=high:
                flags.append('repeat' if stamp==high else 'rollback')
            elif not late and stamp<=poll:
                high=stamp
        if not late:
            last=poll
        yield flags


def evaluate(rows,events):
    """Check one ordered exercise. No hardware or delivery claim is made."""
    stages=['Baseline','USB interruption','Cached reading held','Two new readings','Linked phone preview']
    checks=[False]*5
    issues=[]
    def flag(message):
        if message not in issues:
            issues.append(message)
    phase='before'
    baseline=[]
    fresh=[]
    down=[]
    passed_age=False
    cache_at=None
    previous=None
    for item in rows:
        poll,stamp=item['scrape_s'],item['sample_s']
        # The assessment covers one continuous exercise. Stop scoring it
        # rather than joining the first disconnect to an unrelated reconnect.
        if phase=='down' and ('long_gap' in item['clock'] or item['collector'] is not True
                              or item['usb'] is None):
            flag('Lost visibility during the USB interruption')
            break
        if previous==poll:
            flag('More than one record at a poll time')
        previous=poll
        if 'long_gap' in item['clock']:
            flag('Over 60 seconds between polls')
        if item['collector'] is not True:
            flag('Collector unavailable or unrecognized')
            continue
        if item['status']=='conflict' or 'rollback' in item['clock']:
            flag('Conflicting readings or a reversed sensor clock')
        if item['usb'] is False:
            if phase in ('cache','after'):
                flag('A second interruption occurred')
                break
            phase='down'
            down.append(poll)
            if stamp is not None and baseline and stamp==baseline[-1] and poll-stamp>2*t.SAMPLE_S:
                passed_age=True
            if baseline and stamp not in (None,baseline[-1]):
                flag('Source changed during USB loss')
            continue
        if item['usb'] is not True or stamp is None or any(item[k] is None for k in ('temperature_f','humidity_pct')):
            flag('Incomplete connected reading')
            continue
        if phase=='before':
            if item['status']!='healthy':
                flag('Baseline was interrupted or unhealthy')
            elif not baseline or stamp>baseline[-1]:
                baseline.append(stamp)
        elif phase in ('down','cache') and baseline and stamp==baseline[-1]:
            if item['status']=='stale' and item['open']:
                phase='cache'
                if cache_at is None:
                    cache_at=poll
            else:
                flag('Old reading did not stay on hold')
        else:
            phase='after'
            if item['status']!='healthy' or stamp<=down[-1]:
                flag('Unhealthy or old reading after reconnection')
            elif not fresh or stamp>fresh[-1]:
                if cache_at is not None and stamp<=cache_at:
                    flag('New measurement predates or coincides with the cached poll')
                fresh.append(stamp)
    checks[0]=len(baseline)>=2
    duration=down[-1]-down[0] if down else 0
    checks[1]=len(down)>=2 and duration>=t.SCRAPE_S
    checks[2]=cache_at is not None
    checks[3]=len(fresh)>=2 and rows[-1]['status']=='healthy'
    checks[4]=bool(down and len(fresh)>=2 and [e['kind'] for e in events]==['alert','recovery']
                   and events[0]['episode']==events[1]['episode'] and events[0]['at_s']==down[0]
                   and events[1]['at_s']==next(r['scrape_s'] for r in rows if r['sample_s']==fresh[1]))
    past_due=passed_age
    ordered=all(checks) and not issues
    return dict(checks=dict(zip(stages,checks)),problems=issues,ordered=ordered,
                stale_during_loss=past_due,observed_loss_s=duration,
                result='Complete replay' if ordered and past_due else
                       'Short interruption' if ordered else 'Incomplete replay')


def baseline(rows):
    """Score the recording only. Age at review is evaluated separately."""
    changes=[r['sample_s'] for r in rows if r['sample_s'] is not None]
    intervals=[b['scrape_s']-a['scrape_s'] for a,b in zip(rows,rows[1:])]
    checks={'Five or more polls':len(rows)>=5,
            'Polls about 30 seconds apart':bool(intervals) and all(25<=i<=35 for i in intervals),
            'Collector available':all(r['collector'] is True for r in rows),
            'USB connected':all(r['usb'] is True for r in rows),
            'Both measurements available':all(None not in (r['temperature_f'],r['humidity_pct']) for r in rows),
            'Two or more source times':len(set(changes))>=2,
            'No reversed timestamps':all(b>=a for a,b in zip(changes,changes[1:])),
            'Healthy throughout':all(r['status']=='healthy' and not r['open'] for r in rows)}
    return dict(checks=checks,passed=all(checks.values()),distinct=len(set(changes)))


def analyze(records,now,limits=None):
    require(t._timestamp(now),'Invalid review time')
    data=[]
    for row in records:
        require(len(data)<t.MAX_ROWS,'Too many rows')
        t._validate(row,now)
        data.append(row)
    require(data,'Empty capture')
    readings=[]
    with tempfile.TemporaryDirectory(prefix='sentinel-check-') as tmp:
        path=Path(tmp)/'review.db'
        watch(path,**(limits or {}))
        with connection(path) as db:
            for row,flags in zip(data,clocks((r['scrape_s'],r['sample_s']) for r in data)):
                snap=update(db,row['scrape_s'],row)
                readings.append(row|dict(status=snap['status'],clock=flags,open=bool(load(db).get('episode'))))
            # Keep historical evidence separate from any stale alarm raised at import time.
            history=preview_counts(db)
            events=[]
            ids={}
            for key,at,kind,reasons in db.execute('SELECT episode,at_s,kind,reasons FROM preview ORDER BY n'):
                events.append(dict(episode=ids.setdefault(key,len(ids)+1),kind=kind,at_s=at,reasons=json.loads(reasons)))
            final=update(db,now)
            review=preview_counts(db)
            thresholds=load(db)['limits']
    return dict(assessment=evaluate(readings,events),baseline=baseline(readings),rows=readings,events=events,preview=history,
                at_review=final,review_open=review['open'],review_s=now,limits=thresholds,
                counts=dict(Counter(r['status'] for r in readings)))


def example(scenario):
    base=1700000000
    for sec in range(0,451,30):
        lost=90<=sec<=240
        cached=sec==270
        stamp=60 if lost or cached else sec//60*60
        if scenario=='frozen' and sec>270:
            stamp=60
        if scenario=='fast' and cached:
            stamp=270
        if scenario=='flapping' and sec==330:
            lost=True
        if scenario=='healthy':
            lost=False
            stamp=sec//60*60
        r=dict(scrape_s=base+sec,sample_s=base+stamp,collector=True,usb=not lost,
               temperature_f=round(76.2+(stamp//60%4)*.7,1),humidity_pct=43+stamp//60%3)
        if scenario=='collector' and lost:
            r.update(collector=False,usb=None,sample_s=None,temperature_f=None,humidity_pct=None)
        yield r


def save(folder,name,content):
    with (folder/name).open('x',encoding='utf-8',newline='\n') as out:
        out.write(content)


def capture(folder,count):
    """Keep completed polls if interrupted. Never change the node or notify anyone."""
    with (folder/'readings.jsonl').open('x',encoding='utf-8') as f:
        for i in range(count):
            start=time.monotonic()
            row=sentinel_capture.read()
            f.write(encode(row)+'\n')
            f.flush()
            os.fsync(f.fileno())
            print('Poll',i+1,'of',count,'collector',row['collector'],'USB',row['usb'],
                  'source age (s)',row['scrape_s']-row['sample_s'] if row['sample_s'] is not None else 'unknown',
                  flush=True)
            if i+1<count:
                time.sleep(max(0,t.SCRAPE_S-(time.monotonic()-start)))


def run(args):
    from sentinel_view import render
    folder=args.out
    require(not args.prompt or args.lan,'SSH prompt only applies to LAN checks')
    require(not args.baseline or args.count>=5,'Baseline needs five or more polls')
    require(1<=args.count<=2880,'Poll count out of bounds')
    if args.pi_local:
        require(sys.platform.startswith('linux'),'Live loopback capture requires Linux')
    limits=dict(temperature_f=args.temperature_f,humidity_pct=args.humidity_pct)
    t.assess([],now=0,**limits)
    if args.pi_local:
        folder.mkdir(mode=0o700)
        capture(folder,args.count)
    if args.lan:
        import sentinel_link
        sentinel_link.collect(folder,args.lan,args.count,args.prompt)
    if args.demo:
        data=list(example(args.demo))
        now=data[-1]['scrape_s']
        report=analyze(data,now,limits)
        label='Synthetic exercise'
    else:
        source=folder/'readings.jsonl' if args.pi_local or args.lan else args.review
        require(source.is_file(),'Expected one local capture file')
        with source.open('rb') as stream:
            data=list(t.read_records(stream)) if args.lan else t.read_records(stream)
            now=int(time.time())
            if args.lan:
                now=max(now,data[-1]['scrape_s'])
            report=analyze(data,now,limits)
        label='LAN exporter' if args.lan else 'Local exporter' if args.pi_local else 'Imported capture'
    report.update(source=label,hardware_verified=False,messages_sent=0,baseline_mode=args.baseline)
    if not (args.pi_local or args.lan):
        folder.mkdir(mode=0o700)
    if args.demo:
        save(folder,'readings.jsonl',''.join(encode(r)+'\n' for r in data))
    save(folder,'report.json',encode(report)+'\n')
    save(folder,'index.html',render(report))
    if args.baseline:
        ok=report['baseline']['passed']
        print(label,'Baseline recorded' if ok else 'Baseline incomplete','|',folder/'index.html')
        for key,value in report['baseline']['checks'].items():
            if not value:
                print('Unconfirmed',key)
        return 0 if ok else 1
    print(label,report['assessment']['result'],'|',folder/'index.html')
    return 1 if args.require_complete and report['assessment']['result']!='Complete replay' else 0


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    which=cli.add_mutually_exclusive_group(required=True)
    which.add_argument('--demo',choices=['recovery','frozen','fast','collector','flapping','healthy'])
    which.add_argument('--review',type=Path)
    which.add_argument('--pi-local',action='store_true')
    which.add_argument('--lan',metavar='USER@LAN_IP',help='Read a known Pi via strict host-checked SSH')
    cli.add_argument('--prompt',action='store_true',help='Allow SSH itself to prompt in the terminal')
    cli.add_argument('--count',type=int)
    cli.add_argument('--out',type=Path,required=True,help='New private directory')
    cli.add_argument('--temperature-f',type=float,nargs=2)
    cli.add_argument('--humidity-pct',type=float,nargs=2)
    scoring=cli.add_mutually_exclusive_group()
    scoring.add_argument('--require-complete',action='store_true')
    scoring.add_argument('--baseline',action='store_true',help='Check an uninterrupted two-minute recording')
    args=cli.parse_args()
    if args.count is None:
        args.count=5 if args.baseline else 16
    try:
        return run(args)
    except FileExistsError:
        cli.error('Output already exists. Choose a new directory.')
    except (ValueError,OSError,OverflowError):
        if args.lan:
            cli.error('LAN check incomplete. Check the known SSH host, sign-in, clocks and exporter. Completed polls remain local.')
        cli.error('Check the ordered single-node capture, limits and output path. No existing report is replaced.')


if __name__=='__main__':
    sys.exit(main())
