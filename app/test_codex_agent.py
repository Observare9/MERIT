"""Offline fixtures. No sign-in requests, model calls, credentials or executable launches."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import codex_agent as agent


def events(*items):
    return b"".join(json.dumps(item).encode()+b"\n" for item in items)


START = [{"type":"thread.started","thread_id":"tid"}, {"type":"turn.started"}]
END = [{"type":"item.completed","item":{"type":"agent_message","text":"Reply"}},
       {"type":"turn.completed","usage":{"input_tokens":12,"output_tokens":6}}]
GOOD = Mock(returncode=0, stdout=b"", stderr=b"Logged in using ChatGPT\r\n")


class CodexAgentTests(unittest.TestCase):
    def setUp(self):
        self.run = self.enterContext(patch.object(agent.subprocess,"run"))
        self.bin = self.enterContext(patch.object(agent,"path",return_value="verified.exe"))
        self.pin = self.enterContext(patch.object(agent,"_pin",return_value="verified"))
        self.enterContext(patch.dict(os.environ, {
            "OPENAI_API_KEY":"private-example", "CODEX_HOME":"unrelated",
            "OPENAI_BASE_URL":"https://untrusted", "CODEX_API_KEY":"private-example",
            "HTTP_PROXY":"untrusted", "GEMINI_API_KEY":"example-only"}))

    def test_layout_and_hash_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            choices = set(agent._candidates(root,root/"tools"))
            self.assertIn(root/".local/bin/codex.exe",choices)
            npm = root/"AppData/Roaming/npm/node_modules/@openai/codex-win32-x64"
            self.assertIn(npm/"vendor/x86_64-pc-windows-msvc/bin/codex.exe",choices)
            bundled = root/"AppData/Local/OpenAI/Codex/bin/fedcba9876543210/codex.exe"
            bundled.parent.mkdir(parents=True)
            bundled.write_bytes(b"native fixture")
            self.assertIn(bundled, set(agent._candidates(root,root/"tools")))
            with patch.dict(agent._HASHES,{hashlib.sha256(b"native fixture").hexdigest():"one"}):
                self.assertEqual(_REAL_PIN(bundled),"one")
                bundled.write_bytes(b"modified")
                self.assertIsNone(_REAL_PIN(bundled))
        self.run.assert_not_called()

    def test_chatgpt_preflight_and_tight_execution(self):
        self.run.side_effect = [GOOD, Mock(returncode=0, stdout=events(*START,
            {"type":"item.completed","item":{"type":"reasoning","text":"private"}},*END))]
        label,sid,answer,meta = agent.ask("My question",model="gpt-example",effort="medium")
        self.assertEqual((label,sid,answer),("Codex","tid","Reply"))
        self.assertEqual(meta["input"],12)
        self.assertEqual(meta["actual_effort"],"unknown")
        self.assertEqual(meta["actual_model"],"unknown")
        self.assertEqual(meta["requested_effort"],"medium")
        preflight, send = self.run.call_args_list
        self.assertEqual(preflight.args[0],["verified.exe","login","status"])
        self.assertIs(preflight.kwargs["stdin"],subprocess.DEVNULL)
        args = send.args[0]
        for name in ("--ignore-user-config","--ignore-rules","--ephemeral","--json",
                     "shell_tool","plugins","apps","hooks","browser_use","computer_use",
                     "view_image","multi_agent","mcp_servers={}",'forced_login_method="chatgpt"',
                     'web_search="disabled"','approval_policy="never"','model_reasoning_effort="medium"'):
            self.assertIn(name,args)
        self.assertEqual(args[args.index("--sandbox")+1],"read-only")
        self.assertEqual(args[-1],"-")
        self.assertNotIn("My question",str(args))
        self.assertIn(b"My question",send.kwargs["input"])
        self.assertFalse(Path(send.kwargs["cwd"]).exists())
        self.assertEqual(preflight.kwargs["cwd"],send.kwargs["cwd"])
        for call in (preflight,send):
            self.assertFalse(call.kwargs.get("shell",False))
            for key in ("OPENAI_API_KEY","OPENAI_BASE_URL","HTTP_PROXY","CODEX_API_KEY",
                        "GEMINI_API_KEY","CODEX_HOME"):
                self.assertNotIn(key, call.kwargs["env"])

    def test_signed_out_or_wrong_auth_does_not_send(self):
        for code, line in [(0,b"Logged in using API key private-example"),(0,b"unclear"),
                           (1,b"Logged in using ChatGPT"),(0,b"ChatGPT")]:
            self.run.reset_mock()
            self.run.return_value = Mock(returncode=code,stdout=line,stderr=b"")
            with self.assertRaises(agent.AgentError) as exc:
                agent.ask("prompt")
            self.assertNotIn("private-example",str(exc.exception))
            self.run.assert_called_once()
            self.assertNotIn("prompt", str(self.run.call_args))

    def test_cli_reports_skill_discovery_advisory_as_pre_turn_error(self):
        info = {"type":"item.completed","item":{"type":"error","message":
            "Under-development features enabled: skip_host_skill_discovery. Under-development features are incomplete."}}
        parse = lambda *items: agent._response(events(*items),"default","default","test")
        self.assertEqual(parse(START[0],info,START[1],*END)[2],"Reply")
        with self.assertRaises(agent.AgentError):
            parse(START[0],info,START[1])
        with self.assertRaises(agent.AgentError):
            parse(*START,info,*END)
        info["item"]["message"]="Unexpected issue."
        with self.assertRaises(agent.AgentError):
            parse(START[0],info,START[1],*END)

    def test_bad_input_or_absent_binary(self):
        with self.assertRaises(ValueError):
            agent.ask("private-example")
        with self.assertRaises(ValueError):
            agent.ask("question","--flag")
        with self.assertRaises(ValueError):
            agent.ask("question",effort="bad")
        self.bin.return_value = None
        with self.assertRaises(agent.AgentError):
            agent.ask("question")
        self.assertIn("unavailable",agent.status())
        self.run.assert_not_called()

    def test_no_dispatch_after_binary_changes(self):
        self.pin.return_value = None
        self.run.return_value = GOOD
        with self.assertRaises(agent.AgentError):
            agent.ask("question")
        self.run.assert_called_once()

    def test_no_restart_on_timeout(self):
        self.run.side_effect = [GOOD,subprocess.TimeoutExpired(["codex"],150)]
        with self.assertRaises(agent.AgentError):
            agent.ask("question")
        self.assertEqual(self.run.call_count,2)

    def test_unexpected_or_partial_execution_refused(self):
        for event in [{"type":"item.started","item":{"type":"command_execution"}},
                      {"type":"item.completed","item":{"type":"mcp_tool_call"}},
                      {"type":"turn.failed"}, {"type":"error"}]:
            with self.assertRaises(agent.AgentError):
                agent._response(events(*START,event,*END),"default","default","verified")
        with self.assertRaises(agent.AgentError):
            agent._response(events(*START,END[0]),"default","default","verified")


_REAL_PIN = agent._pin


if __name__ == "__main__":
    unittest.main()
