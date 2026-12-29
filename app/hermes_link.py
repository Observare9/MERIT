"""Opt-in, one-turn Hermes gateway client. No discovery traffic or background jobs."""
from contextlib import closing
import hashlib
import http.client
import json
import os
import re
import secrets
import socket
import threading

import merit


ID = "hermes:hermes-agent"
MODEL = "hermes-agent"
_MAX = 512 * 1024
_TIMEOUT = 60
_secret = ""


class AgentError(ValueError):
    """Only static messages may cross the UI boundary."""


def take_from_env():
    """Desktop startup only, before launching any browser or provider process."""
    global _secret
    key = os.environ.pop("MERIT_HERMES_KEY", "")
    enabled = os.environ.pop("MERIT_HERMES_ENABLE", "") == "1"
    _secret = key if enabled and re.fullmatch(r"[A-Za-z0-9_-]{32,256}", key) else ""


def contains_key(text):
    """Redact accidental credentials before recording a prompt or reply."""
    return any(len(key) >= 8 and key in text
               for key in (_secret, os.environ.get("MERIT_HERMES_KEY", "")))


def _identity(key):
    return hashlib.sha256(b"MERIT Hermes gateway\0" + key.encode("ascii")).hexdigest()


def specs():
    """Passive inventory. Replacing the gateway credential rotates the audience ID."""
    key = _secret
    return {ID: ("Hermes · Harness Link", MODEL, _identity(key))} if key else {}


def _stop(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _request(text, key, session):
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json",
               "Accept": "application/json", "X-Hermes-Session-Id": session,
               "Idempotency-Key": session, "Connection": "close"}
    body = json.dumps({"model": MODEL, "stream": False,
                       "messages": [{"role": "user", "content": text}]},
                      ensure_ascii=False).encode("utf-8")
    # Literal loopback, no DNS, environment proxies, redirects, or retries.
    with closing(http.client.HTTPConnection("127.0.0.1", 8642, timeout=5)) as conn:
        conn.connect()
        conn.sock.settimeout(_TIMEOUT)
        timer = threading.Timer(_TIMEOUT, _stop, args=(conn.sock,))
        timer.daemon = True
        timer.start()
        try:
            conn.request("POST", "/v1/chat/completions", body=body, headers=headers)
            with conn.getresponse() as response:
                if response.status in (401, 403):
                    raise AgentError("Hermes refused access. Check the private gateway credential.")
                if (response.status != 200 or response.headers.get_content_type() != "application/json"
                        or response.getheader("Content-Encoding", "identity") != "identity"
                        or response.getheader("X-Hermes-Session-Id", session) != session):
                    raise ValueError
                length = response.getheader("Content-Length")
                if length is not None and not 0 < int(length) <= _MAX:
                    raise ValueError
                raw = response.read(_MAX + 1)
                if len(raw) > _MAX or (length is not None and len(raw) != int(length)):
                    raise ValueError
                return json.loads(raw.decode("utf-8"))
        finally:
            timer.cancel()


def ask(text, model, effort, identity):
    """Caller enforces separate agent permission. Never reuse a remote transcript."""
    key = _secret
    if (not key or model != MODEL or effort != "default" or not isinstance(identity, str)
            or not secrets.compare_digest(_identity(key).encode(), identity.encode())):
        raise AgentError("Hermes is disabled or its connection changed. Reopen model connections.")
    session = "merit-" + secrets.token_hex(16)
    try:
        merit.clean(text, 12000)
        if key in text:
            raise AgentError("Remove gateway credentials before sending.")
        data = _request(text, key, session)
        choice, = data["choices"]
        msg = choice["message"]
        if (data.get("error") or data.get("hermes", {}).get("error_code")
                or choice["finish_reason"] != "stop" or msg["role"] != "assistant"
                or msg.get("tool_calls") or msg.get("function_call") or msg.get("refusal")):
            raise ValueError
        answer = merit.clean(msg["content"], 65536)
        if key in answer:
            raise ValueError
        usage = data.get("usage") or {}
        meta = {"model": "unreported"}
        for source, field in (("prompt_tokens", "input"), ("completion_tokens", "output")):
            value = usage.get(source)
            if value is not None:
                if type(value) is not int or not 0 <= value < 2**63:
                    raise ValueError
                meta[field] = value
        return "Hermes", session, answer, meta
    except AgentError:
        raise
    except (KeyError, TypeError, AttributeError, ValueError, OSError,
            http.client.HTTPException, OverflowError, RecursionError):
        raise AgentError("No confirmed Hermes reply. Work may still be running. Check the gateway before retrying.") from None
