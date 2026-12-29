"""Local UI fixture. Launch explicitly and use the printed test URL."""
from contextlib import closing
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
from urllib.parse import urlsplit

import workspace_app as app
from test_review_recovery import FIXTURE


class DemoHandler(app.Handler):
    def handle_app(self, write):
        path = urlsplit(self.path).path
        allowed = ("/api/council","/api/consult") if write else ("/api/run","/api/state","/api/revision","/api/roster")
        if path not in allowed and (write or path not in app.STATIC):
            # Match the main handler's bounded read before refusing on Windows.
            if write and not self.headers.get("Transfer-Encoding"):
                length=int(self.headers.get("Content-Length","0"))
                if 0<length<=128000:
                    self.rfile.read(length)
            return self.reply({"error":"Unavailable in the synthetic review demo."},403)
        return super().handle_app(write)


def fake(key, spec, prompt, **kwargs):
    answer = "A restore drill would test the proposal. Record how long it takes."
    if "Critique both" in prompt:
        answer = "Both peers want a restore drill. Add row-by-row verification."
    elif "Consider all" in prompt:
        if "delay-test" in prompt and not key.startswith("chatgpt"):
            time.sleep(25)
        answer = "REVISE | Missing restore time" if key.startswith("agy") else "APPROVE | Recovery passed"
    return "Fixture","mock",answer,{"actual_model":"Simulated"}


def main():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/"synthetic.db"
        with (app.server(path,0,FIXTURE) as srv, patch.object(app.consult,"ask",side_effect=fake),
              patch.object(app.connections,"claude_signed_in",return_value=True)):
            srv.desktop = True
            srv.RequestHandlerClass = DemoHandler
            with closing(app.merit.connect(path,True)) as db:
                for title in ("Complete review", "Stop and reload"):
                    run = app.rooms.create(db,dict(mode="selected",members=list(FIXTURE),title=title),FIXTURE)["run"]
                    print(title, srv.origin+"/#"+run,flush=True)
            print("Simulated providers only. Use delay-test in the second proposal. Ctrl+C quits.",flush=True)
            try:
                srv.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
