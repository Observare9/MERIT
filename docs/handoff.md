# The right answer to a missing question

The panel looked fine. Turn 4 showed the arithmetic task and turn 5 showed **151 seconds**. The reply pointed back to the right message. Both peers continued and the discussion ended normally.

Then I checked the text going into turns 6 and 7. The question was missing from both.

## Why the screen looked right

The [panel](../app/web/discussion.js) still had the original plan and displayed `plan.task`. The [router](../app/live_dialogue.py) recorded the request as `DELEGATE: task`. Once the specialist took the assignment, that option disappeared from the menu. The transcript kept the word `task`. Neither peer had the wording to compare with the result.

The fix keeps the original brief with the discussion and includes it as a quoted field when building the peers' transcripts. The journal still records the ID. C still gets just the approved text. Automatic assignment already carried the question.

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

Look at `test_both_peers_see_the_approved_task_and_its_actual_result` in [the tests](../tools/test_demo.py). The specialist deliberately answers **152**. Both peers must see exactly that. A test that silently substituted the correct answer would hide the defect.

For the [desktop HTTP regression](../app/test_live_dialogue.py), run these from `app/` on Windows.

```sh
python -B build_icons.py
python -B -m unittest test_live_dialogue.DesktopDialogue.test_peer_requested_task_stays_with_result
```

That shorter case asks for 9 + 8. It checks all five calls, both peer prompts and the one dispatch through a simulated specialist route. It doesn't establish what a live model understood.

[Read the recorded discussions](replay.md) · [Code map](README.md)
