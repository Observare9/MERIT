"""Disposable Qwen lab. Only the separately hash-checked win_trace.py runs as admin."""
from contextlib import contextmanager, ExitStack
import ctypes as c
from ctypes.wintypes import DWORD, HANDLE
import http.client
import mmap
import os
import socket
import select
import struct
from pathlib import Path
import subprocess
import sys
import threading
import time
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent)]
import native_windows as win
import local_engine
import local_assignment
import os_launch
import win_trace as trace
import win_counts
from win_trace import require
from win_trace_lab import burst,mark,finish

k=win.kernel
k.CreateIoCompletionPort.restype=HANDLE
k.OpenProcess.restype=HANDLE
ref=c.byref


def record_life(mem,i,handle,opened,*,confirm=False):
    """Read only our retained process handle, never reopen by number after exit."""
    if not handle:
        return
    born,exited,kernel,user=(c.c_uint64() for _ in range(4))
    win.check(k.GetProcessTimes(handle,ref(born),ref(exited),ref(kernel),ref(user)))
    pid=DWORD(k.GetProcessId(handle)).value
    offset=trace.SIZE+i*trace.LIFE.size
    if confirm:
        # Only an unavailable exit time may change after the handle signals.
        # Retain both observation bounds from the original notification.
        old_pid,old_born,old_exit,old_open,closed=trace.LIFE.unpack_from(mem,offset)
        require((old_pid,old_born,old_open)==(pid,born.value,opened)
                and old_exit in (0,exited.value),'Conflicting worker lifetime records')
    else:
        closed=time.monotonic_ns()
    trace.LIFE.pack_into(mem,offset,pid,born.value,exited.value,opened,closed)


def worker_exit(mem,i,handle,opened):
    def closed(*,confirm=False):
        if len(mem) in (trace.INSPECT_SIZE,trace.FOCUS_SIZE):
            record_life(mem,i,handle,opened,confirm=confirm)
        if not confirm:
            finish(mem,i)
    return closed


class Accounting(c.Structure):
    _fields_=[('times',c.c_int64*4),('faults',DWORD),('total',DWORD),
              ('active',DWORD),('terminated',DWORD)]


class Association(c.Structure):
    _fields_=[('key',HANDLE),('port',HANDLE)]


def reconcile(total,active,seen,exits,root):
    require(total==len(seen) and not active and root in seen and set(seen)==exits,
            'Incomplete job process history')


class Engine:
    """Popen subset used by local_engine. Assign the suspended server before resume."""
    def __init__(self,cmd,*,cwd,env,register,**unused):
        require(cmd==[str(local_engine.installation()[0]),'serve'] and env['OLLAMA_NO_CLOUD']=='1'
                and env['OLLAMA_HOST'].startswith('127.0.0.1:'),'Unexpected engine')
        self.port=int(env['OLLAMA_HOST'].split(':')[1])
        require(0<self.port<65536 and self.port!=11434,'Private port required')
        self.seen={}
        self.exits=set()
        self.handles={}
        self.register=register
        self.errors=[]
        self.abort=threading.Event()
        self.complete=False
        self.start=trace.clock()
        with ExitStack() as stack:
            def own(raw):
                handle=HANDLE(raw)
                win.check(handle)
                stack.callback(k.CloseHandle,handle)
                return handle
            self.queue=own(k.CreateIoCompletionPort(HANDLE(-1),None,0,1))
            self.job=own(k.CreateJobObjectW(None,None))
            for info,obj in [(9,win.ExtendedLimits(basic=win.Limits(flags=0x2000))),
                             (7,Association(1,self.queue))]:
                win.check(k.SetInformationJobObject(self.job,info,ref(obj),c.sizeof(obj)))
            si=win.Startup(cb=c.sizeof(win.Startup))
            proc=win.Process()
            block=c.create_unicode_buffer(''.join(f'{a}={b}\0' for a,b in sorted(env.items())))
            command=c.create_unicode_buffer(subprocess.list2cmdline(cmd))
            win.check(k.CreateProcessW(cmd[0],command,None,None,False,0x08000404,
                                       block,str(cwd),ref(si),ref(proc)))
            self.process=own(proc.process)
            thread=own(proc.thread)
            self.root=proc.pid
            self.reader=threading.Thread(target=self.collect,daemon=True)
            try:
                win.check(k.AssignProcessToJobObject(self.job,self.process))
                self.next_message(2000)
                require(self.root in self.seen,'Missing server creation')
                self.reader.start()
                require(k.ResumeThread(thread)==1,'Could not resume private model service')
            except BaseException:
                k.TerminateProcess(self.process,1)
                self.abort.set()
                if self.reader.is_alive():
                    self.reader.join()
                self.release_handles()
                raise
            self.stack=stack.pop_all()

    def next_message(self,ms):
        message,key,pointer=DWORD(),HANDLE(),HANDLE()
        if not k.GetQueuedCompletionStatus(self.queue,ref(message),ref(key),ref(pointer),ms):
            if c.get_last_error()==258:
                return
            win.check(False)
        require(key.value==1,'Wrong process group')
        pid=pointer.value
        if message.value==6:  # JOB_OBJECT_MSG_NEW_PROCESS
            require(pid and pid not in self.seen,'Repeated process ID')
            # Pin the identity while the lab runs. Some forced shutdowns signal
            # ACTIVE_PROCESS_ZERO before delivering every EXIT_PROCESS message.
            handle=HANDLE(k.OpenProcess(0x101000,False,pid))  # synchronize + limited query
            if handle:
                self.handles[pid]=handle
                inside=DWORD()
                win.check(k.IsProcessInJob(handle,self.job,ref(inside)))
                require(inside.value,'Unrelated process identity')
            self.seen[pid]=self.register(pid,self.port,self.start,pid==self.root,handle)
        elif message.value in (7,8):
            require(pid in self.seen and pid not in self.exits,'Unmatched process exit')
            self.exits.add(pid)
            self.seen[pid]()
        elif message.value==4:
            self.complete=True

    def collect(self):
        try:
            while not self.complete and not self.abort.is_set():
                self.next_message(100)
        except BaseException as exc:
            self.errors.append(exc)

    def poll(self):
        return win.status(self.process,0)

    def terminate(self):
        win.check(k.TerminateJobObject(self.job,1))

    kill=terminate

    def release_handles(self):
        for handle in self.handles.values():
            k.CloseHandle(handle)
        self.handles.clear()

    def wait(self,timeout=10):
        if win.status(self.process,int(timeout*1000)) is None:
            raise subprocess.TimeoutExpired('private engine',timeout)

    def close(self):
        with self.stack:
            try:
                if not self.complete:
                    self.terminate()
                self.wait()
                self.reader.join(5)
                if self.errors:
                    raise self.errors[0]
                require(self.complete,'Job shutdown not confirmed')
                stats=Accounting()
                win.check(k.QueryInformationJobObject(self.job,1,ref(stats),c.sizeof(stats),None))
                notifications=len(self.exits)
                for pid,handle in self.handles.items():
                    require(win.status(handle,2000) is not None,'Process still running')
                    self.seen[pid](confirm=pid in self.exits)
                    self.exits.add(pid)
                print('Windows job processes',stats.total,'tracked',len(self.seen),
                      'exits',len(self.exits),'including handle confirmations',len(self.exits)-notifications,
                      'active',stats.active,flush=True)
                reconcile(stats.total,stats.active,self.seen,self.exits,self.root)
            finally:
                self.abort.set()
                self.reader.join()
                self.release_handles()


# The ordinary lab process owns the server. A separate short-lived child owns
# the client, giving the observer independent ground truth for both close events.
CLOCK_CHILD = r"""
import os,socket,sys
if sys.stdin.buffer.read(1)!=b'G':
    raise SystemExit(2)
with socket.socket() as client:
    client.settimeout(4)
    client.connect(('127.0.0.1',int(sys.argv[1])))
    client.sendall(b'A')
    with client.makefile('rb') as stream:
        if stream.read(3)!=b'XYZ': raise SystemExit(4)
    print(client.getsockname()[1],flush=True)
    if sys.argv[2]=='exit':
        # Only this disposable interpreter exits with its own test socket open.
        os._exit(0)
"""


def clock_control(mem,phase,retained=None):
    require(phase in (0,1,2) and len(mem) in (trace.INSPECT_SIZE,trace.FOCUS_SIZE),'Invalid clock control')
    offset=trace.probe_offset(phase)
    env={key:os.environ[key] for key in ('SYSTEMROOT','WINDIR') if key in os.environ}
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0))
        listener.listen(1)
        listener.settimeout(5)
        server=listener.getsockname()[1]
        started=trace.clock()
        with subprocess.Popen([sys.executable,'-I','-B','-S','-c',CLOCK_CHILD,str(server),
                               'exit' if phase==2 else 'normal'],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              env=env,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            try:
                trace.PROBE.pack_into(mem,offset,proc.pid,started,0,0,0)
                proc.stdin.write(b'G')
                proc.stdin.flush()
                with listener.accept()[0] as peer:
                    peer.settimeout(4)
                    host,client=peer.getpeername()
                    require(host=='127.0.0.1' and peer.recv(1)==b'A','Unexpected control client')
                    peer.sendall(b'XYZ')
                    if phase==2:
                        require(proc.wait(timeout=6)==0,'Exit control failed')
                        time.sleep(.030)  # deliberately close the other endpoint later
                    try:
                        require(peer.recv(1)==b'','Unexpected additional test byte')
                    except ConnectionResetError as exc:
                        if phase!=2 or exc.winerror!=10054:
                            raise
                        mem[14]=2
                    else:
                        if phase==2:
                            mem[14]=1
                    if phase==2:
                        print('Exit control peer result',('eof' if mem[14]==1 else 'reset'),flush=True)
                result,_=proc.communicate(timeout=8)
                finished=trace.clock()
                require(proc.returncode==0 and result.strip()==str(client).encode(),'Clock child failed')
                handle=HANDLE(int(proc._handle))
                born,exited,kernel,user=(c.c_uint64() for _ in range(4))
                win.check(k.GetProcessTimes(handle,ref(born),ref(exited),ref(kernel),ref(user)))
                require(k.GetProcessId(handle)==proc.pid and started<=born.value<exited.value<=finished,
                        'Clock child identity or timing')
                # Retain the exited control's identity across the worker window.
                # Still reject collisions. The retained handle is not the proof.
                if retained is not None:
                    retained.append(proc)
                trace.PROBE_PORTS.pack_into(mem,trace.PROBE_BASE+phase*trace.PROBE_PORTS.size,client,server)
                trace.PROBE.pack_into(mem,offset,proc.pid,started,finished,born.value,exited.value)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(5)
    print('Local timing control',('before','after','delayed peer')[phase],'completed',flush=True)


def verify_controls(mem,retained):
    require(len(retained)==(2 if len(mem)==trace.FOCUS_SIZE else 3), 'Missing retained control')
    ids=set()
    workers={trace.row(mem,i)[0] for i in (*range(2,8),*range(20,20+mem[9]))}
    for phase,proc in enumerate(retained):
        pid,_,_,birth,death=trace.PROBE.unpack_from(mem,trace.probe_offset(phase))
        handle=HANDLE(int(proc._handle))
        born,exited,kernel,user=(c.c_uint64() for _ in range(4))
        win.check(k.GetProcessTimes(handle,ref(born),ref(exited),ref(kernel),ref(user)))
        require(proc.returncode==0 and k.GetProcessId(handle)==pid==proc.pid and
                (born.value,exited.value)==(birth,death),'Changed control identity')
        require(pid not in ids and pid not in workers and pid!=os.getpid(),'Reused clock control identity')
        ids.add(pid)
    print('All',len(retained),'test process identities rechecked',flush=True)


def refusal(mem):
    # Both ends belong to the lab. Keep the destination bound but not listening.
    with socket.socket() as dest,socket.socket() as client:
        for sock in (dest,client):
            sock.bind(('127.0.0.1',0))
        client.settimeout(5)
        local=client.getsockname()[1]
        mark(mem,10,os.getpid(),(local<<16)|dest.getsockname()[1])
        require(client.connect_ex(dest.getsockname())==10061,'Expected local refusal')
    finish(mem,10)
    print('Bound loopback refusal 10061',flush=True)


def pending_control(local,remote):
    """Look up only the normal lab's exact synthetic IPv4 tuple."""
    pid=os.getpid()
    found=[]
    for owner,raw in win.owned_rows({pid},*win.TABLES[0]):
        require(owner==pid and len(raw)==24 and int.from_bytes(raw[20:24],'little')==pid,
                'Invalid control owner')
        if (raw[4:8]==raw[12:16]==bytes((127,0,0,1)) and
                int.from_bytes(raw[8:10],'big')==local and int.from_bytes(raw[16:18],'big')==remote):
            found.append(int.from_bytes(raw[:4],'little'))
    require(found in ([],[3]),'Unexpected control socket state')
    return int(bool(found))


def short_controls(mem,phase):
    """Two interrupted local connects and two accepted controls per phase."""
    with ExitStack() as stack:
        for j,delay in enumerate((.005,.060,None,None)):
            dest=stack.enter_context(socket.socket())
            dest.bind(('127.0.0.1',0))
            if delay is None:
                dest.listen(1)
                dest.settimeout(3)
            with socket.socket() as client:
                client.bind(('127.0.0.1',0))
                addr=dest.getsockname()
                offset=trace.SHORT_BASE+16*phase+4*j
                struct.pack_into('<HH',mem,offset,client.getsockname()[1],addr[1])
                if delay is not None:
                    focus=len(mem)==trace.FOCUS_SIZE
                    if focus:
                        pair=(client.getsockname()[1],addr[1])
                        mask=pending_control(*pair)
                        before=trace.clock()
                    client.setblocking(False)
                    require(client.connect_ex(addr)==10035,'Expected pending loopback connect')
                    if focus and j==1:
                        # Sample inside the known longer attempt, once. Neither
                        # the observer nor the sampler initiates a new request.
                        require(not any(select.select([], [client], [client], .005)),
                                'Control completed before lookup')
                        mask|=pending_control(*pair)<<1
                        delay-=.005
                    ready=select.select([], [client], [client], delay)
                    require(not any(ready),'Connect completed before cancellation')
                    if focus:
                        client.close()
                        time.sleep(.015)
                        after=trace.clock()
                        mask|=pending_control(*pair)<<2
                        offset=trace.CANCEL_BASE+(phase*2+j)*trace.CANCEL.size
                        trace.CANCEL.pack_into(mem,offset,before,after,mask)
                    continue
                client.settimeout(3)
                client.connect(addr)
                with dest.accept()[0] as peer:
                    peer.settimeout(3)
                    if j==3:
                        sender,receiver=(peer,client) if phase else (client,peer)
                        sender.sendall(b'x')
                        require(receiver.recv(1)==b'x','Short loopback control missing')
                    client.shutdown(socket.SHUT_WR)
                    require(peer.recv(1)==b'','Unexpected control data')
                    peer.shutdown(socket.SHUT_WR)
                    require(client.recv(1)==b'','Unexpected control reply')
    print('Short controls completed: 2 cancelled, accepted empty and 1 byte from',
          'server' if phase else 'client',flush=True)


class ListenerPoll:
    """Use the existing service TCP poll. Never poll an unrelated PID or open a socket."""
    def __init__(self,mem,job,service):
        require(len(mem) in (trace.INSPECT_SIZE,trace.FOCUS_SIZE) and 1<=service<=3,'Invalid listener slot')
        self.mem,self.job=mem,job
        self.base=trace.LISTEN_BASE+(service-1)*trace.LISTEN_STRIDE
        self.control=False
        self.previous={}
        self.active=set()
        self.samples=set()

    def rows(self,fault):
        job=self.job
        # A worker enters seen only after its job membership check. Handles
        # remain open until the sampling thread has joined. A PID alone is
        # not proof of ownership, so require a live handle around each poll.
        handles={}
        for pid in job.seen.copy():
            handle=job.handles.get(pid)
            if pid!=job.root and handle and win.status(handle,0) is None:
                handles[pid]=handle
        before=trace.clock()
        rows=win.owned_rows({job.root,*handles},*win.TABLES[0])
        after=trace.clock()
        self.bounds=(before,after)
        if not 0<before<=after:
            fault('listener poll clock')
        current=set()
        service_rows=[]
        active={pid for pid,handle in handles.items() if win.status(handle,0) is None}
        for pid,raw in rows:
            if ((pid!=job.root and pid not in handles) or len(raw)!=win.TABLES[0][-1]
                    or int.from_bytes(raw[20:24],'little')!=pid):
                fault('unattributed listener row')
                continue
            if pid==job.root:
                service_rows.append((pid,raw))
            elif pid not in active:
                continue
            if int.from_bytes(raw[:4],'little')!=2:  # TCP LISTEN only
                continue
            port=int.from_bytes(raw[8:10],'big')
            if not port or raw[4:8]!=bytes((127,0,0,1)):
                fault('unexpected listener binding')
                continue
            if pid==job.root:
                if port!=job.port:
                    fault('unexpected service listener')
                elif not self.control:
                    trace.LISTEN_CONTROL.pack_into(self.mem,self.base,before,after)
                    self.control=True
                continue
            key=(pid,port)
            if key in current or (key in self.samples and key not in self.active):
                fault('ambiguous helper listener')
                continue
            if key not in self.samples:
                if len(self.samples)>=trace.LISTEN_MAX:
                    fault('helper listener overflow')
                    continue
                prior,end=self.previous.get(pid,(0,0))
                if end>before:
                    fault('listener poll order')
                    continue
                at=self.base+trace.LISTEN_CONTROL.size+len(self.samples)*trace.LISTEN_SAMPLE.size
                trace.LISTEN_SAMPLE.pack_into(self.mem,at,pid,port,prior,end,before,after)
                self.samples.add(key)
            current.add(key)
        self.active=current
        self.previous={pid:(before,after) for pid in active}
        return service_rows


class StartupWindow:
    """One short sampling window per service. No new process or event sources."""
    def __init__(self):
        self.trigger=threading.Event()
        self.start=None
        self.last=None
        self.gap=0
        self.polls=0

    def arm(self):
        # Only the broker calls this, before the first chat write.
        if self.start is None:
            self.start=time.monotonic_ns()
            self.trigger.set()

    def wait(self,done):
        if self.start is None:
            self.trigger.wait(.025)
        if self.start is None or self.polls>=200:
            return done.is_set() if self.start is None else done.wait(.025)
        if time.monotonic_ns()-self.start>=500_000_000:
            return done.wait(.025)
        if self.polls:
            time.sleep(.001)
        if done.is_set():
            return True
        now=time.monotonic_ns()
        if now-self.start<500_000_000:
            self.gap=max(self.gap,now-(self.start if self.last is None else self.last))
            self.last=now
            self.polls+=1
        return False

    def report(self):
        if self.start is None:
            return 'not triggered'
        if not self.polls:
            return 'no startup polls'
        return f'{self.polls} polls over {(self.last-self.start)/1e6:.1f} ms, longest start gap {self.gap/1e6:.1f} ms'


def sample_attempts(mem,job,seen,done,lock,*,service=None,window=None):
    # The job handle pins the service identity. Ignore all unrelated rows.
    previous=set()
    polls=longest=0
    last=None
    faults=set()
    def fault(reason):
        mem[12]=1
        faults.add(reason)
    listeners=ListenerPoll(mem,job,service) if service is not None else None
    recorded=0
    while not (window.wait(done) if window else done.wait(.025)) and job.poll() is None:
        current=set()
        rows=listeners.rows(fault) if listeners else win.owned_rows({job.root},*win.TABLES[0])
        if len(mem)==trace.FOCUS_SIZE and window and window.polls!=recorded:
            # The counter stops at 200. Never overwrite the last burst lookup
            # with one of the steady-state samples that follow it.
            if window.polls!=recorded+1 or not listeners or recorded>=trace.FOCUS_POLLS:
                fault('invalid startup poll sequence')
            else:
                trace.POLL.pack_into(mem,trace.focus_offset(service,recorded),*listeners.bounds)
                recorded+=1
        for pid,raw in rows:
            if pid!=job.root or len(raw)!=win.TABLES[0][-1]:
                fault('invalid row')
                continue
            if int.from_bytes(raw[:4],'little')!=3:  # SYN_SENT
                continue
            if raw[4:8]!=raw[12:16] or raw[4:8]!=bytes((127,0,0,1)):
                fault('unexpected address')
                continue
            local=int.from_bytes(raw[8:10],'big')
            remote=int.from_bytes(raw[16:18],'big')
            if not local or not remote or local==remote:
                fault('invalid ports')
                continue
            key=pid,(local<<16)|remote
            # All service threads share eight rows. Never combine two
            # separated observations into a single continuous pending span.
            with lock:
                if key in current or (key in seen and key not in previous):
                    fault('ambiguous attempt')
                    continue
                if key not in seen:
                    if len(seen)>=8:
                        fault('overflow')
                        continue
                    seen[key]=11+len(seen)
                    if not listeners:
                        mark(mem,seen[key],*key)
                if listeners:
                    # Use the actual socket table lookup, never downstream lock time.
                    first,poll_end=listeners.bounds
                    slot=seen[key]
                    prior=trace.row(mem,slot)
                    if prior[3] and prior[3]>first:
                        fault('reversed attempt polls')
                    trace.ROW.pack_into(mem,32+slot*trace.ROW.size,*key,prior[2] or first,poll_end)
                    trace.POLL.pack_into(mem,trace.poll_offset(slot),first,poll_end)
                else:
                    finish(mem,seen[key])
                current.add(key)
        previous=current
        now=time.monotonic_ns()
        if last is not None:
            longest=max(longest,now-last)
        last=now
        polls+=1
    if len(mem)==trace.FOCUS_SIZE and recorded!=(0 if service==1 else trace.FOCUS_POLLS):
        fault('incomplete startup coverage')
    if not polls:
        fault('no polls')
    if listeners and not listeners.control:
        fault('missing service listener control')
    return polls,round(longest/1e6,1) if polls>1 else None,sorted(faults)


def start_sampling(mem,job,seen,lock,service,window):
    done=threading.Event()
    result=[]
    def collect():
        try:
            result.append(sample_attempts(mem,job,seen,done,lock,service=service,window=window))
        except Exception:
            mem[12]=1
    worker=threading.Thread(target=collect,daemon=True)
    worker.start()
    def close():
        done.set()
        worker.join(3)
        require(not worker.is_alive(),'Socket sampler did not stop')
        if not result:
            mem[12]=1
            print('Service',service,'socket sampler failed',flush=True)
        else:
            polls,gap,faults=result[0]
            print('Service',service,'first chat startup',window.report(),flush=True)
            if window.start is not None and not window.polls:
                mem[12]=1
            print('Service',service,'socket polls',polls,'max between polls (ms)',gap,
                  'issues',faults,flush=True)
    return close


def run(mem,dev,*,sensor=False,patient=False,inspect=False):
    trace.layout()
    require(not inspect or len(mem) in (trace.INSPECT_SIZE,trace.FOCUS_SIZE),'Missing inspection page')
    require(win.current()==dev and not c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin(),
            'Use normal non-admin PowerShell for --lab')
    require(os_launch.app.desktop_fingerprint(os_launch.app.HERE)==os_launch.BUILD,'Build changed')
    require('qwen3.5:9b' in local_engine.installed(),'Local Qwen model required')
    require(not any(mem[:]),'Existing lab is active')
    mem[:8]=b'MERIT-E1'
    mem[11]=int(patient)
    mem[8]=1
    if not dev and (not patient or inspect):
        input('Lab waiting. Start the separate observer. Press Enter HERE only after Observer ready. ')
    mem[8]=2
    burst(mem,0)
    if inspect:
        refusal(mem)
    mark(mem,8,os.getpid(),0)
    struct.pack_into('<4H',mem,16,*win_counts.control())
    if inspect:
        short_controls(mem,0)
    finish(mem,8)
    retained=[]
    lifetime_dev=dev and len(mem) in (trace.INSPECT_SIZE,trace.FOCUS_SIZE)
    if inspect or lifetime_dev:
        clock_control(mem,0,retained)
    mark(mem,1,os.getpid(),0)
    workers=[]
    services=[]
    peers=[]
    parsers=[]
    original=win.watch
    start_process=win.start
    connect=http.client.HTTPConnection.connect
    send=http.client.HTTPConnection.send
    lengths=[]
    meter=win_counts.Meter(patient=patient)
    seen={}
    startup={}
    sample_lock=threading.Lock()
    roster_lock=threading.Lock()

    def register(pid,port,start,root,handle):
        # Each job has its own completion reader but shares the worker page.
        with roster_lock:
            i=20+len(workers)
            require(i<trace.ENGINE_END and pid not in workers,'Process limit or reused ID')
            workers.append(pid)
            trace.ROW.pack_into(mem,32+i*trace.ROW.size,pid,port+trace.ROOT_FLAG*root,start,0)
            opened=time.monotonic_ns()
        return worker_exit(mem,i,handle,opened)

    def linked(conn):
        require(conn.host=='127.0.0.1' and conn.port in services,'Unexpected HTTP target')
        connect(conn)
        pair=(conn.sock.getsockname()[1],conn.port)
        require(pair not in peers and len(peers)<trace.ENGINE_CAPACITY,'Duplicate or excessive HTTP connections')
        conn.lab_connection=len(peers)
        meter.start(conn.sock,conn.lab_connection)
        if getattr(conn,'lab_chat',False):
            meter.chats.add(conn.lab_connection)
            if inspect:
                startup[conn.port].arm()
        peers.append(pair)
        lengths.append(0)
        mem[10]=len(peers)

    def measured(conn,data):
        # HTTPConnection opens its own socket on the first send. Count only
        # successful writes, including headers. Never store the request bytes.
        require(isinstance(data,(bytes,bytearray)),'Unexpected HTTP body type')
        send(conn,data)
        i=conn.lab_connection
        lengths[i]+=len(data)

    @contextmanager
    def tracked(pid,*,dev_observe=None,**opts):
        i=2+len(parsers)
        require(i<8,'Extra parser')
        parsers.append(pid)
        # on_start runs while the parser is suspended. Keep its original
        # identity through teardown, independent of the socket sampler.
        if inspect or lifetime_dev:
            handle=HANDLE(k.OpenProcess(0x101000,False,pid))
            if handle:
                pins.callback(k.CloseHandle,handle)
            opened=time.monotonic_ns()
        mark(mem,i,pid,0)
        try:
            with (dev_observe(pid) if dev_observe else original(pid,**opts)) as result:
                yield result
        finally:
            if inspect or lifetime_dev:
                record_life(mem,i,handle,opened)
            finish(mem,i)

    with ExitStack() as pins,meter.watch(),ExitStack() as jobs:
        if lifetime_dev:
            # The development parser inherits our sandbox. Preserve its normal
            # on_start callback and add handle timing only, never claim ETW.
            def timed(args,cwd,env,identity,on_start,*,inherit_restricted):
                require(inherit_restricted and identity is None and Path(args[-1]).name=='protected_pipe.py',
                        'Expected the restricted reply parser')
                return start_process(args,cwd,env,identity,
                                     lambda pid:tracked(pid,dev_observe=on_start),
                                     inherit_restricted=True)
            pins.enter_context(patch.object(win,'start',timed))
        class Private:
            DEVNULL=subprocess.DEVNULL
            CREATE_NO_WINDOW=subprocess.CREATE_NO_WINDOW
            TimeoutExpired=subprocess.TimeoutExpired

            @staticmethod
            def Popen(cmd,**opts):
                job=Engine(cmd,register=register,**opts)
                jobs.callback(job.close)
                require(job.port not in services,'Reused service port')
                if inspect:
                    window=startup[job.port]=StartupWindow()
                    jobs.callback(start_sampling(mem,job,seen,sample_lock,len(services)+1,window))
                services.append(job.port)
                return job

        with patch.object(local_engine,'subprocess',Private),patch.object(win,'watch',tracked), \
             patch.object(http.client.HTTPConnection,'connect',linked),patch.object(http.client.HTTPConnection,'send',measured):
            local_assignment.trial(development=dev,direct=True,sensor=sensor)
    require(len(workers)>len(services)>0 and peers and all(lengths) and len(parsers)==(0 if dev and not lifetime_dev else 6),
            'Missing model processes, parser or HTTP connection')
    print('Windows per-socket bidirectional byte checks',meter.verify(lengths),flush=True)
    pattern=[sum(peers[i][1]==port for i in meter.chats) for port in services]
    print('Task requests by service',pattern,flush=True)
    require(pattern==[0,3,1] and set(meter.ready.values())==set(services),'Unexpected task or startup inventory')
    for i,pair in enumerate(peers):
        disposition=trace.EXPIRED if i in meter.expired else trace.READY if i in meter.ready else trace.NORMAL
        if i in meter.chats:
            disposition=trace.CHAT
        trace.ENGINE_PEER.pack_into(mem,trace.ENGINE_BASE+i*trace.ENGINE_PEER.size,*pair,
                                    lengths[i],meter.closed[i][2],disposition)
    mem[9]=len(workers)
    if inspect:
        print('Service loopback attempts sampled',len(seen),'sampler faults',mem[12])
    finish(mem,1)
    if inspect or lifetime_dev:
        clock_control(mem,1,retained)
        if len(mem)!=trace.FOCUS_SIZE:
            clock_control(mem,2,retained)
    faults={}
    if len(mem) in (trace.INSPECT_SIZE,trace.FOCUS_SIZE):
        checked,faults=trace.worker_audit(mem,len(workers),lifetimes=True)
        print('Local OS lifetime checks',dict(checked),'issues',dict(faults),flush=True)
        if dev:
            require(not faults,'Incomplete local OS lifetimes')
    mark(mem,9,os.getpid(),0)
    struct.pack_into('<4H',mem,24,*win_counts.control())
    if inspect:
        short_controls(mem,1)
    finish(mem,9)
    burst(mem,19)
    # Publish completed controls even on attribution faults so the independent
    # observer can report its own diagnostics. Completion alone is not a pass.
    if inspect or lifetime_dev:
        try:
            verify_controls(mem,retained)
            mem[13]=1
        finally:
            mem[8]=3
    else:
        mem[8]=3
    print('Qwen jobs',len(services),'processes',len(workers),'HTTP connections',len(peers),
          'parser windows',len(parsers))
    if inspect:
        require(not faults and not mem[12],'Incomplete worker or socket evidence. Check separate observer verdict.')
    print('Development pass only. No trace.' if dev else 'Lab passed. Check separate observer verdict.')


def compare(block,dev):
    with memoryview(block) as pages, pages[:trace.SIZE] as first, pages[trace.SIZE:] as second:
        require(len(second)==trace.SIZE and not any(pages),'Existing or invalid comparison block')
        try:
            print('A / existing one-second readiness',flush=True)
            run(first,dev)
            print('B / eight-second initial readiness',flush=True)
            run(second,dev,patient=True)
        except BaseException:
            if first[8] in (1,2,3):
                first[8]=4
            raise


if __name__=='__main__':
    require(sys.argv[1:] in (['--dev'],['--lab'],['--sensor-dev'],['--compare'],['--compare-dev'],['--inspect'],['--startup'],['--lifetime-dev']),
            'Use --dev, --sensor-dev, --lab, --compare, --compare-dev, --lifetime-dev, --startup or --inspect')
    dev=sys.argv[1] not in ('--lab','--compare','--inspect','--startup')
    if sys.argv[1]=='--compare':
        with mmap.mmap(-1,2*trace.SIZE,tagname=trace.COMPARE_NAME) as block:
            compare(block,False)
    elif sys.argv[1]=='--compare-dev':
        compare(bytearray(2*trace.SIZE),True)
    elif sys.argv[1]=='--lifetime-dev':
        run(bytearray(trace.INSPECT_SIZE),True,patient=True,sensor=True)
    elif dev:
        run(bytearray(trace.SIZE),True,sensor=sys.argv[1]=='--sensor-dev')
    else:
        focus=sys.argv[1]=='--startup'
        inspect=focus or sys.argv[1]=='--inspect'
        with mmap.mmap(-1,trace.FOCUS_SIZE if focus else trace.INSPECT_SIZE if inspect else trace.SIZE,
                       tagname=trace.FOCUS_NAME if focus else trace.INSPECT_NAME if inspect else trace.ENGINE_NAME) as mem:
            try:
                run(mem,False,patient=inspect,inspect=inspect)
            except BaseException:
                if mem[8]==2 and trace.row(mem,0)[0]==os.getpid():
                    mem[8]=4
                raise
