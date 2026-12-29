"""No real model, disk or GPU access during test discovery."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

import consult
import local_study as study


class LocalStudy(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(study.local_engine, "_session", None))
        self.enterContext(patch.object(study.local_engine, "installed", return_value={study.MODEL: "a"*64}))
        self.close = self.enterContext(patch.object(study.local_engine, "close"))
        self.enterContext(patch.object(study.time, "sleep"))
        self.idle = dict(gpu_c=40, gpu_percent=5, ram_free_mib=9000, vram_free_mib=9300)
        self.resources = self.enterContext(patch.object(study, "resources", return_value=self.idle))
        self.ask = self.enterContext(patch.object(consult, "ask", side_effect=self.fake))
        self.rows = []

    def fake(self, provider, spec, prompt, *, effort):
        self.assertEqual(provider, "ollama:" + study.MODEL)
        self.assertEqual(spec, ("Offline", study.MODEL, "a"*64, "isolated"))
        consult._local_probe.get().update(boolean_switch=True, default_thinking=True,
                                          thinking_text_present=effort == "default")
        return "Fixture", "mock", prompt.split()[3], dict(
            actual_model=study.MODEL, manifest=spec[2], truncated=False, digest="b"*64)

    def test_startup_and_followup_per_engine(self):
        summary = study.study(2, self.rows.append)
        self.assertEqual(self.close.call_count, 4)
        self.assertEqual([c.kwargs["effort"] for c in self.ask.call_args_list],
                         ["default"]*2 + ["off"]*4 + ["default"]*2)
        self.assertEqual(summary["exact_echoes"], 8)
        self.assertFalse(summary["effective_mode_verified"])
        self.assertNotIn("MERIT-", json.dumps(self.rows))
        for row, wall in zip(self.rows, [50, 3, 40, 1, 50, 1, 40, 4]):
            row["wall_ms"] = wall
        phases = study.summarize(self.rows)["phases"]
        self.assertEqual(phases["first"]["off_faster"], 1)
        self.assertEqual(phases["follow-up"]["median_paired_saving_ms"], 2.5)
        self.assertEqual(phases["first"]["thinking_text_present"], {"default": 2, "off": 0})
        with self.assertRaises(ValueError):
            study.summarize(self.rows[:-1])
        self.rows[-1]["trial"] = 1
        with self.assertRaises(ValueError):
            study.summarize(self.rows)

    def test_skip_when_busy_or_out_of_time(self):
        for bad in [0, True, 6, 1.5]:
            with self.assertRaises(ValueError):
                study.study(bad, self.rows.append)
        for change in (dict(gpu_c=78), dict(gpu_percent=60), dict(vram_free_mib=7500), dict(ram_free_mib=500)):
            self.resources.return_value = dict(self.idle, **change)
            with self.assertRaises(ValueError):
                study.study(1, self.rows.append)
        self.resources.return_value = self.idle
        with patch.object(study.time, "monotonic", side_effect=[0, 500]), self.assertRaises(ValueError):
            study.study(1, self.rows.append)
        self.ask.assert_not_called()
        self.close.assert_not_called()

    def test_fail_closed_after_one_start(self):
        self.resources.side_effect = [self.idle, dict(self.idle, gpu_c=80)]
        with self.assertRaises(ValueError):
            study.study(1, self.rows.append)
        self.assertEqual(len(self.rows), 1)
        self.ask.assert_called_once()
        self.close.assert_called_once()

    def test_no_cross_manifest_comparison(self):
        def swap(*args, **kwargs):
            result = self.fake(*args, **kwargs)
            if self.close.call_count:
                result[-1]["digest"] = "d"*64
            return result
        self.ask.side_effect = swap
        with self.assertRaisesRegex(ValueError, "identity"):
            study.study(1, self.rows.append)
        self.assertEqual(self.ask.call_count, 3)
        self.assertEqual(self.close.call_count, 2)

    def test_partial_output_excludes_unpaired_echoes_and_fails(self):
        self.resources.side_effect = [self.idle]*9 + [dict(self.idle, gpu_c=80)]
        output = StringIO()
        with (patch("sys.argv", ["local_study.py", "--pairs", "2"]),
              redirect_stdout(output), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc):
            study.main()
        self.assertEqual(exc.exception.code, 1)
        partial = json.loads(output.getvalue().splitlines()[-1])
        self.assertTrue(partial["incomplete"])
        self.assertEqual((partial["pairs"], partial["excluded_echoes"]), (1, 2))

    def test_invalid_single_mode_rejected_before_any_request(self):
        for opts in [dict(same_effort="off"), dict(same_effort="fast", compare=True),
                     dict(same_effort="default", compare=True, pairs=2)]:
            with self.assertRaises(ValueError):
                list(study.local_probe.measure(study.MODEL, **opts))
        self.ask.assert_not_called()
