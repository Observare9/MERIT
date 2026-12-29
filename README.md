# MERIT

I kept asking three models to talk to each other and getting three answers addressed to me.

MERIT is a Windows desktop app I built to put them in the same conversation. In **Open floor**, one model can question another, ask a third to check a detail, or object to a proposed answer. Expand **Prompt and raw reply** under any turn to see what MERIT actually sent.

**Work in progress** · [Desktop setup](app/README.md) · [Code map](docs/README.md)

## Why require an echo?

A space station hears its own distress call twelve minutes before the crew sends it. Both clocks are accurate. How?

[Watch the discussion (2:00, silent MP4)](docs/open-floor.mp4?raw=true) · [Read the seven replies](docs/open-floor.md) · [See how turns work](app/live_dialogue.py)

[![Open the two-minute recording. Gemini asks Claude about an echo. ChatGPT questions whether an echo is necessary, and Claude revises its answer.](docs/open-floor.png)](docs/open-floor.mp4?raw=true)

At **1:06**, ChatGPT asks why the signal has to bounce off anything. Claude drops the echo. Gemini works the simpler explanation into proposal #6. The last two replies spell out what would rule it out.

The group got one question. The video runs at normal speed from team selection through all seven live replies.

## Try it offline

From the repo root, run this with Python 3.14. It builds a reader with nine saved discussions. You don't need an account or a model installed.

```sh
python -I -B tools/conversations.py ../discussions.html
```

Open `discussions.html` one directory up. Pick **One hint**. A sensor sampled at second 61 and a duplicate arrived at second 140. The reading expires after 90 seconds. Both participants gave the same wrong deadline, **230**. The reading actually expires at **151**.

Did the operator ever get the original sample time? Open **Prompt** above its reply to check. [Compare all five attempts](docs/replay.md).

## What did 37 out of 37 miss?

All 37 HTTP connections matched in [a Windows test](docs/experiment-1.md). Windows also logged two closes. I couldn't find a matching open for either one.

I gave ChatGPT the count and Gemini the two unexplained events. On the [fourth turn](docs/replay.md), ChatGPT pointed out that counting one connection twice could hide a missing one. The count would still be 37. I haven't explained the two closes yet.

[The missing question bug](docs/handoff.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
