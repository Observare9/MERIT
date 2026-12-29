"""Exercise only synthetic workspaces, including all three trust boundaries."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import json
import tempfile
import threading
import unittest
import merit
import workspace_app as app


class FleetTests(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path=Path(root.name)/"test.db"
        app.setup(self.path)
        self.db=merit.connect(self.path,True)
        self.addCleanup(self.db.close)
        self.run=merit.create(self.db,"Example")
        self.providers={f"ollama:qwen3:{i}b":(f"Qwen-{i}",f"qwen3:{i}b","test") for i in range(1,11)}
        self.a,self.b=list(self.providers)[:2]
        self.msg=dict(provider=self.a,run=self.run,request_id="private1",text="private-prompt")
        self.result=("Ollama","one-shot","private-response",{"actual_model":"test-v1"})

    def ctx(self,provider):
        data=dict(question="Next question",run=self.run,history=True,provider=provider,scope="forged")
        return app.action(self.db,"/api/context",data,self.providers)["prompt"]

    def test_same_label_is_not_authority(self):
        merit.record(self.db,self.run,"Ollama","forged","other-note","one-shot")
        with patch.object(app.consult,"ask",return_value=self.result):
            app.send(self.db,self.msg,self.providers)
        self.assertIn("private-prompt",self.ctx(self.a))
        self.assertIn("private-response",self.ctx(self.a))
        self.assertNotIn("other-note",self.ctx(self.a))
        for other in [None,self.b,"unknown"]:
            self.assertEqual(self.ctx(other),"Next question")
        with closing(merit.connect(self.path)) as reopened:
            self.assertEqual(len(app.roster(reopened,self.providers)),10)
            self.assertEqual(app.roster(reopened,self.providers)[0]["last"]["actual"],"test-v1")
            self.assertIsNone(app.roster(reopened,self.providers)[1]["last"])

    def test_model_id_change_and_packet_recursion(self):
        providers={"gemini":("Test","old")}
        key=dict(self.msg,provider="gemini",text=app.context_pack.RULES+json.dumps(
            {"question":"single turn","untrusted_documents":["sensitive-material"]}))
        with patch.object(app.consult,"ask",return_value=self.result):
            key["budget_revision"]=app.budget.configure(self.db,"test",dict(
                revision="",enable=True,ceiling="10",per_call="1",acknowledge=True))["revision"]
            app.send(self.db,key,providers,budget_session="test")
        self.providers=providers
        self.assertIn("single turn",self.ctx("gemini"))
        self.assertNotIn("sensitive-material",self.ctx("gemini"))
        providers["gemini"]=("Test","new")
        self.assertEqual(self.ctx("gemini"),"Next question")
        with self.assertRaises(ValueError):
            app.send(self.db,key,providers)

    def test_failure_effort_and_replay(self):
        with patch.object(app.consult,"ask",side_effect=TimeoutError) as call:
            for effort in ("bad","on","off","on"):
                with self.assertRaises(ValueError):
                    app.send(self.db,dict(self.msg,effort=effort),self.providers)
            self.assertEqual(call.call_count,1)
        self.assertEqual(self.ctx(self.a),"Next question")
        self.assertFalse(app.active)

    def test_active_and_parallel_separation(self):
        gate=threading.Barrier(3)
        release=threading.Event()
        errors=[]
        def fake(p,config,text,effort):
            gate.wait(6)
            if not release.wait(7): raise TimeoutError()
            return "Ollama","one-shot",text+"-result",{"actual_model":config[1]}
        def invoke(index,key):
            try:
                with closing(merit.connect(self.path,True)) as db:
                    app.send(db,dict(self.msg,provider=key,request_id="demo"+str(index),
                         text="marker"+str(index),effort="on"),self.providers)
            except Exception as e: errors.append(e)
        with patch.object(app.consult,"ask",side_effect=fake):
            threads=[threading.Thread(target=invoke,args=(i,k)) for i,k in enumerate([self.a,self.b])]
            for t in threads:t.start()
            try:
                gate.wait(7)
                self.assertEqual([p["status"] for p in app.roster(self.db,self.providers)],["Working"]*2+["Ready"]*8)
            finally:
                release.set()
                for t in threads:t.join(8)
        self.assertFalse(errors)
        self.assertNotIn("marker1",self.ctx(self.a))
        self.assertNotIn("marker0",self.ctx(self.b))
        self.assertIn("marker0-result",self.ctx(self.a))

    def test_scoped_native_connector(self):
        other=merit.create(self.db,"Other")
        seq=merit.record(self.db,other,"You","note","Other")
        merit.record(self.db,other,"operator","pin","other-unique",source=seq)
        rows=merit.query(self.db,"merit_runs",{},run=self.run)["runs"]
        self.assertEqual([x["id"] for x in rows],[self.run])
        self.assertFalse(merit.query(self.db,"merit_search",{"terms":"unique"},run=self.run)["matches"])
        with self.assertRaises(ValueError):
            merit.query(self.db,"merit_resume",{"run":other},run=self.run)

    def test_private_archive_never_available_implicitly(self):
        app.action(self.db,"/api/archive/import",{"source":"text","text":"privateballoon"},self.providers)
        p=app.action(self.db,"/api/context",dict(question="privateballoon",provider=self.a,library=True),self.providers)
        self.assertEqual(p["sources"],[])
        self.assertNotIn("privateballoon",json.dumps(app.knowledge.export_bundle(self.db)))
