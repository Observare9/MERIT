"""Normal desktop side of the temporary in-memory E1 experiment."""
from contextlib import contextmanager
import ctypes as c
import mmap
import os
from pathlib import Path
import socket
import struct
import sys
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE.parent)]
import win_trace as trace
from win_trace import require
import native_windows as win
import protected_text
import os_launch
import win_service


def mark(mem, i, pid, port):
    trace.ROW.pack_into(mem,32+i*trace.ROW.size,pid,port,trace.clock(),0)


def finish(mem,i):
    import struct
    struct.pack_into('<Q',mem,32+i*trace.ROW.size+16,trace.clock())


def burst(mem, i):
    mark(mem,i,os.getpid(),0)
    for family,host in [(socket.AF_INET,'127.0.0.1'),(socket.AF_INET6,'::1')]:
        for _ in range(3):
            with socket.socket(family) as server, socket.socket(family) as client:
                server.bind((host,0))
                server.listen(1)
                client.settimeout(2)
                client.connect(server.getsockname())
                with server.accept()[0] as peer:
                    peer.settimeout(2)
                    client.sendall(b'x')
                    require(peer.recv(1)==b'x','Short TCP control failed')
            with socket.socket(family,socket.SOCK_DGRAM) as rx, socket.socket(family,socket.SOCK_DGRAM) as tx:
                rx.bind((host,0))
                rx.settimeout(2)
                tx.sendto(b'x',rx.getsockname())
                require(rx.recv(1)==b'x','UDP control failed')
    finish(mem,i)


def lab(mem):
    trace.layout()
    require(not win.current() and not c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin(),
            'Use normal non-admin PowerShell only')
    require(os_launch.app.desktop_fingerprint(os_launch.app.HERE)==os_launch.BUILD,'Build changed')
    require(not any(mem[:]),'An existing lab is active')
    mem[:8]=b'MERIT-E1'
    mem[8]=1
    input('Lab waiting. Start the separate observer. Press Enter HERE only after Observer ready. ')
    mem[8]=2
    burst(mem,0)
    mark(mem,20,os.getpid(),0)
    index=0
    original=win.watch

    @contextmanager
    def tracked(pid,**opts):
        import struct
        nonlocal index
        index+=1
        i=index
        ports=opts['ports']
        require(i<=16 and bool(i%2)==('tcp4' not in ports),'Unexpected PID order')
        mark(mem,i,pid,ports.get('tcp4',0))
        if not i%2:
            struct.pack_into('<I',mem,32+(i-1)*trace.ROW.size+4,ports['tcp4'])
            print(trace.LABELS[i],flush=True)
        try:
            with original(pid,**opts) as value:
                yield value
        finally:
            finish(mem,i)

    with patch.object(win,'watch',tracked):
        result=protected_text.delegation_trial()['delegation']
    require(index==16 and result['cases']==8 and len(result['observations'])==6,'Missing cases')
    for i,kind in enumerate(('local','gemini'),17):
        @contextmanager
        def watched(pid,**opts):
            mark(mem,i,pid,0)
            try:
                with original(pid,**opts) as value:
                    yield value
            finally:
                finish(mem,i)
        with patch.object(win,'watch',watched):
            protected_text.synthetic(kind,protected_text.PIPE_MODELS[kind][0])
    def model(pid,port):
        if not port:
            mark(mem,21,pid,0)
        else:
            require(trace.row(mem,21)[0]==pid,'Service process changed')
            for slot in (20,21):
                struct.pack_into('<I',mem,32+slot*trace.ROW.size+4,port)
    def observe_case(number):
        target=22+number
        @contextmanager
        def observe_parser(pid,**opts):
            require(not trace.row(mem,target)[0],'Duplicate parser')
            mark(mem,target,pid,0)
            try:
                with original(pid,**opts) as value:
                    yield value
            finally:
                finish(mem,target)
        return observe_parser
    receipts=win_service.trial(model,observe_case)
    finish(mem,21)
    require(len(receipts)==trace.EXPECTED,'Missing service receipts')
    for i,receipt in enumerate(receipts):
        trace.FLOW.pack_into(mem,trace.FLOW_BASE+trace.FLOW.size*i,*receipt)
    finish(mem,20)
    burst(mem,19)
    mem[8]=3
    print('8 handoffs, 2 parser checks and 12 broker cases passed. Compare observer results separately.')


if __name__=='__main__':
    if sys.argv[1:]!=['--lab']:
        raise SystemExit('Expected --lab')
    with mmap.mmap(-1,trace.SIZE,tagname=trace.NAME) as mem:
        try:
            lab(mem)
        except BaseException:
            if mem[:8]==b'MERIT-E1' and mem[8]==2:
                mem[8]=4
            raise
