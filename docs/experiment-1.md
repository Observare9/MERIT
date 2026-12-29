# What happened after Stop?

**Still open.** When I hit **Stop** and the chat goes quiet, did MERIT catch the request before it went out? Or did the model get the question anyway? I also wanted to know whether the client would retry.

## Five assignments on Windows

I ran Qwen locally on an earlier Windows build and compared MERIT's counts with events from a separate Windows observer. These are the results from that machine. The observer kept the event trace in memory.

| Case | Task sends | Result saved |
| --- | --- | --- |
| Stop before dispatch | 0 | No |
| Allow | 1 | Yes |
| Stop during the response | 1 | No |
| Cut the response short | 1 | No |
| Start a fresh assignment | 1 | Yes |

![All 37 HTTP connections matched. Two service close events still have no matching open, so the Windows result remains incomplete.](observation.svg)

The observer matched all 37 HTTP connections, including the four task requests. The lab tracked 70 processes across three jobs. All had exited by the end.

Windows also logged one close for each of two services without a matching open. Both records showed zero bytes. That tells us how much data Windows reported at close, but nothing about an earlier event the observer might have missed.

## Could Windows be reporting a close late?

In a [separate shutdown test](../app/experiments/OUTBOUND.md), a child process exited abruptly. Windows recorded its close more than 1 ms and at most 16 ms later. One earlier worker close fell outside even that window. The test reproduced a late close, but it didn't explain the two unmatched events.

To count a connection, I need to match both ends to the right processes and their lifetimes. I also need to rule out a duplicate hiding a missing connection. If events go missing or I can't tell which process owned one, the run stays incomplete.

## Check the accounting offline

From `app/` on Windows, run the synthetic tests with Python 3.14.

```sh
python -I -B experiments/win_trace_checks.py
python -I -B experiments/win_engine_checks.py
python -I -B experiments/flow_census_checks.py
```

These tests use invented events. They run without Qwen or an administrator trace. For the implementation, read the [lab driver](../app/experiments/win_engine.py), [observer](../app/experiments/win_trace.py) and [historical notes](../app/experiments/OUTBOUND.md).
