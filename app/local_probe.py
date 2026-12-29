"""Opt-in, offline echo timing. Example: python -B local_probe.py qwen3.5:9b --compare --pairs 5

Use as a standalone command. Two unique synthetic requests in one isolated process,
or one startup and 1 to 5 alternating follow-up pairs with --compare.
Follow-ups can use cached prompt prefixes. Timings describe these short replies only.
No user prompts, journal, resident daemon, downloads or automatic retries.
Thinking text presence is a signal only. An omitted field cannot establish thinking is off.
"""
import argparse
import json
import secrets
import statistics
import time

import consult
import local_engine


def measure(name, *, compare=False, pairs=1, same_effort=None):
    """The paired study can request two consecutive echoes at the same setting."""
    if type(pairs) is not int or not 1 <= pairs <= 5 or (not compare and pairs != 1):
        raise ValueError("Use 1 to 5 pairs with --compare.")
    if same_effort is not None and (not compare or pairs != 1 or same_effort not in ("default", "off")):
        raise ValueError("Use a single same-setting comparison.")
    digest = local_engine.installed().get(name)
    if not digest:
        raise ValueError("Choose a complete locally installed model.")
    provider = "ollama:" + name
    spec = ("Offline", name, digest, "isolated")
    if compare and "off" not in consult.describe(provider, spec)["efforts"]:
        raise ValueError("Comparison requires a local model with a thinking switch.")
    modes = ["default", "default"]
    if same_effort is not None:
        modes = [same_effort] * 2
    elif compare:
        modes = ["off"]
        for pair in range(pairs):
            modes.extend(("off", "default") if pair % 2 else ("default", "off"))
    expected = None
    for index, mode in enumerate(modes):
        code = f"MERIT-{index:02d}{secrets.randbelow(1_000_000):06d}"
        prompt = f"Reply with exactly {code} and nothing else. Do not use tools, files or external actions."
        start = time.perf_counter()
        report = {"compare": compare}
        token = consult._local_probe.set(report)
        try:
            _, _, answer, meta = consult.ask(provider, spec, prompt, effort=mode)
        finally:
            consult._local_probe.reset(token)
        elapsed = time.perf_counter() - start
        if (answer.strip() != code or meta.get("actual_model") != name
                or meta.get("manifest") != digest or meta.get("truncated") is not False):
            raise ValueError("Incomplete or mismatched response. Stopped without retry.")
        identity = (meta.get("digest"), report.get("default_thinking"))
        if expected is None:
            expected = identity
        if identity != expected or (compare and (report.get("boolean_switch") is not True
                                                or report.get("default_thinking") is not True)):
            raise ValueError("Unconfirmed or changed local model settings.")
        if compare and mode == "off" and report.get("thinking_text_present"):
            raise ValueError("Thinking output observed despite the off request. Comparison stopped.")
        yield dict(report, request=index + 1, phase="follow-up" if index else "first",
                   pair=(index+1)//2 if compare and index and same_effort is None else None, echo_verified=True,
                   synthetic_only=True, model=name, manifest=digest, model_digest=meta.get("digest"),
                   effective_mode_verified=False,
                   requested_effort=mode, reported_effort=meta.get("actual_effort", "unknown"),
                   wall_ms=round(elapsed * 1000, 3), input_tokens=meta.get("input"),
                   generated_tokens=meta.get("output"))


def summary(rows):
    """Only compare complete follow-up pairs, never include startup or infer actual mode."""
    times = {"default": [], "off": []}
    for row in rows[1:]:
        times[row["requested_effort"]].append(row["wall_ms"])
    if not times["default"] or len(times["default"]) != len(times["off"]):
        raise ValueError("Incomplete comparison.")
    delta = [a-b for a,b in zip(times["default"], times["off"])]
    return dict(pairs=len(delta), follow_up_median_ms={k:round(statistics.median(v),3) for k,v in times.items()},
                median_paired_saving_ms=round(statistics.median(delta),3),
                off_faster=sum(d > 0 for d in delta))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", help="Exact installed model tag, e.g. qwen3.5:9b")
    parser.add_argument("--compare", action="store_true",
                        help="Request an initial off echo, then compare provider default versus off")
    parser.add_argument("--pairs", type=int, choices=range(1,6), default=1)
    args = parser.parse_args()
    try:
        rows = []
        for row in measure(args.model, compare=args.compare, pairs=args.pairs):
            rows.append(row)
            print(json.dumps(row, allow_nan=False), flush=True)
        if args.compare:
            print(json.dumps(summary(rows), allow_nan=False))
    except ValueError as exc:
        parser.exit(1, str(exc) + "\n")
    finally:
        local_engine.close()


if __name__ == "__main__":
    main()
