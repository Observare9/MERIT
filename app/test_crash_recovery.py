"""Process exits are confined to new child processes using disposable fixtures."""
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import merit
from sentinel import receiver
import workspace_app as app
import dispatch_recovery as recovery


DESKTOP_CHILD = """
from contextlib import closing
import os,sys,json,http.client,threading
from pathlib import Path
import desktop,merit,workspace_app as app
from test_browser_http import LEAD,PROVIDERS
path=Path(sys.argv[1])
stage=sys.argv[2]
ready=threading.Event()
def discover(srv):
    srv.providers=dict(PROVIDERS)
    ready.set()
desktop._discover=discover
def ask(*args,**kw):
    if stage=='waiting':
        os._exit(73)
    return 'Fixture','mock','x'*4500,{}
app.consult.ask=ask
def visit(port):
    assert ready.wait(4)
    state=desktop.running(path,port)
    assert state['dispatch_recovery']
    headers={'Origin':desktop.origin(port),'Content-Type':'application/json','X-Merit':state['token']}
    def post(route,body):
        with closing(http.client.HTTPConnection('127.0.0.1',port,timeout=5)) as conn:
            conn.request('POST','/api/'+route,json.dumps(body),headers)
            r=conn.getresponse()
            return r.status,json.loads(r.read())
    if stage=='stopped':
        def during(*a,**kw):
            if post('stop-send',dict(run=run,request_id='once'))!=(200,{'state':'stopped'}):
                os._exit(75)
            os._exit(73)
        app.consult.ask=during
    if stage.startswith('restart'):
        def no_send(*a,**kw):
            os._exit(74)
        app.consult.ask=no_send
        run=state['runs'][0]['id']
    else:
        with closing(merit.connect(path,True)) as db:
            run=app.rooms.create(db,dict(mode='selected',members=[LEAD]),PROVIDERS)['run']
    data=dict(run=run,provider=LEAD,text='synthetic',request_id='once',return_reply=True)
    if stage.startswith('restart'):
        status,r=post('receipt',data)
        assert status==200
        if stage=='restart-saved':
            assert r['state']=='saved' and r['answer']=='x'*4500
            assert post('consult',data)[1]['answer']==r['answer']
        else:
            assert r['state']=='uncertain' and 'answer' not in r
            assert post('consult',data)[0]==400
        desktop.stop(path,port)
        return
    original=merit.connect
    def connect(*a,**kw):
        db=original(*a,**kw)
        def trace(sql):
            if stage=='before' and sql.startswith('INSERT INTO desktop_dispatch'):
                os._exit(73)
            if stage=='saving' and sql.startswith("UPDATE sends SET state='saved'"):
                os._exit(73)
        db.set_trace_callback(trace)
        return db
    merit.connect=connect
    if stage=='saved':
        app.saved_result=lambda *a: os._exit(73)
    post('consult',data)
    raise AssertionError('missed termination point')
desktop.launch(path,0,open_window=visit)
if stage.startswith('restart'):
    os._exit(73)
"""


class RecoveryBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))

    def interrupt(self,program,path,stage):
        p=subprocess.run([sys.executable,"-E","-s","-B","-c",program,str(path),stage],
                         cwd=Path(__file__).resolve().parent,capture_output=True,timeout=15)
        self.assertEqual(p.returncode,73,p.stderr[:500])
        self.assertEqual(p.stdout,b"")

    def test_real_launcher_crash_and_http_reconciliation(self):
        for stage in ("before","waiting","stopped","saving","saved"):
            with self.subTest(stage=stage):
                path=self.root/(stage+".db")
                self.interrupt(DESKTOP_CHILD,path,stage)
                if stage!="before":
                    for _ in range(2):
                        self.interrupt(DESKTOP_CHILD,path,"restart-"+stage)
                with closing(merit.connect(path,True)) as db:
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
                    self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                    for name,n in (("room_permits",0),("sends",stage!="before"),("desktop_stops",stage=="stopped"),
                                   ("desktop_dispatch",stage!="before"),("model_receipts",stage=="saved"),
                                   ("room_turns",stage=="saved")):
                        self.assertEqual(db.execute("SELECT count(*) FROM "+name).fetchone()[0],n,name)
                    self.assertEqual(db.execute("SELECT count(*) FROM events WHERE client='Receipt'").fetchone()[0],
                                     int(stage!="before"))

    def test_live_sibling_stop_and_late_reply(self):
        path=self.root/"race.db"
        app.setup(path)
        providers={"claude":("Fixture","test")}
        with closing(merit.connect(path,True)) as db, recovery.instance(path) as owner:
            run=merit.create(db,"Synthetic")
            call=dict(run=run,provider="claude",text="Test only",request_id="one",return_reply=True)
            def slow(*args,**kwargs):
                with recovery.instance(path) as sibling, closing(merit.connect(path,True)) as second:
                    self.assertNotEqual(sibling[0],owner[0])
                    self.assertEqual(app.receipt_status(second,call,providers),{"state":"started"})
                    self.assertEqual(recovery.stop(second,run,"one"),{"state":"stopped"})
                return "reviewer","mock","late",{}
            with patch.object(app.consult,"ask",side_effect=slow), self.assertRaises(app.UnconfirmedSend):
                app.send(db,call,providers,dispatch_owner=owner)
            self.assertEqual(app.receipt_status(db,call,providers),{"state":"uncertain"})
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE body='late'").fetchone()[0],0)
            self.assertFalse(db.execute("SELECT * FROM model_receipts").fetchone())
            recovery.stop(db,run,"two")
        with closing(merit.connect(path,True)) as db, recovery.instance(path) as owner:
            with patch.object(app.consult,"ask",return_value=("reviewer","mock","good",{})) as ask:
                for key in ("one","two"):
                    with self.assertRaisesRegex(ValueError,"Stopped request"):
                        app.send(db,dict(call,request_id=key),providers,dispatch_owner=owner)
                ask.assert_not_called()
                new=dict(call,request_id="three")
                result=app.send(db,new,providers,dispatch_owner=owner)
                self.assertEqual(recovery.stop(db,run,"three"),{"state":"saved"})
                self.assertEqual(app.receipt_status(db,new,providers)["answer"],"good")
                with db:
                    db.execute("UPDATE event_scope SET reply_to=NULL WHERE seq=?",(result["seq"],))
                with self.assertRaisesRegex(ValueError,"verify"):
                    app.receipt_status(db,dict(new,return_reply=False),providers)
                with self.assertRaisesRegex(ValueError,"verify"):
                    app.send(db,new,providers,dispatch_owner=owner)
                ask.assert_called_once()

    def test_receiver_before_and_after_commit(self):
        child="""
import os,sys
from sentinel import receiver
db=receiver.connect(sys.argv[1])
def before(query):
    if query.strip().upper()=='COMMIT' and sys.argv[2]=='before':
        os._exit(73)
db.set_trace_callback(before)
ack=receiver.receive(db,'bench/temp',dict(boot=22,sequence=7,utc=7200,hundredths=-5))
if sys.argv[2]=='after':
    os._exit(73)
print(ack)
"""
        for stage,expected in (("before",0),("after",1)):
            with self.subTest(stage=stage):
                path=self.root/(stage+".db")
                self.interrupt(child,path,stage)
                with closing(receiver.connect(path)) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM readings").fetchone()[0],expected)
                    ack=receiver.receive(db,"bench/temp",dict(boot=22,sequence=7,utc=7200,hundredths=-5))
                    self.assertEqual(ack,dict(sensor="bench/temp",boot=22,sequence=7))
                    self.assertEqual(db.execute("SELECT * FROM readings").fetchall(),[("bench/temp",22,7,7200,-5)])
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_interrupted_additive_migration(self):
        path=self.root/"old.db"
        app.setup(path)
        providers={"claude":("Fixture","test")}
        def snapshot(db):
            return {t:[tuple(r) for r in db.execute("SELECT * FROM "+t+" ORDER BY rowid")]
                    for t in ("runs","events","sends","model_receipts","event_scope","room_turns","room_parts")}
        with closing(merit.connect(path,True)) as db:
            run=merit.create(db,"Synthetic")
            call=dict(run=run,provider="claude",text="Test only",request_id="one")
            with patch.object(app.consult,"ask",return_value=("reviewer","t","answer",{})):
                app.send(db,call,providers)
            with patch.object(app.consult,"ask",side_effect=TimeoutError), self.assertRaises(app.UnconfirmedSend):
                app.send(db,dict(call,request_id="two"),providers)
            db.executescript("""DROP TABLE participant_memory; DROP TABLE api_reservations;
                                DROP TABLE api_budget; DROP TABLE call_links;""")
            expected=snapshot(db)
        child="""
from pathlib import Path
import os,sys,merit,workspace_app as app
original=merit.connect
def stop(query):
    if 'CREATE TABLE IF NOT EXISTS '+sys.argv[2]+'(' in query:
        os._exit(73)
def connect(*args,**kw):
    db=original(*args,**kw)
    db.set_trace_callback(stop)
    return db
def forbidden(*args,**kw):
    os._exit(74)
merit.connect=connect
app.consult.ask=forbidden
app.setup(Path(sys.argv[1]))
"""
        for stage in ("call_links","api_budget","api_reservations","participant_memory","native_sessions"):
            with self.subTest(stage=stage):
                trial=self.root/(stage+".db")
                shutil.copyfile(path,trial)
                self.interrupt(child,trial,stage)
                with patch.object(app.consult,"ask") as dispatch:
                    app.setup(trial)
                    app.setup(trial)
                    dispatch.assert_not_called()
                with closing(merit.connect(trial)) as db:
                    self.assertEqual(snapshot(db),expected)
                    self.assertEqual(db.execute("SELECT state FROM sends WHERE request_id='two'").fetchone()[0],"uncertain")
                    self.assertFalse(app.budget.status(db,"new")["enabled"])
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
                    self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchone())
                    self.assertEqual(db.execute("SELECT count(*) FROM participant_memory").fetchone()[0],0)
