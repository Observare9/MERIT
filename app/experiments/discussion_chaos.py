"""Offline desktop discussion races. Run python -I -B experiments/discussion_chaos.py.

Each window request opens its own connection to one temporary desktop journal.
Provider replies and the specialist transport are synthetic. The session, send
reservation, Stop, membership checks and durable receipts are the desktop's.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event, local
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import workspace_app as app


A, B, C = 'ollama:qwen3.5:alpha', 'ollama:qwen3.5:beta', 'ollama:qwen3.5:9b'
TASK = 'Return the synthetic count.'
TIMEOUT = 10


class DiscussionChaos(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / 'fixture.db'
        app.setup(self.path)
        self.owner = self.enterContext(app.dispatch_recovery.instance(self.path))
        self.db = self.enterContext(closing(app.merit.connect(self.path, True)))
        self.providers = {k: ('Fixture', k[7:], digit * 64, 'isolated')
                          for k, digit in zip((A, B, C), 'abc')}
        self.history_nonce = 'temporary'
        self.control = app.live_dialogue.Discussions()
        self.enabled = True
        self.context = local()
        self.calls = []
        self.enterContext(patch.object(app.consult, 'ask', self.peer))
        self.enterContext(patch.object(app.protected_text, 'dispatch', self.specialist))

    def peer(self, key, spec, prompt, *, effort):
        self.assertIn(key, (A, B))
        self.assertTrue(app.consult.discussion_actions.get())
        return self.reply(key, prompt)

    def specialist(self, client, key, spec, prompt, effort, check):
        check()
        self.assertEqual((client, key, prompt), ('local', C, TASK))
        self.assertFalse(app.consult.discussion_actions.get())
        label, session, answer, meta = self.reply(key, prompt)
        return label, session, answer, dict(meta, isolated_client=client, verified_text=True)

    def reply(self, key, prompt):
        self.calls.append((self.context.run, key, prompt))
        self.pause_at('reply')
        return 'Fixture', 'synthetic', self.context.answer, dict(actual_model='fixture')

    def pause_at(self, stage):
        pause = self.context.pause
        if pause and pause[0] == stage:
            _, entered, release = pause
            entered.set()
            self.assertTrue(release.wait(TIMEOUT), f'Test did not release {stage}')

    @contextmanager
    def capture(self, request):
        # app.send calls its progress hook after committing the reservation,
        # before the last discussion guard and the provider call.
        self.pause_at('dispatch')
        yield

    def worker(self, key):
        if not self.enabled:
            raise ValueError('Specialist revoked')
        self.assertEqual(key, C)
        self.assertEqual(app.protected_text.route(key, self.providers[key]), 'local')
        return 'local'

    def request(self, data):
        with closing(app.merit.connect(self.path, True)) as db:
            def send(payload, guard, route):
                return app.send(db, payload, self.providers, dispatch_owner=self.owner,
                                discussion_guard=guard, isolated=route, progress=self,
                                current_route=lambda: self.worker(payload['provider']))
            return self.control.handle(db, data, self.providers, lambda: app.history_epoch(self),
                                       send, self.worker)

    def room(self):
        return app.rooms.create(self.db, dict(mode='selected', members=[A, B, C]), self.providers)['run']

    def start(self, marker='red-room', *, run=None, direct=False, limit=9):
        rid = run or self.room()
        row = self.request(dict(op='start', run=rid, epoch=app.history_epoch(self),
                                seats=[A, B, C], goal=marker, a='alpha-only', b='beta-only',
                                native=False, task=TASK, assign_on_open=direct, limit=limit))
        return dict(row, run=rid)

    def stop(self, row):
        return self.request(dict(op='stop', run=row['run'], id=row['id']))

    def step(self, row, answer, pause=None):
        rid, sid, n = row['run'], row['id'], row['calls'] + 1
        key = {'A': A, 'B': B, 'C': C}.get(row['speaker'])
        kind, _, text = answer.partition(': ')
        raw = answer if key == C else json.dumps(dict(kind=kind, text=text))
        self.context.run, self.context.answer, self.context.pause = rid, raw, pause
        result = self.request(dict(op='step', run=rid, id=sid, after=n-1))
        self.assertEqual((result['id'], result['calls']), (sid, n))
        self.assertFalse(app.consult.discussion_actions.get())
        # Include saved but invalid responses. The machine must reject them
        # for forwarding even when the connector did return real text.
        with closing(app.merit.connect(self.path)) as db:
            seq = result['seq']
            request = f'dlg-{sid}-{n}'
            self.assertEqual(app.dispatch_recovery.read(db, rid, request, key, seq, True), raw)
            receipt = db.execute("""SELECT s.state,s.provider,s.seq,d.recipient,d.owner,
                    d.slot,m.provider,m.actual,t.run FROM sends s
                JOIN desktop_dispatch d USING(run,request_id)
                JOIN model_receipts m ON m.seq=s.seq
                JOIN room_turns t ON t.last_seq=s.seq
                WHERE s.run=? AND s.request_id=? AND d.checksum IS NOT NULL""",
                (rid, request)).fetchone()
            tag = app.rooms.scope(key, self.providers[key])
            self.assertEqual(tuple(receipt), ('saved', key, seq, tag, self.owner[1],
                                               self.owner[0], tag, 'fixture', rid))
        return dict(result, run=rid)

    def reject_step(self, row):
        before = len(self.calls)
        with self.assertRaises(ValueError):
            self.step(row, 'ASK: stale')
        self.assertEqual(len(self.calls), before)

    def count(self, rid):
        return self.db.execute("""SELECT count(*) FROM model_receipts m
            JOIN events e ON e.seq=m.seq WHERE e.run=?""", (rid,)).fetchone()[0]

    @contextmanager
    def waiting(self, row, answer, stage='reply'):
        # Never assume one thread has started by sleeping a fixed interval.
        entered, release = Event(), Event()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.step, row, answer, (stage, entered, release))
            try:
                self.assertTrue(entered.wait(TIMEOUT), f'Did not reach {stage}')
                yield
            finally:
                release.set()
            with self.assertRaises(app.UnconfirmedSend):
                future.result(timeout=TIMEOUT)
        n = row['calls'] + 1
        send = self.db.execute("""SELECT s.state,s.seq,d.checksum FROM sends s
            JOIN desktop_dispatch d USING(run,request_id) WHERE s.run=? AND s.request_id=?""",
            (row['run'], f"dlg-{row['id']}-{n}")).fetchone()
        self.assertEqual(tuple(send), ('uncertain', None, None))
        self.assertNotIn(row['id'], self.control.sessions)
        self.reject_step(row)

    def test_other_room_progresses_while_first_waits(self):
        red, blue = self.start(), self.start('blue-room')
        with self.waiting(red, 'ASK: late-red'):
            self.reject_step(dict(red, run=blue['run']))
            with self.assertRaises(ValueError):
                self.stop(dict(blue, run=red['run']))
            for answer in ('ASK: blue-input?', 'ANSWER: blue-output', 'FINAL: blue-output'):
                blue = self.step(blue, answer)
            self.assertEqual(blue['state'], 'candidate')
            self.assertEqual(self.stop(red)['state'], 'stopped')
        self.assertEqual((self.count(red['run']), self.count(blue['run'])), (0, 3))
        self.assertIn('blue-output', self.calls[-1][2])
        for rid, key, prompt in self.calls:
            self.assertNotIn('blue-' if rid == red['run'] else 'red-', prompt)
            self.assertNotIn('alpha-only' if key == B else 'beta-only', prompt)

    def test_duplicate_steps_stop_restart_and_late_reply(self):
        old = self.start()
        with self.waiting(old, 'ASK: abandoned'):
            self.reject_step(old)
            self.reject_step(dict(old, calls=1))
            with self.assertRaises(ValueError):
                self.start(run=old['run'])
            self.assertEqual(self.stop(old)['state'], 'stopped')
            with self.assertRaises(ValueError):
                self.stop(old)
            fresh = self.start(run=old['run'])
            self.assertNotEqual(old['id'], fresh['id'])
            fresh = self.step(fresh, 'ASK: fresh?')
        fresh = self.step(fresh, 'ANSWER: new')
        self.assertEqual(self.step(fresh, 'FINAL: new')['state'], 'candidate')
        self.assertEqual(self.count(old['run']), 3)
        self.assertEqual(len(self.calls), 4)
        self.assertFalse(self.db.execute("SELECT 1 FROM events WHERE body LIKE '%abandoned%'").fetchone())

    def test_second_desktop_does_not_claim_live_owner(self):
        red = self.start()
        with self.waiting(red, 'ASK: late-red'):
            # A second desktop window has its own controller and recovery owner,
            # even when it opens the same journal during a pending turn.
            with app.dispatch_recovery.instance(self.path) as owner:
                self.assertNotEqual(owner[0], self.owner[0])
                with (patch.object(self, 'owner', owner),
                      patch.object(self, 'control', app.live_dialogue.Discussions())):
                    self.reject_step(red)
                    with self.assertRaises(ValueError):
                        self.stop(red)
                    blue = self.step(self.start('blue-room'), 'ASK: blue question?')
                    self.stop(blue)
            red_state = self.db.execute('SELECT state FROM sends WHERE run=?', (red['run'],))
            self.assertEqual(red_state.fetchone()[0], 'started')
            self.assertEqual(self.stop(red)['state'], 'stopped')
        self.assertEqual((self.count(red['run']), self.count(blue['run'])), (0, 1))

    def test_simultaneous_identical_steps(self):
        row = self.start()
        start = Barrier(2)
        def click():
            start.wait(TIMEOUT)
            try:
                return self.step(row, 'ASK: click?')
            except ValueError as exc:
                self.assertIn('duplicate', str(exc).lower())
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: click(), range(2)))
        self.assertEqual(responses.count(None), 1)
        self.assertEqual((len(self.calls), self.count(row['run'])), (1, 1))
        self.stop(next(r for r in responses if r))

    def test_stop_pending_specialist(self):
        row = self.step(self.start(direct=True), 'ASK: count?')
        with self.waiting(row, 'late-specialist'):
            self.assertEqual(self.stop(row)['state'], 'stopped')
        self.assertEqual(self.count(row['run']), 1)
        self.assertEqual([k for _, k, _ in self.calls], [A, C])
        self.assertEqual(self.db.execute('SELECT count(*) FROM desktop_stops').fetchone()[0], 1)

    def test_repeated_delegation_cannot_reenter_worker(self):
        for direct in (False, True):
            row = self.step(self.start(direct=direct), 'ASK: count?')
            if not direct:
                row = self.step(row, 'DELEGATE: task')
            row = self.step(row, 'DELEGATE: task')
            self.assertEqual(row['message']['kind'], 'RESULT')
            self.assertEqual(row['speaker'], 'B')
            row = self.step(row, 'DELEGATE: task')
            self.assertEqual(row['state'], 'unresolved')
            self.assertNotIn('message', row)
            self.reject_step(row)
            self.assertEqual(sum(k == C for rid, k, _ in self.calls if rid == row['run']), 1)

    def test_unbounded_question_chain_rejected(self):
        for limit in range(5, 10):
            row = self.start(limit=limit)
            for i in range(limit):
                row = self.step(row, f'ASK: another question {i}?')
                if row['state'] != 'active':
                    break
            self.assertEqual(row['state'], 'unresolved')
            self.assertEqual(row['calls'], (limit-1)//2 + 1)
            self.reject_step(row)

    def test_full_budget_unwinds_to_one_final(self):
        row = self.start()
        for i in range(4):
            row = self.step(row, f'ASK: Q{i}?')
            self.assertEqual(row['waiting'], list(range(1, i+2)))
        for parent in range(4, 0, -1):
            row = self.step(row, f'ANSWER: R{parent}')
            self.assertEqual(row['message']['parent'], parent)
            self.assertEqual(row['waiting'], list(range(1, parent)))
        row = self.step(row, 'FINAL: done')
        self.assertEqual((row['state'], self.count(row['run'])), ('candidate', 9))
        self.reject_step(row)

    def test_revoke_while_other_seat_awaits_reply(self):
        row = self.start()
        with self.waiting(row, 'ASK: never publish'):
            with self.db:
                self.db.execute('DELETE FROM room_members WHERE recipient=?',
                                (app.rooms.scope(B, self.providers[B]),))
        self.assertEqual(self.count(row['run']), 0)

    def add_member(self, rid):
        with self.db:
            self.db.execute("""INSERT INTO room_members
                SELECT team,?,? FROM room_chats WHERE run=?""",
                (app.rooms.scope('ollama:extra', ('Extra', 'extra', 'd'*64, 'isolated')),
                 'extra', rid))

    def test_room_grows_before_dispatch_or_save(self):
        for stage in ('dispatch', 'reply'):
            with self.subTest(stage=stage):
                row = self.start()
                before = len(self.calls)
                with self.waiting(row, 'ASK: obsolete', stage):
                    self.add_member(row['run'])
                self.assertEqual(len(self.calls)-before, int(stage == 'reply'))
                self.assertEqual(self.count(row['run']), 0)

    def test_room_grows_before_reservation_transaction(self):
        row = self.start()
        durable = app.dispatch_recovery.durable
        def before_write(db):
            durable(db)
            self.add_member(row['run'])
        # A separate connection commits after the initial checks but before
        # BEGIN IMMEDIATE. No stale brief should reach the changed room.
        with patch.object(app.dispatch_recovery, 'durable', before_write):
            self.reject_step(row)
        for table in ('events', 'sends', 'desktop_dispatch'):
            self.assertFalse(self.db.execute(f'SELECT 1 FROM {table}').fetchone())

    def test_provider_replaced_after_reservation(self):
        row = self.start()
        with self.waiting(row, 'ASK: obsolete', 'dispatch'):
            self.providers[B] = (*self.providers[B][:2], 'e'*64, 'isolated')
        self.assertEqual(self.calls, [])
        self.assertEqual(self.count(row['run']), 0)

    def test_stop_after_reservation_before_dispatch(self):
        row = self.start()
        with self.waiting(row, 'ASK: obsolete', 'dispatch'):
            self.assertEqual(self.stop(row)['state'], 'stopped')
        self.assertEqual(self.calls, [])
        self.assertEqual(self.count(row['run']), 0)

    def test_specialist_permission_revoked_mid_call(self):
        row = self.step(self.start(direct=True), 'ASK: count?')
        with self.waiting(row, 'late result'):
            self.enabled = False
        self.assertEqual(self.count(row['run']), 1)

    def test_provider_replaced_between_steps(self):
        row = self.step(self.start(), 'ASK: input?')
        self.providers[B] = (*self.providers[B][:2], 'e'*64, 'isolated')
        self.reject_step(row)
        self.assertEqual(self.count(row['run']), 1)

    def test_prior_receipt_changed_before_next_turn(self):
        row = self.step(self.start(), 'ASK: input?')
        with self.db:
            self.db.execute("UPDATE sends SET digest='modified' WHERE seq=?", (row['seq'],))
        self.reject_step(row)
        self.assertNotIn(row['id'], self.control.sessions)

    def test_room_changed_after_start(self):
        for change in ('mode', 'team', 'audience'):
            with self.subTest(change=change):
                row = self.start()
                rid = row['run']
                if change == 'audience':
                    self.add_member(rid)
                elif change == 'mode':
                    with self.db:
                        self.db.execute("""UPDATE room_teams SET mode='glass'
                            WHERE id=(SELECT team FROM room_chats WHERE run=?)""", (rid,))
                else:
                    replacement = self.room()
                    with self.db:
                        self.db.execute("""UPDATE room_chats SET team=(
                            SELECT team FROM room_chats WHERE run=?) WHERE run=?""", (replacement, rid))
                self.reject_step(row)
                self.assertEqual(self.count(rid), 0)


if __name__ == '__main__':
    unittest.main()
