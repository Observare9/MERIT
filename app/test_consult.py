"""Provider adapters tested with synthetic responses only."""
import json
import os
import unittest
from unittest.mock import patch

import consult
import chatgpt_plan  # Resolve the login path before tests clear the environment.

KEY = "example-redacted-536012"
ENV = {"MERIT_OPENAI_MODEL": "gpt-example", "OPENAI_API_KEY": KEY,
       "MERIT_GEMINI_MODEL": "gemini-example", "GEMINI_API_KEY": KEY,
       "MERIT_ANTHROPIC_MODEL": "claude-example", "ANTHROPIC_API_KEY": KEY}
MODEL = {"model":"local:3b", "name":"local:3b", "size":10, "digest":"c"*64}
OFF = {"cloud":{"disabled":True}}
SHOW = {"capabilities":["completion"],"model_info":{"size":10}}
TEXT = "Check the test plan"


class ConsultTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.cloud = self.enterContext(patch.object(consult.http.client,"HTTPSConnection"))
        self.local = self.enterContext(patch.object(consult.http.client,"HTTPConnection"))
        self.cli = self.enterContext(patch.object(consult.subprocess,"run"))
        self.response = self.cloud.return_value.getresponse.return_value
        self.response.status = 200

    def test_environment_only(self):
        catalog = consult.discover()
        self.assertEqual(set(catalog), {"gemini","anthropic","openai"})
        self.assertNotIn(KEY, json.dumps(catalog))
        os.environ.update(MERIT_GEMINI_MODEL="../../bad",MERIT_OPENAI_MODEL=KEY)
        os.environ["ANTHROPIC_API_KEY"] = ""
        self.assertEqual(consult.discover(),{})
        with self.assertRaises(ValueError):
            consult.ask("gemini",catalog["gemini"],TEXT)
        self.cloud.assert_not_called()
        self.local.assert_not_called()
        self.cli.assert_not_called()

    def test_stream_progress_without_prompt_or_output_and_no_automatic_resend(self):
        self.enterContext(patch("chatgpt_plan._access",return_value="synthetic"))
        self.response.getheader.return_value = "text/event-stream"
        self.response.readline.side_effect = [
            b'data: {"type":"response.created"}\n', b'\n',
            b'data: {"type":"response.output_text.delta","delta":"hello"}\n', b'\n',
            b'data: {"type":"response.completed","response":{"model":"test"}}\n', b'\n',
        ]
        args = ("chatgpt:test:testgrant", ("Test","test","testgrant"), TEXT)
        updates = []
        with consult.report_progress(lambda *row: updates.append(row)):
            self.assertEqual(consult.ask(*args)[2],"hello")
        self.assertEqual(updates,[("connected",0), ("accepted",0), ("receiving",5), ("complete",5)])
        self.cloud.return_value.request.assert_called_once()
        self.cloud.reset_mock()
        self.response.readline.side_effect = ConnectionResetError("private")
        with self.assertRaisesRegex(consult.ConnectionNotice,"before completion"):
            consult.ask(*args)
        self.assertEqual(len(updates),4)
        self.cloud.return_value.request.assert_called_once()

    def test_text_api_shapes_and_receipts(self):
        cases = [
            ("openai","api.openai.com","/v1/responses",
             {"status":"completed","model":"gpt-actual","usage":{"input_tokens":5,"output_tokens":3},
              "output":[{"type":"reasoning"},{"type":"message","content":[{"type":"output_text","text":"yes"}]}]}),
            ("anthropic","api.anthropic.com","/v1/messages",
             {"model":"claude-actual","stop_reason":"end_turn","usage":{"input_tokens":5,"output_tokens":3},
              "content":[{"type":"thinking","thinking":"private"},{"type":"text","text":"yes"}]}),
            ("gemini","generativelanguage.googleapis.com","/v1beta/models/gemini-example:generateContent",
             {"modelVersion":"gemini-actual","usageMetadata":{"promptTokenCount":5,"candidatesTokenCount":3},
              "candidates":[{"finishReason":"STOP","content":{"parts":[{"thought":True,"text":"private"},{"text":"yes"}]}}]})
        ]
        os.environ.update(HTTPS_PROXY="http://wrong",OPENAI_BASE_URL="https://wrong")
        for kind, host, path, data in cases:
            self.response.read.return_value = json.dumps(data).encode()
            spec = consult.discover()[kind]
            result = consult.ask(kind,spec,TEXT)
            self.cloud.assert_called_with(host,timeout=110)
            method, endpoint, body, headers = self.cloud.return_value.request.call_args.args
            self.assertEqual((method,endpoint),("POST",path))
            self.assertIn(TEXT,body.decode())
            self.assertIn(KEY,str(headers))
            self.assertNotIn(KEY,str(body))
            self.assertNotIn(KEY,str(result))
            self.assertEqual(result[2],"yes")
            self.assertEqual(result[3]["input"],5)
            self.assertEqual(result[3]["output"],3)
            self.assertTrue(result[3]["model"].endswith("-actual"))
            self.assertEqual(result[3]["requested_model"],spec[1])
            if kind=="openai":
                self.assertIs(json.loads(body)["store"],False)
        self.assertEqual(self.cloud.call_count,3)

    def test_no_redirect_retry_or_error_leaks(self):
        for status, body in [(307,b""),(401,KEY.encode()),(200,b"a"*1_000_001),
                             (200,b"{}"),(200,b'{"status":"completed","output":[]}'),
                             (200,json.dumps({"status":"completed","output":[{"type":"message",
                              "content":[{"type":"output_text","text":KEY}]}]}).encode())]:
            self.response.status = status
            self.response.read.return_value = body
            with self.assertRaises(ValueError) as caught:
                consult.ask("openai",consult.discover()["openai"],TEXT)
            self.assertNotIn(KEY,str(caught.exception))
        self.assertEqual(self.cloud.call_count,6)
        self.assertEqual(self.cloud.return_value.close.call_count,6)

    def test_input_guard(self):
        for value in (KEY,"x"*12001,"AIza"+"x"*30):
            with self.assertRaises(ValueError):
                consult.ask("openai",consult.discover()["openai"],value)
        self.cloud.assert_not_called()

    def test_local_model_is_pinned_and_offline(self):
        response = self.local.return_value.getresponse.return_value
        response.status = 200
        tags = {"models":[MODEL,dict(MODEL,name="cloud:3b",model="cloud:3b"),
                          dict(MODEL,name="x",model="x",remote_host="remote")]}
        data = {"model":"local:3b","done":True,"done_reason":"stop","message":{"content":"yes"}}
        response.read.side_effect = [json.dumps(v).encode() for v in [OFF,tags,OFF,tags,SHOW,OFF,data]]
        providers = consult.discover(with_ollama=True)
        pid = "ollama:local:3b"
        self.assertEqual([k for k in providers if k.startswith("ollama:")],[pid])
        result = consult.ask(pid,providers[pid],TEXT)
        self.assertEqual(result[2],"yes")
        self.assertEqual(result[3]["digest"],MODEL["digest"])
        for call in self.local.call_args_list:
            self.assertEqual(call.args,("127.0.0.1",11434))
        self.cloud.assert_not_called()

    def test_local_unknown_state_drift_or_remote_blocks(self):
        tags = {"models":[MODEL]}
        for values in [[{}], [{"cloud":{"disabled":False}}],
                       [OFF,{"models":[dict(MODEL,digest="b"*64)]}],
                       [OFF,tags,dict(SHOW,remote_host="other")],
                       [OFF,tags,SHOW,{"cloud":{"disabled":False}}]]:
            with patch.object(consult,"ollama",side_effect=values) as local:
                with self.assertRaises(ValueError):
                    consult.ask("ollama:local:3b",("Ollama","local:3b",MODEL["digest"]),TEXT)
                self.assertNotIn("/api/chat",str(local.call_args_list))

    def test_cli_path_and_secret_isolation(self):
        with patch.object(consult,"claude_path",return_value="trusted"):
            with self.assertRaises(ValueError):
                consult.ask("claude",("label","other"),TEXT)
            self.cli.assert_not_called()
            self.cli.return_value.returncode = 0
            self.cli.return_value.stdout = b'{"result":"yes","session_id":"session"}'
            self.assertEqual(consult.ask("claude",("label","trusted"),TEXT)[2],"yes")
            args = self.cli.call_args
            self.assertNotIn(KEY,str(args))
            self.assertIn("--no-session-persistence",args.args[0])
            self.assertIn("mcp__*",args.args[0])
            self.assertEqual(args.kwargs["input"],TEXT.encode())


if __name__ == "__main__":
    unittest.main()
