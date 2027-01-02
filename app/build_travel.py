"""Generate a single self-contained browser edition from the same interface."""
from pathlib import Path
import json
import routing
import workspace_app

ROOT = Path(__file__).resolve().parent


def travel_template(html):
    # Remove only complete, non-nested desktop blocks before injecting assets.
    first, *blocks = html.split("<!--fleet-start-->")
    end = "<!--fleet-end-->"
    if not blocks or end in first or any(block.count(end) != 1 for block in blocks):
        raise ValueError("Expected paired fleet markers in the Travel template")
    return first + "".join(block.partition(end)[2] for block in blocks)


def build(path):
    web = ROOT/"web"
    read = lambda name: (web/name).read_text(encoding="utf-8")
    skills = routing.catalog()
    for skill in skills:
        skill["template"]=routing.route("Draft a plan", skill_id=skill["id"])["prompt"].replace(
            'Requested task (quoted)\n"Draft a plan"\n\n','')
    seed=json.dumps({"skills":skills,"example":workspace_app.EXAMPLE},ensure_ascii=False).replace("<","\\u003c")
    scripts=["window.MERIT_SEED="+seed+";",read("portable.js"),read("app.js")]
    if any("</script" in js.lower() for js in scripts):
        raise ValueError("Unexpected script terminator")
    csp = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; img-src data:; form-action 'none'; base-uri 'none'">"""
    html = travel_template(read("index.html"))
    style = '<link rel="stylesheet" href="/style.css">'
    script = '<script defer src="/app.js"></script>'
    for slot in (style, script, "</body>"):
        if html.count(slot) != 1:
            raise ValueError(f"Expected exactly one {slot} in the Travel template")
    html = html.replace(script, "").replace(style, csp + "<style>" + read("style.css") + "</style>")
    html = html.replace("</body>", "".join("<script>" + s + "</script>" for s in scripts) + "</body>")
    with path.open('x', encoding='utf-8', newline='\n') as f:
        f.write(html)


if __name__=="__main__":
    import sys
    build(Path(sys.argv[1]))
