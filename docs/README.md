# Where to start in the code

## Follow the vote in the video

Start at [message #6](open-floor.md). Gemini has proposed an answer. How does MERIT know that the two votes came from different models?

In [live_dialogue.py](../app/live_dialogue.py), find `class Circle`. The proposal carries a message number. `_options()` ties each vote to that number. `_choose()` leaves out participants who have already voted. If someone objects, the group can try again.

Now read `test_interjection_while_voting_discards_stale_vote` in [the desktop tests](../app/test_live_dialogue.py). If you change the question while a vote is in flight, the old reply stays on record and loses its vote.

## Follow a task to a specialist

[The seven-turn test](../tools/demo.py) uses fixed replies. Put a breakpoint on `room.reserve()`, step over `room.deliver()` and inspect `room.waiting()`. On turn five, the specialist should see just the arithmetic question. Both peers need the question and the answer afterward. [An earlier build lost the question](handoff.md).

![Peers A and B exchange questions through MERIT. C receives only the approved task and returns one result. Stop cancels the open turn.](route.svg)

| If you're checking… | Start here |
| --- | --- |
| Which question a reply answers | [Thread checks](../app/thread_check.py) |
| How each turn appears in chat | [Desktop discussion](../app/web/discussion.js) |
| What the worker receives | [Assignment inputs](../app/assignment_envelope.py) |
| What comes back for review | [Patch delivery](../app/assignment_delivery.py) |
| What survives a restart | [Crash recovery tests](../app/test_crash_recovery.py) |
| Whether Windows saw the traffic MERIT counted | [Experiment 1](experiment-1.md) and [Windows observer](../app/experiments/win_trace.py) |

## Run it yourself

The [saved discussions](replay.md) and [routing benchmark](timing.md) run offline. The [desktop guide](../app/README.md) covers live connections, including those that can incur charges. Run desktop commands from `app/`.

For changes to the app, see [the engineering guide](../app/ENGINEERING.md). The [lab notebook](../app/experiments/OUTBOUND.md) records older builds. Each measurement belongs to the build that produced it.
