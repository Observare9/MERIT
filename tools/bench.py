"""Time a full seven-turn scripted discussion. Add --json for each sample in ns."""
import argparse
import json
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo


def summarize(samples):
    """Nearest rank uses the ceiling of n * p / 100, counting from one."""
    if not samples or any(type(ns) is not int or ns < 0 for ns in samples):
        raise ValueError("Expected nonnegative integer durations in nanoseconds")
    ordered = sorted(samples)
    return {f"p{p}_ns": ordered[(len(ordered) * p + 99) // 100 - 1]
            for p in (50, 95, 99)}


def measure(count=200, warmup=20):
    if type(count) is not int or count < 1 or type(warmup) is not int or warmup < 0:
        raise ValueError("Expected a positive count and nonnegative warmup")
    for _ in range(warmup):
        demo.replay()

    samples = []
    for _ in range(count):
        start = perf_counter_ns()
        messages = demo.replay()
        elapsed = perf_counter_ns() - start
        if len(messages) != 7 or messages[-1].kind != "FINAL":
            raise RuntimeError("Replay did not complete all seven turns")
        samples.append(elapsed)
        del messages

    return dict(case="scripted_seven_turn_replay", clock="perf_counter_ns",
                python=sys.version.split()[0], platform=sys.platform,
                warmup=warmup, count=count, method="nearest_rank",
                **summarize(samples), samples_ns=samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="include the raw durations in run order")
    args = parser.parse_args()
    result = measure()
    if args.json:
        print(json.dumps(result))
        return
    print(f"Python {result['python']} on {result['platform']} | "
          f"{result['warmup']} warmups, {result['count']} timed replays")
    print("Each replay creates a room, routes seven scripted replies and audits each turn.")
    print("Timing excludes startup, model calls, storage, UI and network.")
    for p in (50, 95, 99):
        print(f"p{p}  {result[f'p{p}_ns']:,} ns")


if __name__ == "__main__":
    main()
