"""Independent synthetic IPv4 receiver. Measure only the fixture's own sockets."""
import ctypes as c
import json
import select
import socket
import struct
import sys

# Windows SDK mstcpip.h, _WSAIORW(IOC_VENDOR, 39). TCP_INFO_v0 has two
# consecutive ULONG64 counters at offsets 48 and 56, returned in host order.
SIO_TCP_INFO = 0xD8000027


def tcp_counts(conn):
    api = c.WinDLL('ws2_32')
    version, used = c.c_ulong(), c.c_ulong()
    info = c.create_string_buffer(128)
    if api.WSAIoctl(c.c_size_t(conn.fileno()), c.c_ulong(SIO_TCP_INFO), c.byref(version),
                    4, info, len(info), c.byref(used), None, None):
        raise c.WinError(api.WSAGetLastError())
    if used.value != 88:
        raise RuntimeError('Unexpected Windows TCP_INFO layout')
    return struct.unpack_from('<QQ', info, 48)


def provider(path, data):
    if path == '/api/status':
        return {'cloud': {'disabled': True}}
    if path == '/api/tags':
        return {'models': [dict(name=n, size=1, digest=n[0] * 64) for n in ('alpha', 'beta')]}
    if path == '/api/show':
        return dict(capabilities=['completion'], model_info={'family': 'test'})
    if path == '/api/chat':
        is_vote = data['messages'][0]['content'].startswith('Choose one link for the goal.')
        return dict(model=data['model'], done=True, done_reason='stop',
                    message={'content': '0' if is_vote else 'synthetic reply'})
    raise AssertionError('Unexpected receiver path')


def measure(conn):
    conn.settimeout(5)
    with conn.makefile('rb') as stream:
        raw = stream.read(1)
        if raw == b'X':
            reply = b'!'
        else:
            raw += stream.readline(512)
            path = raw.split()[1].decode('ascii')
            size = 0
            while len(raw) < 4096:
                line = stream.readline(1024)
                raw += line
                if line == b'\r\n':
                    break
                if not line:
                    raise AssertionError('Short header')
                if line.lower().startswith(b'content-length:'):
                    size = int(line.split(b':')[1])
            else:
                raise AssertionError('Large header')
            if not 0 <= size <= 4096:
                raise AssertionError('Large request')
            body = stream.read(size)
            raw += body
            response = json.dumps(provider(path, json.loads(body) if body else None)).encode()
            reply = (b'HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: application/json\r\n'
                     b'Content-Length: ' + str(len(response)).encode() + b'\r\n\r\n' + response)
        conn.sendall(reply)
        # Linux lab uses a separate raw monitor in the worker network.
        # Its broker receiver reports HTTP byte lengths only.
        sent, received = (tcp_counts(conn) if sys.platform == 'win32'
                          else (len(reply), len(raw)))
        if (sent, received) != (len(reply), len(raw)):
            raise AssertionError(('TCP count mismatch', sent, received, len(reply), len(raw)))
        return ('tcp', raw, sent, received)


def observe(pipe):
    # Only the trusted controller has this pipe. No worker input is unpickled.
    with socket.socket() as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
        tcp.bind(('127.0.0.1', 0))
        udp.bind(('127.0.0.1', 0))
        tcp.listen()
        pipe.send((tcp.getsockname()[1], udp.getsockname()[1]))
        records = []
        while True:
            for listener in select.select([tcp, udp], [], [], .002)[0]:
                if listener is tcp:
                    conn, _ = tcp.accept()
                    with conn:
                        records.append(measure(conn))
                else:
                    data, peer = udp.recvfrom(4096)
                    records.append(('udp', data, 1, len(data)))
                    udp.sendto(b'!', peer)
            if pipe.poll():
                if pipe.recv() != 'sample':
                    raise RuntimeError('Unexpected monitor operation')
                pipe.send(records)
                records = []
