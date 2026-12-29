"""Generate a single self-contained browser edition from the same interface."""
from pathlib import Path
import json
import re
import routing
import workspace_app

ROOT = Path(__file__).resolve().parent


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
    html=read("index.html").replace('<link rel="stylesheet" href="/style.css">',csp+'<style>'+read("style.css")+'</style>')
    html=re.sub(r"<!--fleet-start-->.*?<!--fleet-end-->","",html,flags=re.S)
    html=html.replace('<script defer src="/app.js"></script>','').replace('</body>',"".join(
        '<script>'+s+'</script>' for s in scripts)+'</body>')
    with path.open('x', encoding='utf-8', newline='\n') as f:
        f.write(html)


if __name__=="__main__":
    import sys
    build(Path(sys.argv[1]))
