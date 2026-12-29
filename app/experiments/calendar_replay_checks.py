"""Replay calendar controls against a disposable desktop database."""
from contextlib import closing
from pathlib import Path
import sys
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calendar_replay as audit
import workspace_app as app


class Replay(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / 'fixture.db'
        app.setup(self.path)
        self.owner = self.enterContext(app.dispatch_recovery.instance(self.path))
        self.db = self.enterContext(closing(app.merit.connect(self.path, True)))
        self.providers = {'chatgpt:a': ('First', 'mock-a', 'registration'), 'agy:b': ('Second', 'mock-b')}
        self.ask = self.enterContext(patch.object(app.consult, 'ask'))
        self.a = self.room('Tuesday', 'Wednesday')
        self.b = self.room('Wednesday', 'Tuesday')
        self.ask.reset_mock()

    def room(self, day, result):
        seats = list(self.providers)
        run = app.rooms.create(self.db, dict(mode='selected', members=seats), self.providers)['run']
        manager = app.live_dialogue.Discussions()
        def send(payload, guard, route):
            self.assertIsNone(route)
            return app.send(self.db, payload, self.providers, discussion_guard=guard, dispatch_owner=self.owner)
        def step(data):
            return manager.handle(self.db, data, self.providers, lambda: 'fixture', send, None)
        state = step(dict(op='start', run=run, epoch='fixture', seats=seats, native=True, limit=5, task='',
                          goal=audit.GOAL, a=audit.FIRST, b=day + audit.SECOND))
        for i, reply in enumerate(('ASK: Which day?', 'ANSWER: I cannot do ' + day, 'FINAL: ' + result)):
            self.ask.return_value = ('Sample', 'local', reply, dict(actual_model='fixture-' + str(i % 2)))
            state = step(dict(op='step', run=run, id=state['id'], after=i))
        return run

    def test_read_only(self):
        self.assertEqual(audit.check(self.path, self.a, self.b)['reply_checksums'], 6)
        self.ask.assert_not_called()

    def test_duplicate_or_reversed(self):
        for pair in ((self.a, self.a), (self.b, self.a)):
            with self.assertRaises(ValueError):
                audit.check(self.path, *pair)

    def test_unchanged_answer_rejected_despite_complete_receipts(self):
        other = self.room('Wednesday', 'Wednesday')
        with self.assertRaises(ValueError):
            audit.check(self.path, self.a, other)

    def test_removing_desktop_receipts_is_blocked(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('DELETE FROM desktop_dispatch')

    def test_wrong_prompt_and_missing_receipt(self):
        for sql in ("UPDATE sends SET digest='changed'", "DELETE FROM model_receipts",
                    "UPDATE model_receipts SET actual='same'"):
            with self.subTest(sql=sql):
                target = self.path.with_name('copy.db')
                with closing(sqlite3.connect(target)) as copy:
                    self.db.backup(copy)
                    copy.execute(sql)
                    copy.commit()
                with self.assertRaises(ValueError):
                    audit.check(target, self.a, self.b)


if __name__ == '__main__':
    unittest.main()
