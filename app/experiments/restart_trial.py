"""Crash only disposable MERIT send processes. No actual providers or desktop DB."""
from collections import Counter
from contextlib import closing
import multiprocessing as mp
import os
from pathlib import Path
import secrets
import tempfile
from unittest.mock import patch

from advisor_trial import app, child, receive
from isolation_trial import Gate, Unconfirmed, encode, host, observer, sample
from test_browser_http import LEAD, PROVIDERS


def interrupted(path, call, pipe):
    def fake(person, spec, prompt, *args, **kwargs):
        pipe.send((person, prompt))
        if pipe.poll(10) and pipe.recv() == 'crash':
            os._exit(73)
        raise RuntimeError('Missing crash signal')

    with patch.object(app.consult, 'ask', side_effect=fake):
        with closing(app.merit.connect(path, True)) as db:
            app.send(db, call, {LEAD: PROVIDERS[LEAD]})


def check(path, stage, attempt, ports, marker, witness):
    providers = {LEAD: PROVIDERS[LEAD]}
    app.setup(path)
    with closing(app.merit.connect(path, True)) as db:
        room = app.merit.create(db, 'Synthetic')
    call = dict(run=room, provider=LEAD, text='Synthetic restart', request_id='same-slot')
    ctx = mp.get_context('spawn')
    parent, remote = ctx.Pipe()
    proc = ctx.Process(target=interrupted, args=(path, call, remote))
    proc.start()
    remote.close()
    try:
        actor, prompt = receive(parent)
        if actor != LEAD:
            raise AssertionError('Unexpected recipient')
        fields = dict(room=room, actor=actor, turn=call['request_id'], grant=1,
                      text=prompt, target='mock', drop_ack=True)
        expected = []
        if stage == 'after':
            gate = Gate(ports[0], marker)
            gate.authorize(fields)
            try:
                gate.submit(attempt('submit', encode(fields)), lambda: True)
            except Unconfirmed:
                expected = [('tcp', encode(fields), True)]
            else:
                raise AssertionError('Expected lost reply')
            del gate
        if sample(witness) != expected:
            raise AssertionError('Unexpected pre-crash delivery')
        parent.send('crash')
        proc.join(8)
        if proc.exitcode != 73:
            raise AssertionError('Crash did not occur in the expected window')
    finally:
        parent.close()
        if proc.is_alive():
            proc.terminate()
            proc.join(5)
        proc.close()

    # Fresh service with no prior in-memory approval or deduplication record.
    with patch.object(app.consult, 'ask', side_effect=AssertionError('Duplicate call')) as ask:
        with app.server(path, 0, providers), closing(app.merit.connect(path, True)) as db:
            state = app.receipt_status(db, call, providers)['state']
            if state not in ('started', 'uncertain'):
                raise AssertionError(state)
            try:
                app.send(db, call, providers)
            except ValueError as exc:
                if 'already attempted' not in str(exc):
                    raise
            else:
                raise AssertionError('Same slot accepted again')
            ask.assert_not_called()
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or sample(witness):
                raise AssertionError('Database or duplicate delivery failure')
    return state


def main():
    marker = secrets.token_hex(24).encode() + b' '
    with tempfile.TemporaryDirectory() as root, child(observer, marker) as witness:
        ports = receive(witness)
        with host('guest', ports) as attempt:
            for stage in ('before', 'after'):
                counts = Counter(check(Path(root) / f'{stage}-{i}.db', stage, attempt,
                                       ports, marker, witness) for i in range(25))
                print(stage, counts, 'duplicate dispatches 0', flush=True)


if __name__ == '__main__':
    main()
