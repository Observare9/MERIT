"""Interactive conflict review on an existing local sensor receiver only."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import time

from sentinel import receiver


def report(db):
    skipped=db.execute("SELECT skipped FROM conflict_overflow WHERE id=1").fetchone()[0]
    total,open_count=db.execute("SELECT count(*),count(*)-count(decided) FROM conflicts").fetchone()
    warning=(f'<p role="alert">{skipped} skipped deliveries. Any reading may have missing variants. '
             'Repeated rejects count again.</p>' if skipped else "")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>MERIT | Receiver review</title>
<style>body{{background:#10152a;color:white;max-width:38rem;margin:6vh auto;padding:1rem;font:1rem/1.6 system-ui}}
[role=alert]{{padding:1rem;border-left:4px solid #ffcd76;color:#ffe0ac}}strong{{font-size:2rem}}</style>
<main><h1>Receiver review</h1>{warning}<strong>{open_count} of {total}</strong> retained variants await review.
<p>Offline snapshot. Held readings may be stale. A decision keeps the original and never acknowledges an alternate.</p></main></html>"""


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receiver",type=Path)
    parser.add_argument("--report",type=Path,help="Write a new aggregate-only HTML snapshot and exit")
    args=parser.parse_args()
    uri=args.receiver.resolve(strict=True).as_uri()+("?mode=ro" if args.report else "?mode=rw")
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN")
        if args.report:
            body=report(db)
            with args.report.open("x",encoding="utf-8") as stream:
                stream.write(body)
            return
        overflow=db.execute("SELECT skipped FROM conflict_overflow WHERE id=1").fetchone()[0]
        if overflow:
            print(f"WARNING | {overflow} skipped deliveries. Any reading may have missing variants. Repeated rejects count again.")
        rows=db.execute("""SELECT DISTINCT sensor,boot,sequence FROM conflicts
                           WHERE decided IS NULL ORDER BY sensor,boot,sequence""").fetchall()
        if not rows:
            print("No recorded variants await a decision.")
            return
        for i,k in enumerate(rows,1):
            print(i,"HELD",ascii(k))
        choice=input("Reading number, or Enter to leave unchanged > ")
        if not choice.isdecimal() or not 1<=int(choice)<=len(rows):
            return
        snapshot=receiver.inspect(db,rows[int(choice)-1])
        db.rollback()
        print("Stored UTC and value in hundredths",snapshot["original"])
        for i,(utc,value,first,repeats,decision) in enumerate(snapshot["variants"],1):
            if decision is None:
                print(i,"alternate",utc,value,"age in seconds",max(0,int(time.time())-first),"repeats",repeats)
        decision=input("Type KEEP and one variant number (for example KEEP 2), or Enter to cancel > ")
        for i,v in enumerate(snapshot["variants"],1):
            if decision==f"KEEP {i}" and v[-1] is None:
                receiver.keep_original(db,snapshot,i-1)
                print("Original retained. Conflicting deliveries will still be rejected.")
                return
        print("No change.")


if __name__=="__main__":
    main()
