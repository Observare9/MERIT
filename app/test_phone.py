"""Synthetic loopback integration only. No Tailscale, providers or real user data."""
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

import merit
import phone
import workspace_app


HOST = "sample.test-tail.ts.net"
LOGIN = "tester@example.com"


class PhoneTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "phone.db"
        workspace_app.setup(self.path)
        mock = patch("phone.consult.discover", return_value={})
        discover = mock.start()
        self.addCleanup(mock.stop)
        self.srv = phone.server(self.path, HOST, LOGIN, port=0)
        discover.assert_called_once_with(True, True, isolated=True)
        self.addCleanup(self.srv.server_close)
        self.worker = Thread(target=self.srv.serve_forever, args=(0.025,), daemon=True)
        self.worker.start()
        self.addCleanup(self.worker.join, 2)
        self.addCleanup(self.srv.shutdown)

    def request(self, path, data=None, overrides=None, extra=(), method=None):
        headers = {"Host": HOST, "Tailscale-User-Login": LOGIN}
        body = b""
        if data is not None:
            body = json.dumps(data).encode()
            headers.update({"Origin": "https://" + HOST, "Content-Type": "application/json",
                            "Content-Length": str(len(body)), "X-Merit": self.srv.token})
        headers.update(overrides or {})
        with closing(HTTPConnection(*self.srv.server_address, timeout=3)) as conn:
            conn.putrequest(method or ("POST" if body else "GET"), path, skip_host=True)
            for key, value in [*headers.items(), *extra]:
                if value is not None:
                    conn.putheader(key, value)
            conn.endheaders(body)
            response = conn.getresponse()
            payload = response.read()
            if response.getheader("Content-Type", "").startswith("application/json"):
                payload = json.loads(payload)
            return response.status, payload

    def test_identity_required_even_for_assets_and_unknown_methods(self):
        for path in ["/", "/app.js", "/api/state", "/api/run?id=x"]:
            for login in [None, "other@example.com", LOGIN + ",user", LOGIN.upper()]:
                self.assertEqual(self.request(path, overrides={"Tailscale-User-Login": login})[0], 403)
        self.assertEqual(self.request("/", method="OPTIONS")[0], 403)
        self.assertEqual(self.request("/")[0], 200)

    def test_no_conflicting_headers(self):
        for key, value in [("Host", HOST), ("Tailscale-User-Login", LOGIN),
                           ("Origin", self.srv.origin), ("X-Merit", self.srv.token)]:
            self.assertEqual(self.request("/api/create", {"title": "T"}, extra=[(key, value)])[0], 403)

    def test_host_origin_and_csrf(self):
        for changes in [{"Host": "127.0.0.1:8767"}, {"Host": HOST + ".invalid"},
                        {"Origin": "http://" + HOST}, {"Origin": None},
                        {"Origin": "https://other.test-tail.ts.net"}, {"Sec-Fetch-Site": "cross-site"},
                        {"X-Merit": None}, {"X-Merit": "random"}, {"Content-Type": "text/plain"}]:
            self.assertEqual(self.request("/api/create", {"title": "T"}, changes)[0], 403)
        self.assertEqual(self.request("/api/state", overrides={"Origin": "null"})[0], 403)
        self.assertFalse(self.request("/api/state")[1]["runs"])

    def test_phone_metadata_and_shared_database(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")
        with closing(merit.connect(self.path, True)) as db, db:
            db.execute("INSERT INTO workspace VALUES ('profiles',?)", ('[{"name":"Private"}]',))
        ok, state = self.request("/api/state")
        self.assertEqual(ok, 200)
        self.assertTrue(state["phone"])
        self.assertFalse(state["desktop"])
        self.assertEqual(state["profiles"], [])
        self.assertNotIn("instance", state)
        self.assertNotIn(LOGIN, json.dumps(state))
        code, result = self.request("/api/create", {"title": "T"}, {"X-Merit": state["token"]})
        self.assertEqual(code, 200)
        rid = result["run"]
        note = {"run": rid, "request_id": "n1", "client": "phone", "text": "sample note"}
        self.assertEqual(self.request("/api/note", note)[0], 200)
        with closing(merit.connect(self.path)) as db:
            self.assertEqual(merit.require_run(db, rid)["title"], "T")
            self.assertEqual(db.execute("SELECT body FROM events").fetchone()[0], "sample note")
        self.assertEqual(self.request("/api/run?id=" + rid)[0], 200)

    def test_administrative_apis_blocked(self):
        for path in ["/api/backup", "/snapshot?id=test", "/api/archive", "/api/archive?q=abc",
                     "/api/connector?id=test", "/api/new-admin"]:
            self.assertEqual(self.request(path)[0], 403)
        for path in ["/api/shutdown", "/api/restore", "/api/archive/remove", "/api/archive/import",
                     "/api/document", "/api/rename", "/api/profiles", "/api/checkpoint", "/api/demo"]:
            self.assertEqual(self.request(path, {})[0], 403)
        self.assertEqual(self.request("/api/state")[0], 200)

    def test_invalid_startup_never_binds(self):
        with patch("phone.workspace_app.server") as start:
            for host in ["example.org", "*.ts.net", "sample.ts.net", "https://" + HOST, HOST + ":443"]:
                with self.assertRaises(ValueError):
                    phone.server(self.path, host, LOGIN)
            for login in ["", "*", "tester,other", "alice\nbob", "a@b@c"]:
                with self.assertRaises(ValueError):
                    phone.server(self.path, HOST, login)
            with self.assertRaises(ValueError):
                phone.server(self.path, HOST, LOGIN, port=8766)
            with self.assertRaises(ValueError):
                phone.server(self.path.with_suffix(".missing"), HOST, LOGIN)
            start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
