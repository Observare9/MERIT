"""Read two explicit desktop puzzle rooms without contacting either model.

Run python -I -B experiments/calendar_replay.py DB FIRST_ROOM SECOND_ROOM.
Use the Tuesday-blocked room first, then the Wednesday-blocked room. This
checks local consistency, not provider identity, subjective meaning or OS isolation.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import council
import dispatch_recovery
from live_dialogue import Dialogue

GOAL = 'Choose one meeting day from Monday, Tuesday and Wednesday. Use both calendars. End with the day alone.'
FIRST = ('Monday is unavailable. Ask your partner which day they cannot meet. '
         'Combine both restrictions before giving your final answer.')
SECOND = ' is unavailable. Answer your partner with that restriction.'


def require(ok):
    if not ok:
        raise ValueError('Expected two complete calendar exercises')


def replay(db, room, blocked, expected):
    rows = db.execute("""
        SELECT s.request_id,s.provider,s.seq,s.digest,d.recipient,m.effort,m.actual
        FROM sends s LEFT JOIN desktop_dispatch d USING(run,request_id)
        LEFT JOIN model_receipts m ON m.seq=s.seq WHERE s.run=? ORDER BY s.seq LIMIT 4
        """, (room,)).fetchall()
    require(len(rows) == 3)
    dialogue = Dialogue(GOAL, FIRST, blocked + SECOND, 5)
    seats = {}
    for row, actor, kind in zip(rows, 'ABA', ('ASK', 'ANSWER', 'FINAL'), strict=True):
        key, provider, seq, digest, recipient, effort, actual = row
        require(key.startswith('dlg-') and seq and recipient and actual and effort == 'default')
        identity = (provider, recipient, actual)
        require(seats.setdefault(actor, identity) == identity)
        turn = dialogue.reserve()
        require(turn.speaker == actor and digest == council.digest(recipient, effort, turn.prompt, False))
        raw = dispatch_recovery.read(db, room, key, provider, seq, True)
        message = dialogue.deliver(turn, raw)
        require(message.kind == kind)
        if kind == 'ANSWER':
            require(message.parent == 1 and re.search(r'\b' + blocked + r'\b', message.text, re.I))
        if kind == 'FINAL':
            require(message.text.casefold() == expected.casefold())
    require(dialogue.state == 'candidate' and not dialogue.waiting())
    require(all(a != b for a, b in zip(seats['A'], seats['B'])))
    return seats


def check(path, first, second):
    require(first != second and all(re.fullmatch('[0-9a-f]{32}', name) for name in (first, second)))
    require(not path.as_posix().startswith('//') and path.is_file())
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        a = replay(db, first, 'Tuesday', 'Wednesday')
        b = replay(db, second, 'Wednesday', 'Tuesday')
        require(a == b)
    return dict(rooms=2, prompt_digests=6, reply_checksums=6, pending=0,
                final_days=['Wednesday','Tuesday'], scope='local_calendar_replay')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('database', type=Path)
    p.add_argument('first')
    p.add_argument('second')
    args = p.parse_args()
    try:
        print(json.dumps(check(args.database, args.first, args.second)))
    except (ValueError, OSError, TypeError, sqlite3.Error):
        raise SystemExit('Calendar evidence incomplete. No provider called.')
