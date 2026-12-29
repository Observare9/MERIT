"""Synthetic mixed room. Real CLI, journal, restore and MCP pipes, fake HTTP peer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from email.message import Message
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import hermes_link as link
import memory_reader
import merit
import operations
import participant_memory as memory
import workspace_app as app


class MixedRoom(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.tmp / "source.db"
        app.setup(self.source)
        self.db = self.enterContext(closing(merit.connect(self.source, True)))
        self.child_env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
        self.enterContext(patch.object(app.consult, "os")).getenv.return_value = None
        self.enterContext(patch.object(link, "os")).environ = {}
        self.enterContext(patch.object(link, "_secret", "synthetic-" + "x" * 40))
        self.enterContext(patch("socket.socket", side_effect=AssertionError("Unexpected socket")))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")))
        self.gateway = self.enterContext(patch.object(link.http.client, "HTTPConnection"))
        self.providers = {"claude": ("Reviewer", "fixture"), **link.specs()}
        self.run_id = app.action(self.db, "/api/room", dict(mode="selected",
            members=list(self.providers)), self.providers)["run"]

    def handoff(self, *args):
        return subprocess.run([sys.executable, "-E", "-s", "-B", "-m", "sentinel.handoff",
                               "--demo", *args], cwd=Path(__file__).resolve().parent,
                              capture_output=True, text=True, env=self.child_env, timeout=8)

    def consult(self, data):
        return app.action(self.db, "/api/consult", dict(data, run=self.run_id), self.providers)

    def board(self, provider, **options):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return memory.board(self.db, dict(run=self.run_id, provider=provider, **options),
                                self.providers)

    def export(self, name, pin):
        digest = pin["digest"]
        path = self.tmp / f"MERIT-memory-{name}-{digest[:12]}.txt"
        path.write_bytes(pin["text"].encode())
        config = subprocess.run([sys.executable, "-I", "-B", memory_reader.__file__, "config",
                                 path, digest], env=self.child_env, cwd=self.tmp,
                                capture_output=True, check=True, timeout=8)
        cmd, = json.loads(config.stdout)["mcpServers"].values()
        return [cmd["command"], *cmd["args"]]

    def read(self, cmd, version):
        messages = [
            dict(jsonrpc="2.0", id=0, method="initialize", params=dict(protocolVersion=version)),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=memory_reader.TOOL)),
        ]
        client = subprocess.run(cmd, input=b"".join(json.dumps(m).encode()+b"\n" for m in messages),
                                cwd=self.tmp, env=self.child_env, capture_output=True,
                                check=True, timeout=8)
        init, answer = map(json.loads, client.stdout.splitlines())
        self.assertEqual(init["result"]["protocolVersion"], version)
        self.assertEqual(answer["id"], 1)
        self.assertEqual(client.stderr, b"")
        return answer["result"]["content"][0]["text"]

    def test_review_to_gateway_to_scoped_snapshots_and_restore(self):
        # A private request in this very room must not be copied into the handoff.
        local_quote = "Review the timestamp"
        with patch.object(app.consult, "ask", return_value=("Reviewer", "fixture", local_quote, {})):
            local = self.consult(dict(provider="claude", text="PRIVATE_CANARY", request_id="local"))
        preview = self.handoff()
        self.assertEqual((preview.returncode, preview.stdout), (0, ""))
        review = preview.stderr.split()[-1]
        changed = self.handoff("--temperature-f", "60", "80", "--approve", review)
        self.assertEqual((changed.returncode, changed.stdout), (2, ""))
        approved = self.handoff("--approve", review)
        self.assertEqual((approved.returncode, approved.stderr), (0, ""))
        packet = approved.stdout
        self.assertIn("usb_disconnected", packet)
        self.assertNotIn(review, packet)
        request = dict(provider=link.ID, text=packet, request_id="snapshot")
        # Sentinel's local preview ID cannot grant gateway permission.
        with self.assertRaises(ValueError):
            self.consult(dict(request, native_consent=True, review_id=review))
        self.gateway.assert_not_called()
        request.update(native_consent=True, hermes_consent=True)
        quote = "Check the USB connector"
        reply = quote + ". Keep the alert open."
        conn = self.gateway.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        response.getheader.side_effect = response.headers.get
        response.read.return_value = json.dumps(dict(choices=[
            dict(finish_reason="stop", message=dict(role="assistant", content=reply))
        ])).encode()
        remote = self.consult(request)
        payload = json.loads(conn.request.call_args.kwargs["body"])
        self.assertEqual(payload, dict(model=link.MODEL, stream=False,
                                      messages=[dict(role="user", content=packet)]))
        one = dict(operation="pin", revision="", side="reply", turn=remote["seq"],
                   source_digest=memory.digest(reply), start=0, quote=quote)
        with self.assertRaises(ValueError):
            self.board("claude", **one)
        a = self.board("claude", **dict(one, turn=local["seq"], quote=local_quote,
                                        source_digest=memory.digest(local_quote)))
        b = self.board(link.ID, **one)
        first, second = self.export("reviewer", a), self.export("gateway", b)
        # Change the journal after export. Old files are independent snapshots.
        removed = self.board(link.ID, operation="remove", revision=b["revision"], index=0)
        self.assertEqual(removed["text"], "")
        restored = self.tmp / "restored.db"
        operations.copy_db(self.source, restored)
        with closing(merit.connect(restored, True)) as db:
            replay = dict(request, run=self.run_id)
            self.assertEqual(app.action(db, "/api/consult", replay, self.providers), remote)
            with self.assertRaises(ValueError):
                app.action(db, "/api/consult", dict(replay, text="Different packet"), self.providers)
            self.assertEqual(memory.board(db, dict(run=self.run_id, provider=link.ID),
                                          self.providers)["pins"], [])
        with ThreadPoolExecutor(2) as pool:
            x = pool.submit(self.read, first, "2025-03-26")
            y = pool.submit(self.read, second, "2025-11-25")
            for future, pin, expected in [(x, a, local_quote), (y, b, quote)]:
                text = future.result()
                self.assertEqual(text, pin["text"])
                intro, header, excerpt = text.splitlines()
                self.assertEqual(intro, memory_reader.INTRO)
                self.assertEqual(json.loads(header)["room"], self.run_id)
                self.assertEqual(json.loads(excerpt)["quote"], expected)
                for private in ("PRIVATE_CANARY", "usb_disconnected", "Keep the alert open", review):
                    self.assertNotIn(private, text)
        conn.request.assert_called_once()
        self.gateway.assert_called_once()

    def test_lost_gateway_reply_stays_uncertain_after_restore_and_rotation(self):
        conn = self.gateway.return_value
        conn.getresponse.side_effect = TimeoutError("Synthetic timeout after request")
        request = dict(run=self.run_id, provider=link.ID, request_id="uncertain",
                       text="Synthetic check", native_consent=True, hermes_consent=True)
        with self.assertRaises(app.UnconfirmedSend):
            self.consult(request)
        restored = self.tmp / "restored.db"
        operations.copy_db(self.source, restored)
        with closing(merit.connect(restored, True)) as db:
            self.assertEqual(app.action(db, "/api/receipt", request, self.providers),
                             {"state": "uncertain"})
            with self.assertRaisesRegex(ValueError, "already attempted"):
                app.action(db, "/api/consult", request, self.providers)
            with self.assertRaisesRegex(ValueError, "No confirmed exchanges"):
                app.action(db, "/api/handoff", request, self.providers)
            self.assertEqual(memory.board(db, request, self.providers)["pins"], [])
            # The same display name with a rotated gateway key is a different audience.
            with patch.object(link, "_secret", "rotated-" + "y" * 40):
                rotated = {**self.providers, **link.specs()}
                for path in ("/api/receipt", "/api/consult", "/api/handoff"):
                    with self.subTest(path=path), self.assertRaisesRegex(ValueError, "outside this chat"):
                        app.action(db, path, request, rotated)
                with self.assertRaisesRegex(ValueError, "outside this chat"):
                    memory.board(db, request, rotated)
        conn.request.assert_called_once()
        self.gateway.assert_called_once()
