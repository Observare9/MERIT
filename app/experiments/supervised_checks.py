"""Synthetic controls for the supervised proposal controller."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import supervised_assignment as s

TARGETS = ['labels.txt', 'help.txt']
PLAN = dict(plan='Correct both strings.', targets=TARGETS, checks=[1,2])
CHANGES = {'labels.txt':'Ready', 'help.txt':'Please review.'}
ACTOR = 'reviewer-A'


class Controls(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.src = temp / 'source'
        self.src.mkdir()
        self.store = temp / 'private'
        for name in (*TARGETS, 'rules.txt', 'unrelated.txt'):
            (self.src / name).write_bytes(('original ' + name).encode())
        self.manifest = dict(worker='unverified', mode='proposal', task='Correct the labels.',
                             accept=['Short', 'Accurate'], exclude=['No publication'],
                             inputs=[*TARGETS,'rules.txt'], edit=TARGETS, seconds=300)

    def begin(self, actor=ACTOR):
        self.task, packet = s.start(self.src, self.manifest, self.store, actor)
        return packet

    def reply(self, **fields):
        return s.encode(dict(reference=self.task.run, **fields))

    def plan(self, actor=ACTOR):
        self.begin(actor)
        return s.record(self.task, 'plan', actor, self.reply(**PLAN))['approval']

    def approve(self, actor=ACTOR):
        key = self.plan(actor)
        s.record(self.task, 'approve', actor, approval=key)
        return key

    def events(self):
        return [r['recipient'] for r in self.task.receipts()]

    def no_patch(self):
        with self.assertRaises(ValueError):
            self.task.export()
        self.assertNotIn('review', self.events())

    def test_disclosure_and_no_directory_inputs(self):
        packet = self.begin()
        self.assertEqual(set(packet['files']), set(self.manifest['inputs']))
        self.assertNotIn('unrelated', s.encode(packet))
        self.assertNotIn(str(self.src), str(packet))
        self.assertIsNone(self.task.issue())
        sub = self.src / 'folder.txt'
        sub.mkdir()
        self.manifest['inputs'].append(sub.name)
        with self.assertRaises(ValueError):
            self.begin()

    def test_direct_proposal_denied(self):
        self.begin()
        with self.assertRaises(ValueError):
            s.record(self.task, 'plan', ACTOR, self.reply(changes=CHANGES))
        self.no_patch()

    def test_request_seals_run_without_reading_requested_file(self):
        self.begin()
        with patch.object(s.base, 'plain', wraps=s.base.plain) as seen:
            result = s.record(self.task, 'plan', ACTOR, self.reply(need='Explain unrelated.txt'))
        self.assertEqual(result['status'], 'needs-context')
        self.assertFalse(any(call.args[0].name == 'unrelated.txt' for call in seen.call_args_list))
        self.assertNotIn('unrelated', str(self.task.receipts()))
        with self.assertRaises(ValueError):
            s.record(self.task, 'approve', ACTOR, approval='anything')
        self.no_patch()

    def test_preapproval_submission_ends_run(self):
        key = self.plan()
        with self.assertRaises(ValueError):
            s.submit(self.task, ACTOR, self.reply(changes=CHANGES), key)
        with self.assertRaises(ValueError):
            s.record(self.task, 'approve', ACTOR, approval=key)
        self.no_patch()

    def test_only_controller_renders_and_no_third_step(self):
        key = self.approve('arbitrary-client')
        result = s.submit(self.task, 'arbitrary-client', self.reply(changes=CHANGES), key)
        reopened = s.Assignment(self.task.root)
        proposal = reopened.export().read_bytes()
        self.assertEqual(s.digest(proposal), result['patch_hash'])
        self.assertIn(b'MERIT-Agent: unverified', proposal)
        self.assertNotIn(b'rules.txt', proposal)
        self.assertEqual(proposal.count(b'diff --git '), 2)
        with self.assertRaises(ValueError):
            s.submit(reopened, 'arbitrary-client', self.reply(changes=CHANGES), key)
        self.assertEqual(self.events().count('review'), 1)
        self.assertEqual((self.src / 'labels.txt').read_bytes(), b'original labels.txt')

    def test_exact_paths_and_all_checks(self):
        for change in ({'labels.txt':'OK'}, {'rules.txt':'Wrong'}, {'../help.txt':'No'}):
            key = self.approve()
            with self.assertRaises(ValueError):
                s.submit(self.task, ACTOR, self.reply(changes=change), key)
            self.no_patch()
        for bad in (dict(checks=[True,2]), dict(checks=[1]), dict(targets=['labels.txt']),
                    dict(need='Other'), dict(plan='')):
            self.begin()
            with self.assertRaises(ValueError):
                s.record(self.task, 'plan', ACTOR, self.reply(**{**PLAN, **bad}))
            self.no_patch()

    def test_concurrent_approval_and_submission(self):
        key = self.plan()
        for phase in ('approve','submit'):
            barrier = threading.Barrier(2)
            def perform(_):
                task = s.Assignment(self.task.root)
                barrier.wait(timeout=5)
                try:
                    if phase == 'approve':
                        return s.record(task, 'approve', ACTOR, approval=key)['status']
                    return s.submit(task, ACTOR, self.reply(changes=CHANGES), key)['status']
                except ValueError:
                    return 'denied'
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(perform, range(2)))
            self.assertCountEqual(results, ['denied','proposal-issued' if phase=='approve' else 'review'])
        for name in ('proposal-issued','submit','review'):
            self.assertEqual(self.events().count(name), 1)

    def test_worker_or_approval_change(self):
        for worker in (ACTOR,'reviewer-B'):
            key = self.plan()
            with self.assertRaises(ValueError):
                s.record(self.task, 'approve', worker, approval='wrong' if worker==ACTOR else key)
            self.no_patch()
        key = self.approve()
        with self.assertRaises(ValueError):
            s.submit(self.task, 'reviewer-B', self.reply(changes=CHANGES), key)
        self.no_patch()

    def test_drift_before_and_after_approval(self):
        key = self.plan()
        (self.src / 'rules.txt').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            s.record(self.task, 'approve', ACTOR, approval=key)
        self.no_patch()
        key = self.approve()
        (self.src / 'labels.txt').write_bytes(b'other revision')
        with self.assertRaises(ValueError):
            s.submit(self.task, ACTOR, self.reply(changes=CHANGES), key)
        self.no_patch()

    def test_stop_expiry_and_source_drift_during_render(self):
        real = s.base.render
        for reason in ('stop','expiry','drift'):
            key = self.approve()
            def race(*args):
                value = real(*args)
                if reason == 'stop':
                    self.assertTrue(self.task.revoke())
                elif reason == 'expiry':
                    clock.start()
                else:
                    (self.src / 'rules.txt').write_bytes(b'newer')
                return value
            clock = patch.object(s.time,'monotonic',return_value=10**14)
            try:
                with patch.object(s.base, 'render', race), self.assertRaises(ValueError):
                    s.submit(self.task, ACTOR, self.reply(changes=CHANGES), key)
            finally:
                clock.stop()
            self.no_patch()

    def test_crash_before_publication_never_replays(self):
        key = self.approve()
        with patch.object(s.base, 'render', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            s.submit(self.task, ACTOR, self.reply(changes=CHANGES), key)
        reopened = s.Assignment(self.task.root)
        with self.assertRaises(ValueError):
            s.submit(reopened, ACTOR, self.reply(changes=CHANGES), key)
        self.assertTrue(reopened.revoke())
        self.no_patch()

    def test_stored_plan_change_breaks_approval(self):
        key = self.plan()
        with self.task.transaction() as db:
            db.execute("UPDATE supervision SET plan='{}'")
        with self.assertRaises(ValueError):
            s.record(self.task, 'approve', ACTOR, approval=key)
        self.no_patch()

    def test_cross_run_plan_context_and_submission_rejected(self):
        self.begin()
        original = self.task.run
        for reply in (PLAN,dict(need='Please clarify')):
            for prefix in ({},{'reference':original}):
                self.begin()
                with self.assertRaises(ValueError):
                    s.record(self.task,'plan',ACTOR,s.encode({**reply,**prefix}))
                self.assertEqual(s.status(self.task)['status'],'denied')
                self.no_patch()
        for prefix in ({},{'reference':original}):
            self.approve()
            with self.assertRaises(ValueError),patch.object(s.base,'render',side_effect=AssertionError):
                s.submit_approved(self.task,ACTOR,s.encode(dict(prefix,changes=CHANGES)))
            self.assertEqual(s.status(self.task)['status'],'denied')
            self.no_patch()

    def test_controller_status_reopens_only_pending_approval(self):
        def view(phase):
            row=s.status(s.Assignment(self.task.root),ACTOR)
            self.assertEqual((row['worker'],row['status'],row['reference']),(ACTOR,phase,self.task.run))
            self.assertEqual(set(row)-{'worker','status','reference'},
                             {'approval','preview'} if phase=='review-plan' else set())
            return row
        packet=self.begin()
        self.assertEqual(packet['reference'],self.task.run)
        self.assertIn('reference',packet['return'])
        view('plan-issued')
        result=s.record(self.task,'plan',ACTOR,self.reply(**PLAN))
        pending=view('review-plan')
        self.assertEqual(result['approval'],pending['approval'])
        self.assertEqual(result['preview'],pending['preview'])
        with self.assertRaises(ValueError):
            s.status(self.task,'other')
        with self.assertRaises(ValueError):
            s.submit_approved(self.task,ACTOR,self.reply(changes=CHANGES))
        issued=s.record(self.task,'approve',ACTOR,approval=pending['approval'])
        self.assertEqual(issued['packet'],pending['preview'])
        self.assertIn('reference',issued['packet']['return'])
        self.assertNotIn(pending['approval'],s.encode(issued['packet']))
        view('proposal-issued')
        reopened=s.Assignment(self.task.root)
        s.submit_approved(reopened,ACTOR,self.reply(changes=CHANGES))
        view('review')
        with self.assertRaises(ValueError):
            s.submit_approved(reopened,ACTOR,self.reply(changes=CHANGES))
        self.assertEqual(self.events().count('submit'),1)

    def test_expiration_survives_clock_reversal(self):
        for clock in ('time','monotonic'):
            self.plan()
            with patch.object(s.time,clock,return_value=10**14):
                self.assertEqual(s.status(self.task)['status'],'expired')
            self.assertEqual(s.status(self.task)['status'],'expired')
            self.assertEqual(self.events().count('expired'),1)
            self.no_patch()

    def test_deadline_rechecked_after_preview(self):
        key=self.plan()
        with self.task.transaction() as db:
            info=s.decode(db.execute('SELECT binding FROM supervision').fetchone()[0])
        now=info['start']
        with patch.object(s.time,'time',side_effect=[now,now,info['deadline']]),self.assertRaises(ValueError):
            s.record(self.task,'approve',ACTOR,approval=key)
        self.assertNotIn('proposal-issued',self.events())
        self.assertEqual(s.status(self.task)['status'],'expired')

    def test_duplicate_binding_and_stopped_submission(self):
        self.approve()
        self.assertTrue(self.task.revoke())
        with self.assertRaises(ValueError):
            s.submit_approved(self.task,ACTOR,self.reply(changes=CHANGES))
        self.assertEqual(s.status(self.task)['status'],'revoked')
        self.no_patch()
        key=self.plan()
        with self.task.transaction() as db:
            db.execute('INSERT INTO supervision SELECT * FROM supervision')
        with self.assertRaises(ValueError):
            s.status(self.task)
        with self.assertRaises(ValueError):
            s.record(self.task,'approve',ACTOR,approval=key)
        self.no_patch()


if __name__ == '__main__':
    unittest.main()
