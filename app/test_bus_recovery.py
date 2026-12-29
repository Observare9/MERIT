"""Detached synthetic fixtures only. No broker or agent dependencies."""
from contextlib import closing, redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import bus_recovery as recovery


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class BusRecovery(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)/"sample #1"
        self.root.mkdir()
        self.state = self.root/"state.db"
        self.orch = self.root/"orchestrator.db"
        for index, path in enumerate((self.state, self.orch), 1):
            with closing(sqlite3.connect(path)) as db:
                if index == 1:
                    db.execute("PRAGMA journal_mode=WAL")
                db.executescript("""
                    CREATE TABLE tasks(id INTEGER PRIMARY KEY);
                    CREATE TABLE results(id INTEGER REFERENCES tasks(id), payload BLOB);
                    INSERT INTO tasks VALUES(1), (2);
                """)
                db.execute("INSERT INTO results VALUES(?,?)", (index, b"private-fixture"))
                db.commit()
        self.sha = digest(self.state), digest(self.orch)

    def run_cli(self):
        out = io.StringIO()
        with redirect_stdout(out):
            status = recovery.main([str(self.root), "--state-sha256", self.sha[0],
                                    "--orchestrator-sha256", self.sha[1]])
        for sensitive in (str(self.root), self.root.name, "private-fixture", *self.sha):
            self.assertNotIn(sensitive, out.getvalue())
        return status, json.loads(out.getvalue())

    def test_restores_detached_wal_and_rollback_files_privately(self):
        before = {p: (p.stat().st_mtime_ns, digest(p)) for p in self.root.iterdir()}
        checked = []
        verify = recovery._verify

        def inspect(path, expected):
            self.assertNotEqual(path.parent, self.root)
            checked.append(path)
            return verify(path, expected)

        with patch.object(recovery, "_verify", inspect):
            status, result = self.run_cli()
        self.assertEqual(status, 0)
        self.assertEqual(set(result["snapshots"]), {"state", "orchestrator"})
        for snapshot in result["snapshots"].values():
            self.assertEqual(snapshot, dict(content="passed", integrity="passed", foreign_keys="passed"))
        self.assertEqual(len(checked), 2)
        self.assertTrue(all(not p.parent.exists() for p in checked))
        self.assertEqual(before, {p: (p.stat().st_mtime_ns, digest(p)) for p in self.root.iterdir()})

    def test_swapped_digests_and_identical_copies_fail(self):
        for pair in (self.sha[::-1], (self.sha[0], self.sha[0]), ("", self.sha[1])):
            with self.assertRaises(recovery.Refused):
                recovery.drill(self.root, *pair)

    def test_independent_expected_digest_rejects_valid_but_changed_rows(self):
        with closing(sqlite3.connect(self.orch)) as db:
            db.execute("UPDATE results SET payload='other'")
            db.commit()
        self.assertEqual(self.run_cli(), (1, dict(status="failed", reason="content_mismatch")))

    def test_fk_violation_despite_matching_digest(self):
        with closing(sqlite3.connect(self.orch)) as db:
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("UPDATE results SET id=99")
            db.commit()
        self.sha = self.sha[0], digest(self.orch)
        self.assertEqual(self.run_cli(), (1, dict(status="failed", reason="foreign_key_failed")))

    def test_integrity_violation_despite_matching_digest(self):
        # Corrupt only the declared freelist page count in this throwaway fixture.
        with self.orch.open("r+b") as stream:
            stream.seek(36)
            stream.write((1).to_bytes(4, "big"))
        self.sha = self.sha[0], digest(self.orch)
        self.assertEqual(self.run_cli(), (1, dict(status="failed", reason="integrity_failed")))

    def test_sidecars_missing_or_unreadable_input(self):
        for suffix in ("-wal", "-shm", "-journal"):
            extra = self.root/("state.db"+suffix)
            extra.touch()
            self.assertEqual(self.run_cli(), (1, dict(status="failed", reason="sidecar_present")))
            extra.unlink()
        self.state.unlink()
        self.assertEqual(self.run_cli(), (1, dict(status="failed", reason="snapshot_unreadable")))
        self.assertFalse(self.state.exists())
        self.state.write_bytes(b"x"*4096)
        self.sha = digest(self.state), self.sha[1]
        self.assertEqual(self.run_cli(), (1, dict(status="failed", reason="snapshot_unreadable")))

    def test_hardlink_traversal_and_remote_path_refused(self):
        for path in (self.root/".."/self.root.name, "//invalid/snapshot"):
            with self.assertRaisesRegex(recovery.Refused, "unsafe_path"):
                recovery.drill(path, *self.sha)
        # Use a synthetic link count even in restricted Windows test environments.
        original = Path.lstat

        def linked(path):
            meta = original(path)
            if path == self.state:
                return Mock(st_mode=meta.st_mode, st_file_attributes=0, st_nlink=2)
            return meta

        with patch.object(Path, "lstat", linked):
            self.assertEqual(self.run_cli(), (1, dict(status="failed", reason="invalid_snapshot")))

    def test_changes_during_drill_fail_closed_and_clean_up(self):
        verify = recovery._verify
        copied = []

        def change(path, expected):
            copied.append(path)
            result = verify(path, expected)
            if path.name == "orchestrator.db":
                with self.state.open("ab") as fixture:
                    fixture.write(b"new")
            return result

        with patch.object(recovery, "_verify", change):
            self.assertEqual(self.run_cli(), (1, dict(status="failed", reason="snapshot_changed")))
        self.assertTrue(all(not p.parent.exists() for p in copied))


if __name__ == "__main__":
    unittest.main()
