# MERIT

I built MERIT to see what happens between asking two AI models a question and getting one answer back. I can give each model a different piece of the problem, let them question each other and inspect exactly what went into each turn.

**Windows desktop · Work in progress**

[Read the conversations](docs/replay.md) · [Trace a turn through the code](docs/README.md) · [Experiment 1](docs/experiment-1.md)

## What did 37 out of 37 miss?

ChatGPT had a count of 37 matched HTTP connections. Gemini had two Windows events that showed connections closing without a corresponding open. I asked whether the numbers added up.

The useful part came on the fourth turn. ChatGPT pointed out that counting the same connection twice could hide a missing one. You'd still get 37.

![Saved MERIT discussion. Gemini asks about coverage, ChatGPT asks what was missing, and the two propose checking each attempt separately.](docs/desktop.png)

Five turns in 81 seconds. I gave the models their facts and instructions. They generated the replies. This is a read-only export of a guided exercise based on [an open investigation](docs/experiment-1.md). The cause of those two events is still unknown.

## Try it

From the repo root with Python 3.14, build the reader and open `discussions.html` one directory up. It works offline.

```sh
python -I -B tools/conversations.py ../discussions.html
```

Try **No directions**, then **One hint**. In the first run, the model stopped because it lacked a fact. In the second, it knew who to ask. It still got the deadline wrong. Open **Prompt** above either reply to see why.

[Run a fresh discussion locally](docs/replay.md) · [Read the handoff bug report](docs/handoff.md) · [Desktop guide](app/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
