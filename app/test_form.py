"""Exercise the model chooser with in-memory controls only. No Tk, credentials or browser."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import model_setup


class Value:
    def __init__(self, *args, value="", **kwargs):
        self.value = value

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


class FormTests(unittest.TestCase):
    def setUp(self):
        self.tk = tk = MagicMock()
        root = tk.Tk.return_value
        root.winfo_reqwidth.return_value = 600
        root.winfo_reqheight.return_value = 530
        root.winfo_screenwidth.return_value = 1280
        root.winfo_screenheight.return_value = 800
        root.after.side_effect = lambda _,cb: cb()
        runner = SimpleNamespace(Thread=lambda *,target,**kw: SimpleNamespace(start=target))
        self.enterContext(patch.object(model_setup, "threading", runner))
        tk.BooleanVar.side_effect = Value
        self.fields = []

        def entry(*args, **kwargs):
            field, v = MagicMock(), Value()
            field.get.side_effect = v.get
            field.insert.side_effect = lambda _pos, text: v.set(text)
            field.delete.side_effect = lambda *_args: v.set("")
            self.fields.append(field)
            return field

        tk.Entry.side_effect = entry
        self.plan = MagicMock()
        self.plan.connected.return_value = True
        self.plan.models.return_value = ["eligible-one", "eligible-two"]
        self.agy = MagicMock()
        self.agy.path.return_value = "mock"
        self.agy.status.return_value = "Test agent"
        self.codex = MagicMock()
        self.codex.path.return_value = "mock"
        self.enterContext(patch.dict(sys.modules, {
            "tkinter": tk, "chatgpt_plan": self.plan, "antigravity": self.agy,
            "codex_agent": self.codex}))
        self.enterContext(patch.object(model_setup.consult, "claude_path", return_value="mock"))
        self.enterContext(patch.object(model_setup.desktop, "_listening", return_value=False))
        self.settings = self.enterContext(patch.object(model_setup, "settings", side_effect=lambda x:x))

    def control(self, name, ctor):
        return next(c.kwargs for c in ctor.call_args_list if c.kwargs["text"] == name)

    def click(self, name):
        self.control(name, self.tk.Button)["command"]()

    def show(self, before_submit=lambda:None):
        def session():
            before_submit()
            self.click("Open MERIT")
        self.tk.Tk.return_value.mainloop.side_effect = session
        return model_setup._form()

    def test_existing_sign_in_is_reused_without_api_or_agent(self):
        self.assertEqual(self.show(), {
            "chatgpt":("eligible-one,eligible-two",""),
            "claude":("claude-opus-5-6,claude-sonnet-5-6",""),
            "agy":("",""), "codex":("","")})
        self.plan.login.assert_not_called()
        self.plan.disconnect.assert_not_called()

    def test_explicit_agent_and_editable_ids(self):
        def edit():
            self.control("Antigravity",self.tk.Checkbutton)["variable"].set(True)
            self.fields[0].insert(0,"eligible-two")
            self.fields[1].delete(0,"end")
        self.assertEqual(self.show(edit), {
            "chatgpt":("eligible-two",""), "claude":("",""), "agy":("default",""),
            "codex":("","")})

    def test_codex_opt_in_is_independent(self):
        def enable():
            self.control("Codex",self.tk.Checkbutton)["variable"].set(True)
        rows = self.show(enable)
        self.assertEqual(rows["codex"], ("default",""))
        self.assertEqual(rows["agy"], ("",""))
        self.assertIn("Read-only, ephemeral", str(self.tk.Label.call_args_list))
        self.plan.login.assert_not_called()

    def test_missing_codex_cannot_be_selected(self):
        self.codex.path.return_value = None
        rows = self.show(lambda: self.control("Codex",self.tk.Checkbutton)["variable"].set(True))
        self.assertEqual(rows["codex"], ("",""))

    def test_short_screen_keeps_actions_and_scrolls_body(self):
        root = self.tk.Tk.return_value
        root.winfo_screenheight.return_value = 720
        self.tk.Frame.return_value.winfo_reqheight.return_value = 725
        self.tk.Frame.return_value.winfo_reqwidth.return_value = 700
        self.show()
        self.assertLessEqual(root.minsize.call_args.args[1], 610)
        self.tk.Scrollbar.return_value.pack.assert_called_once()

    def test_disconnect_requires_confirmation(self):
        self.tk.messagebox.askyesno.side_effect = [False, True]
        self.plan.disconnect.side_effect = lambda: setattr(self.plan.connected,"return_value",False)
        def confirm():
            self.click("Disconnect")
            self.plan.disconnect.assert_not_called()
            self.click("Disconnect")
        self.assertEqual(self.show(confirm)["chatgpt"], ("",""))
        self.plan.disconnect.assert_called_once()

    def test_browser_failure_is_redacted_and_allows_local_use(self):
        self.plan.connected.return_value = False
        self.plan.login.side_effect = RuntimeError("never-echo-test-data")
        rows = self.show(lambda: self.click("Continue with ChatGPT"))
        self.assertEqual(rows["chatgpt"], ("",""))
        self.plan.login.assert_called_once()
        self.assertNotIn("never-echo-test-data", str(self.tk.mock_calls))
        self.assertIn("Sign-in did not finish", str(self.tk.mock_calls))


if __name__ == "__main__":
    unittest.main()
