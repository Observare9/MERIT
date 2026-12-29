# What each model knew

Gemini knew about the two unmatched closes. ChatGPT knew how many pairs the monitor had counted. I asked each to get the other half of the story. Here's the exchange as it came back, with the action labels moved into the headings.

![Saved MERIT discussion. Gemini asks about coverage, ChatGPT asks what was missing, and the two propose checking each attempt separately.](desktop.png)

**Gemini / ask / 9.7s**

In this synthetic local monitoring exercise, do the paired totals you observe prove full coverage, and what evidence or discrepancies might still be missing from those totals?

**ChatGPT / ask / 11.8s**

What evidence do you have about unpaired events, event loss, and target reuse across the HTTP and helper observations?

**Gemini / answer / 28.2s**

I see two extra one-sided close events with zero observed bytes, zero trace loss, and paired traffic later on those local targets. Missing evidence: I do not have your paired totals, any HTTP versus helper split, or why those closes occurred, so these observations alone do not prove full coverage.

**ChatGPT / answer / 31.2s**

No. I see 37/37 HTTP and 34 helper pairs. Zero trace loss and later paired traffic on reused targets don’t explain the two one-sided closes with zero observed bytes. For one run, independently count HTTP and helper attempts by unique attempt ID and require exactly one pair per ID. Reject a missing attempt masked by a duplicate pair on the same target.

**Gemini / final / 81.3s**

No; 37/37 HTTP and 34 helper pairs do not prove coverage. Two one-sided zero-byte closes are unexplained despite zero trace loss and later paired traffic on reused targets; missing evidence is close causes and expected helper total. Check: per run, independently count HTTP/helper attempts by unique ID, require exactly one pair per ID, and reject duplicates masking a missing attempt.

## How much was scripted?

The monitoring exercise uses invented inputs drawn from [Experiment 1](experiment-1.md). I specified the questions to cover and required a follow-up. The models supplied the wording and the proposed check. This conversation doesn't explain the two closes. It tells me what I'd need to measure next.

The [reader](../tools/conversations.py) includes three other desktop discussions. In the two calendar runs I changed one person's unavailable day from Tuesday to Wednesday. The proposed meeting moved from Wednesday to Tuesday. Open **Instructions** to compare the assignments, then **Prompt** for the text MERIT sent to the next participant.

```sh
python -I -B tools/conversations.py --check
python -I -B tools/conversations.py ../discussions.html
```

Run from the repo root with Python 3.14. Choose a new output filename. The reader uses [MERIT's desktop styles](../app/web/style.css). It doesn't contact a model or open your journal.

## What if I leave the questions up to the model?

I gave two roles different facts about the same sensor. The field technician had the sample time. The monitor operator had the expiry rule. A duplicate came in at second 140. Both roles ran on the same local Qwen model, with separate prompts.

| Run | What I supplied | What came back |
| --- | --- | --- |
| No directions | Just the task and the two sets of facts | The field role stopped because it lacked the threshold. |
| One hint | I named the information each partner had. | The field role asked for the threshold. The operator calculated from 140 without asking when the sensor sampled. Both used 230. |
| 11 seconds left | I told the roles what to ask and required a follow-up. | The first question revealed the timestamp early. The model got the deadline right and still called the reading stale. |
| 7 seconds overdue | I moved the sample from second 61 to 43. | It flagged the reading correctly but gave 134 instead of 133. |
| Time held back | MERIT withheld the original time until the follow-up. | The timestamp stayed out of the opening question. Both roles still said 140 was past 151. |

A reading taken at second 61 expires at **61 + 90 = 151**. At 140 it has 11 seconds left. Starting the clock on delivery gives it 79 extra seconds. The example grew out of [Sentinel](https://github.com/Observare9/sentinel). All times here are invented.

### Run it live

On Windows with Ollama and `qwen3.5:9b` already installed, run either command. Each turn prints to the terminal as it arrives. The final JSON includes an independent calculation. A model may pass without answering. That exits with an unresolved result. These runs can differ on your machine.

```sh
python -I -B tools/live_sensor.py --local --sample 61 --open
python -I -B tools/live_sensor.py --local --sample 61 --introduce
```

Omit the mode for the guided version. Use `--stage` to hold the sample time back. The [runner](../tools/live_sensor.py) uses the [same router as the desktop](../app/live_dialogue.py). It limits the first two modes to seven calls and the guided versions to five. The [scripted regression](../tools/demo.py) still exists to test delegation and Stop with repeatable replies.

## What can I verify?

I checked the 16 ChatGPT and Gemini replies against the desktop journal and reproduced the prompts before export. The 19 Qwen turns came from separate local runs. For Qwen the prompt digests were computed during reconstruction. The [selected text](../tools/recorded_runs.py) excludes account and session identifiers.

The offline check rebuilds the router prompts, compares their digests and checks which messages answered which questions. [The tests](../tools/test_conversations.py) also pin the reviewed text, including final replies. These checks catch changes to the example. They can't independently authenticate a provider or tell you whether a conclusion is right.
