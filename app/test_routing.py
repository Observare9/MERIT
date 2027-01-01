"""Tests for the advisory router and the bundled project instructions."""
import json
import unittest
from unittest.mock import patch

import routing


def record(name, **kw):
    return {"name": name, "skills": ["research"], **kw}


class RouterTests(unittest.TestCase):
    def test_only_regular_bundled_skills_are_read(self):
        routing._skill.cache_clear()
        self.addCleanup(routing._skill.cache_clear)
        with patch.object(routing.Path, "read_text", side_effect=AssertionError("unexpected read")):
            with patch.object(routing.Path, "resolve", side_effect=AssertionError("unexpected lookup")):
                with self.assertRaisesRegex(ValueError, "Unknown skill"):
                    routing._skill("unlisted")
            with patch.object(routing.Path, "resolve", return_value=routing._ROOT):
                with self.assertRaisesRegex(ValueError, "Unexpected skill path"):
                    routing._skill("research")
            with patch.object(routing.Path, "is_file", return_value=False):
                with self.assertRaisesRegex(ValueError, "Unexpected skill path"):
                    routing._skill("research")

    def test_catalog_and_briefs(self):
        items = routing.catalog()
        self.assertEqual(len({s["id"] for s in items}), 9)
        for s in items:
            route = routing.route("A specific question", skill_id=s["id"])
            self.assertEqual(route["version"], s["version"])
            self.assertEqual(route["title"], s["title"])
            self.assertTrue(s["description"])
            self.assertIn(s["title"], route["prompt"])
            self.assertEqual(len(route["checks"]), 3)
            self.assertEqual(route["kind"], "manual")
            self.assertIsNone(route["candidate"])
            json.dumps(route, allow_nan=False)
        items[0]["id"] = "modified"
        self.assertNotEqual(routing.catalog()[0]["id"], "modified")

    def test_routing(self):
        cases = [
            ("Evaluate a new GitHub repo", "github-triage"),
            ("Check a skill on github.com", "skill-review"),
            ("Compare pstack and gstack for a project", "skill-review"),
            ("Independently review a GitHub diff", "independent-check"),
            ("Verify this fix in the repo", "independent-check"),
            ("Fix a bug in our skill loader", "code-fix"),
            ("Compare three temperature sensors", "research"),
            ("Review the mobile app for keyboard usability", "ui-critique"),
            ("Critique this dashboard", "ui-critique"),
            ("Fix the UI crash", "code-fix"),
            ("Threat model project membership", "threat-model"),
            ("Audit the access controls", "threat-model"),
            ("Benchmark the model router", "benchmark"),
            ("Reduce token usage", "benchmark"),
            ("Edit this essay in my voice", "edit-prose"),
            ("Draft a short email", "edit-prose"),
            ("Fix my grammar", "edit-prose"),
            ("Rewrite a Python function", "research"),
        ]
        for question, expected in cases:
            with self.subTest(question=question):
                self.assertEqual(routing.route(question)["skill"], expected)

    def test_new_skills_keep_usage_and_permissions_visible(self):
        guard = routing.route("Threat modeling for group chats")
        self.assertTrue(guard["risk"])
        self.assertIn("read-only", guard["prompt"])
        self.assertIn("owner approval", guard["checks"][-1])
        for key in ("ui-critique", "threat-model", "benchmark", "edit-prose"):
            with self.subTest(key=key):
                pool = [record("specialist", skills=[key], remaining=0), record("generic")]
                self.assertEqual(routing.route("Task", skill_id=key, candidates=pool)["kind"], "blocked")
                pool[0]["remaining"] = 2
                self.assertEqual(routing.route("Task", skill_id=key, candidates=pool)["candidate"], "specialist")

    def test_direct_lookup_and_scope(self):
        self.assertEqual(routing.route("Count rows in log.csv")["kind"], "direct")
        self.assertEqual(routing.route("Find latest commit SHA for a/b")["kind"], "direct")
        self.assertNotEqual(routing.route("Count files and assess the patterns")["kind"], "direct")
        self.assertEqual(routing.route("Count files", skill_id="research")["kind"], "manual")

    def test_capability_and_capacity_first(self):
        pool = [record("other", skills=["skill-review"]), record("off", available=False),
                record("empty", remaining=0), record("private", allowed=False)]
        result = routing.route("Compare two sensors", candidates=pool)
        self.assertEqual(result["kind"], "blocked")
        self.assertFalse(result["prompt"])
        for candidate in pool:
            with self.assertRaises(ValueError):
                routing.route("Compare two sensors", candidates=pool, preferred=candidate["name"])
        pool.append(record("okay", remaining=3))
        self.assertEqual(routing.route("Compare two sensors", candidates=pool)["candidate"], "okay")

    def test_observations_beat_lucky_one_off(self):
        pool = [record("small", successes=1, attempts=1, latency=.1, cost=1),
                record("large", successes=37, attempts=40, latency=2, cost=3)]
        result = routing.route("Compare sensors", "conserve", pool)
        self.assertEqual(result["candidate"], "large")
        self.assertIn("37 of 40", result["reason"])
        self.assertEqual(routing.route("Compare sensors", candidates=pool, preferred="small")["candidate"], "small")

    def test_budget_and_time_with_equal_evidence(self):
        pool = [record("lower usage", successes=9, attempts=10, cost=2, latency=30),
                record("faster", successes=9, attempts=10, cost=8, latency=4)]
        self.assertEqual(routing.route("Compare sensors", "conserve", pool)["candidate"], "lower usage")
        self.assertEqual(routing.route("Compare sensors", "balanced", pool)["candidate"], "faster")

    def test_sensitive_actions_prioritize_evidence(self):
        pool = [record("cheap", successes=90, attempts=100, cost=1),
                record("proven", successes=94, attempts=100, cost=3)]
        result = routing.route("Plan production rollout", "conserve", pool)
        self.assertTrue(result["risk"])
        self.assertIn("read-only", result["prompt"])
        self.assertIn("owner approval", result["checks"][-1])
        self.assertEqual(result["candidate"], "proven")
        self.assertEqual(routing.route("Compare sensors", "conserve", pool)["candidate"], "cheap")
        self.assertEqual(routing.route("Compare sensors", "thorough", pool)["candidate"], "proven")

    def test_unknown_cost_and_zero_success(self):
        pool = [record("unmeasured"), record("measured", cost=3)]
        result = routing.route("Estimate size", "conserve", pool)
        self.assertEqual(result["candidate"], "measured")
        self.assertIn("quota unknown", result["reason"])
        self.assertEqual(routing.route("Estimate size", candidates=[record("failed", attempts=5)])["kind"], "blocked")

    def test_bad_inputs(self):
        bad = [{"name": "x", "skills": "research"}, record("x", attempts=-1),
               record("x", successes=2, attempts=1), record("x", latency=-1),
               record("x", cost=float("nan")), record("x", remaining=False),
               record("x", allowed="yes"), record("x", cost=float("inf"))]
        for row in bad:
            with self.assertRaises(ValueError):
                routing.route("Estimate size", candidates=[row])
        for kw in [{"skill_id": "../score"}, {"skill_id": []}, {"mode": []},
                   {"mode": "turbo"}, {"candidates": [record("X"),record("x")]}]:
            with self.assertRaises(ValueError):
                routing.route("Estimate size", **kw)
        for text in ["", "  ", None, "x"*4001, "token=private", "\x00"]:
            with self.assertRaises(ValueError):
                routing.route(text)


if __name__ == "__main__":
    unittest.main()
