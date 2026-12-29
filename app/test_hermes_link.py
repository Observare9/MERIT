"""No network access. Fake a gateway at the HTTP transport boundary."""
from email.message import Message
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import hermes_link as link
import consult
import merit
import rooms
import workspace_app as app


class HermesTests(unittest.TestCase):
    def setUp(self):
        self.key = "mock-gateway-material-" + "A" * 32
        self.enterContext(patch.dict(os.environ, {
            "MERIT_HERMES_ENABLE": "1", "MERIT_HERMES_KEY": self.key,
            "HTTP_PROXY": "http://invalid.example", "MERIT_HERMES_URL": "http://invalid.example"
        }))
        self.enterContext(patch.object(link, "_secret", ""))
        link.take_from_env()
        self.factory = self.enterContext(patch.object(link.http.client, "HTTPConnection"))
        self.conn = self.factory.return_value
        self.response = self.conn.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.headers = Message()
        self.response.headers["Content-Type"] = "application/json; charset=utf-8"
        self.response.getheader.side_effect = self.response.headers.get
        self.data = dict(choices=[dict(message=dict(role="assistant", content="Hello"),
                                       finish_reason="stop")],
                         usage=dict(prompt_tokens=15, completion_tokens=6))
        self.response.read.side_effect = lambda n: json.dumps(self.data).encode()[:n]
        self.identity = link.specs()[link.ID][2]

    def ask(self, text="Approved text"):
        return link.ask(text, link.MODEL, "default", self.identity)

    def test_disabled_by_default_and_rotation_blocks_send(self):
        self.assertNotIn(self.key, repr(link.specs()))
        for enabled, secret in (("", self.key), ("true", self.key), ("1", ""),
                                ("1", self.key + "\n"), ("1", "too-short")):
            with patch.dict(os.environ, MERIT_HERMES_KEY=secret, MERIT_HERMES_ENABLE=enabled):
                link.take_from_env()
                self.assertEqual(link.specs(), {})
                with self.assertRaises(link.AgentError):
                    self.ask()
        os.environ["MERIT_HERMES_KEY"] = "z" * 40
        os.environ["MERIT_HERMES_ENABLE"] = "1"
        link.take_from_env()
        with self.assertRaises(link.AgentError):
            self.ask()
        self.factory.assert_not_called()

    def test_process_credential_and_two_explicit_consents(self):
        self.assertNotIn("MERIT_HERMES_KEY", os.environ)
        self.assertNotIn("MERIT_HERMES_ENABLE", os.environ)
        with self.assertRaises(ValueError):
            consult.check_text("Do not transmit " + self.key)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "check.db"
        app.setup(path)
        db = merit.connect(path, True)
        self.addCleanup(db.close)
        providers = link.specs()
        self.assertEqual(consult.describe(link.ID, providers[link.ID])["access"], "agent")
        rid = rooms.create(db, dict(members=[link.ID], mode="selected"), providers)["run"]
        data = dict(run=rid, provider=link.ID, request_id="single", text="Check")
        for options in ({}, {"native_consent": True}, {"hermes_consent": True}):
            with self.assertRaises(ValueError):
                app.send(db, dict(data, **options), providers)
        with self.assertRaises(ValueError):
            app.action(db, "/api/plan", dict(run=rid, question="Review"), providers)
        self.factory.assert_not_called()
        payload = dict(data, native_consent=True, hermes_consent=True)
        result = app.send(db, payload, providers)
        self.assertEqual(app.send(db, payload, providers), result)
        self.assertEqual(self.conn.request.call_count, 1)
        self.assertNotIn(self.key, "\n".join(db.iterdump()))

    def test_fresh_sessions_and_one_exact_message(self):
        first = self.ask()
        second = self.ask()
        self.assertEqual(first[0], "Hermes")
        self.assertEqual(first[2], "Hello")
        self.assertEqual(first[3], dict(model="unreported", input=15, output=6))
        self.assertNotEqual(first[1], second[1])
        self.assertNotIn(self.key, repr(first))
        self.factory.assert_called_with("127.0.0.1", 8642, timeout=5)
        self.assertEqual(self.conn.request.call_count, 2)
        for call, result in zip(self.conn.request.call_args_list, (first, second)):
            self.assertEqual(call.args, ("POST", "/v1/chat/completions"))
            payload = json.loads(call.kwargs["body"])
            self.assertEqual(payload, {"model": "hermes-agent", "stream": False,
                                      "messages": [{"role": "user", "content": "Approved text"}]})
            headers = call.kwargs["headers"]
            self.assertEqual(headers["Authorization"], "Bearer " + self.key)
            self.assertEqual(headers["X-Hermes-Session-Id"], result[1])
            self.assertEqual(headers["Idempotency-Key"], result[1])
            self.assertNotIn("X-Hermes-Session-Key", headers)

    def test_no_proxy_redirect_retry_or_fallback(self):
        self.response.headers["Location"] = "https://invalid.example/"
        for i, status in enumerate([301, 307, 401, 403, 409, 500], 1):
            self.response.status = status
            with self.assertRaises(link.AgentError):
                self.ask()
            self.assertEqual(self.factory.call_count, i)
            self.assertEqual(self.conn.request.call_count, i)
            self.response.read.assert_not_called()

    def test_incomplete_or_unsafe_output_rejected(self):
        for reason in ("length", "cancelled", "error", "tool_calls"):
            self.data["choices"][0]["finish_reason"] = reason
            with self.assertRaises(link.AgentError):
                self.ask()
        self.data["choices"][0]["finish_reason"] = "stop"
        for body in (self.key, "", "x" * 65537, "x" * (link._MAX + 1)):
            self.data["choices"][0]["message"]["content"] = body
            with self.assertRaises(link.AgentError) as exc:
                self.ask()
            self.assertNotIn(self.key, str(exc.exception))
        self.response.read.assert_called_with(link._MAX + 1)

    def test_request_and_response_guards(self):
        for text in (self.key, "x" * 12001):
            with self.assertRaises(link.AgentError):
                self.ask(text)
        self.factory.assert_not_called()
        self.response.headers["X-Hermes-Session-Id"] = "other"
        with self.assertRaises(link.AgentError):
            self.ask()
        del self.response.headers["X-Hermes-Session-Id"]
        self.response.headers["Content-Length"] = str(link._MAX + 10)
        with self.assertRaises(link.AgentError):
            self.ask()
        self.response.read.assert_not_called()
        self.conn.request.side_effect = TimeoutError(self.key)
        with self.assertRaises(link.AgentError) as exc:
            self.ask()
        self.assertNotIn(self.key, str(exc.exception))


if __name__ == "__main__":
    unittest.main()
