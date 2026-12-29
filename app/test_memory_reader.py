"""Real stdio exchanges against disposable, exported memory files."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import memory_reader as reader
import merit
import participant_memory as memory
import rooms
import workspace_app as app


class MemoryReaderTests(unittest.TestCase):
    def snapshot(self,provider,label,quote):
        journal=self.root/(label+".db")
        app.setup(journal)
        providers={provider:(label,"test")}
        with closing(merit.connect(journal,True)) as db:
            run=rooms.create(db,{"mode":"selected","members":[provider]},providers)["run"]
            req=dict(run=run,provider=provider)
            answer="Skip this. "+quote+". Skip this too."
            with patch.object(app.consult,"ask",return_value=("author","test",answer,{})):
                sent=app.send(db,dict(req,text="PRIVATE_CANARY",request_id="one",
                                     native_consent=provider=="agy"),providers)
            with db:
                db.execute("BEGIN IMMEDIATE")
                data=memory.board(db,dict(req,operation="pin",side="reply",turn=sent["seq"],
                    quote=quote,start=11,source_digest=memory.digest(answer),revision=""),providers)
        text,digest=data["text"],data["digest"]
        path=self.root/("MERIT-memory-"+provider+"-"+digest[:12]+".txt")
        path.write_bytes(text.encode())
        cmd=next(iter(reader.configuration(path,digest)["mcpServers"].values()))
        return text,digest,path,cmd

    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.text,self.digest,self.path,self.cmd=self.snapshot("claude","A","Selected Ω")
        self.init=[dict(jsonrpc="2.0",id=0,method="initialize",params={"protocolVersion":"2025-06-18"}),
                   dict(jsonrpc="2.0",method="notifications/initialized")]
        self.call=dict(jsonrpc="2.0",id=2,method="tools/call",params=dict(name=reader.TOOL,arguments={}))

    def send(self,*msgs):
        args=[self.cmd["command"],*self.cmd["args"]]
        stdin="".join(json.dumps(m)+"\n" for m in msgs).encode()
        out=subprocess.run(args,input=stdin,capture_output=True,timeout=6,check=True)
        self.assertFalse(out.stderr)
        self.assertNotIn(b"PRIVATE_CANARY",out.stdout)
        return [json.loads(line) for line in out.stdout.splitlines()]

    def test_real_roundtrip_and_scope(self):
        result=self.send(self.call,*self.init,dict(jsonrpc="2.0",id=1,method="tools/list"),
                         self.call,dict(self.call,params=dict(name="merit_history")),
                         dict(self.call,params=dict(name=reader.TOOL,arguments=dict(run="other"))))
        self.assertIn("error",result[0])
        self.assertEqual(result[1]["result"]["protocolVersion"],"2025-06-18")
        self.assertEqual([x["name"] for x in result[2]["result"]["tools"]],[reader.TOOL])
        text=result[3]["result"]["content"][0]["text"]
        self.assertEqual(text,self.text)
        self.assertNotIn("Skip",text)
        self.assertIn("Selected Ω",text)
        for r in result[-2:]:
            self.assertIn("error",r)

    def test_no_automatic_substitution(self):
        state={"ready":True}
        def call():
            return reader.rpc(self.call,state,self.path,self.digest)["result"]
        self.assertFalse(call().get("isError"))
        self.path.write_bytes(self.text.replace("Selected","unapproved").encode())
        self.assertTrue(call()["isError"])
        self.assertTrue(self.send(*self.init,self.call)[-1]["result"]["isError"])
        self.path.unlink()
        self.assertTrue(call()["isError"])

    @contextmanager
    def session(self,cmd):
        # Keep a single reader alive across all requests, including revocation.
        # Bound the wait for each flushed response even on Windows pipes.
        with ThreadPoolExecutor(1) as worker, subprocess.Popen(
                [cmd["command"],*cmd["args"]],cwd=self.root,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as process:
            def exchange(*messages):
                process.stdin.write(b"".join(json.dumps(m).encode()+b"\n" for m in messages))
                process.stdin.flush()
                line=worker.submit(process.stdout.readline).result(timeout=6)
                self.assertNotIn(b"PRIVATE_CANARY",line)
                result=json.loads(line)
                self.assertEqual(result["id"],messages[0]["id"])
                return result
            try:
                self.assertIn("result",exchange(*self.init))
                yield exchange
                process.stdin.close()
                self.assertEqual(process.wait(timeout=6),0)
                self.assertEqual(process.stdout.read(),b"")
                self.assertEqual(process.stderr.read(),b"")
            finally:
                if process.poll() is None:
                    process.kill()

    def test_two_live_readers_never_fall_back_after_removal_or_substitution(self):
        other,digest,path,cmd=self.snapshot("agy","B","Second participant only")
        self.assertNotEqual(self.digest,digest)
        self.assertIn("Selected Ω",self.text)
        self.assertIn("Second participant only",other)
        self.assertNotIn("Selected Ω",other)
        self.assertNotIn("Second participant only",self.text)
        with self.assertRaises(ValueError):
            reader.configuration(path,self.digest)

        def check(client,ident,expected):
            response=client(dict(self.call,id=ident))
            if expected is None:
                result=dict(isError=True,content=[dict(type="text",text="Snapshot unavailable or changed. Review in MERIT.")])
            else:
                result=dict(content=[dict(type="text",text=expected)])
            self.assertEqual(response,dict(jsonrpc="2.0",id=ident,result=result))

        with self.session(self.cmd) as first,self.session(cmd) as second:
            check(first,1,self.text)
            check(second,1,other)
            # A caller cannot select its peer's valid file through tool arguments.
            for client,peer in [(first,path),(second,self.path)]:
                request=dict(self.call,params=dict(name=reader.TOOL,arguments={"path":str(peer)}))
                rejected=client(request)
                self.assertEqual(rejected["error"]["code"],-32602)
                self.assertNotIn("result",rejected)
                self.assertNotIn("Selected Ω",str(rejected))
                self.assertNotIn("Second participant only",str(rejected))
            self.path.unlink()
            check(first,3,None)
            check(second,3,other)
            self.path.write_bytes(path.read_bytes())
            check(first,4,None)
            check(second,4,other)
            path.unlink()
            check(second,5,None)
            check(first,5,None)
            self.path.write_bytes(self.text.encode())
            check(first,6,self.text)
            check(second,6,None)
