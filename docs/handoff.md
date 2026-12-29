# The question was on screen. Why was it missing from the prompt?

On turn 4, a model asked a specialist to add 90 seconds to second 61. On turn 5, the specialist returned **151 seconds**. The chat showed the question directly above the answer. Even the reply link was right.

I checked the prompts MERIT sent on turns 6 and 7. Both contained the answer. Where the question should have been, each said `task`.

## How the bug hid in plain sight

The [desktop panel](../app/web/discussion.js) could still display the original question from `plan.task`. The [router](../app/live_dialogue.py) had saved a reference to it, `DELEGATE: task`. Once the specialist accepted the job, the router removed that option from the menu. It had no text left to put beside the answer.

MERIT now keeps the brief and quotes it in each peer's next prompt. The journal still stores the ID, and the specialist still gets just the approved question. The separate automatic assignment path already included the question.

| Seven-turn replay | Before · 9964a3c | After · f9a5b35 |
| --- | --- | --- |
| C receives the exact task on turn 5 | Yes | Yes |
| Copies of the brief in B's next prompt | 0 | 1 |
| Copies in A's final prompt | 0 | 1 |
| Reply links | 2→3, 4→5, 1→6 | 2→3, 4→5, 1→6 |
| Calls | 7 | 7 |

## Check the fix

```sh
git diff 9964a3c f9a5b35 -- app/live_dialogue.py
python -I -B tools/test_demo.py
```

Look at `test_both_peers_see_the_approved_task_and_its_actual_result` in [the tests](../tools/test_demo.py). The test deliberately makes the specialist answer **152**. If either peer sees 151, the code has quietly corrected the reply it was supposed to deliver.

For the [desktop HTTP regression](../app/test_live_dialogue.py), run these from `app/` on Windows.

```sh
python -B build_icons.py
python -B -m unittest test_live_dialogue.DesktopDialogue.test_peer_requested_task_stays_with_result
```

That shorter case asks for 9 + 8. It checks all five calls, both peer prompts and the one dispatch through a simulated specialist route. It doesn't establish what a live model understood.

[Read the recorded discussions](replay.md) · [Code map](README.md)
