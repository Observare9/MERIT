"""Exercise Git only in disposable repositories, with synthetic files."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import workspaces as ws


@unittest.skipUnless(shutil.which("git"), "Git required for native worktree checks")
class Worktrees(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(ws, "ROOT", self.root))
        ws.git(self.root, "init", "-q", "-b", "main")
        self.out = self.root / "out" / "worktrees"
        self.manifest = self.root / "source-files.txt"
        self.manifest.write_bytes(b".gitignore\nhello.py\nsource-files.txt\n")
        (self.root / ".gitignore").write_bytes(b"/out/\n*.db\n")
        self.code = self.root / "hello.py"
        self.code.write_bytes(b"print(1)\n")
        self.commit(".gitignore", "source-files.txt", "hello.py")

    def commit(self, *files, folder=None):
        root = folder or self.root
        ws.git(root, "add", "--", *files)
        ws.git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@localhost",
               "commit", "-q", "-m", "fixture")

    def test_native_isolation_and_status(self):
        (self.root / "personal.db").write_bytes(b"PRIVATE_CANARY")
        self.assertEqual(ws.status(), [])
        original = ws.git(self.root, "rev-parse", "HEAD")
        with patch.dict(os.environ, {"GIT_DIR":str(self.root / "wrong")}):
            first = ws.add("review-a")
        self.assertEqual(first["folder"], "out/worktrees/review-a")
        self.assertEqual(first["base"], original.decode().strip())
        ws.add("review-b")
        a, b = self.out / "review-a", self.out / "review-b"
        self.assertFalse((a / "personal.db").exists())
        self.assertEqual((a / "hello.py").read_bytes(), self.code.read_bytes())
        (a / "hello.py").write_bytes(b"print(2)\n")
        self.commit("hello.py", folder=a)
        (a / "hello.py").write_bytes(b"print(3)\nprint(4)\n")
        ws.git(a, "add", "--", "hello.py")
        (a / "PRIVATE_FILENAME.py").write_bytes(b"PRIVATE_CANARY")
        (b / "hello.py").write_bytes(b"print(5)\n")
        summary = ws.status()
        self.assertNotIn("PRIVATE", json.dumps(summary))
        x, y = summary
        self.assertEqual((x["task"], x["ahead"], x["staged"], x["untracked"]),
                         ("review-a", 1, 1, 1))
        self.assertEqual((x["files"], x["added"], x["removed"]), (1, 2, 1))
        self.assertEqual((y["task"], y["unstaged"], y["staged"]), ("review-b", 1, 0))
        self.assertEqual(ws.git(self.root, "rev-parse", "HEAD"), original)
        self.assertEqual(self.code.read_bytes(), b"print(1)\n")
        self.assertFalse(ws.git(self.root, "status", "--porcelain"))

    def test_name_boundaries_and_no_existing_directory_adoption(self):
        for value in ["..", "a/b", "x\\y", "--force", "a.b", "a--b", "q-", "a b", "X", "com1",
                      "nul", "aux", "C:/bad", "a"*41, "a\n", "a;b", ""]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                ws.add(value)
        target = self.out / "taken"
        target.mkdir(parents=True)
        with self.assertRaises(ValueError):
            ws.add("taken")
        self.assertEqual(list(target.iterdir()), [])
        ws.git(self.root, "branch", "merit-task/in-use")
        with self.assertRaises(ValueError):
            ws.add("in-use")
        self.assertFalse((self.out / "in-use").exists())

    def test_refuse_dirty_staged_and_unlisted_files(self):
        self.code.write_bytes(b"print(2)\n")
        with self.assertRaises(ValueError):
            ws.add("dirty")
        ws.git(self.root, "add", "--", "hello.py")
        with self.assertRaises(ValueError):
            ws.add("staged")
        (self.root / "unlisted.py").write_bytes(b"print(3)\n")
        self.commit("unlisted.py")
        with self.assertRaisesRegex(ValueError, "manifest"):
            ws.add("unlisted")
        self.assertFalse(self.out.exists())

    def test_refuse_committed_synthetic_secret(self):
        self.code.write_bytes(b"secret = '" + b"y"*24 + b"'\n")
        self.commit("hello.py")
        with self.assertRaisesRegex(ValueError, "sensitive"):
            ws.add("blocked")
        self.assertFalse(self.out.exists())

    def test_require_ignored_path(self):
        (self.root / ".gitignore").write_bytes(b"*.db\n/out/worktrees/unprotected/source-files.txt\n")
        self.commit(".gitignore")
        with self.assertRaises(ValueError):
            ws.add("unprotected")
        self.assertFalse(self.out.exists())

    def test_local_checkout_filter_is_refused(self):
        ws.git(self.root, "config", "--local", "filter.fixture.required", "true")
        with self.assertRaisesRegex(ValueError, "filters"):
            ws.add("filtered")
        self.assertFalse(self.out.exists())

    def test_refuse_junction_at_any_target_level(self):
        original = Path.is_junction
        for hazard in (self.root / "out", self.out, self.out / "new"):
            with patch.object(Path, "is_junction",
                              lambda path: path == hazard or original(path)), self.assertRaises(ValueError):
                ws.add("new")
        self.assertFalse(self.out.exists())
