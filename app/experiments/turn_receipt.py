"""E1 text-only Gemini completion receipt fixture, separate from the production desktop."""
import hashlib
import hmac
import http.server
import json
from pathlib import Path
import secrets
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from turn_gate import chunks, emit, exact, require
from turn_trial import Permission, pipe, windows_client


def tag(key, ticket, digest):
    data = json.dumps(['merit-e1-text-v1', *ticket, 'STOP', digest], separators=(',', ':')).encode()
    return hmac.digest(key, data, 'sha256').hex()


def terminal_digest(frames):
    """Only the single-candidate, text-only SSE subset produced by this fixture."""
    body = hashlib.sha256()
    finished = False
    for raw in frames:
        if finished or not raw.startswith(b'data: ') or not raw.endswith(b'\n\n'):
            return None
        try:
            event = json.loads(raw[6:-2])
            candidate, = event['candidates']
            content = candidate['content']
            part, = content['parts']
            if (set(event) != {'candidates'} or candidate['index'] != 0 or content['role'] != 'model'
                    or set(part) != {'text'} or not isinstance(part['text'], str) or not part['text']):
                return None
            if 'finishReason' in candidate:
                if candidate['finishReason'] != 'STOP':
                    return None
                finished = True
            body.update(part['text'].encode())
        except (KeyError, TypeError, ValueError, UnicodeError):
            return None
    return body.hexdigest() if finished else None


def client_summary(rc, out):
    # The print CLI appends one line ending. Never strip other whitespace or expose raw output.
    normalized = out.removesuffix(b'\r\n') if out.endswith(b'\r\n') else out.removesuffix(b'\n')
    return rc, hashlib.sha256(normalized).hexdigest()


def accept(permission, key, ticket, receipt, status):
    rc, digest = status
    if (rc != 0 or not isinstance(receipt, str) or not receipt.isascii()
            or not hmac.compare_digest(tag(key, ticket, digest), receipt)
            or permission.current != ticket or not permission.claimed):
        return False
    permission.stop()
    return True


class Broker(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.connection.settimeout(6)
        lengths = self.headers.get_all('Content-Length', [])
        require(len(lengths) == 1 and not self.headers.get('Transfer-Encoding'), 'Invalid framing')
        length = int(lengths[0])
        require(0 < length <= 1048576, 'Invalid request size')
        service = self.server
        marker = exact('agy', service.marker, self.path, json.loads(self.rfile.read(length)))
        emit(marker=marker)
        require(json.loads(input()) == 'allow', 'Delivery not authorized')
        # The fake provider creates both fragments here. The verifier never receives the answer.
        start = 'Sample ' + secrets.token_hex(6)
        end = ' ' + secrets.token_hex(8) + '.'
        frames = [chunks('agy', start)]
        if service.mode == 'missing-finish':
            frames.append(chunks('agy', end))
        elif service.mode != 'cut':
            frames.append(chunks('agy', start, end))
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Connection', 'close')
        self.end_headers()
        for frame in frames:
            self.wfile.write(frame)
            self.wfile.flush()
        digest = terminal_digest(frames)
        emit(receipt=tag(service.key, service.ticket, digest) if digest else None)


def broker():
    config = json.loads(input())
    with http.server.HTTPServer(('127.0.0.1', 0), Broker) as server:
        server.key = bytes.fromhex(config['key'])
        server.ticket = config['ticket']
        server.marker = config.get('marker', server.ticket[1])
        if 'marker' in config:
            require(hashlib.sha256(server.marker.encode()).hexdigest() == server.ticket[1],
                    'Unapproved request digest')
        server.mode = config['mode']
        server.timeout = 25
        server.handle_error = lambda *_: emit(error='broker failure')
        emit(port=server.server_port)
        server.handle_request()


def run():
    marker = 'E1-' + secrets.token_hex(12)
    permission = Permission()
    key = secrets.token_bytes(32)
    for mode in ('allowed', 'cut', 'missing-finish', 'revoked-before-commit', 'fresh'):
        ticket = permission.issue('agy', marker)
        with pipe(Path(__file__).resolve(), '--broker') as (write, read):
            write(dict(key=key.hex(), ticket=ticket, mode=mode))
            with windows_client('agy', read()['port'], marker) as finish:
                require(permission.forward(ticket, read()['marker'], lambda _: write('allow')),
                        'Invalid request')
                receipt = read()['receipt']
                status = finish(summarize=client_summary)
        if mode == 'revoked-before-commit':
            permission.stop()
            permission.issue('agy', marker)
        accepted = accept(permission, key, ticket, receipt, status)
        print(mode, 'exit', status[0], 'receipt', bool(receipt), 'accepted', accepted, flush=True)
        require(bool(receipt) == (mode not in ('cut', 'missing-finish')), 'Bad terminal evidence')
        require(accepted == (mode in ('allowed', 'fresh')), 'Wrong acceptance')
        require(not accept(permission, key, ticket, receipt, status), 'Replay accepted')


if __name__ == '__main__':
    if sys.argv[1:] == ['--broker']:
        broker()
    elif sys.argv[1:] == ['--windows']:
        run()
    else:
        raise SystemExit('Run --windows from the contained development session.')
