"""All packets and invalid inputs here are fixtures, never private responses."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evaluation as ev


def expected(suite="sentinel", seed=0):
    _, keys, _ = ev.packet(suite, seed)
    return "".join("A" if k else "B" for k in keys.values())


def flip(vector, i):
    return vector[:i] + ("A" if vector[i] == "B" else "B") + vector[i+1:]


class Benchmarks(unittest.TestCase):
    def test_prompt_has_no_scores_and_no_arm_identity(self):
        for suite, seed, size in [("sentinel", 0, 6), ("decisions", 19, 12)]:
            prompt, keys, meta = ev.packet(suite, seed)
            self.assertEqual(len(keys), size)
            self.assertEqual(ev.packet(suite, seed), (prompt, keys, meta))
            self.assertNotIn(meta["fingerprint"], prompt)
            self.assertNotIn(expected(suite, seed), prompt)
            self.assertNotIn("arm1", prompt)
            run = ev.record([expected(suite, seed)], suite, seed)
            self.assertEqual(ev.summarize(run)["arms"]["arm1"]["correct"], size)
        self.assertNotEqual(ev.packet("decisions", 19)[0], ev.packet("decisions", 20)[0])

    def test_version_drift_or_reordering_cannot_compare(self):
        original = ev.record(["A"*12], "decisions", 3)
        other = ev.record(["A"*12], "decisions", 4)
        with self.assertRaises(ValueError):
            ev.compare(original, other)
        with self.assertRaises(ValueError):
            ev.compare(original, ev.record(["A"*12, "A"*12], "decisions", 3))
        for changed in [dict(version=True), dict(seed=True), dict(seed=-1), dict(seed=2**32),
                        dict(suite="other"), dict(suite="sentinel"), dict(fingerprint="old"),
                        dict(seed=4), dict(unexpected={})]:
            with self.subTest(fields=changed), self.assertRaises(ValueError):
                ev.summarize(dict(original, **changed))

    def test_missing_denominator_and_disjoint_exclusions(self):
        report = ev.summarize(ev.record([expected(), "-FURQX"]))
        good, bad = report["arms"].values()
        self.assertEqual((good["paired"], good["correct"], good["total"]), (0, 6, 6))
        self.assertEqual((bad["eligible"], bad["measured"], bad["total"]), (0, 5, 6))
        self.assertEqual(bad["exclusions"], dict(missing=1, failed=1, uncertain=1,
                                               refused=1, quarantined=1, invalid=1))
        self.assertEqual(sum(bad["exclusions"].values()), bad["total"])
        self.assertIsNone(bad["mean_ms"])
        self.assertIsNone(bad["total_micros"])
        self.assertEqual(bad["excluded_cases"][1], "missing")

    def test_one_arm_cannot_hide_another_regression(self):
        key = expected()
        first = ev.record([flip(key, 0), key])
        last = ev.record([flip(key, 1), "------"])
        report = ev.compare(first, last)
        self.assertFalse(report["passed"])
        x, y = report["arms"].values()
        self.assertEqual(x["paired"], 6)
        self.assertEqual(x["corrected_cases"], [1])
        self.assertEqual(x["regressed_cases"], [2])
        self.assertEqual(x["blocked"], ["regression"])
        self.assertEqual(y["blocked"], ["candidate_incomplete"])
        self.assertEqual(y["paired"], 0)
        self.assertEqual(ev.compare(last, first)["arms"]["arm2"]["blocked"], ["baseline_incomplete"])
        self.assertTrue(ev.compare(first, ev.record([key, key]))["passed"])

    def test_cost_and_quality_thresholds(self):
        fixture = ev.record([flip(expected(), 0)])
        def passed(**kw):
            return ev.compare(fixture, fixture, **kw)["passed"]
        self.assertFalse(passed(max_micros=100))
        self.assertFalse(passed(min_correct=6))
        for i, row in enumerate(fixture["arms"]["arm1"]):
            row.update(ms=i, micros=2)
        self.assertTrue(passed(max_micros=12, min_correct=5))
        self.assertFalse(passed(max_micros=11))
        for vals in [dict(max_micros=-1), dict(max_micros=False), dict(min_correct=7)]:
            with self.assertRaises(ValueError):
                passed(**vals)
        # A failed call can still cost money.
        fixture["arms"]["arm1"][0]["outcome"] = "F"
        stats = ev.summarize(fixture)["arms"]["arm1"]
        self.assertEqual((stats["mean_ms"], stats["total_micros"], stats["micros_per_accepted"]),
                         (2.5, 12, 2.4))
        self.assertFalse(passed())

    def test_strict_vocabulary_and_bounds(self):
        for vectors in [[], ["A"*6]*33, ["A"*5], ["A"*7], ["A"*6 + "\n"],
                        ["a"*6], ["AA AA "], ["*AABB*"], ["Ａ"*6], [True]]:
            with self.assertRaises(ValueError):
                ev.record(vectors)
        for values in [dict(ms=True), dict(micros=1.5), dict(ms=2**48), dict(micros=-1),
                       dict(key="A"), dict(outcome="A "), dict(outcome=[]), dict(outcome=""),
                       dict(outcome=None), dict(outcome="-", ms=0), dict(outcome="AA")]:
            fixture = ev.record([expected()])
            fixture["arms"]["arm1"][0].update(values)
            with self.assertRaises(ValueError):
                ev.summarize(fixture)
        for arms in [{}, [], {"who":"test"}, {"arm1":[]}, {"arm1":[None]*6}]:
            with self.assertRaises(ValueError):
                ev.summarize(dict(ev.record([expected()]), arms=arms))


class Commands(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def cli(self, *args, stdin="", status=0):
        out, err = io.StringIO(), io.StringIO()
        with patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out), redirect_stderr(err):
            try:
                rc = ev.main(list(args))
            except SystemExit as exc:
                rc = exc.code
        self.assertEqual(rc, status, err.getvalue())
        self.assertNotIn("PRIVATE_MARK", out.getvalue() + err.getvalue())
        return out.getvalue()

    def test_complete_cli_and_no_overwrite(self):
        original = self.folder / "original.json"
        later = self.folder / "later.json"
        self.assertEqual(self.cli("prompt").strip(), ev.packet()[0])
        self.cli("record", "--out", str(original), stdin=expected()+"\r\n"+expected())
        saved = original.read_bytes()
        self.cli("record", "--out", str(original), stdin="AAAAAA", status=2)
        self.assertEqual(original.read_bytes(), saved)
        report = json.loads(self.cli("score", str(original)))
        self.assertEqual(report["arms"]["arm2"]["correct"], 6)
        self.assertIn("Identity is unverified", report["warning"])
        self.cli("compare", str(original), str(original), status=2)
        self.cli("compare", str(original), str(original), "--confirm-order")
        self.cli("record", "--out", str(later), stdin=expected()+"\n"+flip(expected(), 3))
        result = json.loads(self.cli("compare", str(original), str(later), "--confirm-order", status=1))
        self.assertIn("Identity is unverified", result["warning"])
        self.assertEqual(result["arms"]["arm2"]["regressed_cases"], [4])

    def test_invalid_input_never_creates_or_echoes(self):
        path = self.folder / "result.json"
        for raw in ["PRIVATE_MARK"*1000, expected()+"\n\n", "", "ABC", "AAAAAA\nPRIVATE_MARK"]:
            self.cli("record", "--out", str(path), stdin=raw, status=2)
            self.assertFalse(path.exists())
        run = json.dumps(ev.record([expected()]))
        for raw in [b"{}", b"\xff", b"["*1100, b" "*65537, b"PRIVATE_MARK",
                    ('{"version":1,' + run[1:]).encode(),
                    run.replace('"ms": null', '"ms": null, "ms": null').encode(),
                    run.replace('"ms": null', '"ms": NaN').encode()]:
            path.write_bytes(raw)
            self.cli("score", str(path), status=2)
