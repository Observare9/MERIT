"""Test the actual desktop boundary using only synthetic connector replies."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import threading
import unittest
from unittest.mock import patch

import test_workspace
import workspace_app as app


class DesktopDialogue(unittest.TestCase):
    req = test_workspace.WorkspaceTests.req

    def setUp(self):
        test_workspace.WorkspaceTests.setUp(self)
        self.srv.desktop = True
        self.srv.dispatch_owner = self.enterContext(app.dispatch_recovery.instance(self.path))
        self.srv.providers = {'chatgpt:a':('One','mock-a','registration'),
                              'agy:b':('Two','mock-b'), 'chatgpt:gpt-5.4:c':('Three','gpt-5.4','c'),
                              'openai:d':('Four','mock-d','fixture')}
        self.keys = list(self.srv.providers)
        self.srv.text_checks=frozenset({('codex','gpt-5.4')})
        self.enterContext(patch.object(app.protected_text,'candidates',return_value={
            self.keys[2]:('codex','gpt-5.4')}))
        def isolated(kind,provider,spec,prompt,effort,check):
            check()
            self.assertEqual((kind,provider,prompt),('codex',self.keys[2],self.plan['task']))
            label,session,answer,meta=app.consult.ask(provider,spec,prompt,effort=effort)
            return label,session,answer,dict(meta,isolated_client=kind,verified_text=True)
        self.isolated=self.enterContext(patch.object(app.protected_text,'dispatch',side_effect=isolated))
        self.run = self.req('/api/room',dict(mode='selected',members=self.keys))['run']
        self.plan = dict(op='start',run=self.run,epoch=self.req('/api/state')['epoch'],
                         seats=self.keys[:3],native=True,limit=8,goal='Private topic',
                         a='First brief',b='Second brief',task='What is 9 + 8?')
        self.calls = []
        self.answers = []
        self.mock = self.enterContext(patch.object(app.consult,'ask',side_effect=self.reply))

    def reply(self,key,spec,prompt,**kwargs):
        self.calls.append((key,prompt))
        return 'Synthetic','sample',self.answers.pop(0),{'actual_model':'test'}

    def start(self,status=200,**change):
        return self.req('/api/discussion',dict(self.plan,**change),status)

    def step(self,result,status=200,**change):
        return self.req('/api/discussion',dict(dict(op='step',run=self.run,id=result['id'],
                                                    after=result['calls']),**change),status)

    def stop(self,result):
        return self.req('/api/discussion',dict(op='stop',run=self.run,id=result['id']))

    def test_bad_reply_link_stops_before_next_dispatch(self):
        self.answers=['ASK: Which?', 'ANSWER: Yes', 'FINAL: Done']
        row=self.step(self.start())
        with patch.object(app.live_dialogue,'thread_check',return_value=None):
            self.step(row,400)
        self.assertEqual(len(self.calls),1)
        self.step(row,400)

    def test_worker_only_closure_cannot_certify_peer_exchange(self):
        d=app.live_dialogue.Dialogue('demo','lead','peer',specialist='demo')
        msg=app.live_dialogue.Message
        d._log=[msg(1,'A','C','DELEGATE',0,'task'),msg(2,'C','A','RESULT',1,'item'),
                msg(3,'A','user','FINAL',0,'item')]
        d.state='candidate'
        with self.assertRaises(ValueError):
            d.audit()
        self.assertEqual(d.state,'unresolved')

    def test_followup_cannot_skip_to_answer(self):
        self.start(400,require_followup=1)
        self.start(400,require_followup=True,limit=4)
        self.start(400,require_followup=True,limit=5,assign_on_open=True)
        self.answers=['ASK: Which ticket?', 'ANSWER: I guessed']
        row=self.step(self.step(self.start(require_followup=True)))
        self.assertEqual(row['state'],'unresolved')
        self.assertEqual(len(self.calls),2)
        self.assertNotIn('ANSWER: respond',self.calls[1][1])

    def test_followup_after_automatic_task(self):
        self.answers=['ASK: How many?', '17', 'ASK: Which site?', 'ANSWER: Cedar',
                      'ANSWER: 17 at Cedar', 'FINAL: Cedar 17']
        row=self.start(require_followup=True,assign_on_open=True,limit=6)
        for expected in ([],[],[],[[3,4]],[[3,4],[1,5]],[[3,4],[1,5]]):
            row=self.step(row)
            self.assertEqual(row['links'],expected)
        self.assertEqual(row['state'],'candidate')
        self.assertEqual([self.keys.index(k) for k,_ in self.calls],[0,2,1,0,1,0])
        self.isolated.assert_called_once()

    def test_peer_requested_task_stays_with_result(self):
        self.answers=['ASK: Count?', 'DELEGATE: task', '17', 'ANSWER: 17', 'FINAL: 17']
        row=self.start(limit=5)
        for _ in self.answers.copy():
            row=self.step(row)
        self.assertEqual(row['state'],'candidate')
        self.assertEqual(row['links'],[[2,3],[1,4]])
        self.assertEqual([self.keys.index(k) for k,_ in self.calls],[0,1,2,1,0])
        self.assertEqual(self.calls[2][1],self.plan['task'])
        self.isolated.assert_called_once()
        for key,prompt in self.calls[3:]:
            with self.subTest(peer=self.keys.index(key)):
                self.assertIn('17',prompt)
                self.assertEqual(prompt.count(self.plan['task']),1)
                self.assertNotIn('DELEGATE: task',prompt)

    def test_nested_and_standalone(self):
        self.answers=['ASK: What code?', 'ASK: Which team?', 'ANSWER: Cedar',
                      'DELEGATE: task','17','ANSWER: Cedar 17','FINAL: Cedar 17']
        row=self.start()
        parents=[]
        for expected in ([1],[1,2],[1],[1,4],[1],[],[]):
            row=self.step(row)
            self.assertEqual(row['waiting'],expected)
            parents.append(row['message']['parent'])
        self.assertEqual(row['state'],'candidate')
        self.assertEqual(parents,[0,1,2,1,4,1,0])
        self.assertEqual(row['links'],[[2,3],[4,5],[1,6]])
        self.assertEqual([self.keys.index(k) for k,_ in self.calls],[0,1,0,1,2,1,0])
        self.assertEqual(self.calls[4][1],self.plan['task'])
        self.isolated.assert_called_once()
        self.assertNotIn('First brief',self.calls[1][1])
        self.assertIn('Cedar 17',self.calls[6][1])
        self.step(row,400)

    def test_swap_and_request_from_opener(self):
        self.answers=['ASK: Input?', 'ANSWER: OK','DELEGATE: task','17','FINAL: Done']
        row=self.start(seats=[self.keys[i] for i in (1,0,2)])
        for _ in range(5):
            row=self.step(row)
        self.assertEqual([self.keys.index(k) for k,_ in self.calls],[1,0,1,2,1])
        self.assertEqual(self.calls[3][1],self.plan['task'])

    def test_user_assignment_keeps_peer_question_open(self):
        self.answers=['ASK: Count?', '17','ANSWER: I agree with 17','FINAL: 17']
        row=self.start(assign_on_open=True,limit=5)
        received=[]
        for expected in ([1],[1],[],[]):
            row=self.step(row)
            self.assertEqual(row['waiting'],expected)
            received.append(row['message'])
        self.assertEqual(row['state'],'candidate')
        self.assertEqual([m['speaker'] for m in received],list('ACBA'))
        self.assertEqual([m['parent'] for m in received],[0,0,1,0])
        self.assertEqual(received[1]['recipient'],'peers')
        self.assertEqual(self.calls[1][1],self.plan['task'])
        for _,msg in self.calls[2:]:
            self.assertIn('17',msg)
            self.assertIn(self.plan['task'],msg)
            self.assertNotIn('DELEGATE: task',msg)
        self.isolated.assert_called_once()

    def test_user_assignment_checks_stop_and_expiry(self):
        self.start(400,assign_on_open=1)
        self.start(400,assign_on_open=True,seats=self.keys[:2],task='')
        self.answers=['ASK: Count?', 'ASK: Count?']
        row=self.step(self.start(assign_on_open=True))
        self.assertEqual(row['speaker'],'C')
        self.stop(row)
        self.step(row,400)
        row=self.step(self.start(assign_on_open=True))
        self.srv.text_checks=frozenset()
        self.step(row,400)
        self.isolated.assert_not_called()
        self.assertEqual(len(self.calls),2)

    def test_user_assignment_never_repeats(self):
        self.answers=['ASK: Count?', '17', 'DELEGATE: task']
        row=self.start(assign_on_open=True)
        for _ in range(3):
            row=self.step(row)
        self.assertEqual(row['state'],'unresolved')
        self.isolated.assert_called_once()

    def test_refuse_unsupported_plans(self):
        for change in [dict(native=False),dict(limit=10),dict(limit=4),dict(epoch='old'),
                       dict(seats=self.keys[:2]),dict(seats=self.keys[1:]),
                       dict(seats=[self.keys[0]]*3),dict(seats=[self.keys[i] for i in (0,2,1)]),
                       dict(run=self.rid)]:
            self.start(400,**change)
        self.srv.phone_login=True
        self.start(403)
        self.mock.assert_not_called()

    def test_invalid_delegation_never_leaves_peers(self):
        self.answers=['ASK: Check?', 'DELEGATE: task and include the transcript']
        result=self.step(self.step(self.start()))
        self.assertEqual(result['state'],'unresolved')
        self.assertEqual(len(self.calls),2)

    def test_no_replay_or_change(self):
        row=self.start()
        self.start(400)
        self.step(row,400,text='replace')
        self.step(row,400,after=False)
        self.answers=['ASK: Which one?']
        second=self.step(row)
        self.step(row,400)
        self.srv.providers[self.keys[0]]=('A','mock-a','changed')
        self.step(second,400)
        self.assertEqual(len(self.calls),1)

    def test_stop_while_awaiting_reply(self):
        entered,release=threading.Event(),threading.Event()
        def waiting(*args,**kw):
            entered.set()
            release.wait(3)
            return self.reply(*args,**kw)
        self.mock.side_effect=waiting
        self.answers=['ASK: Any ideas?']
        row=self.start()
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.step,row,400)
            self.assertTrue(entered.wait(2))
            self.step(row,400)
            self.assertEqual(self.stop(row)['state'],'stopped')
            release.set()
            future.result()
        with closing(app.merit.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM model_receipts').fetchone()[0],0)
        self.step(row,400)

    def test_receipt_change(self):
        self.answers=['ASK: Weather?']
        row=self.step(self.start())
        with patch.object(app.dispatch_recovery,'read',return_value='different'):
            self.step(row,400)
        self.assertEqual(len(self.calls),1)

    def test_unverified_specialist_blocks_even_peer_dispatch(self):
        row=self.start()
        self.srv.text_checks=frozenset()
        self.step(row,400)
        self.start(400)
        self.mock.assert_not_called()

    def test_stop_before_first_call(self):
        row=self.start()
        self.stop(row)
        self.step(row,400)
        self.req('/api/consult',dict(run=self.run,provider=self.keys[0],text='test',
                                     request_id='dlg-'+row['id']+'-1'),400)
        self.mock.assert_not_called()

    def test_effort_binds_to_each_seat(self):
        self.start(400,efforts=['default'])
        self.start(400,efforts=['default','invented','default'])
        row=self.start(efforts=['default','high','default'])
        self.answers=['ASK: Gate?', 'ANSWER: Eight', 'FINAL: Eight']
        for _ in range(3):
            row=self.step(row)
        self.assertEqual([c.kwargs['effort'] for c in self.mock.call_args_list],
                         ['default','high','default'])

    def test_repeated_question_stays_unresolved(self):
        self.answers=['ASK: Gate?', 'ASK: Team?', 'ANSWER: Cedar', 'ASK: TEAM?']
        row=self.start()
        for _ in range(4):
            row=self.step(row)
        self.assertEqual(row['state'],'unresolved')
        self.assertIn('Repeated question',row['notice'])
        self.assertIn('Completed: "Team?" received "Cedar"',self.calls[-1][1])
        self.step(row,400)

    def test_local_format_cannot_change_recipient(self):
        from live_dialogue import decoded_action
        actions=('ASK','ANSWER','PASS')
        valid='{"kind":"ANSWER","text":"Cedar"}'
        self.assertEqual(decoded_action(valid,actions),'ANSWER: Cedar')
        echoed='{"kind":"DELEGATE","text":"DELEGATE: task"}'
        self.assertEqual(decoded_action(echoed,actions),'')
        self.assertEqual(decoded_action(echoed,('DELEGATE',)),'DELEGATE: task')
        self.assertNotEqual(decoded_action(echoed.replace('task','task plus data'),
                                           ('DELEGATE',)),'DELEGATE: task')
        for bad in [valid.replace('ANSWER','DELEGATE'),valid.replace('Cedar',''),
                    valid.replace('"text":','"text":"old","text":'),valid[:-1]+',"to":"C"}',
                    valid+'{}','null','[]','{'*1500]:
            self.assertEqual(decoded_action(bad,actions),'')

    def test_generation_options_apply_only_to_local_peers(self):
        local='ollama:qwen3:fixture'
        self.srv.providers[local]=('Local','qwen3:fixture','manifest','isolated')
        members=[self.keys[0],local,self.keys[2]]
        run=self.req('/api/room',dict(mode='selected',members=members))['run']
        row=self.start(run=run,seats=members,epoch=self.req('/api/state')['epoch'])
        self.run=run
        self.answers=['ASK: Count?', '{"kind":"DELEGATE","text":"task"}', '17',
                      '{"kind":"ANSWER","text":"17"}','FINAL: 17']
        formats=[]
        def fixture(*args,**kwargs):
            formats.append(app.consult.discussion_actions.get())
            return self.reply(*args,**kwargs)
        self.mock.side_effect=fixture
        for _ in range(5):
            row=self.step(row)
        self.assertEqual(row['state'],'candidate')
        self.assertIn('DELEGATE',formats[1])
        self.assertNotIn('DELEGATE',formats[3])
        self.assertEqual(formats[::2],[(),(),()])
        self.assertEqual(self.calls[2][1],self.plan['task'])



if __name__=='__main__':
    unittest.main()
