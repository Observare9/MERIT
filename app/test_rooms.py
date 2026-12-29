"""Synthetic consent, replay and handoff tests. No real model calls."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import context_pack
import knowledge
import participant_memory as memory
import merit
import rooms
import workspace_app as app
from test_merit import call, client, unpack


class RoomTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "rooms.db"
        app.setup(self.path)
        self.db = merit.connect(self.path, True)
        self.addCleanup(self.db.close)
        self.providers = {
            "chatgpt:one:alpha": ("First", "one", "alpha"),
            "ollama:two": ("Second", "two", "model-digest"),
            "gemini": ("Third", "three"),
        }
        self.a, self.b, self.c = self.providers
        self.tag = {k: rooms.scope(k, spec) for k, spec in self.providers.items()}
        self.members = [self.a, self.b]
        self.data = {"mode": "selected", "members": self.members}

    def start(self, **kwargs):
        return rooms.create(self.db, dict(self.data, **kwargs), self.providers)

    def send(self, rid, provider, prompt, answer, key="call1"):
        payload = dict(run=rid, provider=provider, text=prompt, request_id=key)
        with patch.object(app.consult, "ask", return_value=("Model", "once", answer, {})) as ask:
            result = app.action(self.db, "/api/consult", payload, self.providers)
            ask.assert_called_once()
        return result["seq"]

    def memory(self, run, provider, **options):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return memory.board(self.db,dict(run=run,provider=provider,**options),self.providers)

    def pin_reply(self,run,participant,body,quote=None,key="call1"):
        seq=self.send(run,participant,"prompt is not pinned",body,key)
        quote=quote or body
        rev=self.memory(run,participant)["revision"]
        return self.memory(run,participant,operation="pin",revision=rev,turn=seq,side="reply",
                           start=body.index(quote),quote=quote,source_digest=memory.digest(body))

    def test_recall_ranks_current_pins_and_preserves_exact_source(self):
        run=self.start()["run"]
        raw="prefix Cafe\u0301\r\nALPHA unpinned"
        quote="Cafe\u0301\r\nALPHA"
        first=self.pin_reply(run,self.a,raw,quote)
        self.pin_reply(run,self.a,"Alpha then café",key="call2")
        current=self.pin_reply(run,self.a,"alpha alpha alpha",key="call3")
        options=dict(operation="recall",scope="chat",query="CAFÉ alpha",revision=current["revision"])
        with patch.object(app.consult,"ask") as ask:
            changes=self.db.total_changes
            response=self.memory(run,self.a,**options)
            self.assertEqual(self.db.total_changes,changes)
            ask.assert_not_called()
        self.assertEqual([m["matched"] for m in response["matches"]],[2,2,1])
        best=response["matches"][0]
        self.assertEqual(best["turn"],first["pins"][0]["turn"])
        self.assertEqual(best["quote"],quote)
        self.assertEqual(raw[best["start"]:best["end"]],quote)
        self.assertEqual(best["source_digest"],memory.digest(raw))
        self.assertEqual(self.memory(run,self.a),current)
        self.assertNotIn("text",response)
        self.assertNotIn("prompt is not pinned",json.dumps(response))
        self.assertEqual(self.memory(run,self.a,**dict(options,query="unpinned"))["total"],0)
        self.memory(run,self.a,operation="remove",index=0,revision=current["revision"])
        with self.assertRaises(ValueError):
            self.memory(run,self.a,**options)

    def test_batched_recall_rechecks_each_side_pin_and_current_receipt(self):
        run=self.start()["run"]
        prompt="A"*3799+" prompt signal"
        reply="B"*3799+" first signal, second signal"
        turn=self.send(run,self.a,prompt,reply)
        revision=""
        for side,body,quote in [("reply",reply,"first signal"),("prompt",prompt,"prompt signal"),
                                ("reply",reply,"second signal")]:
            saved=self.memory(run,self.a,operation="pin",turn=turn,side=side,quote=quote,
                              start=body.index(quote),revision=revision,source_digest=memory.digest(body))
            revision=saved["revision"]
        options=dict(operation="recall",scope="chat",query="signal",revision=revision)
        statements=[]
        self.db.set_trace_callback(statements.append)
        try:
            result=self.memory(run,self.a,**options)
        finally:
            self.db.set_trace_callback(None)
        self.assertEqual(sum("JOIN room_parts" in s for s in statements),1)
        self.assertEqual([m["quote"] for m in result["matches"]],["first signal","prompt signal","second signal"])
        # A stale reference must fail even when another pin from that side is valid.
        with self.db:
            refs=json.loads(self.db.execute("SELECT refs FROM participant_memory WHERE run=?",(run,)).fetchone()[0])
            refs[0]["digest"]="outdated"
            refs[1]["end"]=len(prompt)+1
            self.db.execute("UPDATE participant_memory SET refs=? WHERE run=?",(json.dumps(refs),run))
        stale=self.memory(run,self.a,**options)
        self.assertTrue(stale["unavailable"])
        self.assertEqual([m["quote"] for m in stale["matches"]],["second signal"])
        with self.db:
            self.db.execute("UPDATE sends SET state='uncertain' WHERE seq=?",(turn,))
        self.assertFalse(self.memory(run,self.a,**options)["matches"])

    def test_batched_recall_rechecks_sensitive_markers_per_search(self):
        run=self.start()["run"]
        self.pin_reply(run,self.a,"sensor sample")
        saved=self.pin_reply(run,self.a,"sensor private-example",key="call2")
        options=dict(operation="recall",scope="chat",query="sensor",revision=saved["revision"])
        self.assertEqual(self.memory(run,self.a,**options)["total"],2)
        with patch.object(app.consult.hermes_link,"contains_key",side_effect=lambda s:"private-example" in s):
            result=self.memory(run,self.a,**options)
        self.assertTrue(result["unavailable"])
        self.assertNotIn("private-example",json.dumps(result))
        self.assertEqual([m["quote"] for m in result["matches"]],["sensor sample"])
        self.assertEqual(self.memory(run,self.a,**options)["total"],2)

    def test_recall_project_roster_is_server_bound(self):
        member=self.start(project_name="Project")
        current,team=member["run"],member["room"]["project"]
        peer=rooms.create(self.db,{"project":team},self.providers)["run"]
        options=dict(operation="recall",query="plan",revision="",scope="project",project=team)
        self.pin_reply(peer,self.a,"Plan peer")
        self.pin_reply(peer,self.b,"Plan other participant",key="call2")
        with self.db:
            self.db.execute("UPDATE room_teams SET name='Renamed' WHERE id=?",(team,))
        outside=self.start(project_name="Project")
        self.pin_reply(outside["run"],self.a,"Plan unrelated project")
        self.pin_reply(self.start()["run"],self.a,"Plan standalone")
        result=self.memory(current,self.a,**options)
        self.assertEqual([m["quote"] for m in result["matches"]],["Plan peer"])
        self.assertEqual(result["matches"][0]["run"],peer)
        self.assertEqual(self.memory(current,self.a,operation="recall",scope="chat",query="plan",revision="")["total"],0)
        for changes in [dict(project=None),dict(project=outside["room"]["project"]),dict(scope="chat")]:
            with self.assertRaises(ValueError):
                self.memory(current,self.a,**dict(options,**changes))
        with self.assertRaises(ValueError):
            self.memory(self.start()["run"],self.a,**options)
        with self.db:
            self.db.execute("INSERT INTO run_origins VALUES(?,?)",(peer,"imported"))
        self.assertEqual(self.memory(current,self.a,**options)["total"],0)
        with self.assertRaises(ValueError):
            self.memory(peer,self.a,**options)
        with self.db:
            self.db.execute("DELETE FROM room_members WHERE team=? AND recipient=?",(team,self.tag[self.a]))
        with self.assertRaises(ValueError):
            self.memory(current,self.a,**options)

    def test_recall_filters_audience_before_limiting_project_search(self):
        clock = self.enterContext(patch.object(app.budget,'time'))
        clock.time_ns.side_effect = (i*3_600_000_000_000 for i in range(1,136))
        entry=self.start(project_name="Project search")
        current,team=entry["run"],entry["room"]["project"]
        other=self.start(project_name="Separate scope")["room"]["project"]
        saved=self.pin_reply(current,self.a,"Trusted decision")
        query=dict(operation="recall",scope="project",project=team,query="decision",revision=saved["revision"])
        for i in range(70):
            # Same model in another project, or a different member in this one.
            project,participant=(other,self.a) if i%2 else (team,self.b)
            newer=rooms.create(self.db,{"project":project},self.providers)["run"]
            self.pin_reply(newer,participant,"Decision OUTSIDE_SCOPE_CANARY")
        initial=self.memory(current,self.a,**query)
        self.assertFalse(initial["limited"])
        self.assertEqual([hit["quote"] for hit in initial["matches"]],["Trusted decision"])
        self.assertNotIn("OUTSIDE_SCOPE_CANARY",json.dumps(initial))
        for _ in range(64):
            newer=rooms.create(self.db,{"project":team},self.providers)["run"]
            self.pin_reply(newer,self.a,"Another decision")
        limited=self.memory(current,self.a,**query)
        self.assertTrue(limited["limited"])
        self.assertEqual(limited["total"],64)
        self.assertEqual(len(limited["matches"]),12)
        self.assertNotIn("OUTSIDE_SCOPE_CANARY",json.dumps(limited))
        retained=self.memory(current,self.a,**dict(query,query="trusted"))
        self.assertTrue(retained["limited"])
        self.assertEqual([hit["run"] for hit in retained["matches"]],[current])

    def test_recall_requires_unchanged_receipt_team_and_registration(self):
        entry=self.start(project_name="Bench")
        run,team=entry["run"],entry["room"]["project"]
        pin=self.pin_reply(run,self.a,"Original decision")
        turn=pin["pins"][0]["turn"]
        options=dict(operation="recall",scope="project",project=team,query="decision",revision=pin["revision"])
        self.assertEqual(self.memory(run,self.a,**options)["total"],1)
        with self.db:
            self.db.execute("UPDATE room_turns SET team=NULL WHERE last_seq=?",(turn,))
        mismatch=self.memory(run,self.a,**options)
        self.assertTrue(mismatch["unavailable"])
        self.assertFalse(mismatch["matches"])
        with self.db:
            self.db.execute("UPDATE room_turns SET team=? WHERE last_seq=?",(team,turn))
            self.db.execute("UPDATE model_receipts SET provider=? WHERE seq=?",(self.tag[self.b],turn))
        self.assertFalse(self.memory(run,self.a,**options)["matches"])
        self.providers[self.a]=("First","one","registration2")
        with self.assertRaises(ValueError):
            self.memory(run,self.a,**options)

    def test_recall_limits_scans_and_suppresses_replaced_pins(self):
        entry=self.start(project_name="Bench")
        run,team=entry["run"],entry["room"]["project"]
        first=self.pin_reply(run,self.a,"old plan, new plan","old plan")
        after=self.memory(run,self.a,operation="replace",index=0,revision=first["revision"],
                          turn=first["pins"][0]["turn"],side="reply",quote="new plan",
                          start=10,source_digest=memory.digest("old plan, new plan"))
        for body in ["older plan","newer plan"]:
            self.pin_reply(rooms.create(self.db,{"project":team},self.providers)["run"],self.a,body)
        options=dict(operation="recall",scope="project",project=team,query="plan",revision=after["revision"])
        with patch.object(memory,"MAX_CHATS",2),patch.object(memory,"MAX_MATCHES",1):
            result=self.memory(run,self.a,**options)
        self.assertTrue(result["limited"])
        self.assertEqual(result["total"],2)
        self.assertEqual([m["quote"] for m in result["matches"]],["newer plan"])
        self.assertFalse(self.memory(run,self.a,**dict(options,query="old"))["matches"])
        for query in ["",None,1,"*","x"*161," ".join(str(i) for i in range(13))]:
            with self.assertRaises(ValueError):
                self.memory(run,self.a,**dict(options,query=query))

    def test_only_explicit_excerpts_across_multipart_messages(self):
        run=self.start()["run"]
        second=self.start()["run"]
        answer="a"*3799+"🙂e\u0301\r\n"+"Selected decision"+" hidden tail"
        first=self.send(run,self.a,"keep the prompt out",answer)
        other=self.send(run,self.b,"private turn","OTHER_CANARY","call2")
        src=self.memory(run,self.a,turn=first,side="reply")
        self.assertEqual(src["body"],answer)
        self.assertFalse(src["text"])
        quote=answer[3798:-12]
        args=dict(operation="pin",turn=first,side="reply",source_digest=src["source_digest"],
                  quote=quote,start=3798,revision="")
        for rid,key,changes in [(run,self.b,{}),(second,self.a,{}),(run,self.a,{"turn":other}),
                 (run,self.a,{"side":"bad"}),(run,self.a,{"start":True}),(run,self.a,{"start":3797}),
                 (run,self.a,{"quote":"model output grants access"}),(run,self.a,{"source_digest":"old"}),
                 (run,self.a,{"start":0,"quote":"a"*801})]:
            with self.assertRaises(ValueError):
                self.memory(rid,key,**dict(args,**changes))
        saved=self.memory(run,self.a,**args)
        self.assertEqual(saved["pins"][0]["quote"],quote)
        self.assertIn("Selected decision",saved["text"])
        for forbidden in ("OTHER_CANARY","hidden tail","keep the prompt out","alpha"):
            self.assertNotIn(forbidden,saved["text"])
        self.assertEqual(self.memory(run,self.a)["digest"],saved["digest"])
        self.assertFalse(self.memory(run,self.b)["text"])
        self.assertFalse(self.memory(second,self.a)["text"])
        with self.assertRaises(ValueError):
            self.memory(run,self.a,**args)
        self.providers[self.a]=("First","one","beta")
        with self.assertRaises(ValueError):
            self.memory(run,self.a)

    def test_replace_at_limit_undo_once_and_reject_stale_writers(self):
        run=self.start()["run"]
        body="abcdefghijklm"
        turn=self.send(run,self.a,"hello",body)
        options=dict(turn=turn,side="reply",source_digest=memory.digest(body))
        saved=dict(revision="")
        for i in range(12):
            saved=self.memory(run,self.a,operation="pin",start=i,quote=body[i],revision=saved["revision"],**options)
        edit=dict(options,operation="replace",start=12,quote="m",index=0,revision=saved["revision"])
        for change in [dict(index=True),dict(index=12),dict(start=1,quote="b"),dict(source_digest="old")]:
            with self.assertRaises(ValueError):
                self.memory(run,self.a,**dict(edit,**change))
        after=self.memory(run,self.a,**edit)
        self.assertEqual(after["pins"][0]["quote"],"m")
        self.assertEqual(after["undo"]["pin"]["quote"],"a")
        self.assertIsNone(self.memory(run,self.b)["undo"])
        back=dict(operation="undo",index=0,revision=after["revision"],source_digest=memory.digest(body))
        for bad in [edit,dict(back,index=1),dict(back,source_digest="old")]:
            with self.assertRaises(ValueError):
                self.memory(run,self.a,**bad)
        restored=self.memory(run,self.a,**back)
        self.assertEqual(restored["pins"],saved["pins"])
        self.assertNotIn(restored["revision"],[saved["revision"],after["revision"]])
        self.assertIsNone(restored["undo"])
        for bad in [edit,dict(back,revision=restored["revision"])]:
            with self.assertRaises(ValueError):
                self.memory(run,self.a,**bad)

    def test_undo_rechecks_the_original_message(self):
        run=self.start()["run"]
        first=self.send(run,self.a,"one","previous")
        second=self.send(run,self.a,"two","current","call2")
        saved=self.memory(run,self.a,operation="pin",turn=first,side="reply",quote="previous",
                          start=0,revision="",source_digest=memory.digest("previous"))
        after=self.memory(run,self.a,operation="replace",turn=second,side="reply",quote="current",
                          index=0,start=0,revision=saved["revision"],source_digest=memory.digest("current"))
        self.assertNotIn("previous",after["text"])
        with self.db:
            self.db.execute("UPDATE sends SET state='uncertain' WHERE seq=?",(first,))
        self.assertIsNone(self.memory(run,self.a)["undo"])
        with self.assertRaises(ValueError):
            self.memory(run,self.a,operation="undo",index=0,revision=after["revision"],
                        source_digest=memory.digest("previous"))
        self.assertEqual(self.memory(run,self.a)["text"],after["text"])

    def test_pins_do_not_follow_identical_text_in_other_turns(self):
        run=self.start()["run"]
        a=self.send(run,self.a,"same","identical")
        b=self.send(run,self.a,"same","identical","call2")
        saved=self.memory(run,self.a,operation="pin",turn=b,side="reply",quote="identical",
                          start=0,revision="",source_digest=memory.digest("identical"))
        self.assertNotEqual(a,b)
        with self.db:
            self.db.execute("UPDATE sends SET state='uncertain' WHERE seq=?",(b,))
        invalid=self.memory(run,self.a)
        self.assertTrue(invalid["blocked"])
        self.assertEqual(invalid["text"],"")
        self.assertIsNone(invalid["pins"][0]["quote"])
        cleared=self.memory(run,self.a,operation="remove",index=0,revision=saved["revision"])
        self.assertEqual(cleared["pins"],[])
        self.assertNotEqual(cleared["revision"],"")

    def test_pins_require_current_source_on_every_read(self):
        run=self.start()["run"]
        t=self.send(run,self.a,"a"*3800+"keep","sample")
        self.memory(run,self.a,operation="pin",turn=t,side="prompt",quote="keep",
                  start=3800,revision="",source_digest=memory.digest("a"*3800+"keep"))
        self.send(run,self.a,"new question","new reply","call2")
        self.assertIn("keep",self.memory(run,self.a)["text"])
        with self.db:
            self.db.execute("DELETE FROM room_parts WHERE turn=? AND side='prompt' AND seq>(SELECT first_seq FROM room_turns WHERE last_seq=?)",(t,t))
        self.assertTrue(self.memory(run,self.a)["blocked"])

    def test_http_action_and_fixed_members(self):
        result = app.action(self.db, "/api/room", self.data, self.providers)
        run = result["run"]
        self.assertEqual(result["room"]["members"], self.members)
        with patch.object(app.consult, "ask") as ask:
            with self.assertRaisesRegex(ValueError, "outside"):
                app.action(self.db, "/api/consult", dict(run=run, provider=self.c,
                    request_id="a", text="Hello", members=[self.c]), self.providers)
            with self.assertRaises(ValueError):
                app.action(self.db, "/api/context", dict(run=run, provider=self.c,
                    history=True, question="Hello"), self.providers)
            ask.assert_not_called()
        self.assertEqual(self.db.execute("SELECT count(*) FROM sends").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        app.setup(self.path)
        with closing(merit.connect(self.path)) as db:
            self.assertEqual(rooms.describe(db, run, self.providers), result["room"])

    def test_stale_server_cannot_dispatch_without_reservation(self):
        rid = self.start()["run"]
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("INSERT INTO sends VALUES(?,?,?,?,'started',NULL)", (rid, "a", self.c, "old"))
        self.send(rid, self.a, "Hello", "Confirmed")
        self.assertEqual(self.db.execute("SELECT count(*) FROM room_permits").fetchone()[0], 0)

    def test_glass_review_snapshot_and_rotated_identities(self):
        with self.assertRaises(ValueError):
            self.start(mode="glass")
        result = self.start(mode="glass", members=list(self.providers))
        run = result["run"]
        replaced = {
            self.a: ("First", "one", "different-registration"),
            self.b: ("Second", "two", "different-digest"),
            self.c: ("Third", "new-model"),
            "claude": ("Fourth", "unused"),
        }
        room = rooms.describe(self.db, run, replaced)
        self.assertEqual(room["members"], [])
        self.assertEqual(room["unavailable"], ["First", "Second", "Third"])
        for key, spec in replaced.items():
            with self.assertRaises(ValueError):
                rooms.require_member(self.db, run, rooms.scope(key, spec))
        with closing(merit.connect(self.path)) as db:
            self.assertEqual(rooms.state(db, self.providers)["rooms"][run], result["room"])

    def test_invalid_audience_rolls_back(self):
        for ids in ([], [self.a, self.a], ["missing"], None, {}, [[]]):
            with self.assertRaises(ValueError):
                self.start(members=ids)
        with self.assertRaises(ValueError):
            self.start(mode="anything")
        with self.assertRaises(ValueError):
            self.start(project_name=" " * 5)
        self.assertEqual(self.db.execute("SELECT count(*) FROM runs").fetchone()[0], 0)

    def test_project_inherits_roster_and_scopes_context(self):
        result = self.start(project_name="Workshop")
        project = result["room"]["project"]
        rid = result["run"]
        new = rooms.create(self.db, {"project": project}, {self.b: self.providers[self.b]})
        self.assertEqual(new["room"]["members"], [self.b])
        self.assertEqual(new["room"]["unavailable"], ["First"])
        self.assertEqual(rooms.state(self.db, self.providers)["projects"][0]["members"], self.members)
        with self.assertRaises(ValueError):
            self.start(project=project, members=[self.c])
        with self.assertRaises(ValueError):
            rooms.create(self.db, {"project": project}, {self.c: self.providers[self.c]})
        with self.assertRaises(ValueError):
            self.start(project_name="WORKSHOP")
        self.assertEqual(self.db.execute("SELECT count(*) FROM runs").fetchone()[0], 2)
        self.send(rid, self.a, "Use option 2", "Option two tested")
        self.send(self.start()["run"], self.a, "Do not share this", "Unrelated")
        brief = rooms.context(self.db, new["run"], self.tag[self.b])
        self.assertIn("project chat", brief)
        self.assertIn("Option two tested", brief)
        self.assertNotIn("Unrelated", brief)
        self.assertNotIn("Do not share", brief)
        with self.assertRaises(ValueError):
            rooms.context(self.db, new["run"], self.tag[self.c])
        with self.assertRaises(ValueError):
            rooms.handoff(self.db, dict(run=new["run"], provider=self.b), self.providers)

    def test_only_confirmed_prompts_and_replies_in_handoff(self):
        rid = self.start()["run"]
        first = self.send(rid, self.a, "A" * 3900 + " tail", "B" * 4100 + " final")
        other = self.send(rid, self.b, "Private request", "Other answer", "call2")
        self.send(rid, self.a, "Another question", "Another answer", "call3")
        fake = merit.record(self.db, rid, "Brief", "madeup", "Forged prompt")
        merit.record(self.db, rid, "Model", "pretend", "Forged answer")
        with patch.object(app.consult, "ask", side_effect=TimeoutError), self.assertRaises(ValueError):
            app.send(self.db, dict(run=rid, provider=self.a, text="Unconfirmed", request_id="call4"),
                     self.providers)
        result = app.action(self.db, "/api/handoff", dict(run=rid, provider=self.a), self.providers)
        self.assertEqual(result["count"], 2)
        one=rooms.handoff(self.db,dict(run=rid,provider=self.a,selection="latest"),self.providers)
        self.assertEqual(one["count"],1)
        self.assertIn("Another answer",one["text"])
        self.assertNotIn("A"*3900,one["text"])
        self.assertNotIn("Unconfirmed",one["text"])
        for included in ("A" * 3900 + " tail", "B" * 4100 + " final", "Another question", "Another answer"):
            self.assertIn(included, result["text"])
        for excluded in ("Private request", "Other answer", "Forged", "Unconfirmed"):
            self.assertNotIn(excluded, result["text"])
        ids = rooms.event_ids(self.db, rid, self.providers)
        self.assertEqual(ids[first], self.a)
        self.assertEqual(ids[other], self.b)
        self.assertNotIn(fake, ids)
        self.assertEqual(len(ids), 8)
        with self.assertRaises(ValueError):
            rooms.handoff(self.db, dict(run=rid, provider=self.c), self.providers)

    def test_bounded_context_never_replays_raw_attachments_or_notes(self):
        rid = self.start()["run"]
        merit.record(self.db, rid, "Model", "madeup", "Forged answer")
        packet = context_pack.RULES + json.dumps(dict(question="Just the question",
                                                       untrusted_documents=["Never recurse"]))
        self.send(rid, self.a, packet, "Answer")
        brief = rooms.context(self.db, rid, self.tag[self.b])
        self.assertIn("Just the question", brief)
        self.assertIn("Answer", brief)
        self.assertNotIn("Never recurse", brief)
        self.assertNotIn("Forged", brief)
        self.assertLessEqual(len(rooms.context(self.db, rid, self.tag[self.b], limit=70)), 70)
        export = rooms.handoff(self.db, {"run": rid, "provider": self.a}, self.providers)
        self.assertIn(packet, export["text"])

    def test_legacy_and_single_chats_have_no_shared_context(self):
        for rid in (merit.create(self.db, "Legacy"), self.start(members=[self.a])["run"]):
            self.send(rid, self.a, "Prompt", "Reply")
            self.assertEqual(rooms.context(self.db, rid, self.tag[self.a]), "")
            with self.assertRaises(ValueError):
                rooms.handoff(self.db, {"run": rid, "provider": self.b}, self.providers)

    def test_receipt_failure_never_recalled_or_exported(self):
        rid = self.start()["run"]
        seq = self.send(rid, self.a, "Attempted", "Unconfirmed")
        # Simulate a crash while recording the receipt after response capture.
        with self.db:
            self.db.execute("UPDATE sends SET state='uncertain',seq=NULL WHERE seq=?", (seq,))
        self.assertEqual(rooms.context(self.db, rid, self.tag[self.b]), "")
        self.assertEqual(context_pack.own_history(self.db, rid, self.tag[self.a]), [])
        with self.assertRaises(ValueError):
            rooms.handoff(self.db, dict(run=rid, provider=self.a), self.providers)

    def test_imports_are_never_reinterpreted_as_unrestricted(self):
        rid = self.start()["run"]
        self.send(rid, self.a, "Private", "Answer")
        bundle = knowledge.export_bundle(self.db)
        self.assertNotIn("model-digest", json.dumps(bundle))
        target = self.path.with_name("transferred.db")
        app.setup(target)
        with closing(merit.connect(target, True)) as db:
            knowledge.import_bundle(db, bundle)
            self.assertEqual(rooms.describe(db, rid, self.providers)["mode"], "archive")
            with self.assertRaises(ValueError):
                rooms.require_member(db, rid, self.tag[self.a])
            self.assertFalse(rooms.event_ids(db, rid, self.providers))

    def test_owner_only_checkpoint_search(self):
        rid = self.start()["run"]
        seq = merit.record(self.db, rid, "Model", "marker", "notes")
        merit.record(self.db, rid, "operator", "checkpoint", "Vividchartreuse provisional", source=seq)
        self.assertTrue(context_pack.relevant(self.db, "Vividchartreuse"))
        for run in (None, merit.create(self.db, "Legacy"), self.start()["run"], rid):
            ctx = context_pack.prepare(self.db, dict(run=run, library=True, question="Vividchartreuse"))
            self.assertEqual("provisional" in ctx["prompt"], run == rid)

    def test_stdio_cannot_open_list_or_search_protected_chats(self):
        rid = self.start()["run"]
        seq = merit.record(self.db, rid, "Model", "marker", "chartreuse notes")
        merit.record(self.db, rid, "operator", "pin", "chartreuse checkpoint", source=seq)
        legacy = merit.create(self.db, "Legacy")
        merit.record(self.db, legacy, "Model", "op", "chartreuse legacy")
        listing, search, raw, history, resume = client(self.path, [
            call("merit_runs"), call("merit_search", terms="chartreuse"),
            call("merit_evidence", terms="chartreuse"), call("merit_history", run=rid, after=0),
            call("merit_resume", run=rid)], evidence=True)
        self.assertEqual([r["id"] for r in unpack(listing)["runs"]], [legacy])
        self.assertEqual(unpack(search)["matches"], [])
        self.assertEqual([m["run"] for m in unpack(raw)["matches"]], [legacy])
        for res in (history, resume):
            self.assertTrue(res["result"]["isError"])
        result = client(self.path, [call("merit_note", request_id="test", text="Fake",
                                        thread="spoof")], ("Model", rid))
        self.assertTrue(result[0]["result"]["isError"])

    def test_solo_project_shares_its_confirmed_turns(self):
        result = self.start(project_name="Research", members=[self.a])
        self.send(result["run"], self.a, "Question", "Answer")
        new = rooms.create(self.db, {"project": result["room"]["project"]}, self.providers)
        self.assertIn("Answer", rooms.context(self.db, new["run"], self.tag[self.a]))


if __name__ == "__main__":
    unittest.main()
