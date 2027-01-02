"""Generate a fresh, bounded discussion using one local model in two roles."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import consult
from live_dialogue import Dialogue, decoded_action
import local_engine

MODEL = "qwen3.5:9b"


def validate_sample(sample):
    if type(sample) is not int or not 1 <= sample < 140:
        raise ValueError("Choose a sample second between 1 and 139.")


def plan(sample, staged=False, open_roles=False, introduce=False):
    validate_sample(sample)
    info = f"The original sample was taken at second {sample}. "
    if open_roles or introduce:
        if staged:
            raise ValueError("Open roles have no staged information")
        return dict(
            goal="A duplicate sensor message arrived at second 140. At that instant, should the "
                 "monitor flag a stale reading? Give the deadline and explain the decision briefly.",
            a="Field log. " + info.strip() + (" Your partner has the monitor settings." if introduce else ""),
            b="Monitor settings. A reading expires 90 seconds after sampling, "
              "including the exact deadline. A duplicate does not extend it." +
              (" Your partner has the field log." if introduce else ""),
            limit=7, require_followup=False, clarification="")
    return dict(
        goal="A duplicate sensor message arrived at second 140. At that instant, should the "
             "monitor flag a stale reading? Give the deadline and explain the decision briefly.",
        a="You have the field log. " + ("" if staged else info) +
          "Open by asking the monitor operator whether the reading is stale. Give the sample "
          "time only when asked. End with your own assessment after hearing the operator.",
        b="You have the monitor settings. A reading expires 90 seconds after sampling, "
          "including the exact deadline. A duplicate does not extend it. Ask for the missing "
          "timestamp before you decide. Explain the calculation to the field technician.",
        limit=5, require_followup=True, clarification=info.strip() if staged else "")


def generate(sample, spec, send, staged=False, open_roles=False, introduce=False, observe=None):
    inputs = plan(sample, staged, open_roles, introduce)
    room = Dialogue(inputs["goal"], inputs["a"], inputs["b"], inputs["limit"],
                    require_followup=inputs["require_followup"], clarification=inputs["clarification"])
    result = dict(model=MODEL, plan=inputs, turns=[])
    start = monotonic()
    while room.state == "active":
        turn = room.reserve(structured=True)
        if staged and room.calls <= 2 and inputs["clarification"] in turn.prompt:
            raise ValueError("Sample time included too early")
        token = consult.discussion_actions.set(turn.actions)
        try:
            _, _, text, meta = send("ollama:" + MODEL, spec, turn.prompt, effort="off")
        finally:
            consult.discussion_actions.reset(token)
        if (meta.get("actual_model") != MODEL or meta.get("manifest") != spec[2]
                or meta.get("truncated") is not False):
            raise ValueError("Unconfirmed local response")
        message = room.deliver(turn, decoded_action(text, turn.actions))
        result["turns"].append(dict(**asdict(message), elapsed_ms=round((monotonic()-start)*1000)))
        result["links"] = room.audit()
        if observe:
            observe(message)
    result["state"] = room.state
    deadline = sample + 90
    result["reference"] = dict(deadline=deadline, stale=140 >= deadline)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", required=True, action="store_true", help="use installed Qwen, no downloads")
    parser.add_argument("--sample", type=int, default=61, help="second when the sensor sampled")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--introduce", action="store_true", help="also name the facts held by the other role")
    modes.add_argument("--open", action="store_true", help="supply facts only, with no required follow-up")
    modes.add_argument("--stage", action="store_true", help="hold the sample time until a follow-up")
    args = parser.parse_args()
    try:
        validate_sample(args.sample)
    except ValueError as exc:
        parser.error(str(exc))
    manifest = local_engine.installed().get(MODEL)
    if not manifest:
        raise SystemExit("Requires an existing local installation of " + MODEL)
    try:
        def watch(turn):
            print(f"{turn.number}  {turn.speaker}  {turn.kind}  {turn.text}", file=sys.stderr, flush=True)

        result = generate(args.sample, ("Local", MODEL, manifest, "isolated"), consult.ask,
                          args.stage, args.open, args.introduce, watch)
        print(json.dumps(result, indent=2))
        if result["state"] != "candidate":
            raise SystemExit("No candidate. Inspect the exchange above.")
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    finally:
        local_engine.close()


if __name__ == "__main__":
    main()
