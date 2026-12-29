"""All paths and installation states in this suite are synthetic."""
import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import provider_check as check


class ProviderCheckTests(unittest.TestCase):
    def setUp(self):
        # Discovery here may inspect only metadata at fixed launcher locations.
        for name in ("subprocess.run","subprocess.Popen","socket.socket","socket.getaddrinfo",
                     "builtins.open","pathlib.Path.open","pathlib.Path.glob","pathlib.Path.iterdir",
                     "consult.discover","consult.ask","consult.check_text","consult._configured",
                     "local_engine.installed","local_engine.installation","hermes_link.specs",
                     "hermes_link.take_from_env","hermes_link.contains_key","os.getenv","shutil.which"):
            self.enterContext(patch(name,side_effect=AssertionError("Unexpected access")))
        self.home=self.enterContext(patch.object(Path,"home",return_value=Path.cwd()/"demo"))
        self.native=self.enterContext(patch.object(check.cli_models,"diagnostics",return_value={
            "agy":{"installation":"native","reason":"PRIVATE_MARKER"},
            "codex":{"installation":"launcher-only"}}))
        self.claude=self.enterContext(patch.object(check.consult,"claude_path",return_value="PRIVATE_MARKER"))
        self.ollama=self.enterContext(patch.object(check,"_ollama_binary",return_value=False))

    def test_report_never_implies_available_or_leaks_private_strings(self):
        result=check.report([{"provider":kind,"model":model} for kind,model in
              (("chatgpt","PRIVATE_MARKER"),("ollama","fixture:one"),("hermes","hermes-agent"))])
        self.assertEqual(result["supplied_model_counts"],{"chatgpt":1,"ollama":1,"hermes":1})
        self.assertEqual(result["installation_hints"],dict(claude="native",ollama="missing",
                                                           agy="native",codex="launcher-only"))
        self.assertFalse(result["automatic_dispatch"])
        self.assertIn("sign-in",result["unverified"])
        self.assertNotIn("PRIVATE_MARKER",json.dumps(result))
        self.assertIsNone(check.report()["supplied_model_counts"])
        self.assertEqual(check.report([])["supplied_model_counts"],{})

    def test_invalid_metadata_refused_before_discovery(self):
        pair={"provider":"claude","model":"default"}
        for routes in ["bad",[pair,pair],[dict(pair,key="PRIVATE_MARKER")],[dict(pair,provider="other")],
                       [dict(pair,model=False)],[dict(pair,model="../PRIVATE_MARKER")],
                       [dict(pair,provider="hermes")],[dict(pair,provider="ollama",model="fixture:cloud")],
                       [dict(pair,model="test"+str(i)) for i in range(33)]]:
            with self.subTest(routes=type(routes)),self.assertRaises(ValueError) as err:
                check.report(routes)
            self.assertNotIn("PRIVATE_MARKER",str(err.exception))
        self.home.assert_not_called()

    def test_unavailable_installation_is_not_a_provider_failure(self):
        self.home.side_effect=OSError("PRIVATE_MARKER")
        report=check.report()
        self.assertEqual(set(report["installation_hints"].values()),{"not-checked"})
        self.assertNotIn("PRIVATE_MARKER",json.dumps(report))
        self.native.assert_not_called()

    def test_static_guide_and_refusals_never_probe_installations(self):
        for kind in ("chatgpt","claude","codex","agy","ollama","gemini","openai","anthropic","hermes"):
            info=check.guide(kind)
            self.assertIn("reconcile",info["action"])
            self.assertIn("Continue elsewhere",info["review"])
            self.assertFalse(info["automatic_retry"])
        self.assertIn("receipt",check.guide("ollama","saved")["action"])
        self.assertIn("budget",check.guide("openai","refused")["action"])
        self.assertIn("separate approval",check.guide("claude","unsent")["action"])
        self.assertIn("reconcile",check.guide("codex","failed")["action"])
        self.assertIn("gateway",check.guide("hermes")["continuity"])
        with self.assertRaises(ValueError):
            check.guide("PRIVATE_MARKER")
        with self.assertRaises(ValueError):
            check.guide("claude","PRIVATE_MARKER")
        self.home.assert_not_called()

    def test_cli_reports_only_predefined_fields(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            check.main(["agy","--outcome","uncertain"])
        self.assertEqual(json.loads(output.getvalue()),check.guide("agy","uncertain"))
        self.home.assert_not_called()
        with contextlib.redirect_stderr(io.StringIO()) as error,self.assertRaises(SystemExit) as raised:
            check.main(["PRIVATE_MARKER"])
        self.assertEqual(raised.exception.code,2)
        self.assertNotIn("PRIVATE_MARKER",error.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as output:
            check.main([])
        self.assertFalse(json.loads(output.getvalue())["automatic_dispatch"])
