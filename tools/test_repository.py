"""Guard the small set of rules that keep a growing checkout reviewable."""
from base64 import b64decode
from hashlib import sha256
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check


class ReviewedMedia(unittest.TestCase):
    # Tiny 1x1 fixtures. No dependence on generated screenshots or a network.
    fixtures = {
        "docs/desktop.png": b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="),
        "docs/discussion.gif": b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="),
    }

    fixtures["docs/open-floor.png"] = fixtures["docs/desktop.png"]
    fixtures["docs/open-floor.mp4"] = b"\0\0\0 ftypisom" + bytes(32)

    def setUp(self):
        self.pins = check.check_index.REVIEWED_MEDIA
        self.assertEqual(self.pins.keys(), self.fixtures.keys())
        reviewed = {name: (sha256(blob).hexdigest(),) for name, blob in self.fixtures.items()}
        self.enterContext(patch.dict(self.pins, reviewed))

    def test_exact_review_only(self):
        for name, blob in self.fixtures.items():
            validate = check.check_index.validate
            validate(name, "100644", blob, {name})
            for path, mode, data in [
                (name.upper(), "100644", blob), ("docs/copy.png", "100644", blob),
                (name, "100755", blob), (name, "100644", b"print('test')"),
                (name, "100644", blob + b"hidden" + blob[-12:]),
                (name, "100644", blob[:8] + b"metadata" + blob[8:]),
                (name, "100644", blob[:-1]), ("text.md", "100644", blob),
            ]:
                with self.subTest(name=name, path=path, mode=mode), self.assertRaises(ValueError):
                    validate(path, mode, data, {path})
            with self.assertRaises(ValueError):
                validate(name, "100644", blob, set())

    def test_only_the_pinned_movie_gets_extra_space(self):
        movie = "docs/open-floor.mp4"
        c = check.check_index
        body = self.fixtures[movie].ljust(3_072_405, b"0")
        self.pins[movie] = (sha256(body).hexdigest(),)
        c.validate(movie, "100644", body, {movie})
        for name, data in [(movie, body + b"x"), (movie, body[:-1] + b"x"),
                           ("docs/other.mp4", body), ("notes.md", b"a" * 2_000_001)]:
            with self.assertRaises(ValueError):
                c.validate(name, "100644", data, {name})
        oid = "b" * 40
        with patch.object(check.preflight, "_git", return_value=(oid + " blob 3072405\n").encode()):
            uses = {oid: {(movie, "100644")}}
            with patch.object(check.preflight, "_contents", return_value=[(oid, body)]):
                self.assertEqual(list(check.preflight._prior_contents(None, {}, [oid], uses)), [(oid, body)])
            uses[oid].add(("notes.md", "100644"))
            with self.assertRaises(ValueError):
                list(check.preflight._prior_contents(None, {}, [oid], uses))

    def test_previous_pin_only_in_ancestry(self):
        for name, blob in self.fixtures.items():
            self.pins[name] = ("0" * 64,) + self.pins[name]
            with self.assertRaises(ValueError):
                check.check_index.validate(name, "100644", blob, {name})
            check.check_index.validate(name, "100644", blob, {name}, historical=True)

    def test_shared_object_cannot_hide_an_earlier_path_or_mode(self):
        p = check.preflight
        name = "docs/desktop.png"
        blob = self.fixtures[name]
        oid = "a" * 40
        entries = {name: (oid, len(blob), "100644"), "notes.md": ("b" * 40, 0, "100644")}
        for path, mode in [("notes.md", "100644"), (name, "100755")]:
            row = f":000000 {mode} {'0' * 40} {oid} A\0{path}\0".encode()
            with patch.object(p, "_git", return_value=row):
                prior = p._history(None, {}, oid, entries)
            self.assertEqual(prior, {oid: {(path, mode)}})
            with patch.object(p, "_git", return_value=b"fixture\0"), \
                    patch.object(p, "_prior_contents", return_value=[(oid, blob)]), \
                    self.assertRaises(ValueError):
                p._check_history(None, {}, oid, prior, entries)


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

    def test_movie_link_checks_both_the_still_and_the_video(self):
        text = "[![Watch](docs/frame.png)](docs/clip.mp4?raw=true)"
        names = {"docs/frame.png", "docs/clip.mp4"}
        check.links("README.md", text, names)
        for missing in names:
            with self.assertRaises(ValueError):
                check.links("README.md", text, names - {missing})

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
