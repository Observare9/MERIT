"""Simulated ACP v1 transcripts. Never launch a real executable or contact an account."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
from unittest.mock import patch, Mock
import tempfile
import unittest

import antigravity as ag


def response(number, **result):
    return {"id":number,"result":result}


def update(kind, **fields):
    return {"method":"session/update","params":{"sessionId":"sid",
            "update":{"sessionUpdate":kind, **fields}}}


def options(mode="default", model="normal", effort="low"):
    return [{"type":"select","id":identifier,"currentValue":current,
             "options":[{"name":label,"value":v} for label,v in choices]}
             for identifier,current,choices in [
             ("mode",mode,[("Default","default"),("Auto","auto")]),
             ("model",model,[("Gemini","normal"),("Gemini Neon","neon")]),
             ("thought_level",effort,[("Low","low"),("Extra","extra")])]]


def begin(**config):
    return [response(1,protocolVersion=1),response(2,sessionId="sid",configOptions=options(**config))]


def finish(number=3):
    return [update("agent_thought_chunk",content={"type":"text","text":"private"}),
            update("agent_message_chunk",content={"type":"text","text":"reply"}),
            response(number,stopReason="end_turn",usage={"inputTokens":10,"outputTokens":7})]


class Sink(io.BytesIO):
    def close(self):
        self.sent = [json.loads(line) for line in self.getvalue().splitlines()]
        super().close()


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,{"GEMINI_API_KEY":"private-demo-secret",
                    "ANTHROPIC_API_KEY":"other-test-secret","OPENAI_API_KEY":"ignored-key",
                    "Google_token":"demo-only","HTTP_PROXY":"untrusted"}, clear=False))
        self.proc = self.enterContext(patch.object(ag.subprocess,"Popen"))
        self.bin = self.enterContext(patch.object(ag,"path",return_value="verified.exe"))
        self.sink = Sink()

    def prepare(self, packets):
        raw = b"".join(json.dumps({"jsonrpc":"2.0",**msg}).encode()+b"\n" for msg in packets)
        self.proc.return_value = Mock(stdin=self.sink,stdout=io.BytesIO(raw))

    def test_private_search_is_not_model_context(self):
        import history,merit,rooms,workspace_app as app
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"journal.db"
            app.setup(path)
            db=merit.connect(path,True)
            try:
                providers={"agy:default":("A","default"),"claude:x":("C","test","x")}
                run=rooms.create(db,dict(mode="selected",members=list(providers)),providers)["run"]
                history.ingest(db,"text","ARCHIVECANARY901")
                self.assertTrue(history.search(db,"ARCHIVECANARY901"))
                with db:
                    merit.record(db,run,"Other","other","CITYCANARY901","local")
                self.assertTrue(db.execute("SELECT 1 FROM events WHERE body='CITYCANARY901'").fetchone())
                data=dict(run=run,question="ARCHIVECANARY topic",history=True,library=True,
                          assignments=dict(lead="agy:default",reviewer="claude:x"))
                plan=app.action(db,"/api/plan",data,providers)
                self.prepare(begin()+finish())
                ag.ask(plan["prompt"])
                packet=self.sink.sent[-1]
                self.assertEqual(packet["method"],"session/prompt")
                self.assertIn("ARCHIVECANARY topic",json.dumps(packet))
                for token in ("ARCHIVECANARY901","CITYCANARY901"):
                    self.assertNotIn(token,json.dumps(packet))
            finally:
                db.close()

    def test_catalog_has_no_model_turn(self):
        rows=options()
        rows[1]["options"]=[{"value":"gemini-4-neon"},{"value":"other"},{"value":"gemini-3.8-flash"}]
        self.prepare([response(1,protocolVersion=1),response(2,sessionId="sid",configOptions=rows)])
        self.assertEqual(ag.catalog(),["gemini-4-neon","gemini-3.8-flash"])
        self.assertEqual([m["method"] for m in self.sink.sent],["initialize","session/new"])

    def test_single_clean_conversation(self):
        self.prepare(begin()+finish())
        label,sid,answer,meta = ag.ask("Evaluate this proposal")
        self.assertEqual((label,sid,answer),("Antigravity","sid","reply"))
        self.assertEqual((meta["actual_model"],meta["actual_effort"]),("normal","low"))
        self.assertEqual(meta["input"],10)
        self.assertNotIn("private",json.dumps(meta))
        args = self.proc.call_args
        self.assertEqual(args.args[0][1],"acp")
        self.assertIn("--include-default-customizations=false",args.args[0])
        self.assertNotIn("--dangerously-skip-permissions",args.args[0])
        self.assertFalse(args.kwargs.get("shell"))
        self.assertNotIn("Evaluate",str(args))
        for name in ("GEMINI_API_KEY","OPENAI_API_KEY","ANTHROPIC_API_KEY","Google_token","HTTP_PROXY"):
            self.assertNotIn(name,args.kwargs["env"])
        sequence = self.sink.sent
        self.assertEqual([m["method"] for m in sequence],["initialize","session/new","session/prompt"])
        self.assertEqual(sequence[0]["params"]["clientCapabilities"],{})
        self.assertEqual(sequence[1]["params"]["cwd"],args.kwargs["cwd"])
        self.assertFalse(Path(args.kwargs["cwd"]).exists())
        self.assertEqual(sequence[1]["params"]["mcpServers"],[])
        self.assertIn("Evaluate",sequence[-1]["params"]["prompt"][0]["text"])

    def test_settings_must_be_confirmed(self):
        self.prepare(begin(mode="auto")+[response(3,configOptions=options()),
            response(4,configOptions=options(model="neon")),
            response(5,configOptions=options(model="neon",effort="extra"))]+finish(6))
        meta = ag.ask("question",model="Gemini Neon",effort="xhigh")[3]
        self.assertEqual(meta["actual_model"],"neon")
        self.assertEqual(meta["actual_effort"],"extra")
        self.assertEqual([msg["params"]["value"] for msg in self.sink.sent[2:5]],
                         ["default","neon","extra"])

    def test_ignored_mode_no_send(self):
        self.prepare(begin(mode="auto")+[response(3,configOptions=options(mode="auto"))])
        with self.assertRaises(ag.AgentError):
            ag.ask("sensitive question")
        self.assertNotIn("session/prompt",str(self.sink.sent))

    def test_unavailable_model_no_fallback(self):
        self.prepare(begin())
        with self.assertRaises(ag.AgentError):
            ag.ask("question", model="unlisted")
        self.assertNotIn("session/prompt",str(self.sink.sent))

    def test_permission_always_cancelled(self):
        self.prepare(begin()+[{"method":"session/request_permission","id":"perm",
               "params":{"sessionId":"sid","options":[{"optionId":"allow","kind":"allow_always"}]}}])
        with self.assertRaises(ag.AgentError):
            ag.ask("question")
        self.assertEqual(self.sink.sent[-2]["result"],{"outcome":{"outcome":"cancelled"}})
        self.assertEqual(self.sink.sent[-1]["method"],"session/cancel")
        self.assertNotIn("allow",str(self.sink.sent))

    def test_unknown_client_operation_rejected(self):
        self.prepare(begin()+[{"method":"fs/read_text_file","id":"file","params":{"path":"private"}}])
        with self.assertRaises(ag.AgentError):
            ag.ask("question")
        self.assertEqual(self.sink.sent[-2]["error"]["code"],-32601)
        self.assertNotIn("private",str(self.sink.sent))

    def test_reject_reported_tools(self):
        self.prepare(begin()+[update("tool_call",title="inspect")]+finish())
        with self.assertRaises(ag.AgentError):
            ag.ask("question")
        self.assertEqual(self.sink.sent[-1]["method"],"session/cancel")

    def test_login_error_has_no_raw_details(self):
        self.prepare([response(1,protocolVersion=1),
                     {"id":2,"error":{"code":-32000,"message":"private details"}}])
        with self.assertRaisesRegex(ag.AgentError,"Sign in") as error:
            ag.ask("question")
        self.assertNotIn("private",str(error.exception))
        self.proc.assert_called_once()
        self.assertNotIn("session/prompt",str(self.sink.sent))

    def test_invalid_or_unavailable(self):
        for text in ["private-demo-secret","x"*12001]:
            with self.assertRaises(ValueError):
                ag.ask(text)
        self.bin.return_value = None
        with self.assertRaises(ag.AgentError):
            ag.ask("question")
        self.assertIn("unavailable",ag.status())
        self.proc.assert_not_called()

    def test_missing_thoughts_not_reconstructed(self):
        self.prepare(begin()+[response(3,stopReason="cancelled")])
        with self.assertRaises(ag.AgentError):
            ag.ask("question")
        self.proc.assert_called_once()

    def test_credential_echo_rejected(self):
        self.prepare(begin()+[update("agent_message_chunk",content={
            "type":"text","text":"private-demo-secret"})]+finish())
        with self.assertRaises(ag.AgentError) as error:
            ag.ask("question")
        self.assertNotIn("private-demo-secret",str(error.exception))


if __name__=="__main__":
    unittest.main()
