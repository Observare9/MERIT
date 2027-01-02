"""Exercise Travel packaging with temporary copies of the desktop template."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_travel


class TravelBuild(unittest.TestCase):
    def test_malformed_template_never_creates_an_output(self):
        style = '<link rel="stylesheet" href="/style.css">'
        script = '<script defer src="/app.js"></script>'
        start, end = "<!--fleet-start-->", "<!--fleet-end-->"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            web = root / "web"
            web.mkdir()
            for name in ("style.css", "app.js", "portable.js"):
                shutil.copyfile(build_travel.ROOT / "web" / name, web / name)
            source = (build_travel.ROOT / "web/index.html").read_text(encoding="utf-8")
            cases = {
                "no stylesheet": source.replace(style, ""),
                "duplicate script": source.replace(script, script * 2),
                "missing body close": source.replace("</body>", ""),
                "unmatched end": source.replace(start, "", 1),
                "unclosed block": source.replace(end, "", 1),
                "nested block": source.replace(start, start + start + end, 1),
                "stylesheet removed with fleet": source.replace(style, start + style + end),
                "no fleet delimiters": source.replace(start, "").replace(end, ""),
            }
            with patch.object(build_travel, "ROOT", root):
                for index, (case, html) in enumerate(cases.items()):
                    with self.subTest(case=case):
                        target = root / f"travel-{index}.html"
                        (web / "index.html").write_text(html, encoding="utf-8")
                        with self.assertRaises(ValueError):
                            build_travel.build(target)
                        self.assertFalse(target.exists())

    def test_offline_page_has_one_copy_of_each_asset_and_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "travel.html"
            build_travel.build(target)
            html = target.read_text(encoding="utf-8")
            self.assertEqual(html.count("window.MERIT_SEED="), 1)
            self.assertEqual(html.count("<style>"), 1)
            self.assertNotIn("<!--fleet-", html)
            self.assertNotIn('src="/app.js"', html)
            with self.assertRaises(FileExistsError):
                build_travel.build(target)
            self.assertEqual(target.read_text(encoding="utf-8"), html)
