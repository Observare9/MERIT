"""Offline integration tests. The HTTP tests bind an ephemeral loopback port."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import workspace_app as app
from test_merit import client, call, unpack


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"Project A.db"
        self.srv = app.server(self.path,0,{"claude":("test","unused")})
        self.addCleanup(self.srv.server_close)
        t = threading.Thread(target=self.srv.serve_forever, args=(0.01,), daemon=True)
        t.start()
        self.addCleanup(self.srv.shutdown)
        self.token = self.req("/api/state")["token"]
        self.rid = self.req("/api/create",{"title":"Find a fix"})["run"]

    def req(self,uri,data=None,status=200,**headers):
        c = http.client.HTTPConnection("127.0.0.1",self.srv.server_port,timeout=4)
        self.addCleanup(c.close)
        options = {}
        if data is not None:
            options.update({"X-Merit":self.token,"Content-Type":"application/json","Origin":self.srv.origin})
        options.update(headers)
        c.request("POST" if data is not None else "GET",uri,
                  json.dumps(data) if data is not None else None, options)
        r = c.getresponse()
        content = r.read()
        self.assertEqual(r.status,status,content[:200])
        self.assertIn("frame-ancestors 'none'",r.headers["Content-Security-Policy"])
        return json.loads(content) if r.headers["Content-Type"].startswith("application/json") else content.decode()

    def events(self):
        return self.req("/api/run?id="+self.rid)["events"]

    def test_model_check_history_has_no_resend_and_distinguishes_identity(self):
        from contextlib import closing
        from uuid import uuid4
        self.req("/api/model-checks",{},403)
        self.srv.desktop=True
        self.assertEqual(self.req("/api/model-checks",{}),{"checks":[]})
        self.srv.phone_login=True
        self.req("/api/model-checks",{},403)
        self.srv.phone_login=False
        cases=[("opus","claude-opus-5-5","Reply verified · alias"),
               ("claude-opus-5-6","claude-opus-5-5","Model mismatch"),
               ("claude-sonnet-5-6","unknown","Reply verified · model unreported"),
               ("haiku","claude-haiku-5-5","Invalid receipt"),
               ("sonnet","claude-sonnet-5-6","Unconfirmed")]
        with closing(app.merit.connect(self.path,True)) as db:
            for i,(model,actual,status) in enumerate(cases):
                code=f"MERIT-{i:08X}"
                provider="claude:"+model
                q=dict(run=self.rid,request_id="check-"+str(uuid4()),provider=provider,
                       text=f"Reply with exactly {code} and nothing else. Do not use tools, files or external actions.")
                spec={provider:("test","unused",model)}
                if i==4:
                    with patch.object(app.consult,"ask",side_effect=SystemExit),self.assertRaises(SystemExit):
                        app.send(db,q,spec)
                    break
                result=("Mock","local",code,{"requested_model":model,"actual_model":actual})
                with patch.object(app.consult,"ask",return_value=result):
                    seq=app.send(db,q,spec)["seq"]
                if i==3:
                    with db:
                        db.execute("UPDATE model_receipts SET actual='changed' WHERE seq=?",(seq,))
        with patch.object(app.consult,"ask",side_effect=AssertionError("Unexpected replay")) as ask:
            app.setup(self.path)
            report=self.req("/api/model-checks",{})
            with closing(app.merit.connect(self.path)) as reader:
                self.assertEqual(report,app.last_model_checks(reader))
                self.assertEqual(reader.total_changes,0)
            ask.assert_not_called()
        self.assertEqual([x["status"] for x in report["checks"]],[x[2] for x in cases])
        self.assertNotIn("Reply with exactly",json.dumps(report))

    def test_local_boundary(self):
        for h in [{"Host":"other.example"},{"Origin":"https://evil.example"},
                  {"Sec-Fetch-Site":"cross-site"},{"X-Merit":"wrong"},{"Content-Type":"text/plain"}]:
            self.req("/api/demo",{},403,**h)
        self.req("/api/state",None,403,Host="other.example")
        self.req("/data/MERIT.db",None,404)
        self.req("/../merit.py",None,404)
        self.req("/api/schedule",{"run":self.rid,"request_id":"a"},400)

    def test_notes_checkpoints_and_native_bridge(self):
        # A new stdio client and a new HTTP connection both read the same file.
        saved = unpack(client(self.path,[call("merit_note",request_id="k",thread="a1",text="Untrusted draft")],
                       ("client-a",self.rid))[0])["seq"]
        self.assertEqual(self.events()[0]["seq"],saved)
        self.assertFalse(self.req("/api/search?q=draft")["matches"])
        self.assertEqual(self.req("/api/search?q=draft&raw=1")["matches"][0]["seq"],saved)
        pin = {"source":saved,"text":"Check latency","request_id":"idem","run":self.rid}
        first = self.req("/api/checkpoint",pin)
        self.assertEqual(first,self.req("/api/checkpoint",pin))
        resume = unpack(client(self.path,[call("merit_resume",run=self.rid)])[0])
        self.assertEqual(resume["latest_checkpoints"][0]["body"],"Check latency")
        self.assertEqual(resume["latest_checkpoints"][0]["source"],saved)
        app.setup(self.path)
        self.assertEqual(len(self.events()),2)
        self.assertIn("Check latency",self.req("/snapshot?id="+self.rid))

    def test_safe_static_assets(self):
        for uri in ("/","/style.css","/app.js","/health.js","/team.js","/team.css","/memory.js"):
            self.assertTrue(len(self.req(uri))>400)

    def test_note_retry_and_injection(self):
        d = dict(run=self.rid,client="review",thread="a",request_id="key",text="<script>bad()</script>")
        self.req("/api/note",d)
        self.req("/api/note",d)
        self.assertEqual(len(self.events()),1)
        self.assertNotIn("<script>",self.req("/snapshot?id="+self.rid))
        self.req("/api/note",dict(d,text="changed"),400)
        self.req("/api/note",dict(d,client="operator"),400)

    def test_demo_is_repeatable(self):
        val=self.req("/api/demo",{})
        self.assertEqual(val,self.req("/api/demo",{}))
        rows=self.req("/api/run?id="+val["run"])["events"]
        self.assertEqual(len(rows),7)
        self.assertTrue(all(r["kind"]=="note" for r in rows))
        self.assertIn(app.PSTACK,rows[0]["body"])

    def test_profiles_and_route(self):
        self.assertEqual(len(self.req("/api/state")["skills"]),9)
        profile={"name":"Reviewer","skills":["skill-review"],"attempts":4,"successes":3}
        self.req("/api/profiles",{"profiles":[profile]})
        self.assertEqual(self.req("/api/state")["profiles"],[profile])
        task={"task":"Evaluate pstack for agent skills","mode":"conserve"}
        self.assertEqual(self.req("/api/route",task)["candidate"],profile["name"])
        self.req("/api/profiles",{"profiles":[dict(profile,remaining=0)]})
        self.assertEqual(self.req("/api/route",task)["kind"],"blocked")
        self.req("/api/profiles",{"profiles":[dict(profile,successes=10)]},400)
        self.req("/api/route",dict(task,skill_id="../../other"),400)

    def test_public_inventory_capture(self):
        with patch.object(app.github_evidence,"inspect_repo",return_value={"sha":"b"*40,"text":"fixture"}) as fetch:
            self.req("/api/github",dict(run=self.rid,repo="org/sample",request_id="gh1"))
            fetch.assert_called_once_with("org/sample")
            self.assertEqual(self.events()[0]["thread"],"b"*40)

    def test_client_config_matches_the_current_project(self):
        import tomllib
        path="/api/connector?id="+self.rid
        for query,tail in (("",["serve","--scope",self.rid]),("&client=review",["serve","--scope",self.rid,"--capture","review",self.rid])):
            cfg=self.req(path+query)
            entry=json.loads(cfg["json"])["mcpServers"]["merit"]
            self.assertEqual(tomllib.loads(cfg["toml"])["mcp_servers"]["merit"],entry)
            self.assertEqual(entry["args"][3:], [str(self.path.resolve()),*tail])
            self.assertNotIn("--evidence",entry["args"])
        self.req(path+"&client=operator",None,400)
        self.req(path+"&client=--unsafe",None,400)

    def test_group_steps_survive_reopening(self):
        with patch.object(app.consult,"ask",return_value=("reviewer","t","advice",{"output":3})):
            for i in (1,2):
                key="grp-"+"a"*32+f"-Reply-{i}-2"
                self.req("/api/consult",dict(run=self.rid,provider="claude",request_id=key,text="check in"))
            saved=[e["round"] for e in self.events() if "round" in e]
            self.assertEqual(saved,[dict(stage="Reply",step=i,total=2,first=i==1) for i in (1,2)])

    def test_metered_cap_is_terminal_and_does_not_dispatch(self):
        self.srv.providers["gemini"]=("Gemini","fixture")
        with patch.dict(app.os.environ,MERIT_API_CALLS_PER_MINUTE="0"), patch.object(app.consult,"ask") as ask:
            result=self.req("/api/consult",dict(run=self.rid,provider="gemini",request_id="r1",text="hello"),429)
            self.assertTrue(result["terminal"])
            self.assertIn("Not sent",result["error"])
            ask.assert_not_called()
            self.assertFalse(self.events())

    def test_desktop_budget_from_consent_to_block(self):
        self.srv.providers["gemini"]=("Gemini","fixture")
        cfg=dict(enable=True,revision="",ceiling="0.80",per_call="0.40",acknowledge=True)
        self.req("/api/budget",cfg,403)
        self.srv.desktop=True
        self.assertFalse(self.req("/api/state")["budget"]["enabled"])
        call=dict(run=self.rid,provider="gemini",request_id="one",text="demo")
        with patch.object(app.consult,"ask",return_value=("test","t","ok",{})) as ask:
            self.req("/api/consult",call,429)
            self.req("/api/budget",dict(cfg,acknowledge=False),400)
            enabled=self.req("/api/budget",cfg)
            self.assertTrue(enabled["enabled"])
            self.req("/api/budget",cfg,400)
            self.req("/api/consult",call,429)
            ask.assert_not_called()
            call.update(budget_revision=enabled["revision"])
            saved=self.req("/api/consult",call)
            self.assertEqual(self.req("/api/state")["budget"]["left"],40)
            blocked=self.req("/api/budget",dict(enable=False,revision=enabled["revision"]))
            self.assertFalse(blocked["enabled"])
            self.assertEqual(blocked["used"],40)
            self.assertEqual(self.req("/api/consult",call),saved)
            self.req("/api/consult",dict(call,request_id="two"),429)
            ask.assert_called_once()
            report=self.req("/api/operations",{})["metrics"]
            self.assertEqual(report["counts"]["limited"],3)
            self.assertEqual(report["dispatch"]["count"],1)

    def test_model_request_dedup(self):
        with patch.object(app.consult,"ask",return_value=("reviewer","t","advice",{"output":3})) as ask:
            payload=dict(run=self.rid,provider="claude",request_id="r1",text="summarize")
            saved=self.req("/api/consult",payload)
            self.assertEqual(saved,self.req("/api/consult",payload))
            self.req("/api/consult",dict(payload,text="other"),400)
            ask.assert_called_once()
            self.assertEqual([x["client"] for x in self.events()],["Brief","reviewer","Receipt"])

    def test_handoff_requires_current_participant_and_cursor(self):
        run=self.req("/api/room",{"mode":"selected","members":["claude"]})["run"]
        with patch.object(app.consult,"ask",return_value=("reviewer","t","advice",{})) as ask:
            self.req("/api/consult",dict(run=run,provider="claude",request_id="r1",text="summarize"))
            history=self.req("/api/run?id="+run)
            query=dict(run=run,provider="claude",selection="latest",
                       epoch=history["epoch"],cursor=history["snapshot_seq"])
            self.assertIn("advice",self.req("/api/handoff",query)["text"])
            self.req("/api/handoff",dict(query,epoch=None),400)
            self.req("/api/handoff",dict(query,cursor=None),400)
            self.req("/api/consult",dict(run=run,provider="claude",request_id="r2",text="next"))
            self.req("/api/handoff",query,400)
            self.assertEqual(ask.call_count,2)

    def test_memory_is_desktop_only_and_has_one_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing
        path="/api/participant-memory"
        self.req(path,{},403)
        run=self.req("/api/room",{"mode":"selected","members":["claude"]})["run"]
        with patch.object(app.consult,"ask",return_value=("review","t","hello world",{})) as ask:
            result=self.req("/api/consult",dict(run=run,provider="claude",request_id="ex",text="hi"))
            self.srv.desktop=True
            h=self.req("/api/run?id="+run)
            req=dict(run=run,provider="claude",cursor=h["snapshot_seq"],epoch=h["epoch"])
            self.req(path,req,403,**{"X-Merit":"invalid"})
            self.req(path,dict(req,cursor=None),400)
            self.req(path,dict(req,epoch="old"),400)
            query=dict(req,turn=result["seq"],side="reply")
            board=self.req(path,query)
            def submit(quote):
                post=dict(query,operation="pin",source_digest=board["source_digest"],
                          start=board["body"].index(quote),quote=quote,revision=board["revision"])
                with closing(http.client.HTTPConnection("127.0.0.1",self.srv.server_port,timeout=5)) as c:
                    c.request("POST",path,json.dumps(post),{"X-Merit":self.token,
                        "Origin":self.srv.origin,"Content-Type":"application/json"})
                    r=c.getresponse()
                    r.read()
                    return r.status
            with ThreadPoolExecutor(2) as workers:
                self.assertEqual(sorted(workers.map(submit,["hello","world"])),[200,400])
            saved=self.req(path,req)
            self.assertEqual(len(saved["pins"]),1)
            self.assertNotIn("hello world",saved["text"])
            self.req("/api/note",dict(run=run,client="You",text="late",request_id="note1",thread="a"))
            self.req(path,dict(req,operation="remove",revision=saved["revision"],index=0),400)
            ask.assert_called_once()

    def test_desktop_operations_are_local_only(self):
        self.req("/api/operations",{},403)
        self.srv.desktop=True
        state=self.req("/api/operations",{})
        self.assertEqual(state["metrics"]["requests"],0)
        self.assertNotIn(self.rid,json.dumps(state))
        self.req("/api/operations",{"operation":"unexpected"},400)
        self.srv.phone_login="test"
        self.req("/api/operations",{},403)

    def test_uncertain_send_is_not_retried(self):
        with patch.object(app.consult,"ask",side_effect=TimeoutError) as ask:
            payload=dict(run=self.rid,provider="claude",request_id="r1",text="summarize")
            self.req("/api/consult",payload,400)
            self.req("/api/consult",payload,400)
            self.req("/api/consult",dict(payload,provider="other"),400)
            ask.assert_called_once()
            self.assertIn("uncertain",self.events()[-1]["body"])

    def test_command_never_contains_prompt_or_allows_tools(self):
        reply=json.dumps({"result":"output","session_id":"s1"}).encode()
        with patch.object(app.consult,"claude_path",return_value="claude.exe"), patch.object(app.consult.subprocess,"run") as run:
            run.return_value.returncode=0
            run.return_value.stdout=reply
            app.consult.ask("claude",("provider","claude.exe"),"text via stdin")
            argv=run.call_args.args[0]
            self.assertEqual(argv[argv.index("--tools")+1],"")
            self.assertIn("--safe-mode",argv)
            self.assertNotIn("text via stdin",argv)
            self.assertFalse(run.call_args.kwargs.get("shell",False))

if __name__=="__main__":
    unittest.main()
