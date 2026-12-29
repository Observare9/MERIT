# How long does the routing take?

I measured [seven scripted turns](../tools/demo.py) on Windows with CPython 3.14.7 at commit `e76ac28`. The replies are fixed, so the clock never waits for a model.

### Run the benchmark

```sh
python -I -B tools/bench.py
python -I -B tools/bench.py --json
```

Each command starts a fresh process, warms up with 20 discussions and times another 200. The second command also prints each duration in run order. Each sample creates a new discussion, reserves and delivers seven turns, checks the specialist prompt and audits the links after every reply.

| Batch | Median | 95th percentile | 99th percentile |
| --- | --- | --- | --- |
| 1 | 94.8 µs | 99.3 µs | 107.6 µs |
| 2 | 95.0 µs | 101.1 µs | 107.8 µs |
| 3 | 95.3 µs | 99.9 µs | 104.8 µs |

In the second batch, 190 of the 200 discussions finished in 101.1 microseconds or less. The [timer](../tools/bench.py) uses `perf_counter_ns` and nearest rank. Sort the 200 nanosecond values and check positions 100, 190 and 198, counting from one. Divide by 1,000 to compare with the table.

The timer also excludes interpreter startup, the desktop, journal writes and network traffic. For comparisons, use the same machine and repeat all three batches. [Timing tests](../tools/test_bench.py) check the calculation without imposing a speed requirement.

[Back to MERIT](../README.md)
