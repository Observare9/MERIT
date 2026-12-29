"""Crash and restart only disposable E1 authorities. No real profile or desktop database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
import json
import http.server
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import turn_receipt as receipt
from turn_ledger import Ledger, fingerprint, scope
from turn_trial import pipe, require, windows_client

CASES = {
    'approved': ('approved', 0),
    'revoked': ('revoked', 0),
    'before-write': ('uncertain', 0),
    'after-delivery': ('uncertain', 1),
    'mid-commit': ('uncertain', 1),
    'completed': ('completed', 1),
    'revoked-in-flight': ('revoked', 1),
}


def request(turn, marker):
    return scope('lab-room', turn, 'agy', 'gemini-3.1-pro-preview', 'local-gemini-fixture', marker)


def event(**fields):
    print(json.dumps(fields), flush=True)


def controller():
    # The supervisor supplies the lab key to each trusted controller over a private pipe.
    cfg = json.loads(input())
    req = request(cfg['case'], cfg['marker'])
    key = bytes.fromhex(cfg['key'])
    with closing(Ledger(Path(cfg['path']), key, create=cfg['new'])) as db:
        if not cfg['new']:
            ticket = tuple(cfg['ticket'])
            state, digest, signed = db.read(*req[:2])
            require(db.approve(req) is None, 'Reopened a used turn ID')
            expected, _ = CASES[cfg['case']]
            require(state == expected, ('Wrong recovery state', state))
            if expected == 'completed':
                require(digest == cfg['digest'] and signed == receipt.tag(key, ticket, digest),
                        'Lost or changed completion')
            else:
                require((digest, signed) == (None, None), 'Uncommitted result persisted')
            # A formerly pending turn cannot later commit, even with authentic output.
            sig = receipt.tag(key, ticket, cfg['digest'])
            require(not db.complete(req, ticket, sig, (0, cfg['digest'])), 'Accepted stale completion')
            if db.claim(req, ticket):
                require(expected == 'approved', 'Replayed old delivery')
                require(db.complete(req, ticket, sig, (0, cfg['digest'])), 'Lost unused approval')
            else:
                require(expected != 'approved', 'Unused grant was lost')
            require(not db.claim(req, ticket), 'Second claim succeeded')
            event(recovered=state)
            return

        ticket = db.approve(req, 600)
        event(ticket=ticket)

        def pause():
            event(paused=cfg['case'])
            input()  # Parent forcibly kills this process. No orderly cleanup is possible here.
            raise RuntimeError('Expected forced termination')

        if cfg['case'] == 'approved':
            pause()
        if cfg['case'] == 'revoked':
            require(db.revoke(req, ticket), 'Failed revoke')
            pause()
        require(db.claim(req, ticket), 'Expected initial claim')
        if cfg['case'] == 'before-write':
            pause()
        event(delivery=cfg['marker'])
        response = json.loads(input())
        if cfg['case'] == 'after-delivery':
            pause()
        if cfg['case'] == 'revoked-in-flight':
            require(db.revoke(req, ticket), 'Failed in-flight revoke')
            pause()
        if cfg['case'] == 'mid-commit':
            # Interrupt after the UPDATE statement and before SQLite executes COMMIT.
            db.db.set_trace_callback(lambda sql: pause() if sql == 'COMMIT' else None)
        require(db.complete(req, ticket, response['receipt'], (0, response['digest'])), 'Lost completion')
        require(cfg['case'] == 'completed', 'Missed crash point')
        pause()


def crash_run(root, case):
    key = secrets.token_bytes(32)
    path = root / 'fixture.sqlite'
    marker = 'E1-' + secrets.token_hex(12)
    digest = fingerprint(secrets.token_hex(14))
    cfg = dict(path=str(path), case=case, new=True, key=key.hex(), marker=marker, digest=digest)
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'TEMP', 'TMP') if k in os.environ}
    with ThreadPoolExecutor(1) as pool, subprocess.Popen(
            [sys.executable, '-I', '-B', '-u', str(HERE/'recovery_checks.py'), '--child'],
            env=env, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        def send(value):
            child.stdin.write(json.dumps(value).encode() + b'\n')
            child.stdin.flush()

        def read():
            return json.loads(pool.submit(child.stdout.readline, 4096).result(8))

        try:
            send(cfg)
            ticket = read()['ticket']
            report = read()
            delivered = 0
            if 'delivery' in report:
                require(report == dict(delivery=marker), 'Wrong delivery')
                delivered += 1
                send(dict(receipt=receipt.tag(key, ticket, digest), digest=digest))
                report = read()
            require(report == dict(paused=case), 'Unexpected kill point')
            child.kill()
            require(child.wait(5) != 0, 'Controller exited normally')
            require(not child.stdout.read(1), 'Unexpected extra delivery')
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(5)
    expected, count = CASES[case]
    require(delivered == count, 'Wrong observed delivery count')
    cfg.update(new=False, ticket=ticket)
    with pipe(HERE/'recovery_checks.py', '--child') as (send, read):
        send(cfg)
        require(read() == dict(recovered=expected), 'Unexpected restart or duplicate delivery')
    with closing(Ledger(path, key)) as again:
        final = 'completed' if case == 'approved' else expected
        require(again.read('lab-room', case)[0] == final, 'Second recovery diverged')
        require(not again.claim(request(case, marker), tuple(ticket)), 'Replay after second recovery')
    require(marker.encode() not in path.read_bytes(), 'Raw prompt persisted')


def windows():
    """Run the real CLI against the mock broker, then reopen the receipt journal."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'results.db'
        key = secrets.token_bytes(32)
        marker = 'E1-' + secrets.token_hex(12)
        for index, mode in enumerate(('allowed', 'cut', 'missing-finish', 'revoked-before-commit', 'fresh')):
            req = request(mode, marker)
            with closing(Ledger(path, key, create=index==0)) as db:
                ticket = db.approve(req)
                with pipe(HERE/'turn_receipt.py', '--broker') as (write, read):
                    write(dict(key=key.hex(), ticket=ticket, marker=marker, mode=mode))
                    with windows_client('agy', read()['port'], marker) as finish:
                        require(read()['marker'] == marker and db.claim(req, ticket), 'Missing approval')
                        write('allow')
                        evidence = read()['receipt']
                        status = finish(summarize=receipt.client_summary)
                if mode == 'revoked-before-commit':
                    require(db.revoke(req, ticket), 'Revocation missing')
                ok = db.complete(req, ticket, evidence, status)
                require(ok == (mode in ('allowed','fresh')), 'Wrong receipt decision')
            with closing(Ledger(path, key)) as db:
                state = db.read(*req[:2])[0]
                expected = 'completed' if ok else 'revoked' if mode == 'revoked-before-commit' else 'uncertain'
                require(state == expected and not db.claim(req, ticket), 'Wrong recovery')
                print('agy', mode, 'exit', status[0], 'restored', state, 'replay blocked', flush=True)


class Checks(unittest.TestCase):
    def test_model_reuse_via_mock_ollama(self):
        # Use the actual MERIT discovery and local chat client against a synthetic HTTP service.
        sys.path.insert(0, str(HERE.parent))
        import consult
        names = ['deepseek-r1:8b', 'second-fixture:1b']
        tags = [dict(name=n, size=20, digest=fingerprint(n)) for n in names]
        tags.append(dict(name='remote-fixture', size=10, digest='a'*64, remote_host='remote.invalid'))
        arrived = []

        class Local(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == '/api/status':
                    result = dict(cloud=dict(disabled=self.server.offline))
                elif self.path == '/api/tags':
                    result = dict(models=tags)
                else:
                    obj = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                    if self.path == '/api/show':
                        result = dict(capabilities=['completion'], model_info=dict(family='fixture'))
                    elif self.path == '/api/chat':
                        arrived.append(obj['model'])
                        result = dict(model=obj['model'], done=True, done_reason='stop',
                                      message=dict(content='synthetic local reply'))
                    else:
                        self.send_error(404)
                        return
                payload = json.dumps(result).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_POST = do_GET

        with http.server.HTTPServer(('127.0.0.1',0), Local) as service:
            service.offline = True
            token = consult.local_engine.port.set(service.server_port)
            thread = threading.Thread(target=service.serve_forever, args=(.02,), daemon=True)
            thread.start()
            try:
                with patch.object(consult,'_configured',return_value={}):
                    found = consult.discover(with_ollama=True)
                self.assertEqual(set(found), {'ollama:'+n for n in names})
                for name in names:
                    provider = 'ollama:'+name
                    reply = consult.ask(provider,found[provider],'Synthetic onboarding trial')
                    self.assertEqual(reply[2], 'synthetic local reply')
                    self.assertEqual(reply[3]['actual_model'], name)
                provider = 'ollama:'+names[0]
                tags[0]['digest'] = 'e'*64
                with self.assertRaises(ValueError):
                    consult.ask(provider,found[provider],'Changed model')
                tags[0]['digest'] = fingerprint(names[0])
                service.offline = False
                with self.assertRaises(ValueError):
                    consult.ask(provider,found[provider],'Cloud condition changed')
                self.assertEqual(arrived, names)
            finally:
                consult.local_engine.port.reset(token)
                service.shutdown()
                thread.join()

    def test_crashes(self):
        for case in CASES:
            with self.subTest(point=case), tempfile.TemporaryDirectory() as root:
                crash_run(Path(root), case)

    def test_identity_scope_and_supersession(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'test.db'
            key = secrets.token_bytes(32)
            req = request('task', 'synthetic')
            with closing(Ledger(path, key, create=True)) as old:
                ticket = old.approve(req)
                with closing(Ledger(path, key)) as db:
                    with self.assertRaises(RuntimeError):
                        old.claim(req, ticket)
                    for i in range(len(req)):
                        changed = list(req)
                        changed[i] += 'x'
                        self.assertFalse(db.claim(tuple(changed),ticket))
                    self.assertTrue(db.claim(req,ticket))
                    self.assertFalse(db.claim(req,ticket))
                    self.assertTrue(db.revoke(req,ticket))
                    self.assertFalse(db.claim(req,ticket))

    def test_expiration_and_rollback(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'test.db'
            key = secrets.token_bytes(32)
            for i, end in enumerate((110,95)):
                req = request(str(i),'test')
                with closing(Ledger(path,key,create=not i,clock=lambda:100+i*20)) as db:
                    t = db.approve(req,10)
                with closing(Ledger(path,key,clock=lambda:end)) as db:
                    self.assertFalse(db.claim(req,t))
                    self.assertEqual(db.read(*req[:2])[0], 'expired')

    def test_bad_completion_and_wrong_key(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'test.db'
            key = secrets.token_bytes(32)
            req = request('slot','fixture')
            with closing(Ledger(path,key,create=True)) as db:
                t = db.approve(req)
                self.assertTrue(db.claim(req,t))
                d = fingerprint('answer')
                sig = receipt.tag(key,t,d)
                self.assertFalse(db.complete(req,t,sig,(0,fingerprint('changed'))))
                self.assertFalse(db.complete(req,t,sig,(1,d)))
                self.assertTrue(db.complete(req,t,sig,(0,d)))
                self.assertFalse(db.complete(req,t,sig,(0,d)))
            with self.assertRaises(RuntimeError):
                Ledger(path,secrets.token_bytes(32))
            with closing(sqlite3.connect(path)) as db:
                db.execute("UPDATE turns SET digest=?", (fingerprint('wrong'),))
                db.commit()
            with self.assertRaises(RuntimeError):
                Ledger(path,key)

    def test_no_implicit_new_file_on_restart(self):
        with tempfile.TemporaryDirectory() as root, self.assertRaises(sqlite3.OperationalError):
            Ledger(Path(root)/'absent.db',secrets.token_bytes(32))


if __name__ == '__main__':
    if sys.argv[1:] == ['--child']:
        controller()
    elif sys.argv[1:] == ['--windows']:
        windows()
    else:
        unittest.main(verbosity=2)
