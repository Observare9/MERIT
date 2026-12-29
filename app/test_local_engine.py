"""Unit tests use fixture directories and never start a real model."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch, Mock

import consult
import local_engine
import local_probe


class OfflineTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.manifest=self.root/"manifests"/"registry.ollama.ai"/"library"/"example"/"1b"
        self.manifest.parent.mkdir(parents=True)
        self.blob=self.root/"blobs"/("sha256-"+"c"*64)
        self.blob.parent.mkdir()
        self.blob.write_bytes(b"sample")
        layer={"digest":"sha256:"+"c"*64,"size":6}
        self.manifest.write_text(json.dumps({"config":layer,"layers":[layer]}))
        self.enterContext(patch.object(local_engine,"installation",return_value=(self.root/"ollama",self.root)))

    def test_ignores_missing_and_remote(self):
        self.assertEqual(list(local_engine.installed()),["example:1b"])
        self.manifest.with_name("1b-cloud").write_bytes(self.manifest.read_bytes())
        self.assertEqual(list(local_engine.installed()),["example:1b"])
        self.blob.write_bytes(b"x")
        self.assertEqual(local_engine.installed(),{})

    def test_no_process_on_changed_file(self):
        with patch.object(local_engine.subprocess,"Popen") as popen,self.assertRaises(ValueError):
            with local_engine.run("example:1b","other"):
                self.fail("Unexpected launch")
        popen.assert_not_called()

    def test_tag_and_manifest_checked_independently(self):
        spec=consult.discover(False,False)
        self.assertNotIn("ollama:example:1b",spec)
        with patch.object(consult,"_local_tags",return_value={}):
            spec=consult.discover(False,True,isolated=True)["ollama:example:1b"]
        with patch.object(local_engine,"run",return_value=nullcontext()), \
             patch.object(consult,"_local_tags",return_value={"example:1b":"t"*64}), \
             patch.object(consult,"_local",return_value=("Ollama","chat","result",{"model":"example:1b"})) as call:
            answer=consult.ask("ollama:example:1b",spec,"What is true?")
            self.assertEqual(call.call_args.args[1][2],"t"*64)
            self.assertEqual(answer[3]["manifest"],spec[2])

    def test_idle_release_and_stale_timer(self):
        process=Mock()
        process.poll.return_value=None
        self.addCleanup(local_engine.close)
        with patch.object(local_engine,"_server",return_value=nullcontext((54789,process))) as spawn, \
             patch.object(local_engine.threading,"Timer") as timer:
            with local_engine.run("model","digest"):
                self.assertEqual(local_engine.port.get(),54789)
            previous=local_engine._generation
            self.assertEqual(local_engine.port.get(),11434)
            with local_engine.run("model","digest"):
                self.assertEqual(local_engine.port.get(),54789)
            spawn.assert_called_once()
            self.assertEqual(timer.call_args.args[0],180)
            local_engine.close(previous)
            self.assertIsNotNone(local_engine._session)
            local_engine.close(local_engine._generation)
            self.assertIsNone(local_engine._session)


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.name = "qwen3.5:9b"
        self.spec = ("Offline", self.name, "a"*64, "isolated")
        self.enterContext(patch.object(local_engine, "installed", return_value={self.name: self.spec[2]}))
        self.call = self.enterContext(patch.object(consult, "ask", side_effect=self.reply))

    def reply(self, provider, spec, prompt, *, effort):
        self.assertEqual(provider, "ollama:" + self.name)
        self.assertEqual(spec, self.spec)
        code = prompt.split()[3]
        consult._local_probe.get().update(ollama_ms={"total": 7.8}, boolean_switch=True,
                                         thinking_text_present=effort=="default", default_thinking=True)
        return "Ollama", "one-shot", code, dict(actual_model=self.name, manifest=spec[2],
            truncated=False, digest="b"*64, output=8, thinking="NOT_FOR_REPORT")

    def test_probe_stops_on_conflicting_mode_or_no_positive_baseline(self):
        for override in ({"thinking_text_present": True}, {"default_thinking": False}):
            def conflict(*args, **kwargs):
                result = self.reply(*args, **kwargs)
                consult._local_probe.get().update(override)
                return result
            self.call.reset_mock()
            self.call.side_effect = conflict
            with self.assertRaises(ValueError):
                list(local_probe.measure(self.name, compare=True))
            self.assertEqual(self.call.call_count, 1)
            self.assertIsNone(consult._local_probe.get())

    def test_timings_are_optional_and_numeric(self):
        self.assertEqual(consult._local_timings({}), {})
        self.assertEqual(consult._local_timings(dict(
            load_duration=3_201_000, eval_duration=0, prompt_eval_duration=1_000_000,
            total_duration=4_201_000, thinking_duration=4567)),
            {"load":3.201, "eval":0, "prompt_eval":1.0, "total":4.201})
        for invalid in (-1, 2**63, False, "private", 2.5, None):
            self.assertEqual(consult._local_timings(dict(load_duration=invalid)), {})

    def test_finite_isolated_comparison(self):
        for compare, modes in [(True, ["off","default","off"]), (False, ["default","default"])]:
            self.call.reset_mock()
            rows = list(local_probe.measure(self.name, compare=compare))
            self.assertEqual([c.kwargs["effort"] for c in self.call.call_args_list], modes)
            self.assertEqual([r["requested_effort"] for r in rows], modes)
            self.assertEqual(len({c.args[2] for c in self.call.call_args_list}), len(modes))
            self.assertNotIn("MERIT-", json.dumps(rows))
            self.assertNotIn("NOT_FOR_REPORT", json.dumps(rows))
            self.assertEqual(rows[0]["ollama_ms"], {"total":7.8})
            self.assertEqual(rows[0]["reported_effort"], "unknown")
            self.assertTrue(rows[0]["echo_verified"])
            self.assertFalse(rows[0]["effective_mode_verified"])
            self.assertTrue(rows[0]["synthetic_only"])
            self.assertIsNone(consult._local_probe.get())

    def test_explicit_runtime_support_only(self):
        info = dict(model_info={"a":1}, capabilities=["completion","thinking"])
        provider = "ollama:" + self.name
        with patch.object(consult, "_local_tags", return_value={self.name:self.spec[2]}), \
                patch.object(consult, "ollama") as transport:
            for controls in (None, {"default": True, "values":[0,1]},
                            {"values":[False,True]}, {"values":[True],"default":True}):
                transport.reset_mock()
                transport.return_value = dict(info, thinking=controls)
                token = consult._local_probe.set({"compare": True})
                try:
                    with self.assertRaises(consult.ConnectionNotice):
                        consult._local(provider, self.spec[:3], "fixture", "off")
                finally:
                    consult._local_probe.reset(token)
                transport.assert_called_once()
                self.assertEqual(transport.call_args.args[1], "/api/show")
            report = {"compare":True}
            transport.side_effect = [dict(info, thinking={"values":[True,False], "default":True}),
                                     {"cloud":{"disabled":True}},
                                     dict(model=self.name, done=True, done_reason="stop", eval_duration=8000,
                                          message=dict(content="echo", thinking="PRIVATE_REASONING"))]
            token = consult._local_probe.set(report)
            try:
                result = consult._local(provider, self.spec[:3], "fixture", "off")
            finally:
                consult._local_probe.reset(token)
            self.assertIs(transport.call_args.args[2]["think"], False)
            self.assertEqual(report, dict(compare=True, boolean_switch=True, default_thinking=True,
                                          thinking_text_present=True, ollama_ms={"eval":.008}))
            self.assertNotIn("PRIVATE_REASONING", str((result, report)))
            self.assertNotIn("ollama_ms", result[3])

    def test_alternation_bounded_and_startup_excluded(self):
        for pairs in (False, 0, 6, -1, 1.0):
            with self.assertRaises(ValueError):
                list(local_probe.measure(self.name, compare=True, pairs=pairs))
        self.call.assert_not_called()
        rows = list(local_probe.measure(self.name, compare=True, pairs=2))
        self.assertEqual([r["pair"] for r in rows], [None,1,1,2,2])
        self.assertEqual([r["requested_effort"] for r in rows], ["off","default","off","off","default"])
        for row, ms in zip(rows, [70000,120,20,35,110]):
            row["wall_ms"] = ms
        self.assertEqual(local_probe.summary(rows), dict(pairs=2, follow_up_median_ms={"default":115,"off":27.5},
                                                        median_paired_saving_ms=87.5, off_faster=2))
        with self.assertRaises(ValueError):
            local_probe.summary(rows[:-1])

    def test_stops_without_retry_or_fallback(self):
        with self.assertRaises(ValueError):
            list(local_probe.measure("missing"))
        with patch.object(local_engine, "installed", return_value={"other:1b": "b"*64}):
            with self.assertRaises(ValueError):
                list(local_probe.measure("other:1b", compare=True))
        self.call.assert_not_called()
        for key, bad in (("actual_model","other"), ("manifest","changed"), ("truncated",True)):
            self.call.reset_mock()
            def changed(*args, **kwargs):
                result = self.reply(*args, **kwargs)
                result[3][key] = bad
                return result
            self.call.side_effect = changed
            with self.assertRaises(ValueError):
                list(local_probe.measure(self.name))
            self.call.assert_called_once()
        self.call.reset_mock()
        self.call.side_effect = ValueError("unavailable")
        with self.assertRaises(ValueError):
            list(local_probe.measure(self.name, compare=True))
        self.call.assert_called_once()
        self.assertIsNone(consult._local_probe.get())
