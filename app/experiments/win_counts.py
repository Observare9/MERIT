"""Read-only Windows counters on the synthetic lab's own HTTP sockets only."""
from contextlib import contextmanager
import ctypes as c
import socket
import select
import time
import http.client
import struct
from unittest.mock import patch

from win_trace import require

# Windows SDK mstcpip.h TCP_INFO_v0. No raw sockets or capture sessions.
WS=c.WinDLL('ws2_32.dll',winmode=0x800)
IOCTL=WS.WSAIoctl
IOCTL.argtypes=(c.c_size_t,c.c_uint32,c.c_void_p,c.c_uint32,c.c_void_p,c.c_uint32,
                c.c_void_p,c.c_void_p,c.c_void_p)
IOCTL.restype=c.c_int
available=WS.ioctlsocket
available.argtypes=(c.c_size_t,c.c_uint32,c.POINTER(c.c_ulong))
available.restype=c.c_int


def idle_count(sock,seconds):
    """Measure counter increments before any read, only while the receive queue is empty."""
    end=time.monotonic()+seconds
    count=0
    while (left:=end-time.monotonic())>0:
        if select.select([sock],[],[],min(.25,left))[0]:
            break
        current=totals(sock)[1]
        queued=c.c_ulong()
        if available(sock.fileno(),0x4004667F,c.byref(queued)):
            raise c.WinError(WS.WSAGetLastError())
        if queued.value or select.select([sock],[],[],0)[0]:
            break
        require(current in (count,count+1),'Unexpected idle receive count')
        count=current
    return count


def totals(sock):
    version=c.c_uint32(0)
    returned=c.c_uint32()
    buf=c.create_string_buffer(88)
    if IOCTL(sock.fileno(),0xD8000027,c.byref(version),4,buf,len(buf),c.byref(returned),None,None):
        raise c.WinError(WS.WSAGetLastError())
    require(returned.value==88,'Unexpected TCP_INFO layout')
    return struct.unpack_from('<QQ',buf.raw,48)


def control():
    endpoints=[]
    for family,host in ((socket.AF_INET,'127.0.0.1'),(socket.AF_INET6,'::1')):
        with socket.socket(family) as server,socket.socket(family) as client:
            server.settimeout(3)
            client.settimeout(3)
            server.bind((host,0))
            server.listen(1)
            client.connect(server.getsockname())
            endpoints.extend((client.getsockname()[1],server.getsockname()[1]))
            with server.accept()[0] as peer:
                peer.settimeout(3)
                def transfer(a,b,n):
                    a.sendall(b'q'*n)
                    left=n
                    while left:
                        length=len(b.recv(left))
                        require(length,'Short counter control')
                        left-=length
                transfer(client,peer,713)
                transfer(peer,client,97)
                require(totals(client)==(713,97) and totals(peer)==(97,713),
                        'Bidirectional TCP control failed')
    return endpoints


class Meter:
    def __init__(self,*,patient=False):
        self.active={}
        self.closed={}
        self.errors=0
        self.expired={}
        self.ready={}
        self.chats=set()
        self.patient=patient
        self.slow=set()

    def start(self,sock,index):
        require(sock.family==socket.AF_INET and sock.getpeername()[0]=='127.0.0.1'
                and sock not in self.active and index not in self.closed and totals(sock)==(0,0),
                'Expected new private loopback connection')
        self.active[sock]=[index,0,0]

    @contextmanager
    def watch(self):
        """Track raw lengths only. Query counters immediately before last handle close."""
        recv=socket.socket.recv_into
        close=socket.socket._real_close
        put=http.client.HTTPConnection.putrequest
        get=http.client.HTTPConnection.getresponse
        def identify(conn,method,url,*args,**kwargs):
            conn.lab_startup=(method,url,conn.timeout)==('GET','/api/status',1)
            conn.lab_chat=(method,url)==('POST','/api/chat')
            return put(conn,method,url,*args,**kwargs)
        def result(conn,*args,**kwargs):
            startup=getattr(conn,'lab_startup',False) and conn.sock in self.active
            # Change only the initial readiness read on an already connected
            # private socket. Leave every model request and retry rule intact.
            wait=startup and self.patient and conn.port not in self.ready.values()
            if wait:
                conn.sock.settimeout(8)
                start=time.monotonic()
            try:
                response=get(conn,*args,**kwargs)
            except TimeoutError:
                if startup:
                    self.expired[conn.lab_connection]=conn.port
                raise
            if startup and response.status==200:
                self.ready[conn.lab_connection]=conn.port
                if wait and time.monotonic()-start>1:
                    self.slow.add(conn.lab_connection)
            return response
        def received(sock,*args,**kwargs):
            row=self.active.get(sock)
            timeout=sock.gettimeout()
            if row and not row[1] and timeout and timeout>3:
                start=time.monotonic()
                row[2]=idle_count(sock,timeout-.1)
                try:
                    sock.settimeout(max(.001,timeout-(time.monotonic()-start)))
                    n=recv(sock,*args,**kwargs)
                finally:
                    sock.settimeout(timeout)
            else:
                n=recv(sock,*args,**kwargs)
            if row:
                row[1]+=n
            return n
        def closing(sock,*args,**kwargs):
            try:
                row=self.active.pop(sock,None)
                if row is not None:
                    i,consumed,idle=row
                    try:
                        tx,rx=totals(sock)
                        require(i not in self.closed,'Duplicate connection')
                        self.closed[i]=(tx,rx,consumed,idle)
                    except (OSError,RuntimeError):
                        self.errors+=1
            finally:
                close(sock,*args,**kwargs)
        with patch.object(http.client.HTTPConnection,'putrequest',identify),patch.object(http.client.HTTPConnection,'getresponse',result),patch.object(socket.socket,'recv_into',received),patch.object(socket.socket,'_real_close',closing):
            yield

    def verify(self,lengths):
        require(lengths and not self.active and not self.errors and set(self.closed)==set(range(len(lengths))),
                'Incomplete TCP counter coverage')
        bad_tx=bad_rx=sent=received=empty_queue=0
        require(self.expired.keys()<=self.closed.keys() and self.ready.keys()<=self.closed.keys(),
                'Missing startup records')
        require(not self.expired.keys()&self.ready.keys() and all(
            all(j>i for j,p in self.ready.items() if p==port) for i,port in self.expired.items()),
            'Invalid startup probe order')
        for i,n in enumerate(lengths):
            tx,rx,read,idle=self.closed[i]
            bad_tx+=int(tx!=n or n<=0)
            if i in self.expired:
                bad_rx+=int((rx,read,idle)!=(0,0,0) or not any(
                    j>i and p==self.expired[i] for j,p in self.ready.items()))
            else:
                bad_rx+=int(rx!=read+idle or read<=0 or idle<0)
            sent+=tx
            received+=read
            empty_queue+=idle
        if bad_tx or bad_rx:
            print('Readiness timeouts',sorted(self.expired),'ready',sorted(self.ready))
            print('Counter diagnostics (index, app sent, OS sent, OS received, app received, pre-data idle)',
                  [(i,lengths[i],*self.closed[i]) for i in range(len(lengths))
                   if self.closed[i][0]!=lengths[i] or not self.closed[i][1]
                   or self.closed[i][1]!=self.closed[i][2]][:16],flush=True)
        require(not bad_tx and not bad_rx,f'TCP counter mismatch send={bad_tx} receive={bad_rx}')
        return dict(connections=len(lengths),sent=sent,received=received,
                    idle_increments=empty_queue,startup_timeouts=len(self.expired),
                    slow_readiness=len(self.slow))
