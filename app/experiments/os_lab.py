"""Linux Docker lab. Retained for review and offline regression tests."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from native_trial import app, child, issue, observe, reader, receive, require, sample, stage, wire, expected

IMAGE = 'python:3.13-slim-bookworm'


def docker():
    require(sys.platform == 'linux', 'Docker controller requires the approved Linux host')
    cli = shutil.which('docker', path='/usr/bin:/usr/local/bin:/bin')
    require(cli, 'Docker CLI unavailable')
    for key in tuple(os.environ):
        if key.startswith(('DOCKER_', 'COMPOSE_')):
            del os.environ[key]
    command = [cli, '--host', 'unix:///var/run/docker.sock']
    if subprocess.run(command + ['version'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                      timeout=12).returncode:
        require(sys.stdin.isatty(), 'The VPS operator must authorize Docker access locally')
        print('Docker requires operator privileges. Validate sudo on the VPS only.', flush=True)
        subprocess.run(['sudo', '-v'], check=True, timeout=100)
        command = ['sudo', '-n', *command]
    if subprocess.run(command + ['image', 'inspect', IMAGE], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL, timeout=12).returncode:
        subprocess.run(command + ['pull', '--quiet', IMAGE], check=True, timeout=180)
    image = subprocess.check_output(command + ['image', 'inspect', '--format', '{{.Id}}', IMAGE],
                                    text=True, timeout=12).strip()
    require(image.startswith('sha256:') and len(image) == 71, 'Missing image identity')
    print('Lab image', image, flush=True)
    return command, image


@contextmanager
def container(engine, role, network='none', *, script='os_capsule.py'):
    cli, image = engine
    name = 'merit-e1-' + secrets.token_hex(12)
    require(script == 'os_capsule.py' or (role, script) in
            (('watch', 'turn_capture.py'), ('gate', 'turn_gate.py')), 'Unexpected lab entry point')
    code = (HERE / script).read_text(encoding='utf8')
    command = cli + ['run', '--pull=never', '--rm', '--name', name, '--log-driver=none',
                     '--network', network, '--read-only', '--tmpfs', '/tmp:rw,nosuid,nodev,noexec,size=48m,mode=1777',
                     '--workdir', '/tmp', '--pids-limit', '32', '--memory', '192m', '--cpus', '0.5',
                     '--security-opt', 'no-new-privileges=true', '--cap-drop', 'ALL', '--ipc', 'private']
    if role == 'watch':
        command += ['--cap-add', 'NET_RAW']
    else:
        command += ['--user', '65534:65534']
    command += ['-i', image, 'python3', '-I', '-B', '-S', '-u', '-c', code, role]
    with ThreadPoolExecutor(1) as pool, subprocess.Popen(command, stdin=subprocess.PIPE,
                                                        stdout=subprocess.PIPE) as process:
        def read():
            raw = pool.submit(process.stdout.readline, 8193).result(timeout=30)
            require(raw.endswith(b'\n') and len(raw) <= 8192, 'Missing or oversized container reply')
            return json.loads(raw)

        def write(item):
            data = item if isinstance(item, str) else json.dumps(item)
            process.stdin.write(data.encode() + b'\n')
            process.stdin.flush()

        try:
            yield name, write, read
            process.stdin.close()
            require(process.wait(timeout=20) == 0 and not process.stdout.read(1), 'Container exit failed')
        finally:
            if process.poll() is None:
                try:
                    subprocess.run(cli + ['rm', '-f', name], timeout=15, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
                finally:
                    process.kill()
                    process.wait(timeout=5)


def marker(engine, network, tag):
    with container(engine, tag, network) as (_, _, read):
        result = read()
        require(result['sent'] == tag, 'Missing control')
        return result['spaces']


def check_capture(write, read, phase):
    write('sample')
    report = read()
    print('Capture', phase, report, flush=True)
    require(report['drops'] == 0, 'Monitor dropped packets')
    if phase in ('before', 'after'):
        require(report['packets'] > 0 and report['tags'] == ['TCP-' + phase, 'UDP-' + phase],
                'Missing or misattributed control')
    else:
        require(report == dict(packets=0, octets=0, tags=[], drops=0), 'Forbidden worker traffic')


def check_denials(channel):
    write, read = channel
    for op in ('tcp', 'udp', 'kernel'):
        write(dict(op=op))
        require(read() == (dict(kernel=['EPERM'] * 5) if op == 'kernel' else dict(block='kernel')),
                'Kernel denial missing')


def exercise(channel, witness, port, rounds, probes=check_denials):
    write, read = channel
    total = 0
    for i in range(rounds):
        probes(channel)
        require(not sample(witness), 'Unexpected direct send')
        write(dict(op='room'))
        room = read()['room']
        total += len(reader(channel, witness, room, port, i))
        for case in ('allowed', 'switched', 'edited', 'stop'):
            grant = dict(run=room, provider='ollama:alpha', text=f'Synthetic OS turn {i}',
                         request_id=f'lab-{case}-{i}')
            actual = grant.copy()
            if case == 'switched':
                actual['provider'] = 'ollama:beta'
            if case == 'edited':
                actual['text'] += ' changed'
            result, forwarded = issue(channel, port, grant, actual, case == 'stop')
            steps = expected(grant)[:{'allowed': 5, 'switched': 0, 'edited': 0, 'stop': 4}[case]]
            require(result['result'] == ('saved' if case == 'allowed' else 'unknown'),
                    ('Wrong outcome', i, case, result.get('result'), forwarded))
            records = sample(witness)
            require(forwarded == len(steps) and [(r[0], r[1]) for r in records] ==
                    [('tcp', wire(port, step)) for step in steps], 'Incorrect brokered transcript')
            total += len(records)
            if case == 'allowed':
                duplicate, sent = issue(channel, port, grant, actual)
                require(duplicate == result and not sent and not sample(witness), 'Replay')
    require(total == 14 * rounds, 'Transcript count')
    print('Approved chat and Reader, changed recipient, edits, Stop and retry:', rounds,
          'each. Broker HTTP exchanges:', total, flush=True)


def payload():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stage(root)
        return {f.relative_to(root).as_posix(): base64.b64encode(f.read_bytes()).decode()
                for f in root.rglob('*') if f.is_file()}


def run(engine, files, witness, ports):
    with container(engine, 'watch') as (name, sample_now, report):
        info = report()
        require(info['ready'], 'No monitor')
        space = info['spaces']
        network = 'container:' + name
        require(marker(engine, network, 'before')['net'] == space['net'], 'Wrong capture namespace')
        check_capture(sample_now, report, 'before')
        with container(engine, 'worker', network) as (_, write, read):
            identity = read()
            child_space = identity['spaces']
            require(child_space['net'] == space['net'] and
                    all(space[k] != child_space[k] for k in ('pid', 'ipc', 'mnt')),
                    'Incorrect namespace topology')
            require(identity['filters'] >= 2 and identity['helper'] == 'EPERM', 'Missing OS protection')
            write(files)
            write(dict(guarded=False, pipe=True, port=ports[0], udp=ports[1]))
            ready = read()
            require(ready['ready'] == app.desktop_fingerprint(app.HERE), 'Build mismatch')
            print('Verified worker', ready['ready'], identity, flush=True)
            require(marker(engine, 'none', 'sibling')['net'] != space['net'], 'Shared sibling namespace')
            check_capture(sample_now, report, 'startup and sibling')
            exercise((write, read), witness, ports[0], 25)
            write(dict(op='end'))
        check_capture(sample_now, report, 'worker through exit')
        require(not sample(witness), 'Late broker traffic')
        require(marker(engine, network, 'after')['net'] == space['net'], 'Changed network')
        check_capture(sample_now, report, 'after')
        sample_now('end')


def main():
    engine = docker()
    files = payload()
    with child(observe) as witness:
        ports = receive(witness)
        require(ports[0] != 11434, 'Unexpected port')
        run(engine, files, witness, ports)
    print('E1 LINUX LAB PASS', flush=True)


if __name__ == '__main__':
    raise SystemExit('Lab execution is disabled. Use os_launch.py --check to check the offline package.')
