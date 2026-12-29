"""Loopback integration for the desktop browser. No remote page or model calls."""
from contextlib import closing
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import ANY, call, patch

import workspace_app as app


LEAD = "chatgpt:a:fixture"
PEER = "claude:b"
NATIVE = "agy:c"
SECOND_NATIVE = "agy:e"
SECOND_PEER = "claude:f"
PAID = "openai:d"
OTHER = "agy:outside"
PROVIDERS = {LEAD: ("Lead", "a", "fixture"), PEER: ("Peer", "unused", "b"),
             SECOND_NATIVE: ("Native 2", "e"), SECOND_PEER: ("Peer 2", "unused", "f"),
             NATIVE: ("Native", "c"), PAID: ("Paid", "d"), OTHER: ("Other", "outside")}
HOME = "https://example.org/start"
NEXT = "https://example.org/next"
BROWSE = "/api/browse"
CHOOSE = "/api/browser-choice"


def page(url, *, automated=False, control=None):
    return dict(url=url, title="Private title", text="Private body", truncated=False,
                links=[] if automated else [
                    dict(url="https://example.org/a", title="Introduction"),
                    dict(url="https://example.com/other", title="External"),
                    dict(url=NEXT, title="Next chapter"),
                    dict(url="https://example.org/b?q=private", title="Query"),
                    dict(url="https://example.org/c", title="See https://example.org/?q=private"),
                    dict(url="https://example.org/d", title="example.org/signed"),
                    dict(url="https://example.org/e", title="Open ?code=private")])


class BrowserHTTP(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(root) / "browser.db"
        self.srv = srv = self.enterContext(app.server(path, 0, dict(PROVIDERS)))
        srv.desktop = True
        with closing(app.merit.connect(path, True)) as db:
            def room(members):
                return app.rooms.create(db, dict(mode="selected", members=members), srv.providers)["run"]
            self.run = room([LEAD, PEER, NATIVE, PAID, SECOND_NATIVE, SECOND_PEER])
            self.other = room([LEAD, OTHER])
        self.fetch = self.enterContext(patch.object(app.browser_reader, "fetch", side_effect=page))
        self.ask = self.enterContext(patch.object(app.consult, "ask", return_value=("Test", "mock", "2", {})))
        self.signed_in = self.enterContext(patch.object(app.connections, "claude_signed_in", return_value=True))
        threading.Thread(target=srv.serve_forever, args=(.01,), daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.state = self.request("/api/state")

    def request(self, route, data=None, status=200, **headers):
        with closing(http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)) as conn:
            if data is None:
                conn.request("GET", route, headers=headers)
            else:
                auth = {"Origin": self.srv.origin, "X-Merit": self.state["token"], "Content-Type": "application/json"}
                auth.update(headers)
                conn.request("POST", route, json.dumps(data), {k: v for k, v in auth.items() if v is not None})
            resp = conn.getresponse()
            body = resp.read()
            self.assertEqual(resp.status, status, (route, body[:150]))
            self.assertEqual(resp.getheader("Cache-Control"), "no-store")
            self.assertEqual(resp.getheader("Referrer-Policy"), "no-referrer")
            self.assertEqual(resp.getheader("X-Frame-Options"), "DENY")
            self.csp = {parts[0]: parts[1:] for rule in resp.getheader("Content-Security-Policy").split(";")
                        if (parts := rule.split())}
            if route.startswith("/api/"):
                self.assertNotIn("frame-src", self.csp)
                return json.loads(body)
            return body

    def browse(self, action, status=200, **kwargs):
        return self.request(BROWSE, dict({"action": action, "run": self.run}, **kwargs), status)

    def grant(self, member=LEAD):
        start = self.browse("open", version=0, url=HOME)
        self.assertEqual(start["eligible"], [0, 2])
        return self.browse("claim", version=start["version"], member=member)

    def selection(self, grant):
        return dict(run=self.run, token=grant["token"], actor=grant["controller"],
                    version=grant["version"], epoch=self.state["epoch"], goal="Find chapter two")

    def test_desktop_policy_and_request_authentication(self):
        state = self.state
        self.assertTrue(state["desktop"] and state["browse"] and state["live_surface"])
        self.assertFalse(state["phone"])
        self.assertEqual(state["startup_build"], app.desktop_fingerprint(app.HERE))
        self.assertEqual(state["live_origins"], list(app.LIVE_ORIGINS))
        self.assertTrue(state["live_origins"])
        for site in state["live_origins"]:
            self.assertRegex(site, r"^https://[a-z0-9.-]+\.[a-z]+$")
        self.request("/")
        self.assertEqual(self.csp["frame-src"], ["'self'", *state["live_origins"]])
        for key in ("default-src", "frame-ancestors", "base-uri", "form-action"):
            self.assertEqual(self.csp[key], ["'none'"])
        for key in ("script-src", "connect-src"):
            self.assertEqual(self.csp[key], ["'self'"])
        self.request("/api/state", status=403, **{"Sec-Fetch-Site": "cross-site"})
        grant = self.grant()
        for route, body in [(BROWSE, dict(run=self.run, action="stop")), (CHOOSE, self.selection(grant))]:
            for header in ({"X-Merit": None}, {"X-Merit": "invalid"}, {"Origin": None},
                           {"Origin": "https://example.org"}, {"Content-Type": "text/plain"},
                           {"Sec-Fetch-Site": "cross-site"}, {"Host": "example.org"}):
                with self.subTest(route=route, header=header):
                    self.request(route, body, 403, **header)
        self.assertEqual(self.browse("status")["controller"], LEAD)
        self.ask.assert_not_called()

    def test_phone_and_non_desktop_cannot_browse_or_choose(self):
        selection = self.selection(self.grant())
        for desktop, phone in ((False, False), (True, True)):
            self.srv.desktop, self.srv.phone_login = desktop, phone
            state = self.request("/api/state")
            self.assertFalse({"browse", "live_surface", "live_origins", "startup_build"}.intersection(state))
            self.request("/")
            self.assertNotIn("frame-src", self.csp)
            self.assertEqual(self.csp["default-src"], ["'none'"])
            self.browse("status", 403)
            self.request(CHOOSE, selection, 403)
        self.ask.assert_not_called()
        self.fetch.assert_called_once_with(HOME, control=ANY)

    def test_read_without_model_and_offline_failure(self):
        self.fetch.side_effect = ValueError("Page unavailable")
        self.browse("open", 400, url=HOME, version=0)
        failed = self.browse("status")
        self.assertFalse(failed["busy"])
        self.assertIsNone(failed["page"])
        self.browse("claim", 400, member=LEAD, version=failed["version"])
        self.fetch.side_effect = page
        opened = self.browse("open", url=HOME, version=failed["version"])
        self.browse("follow", index=0, version=opened["version"])
        self.ask.assert_not_called()

    def test_delegated_choice_consent_payload_and_single_use(self):
        original = self.grant()
        delegated = self.browse("delegate", version=original["version"], child=NATIVE)
        self.assertEqual(delegated["controller"], NATIVE)
        self.assertNotEqual(original["token"], delegated["token"])
        self.assertNotIn("token", self.browse("status"))
        self.browse("delegate", 400, version=delegated["version"], child=PEER)
        args = self.selection(delegated)
        self.browse("follow", 400, actor=NATIVE, version=args["version"], token=args["token"], index=2)
        self.fetch.assert_called_once_with(HOME, control=ANY)
        for consent in (False, 1, "true"):
            self.request(CHOOSE, dict(args, native_consent=consent), 400)
        self.request(CHOOSE, args, 400)
        args["native_consent"] = True
        for change in (dict(actor=LEAD), dict(token=original["token"]), dict(version=original["version"]),
                       dict(run=self.other), dict(actor=OTHER), dict(epoch="stale"), dict(goal=" ")):
            self.request(CHOOSE, dict(args, **change), 400)
        self.ask.assert_not_called()
        chosen = self.request(CHOOSE, args)
        self.assertEqual(chosen, dict(run=self.run, version=args["version"], actor=NATIVE, index=2))
        self.ask.assert_called_once()
        actor, spec, prompt = self.ask.call_args.args
        self.assertEqual((actor, spec), (NATIVE, PROVIDERS[NATIVE]))
        payload = json.loads(prompt[prompt.index("{"):])
        self.assertEqual(payload, {"goal": args["goal"], "labels": {"0": "Introduction", "2": "Next chapter"}})
        for excluded in ("Private", "https://", self.run, args["token"], self.state["token"], args["epoch"]):
            self.assertNotIn(excluded, prompt)
        self.request(CHOOSE, args, 400)
        follow = dict(chosen, token=args["token"])
        for change in (dict(index=0), dict(index=1), dict(token=original["token"]), dict(actor=LEAD),
                       dict(run=self.other), dict(url=NEXT)):
            self.browse("follow", 400, **dict(follow, **change))
        self.fetch.assert_called_once_with(HOME, control=ANY)
        result = self.browse("follow", **follow)
        self.assertEqual(result["page"]["url"], NEXT)
        self.assertIsNone(result["controller"])
        self.assertNotIn(args["token"], json.dumps(result))
        self.browse("follow", 400, **follow)
        self.browse("follow", 400, **dict(follow, version=result["version"]))
        self.request(CHOOSE, args, 400)
        self.assertEqual(self.fetch.call_args_list, [call(HOME, control=ANY), call(NEXT, automated=True, control=ANY)])
        self.ask.assert_called_once()

    def test_room_membership_and_identity(self):
        self.browse("open", 400, run="missing", version=0, url=HOME)
        self.fetch.assert_not_called()
        opened = self.browse("open", version=0, url=HOME)
        self.assertIsNone(self.browse("status", run=self.other)["page"])
        for actor in (PAID, OTHER):
            self.browse("claim", 400, member=actor, version=opened["version"])
        grant = self.browse("claim", version=opened["version"], member=LEAD)
        for actor in (PAID, OTHER):
            self.browse("delegate", 400, child=actor, version=grant["version"])
            self.request(CHOOSE, dict(self.selection(grant), actor=actor, native_consent=True), 400)
        self.srv.providers = {**PROVIDERS, LEAD: ("Lead", "a", "different-account")}
        self.request(CHOOSE, dict(self.selection(grant), epoch=self.request("/api/state")["epoch"]), 400)
        self.assertIsNone(self.browse("status")["controller"])
        self.ask.assert_not_called()

    def test_reader_respects_shared_desktop_limit(self):
        args = self.selection(self.grant())
        with patch.dict("os.environ", MERIT_CALLS_PER_DAY="0"):
            self.request(CHOOSE, args, 400)
        self.ask.assert_not_called()

    def test_unusable_suggestions_do_not_authorize_navigation(self):
        current = self.grant()
        for answer, meta in (("STOP", {}), ("1", {}), ("2 and 0", {}), ("2", {"truncated": True})):
            with self.subTest(answer=answer, meta=meta):
                self.ask.return_value = ("Test", "mock", answer, meta)
                args = self.selection(current)
                self.request(CHOOSE, args, 400)
                self.browse("follow", 400, actor=LEAD, token=args["token"], version=args["version"], index=2)
                self.request(CHOOSE, args, 400)
                released = self.browse("release", version=args["version"])
                current = self.browse("claim", member=LEAD, version=released["version"])
        self.assertEqual(self.ask.call_count, 4)
        self.fetch.assert_called_once_with(HOME, control=ANY)

    def test_signed_out_and_provider_failure(self):
        args = self.selection(self.grant(PEER))
        self.signed_in.return_value = False
        self.request(CHOOSE, args, 400)
        self.ask.assert_not_called()
        self.signed_in.return_value = True
        self.ask.side_effect = OSError("private provider detail")
        error = self.request(CHOOSE, args, 400)
        self.assertNotIn("private provider detail", error["error"])
        self.request(CHOOSE, args, 400)
        self.ask.assert_called_once()
        self.fetch.assert_called_once_with(HOME, control=ANY)

    def test_reviewers_are_optional_scoped_and_validated_before_dispatch(self):
        args = self.selection(self.grant())
        for reviewers in (None, PEER, {}, [None], [[]], [LEAD], [PEER, PEER],
                          [PEER, PAID], [OTHER], [NATIVE, SECOND_NATIVE], [PEER, SECOND_PEER, NATIVE]):
            with self.subTest(reviewers=reviewers):
                self.request(CHOOSE, dict(args, reviewers=reviewers, native_consent=True), 400)
        self.request(CHOOSE, dict(args, reviewers=[NATIVE]), 400)
        for consent in (1, "true", False):
            self.request(CHOOSE, dict(args, reviewers=[PEER, NATIVE], native_consent=consent), 400)
        self.ask.assert_not_called()
        chosen = self.request(CHOOSE, dict(args, reviewers=[]))
        self.assertEqual(chosen, dict(run=self.run, actor=LEAD, version=args["version"], index=2))
        self.ask.assert_called_once()
        self.assertEqual(self.ask.call_args.args[0], LEAD)

    def test_native_owner_cannot_add_another_native(self):
        args = self.selection(self.grant(NATIVE))
        self.request(CHOOSE, dict(args, reviewers=[SECOND_NATIVE], native_consent=True), 400)
        self.ask.assert_not_called()

    def test_parallel_reviews_are_advisory_and_scoped_to_the_same_labels(self):
        args = dict(self.selection(self.grant()), reviewers=[NATIVE, PEER], native_consent=True)
        started = threading.Barrier(3, timeout=2)
        live = {}

        def choose(actor, spec, prompt):
            started.wait()
            if actor == LEAD:
                live.update(self.browse("status"))
            return "Test", "mock", {LEAD: "2", NATIVE: "STOP", PEER: "0"}[actor], {}

        self.ask.side_effect = choose
        chosen = self.request(CHOOSE, args)
        self.assertEqual(live["version"], args["version"])
        self.assertEqual(live["controller"], LEAD)
        self.assertNotIn("token", live)
        self.assertTrue({LEAD, PEER, NATIVE}.issubset({event["actor"] for event in live["events"]}))
        self.assertEqual(chosen, dict(run=self.run, actor=LEAD, version=args["version"], index=2, reviews=[
            dict(actor=NATIVE, status="abstained"), dict(actor=PEER, status="selected", index=0)]))
        self.assertCountEqual([entry.args[0] for entry in self.ask.call_args_list], [LEAD, NATIVE, PEER])
        for entry in self.ask.call_args_list:
            actor, spec, prompt = entry.args
            self.assertEqual(spec, PROVIDERS[actor])
            self.assertEqual(json.loads(prompt[prompt.index("{"):]),
                             dict(goal=args["goal"], labels={"0": "Introduction", "2": "Next chapter"}))
            for excluded in (self.run, args["token"], args["epoch"], "https://", "Private"):
                self.assertNotIn(excluded, prompt)
        self.request(CHOOSE, args, 400)
        self.assertEqual(self.ask.call_count, 3)
        approval = dict(version=args["version"], token=args["token"])
        self.browse("follow", 400, actor=PEER, index=0, **approval)
        self.browse("follow", 400, actor=LEAD, index=0, **approval)
        self.fetch.assert_called_once_with(HOME, control=ANY)
        result = self.browse("follow", actor=LEAD, index=2, **approval)
        self.assertEqual(result["page"]["url"], NEXT)

    def test_invalid_and_unavailable_reviewers_do_not_override_owner(self):
        args = dict(self.selection(self.grant()), reviewers=[PEER, NATIVE], native_consent=True)

        def choose(actor, spec, prompt):
            if actor == NATIVE:
                raise OSError("private detail")
            return "Test", "mock", "1" if actor == PEER else "2", {}

        self.ask.side_effect = choose
        chosen = self.request(CHOOSE, args)
        self.assertEqual(chosen["index"], 2)
        self.assertEqual(chosen["reviews"], [dict(actor=PEER, status="invalid"),
                                             dict(actor=NATIVE, status="unavailable")])
        self.fetch.assert_called_once_with(HOME, control=ANY)

    def test_owner_abstention_never_falls_back_to_a_peer(self):
        args = dict(self.selection(self.grant()), reviewers=[PEER])
        started = threading.Barrier(2, timeout=2)

        def choose(actor, spec, prompt):
            started.wait()
            return "Test", "mock", "STOP" if actor == LEAD else "0", {}

        self.ask.side_effect = choose
        self.request(CHOOSE, args, 400)
        self.assertEqual(self.ask.call_count, 2)
        for actor in (LEAD, PEER):
            self.browse("follow", 400, actor=actor, index=0, version=args["version"], token=args["token"])
        self.fetch.assert_called_once_with(HOME, control=ANY)

    def test_slow_review_does_not_block_the_owner_or_change_their_selection(self):
        args = dict(self.selection(self.grant()), reviewers=[PEER, NATIVE], native_consent=True)
        started = threading.Barrier(3, timeout=2)
        release, finished = threading.Event(), threading.Event()

        def choose(actor, spec, prompt):
            started.wait()
            if actor == NATIVE:
                release.wait(3)
                finished.set()
            return "Test", "mock", "2" if actor == LEAD else "0", {}

        self.ask.side_effect = choose
        with patch.object(app, "BROWSER_REVIEW_SECONDS", 0.15):
            try:
                chosen = self.request(CHOOSE, args)
                self.assertFalse(finished.is_set())
                self.assertEqual(chosen["reviews"], [dict(actor=PEER, status="selected", index=0),
                                                     dict(actor=NATIVE, status="timeout")])
                self.assertEqual(chosen["index"], 2)
            finally:
                release.set()
            self.assertTrue(finished.wait(2))
        approval = dict(actor=LEAD, version=args["version"], token=args["token"])
        self.browse("follow", 400, index=0, **approval)
        self.browse("follow", index=2, **approval)
        self.assertEqual(self.fetch.call_args_list, [call(HOME, control=ANY), call(NEXT, automated=True, control=ANY)])

    def test_connection_change_after_review_invalidates_pending_open(self):
        args = self.selection(self.grant())
        choice = self.request(CHOOSE, args)
        self.srv.history_nonce = "synthetic-new-workspace"
        self.browse("follow", 400, token=args["token"], **choice)
        self.assertIsNone(self.browse("status")["controller"])
        self.fetch.assert_called_once_with(HOME, control=ANY)

    def test_connection_change_during_choice(self):
        args = self.selection(self.grant())

        def change(*_):
            self.srv.providers = {k: v for k, v in PROVIDERS.items() if k != LEAD}
            return "Test", "mock", "2", {}

        self.ask.side_effect = change
        self.request(CHOOSE, args, 400)
        self.ask.assert_called_once()
        self.fetch.assert_called_once_with(HOME, control=ANY)
        self.assertIsNone(self.browse("status")["controller"])

    def test_stop_between_progress_and_dispatch_cancels_old_advisor(self):
        args = dict(self.selection(self.grant()), reviewers=[PEER])
        original = self.srv.browser_sessions.progress
        fresh = {}
        def pause(data, members, person, label):
            valid = original(data, members, person, label)
            if person == PEER and valid and label == "Checking link labels":
                stopped = self.browse("stop")
                reset = self.browse("reset", version=stopped["version"])
                fresh.update(self.browse("claim", version=reset["version"], member=LEAD))
            return valid
        with patch.object(self.srv.browser_sessions, "progress", pause):
            self.request(CHOOSE, args, 400)
        self.assertTrue(fresh)
        self.assertNotIn(PEER, [c.args[0] for c in self.ask.call_args_list])
        self.assertEqual(self.request(CHOOSE, self.selection(fresh))["index"], 2)

    def test_completed_reader_call_is_not_reported_uncertain(self):
        args = self.selection(self.grant())
        self.request(CHOOSE, args)
        self.assertFalse(self.browse("stop").get("delivery_uncertain"))

    def test_stop_while_waiting_for_a_suggestion(self):
        args = self.selection(self.grant())

        def stop(*_):
            # A second real request arrives before the first handler gets its answer.
            self.browse("stop")
            return "Test", "mock", "2", {}

        self.ask.side_effect = stop
        self.request(CHOOSE, args, 400)
        status = self.browse("status")
        self.assertTrue(status["stopped"])
        self.assertTrue(status["delivery_uncertain"])
        self.assertTrue(any(row["actor"] == LEAD and "Delivery uncertain" in row["label"]
                            for row in status["events"]))
        self.assertNotIn(args["token"], json.dumps(status["events"]))
        self.assertIsNone(status["controller"])
        self.assertEqual(status["page"]["url"], HOME)
        self.ask.assert_called_once()
        self.fetch.assert_called_once_with(HOME, control=ANY)


if __name__ == "__main__":
    unittest.main()
