"""Passive installation hints and owner-reviewed continuity advice.

No model discovery, login files, credentials, PATH searches or provider calls.
Only fixed installation locations are checked. A binary is not proof of access.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys

import cli_models
import consult
import hermes_link
import merit


_HANDOFFS = {
    "chatgpt": "Review the selected memory file in the intended private ChatGPT project. Check its members first.",
    "openai": "API history is separate. Review the chosen excerpts before adding them to a private ChatGPT project.",
    "claude": "Use a saved Claude Code resume reference only when Continue elsewhere shows one. Otherwise review a private Claude project snapshot.",
    "anthropic": "API history is separate. Review the chosen excerpts before adding them to a private Claude project.",
    "codex": "Use a saved Codex resume reference only when shown. Check the account, working directory and tool permissions first.",
    "agy": "Use the Antigravity conversation reference only when shown. Verify permissions and the active account before continuing.",
    "gemini": "API history is separate. Confirm the destination account and sharing before adding approved excerpts to a private Gemini Gem.",
    "hermes": "Review the single-participant handoff offline. Verify gateway identity, memory, tools and costs separately. A new conversation can still share agent memory.",
    "ollama": "Review the exact local model and its digest, offline mode and available resources. Keep the handoff on the approved device.",
}
_OUTCOMES = ("unknown", "started", "uncertain", "failed", "saved", "unsent", "refused")


def guide(kind, outcome="unknown"):
    """No handoff payload, account data or command is constructed."""
    if type(kind) is not str or kind not in _HANDOFFS or outcome not in _OUTCOMES:
        raise ValueError("Choose a supported provider family and delivery status.")
    if outcome == "saved":
        next_step = "Use the existing receipt. Do not resubmit a completed request."
    elif outcome == "refused":
        next_step = "Review the refusal with the owner. Do not route around permission or budget limits."
    elif outcome == "unsent":
        next_step = ("Keep a local draft. If a different recipient is needed, recheck the audience "
                     "and get separate approval before sharing any material.")
    else:
        next_step = "Pause and reconcile delivery and charges with the original provider before considering another request."
    return {
        "family": kind, "delivery": outcome, "action": next_step, "automatic_retry": False,
        "continuity": _HANDOFFS[kind],
        "review": ("For confirmed exchanges, open Continue elsewhere and select the intended participant. "
                   "Use Choose memory excerpts to preview the minimum necessary text. "
                   "A snapshot does not sync or delete earlier copies."),
        "budget": ("A direct API requires an enabled desktop budget and independent billing checks."
                   if kind in consult.METERED_KINDS else
                   "Verify plan limits and any tool or gateway costs separately."),
    }


def _family_counts(routes):
    """Accept sanitized in-memory metadata only. Never return paths, IDs or model names."""
    if routes is None:
        return None
    if type(routes) is not list or len(routes)>32*len(_HANDOFFS):
        raise ValueError("Expected a bounded list of provider and model pairs.")
    counts=Counter()
    seen=set()
    for row in routes:
        if type(row) is not dict or row.keys()!={"provider","model"}:
            raise ValueError("Supply only provider and model fields.")
        kind,model=row["provider"],row["model"]
        if type(kind) is not str or kind not in _HANDOFFS or type(model) is not str:
            raise ValueError("Invalid provider metadata.")
        merit.clean(model,100)
        if kind=="ollama":
            valid=consult._LOCAL.fullmatch(model) and "cloud" not in model.lower() and ".." not in model
        elif kind=="hermes":
            valid=model==hermes_link.MODEL
        else:
            valid=consult._MODEL.fullmatch(model)
        if not valid or (kind,model) in seen or counts[kind]>=32:
            raise ValueError("Invalid, repeated or excessive model selections.")
        seen.add((kind,model))
        counts[kind]+=1
    return dict(sorted(counts.items()))


def _ollama_binary(home):
    # Do not use local_engine.installation() here. It inspects the model store.
    paths=([home/"AppData/Local/Programs/Ollama/ollama.exe"] if sys.platform=="win32" else
           [Path("/Applications/Ollama.app/Contents/Resources/ollama"),
            Path("/usr/local/bin/ollama"),Path("/usr/bin/ollama")])
    return any(cli_models._regular(p) and os.access(p,os.X_OK) for p in paths)


def _installations():
    state=dict.fromkeys(("agy","codex","claude","ollama"),"not-checked")
    try:
        home=Path.home()
        if not home.is_absolute() or home.drive.startswith("\\\\"):
            return state
        native=cli_models.diagnostics()
        for kind in ("agy","codex"):
            hint=native[kind]["installation"]
            if hint in ("native","launcher-only","missing"):
                state[kind]=hint
        state["claude"]="native" if consult.claude_path() else "missing"
        state["ollama"]="native" if _ollama_binary(home) else "missing"
    except (OSError,RuntimeError):
        pass
    return state


def report(routes=None):
    counts=_family_counts(routes)
    return {
        "installation_hints": _installations(),
        "supplied_model_counts": counts,
        "scope": ("Fixed executable locations only. Missing means not detected there. "
                  "Null counts mean no metadata supplied. Counts describe syntax only."),
        "unverified": ["executable version", "sign-in", "account", "permissions",
                       "model availability", "offline mode", "gateway", "billing"],
        "automatic_dispatch": False,
        "fallback": "Preserve the draft locally. Check the original receipt and review any audience change first.",
    }


class _Parser(argparse.ArgumentParser):
    def error(self,message):
        self.exit(2,"Invalid option. Use --help for supported families and delivery states.\n")


def main(args=None):
    p=_Parser(description=__doc__,allow_abbrev=False)
    p.add_argument("family",nargs="?",choices=sorted(_HANDOFFS),help="Show a manual continuity guide")
    p.add_argument("--outcome",choices=_OUTCOMES,help="Delivery state for the selected family")
    options=p.parse_args(args)
    if options.outcome and not options.family:
        p.error("A provider is required.")
    # Requesting instructions alone does not even inspect installed executables.
    result=guide(options.family,options.outcome or "unknown") if options.family else report()
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
