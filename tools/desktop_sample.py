"""Open a temporary desktop journal with seven scripted turns. No client calls."""
from contextlib import contextmanager
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo
from test_live_dialogue import DesktopDialogue
from review_demo import DemoHandler


class Sample(DemoHandler):
    def handle_app(self, write):
        if write:
            self.close_connection = True
            # Drain bounded request bodies so Windows can deliver the refusal.
            size = self.headers.get("Content-Length", "0")
            if (not self.headers.get("Transfer-Encoding") and size.isascii()
                    and size.isdigit() and len(size) <= 6 and 0 < int(size) <= 128000):
                self.rfile.read(int(size))
            return self.reply({"error": "Read-only sample."}, 403)
        return super().handle_app(write)


@contextmanager
def sample():
    lab = DesktopDialogue()
    try:
        lab.setUp()
        lab.req("/api/rename", dict(run=lab.rid, title="Scratchpad"))
        lab.req("/api/rename", dict(run=lab.run, title="Seven turns | Replay"))
        room = demo.discussion()
        lab.plan.update(goal=room.goal, task=demo.TASK, a=room._brief["A"], b=room._brief["B"],
                        limit=room.limit, require_followup=True)
        lab.answers = list(demo.REPLIES)
        result = lab.start()
        for _ in demo.REPLIES:
            result = lab.step(result)
        lab.assertEqual(result["state"], "candidate")
        lab.assertEqual(result["links"], [[2, 3], [4, 5], [1, 6]])
        lab.assertEqual(lab.calls[4][1], demo.TASK)
        # A separate scripted chat lets readers compare the ordinary chat and
        # the raw prompts saved by the seven-turn discussion in the sidebar.
        chat = lab.req("/api/room", dict(mode="selected", members=lab.keys[:2],
                                       title="Reading age | Offline sample"))["run"]
        pairs = (
            ("A reading arrived at second 140. It expires after 90 seconds. Is it stale?",
             "When did the sensor take the reading? A duplicate can arrive long after the original sample."),
            ("It was sampled at second 61. The message at 140 was a duplicate.",
             "**It has 11 seconds left.** The deadline is second 151.\n\n"
             "Age at delivery    `140 - 61 = 79 s`\nTime remaining    `90 - 79 = 11 s`\n\n"
             "Starting the clock at delivery would keep the reading fresh until second 230, "
             "79 seconds past the deadline.")
        )
        for question, answer in pairs:
            lab.answers = [answer]
            lab.req("/api/consult", dict(run=chat, provider=lab.keys[0],
                                        request_id=str(uuid4()), text=question))
        lab.srv.RequestHandlerClass = Sample
        yield lab.srv.origin + "/#" + chat
    finally:
        lab.doCleanups()


if __name__ == "__main__":
    with sample() as url:
        print("Read-only sample. Open in a fresh browser profile.", url, flush=True)
        input("Close the sample tab, then press Enter to discard the temporary journal. ")
