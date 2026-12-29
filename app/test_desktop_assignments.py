"""Local desktop tests with explicit synthetic text and a disposable controller store."""
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import unittest
from unittest.mock import patch

import test_workspace
import workspace_app as app


class DeskTests(unittest.TestCase):
    req = test_workspace.WorkspaceTests.req

    def setUp(self):
        test_workspace.WorkspaceTests.setUp(self)
        self.srv.desktop = True
        self.srv.dispatch_owner = self.enterContext(app.dispatch_recovery.instance(self.path))
        self.ask = self.enterContext(patch.object(app.consult, 'ask', side_effect=AssertionError('Unexpected call')))
        self.files = [dict(name='a.txt',text='Before',edit=True),
                      dict(name='rules.txt',text='Reference only',edit=False)]
        self.initial = dict(op='prepare', nonce=secrets.token_hex(16), worker='reviewer-A',
                             task='Correct the label.',accept=['Clear'],exclude=['Do not publish.'],files=self.files)

    def tearDown(self):
        self.ask.assert_not_called()

    def api(self, data, code=200):
        return self.req('/api/assignments',data,code)

    def begin(self):
        first = self.api(self.initial)
        self.ref = first['reference']
        self.target = dict(reference=self.ref,worker=first['worker'])
        return first

    def plan(self):
        self.begin()
        reply = dict(reference=self.ref,plan='Rewrite the label.',targets=['a.txt'],checks=[1])
        return self.api(dict(self.target,op='plan',reply=json.dumps(reply)))

    def approve(self):
        view = self.plan()
        return self.api(dict(self.target,op='approve',approval=view['approval']))

    def test_app_boundary(self):
        for field, value in [('desktop',False), ('phone_login',True), ('dispatch_owner',None)]:
            with patch.object(self.srv,field,value,create=True):
                self.api(self.initial,403)
        with patch.object(self.srv,'startup_build','old'):
            self.api(self.initial,400)
        self.req('/api/assignments',self.initial,403,**{'X-Merit':'wrong'})
        self.assertFalse(self.srv.assignment_desk.base.exists())

    def test_review_no_provider_or_host_path_and_restart(self):
        first = self.begin()
        self.assertEqual(first['status'],'plan-issued')
        self.assertNotIn(str(self.path.parent),first['packet'])
        packet = json.loads(first['packet'])
        self.assertEqual(packet['editable'],['a.txt'])
        self.assertEqual(set(packet['files']),{'rules.txt','a.txt'})
        self.assertNotIn('approval',first)
        self.api(self.initial,400)
        reply = dict(reference=self.ref,plan='Rewrite.',targets=['a.txt'],checks=[1])
        view = self.api(dict(self.target,op='plan',reply=json.dumps(reply)))
        self.assertEqual(view['status'],'review-plan')
        self.assertNotIn('packet',view)
        status = dict(op='status',reference=self.ref)
        self.srv.assignment_desk = app.desktop_assignments.Desk(self.path)
        self.assertEqual(self.api(status)['approval'],view['approval'])
        approve = dict(self.target,op='approve',approval=view['approval'])
        issued = self.api(approve)
        self.assertEqual(issued['status'],'proposal-issued')
        self.assertNotIn('approval',issued)
        self.assertNotIn('packet',self.api(status))
        self.api(approve,400)
        data = dict(reference=self.ref,changes={'a.txt':'After'})
        action = dict(self.target,op='submit',reply=json.dumps(data))
        review = self.api(action)
        self.assertEqual(review['status'],'review')
        self.assertIn('MERIT-Agent: unverified',review['patch'])
        self.assertNotIn('Reference only',review['patch'])
        self.assertEqual(self.api(dict(op='list'))['runs'],[self.ref])
        self.assertEqual(self.api(status)['patch'],review['patch'])
        self.assertEqual(self.files[0]['text'],'Before')
        self.api(action,400)
        self.assertEqual(self.api(status)['checksum'],review['checksum'])
        if node := shutil.which('node'):
            js = "const f=require('./web/assignments.js');console.log(JSON.stringify(f(require('fs').readFileSync(0,'utf8'))))"
            result = subprocess.run([node,'-e',js],cwd=Path(__file__).parent,input=review['patch'].encode(),
                                    capture_output=True,check=True,timeout=5)
            self.assertEqual(json.loads(result.stdout),[dict(path='a.txt',added=1,removed=1)])

    def test_denied_paths_and_no_ambient_source(self):
        self.api(dict(self.initial,source='.'),400)
        for name in ('../a.txt','C:/a.txt','private/info.md','.env','sub/../../a.txt','CON.txt'):
            self.files[0]['name']=name
            self.api(self.initial,400)
        self.api(dict(op='status',reference='../runs'),400)
        self.assertEqual(self.api(dict(op='list'))['runs'],[])

    def test_stop_and_missing_context(self):
        self.begin()
        need = json.dumps(dict(reference=self.ref,need='What is the unit?'))
        response=self.api(dict(self.target,op='plan',reply=need))
        self.assertEqual(response['status'],'needs-context')
        self.assertNotIn('packet',response)
        self.initial['nonce']=secrets.token_hex(16)
        self.approve()
        stopped=self.api(dict(op='stop',reference=self.ref))
        self.assertEqual(stopped['status'],'revoked')
        self.assertNotIn('packet',stopped)
        self.api(dict(self.target,op='submit',reply='{}'),400)

    def test_wrong_reference_cannot_cross_runs(self):
        self.begin()
        old=self.ref
        self.initial['nonce']=secrets.token_hex(16)
        self.approve()
        raw=json.dumps(dict(reference=old,changes={'a.txt':'After'}))
        self.api(dict(self.target,op='submit',reply=raw),400)
        self.assertEqual(self.api(dict(op='status',reference=self.ref))['status'],'denied')

    def test_read_only_target_refused_atomically(self):
        self.approve()
        raw=json.dumps(dict(reference=self.ref,changes={'a.txt':'After','rules.txt':'Changed'}))
        self.api(dict(self.target,op='submit',reply=raw),400)
        view=self.api(dict(op='status',reference=self.ref))
        self.assertEqual(view['status'],'denied')
        self.assertNotIn('patch',view)

    def auto_prepare(self):
        self.auto_mock = self.enterContext(patch.object(
            self.srv.assignment_desk, 'deliver', side_effect=self.auto_reply))
        first = self.api(dict(self.initial, nonce=secrets.token_hex(16),
                              worker='Claude', delivery='claude-sonnet-5-6'))
        self.auto_mock.assert_not_called()
        self.ref = first['reference']
        self.auto_status = dict(op='status', reference=self.ref)
        self.auto_plan = dict(op='send-plan', reference=self.ref, preview_hash=first['preview_hash'])
        self.assertRegex(first['preview_hash'], r'^[0-9a-f]{64}$')
        self.assertNotIn('approval', first)
        self.auto_packet = json.loads(first['packet'])
        self.assertEqual(self.auto_packet['reference'], self.ref)
        self.assertEqual(self.auto_packet['editable'], ['a.txt'])
        self.assertNotIn(str(self.path.parent), first['packet'])
        self.auto_replies = dict(
            plan=json.dumps(dict(reference=self.ref, plan='Correct the label.', targets=['a.txt'], checks=[1])),
            proposal=json.dumps(dict(reference=self.ref, changes={'a.txt':'After'})))

    def auto_reply(self, task, stage, packet, guard):
        self.assertEqual(task.run, self.ref)
        self.assertIn(stage, ('plan', 'proposal'))
        self.assertEqual(packet, self.auto_packet if stage == 'plan' else self.auto_preview)
        guard()
        import assignment_delivery as svc
        with task.transaction() as db:
            task.verify(db)
            task.log(db, 'outbound-' + stage, dict(model=svc.MODEL, account='a'*64,
                     binary=svc.CLIENT_PIN, system=svc.env.digest(svc.SYSTEM),
                     prompt=svc.env.digest(svc.env.encode(packet)), isolation='supervised-native'))
        return self.auto_replies[stage]

    def auto_review_plan(self):
        view = self.api(self.auto_plan)
        self.assertEqual(view['status'], 'review-plan')
        self.assertEqual(self.auto_mock.call_count, 1)
        self.assertEqual(self.auto_mock.call_args.args[1], 'plan')
        self.auto_preview = view['preview']
        self.assertEqual(self.auto_preview['approved_plan'], json.loads(self.auto_replies['plan']))
        self.auto_proposal = dict(op='send-proposal', reference=self.ref, approval=view['approval'])

    def auto_reopen(self):
        self.srv.assignment_desk = app.desktop_assignments.Desk(self.path)
        self.auto_mock = self.enterContext(patch.object(
            self.srv.assignment_desk, 'deliver', side_effect=self.auto_reply))
        view = self.api(self.auto_status)
        self.auto_mock.assert_not_called()
        return view

    def test_auto_review_reopen_and_stop_completed(self):
        self.auto_prepare()
        self.auto_review_plan()
        reopened = self.auto_reopen()
        self.assertEqual(reopened['approval'], self.auto_proposal['approval'])
        self.assertEqual(reopened['preview'], self.auto_preview)
        self.api(self.auto_plan, 400)
        self.auto_mock.assert_not_called()
        result = self.api(self.auto_proposal)
        self.assertEqual(result['status'], 'review')
        self.assertIn('+After', result['patch'])
        self.assertNotIn('Reference only', result['patch'])
        self.assertEqual(self.files[0]['text'], 'Before')
        self.assertEqual(self.auto_mock.call_count, 1)
        self.assertEqual(self.auto_mock.call_args.args[1], 'proposal')
        stopped = self.api(dict(self.auto_status, op='stop'))
        for view in (stopped, self.auto_reopen()):
            self.assertEqual(view['status'], 'review')
            self.assertEqual(view['checksum'], result['checksum'])
            self.assertEqual(view['patch'], result['patch'])
        self.api(self.auto_proposal, 400)
        self.auto_mock.assert_not_called()

    def test_auto_no_manual_import_or_approval(self):
        self.auto_prepare()
        target = dict(reference=self.ref, worker='Claude')
        self.api(dict(target, op='plan', reply=self.auto_replies['plan']), 400)
        self.api(dict(target, op='submit', reply=self.auto_replies['proposal']), 400)
        self.auto_mock.assert_not_called()
        self.auto_review_plan()
        self.api(dict(target, op='approve', approval=self.auto_proposal['approval']), 400)
        self.api(dict(target, op='submit', reply=self.auto_replies['proposal']), 400)
        self.assertEqual(self.api(self.auto_status)['status'], 'review-plan')
        self.assertEqual(self.auto_mock.call_count, 1)
        self.assertEqual(self.api(self.auto_proposal)['status'], 'review')
        self.assertEqual(self.auto_mock.call_count, 2)

    def test_auto_grants_bound_to_stage_and_preview(self):
        self.auto_prepare()
        old_plan = self.auto_plan
        self.auto_review_plan()
        old_proposal = self.auto_proposal
        self.auto_prepare()
        self.assertNotEqual(self.auto_plan['preview_hash'], old_plan['preview_hash'])
        self.api(dict(old_proposal, reference=self.ref), 400)
        self.api(dict(old_plan, reference=self.ref), 400)
        self.api(dict(self.auto_plan, packet=self.auto_packet), 400)
        self.auto_mock.assert_not_called()
        self.auto_review_plan()
        self.api(dict(old_proposal, reference=self.ref), 400)
        self.api(dict(self.auto_proposal, approval=self.auto_plan['preview_hash']), 400)
        self.assertEqual(self.auto_mock.call_count, 1)
        self.assertEqual(self.api(self.auto_proposal)['status'], 'review')
        self.assertEqual(self.auto_mock.call_count, 2)

    def test_auto_duplicate_approval_while_in_flight(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        self.auto_prepare()
        self.auto_review_plan()
        entered, release = Event(), Event()
        def held(task, stage, packet, guard):
            reply = self.auto_reply(task, stage, packet, guard)
            entered.set()
            self.assertTrue(release.wait(3))
            guard()
            return reply
        self.auto_mock.side_effect = held
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.api, self.auto_proposal)
            try:
                self.assertTrue(entered.wait(2))
                self.api(self.auto_proposal, 400)
            finally:
                release.set()
            self.assertEqual(future.result(timeout=5)['status'], 'review')
        self.assertEqual([c.args[1] for c in self.auto_mock.call_args_list], ['plan', 'proposal'])

    def test_auto_crash_does_not_resend_on_reopen(self):
        class Interrupted(BaseException):
            pass
        for stage in ('plan', 'proposal'):
            with self.subTest(stage=stage):
                self.auto_prepare()
                if stage == 'proposal':
                    self.auto_review_plan()
                request = self.auto_plan if stage == 'plan' else self.auto_proposal
                self.auto_mock.side_effect = Interrupted
                with self.assertRaises(Interrupted):
                    self.srv.assignment_desk.handle(request)
                self.assertEqual(self.auto_mock.call_args.args[1], stage)
                view = self.auto_reopen()
                self.assertNotIn('patch', view)
                self.api(request, 400)
                self.auto_mock.assert_not_called()

    def test_auto_stop_discards_late_reply(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        for stage in ('plan', 'proposal'):
            with self.subTest(stage=stage):
                self.auto_prepare()
                if stage == 'proposal':
                    self.auto_review_plan()
                request = self.auto_plan if stage == 'plan' else self.auto_proposal
                entered, release, refused = Event(), Event(), Event()
                def held(task, name, packet, guard):
                    reply = self.auto_reply(task, name, packet, guard)
                    entered.set()
                    self.assertTrue(release.wait(3))
                    with self.assertRaises(ValueError):
                        guard()
                    refused.set()
                    # Simulate a transport that ignores cancellation and returns anyway.
                    return reply
                self.auto_mock.side_effect = held
                with ThreadPoolExecutor(1) as pool:
                    future = pool.submit(self.api, request, 400)
                    try:
                        self.assertTrue(entered.wait(2))
                        stopped = self.api(dict(self.auto_status, op='stop'))
                        self.assertEqual(stopped['status'], 'revoked')
                    finally:
                        release.set()
                    future.result(timeout=5)
                self.assertTrue(refused.is_set())
                view = self.auto_reopen()
                self.assertEqual(view['status'], 'revoked')
                self.assertNotIn('approval', view)
                self.assertNotIn('patch', view)
                self.api(request, 400)
                self.auto_mock.assert_not_called()

    def test_auto_duplicate_plan_and_modified_document(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        self.auto_prepare()
        entered, release = Event(), Event()
        def held(*args):
            reply = self.auto_reply(*args)
            entered.set()
            self.assertTrue(release.wait(4))
            return reply
        self.auto_mock.side_effect = held
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.api, self.auto_plan)
            try:
                self.assertTrue(entered.wait(3))
                self.api(self.auto_plan, 400)
            finally:
                release.set()
            approved = future.result(timeout=5)
        root = self.srv.assignment_desk.base
        source, = (root / 'inputs').iterdir()
        (source/'rules.txt').write_text('Reference onlY')
        self.api(dict(op='send-proposal',reference=self.ref,approval=approved['approval']),400)
        self.assertEqual(self.auto_mock.call_count, 1)

    def test_auto_invalid_route_and_budget(self):
        for route in ('anthropic', None, 'claude', 'other', False):
            self.api(dict(self.initial,worker='Claude',delivery=route),400)
        self.api(dict(self.initial,delivery='claude-sonnet-5-6'),400)
        self.files[0]['text']='a'*8300
        self.api(dict(self.initial,worker='Claude',delivery='claude-sonnet-5-6'),400)
        self.assertEqual(self.api(dict(op='list'))['runs'], [])

    def test_auto_wrong_response_and_resume(self):
        self.auto_prepare()
        self.auto_replies['plan'] = '{"reference":"wrong","need":"Another file"}'
        self.api(self.auto_plan,400)
        self.assertEqual(self.auto_reopen()['status'],'denied')
        self.api(self.auto_plan,400)
        self.auto_mock.assert_not_called()

    def test_subscription_and_result_validation(self):
        import assignment_delivery as service
        identity=dict(loggedIn=True,authMethod='claude.ai',apiProvider='firstParty',
                      subscriptionType='max',email='worker@example.invalid',orgId='test')
        stamp=service.account(identity,'run')
        self.assertNotEqual(stamp,service.account(identity,'another'))
        self.assertNotEqual(stamp,service.account(dict(identity,orgId='changed'),'run'))
        for edit in (dict(loggedIn=False),dict(apiKeySource='environment'),dict(subscriptionType=None),
                     dict(apiProvider='other'),dict(authMethod='api'),dict(orgId=None)):
            with self.assertRaises(ValueError):
                service.account(dict(identity,**edit),'run')
        result=dict(type='result',subtype='success',is_error=False,stop_reason='end_turn',num_turns=1,
                    modelUsage={service.MODEL:{}},result='{}')
        self.assertEqual(service.reply(result),'{}')
        for edit in (dict(is_error=True),dict(num_turns=2),dict(modelUsage={'other':{}}),
                     dict(permission_denials=[1]),dict(stop_reason='tool_use'),dict(stop_reason='max_tokens')):
            with self.assertRaises(ValueError):
                service.reply(dict(result,**edit))

    @unittest.skipUnless(__import__('sys').platform == 'win32','Windows client')
    def test_supervised_delivery_scrubs_keys_and_refuses_account_switch(self):
        import assignment_delivery as service
        import native_windows as win
        import os
        srv=self.srv
        path='C:/synthetic/claude.exe'
        srv.providers={'claude':('Claude',path)}
        first=self.api(dict(self.initial,worker='Claude',delivery=service.MODEL))
        reference=first['reference']
        self.enterContext(patch.dict(os.environ,{'ANTHROPIC_API_KEY':'mock-key-only','HTTPS_PROXY':'invalid'}))
        self.enterContext(patch.object(service.consult,'claude_path',return_value=path))
        self.enterContext(patch.object(win,'digest',return_value=win.CLIENTS['claude'][1]))
        calls=[]
        def invoke(exe,args,folder,settings,packet,guard,seconds):
            guard()
            self.assertFalse(list(Path(folder).iterdir()))
            self.assertFalse({'ANTHROPIC_API_KEY','HTTPS_PROXY','PATH','CLAUDE_CONFIG_DIR'} & settings.keys())
            self.assertEqual(exe,path)
            if 'auth' in args:
                self.assertEqual(packet,b'')
                return dict(loggedIn=True,authMethod='claude.ai',apiProvider='firstParty',
                            subscriptionType='pro',email='a@example.invalid',orgId='b' if calls else 'a')
            calls.append(packet)
            self.assertEqual(args[args.index('--tools')+1],'')
            self.assertTrue({'--safe-mode','--restricted','--strict-mcp-config','--no-session-persistence'} <= set(args))
            self.assertEqual(packet,first['packet'].encode())
            return dict(type='result',subtype='success',is_error=False,stop_reason='end_turn',num_turns=1,
                        modelUsage={service.MODEL:{}},result=json.dumps(dict(reference=reference,plan='Fix.',targets=['a.txt'],checks=[1])))
        with patch.object(service,'command',side_effect=invoke):
            planned=self.api(dict(op='send-plan',reference=reference,preview_hash=first['preview_hash']))
            self.assertIn('outbound-plan',planned['events'])
            self.api(dict(op='send-proposal',reference=reference,approval=planned['approval']),400)
        closed=self.api(dict(op='status',reference=reference))
        self.assertEqual(len(calls),1)
        self.assertEqual(closed['status'],'revoked')
        self.assertNotIn('outbound-proposal',closed['events'])

    def test_auto_audit_rejects_missing_outbound_record(self):
        self.auto_prepare()
        self.auto_review_plan()
        self.auto_mock.side_effect = lambda *args: self.auto_replies['proposal']
        self.api(self.auto_proposal,400)
        view = self.api(self.auto_status)
        self.assertEqual(view['status'],'denied')
        self.assertNotIn('patch',view)
        self.assertNotIn('review',view['events'])

    def test_auto_review_evidence_survives_reopen(self):
        self.auto_prepare()
        self.auto_review_plan()
        preview = self.api(self.auto_status)['evidence']
        self.assertEqual(preview,dict(phase='approval-needed',attempts=1,uncertain=False,approval=False))
        view = self.api(self.auto_proposal)
        self.assertEqual(view['evidence'],dict(phase='review',attempts=2,uncertain=False,approval=True))
        self.assertEqual(self.auto_reopen()['evidence'],view['evidence'])

    def test_auto_interruption_never_means_unsent(self):
        self.auto_prepare()
        class Crash(BaseException): pass
        def interrupted(*args):
            self.auto_reply(*args)
            raise Crash()
        self.auto_mock.side_effect = interrupted
        with self.assertRaises(Crash):
            self.srv.assignment_desk.handle(self.auto_plan)
        view = self.auto_reopen()
        self.assertEqual(view['evidence'],dict(phase='plan-pending',attempts=1,uncertain=True,approval=False))
        self.assertEqual(self.api(dict(self.auto_status,op='stop'))['evidence'],
                         dict(phase='stopped',attempts=1,uncertain=True,approval=False))
        self.auto_mock.assert_not_called()
