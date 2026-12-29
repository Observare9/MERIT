"""Fixed entry points for MERIT's disposable Linux lab. No mounts or external targets."""
import base64
import ctypes as c
import json
import os
from pathlib import Path
import platform
import runpy
import socket
import stat
import struct
import subprocess
import sys
import time


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def emit(**fields):
    print(json.dumps(fields), flush=True)


def status():
    return dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines()
                if ':' in line)


def identity():
    spaces = {name: os.readlink('/proc/self/ns/' + name) for name in ('pid', 'ipc', 'net', 'mnt')}
    require([n for _, n in socket.if_nameindex()] == ['lo'], 'Unexpected interface')
    require(os.statvfs('/').f_flag & os.ST_RDONLY, 'Writable root')
    return spaces


def restrict():
    """Only add denials to Docker's existing filter. Linux x86-64 ABI only."""
    require(platform.machine() == 'x86_64' and c.sizeof(c.c_void_p) == 8, 'Expected Linux amd64')
    before = status()
    require(before['Seccomp'].strip() == '2' and before['NoNewPrivs'].strip() == '1',
            'Missing default confinement')
    require(os.getuid() == 65534 and int(before['CapEff'], 16) == int(before['CapBnd'], 16) == 0,
            'Unexpected worker privilege')
    require(len(os.listdir('/proc/self/task')) == 1, 'Filter must precede worker threads')
    for fd in os.listdir('/proc/self/fd'):
        try:
            mode = os.fstat(int(fd)).st_mode
        except OSError:
            continue
        require(not stat.S_ISSOCK(mode) and int(fd) <= 2, 'Unexpected inherited descriptor')

    class Filter(c.Structure):
        _fields_ = [('code', c.c_ushort), ('yes', c.c_ubyte), ('no', c.c_ubyte), ('k', c.c_uint)]

    class Program(c.Structure):
        _fields_ = [('length', c.c_ushort), ('filters', c.POINTER(Filter))]

    # seccomp_data.arch and nr. Fail closed on a different ABI or x32.
    load, equal, ge, ret = 0x20, 0x15, 0x35, 0x06
    deny, allow = 0x00050001, 0x7fff0000  # SECCOMP_RET_ERRNO | EPERM
    rules = [(load, 0, 0, 4), (equal, 1, 0, 0xc000003e), (ret, 0, 0, deny),
             (load, 0, 0, 0), (ge, 0, 1, 0x40000000), (ret, 0, 0, deny)]
    # socket through getsockopt, exec, socket message batching, namespace
    # changes, pidfd_getfd and io_uring. Preserve ordinary Reader threads.
    for number in (*range(41, 56), 59, 272, 299, 307, 308, 322, 425, 426, 427, 438):
        rules += [(equal, 0, 1, number), (ret, 0, 0, deny)]
    rules.append((ret, 0, 0, allow))
    array = (Filter * len(rules))(*(Filter(*x) for x in rules))
    program = Program(len(rules), array)
    libc = c.CDLL(None, use_errno=True)
    if libc.prctl(22, 2, c.byref(program), 0, 0) != 0:
        raise OSError(c.get_errno(), 'Cannot install worker filter')
    count = int(status()['Seccomp_filters'])
    require(count == int(before['Seccomp_filters']) + 1, 'Filter installation not confirmed')
    try:
        subprocess.run([sys.executable, '-I', '-S', '-B', '-c', 'pass'], check=True, timeout=4)
    except PermissionError as exc:
        require(exc.errno == 1, 'Unexpected helper error')
    else:
        raise RuntimeError('Helper execution permitted')
    return count


def load_files(root, entries):
    for name, encoded in entries.items():
        path = root / name
        require(not Path(name).is_absolute() and '..' not in Path(name).parts, 'Unsafe archive')
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open('xb') as output:
            output.write(base64.b64decode(encoded, validate=True))


def worker():
    spaces = identity()
    count = restrict()
    os.environ.clear()
    os.environ.update(TMP='/tmp', TEMP='/tmp')
    emit(spaces=spaces, filters=count, helper='EPERM')
    load_files(Path.cwd(), json.loads(input()))
    runpy.run_path('experiments/native_worker.py', run_name='__main__')


def marker(label):
    """Positive controls use only this disposable namespace's loopback."""
    with socket.socket() as listener, socket.socket(type=socket.SOCK_DGRAM) as udp:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        udp.bind(('127.0.0.1', 0))
        tag = label.encode('ascii')
        with socket.create_connection(listener.getsockname(), 2) as client, listener.accept()[0] as rx:
            client.sendall(b'TCP-' + tag)
            rx.settimeout(2)
            require(rx.recv(100) == b'TCP-' + tag, 'TCP control failed')
        udp.sendto(b'UDP-' + tag, udp.getsockname())
        udp.settimeout(2)
        require(udp.recv(100) == b'UDP-' + tag, 'UDP control failed')
    emit(spaces=identity(), sent=label)


def monitor():
    """Listen on every interface of this dedicated, loopback-only network stack."""
    spaces = identity()
    require(int(status()['CapEff'], 16) == 1 << 13, 'Expected only NET_RAW')
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)) as capture:
        capture.setblocking(False)
        emit(spaces=spaces, ready=True)
        for line in sys.stdin:
            if line.strip() == 'end':
                return
            time.sleep(.10)
            count = octets = 0
            tags = set()
            while True:
                try:
                    packet, addr = capture.recvfrom(131072)
                except BlockingIOError:
                    break
                require(addr[0] == 'lo', 'Unexpected packet interface')
                count += 1
                octets += len(packet)
                require(count <= 10000, 'Excess fixture traffic')
                for tag in (b'TCP-before', b'UDP-before', b'TCP-after', b'UDP-after',
                            b'TCP-sibling', b'UDP-sibling'):
                    if tag in packet:
                        tags.add(tag.decode())
            seen, drops = struct.unpack('=II', capture.getsockopt(263, 6, 8))
            require(drops == 0 and seen == count, 'Incomplete packet capture')
            require(identity() == spaces, 'Changed network boundary')
            emit(packets=count, octets=octets, tags=sorted(tags), drops=drops)


if __name__ == '__main__':
    if sys.argv[1] == 'watch':
        monitor()
    elif sys.argv[1] == 'worker':
        worker()
    elif sys.argv[1] in ('before', 'after', 'sibling'):
        marker(sys.argv[1])
    else:
        raise RuntimeError('Unknown lab role')
