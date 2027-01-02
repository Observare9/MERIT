"""Check the recorded discussions, or write a self-contained read-only viewer."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web"
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tools")]

from live_dialogue import Dialogue
from live_sensor import plan
from recorded_runs import RUNS


def check(run):
    p = run["plan"]
    local = "sample" in run
    d = Dialogue(p["goal"], p["a"], p["b"], limit=p["limit"],
                 require_followup=p["require_followup"], clarification=p.get("clarification", ""))
    turns, roles = [], {}
    for item in run["turns"]:
        t = d.reserve(structured=local)
        elapsed = item["elapsed_ms"]
        if type(elapsed) is not int or elapsed < 0 or (turns and elapsed < turns[-1]["elapsed_ms"]):
            raise ValueError("Invalid order")
        if sha256(t.prompt.encode()).hexdigest() != item["prompt_sha256"]:
            raise ValueError("Reconstructed prompt differs")
        model = item["model"]
        if roles.setdefault(t.speaker, model) != model:
            raise ValueError("Speaker changed")
        message = d.deliver(t, item["reply"])
        if message.kind + ": " + message.text != item["reply"]:
            raise ValueError("Invalid action")
        turns.append(dict(**item, prompt=t.prompt, speaker=t.speaker,
                          kind=message.kind, text=message.text, parent=message.parent))
    if set(roles.values()) != ({"qwen3.5:9b"} if local else {"gpt-6.3-astra", "gemini-4-neon"}):
        raise ValueError("Unexpected model labels")
    if (d.state not in ("candidate", "unresolved") or d.state != run.get("state", "candidate")
            or (d.state == "candidate" and d.waiting()) or d.audit() != run["links"]):
        raise ValueError("Incomplete discussion")
    # List equality alone treats True and 1.0 as turn 1.
    if any(type(number) is not int for pair in run["links"] for number in pair):
        raise ValueError("Expected integer turn numbers in reply links")
    result = dict(run, turns=turns)
    if local:
        # The prompt hashes cover the plan, but not the separate sample field.
        modes = ({}, {"staged": True}, {"open_roles": True}, {"introduce": True})
        if not any(plan(run["sample"], **mode) == {"clarification": "", **p} for mode in modes):
            raise ValueError("Sample and recorded instructions disagree")
        deadline = run["sample"] + 90
        result.update(deadline=deadline, stale=140 >= deadline)
    return result


def render():
    data = json.dumps([check(run) for run in RUNS], ensure_ascii=True).replace("<", r"\u003c")
    index = (WEB / "index.html").read_text("utf8")
    mark = re.search(r'<symbol id="mark".*?</symbol>', index).group()
    glyphs = (WEB / "team.js").read_text("utf8").split("const glyphs={", 1)[1].split("};", 1)[0]
    icons = {k: v for k, v in re.findall(r"(\w+):'([^']+)'", glyphs) if k in ("gpt", "gemini", "local")}
    if len(icons) != 3:
        raise ValueError("Desktop icons changed")
    template = (ROOT / "tools" / "conversations.html").read_text("utf8")
    replacements = {"<!--MARK-->": mark, "/*DESKTOP*/": (WEB / "style.css").read_text("utf8"),
                    "/*ICONS*/": json.dumps(icons), "/*RECORDS*/": data}
    anchors = ('<svg width="0" height="0" aria-hidden="true"><!--MARK--></svg>',
               "<style>\n/*DESKTOP*/\n",
               "const records=/*RECORDS*/, icons=/*ICONS*/;")
    if (any(template.count(marker) != 1 for marker in replacements) or
            any(anchor not in template for anchor in anchors)):
        raise ValueError("Incomplete reader template")
    return re.sub("|".join(map(re.escape, replacements)),
                  lambda match: replacements[match.group()], template)


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        for record in RUNS:
            result = check(record)
            print(result["title"], len(result["turns"]), "turns", result.get("state", "candidate"), result["links"])
        print("Prompt reconstruction and reply links checked. No provider contacted.")
    elif len(sys.argv) == 2 and sys.argv[1].endswith(".html"):
        path = Path(sys.argv[1]).resolve()
        if path.is_relative_to(ROOT):
            raise SystemExit("Choose a new file outside the checkout.")
        page = render()
        try:
            with path.open("x", encoding="utf8", newline="\n") as target:
                target.write(page)
        except FileExistsError:
            raise SystemExit("That file already exists. Choose a new .html filename.") from None
    else:
        raise SystemExit("Use --check or supply a new .html path outside this checkout.")
