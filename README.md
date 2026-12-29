# MERIT

I built MERIT so I could put two AI models on the same problem and see exactly what they asked each other. Either one can hand a third model a single task. I choose the participants, set a turn limit and can stop the discussion mid-reply.

**Windows desktop · Work in progress**

[See the desktop](docs/replay.md) · [Follow a turn](docs/README.md) · [Read the bug report](docs/handoff.md) · [Experiment 1](docs/experiment-1.md)

## Eleven seconds left

A sensor reading arrives at second 140. It expires after 90 seconds. When should the monitor flag it?

The first thing I want the second model to ask is *when did the sensor take the reading?* In this example it was second 61. The message at 140 was a duplicate. Start the clock on delivery and you give a stale reading another 79 seconds.

```sh
python -I -B tools/demo.py
```

Run from the repo root with Python 3.14. No install, account or network needed. Expect a deadline of **151**, then two failure cases, **unresolved** and **stopped**.

![Seven scripted turns in the MERIT discussion panel. B asks for the sample time. C gets one calculation. A reports a deadline of 151.](docs/discussion.gif)

[Read the seven turns or step through each prompt](docs/replay.md). The example uses invented times inspired by [Sentinel](https://github.com/Observare9/sentinel). MERIT routes the turns and checks which request each reply closes. The script supplies the words and the arithmetic.

## What I'm checking

- **Did the question survive the handoff?** The screen showed the question even when the peers only got an ID. [How I caught it and what changed](docs/handoff.md).
- **What happens after Stop?** In one local Qwen run I matched all 37 HTTP connections. Two Windows close events still have no matching open. [See the counts and the next test](docs/experiment-1.md).

[Routing timings](docs/timing.md) · [Desktop guide](app/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
