"""Replay a Sentinel timing question through MERIT's desktop discussion router."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from live_dialogue import Dialogue


TASK = "Add 90 seconds to second 61. Return the deadline in seconds."
REPLIES = (
    "ASK: A reading came in at second 140. When does it expire?",
    "ASK: When was it sampled?",
    "ANSWER: At second 61. This was a duplicate.",
    "DELEGATE: task",
    "151 seconds",
    "ANSWER: It expires at second 151, eleven seconds after delivery.",
    "FINAL: The duplicate at 140 leaves the original deadline at 151.",
)


def discussion():
    return Dialogue("Find the expiry time of a sensor reading.",
                    "You have the delivery log.", "Use a 90-second limit.",
                    limit=7, require_followup=True, specialist=TASK)


def replay():
    room = discussion()
    for reply in REPLIES:
        turn = room.reserve()
        if turn.speaker == "C" and turn.prompt != TASK:
            raise RuntimeError("The specialist prompt changed.")
        room.deliver(turn, reply)
        links = room.audit()
    if room.state != "candidate" or room.waiting() or links != [[2, 3], [4, 5], [1, 6]]:
        raise RuntimeError("Expected a proposal with three resolved requests.")
    return room.messages


def check_rejection(stop):
    room = discussion()
    room.deliver(room.reserve(), REPLIES[0])
    pending = room.reserve()
    if stop:
        room.stop()
    # The same peer either skips the required question or replies after Stop.
    try:
        room.deliver(pending, REPLIES[1] if stop else "ANSWER: Second 230.")
    except ValueError:
        if (room.state == ("stopped" if stop else "unresolved")
                and len(room.messages) == 1 and room.waiting() == [1] and not room.audit()):
            return room.state
        raise
    raise RuntimeError("The router accepted an unexpected reply.")


def main():
    print("MERIT | Scripted replies, real discussion routing. No model calls.")
    print("A and B are peers. C gets one arithmetic task.\n")
    for msg in replay():
        text = TASK if msg.kind == "DELEGATE" else msg.text
        parent = f" (reply to {msg.parent})" if msg.kind in ("ANSWER", "RESULT") else ""
        print(f"{msg.number}  {msg.speaker} -> {msg.recipient:<4}  {msg.kind:<8}  {text}{parent}")
    print("\nMERIT checked who answered whom. The example supplies the arithmetic.")
    print("Skip the required follow-up and guess 230  ->", check_rejection(False))
    print("Press Stop before the follow-up arrives    ->", check_rejection(True))


if __name__ == "__main__":
    main()
