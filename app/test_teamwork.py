"""Planning, privacy and retry checks against a synthetic local journal."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import knowledge
import merit
import rooms
import teamwork
import workspace_app as app


class TeamworkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "work.db"
        app.setup(self.path)
        self.db = merit.connect(self.path, True)
        self.addCleanup(self.db.close)
        self.providers = {
            "chatgpt:full:demo": ("A", "gpt-astra", "demo"),
            "chatgpt:small:demo": ("B", "gpt-mini", "demo"),
            "claude:large": ("C", "unused", "opus"),
            "ollama:offline": ("D", "offline", "digest"),
            "gemini": ("Metered", "gemini-pro"),
            "agy:default": ("Native", "default"),
            "codex:default": ("Another native", "default"),
        }
        self.full, self.light, self.claude, self.local, self.paid, self.agy, self.codex = self.providers
        self.run = self.start(list(self.providers), "glass")
        self.ask = self.enterContext(patch.object(app.consult, "ask",
                                    return_value=("Test", "once", "Confirmed answer", {})))

    def start(self, members, mode="selected"):
        data = {"members": members, "mode": mode}
        return rooms.create(self.db, data, self.providers)["run"]

    def plan(self, **kw):
        payload = dict({"run": self.run, "question": "What color is the ocean?"}, **kw)
        return app.action(self.db, "/api/plan", payload, self.providers)

    def test_two_lead_room_requires_exact_members_and_native_approval(self):
        run = self.start([self.full, self.agy])
        roles = dict(lead=self.full, reviewer=self.agy)
        plan = self.plan(run=run, assignments=roles, review="check")
        self.assertEqual((plan["lead"], plan["reviewer"], plan["calls"], plan["max_calls"]),
                         (self.full, self.agy, 2, 2))
        self.assertTrue(plan["native_reviewer"])
        with self.assertRaises(ValueError):
            self.plan(run=run, assignments=dict(lead=self.full, reviewer=self.claude))
        for provider in (self.claude, self.agy):
            with self.assertRaises(ValueError):
                app.action(self.db, "/api/consult", dict(run=run, provider=provider,
                           request_id="fixture-123456789", text="Synthetic check"), self.providers)
        self.ask.assert_not_called()

    def test_assign_roles_are_exact_and_scoped(self):
        r=self.start([self.full,self.local,self.agy])
        roles=dict(lead=self.agy,reviewer=self.local,task="Draft two options",check="Compare cost")
        plan=self.plan(run=r,assignments=roles)
        self.assertEqual((plan["lead"],plan["reviewer"],plan["calls"]),(self.agy,self.local,2))
        self.assertTrue(plan["native_lead"])
        self.assertIn(roles["task"],plan["prompt"])
        self.assertNotIn(roles["check"],plan["prompt"])
        self.assertEqual(plan["review_task"],roles["check"])
        for invalid in [{"lead":self.claude},{"lead":self.paid},{"lead":self.full,"reviewer":self.full},
                        {"lead":[]},{"task":"a"*481},{"reviewer":"removed"},{"extra":self.light}]:
            with self.assertRaises(ValueError):
                self.plan(run=r,assignments=invalid)
        self.ask.assert_not_called()

    def test_routing_is_deterministic_and_free_of_side_effects(self):
        first = self.plan()
        self.assertEqual(self.plan(), first)
        self.assertEqual(first["calls"], 1)
        self.assertNotIn(first["lead"], [self.paid, self.agy, self.codex])
        self.assertNotIn(first["reviewer"], [self.paid, self.agy, self.codex])
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM sends").fetchone()[0], 0)
        self.ask.assert_not_called()

    def test_critical_review_prefers_independent_provider_and_bounded_calls(self):
        for mode, expected in [("one", 1), ("check", 2), ("critical", 3), ("auto", 3)]:
            plan = self.plan(question="Review security permissions", review=mode)
            self.assertEqual(plan["calls"], expected)
            self.assertLessEqual(plan["calls"], plan["max_calls"])
            self.assertNotEqual(plan["reviewer"], plan["lead"])
            self.assertIn(self.claude, [plan["lead"], plan["reviewer"]])
        self.ask.assert_not_called()

    def test_no_native_lead_or_metered_fallback_or_forged_members(self):
        for run in (self.start([self.paid, self.agy, self.codex]), merit.create(self.db, "Legacy")):
            with self.assertRaises(ValueError):
                self.plan(run=run, members=list(self.providers), lead=self.full)
        single = self.start([self.local, self.paid])
        plan = self.plan(run=single, review="critical", reviewer=self.light)
        self.assertEqual(plan["lead"], self.local)
        self.assertIsNone(plan["reviewer"])
        self.assertEqual(plan["calls"], 1)
        self.ask.assert_not_called()

    def test_independent_native_review_requires_consent_and_caps_calls(self):
        run = self.start([self.full, self.agy, self.paid])
        plan = self.plan(run=run, review="critical")
        self.assertEqual(plan["lead"], self.full)
        self.assertEqual(plan["reviewer"], self.agy)
        self.assertTrue(plan["native_reviewer"])
        self.assertEqual((plan["calls"], plan["max_calls"]), (2, 2))
        payload = dict(run=run, provider=self.agy, text=plan["prompt"], request_id="agent1")
        with self.assertRaisesRegex(ValueError, "permissions"):
            app.action(self.db, "/api/consult", payload, self.providers)
        self.ask.assert_not_called()
        app.action(self.db, "/api/consult", dict(payload, native_consent=True), self.providers)
        self.ask.assert_called_once()
        # Other eligible text providers take precedence over native agents.
        run = self.start([self.full, self.agy, self.claude])
        self.assertFalse(self.plan(run=run, review="critical")["native_reviewer"])

    def test_failed_cross_family_records_do_not_block_same_family_review(self):
        run = self.start([self.full, self.light, self.claude])
        records = [dict(name="C", skills=["research"], attempts=20, successes=0)]
        app.action(self.db, "/api/profiles", {"profiles": records}, self.providers)
        plan = self.plan(run=run, review="check")
        self.assertEqual({plan["lead"], plan["reviewer"]}, {self.full, self.light})
        self.assertIn("same provider", plan["reason"])
        self.assertFalse(plan["native_reviewer"])

    def test_long_registration_does_not_enter_route_profile(self):
        key = "chatgpt:pro:" + "a"*100
        self.providers[key] = ("Extended", "pro", "a"*100)
        run = self.start([key, self.light])
        records = [dict(name="Extended", skills=["research"], attempts=50, successes=48)]
        app.action(self.db, "/api/profiles", {"profiles": records}, self.providers)
        plan = self.plan(run=run)
        self.assertEqual(key, plan["lead"])
        self.assertNotIn(key, plan["reason"])
        self.assertNotIn(key, plan["prompt"])

    def test_direct_lookup_is_an_advisory_option(self):
        plan = self.plan(question="List files")
        self.assertIn("direct lookup", plan["reason"])
        self.assertTrue(plan["lead"])
        self.ask.assert_not_called()

    def test_truncated_output_is_not_accepted_or_retried(self):
        self.ask.return_value = ("Test", "once", "Incomplete answer", {"truncated": True})
        payload = dict(run=self.run, request_id="short", provider=self.light, text="Ask")
        with self.assertRaisesRegex(ValueError, "output limit"):
            app.action(self.db, "/api/consult", payload, self.providers)
        with self.assertRaises(ValueError):
            app.action(self.db, "/api/consult", payload, self.providers)
        self.ask.assert_called_once()
        self.assertFalse(self.db.execute("SELECT 1 FROM events WHERE body='Incomplete answer'").fetchone())
        self.assertFalse(self.db.execute("SELECT 1 FROM room_turns").fetchone())
        self.assertFalse(self.db.execute("SELECT 1 FROM model_receipts").fetchone())

    def test_profiles_and_remaining_budget_are_respected(self):
        records = [
            dict(name="C", skills=["research"], remaining=1, attempts=40, successes=39),
            dict(name="A", skills=["research"], remaining=0, attempts=50, successes=50),
            dict(name="B", skills=["research"], available=False, attempts=100, successes=100),
        ]
        app.action(self.db, "/api/profiles", {"profiles": records}, self.providers)
        plan = self.plan(review="critical")
        self.assertEqual(plan["lead"], self.claude)
        self.assertEqual(plan["reviewer"], self.local)
        self.assertEqual(plan["calls"], 2)
        self.assertEqual(plan["max_calls"], 2)
        self.ask.assert_not_called()

    def test_skill_version_and_prompt_validation(self):
        text = 'Test "quoting" and\nnewlines'
        out = self.plan(question=text, skill_id="code-fix")
        self.assertEqual(out["skill"], "code-fix")
        self.assertIn("code-fix", out["prompt"])
        self.assertEqual(teamwork.plain(out["prompt"]), text)
        self.assertEqual(teamwork.plain(teamwork.PREFIX + "{"), "")
        self.assertEqual(teamwork.plain(teamwork.PREFIX + "null"), "")
        for params in [{"skill_id": "../anything"}, {"question": "x" * 3201},
                       {"review": "infinite"}, {"question": "password=DoNotSend"}]:
            with self.assertRaises(ValueError):
                self.plan(**params)
        self.ask.assert_not_called()

    def test_solo_history_and_idempotent_delivery(self):
        solo = self.start([self.claude])
        first = self.plan(run=solo, question="Inspect this patch", skill_id="code-fix")
        send = dict(run=solo, request_id="turn1", provider=first["lead"], text=first["prompt"])
        result = app.action(self.db, "/api/consult", send, self.providers)
        self.assertEqual(app.action(self.db, "/api/consult", send, self.providers), result)
        with self.assertRaises(ValueError):
            app.action(self.db, "/api/consult", dict(send, text="Changed"), self.providers)
        self.ask.assert_called_once()
        second = self.plan(run=solo, question="What changed?", history=True)
        self.assertIn("Confirmed answer", second["prompt"])
        self.assertNotIn("Confirmed answer", self.plan(run=solo, history=False)["prompt"])
        self.assertNotIn("Confirmed answer", self.plan(history=True)["prompt"])

    def test_room_context_contains_excerpts_and_omits_past_reference_packets(self):
        doc = knowledge.add(self.db, "Private document", "Do not repeat this attachment.")
        first = self.plan(attachments=[doc["id"]], skill_id="github-triage")
        self.assertIn("Do not repeat this attachment.", first["prompt"])
        app.send(self.db, dict(run=self.run, request_id="request1", provider=first["lead"],
                               text=first["prompt"]), self.providers)
        followup = self.plan(question="What did the other reviewer say?", history=True)
        self.assertIn("Confirmed answer", followup["prompt"])
        self.assertNotIn("Do not repeat this attachment.", followup["prompt"])
        self.assertNotIn("github-triage", followup["prompt"])
        self.assertNotIn("Confirmed answer", json.dumps(self.plan(history=False)))
        self.ask.assert_called_once()


if __name__ == "__main__":
    unittest.main()
