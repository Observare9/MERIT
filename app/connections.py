"""Desktop-only provider inventory. No keys, account identifiers or tokens in journal data."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import consult

AGENTS = ("agy", "codex")
MODES = ("hybrid", "plans", "local", "custom")
NAMES = {"chatgpt": "ChatGPT", "agy": "Antigravity agent", "codex": "Codex agent"}
CLAUDE_CHOICES = ("default", "opus", "sonnet", "fable", "haiku")
# The two pinned versions are also offered by the model setup wizard.
DESKTOP_CLAUDE = (*CLAUDE_CHOICES, "claude-opus-5-6", "claude-sonnet-5-6")


def menu_path():
    """Per-user preferences live outside the versioned install and journal."""
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home()/".config"
    return root/"MERIT"/"model-menu-v1.json"


def valid_versions(rows):
    return (isinstance(rows, list) and len(rows) <= 31 and
            all(isinstance(v,str) and re.fullmatch(r"gemini[-.][A-Za-z0-9._-]{1,92}",v,re.I)
                for v in rows) and len(set(rows))==len(rows))


def valid_menu(value):
    if type(value) is not dict or set(value)!={"claude","gemini"}:
        return False
    rows = value["claude"]
    return (isinstance(rows,list) and len(rows)<=32 and
            all(isinstance(v,str) and (v in CLAUDE_CHOICES or v in consult._CLAUDE) for v in rows)
            and len(set(rows))==len(rows) and valid_versions(value["gemini"]))


def model_menu():
    try:
        p = menu_path()
        if (not p.is_absolute() or p.drive.startswith("\\\\") or not p.is_file()
                or p.resolve(strict=True)!=p or p.stat().st_size>8192):
            return {}
        with p.open("rb") as f:
            value = json.loads(f.read(8193).decode("ascii"))
        return value if valid_menu(value) else {}
    except (OSError,ValueError,RuntimeError,RecursionError):
        return {}


def save_menu(value):
    # No room IDs, account identifiers, authorization flags or provider secrets.
    if not valid_menu(value):
        raise ValueError("Unsupported model choices. Refresh Connections.")
    p = menu_path()
    if not p.is_absolute() or p.drive.startswith("\\\\") or p.resolve()!=p:
        raise ValueError("Use a local model preferences folder.")
    p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(json.dumps(value,ensure_ascii=True).encode("ascii"))
        os.replace(tmp,p)
    finally:
        tmp.unlink(missing_ok=True)


def menu_choices(server):
    # Derive choices from registered models, never accept free-form model IDs here.
    claude = [consult.describe(k,s)["model"] for k,s in server.inventory.items() if _type(k)=="claude"]
    gemini = [s[1] for k,s in server.inventory.items() if _type(k)=="agy" and s[1]!="default"]
    return dict(claude=claude,gemini=gemini)


def native(kind):
    if kind == "agy":
        import antigravity
        return antigravity
    if kind == "codex":
        import codex_agent
        return codex_agent
    raise ValueError("Unknown agent.")


def plan_specs(kind, models):
    """Bind ChatGPT to an opaque registration. Provider IDs never contain login details."""
    if kind not in NAMES or not models or len(models) > 32:
        raise ValueError("Choose a connection and up to 32 available models.")
    for model in models:
        if not isinstance(model, str) or not consult._MODEL.fullmatch(model):
            raise ValueError("Invalid model ID.")
        consult.check_text(model)
    if kind == "chatgpt":
        import chatgpt_plan as plan
        identity = plan.connection_id()
        labels = {row["slug"]: row["display_name"] for row in plan.catalog()}
        if not identity or not set(models) <= set(plan.models()) or identity != plan.connection_id():
            raise ValueError("Sign in to ChatGPT and choose models listed for this account.")
    elif not native(kind).path():
        raise ValueError("The official agent executable is unavailable.")
    result = {}
    for model in models:
        title = NAMES[kind] + " · " + ("provider default" if model == "default" else model)
        if kind == "chatgpt":
            display = labels.get(model)
            if display and display.casefold() != model.casefold():
                title = f"ChatGPT · {display} ({model})"
            result[f"chatgpt:{model}:{identity}"] = (title, model, identity)
        else:
            result[f"{kind}:{model}"] = (title, model)
    return result


def _type(key):
    return key.split(":", 1)[0]


def _filter(all_specs, mode):
    if mode not in MODES:
        raise ValueError("Unknown connection preference.")
    def allowed(kind):
        if kind == "hermes":
            return mode in ("hybrid","custom")
        if kind == "ollama":
            return mode != "plans"
        if kind in consult._CLOUD:
            return mode == "custom"
        return kind in (*NAMES, "claude") and mode != "local"
    return {k: v for k, v in all_specs.items() if allowed(_type(k))}


def cached_versions(server):
    # Only identifiers, never credentials or proof of access. A fresh
    # session must still accept each selected ID before sending a prompt.
    try:
        path=server.dbpath.parent/"gemini-versions.txt"
        if not path.is_file() or path.is_symlink() or path.stat().st_size>4096:
            return []
        rows=path.read_text("ascii").splitlines()
        if not valid_versions(rows):
            return []
        return list(dict.fromkeys(rows))
    except (OSError,UnicodeError,AttributeError):
        return []


def remember_versions(server,models):
    try:
        folder=server.dbpath.parent
        with tempfile.NamedTemporaryFile(dir=folder,mode="w",encoding="ascii",delete=False) as f:
            f.write("\n".join(models))
        os.replace(f.name,folder/"gemini-versions.txt")
    except (OSError,UnicodeError,AttributeError):
        pass


def attach(server, providers, *, allow_api=False):
    # Only the explicit key wizard can enroll an API route. Ambient keys stay out.
    with server.connection_lock:
        server.inventory = dict(providers) if allow_api else _filter(providers, "hybrid")
        if getattr(server,"desktop",False) and not getattr(server,"phone_login",None):
            import hermes_link
            server.inventory.update(hermes_link.specs())
            remembered = getattr(server,"model_preferences",{}).get("gemini",[])
            if remembered and not allow_api and not any(_type(k)=="agy" for k in server.inventory):
                try:
                    server.inventory.update(plan_specs("agy",["default",*remembered]))
                except (ValueError,OSError):
                    pass  # An unavailable agent must not take other providers offline.
            elif "agy:default" in server.inventory:
                saved=cached_versions(server)
                if saved:
                    server.inventory.update(plan_specs("agy",saved))
        server.mode = "custom" if allow_api else "hybrid"
        server.providers = _filter(server.inventory, server.mode)


def restore():
    import chatgpt_plan as plan
    try:
        models = plan.models()[:32]
        return plan_specs("chatgpt", models) if models else {}
    except (ValueError, OSError, TypeError, KeyError):
        return {}


def _environment():
    keep = ("SYSTEMROOT", "WINDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME",
            "USER", "USERNAME", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL")
    return {k: os.environ[k] for k in keep if k in os.environ}


def claude_signed_in():
    path = consult.claude_path()
    if not path:
        return False
    try:
        with tempfile.TemporaryDirectory() as work:
            result = subprocess.run([path, "auth", "status", "--json"], cwd=work,
                env=_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(result.stdout)
        return (result.returncode == 0 and data.get("loggedIn") is True
                and data.get("authMethod") == "claude.ai")
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return False


def _native_login(kind):
    if kind == "claude":
        path, args = consult.claude_path(), ["auth", "login"]
    elif kind in AGENTS:
        path = native(kind).path()
        args = ["acp", "--login"] if kind == "agy" else ["login"]
    else:
        raise ValueError("Unknown sign-in.")
    if not path:
        raise ValueError("Install the official native app first.")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        result = subprocess.run([path, *args], env=_environment(), cwd=work,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=240, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode or (kind == "claude" and not claude_signed_in()):
        raise ValueError("Sign-in was not confirmed. Open the official app to sign in.")


def _public(server):
    import chatgpt_plan as plan
    return dict(mode=server.mode, cached_gemini=cached_versions(server),
                menu=menu_choices(server), remembered=model_menu() if hasattr(server,"model_preferences") else None,
                gemini_versions=[s[1] for k,s in server.inventory.items() if _type(k)=="agy" and s[1]!="default"],
                api=any(_type(k) in consult._CLOUD for k in server.inventory),
                saved=plan.connected(), account=plan.account()[:100], claude=bool(consult.claude_path()),
                **{kind: bool(native(kind).path()) for kind in AGENTS},
                enabled=sorted({_type(k) for k in server.inventory}))


def update(server, data):
    """Caller already enforces host, origin, CSRF and desktop boundaries."""
    if not getattr(server, "desktop", False) or getattr(server, "phone_login", None):
        raise ValueError("Use the desktop to manage accounts.")
    if not server.connection_lock.acquire(blocking=False):
        raise ValueError("Finish the other connection change first.")
    try:
        action = data.get("action")
        kind = data.get("provider")
        if action in ("remember_menu","forget_menu"):
            if not hasattr(server,"model_preferences"):
                raise ValueError("Use the desktop launcher to manage saved models.")
            choices = menu_choices(server)
            if action == "forget_menu":
                choices = dict(claude=[],gemini=[])
            else:
                if data.get("include_cache") is True:
                    if (data.get("native_consent") is not True or not native("agy").path()
                            or any(_type(k)=="agy" for k in server.inventory)):
                        raise ValueError("Refresh the available agent models.")
                    choices["gemini"] = cached_versions(server)
                    if not choices["gemini"]:
                        raise ValueError("Refresh the available agent models.")
                if choices != data.get("menu") or not any(choices.values()):
                    raise ValueError("The model list changed. Review it again.")
            if not valid_menu(choices):
                raise ValueError("Only supported Claude and Gemini choices can be saved.")
            extra = (plan_specs("agy",["default",*choices["gemini"]])
                     if data.get("include_cache") is True and choices["gemini"] else {})
            save_menu(choices)
            server.model_preferences = choices
            if extra:
                server.inventory = {**server.inventory,**extra}
                server.providers = _filter(server.inventory,server.mode)
        elif action == "catalog" and kind == "agy":
            if data.get("native_consent") is not True or not any(_type(k)=="agy" for k in server.inventory):
                raise ValueError("Enable Antigravity and review the native catalog request.")
            models = native("agy").catalog()
            specs = {k:v for k,v in server.inventory.items() if _type(k)!="agy"}
            # Retain the legacy default for pre-upgrade rooms only when configured.
            if "agy:default" in server.inventory:
                models = [*models, "default"]
            specs.update(plan_specs("agy", models))
            remember_versions(server,[v for v in models if v!="default"])
            if (getattr(server,"model_preferences",{}).get("gemini")
                    and model_menu()==server.model_preferences):
                newer = dict(server.model_preferences,gemini=[v for v in models if v!="default"])
                save_menu(newer)
                server.model_preferences = newer
            server.inventory = specs
            server.providers = _filter(specs, server.mode)
        elif action == "mode":
            mode = data.get("mode")
            if mode == "custom" and not any(_type(k) in consult._CLOUD for k in server.inventory):
                raise ValueError("No API keys in this session.")
            server.providers = _filter(server.inventory, mode)
            server.mode = mode
        elif action in ("enable", "login", "disable") and kind in ("claude", "chatgpt", *AGENTS):
            specs = {k: v for k, v in server.inventory.items() if _type(k) != kind}
            if action != "disable":
                if kind in AGENTS and data.get("native_consent") is not True:
                    raise ValueError("Review native agent access first.")
                if kind == "chatgpt":
                    import chatgpt_plan as plan
                    if action == "login":
                        plan.login()
                    specs.update(plan_specs(kind, plan.models()[:32]))
                else:
                    if action == "login":
                        _native_login(kind)
                    if kind == "claude":
                        if not claude_signed_in():
                            raise ValueError("Sign in through Claude Code with your subscription.")
                        specs.update(consult.claude_specs())
                    else:
                        models = [data.get("model") or "default"]
                        if kind == "agy" and data.get("restore_versions") is True:
                            saved = cached_versions(server)
                            if (models != ["default"] or not saved
                                    or data.get("versions") != saved):
                                raise ValueError("Saved versions changed. Review Antigravity access again.")
                            models.extend(saved)
                        specs.update(plan_specs(kind, models))
            server.inventory = specs
            server.providers = _filter(specs, server.mode)
        elif action != "status":
            raise ValueError("Unknown connection action.")
        return _public(server)
    except (OSError, subprocess.SubprocessError, RuntimeError, ImportError):
        raise ValueError("Connection unavailable. Check the official app and try again.") from None
    finally:
        server.connection_lock.release()
