"""Offline release gate controls. No real scan or network required."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_evidence as gate


class GateChecks(unittest.TestCase):
    def setUp(self):
        self.source = ("1" * 40, "2" * 64)
        self.checks = dict.fromkeys(gate.REQUIRED, "passed")
        self.report = dict(version=1, status="passed", checks=self.checks,
                           scope="committed_head_and_ancestry", scan_requested=True, commit=self.source[0])

    def grade(self, code=0, after=None):
        return gate.decision(self.source, after or self.source, (code, self.report))

    def test_public_workflow_runs_every_offline_suite_before_packaging(self):
        from batch_checks import SUITES
        workflow = (gate.ROOT / gate.preflight.WORKFLOW).read_text(encoding="utf8")
        self.assertEqual(gate.preflight.workflow_policy(workflow), 3)
        lines = workflow.splitlines()
        package = lines.index("      - run: python -B verify_release.py MERIT-verified.zip")
        for name in SUITES:
            with self.subTest(name=name):
                command = f"      - run: python -I -B experiments/{name}.py"
                self.assertEqual(lines.count(command), 1)
                self.assertLess(lines.index(command), package)
        self.assertGreater(lines.index(
            "      - run: python -I -B experiments/release_rehearsal.py --archive MERIT-verified.zip"
        ), package)

    def test_complete(self):
        self.assertEqual(self.grade(), (0, "passed"))

    def test_each_required_check_must_pass(self):
        for name in gate.REQUIRED:
            for failed in ("failed", "findings", "missing", "timed_out", "skipped", None,
                           "not_run", "cache_missing", "no_dependency_inventory"):
                with self.subTest(name=name, failed=failed):
                    self.checks[name] = failed
                    self.assertEqual(self.grade(), (2, "blocked"))
            del self.checks[name]
            self.assertEqual(self.grade(), (2, "blocked"))
            self.checks[name] = "passed"

    def test_empty_extra_or_missing(self):
        for checks in ({}, None, dict(self.checks, stale="passed")):
            with patch.dict(self.report, checks=checks):
                self.assertEqual(self.grade(), (2, "blocked"))

    def test_scanners_unavailable(self):
        self.report["status"] = "incomplete"
        self.checks.update(gitleaks="missing", trivy="cache_missing")
        self.assertEqual(self.grade(1), (1, "incomplete"))
        self.checks["gitleaks"] = "findings"
        self.assertEqual(self.grade(1), (2, "blocked"))

    def test_head_or_archive_changed(self):
        for after in (("3"*40, self.source[1]), (self.source[0], "4"*64)):
            self.assertEqual(self.grade(after=after), (2, "blocked"))

    def snapshot_file(self, name, committed, checked_out):
        with TemporaryDirectory() as td:
            root = Path(td).resolve()
            item = root / name
            item.parent.mkdir()
            item.write_bytes(checked_out)
            archive = root / "fixture.zip"
            archive.write_bytes(b"fixed")
            source = self.source[0], {name: committed}, {}
            with patch.object(gate, "ROOT", root), \
                    patch.object(gate.preflight, "inspect_source", return_value=source), \
                    patch.object(gate.preflight, "_git", return_value=b""):
                return gate.snapshot(archive, {})

    def test_launcher_checkout_matches_git_attributes(self):
        expected = self.source[0], gate.sha256(b"fixed").hexdigest()
        for name in ("app/Install-MERIT.cmd", "app/Start-MERIT.cmd"):
            with self.subTest(name=name):
                self.assertEqual(self.snapshot_file(name, b"one\ntwo\n", b"one\r\ntwo\r\n"), expected)

    def test_no_other_checkout_differences_allowed(self):
        name = "app/Start-MERIT.cmd"
        lf, crlf = b"one\ntwo\n", b"one\r\ntwo\r\n"
        for path, source, checkout in [
                (name, lf, lf), (name, lf, b"one\r\ntwo\n"), (name, lf, crlf[:-2]),
                (name, lf, b"one\r\nedit\r\n"), (name, crlf, crlf),
                (name, crlf, b"one\r\r\ntwo\r\r\n"), ("app/other.cmd", lf, crlf),
                ("app/merit.py", lf, crlf), ("docs/desktop.png", lf, crlf)]:
            with self.subTest(path=path, checkout=checkout), self.assertRaises(ValueError):
                self.snapshot_file(path, source, checkout)

    def test_wrong_report_or_exit_status(self):
        for k, v in (("commit", "4"*40), ("status", "incomplete"), ("scope", "working_copy"),
                     ("scan_requested", False), ("version", 2)):
            with patch.dict(self.report, {k:v}):
                self.assertEqual(self.grade(), (2, "blocked"))
        self.assertEqual(self.grade(1), (2, "blocked"))

    def test_contents_checked_before_scan_and_changes_block_after(self):
        with TemporaryDirectory() as td:
            archive = Path(td) / "fixture.zip"
            def save(data):
                with zipfile.ZipFile(archive, "w") as z:
                    z.writestr("MERIT/demo.py", data)
            def inspect(path, env):
                return (self.source[0], gate.sha256(path.read_bytes()).hexdigest())
            def modify(*args, **kwargs):
                save(b"changed")
                return 0, self.report
            with patch.object(gate, "snapshot", side_effect=inspect), \
                    patch.object(gate.preflight, "_tool", return_value=sys.executable), \
                    patch.object(gate.rehearsal, "stage", return_value={"MERIT/demo.py":b"ok"}), \
                    patch.object(gate.preflight, "assess", side_effect=modify) as scan:
                save(b"wrong")
                with self.assertRaises(RuntimeError):
                    gate.check(archive, None)
                scan.assert_not_called()
                save(b"ok")
                code, report = gate.check(archive, None)
                self.assertEqual(code, 2)
                self.assertFalse(report["unchanged"])
                scan.assert_called_once_with(gate.ROOT, scan=True, cache=None)


if __name__ == "__main__":
    unittest.main()
