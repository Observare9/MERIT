"""Windows job for a single disposable E1 fixture. No global policy changes."""
from contextlib import contextmanager
import ctypes as c
from ctypes.wintypes import DWORD, HANDLE

kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.CreateJobObjectW.restype = HANDLE


class Limits(c.Structure):
    _fields_ = [('process_time', c.c_int64), ('job_time', c.c_int64), ('flags', DWORD),
                ('minimum', c.c_size_t), ('maximum', c.c_size_t), ('active', DWORD),
                ('affinity', c.c_size_t), ('priority', DWORD), ('scheduling', DWORD)]


def check(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


@contextmanager
def single_process(process):
    job = HANDLE(kernel.CreateJobObjectW(None, None))
    check(job)
    try:
        limits = Limits(flags=8, active=1)
        check(kernel.SetInformationJobObject(job, 2, c.byref(limits), c.sizeof(limits)))
        handle = HANDLE(int(process._handle))
        check(kernel.AssignProcessToJobObject(job, handle))
        inside = DWORD()
        check(kernel.IsProcessInJob(handle, job, c.byref(inside)))
        actual = Limits()
        check(kernel.QueryInformationJobObject(job, 2, c.byref(actual), c.sizeof(actual), None))
        if not inside.value or not (actual.flags & 8) or actual.active != 1:
            raise RuntimeError("Could not verify process limit")
        yield
    finally:
        kernel.CloseHandle(job)


def verify_limit():
    """Independent native error check. Node reports a generic spawn failure."""
    import os
    import subprocess
    import sys
    probe = """
import subprocess, sys
input()
try:
    print(subprocess.run([sys.executable, '-I', '-S', '-B', '-c', 'pass'],
                         timeout=5).returncode)
except OSError as exc:
    print(exc.winerror)
"""
    with subprocess.Popen([sys.executable, '-I', '-S', '-B', '-c', probe],
                          env={'SystemRoot': os.environ['SystemRoot']},
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
        with single_process(p):
            result, _ = p.communicate(b'run\n', timeout=8)
            if result.strip() != b'1816' or p.returncode:
                raise RuntimeError("Missing Windows process quota denial")
