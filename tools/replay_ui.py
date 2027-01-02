"""Render the desktop discussion panel with a fixed, offline test transport."""
from dataclasses import asdict
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import demo

WEB = HERE.parent / "app" / "web"


def frames():
    room = demo.discussion()
    rows = []
    for reply in demo.REPLIES:
        turn = room.reserve()
        if turn.speaker == "C" and turn.prompt != demo.TASK:
            raise ValueError("Unexpected worker prompt")
        msg = room.deliver(turn, reply)
        rows.append(dict(prompt=turn.prompt, message=asdict(msg), links=room.audit(), waiting=room.waiting(),
                         speaker=room.next_speaker() if room.state == "active" else None,
                         state=room.state, calls=room.calls))
    if tuple(room.messages) != tuple(demo.replay()):
        raise ValueError("Replay diverged")
    return dict(goal=room.goal, a=room._brief["A"], b=room._brief["B"],
                task=room.specialist, limit=room.limit, rows=rows)


def render():
    index = (WEB / "index.html").read_text("utf8")
    start = index.index('<dialog id="discuss-panel"')
    panel = index[start:index.index("</dialog>", start) + len("</dialog>")]
    css = "\n".join((WEB / name).read_text("utf8") for name in ("style.css", "team.css"))
    script = (WEB / "discussion.js").read_text("utf8")
    payload = json.dumps(frames()).replace("<", r"\u003c")
    replacements = {"/*STYLES*/": css, "<!--PANEL-->": panel,
                    "/*CLIENT*/": script, "/*DATA*/": payload}
    anchors = ("<style>\n/*STYLES*/\n", '<!--PANEL-->\n<template id="controls">',
               "<script>\nconst replay=/*DATA*/;\n", "\n/*CLIENT*/\nel('open').click();")
    if (any(SHELL.count(marker) != 1 for marker in replacements) or
            any(anchor not in SHELL for anchor in anchors)):
        raise ValueError("Incomplete panel template")
    return re.sub("|".join(map(re.escape, replacements)),
                  lambda match: replacements[match.group()], SHELL)


SHELL = r"""<!doctype html>
<html lang="en" data-dark="yes"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>MERIT | Eleven seconds left</title><style>
/*STYLES*/
body{background:#0b1220;align-items:center;justify-content:center;overflow:auto}
#again,.guide button{border:1px solid #3c5269;border-radius:9px;padding:10px 17px;font-weight:600}
#discuss-panel[open]{display:grid;grid-template-columns:31% 69%;width:min(1010px,97vw);
 max-height:96dvh;height:min(742px,96dvh);max-width:98vw;border-color:#2c4059;
 background:#101b2c;padding:0;gap:0;--side:#19273a;--muted:#cbd6e3;--accent:#93b5ff;
 --bg:#101b2c;--line:#38516d;--ink:#f2f6ff;color:var(--ink)}
.guide{padding:32px 25px;background:#0d1625;display:flex;flex-direction:column;gap:17px;overflow:auto}
.guide b{letter-spacing:4px;font-size:22px}.guide small{font:600 13px Consolas,monospace;letter-spacing:1.2px;color:#8ee5cc}
.guide h1{font:600 36px/1.08 "Segoe UI",sans-serif;letter-spacing:-1px;margin:6px 0}
#discuss-panel .guide p{margin:0;font-size:16px}.guide summary{cursor:pointer;color:#93b5ff;font-weight:600}.guide pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.55 Consolas,monospace;color:#e2eafa;max-height:175px;overflow-y:auto}.guide #insight{color:#d1dff4;font-size:17px}
.guide hr{width:100%;border:none;border-top:1px solid var(--line);margin:7px 0}
.guide .controls{margin-top:auto;display:flex;gap:10px;flex-wrap:wrap}
.guide button#advance{background:#93b5ff;color:#051736;border:0}
.guide button:disabled{opacity:.55}.guide button:focus-visible{outline:3px solid #76ebd2}
#discuss-panel .stage{display:flex;flex-direction:column;min-height:0;padding:16px 22px;overflow:auto}
#discuss-panel #discuss-feed{margin:0;flex:1;overflow:auto;min-height:190px}
#discuss-feed li{margin:0 0 7px;padding:8px 14px;font-size:16px;line-height:1.4;color:#f0f3fa}
#discuss-feed strong{font-size:14px;margin:0 0 2px}
#discuss-feed li[data-final] strong{color:#8ee5cc}
#discuss-feed li[data-final]{border-color:#8ee5cc!important}
#discuss-panel #discuss-copy{display:none}
#discuss-status{padding-top:6px}
@media(max-width:760px){#discuss-panel[open]{display:block;height:96dvh;overflow:auto}
.guide{padding:14px;gap:8px}.guide h1{font-size:24px}.guide hr,.guide .intro{display:none}
#discuss-panel .stage{padding:12px;overflow:visible}#discuss-panel #discuss-feed{flex:auto;max-height:43dvh;overflow:auto}
.guide #insight{font-size:15px}.guide b{font-size:16px}.guide .controls{margin:0}}
</style><button id="again">Open the replay</button><button id="discuss-open" hidden></button>
<!--PANEL-->
<template id="controls"><div class="guide">
 <b>MERIT</b><small>OFFLINE REPLAY</small>
 <h1>Eleven<br>seconds left</h1>
 <p class="intro">A sensor sends a duplicate. Does that buy it another 90 seconds?</p>
 <hr><small id="counter"></small><p id="insight" aria-live="polite"></p>
 <details id="inspect"><summary id="who">Inspect prompt</summary><pre tabindex="0" id="exact"></pre></details>
 <div class="controls"><button id="back">Back</button><button id="advance">Next turn</button></div>
 <p>Scripted replies &middot; No network</p>
</div></template>
<script>
const replay=/*DATA*/;
const $=id=>document.getElementById(id), el=id=>$('discuss-'+id);
const state={desktop:true,epoch:'offline',isolated_text:{C:true}},current={room:{mode:'selected'}};
const message={value:replay.goal},rid=()=>1,effortFor=()=> 'scripted',refresh=()=>{};
const roomProviders=()=>Array.from('ABC',id=>({id,name:id,model:id==='C'?'specialist':'peer',access:'local'}));
const original=el('panel').cloneNode(true);
function display(target){
const panel=original.cloneNode(true), stage=document.createElement('div');
el('panel').replaceWith(panel);
stage.className='stage';stage.append(...panel.childNodes);
panel.append($('controls').content.cloneNode(true),stage);
const notes=[
 'A knows when the reading arrived. That tells us nothing about its age.',
 'B asks for the sample time. The original question stays open.',
 'The sensor sampled at 61. By delivery, 79 seconds had passed.',
 'B asks for one calculation. C receives the exact task shown in turn #4.',
 'C returns 151 seconds. The router links that result to request #4.',
 'B answers the first question. All three requests now have a reply.',
 '151 minus 140 leaves 11 seconds. The router checked the reply links. The script supplied the math.'
];
el('limit').add(new Option(String(replay.limit),String(replay.limit),true,true));
let cursor=0, pending;
$('back').onclick=()=>display(cursor-1);
$('advance').onclick=()=>{
 if(cursor===replay.limit)display(1);
 else if(pending){target=cursor+1;pending(true)}
};
$('again').onclick=()=>display(1);
function describe(n){
 cursor=n;
 $('who').textContent='Read '+replay.rows[n-1].message.speaker+"'s prompt";
 $('exact').textContent=replay.rows[n-1].prompt;
 $('inspect').open=false;
 $('counter').textContent='TURN 0'+n+' / 0'+replay.limit;
 $('insight').textContent=notes[n-1];
 $('back').disabled=n===1;
 if(n===replay.limit)$('advance').setAttribute('aria-label','Replay from the beginning');
 $('advance').textContent=n===replay.limit?'Replay':'Next turn';
 requestAnimationFrame(()=>{el('feed').scrollTop=el('feed').scrollHeight});
}
async function api(path,data){
 if(path!=='discussion')throw Error('Offline replay only');
 if(data.op==='stop'){
  // Release the paused step so the desktop handler can finish and close.
  pending?.(false);
  el('status').textContent='Stopped. No further turns will be shown.';
  pending=null;$('advance').textContent='Restart';$('advance').onclick=()=>display(1);
  $('counter').textContent='STOPPED';$('insight').textContent='Playback stopped. No model was running.';
  return {};
 }
 if(data.op==='start'){
  if(!['goal','a','b','task','limit'].every(k=>data[k]===replay[k]))throw Error('Plan differs');
  return {id:'demo',state:'active',calls:0,speaker:'A'};
 }
 if(data.op!=='step'||data.after!==cursor)throw Error('Unexpected step');
 if(cursor>=target){
  const advance=await new Promise(resolve=>{pending=resolve});
  if(!advance)return {};
 }
 pending=null;
 const row=replay.rows[cursor];
 describe(row.calls);
 return row;
}
/*CLIENT*/
el('open').click();
for(const seat of 'ABC'){el(seat).value=seat;el(seat).onchange()}
for(const k of ['a','b','task','limit'])el(k).value=replay[k];
el('followup').checked=true;
// The offline viewer has no form target. Call the real submit handler
// directly after validation, including in readers that disable navigation.
const form=el('plan');
if(!form.checkValidity())throw Error('Invalid sample plan');
form.onsubmit(new Event('submit',{cancelable:true}));
$('advance').focus({preventScroll:true});
}
const wanted=Number(location.hash.slice(1));
display(Number.isInteger(wanted)&&wanted>=1&&wanted<=replay.limit?wanted:1);
</script></html>"""


def export(target):
    if target.is_relative_to(HERE.parent):
        raise SystemExit("Save the replay outside the repository.")
    page = render()
    with target.open("x", encoding="utf8", newline="\n") as output:
        output.write(page)


if __name__ == "__main__":
    if len(sys.argv) != 2 or Path(sys.argv[1]).suffix.lower() != ".html":
        raise SystemExit("Give a new .html path outside the checkout.")
    export(Path(sys.argv[1]).resolve())
