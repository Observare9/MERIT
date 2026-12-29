"""Disposable, offline HTTP peer and protected dispatch tests. No cloud or account calls."""
from contextlib import ExitStack, contextmanager
from pathlib import Path
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
from unittest.mock import patch

LOOP='127.0.0.1'
LOCAL='qwen3.5:9b'
DIRECT='gemini-3.1-pro-preview'
CASES=('allowed','early','late','cut','wrong','fresh')
MODES=[(kind,case) for kind in ('local','gemini') for case in CASES]
STATUS='/api/status'
TAGS='/api/tags'
SHOW='/api/show'
CHAT='/api/chat'
GENERATE='/v1beta/models/'+DIRECT+':generateContent'
DUMMY='only-a-fixture'


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def sequence():
    for kind,case in MODES:
        if kind=='local':
            for path in (STATUS,TAGS,STATUS,TAGS,SHOW,STATUS):
                yield kind,case,path
        if case!='early':
            yield kind,case,CHAT if kind=='local' else GENERATE


def unique(items):
    obj=dict(items)
    require(len(obj)==len(items),'Duplicate field')
    return obj


def receive(conn,expected,marker,case):
    conn.settimeout(5)
    with conn.makefile('rb') as fp:
        head=fp.readline(512)
        method='GET' if expected in (STATUS,TAGS) else 'POST'
        require(head==f'{method} {expected} HTTP/1.1\r\n'.encode(),'Wrong model route')
        headers={}
        for _ in range(18):
            line=fp.readline(1024)
            head+=line
            if line==b'\r\n':
                break
            k,v=line.decode('ascii').split(':',1)
            k=k.lower()
            require(k not in headers and k in ('host','accept-encoding','content-type','content-length',
                    'x-goog-api-key'),'Unapproved header')
            headers[k]=v.strip()
        else:
            raise ValueError('Unexpected headers')
        size=int(headers.get('content-length','0'))
        require(0<=size<=4096 and (size>0)==(method=='POST'),'Wrong request size')
        raw=fp.read(size)
        require(len(raw)==size,'Short request')
        obj=json.loads(raw,object_pairs_hook=unique) if size else {}
    if expected==GENERATE:
        require(headers.get('x-goog-api-key')==DUMMY and
                headers['host']=='generativelanguage.googleapis.com','Unexpected cloud fixture')
    else:
        require('x-goog-api-key' not in headers and headers['host']==f'{LOOP}:{conn.getsockname()[1]}',
                'Unexpected local authority')
    if expected==STATUS:
        reply={'cloud':{'disabled':True}}
    elif expected==TAGS:
        reply={'models':[dict(name=LOCAL,size=1,digest='b'*64)]}
    elif expected==SHOW:
        require(obj=={'model':LOCAL},'Unexpected model metadata request')
        reply=dict(capabilities=['completion'],model_info={'synthetic':True})
    elif expected==CHAT:
        require(obj==dict(model=LOCAL,messages=[dict(role='user',content=marker)],stream=False,
                    options=dict(num_predict=1200,num_ctx=8192),keep_alive=180),'Local task changed')
        reply=dict(model='wrong' if case=='wrong' else LOCAL,done=True,done_reason='stop',
                   message=dict(role='assistant',content=marker+' received'))
    else:
        require(obj==dict(contents=[dict(role='user',parts=[dict(text=marker)])],
                    generationConfig=dict(maxOutputTokens=1200,candidateCount=1)),'Direct task changed')
        reply=dict(modelVersion='wrong' if case=='wrong' else DIRECT,candidates=[dict(
            finishReason='STOP',content=dict(role='model',parts=[dict(text=marker+' received')]))])
    body=json.dumps(reply).encode()
    if case=='cut' and expected in (CHAT,GENERATE):
        body=body[:len(body)//2]
    wire=(b'HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: application/json\r\nContent-Length: '
          +str(len(body)).encode()+b'\r\n\r\n'+body)
    conn.sendall(wire)
    return [conn.getpeername()[1],len(head)+len(raw),len(wire)]


def serve():
    # A single independent process with no project imports. Block until tracked.
    seed=input()
    require(len(seed)==32 and seed.isalnum(),'Bad test marker')
    with socket.socket() as listener:
        listener.bind((LOOP,0))
        listener.listen(1)
        listener.settimeout(35)
        print(listener.getsockname()[1],flush=True)
        counts=[]
        for kind,case,path in sequence():
            with listener.accept()[0] as conn:
                counts.append(receive(conn,path,seed+' '+kind+' '+case,case))
        require(len(set(c[0] for c in counts))==len(counts),'Ambiguous socket reuse')
        print(json.dumps(counts),flush=True)


@contextmanager
def receiver(mark):
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR','TEMP','TMP') if k in os.environ}
    with subprocess.Popen([sys.executable,'-I','-S','-B',str(Path(__file__).resolve()),'--peer'],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=env,text=True,
            creationflags=subprocess.CREATE_NO_WINDOW) as peer:
        timer=threading.Timer(145,peer.kill)
        timer.daemon=True
        timer.start()
        try:
            seed=secrets.token_hex(16)
            mark(peer.pid,0)
            print(seed,file=peer.stdin,flush=True)
            port=int(peer.stdout.readline(12))
            require(1024<=port<=65535 and port!=11434,'Unsafe fixture port')
            mark(peer.pid,port)
            yield peer,seed,port
        finally:
            timer.cancel()
            if peer.poll() is None:
                peer.kill()
                peer.wait(5)


class FixtureSockets:
    """Reserve distinct source ports for this fixed local script before the first send."""
    def __init__(self, stack, port):
        self.port=port
        self.remaining=[]
        self.order=[]
        for _ in sequence():
            conn=stack.enter_context(socket.socket())
            conn.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            conn.bind((LOOP,0))
            self.remaining.append(conn)
        ports=[s.getsockname()[1] for s in self.remaining]
        require(len(set(ports))==len(ports) and port not in ports,'Ambiguous fixture reservation')

    def connect(self, target, timeout, source_address=None):
        require(target==(LOOP,self.port) and source_address is None,'Outside fixture')
        require(self.remaining,'Unscheduled fixture connection')
        conn=self.remaining.pop()
        self.order.append(conn.getsockname()[1])
        conn.settimeout(timeout)
        conn.connect(target)
        return conn

    def verify(self, counts):
        require(not self.remaining and type(counts) is list and len(counts)==len(self.order)==46,
                'Incomplete fixture exchanges')
        for port,rec in zip(self.order,counts):
            require(type(rec) is list and len(rec)==3 and rec[0]==port and
                    all(type(n) is int and n>0 for n in rec),'Unmatched fixture receipt')


def exercise(port,kind,case,seed,development,watch,pool):
    import consult
    import local_engine
    import protected_text as protected
    import native_windows as win
    import http.client as http
    local=kind=='local'
    model=LOCAL if local else DIRECT
    key='ollama:'+LOCAL if local else 'gemini'
    spec=('Fixture',LOCAL,'a'*64,'isolated') if local else ('Fixture',DIRECT)
    marker=seed+' '+kind+' '+case
    expected=CHAT if local else GENERATE
    stopped=False
    rejected=[]
    attempts=[]
    replies=[]
    actual=consult._request
    exchange=protected.exchange
    class FakeTLS(http.HTTPConnection):
        default_port=443
        def connect(self):
            require(self.host=='generativelanguage.googleapis.com' and self.port==443,'Bad destination')
            self.sock=pool.connect((LOOP,port),6)
    @contextmanager
    def fixture_engine(name,digest):
        require((name,digest)==(LOCAL,'a'*64),'Wrong local model')
        token=local_engine.port.set(port)
        try:
            yield
        finally:
            local_engine.port.reset(token)
    def check():
        if stopped:
            rejected.append(case)
            raise ValueError('Synthetic approval revoked')
    def request(conn,method,path,*args,**kwargs):
        nonlocal stopped
        require((local and conn.host==LOOP and conn.port==port) or
                (not local and isinstance(conn,FakeTLS) and path==GENERATE),'Outside fixture')
        if local:
            conn._create_connection=pool.connect
        if path==expected:
            attempts.append(path)
            stopped=case=='early'
        response=actual(conn,method,path,*args,**kwargs)
        if path==expected:
            replies.append(path)
            stopped=case=='late'
        return response
    def run(*args):
        return exchange(*args,development=development)
    # Keep the real model request builders, route guard and parser. Substitute only
    # local service discovery, test credentials and the transport to the mock endpoint.
    with (patch.object(consult,'_request',side_effect=request),
          patch.object(http,'HTTPSConnection',FakeTLS),
          patch.object(local_engine,'run',fixture_engine),
          patch.object(local_engine,'installed',return_value={LOCAL:'a'*64}),
          patch.dict(os.environ,{'GEMINI_API_KEY':DUMMY,'MERIT_GEMINI_MODEL':DIRECT}),
          patch.object(win,'watch',watch),
          patch.object(protected,'exchange',side_effect=run)):
        try:
            answer=protected.dispatch(kind,key,spec,marker,'default',check)
        except consult.ConnectionNotice:
            require(case in ('early','late','cut','wrong'),'Valid task rejected')
        else:
            require(case in ('allowed','fresh') and answer[2]==marker+' received'
                    and answer[3].get('verified_text') is True,'Unexpected result accepted')
    require(attempts==[expected] and bool(rejected)==(case in ('early','late'))
            and len(replies)==int(case in ('allowed','late','fresh')),'Wrong rejection stage')


def trial(mark,watch_for,development=False):
    with receiver(mark) as (peer,seed,port), ExitStack() as sockets:
        pool=FixtureSockets(sockets,port)
        for index,(kind,case) in enumerate(MODES):
            exercise(port,kind,case,seed,development,watch_for(index),pool)
            print(kind,case,'OK',flush=True)
        line=peer.stdout.readline(4096)
        require(bool(line),'Missing fixture receipts. Check the receiver error.')
        counts=json.loads(line)
        pool.verify(counts)
        require(peer.wait(5)==0 and len(counts)==len(list(sequence()))==46,'Incomplete HTTP records')
        return counts


if __name__=='__main__':
    if sys.argv[1:]==['--peer']:
        serve()
    elif sys.argv[1:]==['--dev']:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        import native_windows
        require(native_windows.current(),'Restricted development session required')
        result=trial(lambda *_:None,lambda _:native_windows.watch,True)
        print(len(result),'mock HTTP exchanges. No ETW verdict.')
    else:
        raise SystemExit('Use --dev inside the restricted development environment.')
