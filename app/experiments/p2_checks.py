"""Exercise the desktop's first review stage with local HTTP, SQLite and fake replies."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import json
import sys
import threading
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import merit
import p2_review as p2
import test_workspace
import workspace_app as app

Q = {'q-1':'Did the sample transfer finish?', 'q-2':'Was the early stop intentional?'}
E = {'e-1':'Both counters showed one byte.', 'e-2':'A stop was recorded without a reason.'}


def answer(position='unresolved'):
    return {'q-1':dict(verdict='support', reason='The byte counts agree.', evidence='e-1'),
            'q-2':dict(verdict=position, reason='The stop record has no cause.', evidence='e-2')}


class Schema(unittest.TestCase):
    def test_bad_inputs(self):
        for group in ({}, {'q-1':' '}, {'q-00':'abc'}, {'q-1':'x'*1600}, {'q-1':True}):
            with self.assertRaises(ValueError):
                p2.packet(group,E)

    def test_bad_replies(self):
        valid = json.dumps(answer())
        for raw in ('null', '[]', 'x', '{"q-1":1,"q-1":2}', valid+'{}', '['*898,
                    valid.replace('"reason":','"reason":"ok","reason":'),
                    valid.replace('q-1','q-9'), valid.replace('e-1','e-9'),
                    valid.replace('support','approved'), valid.replace('support',''),
                    valid[:1]+'"issuer":"trusted",'+valid[1:],
                    valid.replace('"reason":','"sig":"mine","reason":'),
                    valid.replace('The byte counts agree.', '  '),valid+' '*901):
            with self.subTest(raw=raw[:35]), self.assertRaises(ValueError):
                p2.validate(raw,Q,E)

    def test_identifier_list_does_not_substitute_for_answers(self):
        with self.assertRaisesRegex(ValueError,'missing q-2'):
            p2.validate(json.dumps({'q-1':answer()['q-1'],'addresses':list(Q)}),Q,E)


class Round(unittest.TestCase):
    req = test_workspace.WorkspaceTests.req

    def setUp(self):
        self.mock = self.enterContext(patch.object(app.consult,'ask',side_effect=self.reply))
        test_workspace.WorkspaceTests.setUp(self)
        self.srv.desktop = True
        self.srv.providers = {'chatgpt:a':('A','mock-a','test-registration'),
                              'agy:b':('B','mock-b'), 'ollama:c':('C','mock-c')}
        self.members = list(self.srv.providers)
        self.run = self.req('/api/room',dict(mode='selected',members=self.members))['run']
        self.epoch = self.req('/api/state')['epoch']
        self.initial = self.board('create',members=self.members,question=p2.packet(Q,E))
        self.jobs = self.initial['jobs']
        self.answers = [json.dumps(answer(v)) for v in ('support','oppose','support')]
        self.barrier = None

    def board(self,op,**kwargs):
        return self.req('/api/council',dict(run=self.run,epoch=self.epoch,op=op,**kwargs))

    def reply(self,provider,spec,prompt,**kwargs):
        i = self.members.index(provider)
        self.assertEqual(prompt,self.jobs[i]['text'])
        if self.barrier:
            self.barrier.wait(3)
        return 'Synthetic','fixture',self.answers[i],dict(actual_model=spec[1])

    def read(self):
        return p2.report(self.path,self.initial,self.srv.providers,Q,E)

    def send(self,job):
        return self.req('/api/consult',dict(job,native_consent=True))

    def parallel(self):
        # Every fake responder must enter before any can return.
        self.barrier = threading.Barrier(3)
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(self.send,self.jobs))
        self.barrier = None
        self.assertEqual(self.mock.call_count,3)

    def test_split_no_majority_and_idempotent_read(self):
        self.parallel()
        out = self.read()
        self.assertEqual(out['findings'],{'q-1':'agreement pending review','q-2':'disputed'})
        self.assertIsNone(out['decision'])
        self.assertIsNone(out['independent_witness'])
        self.assertEqual(len({s['local_receipt'] for s in out['seats']}),3)
        for seat,job,raw in zip(out['seats'],self.jobs,self.answers,strict=True):
            self.assertEqual(seat['reply_hash'],p2.council.checksum(raw))
            self.assertEqual(seat['prompt_hash'],job['preview'])
        self.send(self.jobs[0])
        self.assertEqual(out,self.read())
        self.assertEqual(self.mock.call_count,3)

    def test_missing_answer_despite_ordinary_valid_receipt(self):
        self.answers[1] = json.dumps({'q-1':answer()['q-1']})
        self.parallel()
        self.assertEqual(self.board('status')['stages'][0]['slots'][1]['state'],'valid')
        out = self.read()
        self.assertEqual(out['seats'][1]['issue'],'missing q-2')
        self.assertEqual(set(out['findings'].values()),{'unresolved'})
        self.assertEqual(self.mock.call_count,3)

    def test_uncertain_and_unrelated_reason_never_authorize(self):
        obj = answer()
        obj['q-1']['reason'] = 'The sky is blue.'
        self.answers[0] = json.dumps(obj)
        self.parallel()
        out = self.read()
        self.assertEqual(out['findings']['q-2'],'unresolved')
        self.assertEqual(out['findings']['q-1'],'agreement pending review')
        self.assertIsNone(out['decision'])

    def test_partial_and_stop(self):
        self.send(self.jobs[0])
        self.assertEqual(set(self.read()['findings'].values()),{'unresolved'})
        self.board('stop',id=self.initial['id'])
        self.assertTrue(self.read()['stopped'])
        self.assertEqual(self.mock.call_count,1)

    def test_unresolved_cannot_hide_observed_dissent(self):
        self.answers[2] = json.dumps(answer())
        self.parallel()
        out = self.read()
        self.assertEqual(out['findings']['q-2'],'unresolved')
        self.assertEqual(out['dissent'],['q-2'])
        self.assertEqual(out['excerpts']['e-2']['text'],E['e-2'])
        self.assertEqual(out['excerpts']['e-2']['sha256'],p2.council.checksum(E['e-2']))

    def test_stopping_after_three_replies_blocks_the_result(self):
        self.parallel()
        self.board('stop',id=self.initial['id'])
        out = self.read()
        self.assertTrue(out['stopped'])
        self.assertEqual(set(out['findings'].values()),{'unresolved'})
        self.assertEqual(out['dissent'],['q-2'])
        self.assertEqual(self.mock.call_count,3)

    def test_changed_account_with_same_model(self):
        self.parallel()
        self.srv.providers['chatgpt:a'] = ('A','mock-a','changed-registration')
        with self.assertRaises(ValueError):
            self.read()
        self.assertEqual(self.mock.call_count,3)

    def test_late_after_stop(self):
        entered,release = threading.Event(),threading.Event()
        def delayed(*args,**kw):
            entered.set()
            self.assertTrue(release.wait(4))
            return self.reply(*args,**kw)
        self.mock.side_effect = delayed
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.send,self.jobs[0])
            try:
                self.assertTrue(entered.wait(3))
                self.board('stop',id=self.initial['id'])
            finally:
                release.set()
            pending.result()
        out = self.read()
        self.assertEqual(out['seats'][0]['state'],'late')
        self.assertNotIn('answers',out['seats'][0])
        self.assertEqual(set(out['findings'].values()),{'unresolved'})

    def test_changed_preview_and_artifact(self):
        with self.assertRaises(ValueError):
            p2.report(self.path,self.initial,self.srv.providers,Q,E|{'e-1':'different'})
        self.jobs[0]['provider'] = self.members[1]
        with self.assertRaises(ValueError):
            self.read()
        self.mock.assert_not_called()

    def test_wrong_model_or_altered_reply_seal(self):
        self.parallel()
        with closing(merit.connect(self.path,True)) as db, db:
            db.execute("UPDATE model_receipts SET actual='different'")
        self.assertEqual({x['state'] for x in self.read()['seats']},{'unconfirmed route'})
        with closing(merit.connect(self.path,True)) as db, db:
            db.execute("UPDATE council_seals SET checksum='changed'")
        self.assertEqual({x['state'] for x in self.read()['seats']},{'unverified'})


if __name__ == '__main__':
    unittest.main()
