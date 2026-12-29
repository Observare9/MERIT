"""Guard the small set of rules that keep a growing checkout reviewable."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check


class SourcePolicy(unittest.TestCase):
    def paths(self, *names):
        check.check_index.check_paths([("100644", n) for n in names])

    def test_portable(self):
        self.paths(".github/workflows/verify.yml", "app/.vscode/tasks.json",
                   "app/one.py", "app/two.py", "docs/COM10.md")

    def test_reserved(self):
        for p in ("app/NUL.txt", "app/com1.log", "aux", ".git/config", "app/.env.dev",
                  "docs/PRN.md", "app/../key", "a//b", "./docs/x", "app/dir./t",
                  "x:y", "x\\y", "data/db", "/a", "log\na", "x\x00", "a" * 201):
            with self.subTest(p=p), self.assertRaises(ValueError):
                self.paths(p)

    def test_no_hidden_redirect(self):
        for m in ("120000", "160000", "040000"):
            with self.assertRaises(ValueError):
                check.check_index.check_paths([(m, "app/model.py")])

    def test_case_and_prefixes(self):
        for pair in [("a", "a"), ("app", "app/file"), ("APP/a", "app/b"), ("a/b", "A/B")]:
            for ordered in [pair, pair[::-1]]:
                with self.assertRaises(ValueError):
                    self.paths(*ordered)

    def test_links_are_tracked_and_case_exact(self):
        check.links("docs/start.md", "[go](../README.md)", {"README.md"})
        for dest in ("../readme.md", "draft.md", "../../README.md", "file:///draft"):
            with self.assertRaises(ValueError):
                check.links("docs/start.md", f"[go]({dest})", {"README.md"})

    def test_artifacts(self):
        for blob in (b"binary\x00", b"api_key = '"+b"x"*25+b"'", b"\xff", b"x"*2000001):
            with self.assertRaises(ValueError):
                check.check_index.validate("a.py", "100644", blob, {"a.py"})

    def test_wrong_tree(self):
        for responses in ([b"x"], [b"", b"x"], [b"", b"", b"x"]):
            with patch.object(check.check_index, "git", side_effect=responses), self.assertRaises(ValueError):
                check.check_tree(True)
        with patch.object(check.check_index, "git", side_effect=[b"", b""]):
            check.check_tree(False)


if __name__ == "__main__":
    unittest.main()
