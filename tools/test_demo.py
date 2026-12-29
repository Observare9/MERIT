"""Offline checks for the public walkthrough. Run with python -I -B tools/test_demo.py."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import sys
import unittest


def offline(event, args):
    # Regression tripwire for this process. No OS isolation is implied.
    if event.startswith(("socket.", "sqlite3.connect", "subprocess.", "os.system")):
        raise AssertionError(event)
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        raise AssertionError("Unexpected writable file")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.addaudithook(offline)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo


class Walkthrough(unittest.TestCase):
    def test_requests_and_replies(self):
        turns = demo.replay()
        self.assertEqual([m.speaker for m in turns], list("ABABCBA"))
        self.assertEqual([m.recipient for m in turns], [*list("BABCBA"), "user"])
        self.assertEqual([m.parent for m in turns], [0, 1, 2, 1, 4, 1, 0])
        self.assertEqual(turns[4].text, f"{61 + 90} seconds")
        self.assertIn("151", turns[-1].text)

    def test_skip_and_stop(self):
        self.assertEqual(demo.check_rejection(False), "unresolved")
        self.assertEqual(demo.check_rejection(True), "stopped")

    def test_repeatable(self):
        def output():
            with redirect_stdout(StringIO()) as buf:
                demo.main()
            return buf.getvalue()

        first = output()
        self.assertEqual(first, output())
        self.assertEqual(first.count("-> user"), 1)
        self.assertIn(demo.TASK, first)


if __name__ == "__main__":
    unittest.main()
