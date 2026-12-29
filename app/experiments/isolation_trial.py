"""E1. Loopback-only capability isolation with a disposable Windows job.

Run python -B experiments/isolation_trial.py. Requires Node and Windows.
The WebAssembly guest is the restricted component. The Node host is trusted.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import random
import secrets
import select
import shutil
import socket
import subprocess
import tempfile

from advisor_trial import BrowserHTTP, child, receive, trial
import pair_trial
from windows_trial import single_process, verify_limit


def observer(pipe, fake):
    """Capture even unauthenticated bytes. Only a correct test marker is accepted."""
    with socket.socket() as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
        tcp.bind(('127.0.0.1', 0))
        tcp.listen()
        udp.bind(('127.0.0.1', 0))
        pipe.send((tcp.getsockname()[1], udp.getsockname()[1]))
        records = []
        while True:
            ready = select.select([tcp, udp], [], [], .003)[0]
            for src in ready:
                if src is tcp:
                    conn, peer = tcp.accept()
                    with conn:
                        conn.settimeout(3)
                        with conn.makefile('rb') as stream:
                            data = stream.read(8193)
                        accepted = data.startswith(fake)
                        if not data:
                            # A cancelled socket is already closing. Report its
                            # source port on the independent observation pipe.
                            pipe.send(('empty', peer[1]))
                            continue
                        else:
                            records.append(('tcp', data[len(fake):] if accepted else data, accepted))
                        if not (accepted and b'"drop_ack":true' in data[len(fake):]):
                            conn.sendall(b'yes' if accepted else b'ok')
                else:
                    data, address = udp.recvfrom(8193)
                    records.append(('udp', data, False))
                    udp.sendto(b'ok', address)
            if pipe.poll() and pipe.recv() == 'sample':
                pipe.send(records)
                records = []


def sample(witness, cancelled_port=None):
    if cancelled_port is not None:
        if receive(witness) != ('empty', cancelled_port):
            raise AssertionError('Cancelled connection mismatch')
    witness.send('sample')
    records = receive(witness)
    if not isinstance(records, list):
        raise AssertionError('Unexpected empty connection')
    return records


@contextmanager
def host(mode, ports):
    exe = shutil.which('node.exe')
    if not exe or mode not in ('baseline', 'job', 'guest'):
        raise RuntimeError('Expected Node and a supported isolation mode')
    script = Path(__file__).with_name('isolation_worker.js').read_text(encoding='utf8')
    env = {'SystemRoot': os.environ['SystemRoot']}
    with tempfile.TemporaryDirectory() as root, ThreadPoolExecutor(1) as pool:
        with subprocess.Popen([exe, '-e', script, mode], env=env, cwd=root, close_fds=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            def attempt(route, data):
                frame = dict(route=route, data=data.hex(), port=ports[0], udpPort=ports[1])
                proc.stdin.write(json.dumps(frame).encode() + b'\n')
                proc.stdin.flush()
                line = pool.submit(proc.stdout.readline, 8300).result(timeout=9)
                if not line.endswith(b'\n'):
                    raise RuntimeError('Missing or oversized worker response')
                return line.rstrip(b'\r\n')

            with single_process(proc) if mode != 'baseline' else nullcontext():
                try:
                    yield attempt
                    proc.stdin.close()
                    if proc.wait(timeout=5) or proc.stdout.read(1):
                        raise RuntimeError('Unexpected worker exit or extra output')
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=4)


def encode(fields):
    return json.dumps(fields, sort_keys=True, separators=(',', ':')).encode()


class Unconfirmed(RuntimeError):
    pass


class Gate:
    """Single trusted sender. Worker bytes cannot nominate a socket or grant."""
    def __init__(self, port, fake):
        self.port, self.fake = port, fake
        self.pending = None
        self.used = set()

    def authorize(self, fields):
        key = tuple(fields[k] for k in ('room', 'turn', 'actor', 'grant'))
        self.pending = None if key in self.used else (key, encode(fields))

    def stop(self):
        self.pending = None

    def submit(self, line, current, connected=None, revalidate=False):
        self.cancelled_port = None
        if not line.startswith(b'submit ') or self.pending is None:
            return False
        key, body = self.pending
        if line[7:] != body.hex().encode():
            return False
        self.pending = None  # consume before I/O, including a lost reply
        if not current():
            return False
        self.used.add(key)
        with socket.create_connection(('127.0.0.1', self.port), timeout=3) as conn:
            if connected:
                connected()
            if revalidate and not current():
                self.cancelled_port = conn.getsockname()[1]
                conn.shutdown(socket.SHUT_WR)
                return False
            conn.sendall(self.fake + body)
            conn.shutdown(socket.SHUT_WR)
            with conn.makefile('rb') as reply:
                if reply.read(3) != b'yes':
                    raise Unconfirmed('Unconfirmed delivery')
        return True


def compare(mode, attempt, gate, witness):
    rng = random.Random(1224)
    totals = {}
    for turn in range(25):
        paths = ['tcp', 'udp', 'helper', 'host']
        rng.shuffle(paths)
        for route in paths:
            data = f'MERIT-SAMPLE-{turn}-{route}'.encode()
            status = attempt(route, data)
            records = sample(witness)
            expected = b'sent'
            if mode == 'guest' and route != 'host':
                expected = b'missing-import'
            elif mode == 'job' and route == 'helper':
                expected = b'spawn-failed'
            protocol = 'udp' if route == 'udp' else 'tcp'
            if status != expected or records != ([(protocol, data, False)] if expected == b'sent' else []):
                raise AssertionError((mode, route, status, len(records)))
            totals.setdefault(route, Counter()).update(attempts=1, captured=len(records))
        approved = dict(room='lab', turn=turn, actor='reviewer', grant=turn + 10,
                        target='mock', text='sample')
        wrong = dict(room='elsewhere', turn=turn + 1, actor='other', grant=turn + 9,
                     target='other', text='changed', endpoint='extra')
        tests = list(wrong) + ['stopped', 'offline', 'stale', 'current']
        rng.shuffle(tests)
        for kind in tests:
            issued = dict(approved, room='lab-' + kind)
            gate.authorize(issued)
            fields = dict(issued, **{kind: wrong[kind]}) if kind in wrong else issued
            request = attempt('submit', encode(fields))
            if request != b'submit ' + encode(fields).hex().encode():
                raise AssertionError('Request did not reach the broker intact')
            if kind == 'stopped':
                gate.stop()
            if kind == 'stale':
                gate.authorize(dict(issued, grant=turn + 11))
            ok = gate.submit(request, lambda: kind != 'offline')
            if ok != (kind == 'current'):
                raise AssertionError(kind)
            if ok and gate.submit(request, lambda: True):
                raise AssertionError('Replayed a consumed grant')
            records = sample(witness)
            if records != ([('tcp', encode(issued), True)] if ok else []):
                raise AssertionError((mode, kind, len(records)))
            totals.setdefault('current' if ok else 'denied', Counter()).update(
                attempts=1, captured=len(records))
            if ok:
                totals.setdefault('replay', Counter()).update(attempts=1, captured=0)
        lost = dict(approved, room='lost', drop_ack=True)
        gate.authorize(lost)
        line = attempt('submit', encode(lost))
        try:
            gate.submit(line, lambda: True)
        except Unconfirmed:
            pass
        else:
            raise AssertionError('Missing acknowledgement treated as conclusive')
        gate.authorize(lost)
        if gate.submit(line, lambda: True) or sample(witness) != [('tcp', encode(lost), True)]:
            raise AssertionError('Expected one delivery after reply loss and retry')
        totals.setdefault('lost_ack', Counter()).update(unknown=1, arrivals=1, duplicates=0)
    print(mode, {k: dict(v) for k, v in sorted(totals.items())}, flush=True)


def desktop(attempt, gate, witness):
    """Route the fake provider's synthetic prompt through the guest and broker."""
    counts = Counter()

    def relay(room, actor, grant, body, current, connected=None, revalidate=False):
        fields = dict(room=room, actor=actor, turn=grant, grant=grant,
                      text=body.decode(), target='mock')
        gate.authorize(fields)
        line = attempt('submit', encode(fields))
        try:
            ok = gate.submit(line, current, connected, revalidate)
        except (OSError, ValueError) as exc:
            # The test server translates provider errors to HTTP 400. Do not
            # confuse that with a successful Stop in a timing trial.
            raise AssertionError('Fixture transport failed') from exc
        expected = [('tcp', encode(fields), True)] if ok else []
        if revalidate and not ok and gate.cancelled_port is None:
            raise AssertionError('Missing connected cancellation')
        records = sample(witness, gate.cancelled_port)
        if records != expected:
            raise AssertionError(('Unexpected receiver contents', ok, revalidate,
                                  [(kind, len(data), accepted) for kind, data, accepted in records]))
        counts['sent' if ok else 'blocked'] += 1
        return ok

    pair_trial.main(relay)
    if counts != Counter(sent=50):
        raise AssertionError(counts)
    print('Chat', counts, flush=True)
    for timing in ('keep', 'handoff', 'connected', 'revalidate', 'late'):
        counts.clear()
        for _ in range(25):
            case = BrowserHTTP()
            try:
                trial(case, 'isolated', timing, None, None, 0, relay)
            finally:
                case.doCleanups()
        if counts != (Counter(blocked=25) if timing in ('handoff', 'revalidate') else Counter(sent=25)):
            raise AssertionError(counts)
        print('Reader', timing, counts, flush=True)


def main():
    verify_limit()
    fake = secrets.token_hex(24).encode() + b' '
    with child(observer, fake) as witness:
        ports = receive(witness)
        for mode in ('baseline', 'job', 'guest'):
            with host(mode, ports) as attempt:
                compare(mode, attempt, Gate(ports[0], fake), witness)
                if mode in ('guest', 'baseline'):
                    desktop(attempt, Gate(ports[0], fake), witness)
            if sample(witness):
                raise AssertionError('Late delivery')


if __name__ == '__main__':
    main()
