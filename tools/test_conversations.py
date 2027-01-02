"""Offline integrity, routing and disclosure checks for the saved conversations."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conversations as reader
import live_sensor as sensor


class Conversations(unittest.TestCase):
    def test_reviewed_copy_including_last_replies(self):
        # A regression pin for the reviewed copy, not provider authentication.
        digest = sha256(json.dumps(reader.RUNS, sort_keys=True).encode()).hexdigest()
        self.assertEqual(digest, "6973a89fa7616173e3ff703d6568377611780e4867ae426379be16737adcdc36")
        for run in reader.RUNS:
            reader.check(run)

    def test_reject_changed_timing_speaker_prompt_or_links(self):
        for field, value in (("elapsed_ms", 0), ("elapsed_ms", True), ("model", "other"),
                             ("prompt_sha256", ""), ("reply", "ASK: Who?")):
            with self.subTest(field=field):
                run = deepcopy(reader.RUNS[0])
                run["turns"][2][field] = value
                with self.assertRaises(ValueError):
                    reader.check(run)
        run = deepcopy(reader.RUNS[0])
        run["links"].reverse()
        with self.assertRaises(ValueError):
            reader.check(run)

    def test_reply_links_require_integer_turn_numbers(self):
        for number in (True, 1.0):
            with self.subTest(number=number):
                run = deepcopy(reader.RUNS[0])
                link = next(pair for pair in run["links"] if pair[0] == 1)
                link[0] = number
                with self.assertRaises(ValueError):
                    reader.check(run)

    def test_no_external_resources_or_unexpanded_markers(self):
        html = reader.render()
        self.assertIn("default-src 'none'", html)
        self.assertEqual(html.count("</script>"), 1)
        for text in ("/*RECORDS*/", "/*ICONS*/", "/*DESKTOP*/", "<!--MARK-->", " src=", "C:\\Users\\"):
            self.assertNotIn(text, html)

    def test_incomplete_reader_template_cannot_build(self):
        template = reader.ROOT / "tools" / "conversations.html"
        original = template.read_text("utf8")
        read = Path.read_text
        for marker in ("/*RECORDS*/", "/*ICONS*/", "/*DESKTOP*/", "<!--MARK-->"):
            for damaged in (original.replace(marker, "null"),
                            original.replace(marker, marker + marker),
                            original.replace(marker, "null") + "\n<!--" + marker + "-->"):
                def read_template(path, *args, **kwargs):
                    return damaged if path == template else read(path, *args, **kwargs)
                with self.subTest(marker=marker, count=damaged.count(marker)), \
                        patch.object(Path, "read_text", read_template):
                    with self.assertRaisesRegex(ValueError, "reader template"):
                        reader.render()

    def test_inserted_styles_are_not_treated_as_template_markers(self):
        read = Path.read_text

        def read_style(path, *args, **kwargs):
            content = read(path, *args, **kwargs)
            return content + "\n/*RECORDS*/" if path == reader.WEB / "style.css" else content

        with patch.object(Path, "read_text", read_style):
            self.assertIn("\n/*RECORDS*/\n:root", reader.render())

    def test_reference_must_use_the_sample_in_the_prompt(self):
        for record in reader.RUNS:
            if "sample" in record:
                for sample in (43 if record["sample"] == 61 else 61, True, 61.0):
                    with self.subTest(title=record["title"], sample=sample):
                        with self.assertRaises(ValueError):
                            reader.check(dict(record, sample=sample))

    def test_export_refuses_existing_file_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "discussions.html"
            target.write_bytes(b"previous export")
            result = subprocess.run([sys.executable, "-I", "-B", reader.__file__, str(target)],
                                    text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(target.read_bytes(), b"previous export")
            self.assertNotIn("Traceback", result.stderr)
            self.assertIn("already exists", result.stderr)

    def test_reference_boundary(self):
        for sample, stale in [(49, True), (50, True), (51, False)]:
            def respond(*args, **kwargs):
                return "", "", '{"kind":"PASS","text":"No answer"}', dict(
                    actual_model=sensor.MODEL, manifest="test", truncated=False)
            run = sensor.generate(sample, ("test", sensor.MODEL, "test"), respond, open_roles=True)
            self.assertEqual(run["state"], "unresolved")
            self.assertEqual(run["reference"], dict(deadline=sample+90, stale=stale))
        for invalid in (0, True, 140, 61.5):
            with self.assertRaises(ValueError):
                sensor.plan(invalid)

    def test_local_plans_and_inputs(self):
        for run in reader.RUNS:
            if "sample" not in run:
                continue
            staged = run["title"] == "Time held back"
            kwargs = dict(staged=staged, open_roles=run["title"] == "No directions",
                          introduce=run["title"] == "One hint")
            self.assertEqual(sensor.plan(run["sample"], **kwargs), {"clarification": "", **run["plan"]})
            result = reader.check(run)
            actual = iter(result["turns"])

            def replay(key, spec, prompt, **kwargs):
                t = next(actual)
                self.assertEqual(t["prompt"], prompt)
                return "", "", json.dumps(dict(kind=t["kind"], text=t["text"])), dict(
                    actual_model=sensor.MODEL, manifest=spec[2], truncated=False)

            fresh = sensor.generate(run["sample"], ("test", sensor.MODEL, "test"), replay, **kwargs)
            self.assertEqual(fresh["state"], run["state"])
            self.assertEqual(fresh["links"], run["links"])
            self.assertIsNone(next(actual, None))
            if staged:
                a, b, third = result["turns"][:3]
                self.assertNotIn("second 61", a["prompt"] + b["prompt"])
                self.assertIn("second 61", third["prompt"])

    def test_unconfirmed_model_or_incomplete_reply(self):
        for field, value in (("truncated", True), ("actual_model", "other"), ("manifest", "other")):
            def respond(*args, **kwargs):
                meta = dict(actual_model=sensor.MODEL, manifest="test", truncated=False)
                meta[field] = value
                return "", "", '{"kind":"PASS","text":"Stop"}', meta
            with self.assertRaisesRegex(ValueError, "Unconfirmed"):
                sensor.generate(61, ("test", sensor.MODEL, "test"), respond)


if __name__ == "__main__":
    unittest.main()
