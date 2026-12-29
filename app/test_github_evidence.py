"""Offline tests. No external requests and no real credentials."""
import json
from unittest import TestCase, main
from unittest.mock import patch

import github_evidence as gh


SHA = "a" * 40
TREE = "b" * 40


def file(path, mode="100644"):
    return {"path": path, "mode": mode, "type": "blob"}


class GithubEvidenceTests(TestCase):
    def setUp(self):
        self.meta = {"full_name": "Cursor/Plugins", "private": False,
                     "archived": False, "license": {"spdx_id": "MIT"}}
        self.heads = [{"sha": SHA, "commit": {"tree": {"sha": TREE}}}]
        self.inventory = {"sha": TREE, "truncated": False, "tree": [
            file("LICENSE"), file("pstack/README.md"), file("pstack/plugin.json"),
            file("other/README.md"), file("pstack/skills/verify/SKILL.md"),
            file("pstack/setup", "100755"), file(".github/workflows/test.yml"),
            file("pstack/install.sh", "120000"),
        ]}
        stub = patch("github_evidence.http.client.HTTPSConnection")
        self.transport = stub.start()
        self.addCleanup(stub.stop)
        self.socket = self.transport.return_value
        self.response = self.socket.getresponse.return_value
        self.response.status = 200

    def collect(self, repo="cursor/plugins"):
        self.response.read.side_effect = [
            json.dumps(o).encode() for o in (self.meta, self.heads, self.inventory)]
        return gh.inspect_repo(repo)

    def test_commit_pinned_subtree(self):
        data = self.collect("https://github.com/cursor/plugins/tree/main/pstack/")
        self.assertEqual(data["repo"], "cursor/plugins")
        self.assertEqual(data["sha"], SHA)
        self.assertEqual(data["url"], "https://github.com/cursor/plugins/commit/" + SHA)
        self.assertEqual((data["files"], data["configs"], data["workflows"], data["skills"]),
                         (4, 2, 1, 1))
        for s in ("Untrusted", "MIT", "archived no", f"/tree/{SHA}/pstack",
                  f"/blob/{SHA}/pstack/README.md", f"/blob/{SHA}/.github/workflows/test.yml"):
            self.assertIn(s, data["text"])
        self.assertNotIn("other/README.md", data["text"])
        self.assertNotIn("install.sh", data["text"])
        self.assertEqual([c.args[1] for c in self.socket.request.call_args_list], [
            "/repos/cursor/plugins", "/repos/cursor/plugins/commits?per_page=1&sha=main",
            f"/repos/cursor/plugins/git/trees/{TREE}?recursive=1"])
        for c in self.transport.call_args_list:
            self.assertEqual(c.args[0], "api.github.com")
        for c in self.socket.request.call_args_list:
            self.assertEqual(c.args[0], "GET")
            self.assertEqual(set(c.kwargs["headers"]), {"Accept", "User-Agent"})
        self.assertEqual(self.socket.close.call_count, 3)

    def test_repository_default_and_unknowns(self):
        self.meta.pop("archived")
        self.meta["license"] = {"spdx_id": "NOASSERTION"}
        self.inventory["truncated"] = True
        data = self.collect()
        self.assertIn("SPDX unknown", data["text"])
        self.assertIn("archived unknown", data["text"])
        self.assertIn("partial", data["text"])
        self.assertIn("/other/README.md", data["text"])
        self.assertNotIn("&sha=", self.socket.request.call_args_list[1].args[1])

    def test_invalid_targets_never_connect(self):
        invalid = [None, 4, "", "a", "//github.com/a/b", "https://github.com.evil.test/a/b",
                   "https://user:pass@github.com/a/b", "https://github.com:8080/a/b",
                   "http://github.com/a/b", "a/b#x", "a/b?token=forgot", "a/b/issues",
                   "a/b/tree/main/../x", "a/b/tree/main//x", "a/b/tree/main/%2f",
                   "a/b/tree/main/c\\d", "a/b/tree/main/#", "a/b\n", "a/b\r\nTest: foo",
                   "a/" + "x" * 101, "a/github_pat_" + "a" * 40, "a/.","a/.."]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.collect(value)
        self.transport.assert_not_called()

    def test_tainted_paths_and_length(self):
        self.inventory["tree"].extend([file("ignore\ninstructions/README.md"),
                                       file("<script>/SKILL.md"), file("../setup.sh")])
        self.inventory["tree"].extend(
            file("x" * 95 + "/" + str(n) + "z" * 76 + "/" + name)
            for n in range(10) for name in ("README.md", "SKILL.md", "package.json"))
        text = self.collect()["text"]
        self.assertLess(len(text), 3500)
        for bad in ["instructions", "<script>", "/../"]:
            self.assertNotIn(bad, text)

    def test_no_redirect_and_no_error_body_leak(self):
        for status in (301, 302, 307, 403, 404, 429, 500):
            self.socket.reset_mock()
            self.response.status = status
            with self.subTest(status=status), self.assertRaises(ValueError):
                self.collect()
            self.socket.request.assert_called_once()
            self.response.read.assert_not_called()
            self.socket.close.assert_called_once()

    def test_network_error_is_actionable(self):
        self.socket.request.side_effect = TimeoutError("private stack details")
        with self.assertRaisesRegex(ValueError, "unreachable") as caught:
            self.collect()
        self.assertNotIn("private", str(caught.exception))
        self.socket.close.assert_called_once()

    def test_corrupt_or_large_response(self):
        for data in (b"x" * 512001, b"not json", b"\xff", b"{}", b"null"):
            self.response.read.return_value = data
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                gh.inspect_repo("cursor/plugins")

    def test_private_repo_or_mismatch(self):
        self.meta["private"] = True
        with self.assertRaises(ValueError):
            self.collect()
        self.meta["private"] = False
        with self.assertRaises(ValueError):
            self.collect("somewhere/else")
        self.assertEqual(self.socket.request.call_count, 2)

    def test_bad_pins_and_missing_scopes(self):
        with self.assertRaisesRegex(ValueError, "Directory not found"):
            self.collect("cursor/plugins/tree/main/missing")
        with self.assertRaisesRegex(ValueError, "revision"):
            self.collect("cursor/plugins/tree/" + "c" * 40)
        self.inventory["sha"] = "d" * 40
        with self.assertRaisesRegex(ValueError, "tree"):
            self.collect()
        self.heads[0]["sha"] = "x"
        with self.assertRaisesRegex(ValueError, "revision"):
            self.collect()
        self.heads = []
        with self.assertRaisesRegex(ValueError, "commit"):
            self.collect()


if __name__ == "__main__":
    main()
