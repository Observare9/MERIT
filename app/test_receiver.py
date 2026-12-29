"""Disconnected delivery fixture. Each replay reopens the database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from sentinel import receiver
from unittest.mock import patch


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.path=Path(self.enterContext(tempfile.TemporaryDirectory()))/"receive.db"
        self.db=self.enterContext(closing(receiver.connect(self.path)))
        self.packet=dict(boot=81,sequence=3,utc=50400,hundredths=6100)

    def test_ack_lost_reconnect_conflict(self):
        a=receiver.replay(self.path,[self.packet],"lab/humidity")
        self.assertEqual(a,[dict(sensor="lab/humidity",boot=81,sequence=3)])
        b=receiver.replay(self.path,[self.packet],"lab/humidity")
        self.assertEqual(a,b)
        for alt in [dict(hundredths=6101),dict(utc=50401)]:
            with self.assertRaises(receiver.Conflict):
                receiver.receive(self.db,"lab/humidity",dict(self.packet,**alt))
            self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT * FROM readings").fetchall(),[("lab/humidity",81,3,50400,6100)])

    def test_concurrent_identical_payloads(self):
        with ThreadPoolExecutor(4) as pool:
            answers=list(pool.map(lambda _: receiver.replay(self.path,[self.packet],"lab/humidity"),range(8)))
        self.assertTrue(all(a==answers[0] for a in answers))
        self.assertEqual(self.db.execute("SELECT count(*) FROM readings").fetchone()[0],1)

    def test_reopen_conflicts_review_and_preserve_decision(self):
        channel="lab/humidity"
        identity=(channel,81,3)
        ack=receiver.receive(self.db,channel,self.packet)
        alt=dict(self.packet,hundredths=2)
        with self.assertRaises(receiver.Conflict):
            receiver.replay(self.path,[alt],channel)
        old=receiver.inspect(self.db,identity)
        self.assertTrue(old["held"])
        with self.assertRaises(receiver.Conflict):
            receiver.replay(self.path,[alt],channel)
        with self.assertRaises(ValueError):
            receiver.keep_original(self.db,old,0)
        updated=receiver.inspect(self.db,identity)
        self.assertEqual(updated["variants"][0][3],1)
        receiver.keep_original(self.db,updated,0)
        with self.assertRaisesRegex(receiver.Conflict,"Original retained"):
            receiver.replay(self.path,[alt],channel)
        self.assertFalse(receiver.inspect(self.db,identity)["held"])
        self.assertEqual(receiver.receive(self.db,channel,self.packet),ack)
        self.assertEqual(receiver.receive(self.db,"lab/other",alt)["sensor"],"lab/other")

    def test_concurrent_caps_and_coalescing(self):
        channel="lab/humidity"
        receiver.receive(self.db,channel,self.packet)
        def alternate(n):
            try:
                receiver.replay(self.path,[dict(self.packet,hundredths=n)],channel)
            except receiver.Conflict as exc:
                return type(exc)
        with ThreadPoolExecutor(4) as workers:
            outcomes=list(workers.map(alternate,range(12)))
        self.assertEqual(outcomes.count(receiver.Overflow),8)
        view=receiver.inspect(self.db,(channel,81,3))
        self.assertEqual(len(view["variants"]),4)
        self.assertEqual(view["overflow"],8)
        import sensor_review
        html=sensor_review.report(self.db)
        self.assertIn('role="alert"',html)
        self.assertIn('8 skipped deliveries',html)
        self.assertNotIn(channel,html)
        self.assertIs(alternate(view["variants"][0][1]),receiver.Conflict)
        for other in ["lab/other",channel]:
            receiver.receive(self.db,other,dict(self.packet,sequence=10))
        with patch.object(receiver,"PER_CHANNEL",4):
            with self.assertRaises(receiver.Overflow):
                receiver.receive(self.db,channel,dict(self.packet,sequence=10,hundredths=1))
            with self.assertRaises(receiver.Conflict) as error:
                receiver.receive(self.db,"lab/other",dict(self.packet,sequence=10,hundredths=1))
            self.assertIs(type(error.exception),receiver.Conflict)
        with patch.object(receiver,"MAX_VARIANTS",5),self.assertRaises(receiver.Overflow):
            receiver.receive(self.db,"lab/other",dict(self.packet,sequence=10,hundredths=2))

    def test_validation_and_scope(self):
        for attr in [dict(boot=0),dict(sequence=True),dict(sequence=2**63),dict(utc=None),
                     dict(hundredths=3.14),dict(sensor="lab/humidity")]:
            with self.assertRaises(ValueError):
                receiver.receive(self.db,"lab/humidity",dict(self.packet,**attr))
        receiver.receive(self.db,"lab/humidity",self.packet)
        receiver.receive(self.db,"lab-2/humidity",self.packet)
        receiver.receive(self.db,"lab/humidity",dict(self.packet,boot=82))
        receiver.receive(self.db,"lab/temperature",self.packet)
        with self.assertRaises(ValueError):
            receiver.receive(self.db,"lab",self.packet)
        self.assertEqual(self.db.execute("SELECT count(*) FROM readings").fetchone()[0],4)

    def test_no_ack_on_failed_commit(self):
        self.db.executescript("""CREATE TABLE ok(id INTEGER PRIMARY KEY);
           CREATE TABLE gate(id INTEGER REFERENCES ok(id) DEFERRABLE INITIALLY DEFERRED);
           CREATE TRIGGER hold AFTER INSERT ON readings BEGIN INSERT INTO gate VALUES(1); END;
           PRAGMA foreign_keys=ON;""")
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            receiver.receive(self.db,"lab/humidity",self.packet)
        self.assertEqual(self.db.execute("SELECT count(*) FROM readings").fetchone()[0],0)
