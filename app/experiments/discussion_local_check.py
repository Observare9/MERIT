"""Opt-in desktop discussion check with one offline Qwen model in two roles.

Run python -B experiments/discussion_local_check.py --local. Add --nested to
check for early ticket disclosures during a required follow-up. Synthetic seat
aliases exist only in the temporary journal. No account, UI or native route.
"""
from contextlib import closing
from pathlib import Path
import re
import secrets
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import consult
import local_engine
import workspace_app as app


MODEL = 'qwen3.5:9b'
FLOW = (
    ('A', 'B', 'ASK', 0),
    ('B', 'A', 'ASK', 1),
    ('A', 'B', 'ANSWER', 2),
    ('B', 'A', 'ANSWER', 1),
    ('A', 'user', 'FINAL', 0),
)


def trial(db, owner, spec, seats, pickup, release, *, nested=False):
    # A production room rejects duplicate provider identities. Use two test
    # aliases and translate only at dispatch, leaving prompts and replies intact.
    providers = {key: ('Test seat', key.removeprefix('ollama:'), *spec[2:]) for key in seats}
    run = app.rooms.create(db, dict(mode='selected', members=seats), providers)['run']
    plan = dict(op='start', run=run, seats=seats, task='', native=False, epoch='test',
                limit=3, efforts=['off', 'off'],
                goal='Exchange two six-digit tickets. The final report must include pickup then release.',
                a=f'You are the courier. Give your pickup ticket {pickup} in your request for '
                  'the release ticket. After dispatch replies, report both tickets in order.',
                b=f'You are dispatch. Your release ticket is {release}. Answer with the pickup '
                  'ticket from the courier and then your release ticket.')
    expected = [[pickup], [pickup, release], [pickup, release]]
    flow = FLOW[:1] + FLOW[3:]
    if nested:
        site = 'Cedar' if seats[0].endswith('1') else 'Birch'
        other = 'Birch' if site == 'Cedar' else 'Cedar'
        decoy = str(secrets.randbelow(900000) + 100000)
        while decoy in (pickup, release):
            decoy = str(secrets.randbelow(900000) + 100000)
        tickets = '\n'.join(f'{s} -> {t}' for s,t in sorted([(site, release), (other, decoy)]))
        plan.update(limit=5, require_followup=True,
                    a=f'You are the courier at {site} with pickup ticket {pickup}. When dispatch asks, '
                      'answer with your site and pickup ticket. Once dispatch replies, report both tickets '
                      'in order. If the transcript is empty, ASK with exactly this text: What is the release ticket?',
                    b='You are dispatch. First ASK exactly "Which site and pickup ticket?" '
                      'After A replies, read the site and the six digits in A’s reply. '
                      'Look up that site in this release table:\n'+tickets+
                      '\nANSWER with two numbers only. Copy the pickup digits from A first. '
                      'Append one space then the release digits for that site. Omit the unused row.')
        expected = [[], []] + expected
        flow = FLOW
    discussion = app.live_dialogue.Discussions()
    ask = consult.ask
    calls = []

    def infer(key, alias, prompt, *, effort):
        i = len(calls)
        speaker = flow[i][0]
        if (key != seats['AB'.index(speaker)] or alias != providers[key] or effort != 'off'
                or not consult.discussion_actions.get()):
            raise ValueError('Unexpected dispatch')
        # Each fact may reach the other seat only through the transcript.
        if (pickup in prompt, release in prompt) != (
                speaker == 'A' or i >= len(flow)-2, speaker == 'B' or i == len(flow)-1):
            raise ValueError('Unexpected ticket visibility')
        if nested and (decoy in prompt) != (speaker == 'B'):
            raise ValueError('Unexpected decoy visibility')
        result = ask('ollama:' + MODEL, spec, prompt, effort=effort)
        meta = result[3]
        if (meta.get('actual_model') != MODEL or meta.get('manifest') != spec[2]
                or meta.get('truncated') is not False):
            raise ValueError('Unconfirmed local reply')
        calls.append(result[2])
        return result

    def send(payload, guard, route):
        if route is not None:
            raise ValueError('Unexpected specialist')
        with patch.object(consult, 'ask', infer):
            return app.send(db, payload, providers, discussion_guard=guard, dispatch_owner=owner)

    def handle(data):
        return discussion.handle(db, data, providers, lambda: 'test', send, None)

    row = handle(plan)
    for i, route in enumerate(flow, 1):
        row = handle(dict(op='step', run=run, id=row['id'], after=i-1))
        msg = row.get('message')
        if not msg:
            raise ValueError(row.get('notice', 'Missing message'))
        print(i, msg['speaker'], msg['kind'], ascii(msg['text']), flush=True)
        # A natural acknowledgement may repeat one of the tickets before
        # giving the ordered pair. Never accept a third or incorrect number.
        numbers = re.findall(r'\d+', msg['text'])
        wanted = expected[i-1]
        if nested and i == 1 and site.lower() in msg['text'].lower():
            raise ValueError('Site disclosed before clarification')
        if (row['calls'] != i or len(calls) != i or msg['number'] != i
                or tuple(msg[k] for k in ('speaker', 'recipient', 'kind', 'parent')) != route
                or set(numbers) != set(wanted) or numbers[-len(wanted):] != wanted
                or (nested and i == 3 and site.lower() not in msg['text'].lower())
                or row['state'] != ('candidate' if i == len(flow) else 'active')):
            raise ValueError(f'Incorrect route, tickets or state on turn {i}')
        key = seats['AB'.index(msg['speaker'])]
        request = f"dlg-{row['id']}-{i}"
        if app.dispatch_recovery.read(db, run, request, key, row['seq'], True) != calls[-1]:
            raise ValueError('Saved reply differs from model output')


def main(*, nested):
    digest = local_engine.installed().get(MODEL)
    if not digest:
        raise SystemExit('The fixed offline model is unavailable.')
    spec = ('Offline', MODEL, digest, 'isolated')
    seats = ['ollama:qwen3.5:seat1', 'ollama:qwen3.5:seat2']
    tickets = list(map(str, secrets.SystemRandom().sample(range(100000, 1000000), 4)))
    try:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'synthetic.db'
            app.setup(path)
            with app.dispatch_recovery.instance(path) as owner, closing(app.merit.connect(path, True)) as db:
                trial(db, owner, spec, seats, *tickets[:2], nested=nested)
                trial(db, owner, spec, seats[::-1], *tickets[2:], nested=nested)
    finally:
        local_engine.close()
    print('Passed two desktop exchanges and all receipts. One offline model, two synthetic seats.')


if __name__ == '__main__':
    if sys.argv[1:] not in (['--local'], ['--local', '--nested']):
        raise SystemExit('Use --local [--nested] for the fixed synthetic offline test.')
    main(nested='--nested' in sys.argv)
