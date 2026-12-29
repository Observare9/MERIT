import json
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import benchmark


class RecallBenchmarks(unittest.TestCase):
    def test_project_search_keeps_one_snapshot_during_revocation(self):
        # Interleave two real SQLite connections deterministically. WAL is
        # enabled only on the temporary fixture so the writer can commit mid-read.
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "memory.db"
        benchmark.app.setup(path)
        writer = self.enterContext(closing(benchmark.merit.connect(path, True)))
        self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        with patch.object(benchmark.app.consult, "ask") as ask:
            request, project, expected = benchmark.seed(writer, 32, 6, ask)
        query = dict(request, scope="project", project=project)
        reader = self.enterContext(closing(benchmark.merit.connect(path)))
        recall = benchmark.memory.board
        providers = benchmark.PROVIDERS
        with reader:
            reader.execute("BEGIN")
            with self.assertRaisesRegex(ValueError, "Reconnect"):
                recall(reader, query, {benchmark.OTHER: providers[benchmark.OTHER]})
        revoked = expected[0]["turn"]
        writer.execute("BEGIN IMMEDIATE")
        self.assertEqual(writer.execute("UPDATE sends SET state='uncertain' WHERE seq=?",
                                        (revoked,)).rowcount, 1)
        parts = benchmark.memory._parts
        batches = []
        def read_parts(*args):
            if not batches:
                writer.commit()
            batches.append(args[1])
            return parts(*args)
        with reader, patch.object(benchmark.memory, "_parts", read_parts):
            reader.execute("BEGIN")
            before = recall(reader, query, providers)
        self.assertEqual(len(set(batches)), 32)
        self.assertFalse(before["limited"] or before["unavailable"])
        self.assertEqual(before["matches"], expected[:12])
        self.assertEqual(before["total"], len(expected))
        with reader:
            reader.execute("BEGIN")
            after = recall(reader, query, providers)
        self.assertFalse(after["limited"])
        self.assertTrue(after["unavailable"])
        self.assertEqual(after["matches"], expected[1:13])
        self.assertEqual(after["total"], len(expected)-1)
        self.assertEqual(reader.total_changes, 0)

    def test_small_run_measures_verified_readonly_queries(self):
        result = benchmark.benchmark(room_count=3, pins=5, samples=3)
        chat, project = result["chat"], result["project"]
        self.assertEqual((chat["pins"], chat["matched"], chat["returned"]), (5, 4, 4))
        self.assertEqual((project["pins"], project["matched"], project["returned"]), (15, 12, 12))
        for scope in (chat, project):
            self.assertEqual((scope["samples"], scope["parity_checks"]), (3, 4))
            self.assertLessEqual(0, scope["p50_ms"])
            self.assertLessEqual(scope["p50_ms"], scope["p95_ms"])
            self.assertLessEqual(scope["p95_ms"], scope["total_ms"])
            self.assertGreater(scope["warmup_sql_statements"], 0)
        self.assertNotIn("source_digest", json.dumps(result))

    def test_reordered_hits_in_measured_iteration_block_results(self):
        calls = 0
        real = benchmark.memory.board
        def faulty(db, data, providers):
            nonlocal calls
            result = real(db, data, providers)
            if data["operation"] == "recall":
                calls += 1
                if calls == 2:
                    result["matches"].reverse()
            return result
        with patch.object(benchmark.memory, "board", faulty), self.assertRaisesRegex(RuntimeError, "parity"):
            benchmark.benchmark(2, 2, 2)

    def test_percentiles_and_bounds(self):
        times = benchmark.timings([n*1_000_000 for n in range(20, 0, -1)])
        self.assertEqual((times["p50_ms"], times["p95_ms"], times["total_ms"]), (10, 19, 210))
        for values in [(1, 4, 2), (65, 4, 2), (2, True, 2), (3, 13, 2), (2, 2, 251)]:
            with self.assertRaises(ValueError):
                benchmark.benchmark(*values)
