"""Check the offline panel data, limits and temporary desktop sample."""
import json
from http.client import HTTPConnection
from contextlib import closing
from pathlib import Path
import sys
from urllib.parse import urlsplit
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay_ui as ui


class Panel(unittest.TestCase):
    def test_frame_sequence(self):
        data = ui.frames()
        rows = data["rows"]
        self.assertEqual(len(rows), data["limit"])
        self.assertEqual(rows[4]["prompt"], ui.demo.TASK)
        self.assertEqual(rows[-1]["links"], [[2, 3], [4, 5], [1, 6]])
        for n, row in enumerate(rows, 1):
            self.assertEqual(row["calls"], n)
            self.assertEqual(row["state"], "active" if n < 7 else "candidate")
            self.assertEqual(row["speaker"], "ABABCBA"[n] if n < 7 else None)
        for row in rows[5:]:
            self.assertIn(data["task"], row["prompt"])
            self.assertIn("151 seconds", row["prompt"])

    def test_no_remote_assets(self):
        html = ui.render()
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn(' src="', html)
        self.assertIn((ui.WEB / "discussion.js").read_text("utf8"), html)
        self.assertEqual(html.count("</script>"), 1)
        self.assertNotIn("/*DATA*/", html)
        self.assertNotIn("location.reload(", html)
        self.assertNotIn(".requestSubmit(", html)
        self.assertIn("form.checkValidity()", html)

    def test_temporary_chat(self):
        from desktop_sample import sample
        with sample() as url:
            target = urlsplit(url)
            self.assertEqual(target.hostname, "127.0.0.1")
            with closing(HTTPConnection(target.hostname, target.port, timeout=5)) as conn:
                conn.request("GET", "/api/run?id=" + target.fragment)
                events = json.loads(conn.getresponse().read())["events"]
                self.assertTrue(any("11 seconds left" in event["body"] for event in events))
                conn.request("POST", "/api/consult", body=b"{}")
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                self.assertIn(b"Read-only sample", response.read())


if __name__ == "__main__":
    unittest.main()
