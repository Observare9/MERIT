"""Desktop Windows containment. Separate disposable process jobs, no machine policy changes."""
import ctypes as c
from ctypes.wintypes import DWORD, HANDLE
from contextlib import contextmanager, ExitStack, nullcontext
import hashlib
from pathlib import Path
import re
import shutil
import sys
import tempfile
import zipfile
import codex_agent
import consult

def require(ok, label):
    if not ok:
        raise RuntimeError(label)


kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.CreateJobObjectW.restype = HANDLE


class Limits(c.Structure):
    _fields_ = [('process_time', c.c_int64), ('job_time', c.c_int64), ('flags', DWORD),
                ('minimum', c.c_size_t), ('maximum', c.c_size_t), ('active', DWORD),
                ('affinity', c.c_size_t), ('priority', DWORD), ('scheduling', DWORD)]


class ExtendedLimits(c.Structure):
    _fields_ = [('basic',Limits), ('io',c.c_uint64*6), ('memory',c.c_size_t*4)]


def check(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


@contextmanager
def single_process(process):
    job = HANDLE(kernel.CreateJobObjectW(None, None))
    check(job)
    try:
        limits = ExtendedLimits(basic=Limits(flags=0x2008, active=1))
        check(kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)))
        handle = HANDLE(int(process._handle))
        check(kernel.AssignProcessToJobObject(job, handle))
        inside = DWORD()
        check(kernel.IsProcessInJob(handle, job, c.byref(inside)))
        measured = ExtendedLimits()
        check(kernel.QueryInformationJobObject(job, 9, c.byref(measured), c.sizeof(measured), None))
        actual = measured.basic
        if not inside.value or actual.flags & 0x2008 != 0x2008 or actual.active != 1:
            raise RuntimeError("Could not verify process limit")
        yield
    finally:
        kernel.CloseHandle(job)

from ctypes.wintypes import DWORD, HANDLE, WORD, BOOL
import msvcrt
import os
import stat
import subprocess
import time
from types import SimpleNamespace
import uuid

k = kernel

a = c.WinDLL('advapi32', use_last_error=True)
u = c.WinDLL('userenv', use_last_error=True)
P = c.c_void_p
ref = c.byref
size = c.c_size_t
k.GetCurrentProcess.restype = HANDLE
k.LocalFree.restype = P
a.FreeSid.restype = P
k.ResumeThread.restype = DWORD


class Startup(c.Structure):
    _fields_ = ([('cb', DWORD), ('reserved', P), ('desktop', P), ('title', P)]
                + [(x, DWORD) for x in 'x y cx cy cols rows fill flags'.split()]
                + [('show', WORD), ('extra', WORD), ('reserved2', P),
                   ('stdin', HANDLE), ('stdout', HANDLE), ('stderr', HANDLE)])


class Extended(c.Structure):
    _fields_ = [('base', Startup), ('list', P)]


class Process(c.Structure):
    _fields_ = [('process', HANDLE), ('thread', HANDLE), ('pid', DWORD), ('tid', DWORD)]


class Caps(c.Structure):
    _fields_ = [('sid', P), ('caps', P), ('count', DWORD), ('reserved', DWORD)]


def sid_text(sid):
    value = P()
    check(a.ConvertSidToStringSidW(sid, ref(value)))
    try:
        return c.wstring_at(value)
    finally:
        k.LocalFree(value)


def token(process):
    handle = HANDLE()
    check(a.OpenProcessToken(process, 8, ref(handle)))
    try:
        def info(key):
            length = DWORD()
            a.GetTokenInformation(handle, key, None, 0, ref(length))
            if not length.value or length.value > 65536:
                raise RuntimeError('Cannot determine token info')
            buf = c.create_string_buffer(length.value)
            check(a.GetTokenInformation(handle, key, buf, length, ref(length)))
            return buf

        inside = bool(DWORD.from_buffer(info(29)).value)
        if not inside:
            return False, '', 0
        app = info(31)
        return True, sid_text(P.from_buffer(app)), DWORD.from_buffer(info(30)).value
    finally:
        k.CloseHandle(handle)


def current():
    return token(HANDLE(k.GetCurrentProcess()))[0]


@contextmanager
def profile():
    if current():
        raise RuntimeError('Nested AppContainer unavailable. Use the standard desktop session.')
    name = 'Merit.E1.' + uuid.uuid4().hex
    sid = P()
    result = u.CreateAppContainerProfile(name, name, 'Temporary MERIT lab', None, 0, ref(sid))
    if result != 0:
        raise RuntimeError(f'Cannot create lab profile: {result & 0xffffffff:#x}')
    try:
        yield sid, sid_text(sid)
    finally:
        a.FreeSid(sid)
        for _ in range(4):
            status = u.DeleteAppContainerProfile(name)
            if not status:
                break
            time.sleep(.25)
        else:
            raise RuntimeError('Could not remove temporary AppContainer ' + name)


@contextmanager
def attributes(handles, sid):
    length = size()
    count = 1 + int(sid is not None)
    k.InitializeProcThreadAttributeList(None, count, 0, ref(length))
    data = c.create_string_buffer(length.value)
    check(k.InitializeProcThreadAttributeList(data, count, 0, ref(length)))
    try:
        def add(key, obj):
            check(k.UpdateProcThreadAttribute(data, 0, size(key), ref(obj), size(c.sizeof(obj)), None, None))

        keep = (HANDLE * len(handles))(*handles)
        add(0x20002, keep)  # HANDLE_LIST
        if sid is not None:
            caps = Caps(sid, None, 0, 0)
            add(0x20009, caps)  # SECURITY_CAPABILITIES
        yield c.addressof(data)
    finally:
        k.DeleteProcThreadAttributeList(data)


def pipe(stack):
    first, second = os.pipe()
    return (stack.enter_context(os.fdopen(first, 'rb', buffering=0)),
            stack.enter_context(os.fdopen(second, 'wb', buffering=0)))


def status(process, ms):
    wait = k.WaitForSingleObject(process, ms)
    if wait == 258:
        return None
    if wait:
        raise c.WinError(c.get_last_error())
    result = DWORD()
    check(k.GetExitCodeProcess(process, ref(result)))
    return result.value


@contextmanager
def start(args, cwd, env, identity, on_start, *, inherit_restricted=False):
    """Verify the restricted token and the one-process job before resuming."""
    with ExitStack() as stack:
        cin, pin = pipe(stack)
        pout, cout = pipe(stack)
        perr, cerr = pipe(stack)
        ends = (cin, cout, cerr)
        handles = [msvcrt.get_osfhandle(f.fileno()) for f in ends]
        for h in handles:
            os.set_handle_inheritable(h, True)
        command = c.create_unicode_buffer(subprocess.list2cmdline([str(x) for x in args]))
        block = c.create_unicode_buffer('\0'.join(f'{key}={env[key]}' for key in sorted(env)) + '\0')
        result = Process()
        with attributes(handles, identity[0] if identity else None) as attr:
            si = Extended(Startup(cb=c.sizeof(Extended), flags=0x100, stdin=handles[0],
                                  stdout=handles[1], stderr=handles[2]), attr)
            # Suspended, Unicode environment, extended startup info, no console.
            if not k.CreateProcessW(str(args[0]), command, None, None, True, 0x08080404,
                                    block, str(cwd), ref(si), ref(result)):
                raise RuntimeError(f'CreateProcessW WinError {c.get_last_error()}')
        proc, thread = HANDLE(result.process), HANDLE(result.thread)
        try:
            for end in ends:
                end.close()
            actual = token(proc)
            if inherit_restricted:
                if identity is not None or not actual[0] or actual != token(HANDLE(k.GetCurrentProcess())):
                    raise RuntimeError('Expected the restricted development session')
            if identity is not None and actual != (True, identity[1], 0):
                raise RuntimeError('Unexpected AppContainer identity or capabilities')
            with single_process(SimpleNamespace(_handle=proc.value)):
                with on_start(result.pid):
                    if k.ResumeThread(thread) != 1:
                        raise RuntimeError('Could not resume fixture')
                    def finish_fixture():
                        if status(proc, 0) is None:
                            if not k.TerminateProcess(proc, 1) and status(proc, 0) is None:
                                raise c.WinError(c.get_last_error())
                            if status(proc, 3000) is None:
                                raise TimeoutError('Fixture did not close')
                    try:
                        yield SimpleNamespace(stdin=pin, stdout=pout, stderr=perr, pid=result.pid,
                                              finish_fixture=finish_fixture,
                                              wait=lambda ms: status(proc, ms))
                    finally:
                        finish_fixture()
        finally:
            if status(proc, 0) is None:
                k.TerminateProcess(proc, 1)
                status(proc, 3000)
            k.CloseHandle(thread)
            k.CloseHandle(proc)

import struct
import threading

api = c.WinDLL('iphlpapi')
TABLES = (
    (api.GetExtendedTcpTable, 2, 5, 24),
    (api.GetExtendedTcpTable, 23, 5, 56),
    (api.GetExtendedUdpTable, 2, 1, 12),
    (api.GetExtendedUdpTable, 23, 1, 28),
)


def endpoint(row, ports):
    """Only label the current fixture's destination and TCP state. Never print a socket tuple."""
    if len(row) in (12,28):
        return 'udp4-bound' if len(row)==12 else 'udp6-bound'
    if len(row)==24:
        state, = struct.unpack_from('=I', row)
        loopback, port = row[12:16]==b'\x7f\0\0\1', int.from_bytes(row[16:18],'big')
        family='4'
    elif len(row)==56:
        state, = struct.unpack_from('=I', row,48)
        loopback, port = row[24:40]==b'\0'*15+b'\1', int.from_bytes(row[44:46],'big')
        family='6'
    else:
        raise ValueError('Unexpected Windows row length')
    # LISTEN has no peer. Its *local* bind address determines the requested scope.
    if family=='4' and ports.get('relay') and row[4:8]==b'\x7f\0\0\1' and (
            int.from_bytes(row[8:10],'big')==ports['relay']):
        if state==2:
            return 'relay-listen'
        if loopback and 1<=state<=12:
            return 'relay-established' if state==5 else 'relay-transition'
    if state==2:
        local = row[4:8] if family=='4' else row[:16]
        if not any(local):
            scope='wildcard'
        elif (local[0]==127 if family=='4' else local==b'\0'*15+b'\1'):
            scope='loopback'
        else:
            scope='interface'
        return 'listen'+family+'-'+scope
    target = 'other'+family
    if loopback:
        target = next((k for k,v in ports.items() if k in ('tcp'+family,'proxy'+family) and v==port),
                      'other-local'+family)
    phase = {1:'closed',2:'listening',3:'syn-sent',4:'syn-received',5:'established',
             6:'fin-wait-1',7:'fin-wait-2',8:'close-wait',9:'closing',10:'last-ack',
             11:'time-wait',12:'delete'}.get(state,'unknown')
    return target+'-'+phase


def owned_rows(pids, method, family, kind, stride):
    n = c.c_ulong(16384)
    for _ in range(5):
        if n.value > 32000000:
            break
        buffer = c.create_string_buffer(n.value)
        code = method(buffer, c.byref(n), 0, family, kind, 0)
        if code == 122:
            continue
        if code:
            raise c.WinError(code)
        rows, = struct.unpack_from('=I', buffer)
        if rows * stride + 4 > len(buffer):
            raise RuntimeError('Unexpected socket table length')
        # Match the PID before inspecting any address. Discard other rows.
        matched=[]
        for i in range(rows):
            offset=4+i*stride
            pid=struct.unpack_from('=I', buffer, offset+stride-4)[0]
            if pid not in pids:
                continue
            matched.append((pid,buffer[offset:offset+stride]))
        return matched
    raise RuntimeError('Socket table could not be sampled')


def count_rows(pid, method, family, kind, stride, *, ports=None, states=None):
    rows=owned_rows({pid},method,family,kind,stride)
    if states is not None:
        for _,row in rows:
            states.add(endpoint(row,ports))
    return len(rows)


def paired(client,relay,port):
    """Require exactly one reciprocal IPv4 connection in one host table sample."""
    if client==relay:
        return False
    peers=[]
    listener=False
    for pid,row in owned_rows({client,relay},*TABLES[0]):
        category=endpoint(row,{'relay':port} if pid==relay else {'tcp4':port})
        if pid==relay and category=='relay-listen' and not listener:
            listener=True
            continue
        if category not in ('relay-established','tcp4-established') or row[4:8]!=b'\x7f\0\0\1':
            return False
        peers.append((pid,int.from_bytes(row[8:10],'big'),int.from_bytes(row[16:18],'big')))
    return (listener and len(peers)==2 and
            any(pid==client and dest==port and (relay,port,src) in peers for pid,src,dest in peers))


@contextmanager
def watch(pid, *, expect_attempt=False, ports=None, states=None, evidence=None):
    done = threading.Event()
    errors = []
    peak = [0] * 4
    samples = 0

    def record():
        nonlocal samples
        for i, table in enumerate(TABLES):
            peak[i] = max(peak[i], count_rows(pid, *table,ports=ports,states=states))
        samples += 1

    def monitor():
        while not done.wait(.015):
            try:
                record()
            except BaseException as err:
                errors.append(err)
                return

    record()
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    try:
        yield peak
    finally:
        done.set()
        thread.join(3)
        if errors or thread.is_alive():
            raise RuntimeError('Incomplete PID monitoring')
        if evidence is not None:
            evidence.update(samples=samples,peak=peak)
        if any(peak) and not expect_attempt:
            raise RuntimeError('Endpoint seen in restricted process. Review required.')

CLIENTS = {
    'codex': (codex_agent.path, '40ecc3d8b6899afd8f935a8cccb7d53ba41ffd7c199f679e186d30ddd0d0bf39'),
    'claude': (consult.claude_path, '22c67de30d21ccd540329b9c81d045f023338be79ebfbce700be8656bae44a9a'),
}

@contextmanager
def _verified_source(path):
    require(path.is_absolute() and path.resolve(strict=True) == path, 'Unexpected source path')
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and
            not before.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, 'Expected regular file')
    with path.open('rb') as source:
        require(os.path.samestat(before, os.fstat(source.fileno())), 'Source changed during open')
        yield source


def digest(path):
    with _verified_source(path) as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def runtime(root):
    """Stage the installed interpreter and stdlib without installed packages."""
    prefix = Path(sys.base_prefix)
    require(sys.version_info[:2] == (3, 14) and (prefix/'python.exe').is_file(), 'Expected CPython 3.14')
    root.mkdir()
    for name in ('python.exe', 'python314.dll', 'python3.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
        shutil.copyfile(prefix / name, root / name)
    ext = root / 'DLLs'
    ext.mkdir()
    for item in (prefix / 'DLLs').iterdir():
        if item.suffix in ('.dll', '.pyd') and item.resolve() == item:
            shutil.copyfile(item, ext / item.name)
    lib = prefix / 'Lib'
    with zipfile.ZipFile(root / 'python314.zip', 'x', zipfile.ZIP_STORED) as archive:
        for item in lib.iterdir():
            if item.stem not in sys.stdlib_module_names or item.resolve() != item:
                continue
            for path in (item.rglob('*.py') if item.is_dir() else [item]):
                if path.suffix == '.py' and path.resolve() == path:
                    archive.write(path, path.relative_to(lib).as_posix())
    (root / 'python314._pth').write_text('python314.zip\nDLLs\n', encoding='ascii')
    return root / 'python.exe'


def permissions(root, sid):
    # Only brand-new fixture subdirectories. Never modify the original install.
    require(re.fullmatch(r'S-1-15-2-(?:\d+-){6}\d+', sid), 'Unexpected package SID')
    acl = str(Path(os.environ['SystemRoot']) / 'System32/icacls.exe')
    for leaf, rights in (('code', 'RX'), ('scratch', 'M')):
        folder = root / leaf
        require(folder.resolve() == folder and not any(folder.iterdir()), 'Expected empty lab directory')
        subprocess.run([acl, str(folder), '/grant', f'*{sid}:(OI)(CI){rights}'],
                       check=True, stdout=subprocess.DEVNULL, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    subprocess.run([acl, str(root / 'scratch'), '/setintegritylevel', '(OI)(CI)L'],
                   check=True, stdout=subprocess.DEVNULL, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)


@contextmanager
def container(development=False):
    with tempfile.TemporaryDirectory(prefix='ME1-') as tmp:
        base = Path(tmp).resolve()
        code, work = base / 'code', base / 'scratch'
        code.mkdir()
        work.mkdir()
        private = base / 'fake-profile.txt'
        private.write_bytes(b'synthetic')
        with nullcontext(None) if development else profile() as identity:
            if identity:
                permissions(base, identity[1])
            exe = runtime(code / 'runtime')
            (code / 'visible.txt').write_bytes(b'public')
            # Windows needs LOCALAPPDATA in the child environment to construct
            # AppContainer paths. Never inherit the operator's directory here.
            local = work / 'local'
            (local / 'Packages').mkdir(parents=True)
            env = dict(SYSTEMROOT=os.environ['SystemRoot'], TEMP=str(work), TMP=str(work),
                       LOCALAPPDATA=str(local))
            yield identity, code, work, private, exe, env


def read_bounded(stream, limit):
    data = bytearray()
    while len(data) <= limit:
        part = stream.read(min(8192, limit + 1 - len(data)))
        if not part:
            return bytes(data)
        data.extend(part)
    raise RuntimeError('Oversized native client output')

def install_client(name, code):
    get_path, pin = CLIENTS[name]
    original = get_path()
    require(original, 'No matching installed client')
    require(code.resolve(strict=True) == code and code.is_dir(), 'Unexpected staging directory')
    staged = code / {'codex': 'codex.exe', 'claude': 'claude.exe'}[name]
    with _verified_source(Path(original)) as source:
        require(hashlib.file_digest(source, 'sha256').hexdigest() == pin, 'Client changed. Reverify signature')
        source.seek(0)
        with staged.open('xb') as target:
            shutil.copyfileobj(source, target)
    require(digest(staged) == pin, 'Staged client mismatch')
    return staged

def homes(env, work, name):
    local = env.copy()
    for key in ('HOME', 'USERPROFILE', 'APPDATA', 'TMPDIR', 'CODEX_HOME',
                'CLAUDE_CONFIG_DIR', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'):
        folder = work / key
        folder.mkdir(exist_ok=True)
        local[key] = str(folder)
    local['WINDIR'] = env['SYSTEMROOT']
    return local
