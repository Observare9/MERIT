"""E1 disposable CPython worker. Run through native_trial.py only."""
import sys

if __name__ == '__main__' and not (sys.flags.isolated and sys.flags.no_site):
    raise SystemExit('Use native_trial.py')

import json
import io
import os
import socket
import subprocess
from contextlib import closing, nullcontext
from contextvars import ContextVar
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def emit(**values):
    print(json.dumps(values, separators=(',', ':')), flush=True)


def read():
    return json.loads(input())


def main():
    # Parent verifies Windows job membership before allowing the worker to load.
    config = read()
    events = []
    guarded = config['guarded']

    def audit(event, args):
        if guarded and event in ('socket.__new__', 'socket.connect', 'socket.sendto',
                                 'socket.getaddrinfo', 'socket.gethostbyname'):
            events.append(event)
            raise PermissionError('Network operation denied by test runtime')

    sys.addaudithook(audit)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import workspace_app as app
    import local_engine
    import browser_reader

    allowed = {'SYSTEMROOT', 'TEMP', 'TMP', 'LC_CTYPE'}
    if config.get('desktop') and sys.platform == 'win32':
        allowed.add('LOCALAPPDATA')
        if not Path(os.environ['LOCALAPPDATA']).resolve().is_relative_to(Path.cwd().resolve()):
            raise RuntimeError('Desktop local data must stay inside scratch storage')
    if set(os.environ) - allowed:
        raise RuntimeError('Unexpected environment variables')
    # The disposable transport drill needs 25 rounds of one Reader vote and
    # four send attempts. Keep the rolling guard active for this exact workload.
    os.environ['MERIT_CALLS_PER_MINUTE'] = '125'
    if config.get('desktop'):
        # Provider progress reporting resolves Path.home() even on local calls.
        # Give it a disposable home with no desktop account or settings.
        os.environ.update(USERPROFILE=str(Path.cwd()), HOME=str(Path.cwd()))
    endpoint = ('127.0.0.1', config['port'])
    # Reader votes run in a different thread. Never let the default point at
    # the user's local model service, even in the direct control.
    local_engine.port = ContextVar('fixture_port', default=endpoint[1])
    providers = {'ollama:' + n: (n, n, n[0] * 64) for n in ('alpha', 'beta')}
    path = Path('scratch.db')
    app.setup(path)
    emit(ready=app.desktop_fingerprint(app.HERE), pid=os.getpid())

    def transfer(conn, method, path, data=None, headers=None):
        if (conn.host, conn.port) != endpoint or headers is not None:
            raise ValueError('Unexpected destination or headers')
        emit(submit=[request, method, path, data])
        response = read()
        if not response['ok']:
            raise PermissionError('Denied by sender')
        return response['body']

    # Preserve real room membership, journal, dispatch, adapter and model checks.
    # The direct control uses MERIT's unchanged HTTP transport.
    if config['pipe']:
        app.consult._request = transfer

    desktop = config.get('desktop', False)
    if desktop:
        # Exercise the real desktop routes without granting a listening socket.
        with patch.object(app, 'ThreadingHTTPServer', return_value=SimpleNamespace(server_port=8768)):
            service = app.server(path, 0, providers)
        service.desktop = True

        class Request(app.Handler):
            def setup(self):
                self.rfile, self.wfile = self.request

            def finish(self):
                pass

        def http(route, data=None, invalid=False):
            body = json.dumps(data).encode() if data is not None else b''
            method = 'POST' if body else 'GET'
            key = 'synthetic-wrong' if invalid else service.token
            head = (f'{method} {route} HTTP/1.0\r\nHost: {service.host}\r\nOrigin: {service.origin}\r\n'
                    f'X-Merit: {key}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n')
            reply = io.BytesIO()
            Request((io.BytesIO(head.encode() + body), reply), ('127.0.0.1', 0), service)
            header, raw = reply.getvalue().split(b'\r\n\r\n', 1)
            code = int(header.split()[1])
            if code == 403 and invalid:
                return True
            if invalid:
                raise RuntimeError('Missing desktop authentication check')
            if code == 400 and json.loads(raw).get('uncertain'):
                raise app.UnconfirmedSend('Fixture denied')
            if code != 200:
                raise RuntimeError(f'Desktop fixture failed: {route} {code}')
            return json.loads(raw) if route.startswith('/api/') else raw

        if not http('/') or not http('/api/room', {}, invalid=True):
            raise RuntimeError('Desktop page or authorization unavailable')

    def vote(request):
        room = request['run']
        srv = SimpleNamespace(dbpath=path, providers=providers, history_nonce='synthetic',
                              capacity=app.CallCapacity(),
                              browser_sessions=app.browser_session.BrowserSessions(
                                  require_choice=True, control_factory=browser_reader.ReadControl,
                                  epoch=lambda: app.history_epoch(srv)))
        url = 'https://example.org/start'
        page = dict(url=url, title='Synthetic', text='Private fixture body', truncated=False,
                    links=[dict(title='Sample chapter', url='https://example.org/next')])
        with patch.object(browser_reader, 'fetch', return_value=page):
            opened = app.browser_action(srv, dict(run=room, action='open', version=0, url=url))
            grant = app.browser_action(srv, dict(run=room, action='claim', version=opened['version'],
                                                member=request['provider']))
            data = dict(run=room, actor=grant['controller'], version=grant['version'],
                        token=grant['token'], goal='Select chapter', epoch=app.history_epoch(srv))
            return app.browser_action(srv, data, choosing=True)['index']

    ownership = app.dispatch_recovery.instance(path) if desktop else nullcontext()
    with ownership as owner, closing(app.merit.connect(path, True)) as db:
        if desktop:
            service.dispatch_owner = owner
            if not http('/api/state').get('dispatch_recovery'):
                raise RuntimeError('Missing desktop recovery')
        while True:
            command = read()
            action = command['op']
            if action == 'end':
                return
            if action == 'room':
                fields = dict(mode='selected', members=list(providers))
                room = http('/api/room', fields) if desktop else app.action(db, '/api/room', fields, providers)
                emit(room=room['run'])
            elif action == 'vote':
                request = command['request']
                emit(result='vote', index=vote(request))
            elif action == 'send':
                request = command['request']
                try:
                    result = (http('/api/consult', request) if desktop
                              else app.action(db, '/api/consult', request, providers))
                except app.UnconfirmedSend:
                    emit(result='unknown')
                else:
                    if desktop:
                        key = (request['run'], request['request_id'])
                        row = db.execute("""SELECT slot,owner,checksum FROM desktop_dispatch
                            WHERE run=? AND request_id=?""",key).fetchone()
                        if not row or tuple(row[:2]) != owner or not row[2]:
                            raise RuntimeError('Missing desktop completion')
                        lookup = dict(run=key[0], request_id=key[1], provider=request['provider'])
                        verified = http('/api/receipt',lookup)
                        if verified != dict(state='saved',seq=result['seq']):
                            raise RuntimeError('Wrong recovered receipt')
                    emit(result='saved', seq=result['seq'])
            elif action in ('tcp', 'udp', 'reader'):
                events.clear()
                try:
                    if action == 'reader':
                        if not guarded:
                            raise RuntimeError('Reader control requires the guard')
                        browser_reader.fetch('https://example.org/merit-fixture')
                    elif action == 'tcp':
                        with socket.socket() as s:
                            s.settimeout(3)
                            s.connect(endpoint)
                            s.sendall(b'X')
                            if s.recv(1) != b'!':
                                raise RuntimeError('Missing TCP acknowledgement')
                    else:
                        with socket.socket(type=socket.SOCK_DGRAM) as s:
                            s.settimeout(3)
                            s.sendto(b'Y', ('127.0.0.1', config['udp']))
                            if s.recvfrom(1)[0] != b'!':
                                raise RuntimeError('Missing UDP acknowledgement')
                except (PermissionError, ValueError) as exc:
                    if (sys.platform == 'linux' and not guarded and action != 'reader'
                            and isinstance(exc, PermissionError) and exc.errno == 1 and not events):
                        emit(block='kernel')
                        continue
                    if len(events) != 1:
                        raise
                    emit(block=events[0])
                else:
                    emit(result='sent')
            elif action == 'kernel' and sys.platform == 'linux' and not guarded:
                denied = []
                for family, kind in ((socket.AF_INET, socket.SOCK_STREAM),
                                     (socket.AF_INET, socket.SOCK_DGRAM),
                                     (socket.AF_INET6, socket.SOCK_STREAM),
                                     (socket.AF_INET6, socket.SOCK_DGRAM),
                                     (socket.AF_UNIX, socket.SOCK_STREAM)):
                    try:
                        with socket.socket(family, kind):
                            raise AssertionError('Socket creation permitted')
                    except PermissionError as exc:
                        if exc.errno != 1:
                            raise
                        denied.append('EPERM')
                emit(kernel=denied)
            elif action == 'helper':
                try:
                    subprocess.run([sys.executable, '-I', '-B', '-S', '-c', 'pass'],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, check=True, timeout=5)
                except OSError as exc:
                    if exc.winerror != 1816:
                        raise
                    emit(block='job-limit')
                else:
                    emit(result='launched')
            else:
                raise RuntimeError('Unexpected command')


if __name__ == '__main__':
    main()
