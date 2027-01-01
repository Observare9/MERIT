"""Release-specific checks use only temporary data and simulated providers."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import codex_agent
import consult
import desktop
import merit
import rooms
import workspace_app as app
from test_codex_agent import START,END,events,GOOD


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path=Path(d.name).resolve()/"db"
        app.setup(self.path)
        self.db=merit.connect(self.path,True)
        self.addCleanup(self.db.close)

    def test_native_retention_is_explicit(self):
        people={"claude":("Claude","fixture","opus"),"gemini":("Gemini","flash")}
        run=rooms.create(self.db,{"mode":"selected","members":["claude"]},people)["run"]
        payload=dict(run=run,provider="claude",request_id="r1",text="first",save_native=True)
        with patch.object(consult,"ask",return_value=("Claude-Code","s1","answer",{})) as ask:
            reply=app.send(self.db,payload,people)
            self.assertTrue(ask.call_args.kwargs["persist"])
            self.assertEqual(self.db.execute("select seq from native_sessions").fetchone()[0],reply["seq"])
            with self.assertRaises(ValueError):
                app.send(self.db,dict(payload,save_native=False),people)
            with self.assertRaises(ValueError):
                app.send(self.db,dict(payload,provider="gemini",request_id="r2",save_native=False),people)
            ask.assert_called_once()

    def test_claude_uses_isolated_tool_flags_even_when_retained(self):
        result=Mock(returncode=0,stdout=b'{"result":"ok","session_id":"s"}')
        with patch.object(consult,"claude_path",return_value="bin"),patch.object(consult.subprocess,"run",return_value=result) as run:
            consult._claude("bin","example",persist=True)
            args=run.call_args.args[0]
            self.assertNotIn("--no-session-persistence",args)
            self.assertIn("--safe-mode",args)
            self.assertEqual(args[args.index("--tools")+1],"")

    def test_codex_retention_keeps_read_only(self):
        done=Mock(returncode=0,stdout=events(*START,*END))
        with patch.object(codex_agent,"path",return_value="fixture"),patch.object(codex_agent,"_pin",return_value="verified"),patch.object(codex_agent.subprocess,"run",side_effect=[GOOD,done]) as run:
            out=codex_agent.ask("example",persist=True)
            args=run.call_args.args[0]
            self.assertNotIn("--ephemeral",args)
            self.assertIn("read-only",args)
            self.assertFalse(out[3]["ephemeral"])

    def test_large_response(self):
        from http.client import HTTPConnection
        from threading import Thread
        from contextlib import closing
        with app.server(self.path,0,{}) as server:
            worker=Thread(target=server.serve_forever,args=(.05,))
            worker.start()
            try:
                with self.db:
                    self.db.executemany("insert into runs(id,title) values (?,?)",
                                        [(str(i),"X"*140) for i in range(1200)])
                for _ in range(3):
                    with closing(HTTPConnection("127.0.0.1",server.server_port,timeout=8)) as conn:
                        conn.request("GET","/api/state")
                        resp=conn.getresponse()
                        self.assertGreater(resp.length,200_000)
                        self.assertEqual(len(json.loads(resp.read())["runs"]),1200)
            finally:
                server.shutdown()
                worker.join()

    def test_poll_marker(self):
        server=Mock(dbpath=self.path,providers={},mode="local")
        first=app.revision(server)
        self.assertEqual(first,app.revision(server))
        server.mode="hybrid"
        self.assertNotEqual(first,app.revision(server))
        second=app.revision(server)
        rooms.create(self.db,{"members":["claude"],"mode":"selected"},{"claude":("Claude","app")})
        self.assertNotEqual(second,app.revision(server))

    def test_poll_marker_with_unchanged_file_metadata(self):
        server=Mock(dbpath=self.path,providers={},mode="local")
        before=self.path.stat()
        stat=Path.stat

        def same_metadata(path, *args, **kwargs):
            if path == self.path:
                return before
            return stat(path, *args, **kwargs)

        with patch.object(Path, "stat", same_metadata):
            first=app.revision(server)
            run=merit.create(self.db,"fixture")
            second=app.revision(server)
            self.assertNotEqual(first,second)
            with self.db:
                self.db.execute("""INSERT INTO events(run,client,request_id,kind,body,thread)
                                  VALUES (?, 'test', 'poll', 'note', 'fixture', 'main')""",(run,))
            third=app.revision(server)
            self.assertNotEqual(second,third)
            self.assertEqual(third,app.revision(server))

    def test_poll_marker_during_exclusive_write(self):
        server=Mock(dbpath=self.path,providers={},mode="local")
        self.db.execute("BEGIN EXCLUSIVE")
        try:
            with patch.object(merit,"connect",wraps=merit.connect) as connect:
                marker=app.revision(server)
                connect.assert_called_once_with(self.path,timeout=0)
            self.assertEqual(marker,app.revision(server))
        finally:
            self.db.rollback()
        self.assertNotEqual(marker,app.revision(server))

    def test_local_import_reads_display_fields_only(self):
        import private_import as pi
        user=bytes([8,14,154,1,4,18,2])+b"hi"
        answer=bytes([8,15,162,1,12,10,2])+b"ok"+bytes([26,2])+b"xx"+bytes([66,2])+b"ok"
        self.assertEqual(pi.visible_step(14,user),("user","hi"))
        self.assertEqual(pi.visible_step(15,answer),("assistant","ok"))
        self.assertIsNone(pi.visible_step(15,answer[:-2]+b"xx"))
        self.assertIsNone(pi.visible_step(132,answer))

    def test_archive_source_search_and_binary_upload(self):
        import history,base64
        data=dict(source="hermes-memory",name="USER.md",encoded=base64.b64encode(b"archiveprobe").decode())
        app.action(self.db,"/api/archive/import",data,{})
        history.ingest(self.db,"text","archiveprobe")
        self.assertEqual(len(history.search(self.db,"archiveprobe")),2)
        self.assertEqual(len(history.search(self.db,"archiveprobe","Hermes memory")),1)
        self.assertEqual(len(history.listing(self.db,source="Manual")),1)
        self.assertFalse(history.search(self.db,"archiveprobe","unknown"))
        with self.assertRaises(ValueError):
            app.action(self.db,"/api/archive/import",dict(data,encoded="%%%"),{})

    def test_manifest_asset_sizes(self):
        web=app.HERE/"web"
        manifest=json.loads((web/"manifest.webmanifest").read_bytes())
        for icon in manifest["icons"]:
            self.assertIn(icon["src"],app.STATIC)
            data=(web/icon["src"][1:]).read_bytes()
            self.assertEqual(icon["sizes"],"x".join(str(int.from_bytes(data[i:i+4],"big")) for i in [16,20]))

    def test_graphical_reopen_matching_session_only(self):
        with patch.object(desktop,"DATABASE",self.path), patch.object(desktop,"_listening",return_value=True), patch.object(desktop,"_open") as opened, patch.object(desktop,"launch") as launch, patch.object(desktop,"running") as running:
            desktop._remember_address(54321)
            running.return_value={"version":merit.VERSION,"connection_mode":"hybrid"}
            desktop.main([],graphical=True)
            opened.assert_called_once_with(54321)
            running.return_value["connection_mode"]="custom"
            desktop.main([],graphical=True)
            launch.assert_called_once_with(self.path,0)
            self.assertEqual(opened.call_count,1)
