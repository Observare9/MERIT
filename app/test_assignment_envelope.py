"""Offline broker fixtures. No live provider, API credential or worker process."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import assignment_envelope as a


def plan(name='notes.md'):
    return dict(worker='fixture',task='Revise only the named note',accept=['Give a concrete check'],
                exclude=['Do not edit other files'],inputs=[name],edit=[name],seconds=120,mode='proposal')


class Boundary(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source=self.root/'source'
        self.source.mkdir()
        self.file=self.source/'notes.md'
        self.file.write_bytes(b'Before\n')
        (self.source/'other.txt').write_bytes(b'never in packet')
        self.out=self.root/'controller'
        self.change=a.encode({'changes':{'notes.md':'After\n'}})

    def prepare(self,**options):
        return a.Assignment.prepare(self.source,plan()|options,self.out)

    def test_pristine_only_and_restore(self):
        task=self.prepare()
        copy,=task.root.glob('copy-*')
        self.assertEqual({p.name for p in copy.iterdir()},{'notes.md','.git'})
        self.assertFalse(a.git(copy,'remote'))
        self.assertEqual(a.git(copy,'rev-list','--count','HEAD').strip(),b'1')
        lease=task.issue()
        brief=lease.request('read')
        for excluded in ('never in packet',str(self.source),lease._ticket,'controller.db','fixture'):
            self.assertNotIn(excluded,brief)
        (copy/'notes.md').write_text('tamper')
        (copy/'untracked.txt').write_text('ignore')
        lease.request('submit',self.change)
        diff=task.export().read_bytes()
        self.assertIn(b'MERIT-Run-ID: '+task.run.encode(),diff)
        self.assertIn(b'MERIT-Agent: fixture',diff)
        self.assertIn(b'-Before',diff)
        self.assertNotIn(b'tamper',diff)
        clean=a.Assignment(task.root).restore()
        self.assertEqual((clean/'notes.md').read_bytes(),self.file.read_bytes())
        self.assertFalse((clean/'untracked.txt').exists())
        self.assertEqual(self.file.read_bytes(),b'Before\n')
        self.assertIsNone(task.issue())

    def test_nested_directory(self):
        (self.source/'src').mkdir()
        (self.source/'src'/'part.py').write_text('x=1')
        job=self.prepare(inputs=['src'],edit=['src/part.py'])
        self.assertEqual(a.decode(job.issue().request('read'))['files'],{'src/part.py':'x=1'})

    def test_outside_and_controls(self):
        for item in ('../other.txt','/etc/passwd','a//x.py','./notes.md','a/../notes.md',
                     r'..\other.txt','C:/notes.md','notes.md:stream','con.md','.git/config',
                     'build.py','.env','node_modules/a.js','hooks/check.sh','x/.github/run.yml',
                     'secret.txt','auth.py','file.EXE','Makefile','symlink.','a. /file.py','tests/a.py'):
            with self.subTest(item=item),self.assertRaises(ValueError):
                self.prepare(inputs=[item],edit=[item])
        self.assertFalse(self.out.exists())

    def test_hidden_child_aborts_whole_directory(self):
        sub=self.source/'src'
        sub.mkdir()
        (sub/'ok.py').write_text('x')
        (sub/'.env').write_text('dummy')
        with self.assertRaises(ValueError):
            self.prepare(inputs=['src'],edit=['src/ok.py'])
        self.assertFalse(self.out.exists())

    def test_no_hardlinks(self):
        try:
            os.link(self.file,self.source/'alias.md')
        except PermissionError:
            # AppContainer denies creation. Exercise the exact two-link stat input.
            original=a.plain
            def two_links(path):
                st=original(path)
                if path!=self.file:
                    return st
                values=list(st)
                values[3]=2
                return os.stat_result(values)
            self.enterContext(patch.object(a,'plain',side_effect=two_links))
        with self.assertRaises(ValueError):
            self.prepare()

    def test_reparse_attributes(self):
        class Reparse:
            st_mode=0o100644
            st_file_attributes=0x400
        with patch.object(Path,'lstat',return_value=Reparse()),self.assertRaises(ValueError):
            a.plain(self.file)

    def test_secret_in_named_input(self):
        for body in (b'password = '+b'x'*24,b'\x00',b'x'*65537):
            self.file.write_bytes(body)
            with self.assertRaises(ValueError):
                self.prepare()

    def test_reject_size_before_inspecting_content(self):
        with patch.object(a,'SENSITIVE') as pattern:
            pattern.search.return_value=None
            for value in ('x'*5, '\u2603\u2603', 42):
                with self.assertRaises(ValueError):
                    a.text(value,4)
            pattern.search.assert_not_called()
        self.assertEqual(a.text('pass',4),'pass')

    def test_private_key_label_is_confined_to_one_line(self):
        start='-'*5+'begin '
        end='private'+' key'
        for label in ('', 'RSA ', 'Encrypted ', start*4):
            with self.assertRaises(ValueError):
                a.text(start+label+end,256)
        separate=start+'notes\n'+end
        self.assertEqual(a.text(separate,256),separate)

    def test_limits_and_wrong_types(self):
        for change in ({'seconds':True},{'seconds':0},{'seconds':3601},{'worker':'a\nb'},
                       {'edit':['other.txt']},{'accept':[]},{'endpoint':'internet'},
                       {'inputs':['notes.md','notes.md']},{'mode':'review'}):
            with self.assertRaises(ValueError):
                self.prepare(**change)

    def test_action_policy(self):
        for operation,value in [('read','../outside'),('connect','https://example.invalid'),
                                ('shell','delete'),('shell','git status'),('credential','parent'),
                                ('registry','change'),('apply','without approval'),('spawn','helper'),
                                ('github','different-repo'),('push','origin')]:
            with self.subTest(operation=operation):
                task=self.prepare()
                lease=task.issue()
                with self.assertRaises(ValueError):
                    lease.request(operation,value)
                records=task.receipts()
                self.assertEqual(records[-1]['recipient'],'deny')
                with self.assertRaises(ValueError):
                    lease.request('read')
                with self.assertRaises(ValueError):
                    task.export()

    def test_changes_and_duplicate_fields(self):
        for body in ('{}','{"changes":{"notes.md":"x","notes.md":"y"}}',
                     '{"changes":{"../escape.md":"hi"}}','{"changes":{"other.txt":"hi"}}',
                     '{"changes":{"notes.md":"ok"},"shell":"anything"}',
                     '{"changes":{"notes.md":"Before\\n"}}','{"changes":{"notes.md":null}}'):
            task=self.prepare()
            token=task.issue()
            token.request('read')
            with self.assertRaises(ValueError):
                token.request('submit',body)
            self.assertEqual(task.receipts()[-1]['recipient'],'deny')
            with self.assertRaises(ValueError):
                task.export()
        self.assertEqual(self.file.read_bytes(),b'Before\n')

    def test_unattended_and_review(self):
        self.assertIsNone(self.prepare().issue(unattended=True))
        task=self.prepare(edit=[],mode='review')
        token=task.issue(unattended=True)
        token.request('read')
        token.request('submit','Observations only')
        self.assertEqual(task.export().suffix,'.txt')
        self.assertEqual(self.file.read_bytes(),b'Before\n')

    def test_expire_stop_and_wrong_run(self):
        first,second=self.prepare(),self.prepare()
        one,two=first.issue(),second.issue()
        wrong=a.Lease(second,one._ticket,one._until)
        with self.assertRaises(ValueError):
            wrong.request('read')
        two.request('read')
        with patch.object(a.time,'monotonic',return_value=two._until),self.assertRaises(ValueError):
            two.request('submit',self.change)
        self.assertTrue(a.Assignment(first.root).revoke())
        with self.assertRaises(ValueError):
            one.request('read')

    def test_one_use_race(self):
        task=self.prepare()
        def use(_):
            return task.issue() is not None
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(use,range(4))),1)

    def test_revoke_during_render(self):
        task=self.prepare()
        lease=task.issue()
        lease.request('read')
        begin,end=threading.Event(),threading.Event()
        def render(*args):
            begin.set()
            end.wait(3)
            return 'fake',b'late'
        with patch.object(a,'render',side_effect=render),ThreadPoolExecutor(1) as pool:
            pending=pool.submit(lease.request,'submit',self.change)
            self.assertTrue(begin.wait(2))
            self.assertTrue(task.revoke())
            end.set()
            with self.assertRaises(ValueError):
                pending.result()
        with self.assertRaises(ValueError):
            task.export()

    def test_mutated_receipt_or_output(self):
        for statement in ("UPDATE receipts SET checksum='bad' WHERE seq=1",
                          "UPDATE job SET output=X'FF'","DELETE FROM receipts WHERE action='review'"):
            task=self.prepare(mode='review',edit=[])
            token=task.issue()
            token.request('read')
            token.request('submit','Good')
            with closing(sqlite3.connect(task.path)) as db, db:
                db.execute(statement)
            with self.assertRaises(ValueError):
                task.export()

    def test_git_configuration_ignored(self):
        with patch.dict(os.environ,{'GIT_DIR':str(self.source),'GIT_CONFIG_COUNT':'bad',
                                    'GIT_AUTHOR_NAME':'Inherited','GIT_EXEC_PATH':str(self.source)}):
            task=self.prepare()
        copy,=task.root.glob('copy-*')
        self.assertEqual(a.git(copy,'log','-1','--format=%an').strip(),b'MERIT Broker')
        self.assertFalse((self.source/'HEAD').exists())

    def test_no_worker_permission_default(self):
        profiles=a.templates()
        hook=profiles['claude-settings']['hooks']['PreToolUse'][0]
        self.assertEqual((hook['matcher'],hook['hooks'][0]['command']),('.*','exit 2'))
        self.assertEqual(profiles['t3-new-thread']['runtimeMode'],'approval-required')

    @unittest.skipUnless(os.name=='nt','Windows protected route')
    def test_desktop_approved_packet_only(self):
        import test_protected_text as t
        import protected_team as team
        lab=t.IsolatedDesktop()
        self.addCleanup(lab.doCleanups)
        lab.setUp()
        srv=lab.srv
        peer='chatgpt:gpt-5.4:peer'
        srv.providers[peer]=('Peer','gpt-5.4','peer')
        srv.text_checks=frozenset({('codex','gpt-5.4')})
        task=self.prepare(worker='codex')
        packet=(task.root/'brief.json').read_text()
        with closing(t.merit.connect(lab.path,True)) as db:
            run=t.app.rooms.create(db,dict(mode='selected',members=[lab.provider,peer]),srv.providers)['run']
            spec=dict(run=run,limit=1,question=packet,source=packet,assignment='',
                      members=[dict(provider=k,client='codex',effort='default') for k in (lab.provider,peer)])
            grant=team.approve(srv,db,spec)|dict(plan=spec)
            with self.assertRaises(ValueError):
                t.app.assigned_proposal(srv,db,task,grant|dict(plan=spec|dict(source='different')))
            lab.ask.assert_not_called()
            lab.ask.return_value=('Demo','once',self.change,dict(actual_model='fixture'))
            with patch.object(t.protected,'exchange',side_effect=lambda k,m,p,send,check:send()):
                result=t.app.assigned_proposal(srv,db,task,grant)
                with self.assertRaises(ValueError):
                    t.app.assigned_proposal(srv,db,task,grant)
            lab.ask.assert_called_once_with(peer,srv.providers[peer],packet,effort='default')
            self.assertEqual(result.suffix,'.patch')
            self.assertIn('desktop',[r['recipient'] for r in task.receipts()])
            self.assertEqual(self.file.read_bytes(),b'Before\n')

    def test_missing_transport(self):
        with self.assertRaises(ValueError):
            a.text_receipt('r','k','worker','local','task','answer',{},specialist=True)


if __name__=='__main__':
    unittest.main()
