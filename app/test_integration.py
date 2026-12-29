"""Exercise a synthetic alert through user-reviewed evidence and an isolated restore."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import council
import evaluation
import merit
import operations
import participant_memory as memory
from sentinel.telemetry import assess
from test_review_recovery import FIXTURE
import verify_upgrade
import workspace_app as app


class Recovery(unittest.TestCase):
    def test_sensor_to_review_to_restore(self):
        paths=Path(self.enterContext(tempfile.TemporaryDirectory()))
        source=paths/"fixture.db"
        app.setup(source)
        def reading(t,sample,temp):
            return dict(scrape_s=t,sample_s=sample,collector=True,usb=True,
                        temperature_f=temp,humidity_pct=40.9)
        frames=[reading(0,0,90),reading(30,0,90),reading(95,None,77.4)]
        state=assess(frames,now=95,temperature_f=(65,85))
        self.assertEqual(state["last_usable_age_s"],95)
        self.assertIsNone(state["ages_s"]["sample"])
        self.assertTrue(state["thresholds_held"])
        self.assertEqual(state["counts"]["excursions"],1)
        self.assertEqual(state["counts"]["recoveries"],0)
        safe=json.dumps({k:state[k] for k in ("status","issues","thresholds_held","last_usable_age_s")})
        quote="Wait for a fresh dated reading"
        def fake(provider,spec,prompt,**kwargs):
            for raw in ("scrape_s","40.9","77.4","temperature_f","humidity_pct"):
                self.assertNotIn(raw,prompt)
            if "Consider all reviews" in prompt:
                answer=("REVISE" if provider.startswith("agy") else "APPROVE")+" | Check timestamps"
            elif "Follow-up for reviewer" in prompt:
                answer="A new scrape does not prove a new acquisition."
            else:
                answer=quote+". Keep the alert open."
            return "Mock","fixture",answer,{}
        with closing(merit.connect(source,True)) as db,patch.object(app.consult,"ask",side_effect=fake) as ask:
            run=app.rooms.create(db,dict(mode="selected",members=list(FIXTURE)),FIXTURE)["run"]
            def board(op="status",**args):
                return council.operate(db,dict(op=op,run=run,epoch="initial",**args),FIXTURE,"initial")
            def submit(job):
                app.send(db,dict(job,native_consent=True),FIXTURE,review_epoch=lambda:"initial")
            b=board("create",members=list(FIXTURE),question="Keep the alert open? "+safe)
            for _ in range(3):
                for job in b["jobs"]:
                    submit(job)
                b=board()
            seat=b["people"][0]["provider"]
            first=b["stages"][0]["slots"][0]
            pin=dict(run=run,provider=seat)
            with db:
                db.execute("BEGIN IMMEDIATE")
                pinned=memory.board(db,dict(pin,operation="pin",revision="",turn=first["seq"],
                    side="reply",quote=quote,start=0,source_digest=memory.digest(first["text"])),FIXTURE)
            pending=board("challenge",id=b["id"],evidence=b["evidence"])
            submit(pending["jobs"][0])
            old_job=pending["jobs"][1]
            ended=board("close_challenge",id=b["id"],evidence=b["evidence"])
            result=board("record",id=b["id"],evidence=ended["evidence"],outcome="defer",
                reason=quote,citation=first["seq"],confirm=True,exclude_missing=True)
            self.assertEqual(ask.call_count,10)
        expected=verify_upgrade.content_digest(source)
        scores=evaluation.record(["BABABA","BABA-A"])
        original_scores=evaluation.summarize(scores)
        with (patch.object(app.consult,"ask",side_effect=AssertionError("Unexpected dispatch")) as spy,
              patch("socket.socket",side_effect=AssertionError("Unexpected socket")) as network,
              patch("socket.getaddrinfo",side_effect=AssertionError("Unexpected lookup")) as dns):
            restored=paths/"restored.db"
            operations.copy_db(source,restored)
            self.assertEqual(verify_upgrade.verify_match(restored,expected)["linked"],10)
            app.setup(restored)
            with closing(merit.connect(restored,True)) as db:
                after=council.operate(db,dict(run=run,epoch="restarted"),FIXTURE,"restarted")
                self.assertEqual(after["evidence"],result["evidence"])
                self.assertEqual(after["decision"],result["decision"])
                self.assertEqual(after["counts"],result["counts"])
                self.assertFalse(after["jobs"])
                self.assertEqual(memory.board(db,pin,FIXTURE)["digest"],pinned["digest"])
                with self.assertRaises(ValueError):
                    app.send(db,dict(old_job,native_consent=True),FIXTURE,review_epoch=lambda:"restarted")
                with db:
                    db.execute("BEGIN")
                    recalled=memory.board(db,dict(pin,operation="recall",scope="chat",
                        revision=pinned["revision"],query="fresh"),FIXTURE)
                self.assertEqual([r["quote"] for r in recalled["matches"]],[quote])
            self.assertEqual(verify_upgrade.content_digest(restored),expected)
            # Evaluation records remain separate from the private journal.
            self.assertEqual(evaluation.summarize(json.loads(json.dumps(scores))),original_scores)
            blank=paths/"blank.db"
            app.setup(blank)
            with closing(merit.connect(blank)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM participant_memory").fetchone()[0],0)
                self.assertEqual(db.execute("SELECT count(*) FROM council_decisions").fetchone()[0],0)
            with self.assertRaises(ValueError):
                verify_upgrade.verify_match(blank,expected)
            with closing(merit.connect(restored,True)) as db,db:
                db.execute("UPDATE council_seals SET checksum='mismatch' WHERE seq=?",(first["seq"],))
            with self.assertRaises(ValueError):
                verify_upgrade.verify_match(restored,expected)
            with self.assertRaises(ValueError):
                operations.check_copy(restored)
            spy.assert_not_called()
            network.assert_not_called()
            dns.assert_not_called()


if __name__ == "__main__":
    # Keep the process-wide hook out of shared unittest discovery.
    import sys
    attempts = []
    def offline(event, args):
        if event.startswith(("socket.", "subprocess.", "os.system", "os.spawn", "os.exec")):
            attempts.append(event)
            raise RuntimeError("External action in offline recovery test")
    sys.addaudithook(offline)
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(Recovery))
    print("Blocked external attempts:", len(attempts))
    sys.exit(0 if result.wasSuccessful() and not attempts else 1)
