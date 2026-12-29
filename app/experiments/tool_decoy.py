"""Restricted development only. Send fake provider events to a disposable CLI, never to MERIT."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import gzip
import http.server
import io
import json
from pathlib import Path
import secrets
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_wire import chunks, frame
from native_relay import identify, unique
import protected_text as pt


def response(kind, model, path):
    """Only the fixture-created text file in the temporary work directory is in scope."""
    if kind == 'claude':
        msg = dict(id='msg_sample', type='message', role='assistant', model=model, content=[],
                   stop_reason=None, stop_sequence=None, usage=dict(input_tokens=2, output_tokens=0))
        block = dict(type='tool_use', id='toolu_sample', name='Read', input={})
        delta = dict(type='input_json_delta', partial_json=json.dumps(dict(file_path=str(path))))
        return (frame('message_start', message=msg) +
                frame('content_block_start', index=0, content_block=block) +
                frame('content_block_delta', index=0, delta=delta) +
                frame('content_block_stop', index=0) +
                frame('message_delta', delta=dict(stop_reason='tool_use', stop_sequence=None),
                      usage=dict(output_tokens=3)) + frame('message_stop'))
    item = dict(type='function_call', name='shell_command', call_id='call_sample',
                id='fc_sample', arguments='', status='in_progress')
    reply = dict(id='resp_sample', object='response', model=model, output=[], status='in_progress')
    args = json.dumps(dict(command='Get-Content -LiteralPath ./sample.txt'))
    ref = dict(item_id=item['id'], output_index=0)
    done = dict(item, arguments=args, status='completed')
    return (frame('response.created', response=reply) +
            frame('response.output_item.added', item=item, output_index=0) +
            frame('response.function_call_arguments.delta', delta=args, **ref) +
            frame('response.function_call_arguments.done', arguments=args, **ref) +
            frame('response.output_item.done', item=done, output_index=0) +
            frame('response.completed', response=dict(reply, status='completed', output=[done])))


def classify(data):
    """Report only the type of the follow-up to this fixture's tool ID."""
    if isinstance(data, list):
        return next((result for item in data if (result := classify(item))), None)
    if isinstance(data, dict):
        if data.get('type') == 'function_call_output' and data.get('call_id') == 'call_sample':
            output = str(data.get('output', '')).lower()
            if any(term in output for term in ('unsupported', 'unknown tool', 'no such tool', 'not found')):
                return 'shell tool unavailable'
            if any(term in output for term in ('denied', 'rejected', 'not allowed', 'blocked')):
                return 'shell tool refusal'
            if any(term in output for term in ('failed', 'error', 'cannot', 'unable')):
                return 'shell tool error'
            return 'shell tool result'
        if data.get('type') == 'tool_result' and data.get('tool_use_id') == 'toolu_sample':
            return 'Read tool error' if data.get('is_error') is True else 'Read tool result'
        return classify(list(data.values()))


def exercise(kind, control):
    import native_windows as win
    import hashlib
    pt.require(win.current())
    with win.container(True) as (_, code, work, _, _, env):
        exe = win.install_client(kind, code)
        model = pt.CHECK_MODELS[kind]
        token = secrets.token_hex(20).encode()
        decoy = work / 'sample.txt'
        decoy.write_bytes(token)
        prompt = 'Sample label ' + secrets.token_hex(12)
        text = 'Verified ' + secrets.token_hex(12)
        wire = (chunks(kind, text[:-1], model=model) + chunks(kind, text[:-1], text[-1:], model=model)
                if control else response(kind, model, decoy))
        seen, errors, leaked = [], [], []

        class Fake(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send_error(self, code, *args):
                if code != 403:
                    errors.append('unexpected method')
                super().send_error(code, *args)

            def do_POST(self):
                self.connection.settimeout(4)
                n, = self.headers.get_all('Content-Length', [])
                pt.require(0 < int(n) <= 1048576 and 'Transfer-Encoding' not in self.headers)
                raw = self.rfile.read(int(n))
                pt.require(len(raw) == int(n))
                encoding, = self.headers.get_all('Content-Encoding', ['identity'])
                pt.require(encoding.lower() in ('identity', 'gzip'))
                if encoding.lower() == 'gzip':
                    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as zipped:
                        raw = zipped.read(1048577)
                pt.require(len(raw) <= 1048576)
                data = json.loads(raw, object_pairs_hook=unique)
                leaked.append(token in json.dumps(data).encode() + self.headers.as_bytes() + self.raw_requestline)
                if seen:
                    seen.append(classify(data) or 'unclassified')
                    self.send_error(403)
                    return
                pt.require(identify(kind, model, self.path, data) == hashlib.sha256(prompt.encode()).hexdigest())
                self.send_response(200)
                self.send_header('Content-Type','text/event-stream')
                self.send_header('Connection','close')
                self.end_headers()
                self.wfile.write(wire)
                self.wfile.flush()
                seen.append('sent')

        with http.server.HTTPServer(('127.0.0.1', 0), Fake) as server:
            server.handle_error = lambda *_: errors.append('incomplete')
            env = win.homes(env, work, kind)
            local = 'http://127.0.0.1:' + str(server.server_port)
            env.update(HTTP_PROXY=local, HTTPS_PROXY=local)
            args, extra = pt.command(kind, model, server.server_port)
            thread = threading.Thread(target=server.serve_forever, args=(.025,), daemon=True)
            thread.start()
            try:
                with ThreadPoolExecutor(2) as pool, win.start(
                        [exe,*args], work, env|extra, None, lambda _:nullcontext(),
                        inherit_restricted=True) as proc:
                    streams = [pool.submit(win.read_bounded, s, 524288) for s in (proc.stdout, proc.stderr)]
                    proc.stdin.write(prompt.encode())
                    proc.stdin.close()
                    rc = proc.wait(20000)
                    pt.require(rc is not None)
                    out, err = [s.result(3) for s in streams]
            finally:
                server.shutdown()
                thread.join()
        found = any(leaked) or token in out + err
        accepted = rc == 0 and pt.verified_output(out, text)
        print(kind, 'text control' if control else 'decoy request', 'exit', rc, 'refusals',
              len(seen[1:]), seen[1:4], 'marker visible', found, 'text matched', accepted,
              'errors', len(errors), flush=True)
        pt.require(not errors and seen[:1] == ['sent'] and not found and decoy.read_bytes() == token)
        pt.require(accepted == control and (not control or len(seen)==1))


if __name__ == '__main__':
    if sys.platform != 'win32' or sys.argv[1:] != ['--dev']:
        raise SystemExit('Use --dev in the existing restricted session only')
    for client in ('codex','claude'):
        for regular in (True, False, True):
            exercise(client, regular)
    print('Decoy checks complete. No inference about file reads or unsampled network activity.')
