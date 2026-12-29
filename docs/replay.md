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

## What I gave the models

I split the facts from [Experiment 1](experiment-1.md) between two prompts and required a follow-up. The models wrote the replies. Their duplicate-count example gives me a check to run. It doesn't explain the two closes.

The [offline reader](../tools/conversations.py) contains nine discussions. Four used ChatGPT and Gemini. Five used a local Qwen model. The three-way [space station recording](open-floor.md) is separate.

Try the two calendar runs. I changed one person's unavailable day from Tuesday to Wednesday. The proposed meeting moved from Wednesday to Tuesday. Open **Instructions** to compare the assignments and **Prompt** to see what each model received.

Run these from the repo root with Python 3.14. The first checks all nine discussions. The second writes a new file outside the checkout. Pick another filename if it already exists.

```sh
python -I -B tools/conversations.py --check
python -I -B tools/conversations.py ../discussions.html
```

The reader uses [the desktop styles](../app/web/style.css). It opens neither a model connection nor your journal.

## Does a duplicate buy a sensor another 90 seconds?

The sensor took a reading at second 61. A duplicate arrived at 140. With a 90-second limit the reading expires at **151**, so it has 11 seconds left. Reset the clock on delivery and the deadline slips to 230. That's 79 extra seconds for a sensor that could have gone quiet.

I gave the sample time to the field technician and the expiry rule to the monitor operator. Both roles used the same local Qwen model with separate prompts. I varied how much direction they got.

| Run | What I supplied | What came back |
| --- | --- | --- |
| No directions | Just the task and the two sets of facts | The field role stopped because it lacked the threshold. |
| One hint | I named the information each partner had. | The field role asked for the threshold. The operator calculated from 140 without asking when the sensor sampled. Both used 230. |
| 11 seconds left | I told the roles what to ask and required a follow-up. | The first question revealed the timestamp early. The model got the deadline right and still called the reading stale. |
| 7 seconds overdue | I moved the sample from second 61 to 43. | It flagged the reading correctly but gave 134 instead of 133. |
| Time held back | MERIT withheld the original time until the follow-up. | The timestamp stayed out of the opening question. Both roles still said 140 was past 151. |

The timing problem came from [Sentinel](https://github.com/Observare9/sentinel). The times here are invented.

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
