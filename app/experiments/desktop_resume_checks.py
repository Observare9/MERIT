"""Offline two-step baseline. Parent witnesses simulated sends and kills only its child."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve()
sys.path.insert(0,str(HERE.parents[1]))
import dispatch_recovery
import merit
import protected_team
import protected_text
import workspace_app as app

LEAD='chatgpt:gpt-5.4:fixture'
PEER='chatgpt:gpt-6.3-astra:fixture'
PROVIDERS={LEAD:('First','gpt-5.4','fixture'),PEER:('Second','gpt-6.3-astra','fixture')}
ANSWERS={LEAD:'Disposable draft',PEER:'Disposable review'}
STATES={'between':'unknown','delivered':'uncertain','saving':'uncertain','saved':'saved',
        'checkpoint-gap':'saved'}


def require(ok,why):
    if not ok:
        raise AssertionError(why)


def event(**fields):
    print(json.dumps(fields),flush=True)


def pause(point):
    event(paused=point)
    input()
    raise AssertionError('Missed forced exit')


def plan_for(srv,db):
    run=app.rooms.create(db,dict(mode='selected',members=[LEAD,PEER]),PROVIDERS)['run']
    plan=dict(run=run,question='Offline fixture',source='Draft a sample.',assignment='',limit=2,
              members=[dict(provider=p,client='codex',effort='default') for p in (LEAD,PEER)])
    grant=protected_team.approve(srv,db,plan)|dict(plan=plan)
    return [dict(run=run,provider=p,request_id=key,effort='default',isolated_client='codex',
                 isolated_team=grant,text=protected_team.handoff(plan,[ANSWERS[LEAD]][:i]),return_reply=True)
            for i,(p,key) in enumerate(zip((LEAD,PEER),protected_team.keys(grant['nonce'],2)))]


def controller(engine=None):
    cfg=json.loads(input())
    path=Path.cwd()/'fixture.db'
    require(path.parent.parent==Path(tempfile.gettempdir()).resolve() and
            path.parent.name.startswith('merit-resume-') and not path.is_symlink(),'Disposable lab required')
    point=cfg['point']
    def provider(key,spec,text,effort):
        require(spec==PROVIDERS[key] and effort=='default','Recipient changed')
        event(delivery=key,text=text)
        return 'Fixture','mock',json.loads(input())['reply'],{}
    with (app.server(path,0,dict(PROVIDERS)) as srv,dispatch_recovery.instance(path) as owner,
          closing(merit.connect(path,True)) as db,
          patch.object(app.consult,'ask',side_effect=provider),
          patch.object(protected_text,'exchange',side_effect=lambda k,m,t,send,check:send())):
        srv.desktop=True
        srv.dispatch_owner=owner
        srv.text_checks=frozenset(('codex',spec[1]) for spec in PROVIDERS.values())
        def send(msg):
            return app.measured_send(srv,db,msg,isolated='codex')
        if 'restart' not in cfg:
            first,second=plan_for(srv,db)
            event(messages=[first,second])
            if engine:
                engine(srv,path,[first,second],cfg)
                raise AssertionError('Engine did not pause')
            require(send(first)['answer']==ANSWERS[LEAD],'Draft failed')
            if point=='between':
                pause(point)
            if point=='saving':
                def trace(sql):
                    if sql.startswith("UPDATE sends SET state='saved'"):
                        pause(point)
                db.set_trace_callback(trace)
            require(send(second)['answer']==ANSWERS[PEER],'Review failed')
            require(point in ('saved','checkpoint-gap'),'Missed interruption')
            pause(point)
        first,second=cfg['restart']
        event(ready=True)
        require(input()=='resume','Missing restart barrier')
        if engine:
            engine(srv,path,[first,second],cfg)
        for msg in (first,second):
            try:
                send(msg)
            except ValueError:
                pass
            else:
                raise AssertionError('Old session approval accepted')
        first_state,second_state=[app.receipt_status(db,x,srv.providers) for x in (first,second)]
        require(first_state['state']=='saved' and first_state.get('answer')==ANSWERS[LEAD],
                'Missing or changed draft receipt')
        require(first_state['seq']==cfg['original_seq'],'Draft identity changed')
        require(second_state['state']==STATES[point] and
                second_state.get('answer')==(ANSWERS[PEER] if STATES[point]=='saved' else None),
                'Wrong reviewer receipt')
        if cfg['stopped']:
            try:
                dispatch_recovery.check_stop(db,second['run'],second['request_id'])
            except ValueError:
                pass
            else:
                raise AssertionError('Stop lost on restart')
        require(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok' and
                not db.execute('PRAGMA foreign_key_check').fetchall(),'Fixture storage damaged')
        event(recovered=second_state['state'])
        if cfg['control']:
            require(input()=='fresh','No fresh control')
            plan=second['isolated_team']['plan']|dict(limit=1,source='Fresh review',question='Fresh review')
            approval=protected_team.approve(srv,db,plan)|dict(plan=plan)
            msg=second|dict(text=plan['source'],isolated_team=approval,
                            request_id=protected_team.keys(approval['nonce'],1)[0])
            require(msg['request_id']!=second['request_id'],'Reused interrupted ID')
            require(send(msg)['answer']==send(msg)['answer']==ANSWERS[PEER],'Fresh approval or replay failed')
            require(app.receipt_status(db,second,srv.providers)['state']==STATES[point],
                    'Fresh approval replaced original evidence')
            event(fresh=True)


@contextmanager
def worker(root,command=None):
    env={k:os.environ[k] for k in ('SYSTEMROOT','TEMP','TMP') if k in os.environ}
    env.update(USERPROFILE=root,HOME=root,APPDATA=root,LOCALAPPDATA=root)
    with ThreadPoolExecutor(1) as pool,subprocess.Popen(
            [sys.executable,'-I','-B','-u',*(command or [str(HERE),'--fixture'])],cwd=root,env=env,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE) as child:
        def send(msg):
            child.stdin.write((json.dumps(msg)+'\n').encode())
            child.stdin.flush()
        def read():
            raw=pool.submit(child.stdout.readline,16385).result(15)
            require(raw.endswith(b'\n') and len(raw)<=16384,'Missing or oversized event')
            return json.loads(raw)
        try:
            yield child,send,read
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(5)


def run_case(point,stop,command=None,*,reconcile=False):
    with tempfile.TemporaryDirectory(prefix='merit-resume-') as root:
        with worker(root,command) as (child,write,read):
            write(dict(point=point,reconcile=reconcile))
            messages=read()['messages']
            expected=[LEAD] if point=='between' else [LEAD,PEER]
            for i,key in enumerate(expected):
                require(read()==dict(delivery=key,text=messages[i]['text']),'Wrong task or extra delivery')
                if key==PEER and point=='delivered':
                    break  # Witness has the request, worker has no response.
                write(dict(reply=ANSWERS[key]))
            if point!='delivered':
                require(read()==dict(paused=point),'Wrong crash point')
            child.kill()
            require(child.wait(5)!=0 and not child.stdout.read(1),'Unexpected extra delivery')
        with closing(merit.connect(Path(root)/'fixture.db',True)) as db:
            first,second=messages
            draft=app.receipt_status(db,first,PROVIDERS)
            require(draft['state']=='saved' and draft['answer']==ANSWERS[LEAD],'Bad pre-restart draft')
            state=app.receipt_status(db,second,PROVIDERS)['state']
            require(state==('started' if STATES[point]=='uncertain' else STATES[point]),'Wrong crash boundary')
        if stop:
            with closing(merit.connect(Path(root)/'fixture.db',True)) as db:
                msg=messages[1]
                result=dispatch_recovery.stop(db,msg['run'],msg['request_id'])
                require(result['state']=='stopped','Could not revoke before restart')
        with worker(root,command) as a,worker(root,command) as b:
            for index,(_,write,_) in enumerate((a,b)):
                write(dict(point=point,restart=messages,stopped=stop,control=index==0,
                           original_seq=draft['seq'],reconcile=reconcile))
            for _,_,read in (a,b):
                require(read()==dict(ready=True),'Restart failed')
            for child,_,_ in (a,b):
                child.stdin.write(b'resume\n')
                child.stdin.flush()
            if command:
                reports=[read() for _,_,read in (a,b)]
                require(all(set(r)=={'attempts','vetoes','status'} and r['vetoes']==(0 if reconcile else r['attempts'])
                            for r in reports),'Unexpected replay delivery or failure')
                retries=sum(r['attempts'] for r in reports)
                require((retries==0 if point=='saved' else retries>0),'Engine replay missing or unexpected')
                expected_status=STATES[point] if reconcile else ('saved' if point=='saved' else 'vetoed')
                require(all(r['status']==expected_status for r in reports),
                        'Recovery status mismatch')
                print('DBOS review re-entries',retries,'vetoes',sum(r['vetoes'] for r in reports),
                      'workflow result',expected_status,flush=True)
            for child,_,read in (a,b):
                require(read()==dict(recovered=STATES[point]),'Replay or recovery mismatch')
            a[0].stdin.write(b'fresh\n')
            a[0].stdin.flush()
            require(a[2]()==dict(delivery=PEER,text='Fresh review'),'Wrong new recipient or assignment')
            a[1](dict(reply=ANSWERS[PEER]))
            require(a[2]()==dict(fresh=True),'Repeated fresh send')
            for child,_,_ in (a,b):
                require(child.wait(6)==0 and not child.stdout.read(1),'Extra output or restart failed')
        print(point,'stop',stop,'deliveries',len(expected),'second receipt',STATES[point],
              'concurrent recoveries 2, stale sends 0, fresh sends 1',flush=True)


class DesktopResume(unittest.TestCase):
    def test_without_stop(self):
        for point in STATES:
            with self.subTest(point=point):
                run_case(point,False)

    def test_stop_before_reopen(self):
        for point in ('between','delivered','saving'):
            with self.subTest(point=point):
                run_case(point,True)


if __name__=='__main__':
    if sys.argv[1:]==['--fixture']:
        controller()
    else:
        unittest.main()
