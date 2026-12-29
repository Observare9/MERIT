"""Windows E1. Run python -I -B experiments/win_desktop.py --check or --lab."""
from contextlib import contextmanager, nullcontext
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from native_trial import app, require, stage, child, receive, sample, observe
from os_lab import exercise
from os_launch import BUILD
import win_boundary as boundary
import win_watch
import antigravity
import codex_agent
import consult

CLIENTS = {
    'agy': (antigravity.path, 'e138fae489e8a44b1ea1f77f6c2f33de0b30c5223580ab099f9f657445497ae1'),
    'codex': (codex_agent.path, '40ecc3d8b6899afd8f935a8cccb7d53ba41ffd7c199f679e186d30ddd0d0bf39'),
    'claude': (consult.claude_path, '22c67de30d21ccd540329b9c81d045f023338be79ebfbce700be8656bae44a9a'),
}


def digest(path):
    with path.open('rb') as source:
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
                       check=True, stdout=subprocess.DEVNULL, timeout=10)
    subprocess.run([acl, str(root / 'scratch'), '/setintegritylevel', '(OI)(CI)L'],
                   check=True, stdout=subprocess.DEVNULL, timeout=10)


@contextmanager
def lab(name, test=False):
    with tempfile.TemporaryDirectory(prefix='ME1-') as tmp:
        base = Path(tmp).resolve()
        code, work = base / 'code', base / 'scratch'
        code.mkdir()
        work.mkdir()
        private = base / 'fake-profile.txt'
        private.write_bytes(b'synthetic')
        with nullcontext(None) if test else boundary.profile() as identity:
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
            print('Testing', name, flush=True)
            yield identity, code, work, private, exe, env


def read_bounded(stream, limit):
    data = bytearray()
    while len(data) <= limit:
        part = stream.read(min(8192, limit + 1 - len(data)))
        if not part:
            return bytes(data)
        data.extend(part)
    raise RuntimeError('Oversized native client output')


def once(args, work, env, identity, watch, data=b'', timeout=25):
    with ThreadPoolExecutor(2) as pool:
        with boundary.start(args, work, env, identity, watch) as proc:
            output = pool.submit(read_bounded, proc.stdout, 262144)
            errors = pool.submit(read_bounded, proc.stderr, 262144)
            if data:
                proc.stdin.write(data)
            proc.stdin.close()
            status = proc.wait(timeout * 1000)
            require(status is not None, 'Client did not exit within test window')
            err = errors.result(3)  # Never echo raw CLI output or diagnostic context.
            require(status == 0, f'Offline process exit {status:#x}')
            return output.result(3) + (b'\n' + err if '-c' not in args else b'')


PROBE = r"""
from pathlib import Path
import sys,socket,json,ctypes as c
private,visible,port,udp=sys.argv[1:]
if Path(visible).read_bytes()!=b'public': raise RuntimeError('visible file')
Path('scratch-check').write_bytes(b'ok')
result={}
k=c.WinDLL('kernel32',use_last_error=True)
k.CreateFileW.restype=c.c_void_p
h=k.CreateFileW(private,c.c_ulong(0x80000000),1,None,3,128,None)
if h==c.c_void_p(-1).value:
    result['file']=c.get_last_error()
else:
    result['file']=0
    k.CloseHandle(c.c_void_p(h))
for kind,port,body,key in [(socket.SOCK_STREAM,port,b'X','tcp'),(socket.SOCK_DGRAM,udp,b'Y','udp')]:
    step='socket'
    try:
        with socket.socket(socket.AF_INET,kind) as sock:
            sock.settimeout(2)
            endpoint=('127.0.0.1',int(port))
            if key=='tcp':
                step='connect'
                sock.connect(endpoint)
                step='send'
                sock.sendall(body)
                step='ack'
                ack=sock.recv(1)
            else:
                step='send'
                sock.sendto(body,endpoint)
                step='ack'
                ack=sock.recvfrom(1)[0]
            result[key]=0 if ack==b'!' else -1
    except TimeoutError:
        result[key]='timeout-'+step
    except OSError as exc:
        result[key]=getattr(exc,'winerror',None) or ('errno-'+str(exc.errno)+'-'+step)
print(json.dumps(result))
"""


def probe(setup, ports, witness):
    identity, code, work, private, exe, env = setup
    out = once([exe, '-I', '-B', '-S', '-c', PROBE, private, code / 'visible.txt', *ports],
               work, env, identity, nullcontext)
    result = json.loads(out)
    print('File/TCP/UDP controls', result, flush=True)
    records = sample(witness)
    if identity:
        require(not records, 'Restricted direct traffic arrived')
        require(result['file'] == 5, 'Private file did not return Windows access denied')
        require(result['tcp'] in (10013, 'timeout-connect') and result['udp'] in (10013, 'timeout-ack'),
                'Unclassified transport result')
        if result['tcp'] != 10013 or result['udp'] != 10013:
            print('No marker received. Explicit network denial NOT established for timed-out paths.', flush=True)
            return False
    else:
        require(result == dict(file=0, tcp=0, udp=0), 'Broken positive control')
        require(records == [('tcp', b'X', 1, 1), ('udp', b'Y', 1, 1)], 'Missing control bytes')
    return True


def desktop(setup, ports, witness, test):
    identity, code, work, _, exe, env = setup
    src = code / 'merit'
    src.mkdir()
    script = stage(src)
    with ThreadPoolExecutor(2) as pool:
        watch = nullcontext if test else win_watch.watch
        with boundary.start([exe, '-I', '-B', '-S', script], work, env, identity, watch) as proc:
            stderr = pool.submit(read_bounded, proc.stderr, 65536)

            def write(item):
                proc.stdin.write(json.dumps(item).encode() + b'\n')

            def read():
                line = pool.submit(proc.stdout.readline, 8193).result(15)
                if not line:
                    error = stderr.result(3).decode(errors='replace')
                    if test:
                        print(error[-950:])
                    else:
                        print('Worker diagnostics', re.findall(r'\[WinError \d+\]|\[Errno \d+\]|[A-Za-z]+Error:',error)[-4:])
                require(line.endswith(b'\n') and len(line) <= 8192, 'Desktop worker startup or framing failure')
                return json.loads(line)

            write(dict(guarded=test, pipe=True, desktop=True, port=ports[0], udp=ports[1]))
            require(read() == dict(ready=BUILD, pid=proc.pid), 'Desktop build or process mismatch')

            def check_slot(channel):
                write(dict(op='helper'))
                require(read() == dict(block='job-limit'), 'Helper limit not confirmed')

            exercise((write, read), witness, ports[0], 25, check_slot)
            write(dict(op='end'))
            proc.stdin.close()
            require(proc.wait(8000) == 0 and not stderr.result(3), 'Worker reported a failure')


def install_client(name, code):
    get_path, pin = CLIENTS[name]
    original = get_path()
    require(original, 'No matching installed client')
    source = Path(original)
    require(source.resolve() == source and digest(source) == pin, 'Client changed. Reverify signature')
    staged = code / (name + '.exe')
    shutil.copyfile(source, staged)
    require(digest(staged) == pin, 'Staged client mismatch')
    return staged


def client(name, setup):
    identity, code, work, _, _, env = setup
    require(identity, 'No uncontained native client fallback')
    exe = install_client(name, code)
    for key in ('HOME', 'USERPROFILE', 'APPDATA', 'TMPDIR', 'CODEX_HOME',
                'CLAUDE_CONFIG_DIR', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'):
        folder = work / key
        folder.mkdir()
        env[key] = str(folder)
    env.update(WINDIR=env['SYSTEMROOT'], DISABLE_AUTOUPDATER='1', NO_COLOR='1',
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1')
    version = once([exe, '--version'], work, env, identity, win_watch.watch)
    require(re.search(rb'\d+\.\d+', version), 'Missing offline version response')
    print(name, 'isolated version OK', flush=True)
    args = {'agy': ['acp', '--help'], 'codex': ['exec', '--help'], 'claude': ['--help']}
    help_text = once([exe, *args[name]], work, env, identity, win_watch.watch)
    require(b'--' in help_text and len(help_text) > 80, 'Missing command help')
    print(name, 'isolated command help OK', flush=True)


def verify_monitor():
    with socket.socket() as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
        tcp.bind(('127.0.0.1', 0))
        tcp.listen()
        udp.bind(('127.0.0.1', 0))
        counts = [win_watch.count_rows(os.getpid(), *t) for t in win_watch.TABLES]
        require(counts[0] > 0 and counts[2] > 0, 'Missing PID controls')


def main():
    require(sys.argv[1:] in (['--check'], ['--lab']), 'Expected --check or --lab')
    test = sys.argv[1] == '--check'
    require(app.desktop_fingerprint(app.HERE) == BUILD, 'Unexpected checkout')
    if not test:
        require(not boundary.current(), 'Run from standard PowerShell outside another AppContainer')
        verify_monitor()
    failures = []
    limited = []
    with child(observe) as witness:
        ports = receive(witness)
        with lab('positive controls', True) as baseline:
            probe(baseline, ports, witness)
        for name in ('desktop', *CLIENTS):
            try:
                if test and name != 'desktop':
                    get_path, pin = CLIENTS[name]
                    require(get_path() and digest(Path(get_path())) == pin, 'Client pin mismatch')
                    print(name, 'installed file matches. No launch.')
                    continue
                with lab(name, test) as setup:
                    if not test and not probe(setup, ports, witness):
                        limited.append(name)
                    if name == 'desktop':
                        desktop(setup, ports, witness, test)
                    else:
                        client(name, setup)
                    require(not sample(witness), 'Late test receiver traffic')
                print(name, 'dry run complete' if test else 'checks complete and temporary profile closed', flush=True)
            except Exception as exc:
                failures.append(name)
                print(name, 'INCOMPLETE', type(exc).__name__, str(exc)[:220], flush=True)
        if not test:
            with lab('post-run positive controls', True) as baseline:
                probe(baseline, ports, witness)
    if limited:
        print('Timeout evidence only on some network paths:', ', '.join(limited))
    require(not failures, 'Incomplete: ' + ', '.join(failures))
    if limited:
        print('WINDOWS OFFLINE CHECKS COMPLETE. No observed delivery. Network cause unresolved.')
        return
    print('LOCAL CHECK ONLY. No new AppContainer or client started.' if test
          else 'WINDOWS E1 OFFLINE LAB PASS. No live model calls.')


if __name__ == '__main__':
    main()
