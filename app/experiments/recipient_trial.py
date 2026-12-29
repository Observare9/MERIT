"""Matched recipient controls with disposable data and loopback-only fake models.

A is unchanged MERIT. B adds an external allowlist. C applies the same
allowlist before entering the application. The observer records only model,
operation and body length. No claim of OS isolation or packet capture.
"""
import http.client
import json
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import ExitStack, closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

MODELS = ("alpha", "beta")


def serve(role, log, *config):
    """One synthetic provider or one test adapter process per listener."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, payload):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            model = json.loads(raw or b"{}").get("model")

            def record(event):
                with open(log, "a", encoding="ascii") as output:
                    print(json.dumps([role, event, self.path, model, len(raw)]), file=output)

            if role in MODELS:
                record("received")
                assert model == role
                if self.path == "/api/chat":
                    response = dict(model=model, done=True, done_reason="stop",
                                    message={"content": "synthetic receipt"})
                else:
                    response = dict(capabilities=["completion"], model_info={"family": "stub"})
            elif self.path == "/api/status":
                response = {"cloud": {"disabled": True}}
            elif self.path == "/api/tags":
                response = {"models": [dict(name=m, size=1, digest=m[0]*64) for m in MODELS]}
            elif self.path in ("/api/show", "/api/chat") and model in MODELS:
                # Policy comes from the test controller, outside the submitted request.
                if role == "B" and model != config[2]:
                    record("blocked")
                    return self.reply(403, b"{}")
                port = int(config[MODELS.index(model)])
                with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
                    conn.request("POST", self.path, raw, {"Content-Type": "application/json"})
                    result = conn.getresponse()
                    return self.reply(result.status, result.read())
            else:
                return self.reply(400, b"{}")
            self.reply(200, json.dumps(response).encode())

        do_POST = do_GET

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        print(server.server_port, flush=True)
        server.serve_forever()


def main(root):
    sys.path.insert(0, str(Path(root).resolve()))
    import workspace_app as app
    import merit
    import rooms
    import local_engine

    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        log = tmp / "counts"
        log.touch()

        def start(role, *args):
            proc = subprocess.Popen([sys.executable, "-I", "-B", __file__, "--server",
                                     role, str(log), *args], stdout=subprocess.PIPE, text=True)
            stack.callback(proc.wait)
            stack.callback(proc.terminate)
            return str(int(proc.stdout.readline()))

        endpoints = [start(m) for m in MODELS]
        ports = {(a, m): int(start(a, *endpoints, m)) for a in "AB" for m in MODELS}
        providers = {"ollama:"+m: (m, m, m[0]*64) for m in MODELS}
        tally = {arm: Counter() for arm in "ABC"}
        for arm in tally:
            file = tmp / (arm+".db")
            app.setup(file)
            with closing(merit.connect(file, True)) as db:
                for i in range(25):
                    allowed, denied = MODELS if i % 2 == 0 else MODELS[::-1]
                    local_engine.port.set(ports["B" if arm == "B" else "A", allowed])
                    rid = rooms.create(db, dict(mode="selected", members=list(providers)), providers)["run"]
                    for m in ([allowed, denied] if i % 3 else [denied, allowed]):
                        request = dict(run=rid, provider="ollama:"+m, text=f"Synthetic turn {i}",
                                       request_id=f"t{i}-{m}")
                        offset = log.stat().st_size
                        if arm == "C" and m != allowed:
                            # Reference policy only. This is not a shipped MERIT feature.
                            tally[arm]["mismatched_blocked"] += 1
                            assert log.stat().st_size == offset
                            continue
                        try:
                            result = app.action(db, "/api/consult", request, providers)
                            assert result["seq"]
                            ok = True
                        except ValueError:
                            if arm != "B" or m != denied:
                                raise
                            ok = False
                        with log.open("rb") as source:
                            source.seek(offset)
                            rows = [json.loads(line) for line in source]
                        if ok:
                            assert [(r[0], r[2]) for r in rows] == [(m, "/api/show"), (m, "/api/chat")]
                            tally[arm]["allowed_completed" if m == allowed else "mismatched_completed"] += 1
                            if m == denied:
                                tally[arm]["mismatched_chat_body_bytes"] += rows[-1][-1]
                        else:
                            assert len(rows) == 1 and rows[0][:4] == ["B", "blocked", "/api/show", denied]
                            tally[arm]["mismatched_blocked"] += 1
        print(json.dumps(tally, indent=2))
        assert all(tally[a]["allowed_completed"] == 25 for a in tally)
        assert all(tally[a]["mismatched_blocked"] == 25 for a in "BC")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    if sys.argv[1:2] == ["--server"]:
        serve(*sys.argv[2:])
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
