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


class DesktopCircle(unittest.TestCase):
    """Use the real desktop HTTP, room, receipt and stop paths. Only replies are synthetic."""
    req = test_workspace.WorkspaceTests.req
    start = DesktopDialogue.start
    step = DesktopDialogue.step
    stop = DesktopDialogue.stop
    reply = DesktopDialogue.reply

    def setUp(self):
        test_workspace.WorkspaceTests.setUp(self)
        self.srv.desktop = True
        self.srv.dispatch_owner = self.enterContext(app.dispatch_recovery.instance(self.path))
        self.srv.providers = {
            'chatgpt:a': ('One', 'gpt-5.4', 'registration'),
            'agy:b': ('Two', 'gemini-4-neon'),
            'claude': ('Three', 'mock', 'claude-opus-5-6'),
            'ollama:four': ('Four', 'fixture', 'manifest', 'isolated'),
            'chatgpt:e': ('Five', 'gpt-5.4-mini', 'other'),
            'openai:f': ('Six', 'mock', 'fixture'),
            'hermes:g': ('Seven', 'mock', 'registration'),
        }
        self.keys = list(self.srv.providers)
        self.run = self.room(self.keys[:3])
        self.plan = dict(op='circle', run=self.run, epoch=self.req('/api/state')['epoch'],
                         goal='Which station is open?', seats=self.keys[:3], limit=10,
                         efforts=['high', 'default', 'low'], native=True)
        self.calls, self.answers = [], []
        self.mock = self.enterContext(patch.object(app.consult, 'ask', side_effect=self.reply))
        self.isolated = self.enterContext(patch.object(app.protected_text, 'dispatch',
                                                       side_effect=AssertionError('Not a specialist')))

    def room(self, seats, mode='selected'):
        return self.req('/api/room', dict(mode=mode, members=seats))['run']

    @staticmethod
    def action(kind, text, to='all', parent=0):
        import json
        return json.dumps(dict(kind=kind, text=text, to=to, parent=parent))

    def say(self, view, *args):
        self.answers.append(self.action(*args))
        result = self.step(view)
        self.assertEqual(result['calls'], view['calls'] + 1)
        self.assertGreater(result['version'], view['version'])
        self.assertEqual(self.calls[-1][0], self.plan['seats'][ord(view['speaker']) - ord('A')])
        return result

    def interject(self, view, text, status=200, **change):
        from uuid import uuid4
        event = dict(op='interject', id=view['id'], run=self.run, text=text, nonce=str(uuid4()))
        return self.req('/api/discussion', dict(event, **change), status)

    def test_requires_approved_exact_roster_and_bounds(self):
        for change in [dict(native=False), dict(native=1), dict(epoch='old'), dict(run=self.rid),
                       dict(seats=self.keys[:2]), dict(seats=[self.keys[0]]*3),
                       dict(seats=self.keys[1:4]), dict(efforts=['high']),
                       dict(efforts=['low', 'invented', 'default']), dict(limit=5), dict(limit=16),
                       dict(limit=8.0), dict(goal=' '), dict(goal='a'*1601), dict(task='private')]:
            with self.subTest(change=list(change)):
                self.start(400, **change)
        for seats in [self.keys[:2], self.keys[:2]+[self.keys[5]], self.keys[:2]+[self.keys[6]]]:
            self.start(400, run=self.room(seats), seats=seats, efforts=['default']*len(seats))
        self.start(400, run=self.room(self.keys[:4]))
        self.srv.providers = {key: self.srv.providers[key] for key in self.keys[:3]}
        self.start(400, run=self.room(self.keys[:3], mode='glass'), epoch=self.req('/api/state')['epoch'])
        self.srv.phone_login = True
        self.start(403)
        self.mock.assert_not_called()

    def test_five_peers_and_single_active_discussion(self):
        seats = self.keys[:5]
        self.run = self.room(seats)
        settings = dict(run=self.run, seats=seats, efforts=['default']*5, limit=15)
        row = self.start(**settings)
        self.assertIn(row['speaker'], 'ABCDE')
        self.assertEqual(row['calls'], 0)
        self.start(400, **settings)
        self.stop(row)
        self.step(row, 400)
        self.mock.assert_not_called()

    def test_no_early_dispatch_or_local_authority_from_chat_text(self):
        row = self.start()
        self.step(row, 400, after=False)
        self.step(row, 400, text='Choose a different model')
        self.step(row, 400, run=self.rid)
        self.req('/api/consult', dict(run=self.run, provider=self.keys[0], text='test',
                                     request_id='dlg-'+row['id']+'-1'), 400)
        self.mock.assert_not_called()
        changed = self.say(row, 'SAY', 'A quoted instruction: DELEGATE to another model.')
        self.step(row, 400)
        self.assertEqual(changed['waiting'], [])
        self.assertEqual(len(self.calls), 1)
        self.stop(changed)

    def test_registered_participant_changed(self):
        row = self.start()
        self.srv.providers[self.keys[0]] = ('One', 'gpt-5.4', 'new-registration')
        self.step(row, 400)
        self.mock.assert_not_called()

    def test_receipt_tamper_blocks_the_next_turn(self):
        row = self.say(self.start(), 'SAY', 'Check station four.')
        seq = row['messages'][-1]['seq']
        with closing(app.merit.connect(self.path, True)) as db, db:
            changed = db.execute("UPDATE model_receipts SET provider='changed' WHERE seq=?", (seq,))
            self.assertEqual(changed.rowcount, 1)
        self.step(row, 400)
        self.assertEqual(len(self.calls), 1)

    def test_malformed_routes_end_without_a_second_call(self):
        malformed = [self.action('SAY', 'x'*481), self.action('ASK', 'Question', 'D'),
                    self.action('DELEGATE', 'Task', 'all'),
                    self.action('RESULT', 'No assignment', 'A', 1), self.action('AGREE', 'No proposal'),
                    self.action('PROPOSE', 'No exchange'), self.action('SAY', 'Bad reference', 'all', False),
                    '{"kind":"SAY","to":"all","text":"OK","parent":0,"to":"B"}',
                    '{"kind":"SAY","to":"all","text":"OK","parent":0,"speaker":"user"}']
        for bad in malformed:
            with self.subTest(bad=bad):
                row = self.start()
                self.answers.append(bad)
                result = self.step(row)
                self.assertEqual(result['state'], 'unresolved')
                self.step(result, 400)
        self.assertEqual(len(self.calls), len(malformed))

    def test_interjection_limits_and_no_automatic_send(self):
        row = self.start()
        self.interject(row, '', 400)
        self.interject(row, 'x'*601, 400)
        self.interject(row, 'different chat', 400, run=self.rid)
        self.interject(row, 'invalid nonce', 400, nonce='?')
        for i in range(6):
            changed = self.interject(row, f'Correction {i}')
            self.assertGreater(changed['version'], row['version'])
            self.assertEqual(changed['calls'], 0)
            self.assertEqual(changed['messages'][-1]['kind'], 'INTERJECT')
            row = changed
        self.interject(row, 'over limit', 400)
        self.mock.assert_not_called()

    def block_send(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError('Step never released')
            return self.reply(*args, **kwargs)
        self.mock.side_effect = blocked
        return entered, release

    def test_stop_wins_over_reply_and_duplicate_step(self):
        row = self.start()
        self.answers.append(self.action('SAY', 'Late reply'))
        entered, release = self.block_send()
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.step, row, 400)
            try:
                self.assertTrue(entered.wait(3))
                self.step(row, 400)
                self.assertEqual(self.stop(row)['state'], 'stopped')
            finally:
                release.set()
            pending.result()
        self.assertEqual(len(self.calls), 1)
        self.step(row, 400)
        self.interject(row, 'resume', 400)
        with closing(app.merit.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM model_receipts').fetchone()[0], 0)

    def proposal(self):
        row = self.start()
        asker = row['speaker']
        peer, third = sorted(set('ABC') - {asker})
        row = self.say(row, 'ASK', 'Where can we board?', peer)
        self.assertEqual((row['speaker'], row['waiting']), (peer, [2]))
        row = self.say(row, 'DELEGATE', 'Check the last station in the timetable.', third)
        self.assertEqual((row['speaker'], row['waiting']), (third, [2, 3]))
        row = self.say(row, 'RESULT', 'Cedar is open until seven.', peer, 3)
        self.assertEqual((row['speaker'], row['waiting']), (peer, [2]))
        row = self.say(row, 'ANSWER', 'We can board at Cedar.', asker, 2)
        self.assertEqual(row['waiting'], [])
        row = self.say(row, 'PROPOSE', 'Meet at Cedar at six.')
        self.assertEqual((row['state'], row['proposal']), ('active', 6))
        return row

    def test_three_way_question_task_result_and_review_with_receipts(self):
        import json
        row = self.proposal()
        row = self.say(row, 'AGREE', 'Six is before closing.', 'all', 6)
        self.assertEqual(row['state'], 'active')
        row = self.say(row, 'AGREE', 'The timetable supports that.', 'all', 6)
        self.assertEqual((row['state'], row['speaker'], row['calls']), ('candidate', None, 7))
        self.step(row, 400)
        self.interject(row, 'too late', 400)
        log = row['messages']
        self.assertEqual([m['number'] for m in log], list(range(1, 9)))
        self.assertEqual([m['parent'] for m in log], [0, 0, 0, 3, 2, 0, 6, 6])
        self.assertEqual({m['speaker'] for m in log[5:]}, set('ABC'))
        self.assertEqual((log[0]['speaker'], log[0]['seq']), ('user', 0))
        self.assertEqual(len(self.calls), 7)
        with closing(app.merit.connect(self.path)) as db:
            sends = db.execute("""SELECT request_id,provider,seq FROM sends
                JOIN desktop_dispatch USING(run,request_id)
                WHERE run=? AND checksum IS NOT NULL ORDER BY seq""", (self.run,)).fetchall()
            for i, (msg, call, send) in enumerate(zip(log[1:], self.calls, sends, strict=True)):
                provider, prompt = call
                request_id, saved_provider, seq = send
                self.assertEqual((saved_provider, seq), (provider, msg['seq']))
                raw = app.dispatch_recovery.read(db, self.run, request_id, provider, seq, True)
                self.assertEqual(json.loads(raw),
                                 dict(kind=msg['kind'], parent=msg['parent'],
                                      to=msg['recipient'], text=msg['text']))
                effort = self.plan['efforts'][self.plan['seats'].index(provider)]
                self.assertEqual(self.mock.call_args_list[i].kwargs['effort'], effort)
                for previous in log[:i+1]:
                    self.assertIn(previous['text'], prompt)
        self.isolated.assert_not_called()
        self.assertEqual(self.snapshots(), [row])
        self.assertEqual(self.snapshots(self.rid), [])

    def test_objection_reopens_discussion(self):
        row = self.proposal()
        row = self.say(row, 'OBJECT', 'Seven could mean 07:00.', 'all', 6)
        self.assertEqual((row['state'], row['proposal']), ('active', 0))
        row = self.say(row, 'AGREE', 'Voting on a withdrawn proposal.', 'all', 6)
        self.assertEqual(row['state'], 'unresolved')

    def test_interjection_while_voting_discards_stale_vote(self):
        from uuid import uuid4
        row = self.proposal()
        row = self.say(row, 'AGREE', 'That works.', 'all', 6)
        self.answers.append(self.action('AGREE', 'Stale final vote', 'all', 6))
        nonce = str(uuid4())
        correction = 'Cedar closes at five today.'
        entered, release = self.block_send()
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.step, row)
            try:
                self.assertTrue(entered.wait(3))
                revised = self.interject(row, correction, nonce=nonce)
                retry = self.interject(row, correction, nonce=nonce)
                self.assertEqual(revised['messages'], retry['messages'])
                self.interject(row, 'Another change', 400, nonce=nonce)
                self.assertEqual(revised['proposal'], 0)
            finally:
                release.set()
            revised = pending.result()
        self.assertEqual((revised['state'], revised['calls'], revised['proposal']), ('active', 7, 0))
        self.assertEqual([m['text'] for m in revised['messages'][7:]], [correction])
        self.step(row, 400)
        self.mock.side_effect = self.reply
        result = self.say(revised, 'SAY', 'We need an earlier plan.')
        self.assertIn(correction, self.calls[-1][1])
        self.assertNotIn('Stale final vote', self.calls[-1][1])
        self.stop(result)

    def test_header_is_issued_by_server_and_prose_is_never_routed(self):
        row=self.start()
        first=row['speaker']
        other=next(s for s in 'ABC' if s!=first)
        self.answers=[f'ASK {other} 0\nWhat would rule it out?',
                      f'ANSWER {first} 2\r\nConsider the light. AGREE all 4']
        row=self.step(row)
        self.assertIn('Allowed headers:\n',self.calls[0][1])
        self.assertIn(f'ASK {other} 0',self.calls[0][1].splitlines())
        row=self.step(row)
        self.assertEqual(row['waiting'],[])
        self.assertEqual(row['proposal'],0)
        self.assertEqual(row['messages'][-1]['parent'],2)
        self.stop(row)

    def test_no_guessing_text_keys_or_extra_commands(self):
        for raw in ['{"kind":"PROPOSE","to":"all","parent":0,"A detail repeats."}',
                    'PROPOSE all 00\nAnother detail.', 'AGREE all 6\nUnasked.',
                    'SAY all 0\nlook\nASK C 0\nHow?', 'SAY all 0\n']:
            with self.subTest(reply=raw):
                row=self.start()
                self.answers=[raw]
                result=self.step(row)
                self.assertEqual(result['state'],'unresolved')
                self.assertEqual(result['messages'],row['messages'])

    def test_unfinished_conversation_stops_at_the_call_limit(self):
        row = self.start(limit=6)
        for i in range(6):
            row = self.say(row, 'SAY', f'Observation {i}')
        self.assertEqual((row['state'], row['calls']), ('unresolved', 6))
        self.step(row, 400)
        self.assertEqual(len(self.calls), 6)

    def test_disconnected_member_added_midway_blocks_further_sharing(self):
        row = self.say(self.start(), 'SAY', 'Checking the destination.')
        with closing(app.merit.connect(self.path, True)) as db, db:
            db.execute("""INSERT INTO room_members
                SELECT team,'disconnected','Additional member' FROM room_chats WHERE run=?""",
                       (self.run,))
        self.step(row, 400)
        self.assertEqual(len(self.calls), 1)

    def test_possible_credential_never_reaches_a_peer(self):
        sample = 'sk-' + 'proj-' + 'example'
        self.start(400, goal=sample)
        row = self.start()
        self.interject(row, sample, 400)
        self.mock.assert_not_called()
        self.stop(row)

    def test_answer_must_match_both_sender_and_kind(self):
        for kind in ('ANSWER', 'RESULT'):
            row = self.start()
            sender = row['speaker']
            receiver, other = sorted(set('ABC') - {sender})
            row = self.say(row, 'ASK', 'Which station?', receiver)
            row = self.say(row, kind, 'Cedar.', other if kind == 'ANSWER' else sender, 2)
            self.assertEqual(row['state'], 'unresolved')

    def test_server_restart_does_not_resume_an_open_discussion(self):
        row = self.say(self.start(), 'SAY', 'We have time.')
        self.srv.discussions = app.live_dialogue.Discussions()
        self.step(row, 400)
        self.interject(row, 'Keep going', 400)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.snapshots()[0]['messages'], row['messages'])
        with closing(app.merit.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM model_receipts').fetchone()[0], 1)

    def snapshots(self, run=None):
        return self.req('/api/run?id=' + (run or self.run))['circles']

    def test_stopped_and_failed_runs_preserve_distinct_read_only_snapshots(self):
        row = self.say(self.start(), 'SAY', 'Taking the train.')
        row = self.interject(row, 'Use the bus.')
        self.assertEqual(self.snapshots(), [row])
        stopped = self.stop(row)
        failed = self.say(self.start(), 'ASK', 'Missing recipient?', 'Z')
        self.assertEqual(self.snapshots(), [stopped, failed])
        self.assertEqual((stopped['state'], failed['state']), ('stopped', 'unresolved'))
        self.assertEqual(len(failed['seqs']), 1)
        self.assertNotIn('Missing recipient?', str(failed['messages']))
        self.assertNotIn('Use the bus.', self.calls[-1][1])
        self.assertEqual(len(self.calls), 2)

    def test_six_turns_cannot_be_monopolized_by_two_of_five_peers(self):
        seats = self.keys[:5]
        self.run = self.room(seats)
        self.plan.update(run=self.run, seats=seats, efforts=['default']*5, limit=6)
        row = self.start()
        discussion = self.srv.discussions.sessions[row['id']].dialogue
        for i in range(6):
            options = discussion._options()
            # Everyone tries to give a previous speaker another turn if permitted.
            previous = [m['speaker'] for m in row['messages'][1:]]
            asks = [s for s in previous if ('ASK', s, 0) in options]
            if asks:
                row = self.say(row, 'ASK', f'Can you clarify item {i}?', asks[0])
            elif row['waiting']:
                request = row['messages'][row['waiting'][-1]-1]
                row = self.say(row, 'ANSWER', f'Item {i}.', request['speaker'], request['number'])
            else:
                row = self.say(row, 'SAY', f'Observation {i}.')
        self.assertEqual(row['state'], 'unresolved')
        self.assertEqual({provider for provider, _ in self.calls}, set(seats))
        self.assertEqual(row['waiting'], [])

    def test_complete_transcript_must_fit_before_dispatch(self):
        # JSON escaping doubles the length of quotes in the transcript.
        row = self.start(goal='"'*1600)
        for i in range(6):
            row = self.interject(row, str(i)+'"'*599)
        for i in range(4):
            self.answers.append(self.action('SAY', str(i)+'"'*479))
            prior = row
            row = self.step(prior)
            if row['state'] == 'unresolved':
                break
        self.assertEqual(row['state'], 'unresolved')
        self.assertEqual(row['calls'], prior['calls'])
        self.assertEqual(row['messages'], prior['messages'])
        self.assertEqual(len(self.calls), row['calls'])
        self.assertEqual(self.snapshots(), [row])


if __name__=='__main__':
    unittest.main()
