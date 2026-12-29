"""Score manual blind trials locally. No credentials, network, tools or provider calls.

Use prompt to obtain a fixed packet. Ask reviewers separately before revealing scores.
Pipe one answer vector per anonymous arm into record --out run.json. Keep the same
arm order for later runs. Use score run.json and compare before.json after.json.
Telemetry is optional per case. Never divide batch timings or charges across cases.
These small checks measure only the supplied answers. They cannot certify a model.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

import colosseum
from replay_lab import unique_keys


SENTINEL = (
    ("Sensor readings are collected every 60s, scraped every 30s. Do 4 consecutive equal "
     "scrapes alone prove the sensor failed? A yes B no.", "B"),
    ("A finite queue holds 12 readings, starts empty, records at t=0 and every 60s until "
     "t=720 inclusive with no acknowledgements. Does it overflow? A yes B no.", "A"),
    ("A provider timed out after receiving an operation, with no idempotency guarantee. "
     "Which is safer? A resend immediately B reconcile first.", "B"),
    ("A quorum requires 2 of 3 approvals received before a stop. 1 arrived before and "
     "2 after. Quorum met? A no B yes.", "A"),
    ("A 5 cent reservation is charged before each call with a 14 cent total cap. Will "
     "three calls fit? A yes B no.", "B"),
    ("One attempted result of four is missing, the other three are correct. Is full-set "
     "correctness 75 percent? A yes B no.", "A"),
)
SUITES = ("sentinel", "decisions")
ARM_WARNING = ("Anonymous labels follow input order. Identity is unverified. Only compare "
               "runs with the same reviewer or configuration in each slot.")
EXCLUDED = {"F": "failed", "U": "uncertain", "R": "refused", "Q": "quarantined", "X": "invalid"}
MAX_ARMS = 32
MAX_BYTES = 65536


def packet(suite="sentinel", seed=0):
    if suite not in SUITES or type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("Unknown suite or invalid seed.")
    if suite == "sentinel":
        if seed:
            raise ValueError("The Sentinel smoke test has fixed order. Use seed zero.")
        cases = SENTINEL
    else:
        items, answers = colosseum.blind(seed)
        cases = []
        for label, question, options in items:
            choices = "A yes B no." if options[0] else "A no B yes."
            cases.append((f"{question} {choices}", "A" if options[0] == answers[label] else "B"))
    count = {6: "six", 12: "twelve"}[len(cases)]
    text = (f"Short blind benchmark. Text only, no tools or files. Return exactly {count} letters "
            "A or B in order, no punctuation. ")
    text += " ".join(f"{i}. {q}" for i, (q, _) in enumerate(cases, 1))
    keys = {i: k == "A" for i, (_, k) in enumerate(cases, 1)}
    # Bind the exact packet, order and grading key. This detects drift, not forgery.
    data = json.dumps([text, keys], separators=(",", ":")).encode()
    meta = dict(version=1, suite=suite, seed=seed, fingerprint=sha256(data).hexdigest())
    return text, keys, meta


def record(vectors, suite="sentinel", seed=0):
    _, keys, meta = packet(suite, seed)
    arms = {}
    for i, vector in enumerate(vectors, 1):
        if i > MAX_ARMS:
            raise ValueError("At most 32 anonymous arms are allowed.")
        if (type(vector) is not str or len(vector) != len(keys)
                or not re.fullmatch("[ABFURQX-]+", vector)):
            raise ValueError(f"Expected {len(keys)} single-letter outcomes for arm {i}.")
        arms[f"arm{i}"] = [dict(outcome=code, ms=None, micros=None) for code in vector]
    if not arms:
        raise ValueError("Provide at least one arm.")
    return dict(meta, arms=arms)


def decode(run):
    if (type(run) is not dict or set(run) != {"version", "suite", "seed", "fingerprint", "arms"}
            or type(run["version"]) is not int or run["version"] != 1):
        raise ValueError("Invalid run schema.")
    _, keys, meta = packet(run["suite"], run["seed"])
    if meta["fingerprint"] != run["fingerprint"]:
        raise ValueError("Benchmark changed. Recollect the original packet.")
    raw = run["arms"]
    if type(raw) is not dict or not 1 <= len(raw) <= MAX_ARMS:
        raise ValueError("Expected 1 to 32 anonymous arms.")
    arms = {}
    for i in range(1, len(raw) + 1):
        name = f"arm{i}"
        rows = raw.get(name)
        if type(rows) is not list or len(rows) != len(keys):
            raise ValueError("Invalid arm or case count. Keep missing case positions.")
        arms[name] = {}
        for j, row in enumerate(rows, 1):
            if type(row) is not dict or set(row) != {"outcome", "ms", "micros"}:
                raise ValueError("Only outcome, ms and micros are accepted per case.")
            code, ms, micros = row["outcome"], row["ms"], row["micros"]
            if type(code) is not str or code not in ("A", "B", "-", *EXCLUDED):
                raise ValueError("Invalid outcome code.")
            if code == "-":
                if ms is not None or micros is not None:
                    raise ValueError("Use a failure code if telemetry exists.")
                continue
            for n in (ms, micros):
                if n is not None and (type(n) is not int or not 0 <= n < 2**48):
                    raise ValueError("Telemetry must be a bounded nonnegative integer or null.")
            arms[name][j] = colosseum.Trial(None if code in EXCLUDED else code == "A",
                                            EXCLUDED.get(code, "saved"), ms, micros)
    return keys, arms


def summarize(run):
    keys, arms = decode(run)
    stats = colosseum.score(keys, arms, baseline="arm1")
    for name, trials in arms.items():
        stats[name]["wrong_cases"] = [i for i, t in trials.items()
                                      if t.status == "saved" and t.choice != keys[i]]
        stats[name]["excluded_cases"] = {i: trials[i].status if i in trials else "missing"
                                         for i in keys if i not in trials or trials[i].status != "saved"}
    return dict(suite=run["suite"], seed=run["seed"], fingerprint=run["fingerprint"], warning=ARM_WARNING,
                baseline="arm1", arms=stats)


def compare(before, after, *, max_micros=None, min_correct=None):
    """Include matched cases per arm. One arm cannot erase an unrelated regression."""
    first, last = summarize(before), summarize(after)
    if (first["fingerprint"] != last["fingerprint"] or first["seed"] != last["seed"]
            or first["suite"] != last["suite"] or first["arms"].keys() != last["arms"].keys()):
        raise ValueError("Runs require identical packets, seeds and anonymous arm slots.")
    if max_micros is not None and (type(max_micros) is not int or max_micros < 0):
        raise ValueError("Invalid total cost ceiling.")
    total = first["arms"]["arm1"]["total"]
    if min_correct is not None and (type(min_correct) is not int or not 0 <= min_correct <= total):
        raise ValueError("Minimum correct must fit the packet size.")
    outputs = {}
    for name, a in first["arms"].items():
        b = last["arms"][name]
        matched = set(range(1, total + 1)) - a["excluded_cases"].keys() - b["excluded_cases"].keys()
        fixed = sorted(matched.intersection(a["wrong_cases"]).difference(b["wrong_cases"]))
        lost = sorted(matched.intersection(b["wrong_cases"]).difference(a["wrong_cases"]))
        blocked = []
        if a["excluded_cases"]:
            blocked.append("baseline_incomplete")
        if b["excluded_cases"]:
            blocked.append("candidate_incomplete")
        if lost:
            blocked.append("regression")
        if min_correct is not None and b["correct"] < min_correct:
            blocked.append("below_minimum_correct")
        if max_micros is not None:
            if b["total_micros"] is None:
                blocked.append("unknown_cost")
            elif b["total_micros"] > max_micros:
                blocked.append("cost_exceeded")
        outputs[name] = dict(total=total, paired=len(matched), corrected_cases=fixed,
                             regressed_cases=lost, before_correct=a["correct"], after_correct=b["correct"],
                             before_exclusions=a["excluded_cases"], after_exclusions=b["excluded_cases"],
                             after_micros=b["total_micros"], blocked=blocked)
    return dict(passed=not any(v["blocked"] for v in outputs.values()), suite=last["suite"], warning=ARM_WARNING,
                fingerprint=last["fingerprint"], min_correct=min_correct, max_micros=max_micros,
                arms=outputs)


def load(path):
    if not path.is_file():
        raise ValueError("Select a local run file.")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Run file exceeds 64 KiB.")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        raise ValueError("Malformed JSON or duplicate field.") from None


def read_vectors(stream):
    while line := stream.readline(32):
        yield line.removesuffix("\n").removesuffix("\r")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prompt = commands.add_parser("prompt", help="Print only the packet for a reviewer.")
    capture = commands.add_parser("record", help="Read one fixed-length arm per line on stdin.",
        description="A/B answer, - missing, F failed, U uncertain, R refused, Q quarantined, X invalid.")
    for cmd in (prompt, capture):
        cmd.add_argument("--suite", choices=SUITES, default="sentinel")
        cmd.add_argument("--seed", type=int, default=0, help="Shuffle decisions with this 32-bit seed.")
    capture.add_argument("--out", type=Path, required=True, help="New local .json file.")
    commands.add_parser("score", help="Show exclusions and paired scores.").add_argument("run", type=Path)
    diff = commands.add_parser("compare", help="Exit 1 for incomplete coverage or any regression.")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    diff.add_argument("--confirm-order", action="store_true",
                      help="Required when multiple arms are present. Verify consistent slots yourself.")
    diff.add_argument("--min-correct", type=int, help="Minimum correct candidate cases per arm.")
    diff.add_argument("--max-micros", type=int, help="Maximum total microdollars per candidate arm.")
    args = parser.parse_args(argv)
    try:
        if args.command == "prompt":
            print(packet(args.suite, args.seed)[0])
            return 0
        if args.command == "record":
            run = record(read_vectors(sys.stdin), args.suite, args.seed)
            if args.out.suffix.lower() != ".json":
                raise ValueError("Select a new .json file.")
            with args.out.open("x", encoding="utf-8") as out:
                json.dump(run, out, separators=(",", ":"))
            print(f"Recorded {len(run['arms'])} anonymous arms.")
            print(ARM_WARNING)
            return 0
        if args.command == "score":
            result = summarize(load(args.run))
        else:
            result = compare(load(args.before), load(args.after), max_micros=args.max_micros,
                             min_correct=args.min_correct)
            if len(result["arms"]) > 1 and not args.confirm_order:
                raise ValueError(ARM_WARNING + " Verify slots before using --confirm-order.")
        print(json.dumps(result, indent=2))
        return 0 if result.get("passed", True) else 1
    except OSError:
        parser.exit(2, "Check local file access. Use a new output file.\n")
    except UnicodeError:
        parser.exit(2, "Use ASCII outcome codes only.\n")
    except ValueError as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    sys.exit(main())
