"""Single-user, local Windows Sign in with ChatGPT. No CLI, API key or web cookies.

https://developers.openai.com/siwc/token-sharing-open-source/sign-in
https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions
https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
"""
import base64
from contextlib import contextmanager
from contextvars import ContextVar
import ctypes as ct
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import uuid


_AUTH = "auth.openai.com"
_API = "api.openai.com"
_ISSUER = "https://" + _AUTH
_RESOURCE = "https://" + _API + "/v1"
_SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
_PLAN = "chatgpt.tokens.use.direct"
_DYNAMIC = "dynamic_agent_client"
_TOKEN = "/api/accounts/oauth/token"
_CALLBACK = "/auth/callback"
_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh")
_PATH = Path.home() / "AppData" / "Local" / "MERIT" / "chatgpt-plan.dpapi"
_PROGRESS = ContextVar("chatgpt_plan_progress", default=None)
_STREAM_SECONDS = 300
_TIMEOUT = ("ChatGPT took longer than 5 minutes. No complete reply was saved. "
            "Check usage before requesting a shorter answer.")
_INTERRUPTED = ("The ChatGPT stream ended before completion. "
                "Check your connection and usage before trying again.")
_TOO_LONG = ("The ChatGPT reply exceeded 65,536 characters. "
             "Ask for a shorter answer or one section at a time.")
_INVALID_STREAM = "ChatGPT returned an unreadable stream. Check usage before trying again."


@contextmanager
def report_progress(callback):
    token = _PROGRESS.set(callback)
    try:
        yield
    finally:
        _PROGRESS.reset(token)


def _signal(stage, count=0):
    """Only locally chosen stages and counts. Never forward provider payloads."""
    callback = _PROGRESS.get()
    if callback is not None:
        try:
            callback(stage, count)
        except Exception:
            # The UI may have left. Recording the real reply still matters.
            pass


class _Failure(ValueError):
    """Only use fixed, non-secret text for errors returned to the app."""


def _check(ok, message="ChatGPT could not verify this connection. Sign in again."):
    if not ok:
        raise _Failure(message)


class _Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("ptr", ct.c_void_p)]


def _dpapi(raw, protect):
    _check(os.name == "nt", "ChatGPT plan sign-in requires Windows.")
    crypt = ct.WinDLL("crypt32.dll", winmode=0x800)
    kernel = ct.WinDLL("kernel32.dll", winmode=0x800)
    buf = ct.create_string_buffer(raw)
    data = _Blob(len(raw), ct.addressof(buf))
    out = _Blob()
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    # CRYPTPROTECT_UI_FORBIDDEN, current Windows user scope.
    _check(fn(ct.byref(data), None, None, None, None, 1, ct.byref(out)),
           "Windows could not protect or unlock this ChatGPT profile.")
    try:
        return ct.string_at(out.ptr, out.size)
    finally:
        ct.memset(out.ptr, 0, out.size)
        kernel.LocalFree(ct.c_void_p(out.ptr))


@contextmanager
def _exclusive():
    """Keep rotating refresh credentials serialized across desktop and phone."""
    _check(os.name == "nt", "ChatGPT plan sign-in requires Windows.")
    import msvcrt
    _PATH.parent.mkdir(exist_ok=True, parents=True)
    with _PATH.with_suffix(".lock").open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        except OSError:
            raise _Failure("Another ChatGPT sign-in or refresh is in progress.") from None
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _load():
    if not _PATH.is_file():
        return {}
    _check(_PATH.stat().st_size <= 2_000_000)
    record = json.loads(_dpapi(_PATH.read_bytes(), False))
    _check(isinstance(record, dict) and record.get("host"))
    return record


def _store(record):
    sealed = _dpapi(json.dumps(record, allow_nan=False).encode(), True)
    tmp = tempfile.NamedTemporaryFile(dir=_PATH.parent, delete=False)
    try:
        with tmp:
            tmp.write(sealed)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, _PATH)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _saved():
    try:
        row = _load()
        if row.get("access") and row.get("sub") and _PLAN in row["scope"].split():
            return row
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        pass
    return {}


def connected() -> bool:
    """Local grant state only. Live revocation and eligibility are checked by OpenAI."""
    return bool(_saved().get("catalog"))


def catalog():
    return _saved().get("catalog", [])


def models():
    return [entry["slug"] for entry in catalog()]


def account():
    row = _saved()
    return row.get("label", "ChatGPT") if row else ""


def connection_id():
    """Opaque local registration identifier for partitioning recall across accounts."""
    return _saved().get("connection", "")


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode(value):
    _check(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]+", value))
    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    _check(_b64(raw) == value)
    return raw


def _verify_rsa(key, signed, signature):
    """Delegate RS256 verification entirely to the Windows CNG RSA provider."""
    _check(os.name == "nt")
    n, e = _decode(key["n"]), _decode(key["e"])
    _check(256 <= len(n) <= 1024 and len(n) == len(signature) and 1 <= len(e) <= 8)
    blob = struct.pack("<6I", 0x31415352, len(n)*8, len(e), len(n), 0, 0) + e + n
    cng = ct.WinDLL("bcrypt.dll", winmode=0x800)
    alg, public = ct.c_void_p(), ct.c_void_p()
    _check(cng.BCryptOpenAlgorithmProvider(ct.byref(alg), "RSA", None, 0) == 0)
    try:
        _check(cng.BCryptImportKeyPair(alg, None, "RSAPUBLICBLOB", ct.byref(public),
                                        blob, len(blob), 0) == 0)
        try:
            # BCRYPT_PKCS1_PADDING_INFO contains the digest algorithm name.
            padding = ct.c_wchar_p("SHA256")
            digest = hashlib.sha256(signed).digest()
            _check(cng.BCryptVerifySignature(public, ct.byref(padding), digest, len(digest),
                                              signature, len(signature), 2) == 0)
        finally:
            cng.BCryptDestroyKey(public)
    finally:
        cng.BCryptCloseAlgorithmProvider(alg, 0)


def _expire(sock):
    # A read timeout alone can be extended indefinitely by stream keepalives.
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass  # The request already completed or disconnected.


def _http(host, path, *, form=None, access=None, stream=None, deadline=None):
    _check(host in (_AUTH, _API) and path.startswith("/") and not path.startswith("//"))
    headers = {"Accept": "application/json"}
    body = None
    if form is not None:
        _check(host == _AUTH)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(form).encode("ascii")
    if access:
        _check(host == _API and path in ("/v1/models", "/v1/responses"))
        headers["Authorization"] = "Bearer " + access
    if stream is not None:
        _check(access and path == "/v1/responses")
        headers.update({"Content-Type": "application/json", "Accept": "text/event-stream"})
        body = json.dumps(stream).encode()
        if deadline is None:
            deadline = time.monotonic() + _STREAM_SECONDS
        _check(time.monotonic() < deadline, _TIMEOUT)
    conn = http.client.HTTPSConnection(host, timeout=20)
    timer = None
    try:
        conn.request("POST" if body is not None else "GET", path, body=body, headers=headers)
        if stream is not None:
            remaining = deadline - time.monotonic()
            _check(remaining > 0, _TIMEOUT)
            if conn.sock is not None:
                conn.sock.settimeout(min(150, remaining))
                timer = threading.Timer(remaining, _expire, (conn.sock,))
                timer.daemon = True
                timer.start()
        res = conn.getresponse()
        if res.status == 429:
            raise _Failure("ChatGPT usage is limited. Check your plan and retry later.")
        if stream is not None and res.status >= 500:
            raise _Failure("ChatGPT returned a service error. Check usage before trying again.")
        if stream is not None and res.status == 400:
            raise _Failure("ChatGPT rejected the request. Check the model, effort and input size.")
        _check(res.status == 200, "ChatGPT request declined. Check your account and plan access.")
        if stream is not None:
            kind = (res.getheader("Content-Type") or "").split(";")[0].strip().lower()
            _check(kind in ("", "text/event-stream"), _INVALID_STREAM)
            _signal("connected")
            return _consume(res, deadline)
        raw = res.read(2_000_001)
        _check(len(raw) <= 2_000_000)
        if not raw and form and "token_type_hint" in form:
            return {}
        result = json.loads(raw)
        _check(isinstance(result, dict))
        return result
    except (OSError, http.client.HTTPException) as exc:
        if stream is None:
            raise
        if time.monotonic() >= deadline:
            raise _Failure(_TIMEOUT) from None
        if isinstance(exc, TimeoutError):
            raise _Failure("ChatGPT stopped responding. Check your connection and usage "
                           "before trying again.") from None
        raise _Failure(_INTERRUPTED) from None
    finally:
        if timer is not None:
            timer.cancel()
        conn.close()


def _discovery_path(field):
    cfg = _http(_AUTH, "/.well-known/openid-configuration")
    _check(cfg["issuer"] == _ISSUER)
    url = urlsplit(cfg[field])
    _check(url.scheme == "https" and url.netloc == _AUTH and not url.query
           and not url.fragment and re.fullmatch(r"/[a-zA-Z0-9._/-]+", url.path)
           and ".." not in url.path)
    return url.path


def _identity(jwt, client, nonce, now):
    _check(isinstance(jwt, str) and 0 < len(jwt) <= 65536)
    h, p, s = jwt.split(".")
    header = json.loads(_decode(h))
    _check(header["alg"] == "RS256" and isinstance(header["kid"], str)
           and header["kid"] and "crit" not in header and "b64" not in header)
    keys = _http(_AUTH, _discovery_path("jwks_uri"))["keys"]
    matches = [j for j in keys if j.get("kid") == header["kid"] and j["kty"] == "RSA"
               and j.get("use", "sig") == "sig" and j.get("alg", "RS256") == "RS256"]
    _check(len(matches) == 1)
    _verify_rsa(matches[0], (h + "." + p).encode("ascii"), _decode(s))
    claims = json.loads(_decode(p))
    aud = claims["aud"]
    _check(claims["iss"] == _ISSUER and (aud == client or isinstance(aud, list)
           and client in aud and (len(aud) == 1 or claims.get("azp") == client)))
    _check(claims.get("azp", client) == client and isinstance(claims["sub"], str)
           and 0 < len(claims["sub"]) <= 512)
    _check(all(type(claims.get(k, 0)) is int for k in ("iat", "exp", "nbf")))
    _check(claims["iat"] <= now + 5 and claims.get("nbf", 0) <= now + 5 and now < claims["exp"])
    _check(nonce is None or claims.get("nonce") == nonce)
    return claims


def _callback(path, state, previous):
    parsed = urlsplit(path)
    _check(not parsed.scheme and not parsed.netloc and parsed.path == _CALLBACK and not parsed.fragment)
    args = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=12)
    _check(all(len(values) == 1 for values in args.values()))
    _check(secrets.compare_digest(args.get("state", [""])[0].encode(), state.encode()))
    if "error" in args:
        return None
    client = args.get("client_id", [previous])[0]
    code = args.get("code", [""])[0]
    _check(isinstance(client, str) and re.fullmatch(r"[\w.-]{1,256}", client, re.ASCII)
           and client != _DYNAMIC and (not previous or previous == client))
    _check(re.fullmatch(r"[!-~]{1,4096}", code))
    return client, code


def _open_browser(url):
    """Use the Windows HTTPS handler without passing the parent's API environment.

    A child of the same interpreter gets only ordinary Windows system paths.
    The authorization URL travels on stdin, outside the process command line.
    """
    _check(os.name == "nt" and url.startswith(_ISSUER + "/api/accounts/authorize?"))
    allowed = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA",
               "APPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "SYSTEMDRIVE"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c",
         "import os,sys;os.startfile(sys.stdin.buffer.read().decode('ascii'))"],
        input=url.encode("ascii"), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=20, cwd=_PATH.parent, shell=False, creationflags=0x08000000)
    return proc.returncode == 0


def _authorize(profile):
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    previous = profile.get("client")
    replies = []

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def do_GET(self):
            try:
                _check(self.headers.get_all("Host") == [authority])
                replies.append(_callback(self.path, state, previous))
            except ValueError:
                self.send_error(400, "Invalid callback")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'")
            self.end_headers()
            self.wfile.write(b"Return to MERIT to check sign-in. You can close this tab.")

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        authority = f"127.0.0.1:{server.server_port}"
        redirect = "http://" + authority + _CALLBACK
        params = dict(client_id=previous or _DYNAMIC, ext_agent_host_id=profile["host"],
                      response_type="code", redirect_uri=redirect, scope=_SCOPE, resource=_RESOURCE,
                      state=state, nonce=nonce, code_challenge_method="S256",
                      code_challenge=_b64(hashlib.sha256(verifier.encode()).digest()))
        if not previous:
            params["agent_name_hint"] = "MERIT"
        _check(_open_browser(_ISSUER + "/api/accounts/authorize?" + urlencode(params)),
               "Unable to open your browser.")
        server.timeout = 1
        deadline = time.monotonic() + 300
        while not replies and time.monotonic() < deadline:
            server.handle_request()
    _check(replies and replies[0], "Sign-in timed out or was declined.")
    client, code = replies[0]
    return client, code, redirect, verifier, nonce


def _credentials(data, previous=""):
    scope = data.get("scope", previous)
    _check(isinstance(scope, str) and _PLAN in scope.split(),
           "ChatGPT plan usage was not granted. Review permissions in ChatGPT.")
    _check(data["token_type"].lower() == "bearer" and type(data["expires_in"]) is int
           and data["expires_in"] > 0)
    for key in ("access_token", "refresh_token"):
        _check(re.fullmatch(r"[!-~]{1,65536}", data[key]))
    return dict(scope=scope, access=data["access_token"], refresh=data["refresh_token"],
                expires=time.time() + data["expires_in"])


def _discover(access):
    data = _http(_API, "/v1/models", access=access)
    result = []
    for item in data["models"]:
        if item.get("visibility") != "list":
            continue
        slug = item["slug"]
        _check(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,139}", slug))
        label = item.get("display_name") or slug
        _check(isinstance(label, str) and label.isprintable() and len(label) <= 200)
        result.append(dict(slug=slug, display_name=label))
    _check(result, "No models are available for this ChatGPT plan.")
    return result


def _safe(fn):
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _Failure:
            raise
        except Exception:
            pass
        raise ValueError("ChatGPT operation could not be confirmed. Check the network and sign-in.")
    return call


def _host_uri(value=None):
    """Convert pre-registration bare UUIDs without changing the installation ID."""
    host = uuid.uuid4() if value is None else uuid.UUID(value)
    _check(host.version == 4, "Invalid installation identifier.")
    return host.urn


@_safe
def login() -> None:
    with _exclusive():
        row = _load()
        host = _host_uri(row.get("host"))
        if host != row.get("host"):
            row["host"] = host
            _store(row)
        client, code, redirect, verifier, nonce = _authorize(row)
        if not row.get("client"):
            row["client"] = client
            _store(row)
        data = _http(_AUTH, _TOKEN, form=dict(grant_type="authorization_code", client_id=client,
                     code=code, redirect_uri=redirect, code_verifier=verifier, resource=_RESOURCE))
        claims = _identity(data["id_token"], client, nonce, time.time())
        _check(row.get("sub", claims["sub"]) == claims["sub"], "Sign in with the original account.")
        creds = _credentials(data)
        label = claims.get("email") or claims.get("name") or "ChatGPT"
        _check(isinstance(label, str) and label.isprintable())
        row = dict(host=row["host"], client=client, sub=claims["sub"], label=label[:200],
                   connection=row.get("connection") or uuid.uuid4().hex, **creds)
        _store(row)
        row["catalog"] = _discover(creds["access"])
        _store(row)


def _access(model, *, expected_connection=None):
    with _exclusive():
        row = _load()
        if expected_connection is not None:
            _check(expected_connection and row.get("connection") == expected_connection,
                   "The ChatGPT connection changed. Refresh MERIT before sending.")
        _check(model in [m["slug"] for m in row.get("catalog", [])]
               and _PLAN in row["scope"].split(), "Select an available ChatGPT plan model.")
        if row.get("pending") or row["expires"] <= time.time() + 60:
            if not row.get("pending"):
                data = _http(_AUTH, _TOKEN, form=dict(grant_type="refresh_token",
                             client_id=row["client"], refresh_token=row["refresh"], resource=_RESOURCE))
                fresh = _credentials(data, row["scope"])
                if "id_token" in data:
                    row["pending"] = dict(creds=fresh, jwt=data["id_token"], at=time.time())
                    _store(row)
                else:
                    row.update(fresh)
            if row.get("pending"):
                pending = row.pop("pending")
                claims = _identity(pending["jwt"], row["client"], None, pending["at"])
                _check(claims["sub"] == row["sub"])
                row.update(pending["creds"])
            _store(row)
        _check(row["expires"] > time.time())
        return row["access"]


@_safe
def disconnect() -> None:
    with _exclusive():
        row = _load()
        if not row:
            return
        refresh = row.get("pending", {}).get("creds", row).get("refresh")
        confirmed = not refresh
        try:
            for attempt in range(2 if refresh else 0):
                try:
                    _http(_AUTH, _discovery_path("revocation_endpoint"), form=dict(
                        token=refresh, token_type_hint="refresh_token", client_id=row["client"]))
                    confirmed = True
                    break
                except Exception:
                    if not attempt:
                        time.sleep(0.5)
        finally:
            _store({k: row[k] for k in ("host", "client", "sub", "connection") if k in row})
        _check(confirmed, "Signed out locally. Revoke MERIT in ChatGPT Settings to confirm remote logout.")


def _consume(res, deadline=None):
    try:
        return _read_events(res, deadline)
    except _Failure:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise _Failure(_INVALID_STREAM) from None


def _read_events(res, deadline):
    lines, chunks = [], []
    total = count = 0
    while True:
        raw = res.readline(2_000_001)
        if deadline is not None:
            _check(time.monotonic() < deadline, _TIMEOUT)
        total += len(raw)
        _check(len(raw) <= 2_000_000 and total <= 16_000_000,
               "The ChatGPT stream exceeded the size limit. Ask for one section at a time.")
        line = raw.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            lines.append(line[5:].lstrip(b" "))
        elif line.startswith(b":"):
            _signal("streaming", count)
        elif not line and lines:
            event = json.loads(b"\n".join(lines))
            lines = []
            kind = event["type"]
            if kind in ("response.created", "response.in_progress"):
                _signal("accepted", count)
            elif kind == "response.output_text.delta":
                delta = event["delta"]
                _check(isinstance(delta, str), _INVALID_STREAM)
                count += len(delta)
                _check(count <= 65536, _TOO_LONG)
                chunks.append(delta)
                _signal("receiving", count)
            elif kind in ("response.failed", "response.incomplete", "error"):
                detail = (event.get("response") or {}).get("incomplete_details") or {}
                if detail.get("reason") == "max_output_tokens":
                    raise _Failure("ChatGPT reached its output limit. Request one section at a time.")
                raise _Failure("ChatGPT did not complete the response. Check usage before retrying.")
            elif kind == "response.completed":
                response = event.get("response") or {}
                _check(response.get("status", "completed") == "completed",
                       "ChatGPT did not return a completed response. Check usage before retrying.")
                if not chunks:
                    chunks = [p["text"] for m in response.get("output", []) if m["type"] == "message"
                              for p in m["content"] if p["type"] == "output_text"]
                answer = "".join(chunks)
                _check(answer.strip(), "ChatGPT returned no usable answer text.")
                _check(len(answer) <= 65536, _TOO_LONG)
                _signal("complete", len(answer))
                return answer, response
            else:
                _signal("streaming", count)
        if not raw:
            raise _Failure(_INTERRUPTED)


@_safe
def ask(text, model, effort="default", *, expected_connection=None):
    _check(isinstance(text, str) and text.strip() and len(text) <= 12000)
    _check(effort in ("default", *_EFFORTS))
    deadline = time.monotonic() + _STREAM_SECONDS
    try:
        access = _access(model, expected_connection=expected_connection)
    except TimeoutError:
        raise _Failure("ChatGPT profile verification timed out. The question was not sent.") from None
    payload = dict(model=model, input=[dict(role="user", content=text)], store=False, stream=True)
    if effort != "default":
        payload["reasoning"] = {"effort": effort}
    answer, result = _http(_API, "/v1/responses", access=access, stream=payload, deadline=deadline)
    usage = result.get("usage") or {}
    info = dict(model=result.get("model") or "unreported", input=usage.get("input_tokens"),
                output=usage.get("output_tokens"))
    reported = (result.get("reasoning") or {}).get("effort")
    if reported in _EFFORTS:
        info["actual_effort"] = reported
    _check(access not in answer and access not in json.dumps(info),
           "ChatGPT reply withheld by the privacy filter. No answer was saved.")
    return "ChatGPT-plan", "one-shot", answer, info
