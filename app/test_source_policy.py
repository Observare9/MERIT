"""Source-only checks for staged Git policy and reproducible local assets."""
import tempfile
import unittest
from pathlib import Path
import build_icons
from check_index import validate


class SourcePolicy(unittest.TestCase):
    def test_even_listed_runtime_paths_are_denied(self):
        for path in ["private/info.py","exports/detail.md","data/memo.md","db.sqlite","a.log",
                     "records.jsonl",".env.md","backup.zip","file.pem","../notes.md","web/payload.png"]:
            with self.assertRaises(ValueError):
                validate(path,"100644",b"example",{path})

    def test_staged_payload_and_mode(self):
        for payload in [b"ghp_"+b"a"*30,b"secret = '"+b"x"*20+b"'",b"\x00",b"\xff"]:
            with self.assertRaises(ValueError):
                validate("a.py","100644",payload,{"a.py"})
        for mode,allowed in [("120000",{"a.py"}),("160000",{"a.py"}),("100644",set())]:
            with self.assertRaises(ValueError):
                validate("a.py",mode,b"ok",allowed)
        validate("a.py","100644",b"print(42)",{"a.py"})

    def test_icons_are_local_and_existing_files_survive(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)
            (path/"icon512.png").write_bytes(b"keep")
            build_icons.build(path)
            self.assertEqual((path/"icon512.png").read_bytes(),b"keep")
            self.assertEqual((path/"icon192.png").read_bytes(),build_icons.png(192))
            self.assertEqual((path/"merit.ico").read_bytes()[:6],b"\0\0\1\0\7\0")
