"""Review one node's sanitized USB snapshots offline. No service calls or writes.

Use python -B -m sentinel.telemetry --demo, or --input readings.jsonl --now SECONDS.
Each line contains exactly scrape_s, sample_s, collector, usb, temperature_f and
humidity_pct. Use UTC seconds and the actual acquisition time. Use null for an
unknown value, including when the exporter cannot provide an acquisition time.
Health describes delivery and completeness. Environmental limits are opt-in.
Active threshold alarms hold across stale or incomplete data. Only a complete,
connected acquisition newer than the interruption can change or clear them.
"""
import argparse
from collections import deque
import json
import math
from pathlib import Path

SCRAPE_S = 30
SAMPLE_S = 60
MAX_ROWS = 10_000
MAX_BYTES = 512
MAX_ALERTS = 12
DEMO_NOW = 1_700_000_180
FIELDS = ("scrape_s", "sample_s", "collector", "usb", "temperature_f", "humidity_pct")
RANGES = {"temperature_f": (-459.67, 1000), "humidity_pct": (0, 100)}


def fixture():
    """Illustrative replay using the reported 77.4 F and 40.9% at synthetic times."""
    for second, sample, usb in [(0, 0, True), (30, 0, True), (60, 0, False),
                                (90, 0, True), (120, 120, True), (150, 120, True),
                                (180, 180, True)]:
        yield dict(scrape_s=DEMO_NOW-180+second, sample_s=DEMO_NOW-180+sample,
                   collector=True, usb=usb, temperature_f=77.4, humidity_pct=40.9)


def _unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("Repeated field")
    return row


def read_records(stream):
    """Read bounded UTF-8 JSON lines from a binary stream without printing data."""
    while line := stream.readline(MAX_BYTES + 1):
        if len(line) > MAX_BYTES:
            raise ValueError("Oversized telemetry row")
        try:
            yield json.loads(line.decode("utf-8"), object_pairs_hook=_unique)
        except (ValueError, RecursionError):
            raise ValueError("Malformed telemetry record") from None


def _timestamp(n):
    return type(n) is int and 0 <= n < 2**32


def _number(name, value):
    low, high = RANGES[name]
    return type(value) in (float, int) and low <= value <= high and math.isfinite(value)


def _validate(row, now):
    if type(row) is not dict or row.keys() != set(FIELDS):
        raise ValueError("Unexpected telemetry fields")
    scrape, sample, collector, usb, temp, rh = (row[k] for k in FIELDS)
    if (not _timestamp(scrape) or scrape > now or
            sample is not None and (not _timestamp(sample) or sample > scrape)):
        raise ValueError("Invalid clock or missing scrape time")
    if any(x is not None and type(x) is not bool for x in (collector, usb)):
        raise ValueError("Expected a connection flag or null")
    if (temp is not None and not _number("temperature_f", temp) or
            rh is not None and not _number("humidity_pct", rh)):
        raise ValueError("Invalid measurement")
    return scrape, sample, collector, usb, temp, rh


def _index(records, now):
    # Check all claims first. A later contradictory value invalidates earlier
    # observations of the same sample, even when scrapes arrive out of order.
    unique = set()
    by_scrape = {}
    ambiguous = set()
    conflicts = set()
    claims = {}
    samples = set()
    duplicates = 0
    for index, raw in enumerate(records, 1):
        if index > MAX_ROWS:
            raise ValueError("Too many telemetry records")
        row = _validate(raw, now)
        if row in unique:
            duplicates += 1
            continue
        unique.add(row)
        scrape, sample = row[:2]
        previous = by_scrape.setdefault(scrape, row)
        if previous != row:
            ambiguous.add(scrape)
            conflicts.update(s for s in (sample, previous[1]) if s is not None)
        if sample is not None:
            samples.add(sample)
            for i, value in enumerate(row[4:]):
                if value is not None and claims.setdefault((sample, i), value) != value:
                    conflicts.add(sample)
    counts = dict(records=len(unique)+duplicates, scrapes=len(by_scrape),
                  duplicates=duplicates, samples=len(samples), repeated_samples=0,
                  conflicting_scrapes=len(ambiguous), conflicting_samples=len(conflicts),
                  usable_samples=0, excursions=0, incidents=0, recoveries=0)
    return by_scrape, ambiguous, conflicts, counts


def _state(row, at, limits, conflict, high_water, fresh_after):
    scrape, sample, collector, usb, temp, rh = row
    if conflict:
        return "conflict", ["contradictory_evidence"]
    issues = []
    if collector is False:
        issues.append("collector_offline")
    if usb is False:
        issues.append("usb_disconnected")
    if at-scrape > 2*SCRAPE_S:
        issues.append("scrape_stale")
    if sample is not None and at-sample > 2*SAMPLE_S:
        issues.append("sample_stale")
    missing = [name+"_unknown" for name, x in zip(FIELDS[1:], row[1:]) if x is None]
    if collector is False or usb is False:
        return "outage", issues+missing
    if issues:
        return "stale", issues+missing
    if missing:
        return "partial", missing
    if sample < high_water:
        return "stale", ["sample_regressed"]
    if sample <= fresh_after:
        return "stale", ["awaiting_new_sample"]
    for name, value in (("temperature_f", temp), ("humidity_pct", rh)):
        if name in limits:
            lo, hi = limits[name]
            if value < lo:
                issues.append(name+"_low")
            if value > hi:
                issues.append(name+"_high")
    return ("excursion" if issues else "healthy"), issues


def assess(records, *, now, temperature_f=None, humidity_pct=None):
    """Summarize one sanitized node stream. Tolerate two missed intervals.

    An optional (low, high) threshold pair per metric is inclusive. Count
    excursions once per distinct complete, connected, current acquisition.
    Report transitions without acting on them. No raw snapshot is returned.
    """
    if not _timestamp(now):
        raise ValueError("Supply a UTC evaluation time in seconds")
    limits = {}
    for name, band in (("temperature_f", temperature_f), ("humidity_pct", humidity_pct)):
        if band is not None:
            if (type(band) not in (tuple, list) or len(band) != 2 or
                    not all(_number(name, v) for v in band) or band[0] >= band[1]):
                raise ValueError("Invalid threshold range")
            limits[name] = list(band)
    rows, ambiguous, conflicts, counts = _index(records, now)
    events = deque(maxlen=MAX_ALERTS)
    transitions = 0
    current = None
    active_thresholds = []

    def observe(state, at):
        nonlocal current, transitions, active_thresholds
        if current == state:
            return
        status, issues = state
        if status in ("healthy", "excursion"):
            active_thresholds = list(issues)
        was_fault = current is not None and current[0] != "healthy"
        current = state
        if status == "healthy" and not was_fault:
            return
        if status == "healthy":
            kind = "recovery"
            counts["recoveries"] += 1
        elif was_fault:
            kind = "update"
        else:
            kind = "incident"
            counts["incidents"] += 1
        transitions += 1
        events.append(dict(kind=kind, status=status, issues=issues, age_s=now-at,
                           active_thresholds=active_thresholds))

    seen = set()
    usable = {}
    fresh_after = high_water = -1
    ages = dict(scrape=None, sample=None)
    if not rows:
        observe(("partial", ["no_data"]), now)
    times = sorted(rows)
    for i, scrape in enumerate(times):
        row = rows[scrape]
        sample = row[1]
        conflict = scrape in ambiguous or sample in conflicts
        if scrape not in ambiguous and sample is not None:
            counts["repeated_samples"] += int(sample in seen)
            seen.add(sample)
            high_water = max(high_water, sample)
        state = _state(row, scrape, limits, conflict, high_water, fresh_after)
        # A cached sample that predates a data gap cannot clear a held alarm
        # or trigger a new one. A wait for fresh data does not restart the wait.
        if state[0] not in ("healthy", "excursion") and state[1] != ["awaiting_new_sample"]:
            fresh_after = scrape
        observe(state, scrape)
        if state[0] in ("healthy", "excursion") and sample not in usable:
            usable[sample] = row[4:]
            counts["excursions"] += int(state[0] == "excursion")
        # Advance time even when a collector stops reporting. Another scrape
        # of a cached reading never advances its acquisition timestamp.
        until = times[i+1]-1 if i+1 < len(times) else now
        deadlines = [scrape+2*SCRAPE_S+1]
        if sample is not None:
            deadlines.append(sample+2*SAMPLE_S+1)
        for at in sorted(deadlines):
            if scrape < at <= until:
                observe(_state(row, at, limits, conflict, high_water, fresh_after), at)
                fresh_after = max(fresh_after, at)
        ages = dict(scrape=now-scrape, sample=None if sample is None or conflict else now-sample)
    counts["usable_samples"] = len(usable)
    aggregates = {}
    for i, name in enumerate(("temperature_f", "humidity_pct")):
        values = [x[i] for x in usable.values()]
        aggregates[name] = dict(low=min(values), high=max(values),
                                mean=round(math.fsum(values)/len(values), 3)) if values else None
    return dict(mode="offline_preview", status=current[0], issues=current[1],
                last_usable_age_s=now-max(usable) if usable else None,
                active_thresholds=active_thresholds,
                thresholds_held=bool(active_thresholds) and current[0] != "excursion",
                limits=limits, counts=counts, ages_s=ages, aggregates=aggregates,
                alert_preview=list(events), omitted_transitions=transitions-len(events))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--demo", action="store_true")
    src.add_argument("--input", type=Path, help="One sanitized local JSONL file")
    p.add_argument("--now", type=int, help="UTC seconds at evaluation time")
    p.add_argument("--temperature-f", nargs=2, type=float, metavar=("LOW", "HIGH"))
    p.add_argument("--humidity-pct", nargs=2, type=float, metavar=("LOW", "HIGH"))
    opts = p.parse_args(argv)
    limits = dict(temperature_f=opts.temperature_f, humidity_pct=opts.humidity_pct)
    try:
        if opts.demo:
            if opts.now is not None:
                p.error("The demo uses a fixed synthetic clock.")
            report = assess(fixture(), now=DEMO_NOW, **limits)
            report["mode"] = "synthetic_demo"
        else:
            if opts.now is None:
                p.error("Supply --now with --input.")
            if (str(opts.input).startswith(("//", "\\\\")) or
                    opts.input.suffix.lower() != ".jsonl" or not opts.input.is_file()):
                raise ValueError("Expected a local JSONL file")
            with opts.input.open("rb") as stream:
                report = assess(read_records(stream), now=opts.now, **limits)
    except (ValueError, OSError):
        p.exit(2, "Telemetry refused. Check the file, schema, clock, limits and ranges.\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
