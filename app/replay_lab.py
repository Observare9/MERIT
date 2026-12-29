"""Offline replay of versioned, content-free attempt records. No broker or provider."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

LIMIT = 50000
IDENT = re.compile("[A-Za-z0-9_-]{1,64}")
FIELDS = {"v","task","attempt","destination","seq","state"}
NEXT = {
    None: {"reserved"},
    "reserved": {"started","cancelled","refused"},
    "started": {"saved","uncertain","failed"},
    "uncertain": {"saved","failed"},
}
STATES = set().union(*NEXT.values())
ORDER = ("saved","refused","cancelled","failed","reserved","started","uncertain",
         "incomplete","invalid","quarantined")


@dataclass(frozen=True)
class Replay:
    attempts: dict
    gaps: int
    duplicates: int
    digest: str

    def summary(self):
        counts = Counter(self.attempts.values())
        return dict(total=len(self.attempts), eligible=counts["saved"],
                    counts={k:counts[k] for k in ORDER}, gaps=self.gaps,duplicates=self.duplicates)


def validate(r):
    if (type(r) is not dict or not FIELDS <= r.keys() <= FIELDS|{"receipt","evidence"}
            or type(r["v"]) is not int or r["v"]!=1 or type(r["seq"]) is not int
            or not 1<=r["seq"]<=128 or type(r["state"]) is not str or r["state"] not in STATES):
        raise ValueError("Bad replay schema")
    for k in ("task","attempt","destination","receipt","evidence"):
        if k in r and (type(r[k]) is not str or not IDENT.fullmatch(r[k])):
            raise ValueError("Invalid replay identifier")
    return r["task"],r["attempt"],r["destination"]


def replay(records):
    # First pass indexes every claimant, including malformed transitions and gaps.
    groups = defaultdict(dict)
    owners = defaultdict(set)
    invalid = set()
    unique = set()
    duplicates = 0
    for number,r in enumerate(records,1):
        if number>LIMIT:
            raise ValueError("Replay limit exceeded")
        key=validate(r)
        canonical=json.dumps(r,sort_keys=True,separators=(",",":"))
        if canonical in unique:
            duplicates+=1
            continue
        unique.add(canonical)
        if "receipt" in r:
            owners[r["receipt"]].add(key)
        if r["seq"] in groups[key]:
            invalid.add(key)
        groups[key][r["seq"]]=r
    quarantine={key for claimants in owners.values() if len(claimants)>1 for key in claimants}
    attempts={}
    gaps=0
    for key,rows in sorted(groups.items()):
        gap=len(rows)!=max(rows)
        gaps+=gap
        for i,item in rows.items():
            prev=rows[i-1]["state"] if i-1 in rows else None
            state=item["state"]
            if (("receipt" in item)!=(state=="saved")
                    or ("evidence" in item and state not in {"saved","failed"})
                    or (prev=="uncertain" and "evidence" not in item)
                    or ((prev or i==1) and state not in NEXT.get(prev,()))):
                invalid.add(key)
        attempts[key]=("quarantined" if key in quarantine else "invalid" if key in invalid
                       else "incomplete" if gap else rows[max(rows)]["state"])
    digest=sha256("\n".join(sorted(unique)).encode()).hexdigest()
    return Replay(attempts,gaps,duplicates,digest)


def unique_keys(pairs):
    obj=dict(pairs)
    if len(obj)!=len(pairs):
        raise ValueError("Repeated field")
    return obj


def read_records(stream):
    while line:=stream.readline(1025):
        if len(line)>1024:
            raise ValueError("Oversized replay row")
        try:
            yield json.loads(line.decode("utf-8"),object_pairs_hook=unique_keys)
        except (ValueError,RecursionError) as error:
            raise ValueError("Unreadable replay record") from error


def fixture():
    for name,states,receipt,proof in [
        ("A","reserved started saved","R1",None),
        ("B","reserved started uncertain",None,None),
        ("C","reserved started uncertain saved","R2","verified2"),
        ("D","reserved started uncertain saved","R3",None),
        ("E","reserved saved","R4",None),
        ("F","reserved started saved started","R5",None),
        ("G","reserved started saved","R6",None),
        ("H","reserved - saved","R6",None)]:
        for seq,state in enumerate(states.split(),1):
            if state=="-":
                continue
            r=dict(v=1,task=name,attempt="one",destination="fixture",seq=seq,state=state)
            if state=="saved":
                r["receipt"]=receipt
                if proof:
                    r["evidence"]=proof
            yield r


def summary_line(report):
    s=report.summary()
    return (f"MERIT offline replay | {s['eligible']}/{s['total']} eligible | "
            + " | ".join(f"{s['counts'][k]} {k}" for k in ORDER[1:])
            + f" | {s['gaps']} with gaps | {s['duplicates']} repeated records")


def dashboard(report,demo=False):
    s=report.summary()
    counts=s["counts"]
    issue=s["total"]==0 or s["total"]!=s["eligible"]
    notice=('<p role="alert">Review required. Excluded attempts affect coverage.</p>'
            if issue else '<p>All attempts have locally consistent records.</p>')
    rows="".join(f"<tr><th scope='row'>{k.title()}</th><td>{counts[k]}</td></tr>" for k in ORDER)
    label="Simulated • eight attempts" if demo else "Supplied records • offline"
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>MERIT | Replay report</title>
<style>
body{{margin:auto;max-width:38rem;padding:6vw 1rem;background:#10152a;color:#f3f5ff;font:1rem/1.5 system-ui}}
small{{color:#aebfff;letter-spacing:.08em}}h1{{line-height:1.1;margin:.6rem 0}}b{{font-size:2rem}}
[role=alert]{{border-left:4px solid #ffca84;padding:.7rem 1rem;background:#302839;color:#ffdfa9}}
table{{width:100%;border-collapse:collapse}}caption,th{{text-align:left}}caption{{color:#aebfff}}
td,th{{padding:.44rem 0;border-bottom:1px solid #343c58;font-weight:500}}td{{text-align:right;font-variant-numeric:tabular-nums}}
</style><main><small>MERIT / {label}</small><h1>Delivery evidence</h1>
<b>{s['eligible']} of {s['total']}</b> attempts eligible {notice}
<table><caption>One outcome per attempt</caption>{rows}</table>
<p>{s['gaps']} attempts with sequence gaps. {s['duplicates']} exact repeats ignored.</p>
<p>Replay checks consistency only. Source authenticity and real delivery remain unverified. No action was taken.</p></main></html>"""


def main():
    p=argparse.ArgumentParser(description=__doc__)
    source=p.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo",action="store_true")
    source.add_argument("--input",type=Path)
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    try:
        if args.demo:
            report=replay(fixture())
        else:
            with args.input.open("rb") as stream:
                report=replay(read_records(stream))
        if args.out:
            with args.out.open("x",encoding="utf-8") as stream:
                stream.write(dashboard(report,args.demo))
        print(summary_line(report))
    except (ValueError,OSError):
        p.exit(2,"Replay refused. Check the input format and choose a new output path.\n")


if __name__=="__main__":
    main()
