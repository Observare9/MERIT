"""Desktop integration tests use disposable journals and synthetic providers only."""
from contextlib import closing
import http.client
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import dispatch_recovery
import merit
import model_profiles
import native_relay
import protected_text as protected
import workspace_app as app


class IsolatedDesktop(unittest.TestCase):
    def setUp(self):
        root=self.enterContext(tempfile.TemporaryDirectory())
        self.path=Path(root)/'test.db'
        self.provider='chatgpt:gpt-5.4:fixture'
        self.spec=('Test connection','gpt-5.4','fixture')
        self.srv=srv=self.enterContext(app.server(self.path,0,{self.provider:self.spec}))
        srv.desktop=True
        srv.dispatch_owner=self.enterContext(dispatch_recovery.instance(self.path))
        with closing(merit.connect(self.path,True)) as db:
            self.run=merit.create(db,'Only local examples')
        threading.Thread(target=srv.serve_forever,args=(.01,),daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.ask=self.enterContext(patch.object(app.consult,'ask',return_value=('Test','once','A\n\nB',{})))
        self.msg=dict(run=self.run,provider=self.provider,request_id='protected01',text='synthetic',
                      isolated_client='codex',return_reply=True)
        self.endpoint='isolated-consult'

    def req(self,route,data=None,status=200):
        with closing(http.client.HTTPConnection('127.0.0.1',self.srv.server_port,timeout=55)) as conn:
            if data is None:
                conn.request('GET','/api/'+route)
            else:
                conn.request('POST','/api/'+route,json.dumps(data),
                    {'Origin':self.srv.origin,'X-Merit':self.srv.token,'Content-Type':'application/json'})
            response=conn.getresponse()
            body=json.loads(response.read())
            self.assertEqual(response.status,status,(route,body.get('error')))
            return body

    def approved(self):
        with patch.object(protected,'synthetic',return_value={'live':False}):
            self.req('isolation',dict(action='check',client='codex',model='gpt-5.4'))
        self.assertEqual(self.req('state')['isolated_text'],{self.provider:'codex'})

    def test_catalog_and_no_implicit_enable(self):
        result=self.req('isolation',{'action':'offline'})
        self.assertEqual({r['family'] for r in result['results']},{'ollama','deepseek','gemini'})
        self.assertEqual(len({r['profile'] for r in result['results']}),6)
        for r in result['results']:
            self.assertFalse(r['live_enabled'])
            self.assertEqual(len(r['cases']),10)
        self.assertFalse(self.srv.text_checks)
        self.req('isolation',dict(action='check',client='agy',model='a'),400)
        self.req('isolation',dict(action='offline',url='https://example.invalid'),400)
        self.req(self.endpoint,self.msg,400)
        self.req('consult',self.msg,400)
        self.srv.phone_login=object()
        self.req('isolation',dict(action='list'),403)
        self.req(self.endpoint,self.msg,403)
        self.ask.assert_not_called()

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_checked_send_and_receipt_replay(self):
        self.approved()
        def transport(kind,model,text,deliver,check):
            self.assertEqual((kind,model,text),('codex','gpt-5.4','synthetic'))
            check()
            return deliver()
        with patch.object(protected,'exchange',side_effect=transport) as x:
            result=self.req(self.endpoint,self.msg)
            self.assertEqual(result['answer'],'A\n\nB')
            self.assertEqual(self.req(self.endpoint,self.msg)['answer'],result['answer'])
            self.req('consult',{k:v for k,v in self.msg.items() if k!='isolated_client'},400)
            self.assertEqual(x.call_count,1)
        self.ask.assert_called_once_with(self.provider,self.spec,'synthetic',effort='default')

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_failure_and_changed_connection_do_not_fallback(self):
        self.approved()
        self.req(self.endpoint,self.msg|dict(isolated_client='claude'),400)
        with patch.object(protected,'exchange',side_effect=RuntimeError('fixture only')):
            self.req(self.endpoint,self.msg,400)
        self.req(self.endpoint,self.msg,400)
        self.ask.assert_not_called()

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_stop_before_provider_and_before_save(self):
        self.approved()
        def stop():
            self.req('stop-send',dict(run=self.run,request_id=self.msg['request_id']))
        def before(kind,model,text,deliver,check):
            stop()
            check()
            return deliver()
        def during(kind,model,text,deliver,check):
            result=deliver()
            stop()
            check()
            return result
        for i,callback in enumerate([before,during]):
            self.msg['request_id']='case'+str(i)
            with patch.object(protected,'exchange',side_effect=callback):
                self.req(self.endpoint,self.msg,400)
            self.assertEqual(self.ask.call_count,i)
            self.assertNotEqual(self.req('receipt',self.msg)['state'],'saved')

    def reader_grant(self,via=None):
        from test_browser_http import page, HOME
        self.fetch=self.enterContext(patch.object(app.browser_reader,'fetch',side_effect=page))
        self.ask.return_value=('Test','fake','2',{})
        state=self.req('state')
        start=self.req('browse',dict(action='open',run=self.run,version=0,url=HOME))
        fields=dict(run=self.run,epoch=state['epoch'],isolated_client=protected.route(self.provider,self.spec),
                    goal='Find chapter two')
        if via:
            fields['via']=via
        approve=dict(fields,action='claim',member=self.provider,version=start['version'],snapshot=start['snapshot'])
        self.req('browse',dict(approve,snapshot='wrong'),400)
        grant=self.req('browse',approve)
        return dict(fields,actor=self.provider,version=grant['version'],token=grant['token'])

    def reader_follow(self,args):
        return dict(action='follow',index=2,**{k:args[k] for k in ('run','version','token','actor')})

    def delegated_room(self,family='chatgpt'):
        owner, spec = {
            'chatgpt':('chatgpt:gpt-6.3-astra:fixture',('Original','gpt-6.3-astra','private-owner-context')),
            'claude':('claude:b',('Original','private-owner-context','b')),
            'agy':('agy:c',('Original','c')),
            'ollama':('ollama:local',('Original','local','private-owner-context')),
        }[family]
        other='chatgpt:gpt-6-sol:fixture'
        self.srv.providers[owner]=spec
        self.srv.providers[other]=('Third','gpt-6-sol','private-third-context')
        self.srv.inventory=dict(self.srv.providers)
        self.srv.text_checks=frozenset(('codex',s[1]) for k,s in self.srv.providers.items()
                                       if k.startswith('chatgpt:'))
        with closing(merit.connect(self.path,True)) as db:
            self.run=app.rooms.create(db,dict(title='private-room-marker',mode='selected',
                     members=[self.provider,owner,other]),self.srv.providers)['run']
        return owner,other

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_cross_family_original_is_never_called(self):
        for family in ('agy','claude','ollama'):
            with self.subTest(family=family):
                self.ask.reset_mock()
                owner, other=self.delegated_room(family)
                data=self.reader_grant(owner)
                for change in (dict(via=other),dict(actor=owner),dict(native_consent=True),
                               dict(reviewers=[owner]),dict(text='private-owner-context')):
                    self.req('browser-choice',data|change,400)
                self.ask.assert_not_called()
                def transport(kind,model,text,deliver,check):
                    self.assertEqual((kind,model),('codex',self.spec[1]))
                    self.assertNotIn('private-owner-context',text)
                    self.assertNotIn(owner,text)
                    return deliver()
                with patch.object(protected,'exchange',side_effect=transport):
                    result=self.req('browser-choice',data)
                    self.req('browser-choice',data,400)
                self.assertEqual((result['via'],result['actor'],result['index']),(owner,self.provider,2))
                self.ask.assert_called_once()
                self.assertEqual(self.ask.call_args.args[0],self.provider)
                self.fetch.assert_called_once()

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_protected_reader_single_hop(self):
        owner,other=self.delegated_room()
        data=self.reader_grant(owner)
        self.assertEqual(data['actor'],self.provider)
        self.req('browse',dict(run=self.run,action='delegate',version=data['version'],child=other),400)
        for patch_data in (dict(actor=owner),dict(via=other),dict(actor=other),dict(child=other),
                           dict(reviewers=[owner]),dict(labels=['unapproved']),dict(via=self.provider),
                           dict(goal='Changed'),dict(text='private-owner-context')):
            self.req('browser-choice',data|patch_data,400)
        for key in ('via','isolated_client'):
            self.req('browser-choice',{k:v for k,v in data.items() if k!=key},400)
        self.ask.assert_not_called()
        def transport(kind,model,text,deliver,check):
            self.assertEqual((kind,model),('codex',self.spec[1]))
            return deliver()
        with patch.object(protected,'exchange',side_effect=transport) as client:
            result=self.req('browser-choice',data)
            self.assertEqual((result['via'],result['actor'],result['index']),(owner,self.provider,2))
            self.req('browser-choice',data,400)
            client.assert_called_once()
        self.ask.assert_called_once()
        self.assertEqual(self.ask.call_args.args[0],self.provider)
        for marker in ('private-owner-context','private-third-context','private-room-marker',
                       'Private body','External',owner,other,data['token']):
            self.assertNotIn(marker,client.call_args.args[2])
            self.assertNotIn(marker,self.ask.call_args.args[2])
        follow=self.reader_follow(data)
        self.req('browse',dict(follow,actor=owner),400)
        self.req('browse',follow)
        self.req('browse',follow,400)
        self.assertEqual(self.fetch.call_count,2)

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_delegation_revocation_and_expiry(self):
        owner,_=self.delegated_room()
        now=[10]
        self.srv.browser_sessions._clock=lambda:now[0]
        for cause in ('expired','lost-check','stop','late-stop','late-expiry'):
            with self.subTest(cause=cause):
                self.ask.reset_mock()
                now[0]+=100
                data=self.reader_grant(owner)
                def exchange(kind,model,text,deliver,check):
                    result=deliver() if cause.startswith('late-') else None
                    if cause in ('expired','late-expiry'):
                        now[0]+=61
                    elif cause=='lost-check':
                        self.srv.text_checks=frozenset({('codex',self.spec[1])})
                    else:
                        self.req('browse',dict(run=self.run,action='stop'))
                    return result or deliver()
                with patch.object(protected,'exchange',side_effect=exchange):
                    self.req('browser-choice',data,400)
                self.req('browse',self.reader_follow(data),400)
                self.assertEqual(self.ask.call_count,int(cause.startswith('late-')))
                self.fetch.assert_called_once()
                self.req('browse',dict(run=self.run,action='close'))
                self.srv.text_checks=frozenset(('codex',spec[1]) for spec in self.srv.providers.values())

    def change_link(self,field='url'):
        sessions=self.srv.browser_sessions
        with sessions._lock:
            sessions._rooms[self.run].page['links'][2][field]+='-changed'

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_reader_exact_approval_and_open_once(self):
        self.approved()
        data=self.reader_grant()
        self.req('browse',dict(action='delegate',run=self.run,child=self.provider,version=data['version']),400)
        for change in [dict(goal='Other'),dict(isolated_client='claude'),dict(native_consent=True),
                       dict(reviewers=['unapproved']),dict(epoch='other')]:
            self.req('browser-choice',data|change,400)
        self.req('browser-choice',{k:v for k,v in data.items() if k!='isolated_client'},400)
        self.ask.assert_not_called()
        def transport(kind,model,text,deliver,check):
            check()
            return deliver()
        with patch.object(protected,'exchange',side_effect=transport):
            choice=self.req('browser-choice',data)
            self.assertEqual((choice['index'],choice['isolated_client']),(2,'codex'))
            self.req('browser-choice',data,400)
        self.ask.assert_called_once()
        text=self.ask.call_args.args[2]
        self.assertIn('Next chapter',text)
        for value in ('Private body','Private title','External','example.org',data['token'],self.run):
            self.assertNotIn(value,text)
        follow=self.reader_follow(data)
        self.req('browse',dict(follow,index=0),400)
        self.fetch.assert_called_once()
        self.req('browse',follow)
        self.req('browse',follow,400)
        self.assertEqual(self.fetch.call_count,2)

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_reader_snapshot_and_stop_at_each_boundary(self):
        self.approved()
        for point in ('startup','after','open'):
            for field in ('url','title','stop'):
                with self.subTest(point=point,field=field):
                    self.ask.reset_mock()
                    data=self.reader_grant()
                    def interrupt():
                        if field=='stop':
                            status=self.req('browse',dict(run=self.run,action='stop'))
                            self.assertEqual(bool(status.get('delivery_uncertain')),point=='after')
                        else:
                            self.change_link(field)
                    def transport(kind,model,text,deliver,check):
                        check()
                        if point=='startup':
                            interrupt()
                        result=deliver()
                        if point=='after':
                            interrupt()
                        return result
                    with patch.object(protected,'exchange',side_effect=transport):
                        self.req('browser-choice',data,200 if point=='open' else 400)
                    if point=='open':
                        interrupt()
                    self.req('browse',self.reader_follow(data),400)
                    self.assertEqual(self.ask.call_count,int(point!='startup'))
                    self.fetch.assert_called_once()
                    self.req('browse',dict(run=self.run,action='close'))

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_reader_unapproved_choice_and_failed_transport(self):
        self.approved()
        for scenario in ('foreign-index','client-failure','revoked-check','changed-account'):
            with self.subTest(scenario=scenario):
                self.ask.reset_mock()
                data=self.reader_grant()
                self.ask.return_value=('Test','fixture','1',{})
                def transport(kind,model,text,deliver,check):
                    if scenario=='client-failure':
                        raise OSError('Synthetic startup failure')
                    if scenario=='revoked-check':
                        self.srv.text_checks=frozenset()
                    if scenario=='changed-account':
                        self.srv.providers[self.provider]=(self.spec[0],self.spec[1],'replacement')
                    return deliver()
                with patch.object(protected,'exchange',side_effect=transport):
                    self.req('browser-choice',data,400)
                    self.req('browser-choice',data,400)
                self.req('browse',self.reader_follow(data),400)
                self.assertEqual(self.ask.call_count,int(scenario=='foreign-index'))
                self.fetch.assert_called_once()
                self.req('browse',dict(run=self.run,action='close'))
                self.srv.providers[self.provider]=self.spec
                self.approved()



    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_local_reader_and_late_result(self):
        self.provider='ollama:qwen3.5:9b'
        self.spec=('Local','qwen3.5:9b','a'*64,'isolated')
        self.srv.providers[self.provider]=self.spec
        owner,_=self.delegated_room('agy')
        self.srv.text_checks|={('local',self.spec[1])}
        now=[10]
        self.srv.browser_sessions._clock=lambda:now[0]
        for late in (False,True):
            data=self.reader_grant(owner)
            def transport(k,m,text,send,check):
                self.assertEqual((k,m),('local',self.spec[1]))
                self.assertNotIn('Private body',text)
                self.assertNotIn(owner,text)
                result=send()
                if late:
                    now[0]+=61
                check()
                return result
            with patch.object(protected,'exchange',side_effect=transport):
                result=self.req('browser-choice',data,400 if late else 200)
            if not late:
                self.assertEqual(result['index'],2)
            self.req('browse',self.reader_follow(data),400 if late else 200)
            self.req('browse',dict(run=self.run,action='close'))
        self.assertEqual(self.ask.call_count,2)

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_exact_task_one_recipient(self):
        import protected_team as team
        for family,client,model in [('ollama','local','qwen3.5:9b'),
                                    ('gemini','gemini','gemini-3.1-pro-preview'),
                                    ('anthropic','claude','claude-sonnet-4-6')]:
            self.ask.reset_mock()
            peer=family+':'+model
            spec=('Peer',model) if family!='ollama' else ('Peer',model,'a'*64,'isolated')
            self.srv.providers[peer]=spec
            self.srv.inventory=dict(self.srv.providers)
            self.srv.text_checks=frozenset({('codex',self.spec[1]),(client,model)})
            with closing(merit.connect(self.path,True)) as db:
                run=app.rooms.create(db,dict(mode='selected',members=[self.provider,peer]),
                                     self.srv.providers)['run']
            text='Check this sample only.'
            plan=dict(run=run,question=text,source=text,assignment='',limit=1,members=[
                dict(provider=self.provider,client='codex',effort='default'),
                dict(provider=peer,client=client,effort='default')])
            self.req('isolated-team',plan|dict(source='Private context'),400)
            self.req('isolated-team',plan|dict(assignment='extra'),400)
            grant=self.req('isolated-team',plan)|dict(plan=plan)
            msg=dict(run=run,provider=peer,request_id=team.keys(grant['nonce'],1)[0],text=text,
                     isolated_team=grant,isolated_client=client,return_reply=True,effort='default')
            self.req(self.endpoint,msg|dict(provider=self.provider,isolated_client='codex'),400)
            self.req(self.endpoint,msg|dict(text=text+' history'),400)
            if family=='gemini':
                self.req(self.endpoint,msg,429)
                revision=self.req('budget',dict(revision='',enable=True,ceiling='1',per_call='0.10',
                                                acknowledge=True))['revision']
            if family!='ollama':
                msg['budget_revision']=revision
            self.ask.assert_not_called()
            with patch.object(protected,'exchange',side_effect=lambda k,m,t,send,check:send()):
                for _ in range(2):
                    self.assertEqual(self.req(self.endpoint,msg)['answer'],'A\n\nB')
            self.ask.assert_called_once_with(peer,spec,text,effort='default')

    def test_reject_partial_tool_wrong_and_duplicate(self):
        from protected_pipe import sample,decode
        for kind,models in protected.PIPE_MODELS.items():
            for model in models:
                obj=sample(kind,model,'ok')
                raw=json.dumps(obj).encode()
                self.assertEqual(decode(kind,model,raw),obj if kind=='local' else obj|dict(usageMetadata={}))
                with self.assertRaises(ValueError):
                    decode(kind,'wrong',raw)
                with self.assertRaises(ValueError):
                    decode(kind,model,b'{"error":false,"error":false,'+raw[1:])
                if kind=='local':
                    obj['message']['tool_calls']=[{}]
                else:
                    obj['candidates'][0]['content']['parts'].append({'functionCall':{}})
                with self.assertRaises(ValueError):
                    decode(kind,model,json.dumps(obj).encode())
                obj=sample(kind,model,'ok')
                if kind=='local':
                    obj['done']=False
                else:
                    obj['candidates'][0]['finishReason']='MAX_TOKENS'
                with self.assertRaises(ValueError):
                    decode(kind,model,json.dumps(obj).encode())

    def team(self,limit=3):
        import protected_team as team
        self.peer='chatgpt:gpt-6.3-astra:fixture'
        self.srv.providers[self.peer]=('Second connection','gpt-6.3-astra','fixture')
        self.srv.text_checks=frozenset({('codex','gpt-5.4'),('codex','gpt-6.3-astra')})
        with closing(merit.connect(self.path,True)) as db:
            self.run=app.rooms.create(db,dict(mode='selected',members=[self.provider,self.peer]),
                                      self.srv.providers)['run']
        plan=dict(run=self.run,question='design',source='MERIT task \u00b7 "design"',assignment='',limit=limit,
                  members=[dict(provider=p,client='codex',effort='default') for p in (self.provider,self.peer)])
        approval=self.req('isolated-team',plan)|dict(plan=plan)
        keys=team.keys(approval['nonce'],limit)
        answers=['Draft \u03b1','ISSUES\nCheck the detail','Revised answer']
        self.ask.side_effect=[('Test','local',text,{}) for text in answers]
        self.enterContext(patch.object(protected,'exchange',side_effect=lambda k,m,t,send,check:send()))
        return [dict(run=self.run,provider=plan['members'][i%2]['provider'],request_id=key,
                     text=team.handoff(plan,answers[:i]),isolated_team=approval,isolated_client='codex',
                     return_reply=True,effort='default') for i,key in enumerate(keys)]

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_protected_round_and_out_of_order(self):
        a,b,c=self.team()
        self.req(self.endpoint,b,400)
        self.req(self.endpoint,a)
        self.req(self.endpoint,a)
        self.req(self.endpoint,b|dict(text='changed'),400)
        self.req(self.endpoint,b|dict(provider=a['provider']),400)
        self.req(self.endpoint,b|dict(effort='high'),400)
        self.req(self.endpoint,b|dict(isolated_team=b['isolated_team']|dict(expires=0)),400)
        self.req('consult',{k:v for k,v in b.items() if not k.startswith('isolated')},400)
        self.req(self.endpoint,b)
        self.assertEqual(self.req(self.endpoint,c)['answer'],'Revised answer')
        self.assertEqual(self.ask.call_count,3)

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_stop_between_approved_stages(self):
        a,b=self.team(2)
        self.req(self.endpoint,a)
        self.req('stop-send',dict(run=self.run,request_id=b['request_id']))
        self.req(self.endpoint,b,400)
        self.ask.assert_called_once()

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_member_loss_and_restart(self):
        a,b=self.team(2)
        self.req(self.endpoint,a)
        old=self.srv.providers.pop(self.provider)
        self.req(self.endpoint,b,400)
        self.srv.providers[self.provider]=old
        self.srv.team_key=b'new test session'
        self.req(self.endpoint,b,400)
        self.ask.assert_called_once()

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_unverified_reply_cannot_unlock_review(self):
        a,b=self.team(2)
        self.ask.side_effect=None
        self.ask.return_value=('Test','local','Draft',{'truncated':True})
        self.req(self.endpoint,a,400)
        self.req(self.endpoint,b,400)
        self.ask.assert_called_once()

    @unittest.skipUnless(sys.platform=='win32','Windows isolation')
    def test_receipt_integrity_at_handoff(self):
        a,b=self.team(2)
        self.req(self.endpoint,a)
        with closing(merit.connect(self.path,True)) as db, db:
            # Simulate damaged storage in this disposable journal only.
            db.execute("DROP TRIGGER dispatch_once")
            db.execute("UPDATE desktop_dispatch SET checksum='bad' WHERE run=?",(self.run,))
        self.req(self.endpoint,b,400)
        self.ask.assert_called_once()


class TextContract(unittest.TestCase):
    @unittest.skipUnless(sys.platform=='win32','Windows socket tables')
    def test_reciprocal_pid_endpoints(self):
        import native_windows as win
        def row(state,src,dst):
            local=bytes([127,0,0,1])
            return (state.to_bytes(4,'little')+local+src.to_bytes(2,'big')+bytes(2)+
                    (local if dst else bytes(4))+dst.to_bytes(2,'big')+bytes(6))
        rows=[(1,row(5,50100,8000)),(2,row(5,8000,50100)),(2,row(2,8000,0))]
        with patch.object(win,'owned_rows',return_value=rows) as table:
            self.assertTrue(win.paired(1,2,8000))
            for bad in (rows[:2],rows[1:],rows+[(2,row(2,8200,0))],
                        [(1,row(5,50101,8000)),*rows[1:]],[(2,rows[0][1]),*rows[1:]]):
                table.return_value=bad
                self.assertFalse(win.paired(1,2,8000))

    @unittest.skipUnless(sys.platform=='win32','Windows staging')
    def test_staging_never_replaces_an_existing_client(self):
        import hashlib
        import native_windows as win
        root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        source=root/'fixture'
        source.write_bytes(b'synthetic client')
        code=root/'stage'
        code.mkdir()
        dest=code/'codex.exe'
        pin=hashlib.sha256(source.read_bytes()).hexdigest()
        with patch.dict(win.CLIENTS,{'codex':(lambda:source,pin)}):
            dest.write_bytes(b'existing')
            with self.assertRaises(FileExistsError):
                win.install_client('codex',code)
            self.assertEqual(dest.read_bytes(),b'existing')
            dest.unlink()
            self.assertEqual(win.install_client('codex',code),dest)
            self.assertEqual(dest.read_bytes(),source.read_bytes())
            dest.unlink()
            source.write_bytes(b'changed')
            with self.assertRaises(RuntimeError):
                win.install_client('codex',code)
            self.assertFalse(dest.exists())

    @unittest.skipUnless(sys.platform=='win32','Windows staging')
    def test_digest_refuses_redirected_or_replaced_files(self):
        import native_windows as win
        root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        source=root/'fixture'
        other=root/'other'
        source.write_bytes(b'fixture')
        other.write_bytes(b'other')
        with patch.object(Path,'resolve',return_value=other):
            with self.assertRaises(RuntimeError):
                win.digest(source)
        with patch.object(win.os,'fstat',return_value=other.stat()):
            with self.assertRaises(RuntimeError):
                win.digest(source)

    def test_probe_requires_one_complete_request(self):
        from types import SimpleNamespace
        import agy_probe
        server=SimpleNamespace(prompt='fixture',route=None)
        handler=SimpleNamespace(server=server,path='/models/gemini-3.1-pro-preview:streamGenerateContent')
        def submit(value):
            server.route=None
            raw=json.dumps(dict(contents=[dict(role='user',parts=[dict(text=value)])]))
            return agy_probe.Fixture.gemini(handler,raw)

        wrapped='<USER_REQUEST>\r\n fixture \n</USER_REQUEST>'
        self.assertTrue(submit('fixture'))
        self.assertTrue(submit(wrapped+' metadata'))
        for invalid in (wrapped*2, wrapped+'</USER_REQUEST>', '<USER_REQUEST>fixture', 'other'):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                submit(invalid)
            self.assertIsNone(server.route)

    def test_other_models_retries_and_proxy_are_counted_separately(self):
        script=Path(__file__).with_name('agy_probe.py')
        cfg=dict(kind='codex',model='gpt-5.4',prompt='synthetic',first='OK',tail='end',case='allowed')
        with subprocess.Popen([sys.executable,'-I','-B','-S',str(script)],stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
            try:
                proc.stdin.write(json.dumps(cfg).encode()+b'\n')
                proc.stdin.flush()
                port=int(proc.stdout.readline())
                def request(model,path='/v1/responses',method='POST'):
                    data=dict(model=model,stream=True,input=[dict(role='user',content=cfg['prompt'])])
                    with closing(http.client.HTTPConnection('127.0.0.1',port,timeout=3)) as conn:
                        conn.request(method,path,json.dumps(data) if method=='POST' else None)
                        response=conn.getresponse()
                        response.read()
                        return response.status
                self.assertEqual(request('helper'),403)
                self.assertEqual(request(cfg['model']),200)
                self.assertEqual(request(cfg['model']),403)
                self.assertEqual(request('late-helper'),403)
                self.assertEqual(request(cfg['model'],'/other'),403)
                self.assertEqual(request(None,'example.invalid:443','CONNECT'),403)
                out,err=proc.communicate(b'end\n',timeout=5)
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.assertEqual((proc.returncode,err),(0,b''))
        report=json.loads(out)
        self.assertTrue(report['completed'])
        for key,count in dict(requests=5,secondary=2,copied=2,retries=1,unexpected=1,other=1,errors=0).items():
            self.assertEqual(report[key],count,key)
        self.assertNotIn(b'synthetic',out)
        with self.assertRaises(ValueError):
            json.loads('{"model":"x","model":"y"}',object_pairs_hook=native_relay.unique)

    def test_gemini_direct_protocol_rejects_unlisted_alias(self):
        from dataclasses import replace
        profile=model_profiles.resolve('gemini','gemini-3.1-pro-preview')
        marker='E1-'+'1'*24
        self.assertEqual(profile.endpoint,'https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-pro-preview:generateContent')
        with self.assertRaises(RuntimeError):
            replace(profile,endpoint=profile.endpoint+'?changed').build(marker)
        self.assertIsNone(protected.route('gemini:fixture',('Test',profile.model)))
        raw=(b'{"modelVersion":"gemini-3.1-pro-preview","candidates":[{"index":0,"finishReason":"STOP",'
             b'"content":{"role":"model","parts":[{"text":"Hi"},{"text":"!"}]}}]}')
        self.assertEqual(model_profiles.parse(profile,[raw[:6],raw[6:]]),'Hi!')
        for bad in (raw+raw,raw[:-1],raw.replace(b'"index":0',b'"index":false'),
                    raw.replace(b'"STOP"',b'"SAFETY"'),raw.replace(b'"text":"!"',b'"functionCall":{}'),
                    raw.replace(b'"index":',b'"index":0,"index":'),raw.replace(b'"role":',b'"extra":1,"role":'),
                    raw.replace(b'"candidates":',b'"error":{},"candidates":'),raw.replace(b'pro-preview',b'flash-lite'),
                    raw.replace(b'}]}',b'},{}]}'),b'x'*262145):
            with self.assertRaises(RuntimeError):
                model_profiles.parse(profile,[bad])
        with patch('socket.socket', side_effect=AssertionError('network')):
            for name in model_profiles.FAMILIES['gemini'][1]:
                result=model_profiles.qualify(model_profiles.resolve('gemini',name))
                self.assertFalse(result['live_enabled'])
                self.assertEqual([k for k,v in result['cases'].items() if v=='completed'],['allowed','fresh'])

    def test_local_profiles_are_offline_and_separate(self):
        marker='E1-'+'a'*24
        with patch('socket.socket',side_effect=AssertionError('network')):
            for model in ('qwen3:8b','deepseek-r1:8b'):
                profile=model_profiles.resolve('ollama',model)
                self.assertNotIn('thinking',profile.build(marker))
                self.assertFalse(model_profiles.qualify(profile)['live_enabled'])
                with self.assertRaises(RuntimeError):
                    model_profiles.resolve('deepseek',model)

    def test_exact_text(self):
        for text in ('  first\n\nlast  ', 'é\n    z','a\n'):
            self.assertTrue(protected.verified_output((text+'\r\n').encode(),text))
            self.assertFalse(protected.verified_output(('prefix'+text).encode(),text))
        self.assertFalse(protected.verified_output(b'a', 'a\n'))

    def test_model_binding(self):
        body=dict(input=[dict(role='user',content='prompt')],stream=True,model='gpt-5.4')
        self.assertEqual(native_relay.identify('codex','gpt-5.4','/v1/responses',body),
                         model_profiles.fingerprint('prompt'))
        for other in ('/v1/messages','https://example.invalid/v1/responses','/v1/responses?url=x'):
            with self.assertRaises(ValueError):
                native_relay.identify('codex','gpt-5.4',other,body)
        self.assertIsNone(protected.route('agy:gpt-5.4',('wrong','gpt-5.4')))
        with self.assertRaises(ValueError):
            protected.check_sockets({'relay-listen','relay-established'},{'tcp4-established','other4-established'})
