"""Synthetic layouts and requests only. No credential store or CLI is opened."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cli_models as cli


class CliSafetyTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp).resolve()
        self.home = self.root / "home"
        self.tools = self.root / "tools"
        self.npm = self.home / "AppData/Roaming/npm/node_modules/@openai"
        self.popen = self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Unexpected execution")))
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY":"synthetic-test-only"}, clear=True))

    def fixture(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic fixture, never execute")

    def status(self):
        return cli._windows_installations(self.home, self.tools)

    def test_native_layout_and_shims(self):
        self.fixture(self.home / "codex.exe")
        self.fixture(self.home / "agy.exe")
        self.assertEqual(self.status(), {"codex":"missing", "agy":"missing"})
        self.fixture(self.npm / "codex/bin/codex.js")
        self.assertEqual(self.status()["codex"], "launcher-only")
        self.fixture(self.npm / "codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe")
        self.fixture(self.home / "AppData/Local/agy/bin/agy.exe")
        self.assertEqual(self.status(), {"codex":"native", "agy":"native"})
        self.popen.assert_not_called()

    def test_private_package_layout(self):
        self.fixture(self.tools / "node_modules/@openai/codex-win32-arm64/vendor/aarch64-pc-windows-msvc/bin/codex.exe")
        self.assertEqual(self.status()["codex"], "native")
        self.assertEqual(cli.discover(), {})

    def test_diagnostics_and_stale_spec_never_launch(self):
        with patch.object(cli,"_windows_installations",return_value={"codex":"native","agy":"native"}):
            with patch.object(Path, "home", return_value=self.home):
                status = cli.diagnostics()
        self.assertFalse(any(row["available"] for row in status.values()))
        for candidate in ("codex","agy","codex:example","agy:example"):
            spec = ("label", "example", "private.exe")
            desc = cli.describe(candidate,spec)
            self.assertFalse(desc["available"])
            self.assertNotIn("private.exe", str(desc))
            with self.assertRaises(ValueError) as caught:
                cli.ask(candidate,spec,"sample private input")
            self.assertNotIn("sample private input", str(caught.exception))
        self.popen.assert_not_called()

    def test_no_auto_send_or_invented_provenance(self):
        draft = cli.handoff("agy","Question\nWhat is established?")
        self.assertFalse(draft["sent"])
        self.assertIn("Question", draft["prompt"])
        label, thread, answer, info = cli.manual_reply("codex:example","sample answer","my-thread")
        self.assertEqual((label,thread,answer),("Codex-manual","my-thread","sample answer"))
        self.assertEqual(info["actual_model"], "unknown")
        self.assertFalse(info["verified"])
        self.assertIsNone(info["output"])
        self.popen.assert_not_called()

    def test_reject_credentials_bad_routes_and_links(self):
        for item in ("../agy", "codex:--bad", "unknown", "agy:a/b", 0):
            with self.assertRaises(ValueError):
                cli.handoff(item,"ask")
        for item in ("x"*12001, "synthetic-test-only", "token: abc"):
            with self.assertRaises(ValueError):
                cli.handoff("codex",item)
        with self.assertRaises(ValueError):
            cli.manual_reply("agy","reply","https://example.com")
        self.popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
