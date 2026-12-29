# MERIT

I built MERIT so I could put several AI models in one chat and see what made one of them change its mind. In Open floor, I can expand any reply to see the exact prompt MERIT sent.

**Windows desktop · Work in progress**

## Why require an echo?

A space station hears its own distress call twelve minutes before the crew sends it. Both clocks are accurate. How?

[Watch the discussion (2:00, silent MP4)](docs/open-floor.mp4?raw=true) · [Read the seven replies](docs/open-floor.md) · [See how turns work](app/live_dialogue.py)

[![Open the two-minute recording. Gemini asks Claude about an echo. ChatGPT questions whether an echo is necessary, and Claude revises its answer.](docs/open-floor.png)](docs/open-floor.mp4?raw=true)

At **1:06**, ChatGPT asks why the signal needs to bounce off anything. Claude drops the echo. Gemini takes that correction into the proposal, and the other two check it.

One prompt started the discussion. The recording runs at normal speed from team selection through the final vote. All seven replies came back live.

## What did 37 out of 37 miss?

In a separate [Windows experiment](docs/experiment-1.md), MERIT matched all 37 HTTP connections. Windows also reported two closes with no matching open.

I gave ChatGPT the count and Gemini the two unexplained events. On the [fourth turn](docs/replay.md), ChatGPT pointed out that one duplicate could hide one missing connection. The total would still come out to 37. The two closes are still unexplained.

## Inspect a conversation offline

The reader includes the Windows exercise and two shorter runs. With Python 3.14, run this from the repo root and open the resulting HTML file one directory up.

```sh
python -I -B tools/conversations.py ../discussions.html
```

Try **No directions**, then **One hint**. In the first run, the model stopped because it lacked a fact. In the second, it knew who to ask. It still got the deadline wrong. Open **Prompt** above either reply to see why.

[Trace a turn through the code](docs/README.md) · [Read the handoff bug report](docs/handoff.md) · [Desktop guide](app/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
