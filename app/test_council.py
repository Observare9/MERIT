"""Exercise real local HTTP and SQLite. Replace only the provider boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import threading
import unittest
from unittest.mock import patch

import council
import context_pack
import json
import operations
import participant_memory as memory
import rooms
import merit
import test_workspace
import workspace_app as app


class Reviews(unittest.TestCase):
    req = test_workspace.WorkspaceTests.req

    def setUp(self):
        test_workspace.WorkspaceTests.setUp(self)
        self.srv.desktop = True
        self.srv.providers = {
            "chatgpt:a": ("First", "one", "registration"),
            "claude:b": ("Second", "unused", "two"),
            "agy:c": ("Third", "three"),
        }
        self.room()
        self.answer = "Independent response"
        self.ask = patch.object(app.consult, "ask", side_effect=self.fake).start()
        patch.object(app.connections, "claude_signed_in", return_value=True).start()
        self.addCleanup(patch.stopall)

    def room(self):
        self.members = list(self.srv.providers)
        self.run = self.req("/api/room", dict(mode="selected", members=self.members))["run"]
        self.epoch = self.req("/api/state")["epoch"]

    def fake(self, provider, spec, prompt, **kwargs):
        return "Test", "test", self.answer, {}

    def board(self, op="status", status=200, **args):
        return self.req("/api/council", dict(run=self.run, epoch=self.epoch, op=op, **args), status)

    def create(self, status=200):
        return self.board("create", status, members=self.members, question="Adopt the proposed change?")

    def send(self, job, status=200):
        return self.req("/api/consult", dict(job, native_consent=True), status)

    def stage(self, board, answers):
        for job, answer in zip(board["jobs"], answers, strict=True):
            self.answer = answer
            self.send(job)
        return self.board()

    def test_all_to_all_and_same_stage_isolation(self):
        start = self.create()
        self.create(400)
        initial = start["jobs"]
        self.answer = "EARLY peer review"
        self.send(initial[0])
        self.assertEqual(self.board()["jobs"], initial[1:])
        self.assertNotIn("EARLY", initial[2]["text"])
        second = self.stage(self.board(), ["SECOND", "THIRD"])
        for job in second["jobs"]:
            for keyword in ("EARLY", "SECOND", "THIRD"):
                self.assertIn(keyword, job["text"])
        third = self.stage(second, ["critic A", "critic B", "critic C"])
        for job in third["jobs"]:
            for keyword in ("EARLY", "SECOND", "THIRD", "critic A", "critic B", "critic C"):
                self.assertIn(keyword, job["text"])
        result = self.stage(third, ["APPROVE | Evidence", "REVISE | Cost", "ABSTAIN | Missing tests"])
        self.assertEqual(result["counts"], dict(APPROVE=1,REVISE=1,ABSTAIN=1))
        self.assertEqual(result, self.board("stop", id=start["id"]))
        self.send(initial[0])
        self.assertEqual(self.ask.call_count, 9)

    def test_transcript_labels_are_derived_from_reserved_sends(self):
        b = self.create()
        url = "/api/run?id=" + self.run
        for stage in council.STAGES:
            cursor = self.req(url)["snapshot_seq"]
            b = self.stage(b, ["APPROVE | Good"] * 3)
            tail = self.req(url + "&after=" + str(cursor) + "&epoch=" + self.epoch)["events"]
            calls = [e["call"] for e in tail if e.get("call")]
            self.assertEqual([c["review_stage"] for c in calls], [stage]*3)
            self.assertTrue(all("request_id" not in c for c in calls))

    def test_invalid_ballot_blocks_and_preserves_reason(self):
        b = self.create()
        for _ in range(2):
            b = self.stage(b, ["x", "y", "z"])
        self.answer = "APPROVE | ok\nREVISE | also"
        self.send(b["jobs"][0])
        self.send(b["jobs"][1],400)
        seen = self.board()
        self.assertEqual(seen["status"], "blocked")
        self.assertEqual(seen["stages"][-1]["slots"][0]["text"], self.answer)
        self.assertNotIn("counts", seen)
        self.assertEqual(self.ask.call_count, 7)

    def test_desktop_and_consent(self):
        b = self.create()
        self.req("/api/consult", b["jobs"][2],400)
        self.srv.desktop = False
        self.board(status=403)
        self.send(b["jobs"][0],400)
        self.srv.desktop = True
        self.srv.phone_login = True
        self.board(status=403)
        self.ask.assert_not_called()

    def test_prompt_binding_and_epoch(self):
        job = self.create()["jobs"][0]
        for delta in [dict(provider=self.members[1]), dict(request_id=job["request_id"]+"-fake"),
                      dict(text="changed"), dict(preview="wrong"), dict(epoch="expired")]:
            self.send(dict(job,**delta),400)
        self.srv.history_nonce = "restart"
        self.send(job,400)
        self.epoch = app.history_epoch(self.srv)
        self.assertEqual(len(self.board()["jobs"]), 3)
        self.srv.providers[self.members[0]] = ("First","one","changed")
        self.epoch = app.history_epoch(self.srv)
        self.assertEqual(self.board()["status"], "disconnected")
        self.ask.assert_not_called()

    def test_restore_checks_all_packets_and_seals_without_dispatch(self):
        import operations
        second=self.stage(self.create(),["one","two","three"])
        self.send(second["jobs"][0])
        self.assertEqual(operations.check_copy(self.path)["linked"],4)
        with closing(merit.connect(self.path,True)) as db, db:
            db.execute("UPDATE council_seals SET checksum='wrong'")
        with self.assertRaisesRegex(ValueError,"Review evidence"):
            operations.check_copy(self.path)
        self.assertEqual(self.ask.call_count,4)

    def test_legacy_and_rollback(self):
        job = self.create()["jobs"][0]
        with closing(merit.connect(self.path,True)) as db:
            with self.assertRaises(sqlite3.IntegrityError), db:
                db.execute("INSERT INTO sends VALUES (?,?,?,?, 'started', NULL)",
                           (self.run, job["request_id"],job["provider"],"x"))
            with patch.object(app.rooms,"authorize",side_effect=ValueError("denied")):
                self.send(job,400)
            self.assertEqual(db.execute("SELECT count(*) FROM council_claims").fetchone()[0],0)
            self.send(job)
            with self.assertRaises(sqlite3.IntegrityError), db:
                db.execute("UPDATE sends SET state='uncertain'")
            with db:
                db.execute("UPDATE council_seals SET checksum='missing'")
            self.assertEqual(self.board()["status"], "blocked")
            self.assertFalse(self.board()["jobs"])
        self.ask.assert_called_once()



    def test_stop_three_concurrent_and_duplicate(self):
        board = self.create()
        jobs = board["jobs"]
        arrived = [threading.Event() for _ in jobs]
        release = [threading.Event() for _ in jobs]

        def delayed(provider, *args, **kwargs):
            seat = self.members.index(provider)
            arrived[seat].set()
            self.assertTrue(release[seat].wait(6))
            return "Test", "test", f"Response {seat}", {}

        self.ask.side_effect = delayed
        with ThreadPoolExecutor(3) as pool:
            futures = [pool.submit(self.send, j) for j in jobs]
            try:
                for flag in arrived:
                    self.assertTrue(flag.wait(3))
                self.send(jobs[0],400)
                release[2].set()
                futures[2].result()
                self.board("stop", id=board["id"])
                release[1].set()
                futures[1].result()
                self.board("stop", id=board["id"])
                release[0].set()
                futures[0].result()
            finally:
                for flag in release:
                    flag.set()
        final = self.board()
        self.assertEqual(final["status"], "stopped")
        self.assertEqual([s["state"] for s in final["stages"][0]["slots"]], ["late","late","valid"])
        self.assertFalse(final["jobs"])
        self.assertNotIn("counts", final)
        self.assertEqual(self.ask.call_count,3)

    def test_stop_before_dispatch(self):
        board = self.create()
        self.board("stop", id=board["id"])
        self.send(board["jobs"][0],400)
        self.ask.assert_not_called()

    def test_no_api_or_same_family(self):
        del self.srv.providers["agy:c"]
        self.srv.providers["gemini"] = ("Direct","three")
        self.room()
        self.create(400)
        del self.srv.providers["gemini"]
        self.srv.providers["codex:c"] = ("Native","three")
        self.room()
        self.create(400)
        self.ask.assert_not_called()

    def test_ballot_syntax(self):
        for text in ["okay", "APPROVE |  ", "REVISE | !", "ACCEPT | yes", "ABSTAIN | yes\nno",
                     "APPROVE | yes | yes", "APPROVE |  why", "REVISE | yes\u2028no"]:
            with self.assertRaises(ValueError):
                council.ballot(text)



    def test_queued_double_submit_then_stop(self):
        board = self.create()
        job = board["jobs"][0]
        cap = self.srv.capacity
        with ThreadPoolExecutor(1) as pool:
            with cap.slot("busy1"), cap.slot("busy2"), cap.slot("busy3"):
                attempt = pool.submit(self.send, job, 400)
                with cap.changed:
                    self.assertTrue(cap.changed.wait_for(lambda: bool(cap.reviews), 2))
                self.send(job, 400)
                self.board("stop", id=board["id"])
            attempt.result()
        self.assertFalse(cap.reviews)
        self.assertFalse(sum(cap.in_use.values()))
        self.assertFalse(cap.waiting)
        self.ask.assert_not_called()

    def test_uncertain_no_retry(self):
        b = self.create()
        self.ask.side_effect = TimeoutError()
        self.send(b["jobs"][0],400)
        self.send(b["jobs"][0],400)
        self.assertEqual(self.board()["status"],"blocked")
        self.send(b["jobs"][2],400)
        self.ask.assert_called_once()



    def test_ballots_reopen_then_stop(self):
        # Keep a read snapshot open through a concurrent stop and two commits.
        # WAL is confined to this disposable fixture.
        with closing(merit.connect(self.path,True)) as fixture:
            self.assertEqual(fixture.execute("PRAGMA journal_mode=WAL").fetchone()[0],"wal")
        b = self.create()
        for _ in range(2):
            b = self.stage(b, ["a","b","c"])
        self.answer = "APPROVE | Fits scope"
        self.send(b["jobs"][0])
        ready = threading.Barrier(3,timeout=3)
        finish = threading.Event()

        def vote(*args, **kwargs):
            ready.wait()
            self.assertTrue(finish.wait(4))
            return "Test","test","APPROVE | Yes",{}

        self.ask.side_effect = vote
        with ThreadPoolExecutor(2) as pool:
            tasks = [pool.submit(self.send,job) for job in b["jobs"][1:]]
            try:
                ready.wait()
                self.assertEqual(self.board()["status"], "waiting")
                self.srv.history_nonce = "other-server"
                self.epoch = app.history_epoch(self.srv)
                fresh = self.board()
                self.assertEqual(fresh["status"],"blocked")
                self.assertFalse(fresh["jobs"])
                reader=self.enterContext(closing(merit.connect(self.path)))
                reader.execute("BEGIN")
                member=self.members[1]
                tag=rooms.scope(member,self.srv.providers[member])
                options=dict(run=self.run,provider=member)
                handoff=rooms.handoff(reader,options,self.srv.providers)
                self.board("stop",id=b["id"])
            finally:
                finish.set()
            for task in tasks:
                task.result()
        after = self.board()
        self.assertNotIn("counts", after)
        self.assertEqual([s["state"] for s in after["stages"][2]["slots"]],["valid","late","late"])
        self.assertEqual(self.ask.call_count,9)
        self.assertEqual(self.board(),after)
        self.assertEqual(rooms.handoff(reader,options,self.srv.providers),handoff)
        reader.rollback()
        late=after["stages"][2]["slots"][1]["seq"]
        with closing(merit.connect(self.path,True)) as db, db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE councils SET stop_seq=NULL WHERE run=?",(self.run,))
            # A pin made by an older client must not bypass current eligibility.
            ref=dict(turn=late,side="reply",start=0,end=7,digest=memory.digest("APPROVE | Yes"))
            db.execute("INSERT INTO participant_memory VALUES (?,?,?,?)",
                       (self.run,tag,"legacy",json.dumps([ref])))
        restored=self.path.parent/"late-copy.db"
        operations.copy_db(self.path,restored)
        for path in (self.path,restored):
            with closing(merit.connect(path)) as db:
                db.execute("BEGIN")
                self.assertEqual(rooms.handoff(db,options,self.srv.providers),handoff)
                self.assertNotIn("APPROVE | Yes",rooms.context(db,self.run,tag))
                self.assertNotIn("APPROVE | Yes",str([r["body"] for r in context_pack.own_history(db,self.run,tag)]))
                self.assertIn("APPROVE | Fits scope",rooms.context(db,self.run,tag))
                pins=memory.board(db,options,self.srv.providers)
                self.assertTrue(pins["blocked"])
                self.assertFalse(pins["text"])
                recall=memory.board(db,dict(options,operation="recall",revision="legacy",
                    scope="chat",query="approve"),self.srv.providers)
                self.assertTrue(recall["unavailable"])
                self.assertFalse(recall["matches"])
                for side in ("prompt","reply"):
                    with self.assertRaises(ValueError):
                        memory.source(db,self.run,tag,late,side)
                for part, in db.execute("SELECT seq FROM room_parts WHERE turn=?",(late,)):
                    with self.assertRaises(ValueError):
                        context_pack.prepare(db,dict(run=self.run,question="Test",attachments=[part]))
                self.assertEqual(db.total_changes,0)
        events=self.req("/api/run?id="+self.run)["events"]
        self.assertEqual({e["reply_to"] for e in events if e.get("audit_only")},
                         {s["seq"] for s in after["stages"][2]["slots"][1:]})
        self.assertEqual(self.ask.call_count,9)
