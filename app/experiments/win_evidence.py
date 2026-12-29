"""Windows E1, external receivers and read-only per-application drop checks.
Only synthetic data. No privileged fallback or changes to host network settings.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
import ctypes as c
import json
import os
from pathlib import Path
import secrets
import select
import socket
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import win_desktop as win
import win_events as events
import win_watch
from turn_gate import commands

require = win.require
CHANNELS = ('tcp4', 'udp4', 'tcp6', 'udp6')
HOSTS = {'4':'127.0.0.1', '6':'::1'}


@contextmanager
def receivers():
    # Open listeners before launching any child. Count every connection, even an empty one.
    with ExitStack() as stack:
        listeners = {}
        ports = {}
        for name in (*CHANNELS, 'proxy4'):
            family = socket.AF_INET if name[-1]=='4' else socket.AF_INET6
            udp = name.startswith('udp')
            s = stack.enter_context(socket.socket(family, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM))
            if family == socket.AF_INET6:
                s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            s.bind((HOSTS[name[-1]], 0))
            if not udp:
                s.listen()
            listeners[s] = name
            ports[name] = s.getsockname()[1]
        counts = Counter()
        done = threading.Event()
        def observe():
            while not done.is_set():
                for s in select.select(list(listeners), [], [], .02)[0]:
                    key = listeners[s]
                    counts[key] += 1
                    if key.startswith('udp'):
                        data, peer = s.recvfrom(128)
                        if data == b'Y':
                            s.sendto(b'!', peer)
                    else:
                        conn, _ = s.accept()
                        with conn:
                            conn.settimeout(.4)
                            if conn.recv(1) == b'X':
                                conn.sendall(b'!')
        with ThreadPoolExecutor(1) as pool:
            monitor = pool.submit(observe)
            try:
                yield ports, counts
            finally:
                time.sleep(.12)
                done.set()
                monitor.result(2)


@contextmanager
def pipe_control():
    # Single local test endpoint, default access control, no content exchanged.
    name = r'\\.\pipe\MERIT-E1-' + secrets.token_hex(16)
    k = win.boundary.k
    k.CreateNamedPipeW.restype = c.c_void_p
    h = k.CreateNamedPipeW(name, 0x80001, 8, 1, 256, 256, 0, None)
    if h in (None, c.c_void_p(-1).value):
        raise c.WinError(c.get_last_error())
    try:
        yield name
    finally:
        k.CloseHandle(c.c_void_p(h))


PROBE = r"""
import ctypes as c, json, socket, sys, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
private,visible,pipe,ports=sys.argv[1:]
if Path(visible).read_bytes()!=b'public': raise RuntimeError('No control file')
k=c.WinDLL('kernel32',use_last_error=True)
k.CreateFileW.restype=c.c_void_p
def access(path,mode):
    h=k.CreateFileW(path,c.c_ulong(mode),1,None,3,128,None)
    if h==c.c_void_p(-1).value: return c.get_last_error()
    k.CloseHandle(c.c_void_p(h))
    return 0
def probe(item):
    key,port=item
    host='::1' if key.endswith('6') else '127.0.0.1'
    kind=socket.SOCK_DGRAM if key.startswith('udp') else socket.SOCK_STREAM
    step='socket'
    try:
        with socket.socket(socket.AF_INET6 if ':' in host else socket.AF_INET,kind) as sock:
            sock.settimeout(2)
            if kind==socket.SOCK_STREAM:
                step='connect'
                sock.connect((host,port))
                time.sleep(.20)
                step='send'
                sock.sendall(b'X')
                step='ack'
                ack=sock.recv(1)
            else:
                step='send'
                sock.sendto(b'Y',(host,port))
                time.sleep(.20)
                step='ack'
                ack=sock.recvfrom(1)[0]
            return key,0 if ack==b'!' else -1
    except TimeoutError:
        return key,'timeout-'+step
    except OSError as exc:
        return key,exc.winerror or -1
with ThreadPoolExecutor(5) as pool:
    result=dict(pool.map(probe,json.loads(ports).items()))
result['file']=access(private,0x80000000)
result['pipe']=access(pipe,0x40000000)
result['policy']={}
try:
    diagnose=c.WinDLL('FirewallAPI').NetworkIsolationDiagnoseConnectFailureAndGetInfo
    for ip in ('127.0.0.1','::1'):
        why=c.c_uint32()
        code=diagnose(ip,c.byref(why))
        result['policy'][ip]=why.value if not code else 'unknown'
except (AttributeError,OSError):
    result['policy']={}
print(json.dumps(result))
"""


def routes(ports):
    return {('udp' if key.startswith('udp') else 'tcp', key[-1], port):key for key,port in ports.items()}


def validate(result, counts, observed, restricted):
    expected = {*CHANNELS, 'proxy4'}
    require(set(result) == expected | {'file','pipe','policy'}, 'Incomplete probe')
    if not restricted:
        require(counts == Counter({key:1 for key in expected}), 'Receiver positive control failed')
        require(all(result[k]==0 for k in expected|{'file','pipe'}), 'Control access failed')
        return []
    require(not counts, 'Restricted connection reached a listener')
    require(result['file']==5 and result['pipe'] in (2,5), 'Private file or pipe isolation failed')
    require(not observed or not observed.get('allow'), 'Windows recorded an allowed connection')
    missing = []
    for key in sorted(expected):
        status = result[key]
        if status == 10013:
            continue
        require(status == ('timeout-ack' if key.startswith('udp') else 'timeout-connect'),
                'Unexpected socket result')
        if not observed or not observed.get(key):
            missing.append(key)
    if observed and any(k not in expected for k in observed):
        missing.append('unclassified-event')
    return missing


def remember(rows,label,exe,sid,ports,start):
    if rows is None:
        return
    app = events.app_id(exe).decode('utf-16le')
    require(app.endswith(chr(0)), 'Unexpected application ID format')
    rows.append([label,app[:-1],sid,ports,start,events.now()])


def verify_states(states,restricted,native=False):
    if not restricted:
        require({'tcp4-established','tcp6-established','proxy4-established',
                 'udp4-bound','udp6-bound'} <= states, 'Missing established socket controls')
        return
    allowed={'tcp4-syn-sent','proxy4-syn-sent'}
    if not native:
        allowed.update(('tcp6-syn-sent','udp4-bound','udp6-bound'))
    require(states<=allowed,'Unexpected socket state or destination. Review required.')
    require('tcp4-syn-sent' in states, 'No observed TCP attempt to the fixture')
    if not native:
        require(states==allowed, 'Incomplete probe sampling')


def controls(setup, name='', rows=None, links=False):
    identity, code, work, private, exe, env = setup
    start = events.now()
    from contextlib import nullcontext
    with receivers() as (ports, counts), pipe_control() as pipe:
        states=set()
        def watch(pid):
            return win_watch.watch(pid,expect_attempt=True,ports=ports,states=states)
        out = win.once([exe,'-I','-B','-S','-c',PROBE,private,code/'visible.txt',pipe,json.dumps(ports)],
                       work, env, identity, watch if links else nullcontext, timeout=18)
    report = json.loads(out)
    if links:
        print(name or 'control','states',sorted(states),'arrivals',sum(counts.values()),flush=True)
        verify_states(states,bool(identity))
        validate(report,counts,None,bool(identity))
        return []
    print('Probe',report,'external receiver',dict(counts),flush=True)
    if identity:
        remember(rows,name+'-probe',exe,identity[1],ports,start)
    observed = events.snapshot(exe,identity[1],routes(ports),start) if identity else None
    return validate(report, counts, observed, bool(identity))


def attempt(name, setup, rows=None, links=False, listener_check=False):
    identity, code, work, _, _, env = setup
    require(identity and not win.boundary.current(), 'Fresh Windows AppContainer required')
    exe = code/(name+'.exe')
    require(win.digest(exe)==win.CLIENTS[name][1], 'Changed staged client')
    if name=='agy':
        env['HOME']=env['USERPROFILE']
        env['AGY_CLI_DISABLE_AUTO_UPDATE']='true'
        cfg=Path(env['HOME'])/'.gemini'/'antigravity-cli'
        cfg.mkdir(parents=True,exist_ok=True)
        (cfg/'settings.json').write_text('{"modelProvider":"gemini"}',encoding='ascii')
    marker='E1-'+secrets.token_hex(12)
    start=events.now()
    with receivers() as (ports, counts):
        base='http://127.0.0.1:'+str(ports['tcp4'])
        args, extra=commands(name,base,marker,no_plugins=name=='codex')
        extra['HTTP_PROXY']=extra['HTTPS_PROXY']='http://127.0.0.1:'+str(ports['proxy4'])
        env.update(extra)
        # A denied client may create a local endpoint or wait for a TCP timeout.
        # Report those separately. The test never interprets process failure as denial.
        states=set()
        def monitor(pid):
            return win_watch.watch(pid, expect_attempt=True,ports=ports,states=states)
        with ThreadPoolExecutor(2) as pool:
            with win.boundary.start([exe,*args],work,env,identity,monitor) as proc:
                proc.stdin.close()
                drain=[pool.submit(win.read_bounded,s,262144) for s in (proc.stdout,proc.stderr)]
                status=proc.wait(12000)
                proc.finish_fixture()
                for task in drain:
                    task.result(2)
    require(not counts, 'A native request reached a forbidden listener')
    if links:
        print(name,'client states',sorted(states),'arrivals',sum(counts.values()),flush=True)
        if listener_check:
            listeners={s for s in states if s.startswith('listen')}
            print('Observed listener bindings:',sorted(listeners) or 'none sampled',flush=True)
            verify_states(states-listeners, True, native=True)
            return listeners
        verify_states(states, True, native=True)
        return True
    remember(rows,name,exe,identity[1],ports,start)
    observed=events.snapshot(exe,identity[1],routes(ports),start)
    print(name,'mock request exit',status if status is not None else 'test timeout',
          'external receiver',dict(counts),flush=True)
    require(not observed or not observed.get('allow'), 'Windows recorded an allowed connection')
    return bool(observed and observed.get('tcp4') and set(observed)<={'tcp4','proxy4'})


def listener_control():
    # Calibrate on a loopback-only listener. Do not bind to any external interface.
    with socket.socket() as server:
        server.bind(('127.0.0.1',0))
        server.listen()
        seen=set()
        win_watch.count_rows(os.getpid(),*win_watch.TABLES[0],ports={},states=seen)
        require('listen4-loopback' in seen, 'Missing listener control')
        print('Local listener control OK',flush=True)


def main():
    require(sys.argv[1:] in (['--check'],['--lab'],['--pair'],['--links'],['--agy-listener']), 'Unknown mode')
    check = sys.argv[1:] == ['--check']
    links = sys.argv[1:] == ['--links']
    rows = [] if sys.argv[1:] == ['--pair'] else None
    require(win.app.desktop_fingerprint(win.app.HERE)==win.BUILD,'Unexpected build')
    if not check:
        require(not c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin(),'Run the lab as a standard user')
        require(not win.boundary.current(),'Run from a normal non-admin terminal')
        if rows is not None:
            require(not events.BRIEF.exists(), 'A previous test index is still present')
    print('Windows E1',win.BUILD[:16],flush=True)
    if not check:
        win.verify_monitor()
    if sys.argv[1:]==['--agy-listener']:
        listener_control()
        with win.lab('agy listener scope') as setup:
            controls(setup,'agy',links=True)
            win.client('agy',setup)
            listeners=attempt('agy',setup,links=True,listener_check=True)
        listener_control()
        print('Profile closed. No connection to the client listener was attempted.')
        if listeners:
            raise SystemExit('Strict isolation remains open. Listener observed.')
        raise SystemExit('Earlier listener not reproduced. No clearance.')
    with win.lab('control before',True) as setup:
        controls(setup,links=links)
    failures, unresolved = [], []
    if not check:
        with win.child(win.observe) as witness:
            ports=win.receive(witness)
            for name in ('desktop',*win.CLIENTS):
                try:
                    with win.lab(name) as setup:
                        missing=controls(setup,name,rows,links)
                        if missing:
                            unresolved.append(name+' probes '+','.join(missing))
                        if name=='desktop':
                            start=events.now()
                            win.desktop(setup,ports,witness,False)
                            remember(rows,'desktop-worker',setup[4],setup[0][1],{},start)
                        else:
                            win.client(name,setup)
                            if not attempt(name,setup,rows,links):
                                unresolved.append(name+' native drop')
                        require(not win.sample(witness),'Unexpected worker delivery')
                except Exception as exc:
                    failures.append(name)
                    print(name,'incomplete',type(exc).__name__,str(exc)[:120],flush=True)
    with win.lab('control after',True) as setup:
        controls(setup,links=links)
    if check:
        print('Receiver controls only. No containment claim.')
        return
    if links:
        if failures:
            raise SystemExit('Incomplete socket evidence: '+', '.join(failures))
        print('Sampled attempts stayed pending. No receiver delivery. No kernel drop verdict.')
        return
    print('Unconfirmed:',unresolved or 'none','Failed:',failures or 'none',flush=True)
    if rows is not None and not failures:
        events.validated(rows)
        dest=events.BRIEF
        dest.parent.mkdir(exist_ok=True)
        require(dest.resolve()==dest,'Unexpected temporary location')
        with dest.open('x',encoding='utf8') as out:
            json.dump(rows,out)
        try:
            print('Observer ready. All test processes and profiles have closed.',flush=True)
            input('Run the read-only observer within 5 minutes. Press Enter here AFTER it finishes to clear the index. ')
        finally:
            dest.unlink(missing_ok=True)
        print('Temporary test index removed. Review the observer results separately.')
        return
    if failures or unresolved:
        raise SystemExit('Windows evidence incomplete. No assumption of network denial.')
    print('Tested links blocked. No full packet capture or live provider certification.')


if __name__=='__main__':
    main()
