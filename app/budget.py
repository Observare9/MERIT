"""Desktop dispatch limits and direct metered API reservations."""
import os
import re
import secrets
import time


class Limit(ValueError):
    pass


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS dispatch_window(room TEXT NOT NULL, stamp INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS dispatch_stamp ON dispatch_window(stamp);
        CREATE TABLE IF NOT EXISTS api_budget(
            id INTEGER PRIMARY KEY CHECK(id=1), ceiling INTEGER NOT NULL,
            per_call INTEGER NOT NULL, revision TEXT NOT NULL, session TEXT);
        CREATE TABLE IF NOT EXISTS api_reservations(
            run TEXT NOT NULL, request_id TEXT NOT NULL, cents INTEGER NOT NULL CHECK(cents>0),
            created INTEGER NOT NULL, PRIMARY KEY(run,request_id),
            FOREIGN KEY(run,request_id) REFERENCES sends(run,request_id));
        CREATE INDEX IF NOT EXISTS reservations_time ON api_reservations(created);
    """)


def _cap(name, default):
    raw = os.environ.get(name, str(default))
    if not re.fullmatch(r"[0-9]{1,7}", raw):
        raise Limit("Invalid " + name + " setting. Use a whole number from 0 to 9999999.")
    return int(raw)


def admit(db, room, *, now_ms=None):
    """Reserve one attempt with the send. Replays return before this point."""
    if not db.in_transaction:
        raise RuntimeError("Dispatch requires a write transaction.")
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    db.execute("DELETE FROM dispatch_window WHERE stamp<=?", (now - 86_400_000,))
    # Count future stamps too if the system clock moved backwards.
    minute, local = db.execute(
        "SELECT count(*), count(CASE WHEN room=? THEN 1 END) FROM dispatch_window WHERE stamp>?",
        (room, now - 60_000)).fetchone()
    day = db.execute("SELECT count(*) FROM dispatch_window").fetchone()[0]
    if local >= _cap("MERIT_ROOM_CALLS_PER_MINUTE", 30):
        raise Limit("This chat reached its one-minute call limit. Wait before sending again.")
    if minute >= _cap("MERIT_CALLS_PER_MINUTE", 60):
        raise Limit("MERIT reached its one-minute call limit. Wait before sending again.")
    if day >= _cap("MERIT_CALLS_PER_DAY", 1440):
        raise Limit("MERIT reached its rolling 24-hour call limit.")
    db.execute("INSERT INTO dispatch_window VALUES (?,?)", (room, now))


def cents(value):
    if type(value) is not str or not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", value):
        raise ValueError("Enter a positive USD amount with up to two decimal places.")
    dollars,_,fraction=value.partition(".")
    result=int(dollars)*100+int(fraction.ljust(2,"0"))
    if not result:
        raise ValueError("Use a positive amount or turn off direct API calls.")
    return result


def status(db, session):
    row=db.execute("SELECT ceiling,per_call,revision,session FROM api_budget WHERE id=1").fetchone()
    ceiling,per_call,revision,owner=row or (0,0,"",None)
    used=db.execute("""SELECT coalesce(sum(cents),0) FROM api_reservations
                       WHERE created>CAST(strftime('%s','now') AS INTEGER)-86400""").fetchone()[0]
    return dict(ceiling=ceiling,per_call=per_call,used=used,left=max(0,ceiling-used),
                revision=revision,enabled=bool(session and owner==session))


def configure(db, session, data):
    """A single active desktop service. Changing a policy never erases reservations."""
    if not session or type(data.get("enable")) is not bool:
        raise ValueError("Choose a budget setting on the desktop.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        old=status(db,session)
        if data.get("revision")!=old["revision"]:
            raise ValueError("Budget changed. Reopen settings and review it again.")
        if data["enable"]:
            ceiling,per_call=cents(data.get("ceiling")),cents(data.get("per_call"))
            if per_call>ceiling or data.get("acknowledge") is not True:
                raise ValueError("Confirm the estimated limits. The per-call amount must fit the budget.")
            owner=session
        else:
            ceiling,per_call,owner=old["ceiling"],old["per_call"],None
        db.execute("INSERT OR REPLACE INTO api_budget VALUES (1,?,?,?,?)",
                   (ceiling,per_call,secrets.token_hex(12),owner))
        return status(db,session)


def reserve(db, session, data):
    if not db.in_transaction:
        raise RuntimeError("Reservation must be part of a send.")
    policy=status(db,session)
    if not policy["enabled"]:
        raise Limit("Not sent. Enable a direct API budget in desktop Settings first.")
    if data.get("budget_revision")!=policy["revision"]:
        raise Limit("Not sent. Refresh and review the updated API budget.")
    amount=policy["per_call"]
    if amount<=0 or amount>policy["left"]:
        raise Limit("Not sent. The remaining 24-hour API budget cannot cover this reservation.")
    db.execute("INSERT INTO api_reservations VALUES(?,?,?,CAST(strftime('%s','now') AS INTEGER))",
               (data["run"],data["request_id"],amount))
