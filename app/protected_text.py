"""Explicit Windows single-turn transport. No direct fallback and no credential transfer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
import sys
import threading
import time

import consult
import native_wire
import protected_pipe

HERE = Path(__file__).resolve().parent
LOCK = threading.Lock()
CHECK_MODELS = {'codex':'gpt-5.4', 'claude':'claude-sonnet-4-6'}
PIPE_MODELS = {'local':('qwen3.5:9b','qwen3:8b','deepseek-r1:8b'),
               'gemini':('gemini-3.1-pro-preview','gemini-3.1-flash-lite')}


def route(provider, spec):
    kind = provider.partition(':')[0]
    if kind=='ollama' and len(spec)==4 and spec[3]=='isolated' and spec[1] in PIPE_MODELS['local']:
        if provider=='ollama:'+spec[1] and isinstance(spec[2],str) and re.fullmatch('[a-f0-9]{64}',spec[2]):
            return 'local'
    if (kind=='gemini' and len(spec)==2 and spec[1] in PIPE_MODELS['gemini']
            and provider in ('gemini','gemini:'+spec[1])):
        return 'gemini'
    if kind not in ('chatgpt','openai','anthropic') or len(spec)<2:
        return None
    model = spec[1]
    if not isinstance(model,str) or not consult._MODEL.fullmatch(model):
        return None
    if kind in ('chatgpt','openai') and model in consult._OPENAI:
        return 'codex'
    if kind=='anthropic' and model in consult._CLAUDE:
        return 'claude'
    return None


def require(value):
    if not value:
        raise ValueError('Protected text verification failed.')


def command(kind, model, port):
    require(kind in CHECK_MODELS and consult._MODEL.fullmatch(model) and type(port) is int and 1024<=port<=65535)
    host = 'http://127.0.0.1:'+str(port)
    env = dict(NO_PROXY='127.0.0.1', NO_COLOR='1', DISABLE_AUTOUPDATER='1')
    if kind=='codex':
        args = ['exec','--ephemeral','--ignore-user-config','--ignore-rules','--skip-git-repo-check',
                '--sandbox','read-only','-m',model,'-c','model_provider="merit"',
                '-c','model_providers.merit={name="MERIT",base_url="'+host+'/v1",wire_api="responses",request_max_retries=0,stream_max_retries=0}',
                '-c','analytics.enabled=false','-c','features.plugins=false',
                '-c','check_for_update_on_startup=false','-']
    else:
        env.update(CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1',
                   ANTHROPIC_API_KEY='local-only', ANTHROPIC_BASE_URL=host)
        args = ['-p','--bare','--restricted','--tools','','--no-session-persistence',
                '--model',model,'--system-prompt','Text only. No tools.']
    return args,env


def verified_output(raw, expected):
    # Never trim leading/trailing spaces, normalize Unicode, or discard extra lines.
    value = raw.decode('utf8').replace('\r\n','\n')
    answer = expected.replace('\r\n','\n')
    return bool(answer.strip()) and value in (answer, answer+'\n')


def check_sockets(relay, client):
    transitions = {'tcp4-'+x for x in ('closed','syn-sent','established','fin-wait-1',
                   'fin-wait-2','close-wait','closing','last-ack','time-wait','delete')}
    require({'relay-listen','relay-established'} <= relay <=
            {'listen4-loopback','relay-listen','relay-established','relay-transition'})
    require('tcp4-established' in client and client <= transitions)


def exchange(kind, model, prompt, provider_call, check, *, development=False):
    """Two constrained processes. Only the supplied host callback can contact a provider."""
    if kind in PIPE_MODELS:
        require(model in PIPE_MODELS[kind])
        return protected_pipe.exchange(kind,model,prompt,provider_call,check,development=development)
    import native_windows as win
    require(kind in CHECK_MODELS and win.current() == development)
    require(not win.c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin())
    digest = hashlib.sha256(prompt.encode('utf8')).hexdigest()
    relay, client = set(), set()
    binding = {}
    counts = {'relay':{},'client':{}}
    with win.container(development) as (identity,code,work,_,python,env):
        exe = win.install_client(kind,code)
        for file in ('native_relay.py','native_wire.py'):
            source = HERE / file
            require(source.resolve()==source)
            shutil.copyfile(source,code/file)
            require(win.digest(code/file)==win.digest(source))
        home = win.homes(env,work,kind)
        def observe(pid):
            return nullcontext() if development else win.watch(pid,expect_attempt=True,ports=binding,
                states=relay,evidence=counts['relay'])
        with ThreadPoolExecutor(5) as pool, win.start(
                [python,'-I','-B','-S','-u',code/'native_relay.py'],work,env,identity,
                observe,inherit_restricted=development) as server:
            diagnostics = pool.submit(win.read_bounded,server.stderr,65536)
            def write(msg):
                payload = json.dumps(msg,ensure_ascii=True).encode()+b'\n'
                require(pool.submit(server.stdin.write,payload).result(5)==len(payload))
            def read():
                raw = pool.submit(server.stdout.readline,256).result(32)
                require(raw.endswith(b'\n') and len(raw)<256)
                return json.loads(raw)
            write(dict(kind=kind,model=model))
            port = read()['port']
            args, extra = command(kind,model,port)
            binding['relay']=port
            if not development:
                active=set()
                win.count_rows(server.pid,*win.TABLES[0],ports=binding,states=active)
                require(active=={'relay-listen'})
                relay.update(active)
            def observe_client(pid):
                return nullcontext() if development else win.watch(
                    pid,expect_attempt=True,ports={'tcp4':port},states=client,evidence=counts['client'])
            check()
            with win.start([exe,*args],work,home|extra,identity,observe_client,
                           inherit_restricted=development) as process:
                out, err = [pool.submit(win.read_bounded,s,524288) for s in (process.stdout,process.stderr)]
                payload = prompt.encode('utf8')
                require(pool.submit(process.stdin.write,payload).result(10)==len(payload))
                process.stdin.close()
                request=read()
                require(set(request)=={'digest','request_bytes'} and request['digest']==digest
                        and type(request['request_bytes']) is int and 0<request['request_bytes']<=1048576)
                if not development:
                    # Require both PID observations before releasing the approved host request.
                    for _ in range(50):
                        if 'relay-established' in relay and 'tcp4-established' in client:
                            break
                        time.sleep(.02)
                    check_sockets(relay,client)
                check()
                if not development:
                    require(win.paired(process.pid,server.pid,port))
                result = provider_call()
                check()
                answer,meta = result[2:]
                require(not meta.get('truncated') and isinstance(answer,str) and 0<len(answer)<=65536)
                if not development:
                    check_sockets(relay,client)
                write({'text':answer})
                server.stdin.close()
                wire=(native_wire.chunks(kind,answer[:-1],model=model)
                      +native_wire.chunks(kind,answer[:-1],answer[-1:],model=model))
                require(read()=={'finished':True,'response_bytes':len(wire),
                                 'digest':hashlib.sha256(wire).hexdigest()})
                require(process.wait(20000)==0)
                err.result(2)
                require(verified_output(out.result(2),answer))
            require(server.wait(3000)==0 and not diagnostics.result(2) and not server.stdout.read(1))
        if not development:
            check_sockets(relay,client)
            require(all(item.get('samples',0)>0 for item in counts.values()))
            result=(*result[:3],dict(result[3],network_observation={
                'request_bytes':request['request_bytes'],'response_bytes':len(wire),
                'paired':True,'client_samples':counts['client']['samples'],
                'relay_samples':counts['relay']['samples']}))
    check()
    return result


def dispatch(kind, provider, spec, text, effort, check, *, admit=None):
    if sys.platform!='win32' or kind not in (*CHECK_MODELS,*PIPE_MODELS) or route(provider,spec)!=kind:
        raise consult.ConnectionNotice('That isolated text route is unavailable. No other route was used.')
    if not LOCK.acquire(blocking=False):
        raise consult.ConnectionNotice('An isolation check or send is already running. No request was sent.')
    try:
        # The broker takes no destination, request body, authentication or tools from the relay.
        used = False
        def send():
            nonlocal used
            require(not used)
            used = True
            check()
            if admit is not None:
                require(admit())
            return consult.ask(provider,spec,text,effort=effort)
        label,session,answer,meta = exchange(kind,spec[1],text,send,check)
        return label,session,answer,dict(meta,isolated_client=kind,verified_text=True)
    except consult.ConnectionNotice:
        raise
    except Exception:
        raise consult.ConnectionNotice('Isolated reply unconfirmed. No fallback was used. Check provider history before retrying.') from None
    finally:
        LOCK.release()


def _pipe_sample(kind,model,prompt,answer):
    local=kind=='local'
    class Fixture:
        host='127.0.0.1' if local else consult._CLOUD['gemini'][1]
        port=consult.local_engine.port.get() if local else 443
        status=200
        sent=0
        def request(self,method,path,body,headers):
            self.sent+=1
            require(method=='POST' and self.sent==1 and json.loads(body)==payload)
        def getresponse(self):
            return self
        def read(self,n):
            return json.dumps(protected_pipe.sample(kind,model,answer)).encode()[:n]
        def close(self):
            pass
    if local:
        path='/api/chat'
        payload=dict(model=model,stream=False,messages=[dict(role='user',content=prompt)])
        altered=dict(payload,messages=[dict(role='user',content=prompt+' extra')])
    else:
        path=f'/v1beta/models/{model}:generateContent'
        payload=dict(contents=[dict(role='user',parts=[dict(text=prompt)])],generationConfig={})
        altered=dict(payload,contents=payload['contents']*2)
    conn=Fixture()
    for body in (altered,payload,payload):
        before=conn.sent
        if body is payload and not before:
            parsed=consult._request(conn,'POST',path,body)
            require(parsed==protected_pipe.decode(kind,model,json.dumps(parsed).encode()))
            continue
        try:
            consult._request(conn,'POST',path,body)
        except ValueError:
            require(conn.sent==before)
        else:
            raise ValueError('Unexpected simulated request.')
    require(conn.sent==1)


def synthetic(kind, model=None, *, development=False):
    if not isinstance(kind,str) or kind not in (*CHECK_MODELS,*PIPE_MODELS) or sys.platform!='win32':
        raise ValueError('Choose a supported Windows client.')
    model = model or (PIPE_MODELS[kind][0] if kind in PIPE_MODELS else CHECK_MODELS[kind])
    require(model in (PIPE_MODELS[kind] if kind in PIPE_MODELS else
                      consult._OPENAI if kind=='codex' else consult._CLAUDE))
    if not LOCK.acquire(blocking=False):
        raise ValueError('An isolated send or check is running.')
    try:
        prompt = 'Check formatted text ' + secrets.token_hex(12) + '\nSecond line.'
        answer = 'First line — ' + secrets.token_hex(12) + '\n\n**Second line**\n    a = 3'
        def sample():
            if kind in PIPE_MODELS:
                _pipe_sample(kind,model,prompt,answer)
            return 'Test','test',answer,{'model':model}
        result=exchange(kind,model,prompt,sample,
                        lambda:None,development=development)
        return {'client':kind,'model':model,'status':'formatted text verified','live':False,
                'observation':result[3].get('network_observation')}
    finally:
        LOCK.release()


def _sample_handoff(kind, parent, *, development=False):
    """No server state or provider handles. Use a private Reader and a keyless sample client."""
    from browser_session import BrowserSessions
    def rejected(fn):
        try:
            fn()
        except ValueError:
            return
        raise RuntimeError('An unauthorized Reader action succeeded.')

    child,other=kind,'other'
    members={parent,child,other}
    private='private-'+secrets.token_hex(16)
    binding=secrets.token_hex(16)
    session=BrowserSessions(require_choice=True)
    def fixture(url,**kwargs):
        return dict(url=url,text=private,title=private,links=[
            dict(title='Read guide',url='https://example.org/guide'),
            dict(title=private,url='https://other.example.org/hidden')])
    def command(action,**args):
        return session.handle(dict(run='fixture',action=action,**args),members,fixture,
                              binding=binding if action=='claim' else None)
    view=command('open',version=0,url='https://example.org/start')
    observations=[]
    calls=[]
    for mode in ('allowed','stop-before','stop-after','fresh'):
        grant=command('claim',version=view['version'],snapshot=view['snapshot'],epoch='',
                      member=child,via=parent)
        data=dict(run='fixture',version=grant['version'],token=grant['token'],actor=child)
        rejected(lambda:command('delegate',version=data['version'],child=other))
        rejected(lambda:session.choose(dict(data,actor=parent),members,lambda labels:'0',binding=binding))
        before=len(calls)
        blocked=[]
        def choose(labels):
            require(labels=={0:'Read guide'})
            text=json.dumps(dict(goal='Find the guide',labels=labels))
            require(private not in text and data['token'] not in text)
            def check():
                session.check_isolated(data,members,child,binding)
            def deliver():
                if mode=='stop-before':
                    command('stop')
                    blocked.append(not session.claim_dispatch(data,members,child))
                    raise ValueError('Stopped before simulated delivery.')
                require(session.claim_dispatch(data,members,child))
                calls.append(child)
                return 'fixture','local','0',{}
            result=exchange(kind,CHECK_MODELS[kind],text,deliver,check,development=development)
            require(result[2]=='0')
            if not development:
                seen=result[3]['network_observation']
                require(seen['paired'] and seen['request_bytes']>0 and seen['response_bytes']>0)
                observations.append(dict(seen,client=kind))
            if mode=='stop-after':
                command('stop')
            session.returned(data,child)
            return result[2]
        def select():
            return session.choose(data,members,choose,binding=binding)
        if mode.startswith('stop'):
            rejected(select)
            require(blocked==([True] if mode=='stop-before' else []))
            view=command('status')
            require(view['stopped'] and view['controller'] is None)
            view=command('reset',version=view['version'])
        else:
            require(select()['index']==0)
            rejected(select)
            view=command('release',version=data['version'])
        require(len(calls)-before==int(mode!='stop-before'))
    require(calls==[child]*3 and len(observations)==(0 if development else 3))
    return observations


def delegation_trial(*, development=False):
    observations=[]
    for kind, parent in (('codex','agy-owner'),('claude','chatgpt-owner')):
        observations.extend(_sample_handoff(kind,parent,development=development))
    return dict(live=False,delegation=dict(cases=8,child_calls=6,observations=observations))


def candidates(providers):
    if sys.platform!='win32':
        return {}
    return {p:(kind,spec[1]) for p,spec in providers.items() if (kind:=route(p,spec))}


def options(srv):
    import model_profiles
    matched = set(candidates(srv.providers).values())
    return dict(models=[dict(family=f,model=m) for f,(_,models) in model_profiles.FAMILIES.items()
                        for m in models], clients=[dict(client=k,model=m,passed=(k,m) in srv.text_checks,
                                                       matched=(k,m) in matched)
                        for k,m in sorted(matched |
                            (set(CHECK_MODELS.items()) | {('local','qwen3.5:9b'),('gemini','gemini-3.1-pro-preview')}
                             if sys.platform=='win32' else set()))])


def inspect(srv, data):
    import model_profiles
    if data=={'action':'list'}:
        return options(srv)
    if data in ({'action':'compare-agy'},{'action':'audit-clients'},{'action':'check-delegation'}) and sys.platform=='win32':
        import agy_probe
        if not LOCK.acquire(blocking=False):
            raise ValueError('A check or isolated send is running.')
        try:
            if data['action']=='check-delegation':
                return delegation_trial()
            if data['action']=='audit-clients':
                return agy_probe.audit()
            return agy_probe.compare()
        except Exception:
            if data['action']=='check-delegation':
                raise ValueError('Delegation check incomplete. No permissions granted.') from None
            if data['action']=='audit-clients':
                raise ValueError('Client audit incomplete. This diagnostic grants no permissions.') from None
            raise ValueError('Antigravity comparison incomplete. Protected access remains off.') from None
        finally:
            LOCK.release()
    if data=={'action':'offline'}:
        if not LOCK.acquire(blocking=False):
            raise ValueError('A check or isolated send is running.')
        try:
            return dict(results=[model_profiles.qualify(model_profiles.resolve(row['family'],row['model']))
                                 for row in options(srv)['models']])
        finally:
            LOCK.release()
    if set(data)=={'action','client','model'} and data['action']=='check':
        kind,model=data['client'],data['model']
        if not any(row['client']==kind and row['model']==model for row in options(srv)['clients']):
            raise ValueError('Unsupported check.')
        with srv.connection_lock:
            srv.text_checks = srv.text_checks - {(kind,model)}
        try:
            result=synthetic(kind,model)
        except Exception:
            raise ValueError('Isolation check incomplete. Use a standard Windows desktop with the reviewed client build. No account was used.') from None
        with srv.connection_lock:
            srv.text_checks = srv.text_checks | {(kind,model)}
        return result
    raise ValueError('Unknown check.')
