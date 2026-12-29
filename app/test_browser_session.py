"""Deterministic reader and clock. No network, browser or real provider."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
import unittest

import browser_session as browser


BASE = "https://docs.example/"
NEXT = BASE+"two"
CROSS = "https://other.example/three"


class BrowserSessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.api = browser.BrowserSessions(lambda: self.now)
        self.members = {"first","second","third"}
        self.calls = []
        self.destinations = [NEXT, CROSS, BASE+"a?q=1", BASE+"b#frag"]

    def fetch(self, url, *, automated=False):
        self.calls.append((url,automated))
        return {"url":url, "title":"Example", "text":"Example body",
                "links":[{"url":address,"title":"Read more"} for address in self.destinations]}

    def owner(self, action="status", run="r", fetch=None, **kwargs):
        data = dict(run=run,action=action,**kwargs)
        if action != "status" and "version" not in data:
            data["version"] = self.owner(run=run)["version"]
        return self.api.handle(data,self.members,fetch or self.fetch)

    def test_claim_dispatch_once_per_approved_participant(self):
        grant = self.grant()
        data = dict(run="r", actor="first", version=grant["version"], token=grant["token"],
                    reviewers=["second"])
        def claim(person, args=data):
            return self.api.claim_dispatch(args, self.members, person)
        self.assertFalse(claim("first"))
        def choose(labels):
            self.assertFalse(claim("third", dict(data, reviewers=["third"])))
            self.assertFalse(claim("second", dict(data, token="other")))
            with ThreadPoolExecutor(4) as pool:
                self.assertEqual(sum(pool.map(claim, ["second"] * 8)), 1)
            self.assertTrue(claim("first"))
            return "0"
        self.api.choose(data, self.members, choose)
        self.assertFalse(claim("first"))

    def test_claim_dispatch_closed_on_error_or_expiry(self):
        grant = self.grant()
        args = dict(run="r", actor="first", version=grant["version"], token=grant["token"])
        def fail(labels):
            raise ValueError("No answer")
        with self.assertRaisesRegex(ValueError, "No answer"):
            self.api.choose(args, self.members, fail)
        self.assertFalse(self.api.claim_dispatch(args, self.members, "first"))
        self.owner("release")
        grant = self.owner("claim", member="first")
        args.update(version=grant["version"], token=grant["token"])
        def expire(labels):
            self.now += 61
            self.assertFalse(self.api.claim_dispatch(args, self.members, "first"))
            return "0"
        with self.assertRaises(ValueError):
            self.api.choose(args, self.members, expire)

    def grant(self):
        self.owner("open", url=BASE)
        return self.owner("claim", member="first")

    def follow(self, grant, fetch=None, **kwargs):
        data = dict(run="r",action="follow",version=grant["version"],index=0,
                    actor=grant["controller"],token=grant["token"])
        data.update(kwargs)
        return self.api.act(data,self.members, fetch or self.fetch,actor=data["actor"],token=data["token"])

    def test_single_use_lease_no_token_in_status_snapshots_or_events(self):
        grant = self.grant()
        self.assertEqual(grant["remaining"],60)
        self.assertEqual(grant["controller"],"first")
        status = self.owner()
        self.assertNotIn("token",status)
        self.assertNotIn(grant["token"],json.dumps(status))
        self.assertNotIn("docs.example",json.dumps(status["events"]))
        self.assertNotIn("Example body",json.dumps(status["events"]))
        status["page"]["links"][0]["url"] = CROSS
        status["events"].clear()
        result = self.follow(grant)
        self.assertEqual(result["page"]["url"],NEXT)
        self.assertEqual(self.calls,[(BASE,False),(NEXT,True)])
        self.assertEqual(result["events"][-1]["actor"],"first")
        self.assertIsNone(result["controller"])
        with self.assertRaises(ValueError):
            self.follow(grant, version=result["version"])
        self.assertEqual(len(self.calls),2)

    def test_only_indexed_same_origin_no_query_or_fragment(self):
        self.destinations.extend([BASE+"?", BASE+"#", "http://docs.example/",
                           "https://docs.example:8800/", "https://docs.example:443/page",
                           "https://docs.example@other.example/path", "https://user@docs.example/",
                           "https://docs.example/noncanonical path", "https://example[", "/relative"])
        grant=self.grant()
        self.assertEqual(grant["eligible"], [0,8])
        for ix in [1,2,3,4,5,6,7,9,10,11,12,13,-1,99,True,False,1.0,"0",None]:
            with self.subTest(index=ix), self.assertRaises(ValueError):
                self.follow(grant,index=ix)
        self.assertEqual(len(self.calls),1)
        self.owner("release")
        self.assertEqual(self.owner("follow",index=1)["page"]["url"],CROSS)
        self.assertEqual(self.calls[-1],(CROSS,False))
        self.assertEqual(self.owner("back")["page"]["url"],BASE)
        self.destinations = [CROSS]
        self.owner("reload")
        with self.assertRaisesRegex(ValueError,"no eligible"):
            self.owner("claim",member="first")

    def test_wrong_actor_token_version_and_authority(self):
        grant=self.grant()
        for override in (dict(actor="second"),dict(actor=None),dict(token=""),
                         dict(token=None),dict(token="ü"),dict(run="other"),
                         dict(url=CROSS),dict(action="open"),dict(action="delegate",child="second"),
                         dict(action="reset"),dict(action="status"),dict(version=True),
                         dict(version=grant["version"]-1)):
            with self.assertRaises(ValueError):
                self.follow(grant,**override)
        with self.assertRaises(ValueError):
            self.owner("follow",index=0,actor="first")
        with self.assertRaises(ValueError):
            self.owner("follow",index=0,token=grant["token"])
        with self.assertRaises(ValueError):
            self.owner("follow",index=0)
        with self.assertRaises(ValueError):
            self.owner("claim",member="second")
        self.assertIsNone(self.owner(run="other")["page"])
        self.assertEqual(len(self.calls),1)
        self.follow(grant)

    def test_delegation_is_approved_bounded_and_not_recursive(self):
        grant = self.grant()
        self.now += 49
        for child in ("first","outsider",None):
            with self.assertRaises(ValueError):
                self.owner("delegate",child=child)
        child=self.owner("delegate",child="second")
        self.assertEqual(child["remaining"],11)
        self.assertNotEqual(grant["token"],child["token"])
        with self.assertRaises(ValueError):
            self.owner("delegate",child="third")
        with self.assertRaises(ValueError):
            self.follow(grant,version=child["version"])
        with self.assertRaises(ValueError):
            self.follow(child,token=grant["token"])
        self.assertEqual(self.follow(child)["events"][-1]["actor"],"second")

    def test_revocation_expiry_and_membership_changes(self):
        for change in ("release","expired","first","second"):
            with self.subTest(change=change):
                self.members.update(["first","second"])
                self.grant()
                child=self.owner("delegate",child="second")
                if change=="release":
                    with self.assertRaises(ValueError):
                        self.owner("release", version=-1)
                    self.assertEqual(self.owner()["controller"],"second")
                    self.owner("release", version=child["version"])
                elif change=="expired":
                    self.now+=60
                else:
                    self.members.remove(change)
                with self.assertRaises(ValueError):
                    self.follow(child)
                self.assertIsNone(self.owner()["controller"])
                self.assertEqual(self.owner()["page"]["url"],BASE)
        self.assertFalse(any(automatic for _,automatic in self.calls))
        with self.assertRaises(ValueError):
            self.owner("claim", member="outsider")

    def test_cancelled_cleanup_cannot_release_a_new_writer(self):
        for fail in (True, False):
            old=self.grant()
            def interrupted(url, *, automated):
                self.owner("stop")
                self.owner("reset")
                self.owner("claim", member="second")
                if fail:
                    raise ValueError("connection closed")
                return self.fetch(url,automated=automated)
            with self.assertRaises(ValueError):
                self.follow(old, interrupted)
            self.assertEqual(self.owner()["controller"],"second")
            self.assertEqual(self.owner()["page"]["url"],BASE)
            self.owner("close")

    def test_single_writer_while_busy_stop_close_or_release_discard_late_result(self):
        for control in ("stop","close","release","expire","removed"):
            with self.subTest(control=control):
                self.members.add("first")
                grant=self.grant()
                entered,finish=Event(),Event()
                def delayed(url, *, automated):
                    entered.set()
                    if not finish.wait(5):
                        raise AssertionError("Control was blocked by a reader")
                    return self.fetch(url,automated=automated)
                with ThreadPoolExecutor(1) as pool:
                    pending=pool.submit(self.follow,grant,delayed)
                    try:
                        self.assertTrue(entered.wait(3))
                        self.assertTrue(self.owner()["busy"])
                        self.assertEqual(self.owner("open",run="other",url=CROSS)["page"]["url"],CROSS)
                        with self.assertRaises(ValueError):
                            self.follow(grant,version=self.owner()["version"])
                        if control=="expire":
                            self.now+=61
                        elif control=="removed":
                            self.members.remove("first")
                        else:
                            self.owner(control, version=grant["version"] if control=="release" else 0)
                        if control=="close":
                            self.assertIsNone(self.owner()["page"])
                            self.owner("open",url=BASE)
                        if control=="stop":
                            self.assertTrue(self.owner()["stopped"])
                            with self.assertRaises(ValueError):
                                self.owner("open",url=CROSS)
                            self.owner("reset")
                    finally:
                        finish.set()
                    with self.assertRaisesRegex(ValueError,"cancelled"):
                        pending.result(timeout=3)
                self.assertFalse(self.owner()["busy"])
                self.assertIsNone(self.owner()["controller"])
                self.assertEqual(self.owner()["page"]["url"],BASE)

    def test_bad_response_redirect_and_failure_preserve_page_and_consume_grant(self):
        def failure(url, *, automated):
            raise ValueError("synthetic private detail")
        for reader in (failure, lambda url,**kw: self.fetch(CROSS),
                       lambda url,**kw: dict(url=url,links=[{}])):
            grant=self.grant()
            with self.assertRaises(ValueError):
                self.follow(grant, reader)
            status=self.owner()
            self.assertFalse(status["busy"])
            self.assertIsNone(status["controller"])
            self.assertEqual(status["page"]["url"],BASE)
            self.assertNotIn("private detail",json.dumps(status))
            with self.assertRaises(ValueError):
                self.follow(grant,version=status["version"])

    def test_history_is_bounded_back_and_forward_do_not_refetch(self):
        for i in range(20):
            self.owner("open",url=BASE+str(i))
        self.assertEqual(len(self.owner()["events"]),browser.MAX_EVENTS)
        for _ in range(browser.MAX_HISTORY-1):
            self.owner("back")
        start=self.owner()
        self.assertFalse(start["canBack"])
        self.assertTrue(start["canForward"])
        with self.assertRaises(ValueError):
            self.owner("back")
        self.owner("forward")
        self.assertEqual(len(self.calls),20)
        with self.assertRaises(ValueError):
            self.owner("reload",version=start["version"])
        self.owner("reload")
        self.assertTrue(self.owner()["canForward"])
        self.assertFalse(self.owner("open",url=BASE)["canForward"])
        with self.assertRaises(ValueError):
            self.owner("forward")
        before=self.owner()["version"]
        self.now+=browser.IDLE
        self.assertIsNone(self.owner()["page"])
        self.owner("open",url=CROSS)
        with self.assertRaises(ValueError):
            self.owner("open",url=BASE,version=before)


if __name__=="__main__":
    unittest.main()
