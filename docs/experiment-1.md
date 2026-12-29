# What happened after Stop?

**Open investigation.** A reply can be in flight when the user cancels. Dropping it from the screen tells me very little. I want to know whether the request reached the service, whether the response made it into the journal and whether the client retried.

## What I observed

On an earlier Windows build I ran a local Qwen model against five sample assignments. I compared the application's counts with a separate Windows event observer. These are notes from that run. This repo does not include the machine's trace or a general isolation certificate.

| Case | Task sends | Result saved |
| --- | --- | --- |
| Stop before dispatch | 0 | No |
| Allow | 1 | Yes |
| Stop during the response | 1 | No |
| Cut the response short | 1 | No |
| Start a fresh assignment | 1 | Yes |

![All 37 HTTP connections matched. Two service close events still have no matching open, so the Windows result remains incomplete.](observation.svg)

All 37 HTTP connections matched, including the four task requests. The lab counted 70 processes across three jobs and reported zero active at the end. Two services each had a close event with no recorded data and no matching opening event. Those events are still unexplained. Zero bytes on a close record tells us nothing about an earlier event we might have missed.

## What would settle it?

1. Reproduce a cancelled connection, an accepted empty connection and an accepted one-byte transfer before and after the run. Check both directions.
2. Match each event to a process lifetime and both ends of the connection. Report records outside the lifetime separately. A later close can resemble shutdown cleanup.
3. Keep the result incomplete on missing events, lost buffers or ambiguous ownership. Compare repeated cold starts with a warm service. A similar pattern alone can't identify a cause.

## Reproduce the checks that travel with the code

From `app/` on Windows, run the synthetic tests with Python 3.14.

```sh
python -I -B experiments/win_trace_checks.py
python -I -B experiments/win_engine_checks.py
python -I -B experiments/flow_census_checks.py
```

These check the accounting logic. They do not start an administrator trace or run Qwen. For the implementation, read the [lab driver](../app/experiments/win_engine.py), [observer](../app/experiments/win_trace.py) and [historical notes](../app/experiments/OUTBOUND.md).
