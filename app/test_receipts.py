"""Isolated reliability checks. Fake providers only, no sockets or CLI processes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import os
import sqlite3
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import consult
import merit
import rooms
import workspace_app as app


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "test.db"
        app.setup(self.path)
        self.db = merit.connect(self.path, True)
        self.addCleanup(self.db.close)
        self.providers = {"claude": ("Claude", "fixture", "opus"),
                          "gemini": ("Gemini", "flash")}
        self.room = self.new_room()
        self.payload = dict(run=self.room, provider="claude", request_id="round1", text="first", return_reply=True)
        self.payload["budget_revision"]=app.budget.configure(self.db,"test",dict(
            revision="",enable=True,ceiling="20",per_call="1",acknowledge=True))["revision"]
        self.lookup = lambda **kw: app.receipt_status(self.db, dict(self.payload, **kw), self.providers)

    def test_live_progress_scoped_to_call_and_removed_at_exit(self):
        p=app.CallProgress()
        key=(self.room, "round1", "claude", app.scope("claude", self.providers["claude"]))
        def check(*args, **kwargs):
            with closing(merit.connect(self.path)) as other:
                def status(**changes):
                    return app.receipt_status(other,dict(self.payload,include_progress=True,**changes),
                                              self.providers,p)
                self.assertEqual(status()["progress"]["stage"],"dispatched")
                self.assertEqual(status(request_id="different"),{"state":"unknown"})
                self.assertEqual(status(provider="gemini"),{"state":"unknown"})
                self.assertEqual(app.receipt_status(other,self.payload,self.providers),{"state":"started"})
                self.assertEqual(set(p.read(key)),{"stage","characters","age"})
            return ("Bot","demo","ok",{})
        with patch.object(consult,"ask",side_effect=check):
            result=app.send(self.db,self.payload,self.providers,progress=p,budget_session="test")
        self.assertTrue(result["seq"])
        self.assertFalse(p.active)
        with self.assertRaises(RuntimeError):
            with p.capture(key):
                self.assertTrue(p.read(key))
                raise RuntimeError("interrupted")
        self.assertFalse(p.active)

    def new_room(self, members=None):
        return rooms.create(self.db, {"mode": "selected", "members": members or list(self.providers)}, self.providers)["run"]

    def deliver(self, payload):
        with closing(merit.connect(self.path, True)) as db:
            return app.send(db, payload, self.providers,budget_session="test")

    def test_metered_reservation_is_shared_and_atomic(self):
        self.providers["openai:fixture"]=("OpenAI","fixture")
        tasks=[dict(self.payload, run=self.new_room(), provider=p,
                    request_id="api"+str(i), text="x"*8000)
               for i,p in enumerate(("gemini","openai:fixture"))]
        barrier=threading.Barrier(2)
        def attempt(task):
            barrier.wait(timeout=5)
            try:
                return self.deliver(task)
            except app.MeteredLimit:
                return None
        with patch.dict(os.environ, MERIT_API_CALLS_PER_MINUTE="1", MERIT_API_CALLS_PER_DAY="2"), \
                patch.object(consult,"ask",return_value=("Bot","demo","ok",{})) as ask, \
                ThreadPoolExecutor(2) as pool:
            outcomes=list(pool.map(attempt,tasks))
            self.assertEqual(outcomes.count(None),1)
            loser=outcomes.index(None)
            self.assertEqual(self.deliver(tasks[1-loser]),outcomes[1-loser])
            self.assertEqual(ask.call_count,1)
            self.assertEqual(self.db.execute("SELECT count(*) FROM sends").fetchone()[0],1)
            self.deliver(self.payload)  # Subscription calls have their own limits.
            os.environ["MERIT_API_CALLS_PER_MINUTE"]="3"
            self.deliver(tasks[loser])  # One reservation per call, even for split prompts.
            with self.assertRaisesRegex(app.MeteredLimit,"24 hours"):
                self.deliver(dict(tasks[0],request_id="new"))
            self.assertEqual(ask.call_count,3)

    def test_metered_uncertain_calls_count_and_invalid_limits_stop_dispatch(self):
        task=dict(self.payload,provider="gemini")
        with patch.dict(os.environ,MERIT_API_CALLS_PER_MINUTE="2",MERIT_API_CALLS_PER_DAY="1"), \
                patch.object(consult,"ask",side_effect=TimeoutError) as ask:
            with self.assertRaises(app.UnconfirmedSend):
                self.deliver(task)
            for value,reason in (("2","24 hours"),("0","disabled"),("-1","nonnegative"),("","nonnegative")):
                os.environ["MERIT_API_CALLS_PER_MINUTE"]=value
                with self.assertRaisesRegex(app.MeteredLimit,reason):
                    self.deliver(dict(task,request_id="another"))
            ask.assert_called_once()

    def test_restore_preserves_receipts_and_does_not_repeat_uncertain_calls(self):
        # Independent temporary files. No production database or provider needed.
        copy=self.path.with_name("backup.db")
        restored=self.path.with_name("restored.db")
        pending=dict(self.payload,request_id="pending")
        with patch.object(consult,"ask",side_effect=[("Bot","demo","a"*7900,{}),TimeoutError]) as ask:
            saved=self.deliver(self.payload)
            with self.assertRaises(app.UnconfirmedSend):
                self.deliver(pending)
            with closing(merit.connect(self.path)) as reader:
                expected=app.run_snapshot(reader,self.room,self.providers)
            with closing(sqlite3.connect(copy)) as backup:
                self.db.backup(backup)
            with closing(merit.connect(copy)) as source, closing(sqlite3.connect(restored)) as target:
                source.backup(target)
            app.setup(restored)
            with closing(merit.connect(restored)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(app.run_snapshot(db,self.room,self.providers),expected)
            with closing(merit.connect(restored,True)) as db:
                self.assertEqual(app.send(db,self.payload,self.providers),saved)
                self.assertEqual(app.receipt_status(db,pending,self.providers),{"state":"uncertain"})
                with self.assertRaisesRegex(ValueError,"already attempted"):
                    app.send(db,pending,self.providers)
            self.assertEqual(ask.call_count,2)

    def test_atomic_reverse_order_and_idempotent_receipt(self):
        entered, resume = threading.Event(), threading.Event()
        long = "A" * 3900 + " tail"

        def answer(provider, *_args, **_kwargs):
            if provider == "claude":
                entered.set()
                if not resume.wait(5):
                    raise AssertionError("test timed out")
                return "First", "fixture", long, {}
            return "Second", "fixture", "second", {}

        with patch.object(consult, "ask", side_effect=answer) as ask, ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.deliver, self.payload)
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(self.lookup(), {"state": "started"})
                with self.assertRaisesRegex(ValueError, "already attempted"):
                    self.deliver(self.payload)
                second = self.deliver(dict(self.payload, provider="gemini", request_id="round2"))
                self.assertEqual(second["answer"], "second")
                self.assertEqual(self.db.execute("select count(*) from model_receipts").fetchone()[0], 1)
            finally:
                resume.set()
            saved = first.result(timeout=5)
            self.assertGreater(saved["seq"], second["seq"])
            self.assertEqual(saved["run"], self.room)
            self.assertEqual(saved["request_id"], "round1")
            self.assertEqual(saved["answer"], long)
            self.assertEqual(self.lookup(), dict(saved, state="saved"))
            self.assertEqual(self.lookup(return_reply=False), {"seq":saved["seq"], "state":"saved"})
            self.assertEqual(self.lookup(return_reply=False, include_identity=True),
                             {"seq":saved["seq"], "state":"saved", "run":self.room,
                              "provider":"claude", "request_id":"round1"})
            self.assertEqual(self.deliver(self.payload), saved)
            self.assertEqual(self.lookup(provider="gemini"), {"state":"unknown"})
            self.assertEqual(self.lookup(run=self.new_room()), {"state":"unknown"})
            with self.assertRaises(ValueError):
                self.lookup(run=self.new_room(["gemini"]))
            self.assertEqual(ask.call_count, 2)

    def test_capture_failure_rolls_back_every_output(self):
        with patch.object(consult, "ask", return_value=("First", "fixture", "A"*7601, {})), \
                patch.object(rooms, "record_turn", side_effect=RuntimeError("fixture")):
            with self.assertRaises(app.UnconfirmedSend):
                self.deliver(self.payload)
        self.assertEqual(self.lookup(), {"state": "uncertain"})
        for table in ("event_scope", "model_receipts", "room_turns", "room_parts"):
            self.assertEqual(self.db.execute("select count(*) from "+table).fetchone()[0], 0)
        self.assertEqual(self.db.execute("select count(*) from events where client='First'").fetchone()[0], 0)
        self.assertEqual(self.db.execute("pragma quick_check").fetchone()[0], "ok")

    def test_truncated_and_empty_replies_not_relayed(self):
        for index, pair in enumerate([("partial", {"truncated":True}), ("", {})]):
            payload = dict(self.payload, request_id="missing"+str(index))
            with patch.object(consult, "ask", return_value=("First", "fixture", *pair)):
                with self.assertRaises(app.UnconfirmedSend):
                    self.deliver(payload)
            self.assertEqual(self.lookup(request_id=payload["request_id"]), {"state":"uncertain"})

    def test_incremental_snapshot_of_pending_multipart_prompt(self):
        ready, resolve = threading.Event(), threading.Event()

        def answer(*args, **kw):
            ready.set()
            if not resolve.wait(4):
                raise AssertionError("fixture timeout")
            return "First","fixture","Y"*5000,{}

        def load(cursor=0):
            with closing(merit.connect(self.path,False)) as db:
                return app.run_snapshot(db,self.room,self.providers,cursor)

        with patch.object(consult,"ask",side_effect=answer), ThreadPoolExecutor(1) as pool:
            pending=pool.submit(self.deliver,dict(self.payload,text="Q"*7800))
            try:
                self.assertTrue(ready.wait(3))
                before=load()
                self.assertEqual(before["events"][0]["call"]["state"],"started")
                self.assertEqual(len(before["events"]),3)
            finally:
                resolve.set()
            pending.result(timeout=5)
        patch_data=load(before["snapshot_seq"])
        updated={e["seq"]:e for e in before["events"]}
        for item in patch_data["links"]:
            updated[item["seq"]].update(item)
        self.assertEqual(len(patch_data["links"]),3)
        self.assertEqual(list(updated.values())+patch_data["events"],load()["events"])
        self.assertFalse(load(patch_data["snapshot_seq"])["events"])
        self.assertEqual(load()["events"][0]["call"]["state"],"saved")

    def test_delta_matches_full_history_at_every_round_boundary(self):
        first, other = "grp-" + "a"*32, "grp-" + "b"*32
        keys=[first+"-Reply-4-2", first+"-Opening-1-2", other+"-Reply-1-1",
              first+"-Opening-2-2", first+"-Summary-1-1"]
        with patch.object(consult,"ask",return_value=("First","fixture","Y"*5200,{})):
            for key in keys:
                self.deliver(dict(self.payload,request_id=key,text="q"*4400))
        def load(after):
            with closing(merit.connect(self.path,False)) as db:
                return app.run_snapshot(db,self.room,self.providers,after)
        full=load(0)["events"]
        leaders={event["reply_to"] for event in full if event.get("round",{}).get("first")}
        self.assertEqual(len(leaders),2)
        for index,event in enumerate(full):
            delta=load(event["seq"])
            self.assertEqual(delta["events"],full[index+1:])
            self.assertTrue(all(link["seq"]<=event["seq"] for link in delta["links"]))

    def test_discussion_stays_grouped_across_an_interleaved_followup(self):
        batch = "a"*32
        keys = ["grp-"+batch+"-Lead-1-2", "grp-"+"b"*32+"-Follow-1-1",
                "grp-"+batch+"-Peer-2-2", "ordinary"]
        with patch.object(consult, "ask", return_value=("First", "fixture", "AGREE", {})):
            for key in keys:
                self.deliver(dict(self.payload, request_id=key, text=keys[0]))
        def load(cursor):
            with closing(merit.connect(self.path, False)) as db:
                return app.run_snapshot(db, self.room, self.providers, cursor)
        full = load(0)["events"]
        links = [e for e in full if e.get("call")]
        self.assertEqual([e["call"].get("exchange", {}).get("stage") for e in links],
                         ["Lead", "Follow", "Peer", None])
        for e in links[:3]:
            delta = load(e["seq"])
            link = next(r for r in delta["links"] if r["seq"] == e["seq"])
            self.assertEqual(link["call"], e["call"])
        self.assertEqual(links[0]["call"]["exchange"]["group"], links[2]["call"]["exchange"]["group"])

    def test_capacity_is_bounded_and_releases_after_failure(self):
        gate = app.CallCapacity()
        with gate.slot("claude:one"), gate.slot("claude:two"):
            with self.assertRaises(ValueError), gate.slot("claude:three", 0):
                self.fail()
            with gate.slot("agy:one"):
                with self.assertRaises(ValueError), gate.slot("chatgpt:main", 0):
                    self.fail()
        with self.assertRaises(RuntimeError), gate.slot("agy:one"):
            raise RuntimeError()
        with gate.slot("agy:other", 0):
            with self.assertRaises(ValueError), gate.slot("agy:first", 0):
                self.fail()
        self.assertFalse(gate.waiting)
        self.assertEqual(sum(gate.in_use.values()), 0)
