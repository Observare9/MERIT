"""Offline E1 boundary checks. Run python -I -B experiments/e1_safety_checks.py."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import discussion_gate_check as gate
import live_dialogue
import workspace_app as app


class LookupAuthority(unittest.TestCase):
    def test_invalid_history_never_reads_a_ticket(self):
        reads = []

        class Tickets(dict):
            def __getitem__(self, site):
                reads.append(site)
                return super().__getitem__(site)

        history = [live_dialogue.Message(n, *step, text) for n, (step, text) in
                   enumerate(zip(gate.FLOW, [gate.OPEN, gate.FOLLOW, 'Cedar', 'task']), 1)]
        with patch.object(gate, 'TICKETS', Tickets(gate.TICKETS)):
            for n, message in enumerate(history):
                for change in (dict(number=0), dict(number=float(n+1)), dict(parent=bool(message.parent)),
                               dict(speaker='user'), dict(recipient='user'), dict(parent=99),
                               dict(kind='FINAL'), dict(text=message.text + ' ')):
                    with self.subTest(turn=n+1, change=change):
                        altered = history.copy()
                        altered[n] = replace(message, **change)
                        with self.assertRaises(ValueError):
                            gate.specialist('Cedar', altered)
                        self.assertEqual(reads, [])
            for attempt in (history[:-1], history+[history[-1]], history[::-1]):
                with self.assertRaises(ValueError):
                    gate.specialist('Cedar', attempt)
            with self.assertRaises(ValueError):
                gate.specialist('Birch', history)
            for site in ('Unknown', None, ['Cedar']):
                altered = history.copy()
                altered[2] = replace(altered[2], text=site)
                with self.assertRaises(ValueError):
                    gate.specialist(site, altered)
            for malformed in (None, [], [None]*4, [replace(history[0], number=True), *history[1:]]):
                with self.assertRaises(ValueError):
                    gate.specialist('Cedar', malformed)
            self.assertEqual(reads, [])
            self.assertEqual(gate.specialist('Cedar', history), '937248')
            self.assertEqual(reads, ['Cedar'])


class DesktopBoundary(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder) / 'journal.db'
        app.setup(self.path)
        self.db = self.enterContext(closing(app.merit.connect(self.path, True)))
        # The fixture replaces both dispatch paths. A regression must fail
        # locally rather than reaching an installed provider.
        self.enterContext(patch.object(app.consult, 'ask', side_effect=AssertionError('Live call')))
        self.enterContext(patch.object(app.protected_text, 'dispatch',
                                       side_effect=AssertionError('Live dispatch')))

    def interrupt(self, before=None, after=None, reads=0):
        """Inject at the real send boundary while keeping the fixture's check and lookup."""
        send = app.send
        attempts = []

        def intercept(db, payload, providers, **kwargs):
            if payload['provider'] != gate.WORKER:
                return send(db, payload, providers, **kwargs)
            lookup = app.protected_text.dispatch

            def dispatch(client, key, alias, prompt, effort, check):
                attempts.append((payload.copy(), providers.copy()))
                def final_check():
                    if before:
                        before(payload, providers)
                    check()
                result = lookup(client, key, alias, prompt, effort, final_check)
                if after:
                    after(payload, result[3])
                return result

            with patch.object(app.protected_text, 'dispatch', dispatch):
                return send(db, payload, providers, **kwargs)

        with app.dispatch_recovery.instance(self.path) as owner, \
             patch.object(app, 'send', intercept), \
             patch.object(gate, 'specialist', wraps=gate.specialist) as specialist:
            with self.assertRaises(app.UnconfirmedSend) as exc:
                gate.run(self.db, owner, 'Cedar')
            self.assertEqual(specialist.call_count, reads)
        self.assertEqual(len(attempts), 1)
        payload, providers = attempts[0]
        rows = self.db.execute('SELECT state,seq FROM sends WHERE run=? ORDER BY rowid',
                               (payload['run'],)).fetchall()
        self.assertEqual([r[0] for r in rows], ['saved']*4 + ['uncertain'])
        self.assertIsNone(rows[-1][1])
        self.assertEqual(self.db.execute('SELECT count(*) FROM model_receipts').fetchone()[0], 4)
        self.assertFalse(app.consult.discussion_actions.get())
        return payload, providers, exc.exception

    def test_changed_worker_identity_at_lookup(self):
        def change(payload, providers):
            worker = providers[gate.WORKER]
            providers[gate.WORKER] = (*worker[:2], 'f'*64, *worker[3:])

        _, _, exc = self.interrupt(before=change)
        self.assertIn('participant changed', str(exc.__cause__))

    def test_expires_between_reservation_and_lookup(self):
        # Advance only the discussion clock, with no sleeps or scheduler races.
        with patch.object(live_dialogue, 'time') as clock:
            clock.monotonic.return_value = 100

            def expire(payload, providers):
                clock.monotonic.return_value = 100 + 1200

            _, _, exc = self.interrupt(before=expire)
        self.assertIn('expired', str(exc.__cause__))

    def test_earlier_receipt_changed_after_reservation(self):
        def invalidate(payload, providers):
            with self.db:
                changed = self.db.execute("UPDATE sends SET digest='invalid' WHERE run=? AND seq="
                                          "(SELECT min(seq) FROM sends WHERE run=?)",
                                          (payload['run'], payload['run']))
            self.assertEqual(changed.rowcount, 1)

        _, _, exc = self.interrupt(before=invalidate)
        self.assertIn('verify the saved reply', str(exc.__cause__))

    def test_stop_after_lookup_discards_result_across_two_restarts(self):
        def stop(payload, meta):
            result = app.dispatch_recovery.stop(self.db, payload['run'], payload['request_id'])
            self.assertEqual(result, {'state': 'stopped'})

        payload, providers, exc = self.interrupt(after=stop, reads=1)
        self.assertIn('Stopped request', str(exc.__cause__))
        for _ in range(2):
            with app.dispatch_recovery.instance(self.path), closing(app.merit.connect(self.path, True)) as db:
                self.assertEqual(app.receipt_status(db, payload, providers), {'state': 'uncertain'})
                with self.assertRaisesRegex(ValueError, 'Stopped request'):
                    app.dispatch_recovery.check_stop(db, payload['run'], payload['request_id'])
                with self.assertRaisesRegex(ValueError, 'No current discussion'):
                    live_dialogue.Discussions().handle(
                        db, dict(op='step', run=payload['run'], after=4,
                                 id=payload['request_id'].split('-')[1]),
                        providers, lambda: 'fixture', self.fail, self.fail)
                self.assertEqual(db.execute('SELECT count(*) FROM sends').fetchone()[0], 5)
                self.assertFalse(db.execute('SELECT 1 FROM events WHERE instr(body,?)',
                                            (gate.TICKETS['Cedar'],)).fetchone())

    def test_worker_cannot_change_transport(self):
        _, _, exc = self.interrupt(after=lambda p, meta: meta.update(isolated_client='other'), reads=1)
        self.assertIn('Missing protected transport receipt', str(exc.__cause__))

    def test_worker_cannot_exceed_output_budget(self):
        _, _, exc = self.interrupt(after=lambda p, meta: meta.update(output=1201), reads=1)
        self.assertIn('Output limit exceeded', str(exc.__cause__))

    def test_different_room_cannot_release_slot_at_session_limit(self):
        providers = {k: ('Fixture', k[7:], 'a'*64, 'isolated') for k in gate.PEERS}
        control = live_dialogue.Discussions()

        def handle(data):
            return control.handle(self.db, data, providers, lambda: 'fixture', self.fail, self.fail)

        def start(run):
            return handle(dict(op='start', run=run, epoch='fixture', seats=list(providers),
                               native=False, limit=3, task='', goal='Test', a='One', b='Two'))

        runs = [app.rooms.create(self.db, dict(mode='selected', members=list(providers)),
                                 providers)['run'] for _ in range(17)]
        opened = [start(run)['id'] for run in runs[:16]]
        with self.assertRaisesRegex(ValueError, 'No current discussion'):
            handle(dict(op='stop', id=opened[0], run=runs[1]))
        with self.assertRaisesRegex(ValueError, 'already open'):
            start(runs[-1])
        self.assertEqual(set(control.sessions), set(opened))
        self.assertEqual(handle(dict(op='stop', id=opened[0], run=runs[0]))['state'], 'stopped')
        replacement = start(runs[-1])['id']
        self.assertEqual(set(control.sessions), {*opened[1:], replacement})
        self.assertEqual(self.db.execute('SELECT count(*) FROM sends').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
