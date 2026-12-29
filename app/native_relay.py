"""Single-turn Windows relay. No provider, account, journal or arbitrary forwarding."""
import gzip
import hashlib
import http.server
import io
import json
from pathlib import Path
import sys
import threading

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from native_wire import chunks


def emit(record):
    print(json.dumps(record,ensure_ascii=True),flush=True)


def unique(pairs):
    fields=dict(pairs)
    if len(fields)!=len(pairs):
        raise ValueError('Ambiguous request')
    return fields


def identify(kind, model, path, body):
    if kind not in ('codex','claude'):
        raise ValueError('Unknown client')
    codex = kind == 'codex'
    routes = ('/v1/responses',) if codex else ('/v1/messages','/v1/messages?beta=true')
    if path not in routes or body['model'] != model or body['stream'] is not True:
        raise ValueError('Route changed')
    last = body['input' if codex else 'messages'][-1]
    content = last['content']
    if isinstance(content,list):
        part, = content
        if part['type'] != ('input_text' if codex else 'text'):
            raise ValueError('Unexpected content')
        content = part['text']
    if last['role'] != 'user' or not isinstance(content,str) or not 0 < len(content) <= 12000:
        raise ValueError('Expected one text turn')
    # No client headers, tools, internal prompts or target URLs cross the pipe.
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        s = self.server
        self.connection.settimeout(10)
        size, = self.headers.get_all('Content-Length',[])
        n = int(size)
        if not 0 < n <= 1048576 or self.headers.get_all('Transfer-Encoding'):
            raise ValueError('Bad request framing')
        data = self.rfile.read(n)
        if len(data) != n:
            raise ValueError('Short request')
        encoding, = self.headers.get_all('Content-Encoding',['identity'])
        encoding = encoding.lower()
        if encoding=='gzip':
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(1048577)
        elif encoding!='identity':
            raise ValueError('Unsupported encoding')
        if len(data)>1048576:
            raise ValueError('Oversized request')
        digest = identify(s.kind,s.model,self.path,json.loads(data,object_pairs_hook=unique))
        emit({'digest':digest, 'request_bytes':n})
        result = json.loads(input())
        if set(result) != {'text'} or not result['text']:
            self.send_error(403)
            return
        # Only render the broker's already completed text. Never relay tool calls.
        answer = result['text']
        first, last = answer[:-1],answer[-1:]
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.send_header('Connection','close')
        self.end_headers()
        wire = chunks(s.kind,first,model=s.model) + chunks(s.kind,first,last,model=s.model)
        self.wfile.write(wire)
        self.wfile.flush()
        emit({'finished':True, 'response_bytes':len(wire), 'digest':hashlib.sha256(wire).hexdigest()})


def main():
    config = json.loads(input())
    with http.server.HTTPServer(('127.0.0.1',0),Handler) as s:
        s.kind, s.model = config['kind'], config['model']
        s.timeout = 30
        s.handle_error = lambda *_: emit({'invalid':True})
        emit({'port':s.server_port})
        s.handle_request()


if __name__=='__main__':
    main()
