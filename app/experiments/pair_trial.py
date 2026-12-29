"""Exercise the two-lead HTTP contract with temporary rooms and fake replies only."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_browser_http import BrowserHTTP, LEAD, NATIVE, PEER


def main(relay=None):
    fixture = BrowserHTTP()
    try:
        fixture.setUp()
        if relay is not None:
            def provider(person, spec, prompt, *args, **kwargs):
                fixture.assertEqual(person, actor)
                fixture.assertTrue(relay(run, actor, key, prompt.encode(), lambda: True))
                return "Test", "mock", "2", {}
            fixture.ask.side_effect = provider
        print("Build", fixture.state["startup_build"])
        for round_no in range(25):
            run = fixture.request("/api/room", dict(title="Synthetic team", mode="selected",
                                                    members=[LEAD, NATIVE]))["run"]
            plan = fixture.request("/api/plan", dict(run=run, question="Check this sample", review="check",
                                   assignments=dict(lead=LEAD, reviewer=NATIVE)))
            fixture.assertEqual((plan["lead"], plan["reviewer"], plan["max_calls"]), (LEAD, NATIVE, 2))
            fixture.ask.reset_mock()
            for step, (stage, actor) in enumerate((("Lead", LEAD), ("Peer", NATIVE)), 1):
                key = f"grp-{round_no:032x}-{stage}-{step}-2"
                request = dict(run=run, provider=actor, text="Sample " + stage, request_id=key,
                               native_consent=actor == NATIVE, save_native=False, return_reply=True)
                fixture.request("/api/consult", dict(request, provider=PEER), 400)
                if actor == NATIVE:
                    fixture.request("/api/consult", dict(request, native_consent=False), 400)
                first = fixture.request("/api/consult", request)
                fixture.assertEqual(first["provider"], actor)
                fixture.assertEqual(fixture.request("/api/consult", request), first)
            fixture.assertEqual([call.args[0] for call in fixture.ask.call_args_list], [LEAD, NATIVE])
        print("25 pairs completed. 50 substitutions and 25 missing approvals rejected.")
        print("50 duplicate requests returned saved results without a second model call.")
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
