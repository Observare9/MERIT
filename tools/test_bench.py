"""Offline checks for the replay timer. No timing thresholds depend on host speed."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_demo import offline
import bench


class ReplayTiming(unittest.TestCase):
    def test_nearest_rank_and_sample_order(self):
        values = list(range(200, 0, -1))
        self.assertEqual(bench.summarize(values),
                         dict(p50_ns=100, p95_ns=190, p99_ns=198))
        self.assertEqual(values[0], 200)
        self.assertEqual(bench.summarize([4, 1, 2])["p95_ns"], 4)
        self.assertEqual(bench.summarize([0])["p99_ns"], 0)

    def test_invalid_data(self):
        for values in ([], [-1], [3.2], [True]):
            with self.assertRaises(ValueError):
                bench.summarize(values)
        for args in ((0, 0), (1, -1), (True, 2)):
            with self.assertRaises(ValueError):
                bench.measure(*args)

    def test_warmup_excluded(self):
        with patch.object(bench, "perf_counter_ns", side_effect=[1, 91, 100, 103]), \
                patch.object(bench.demo, "replay", wraps=bench.demo.replay) as replay:
            report = bench.measure(2, 3)
        self.assertEqual(replay.call_count, 5)
        self.assertEqual(report["samples_ns"], [90, 3])
        self.assertEqual(report["p95_ns"], 90)

    def test_failed_run_aborts(self):
        with patch.object(bench.demo, "replay", return_value=()):
            with self.assertRaises(RuntimeError):
                bench.measure(1, 0)

    def test_offline_json(self):
        with patch.object(sys, "argv", ["bench.py", "--json"]), redirect_stdout(StringIO()) as out:
            bench.main()
        report = json.loads(out.getvalue())
        self.assertEqual(len(report["samples_ns"]), report["count"])
        self.assertEqual(report["p95_ns"], sorted(report["samples_ns"])[189])


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.addaudithook(offline)
    unittest.main()
