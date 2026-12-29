"""Human decision and bounded follow-up integration with synthetic providers."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
import sqlite3
import threading
import unittest

import merit
import operations
import test_council


class Decisions(unittest.TestCase):
    req=test_council.Reviews.req
    setUp=test_council.Reviews.setUp
    room=test_council.Reviews.room
    fake=test_council.Reviews.fake
    board=test_council.Reviews.board
    create=test_council.Reviews.create
    stage=test_council.Reviews.stage
    send=test_council.Reviews.send

    def split(self,unanimous=False):
        board=self.create()
        for _ in range(2):
            board=self.stage(board,["one","two","three"])
        return self.stage(board,["APPROVE | test","APPROVE | evidence",
                                 "APPROVE | cost" if unanimous else "REVISE | cost"])

    def change(self,b,op="challenge",status=200,**extra):
        return self.board(op,status,**dict(dict(id=b["id"],evidence=b["evidence"]),**extra))

    def fields(self,b):
        return dict(outcome="revise",reason="Investigate costs",confirm=True,
                    citation=b["stages"][2]["slots"][2]["seq"])

    def test_split_only_and_immutable_decision(self):
        b=self.split(True)
        self.assertFalse(b["split"])
        self.change(b,status=400)
        for invalid in [dict(reason="  "),dict(citation=True),dict(citation=9999),dict(outcome="deploy"),
                        dict(confirm=1),dict(evidence="wrong"),dict(id="unknown")]:
            self.change(b,"record",400,**dict(self.fields(b),**invalid))
        final=self.change(b,"record",**self.fields(b))
        self.assertEqual(final["decision"]["outcome"],"revise")
        self.assertEqual(final,self.board())
        self.assertFalse(final["can_record"])
        self.assertEqual(self.ask.call_count,9)
        with closing(merit.connect(self.path,True)) as db:
            for q in ["UPDATE council_decisions SET outcome='accept'","DELETE FROM council_decisions"]:
                with self.assertRaises(sqlite3.IntegrityError),db:
                    db.execute(q)

    def test_challenge_cannot_rewrite_ballots_or_cross_the_receipt_boundary(self):
        b=self.split()
        self.assertTrue(b["can_challenge"])
        pending=self.change(b)
        self.assertEqual(self.ask.call_count,9)
        self.assertEqual(len(pending["jobs"]),3)
        for job in pending["jobs"]:
            for s in b["stages"][2]["slots"]:
                self.assertIn(s["text"],job["text"])
        self.change(b,"record",400,**self.fields(b))
        self.change(pending,"record",400,**self.fields(b))
        self.send(dict(pending["jobs"][0],original="other"),400)
        end=self.stage(pending,["REVISE | counter","APPROVE | counter","A contrary view"])
        self.assertEqual(end["challenge"],"complete")
        self.assertEqual(b["counts"],end["counts"])
        self.assertEqual(b["stages"],end["stages"][:3])
        self.change(end,status=400)
        fields=self.fields(end)
        fields["citation"]=end["stages"][3]["slots"][1]["seq"]
        final=self.change(end,"record",**fields)
        self.assertEqual(operations.check_copy(self.path)["linked"],12)
        self.send(pending["jobs"][0])
        self.assertEqual(self.ask.call_count,12)
        self.assertEqual(final,self.board())
        with closing(merit.connect(self.path,True)) as db,db:
            db.execute("UPDATE council_seals SET checksum='bad' WHERE seq=?",(fields["citation"],))
        self.board(status=400)
        with self.assertRaises(ValueError):
            operations.check_copy(self.path)

    def test_close_while_in_flight_preserves_late_arrival_for_audit(self):
        b=self.split()
        pending=self.change(b)
        entered=threading.Event()
        release=threading.Event()
        def delay(*args,**kw):
            entered.set()
            if not release.wait(8):
                raise AssertionError("Provider not released")
            return "Fixture","test","late reply",{}
        self.ask.side_effect=delay
        with ThreadPoolExecutor(1) as workers:
            active=workers.submit(self.send,pending["jobs"][0])
            try:
                self.assertTrue(entered.wait(4))
                self.change(b,"close_challenge",400,evidence="wrong")
                stopped=self.change(b,"close_challenge")
                self.assertEqual(stopped,self.change(b,"close_challenge"))
                self.send(pending["jobs"][1],400)
                self.change(stopped,"record",400,**self.fields(b))
                final=self.change(stopped,"record",exclude_missing=True,**self.fields(b))
            finally:
                release.set()
            active.result()
        late=self.board()
        self.assertEqual(late["decision"],final["decision"])
        self.assertEqual(late["evidence"],final["evidence"])
        self.assertEqual(late["stages"][3]["slots"][0]["state"],"late")
        self.assertEqual(late["counts"],b["counts"])
        with closing(merit.connect(self.path)) as db:
            excluded=list(db.execute("SELECT turn FROM review_exclusions WHERE run=?",(self.run,)))
            self.assertEqual([r[0] for r in excluded],[late["stages"][3]["slots"][0]["seq"]])
        with closing(merit.connect(self.path,True)) as db, db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE council_challenges SET stop_seq=NULL WHERE run=?",(self.run,))
        self.assertFalse(late["jobs"])
        self.assertEqual(operations.drill(self.path)["linked"],10)

    def test_racing_owner_and_challenge_use_the_same_snapshot(self):
        b=self.split()
        barrier=threading.Barrier(2)
        def submit(op):
            data=dict(run=self.run,id=b["id"],op=op,evidence=b["evidence"],epoch=self.epoch)
            if op=="record":
                data.update(self.fields(b))
            with closing(http.client.HTTPConnection("127.0.0.1",self.srv.server_port,timeout=8)) as client:
                barrier.wait(timeout=5)
                client.request("POST","/api/council",json.dumps(data),{"X-Merit":self.token,
                    "Origin":self.srv.origin,"Content-Type":"application/json"})
                r=client.getresponse()
                r.read()
                return r.status
        with ThreadPoolExecutor(2) as workers:
            self.assertEqual(sorted(workers.map(submit,["challenge","record"])),[200,400])
        result=self.board()
        self.assertNotEqual("decision" in result,"challenge" in result)
        self.assertEqual(self.ask.call_count,9)

    def test_concurrent_decisions_have_exactly_one_winner(self):
        import council
        b=self.split()
        barrier=threading.Barrier(2)
        def save(outcome):
            with closing(merit.connect(self.path,True)) as db:
                barrier.wait(timeout=4)
                data=dict(self.fields(b),run=self.run,id=b["id"],op="record",outcome=outcome,
                          evidence=b["evidence"],epoch=self.epoch)
                try:
                    council.operate(db,data,self.srv.providers,self.epoch)
                except ValueError:
                    return None
                return outcome
        with ThreadPoolExecutor(2) as workers:
            decisions=list(workers.map(save,["accept","defer"]))
        self.assertEqual(decisions.count(None),1)
        self.assertIn(self.board()["decision"]["outcome"],decisions)
        self.assertEqual(self.ask.call_count,9)
