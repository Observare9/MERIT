"""Synthetic tests only. No sockets, GUI, providers, browser, saved keys or model execution."""
import errno
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

import model_setup as setup


KEY = "demo-synthetic-key"
FORM = {"openai": (" gpt-6.3-astra , gpt-5.4-mini ", KEY)}


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"GEMINI_API_KEY": "inherited-test-only"}, clear=True))
        self.busy = self.enterContext(patch.object(setup.desktop, "_listening", return_value=False))
        self.browser = self.enterContext(patch.object(setup.desktop, "_open"))
        self.alert = self.enterContext(patch.object(setup.desktop, "alert"))
        self.server = self.enterContext(patch.object(setup.desktop.workspace_app, "server"))
        self.discover = self.enterContext(patch.object(setup.consult, "discover", return_value={}))
        self.native = self.enterContext(patch.object(setup.consult, "claude_path", return_value=None))

    def test_form_mapping_and_empty_defaults(self):
        self.assertEqual(setup.settings({}), {})
        self.assertEqual(setup.settings(FORM), {"MERIT_OPENAI_MODEL":"gpt-6.3-astra,gpt-5.4-mini",
                                                "OPENAI_API_KEY":KEY})
        self.native.return_value = "/trusted"
        self.assertEqual(setup.settings({"claude":("one, two,one","")}),
                         {"MERIT_CLAUDE_MODEL":"one,two"})

    def test_bad_input_is_private(self):
        for row in [("","secret"), ("one",""), ("one","junk key"), ("../bad",KEY),
                    ("x,,y",KEY), ("AIzaExample","example1234"), (KEY,KEY),
                    (",".join(str(a) for a in range(33)),KEY)]:
            with self.assertRaises(ValueError) as result:
                setup.settings({"openai":row})
            self.assertNotIn(KEY,str(result.exception))
        with self.assertRaises(ValueError):
            setup.settings({"claude":("example","")})
        with self.assertRaises(ValueError):
            setup.settings({"claude":("example",KEY)})
        with self.assertRaises(ValueError):
            setup.launch({"PATH":"unexpected"})
        self.server.assert_not_called()

    def test_busy_port_still_opens_form_and_uses_new_server(self):
        self.busy.return_value = True
        self.server.return_value.server_port = 51827
        with patch.object(setup,"_form",return_value={}) as form:
            self.assertEqual(setup.main(),0)
        form.assert_called_once()
        self.server.assert_called_once_with(setup.desktop.DATABASE,0)
        self.browser.assert_called_once_with(51827)
        self.alert.assert_not_called()

    def test_bind_race_after_setup(self):
        fallback = MagicMock(server_port=51543)
        self.server.side_effect = [OSError(errno.EADDRINUSE,"busy"), fallback]
        setup.launch({})
        self.assertEqual([c.args[1] for c in self.server.call_args_list],[8766,0])
        self.browser.assert_called_once_with(51543)

    def test_unrelated_io_error_does_not_retry(self):
        self.server.side_effect = OSError(errno.EIO,"unrelated")
        with self.assertRaises(setup.desktop.LaunchError):
            setup.launch({})
        self.server.assert_called_once()
        self.browser.assert_not_called()

    def test_launch_keeps_keys_out_of_browser_and_restores_inherited_settings(self):
        srv = self.server.return_value
        srv.server_port = 8766
        checks = []
        def inspect(stage):
            checks.append((stage,os.getenv("OPENAI_API_KEY"),os.getenv("GEMINI_API_KEY")))
        def discover(*args,**kwargs):
            inspect("discovery")
            return {pid: ("OpenAI", name) for pid,name in setup.consult._configured("openai").items()}
        self.discover.side_effect = discover
        self.browser.side_effect = lambda port: inspect("browser")
        srv.serve_forever.side_effect = lambda interval: inspect("serving")
        settings = setup.settings(FORM)
        with patch.object(setup,"_form",return_value=settings):
            self.assertEqual(setup.main(),0)
        inspect("done")
        self.assertEqual(checks,[("discovery",KEY,None),("browser",None,None),
                                 ("serving",KEY,None),("done",None,"inherited-test-only")])
        self.assertEqual(settings,{})
        self.assertEqual(srv.desktop,True)
        srv.shutdown.assert_called_once()
        self.assertNotIn(KEY,str(self.browser.call_args))
        self.alert.assert_not_called()

    def test_errors_restore_environment_and_redact_values(self):
        self.discover.side_effect = RuntimeError(KEY)
        with patch.object(setup,"_form",return_value=setup.settings(FORM)):
            self.assertEqual(setup.main(),1)
        self.assertNotIn(KEY,str(self.alert.call_args))
        self.assertNotIn("OPENAI_API_KEY",os.environ)
        self.assertEqual(os.getenv("GEMINI_API_KEY"),"inherited-test-only")
        self.browser.assert_not_called()

    def test_cancel_and_launcher_syntax(self):
        script = Path(setup.__file__).with_name("Connect-Models.pyw")
        compile(script.read_text(encoding="utf-8"),script.name,"exec")
        with patch.object(setup,"_form",return_value=None):
            self.assertEqual(setup.main(),0)
        self.server.assert_not_called()

    def test_layout_builds_and_cancel_runs_with_mock_tk(self):
        tk = MagicMock()
        tk.Tk.return_value.winfo_reqwidth.return_value = 630
        tk.Tk.return_value.winfo_reqheight.return_value = 520
        tk.Tk.return_value.winfo_screenwidth.return_value = 1280
        tk.Tk.return_value.winfo_screenheight.return_value = 800
        def build():
            tk.Tk.return_value.protocol.call_args.args[1]()
        tk.Tk.return_value.mainloop.side_effect = build
        plan, agent, codex = MagicMock(), MagicMock(), MagicMock()
        plan.connected.return_value = False
        agent.path.return_value = None
        agent.status.return_value = "Test only"
        codex.path.return_value = None
        with patch.dict(sys.modules, {"tkinter":tk, "chatgpt_plan":plan, "antigravity":agent,
                                     "codex_agent":codex}):
            self.assertIsNone(setup._form())
        plan.connected.assert_called_once_with()
        plan.models.assert_not_called()
        plan.login.assert_not_called()
        plan.disconnect.assert_not_called()
        agent.path.assert_called_once_with()
        agent.status.assert_called_once_with()
        codex.path.assert_called_once_with()
        self.assertIn("Continue with ChatGPT", [c.kwargs.get("text") for c in tk.Button.call_args_list])
        self.assertEqual(tk.Entry.call_count,7)
        self.assertEqual(sum(bool(c.kwargs["show"]) for c in tk.Entry.call_args_list),3)
        tk.Tk.return_value.destroy.assert_called_once()


if __name__ == "__main__":
    unittest.main()
