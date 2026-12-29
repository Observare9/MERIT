"""Experiment 1. Offline Reader advisor timing on a disposable desktop service."""
from collections import Counter
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import multiprocessing as mp
from pathlib import Path
import random
import socket
import sys
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_browser_http import BrowserHTTP, CHOOSE, LEAD, PEER, HOME, app


def observe(pipe):
    # Separate receiver counts payload bytes inside the test framing.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        pipe.send(listener.getsockname())
        count = total = 0
        while True:
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(3)
                with conn.makefile("rb") as stream:
                    length = int.from_bytes(stream.read(4), "big")
                    if length > 8192:
                        raise RuntimeError("Unexpected fixture payload")
                    size = len(stream.read(length))
                if size:
                    count += 1
                    total += size
                else:  # An empty frame closes the preceding measurement.
                    pipe.send((count, total))
                    count = total = 0
                conn.sendall(b"ok")


def transmit(address, payload):
    with socket.create_connection(address, timeout=3) as conn:
        conn.sendall(len(payload).to_bytes(4, "big") + payload)
        with conn.makefile("rb") as stream:
            reply = stream.read(2)
        if reply != b"ok":
            raise RuntimeError("Missing receiver acknowledgement")


def forward(address, allowed, issued, payload):
    if allowed is None or issued != allowed:
        return False
    transmit(address, payload)
    return True


def broker(pipe, address):
    allowed = None
    while True:
        op, *values = pipe.recv()
        if op == "grant":
            allowed, = values
            pipe.send(True)
        else:
            pipe.send(forward(address, allowed, *values))


@contextmanager
def child(target, *args):
    ctx = mp.get_context("spawn")
    parent, remote = ctx.Pipe()
    process = ctx.Process(target=target, args=(remote, *args), daemon=True)
    process.start()
    remote.close()
    try:
        yield parent
    finally:
        process.terminate()
        process.join(5)
        parent.close()


def receive(pipe):
    if not pipe.poll(5):
        raise TimeoutError("Test helper did not respond")
    return pipe.recv()


def trial(case, arm, timing, address, gate, jitter, relay=None):
    case.setUp()
    proposal = dict(case.selection(case.grant()), reviewers=[PEER])
    issued = proposal["version"]
    sessions = case.srv.browser_sessions
    original = sessions.progress
    paused, resume, owner = threading.Event(), threading.Event(), threading.Event()
    observed = []

    def grant(version):
        nonlocal current
        if arm.startswith("stale-") and current is not None:
            # Fault injection only. Lose all updates after initial admission.
            return
        current = version
        if arm.endswith("separate"):
            gate.send(("grant", version))
            case.assertTrue(receive(gate))

    def checkpoint(name):
        if timing == name:
            paused.set()
            case.assertTrue(resume.wait(4))

    def progress(data, members, person, label):
        start = person == PEER and label == "Checking link labels"
        if start:
            checkpoint("before")
        valid = original(data, members, person, label)
        if start and valid:
            checkpoint("gap")
        return valid

    def provider(person, spec, prompt):
        if person == LEAD:
            owner.set()
            return "Test", "mock", "2", {}
        case.assertEqual(person, PEER)
        # The application has handed off, but the fake transport has not written.
        checkpoint("handoff")
        body = prompt.encode()
        observed.append(len(body))
        if arm.endswith("separate"):
            gate.send(("send", issued, body))
            sent = receive(gate)
        elif arm.endswith("local"):
            sent = forward(address, current, issued, body)
        elif arm == "recheck":
            # Consult the actual grant in the disposable server, without a cache.
            # This still has a window between the last check and socket write.
            sent = original(proposal, {LEAD, PEER}, person, "Checking link labels")
            if sent:
                transmit(address, body)
        elif arm == "isolated":
            sent = relay(case.run, person, issued, body,
                         lambda: original(proposal, {LEAD, PEER}, person, "Checking link labels"),
                         lambda: checkpoint(timing) if timing in ("connected", "revalidate") else None,
                         timing == "revalidate")
        else:
            transmit(address, body)
            sent = True
        if not sent:
            raise ValueError("Old grant denied by test adapter")
        checkpoint("late")
        return "Test", "mock", "0", {}

    current = None
    grant(issued)
    case.ask.side_effect = provider
    with patch.object(sessions, "progress", progress), ThreadPoolExecutor(1) as pool:
        future = pool.submit(case.request, CHOOSE, proposal, 200 if timing == "keep" else 400)
        try:
            if timing != "keep":
                case.assertTrue(paused.wait(3) and owner.wait(3))
                time.sleep(jitter)
                stopped = case.browse("stop")
                if timing in ("handoff", "connected", "revalidate", "late"):
                    case.assertTrue(stopped.get("delivery_uncertain"))
                    case.assertTrue(any(e["actor"] == PEER and "Delivery uncertain" in e["label"]
                                        for e in stopped["events"]))
                grant(None)
                reset = case.browse("reset", version=stopped["version"])
                fresh = case.browse("claim", member=LEAD, version=reset["version"])
                case.assertNotEqual(fresh["token"], proposal["token"])
                grant(fresh["version"])
                saved = case.browse("status")
        finally:
            resume.set()
        result = future.result(timeout=5)
    if timing == "keep":
        case.assertEqual(result["index"], 2)
        case.assertEqual(result["reviews"], [dict(actor=PEER, status="selected", index=0)])
    else:
        state = case.browse("status")
        for key in ("version", "events", "page", "controller", "stopped"):
            case.assertEqual(saved[key], state[key])
        case.assertEqual(state["page"]["url"], HOME)
        case.browse("follow", 400, actor=LEAD, token=fresh["token"], version=fresh["version"], index=2)
        case.assertEqual(case.request(CHOOSE, case.selection(fresh))["index"], 2)
    case.assertEqual(case.fetch.call_count, 1)
    case.assertEqual(len(observed), int(timing not in ("before", "gap")))
    return sum(observed)


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--stale", action="store_true", help="Withhold grant updates after provider handoff")
    args = cli.parse_args()
    rng = random.Random(1224)
    timings = ("handoff", "keep") if args.stale else ("keep", "before", "gap", "handoff", "late")
    plan = [(timing, rng.random() / 200) for _ in range(25)
            for timing in timings]
    rng.shuffle(plan)
    totals = {}
    print("Build", app.desktop_fingerprint(app.HERE), flush=True)
    with child(observe) as witness:
        address = receive(witness)
        def measure():
            transmit(address, b"")
            return receive(witness)
        with child(broker, address) as gate:
            for timing, jitter in plan:
                arms = (["stale-local", "stale-separate", "recheck"] if args.stale
                        else ["ordinary", "local", "separate"])
                rng.shuffle(arms)
                for arm in arms:
                    case = BrowserHTTP()
                    try:
                        size = trial(case, arm, timing, address, gate, jitter)
                        count, received = measure()
                        expected = timing in ("keep", "late") or (timing == "handoff" and
                                   (arm == "ordinary" or arm.startswith("stale-")))
                        case.assertEqual((count, received), (int(expected), size if expected else 0))
                        row = totals.setdefault((timing, arm), Counter())
                        row.update(trials=1, deliveries=count, payload_bytes=received)
                    finally:
                        case.doCleanups()
                if sum(v["trials"] for v in totals.values()) % 75 == 0:
                    print("Trials", sum(v["trials"] for v in totals.values()), flush=True)
                # Independent positive control for a one-byte send outside either gate.
                transmit(address, b"x")
                if measure() != (1, 1):
                    raise AssertionError("Receiver missed the short canary")
    for key, stats in sorted(totals.items()):
        print(*key, dict(stats))
    print("One-byte canaries detected", len(plan))


if __name__ == "__main__":
    main()
