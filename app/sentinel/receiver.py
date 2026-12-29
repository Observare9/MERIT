"""Local receiver contract. A trusted adapter must authenticate both endpoints.
No broker, no network and no automatic access to the MERIT journal.
"""
import re
import sqlite3
import time
from contextlib import closing

PER_READING, PER_CHANNEL, MAX_VARIANTS = 4, 64, 1024


def connect(path):
    db=sqlite3.connect(path,timeout=3)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("""CREATE TABLE IF NOT EXISTS readings(
            sensor TEXT NOT NULL, boot INTEGER NOT NULL, sequence INTEGER NOT NULL,
            utc INTEGER NOT NULL, hundredths INTEGER NOT NULL,
            PRIMARY KEY(sensor,boot,sequence)) WITHOUT ROWID""")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS conflicts(
                sensor TEXT NOT NULL, boot INTEGER NOT NULL, sequence INTEGER NOT NULL,
                utc INTEGER NOT NULL, hundredths INTEGER NOT NULL,
                first_seen INTEGER NOT NULL, repeats INTEGER NOT NULL DEFAULT 0,
                decided INTEGER, PRIMARY KEY(sensor,boot,sequence,utc,hundredths)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS conflict_overflow(
                id INTEGER PRIMARY KEY CHECK(id=1), skipped INTEGER NOT NULL);
            INSERT OR IGNORE INTO conflict_overflow VALUES(1,0);
        """)
        db.commit()
        return db
    except Exception:
        db.close()
        raise


class Conflict(ValueError):
    """A previously accepted key identifies different content. Never ACK."""


class Overflow(Conflict):
    """Capacity reached. No existing record was evicted."""


def record_conflict(db,identity,alternate):
    key=identity+alternate
    hit=db.execute("""UPDATE conflicts SET repeats=min(repeats+1,9223372036854775807)
                      WHERE sensor=? AND boot=? AND sequence=? AND utc=? AND hundredths=?
                      RETURNING decided""",key).fetchone()
    if hit:
        return Conflict("Original retained." if hit[0] is not None else "Conflict under review.")
    for condition,params,cap in (("sensor=? AND boot=? AND sequence=?",identity,PER_READING),
                                  ("sensor=?",identity[:1],PER_CHANNEL),("1",(),MAX_VARIANTS)):
        if db.execute("SELECT count(*) FROM conflicts WHERE "+condition,params).fetchone()[0]>=cap:
            db.execute("UPDATE conflict_overflow SET skipped=min(skipped+1,9223372036854775807) WHERE id=1")
            return Overflow("Conflict storage limit reached. Review the offline receiver.")
    db.execute("INSERT INTO conflicts VALUES(?,?,?,?,?,?,0,NULL)",key+(int(time.time()),))
    return Conflict("Conflicting delivery, retain the original row.")


def inspect(db,identity):
    """Local operator snapshot only. No untrusted payload determines the channel."""
    original=db.execute("SELECT utc,hundredths FROM readings WHERE sensor=? AND boot=? AND sequence=?",identity).fetchone()
    if not original:
        raise ValueError("Unknown reading.")
    variants=db.execute("""SELECT utc,hundredths,first_seen,repeats,decided FROM conflicts
                           WHERE sensor=? AND boot=? AND sequence=? ORDER BY utc,hundredths""",identity).fetchall()
    return dict(identity=identity,original=original,variants=variants,
                held=any(v[-1] is None for v in variants),
                overflow=db.execute("SELECT skipped FROM conflict_overflow WHERE id=1").fetchone()[0])


def keep_original(db,reviewed,variant):
    if db.in_transaction or type(variant) is not int or not 0<=variant<len(reviewed["variants"]):
        raise ValueError("Review one variant.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        current=inspect(db,reviewed["identity"])
        if current!=reviewed or current["variants"][variant][-1] is not None:
            raise ValueError("Stale or completed review.")
        db.execute("""UPDATE conflicts SET decided=? WHERE sensor=? AND boot=? AND sequence=?
                      AND utc=? AND hundredths=? AND decided IS NULL""",
                   (int(time.time()),)+current["identity"]+current["variants"][variant][:2])


def receive(db, authenticated_sensor, delivery):
    # Canonical identity includes the authenticated device AND its allowed sensor channel.
    if type(authenticated_sensor) is not str or not re.fullmatch(r"[a-z0-9_-]{1,48}/[a-z0-9_-]{1,48}",authenticated_sensor):
        raise ValueError("Expected an authenticated device and sensor channel.")
    fields=("boot","sequence","utc","hundredths")
    if type(delivery) is not dict or set(delivery)!=set(fields):
        raise ValueError("Malformed reading.")
    boot,seq,utc,value=(delivery[k] for k in fields)
    if (not all(type(n) is int and 0<n<2**63 for n in (boot,seq,utc))
            or type(value) is not int or not -(2**31)<=value<2**31):
        raise ValueError("Invalid sensor value.")
    if db.in_transaction:
        raise ValueError("Receiver requires a dedicated connection.")
    identity=(authenticated_sensor,boot,seq)
    error=None
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""INSERT INTO readings VALUES(?,?,?,?,?)
            ON CONFLICT(sensor,boot,sequence) DO NOTHING""",identity+(utc,value))
        stored=db.execute("""SELECT utc,hundredths FROM readings
            WHERE sensor=? AND boot=? AND sequence=?""",identity).fetchone()
        if stored!=(utc,value):
            error=record_conflict(db,identity,(utc,value))
    if error:
        raise error
    return dict(sensor=authenticated_sensor,boot=boot,sequence=seq)


def replay(path, deliveries, sensor):
    with closing(connect(path)) as db:
        return [receive(db,sensor,item) for item in deliveries]
