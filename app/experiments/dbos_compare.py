"""Opt-in offline DBOS/SQLite arm, Windows x64, Python 3.14. No installed app state."""
from contextlib import closing
import hashlib
from pathlib import Path
import subprocess
import statistics
import sys
import tempfile
import time
from unittest.mock import patch

SCRIPT=Path(__file__).resolve()
sys.path.insert(0,str(SCRIPT.parent))
import desktop_resume_checks as base
from desktop_resume_checks import app,merit,require,event,pause,ANSWERS,LEAD,PEER

DBOS_SHA='484b3865805372085fa4ad09f7816d88287b9de1817088e219c6337a7e7ee77e'
IDENTITY='two-step-sample'
PINS="""\
click==8.5.1 --hash=sha256:8bb5376d2006950386f8c6427613334a2acadc5f559cb80e638d00b4df957e37
croniter==8.0.1 --hash=sha256:cabb366b6f8b60d6951de25c0acfc66bb77055c38118de652f34d8c2093c6ae6
dbos==3.9.0 --hash=sha256:484b3865805372085fa4ad09f7816d88287b9de1817088e219c6337a7e7ee77e
greenlet==3.5.6 --hash=sha256:f8f0bd690e1a41294ac87905e8121c81a3761ec2583c768f13467428606c8c7a
psycopg_binary==3.3.11 --hash=sha256:25386ac74165bc8908ddf749f864eca6467015f46be7b8fc554bae69c462c420
psycopg==3.3.11 --hash=sha256:df7bcaeacddfe33dd05bf8d83b1ea575af3a1f79346f6a675f5f78d32eccc94e
python_dateutil==4.0.0 --hash=sha256:a5e246f79eb80475e691bf93862cead98decd8a498cf53ba0516fcdc0f50dc1c
pyyaml==6.0.5 --hash=sha256:141dbb7ddd9207ca020721adc8e4ab8ace1e05303a9c92d0d22f1a40201d30e1
sqlalchemy==2.1.10 --hash=sha256:0d02373b0353a167160d4b9fd380010ed7b2a2cfd406cbe867d2333caf9d0f3b
typing_extensions==4.16.0 --hash=sha256:481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8
tzdata==2026.6 --hash=sha256:0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec
"""


def runtime():
    from dbos import DBOS,SetWorkflowID
    DBOS(config=dict(name='offline-comparison',application_version='fixture-v1',
                     system_database_url='sqlite:///state.sqlite',enable_otlp=False,
                     log_level='ERROR',executor_id='local'))
    return DBOS,SetWorkflowID


def engine(srv,path,messages,cfg):
    DBOS,SetWorkflowID=runtime()
    restart='restart' in cfg
    point=cfg['point']
    counts=dict(attempts=0,vetoes=0)
    errors=[]
    first,second=messages

    @DBOS.step(name='prepare')
    def prepare():
        if restart:
            errors.append('draft step repeated')
            raise AssertionError(errors[-1])
        with closing(merit.connect(path,True)) as db:
            result=app.measured_send(srv,db,first,isolated='codex')
            require(result['answer']==ANSWERS[LEAD],'Incorrect draft')
            original=app.receipt_status(db,first,srv.providers)
            return (first['request_id'],original['seq'],original['answer'],second['run'],
                    second['request_id'],second['provider'])

    @DBOS.step(name='review')
    def review():
        if restart:
            counts['attempts']+=1
        with closing(merit.connect(path,True)) as db:
            if restart and cfg['reconcile']:
                receipt=app.receipt_status(db,second,srv.providers)
                require(receipt['state'] in ('saved','uncertain','unknown'),'Unresolved in-flight job')
                if receipt['state']=='saved':
                    require(receipt['answer']==ANSWERS[PEER],'Wrong review content')
                return receipt['state']
            if not restart and point=='saving':
                def trace(sql):
                    if sql.startswith("UPDATE sends SET state='saved'"):
                        pause(point)
                db.set_trace_callback(trace)
            try:
                result=app.measured_send(srv,db,second,isolated='codex')
            except ValueError as exc:
                if not restart or not str(exc).startswith('Isolated team approval changed'):
                    errors.append('unexpected rejection '+type(exc).__name__)
                    raise
                counts['vetoes']+=1
                return 'vetoed'
            require(not restart and result['answer']==ANSWERS[PEER],'Review changed or repeated')
            if point=='checkpoint-gap':
                pause(point)
            return 'saved'

    @DBOS.workflow(name='two-step')
    def flow():
        draft=prepare()
        require(tuple(draft[3:])==(second['run'],second['request_id'],second['provider']),
                'Review binding changed')
        if point=='between' and not restart:
            pause(point)
        return draft,review()

    DBOS.launch()
    try:
        if not restart:
            with SetWorkflowID(IDENTITY):
                result=flow()
            require(point=='saved' and result[1]=='saved','Unexpected first completion')
            pause(point)
        # Observe automatic startup recovery. Never resubmit a missing workflow.
        result=DBOS.retrieve_workflow(IDENTITY).get_result()
        draft,status=result
        require(tuple(draft)==(first['request_id'],cfg['original_seq'],ANSWERS[LEAD],
                              second['run'],second['request_id'],second['provider']),
                'Replaced or missing draft checkpoint')
    finally:
        DBOS.destroy(workflow_completion_timeout_sec=4)
    require(not errors,'Recovery error '+str(errors))
    event(status=status,**counts)


def toy(restart):
    """An independent unguarded, pipe-only counter. No MERIT send or model."""
    DBOS,SetWorkflowID=runtime()

    @DBOS.step(name='count')
    def count():
        event(counter=1)
        require(input()=='ack','No witness')
        return 1

    @DBOS.workflow(name='counter-example')
    def demo():
        return count()

    DBOS.launch()
    try:
        if restart:
            require(DBOS.retrieve_workflow(IDENTITY).get_result()==1,'No recovered counter')
        else:
            with SetWorkflowID(IDENTITY):
                demo()
    finally:
        DBOS.destroy(workflow_completion_timeout_sec=4)


def control(cmd):
    with tempfile.TemporaryDirectory(prefix='merit-resume-') as root:
        with base.worker(root,[*cmd,'toy']) as (child,_,read):
            require(read()==dict(counter=1),'Missing initial count')
            child.kill()
            require(child.wait(5)!=0 and not child.stdout.read(1),'Counter interruption failed')
        with base.worker(root,[*cmd,'repeat']) as (child,_,read):
            require(read()==dict(counter=1),'No re-entry observed')
            child.stdin.write(b'ack\n')
            child.stdin.flush()
            require(child.wait(12)==0 and not child.stdout.read(1),'Invalid toy counter')
    print('Independent counter witnessed twice across a pre-acknowledgment crash.',flush=True)


def warm():
    """Interleave both paths in one process. No timing of launch, teardown or model latency."""
    DBOS,SetWorkflowID=runtime()
    path=Path.cwd()/'warm.db'
    timings={'desktop':[],'dbos':[]}
    calls=[]
    def answer(key,spec,text,effort):
        calls.append(key)
        return 'Fixture','mock',ANSWERS[key],{}
    with (app.server(path,0,dict(base.PROVIDERS)) as srv,base.dispatch_recovery.instance(path) as owner,
          closing(merit.connect(path,True)) as db,
          patch.object(app.consult,'ask',side_effect=answer),
          patch.object(base.protected_text,'exchange',side_effect=lambda k,m,t,send,check:send())):
        srv.desktop=True
        srv.dispatch_owner=owner
        srv.text_checks=frozenset(('codex',spec[1]) for spec in base.PROVIDERS.values())
        def deliver(msg):
            with closing(merit.connect(path,True)) as conn:
                return app.measured_send(srv,conn,msg,isolated='codex')['answer']
        step=DBOS.step(name='deliver')(deliver)

        @DBOS.workflow(name='warm-comparison')
        def pair(messages):
            return [step(msg) for msg in messages]

        DBOS.launch()
        try:
            for i in range(24):
                for label in (('desktop','dbos') if i%2==0 else ('dbos','desktop')):
                    messages=base.plan_for(srv,db)
                    calls.clear()
                    start=time.perf_counter_ns()
                    if label=='desktop':
                        result=[deliver(msg) for msg in messages]
                    else:
                        with SetWorkflowID('pair-'+str(i)):
                            result=pair(messages)
                    elapsed=(time.perf_counter_ns()-start)/1e6
                    require(calls==[LEAD,PEER] and result==[ANSWERS[LEAD],ANSWERS[PEER]],'Different outcomes')
                    if i>=4:
                        timings[label].append(elapsed)
        finally:
            DBOS.destroy(workflow_completion_timeout_sec=4)
    for label,values in timings.items():
        print('Warm',label,len(values),'pairs, ms median',round(statistics.median(values),2),
              'range',round(min(values),2),round(max(values),2),flush=True)


def compare(wheels,mode):
    wheel=wheels/'dbos-3.9.0-py3-none-any.whl'
    require(hashlib.sha256(wheel.read_bytes()).hexdigest()==DBOS_SHA,'Wrong DBOS build')
    with tempfile.TemporaryDirectory(prefix='merit-wheel-') as deps:
        constraints=Path(deps)/'requirements.txt'
        constraints.write_text(PINS,encoding='ascii')
        subprocess.run([sys.executable,'-I','-B','-m','pip','--isolated','--disable-pip-version-check',
                        'install','-q','--no-index','--no-cache-dir','--only-binary=:all:',
                        '--no-compile','--ignore-installed','--find-links',str(wheels),
                        '--target',deps,'--require-hashes','-r',str(constraints)],
                       check=True,timeout=90)
        cmd=[str(SCRIPT),'--child',deps]
        if mode in ('--warm','--reconcile'):
            with tempfile.TemporaryDirectory(prefix='merit-resume-') as folder:
                with base.worker(folder,[*cmd,'warm']) as (proc,_,_):
                    require(proc.wait(45)==0,'Warm comparison failed')
                    print(proc.stdout.read(4096).decode().strip(),flush=True)
            if mode=='--warm':
                return
        control(cmd)
        scenarios=[('delivered',True)] if mode=='--smoke' else [
            (p,stop) for p,s in base.STATES.items() for stop in ([False] if s=='saved' else [True,False])]
        for label,command in [('desktop',None),('dbos',cmd)]:
            start=time.monotonic()
            for point,stop in scenarios:
                print(label,point,'stop',stop,flush=True)
                base.run_case(point,stop,command,reconcile=bool(command and mode=='--reconcile'))
            print(label,len(scenarios),'cases',round(time.monotonic()-start,2),'seconds',flush=True)


if __name__=='__main__':
    if sys.argv[1:2]==['--child']:
        root=Path.cwd()
        deps=Path(sys.argv[2]).resolve()
        require(root.name.startswith('merit-resume-') and root.parent==Path(tempfile.gettempdir()).resolve()
                and deps.parent==root.parent and deps.name.startswith('merit-wheel-'),'Temp fixture required')
        sys.path.insert(0,str(deps))
        if sys.argv[3:]==['warm']:
            warm()
        elif len(sys.argv)==4:
            toy(sys.argv[3]=='repeat')
        else:
            base.controller(engine)
    elif sys.argv[1:]==['--pins']:
        print(PINS,end='')
    elif sys.argv[1:2]==['--wheels'] and len(sys.argv)>=3 and sys.argv[3:] in ([],['--smoke'],['--reconcile'],['--warm']):
        compare(Path(sys.argv[2]).resolve(),sys.argv[3] if len(sys.argv)==4 else '')
    else:
        raise SystemExit('Expected --wheels WHEEL_DIRECTORY [--smoke | --reconcile | --warm]')
