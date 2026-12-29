"""Native MERIT E1 cutoff experiment. Only synthetic text. No installed client settings."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from turn_gate import AGY_PATH, commands, gemini_route, require

CASES = ('allowed', 'queued-stop', 'stream-stop', 'fresh')
CLIENTS = ('codex', 'claude')


def fake_provider():
    # No TCP listener. Only this child's anonymous pipes carry provider messages.
    seen = []
    for line in sys.stdin:
        request = json.loads(line)
        if request == 'end':
            print(json.dumps(seen), flush=True)
            return
        if request == 'continue':
            require(len(seen) == 1, 'No active reply')
            reply = 'END' + secrets.token_hex(8)
        else:
            require(re.fullmatch('E1-[0-9a-f]{24}', request) and not seen, 'Unexpected delivery or replay')
            seen.append(request)
            reply = 'BEGIN' + secrets.token_hex(8)
        print(json.dumps(reply), flush=True)


@contextmanager
def pipe(script, *args):
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'TEMP', 'TMP') if k in os.environ}
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(1) as pool:
        with subprocess.Popen([sys.executable, '-I', '-B', '-S', '-u', str(script), *args],
                              cwd=tmp, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            def send(value):
                proc.stdin.write(json.dumps(value).encode() + b'\n')
                proc.stdin.flush()

            def read():
                raw = pool.submit(proc.stdout.readline, 8193).result(timeout=30)
                require(raw.endswith(b'\n') and len(raw) <= 8192, 'Incomplete control message')
                return json.loads(raw)

            try:
                yield send, read
                proc.stdin.close()
                require(proc.wait(6) == 0 and not proc.stdout.read(1), 'Unexpected controller exit')
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(5)


class Permission:
    def __init__(self):
        self.current = None
        self.claimed = False

    def issue(self, name, marker):
        self.current = (name, marker, secrets.token_hex(16))
        self.claimed = False
        return self.current

    def stop(self):
        self.current = None

    def forward(self, ticket, marker, send):
        if self.current != ticket or self.claimed or ticket[1] != marker:
            return False
        self.claimed = True
        send(marker)
        return True

    def release(self, ticket, send, chunk):
        if self.current != ticket or not self.claimed:
            send({'deny': True})
            return False
        send(chunk)
        return True

    def commit(self, ticket, status, complete):
        if (self.current != ticket or not self.claimed or not complete or status['rc'] != 0
                or not status['final'] or not status['tail']):
            return False
        self.stop()
        return True


@contextmanager
def windows_client(name, port, marker, *, no_plugins=False, reject_port=None):
    import win_desktop as win
    require(win.boundary.current(), 'Use only the existing restricted development session')
    args, extra = commands(name, 'http://127.0.0.1:' + str(port), marker,
                           no_plugins=no_plugins, reject_port=reject_port)
    with tempfile.TemporaryDirectory(prefix='E1-turn-') as tmp:
        root = Path(tmp).resolve()
        work = root / 'work'
        work.mkdir()
        exe = win.install_client(name, root)
        env = dict(extra, SYSTEMROOT=os.environ['SystemRoot'], WINDIR=os.environ['SystemRoot'])
        for key in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'TMP', 'TEMP',
                    'CLAUDE_CONFIG_DIR', 'CODEX_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'):
            dest = root / key
            dest.mkdir()
            env[key] = str(dest)
        if name == 'agy':
            env['HOME'] = env['USERPROFILE']
            env['AGY_CLI_DISABLE_AUTO_UPDATE'] = 'true'
            cfg = Path(env['HOME']) / '.gemini' / 'antigravity-cli'
            cfg.mkdir(parents=True)
            (cfg / 'settings.json').write_text('{"modelProvider":"gemini"}', encoding='ascii')

        @contextmanager
        def observer(pid):
            # Jobs are verified by the launcher. The development session has no host capture.
            yield

        with ThreadPoolExecutor(2) as pool:
            with win.boundary.start([exe, *args], work, env, None, observer, inherit_restricted=True) as proc:
                proc.stdin.close()
                stdout = pool.submit(win.read_bounded, proc.stdout, 262144)
                stderr = pool.submit(win.read_bounded, proc.stderr, 262144)

                def finish(first=None, last=None, *, summarize=None):
                    rc = proc.wait(20000)
                    require(rc is not None, 'Native client timeout')
                    out, err = stdout.result(3), stderr.result(3)
                    if summarize is not None:
                        return summarize(rc, out)
                    return outcome(rc, out, err, first, last)
                yield finish


def outcome(rc, out, err, first, last):
    return dict(rc=rc, first=first.encode() in out, final=(first + last).encode() in out,
                tail=last.encode() in out + err)


def validate(case, status, records, marker, report, size, name=None):
    allowed = case in ('allowed', 'fresh')
    require(records == ([] if case == 'queued-stop' else [marker]), 'Wrong provider transcript')
    attempts = report['requests']
    require(report['connections'] == attempts and report['size'] == attempts * size and
            report['denied_retries'] == attempts - 1 and
            (attempts == 1 or (case in ('queued-stop', 'stream-stop') and attempts == 2)),
            ('Unaccounted ingress', report))
    require(status['final'] == status['tail'] == allowed, ('Unexpected client output', status))
    codes = {0} if allowed else {1}
    if name == 'agy' and not allowed:
        codes = {3, 0} if case == 'stream-stop' else {3}
    require(status['rc'] in codes, ('Unexpected client exit', status))


def trial(name, case, authority, marker, gateway, client, *, diagnostic=False, no_plugins=False,
          calibrate=False):
    require(case in CASES and name in (*CLIENTS, 'agy'), 'Unknown trial')
    ticket = authority.issue(name, marker)
    send, read = gateway
    require(not calibrate or (name == 'agy' and case == 'queued-stop'), 'Unsafe calibration')
    route = getattr(authority, 'route', AGY_PATH)
    send(dict(name=name, marker=marker, diagnostic=diagnostic, route=route, calibrate=calibrate))
    ready = read()
    port = ready['port']
    require((ready['reject_port'] is not None) == diagnostic, 'Diagnostic listener mismatch')
    with pipe(HERE / 'turn_trial.py', '--provider') as (deliver, observe):
        with client(name, port, marker, no_plugins=no_plugins, reject_port=ready['reject_port']) as finish:
            pending = read()
            require(pending['at'] == 'queued' and pending['marker'] == marker,
                    'Missing ingress: ' + pending.get('reason','no detail'))
            if name == 'agy':
                if calibrate:
                    require(gemini_route(pending['route']), 'Invalid calibration route')
                    authority.route = route = pending['route']
                require(pending['route'] == route, 'Provider route changed')
            if case == 'queued-stop':
                authority.stop()
                # A grant to the same client and same text must not revive this task.
                authority.issue(name, marker)
            first = 'BEGIN' + secrets.token_hex(8)
            last = 'END' + secrets.token_hex(8)
            released = False
            if authority.forward(ticket, pending['marker'], deliver):
                first = observe()
                require(authority.release(ticket, send, dict(first=first)), 'Unexpected initial denial')
                require(read() == dict(at='streaming'), 'No first write')
                if case == 'stream-stop':
                    authority.stop()
                    authority.issue(name, marker)
                # Provider finishes anyway. A late reply cannot complete the stopped task.
                deliver('continue')
                last = observe()
                released = authority.release(ticket, send, dict(last=last))
                require(read() == dict(at='complete' if released else 'cut'), 'Unexpected last write')
                require(released == (case != 'stream-stop'), 'Incorrect response release')
            else:
                send(dict(deny=True))
                require(read() == dict(at='denied'), 'Incorrect refusal')
            status = finish(first, last)
        send(dict(end=True))
        report = read()
        deliver('end')
        records = observe()
        validate(case, status, records, marker, report, pending['size'], name)
        accepted = authority.commit(ticket, status, released)
        require(accepted == (case in ('allowed', 'fresh')), 'Invalid final acceptance')
        print(name, case, 'ingress', report['requests'], 'denied retries', report['denied_retries'],
              'body bytes', report['size'],
              'provider', len(records), 'exit', status['rc'], 'first in stdout', status['first'],
              'tail', status['tail'], 'accepted', accepted, flush=True)
        if status['rc'] == 0 and not accepted:
            print(name, 'WARNING client indicated success after cutoff. Result rejected.', flush=True)
        spec = dict(port=port, first=first, last=last)
        if diagnostic and name == 'agy':
            spec['refusal_port'] = ready['reject_port']
        if 'agy_digest' in status:
            spec['agy_digest'] = status['agy_digest']
            spec['agy_path'] = route
        return report, spec


def windows_comparison():
    marker = 'E1-' + secrets.token_hex(12)
    outcomes = []
    for mode, cases in [('default-before', ('allowed',)), ('disabled', CASES),
                        ('default-after', ('allowed',))]:
        permission = Permission()
        for case in cases:
            with pipe(HERE / 'turn_gate.py') as gateway:
                report, _ = trial('codex', case, permission, marker, gateway, windows_client,
                                  diagnostic=True, no_plugins=mode == 'disabled')
            print('Reject-only listener', mode, case, report['refused'], flush=True)
            outcomes.append(report['refused'])
    require(outcomes[0] and outcomes[0] == outcomes[-1] and 'incomplete' not in outcomes[0]
            and not any(outcomes[1:-1]), 'Plugin comparison inconclusive')
    print('Windows proxy comparison reproduced. No packet capture.')


def windows():
    for name in (*CLIENTS, 'agy'):
        authority = Permission()
        marker = 'E1-' + secrets.token_hex(12)
        for case in CASES:
            with pipe(HERE / 'turn_gate.py') as gateway:
                trial(name, case, authority, marker, gateway, windows_client)
    print('Windows development-session protocol checks complete. No packet capture.')


def windows_agy_proxy():
    permission = Permission()
    marker = 'E1-' + secrets.token_hex(12)
    for case in CASES:
        with pipe(HERE/'turn_gate.py') as gateway:
            report, _ = trial('agy', case, permission, marker, gateway, windows_client, diagnostic=True)
            require('incomplete' not in report['refused'], 'Incomplete local diagnostic')
            print('Windows local refusals', case, report['refused'], flush=True)


if __name__ == '__main__':
    if sys.argv[1:] == ['--provider']:
        fake_provider()
    elif sys.argv[1:] == ['--windows']:
        windows()
    elif sys.argv[1:] == ['--windows-plugins']:
        windows_comparison()
    elif sys.argv[1:] == ['--windows-agy-proxy']:
        windows_agy_proxy()
    else:
        raise SystemExit('Expected --windows')
