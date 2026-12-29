import json
import sqlite3
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import knowledge as k
import merit


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.make("West")
        self.other = self.make("East")
        self.rid = merit.create(self.db, "Weather")
        self.source = merit.record(self.db, self.rid, "Analyst", "r1", "Unreviewed delta", "t1")
        self.pin = merit.record(self.db, self.rid, "operator", "k1", "Identified delta",
                                source=self.source)
        self.doc = k.add(self.db, "Sensors", "## Readings\nCafé pressure delta 🌦")

    def make(self, name):
        path = self.root / (name + ".db")
        merit.initialize(path, name)
        db = merit.connect(path, True)
        self.addCleanup(db.close)
        k.setup(db)
        return db

    def test_document_and_readonly_search(self):
        k.setup(self.db)
        ro = merit.connect(self.root / "West.db")
        self.addCleanup(ro.close)
        data = k.read(ro, self.doc["id"])
        self.assertEqual(data["chars"], len(data["body"]))
        self.assertIn("🌦", data["body"])
        self.assertNotIn("body", k.listing(ro)[0])
        self.assertEqual(k.search(ro, "CAFE pressure")[0]["id"], self.doc["id"])
        self.assertEqual(k.search(ro, "Sensors")[0]["kind"], "document")
        self.assertEqual(k.export_bundle(ro), k.export_bundle(self.db))
        with self.assertRaises(ValueError):
            k.read(self.other, self.doc["id"])

    def test_citations_and_visibility(self):
        hits = k.search(self.db, "delta")
        self.assertEqual([h["kind"] for h in hits], ["checkpoint", "document"])
        self.assertEqual(hits[0]["seq"], self.pin)
        self.assertEqual(hits[0]["run"], self.rid)
        self.assertTrue(all(h["citation"] for h in hits))
        self.assertFalse(k.search(self.db, "Unreviewed"))
        self.assertFalse(k.search(self.other, "delta"))
        self.assertFalse(k.search(self.db, 'delta" OR ignored --'))
        with self.assertRaises(ValueError):
            k.search(self.db, '"*')

    def test_doc_duplicates_and_bounds(self):
        data = k.read(self.db, self.doc["id"])
        self.assertTrue(k.add(self.db, data["title"], data["body"])["duplicate"])
        self.assertFalse(k.add(self.db, data["title"], "Revision")["duplicate"])
        for body in ("", "\0", "x" * 250001, "https://name:password@site/", "token: abc",
                     None, "https://example.org/page?access_token=example"):
            with self.subTest(sample=str(body)[:12]), self.assertRaises(ValueError):
                k.add(self.db, "Title", body)
        self.assertEqual(len(k.listing(self.db)), 2)

    def test_export_is_allowlisted_and_contains_all_runs(self):
        self.db.execute("CREATE TABLE workspace(key TEXT,value TEXT)")
        self.db.execute("INSERT INTO workspace VALUES('profiles','secret-cli-config')")
        self.db.commit()
        for i in range(55):
            merit.create(self.db, f"Other {i}")
        result = k.export_bundle(self.db)
        self.assertEqual(len(result["runs"]), 56)
        self.assertNotIn("secret-cli-config", json.dumps(result))
        self.assertEqual(result["events"][1]["kind"], "checkpoint")
        self.assertEqual(result["events"][1]["source"], self.source)

    def test_import_remaps_and_quarantines(self):
        existing = merit.create(self.other, "Existing")
        merit.record(self.other, existing, "reader", "key", "Original")
        bundle = json.loads(json.dumps(k.export_bundle(self.db)))
        result = k.import_bundle(self.other, bundle)
        self.assertEqual((result["runs"], result["events"], result["documents"],
                          result["untrusted_checkpoints"]), (1, 2, 1, 1))
        self.assertEqual(result["run_ids"], [self.rid])
        self.assertFalse(k.search(self.other, "Identified"))
        rows = k.export_bundle(self.other)
        note, imported = rows["events"][1:]
        self.assertEqual(note["thread"], "t1")
        self.assertEqual(note["created"], bundle["events"][0]["created"])
        self.assertEqual(imported["kind"], "note")
        self.assertEqual(imported["client"], "Imported-checkpoint")
        self.assertEqual(imported["source"], note["seq"])
        self.assertNotEqual(note["seq"], self.source)
        self.assertEqual(rows["runs"][1]["origin"], "West")
        self.assertEqual(k.search(self.other, "pressure")[0]["id"], self.doc["id"])
        merit.record(self.other, self.rid, "operator", "review", "Local confirmation",
                     source=imported["seq"])
        self.assertEqual(k.search(self.other, "confirmation")[0]["kind"], "checkpoint")
        self.assertEqual(k.import_bundle(self.other, bundle)["skipped"], 2)
        third = self.make("Third")
        k.import_bundle(third, k.export_bundle(self.other))
        self.assertFalse(k.search(third, "confirmation"))
        self.assertEqual(k.import_bundle(third, bundle)["skipped"], 2)

    def test_same_database_import_is_a_noop(self):
        original = k.export_bundle(self.db)
        self.assertEqual(k.import_bundle(self.db, original)["skipped"], 2)
        self.assertEqual(k.export_bundle(self.db), original)

    def test_bad_input_no_partial_import(self):
        original = k.export_bundle(self.db)
        for field, value in (("version", True), ("version", 999), ("format", "other"),
                             ("runs", False), ("documents", {}), ("profiles", ["cli"])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                k.import_bundle(self.other, {**original, field: value})
        for arr, ix, field, value in [
                ("events", 1, "client", "attacker"), ("events", 1, "source", True),
                ("events", 1, "source", 2), ("events", 1, "source", None),
                ("events", 0, "source", 2), ("events", 0, "kind", "dispatch"),
                ("events", 0, "body", "password=test"), ("events", 0, "run", "unknown"),
                ("runs", 0, "created", "invalid"), ("runs", 0, "id", "../db"),
                ("documents", 0, "body", "tampered"), ("documents", 0, "id", "x")]:
            edited = deepcopy(original)
            edited[arr][ix][field] = value
            with self.subTest(arr=arr, field=field), self.assertRaises(ValueError):
                k.import_bundle(self.other, edited)
        self.assertEqual(k.export_bundle(self.other)["runs"], [])

    def test_cross_run_source_rejected(self):
        other = merit.create(self.db, "Another")
        edited = k.export_bundle(self.db)
        edited["events"][1]["run"] = other
        with self.assertRaises(ValueError):
            k.import_bundle(self.other, edited)

    def test_collision_after_inserting_first_run_rolls_back(self):
        initial = k.export_bundle(self.db)
        k.import_bundle(self.other, initial)
        snapshot = k.export_bundle(self.other)
        merit.create(self.db, "New")
        edited = k.export_bundle(self.db)
        edited["runs"].reverse()
        edited["events"][0]["body"] = "Overwritten"
        with self.assertRaisesRegex(ValueError, "differs"):
            k.import_bundle(self.other, edited)
        self.assertEqual(k.export_bundle(self.other), snapshot)

    def test_database_failure_rolls_back_events_and_index(self):
        self.other.execute("""CREATE TRIGGER deny_document BEFORE INSERT ON documents
                              BEGIN SELECT RAISE(ABORT,'denied'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            k.import_bundle(self.other, k.export_bundle(self.db))
        self.assertFalse(k.export_bundle(self.other)["events"])
        self.assertFalse(merit.query(self.other, "merit_evidence", {"terms":"delta"})["matches"])
        self.assertFalse(self.other.in_transaction)

    def test_nested_transaction(self):
        self.other.execute("BEGIN")
        k.import_bundle(self.other, k.export_bundle(self.db))
        self.assertTrue(self.other.in_transaction)
        self.other.rollback()
        self.assertFalse(k.listing(self.other))


if __name__ == "__main__":
    unittest.main()
