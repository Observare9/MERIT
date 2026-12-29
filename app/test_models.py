"""Validate model selection and effort wire formats without live providers."""
import json
import os
import unittest
from unittest.mock import patch

import consult

ENV = {
    "OPENAI_API_KEY": "demo-only-credential",
    "GEMINI_API_KEY": "demo-only-credential",
    "ANTHROPIC_API_KEY": "demo-only-credential",
    "MERIT_OPENAI_MODEL": "gpt-6.3-astra, gpt-5.4-mini",
    "MERIT_GEMINI_MODEL": "gemini-4-neon, gemini-3-flash-preview",
    "MERIT_ANTHROPIC_MODEL": "claude-sonnet-5-6,claude-opus-4-6",
    "MERIT_CLAUDE_MODEL": "claude-opus-5-6,claude-sonnet-5-6",
}


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.enterContext(patch.object(consult, "claude_path", return_value="native-location"))
        self.cli = self.enterContext(patch.object(consult.subprocess, "run"))
        self.local = self.enterContext(patch.object(consult, "ollama"))
        self.send = self.enterContext(patch.object(consult, "_request"))
        self.enterContext(patch.object(consult.http.client, "HTTPSConnection"))
        self.specs = consult.discover(with_claude=True)

    def send_api(self, pid, reply, effort):
        self.send.return_value = reply
        result = consult.ask(pid, self.specs[pid], "Check this", effort)
        self.assertEqual(result[2], "OK")
        self.assertEqual(result[3]["requested_effort"], effort)
        self.assertEqual(result[3]["requested_model"], pid.split(":")[1])
        return self.send.call_args.args[3], result[3]

    def test_safe_menu_and_legacy_ids(self):
        self.assertEqual(len(self.specs), 8)
        menu = [consult.describe(k, v) for k, v in self.specs.items()]
        self.assertNotIn("native-location", json.dumps(menu))
        self.assertNotIn("demo-only-credential", json.dumps(menu))
        for key in ("MERIT_CLAUDE_MODEL","MERIT_OPENAI_MODEL","MERIT_GEMINI_MODEL","MERIT_ANTHROPIC_MODEL"):
            os.environ[key] = os.environ[key].split(",")[0]
        specs = consult.discover(True)
        self.assertEqual(set(specs), {"claude", "anthropic", "openai", "gemini"})
        self.assertEqual(consult.describe("claude", specs["claude"])["model"], "claude-opus-5-6")
        del os.environ["MERIT_CLAUDE_MODEL"]
        desc = consult.describe("claude", consult.discover(True)["claude"])
        self.assertEqual(desc["model"], "default")
        self.assertEqual(desc["efforts"], ["default"])
        self.cli.assert_not_called()
        self.local.assert_not_called()
        self.send.assert_not_called()

    def test_bad_model_list_rejected_and_mismatches_do_not_dispatch(self):
        os.environ.update(MERIT_CLAUDE_MODEL="claude-opus-5-6,--unsafe",
                          MERIT_GEMINI_MODEL="gemini-4-neon,../bad",
                          MERIT_OPENAI_MODEL="gpt-5.4-mini")
        providers = consult.discover(True)
        self.assertFalse(any(k.startswith(("claude", "gemini")) for k in providers))
        with self.assertRaises(ValueError):
            consult.ask("openai:gpt-6.3-astra", self.specs["openai:gpt-6.3-astra"], "Check this")
        with self.assertRaises(ValueError):
            consult.ask("anthropic:claude-opus-4-6", self.specs["anthropic:claude-sonnet-5-6"], "Check this")
        self.send.assert_not_called()

    def test_unsupported_options_rejected(self):
        for pid, effort in (("anthropic:claude-opus-4-6","xhigh"),
                            ("gemini:gemini-4-neon","minimal"),
                            ("openai:gpt-6.3-astra","none"),
                            ("claude:claude-opus-5-6","--tools")):
            with self.assertRaises(ValueError):
                consult.ask(pid, self.specs[pid], "Check this", effort)
        self.cli.assert_not_called()
        self.send.assert_not_called()

    def test_openai_reports_different_effort(self):
        reply = {"status":"completed", "model":"observed-version", "reasoning":{"effort":"high"},
                 "output":[{"type":"message","content":[{"type":"output_text","text":"OK"}]}]}
        body, meta = self.send_api("openai:gpt-6.3-astra",reply,"max")
        self.assertEqual(body["reasoning"], {"effort":"max"})
        self.assertEqual(meta["actual_model"],"observed-version")
        self.assertEqual(meta["actual_effort"],"high")
        del reply["reasoning"],reply["model"]
        body, meta = self.send_api("openai:gpt-5.4-mini",reply,"default")
        self.assertNotIn("reasoning",body)
        self.assertEqual(meta["actual_effort"],"unknown")
        self.assertEqual(meta["actual_model"],"unknown")

    def test_gemini_and_anthropic_native_fields(self):
        gem = {"modelVersion":"g-version", "usageMetadata":{"thoughtsTokenCount":67},
               "candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"OK"}]}}]}
        body, meta = self.send_api("gemini:gemini-4-neon",gem,"xhigh")
        self.assertEqual(body["generationConfig"]["thinkingConfig"], {"thinkingLevel":"XHIGH"})
        self.assertEqual(meta["actual_model"],"g-version")
        self.assertEqual(meta["actual_effort"],"unknown")
        ant = {"model":"a-version", "stop_reason":"end_turn", "content":[{"type":"text","text":"OK"}]}
        body, meta = self.send_api("anthropic:claude-sonnet-5-6",ant,"high")
        self.assertEqual(body["output_config"], {"effort":"high"})
        self.assertEqual(meta["actual_effort"],"unknown")
        self.assertEqual(meta["actual_model"],"a-version")

    def test_claude_cli_multiple_models_are_ambiguous(self):
        pid = "claude:claude-sonnet-5-6"
        self.cli.return_value.returncode = 0
        self.cli.return_value.stdout = b'{"modelUsage":{"a":{},"b":{}},"result":"OK"}'
        meta = consult.ask(pid,self.specs[pid],"Check this",effort="xhigh")[3]
        cmd = self.cli.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--effort")+1], "xhigh")
        self.assertEqual(cmd[cmd.index("--model")+1], "claude-sonnet-5-6")
        self.assertEqual(meta["model"], ["a","b"])
        self.assertEqual(meta["actual_model"],"unknown")
        self.assertEqual(meta["actual_effort"],"unknown")

    def test_qwen_thinking_requires_runtime_confirmation(self):
        name = "qwen3.5:9b"
        pid = "ollama:" + name
        spec = ("Offline", name, "f"*64)
        self.assertEqual(consult.describe(pid,spec)["efforts"],["default","off","on"])
        details = {"model_info":{"size":1},"capabilities":["completion","thinking"],
                   "thinking":{"values":[False,True]}}
        reply = {"model":name,"message":{"content":"OK"},"done":True,"done_reason":"stop"}
        with patch.object(consult, "_local_tags", return_value={name:spec[2]}):
            for mode, expected in [("off",False),("on",True),("default",None)]:
                self.local.side_effect = [details,{"cloud":{"disabled":True}},reply]
                result = consult.ask(pid,spec,"Check this",mode)
                self.assertIs(self.local.call_args.args[2].get("think"),expected)
                self.assertEqual(result[3]["actual_effort"],"unknown")
            self.local.reset_mock()
            details["thinking"]["values"] = [False]
            self.local.side_effect = [details,{"cloud":{"disabled":True}}]
            with self.assertRaises(ValueError):
                consult.ask(pid,spec,"Check this","on")
            self.assertNotIn("/api/chat",str(self.local.call_args_list))


if __name__ == "__main__":
    unittest.main()
