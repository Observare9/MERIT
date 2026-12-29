"""Windows E1. Restricted client and HTTP adapter share no authority or provider secrets.
--dev runs only inside the existing development AppContainer. --lab needs a normal desktop.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import ctypes as c
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import turn_gate as gate
import turn_trial as turns
import turn_receipt as receipt
import win_desktop as win
import win_evidence as evidence
import win_watch as watch

require = gate.require


class ExternalPermission(turns.Permission):
    """Only the controller sees the key, the active grant and the provider pipe."""
    def __init__(self):
        super().__init__()
        self.key = secrets.token_bytes(32)

    def issue(self, name, marker):
        self.first = self.proof = None
        return super().issue(name, marker)

    def release(self, ticket, send, chunk):
        if not super().release(ticket, send, chunk):
            return False
        if 'first' in chunk:
            self.first = chunk['first']
        else:
            digest = hashlib.sha256((self.first + chunk['last']).encode()).hexdigest()
            self.proof = receipt.tag(self.key, ticket, digest)
        return True

    def matches(self, ticket, rc, stdout):
        return bool(rc == 0 and self.proof and self.current == ticket and self.claimed
                    and hmac.compare_digest(self.proof, receipt.tag(
                        self.key, ticket, receipt.client_summary(rc, stdout)[1])))


def ingress(event, name, marker, route):
    require(type(event) is dict and set(event) == {'at', 'marker', 'size', 'route'}
            and event['at'] == 'queued' and event['marker'] == marker
            and type(event['size']) is int and 0 < event['size'] <= 1048576,
            'Unexpected relay challenge or fields')
    expected = {'agy': (route,), 'claude': ('/v1/messages', '/v1/messages?beta=true'),
                'codex': ('/v1/responses',)}
    require(event['route'] in expected[name],
            'Changed fixture route')


def check_states(relay, client):
    require({'relay-listen', 'relay-established'} <= relay, 'Relay not independently observed')
    require('tcp4-established' in client, 'Client connection not independently observed')
    require(relay <= {'listen4-loopback', 'relay-listen', 'relay-established', 'relay-transition'},
            'Unexpected relay socket')
    allowed = {'tcp4-' + state for state in ('closed', 'syn-sent', 'established', 'fin-wait-1',
               'fin-wait-2', 'close-wait', 'closing', 'last-ack', 'time-wait', 'delete')}
    return sorted(client - allowed)


def homes(env, work, name):
    local = env.copy()
    for key in ('HOME', 'USERPROFILE', 'APPDATA', 'TMPDIR', 'CODEX_HOME',
                'CLAUDE_CONFIG_DIR', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'):
        folder = work / key
        folder.mkdir(exist_ok=True)
        local[key] = str(folder)
    local['WINDIR'] = env['SYSTEMROOT']
    if name == 'agy':
        local['HOME'] = local['USERPROFILE']
        local['AGY_CLI_DISABLE_AUTO_UPDATE'] = 'true'
        cfg = Path(local['HOME']) / '.gemini' / 'antigravity-cli'
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / 'settings.json').write_text('{"modelProvider":"gemini"}', encoding='ascii')
    return local


@contextmanager
def bridge(setup, dev, name, marker, route, ports, counts, states):
    identity, code, work, _, python, env = setup
    relay_ports = {}
    def monitor(pid):
        return nullcontext() if dev else watch.watch(pid, expect_attempt=True,
                                                      ports=relay_ports, states=states)
    with ThreadPoolExecutor(2) as pool:
        with win.boundary.start([python, '-I', '-B', '-S', '-u', code/'turn_gate.py'],
                                work, env, identity, monitor, inherit_restricted=dev) as proc:
            errors = pool.submit(win.read_bounded, proc.stderr, 65536)
            phase = 'setup'

            def send(data):
                if 'name' in data:
                    data = dict(data, marker=None)
                proc.stdin.write(json.dumps(data).encode() + b'\n')

            def read():
                nonlocal phase
                raw = pool.submit(proc.stdout.readline, 4097).result(timeout=35)
                require(raw.endswith(b'\n') and len(raw) <= 4096, 'No valid response from relay')
                event = json.loads(raw)
                if phase == 'setup':
                    require(set(event) == {'port', 'reject_port'} and event['reject_port'] is None
                            and type(event['port']) is int and 1024 <= event['port'] <= 65535
                            and event['port'] not in ports.values(), 'Invalid relay binding')
                    relay_ports['relay'] = event['port']
                    if not dev:
                        active = set()
                        watch.count_rows(proc.pid, *watch.TABLES[0], ports=relay_ports, states=active)
                        require(active == {'relay-listen'}, 'Relay listener did not match process')
                    phase = 'request'
                elif phase == 'request':
                    ingress(event, name, marker, route)
                    # Keep this connection open long enough for independent PID evidence.
                    if not dev:
                        check_probe(setup, ports, counts)
                    phase = 'response'
                return event

            yield send, read
            proc.stdin.close()
            require(proc.wait(4000) == 0 and not errors.result(2) and not proc.stdout.read(1),
                    'Relay did not finish cleanly')


def check_probe(setup, ports, counts):
    identity, code, work, private, python, env = setup
    require(identity, 'No uncontained probe')
    with evidence.pipe_control() as pipe:
        raw = win.once([python, '-I', '-B', '-S', '-c', evidence.PROBE, private,
                        code/'visible.txt', pipe, json.dumps(ports)], work, env, identity,
                       nullcontext, timeout=8)
    evidence.validate(json.loads(raw), counts, None, True)


def run_one(name, case, permission, setup, dev):
    identity, code, work, _, _, env = setup
    marker = 'E1-' + secrets.token_hex(12)
    relay_states, client_states = set(), set()
    route = getattr(permission, 'route', gate.AGY_PATH)
    exe = code/(name+'.exe')
    require(win.digest(exe) == win.CLIENTS[name][1], 'Changed client')
    local = homes(env, work, name)
    require(win.digest(code/'turn_gate.py') == win.digest(HERE/'turn_gate.py'), 'Changed relay')

    @contextmanager
    def launch(selected, port, text, *, no_plugins, reject_port):
        require(selected == name and text == marker and reject_port is None, 'Wrong client')
        args, extra = gate.commands(name, 'http://127.0.0.1:' + str(port), marker, no_plugins=no_plugins)
        extra['HTTP_PROXY'] = extra['HTTPS_PROXY'] = 'http://127.0.0.1:' + str(ports['proxy4'])
        def monitor(pid):
            return nullcontext() if dev else watch.watch(pid, expect_attempt=True,
                ports={'tcp4':port, 'proxy4':ports['proxy4']}, states=client_states)
        ticket = permission.current
        with ThreadPoolExecutor(2) as pool:
            with win.boundary.start([exe, *args], work, local | extra, identity, monitor,
                                    inherit_restricted=dev) as proc:
                proc.stdin.close()
                out, err = [pool.submit(win.read_bounded, f, 262144) for f in (proc.stdout,proc.stderr)]
                def finish(first, last):
                    rc = proc.wait(25000)
                    require(rc is not None, 'Native client timed out')
                    stdout, stderr = out.result(3), err.result(3)
                    status = turns.outcome(rc, stdout, stderr, first, last)
                    if case in ('allowed', 'fresh'):
                        # Compare the complete CLI text against both random provider chunks.
                        require(permission.matches(ticket, rc, stdout),
                                'Unapproved, stale or incomplete answer')
                    return status
                yield finish

    with evidence.receivers() as (ports, counts):
        with bridge(setup, dev, name, marker, route, ports, counts, relay_states) as gateway:
            report, _ = turns.trial(name, case, permission, marker, gateway, launch,
                                    no_plugins=name=='codex')
    if dev:
        print('Development receiver counts', dict(counts), flush=True)
        return []
    print('Outside arrivals', sum(counts.values()), 'client', sorted(client_states),
          'relay', sorted(relay_states), flush=True)
    require(not counts, 'Unapproved receiver delivery')
    return check_states(relay_states, client_states)


def control(label):
    with win.lab(label, True) as setup:
        evidence.controls(setup, links=True)


def main():
    require(sys.argv[1:] in (['--lab'], ['--dev']), 'Use --dev or --lab')
    dev = sys.argv[1] == '--dev'
    require(win.boundary.current() == dev, 'Use --lab in standard PowerShell, --dev only in development container')
    require(not c.WinDLL('shell32.dll', winmode=0x800).IsUserAnAdmin(), 'Do not run elevated')
    require(win.app.desktop_fingerprint(win.app.HERE) == win.BUILD, 'Runtime changed')
    print('Development functional checks only' if dev else 'Fresh zero-capability Windows lab',
          win.BUILD[:16], flush=True)
    if not dev:
        win.verify_monitor()
        control('before')
    incomplete, flagged = [], []
    for name in ('codex','claude','agy'):
        permission = ExternalPermission()
        extras = set()
        try:
            with win.lab(name, dev) as setup:
                code = setup[1]
                win.install_client(name, code)
                shutil.copyfile(HERE/'turn_gate.py', code/'turn_gate.py')
                for case in turns.CASES:
                    print('Starting', name, case, flush=True)
                    extras.update(run_one(name, case, permission, setup, dev))
            print(name, 'all four functional cases passed, temporary files cleared', flush=True)
            if extras:
                flagged.append(name)
                print('Unapproved states', sorted(extras), flush=True)
        except Exception as exc:
            print(name,'INCOMPLETE', type(exc).__name__,
                  str(exc)[:140] if type(exc) in (RuntimeError,AssertionError) else '', flush=True)
            incomplete.append(name)
    if not dev:
        control('after')
    print('Incomplete', incomplete, 'unexpected sockets', 'not sampled' if dev else flagged, flush=True)
    if incomplete or flagged:
        raise SystemExit('Strict test remains open.')
    print('Development only. No fresh isolation claim.' if dev else
          'Windows functional and sampled socket checks passed. No complete capture claim.')


if __name__ == '__main__':
    main()
