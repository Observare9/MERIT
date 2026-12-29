"""Opt-in real local Qwen assignment test in the restricted Windows development environment."""
from contextlib import closing
from pathlib import Path
import http.client
import json
import sys
import time
from unittest.mock import patch

sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1])]
import consult
import local_engine
import native_windows
import protected_team
import test_protected_text as fixture


def exercise(mode):
    """A fixed synthetic input only. Never pass measurements or imported text to a model."""
    import sentinel_field as f
    scenario,stop={'early':('collector',16),'allowed':('frozen',16),
                   'late':('flapping',12),'cut':('fast',16),'fresh':('recovery',16)}[mode]
    rows=list(f.example(scenario))[:stop]
    d=f.analyze(rows,rows[-1]['scrape_s'])
    fields={'final_state':d['at_review']['status'],'alert_open':d['review_open'],
            'cached_reading_held':d['assessment']['checks']['Cached reading held'],
            'linked_recovery':d['assessment']['checks']['Linked phone preview']}
    expected='REVIEW' if d['assessment']['result']=='Complete replay' else 'WAIT'
    task=('Classify this synthetic sensor exercise. Reply with one uppercase word, no punctuation. '
          'Use REVIEW only if the final state is healthy, the alert is closed, the cached reading '
          'was held and there is a linked recovery. Otherwise use WAIT. '
          'This is a label only. Take no actions. '+json.dumps(fields,sort_keys=True))
    return task,expected


def trial(*,development=True, direct=False, sensor=False):
    if sensor and not (development and direct):
        raise ValueError('Only the restricted synthetic sensor lab may use these fixtures')
    if native_windows.current()!=development or native_windows.c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin():
        raise SystemExit('Unexpected Windows session for this test.')
    case=fixture.IsolatedDesktop()
    ask=consult.ask
    exchange=fixture.protected.exchange
    model='qwen3.5:9b'
    peer='ollama:'+model
    spec=('Local',model,local_engine.installed()[model],'isolated')
    original=consult._request
    request=http.client.HTTPConnection.request
    read=http.client.HTTPResponse.read
    try:
        case.setUp()
        srv=case.srv
        srv.providers[peer]=spec
        srv.inventory=dict(srv.providers)
        with closing(fixture.merit.connect(case.path,True)) as db:
            run=fixture.app.rooms.create(db,dict(mode='selected',title='Private room marker',
                    members=[case.provider,peer]),srv.providers)['run']
        srv.text_checks=frozenset({('codex','gpt-5.4')})
        def restricted(*args,**kw):
            return exchange(*args,development=development)
        def route(name,data):
            if not direct:
                return case.req(name,data)
            # Keep fixture HTTP traffic out of the measured broker window.
            if name=='isolation':
                return fixture.protected.inspect(srv,data)
            with closing(fixture.merit.connect(case.path,True)) as db:
                if name=='isolated-team':
                    return protected_team.approve(srv,db,data)
                case.assertEqual(name,'receipt')
                return fixture.app.receipt_status(db,data,srv.providers,srv.call_progress)
        with patch.object(fixture.protected,'exchange',side_effect=restricted):
            route('isolation',dict(action='check',client='local',model=model))
            for mode,word in [('early','RED'),('allowed','BLUE'),('late','GREEN'),
                              ('cut','PINK'),('fresh','GOLD')]:
                start=time.monotonic()
                task='Reply with just the single word '+word+'. No punctuation.'
                if sensor:
                    task,word=exercise(mode)
                plan=dict(run=run,question=task,source=task,assignment='',limit=1,members=[
                    dict(provider=case.provider,client='codex',effort='default'),
                    dict(provider=peer,client='local',effort='off')])
                grant=route('isolated-team',plan)|dict(plan=plan)
                key=protected_team.keys(grant['nonce'],1)[0]
                msg=dict(run=run,provider=peer,request_id=key,text=task,isolated_team=grant,
                         isolated_client='local',return_reply=True,effort='off')
                sent=[]
                interrupted=[]
                def stop():
                    with closing(fixture.merit.connect(case.path,True)) as db:
                        result=fixture.dispatch_recovery.stop(db,run,key)
                    case.assertEqual(result['state'],'stopped')
                    interrupted.append(mode)
                def answer(k,s,text,effort):
                    case.assertEqual((k,s,text,effort),(peer,spec,task,'off'))
                    result=ask(k,s,text,effort)
                    if mode=='late':
                        stop()
                    return result
                def transport(conn,method,path,*args,**kwargs):
                    if path=='/api/chat' and mode=='early':
                        stop()
                    if path=='/api/chat' and mode=='cut':
                        def truncate(response,*read_args,**read_kwargs):
                            # Simulate a truncated read after the real server responds.
                            data=read(response,*read_args,**read_kwargs)
                            case.assertGreater(len(data),10)
                            interrupted.append('cut')
                            return data[:len(data)//2]
                        with patch.object(http.client.HTTPResponse,'read',truncate):
                            return original(conn,method,path,*args,**kwargs)
                    return original(conn,method,path,*args,**kwargs)
                def send(conn,method,path,body=None,*args,**kwargs):
                    case.assertEqual(conn.host,'127.0.0.1')
                    case.assertNotEqual(conn.port,11434)
                    if local_engine.port.get()==11434:
                        case.assertEqual((method,path,body),('GET','/api/status',None))
                    else:
                        case.assertEqual(conn.port,local_engine.port.get())
                    case.assertIn(path,('/api/status','/api/tags','/api/show','/api/chat'))
                    if path=='/api/chat':
                        case.assertEqual(json.loads(body)['messages'],[dict(role='user',content=task)])
                        sent.append(mode)
                    return request(conn,method,path,body,*args,**kwargs)
                case.ask.reset_mock()
                case.ask.side_effect=answer
                valid=mode in ('allowed','fresh')
                with closing(fixture.merit.connect(case.path,True)) as db:
                    def deliver():
                        return fixture.app.measured_send(srv,db,msg,isolated='local')
                    with patch.object(consult,'_request',transport),patch.object(http.client.HTTPConnection,'request',send):
                        if valid:
                            outcome=deliver()
                            case.assertEqual(outcome['answer'].strip(),word)
                            case.assertEqual(deliver()['answer'],outcome['answer'])
                            if sensor:
                                print('Synthetic sensor',mode,'verified label',word,'receipt replayed',flush=True)
                        else:
                            with case.assertRaises(ValueError):
                                deliver()
                            with case.assertRaises(ValueError):
                                deliver()
                case.ask.assert_called_once()
                case.assertEqual(interrupted,[] if valid else [mode])
                case.assertEqual(sent,[] if mode=='early' else [mode])
                saved=route('receipt',msg)['state']=='saved'
                case.assertEqual(saved,valid)
                print(mode,'task sends',len(sent),'saved',saved,'seconds',round(time.monotonic()-start,2),flush=True)
        print('5 local assignment cases passed. Application checks only. No external trace.')
    finally:
        case.doCleanups()
        local_engine.close()


if __name__=='__main__':
    if sys.argv[1:]!=['--dev']:
        raise SystemExit('Explicit --dev required. Runs the installed local model with sample text.')
    trial()
