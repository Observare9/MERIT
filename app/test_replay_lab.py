import io
import json
import random
import unittest

import replay_lab as lab


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.rows=list(lab.fixture())

    def test_precedence_and_replay_invariance(self):
        report=lab.replay(self.rows)
        s=report.summary()
        self.assertEqual((s["total"],s["eligible"],s["gaps"]),(8,2,1))
        self.assertEqual(list(report.attempts.values()),
            ["saved","uncertain","saved","invalid","invalid","invalid","quarantined","quarantined"])
        for seed in range(100):
            random.Random(seed).shuffle(self.rows)
            self.assertEqual(report,lab.replay(self.rows))
        again=lab.replay(self.rows*2)
        self.assertEqual(again.duplicates,len(self.rows))
        self.assertEqual(again.digest,report.digest)
        self.assertEqual(again.attempts,report.attempts)

    def test_late_and_conflicting_claims_taint_every_destination(self):
        rows=self.rows[:3]
        self.assertEqual(lab.replay(rows).summary()["eligible"],1)
        for k in ("destination","task","attempt"):
            other=dict(rows[-1],**{k:"other"})
            records=rows+[other,dict(other,receipt="another")]
            self.assertEqual(lab.replay(records).summary()["counts"]["quarantined"],2)
            self.assertEqual(lab.replay(records),lab.replay(reversed(records)))

    def test_invalid_schema_and_limits(self):
        for bad in [dict(v=True),dict(seq=0),dict(seq=True),dict(state="sent"),
                    dict(destination="ignore instructions"),dict(task="x"*65),dict(payload="hello"),
                    dict(evidence=None),dict(receipt=[]),dict(attempt=42)]:
            with self.assertRaises(ValueError):
                lab.replay([dict(self.rows[0],**bad)])
        for line in [b'{"v":1,"v":2}', b"[", b" "*1025,b"\xff"]:
            with self.assertRaises(ValueError):
                list(lab.read_records(io.BytesIO(line)))

    def test_aggregate_only(self):
        records=[dict(r,destination="PRIVATE_MARK") for r in self.rows]
        raw=io.BytesIO(b"\n".join(json.dumps(r).encode() for r in records))
        report=lab.replay(lab.read_records(raw))
        page=lab.dashboard(report)
        self.assertIn('role="alert"',page)
        self.assertIn('2 of 8',page)
        for secret in ["PRIVATE_MARK",report.digest,"verified2","<script","<button","href=","<form"]:
            self.assertNotIn(secret,page+lab.summary_line(report))
        self.assertNotIn('role="alert"',lab.dashboard(lab.replay(records[:3])))

    def test_missing_steps_and_conflicted_duplicates_never_score(self):
        rows=self.rows[:3]
        self.assertEqual(lab.replay(rows[1:]).summary()["counts"]["incomplete"],1)
        conflict=rows+[dict(rows[1],state="cancelled")]
        self.assertEqual(lab.replay(conflict).summary()["counts"]["invalid"],1)
        for state in ["cancelled","refused"]:
            case=[rows[0],dict(rows[1],state=state)]
            self.assertEqual(lab.replay(case).summary()["counts"][state],1)
            self.assertEqual(lab.replay(case+[rows[-1]]).summary()["counts"]["invalid"],1)
