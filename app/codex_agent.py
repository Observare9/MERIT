"""Optional single-turn Codex native agent for an explicit operator request.

Read-only is a sandbox policy. Native agents can use account state and may
be subject to additional managed settings. Do not automatically dispatch.
References: https://developers.openai.com/codex/cli/reference
            https://developers.openai.com/codex/noninteractive
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading

import merit

# Windows build signed by OpenAI OpCo, LLC. Pin the reviewed CLI surface.
# A new release needs a matching signature and feature review before adding it.
_HASHES = {"40ecc3d8b6899afd8f935a8cccb7d53ba41ffd7c199f679e186d30ddd0d0bf39":
           "0.167.0-alpha.3.2"}
_PROJECT = Path(__file__).resolve().parent
_FEATURES_OFF = (
    "shell_tool", "shell_snapshot", "view_image", "apps", "hooks", "multi_agent",
    "browser_use", "browser_use_external", "computer_use", "image_generation",
    "plugins", "remote_plugin", "plugin_discovery_prefetch", "skill_search",
    "skill_mcp_dependency_install", "memories", "request_permissions_tool",
    "auth_elicitation", "goals", "code_mode", "tool_suggest", "unbounded_connection_retries",
)
_EFFORTS = ("default", "none", "minimal", "low", "medium", "high", "xhigh", "max")
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}")
_GATE = threading.Lock()
_LIMIT = 2_000_000
_GUARD = ("Answer the following request in plain text from the provided material only. "
          "Do not use tools, access files, run commands, change settings, or delegate. "
          "State any limits on what you can establish.\n\n")


class AgentError(ValueError):
    """Errors have static messages. Never propagate raw CLI output."""


def _candidates(home, tools):
    yield home / ".local/bin/codex.exe"
    yield home / ".codex/bin/codex.exe"
    for root in (home/"AppData/Roaming/npm", tools, tools/"codex"):
        npm = root / "node_modules/@openai"
        for arch, target in (("x64", "x86_64"), ("arm64", "aarch64")):
            package = "codex-win32-" + arch
            for pkg in (npm/package, npm/"codex", npm/"codex/node_modules/@openai"/package):
                for leaf in ("bin", "codex"):
                    yield pkg / "vendor" / (target + "-pc-windows-msvc") / leaf / "codex.exe"
    bundle = home / "AppData/Local/OpenAI/Codex/bin"
    if bundle.is_dir() and bundle.resolve() == bundle:
        for folder in sorted(bundle.iterdir(), reverse=True):
            if re.fullmatch(r"[0-9a-fA-F]{16,64}",folder.name):
                yield folder / "codex.exe"


def _pin(candidate):
    try:
        if (candidate.is_absolute() and not candidate.drive.startswith("\\\\")
                and candidate.is_file() and candidate.resolve(strict=True) == candidate
                and candidate.stat().st_size <= 600_000_000):
            with candidate.open("rb") as handle:
                return _HASHES.get(hashlib.file_digest(handle,"sha256").hexdigest())
    except (OSError, RuntimeError):
        pass
    return None


def path():
    """Fixed official installer locations, native binary only, no shims or PATH."""
    if sys.platform != "win32":
        return None
    try:
        for candidate in _candidates(Path.home().resolve(),_PROJECT/"data/tools"):
            if _pin(candidate):
                return str(candidate)
    except (OSError, RuntimeError):
        pass
    return None


def status():
    if not path():
        return "Reviewed Windows Codex CLI unavailable. No login check performed."
    return "Native Codex agent · ChatGPT sign-in checked only on send. Read-only, ephemeral run."


def _verify_text(value, limit):
    import consult
    merit.clean(value, limit)
    consult._reject_key(value)
    return value


def _verify_login(exe, directory, env):
    # The CLI itself resolves its credentials. Never open auth files, run
    # interactive sign-in, display partial keys, or accept API authentication.
    result = subprocess.run([exe, "login", "status"], cwd=directory, env=env,
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    raw = result.stdout + b"\n" + result.stderr
    lines = [line.strip().lower() for line in raw.splitlines()]
    accepted = (b"logged in using chatgpt", b"logged in with chatgpt")
    if (result.returncode or len(raw)>16384 or sum(line in accepted for line in lines)!=1
            or any(b"api key" in l or b"api_key" in l or b"workload identity" in l for l in lines)):
        raise AgentError("Codex could not confirm a ChatGPT sign-in. Run codex login and choose ChatGPT.")


def _command(exe, model, effort):
    cmd = [exe,"exec","--json","--color","never","--ephemeral","--ignore-user-config",
           "--ignore-rules","--skip-git-repo-check","--sandbox","read-only","--strict-config"]
    for value in ('forced_login_method="chatgpt"','model_provider="openai"',
                  'approval_policy="never"', 'web_search="disabled"', 'mcp_servers={}',
                  'history.persistence="none"', 'agents.enabled=false',
                  'features.skip_host_skill_discovery=true'):
        cmd.extend(("-c",value))
    for feature in _FEATURES_OFF:
        cmd.extend(("--disable",feature))
    if model != "default":
        cmd.extend(("--model",model))
    if effort != "default":
        cmd.extend(("-c",f'model_reasoning_effort="{effort}"'))
    return [*cmd, "-"]


def _response(raw, model, effort, version):
    if len(raw) > _LIMIT:
        raise AgentError("Codex response exceeded the size limit.")
    session = None
    started = completed = False
    reply = ""
    usage = {}
    actual = level = "unknown"
    for line in raw.splitlines():
        if not line.strip():
            continue
        event = json.loads(line.decode("utf-8"))
        kind = event["type"]
        if completed:
            raise AgentError("Unexpected additional Codex event.")
        if kind=="thread.started" and session is None:
            session = merit.clean(event["thread_id"], identifier=True)
            _verify_text(session,80)
        elif (session and not started and kind=="item.completed"
              and event["item"]["type"]=="error"
              and event["item"].get("message","").startswith(
                  "Under-development features enabled: skip_host_skill_discovery. ")):
            # This reviewed CLI emits the opt-out of host skill discovery as
            # an advisory before the turn. Still require the full turn receipt.
            continue
        elif kind=="turn.started" and session and not started:
            started = True
            if isinstance(event.get("model"),str) and _MODEL.fullmatch(event["model"]):
                actual = _verify_text(event["model"],100)
            if event.get("reasoning_effort") in _EFFORTS[1:]:
                level = event["reasoning_effort"]
        elif kind in ("item.started","item.updated","item.completed") and started:
            item = event["item"]
            if item["type"] not in ("agent_message","reasoning","todo_list"):
                raise AgentError("Codex reported an unexpected agent action. Check the run before retrying.")
            if (kind=="item.completed" and item["type"]=="agent_message"
                    and item.get("phase") in (None,"final_answer")):
                reply = _verify_text(item["text"],65536)
        elif kind=="turn.completed" and started:
            completed = True
            usage = event.get("usage") or {}
        else:
            raise AgentError("Codex reported an unsuccessful or unexpected event.")
    if not session or not reply or not completed:
        raise AgentError("Missing Codex completion receipt.")

    def count(field):
        val = usage.get(field)
        return val if type(val) is int and 0 <= val <= 10**9 else None

    return "Codex",session,reply,{
        "native_agent":True,"ephemeral":True,"cli_version":version,"model":actual,
        "requested_model":model,"actual_model":actual,
        "requested_effort":effort,"actual_effort":level,
        "input":count("input_tokens"),"output":count("output_tokens"),
        "cached_input":count("cached_input_tokens"),"thinking":count("reasoning_output_tokens")}


def ask(text, model="default", effort="default", *, persist=False):
    """Explicit one-shot request. No login or model calls during discovery."""
    _verify_text(text,12000)
    if not isinstance(model,str) or not _MODEL.fullmatch(model) or effort not in _EFFORTS:
        raise AgentError("Invalid Codex model or reasoning level.")
    _verify_text(model,100)
    if not _GATE.acquire(blocking=False):
        raise AgentError("A Codex request is already active.")
    try:
        exe = path()
        if not exe:
            raise AgentError("Reviewed Codex binary unavailable.")
        keep = ("SYSTEMROOT","WINDIR","USERPROFILE","HOME","APPDATA","LOCALAPPDATA",
                "USER","USERNAME","LANG","PROGRAMFILES")
        env = {k:os.environ[k] for k in keep if k in os.environ}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            env.update(TMP=directory,TEMP=directory,TMPDIR=directory,NO_COLOR="1")
            _verify_login(exe,directory,env)
            version = _pin(Path(exe))
            if not version:
                raise AgentError("Codex binary changed before send.")
            command = _command(exe,model,effort)
            if persist:
                command.remove("--ephemeral")
            result = subprocess.run(command,cwd=directory,env=env,
                                    input=(_GUARD+text).encode("utf-8"),stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=150,
                                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if result.returncode:
                raise AgentError("Codex did not complete. Verify the selected model and account access.")
            response = _response(result.stdout,model,effort,version)
            response[3]["ephemeral"] = not persist
            return response
    except AgentError:
        raise
    except (KeyError,TypeError,ValueError,AttributeError,OSError,RuntimeError,subprocess.SubprocessError):
        pass
    finally:
        _GATE.release()
    raise AgentError("Codex could not confirm delivery. No automatic retry.")
