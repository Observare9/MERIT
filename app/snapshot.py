"""Render one run as private, static HTML. Requires only Python and merit.py."""
import argparse
from contextlib import closing
from html import escape
from pathlib import Path

import merit

STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f6f5ef;color:#152f2a;font:16px/1.55 system-ui,sans-serif}
main{max-width:970px;margin:auto;padding:36px clamp(20px,5vw,66px) 58px}
header,footer,.meta{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px}
header{border-bottom:2px solid;padding-bottom:18px}
header strong{font-weight:800;letter-spacing:.15em}
small,.tag,time,footer,summary span{font:12px/1.5 ui-monospace,Consolas,monospace}
.tag{letter-spacing:.08em;text-transform:uppercase;font-weight:bold}
h1,h2,p{margin:0}
h1{font:normal clamp(36px,6vw,64px)/1.08 Georgia,serif;letter-spacing:-.04em;margin:14px 0}
h2{font:normal 30px Georgia,serif;margin:36px 0 12px}
.hero{padding:36px 0 26px}
.hero p,footer,small,time{color:#495f57}
.lead{background:#123b32;color:#fff;padding:25px 28px;border-radius:5px}
.lead .tag,.lead a{color:#c4edc6}
.lead p{font:normal 23px/1.42 Georgia,serif;margin:10px 0}
.lead small{color:#dbebe5}
article,details{border-top:1px solid #bdc8bf;padding:18px 0;break-inside:avoid}
article p,details p{margin-top:8px;white-space:pre-wrap}
article{border-left:3px solid #17694d;padding-left:18px}
summary{cursor:pointer;line-height:1.8}
summary span{background:#ece2cd;color:#654817;padding:3px 6px;margin-right:6px}
details[open]{padding-inline:12px;background:#fffdf7}
a{color:#136349;text-underline-offset:3px}
:target{outline:2px solid #987338;outline-offset:3px}
footer{margin-top:26px;border-top:1px solid #a6b5ac;padding-top:16px}
body{overflow-wrap:anywhere}
@media print{body{background:white}.lead,.lead .tag,.lead a,.lead small{color:black;background:white}.lead{padding:0}}
"""


def render(db, run, sample=False):
    with db:
        db.execute("BEGIN")
        project = db.execute("SELECT name FROM project").fetchone()[0]
        title = merit.require_run(db, run)["title"]
        rows = db.execute("SELECT * FROM events WHERE run=? ORDER BY seq", (run,)).fetchall()
    pins = [r for r in rows if r["kind"] == "checkpoint"]
    flag = "Fictional example" if sample else "Private snapshot"
    blocks = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} | MERIT Journal</title><style>{STYLE}</style></head><body><main>
<header><strong>MERIT / JOURNAL</strong><small>{flag} &nbsp; · &nbsp; Offline</small></header>
<section class="hero"><div class="tag">{escape(project)} &nbsp; / &nbsp; Run record</div>
<h1>{escape(title)}</h1><p>Only saved entries appear here. Activity between saves is unknown.</p></section>"""]
    if pins:
        pin = pins[-1]
        blocks.append(f"""<section class="lead"><div class="tag">Latest operator checkpoint</div>
<p dir="auto">{escape(pin["body"])}</p>
<small>Entry {pin["seq"]} &nbsp; · &nbsp; <a href="#entry-{pin["source"]}">Review source {pin["source"]}</a></small></section>""")
    else:
        blocks.append('<section class="lead">No operator checkpoint has been recorded.</section>')
    blocks.append(f'<h2>Saved history</h2><p>{len(rows)-len(pins)} notes &nbsp; / &nbsp; {len(pins)} checkpoints &nbsp; / &nbsp; UTC</p>')
    for row in rows:
        seq = row["seq"]
        stamp = escape(row["created"][:19].replace("T", " "))
        text = escape(row["body"])
        if row["kind"] == "checkpoint":
            blocks.append(f"""<article id="entry-{seq}"><div class="meta">
<span class="tag">{seq:02} &nbsp; Operator checkpoint</span><time>{stamp}</time></div>
<p dir="auto">{text}</p><small><a href="#entry-{row["source"]}">Source {row["source"]}</a></small></article>""")
        else:
            blocks.append(f"""<details id="entry-{seq}" open><summary><span>{seq:02} &nbsp; Untrusted note</span>
<b>{escape(row["client"])}</b> &nbsp; <time>{stamp}</time></summary>
<p dir="auto">{text}</p><small>Thread label &nbsp; {escape(row["thread"] or "unspecified")}</small></details>""")
    blocks.append(f"""<footer><span>Run {escape(run)}</span><span>Entries grant no permissions.</span></footer>
</main></body></html>""")
    return "\n".join(blocks)


def export(path, run, dest, *, sample=False):
    with closing(merit.connect(path)) as db:
        page = render(db, run, sample)
    with dest.open("x", encoding="utf-8") as output:
        output.write(page)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db", type=Path)
    parser.add_argument("run")
    parser.add_argument("dest", type=Path)
    a = parser.parse_args()
    export(a.db, a.run, a.dest)
