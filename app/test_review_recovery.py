"""Synthetic exits at the twelve possible review slots. Run directly for 130 cases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import council
import merit
import rooms
import workspace_app as app

FIXTURE = {"chatgpt:a": ("One","a","test"), "claude:b": ("Two","unused","b"), "agy:c": ("Three","c")}
POINTS = ("before_claim_commit", "after_claim_commit", "during_call", "before_answer_commit", "after_answer_commit")


def child(path, slot, point):
    app.setup(path)
    db = merit.connect(path, True)
    run = rooms.create(db, dict(mode="selected", members=list(FIXTURE)), FIXTURE)["run"]
    board = council.operate(db, dict(op="create", question="Change?", run=run, epoch="first",
                                     members=list(FIXTURE)), FIXTURE, "first")
    for index in range(slot+1):
        if index==9:
            board=council.operate(db,dict(run=run,id=board["id"],epoch="first",
                                  evidence=board["evidence"],op="challenge"),FIXTURE,"first")
        job = dict(board["jobs"][0], native_consent=True)

        def fake(*args, **kwargs):
            if index == slot and point == "after_claim_commit":
                os._exit(73)
            with path.with_suffix(".calls").open("a") as out:
                print(job["request_id"], file=out)
            if index == slot and point == "during_call":
                os._exit(73)
            return "Test","mock",("REVISE | Cost" if index==8 else "APPROVE | Valid reason"),{}

        def trace(sql):
            if sql.strip().upper()=="COMMIT":
                commits.append(True)
                if (len(commits)==1 and point=="before_claim_commit" or
                        len(commits)==2 and point=="before_answer_commit"):
                    os._exit(73)
        commits=[]
        if index == slot:
            db.set_trace_callback(trace)
        with patch.object(app.consult,"ask",side_effect=fake):
            app.send(db, job, FIXTURE, review_epoch=lambda:"first")
        if index == slot and point == "after_answer_commit":
            os._exit(73)
        board = council.operate(db, dict(run=run,epoch="first"), FIXTURE, "first")
    raise AssertionError("Exit point missed")


class Crash(unittest.TestCase):
    def verify(self, pair):
        slot, point = pair
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"test.db"
            child_code = "from test_review_recovery import child,Path,sys;child(Path(sys.argv[1]),int(sys.argv[2]),sys.argv[3])"
            p = subprocess.run([sys.executable,"-E","-s","-B","-c",child_code,str(path),str(slot),point],
                               cwd=Path(__file__).resolve().parent,capture_output=True,timeout=30)
            self.assertEqual(p.returncode,73,p.stderr[:500])
            log = path.with_suffix(".calls")
            calls = log.read_text().splitlines() if log.exists() else []
            self.assertEqual(len(calls),len(set(calls)))
            self.assertEqual(len(calls),slot+int(point in POINTS[2:]))
            app.setup(path)
            with closing(merit.connect(path, True)) as db, patch.object(app.consult,"ask") as ask:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                run = db.execute("SELECT run FROM councils").fetchone()[0]
                data = dict(run=run,epoch="second")
                board = council.operate(db,data,FIXTURE,"second")
                attempts = slot + int(point != POINTS[0])
                saved = slot + int(point == POINTS[-1])
                keys = [r[0] for r in db.execute("SELECT request_id FROM sends ORDER BY rowid")]
                self.assertEqual(calls, keys[:len(calls)])
                self.assertEqual(len(keys), attempts)
                for table,n in (("council_claims",0),("council_reservations",attempts),
                                ("council_seals",saved),("model_receipts",saved)):
                    self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], n)
                states = [s["state"] for stage in board["stages"] for s in stage["slots"]]
                self.assertEqual(states.count("valid"),saved)
                self.assertEqual(states.count("uncertain"),attempts-saved)
                self.assertEqual("counts" in board,saved>=9)
                if attempts>saved:
                    self.assertFalse(board["jobs"])
                    self.assertEqual(board.get("challenge",board["status"]),"blocked")
                if slot>=9:
                    self.assertEqual(board["counts"],dict(APPROVE=2,REVISE=1,ABSTAIN=0))
                    if saved<12:
                        ended=council.operate(db,dict(data,op="close_challenge",id=board["id"],
                                                evidence=board["original"]),FIXTURE,"second")
                        self.assertEqual(ended["challenge"],"closed")
                        self.assertFalse(ended["jobs"])
                    else:
                        self.assertTrue(board["can_record"])
                if saved<9:
                    stopped = council.operate(db,dict(data,op="stop",id=board["id"]),FIXTURE,"second")
                    self.assertEqual(stopped["status"],"stopped")
                    self.assertFalse(stopped["jobs"])
                ask.assert_not_called()

    def test_review_process_exit(self):
        for i, point in enumerate(POINTS):
            with self.subTest(point=point):
                self.verify(([1,1,1,7,8][i],point))

    def test_challenge_process_exit(self):
        for i,point in enumerate(POINTS):
            with self.subTest(point=point):
                self.verify((9+i%3,point))


if __name__ == "__main__":
    cases = [(slot,p) for slot in range(12) for p in POINTS]*2
    rng=random.Random(130)
    cases.extend((rng.randrange(12),rng.choice(POINTS)) for _ in range(10))
    rng.shuffle(cases)
    with ThreadPoolExecutor(4) as workers:
        for n,_ in enumerate(workers.map(Crash().verify, cases),1):
            if n%10==0:
                print(n,"isolated review process exits verified",flush=True)
