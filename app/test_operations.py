"""All recovery checks use disposable journals with mocked providers."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import merit
import operations as ops
import workspace_app as app


class OperationsTests(unittest.TestCase):
    def setUp(self):
        d=self.enterContext(tempfile.TemporaryDirectory())
        self.path=Path(d)/"fixture.db"
        app.setup(self.path)
        self.db=self.enterContext(closing(merit.connect(self.path,True)))
        self.run=merit.create(self.db,"PRIVATE_ROOM_CANARY")
        self.data=dict(run=self.run,request_id="private-id",provider="claude",text="PRIVATE_QUESTION_CANARY")
        self.providers={"claude":("test","unused")}
        self.recovery=ops.Recovery(self.path)

    def test_atomic_restore_including_interrupted_send(self):
        def capture(*args,**kwargs):
            target,summary=ops.snapshot(self.path)
            self.assertEqual(summary["pending"],1)
            with closing(merit.connect(target)) as check:
                self.assertEqual(app.receipt_status(check,self.data,self.providers),{"state":"started"})
            self.assertEqual(ops.drill(target),summary)
            return "Bot","fake","ok",{}
        with patch.object(app.consult,"ask",side_effect=capture) as ask:
            app.send(self.db,self.data,self.providers)
            self.recovery._work("backup")
            self.assertEqual(self.recovery.report()["linked"],1)
            self.recovery._work("drill")
            self.assertEqual(self.recovery.report()["job"],"verified")
            ask.assert_called_once()

    def test_room_links_before_call_tracking_do_not_require_migration(self):
        with patch.object(app.consult,"ask",return_value=("Bot","fake","ok",{})):
            app.send(self.db,self.data,self.providers)
            app.send(self.db,dict(self.data,request_id="another"),self.providers)
        with self.db:
            self.db.execute("DROP TABLE call_links")
            self.db.execute("DELETE FROM room_parts WHERE turn=(SELECT min(last_seq) FROM room_turns)")
            self.db.execute("DELETE FROM room_turns WHERE last_seq=(SELECT min(last_seq) FROM room_turns)")
        target,summary=ops.snapshot(self.path)
        self.assertEqual((summary["linked"],summary["legacy"]),(1,1))
        self.assertEqual(ops.drill(target),summary)
        with closing(merit.connect(target)) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='call_links'").fetchone())

    def test_inconsistent_multipart_reply_blocks_backup(self):
        with patch.object(app.consult,"ask",return_value=("Bot","fake","x"*4500,{})):
            app.send(self.db,self.data,self.providers)
        with self.db:
            self.db.execute("UPDATE event_scope SET provider='wrong' WHERE seq<reply_to")
        with self.assertRaisesRegex(ValueError,"receipt"):
            ops.snapshot(self.path)
        self.assertFalse(self.recovery.files())

    def test_failure_does_not_publish_or_destroy_previous(self):
        first,_=ops.snapshot(self.path)
        original=first.read_bytes()
        def corrupt(_,target):
            target.write_bytes(b"not a database")
        for failure in (patch.object(ops,"copy_db",side_effect=corrupt),
                        patch.object(ops,"drill",side_effect=OSError),
                        patch.object(ops,"publish",side_effect=OSError)):
            with failure:
                self.recovery._work("backup")
                status=self.recovery.report()
                self.assertEqual(status["job"],"failed")
                self.assertEqual(status["copies"],1)
                self.assertEqual(status["latest"],first.name)
                self.assertEqual(first.read_bytes(),original)

    def test_legacy_read_only(self):
        old=self.path.with_name("old.db")
        merit.initialize(old,"Old")
        before=hashlib.sha256(old.read_bytes()).digest()
        target,summary=ops.snapshot(old)
        self.assertIsNone(summary["legacy"])
        self.assertEqual(ops.drill(target),summary)
        self.assertEqual(hashlib.sha256(old.read_bytes()).digest(),before)

    def test_missing_linked_receipt_stops_publication(self):
        with patch.object(app.consult,"ask",return_value=("Bot","fake","reply",{})):
            app.send(self.db,self.data,self.providers)
        with self.db:
            self.db.execute("UPDATE event_scope SET provider='other' WHERE reply_to IS NOT NULL")
        with self.assertRaisesRegex(ValueError,"receipt"):
            ops.snapshot(self.path)
        self.assertFalse(self.recovery.files())

    def test_invalid_backup_dates_cannot_hide_the_latest_copy_or_pause_daily_checks(self):
        rec = self.recovery
        rec.schedule(True)
        good, _ = ops.snapshot(self.path)
        names = ("99991301T120000000000", "99990229T120000000000",
                 "99990101T256000000000", "99990101T12000000000x",
                 "99990101T120060000000", "xxxxxxxxTxxxxxxxxxxxx")
        for stamp in names:
            (good.parent / f"merit-{stamp}Z.db").touch()

        rec._work("drill")
        report = rec.report()
        self.assertEqual(report["job"], "verified")
        self.assertEqual(report["checked"], good.name)
        self.assertEqual(report["latest"], good.name)
        self.assertEqual(report["copies"], 1)
        self.assertFalse(report["paused"])
        with patch.object(rec, "start") as start, patch.object(
                ops.time, "time", return_value=good.stat().st_mtime + 90000):
            rec.tick()
            start.assert_called_once_with("backup")
        self.assertTrue(all((good.parent / f"merit-{stamp}Z.db").exists() for stamp in names))

    def test_automatic_schedule_waits_and_stops_at_seven(self):
        rec=self.recovery
        with patch.object(rec,"start") as start:
            rec.tick()
            start.assert_not_called()
            rec.schedule(True)
            rec.tick()
            start.assert_called_once_with("backup")
            ops.snapshot(self.path)
            rec.next_check=0
            rec.tick()
            self.assertEqual(start.call_count,1)
            for _ in range(6):
                ops.snapshot(self.path)
            with patch.object(ops.time,"time",return_value=1e10):
                rec.next_check=0
                rec.tick()
            self.assertEqual(start.call_count,1)
            rec.schedule(False)
            self.assertFalse(rec.report()["daily"])
            self.assertEqual(rec.report()["copies"],7)

    def test_metric_isolation_and_replay(self):
        with app.server(self.path,0,self.providers) as srv, \
                patch.object(app.consult,"ask",return_value=("Bot","once","PRIVATE_ANSWER_CANARY",
                        {"input":5,"output":7,"actual_model":"PRIVATE_MODEL_CANARY"})) as ask:
            saved=app.measured_send(srv,self.db,self.data)
            self.assertEqual(app.measured_send(srv,self.db,self.data),saved)
            report=srv.metrics.report()
            self.assertEqual(report["counts"]["saved"],1)
            self.assertEqual(report["counts"]["replayed"],1)
            self.assertEqual(report["dispatch"]["count"],1)
            self.assertEqual(report["tokens"],12)
            self.assertNotIn("PRIVATE",json.dumps(report))
            self.assertNotIn(self.run,json.dumps(report))
            with patch.object(srv.metrics,"record",side_effect=OSError):
                self.assertEqual(app.measured_send(srv,self.db,self.data),saved)
            ask.assert_called_once()

    def test_backup_age_uses_utc_filename_not_file_copy_time(self):
        target,_=ops.snapshot(self.path)
        rec=self.recovery
        now=target.stat().st_mtime
        with patch.object(ops.time,"time",return_value=now+112000):
            self.assertGreater(rec.report()["age_seconds"],108000)
        with patch.object(ops.time,"time",return_value=now-3600):
            self.assertLess(rec.report()["age_seconds"],0)
        rec.schedule(True)
        self.assertFalse(rec.report()["paused"])
        for _ in range(6):
            ops.snapshot(self.path)
        self.assertTrue(rec.report()["paused"])
        rec.schedule(False)
        self.assertFalse(rec.report()["paused"])

    def test_rolling_metrics(self):
        m=ops.Metrics()
        m.record("PRIVATE",1,2,3)
        self.assertEqual(m.report()["requests"],0)
        for _ in range(501):
            m.record("limited",.1,None,None)
        self.assertEqual(m.report()["requests"],500)
        self.assertEqual(m.report()["queue"]["p95"],100)
        self.assertIsNone(m.report()["dispatch"]["p50"])
