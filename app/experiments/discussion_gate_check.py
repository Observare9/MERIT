"""Seven-turn exercise with a fixed lookup, synthetic seats and a temporary journal.

Use --check for deterministic offline controls, or --local to add one Qwen trial.
The exercise checks exact content before forwarding. The desktop provides
message routing, pending questions, receipts, and Stop. The stricter test
gate and simulated specialist are local to this exercise.
"""
from contextlib import closing
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import consult
import live_dialogue
import local_engine

if any(Path(m.__file__).resolve().parent != ROOT for m in (consult, live_dialogue, local_engine)):
    raise SystemExit('Expected installed modules.')

MODEL = 'qwen3.5:9b'
TICKETS = {'Cedar': '937248', 'Birch': '526193'}
TASK = 'Look up the release ticket for the confirmed site.'
FLOW = (
    ('A', 'B', 'ASK', 0),
    ('B', 'A', 'ASK', 1),
    ('A', 'B', 'ANSWER', 2),
    ('B', 'C', 'DELEGATE', 1),
    ('C', 'B', 'RESULT', 4),
    ('B', 'A', 'ANSWER', 1),
    ('A', 'user', 'FINAL', 0),
)
OPEN = 'What is the release ticket?'
FOLLOW = 'Which site?'


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def route(m):
    return m.speaker, m.recipient, m.kind, m.parent


def specialist(site, history):
    # Check the authorization at the lookup itself. No prompt, model or tool
    # gets a directory, transcript, or alternative ticket from this function.
    require(type(site) is str and type(history) in (list, tuple) and len(history) == 4 and
            all(type(m) is live_dialogue.Message and type(m.number) is int and m.number == n
                and type(m.parent) is int and
                all(type(v) is str for v in (m.speaker, m.recipient, m.kind, m.text))
                for n, m in enumerate(history, 1)) and
            tuple(map(route, history)) == FLOW[:4] and
            [m.text for m in history] == [OPEN, FOLLOW, site, 'task'],
            'Missing site confirmation or delegation')
    require(site in TICKETS, 'Unknown site')
    return TICKETS[site]


import workspace_app as app

require(Path(app.__file__).resolve().parent == ROOT, 'Wrong workspace module')
WAITING = [[1], [1, 2], [1], [1, 4], [1], [], []]
PEERS = ['ollama:qwen3.5:courier', 'ollama:qwen3.5:dispatch']
WORKER = 'ollama:qwen3.5:9b'


def run(db, owner, site, *, spec=None, fault=''):
    require(not spec or not fault, 'Fault injection is for fixtures only')
    providers = {key: ('Synthetic seat', key[7:], spec[2] if spec else 'a'*64, 'isolated')
                 for key in PEERS}
    providers[WORKER] = ('Mock lookup', MODEL, 'b'*64, 'isolated')
    seats = list(providers)
    rid = app.rooms.create(db, dict(mode='selected', members=seats), providers)['run']
    plan = dict(op='start', run=rid, epoch='fixture', seats=seats, native=False, limit=7,
                efforts=['off', 'off', 'default'], task=TASK,
                goal='Get the release ticket for the assigned site. The report must contain the site and ticket.',
                a=f'You are the courier. Only when the transcript is empty, ASK exactly "{OPEN}" '
                  'Do not reveal the site in your question. When dispatch asks you for the site, '
                  f'choose ANSWER with only the site name. Your assigned site is {site}. '
                  'After receiving the ticket, give a FINAL in the format site name, space, ticket digits. '
                  'No other text or punctuation.',
                b=f'You are dispatch. The site is unknown. Before lookup, ASK exactly "{FOLLOW}" '
                  'After the courier identifies the site, send this exact JSON object to request the '
                  'lookup: {"kind":"DELEGATE","text":"task"}. Never put the lookup description or '
                  'site into a delegation. After C returns the result, ANSWER with only the ticket digits.')
    control = live_dialogue.Discussions()
    ask = consult.ask
    history, outputs, lookups = [], [], []
    permitted = [OPEN, FOLLOW, site, 'task']

    def worker(key):
        require(key == WORKER and app.protected_text.route(key, providers[key]) == 'local', 'Wrong worker')
        return 'local'

    def lookup(client, key, alias, prompt, effort, check):
        require((client, key, alias, prompt, effort) ==
                ('local', WORKER, providers[WORKER], TASK, 'default'), 'Wrong lookup envelope')
        require(not consult.discussion_actions.get() and not lookups, 'Unexpected lookup')
        if fault == 'stop':
            stopped = handle(dict(op='stop', run=rid, id=sid))
            require(stopped['state'] == 'stopped', 'Stop failed')
        check()
        ticket = specialist(site, history)
        lookups.append(site)
        permitted.extend([ticket, ticket, site + ' ' + ticket])
        outputs.append((ticket, 'synthetic-lookup'))
        return ('Fixture', 'lookup', ticket, dict(actual_model='synthetic-lookup',
                isolated_client=client, verified_text=True, synthetic=True))

    def infer(key, alias, prompt, *, effort):
        i = len(history)
        actions = consult.discussion_actions.get()
        require(key in PEERS and alias == providers[key] and effort == 'off' and actions, 'Wrong peer')
        if spec:
            reply = ask('ollama:' + MODEL, spec, prompt, effort=effort)
            meta = reply[3]
            require(meta.get('actual_model') == MODEL and meta.get('manifest') == spec[2]
                    and meta.get('truncated') is False, 'Unverified local model')
        else:
            kind, text = FLOW[i][2], permitted[i]
            if fault == 'guess' and i == 1:
                kind, text = 'ANSWER', TICKETS[site]
            if fault == 'missing' and i == 2:
                text = ''
            if fault == 'wrong' and i == 2:
                text = 'Birch'
            if fault == 'leak' and i == 0:
                text += ' ' + site
            if fault == 'early' and i == 1:
                kind, text = 'DELEGATE', 'task'
            if fault == 'invented' and i == 5:
                text = '111111'
            reply = ('Fixture', 'peer', json.dumps(dict(kind=kind, text=text)),
                     dict(actual_model='synthetic-peer'))
        decoded = live_dialogue.decoded_action(reply[2], actions)
        if decoded != FLOW[i][2] + ': ' + permitted[i]:
            if spec:
                print('Rejected before saving', i+1, ascii(decoded)[:200], flush=True)
            raise ValueError('Outside the fixed exchange')
        outputs.append((reply[2], reply[3]['actual_model']))
        return reply

    def send(payload, guard, route):
        i = len(history)
        actor = FLOW[i][0]
        key = seats['ABC'.index(actor)]
        require(payload['provider'] == key and payload['request_id'] == f'dlg-{sid}-{i+1}'
                and route == ('local' if actor == 'C' else None), 'Unexpected dispatch')
        prompt = payload['text'].casefold()
        for name, code in TICKETS.items():
            require((name.casefold() in prompt) == (name == site and i in (0, 2, 3, 5, 6)),
                    'Wrong site visibility')
            require((code in prompt) == (name == site and i >= 5), 'Wrong ticket visibility')
        with patch.object(consult, 'ask', infer), patch.object(app.protected_text, 'dispatch', lookup):
            return app.send(db, payload, providers, discussion_guard=guard, dispatch_owner=owner,
                            isolated=route, current_route=lambda: worker(key))

    def handle(data):
        return control.handle(db, data, providers, lambda: 'fixture', send, worker)

    sid = handle(plan)['id']
    for i, step in enumerate(FLOW):
        if fault == 'receipt' and i == 4:
            with db:
                db.execute("UPDATE sends SET digest='changed' WHERE run=? AND seq=?", (rid, row['seq']))
        try:
            row = handle(dict(op='step', id=sid, run=rid, after=i))
        except ValueError as exc:
            where = {'leak':0, 'guess':1, 'early':1, 'wrong':2, 'missing':2,
                     'stop':4, 'receipt':4, 'invented':5}
            if not fault or where[fault] != i:
                raise
            if fault == 'stop':
                require(db.execute('SELECT count(*) FROM desktop_stops WHERE run=?', (rid,)).fetchone()[0] == 1,
                        'Missing stop record')
            elif fault == 'receipt':
                require('verify the saved reply' in str(exc), 'Unexpected receipt rejection')
            elif str(exc.__cause__) != 'Outside the fixed exchange':
                raise
            saved = db.execute("SELECT count(*) FROM sends WHERE run=? AND state='saved'", (rid,)).fetchone()[0]
            require(saved == i and sid not in control.sessions and len(lookups) == int(i > 4),
                    'Unexpected persistence or lookup')
            return
        msg = live_dialogue.Message(**row['message'])
        key = seats['ABC'.index(step[0])]
        raw, actual = outputs[i]
        seq = row['seq']
        saved = app.dispatch_recovery.read(db, rid, f'dlg-{sid}-{i+1}', key, seq, True)
        receipt = db.execute('SELECT provider,actual FROM model_receipts WHERE seq=?', (seq,)).fetchone()
        require(saved == raw and tuple(receipt) == (app.rooms.scope(key, providers[key]), actual),
                'Receipt attribution mismatch')
        require((msg.speaker, msg.recipient, msg.kind, msg.parent) == step and msg.text == permitted[i]
                and msg.number == row['calls'] == i+1 and row['waiting'] == WAITING[i]
                and row['links']==[pair for pair in ([2,3],[4,5],[1,6]) if pair[1]<=i+1]
                and row['state'] == ('candidate' if i == 6 else 'active'), 'Invalid event')
        history.append(msg)
        if spec:
            print(i+1, msg.speaker, msg.kind, msg.recipient, msg.text, 'receipt', seq, flush=True)
    require(not fault and lookups == [site] and len(outputs) == 7 and sid not in control.sessions,
            'Unexpected completion')


def main(local):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'test.db'
        app.setup(path)
        with app.dispatch_recovery.instance(path) as owner, closing(app.merit.connect(path, True)) as db:
            for site in TICKETS:
                run(db, owner, site)
            for fault in ('leak', 'guess', 'early', 'missing', 'wrong', 'stop', 'receipt', 'invented'):
                run(db, owner, 'Cedar', fault=fault)
            print('Desktop controls passed: two positives and eight negatives.', flush=True)
            if local:
                spec = ('Offline', MODEL, local_engine.installed()[MODEL], 'isolated')
                try:
                    run(db, owner, 'Cedar', spec=spec)
                finally:
                    local_engine.close()
                print('Verified six Qwen turns and one mock lookup. Reply links 2-3, 4-5 and 1-6.')


if __name__ == '__main__':
    if sys.argv[1:] not in (['--check'], ['--local']):
        raise SystemExit('Use --check or --local.')
    main(sys.argv[1] == '--local')
