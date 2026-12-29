"""Reservations, concurrency and service restart. No network requests or real keys."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import budget
import merit
import workspace_app as app


class BudgetTests(unittest.TestCase):
    def setUp(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.path=Path(tmp)/"test.db"
        app.setup(self.path)
        self.db=self.enterContext(closing(merit.connect(self.path,True)))
        self.provider={"gemini":("Demo","test")}
        self.task=dict(run=merit.create(self.db,"A"),provider="gemini",text="demo",request_id="task1")
        self.config=dict(revision="",enable=True,ceiling="0.50",per_call="0.50",acknowledge=True)
        self.ask=self.enterContext(patch.object(app.consult,"ask",return_value=("Bot","fixture","ok",{})))

    def enable(self):
        rev=budget.configure(self.db,"service",self.config)["revision"]
        self.task["budget_revision"]=rev
        self.config["revision"]=rev

    def send(self,task,session="service"):
        with closing(merit.connect(self.path,True)) as db:
            return app.send(db,task,self.provider,budget_session=session)

    def test_closed_until_enabled(self):
        with self.assertRaises(budget.Limit):
            self.send(self.task)
        for amount in ("0","-1","0.001","1e6","NaN",None,4,True,"99999999"):
            with self.assertRaises(ValueError):
                budget.configure(self.db,"service",dict(self.config,ceiling=amount))
        with self.assertRaises(ValueError):
            budget.configure(self.db,"service",dict(self.config,acknowledge=False))
        self.assertEqual(budget.cents("0.29"),29)
        self.assertEqual(budget.cents("1.2"),120)
        self.ask.assert_not_called()

    def test_replay_and_new_session(self):
        self.enable()
        one=self.send(self.task)
        self.assertEqual(one,self.send(self.task))
        another=dict(self.task,request_id="task2")
        self.assertFalse(budget.status(self.db,"other")["enabled"])
        with self.assertRaises(budget.Limit):
            self.send(another,"other")
        disabled=budget.configure(self.db,"service",dict(self.config,enable=False))
        self.assertEqual(disabled["used"],50)
        self.assertEqual(self.send(self.task),one)
        with self.assertRaises(ValueError):
            budget.configure(self.db,"other",self.config)
        renewed=budget.configure(self.db,"other",dict(self.config,revision=disabled["revision"]))
        self.assertEqual(renewed["left"],0)
        with self.assertRaisesRegex(budget.Limit,"updated"):
            self.send(another,"other")
        with self.assertRaisesRegex(budget.Limit,"remaining"):
            self.send(dict(another,budget_revision=renewed["revision"]),"other")
        self.ask.assert_called_once()

    def race(self,same_id):
        self.enable()
        barrier=threading.Barrier(2)
        def worker(i):
            barrier.wait(timeout=5)
            try:
                return self.send(dict(self.task,request_id="r"+str(0 if same_id else i)))
            except budget.Limit:
                return "blocked"
            except ValueError as exc:
                if "already attempted" not in str(exc):
                    raise
                return "in progress"
        with ThreadPoolExecutor(2) as pool:
            result=list(pool.map(worker,[1,2]))
        self.ask.assert_called_once()
        self.assertEqual(result.count("blocked"),0 if same_id else 1)
        if same_id and "in progress" not in result:
            self.assertEqual(result[0],result[1])
        self.assertEqual(budget.status(self.db,"service")["used"],50)
        self.assertEqual(self.db.execute("SELECT count(*) FROM sends").fetchone()[0],1)

    def test_concurrent_distinct(self):
        self.race(False)

    def test_concurrent_same_id(self):
        self.race(True)

    def test_uncertain_attempt_and_expiration(self):
        self.enable()
        self.ask.side_effect=TimeoutError
        with self.assertRaises(app.UnconfirmedSend):
            self.send(self.task)
        with self.assertRaises(budget.Limit):
            self.send(dict(self.task,request_id="again"))
        self.assertEqual(budget.status(self.db,"service")["left"],0)
        with self.db:
            self.db.execute("UPDATE api_reservations SET created=CAST(strftime('%s','now') AS INTEGER)-86400")
        self.assertEqual(budget.status(self.db,"service")["left"],50)
        with self.assertRaisesRegex(ValueError,"already attempted"):
            self.send(self.task)
        self.ask.assert_called_once()
