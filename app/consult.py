"""Bounded, operator-initiated text consultations. Discovery never calls a cloud API."""
import http.client
import json
import math
import os
import re
import subprocess
import tempfile
from contextvars import ContextVar
from pathlib import Path

import merit
import local_engine
import hermes_link

# Credentials are read only inside this process. No dotenv loader, proxy, base
# URL override, automatic fallback, URL redirect or transport retry.
_CLOUD = {
    "openai": ("OpenAI", "api.openai.com"),
    "anthropic": ("Anthropic", "api.anthropic.com"),
    "gemini": ("Gemini", "generativelanguage.googleapis.com"),
}
METERED_KINDS = tuple(_CLOUD)
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}")
_LOCAL = re.compile(r"(?:[a-zA-Z0-9][\w.-]*/){0,2}[a-zA-Z0-9][\w.-]*(?::[\w.-]+)?", re.ASCII)
_LIMIT = 1_000_000
_TOKENS = 1200
_isolated_reply = ContextVar('isolated_reply', default=None)
discussion_actions = ContextVar('discussion_actions', default=())


class ConnectionNotice(ValueError):
    """Only static, reviewed provider notices may be shown to the owner."""


def report_progress(callback):
    """Bind a transient progress sink to this request, never a shared account."""
    import chatgpt_plan
    return chatgpt_plan.report_progress(callback)


def check_text(text):
    """Reject obvious keys and literals matching a configured API credential."""
    merit.clean(text, 12000)
    _reject_key(text)
    return text


def _reject_key(value):
    if hermes_link.contains_key(value):
        raise ValueError("Remove possible credentials before sharing.")
    if re.search(r"AIza[\w-]{24,}|sk-(?:ant-|proj-|svcacct-)[\w-]+", value):
        raise ValueError("Remove possible credentials before sharing.")
    for kind in _CLOUD:
        secret = os.getenv(kind.upper() + "_API_KEY")
        if secret and len(secret) >= 8 and secret in value:
            raise ValueError("Remove possible credentials before sharing.")


def _configured(kind):
    """One legacy ID or explicit qualified IDs. Invalid lists fail closed."""
    if kind != "claude":
        key = os.getenv(kind.upper() + "_API_KEY", "")
        if not re.fullmatch(r"[!-~]{8,1024}", key):
            return {}
    raw = os.getenv("MERIT_" + kind.upper() + "_MODEL", "").strip()
    if kind == "claude" and not raw:
        return {"claude": "default"}
    models = list(dict.fromkeys(v.strip() for v in raw.split(",")))
    if len(models) > 32:
        return {}
    for model in models:
        if not _MODEL.fullmatch(model):
            return {}
        try:
            check_text(model)
        except ValueError:
            return {}
    return {kind if len(models) == 1 else f"{kind}:{m}": m for m in models}


# Conservative exact model table for the text-only endpoints in _api.
# Unknown names always keep their provider defaults. Never translate a
# budget between providers or silently lower an unsupported request.
_BASE = ("low", "medium", "high")
_EXTENDED = (*_BASE, "xhigh")
_FULL = (*_EXTENDED, "max")
_OPENAI = {
    "gpt-5": ("minimal", *_BASE), "gpt-5-mini": ("minimal", *_BASE),
    "gpt-5-nano": ("minimal", *_BASE), "gpt-5.1": ("none", *_BASE),
    "gpt-5.2": ("none", *_EXTENDED), "gpt-5.4": ("none", *_EXTENDED),
    "gpt-5.4-mini": ("none", *_EXTENDED), "gpt-5.4-nano": ("none", *_EXTENDED),
    "gpt-5.5": ("none", *_EXTENDED), "gpt-5.6": ("none", *_FULL),
    "gpt-5.6-sol": ("none", *_FULL), "gpt-5.6-luna": ("none", *_FULL),
    "gpt-6-luna": ("none", *_FULL), "gpt-6-sol": ("none", *_FULL),
    "gpt-6-astra": _FULL,
    "gpt-6.1-sol": _FULL, "gpt-6.1-terra": ("none", *_FULL),
    "gpt-6.2-astra": _FULL, "gpt-6.2-sol": _FULL,
    "gpt-6.3-astra": _FULL,
}
_GEMINI = {
    "gemini-4-neon": _EXTENDED, "gemini-4-hydrogen": _EXTENDED,
    "gemini-4-carbon": _BASE, "gemini-helium": ("minimal", *_EXTENDED),
    "gemini-3.8-flash": _BASE, "gemini-3.6-flash": ("minimal", *_BASE),
    "gemini-3.5-flash-lite": ("minimal", *_BASE),
    "gemini-3.1-flash-lite": ("minimal", *_BASE),
    "gemini-3.1-pro-preview": _BASE,
    "gemini-3-flash-preview": ("minimal", *_BASE), "gemini-3-pro-preview": ("low", "high"),
}
_CLAUDE = {
    "claude-opus-4-6": (*_BASE, "max"), "claude-sonnet-4-6": (*_BASE, "max"),
    "claude-opus-4-7": _FULL, "claude-opus-4-8": _FULL,
    "claude-opus-5": _FULL, "claude-sonnet-5": _FULL,
    "claude-opus-5-5": _FULL, "claude-sonnet-5-5": _FULL, "claude-haiku-5-5": _FULL,
    "claude-opus-5-6": _FULL, "claude-sonnet-5-6": _FULL,
    "claude-fable-5": _FULL, "claude-fable-5-1": _FULL, "claude-fable-5-2": _FULL,
}


def _local_options(model, details=None):
    # /api/show is the authority at dispatch. Discovery must not load a
    # model or start an isolated engine just to open the selection menu.
    legacy = model.partition(":")[0] in {"qwen3", "qwen3.5"}
    if details is None:
        return {"off": False, "on": True} if legacy else {}
    controls = details.get("thinking")
    if controls is None:
        return (_local_options(model) if "thinking" in details.get("capabilities", []) else {})
    values = controls.get("values", [])
    if not isinstance(values, list) or values == [False]:
        return {}
    result = {}
    for value in values:
        if type(value) is bool:
            result["on" if value else "off"] = value
        elif isinstance(value, str) and value in ("minimal", *_FULL):
            result[value] = value
    return result


def describe(provider, config):
    """Public, non-secret menu metadata. No file access or network calls."""
    kind = provider.partition(":")[0]
    if kind == "claude":
        model = config[2] if len(config) > 2 else "default"
    else:
        model = config[1]
    if kind == "ollama":
        options = _local_options(model)
    else:
        tables = {"openai": _OPENAI, "chatgpt": _OPENAI, "gemini": _GEMINI,
                  "anthropic": _CLAUDE, "claude": _CLAUDE}
        options = tables.get(kind, {}).get(model, ())
        if kind == "chatgpt":
            options = tuple(x for x in options if x != "max")
        if kind == "agy":
            levels = _GEMINI.get(model)
            options = tuple("extra" if e=="xhigh" else e for e in levels) if levels else ("none", *_BASE, "extra", "max")
        elif kind == "codex":
            options = ("minimal", *_EXTENDED)
    return {"id": provider, "name": config[0], "provider": kind, "model": model,
            "access": ("api" if kind in _CLOUD else "local" if kind == "ollama" else
                       "agent" if kind in ("agy", "codex", "hermes") else "plan"),
            "efforts": ["default", *options]}


def claude_path():
    """Trust only the operator's native installation, never PATH or a checkout."""
    try:
        home = Path.home().resolve()
        launcher = home / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude")
        path = launcher.resolve(strict=True)
        versions = home / ".local" / "share" / "claude" / "versions"
        if os.name == "nt":
            if path != launcher or path.drive.startswith("\\\\"):
                return None
        elif path.parent != versions or not re.fullmatch(r"\d+\.\d+\.\d+[\w.-]*", path.name):
            return None
        if (not path.is_file() or not os.access(path, os.X_OK)
                or path.is_relative_to(Path(__file__).resolve().parent)):
            return None
        if os.name != "nt" and (path.stat().st_mode & 0o022 or path.stat().st_uid != os.getuid()):
            return None
        return str(path)
    except (OSError, RuntimeError):
        return None


def _request(conn, method, path, data=None, headers=None):
    try:
        guard = _isolated_reply.get()
        decode = None
        if guard:
            kind, model, check, parse, authorize = guard
            check()
            if kind == "local":
                if (conn.host!="127.0.0.1" or conn.port!=local_engine.port.get()
                        or (method,path) not in (("GET","/api/status"),("GET","/api/tags"),
                                                 ("POST","/api/show"),("POST","/api/chat"))
                        or (method=="POST" and data.get("model")!=model)
                        or (method=="GET" and data is not None)
                        or (path=="/api/show" and data!={"model":model})):
                    raise ValueError("Local route changed.")
                if path=="/api/chat":
                    decode=parse
            elif (kind=="gemini" and conn.host==_CLOUD["gemini"][1] and conn.port==443 and method=="POST"
                  and path==f"/v1beta/models/{model}:generateContent"):
                decode=parse
            else:
                raise ValueError("Unexpected isolated route.")
        body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
        if decode:
            authorize(data)
        conn.request(method, path, body, {"Content-Type": "application/json", **(headers or {})})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Provider unavailable.")
        raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError("Response exceeds size limit.")
        result = decode(raw) if decode else json.loads(raw.decode("utf-8"))
        if not isinstance(result, dict) or result.get("error"):
            raise ValueError("No usable provider response.")
        return result
    finally:
        conn.close()


def ollama(method, endpoint, data=None):
    if (method, endpoint) not in {("GET", "/api/status"), ("GET", "/api/tags"),
                                  ("POST", "/api/show"), ("POST", "/api/chat")}:
        raise ValueError("Unsupported local endpoint.")
    timeout = 240 if endpoint == "/api/chat" else (5 if data else 1)
    return _request(http.client.HTTPConnection("127.0.0.1", local_engine.port.get(), timeout=timeout),
                    method, endpoint, data)


def _local_only():
    status = ollama("GET", "/api/status")
    if status.get("cloud", {}).get("disabled") is not True:
        raise ValueError("Ollama must confirm that cloud access is disabled.")


def _remote(row):
    return any(row.get(k) for k in ("remote_host", "remote_model", "remoteHost", "remoteModel"))


def _local_tags():
    _local_only()
    models = {}
    for row in ollama("GET", "/api/tags")["models"]:
        name, digest = row.get("name"), row.get("digest")
        if (not isinstance(name, str) or len(name) > 100 or not _LOCAL.fullmatch(name)
                or "cloud" in name.lower() or ".." in name or _remote(row)
                or row.get("model", name) != name or type(row.get("size")) is not int
                or row["size"] <= 0 or not isinstance(digest, str)
                or not re.fullmatch(r"(?:sha256:)?[a-f0-9]{64}", digest)):
            continue
        check_text(name)
        models[name] = digest
    return models


def claude_specs():
    providers = {}
    if path := claude_path():
        for provider, model in _configured("claude").items():
            providers[provider] = (("Claude Code · default model", path) if model == "default"
                                   else (f"Claude Code · {model}", path, model))
    return providers


def discover(with_claude=False, with_ollama=False, *, isolated=False):
    """Return display label and a non-secret provider handle, keyed by identifier."""
    providers = claude_specs() if with_claude else {}
    if with_ollama:
        try:
            for name, digest in _local_tags().items():
                providers["ollama:" + name] = ("Ollama · " + name, name, digest)
        except (OSError, KeyError, TypeError, AttributeError, ValueError,
                RecursionError, http.client.HTTPException):
            pass
    for kind, (label, _) in _CLOUD.items():
        for provider, model in _configured(kind).items():
            providers[provider] = (f"{label} API · {model}", model)
    if with_ollama and isolated:
        for name,digest in local_engine.installed().items():
            providers.setdefault("ollama:"+name,("Offline · "+name,name,digest,"isolated"))
    return providers


def _claude(path, text, model="default", effort="default", *, persist=False):
    if not path or path != claude_path():
        raise ConnectionNotice("Claude Code launcher unavailable. Check the local connection.")
    cmd = [path, "--safe-mode", "--print", "--strict-mcp-config", "--tools", "",
           "--disallowedTools", "mcp__*", "--disable-slash-commands",
           "--permission-mode", "dontAsk", "--no-chrome", "--max-turns", "1",
           "--no-session-persistence", "--output-format", "json"]
    if persist:
        cmd.remove("--no-session-persistence")
    if model != "default":
        cmd += ["--model", model]
    if effort != "default":
        cmd += ["--effort", effort]
    keep = ("SYSTEMROOT", "WINDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
            "HOME", "USER", "USERNAME", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL")
    env = {key: os.environ[key] for key in keep if key in os.environ}
    env.update(CLAUDE_CODE_MAX_OUTPUT_TOKENS=str(_TOKENS), DISABLE_AUTOUPDATER="1",
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
    with tempfile.TemporaryDirectory() as directory:
        result = subprocess.run(cmd, cwd=directory, input=text.encode("utf-8"), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=110, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode or len(result.stdout) > _LIMIT:
        raise ConnectionNotice("Claude Code exited without a complete result. Check the model and local sign-in.")
    data = json.loads(result.stdout)
    if data.get("stop_reason")=="max_tokens" or data.get("subtype")=="error_max_output_tokens":
        raise ConnectionNotice("Claude hit its output limit. Ask for a shorter response or split the task.")
    if data.get("is_error") or data.get("subtype", "success") != "success":
        raise ConnectionNotice("Claude Code declined or failed. Check plan usage and model availability.")
    usage = data.get("usage") or {}
    info = {"model": list((data.get("modelUsage") or {}).keys())[:8] or "unreported",
            "input": usage.get("input_tokens"), "output": usage.get("output_tokens"),
            "api_cost_estimate_usd": data.get("total_cost_usd")}
    return "Claude-Code", data.get("session_id", "local"), data["result"], info


_local_probe = ContextVar("local_probe", default=None)


def _local_timings(data):
    """Copy only bounded numeric Ollama timings, never the model's thinking text."""
    return {key: round(ns / 1_000_000, 3)
            for key in ("total", "load", "prompt_eval", "eval")
            if type(ns := data.get(key + "_duration")) is int and 0 <= ns <= 2**63 - 1}


def _local(provider, spec, text, effort="default"):
    name = spec[1]
    if (len(spec) != 3 or provider != "ollama:" + name
            or not spec[2] or _local_tags().get(name) != spec[2]):
        raise ValueError("The local model changed.")
    details = ollama("POST", "/api/show", {"model": name})
    if (_remote(details) or "completion" not in details.get("capabilities", [])
            or not details.get("model_info")):
        raise ValueError("Local completion unavailable.")
    probe = _local_probe.get()
    if probe is not None and probe["compare"]:
        # A synthetic comparison requires explicit runtime evidence. Never
        # guess support from the model name or the picker alone.
        thinking = details.get("thinking") or {}
        choices = thinking.get("values")
        if ("thinking" not in details["capabilities"] or not isinstance(choices, list)
                or not all(type(v) is bool for v in choices) or set(choices) != {False, True}
                or type(thinking.get("default")) is not bool):
            raise ConnectionNotice("The local engine did not confirm a boolean thinking switch and default.")
        probe.update(boolean_switch=True, default_thinking=thinking["default"])
    _local_only()
    body = {"model": name, "stream": False,
            "messages": [{"role": "user", "content": text}], "options": {"num_predict": _TOKENS,"num_ctx":8192}}
    if effort != "default":
        body["think"] = _local_options(name, details)[effort]
    if local_engine.port.get()!=11434:
        body["keep_alive"]=local_engine.IDLE_SECONDS
    actions=discussion_actions.get()
    if actions:
        body["format"]=dict(type='object',required=['kind','text'],additionalProperties=False,
                            properties=dict(kind=dict(type='string',enum=list(actions)),
                                            text=dict(type='string',minLength=1,maxLength=350)))
        body["options"]["temperature"]=0
    data = ollama("POST", "/api/chat", body)
    if (_remote(data) or data["model"] != name or data.get("done") is not True
            or data.get("done_reason") not in ("stop", "length")
            or data["message"].get("tool_calls")):
        raise ValueError("Unexpected response.")
    if probe is not None:
        thinking_text = data["message"].get("thinking")
        probe.update(ollama_ms=_local_timings(data),
                     thinking_text_present=bool(isinstance(thinking_text, str) and thinking_text.strip()))
    return "Ollama", "one-shot", data["message"]["content"], {
        "model": name, "digest": spec[2], "input": data.get("prompt_eval_count"),
        "output": data.get("eval_count"), "truncated": data["done_reason"] == "length"}


def _api(provider, model, text, effort="default"):
    kind = provider.partition(":")[0]
    if _configured(kind).get(provider) != model:
        raise ValueError("Provider configuration changed.")
    label, host = _CLOUD[kind]
    key = os.environ[kind.upper() + "_API_KEY"]
    if kind == "openai":
        path = "/v1/responses"
        headers = {"Authorization": "Bearer " + key}
        body = dict(model=model, input=text, max_output_tokens=_TOKENS, store=False, tools=[])
        if effort != "default":
            body["reasoning"] = {"effort": effort}
    elif kind == "anthropic":
        path = "/v1/messages"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        body = dict(model=model, messages=[{"role": "user", "content": text}], max_tokens=_TOKENS)
        if effort != "default":
            body["output_config"] = {"effort": effort}
    else:
        path = f"/v1beta/models/{model}:generateContent"
        headers = {"x-goog-api-key": key}
        body = {"contents": [{"role": "user", "parts": [{"text": text}]}],
                "generationConfig": {"maxOutputTokens": _TOKENS, "candidateCount": 1}}
        if effort != "default":
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": effort.upper()}
    data = _request(http.client.HTTPSConnection(host, timeout=110), "POST", path, body, headers)
    info = {"requested_model": model, "model": data.get("model") or "unreported"}
    usage = data.get("usage") or {}
    info.update(input=usage.get("input_tokens"), output=usage.get("output_tokens"))
    if kind == "openai":
        if data["status"] != "completed":
            raise ValueError("Incomplete reply.")
        reported = (data.get("reasoning") or {}).get("effort")
        if reported in ("none", "minimal", *_FULL):
            info["actual_effort"] = reported
        parts = [p["text"] for message in data["output"] if message["type"] == "message"
                 for p in message["content"] if p["type"] == "output_text"]
    elif kind == "anthropic":
        if data["stop_reason"] not in ("end_turn", "max_tokens", "stop_sequence"):
            raise ValueError("Unconfirmed completion.")
        info["truncated"] = data["stop_reason"] == "max_tokens"
        parts = [p["text"] for p in data["content"] if p["type"] == "text"]
    else:
        candidate = data["candidates"][0]
        if candidate["finishReason"] not in ("STOP", "MAX_TOKENS"):
            raise ValueError("Unconfirmed completion.")
        usage = data.get("usageMetadata") or {}
        info.update(model=data.get("modelVersion") or "unreported",
                    input=usage.get("promptTokenCount"), output=usage.get("candidatesTokenCount"),
                    thinking=usage.get("thoughtsTokenCount"),
                    truncated=candidate["finishReason"] == "MAX_TOKENS")
        parts = [p["text"] for p in candidate["content"]["parts"]
                 if "text" in p and not p.get("thought")]
    return label, "one-shot", "\n".join(parts), info


def ask(provider, spec, text, effort="default", *, persist=False):
    """Send one explicit text request. Never return credentials or raw errors."""
    check_text(text)
    try:
        details = describe(provider, spec)
        kind, model = details["provider"], details["model"]
        if effort not in details["efforts"]:
            raise ValueError("Unsupported effort.")
        if kind == "claude":
            if _configured(kind).get(provider) != model:
                raise ValueError("Claude model configuration changed.")
            result = _claude(spec[1], text, model, effort, persist=True) if persist else _claude(spec[1], text, model, effort)
        elif kind=="hermes":
            import hermes_link
            if provider!=hermes_link.ID or len(spec)!=3:
                raise ValueError("Harness Link configuration changed.")
            try:
                result=hermes_link.ask(text,model,effort,spec[2])
            except hermes_link.AgentError as exc:
                raise ConnectionNotice(str(exc)) from None
        elif kind == "chatgpt":
            import chatgpt_plan
            if not spec[2] or provider != f"chatgpt:{model}:{spec[2]}":
                raise ValueError("ChatGPT connection changed.")
            try:
                result = chatgpt_plan.ask(text, model, effort, expected_connection=spec[2])
            except chatgpt_plan._Failure as exc:
                raise ConnectionNotice(str(exc)) from None
        elif kind in ("agy", "codex"):
            import connections
            if provider != f"{kind}:{model}" or not _MODEL.fullmatch(model):
                raise ValueError("Agent configuration changed.")
            adapter = connections.native(kind)
            try:
                result = adapter.ask(text, model, effort, persist=True) if persist and kind=="codex" else adapter.ask(text, model, effort)
            except adapter.AgentError as exc:
                raise ConnectionNotice(str(exc)) from None
        elif provider.startswith("ollama:"):
            if len(spec)==4 and spec[-1]=="isolated":
                with local_engine.run(spec[1],spec[2]):
                    # Ollama's tag digest and the on-disk manifest identifier can differ.
                    # Pin both independently before dispatch.
                    tag_digest = _local_tags()[spec[1]]
                    if local_engine.installed().get(spec[1]) != spec[2]:
                        raise ValueError("Local manifest changed.")
                    result = _local(provider,(spec[0],spec[1],tag_digest),text,effort)
                    result[3]["manifest"] = spec[2]
            else:
                result = _local(provider, spec, text, effort)
        elif kind in _CLOUD:
            result = _api(provider, spec[1], text, effort)
        else:
            raise ValueError("Unsupported provider.")
        label, session, answer, info = result
        # A CLI may report auxiliary models too. Avoid selecting one arbitrarily.
        actual = info.get("model")
        if isinstance(actual, list):
            actual = actual[0] if len(actual) == 1 else None
        info.update(requested_model=model, requested_effort=effort,
                    actual_model=actual if actual and actual != "unreported" else "unknown")
        info.setdefault("actual_effort", "unknown")
        merit.clean(session, identifier=True)
        if not isinstance(answer, str) or not answer.strip():
            raise ConnectionNotice("The model returned no usable text.")
        if len(answer)>65536:
            raise ConnectionNotice("The reply exceeded the journal limit. Request a shorter response.")
        try:
            merit.clean(answer, 65536)
            _reject_key(answer)
        except ValueError:
            raise ConnectionNotice("Reply withheld by the privacy filter. No answer was saved or forwarded.") from None
        models = info["model"] if isinstance(info["model"], list) else [info["model"]]
        for model in models:
            merit.clean(model, 140)
        for field in ("input", "output", "thinking", "api_cost_estimate_usd"):
            count = info.get(field)
            if count is not None and (type(count) not in (int, float)
                                      or not math.isfinite(count) or count < 0):
                raise ValueError("Invalid usage receipt.")
        _reject_key(session)
        _reject_key(merit.clean(json.dumps(info, allow_nan=False), 3000))
        return result
    except ConnectionNotice:
        raise
    except (TimeoutError, subprocess.TimeoutExpired):
        raise ConnectionNotice("The provider timed out. Check its history before sending again.") from None
    except (OSError, KeyError, IndexError, ValueError, TypeError, AttributeError, OverflowError, RuntimeError,
            RecursionError, http.client.HTTPException, subprocess.SubprocessError):
        # Do not expose raw SDK/HTTP exceptions or provider-supplied error details.
        pass
    raise ValueError("No confirmed consultation. Check service status and access before retrying.")
