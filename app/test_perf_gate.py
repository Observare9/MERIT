"""Local latency and correctness gate, included in release discovery."""
from contextlib import redirect_stdout
from io import StringIO
import unittest
from unittest.mock import patch

import perf_gate


class PerformanceGate(unittest.TestCase):
    def test_team_chat_and_restored_receipts(self):
        report = perf_gate.run()
        self.assertTrue(report["passed"], report)
        for phase, expected in (("turn", 24), ("receipt", 24), ("restore", 1)):
            self.assertEqual(report["measurements"][phase]["samples"], expected)

    def test_p95_boundary_and_nonzero_exit(self):
        times = {phase: [limit * 1_000_000] * (1 if phase == "restore" else 24)
                 for phase, limit in perf_gate.LIMITS_MS.items()}
        times["turn"][0] += 1_000_000
        self.assertTrue(perf_gate.summarize(times)["passed"])
        times["turn"][-1] += 1_000_000
        times["restore"][0] += 1_000_000
        report = perf_gate.summarize(times)
        self.assertCountEqual(report["failures"], ["turn", "restore"])
        with patch.object(perf_gate, "run", return_value=report), redirect_stdout(StringIO()):
            self.assertEqual(perf_gate.main(), 1)

    def test_fast_but_wrong_receipt_fails(self):
        original = perf_gate.request

        def altered(srv, route, data=None):
            result = original(srv, route, data)
            if route == "receipt":
                result["request_id"] = "different-turn"
            return result

        with patch.object(perf_gate, "request", side_effect=altered):
            with self.assertRaisesRegex(RuntimeError, "Restored receipt mismatch"):
                perf_gate.run(1)


if __name__ == "__main__":
    unittest.main()
