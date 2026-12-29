"""Offline human review boundary for Sentinel exports. All samples are synthetic."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from sentinel import handoff, telemetry


def frame(at=1700000000, **changes):
    return dict(dict(scrape_s=at, sample_s=at, collector=True, usb=True,
                     temperature_f=88.125, humidity_pct=32.625), **changes)


def lines(*rows):
    return b"".join(json.dumps(row).encode() + b"\n" for row in rows)


class HandoffTests(unittest.TestCase):
    def cli(self, args, raw=b"", expected=0):
        out, err = io.StringIO(), io.StringIO()
        stream = io.TextIOWrapper(io.BytesIO(raw))
        with stream, patch("sys.stdin", stream), redirect_stdout(out), redirect_stderr(err):
            with patch("socket.socket", side_effect=AssertionError("Unexpected network")), \
                 patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")), \
                 patch("subprocess.Popen", side_effect=AssertionError("Unexpected child")), \
                 patch("sqlite3.connect", side_effect=AssertionError("Unexpected journal access")):
                try:
                    handoff.main(args)
                    code = 0
                except SystemExit as exc:
                    code = exc.code
        self.assertEqual(code, expected)
        if expected:
            self.assertEqual(out.getvalue(), "")
        return out.getvalue(), err.getvalue()

    def test_preview_requires_exact_review_and_matches_approved_text(self):
        out, preview = self.cli(["--demo"])
        self.assertEqual(out, "")
        self.assertIn("Synthetic Sentinel demo", preview)
        self.assertIn("usb_disconnected", preview)
        review = preview.split()[-1]
        self.assertRegex(review, r"^[a-f0-9]{64}$")
        packet, errors = self.cli(["--demo", "--approve", review])
        self.assertEqual(errors, "")
        self.assertEqual(preview.split("\n", 1)[1], packet + "\nLocal review ID: " + review + "\n")
        self.assertNotIn(review, packet)
        self.assertEqual(json.loads(packet.splitlines()[1])["configured_limits"], [])
        for bad in (review[:12], review.upper(), "", "not-a-review"):
            self.cli(["--demo", "--approve", bad], expected=2)

    def test_held_alarm_without_raw_readings_or_clock(self):
        raw = lines(frame(), frame(1700000030, sample_s=None, temperature_f=72.75))
        args = ["--stdin", "--now", "1700000030", "--temperature-f", "65", "85"]
        out, preview = self.cli(args, raw)
        self.assertEqual(out, "")
        packet, err = self.cli(args + ["--approve", preview.split()[-1]], raw)
        self.assertEqual(err, "")
        self.assertIn("Offline Sentinel snapshot", packet)
        self.assertEqual(json.loads(packet.splitlines()[1]), {
            "status": "partial", "issues": ["sample_s_unknown"],
            "configured_limits": ["temperature_f"],
            "active_thresholds": ["temperature_f_high"], "thresholds_held": True,
        })
        self.assertNotRegex(packet, r"\d|scrape_s|collector|humidity_pct|aggregates")

    def test_changes_revoke_approval_even_for_identical_messages(self):
        args = ["--stdin", "--now", "1700000000", "--temperature-f", "60", "82"]
        raw = lines(frame())
        _, preview = self.cli(args, raw)
        review = preview.split()[-1]
        for updated, data in [(args, lines(frame(temperature_f=89))),
                              (args, raw + raw), (args, raw.replace(b" ", b"")),
                              (args[:-1] + ["80"], raw),
                              (args[:2] + ["1700000001"] + args[3:], raw)]:
            _, changed = self.cli(updated, data)
            self.assertEqual(preview.rsplit(" ", 1)[0], changed.rsplit(" ", 1)[0])
            self.cli(updated + ["--approve", review], data, expected=2)

    def test_conflict_is_never_summarized_as_healthy(self):
        text, _ = handoff.prepare(io.BytesIO(lines(frame(), frame(usb=False))), now=1700000000)
        facts = json.loads(text.splitlines()[1])
        self.assertEqual(facts["status"], "conflict")
        self.assertEqual(facts["issues"], ["contradictory_evidence"])

    def test_bad_data_and_invalid_options_emit_no_packet_or_raw_values(self):
        args = ["--stdin", "--now", "1700000000"]
        for raw in (b"", b"\xff", b"{}\n", b" " * (telemetry.MAX_BYTES + 1),
                    lines(frame(), frame(note="PRIVATE")), lines(frame(usb="PRIVATE")),
                    lines(frame(1700000001)), lines(frame(humidity_pct=float("nan"))),
                    lines(frame()).replace(b'"usb":', b'"usb":true,"usb":')):
            _, err = self.cli(args, raw, expected=2)
            self.assertNotIn("PRIVATE", err)
        with patch.object(telemetry, "MAX_ROWS", 1):
            self.cli(args, lines(frame()) * 2, expected=2)
            self.cli(args, b"x" * (telemetry.MAX_BYTES + 5), expected=2)
        for bad in (["--stdin"], ["--demo", "--now", "5"], ["--demo", "--app", "PRIVATE"],
                    ["--demo", "--humidity-pct", "99", "10"], ["--now", "PRIVATE"]):
            _, err = self.cli(bad, expected=2)
            self.assertNotIn("PRIVATE", err)
