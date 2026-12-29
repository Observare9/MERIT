"""Run python -B perf_gate.py to gate local team-chat service latency.

Real loopback HTTP, routing, writes, chat reads, backup and restored receipts.
Synthetic temporary journal and instant fake inference only. Excludes browser
rendering, model time, remote traffic and production-sized recovery workloads.
"""
from contextlib import closing, contextmanager
import http.client
import json
from pathlib import Path
import tempfile
import threading
from time import perf_counter_ns
from unittest.mock import patch
from urllib.parse import urlsplit

from benchmark import timings
import operations
import verify_upgrade
import workspace_app as app


PROVIDERS = {"chatgpt:mini:fixture": ("First", "mini", "fixture"),
             "ollama:fixture": ("Second", "fixture", "mock-digest")}
SAMPLES = 24
# Local regression targets, not production service guarantees.
LIMITS_MS = {"turn": 250, "receipt": 125, "restore": 2500}


class FixtureHandler(app.Handler):
    """Only the fixture client may use this short-lived loopback server."""
    def handle_app(self, write):
        paths = ("/api/room", "/api/plan", "/api/consult", "/api/receipt") if write else ("/api/run",)
        if self.headers.get("X-Merit") != self.server.token or urlsplit(self.path).path not in paths:
            return self.reply({"error": "Fixture route unavailable"}, 403)
        return super().handle_app(write)


@contextmanager
def running(path):
    with app.server(path, 0, PROVIDERS) as srv:
        srv.RequestHandlerClass = FixtureHandler
        thread = threading.Thread(target=srv.serve_forever, args=(.01,))
        thread.start()
        try:
            yield srv
        finally:
            srv.shutdown()
            thread.join()


def request(srv, route, data=None):
    headers = {"Origin": srv.origin, "X-Merit": srv.token, "Content-Type": "application/json"}
    body = None if data is None else json.dumps(data)
    with closing(http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)) as client:
        client.request("GET" if data is None else "POST", "/api/" + route, body, headers)
        response = client.getresponse()
        raw = response.read()
        if response.status != 200 or len(raw) != int(response.getheader("Content-Length")):
            raise RuntimeError(f"Fixture request failed at {route.split('?')[0]} ({response.status}).")
        return json.loads(raw)


def echo(provider, spec, prompt, **kwargs):
    return "Fixture", "mock", "Reply to " + prompt, {}


def exercise(srv, count, elapsed):
    run = request(srv, "room", dict(mode="selected", members=list(PROVIDERS)))["run"]
    saved = []
    for index in range(count):
        question = f"What color is sample {index}?"
        start = perf_counter_ns()
        plan = request(srv, "plan", dict(run=run, question=question))
        if plan["calls"] != 1 or plan["lead"] not in PROVIDERS or plan["prompt"] != question:
            raise RuntimeError("A simple turn must use one eligible participant and its exact question.")
        identity = dict(run=run, provider=plan["lead"], request_id=f"perf-{index}", return_reply=True)
        result = request(srv, "consult", dict(identity, text=plan["prompt"]))
        chat = request(srv, "run?id=" + run)
        elapsed["turn"].append(perf_counter_ns() - start)
        seq = result["seq"]
        answer = "Reply to " + question
        rows = [e for e in chat["events"] if e.get("reply_to") == seq]
        if (result["answer"] != answer or len(rows) != 1 or rows[0]["body"] != answer
                or rows[0].get("providerId") != plan["lead"]):
            raise RuntimeError("Chat transcript differs from the expected reply.")
        saved.append((identity, dict(result, state="saved")))
    return saved


def summarize(elapsed):
    # Single restore is an absolute gate. Other phases use nearest-rank p95.
    report = {phase: dict(timings(elapsed[phase]), limit_ms=limit)
              for phase, limit in LIMITS_MS.items()}
    failed = [phase for phase, data in report.items() if data["p95_ms"] > data["limit_ms"]]
    return dict(scope="Synthetic team chat over loopback HTTP with fake inference",
                measurements=report, failures=failed, passed=not failed)


def run(count=SAMPLES):
    if type(count) is not int or not 1 <= count <= SAMPLES:
        raise ValueError("Invalid fixture size.")
    elapsed = {phase: [] for phase in LIMITS_MS}
    with tempfile.TemporaryDirectory() as folder, patch.object(app.consult, "ask", side_effect=echo) as ask:
        source = Path(folder) / "source.db"
        backup = Path(folder) / "backup.db"
        restored = Path(folder) / "restored.db"
        with running(source) as srv:
            saved = exercise(srv, count, elapsed)
        if ask.call_count != count:
            raise RuntimeError("Unexpected provider count.")
        ask.side_effect = RuntimeError("A restore attempted inference.")
        digest = verify_upgrade.content_digest(source)
        operations.copy_db(source, backup)
        start = perf_counter_ns()
        operations.copy_db(backup, restored)
        verified = verify_upgrade.verify_match(restored, digest)
        elapsed["restore"].append(perf_counter_ns() - start)
        if verified["linked"] != count:
            raise RuntimeError("Restored send count differs.")
        with running(restored) as srv:
            for identity, expected in saved:
                start = perf_counter_ns()
                receipt = request(srv, "receipt", identity)
                elapsed["receipt"].append(perf_counter_ns() - start)
                if receipt != expected:
                    raise RuntimeError("Restored receipt mismatch.")
        if ask.call_count != count or verify_upgrade.content_digest(restored) != digest:
            raise RuntimeError("Recovery repeated work or changed the journal.")
    return summarize(elapsed)


def main():
    report = run()
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
