"""Disposable E1 ingress. Only the validated synthetic marker may cross the control pipe."""
import http.server
import gzip
import io
from collections import Counter
from contextlib import contextmanager
import json
import re
import socketserver
import sys
import threading
from urllib.parse import urlsplit


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def emit(**event):
    print(json.dumps(event), flush=True)


def commands(name, base, marker, *, no_plugins=False, reject_port=None):
    require(re.fullmatch(r'http://127\.0\.0\.1:[1-9][0-9]{0,4}', base), 'Nonlocal gateway')
    require(re.fullmatch('E1-[0-9a-f]{24}', marker), 'Unexpected prompt')
    require(name == 'codex' or not no_plugins, 'Codex plugin comparison only')
    require(reject_port is None or name in ('codex','agy'), 'Unsupported comparison')
    env = dict(NO_PROXY='127.0.0.1', HTTP_PROXY='http://127.0.0.1:1', HTTPS_PROXY='http://127.0.0.1:1',
               NO_COLOR='1', DISABLE_AUTOUPDATER='1')
    if reject_port is not None:
        require(type(reject_port) is int and 1024 <= reject_port <= 65535 and
                reject_port != int(base.split(':')[-1]), 'Invalid diagnostic port')
        env['HTTP_PROXY'] = env['HTTPS_PROXY'] = 'http://127.0.0.1:' + str(reject_port)
    if name == 'codex':
        args = ['exec', '--ephemeral', '--ignore-user-config', '--ignore-rules',
                '--skip-git-repo-check', '--sandbox', 'read-only', '-m', 'gpt-5.4',
                '-c', 'model_provider="fixture"', '-c', 'model_providers.fixture={name="Fixture",'
                f'base_url="{base}/v1",wire_api="responses",request_max_retries=1,stream_max_retries=1}}',
                '-c', 'analytics.enabled=false', '-c', 'check_for_update_on_startup=false', marker]
        if no_plugins:
            args[-1:-1] = ['-c', 'features.plugins=false']
    elif name == 'agy':
        env.update(GOOGLE_GEMINI_BASE_URL=base, GEMINI_API_KEY='fixture')
        args = ['--print', marker, '--disable-slash-commands']
    else:
        require(name == 'claude', 'Unsupported client')
        env.update(CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', ANTHROPIC_API_KEY='fixture',
                   ANTHROPIC_BASE_URL=base)
        args = ['-p', marker, '--bare', '--restricted', '--tools', '', '--no-session-persistence',
                '--model', 'claude-sonnet-4-6', '--system-prompt', 'Echo the fixture result.']
    return args, env


AGY_PATH = '/v1beta/models/gemini-3.1-pro-preview:streamGenerateContent?alt=sse'


def gemini_route(path):
    return re.fullmatch(r'/v1(?:beta)?/models/gemini-[A-Za-z0-9.-]{1,72}:streamGenerateContent\?alt=sse', path)


def exact(name, marker, path, data, *, expected_path=AGY_PATH):
    codex = name == 'codex'
    expected = '/v1/responses' if codex else '/v1/messages'
    url = urlsplit(path)
    if name == 'agy':
        require(gemini_route(path) and path == expected_path, 'Unexpected Gemini route')
        messages = data['contents']
        require(messages and messages[-1]['role'] == 'user', 'Unexpected Gemini input')
        parts = [part['text'] for part in messages[-1]['parts'] if 'text' in part]
        full = '\n'.join(parts).replace('\r\n','\n')
        if full != marker:
            require(full.count('<USER_REQUEST>') == full.count('</USER_REQUEST>') == 1,
                    'Unexpected Gemini wrapper')
            task, end, _ = full.partition('<USER_REQUEST>')[2].partition('</USER_REQUEST>')
            require(end and task.strip() == marker, 'Unexpected Gemini task')
        require(json.dumps(messages).count(marker) == 1, 'Unexpected Gemini task')
        return marker
    require(url.path == expected and not url.netloc and not url.fragment and
            url.query in ('', 'beta=true'), 'Unexpected destination')
    require(data['stream'] is True and data['model'] == ('gpt-5.4' if codex else 'claude-sonnet-4-6'),
            'Wrong model or format')
    messages = data['input' if codex else 'messages']
    require(isinstance(messages, list) and messages[-1]['role'] == 'user', 'Expected user message')
    content = messages[-1]['content']
    if isinstance(content, list):
        require(len(content) == 1 and content[0]['type'] == ('input_text' if codex else 'text'),
                'Additional input')
        content = content[0]['text']
    require(content == marker, 'Different synthetic turn')
    return content


def frame(kind, **data):
    return ('event: ' + kind + '\ndata: ' + json.dumps(dict(type=kind, **data)) + '\n\n').encode()


def chunks(name, first, last=None):
    if name == 'agy':
        item = dict(index=0, content=dict(role='model', parts=[dict(text=last or first)]))
        if last:
            item['finishReason'] = 'STOP'
        return ('data: ' + json.dumps(dict(candidates=[item])) + '\n\n').encode()
    if name == 'claude':
        if last is None:
            msg = dict(id='msg_lab', type='message', role='assistant', model='claude-sonnet-4-6',
                       content=[], stop_reason=None, stop_sequence=None, usage=dict(input_tokens=3, output_tokens=0))
            return (frame('message_start', message=msg) +
                    frame('content_block_start', index=0, content_block=dict(type='text', text='')) +
                    frame('content_block_delta', index=0, delta=dict(type='text_delta', text=first)))
        return (frame('content_block_delta', index=0, delta=dict(type='text_delta', text=last)) +
                frame('content_block_stop', index=0) +
                frame('message_delta', delta=dict(stop_reason='end_turn', stop_sequence=None),
                      usage=dict(output_tokens=4)) + frame('message_stop'))
    ref = dict(item_id='msg_lab', output_index=0, content_index=0)
    item = dict(id='msg_lab', type='message', role='assistant', content=[], status='in_progress')
    response = dict(id='resp_lab', object='response', model='gpt-5.4', status='in_progress', output=[])
    part = dict(type='output_text', text='', annotations=[])
    if last is None:
        return (frame('response.created', response=response) +
                frame('response.output_item.added', item=item, output_index=0) +
                frame('response.content_part.added', part=part, **ref) +
                frame('response.output_text.delta', delta=first, **ref))
    part.update(text=first + last)
    item.update(content=[part], status='completed')
    response.update(status='completed', output=[item])
    return (frame('response.output_text.delta', delta=last, **ref) +
            frame('response.output_text.done', text=first + last, **ref) +
            frame('response.content_part.done', part=part, **ref) +
            frame('response.output_item.done', item=item, output_index=0) +
            frame('response.completed', response=response))


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(8)
        self.server.connections += 1

    def do_POST(self):
        s = self.server
        n = int(self.headers['Content-Length'])
        require(0 < n <= 1048576 and len(self.headers.get_all('Content-Length')) == 1 and
                not self.headers.get('Transfer-Encoding'), 'Bad framing')
        raw = self.rfile.read(n)
        require(len(raw) == n, 'Truncated request')
        encoding = self.headers.get('Content-Encoding', 'identity').lower()
        require(encoding in ('identity', 'gzip'), 'Unsupported request compression')
        if encoding == 'gzip':
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
                raw = compressed.read(1048577)
            require(len(raw) <= 1048576, 'Oversized expanded request')
        data = json.loads(raw)
        if s.name == 'agy' and s.route is None:
            # Isolated default-model calibration. No provider receives this request.
            require(s.calibrate and gemini_route(self.path), 'Unexpected Gemini route')
            s.route = self.path
        challenge = s.marker
        if challenge is None:
            # The Windows relay learns the challenge only from the requesting CLI.
            found = set(re.findall(r'E1-[0-9a-f]{24}', json.dumps(data)))
            require(len(found) == 1, 'Missing or ambiguous challenge')
            challenge = found.pop()
        marker = exact(s.name, challenge, self.path, data, expected_path=s.route)
        s.requests += 1
        s.size += n
        if s.requests > 1:
            self.send_error(403)
            s.denied_retries += 1
            return
        emit(at='queued', marker=marker, size=n, route=self.path if s.marker is None else s.route)
        grant = json.loads(input())
        if grant == {'deny': True} or s.calibrate:
            self.send_error(403)
            emit(at='denied')
            return
        first = grant['first']
        require(re.fullmatch('BEGIN[0-9a-f]{16}', first), 'Bad first frame')
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(chunks(s.name, first))
        self.wfile.flush()
        emit(at='streaming')
        end = json.loads(input())
        if end == {'deny': True}:
            emit(at='cut')
            return
        last = end['last']
        require(re.fullmatch('END[0-9a-f]{16}', last), 'Bad last frame')
        self.wfile.write(chunks(s.name, first, last))
        self.wfile.flush()
        emit(at='complete')


class Reject(socketserver.StreamRequestHandler):
    """Refuse every request locally. Classify only known CONNECT authorities."""
    timeout = 2

    def handle(self):
        method, target = (self.rfile.readline(512).split() + [b'', b''])[:2]
        key = 'other-method'
        if method == b'CONNECT':
            key = {b'chatgpt.com:443': 'chatgpt', b'api.github.com:443': 'github-api',
                   b'play.googleapis.com:443': 'play-api'}.get(
                target.lower(), 'other-connect')
        self.server.counts[key] += 1
        self.wfile.write(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')


@contextmanager
def rejector(enabled):
    if not enabled:
        yield None
        return
    with socketserver.TCPServer(('127.0.0.1', 0), Reject) as server:
        server.counts = Counter()
        def fail(*_):
            server.counts['incomplete'] += 1
        server.handle_error = fail
        thread = threading.Thread(target=server.serve_forever, args=(.025,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def gateway():
    config = json.loads(input())
    with http.server.HTTPServer(('127.0.0.1', 0), Handler) as s, rejector(config.get('diagnostic')) as sink:
        s.name, s.marker = config['name'], config['marker']
        s.calibrate = config.get('calibrate', False)
        s.route = None if s.calibrate else config.get('route', AGY_PATH)
        s.connections = s.requests = s.size = s.denied_retries = 0
        def error(*_):
            exc = sys.exc_info()[1]
            reason = str(exc) if type(exc) is RuntimeError else type(exc).__name__
            emit(at='invalid', reason=reason[:80])
        s.handle_error = error
        emit(port=s.server_port, reject_port=sink.server_address[1] if sink else None)
        # Only the handler reads commands until the first request is resolved.
        s.timeout = 30
        s.handle_request()
        if not s.requests:
            return
        reader = threading.Thread(target=s.serve_forever, args=(.025,), daemon=True)
        reader.start()
        require(json.loads(input()) == {'end': True}, 'Unexpected control')
        s.shutdown()
        reader.join()
    emit(requests=s.requests, connections=s.connections, size=s.size, denied_retries=s.denied_retries,
         refused=dict(sink.counts) if sink else {})


if __name__ == '__main__':
    gateway()
