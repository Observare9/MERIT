"""Offline text protocol qualification. No live transport or login."""
from contextlib import closing
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
import secrets
import sys
import tempfile

HERE = Path(__file__).resolve().parent
from model_ledger import Ledger, encode, fingerprint, scope, tag

CASES = ('allowed','queued-stop','stream-stop','fresh')


def require(ok, message):
    if not ok:
        raise RuntimeError(message)

# New compatible IDs only need a catalog entry. No path, command or URL supplied by the caller.
FAMILIES = {
    'deepseek': ('https://api.deepseek.com/chat/completions', ('deepseek-flash', 'deepseek-v4-pro')),
    'gemini': ('https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
               ('gemini-3.1-pro-preview', 'gemini-3.1-flash-lite')),
    'ollama': ('http://127.0.0.1:11434/v1/chat/completions', ('qwen3:8b', 'deepseek-r1:8b')),
}
MODES = (*CASES, 'no-terminal', 'no-done', 'wrong-model', 'truncated', 'tool-turn', 'late-stop')


@dataclass(frozen=True)
class Profile:
    family: str
    model: str
    endpoint: str
    protocol: str = 'chat-completions-text-sse-v1'

    def identity(self):
        files = ('model_profiles.py', 'model_ledger.py')
        pins = [hashlib.sha256((HERE/name).read_bytes()).hexdigest() for name in files]
        return fingerprint(encode([asdict(self), pins]))

    def build(self, prompt):
        require(resolve(self.family, self.model) == self, 'Unreviewed profile')
        require(isinstance(prompt, str) and re.fullmatch(r'E1-[0-9a-f]{24}', prompt), 'Expected synthetic marker')
        if self.family=='gemini':
            return {'contents':[{'role':'user','parts':[{'text':prompt}]}],
                    'generationConfig':{'candidateCount':1,'maxOutputTokens':256}}
        body = {'model':self.model, 'stream':True, 'messages':[{'role':'user','content':prompt}]}
        if self.family == 'deepseek':
            body['thinking'] = {'type':'disabled'}
        return body


def resolve(family, model):
    require(family in FAMILIES and model in FAMILIES[family][1], 'Unknown provider or model')
    if family=='gemini':
        return Profile(family,model,FAMILIES[family][0].format(model=model),'generate-content-text-json-v1')
    return Profile(family, model, FAMILIES[family][0])


def unique(pairs):
    value = dict(pairs)
    require(len(value) == len(pairs), 'Duplicate response field')
    return value


def gemini_reply(profile, frames):
    # A complete JSON document. No SDK, signed-in client, tools or implicit model alias.
    data=bytearray()
    for part in frames:
        require(len(data)+len(part)<=262144,'Oversized response')
        data.extend(part)
    try:
        obj=json.loads(data.decode('utf8'),object_pairs_hook=unique)
    except ValueError:
        raise RuntimeError('Incomplete JSON reply') from None
    require(type(obj) is dict and set(obj)=={'modelVersion','candidates'}
            and obj['modelVersion']==profile.model and type(obj['candidates']) is list
            and len(obj['candidates'])==1,'Unverified response identity')
    item=obj['candidates'][0]
    require(type(item) is dict and set(item)=={'index','content','finishReason'}
            and type(item['index']) is int and item['index']==0
            and item['finishReason']=='STOP','Abnormal finish')
    msg=item['content']
    require(type(msg) is dict and set(msg)=={'role','parts'} and msg['role']=='model'
            and type(msg['parts']) is list and 0<len(msg['parts'])<=256,'Invalid message')
    require(all(type(p) is dict and set(p)=={'text'} and type(p['text']) is str
                for p in msg['parts']),'Expected text only')
    answer=''.join(p['text'] for p in msg['parts'])
    require(answer.strip(),'Empty reply')
    return answer


def parse(profile, frames):
    """Conservative synthetic text subset. Require a normal finish followed by DONE."""
    require(resolve(profile.family,profile.model)==profile,'Unreviewed response profile')
    if profile.family=='gemini':
        return gemini_reply(profile,frames)
    result, stream_id = [], None
    stopped = done = False
    total = 0
    for raw in frames:
        total += len(raw)
        require(total <= 262144 and not done and raw.startswith(b'data: ') and raw.endswith(b'\n\n'),
                'Invalid stream framing')
        if raw == b'data: [DONE]\n\n':
            require(stopped, 'Missing normal finish')
            done = True
            continue
        require(not stopped, 'Data after finish')
        item = json.loads(raw[6:-2].decode('utf-8'), object_pairs_hook=unique)
        require(type(item) is dict and item.get('model') == profile.model and 'error' not in item
                and item.get('object') == 'chat.completion.chunk'
                and type(item.get('id')) is str and 0 < len(item['id']) <= 128,
                'Wrong stream identity')
        if stream_id is None:
            stream_id = item['id']
        require(item['id'] == stream_id and type(item.get('choices')) is list
                and len(item['choices']) == 1, 'Unexpected choices or stream switch')
        choice = item['choices'][0]
        require(type(choice) is dict and type(choice.get('index')) is int and choice['index']==0
                and set(choice) <= {'index','delta','finish_reason','logprobs'}
                and 'finish_reason' in choice and choice['finish_reason'] in (None,'stop'),
                'Abnormal finish')
        delta = choice.get('delta')
        require(type(delta) is dict and set(delta) <= {'content','role'}
                and delta.get('role','assistant') == 'assistant'
                and type(delta.get('content','')) is str, 'Non-text response')
        result.append(delta.get('content',''))
        stopped = choice['finish_reason'] == 'stop'
    text = ''.join(result)
    require(done and text.strip(), 'Missing or incomplete answer')
    return text


def fixture(request, mode, first, last):
    """Generate only local wire-format examples. No model service is contacted."""
    ident = secrets.token_hex(12)
    def frame(text, finish=None, **extra):
        row = dict(id=ident, model=request['model'] if mode!='wrong-model' else 'unexpected',
                   object='chat.completion.chunk',
                   choices=[dict(index=0, delta=dict(content=text,**extra), finish_reason=finish)])
        return b'data: ' + encode(row).encode() + b'\n\n'

    yield frame('', role='assistant')
    yield frame(first)
    yield frame(last, **({'tool_calls':[{}]} if mode=='tool-turn' else {}))
    if mode != 'no-terminal':
        yield frame('', 'length' if mode=='truncated' else 'stop')
    if mode != 'no-done':
        yield b'data: [DONE]\n\n'


def gemini_fixture(profile, request, mode, first, last):
    marker=request['contents'][0]['parts'][0]['text']
    require(profile.build(marker)==request,'Unexpected request body')
    parts=[dict(text=first),dict(text=last)]
    if mode=='tool-turn':
        parts.append(dict(functionCall={}))
    item=dict(index=0,content=dict(role='model',parts=parts))
    if mode!='no-terminal':
        item['finishReason']='MAX_TOKENS' if mode=='truncated' else 'STOP'
    raw=encode(dict(modelVersion='unexpected' if mode=='wrong-model' else profile.model,
                    candidates=[item])).encode()
    # The no-done case drops the closing byte of the document, not an SSE marker.
    if mode=='no-done':
        raw=raw[:-1]
    split=raw.index(first.encode())+len(first)
    yield raw[:1]
    yield raw[1:split]
    yield raw[split:]


def scenario(profile, mode, db, key):
    require(mode in MODES, 'Unknown test scenario')
    prompt = 'E1-' + secrets.token_hex(12)
    spec = scope('fixture', mode, profile.family, profile.model, profile.endpoint, prompt)
    request = profile.build(prompt)
    ok = mode in ('allowed','fresh')
    deliveries = 0
    accepted = False
    first, last = 'first-' + secrets.token_hex(8), ' last-' + secrets.token_hex(8)
    with closing(Ledger(db,key,create=not db.exists())) as book:
        ticket = book.approve(spec)
        require(ticket, 'Missing grant')
        if mode == 'queued-stop':
            require(book.revoke(spec,ticket), 'Failed to revoke pending work')
        if book.claim(spec,ticket):
            deliveries += 1
            require(not book.claim(spec,ticket), 'Duplicate claim')
            frames = (gemini_fixture(profile,request,mode,first,last) if profile.family=='gemini'
                      else fixture(request,mode,first,last))
            prefix = [next(frames),next(frames)]
            if mode == 'stream-stop':
                require(book.revoke(spec,ticket), 'Failed mid-stream Stop')
            # Simulate provider finishing even after Stop. The stale receipt must fail.
            try:
                reply = parse(profile, [*prefix,*frames])
            except RuntimeError:
                if mode not in ('no-terminal','no-done','wrong-model','truncated','tool-turn'):
                    raise
            else:
                require(mode not in ('no-terminal','no-done','wrong-model','truncated','tool-turn'),
                        'Accepted invalid stream')
                proof = tag(key,ticket,fingerprint(first+last))
                if mode == 'late-stop':
                    require(book.revoke(spec,ticket), 'Failed late Stop')
                accepted = book.complete(spec,ticket,proof,(0,fingerprint(reply)))
        require(accepted == ok and deliveries == int(mode!='queued-stop'), 'Wrong delivery or acceptance')
    with closing(Ledger(db,key)) as reopened:
        expected = 'completed' if ok else 'revoked' if mode.endswith('stop') else 'uncertain'
        require(reopened.read(*spec[:2])[0] == expected and not reopened.claim(spec,ticket)
                and reopened.approve(spec) is None, 'Restart or replay mismatch')
    return expected


def qualify(profile):
    key = secrets.token_bytes(32)
    with tempfile.TemporaryDirectory(prefix='E1-model-') as work:
        states = {case:scenario(profile,case,Path(work)/'lab.sqlite',key) for case in MODES}
    return dict(family=profile.family, model=profile.model, profile=profile.identity(), protocol=profile.protocol,
                result='offline-fixtures-only', live_enabled=False, cases=states)


if __name__ == '__main__':
    if sys.argv[1:] == ['--check']:
        choices = [resolve(family,m) for family,(_,models) in FAMILIES.items() for m in models]
    elif len(sys.argv)==4 and sys.argv[1]=='--model':
        choices = [resolve(*sys.argv[2:])]
    else:
        raise SystemExit('Use --check or --model FAMILY MODEL')
    for chosen in choices:
        print(json.dumps(qualify(chosen)))
