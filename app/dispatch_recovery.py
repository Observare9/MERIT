"""Local desktop send ownership and receipts. No provider calls during recovery."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets

import merit


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS desktop_dispatch(
          run TEXT NOT NULL, request_id TEXT NOT NULL, slot INTEGER NOT NULL,
          owner TEXT NOT NULL, recipient TEXT NOT NULL, checksum TEXT,
          PRIMARY KEY(run,request_id),
          FOREIGN KEY(run,request_id) REFERENCES sends(run,request_id));
        CREATE INDEX IF NOT EXISTS pending_dispatch ON desktop_dispatch(slot)
          WHERE checksum IS NULL;
        CREATE TRIGGER IF NOT EXISTS dispatch_keep BEFORE DELETE ON desktop_dispatch
          BEGIN SELECT RAISE(ABORT,'Cannot remove desktop receipt.'); END;
        CREATE TRIGGER IF NOT EXISTS dispatch_once BEFORE UPDATE ON desktop_dispatch
          WHEN OLD.checksum IS NOT NULL OR NEW.checksum IS NULL
            OR (OLD.run,OLD.request_id,OLD.slot,OLD.owner,OLD.recipient)
            IS NOT (NEW.run,NEW.request_id,NEW.slot,NEW.owner,NEW.recipient)
          BEGIN SELECT RAISE(ABORT,'Invalid receipt update.'); END;
        CREATE TABLE IF NOT EXISTS desktop_stops(
          run TEXT NOT NULL REFERENCES runs(id), request_id TEXT NOT NULL,
          PRIMARY KEY(run,request_id));
    """)


def durable(db):
    db.execute("PRAGMA synchronous=FULL")
    if (db.execute("PRAGMA synchronous").fetchone()[0] != 2 or
            db.execute("PRAGMA journal_mode").fetchone()[0] in ("off", "memory")):
        raise ValueError("Could not confirm durable storage.")


def _claim(path, slot):
    # Reuse one empty file per simultaneous desktop. Never unlink a lock file,
    # even on shutdown. Closing the handle (including process exit) releases it.
    handle = path.with_name(path.name + ".desktop-" + str(slot) + ".lock").open("a+b")
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (PermissionError, BlockingIOError):
        handle.close()
        return None
    except BaseException:
        handle.close()
        raise
    return handle


@contextmanager
def instance(path):
    path = Path(path).resolve()
    slot = 0
    while (handle := _claim(path, slot)) is None:
        slot += 1
    with handle:
        owner = (slot, secrets.token_hex(16))
        with closing(merit.connect(path, True)) as db:
            durable(db)
            with db:
                db.execute("BEGIN IMMEDIATE")
                rows = db.execute("""SELECT d.slot,d.run,d.request_id,e.thread
                    FROM desktop_dispatch d JOIN sends s USING(run,request_id)
                    JOIN call_links l USING(run,request_id) JOIN events e ON e.seq=l.first_seq
                    WHERE d.checksum IS NULL AND s.state='started' AND s.seq IS NULL""").fetchall()
                # No new reservation can commit while this write transaction runs.
                abandoned = {slot}
                for prior in {r[0] for r in rows} - {slot}:
                    probe = _claim(path, prior)
                    if probe is not None:
                        probe.close()
                        abandoned.add(prior)
                for prior, run, key, thread in rows:
                    if prior in abandoned:
                        interrupt(db, run, key, thread,
                                  "MERIT closed before confirming this reply. Nothing was resent. "
                                  "Check the provider before trying again.")
        yield owner


def interrupt(db, run, key, thread, message):
    changed = db.execute("""UPDATE sends SET state='uncertain'
        WHERE run=? AND request_id=? AND state='started' AND seq IS NULL""", (run, key))
    if changed.rowcount == 1:
        merit.record(db, run, "Receipt", thread+"-interrupted", message, thread, atomic=True)


def stop(db, run, key):
    merit.require_run(db, run)
    merit.clean(key, identifier=True)
    durable(db)
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT s.state,d.owner,e.thread FROM sends s
            LEFT JOIN desktop_dispatch d USING(run,request_id)
            LEFT JOIN call_links l USING(run,request_id) LEFT JOIN events e ON e.seq=l.first_seq
            WHERE s.run=? AND s.request_id=?""", (run, key)).fetchone()
        if row and row[0] != "started":
            return {"state": row[0]}
        if row and not (row[1] and row[2]):
            raise ValueError("This send is not controlled by desktop recovery.")
        # Stop may win the race with admission. Never reuse a stopped request ID.
        db.execute("INSERT OR IGNORE INTO desktop_stops VALUES(?,?)", (run, key))
        if row:
            interrupt(db, run, key, row[2], "Stopped. Any late reply will be discarded. "
                      "The provider may still finish and charge for this request.")
        return {"state": "stopped"}


def check_stop(db, run, key):
    if db.execute("SELECT 1 FROM desktop_stops WHERE run=? AND request_id=?", (run, key)).fetchone():
        raise ValueError("Stopped request. This request ID cannot be reused.")


def checksum(run, key, provider, digest, recipient, seq, answer):
    # Local consistency check only. A database writer is not an independent witness.
    encoded = json.dumps([run, key, provider, digest, recipient, seq, answer],
                         separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf8")).hexdigest()


def complete(db, owner, run, key, provider, digest, recipient, seq, answer):
    check_stop(db, run, key)
    value = checksum(run, key, provider, digest, recipient, seq, answer)
    changed = db.execute("""UPDATE desktop_dispatch SET checksum=?
        WHERE run=? AND request_id=? AND slot=? AND owner=? AND recipient=? AND checksum IS NULL""",
        (value, run, key, *owner, recipient))
    if changed.rowcount != 1:
        raise ValueError("Desktop request ownership changed.")


def read(db, run, key, provider, seq, include):
    row = db.execute("""SELECT d.recipient,d.checksum,s.digest,s.provider,s.seq,s.state,m.provider
        FROM desktop_dispatch d JOIN sends s USING(run,request_id)
        LEFT JOIN model_receipts m ON m.seq=s.seq WHERE d.run=? AND d.request_id=?""",
        (run, key)).fetchone()
    if not row and not include:
        return None
    parts = db.execute("""SELECT e.body,s.provider FROM events e JOIN event_scope s ON s.seq=e.seq
        WHERE e.run=? AND s.reply_to=? ORDER BY e.seq""", (run, seq)).fetchall()
    answer = "".join(part[0] for part in parts)
    if row:
        tag, value, digest, saved_provider, saved_seq, state, actual_tag = row
        if (state != "saved" or seq != saved_seq or provider != saved_provider or tag != actual_tag
                or not parts or any(part[1] != tag for part in parts)
                or value != checksum(run, key, provider, digest, tag, seq, answer)):
            raise ValueError("Could not verify the saved reply. Check history before retrying.")
    return answer
