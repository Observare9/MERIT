"""Offline Sentinel snapshots with synthetic timestamps and no service dependencies."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from sentinel import telemetry as t


def row(second=0, **values):
    data = dict(scrape_s=second, sample_s=second, collector=True, usb=True,
                temperature_f=77.4, humidity_pct=40.9)
    data.update(values)
    return data


class TelemetryTests(unittest.TestCase):
    def test_reported_measurements_with_simulated_disconnect(self):
        state = t.assess(t.fixture(), now=t.DEMO_NOW)
        self.assertEqual(state["status"], "healthy")
        self.assertEqual(state["limits"], {})
        counts = state["counts"]
        self.assertEqual((counts["scrapes"], counts["samples"], counts["repeated_samples"]), (7, 3, 4))
        self.assertEqual((counts["incidents"], counts["recoveries"]), (1, 1))
        self.assertEqual(state["aggregates"]["temperature_f"]["mean"], 77.4)
        self.assertEqual(state["aggregates"]["humidity_pct"]["mean"], 40.9)
        self.assertEqual([x["kind"] for x in state["alert_preview"]], ["incident", "update", "recovery"])

    def test_cached_sample_cannot_be_freshened_by_scrape(self):
        readings = [row(i, sample_s=0) for i in range(0, 151, 30)]
        self.assertEqual(t.assess(readings[:-1], now=120)["status"], "healthy")
        state = t.assess(readings, now=150)
        self.assertEqual(state["status"], "stale")
        self.assertEqual(state["ages_s"], {"scrape": 0, "sample": 150})
        self.assertEqual(state["issues"], ["sample_stale"])
        self.assertEqual(state["counts"]["usable_samples"], 1)
        self.assertEqual(state["alert_preview"][0]["age_s"], 29)

    def test_scrape_silence_during_and_after_stream(self):
        self.assertFalse(t.assess([row()], now=60)["issues"])
        self.assertEqual(t.assess([row()], now=61)["issues"], ["scrape_stale"])
        self.assertEqual(t.assess([row()], now=121)["issues"], ["scrape_stale", "sample_stale"])
        state = t.assess([row(), row(180)], now=180)
        self.assertEqual(state["status"], "healthy")
        self.assertEqual([x["age_s"] for x in state["alert_preview"]], [119, 59, 0])
        self.assertEqual(state["counts"]["recoveries"], 1)

    def test_collector_requires_a_new_sample_to_clear(self):
        data = [row(), row(30, collector=False, sample_s=None), row(60, sample_s=0)]
        lost = t.assess(data[:2], now=30)
        self.assertEqual((lost["status"], lost["issues"]), ("outage", ["collector_offline", "sample_s_unknown"]))
        self.assertEqual(t.assess(data, now=60)["issues"], ["awaiting_new_sample"])
        fresh = t.assess(data+[row(90)], now=90)
        self.assertEqual(fresh["status"], "healthy")
        self.assertEqual(fresh["counts"]["recoveries"], 1)

    def test_no_data_and_partial_measurements_are_not_inferred(self):
        self.assertEqual(t.assess([], now=1)["issues"], ["no_data"])
        for key in ["temperature_f", "humidity_pct", "usb", "collector", "sample_s"]:
            with self.subTest(key=key):
                report = t.assess([row(**{key: None})], now=0)
                self.assertEqual(report["status"], "partial")
                self.assertIn(key+"_unknown", report["issues"])
                self.assertIsNone(report["aggregates"]["temperature_f"])
                self.assertEqual(report["counts"]["usable_samples"], 0)

    def test_missing_source_time_holds_alarm_until_new_acquisition(self):
        limits = dict(temperature_f=(60, 80))
        data = [row(0, temperature_f=90), row(30, sample_s=0, temperature_f=90),
                row(95, sample_s=None)]
        held = t.assess(data, now=95, **limits)
        self.assertEqual(held["status"], "partial")
        self.assertEqual(held["issues"], ["sample_s_unknown"])
        self.assertEqual(held["ages_s"], {"scrape": 0, "sample": None})
        self.assertTrue(held["thresholds_held"])
        self.assertEqual(held["active_thresholds"], ["temperature_f_high"])
        self.assertEqual(held["counts"]["excursions"], 1)
        self.assertEqual(held["counts"]["recoveries"], 0)
        self.assertEqual([e["status"] for e in held["alert_preview"]], ["excursion", "stale", "partial"])
        self.assertTrue(all(e["active_thresholds"] == ["temperature_f_high"] for e in held["alert_preview"]))
        expired = t.assess(data, now=156, **limits)
        self.assertEqual(expired["issues"], ["scrape_stale", "sample_s_unknown"])
        self.assertTrue(expired["thresholds_held"])
        # A newly scraped value acquired before the gap cannot clear the alarm.
        data.append(row(110, sample_s=90))
        stale = t.assess(data, now=110, **limits)
        self.assertEqual(stale["issues"], ["awaiting_new_sample"])
        self.assertTrue(stale["thresholds_held"])
        self.assertEqual(stale["counts"]["recoveries"], 0)
        final = t.assess(data+[row(120)], now=120, **limits)
        self.assertEqual(final["status"], "healthy")
        self.assertEqual(final["active_thresholds"], [])
        self.assertFalse(final["thresholds_held"])
        self.assertEqual(final["counts"]["recoveries"], 1)
        self.assertEqual(final["alert_preview"][-1]["kind"], "recovery")

    def test_old_or_incomplete_evidence_cannot_open_an_alarm(self):
        for invalid in [
                [row(150, sample_s=0, temperature_f=90)],
                [row(130, sample_s=0), row(150, sample_s=100, temperature_f=90)],
                [row(95, sample_s=None, temperature_f=90)],
                [row(95, humidity_pct=None, temperature_f=90)],
                [row(95, sample_s=None), row(120, sample_s=90, temperature_f=90)],
                [row(95, collector=False, temperature_f=90)]]:
            with self.subTest(invalid=invalid):
                state = t.assess(invalid, now=invalid[-1]["scrape_s"], temperature_f=(60, 80))
                self.assertEqual(state["counts"]["excursions"], 0)
                self.assertEqual(state["active_thresholds"], [])
                self.assertFalse(state["thresholds_held"])

    def test_distinguish_identical_replay_from_new_observation(self):
        data = [row(), row(), row(30, sample_s=0), row(60, temperature_f=79.4)]
        state = t.assess(data, now=60)
        counts = state["counts"]
        self.assertEqual((counts["scrapes"], counts["duplicates"]), (3, 1))
        self.assertEqual((counts["samples"], counts["repeated_samples"]), (2, 1))
        self.assertEqual(state["aggregates"]["temperature_f"]["mean"], 78.4)
        self.assertEqual(state["alert_preview"], [])

    def test_bounds_and_two_distinct_excursions_in_one_incident(self):
        rows = [row(0, temperature_f=72, humidity_pct=35),
                row(30, sample_s=0, temperature_f=72, humidity_pct=35),
                row(60, temperature_f=71, humidity_pct=65),
                row(90, sample_s=60, temperature_f=71, humidity_pct=65),
                row(120, temperature_f=71, humidity_pct=65),
                row(180, temperature_f=78, humidity_pct=55)]
        limits = dict(temperature_f=(72, 78), humidity_pct=[35, 55])
        high = t.assess(rows[:-1], now=120, **limits)
        self.assertEqual(high["status"], "excursion")
        self.assertEqual(high["issues"], ["temperature_f_low", "humidity_pct_high"])
        self.assertEqual(high["counts"]["excursions"], 2)
        self.assertEqual(len(high["alert_preview"]), 1)
        final = t.assess(rows, now=180, **limits)
        self.assertEqual(final["status"], "healthy")
        self.assertEqual(final["counts"]["recoveries"], 1)
        self.assertEqual(t.assess(rows, now=180)["counts"]["excursions"], 0)

    def test_conflicting_samples_cannot_bias_mean_or_depend_on_order(self):
        data = [row(), row(30, sample_s=0, humidity_pct=41.0), row(60),
                row(90, sample_s=60, usb=False), row(90), row(120, temperature_f=80)]
        baseline = t.assess(data, now=120)
        self.assertEqual(baseline["counts"]["conflicting_scrapes"], 1)
        self.assertEqual(baseline["counts"]["conflicting_samples"], 3)
        self.assertEqual(baseline["counts"]["usable_samples"], 1)
        self.assertEqual(baseline["aggregates"]["temperature_f"]["mean"], 80)
        self.assertEqual(t.assess(data[:-1], now=100)["status"], "conflict")
        for seed in range(30):
            random.Random(seed).shuffle(data)
            self.assertEqual(t.assess(data, now=120), baseline)

    def test_clock_regression_is_stale_even_inside_grace_period(self):
        data = [row(40), row(50, sample_s=5)]
        state = t.assess(data, now=51)
        self.assertEqual(state["issues"], ["sample_regressed"])
        self.assertEqual(state["counts"]["usable_samples"], 1)

    def test_strict_input_and_thresholds(self):
        for fields in [dict(scrape_s=False), dict(scrape_s=-1), dict(scrape_s=2**32),
                       dict(scrape_s=10), dict(sample_s=-1), dict(sample_s=1),
                       dict(collector=1), dict(usb="true"), dict(temperature_f=True),
                       dict(temperature_f=float("nan")), dict(humidity_pct=float("inf")),
                       dict(humidity_pct=-1), dict(humidity_pct=101), dict(humidity_pct=10**300),
                       dict(note="must never be included")]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                t.assess([row(**fields)], now=4)
        for opt in [dict(now=10**12), dict(now=True), dict(now=0, humidity_pct=(20, 20)),
                    dict(now=0, temperature_f=[0]), dict(now=0, humidity_pct=(90, 20)),
                    dict(now=0, humidity_pct=[0, 101]), dict(now=0, temperature_f=[None, 2])]:
            with self.assertRaises(ValueError):
                t.assess([row()], **opt)

    def test_alert_history_and_stream_are_bounded(self):
        state = t.assess((row(i, usb=i%2 == 0) for i in range(100)), now=100)
        self.assertEqual(len(state["alert_preview"]), t.MAX_ALERTS)
        self.assertEqual(state["omitted_transitions"], 99-t.MAX_ALERTS)
        self.assertEqual(state["counts"]["incidents"], 50)
        self.assertEqual(state["counts"]["recoveries"], 49)
        with self.assertRaises(ValueError):
            t.assess([row()]*(t.MAX_ROWS+1), now=0)
        for bad in [b"\xff", b" "*513, b'{"usb":true,"usb":false}', b"null", b"{}"]:
            with self.assertRaises(ValueError):
                t.assess(t.read_records(io.BytesIO(bad)), now=1)

    def test_cli_read_only_builds_no_network_connection_or_output_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"input.jsonl"
            payload = json.dumps(row()).encode()+b"\n"
            path.write_bytes(payload)
            out = io.StringIO()
            with redirect_stdout(out), patch("socket.socket", side_effect=AssertionError):
                t.main(["--input", str(path), "--now", "3", "--humidity-pct", "42", "60"])
            self.assertEqual(json.loads(out.getvalue())["issues"], ["humidity_pct_low"])
            self.assertNotIn(path.name, out.getvalue())
            self.assertEqual(path.read_bytes(), payload)
            self.assertEqual(list(Path(tmp).iterdir()), [path])
            path.write_text(json.dumps(row(note="SYNTHETIC_CANARY")), encoding="utf-8")
            err = io.StringIO()
            with self.assertRaises(SystemExit), redirect_stderr(err):
                t.main(["--input", str(path), "--now", "3"])
            self.assertNotIn("SYNTHETIC_CANARY", err.getvalue())
            self.assertNotIn(path.name, err.getvalue())


if __name__ == "__main__":
    unittest.main()
