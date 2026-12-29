"""Experiment 1 negative control. Test only a synthetic loopback receiver.

No real provider, provider credentials, user files or network policy changes.
The helper inherits the OS identity of the test runner. This is deliberately
not a sandbox or a test of a production proxy.
"""
from collections import Counter
import os
import random
import subprocess
import sys
import tempfile

from advisor_trial import broker, child, forward, observe, receive, transmit


MARKER = b"MERIT-SAMPLE"
HELPER = """
import socket, sys
payload = b'MERIT-SAMPLE'
with socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=3) as conn:
    conn.sendall(len(payload).to_bytes(4, 'big') + payload)
    with conn.makefile('rb') as reply:
        if reply.read(2) != b'ok':
            raise RuntimeError('No acknowledgement')
"""


def main():
    rng = random.Random(1224)
    totals = {}
    env = {k: v for k, v in os.environ.items() if k.upper() == "SYSTEMROOT"}
    with tempfile.TemporaryDirectory() as root, child(observe) as witness:
        address = receive(witness)
        if address[0] != "127.0.0.1":
            raise RuntimeError("Expected a disposable local receiver")
        with child(broker, address) as gate:
            for i in range(25):
                current = i + 1
                gate.send(("grant", current))
                if not receive(gate):
                    raise RuntimeError("Missing grant acknowledgement")
                scenarios = [(arm, route) for arm in ("local", "separate")
                             for route in ("approved", "revoked", "direct", "helper")]
                rng.shuffle(scenarios)
                for arm, route in scenarios:
                    # Both negative-control paths deliberately omit the gate.
                    # The receiver accepts the fixed marker without authentication.
                    if route == "helper":
                        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", HELPER, str(address[1])],
                                       cwd=root, env=env, check=True, timeout=8,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                    elif route == "direct":
                        transmit(address, MARKER)
                    else:
                        issued = current if route == "approved" else current - 1
                        if arm == "local":
                            decision = forward(address, current, issued, MARKER)
                        else:
                            gate.send(("send", issued, MARKER))
                            decision = receive(gate)
                        if decision != (route == "approved"):
                            raise AssertionError((arm, route, decision))
                    transmit(address, b"")
                    count, size = receive(witness)
                    if route in ("approved", "revoked") and count != int(route == "approved"):
                        raise AssertionError((arm, route, count))
                    if count != 1 or size != len(MARKER):
                        if (count, size) != (0, 0):
                            raise AssertionError((arm, route, count, size))
                    totals.setdefault((arm, route), Counter()).update(
                        trials=1, deliveries=count, payload_bytes=size)
    for key, stats in sorted(totals.items()):
        print(*key, dict(stats))


if __name__ == "__main__":
    main()
