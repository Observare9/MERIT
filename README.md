# MERIT

MERIT is a desktop app for working through a question with several AI models. You can follow the conversation, see who took an assignment and stop the run while a reply is still on the way.

**Work in progress** on Windows. [Walk through the code](docs/README.md) or [see what I'm testing](docs/experiment-1.md).

## Eleven seconds left

I used a problem from [Sentinel](https://github.com/Observare9/sentinel) to exercise the discussion code. A sensor reading arrives at second 140. Readings expire after 90 seconds. When does this one expire?

If you said 230, you made the same assumption I wanted to catch. The message was a duplicate. The sensor took the reading at second 61.

```sh
python -I -B tools/demo.py
```

Run that from the repo root with Python 3.14. It needs no account, packages or network connection.

Two peers work out which timestamp matters. One hands a third participant a single calculation. You can read all seven turns in the terminal.

| Try it | What MERIT does |
| --- | --- |
| Ask for the sample time first | Links the three replies to their requests and returns a proposal for second **151**. |
| Skip the required follow-up | Leaves the question **unresolved**. |
| Press Stop before the reply arrives | Keeps the run **stopped** and discards the late reply. |

The [example](tools/demo.py) supplies the lines. The [desktop router](app/live_dialogue.py) decides which moves are legal. It can flag a skipped question. It can't tell you whether the answer is true.

## On the bench

When I press Stop, I want to know what already left the machine, what got saved and what a retry could send again. A client can report success even after its response was cut short. MERIT keeps those outcomes separate.

The latest [Windows investigation](docs/experiment-1.md) still has two unexplained connection closes. That's where I'm picking up next.

[Desktop guide](app/README.md) / [Contributing](CONTRIBUTING.md) / [Security](SECURITY.md)
