"""Synthetic native client comparisons. This never grants access to a live account."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import gzip
import hashlib
import http.server
import io
import json
from pathlib import Path
import secrets
import shutil
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
if __name__ == '__main__':
    sys.path.insert(0,str(HERE))
from native_wire import chunks


def require(ok):
    if not ok:
        raise ValueError('Incomplete native client comparison.')


class Fixture(http.server.BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self,*args):
        pass

    def send_error(self,code,*args,**kwargs):
        if code!=403:
            self.server.refused.append('error')
        super().send_error(code,*args,**kwargs)

    def do_CONNECT(self):
        self.server.refused.append('play' if self.path.lower()=='play.googleapis.com:443' else 'other')
        self.send_error(403)

    def do_POST(self):
        s = self.server
        s.requests += 1
        require(not self.headers.get('Transfer-Encoding'))
        n, = self.headers.get_all('Content-Length',[])
        require(0 < int(n) <= 1048576)
        raw = self.rfile.read(int(n))
        require(len(raw)==int(n))
        encoding,=self.headers.get_all('Content-Encoding',['identity'])
        require(encoding.lower() in ('identity','gzip'))
        if encoding.lower()=='gzip':
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
                raw = f.read(1048577)
        require(len(raw)<=1048576)
        if s.kind!='agy':
            if not self.admit(raw):
                self.send_error(403)
                return
        else:
            if not self.gemini(raw):
                return
        self.reply()

    def admit(self,raw):
        from native_relay import identify, unique
        s=self.server
        body=json.loads(raw,object_pairs_hook=unique)
        model=body.get('model')
        if isinstance(model,str) and model!=s.model:
            s.secondary+=1
            s.copied+=int(s.prompt in json.dumps(body,ensure_ascii=False))
            return False
        try:
            actual=identify(s.kind,s.model,self.path,body)
        except (ValueError,KeyError,IndexError,TypeError):
            s.unexpected+=1
            return False
        if actual!=hashlib.sha256(s.prompt.encode()).hexdigest():
            s.unexpected+=1
            return False
        if s.route is not None:
            s.retries+=1
            return False
        s.route=s.model
        return True

    def gemini(self,raw):
        s=self.server
        user = json.loads(raw)['contents'][-1]
        text = '\n'.join(p['text'] for p in user['parts'] if 'text' in p).replace('\r\n','\n')
        model=self.path.split('/models/')[1].split(':')[0]
        if model!='gemini-3.1-pro-preview':
            s.aux.append((model=='gemini-3.1-flash-lite-preview',s.prompt in text))
            self.send_error(403)
            return
        require(s.route is None)
        require(user['role']=='user')
        if text != s.prompt:
            require(text.count('<USER_REQUEST>') == text.count('</USER_REQUEST>') == 1)
            task, end, _ = text.partition('<USER_REQUEST>')[2].partition('</USER_REQUEST>')
            require(end and task.strip() == s.prompt)
        s.route = model
        return True

    def reply(self):
        s=self.server
        # Keep the main connection open across multiple independent PID samples.
        # Short-lived secondary requests are counted directly at the local receiver.
        time.sleep(.25)
        if s.case=='queued-stop':
            self.send_error(403)
            return
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.send_header('Connection','close')
        self.end_headers()
        self.wfile.write(chunks(s.kind,s.first,model=s.model))
        self.wfile.flush()
        if s.case!='stream-stop':
            self.wfile.write(chunks(s.kind,s.first,s.tail,model=s.model))
            self.wfile.flush()
            s.completed = True


def serve():
    config=json.loads(input())
    with http.server.HTTPServer(('127.0.0.1',0),Fixture) as s:
        s.prompt,s.first,s.tail,s.case = (config[k] for k in ('prompt','first','tail','case'))
        s.kind,s.model=config['kind'],config['model']
        s.secondary=s.copied=s.retries=s.unexpected=0
        s.requests=0
        s.completed=False
        s.route=None
        s.refused=[]
        s.aux=[]
        def error(*args):
            s.refused.append('error')
        s.handle_error=error
        reader=threading.Thread(target=s.serve_forever,args=(.025,),daemon=True)
        reader.start()
        print(s.server_port,flush=True)
        require(input()=='end')
        # Observe pending retries through process exit and drain queued requests.
        time.sleep(.3)
        s.shutdown()
        reader.join()
        print(json.dumps(dict(route=s.route,requests=s.requests,completed=s.completed,aux=s.aux,
                              secondary=s.secondary,copied=s.copied,retries=s.retries,unexpected=s.unexpected,
                              play=s.refused.count('play'),other=s.refused.count('other'),
                              errors=s.refused.count('error'))),flush=True)


def run_one(win,setup,exe,mode,case,dev):
    import antigravity as ag
    identity,code,work,_,python,env=setup
    import protected_text as pt
    native=mode in pt.CHECK_MODELS
    acp=not native and mode!='print'
    marker='E1-'+secrets.token_hex(12)
    first,tail='BEGIN'+secrets.token_hex(10),'END'+secrets.token_hex(10)
    if case=='long':
        marker+=' '+ ' '.join(f'Record {i} sample {secrets.token_hex(10)}.' for i in range(240))
    config=dict(kind=mode if native else 'agy',model=pt.CHECK_MODELS.get(mode),prompt=(ag._GUARD if acp else '')+marker,first=first,tail=tail,case=case)
    relay,client,ports=set(),set(),{}
    def monitor(states,bindings):
        return lambda pid:nullcontext() if dev else win.watch(pid,expect_attempt=True,ports=bindings,states=states)
    with ThreadPoolExecutor(4) as pool, win.start(
            [python,'-I','-B','-S','-u',code/'agy_probe.py'],work,env,identity,monitor(relay,ports),
            inherit_restricted=dev) as svc:
        errors=pool.submit(win.read_bounded,svc.stderr,32768)
        def read():
            raw=pool.submit(svc.stdout.readline,512).result(6)
            require(raw.endswith(b'\n'))
            return json.loads(raw)
        payload=json.dumps(config).encode()+b'\n'
        require(pool.submit(svc.stdin.write,payload).result(6)==len(payload))
        port=read()
        require(type(port) is int and 1024<=port<=65535)
        ports['relay']=port
        if not dev:
            active=set()
            win.count_rows(svc.pid,*win.TABLES[0],ports=ports,states=active)
            require(active=={'relay-listen'})
            relay.update(active)
        home=win.homes(env,work,mode if native else 'agy')
        base='http://127.0.0.1:'+str(port)
        home.update(HTTP_PROXY=base,HTTPS_PROXY=base,NO_PROXY='127.0.0.1',NO_COLOR='1')
        if native:
            args,extra=pt.command(mode,config['model'],port)
            home.update(extra)
        else:
            home['HOME']=home['USERPROFILE']
            cfg=Path(home['HOME'])/'.gemini'/'antigravity-cli'
            cfg.mkdir(parents=True)
            (cfg/'settings.json').write_text('{"modelProvider":"gemini"}',encoding='ascii')
            home.update(AGY_CLI_DISABLE_AUTO_UPDATE='true',GOOGLE_GEMINI_BASE_URL=base,GEMINI_API_KEY='fixture')
            args=['--print',marker,'--disable-slash-commands']
            if acp:
                args=['acp','--stdio','--include-default-customizations=false']
                if mode=='desktop':
                    args.append('--disable-telemetry')
                args.extend(['--log-file',str(work/'acp.log')])
        with win.start([exe,*args],work,home,identity,monitor(client,{'tcp4':port}),
                       inherit_restricted=dev) as proc:
            err=pool.submit(win.read_bounded,proc.stderr,262144)
            if acp:
                session=ag._Session(proc)
                try:
                    answer=pool.submit(session.run,str(work),marker,'default','default').result(24)[2]
                    ended=True
                except ag.AgentError:
                    if case not in ('queued-stop','stream-stop'):
                        raise
                    answer=''.join(session.chunks)
                    ended=False
                proc.stdin.close()
            else:
                if native:
                    payload=marker.encode()
                    require(pool.submit(proc.stdin.write,payload).result(6)==len(payload))
                proc.stdin.close()
                out=pool.submit(win.read_bounded,proc.stdout,262144)
            rc=proc.wait(18000 if not acp else 5000)
            require(rc is not None)
            if not acp:
                answer=out.result(2).decode('utf8')
                if not native:
                    answer=answer.removesuffix('\n').removesuffix('\r')
                ended=rc==0
            diagnostics=err.result(2)
            if not native or case in ('queued-stop','stream-stop'):
                require(tail.encode() not in diagnostics)
        svc.stdin.write(b'end\n')
        report=read()
        require(svc.wait(3000)==0 and not errors.result(2))
    allowed=case in ('allowed','fresh','long')
    require(report['errors']==0)
    if native:
        require(report['route']==config['model'] and report['completed']==allowed)
        require(report['requests']==1+report['retries']+report['secondary']+report['unexpected'])
        require((pt.verified_output(answer.encode(),first+tail) and ended) if allowed else tail not in answer)
        if not dev:
            pt.check_sockets(relay,client-{'listen4-loopback'})
        return dict(client=mode,case=case,accepted=allowed,end=ended,
                    listener=None if dev else 'listen4-loopback' in client,**report)
    require(report['requests']==1+len(report['aux']) and report['other']==0 and report['route'] and report['completed']==allowed)
    require((answer==first+tail and ended and rc==0) if allowed else tail not in answer)
    if not dev:
        from protected_text import check_sockets
        check_sockets(relay,client-{'listen4-loopback'})
    return dict(mode=mode,case=case,play=report['play'],model=report['route'],end=ended,aux=report['aux'],
                listener=None if dev else 'listen4-loopback' in client,accepted=allowed)


def audit(*,development=False):
    import native_windows as win
    import protected_text as pt
    require(win.current()==development and not win.c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin())
    rows=[]
    for kind in pt.CHECK_MODELS:
        for case in ('allowed','queued-stop','stream-stop','fresh','long'):
            with win.container(development) as setup:
                code=setup[1]
                exe=win.install_client(kind,code)
                for name in ('agy_probe.py','native_wire.py','native_relay.py'):
                    shutil.copyfile(HERE/name,code/name)
                    require(win.digest(code/name)==win.digest(HERE/name))
                row=run_one(win,setup,exe,kind,case,development)
                rows.append(row)
                if development:
                    print(row,flush=True)
    return dict(audit=rows,live=False)


def compare(*,development=False):
    import native_windows as win
    import antigravity as ag
    require(win.current()==development and not win.c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin())
    source=ag.path()
    require(source)
    rows=[]
    for mode,case in [('print','allowed'),('acp','allowed'),('desktop','allowed'),
                      ('desktop','queued-stop'),('desktop','stream-stop'),('desktop','fresh'),('print','allowed')]:
        with win.container(development) as setup:
            code=setup[1]
            exe=code/'agy.exe'
            shutil.copyfile(source,exe)
            require(win.digest(exe) in ag._REVIEWED)
            for name in ('agy_probe.py','native_wire.py'):
                shutil.copyfile(HERE/name,code/name)
                require(win.digest(code/name)==win.digest(HERE/name))
            row=run_one(win,setup,exe,mode,case,development)
            rows.append(row)
            if development:
                print(row,flush=True)
    require(len({row['model'] for row in rows})==1)
    return dict(comparison=rows,live=False)


if __name__=='__main__':
    serve()
