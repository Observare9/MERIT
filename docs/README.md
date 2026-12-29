# Follow a turn through MERIT

For the [three-way discussion](open-floor.md), start with the `Circle` class in [live_dialogue.py](../app/live_dialogue.py). Follow the proposal through the two votes in [the desktop tests](../app/test_live_dialogue.py).

For a separate two-peer example, start in [the scripted routing test](../tools/demo.py). Put a breakpoint on `room.reserve()`. Each pass gives one participant permission to speak. Step over `room.deliver()` and see which question is still waiting.

![Peers A and B exchange questions through MERIT. C receives only the approved task and returns one result. Stop cancels the open turn.](route.svg)

| Where to look | What to check |
| --- | --- |
| [Turn routing](../app/live_dialogue.py) | Who has the next turn? What happens to an outstanding turn on Stop? |
| [Thread checks](../app/thread_check.py) | Which earlier request does each answer resolve? |
| [Desktop discussion](../app/web/discussion.js) | How does the user follow the exchange? |
| [Task boundaries](../app/assignment_envelope.py) | Which inputs may the worker see? |
| [Deliverables](../app/assignment_delivery.py) | What comes back for review? |
| [Crash recovery](../app/test_crash_recovery.py) | What survives an interrupted run? |
| [Windows observer](../app/experiments/win_trace.py) | Does Windows agree with the app's account of its traffic? |

## Follow the evidence

- [Read the recorded discussions](replay.md) and inspect the input to each turn.
- [Trace the missing question](handoff.md) from a plausible screen to an incomplete prompt.
- [Measure the router](timing.md) separately from inference.

## Three useful places to start

- **Run an example.** [Demo tests](../tools/test_demo.py) cover the script and its failure cases. The example uses invented times. [Sentinel](https://github.com/Observare9/sentinel) is a separate project.
- **Change the desktop.** Read the [architecture](../app/ARCHITECTURE.md), then the [engineering guide](../app/ENGINEERING.md). Run desktop commands from `app/`. The desktop loads adjacent Python modules and web assets by path. Keep those paths stable when moving files.
- **Investigate a failure.** Begin with [Experiment 1](experiment-1.md). The [lab notebook](../app/experiments/OUTBOUND.md) includes historical runs on other builds. Old fingerprints and measurements apply only to those runs.

The [desktop manual](../app/README.md) covers optional integrations, some of which can use signed-in clients or billable services. The walkthrough needs none of them.
