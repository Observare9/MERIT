# Try MERIT without a model account

![MERIT in dark mode with a scripted chat about a duplicate sensor reading and 11 seconds remaining. The sidebar also contains the seven-turn discussion.](desktop.png)

The Windows desktop web interface, rendered in Edge with a temporary journal. The chat above is a separate, two-question example. The names in the model picker identify test slots. Both chats use scripted replies.

## See what each participant got

From the repo root, use Python 3.14 to make a standalone page outside the checkout.

```sh
python -I -B tools/replay_ui.py ../MERIT-replay.html
```

Open the new file. Click **Next turn** until turn 5, then **Read C's prompt**. Compare it with B's prompt on turn 6. C gets one arithmetic problem. B sees the task in context, including the reply. Back and Replay revisit the same example. The generator refuses to overwrite an existing file.

The [generator](../tools/replay_ui.py) runs the [Python router](../app/live_dialogue.py), then embeds the seven results, prompts and [desktop panel code](../app/web/discussion.js) in the page. The notes, controls and compact layout are specific to this replay. The [animation](discussion.gif) shows its seven frames. Playback speed is illustrative. You're looking at router inputs, before any provider-specific formatting.

## Transcript

| Turn | Route | What was said |
| --- | --- | --- |
| 1 | A to B | A reading came in at second 140. When does it expire? |
| 2 | B to A | When was it sampled? |
| 3 | A to B | At second 61. This was a duplicate. |
| 4 | B to C | Add 90 seconds to second 61. Return the deadline in seconds. |
| 5 | C to B | 151 seconds |
| 6 | B to A | It expires at second 151, eleven seconds after delivery. |
| 7 | A to user | The duplicate at 140 leaves the original deadline at 151. |

Turn 3 answers 2, turn 5 answers 4 and turn 6 answers 1. Turn 7 is a proposal. Try changing `151` to `152` in a copy of the script. The reply can still reach the right person with the wrong answer.

![Sample at 61 seconds, duplicate delivery at 140, expiry at 151.](trace.svg)

## Open the desktop sample

From a Windows checkout, build the local icons and run the [sample](../tools/desktop_sample.py).

```sh
python -B app/build_icons.py
python -I -B tools/desktop_sample.py
```

Open the printed loopback address in a fresh browser profile. Choose **Seven turns** in the sidebar to inspect the longer journal. The sample blocks writes from the browser. Close the tab and press Enter in the terminal to discard the temporary journal. This test uses local HTTP. The standalone replay above works without a server.

[Back to MERIT](../README.md) · [Inspect the handoff](handoff.md)
