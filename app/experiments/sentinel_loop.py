"""Offline Sentinel outage, restart and receipt experiment. Only temporary databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve()
sys.path.insert(0,str(HERE.parent))
from sentinel_capture import snapshot,TEMP,RH,STAMP,USB
from sentinel_watch import (claim,confirm,connection,encode,load,report,require,
                            preview_counts,t,update,watch,witness)


def send(value):
    print(encode(value),flush=True)


def child(role):
    root=Path.cwd()
    require(root.parent==Path(tempfile.gettempdir()).resolve() and root.name.startswith('sentinel-lab-'),
            'Only the disposable lab can start a worker')
    if role=='screen':
        for line in sys.stdin:
            op,notice=json.loads(line)
            send(witness(root/'display.db',op,notice))
        return
    path=root/'watch.db'
    watch(path,temperature_f=(60,80),humidity_pct=(30,65))
    with connection(path) as db:
        for line in sys.stdin:
            op,*args=json.loads(line)
            if op=='observe':
                send(update(db,*args))
            elif op=='take':
                send(claim(db))
            elif op=='confirm':
                confirm(db,*args)
                send('confirmed')
            elif op=='status':
                send(report(db))
            elif op=='preview':
                send(preview_counts(db))
            elif op=='uncertain':
                row=db.execute("SELECT body FROM notices WHERE state='uncertain'").fetchone()
                send(json.loads(row[0]) if row else None)
            elif op=='confirm-interrupted':
                # The parent terminates only this test worker before the commit.
                def pause(sql):
                    if sql=='COMMIT':
                        send('uncommitted')
                        input()
                db.set_trace_callback(pause)
                confirm(db,*args)
                raise AssertionError('Expected termination')
            else:
                raise ValueError('Unknown lab instruction')


@contextmanager
def process(root,role):
    with ThreadPoolExecutor(1) as pool,subprocess.Popen(
            [sys.executable,'-I','-B','-S',str(HERE),'--worker',role],cwd=root,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        def call(*args):
            proc.stdin.write(encode(args).encode('ascii')+b'\n')
            proc.stdin.flush()
            line=pool.submit(proc.stdout.readline,8193).result(8)
            require(line.endswith(b'\n') and len(line)<=8192,'Worker stopped or result oversized')
            return json.loads(line)
        def crash():
            require(proc.poll() is None,'Worker already stopped')
            proc.kill()
            require(proc.wait(5)!=0,'Expected abnormal exit')
        try:
            yield call,crash
            if proc.poll() is None:
                proc.stdin.close()
                require(proc.wait(5)==0,'Worker close failed')
            require(not proc.stdout.read(1),'Unexpected worker output')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(5)


def frame(second,stamp,temp=25,rh=45,usb=1):
    # Same exported series names as the Sentinel 01 dashboard. No real node contacted.
    at=1700000000
    raw=f'{TEMP} {temp}\n{RH} {rh}\n{STAMP} {at+stamp}\n{USB} {usb}\n'.encode()
    return snapshot(raw,at+second)


def ingest(call,row):
    return call('observe',row['scrape_s'],row)


def drain(call,screen):
    events=[]
    while notice:=call('take'):
        receipt=screen('store',notice)
        require(call('confirm',notice,receipt)=='confirmed','No local receipt')
        events.append(notice)
    return events


def demo():
    with tempfile.TemporaryDirectory(prefix='sentinel-lab-') as root:
        with process(root,'screen') as (screen,_):
            with process(root,'watch') as (call,kill):
                require(ingest(call,frame(0,0))['status']=='healthy','Bad reference')
                high=ingest(call,frame(60,60,31,78))
                require(len(high['active'])==2,'Missing high readings')
                first,=drain(call,screen)
                gap=ingest(call,frame(90,60,31,78,0))
                require(gap['status']=='outage' and gap['held'],'Outage cleared alarm')
                event=call('take')
                require(screen('store',event)==event,'Display write missing')
                kill()
            with process(root,'watch') as (call,_):
                require(call('status')['held'] and call('uncertain')==event,'Lost outage after restart')
                cached=ingest(call,frame(120,60,31,78))
                require(cached['held'] and cached['status']=='stale','Cache cleared alarm')
                for _ in range(5):
                    require(ingest(call,frame(120,60,31,78))==cached,'Duplicate changed state')
                require(ingest(call,frame(150,150))['status']=='healthy','Missed fresh acquisition')
                require(call('take') is None,'Sent past uncertain notice')
                require(call('confirm',event,screen('lookup',event))=='confirmed','Readback failed')
                stale,clear=drain(call,screen)
                require(stale['held'] and clear['kind']=='recovery' and
                        all(x['incident']==first['id'] for x in (event,stale,clear)),'Broken incident link')
                require(call('observe',1700000211)['status']=='stale','Silent collector missed')
                next_event,=drain(call,screen)
                require(next_event['kind']=='incident' and next_event['incident']!=first['incident'],'No re-arm')
                require(ingest(call,frame(240,240))['status']=='healthy','Second recovery failed')
                last,=drain(call,screen)
                require(last['kind']=='recovery' and last['incident']==next_event['incident'],'Orphan recovery')
                require(call('status')['notices']=={'confirmed':6},'Unexpected delivery state')
        with connection(Path(root)/'display.db') as db:
            rows=db.execute('SELECT body FROM received ORDER BY rowid').fetchall()
            require([json.loads(r[0]) for r in rows]==[first,event,stale,clear,next_event,last],
                    'Wrong display order')
        return dict(source='synthetic',incidents=2,recoveries=2,confirmed=len(rows),
                    lost_ack_reconciled=True,duplicate_scrapes=5,held_across_restart=True)


def crash_test(point):
    with tempfile.TemporaryDirectory(prefix='sentinel-lab-') as root:
        with process(root,'watch') as (call,kill),process(root,'screen') as (screen,_):
            ingest(call,frame(0,0,31))
            notice=call('take')
            if point!='before-send':
                ack=screen('store',notice)
                if point=='before-commit':
                    require(call('confirm-interrupted',notice,ack)=='uncommitted','Missed commit window')
                elif point=='committed':
                    call('confirm',notice,ack)
            kill()
        with process(root,'watch') as (call,_),process(root,'screen') as (screen,_):
            require(call('take') is None,'Automatic resend')
            require(call('uncertain')==(None if point=='committed' else notice),'Wrong restart state')
            found=screen('lookup',notice)
            if point=='before-send':
                require(found is None and call('status')['notices']=={'uncertain':1},'False acknowledgement')
            else:
                require(found==notice,'Display did not persist')
                if point!='committed':
                    call('confirm',notice,found)
                require(call('status')['notices']=={'confirmed':1},'Wrong confirmed count')


class Continuity:
    """Describe observed USB and timestamp changes. This cannot establish provenance."""
    def __init__(self):
        self.baseline=None
        self.offline=None
        self.disconnected_stamp=None
        self.cached=False
        self.recovered=None
        self.followup=None
        self.fault=False

    def add(self,row,state):
        at,stamp=row['scrape_s'],row['sample_s']
        valid=state['status'] in ('healthy','excursion')
        if state['status']=='conflict' or 'sample_regressed' in state['issues']:
            self.fault=True
        if self.offline is None:
            if valid:
                self.baseline=stamp
            elif row['collector'] is True and row['usb'] is False and self.baseline is not None:
                self.offline=at
                self.disconnected_stamp=stamp
            return
        if row['collector'] is True and row['usb'] is False:
            self.offline=at
            self.disconnected_stamp=stamp
            self.cached=False
            self.recovered=self.followup=None
        elif valid and stamp>self.offline:
            if self.recovered is None:
                self.recovered=stamp
            elif stamp>self.recovered:
                self.followup=stamp
        elif self.recovered is not None:
            self.recovered=self.followup=None
            self.cached=False
        elif (row['collector'] is True and row['usb'] is True and stamp is not None
              and stamp in (self.baseline,self.disconnected_stamp) and state['status']=='stale'
              and 'sample_regressed' not in state['issues']):
            self.cached=True

    def result(self):
        return dict(baseline=self.baseline is not None,usb_loss_after_baseline=self.offline is not None,
                    cached_reconnect_held=self.cached,new_reading=self.recovered is not None,
                    second_new_reading=self.followup is not None,clock_or_value_conflict=self.fault)


def review(stream,now,temperature_f=None,humidity_pct=None):
    with tempfile.TemporaryDirectory(prefix='sentinel-lab-') as root:
        path=Path(root)/'review.db'
        watch(path,temperature_f=temperature_f,humidity_pct=humidity_pct)
        with connection(path) as db:
            n=new_samples=0
            high=-1
            evidence=Continuity()
            for n,row in enumerate(t.read_records(stream),1):
                require(n<=t.MAX_ROWS,'Too many records')
                t._validate(row,now)
                evidence.add(row,update(db,row['scrape_s'],row))
                if row['sample_s'] is not None and row['sample_s']>high:
                    new_samples+=1
                    high=row['sample_s']
            require(n,'Empty capture')
            last=report(db)['status']
            update(db,now)
            changes=[json.loads(r[0]) for r in db.execute('SELECT body FROM notices ORDER BY n')]
            return report(db)|dict(rows=n,mode='offline',limits=sorted(load(db)['limits']),
                phone_preview=preview_counts(db),
                distinct_advances=new_samples,last_scrape_status=last,observations=evidence.result(),
                source_age_s=None if high<0 else now-high,
                incidents=sum(e['kind']=='incident' for e in changes),
                recoveries=sum(e['kind']=='recovery' for e in changes),
                transitions=[{k:e[k] for k in ('at_s','kind','status','held')} for e in changes[-12:]])


if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument('--demo',action='store_true')
    mode.add_argument('--worker',choices=['watch','screen'],help=argparse.SUPPRESS)
    mode.add_argument('--stdin',action='store_true')
    cli.add_argument('--now',type=int)
    cli.add_argument('--temperature-f',type=float,nargs=2)
    cli.add_argument('--humidity-pct',type=float,nargs=2)
    opts=cli.parse_args()
    if opts.worker:
        child(opts.worker)
    elif opts.demo:
        send(demo())
        for point in ('before-send','after-store','before-commit','committed'):
            crash_test(point)
            print('PASS',point,flush=True)
    else:
        try:
            require(t._timestamp(opts.now),'Missing UTC time')
            send(review(sys.stdin.buffer,opts.now,opts.temperature_f,opts.humidity_pct))
        except (ValueError,TypeError):
            cli.error('Invalid input. Use ordered one-node JSONL and --now UTC_SECONDS.')
