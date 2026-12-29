"""Source policy and scanner orchestration with disposable Git, no real scanner calls."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import preflight as p

FIXTURE = ("dbos==1.2.3 --hash=sha256:" + "a"*64 + "\n"
           "Example_Tool==2.1 --hash=sha256:" + "b"*64 + "\n")
EXPECTED = {"dbos": "1.2.3", "example-tool": "2.1"}


class PolicyTests(unittest.TestCase):
    def test_reject_unpinned_or_changed_workflow_metadata(self):
        source = (p.ROOT/p.WORKFLOW).read_text(encoding="utf-8")
        self.assertEqual(p.workflow_policy(source), 3)
        for original, replacement in [
                ("checkout@", "checkout@main #"),
                ("actions/setup-node", "other/setup-node"),
                ("workflow_dispatch", "push"),
                ("contents: read", "contents: write"),
                ("fetch-depth: 0", "fetch-depth: 1"),
                ("persist-credentials: false", "persist-credentials: true"),
                ("steps:", "steps:\n      - {uses: other/action@main}"),
                ("steps:", "steps:\n      - uses: 'other/action@main'")]:
            with self.subTest(original=original), self.assertRaises(ValueError):
                p.workflow_policy(source.replace(original, replacement))

    def test_ignore_repository_local_executables(self):
        with patch.object(shutil, "which", return_value=str(p.ROOT/"trivy.exe")):
            self.assertIsNone(p._tool("trivy", p.ROOT))

    def test_reject_oversized_or_missing_revision_before_loading_body(self):
        oid = "a"*40
        for row in (b"", (oid+" blob 2000001\n").encode(), (oid+" tree 4\n").encode()):
            with patch.object(p, "_git", return_value=row) as git, self.assertRaises(ValueError):
                list(p._prior_contents(p.ROOT, {}, [oid]))
            self.assertEqual(git.call_count, 1)
            self.assertIn("--batch-check", git.call_args.args)

    def test_absent_checkout_and_no_scanners(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(p, "_tool", return_value=None):
            code, report = p.assess(folder)
        self.assertEqual(code, 1)
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["checks"]["gitleaks"], "missing")
        self.assertNotIn(folder, json.dumps(report))

    def test_redaction_and_no_false_pass_on_empty_inventory(self):
        for rc, output, expected in [
                (p.FINDINGS, b"TEST_CANARY", "findings"),
                (1, b"TEST_CANARY", "failed"),
                (0, b"{", "failed"),
                (0, b"{}", "no_dependency_inventory"),
                (0, b'{"Results":[{"Class":"secret"}]}', "no_dependency_inventory"),
                (0, b'{"Results":[{"Class":"lang-pkgs"}]}', "no_dependency_inventory"),
                (0, b'{"Results":[{"Secrets":[{"Title":"TEST_CANARY"}]}]}', "findings"),
                (0, b'{"Results":[{"Class":"lang-pkgs","Packages":[{"Name":"demo"}]}]}', "no_dependency_inventory")]:
            mock = subprocess.CompletedProcess([], rc, stdout=output, stderr=b"TEST_CANARY")
            with patch.object(subprocess, "run", return_value=mock) as run:
                self.assertEqual(p._invoke(["fixture"], p.ROOT, {}, True), expected)
                self.assertEqual(run.call_args.kwargs["stderr"], subprocess.DEVNULL)
                self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired([], 1)):
            self.assertEqual(p._invoke(["fixture"], p.ROOT, {}), "failed")

    def test_only_reviewable_pins_from_literal_without_execution(self):
        def read(source):
            return p.lab_inventory({p.LAB_SOURCE:source.encode()})
        assignment = "PINS=" + repr(FIXTURE)
        self.assertEqual(read("raise RuntimeError()\n" + assignment), EXPECTED)
        for source in ("", "PINS=load()", assignment + "\nPINS += 'bad'", assignment + "\n" + assignment,
                       assignment.replace("dbos","another"), assignment.replace("==",">="),
                       assignment.replace("Example_Tool", "DBOS"), assignment.replace("sha256:", ""),
                       assignment.replace("1.2.3", "latest")):
            with self.subTest(source=source), self.assertRaises(ValueError):
                read(source)

    def test_scanner_matches_full_lab_inventory_or_blocks(self):
        dbos = {"Name":"DBOS","Version":"1.2.3"}
        tool = {"Name":"example_tool","Version":"2.1"}
        target = dict(Target=p.LAB_TARGET, Class="lang-pkgs", Type="pip", Packages=[tool,dbos])
        def scan(*results):
            reply = json.dumps(dict(Results=results)).encode()
            with patch.object(subprocess,"run",return_value=subprocess.CompletedProcess([],0,stdout=reply)):
                return p._invoke(["fixture"],p.ROOT,{},True,expected=EXPECTED)
        self.assertEqual(scan(target), "passed")
        self.assertEqual(scan(dict(target,Target=p.LAB_TARGET.replace("/", "\\"))), "passed")
        for changed in (dict(Target="other/requirements.txt"),dict(Type="npm"),dict(Class="os-pkgs"),
                        dict(Packages=[]),dict(Packages=[dbos]),dict(Packages=[dict(dbos,Version="1.2.4"),tool]),
                        dict(Packages=[dbos,tool,dict(tool,Name="extra")])):
            self.assertEqual(scan(dict(target,**changed)), "no_dependency_inventory")
        self.assertEqual(scan(target,target), "failed")
        for invalid in ([dbos,tool,dbos], [dbos,{"Name":"example_tool"}], "not a list"):
            self.assertEqual(scan(dict(target,Packages=invalid)), "failed")
        self.assertEqual(scan(target,dict(Vulnerabilities=[{"id":"test"}])), "findings")


@unittest.skipUnless(shutil.which("git"), "Git required for isolated snapshot tests")
class IsolatedChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.src = self.folder/"repo"
        self.src.mkdir()
        executable = p._tool("git", self.src)
        if not executable:
            self.skipTest("No external Git binary")
        self.env = p._environment(executable, self.folder)
        self.git("init", "--template=")
        self.cache = self.folder/"cache"
        (self.cache/"db").mkdir(parents=True)
        (self.cache/"db"/"trivy.db").write_bytes(b"placeholder")
        wf = self.src/p.WORKFLOW
        wf.parent.mkdir(parents=True)
        wf.write_bytes((p.ROOT/p.WORKFLOW).read_bytes())
        (self.src/"source-files.txt").write_text(p.WORKFLOW+"\n"+p.LAB_SOURCE+"\nexample.py\nsource-files.txt\n")
        (self.src/p.LAB_SOURCE).parent.mkdir(parents=True)
        (self.src/p.LAB_SOURCE).write_text("PINS="+repr(FIXTURE))
        (self.src/"example.py").write_text("print(42)\n")
        self.git("add", "--", p.WORKFLOW, p.LAB_SOURCE, "source-files.txt", "example.py")
        self.commit()
        self.tools = {"git": executable, "gitleaks": "mock-gitleaks", "trivy": "mock-trivy"}
        self.enterContext(patch.object(p, "_tool", side_effect=lambda name, root: self.tools[name]))

    def git(self, *args):
        return p._git(self.src, self.env, *args)

    def commit(self, message="fixture"):
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@localhost",
                 "-c", "commit.gpgSign=false", "commit", "-qm", message)

    def revision(self, source, message="fixture"):
        (self.src/"example.py").write_text(source)
        self.git("add", "--", "example.py")
        self.commit(message)

    def test_review_old_contents_after_cleanup(self):
        canary = "fixture_"+"x"*25
        self.revision("api_key = '"+canary+"'\n")
        self.revision("print(42)\n")
        with patch.object(p, "_invoke", side_effect=AssertionError):
            code, report = p.assess(self.src, scan=True, cache=self.cache)
        self.assertEqual((code, report["status"]), (2, "blocked"))
        self.assertEqual(report["checks"]["source"], "passed")
        self.assertEqual(report["checks"]["history_patterns"], "failed")
        self.assertNotIn(canary, json.dumps(report))
        self.assertNotIn("example.py", json.dumps(report))

    def test_commit_message_review_without_echo(self):
        canary = "fixture_"+"y"*25
        self.revision("print(43)\n", "fixture\n\npassword = '"+canary+"'")
        self.revision("print(44)\n")
        code, report = p.assess(self.src)
        self.assertEqual(code, 2)
        self.assertEqual(report["checks"]["history_patterns"], "failed")
        self.assertNotIn(canary, json.dumps(report))

    def test_repeated_revisions_count_once_and_still_require_scanners(self):
        for number in (43, 42, 43):
            self.revision(f"print({number})\n")
        code, report = p.assess(self.src)
        self.assertEqual((code, report["status"]), (1, "incomplete"))
        self.assertEqual(report["checks"]["history_patterns"], "passed")
        self.assertEqual(report["history"], dict(commit_messages=4, prior_text_blobs=1, legacy_icons=0))

    def test_legacy_icons_get_binary_key_check(self):
        icon = self.src/"web"/"merit.ico"
        icon.parent.mkdir()
        icon.write_bytes(b"\0\xff"+b"sk-"+b"x"*30)
        self.git("add", "--", "web/merit.ico")
        self.commit()
        icon.unlink()
        self.git("add", "--", "web/merit.ico")
        self.commit()
        code, report = p.assess(self.src)
        self.assertEqual(code, 2)
        self.assertEqual(report["checks"]["history_patterns"], "failed")
        self.assertNotIn("x"*30, json.dumps(report))

    def test_requires_explicit_opt_in(self):
        with patch.object(p, "_invoke", side_effect=AssertionError):
            code, report = p.assess(self.src)
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"]["trivy"], "not_run")
        self.assertEqual(report["checks"]["source"], "passed")

    def test_only_committed_source_and_local_history(self):
        (self.src/"example.py").write_text("PRIVATE_WORKTREE\n")
        (self.src/"data").mkdir()
        (self.src/"data"/"unsafe.db").write_text("PRIVATE_WORKTREE\n")
        calls = []

        def fake(cmd, cwd, env, json_output=False, expected=None):
            self.assertNotIn("PRIVATE_CANARY", env)
            self.assertNotIn(str(self.src), cmd)
            calls.append(cmd[0])
            target = Path(cmd[-1])
            if cmd[0] == "mock-gitleaks":
                self.assertIn("--redact=100", cmd)
                self.assertEqual(p._git(target, env, "remote"), b"")
                self.assertEqual(p._git(target, env, "rev-parse", "HEAD"), self.git("rev-parse", "HEAD"))
            else:
                self.assertTrue(json_output)
                self.assertEqual(expected, EXPECTED)
                self.assertEqual((target/p.LAB_TARGET).read_bytes(), b"dbos==1.2.3\nexample-tool==2.1\n")
                for option in ("--skip-db-update", "--offline-scan", "--disable-telemetry",
                               "--skip-java-db-update", "--skip-check-update"):
                    self.assertIn(option, cmd)
                self.assertEqual((target/"example.py").read_text(), "print(42)\n")
                self.assertFalse((target/".git").exists())
            self.assertFalse((target/"data").exists())
            return "passed"

        with patch.dict("os.environ", {"PRIVATE_CANARY": "PRIVATE_WORKTREE"}), patch.object(p, "_invoke", fake):
            code, report = p.assess(self.src, scan=True, cache=self.cache)
        self.assertEqual((code, report["status"]), (0, "passed"))
        self.assertEqual(calls, ["mock-gitleaks", "mock-trivy"])
        self.assertFalse((self.src/p.LAB_TARGET).exists())
        self.assertEqual(report["dependency_scope"],dict(optional_dbos_lab_pins=2))
        self.assertEqual((self.src/"example.py").read_text(), "PRIVATE_WORKTREE\n")
        self.assertNotIn("PRIVATE_WORKTREE", json.dumps(report))

    def test_refuse_unlisted_historical_paths_before_invoking_any_scanner(self):
        (self.src/"unlisted.md").write_text("fixture\n")
        self.git("add", "--", "unlisted.md")
        self.commit()
        (self.src/"unlisted.md").unlink()
        self.git("add", "--", "unlisted.md")
        self.commit()
        with patch.object(p, "_invoke", side_effect=AssertionError):
            code, report = p.assess(self.src, scan=True, cache=self.cache)
        self.assertEqual(code, 2)
        self.assertEqual(report["checks"]["source"], "failed")

    def test_reviewed_retirement_still_inspects_old_secrets(self):
        path = self.src / "old.py"
        with patch.object(p, "RETIRED", frozenset({path.name})):
            for data, expected in [("print(1)", "passed"), ("token = '" + "q"*22 + "'", "failed")]:
                path.write_text(data)
                self.git("add", "--", path.name)
                self.commit()
                path.unlink()
                self.git("add", "--", path.name)
                self.commit()
                _, report = p.assess(self.src)
                self.assertEqual(report["checks"]["history_patterns"], expected)

    def test_missing_cache_never_attempts_a_download(self):
        self.tools["gitleaks"] = None
        with patch.object(p, "_invoke", side_effect=AssertionError):
            code, report = p.assess(self.src, scan=True, cache=self.folder/"empty")
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"]["trivy"], "cache_missing")
        self.assertEqual(report["checks"]["gitleaks"], "missing")


if __name__ == "__main__":
    unittest.main()
