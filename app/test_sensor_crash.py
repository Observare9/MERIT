"""Crash before or after adding the last retained variant to a synthetic receiver."""
from contextlib import closing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sentinel import receiver

CHANNEL="test/temperature"
KEY=(CHANNEL,9,1)
PACKET=dict(boot=9,sequence=1,utc=555,hundredths=10)


def conflict(db,n):
    receiver.receive(db,CHANNEL,dict(PACKET,hundredths=n))


def child(path,point):
    with closing(receiver.connect(path)) as db:
        def trace(sql):
            if point=="before" and sql.strip().upper()=="COMMIT":
                os._exit(74)
        db.set_trace_callback(trace)
        try:
            conflict(db,4)
        except receiver.Conflict:
            if point=="after":
                os._exit(74)
    raise AssertionError("Missed exit point")


class ReceiverCrash(unittest.TestCase):
    def test_fourth_variant_interruption(self):
        for point in ("before","after"):
            with self.subTest(point=point),tempfile.TemporaryDirectory() as td:
                path=Path(td)/"fixture.db"
                with closing(receiver.connect(path)) as db:
                    receiver.receive(db,CHANNEL,PACKET)
                    for n in (1,2,3):
                        with self.assertRaises(receiver.Conflict):
                            conflict(db,n)
                    old=receiver.inspect(db,KEY)
                child_run=subprocess.run([sys.executable,"-B",__file__,str(path),point],timeout=12)
                self.assertEqual(child_run.returncode,74)
                with closing(receiver.connect(path)) as db:
                    self.assertEqual(len(receiver.inspect(db,KEY)["variants"]),3 if point=="before" else 4)
                    with self.assertRaises(receiver.Conflict):
                        conflict(db,4)
                    with self.assertRaises(receiver.Overflow):
                        conflict(db,5)
                    with self.assertRaises(ValueError):
                        receiver.keep_original(db,old,0)
                    state=receiver.inspect(db,KEY)
                    self.assertEqual((len(state["variants"]),state["overflow"],state["original"]),(4,1,(555,10)))
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(),("ok",))


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[-1] in ("before","after"):
        child(Path(sys.argv[1]),sys.argv[2])
    else:
        unittest.main()
