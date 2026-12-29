"""Opt-in MERIT phone endpoint for a single Tailscale Serve user. See PHONE.md."""
import argparse
from pathlib import Path
import re
import secrets
from urllib.parse import urlsplit

import consult
import workspace_app


DATABASE = Path(__file__).resolve().parent / "data" / "MERIT.db"
PORT = 8767
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOST = re.compile(rf"(?:{_LABEL}\.){{2,}}ts\.net", re.ASCII)
_LOGIN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.+@-]{0,253}", re.ASCII)
_READ = frozenset({
    "/api/state", "/api/revision", "/api/roster", "/api/run", "/api/search", "/api/library",
    "/api/document", "/api/find",
})
_WRITE = frozenset({
    "/api/create", "/api/note", "/api/consult", "/api/answer", "/api/context",
    "/api/route", "/api/github", "/api/room", "/api/plan",
})


class PhoneHandler(workspace_app.Handler):
    """Trust the identity header only on a dedicated, local Serve backend."""

    def _deny(self):
        self.close_connection = True
        lengths = self.headers.get_all("Content-Length", [])
        # Read only small, unambiguous POSTs before closing to avoid a reset on Windows.
        if (self.command == "POST" and len(lengths) == 1 and
                re.fullmatch(r"[0-9]{1,6}", lengths[0]) and int(lengths[0]) <= 128000
                and "Transfer-Encoding" not in self.headers and "Expect" not in self.headers):
            self.rfile.read(int(lengths[0]))
        self.reply({"error": "Phone access denied. Check the Serve identity or use the desktop."}, 403)
        return False

    def parse_request(self):
        if not super().parse_request():
            return False
        srv = self.server
        hdr = self.headers
        origins = hdr.get_all("Origin", [])
        fetch = hdr.get_all("Sec-Fetch-Site", [])
        if (self.client_address[0] != "127.0.0.1"
                or hdr.get_all("Host") != [srv.host]
                or hdr.get_all("Tailscale-User-Login") != [srv.phone_login]
                or origins not in ([], [srv.origin])
                or fetch not in ([], ["none"], ["same-origin"])
                or "Transfer-Encoding" in hdr or "Expect" in hdr):
            return self._deny()
        try:
            target = urlsplit(self.path)
        except ValueError:
            return self._deny()
        if target.scheme or target.netloc or target.fragment or not self.path.startswith("/"):
            return self._deny()
        if self.command == "GET":
            if target.path in _READ or target.path in workspace_app.STATIC:
                return True
        elif self.command == "POST":
            lengths = hdr.get_all("Content-Length", [])
            tokens = hdr.get_all("X-Merit", [])
            if (self.path in _WRITE and origins == [srv.origin]
                    and len(lengths) == 1 and re.fullmatch(r"[0-9]{1,6}", lengths[0])
                    and 1 <= int(lengths[0]) <= 128000
                    and len(hdr.get_all("Content-Type", [])) == 1
                    and hdr.get_content_type() == "application/json"
                    and len(tokens) == 1
                    and secrets.compare_digest(tokens[0].encode(), srv.token.encode())):
                return True
        return self._deny()

    def reply(self, data, status=200, mime="application/json"):
        if isinstance(data, dict) and "token" in data:
            # Keep the per-process CSRF token. Suppress desktop-only local settings.
            data = dict(data, profiles=[])
            data.pop("instance", None)
        super().reply(data, status, mime)


def server(path, host, login, *, port=PORT):
    """Use port zero exclusively for ephemeral loopback integration tests."""
    if not isinstance(host, str) or len(host) > 253 or not _HOST.fullmatch(host):
        raise ValueError("Supply the exact lowercase machine.tailnet.ts.net name without a port.")
    if not isinstance(login, str) or not _LOGIN.fullmatch(login) or login.count("@") > 1:
        raise ValueError("Supply one exact Tailscale account login.")
    if type(port) is not int or port not in (PORT, 0):
        raise ValueError("The phone bridge uses its own loopback port.")
    if not path.is_file():
        raise ValueError("Open MERIT on the desktop first to create the shared database.")
    srv = workspace_app.server(path, port=port, providers=consult.discover(True, True, isolated=True))
    if srv.server_address[0] != "127.0.0.1" or srv.server_port == 8766:
        srv.server_close()
        raise ValueError("Unexpected bind address. Phone access remains off.")
    srv.host = host
    srv.origin = "https://" + host
    srv.phone_login = login
    srv.RequestHandlerClass = PhoneHandler
    return srv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="Exact machine.tailnet.ts.net DNS name")
    parser.add_argument("--login", required=True, help="Exact Tailscale user login")
    parser.add_argument("--db", type=Path, default=DATABASE)
    args = parser.parse_args()
    try:
        with server(args.db, args.host, args.login) as srv:
            print(f"MERIT phone backend on 127.0.0.1:{PORT}. Expected Serve URL {srv.origin}.")
            print("Serve is configured separately. Stop Serve first, then Ctrl+C here.", flush=True)
            srv.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
