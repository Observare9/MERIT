"""Static local field report. No scripts, embedded payloads or external resources."""
from datetime import datetime,timezone
from html import escape


def utc(seconds):
    return datetime.fromtimestamp(seconds,timezone.utc).strftime('%d %b %Y · %H:%M:%S UTC')


def duration(seconds):
    m,s=divmod(seconds,60)
    return f'{m}:{s:02d}'


def age(row):
    return row['scrape_s']-row['sample_s'] if row['sample_s'] is not None else None


def chart(rows):
    """Source age by elapsed time. Preserve gaps and every recorded point."""
    first=rows[0]['scrape_s']
    span=max(1,rows[-1]['scrape_s']-first)
    peak=max(150,max((age(r) or 0) for r in rows))
    def x(r):
        return 52+858*(r['scrape_s']-first)/span
    def y(v):
        return 192-154*v/peak
    parts=['<svg viewBox="0 0 942 235" role="img" aria-label="Age of the last measurement in seconds by elapsed time">']
    ticks=[0,60,120] if peak<=480 else [120,peak//2]
    for v in ticks+([peak] if peak>156 else []):
        color='#f6bf69' if v==120 else '#526360'
        parts.append(f'<path d="M52 {y(v):.1f} H910" stroke="{color}" stroke-dasharray="4 5"/>'
                     f'<text x="44" y="{y(v)+4:.1f}" text-anchor="end">{v}s</text>')
    if len(rows)>1:
        for i in range(5):
            parts.append(f'<text x="{52+858*i/4}" y="220" text-anchor="middle">{duration(round(span*i/4))}</text>')
    last=None
    for r in rows:
        if age(r) is None:
            last=None
            continue
        px,py=x(r),y(age(r))
        color={'healthy':'#83e4bb','stale':'#f6bf69','outage':'#ff967f'}.get(r['status'],'#d8bcff')
        if last and 'long_gap' not in r['clock']:
            parts.append(f'<path d="M{last[0]:.1f} {last[1]:.1f} L{px:.1f} {py:.1f}" stroke="{color}" stroke-width="2.5"/>')
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{4 if len(rows)<100 else 1.5}" fill="{color}">'
                     f'<title>+{duration(r["scrape_s"]-first)} · {r["status"]} · {age(r)}s old</title></circle>')
        last=px,py
    return ''.join(parts)+'</svg>'


STYLE="""
*{box-sizing:border-box}body{margin:0;background:#101a1a;color:#edf4ee;font:16px/1.5 system-ui,sans-serif}
main{max-width:1100px;margin:auto;padding:32px 5vw 48px}header,.row,li,.stats{display:flex;justify-content:space-between;gap:14px;align-items:center}
header{padding-bottom:20px;border-bottom:1px solid #354644}header strong{letter-spacing:.13em}
small,.tag,dt,th,svg text{font:600 12px/1.5 Consolas,monospace;letter-spacing:.045em;text-transform:uppercase;color:#a9c2b9;fill:#b5c7c1}
.tag{color:#8fe5be}.warn{color:#ffca7b}.ok{color:#8fe5be}h1{font-size:clamp(30px,5vw,55px);line-height:1.14;letter-spacing:-.045em;margin:28px 0 8px}
h2{font-size:18px;margin:0 0 8px}p{color:#b3c8bf;margin:6px 0 12px}.stats{margin:24px 0;align-items:stretch;display:grid;grid-template-columns:repeat(4,1fr)}
.stats div,section,details{background:#182725;border:1px solid #344944;border-radius:14px;padding:18px}
dd{margin:6px 0 0;font-weight:550;font-size:clamp(18px,2.2vw,25px);font-variant-numeric:tabular-nums}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:16px 0}
ul{list-style:none;margin:0;padding:0}li{border-top:1px solid #344944;padding:10px 0;font-size:14px}
svg{width:100%;display:block}footer{font-size:13px;margin-top:20px}summary{cursor:pointer;font-weight:600}
.scroll{overflow:auto;max-height:480px}table{width:100%;border-collapse:collapse;text-align:left;font-size:14px;font-variant-numeric:tabular-nums}
td,th{padding:9px;white-space:nowrap;border-bottom:1px solid #344944}th{position:sticky;top:0;background:#182725}
@media(max-width:720px){.pair{grid-template-columns:1fr}.stats{grid-template-columns:1fr 1fr}header,.row{flex-wrap:wrap}.plot{overflow:auto}.plot svg{min-width:600px}main{padding:22px 14px}section{padding:14px}}
@media print{body{background:white;color:#112322}section,.stats div,details{background:white}p,small,.tag,dt,.warn,.ok{color:#294641}svg text{fill:#334}main{padding:0}section{break-inside:avoid}}
"""


def render(report):
    a=report['assessment']
    rows=report['rows']
    first=rows[0]['scrape_s']
    def stamp(s):
        return '+'+duration(s-first)
    def number(v):
        return '—' if v is None else f'{v:.1f}'
    def flag(v):
        return {True:'Up',False:'Down',None:'Unknown'}[v]
    def pill(yes):
        return '<b class="ok">Observed</b>' if yes else '<b class="warn">Missing</b>'
    checks=dict(a['checks'])
    checks['Reading older than 120s during loss']=a['stale_during_loss']
    normal=report.get('baseline_mode',False)
    title='Reconnect checks'
    note=f"First observed USB interruption · {a['observed_loss_s']}s between first and last down polls"
    if normal:
        checks=report['baseline']['checks']
        title='Baseline checks'
        note=f"{report['baseline']['distinct']} distinct measurement timestamps"
    items=''.join(f'<li>{escape(k)} {pill(v)}</li>' for k,v in checks.items())
    problems=''.join(f'<p class="warn">{escape(k)}</p>' for k in a['problems'])
    def event_line(e):
        labels={'alert':'Alert','escalation':'New threshold crossed','recovery':'Recovery'}
        reason=', '.join(k.replace('_',' ') for k in e['reasons'])
        return (f'<li><span><b>{labels[e["kind"]]} · #{e["episode"]}</b><br>{escape(reason)}</span>'
                f'<small>{stamp(e["at_s"])}</small></li>')
    events=''.join(event_line(e) for e in report['events'][:12]) or '<li>No alerts during this recording.</li>'
    if len(report['events'])>12:
        events+=f'<li>{len(report["events"])-12} more in the local JSON report.</li>'
    lines=[]
    for r in rows:
        values=[stamp(r['scrape_s']),flag(r['collector']),flag(r['usb']),
                '—' if age(r) is None else f'{age(r)}s',number(r['temperature_f']),number(r['humidity_pct']),
                r['status'].title(),'Open' if r['open'] else 'Quiet',', '.join(r['clock']) or '—']
        lines.append('<tr>'+''.join('<td>'+escape(s)+'</td>' for s in values)+'</tr>')
    result=a['result']
    lead={'Complete replay':'The old reading stayed on hold. Two new readings closed the same alert.',
          'Short interruption':'The sequence was recorded, but the reading did not pass the stale threshold during USB loss.',
          'Incomplete replay':'This recording does not establish the full disconnect and recovery sequence.'}[result]
    if normal:
        passed=report['baseline']['passed']
        result='Baseline recorded' if passed else 'Baseline incomplete'
        lead=('Both channels stayed connected and the source timestamp advanced.' if passed else
              'Check the missing evidence below before testing an interruption.')
    def visible(status,opened):
        return 'Recovery pending' if status=='healthy' and opened else status.title()
    metrics=[('Polls',len(rows)),('Span · min/sec',duration(rows[-1]['scrape_s']-first)),
             ('At last poll',visible(rows[-1]['status'],rows[-1]['open'])),
             ('At review',visible(report['at_review']['status'],report['review_open']))]
    stats=''.join(f'<div><dt>{k}</dt><dd>{v}</dd></div>' for k,v in metrics)
    limits=report['limits']
    notes=' · '.join(f'{key.replace("_"," ")} {v[0]} to {v[1]}' for key,v in limits.items())
    if not notes:
        notes='No environmental limits selected. Healthy describes the data connection and completeness only.'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Sentinel 01 · {escape(report['source'])}</title><style>{STYLE}</style>
<main><header><strong>SENTINEL / 01</strong><span class="tag">{escape(report['source'])} · Offline report</span></header>
<h1>{result}</h1><p>{lead}</p><small>Start · {utc(first)}</small>
<dl class="stats">{stats}</dl>
<section><div class="row"><h2>Age of the last reading</h2><small>Elapsed time · min/sec</small></div>
<div class="plot">{chart(rows)}</div><p><span class="ok">● Healthy</span> &nbsp; <span style="color:#ff967f">● Outage</span>
 &nbsp; <span class="warn">● Stale</span> &nbsp; <span style="color:#d8bcff">● Other</span></p>
<p>A rising line means the reading is getting older. The dashed gold line marks 120 seconds. Missing readings leave gaps.</p></section>
<div class="pair"><section><h2>{title}</h2>
<p>{note}</p>
<ul>{items}</ul>{problems}</section>
<section><h2>Phone preview</h2><p>During the recording · 0 messages sent</p><ul>{events}</ul>
<p>{'An alert remained open.' if report['preview']['open'] else 'No alert remained open.'}</p></section></div>
<details><summary>Inspect all {len(rows)} polls</summary><div class="scroll"><table><thead>
<tr><th>Elapsed</th><th>Collector</th><th>USB</th><th>Age</th><th>°F</th><th>RH %</th><th>State</th><th>Alert</th><th>Clock</th></tr>
</thead><tbody>{''.join(lines)}</tbody></table></div></details>
<footer><p>{escape(notes)}</p><p>Reviewed at {utc(report['review_s'])}. Playback uses the recorded timestamps.
This file cannot prove a physical disconnect, sensor identity or delivery to a phone.</p></footer></main></html>"""
