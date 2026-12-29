"""Windows-only primitives for the disposable MERIT experiment. No policy edits."""
from contextlib import contextmanager, ExitStack
import ctypes as c
from ctypes.wintypes import DWORD, HANDLE, WORD, BOOL
import msvcrt
import os
import subprocess
import time
from types import SimpleNamespace
import uuid

from windows_trial import kernel as k, single_process, check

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
