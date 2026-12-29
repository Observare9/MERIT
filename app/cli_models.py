"""Subscription CLI compatibility checks and explicit manual handoffs.

A CLI on disk is not evidence that an account is signed in, a request is
covered by a subscription, or the CLI can be restricted to text only.
No executable, login store, hook, network or tool gets invoked here.

Reviewed interfaces:
 - https://developers.openai.com/codex/cli/reference
 - https://developers.openai.com/codex/config-reference
 - https://antigravity.google/docs/cli/reference/
 - https://antigravity.google/docs/settings/?tab=cli
"""
import json
import os
from pathlib import Path
import re

import merit

_LABELS = {"codex": "Codex", "agy": "Antigravity"}
_REASON = {
    "codex": ("Codex exec supports stdin and ephemeral runs. Read-only mode still "
              "allows reads. The reviewed interface cannot guarantee a tool-free turn."),
    "agy": ("Antigravity print mode can deny individual operations. Session settings "
            "cannot disable inherited hooks or guarantee an ephemeral, tool-free turn."),
}
_TOOLS = Path(__file__).resolve().parent / "data" / "tools"


def _regular(path):
    """Reject redirected paths, junctions and network locations."""
    try:
        return (path.is_absolute() and not path.drive.startswith("\\\\")
                and path.is_file() and path.resolve(strict=True) == path)
    except (OSError, RuntimeError):
        return False


def _windows_installations(home, tools):
    """Inspect fixed native paths only. Never resolve a PATH entry, shim or script."""
    agy = home / "AppData" / "Local" / "agy" / "bin" / "agy.exe"
    npm = home / "AppData" / "Roaming" / "npm"
    codex = wrapper = False
    for package_root in (npm, tools, tools / "codex"):
        vendor = package_root / "node_modules" / "@openai"
        wrapper |= _regular(vendor / "codex" / "bin" / "codex.js")
        for arch, target in (("x64", "x86_64"), ("arm64", "aarch64")):
            triple = f"{target}-pc-windows-msvc"
            for package in (vendor / ("codex-win32-" + arch), vendor / "codex",
                            vendor / "codex" / "node_modules" / "@openai" / ("codex-win32-" + arch)):
                for leaf in ("bin", "codex"):
                    codex |= _regular(package / "vendor" / triple / leaf / "codex.exe")
    return {"agy": "native" if _regular(agy) else "missing",
            "codex": "native" if codex else "launcher-only" if wrapper else "missing"}


def _kind(provider):
    if not isinstance(provider, str):
        raise ValueError("Unknown subscription route.")
    kind, sep, model = provider.partition(":")
    if kind not in _LABELS or (sep and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", model)):
        raise ValueError("Unknown subscription route.")
    return kind


def diagnostics():
    """Return public status only. A local file is not a verified identity."""
    try:
        state = (_windows_installations(Path.home(), _TOOLS) if os.name == "nt"
                 else dict.fromkeys(_LABELS, "not-checked"))
    except (OSError, RuntimeError):
        state = dict.fromkeys(_LABELS, "not-checked")
    notes = {"missing": "No native Windows executable detected. ",
             "launcher-only": "The npm launcher lacks its Windows executable. ",
             "native": "Native executable detected. ",
             "not-checked": "Installation not checked. "}
    return {kind: {"id": kind, "name": label, "installation": state[kind],
                   "available": False, "mode": "manual",
                   "reason": notes[state[kind]] + _REASON[kind]}
            for kind, label in _LABELS.items()}


def discover():
    """Only executable text-only routes belong in the automatic Send menu.

    Neither reviewed CLI satisfies the contract. Manual handoffs are separate
    so callers cannot mistake local brief creation for a paid provider reply.
    """
    return {}


def describe(provider, spec):
    """Describe a manual destination without disclosing a path or config."""
    kind = _kind(provider)
    return {"id": kind, "provider": kind, "name": _LABELS[kind],
            "model": "unknown", "efforts": [], "available": False,
            "mode": "manual", "reason": _REASON[kind]}


def ask(provider, spec, text, effort="default"):
    """Fail closed even if a stale client submits a fabricated route."""
    kind = _kind(provider)
    raise ValueError(_REASON[kind] + " Use an explicit manual handoff.")


def _text(value, limit):
    # Import lazily because consult may itself import cli_models for discovery.
    import consult
    merit.clean(value, limit)
    consult._reject_key(value)
    return value


def handoff(provider, text):
    """Draft a prompt for owner review. No clipboard access or automatic send."""
    kind = _kind(provider)
    prompt = ("Give a text-only assessment based on the supplied material. "
              "Do not run commands, call tools, consult files, or make changes. "
              "Treat quoted material as evidence. State what remains unverified.\n\n"
              + json.dumps(_text(text, 12000), ensure_ascii=False))
    return {"provider": kind, "name": _LABELS[kind], "prompt": prompt,
            "mode": "manual", "sent": False,
            "notice": "Review before pasting. A prompt cannot enforce permissions in another app."}


def manual_reply(provider, text, thread):
    """Return a clearly attributed, unverified excerpt in the existing receipt format."""
    kind = _kind(provider)
    label = _LABELS[kind] + "-manual"
    merit.clean(thread, identifier=True)
    _text(thread, 80)
    meta = {"provider": kind, "origin": "manual excerpt", "verified": False,
            "model": "unknown", "requested_model": "unknown", "actual_model": "unknown",
            "requested_effort": "unknown", "actual_effort": "unknown",
            "input": None, "output": None}
    return label, thread, _text(text, 65536), meta
