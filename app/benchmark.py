"""Measure warm, local participant recall against known synthetic references.

Each sample opens a read transaction on one persistent, read-only SQLite connection.
Timings exclude journal setup, network, provider latency, UI and result comparison.
"""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import tempfile
from time import perf_counter_ns
from unittest.mock import patch

import merit
import participant_memory as memory
import rooms
import workspace_app as app


PROVIDERS = {"chatgpt:fixture:a": ("First", "fixture", "a"),
             "ollama:fixture": ("Second", "fixture", "model-digest")}
PRIMARY, OTHER = PROVIDERS
QUERY = "sentinel relay"
# Expected term counts and contiguous phrase status are specified independently
# from the search implementation. An unselected prefix always contains the query.
PHRASES = (("Sentinel relay", 2, True), ("Relay for Sentinel", 2, False),
           ("Sentinel only", 1, False), ("Humidity trend", 0, False))


def seed_pin(db, run, provider, revision, ordinal, phrase, ask):
    quote = f"{phrase} reading {ordinal}"
    prefix = "Sentinel relay outside selected passage. "
    answer = prefix + quote + " End."
    ask.return_value = ("Fixture", "mock", answer, {})
    # Give each historical fixture its own hour on the admission clock.
    with patch.object(app.budget, 'time') as clock:
        clock.time_ns.return_value = (ordinal + 1) * 3_600_000_000_000
        seq = app.send(db, dict(run=run, provider=provider, text="Synthetic check",
                                request_id=f"item-{ordinal}"), PROVIDERS)["seq"]
    expected = dict(run=run, turn=seq, side="reply", quote=quote, start=len(prefix),
                    end=len(prefix)+len(quote), source_digest=sha256(answer.encode()).hexdigest())
    with db:
        db.execute("BEGIN IMMEDIATE")
        saved = memory.board(db, dict(expected, provider=provider, operation="pin",
                                      revision=revision), PROVIDERS)
    return expected, saved["revision"]


def seed(db, room_count, pins, ask):
    spec = dict(mode="selected", project_name="Fixture", members=list(PROVIDERS))
    first = rooms.create(db, spec, PROVIDERS)
    anchor, project = first["run"], first["room"]["project"]
    ranked = []
    anchor_revision = ""
    for i in range(room_count):
        run = anchor if i == 0 else rooms.create(db, dict(project=project), PROVIDERS)["run"]
        revision = ""
        for j in range(pins):
            phrase, matches, exact = PHRASES[j % len(PHRASES)]
            ref, revision = seed_pin(db, run, PRIMARY, revision, i*pins+j, phrase, ask)
            if matches:
                ranked.append(((matches, exact, ref["turn"]), dict(ref, matched=matches)))
        if i == 0:
            anchor_revision = revision
    # More recent exact matches must lose to scope boundaries in both workloads.
    seed_pin(db, anchor, OTHER, "", room_count*pins, "Sentinel relay", ask)
    unrelated = rooms.create(db, dict(spec, project_name="Outside"), PROVIDERS)["run"]
    seed_pin(db, unrelated, PRIMARY, "", room_count*pins+1, "Sentinel relay", ask)
    request = dict(run=anchor, provider=PRIMARY, operation="recall", query=QUERY,
                   revision=anchor_revision)
    ordered = [entry for _, entry in sorted(ranked, reverse=True)]
    return request, project, ordered


def timings(durations):
    elapsed = sorted(durations)
    def percentile(fraction):
        return round(elapsed[ceil(len(elapsed)*fraction)-1]/1_000_000, 4)
    return dict(samples=len(elapsed), total_ms=round(sum(elapsed)/1_000_000, 4),
                p50_ms=percentile(.50), p95_ms=percentile(.95))


def measure(db, request, expected, samples):
    def recall():
        with db:
            db.execute("BEGIN")
            return memory.board(db, request, PROVIDERS)

    def check(result):
        if (result["matches"] != expected[:memory.MAX_MATCHES] or result["total"] != len(expected)
                or result["scope"] != request["scope"] or result["revision"] != request["revision"]
                or result["terms"] != 2 or result["unavailable"] or result["limited"]):
            raise RuntimeError("Recall parity failed. No timings accepted.")

    statements = 0
    def count(_):
        nonlocal statements
        statements += 1

    # Count statements only during the unmeasured warmup to avoid timing trace overhead.
    db.set_trace_callback(count)
    try:
        check(recall())
    finally:
        db.set_trace_callback(None)
    durations = []
    for _ in range(samples):
        start = perf_counter_ns()
        result = recall()
        durations.append(perf_counter_ns() - start)
        check(result)
    if db.total_changes:
        raise RuntimeError("Unexpected writes during recall.")
    return dict(timings(durations), matched=len(expected), returned=len(result["matches"]),
                parity_checks=samples+1, warmup_sql_statements=statements)


def benchmark(room_count=16, pins=4, samples=30):
    for number, low, high in ((room_count, 2, memory.MAX_CHATS), (pins, 2, memory.MAX_PINS),
                              (samples, 2, 250)):
        if type(number) is not int or not low <= number <= high:
            raise ValueError("Check room, pin and sample limits.")
    with tempfile.TemporaryDirectory() as td, patch.object(app.consult, "ask") as ask:
        path = Path(td)/"synthetic.db"
        app.setup(path)
        with closing(merit.connect(path, True)) as db:
            request, project, ordered = seed(db, room_count, pins, ask)
        if ask.call_count != room_count*pins+2:
            raise RuntimeError("Fixture dispatch count mismatch.")
        ask.side_effect = RuntimeError("Recall attempted a provider call.")
        with closing(merit.connect(path)) as db:
            chat = [r for r in ordered if r["run"] == request["run"]]
            small = measure(db, dict(request, scope="chat"), chat, samples)
            large = measure(db, dict(request, scope="project", project=project), ordered, samples)
    return dict(kind="Synthetic local recall, warm read-only SQLite, nearest-rank percentiles",
                chat=dict(small, rooms=1, pins=pins), project=dict(large, rooms=room_count, pins=room_count*pins))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rooms", type=int, default=16, help=f"2 to {memory.MAX_CHATS} project chats")
    parser.add_argument("--pins", type=int, default=4, help=f"2 to {memory.MAX_PINS} excerpts per chat")
    parser.add_argument("--samples", type=int, default=30, help="2 to 250 measured queries per scope")
    args = parser.parse_args()
    try:
        print(json.dumps(benchmark(args.rooms, args.pins, args.samples), indent=2))
    except ValueError:
        parser.exit(2, "Invalid fixture. Check room, pin and sample limits.\n")


if __name__ == "__main__":
    main()
