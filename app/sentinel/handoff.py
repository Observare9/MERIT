"""Preview a minimal Sentinel message for manual review with Hermes.

Preview and the local review ID go to stderr. Only a matching --approve ID
writes the reviewed message to stdout. This command never contacts Hermes.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import sys

from sentinel import telemetry


def prepare(stream, *, now, temperature_f=None, humidity_pct=None, demo=False):
    """Derive both the preview and its local identifier from one bounded snapshot."""
    maximum = telemetry.MAX_ROWS * telemetry.MAX_BYTES
    raw = stream.read(maximum + 1)
    if not raw or len(raw) > maximum:
        raise ValueError("Empty or oversized export")
    state = telemetry.assess(telemetry.read_records(BytesIO(raw)), now=now,
                             temperature_f=temperature_f, humidity_pct=humidity_pct)
    # All labels originate in telemetry.assess. Never accept a prebuilt report,
    # operator text, filenames, raw samples, incident times or limits as labels.
    facts = {k: state[k] for k in ("status", "issues", "active_thresholds", "thresholds_held")}
    facts["configured_limits"] = sorted(state["limits"])
    scope = "Synthetic Sentinel demo" if demo else "Offline Sentinel snapshot"
    text = (
        scope + " for Hermes. Only the final state is shown. "
        "Empty configured_limits means no environmental thresholds were checked. "
        "Held alarms remain unresolved.\n"
        + json.dumps(facts, sort_keys=True, separators=(",", ":"))
        + "\nSuggest one check for a human operator. Text only. Do not use tools, "
        "send alerts, change settings or clear alarms.\n"
    )
    # Bind the source as well as the message. A change to a reading or the
    # evaluation clock can leave every disclosed category unchanged.
    binding = ["sentinel-hermes-v1", sha256(raw).hexdigest(), now, state["limits"], text]
    review = sha256(json.dumps(binding, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return text, review


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid options. Use --help for the expected arguments.\n")


def main(argv=None):
    p = _Parser(description=__doc__, allow_abbrev=False)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--demo", action="store_true", help="Use a synthetic USB interruption")
    src.add_argument("--stdin", action="store_true", help="Read sanitized JSONL for one node")
    p.add_argument("--now", type=int, help="UTC seconds for evaluating the snapshot")
    p.add_argument("--temperature-f", nargs=2, type=float, metavar=("LOW", "HIGH"))
    p.add_argument("--humidity-pct", nargs=2, type=float, metavar=("LOW", "HIGH"))
    p.add_argument("--approve", metavar="REVIEW_ID", help="Print the matching message only")
    opts = p.parse_args(argv)
    if opts.demo == (opts.now is not None):
        p.error("Use --now with --stdin only")
    try:
        if opts.demo:
            frames = list(telemetry.fixture())[:3]
            stream = BytesIO(b"".join(json.dumps(f).encode() + b"\n" for f in frames))
            now = frames[-1]["scrape_s"]
        else:
            stream, now = sys.stdin.buffer, opts.now
        text, review = prepare(stream, now=now, temperature_f=opts.temperature_f,
                               humidity_pct=opts.humidity_pct, demo=opts.demo)
    except (ValueError, OSError):
        p.exit(2, "Snapshot refused. Check the JSONL schema, size, clock and limits.\n")
    if opts.approve is None:
        print("Local preview for Hermes. No message sent.\n" + text, file=sys.stderr)
        print("Local review ID:", review, file=sys.stderr)
    elif opts.approve != review:
        p.exit(2, "Review ID mismatch. Preview the snapshot again.\n")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
