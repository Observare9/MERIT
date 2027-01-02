"""Local-only observations and non-destructive SQLite recovery drills."""
from collections import Counter, deque
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import math
import os
import sqlite3
import tempfile
import threading
import time

import merit


class Metrics:
    """Completed requests, not billing records. No arbitrary labels or identifiers."""
    outcomes = ("saved", "replayed", "uncertain", "limited", "rejected", "failed")

    def __init__(self):
        self.lock = threading.Lock()
        self.rows = deque(maxlen=500)
        self.start = time.monotonic()

    def record(self, outcome, queued, dispatch, tokens):
        if outcome not in self.outcomes:
            return
        def duration(x):
            return round(1000*x, 2) if type(x) in (int,float) and 0 <= x <= 86400 else None
        measured = tokens if type(tokens) is int and 0 <= tokens < 10**10 else None
        with self.lock:
            self.rows.append((outcome, duration(queued), duration(dispatch), measured))

    def report(self):
        with self.lock:
            rows = list(self.rows)
        def timing(i):
            values = sorted(r[i] for r in rows if r[i] is not None)
            n = len(values)
            return {"count":n, "p50":values[(n-1)//2] if n else None,
                    "p95":values[math.ceil(n*.95)-1] if n else None}
        counts = Counter(r[0] for r in rows)
        return {"seconds":int(time.monotonic()-self.start), "window":self.rows.maxlen,
                "counts":{k:counts[k] for k in self.outcomes}, "requests":len(rows),
                "queue":timing(1), "dispatch":timing(2),
                "tokens":sum(r[3] or 0 for r in rows),
                "reported":sum(r[3] is not None for r in rows)}


def check_copy(path):
    """Only inspect the copy. Do not upgrade a legacy schema or run providers."""
    with closing(merit.connect(path)) as db:
        if db.execute("PRAGMA integrity_check").fetchall()[0][0] != "ok":
            raise ValueError("SQLite integrity check failed.")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("A database reference is incomplete.")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"project","events","runs"} <= tables:
            raise ValueError("Not a MERIT journal.")
        result = dict(events=db.execute("SELECT count(*) FROM events").fetchone()[0],
                      linked=0, pending=0, legacy=0)
        if "councils" in tables:
            check_reviews(db,tables)
        if not {"sends","event_scope","model_receipts","room_turns","room_parts"} <= tables:
            return dict(result, legacy=None)
        result["pending"] = db.execute("SELECT count(*) FROM sends WHERE state!='saved'").fetchone()[0]
        # Older journals can have exact room membership and chunk links even
        # before call_links existed. Never infer a pair from adjacent messages.
        links=("SELECT first_seq,run,request_id FROM call_links" if "call_links" in tables
               else "SELECT NULL AS first_seq,NULL AS run,NULL AS request_id WHERE 0")
        for linked, count, invalid in db.execute("WITH links AS ("+links+") "+"""
            SELECT (l.first_seq IS NOT NULL OR t.last_seq IS NOT NULL), count(*),
                   sum(CASE WHEN m.seq IS NULL OR t.last_seq IS NULL OR b.seq IS NULL
                           OR (l.first_seq IS NOT NULL AND l.first_seq IS NOT t.first_seq)
                           OR pa.seq IS NULL OR ra.seq IS NULL
                           OR a.reply_to IS NOT s.seq OR a.provider IS NOT m.provider
                           OR q.provider IS NOT m.provider OR q.reply_to IS NOT NULL
                           OR EXISTS (
                            SELECT 1 FROM room_parts p JOIN events e ON e.seq=p.seq
                            LEFT JOIN event_scope z ON z.seq=e.seq
                            WHERE p.turn=s.seq AND (e.run IS NOT s.run
                              OR e.seq<t.first_seq OR e.seq>t.last_seq
                              OR (p.side='prompt' AND e.client!='Brief')
                              OR (p.side='reply' AND (z.reply_to IS NOT s.seq OR z.provider IS NOT m.provider))))
                           THEN 1 ELSE 0 END)
            FROM sends s
            LEFT JOIN links l ON l.run=s.run AND l.request_id=s.request_id
            LEFT JOIN room_turns t ON t.last_seq=s.seq AND t.run=s.run
            LEFT JOIN events b ON b.seq=t.first_seq AND b.run=s.run AND b.client='Brief'
            LEFT JOIN room_parts pa ON pa.seq=b.seq AND pa.turn=s.seq AND pa.side='prompt'
            LEFT JOIN room_parts ra ON ra.seq=s.seq AND ra.turn=s.seq AND ra.side='reply'
            LEFT JOIN event_scope q ON q.seq=b.seq
            LEFT JOIN model_receipts m ON m.seq=s.seq
            LEFT JOIN event_scope a ON a.seq=s.seq
            WHERE s.state='saved' GROUP BY 1"""):
            if linked and invalid:
                raise ValueError("Saved reply or receipt missing.")
            result["linked" if linked else "legacy"] = count
        return result


def check_reviews(db,tables):
    """Reconstruct the exact packets on the read-only copy, with no connected models."""
    import council
    if not {"sends","council_seals","council_reservations","room_turns","room_parts",
            "model_receipts","event_scope"} <= tables:
        raise ValueError("Incomplete review schema.")
    seen=saved=0
    for (run,) in db.execute("SELECT run FROM councils"):
        board=council.view(db,run,{},"restore")
        for stage in board["stages"]:
            for slot in stage["slots"]:
                if slot["state"]=="unverified":
                    raise ValueError("Review evidence does not match the saved packet.")
                seen += slot["state"]!="unsent"
                saved += "seq" in slot
    counts=db.execute("""SELECT count(*),count(CASE WHEN state='saved' THEN 1 END)
                         FROM sends WHERE request_id GLOB 'council-*'""").fetchone()
    reservations=db.execute("SELECT count(*) FROM council_reservations").fetchone()[0]
    seals=db.execute("SELECT count(*) FROM council_seals").fetchone()[0]
    if tuple(counts)!=(seen,saved) or reservations!=seen or seals!=saved:
        raise ValueError("Review history is incomplete.")


def copy_db(source, dest):
    until = time.monotonic()+90
    def deadline(*_):
        if time.monotonic() > until:
            raise TimeoutError("Backup timed out.")
    with closing(merit.connect(source)) as db, closing(sqlite3.connect(dest)) as target:
        db.backup(target, pages=256, progress=deadline, sleep=.05)


def drill(source):
    """Recover into an isolated temporary directory, never over the active file."""
    with tempfile.TemporaryDirectory(prefix=".drill-",dir=source.parent) as td:
        restored = Path(td)/"restore.db"
        copy_db(source,restored)
        return check_copy(restored)


def folder(path):
    root = path.parent/"backups"
    if root.resolve() != path.parent.resolve()/"backups":
        raise ValueError("Use a local backup directory.")
    return root


def publish(staged,target):
    if os.name=="nt":
        os.rename(staged,target)  # Windows refuses a pre-existing target.
    else:
        os.link(staged,target)


BACKUP_NAME = "merit-%Y%m%dT%H%M%S%fZ.db"


def backup_stamp(path):
    return datetime.strptime(path.name, BACKUP_NAME).replace(tzinfo=timezone.utc)


def snapshot(path):
    root = folder(path)
    root.mkdir(mode=0o700,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".stage-",dir=root) as td:
        staged = Path(td)/"copy.db"
        copy_db(path,staged)
        result = check_copy(staged)
        if drill(staged) != result:
            raise ValueError("Restore did not match the staged copy.")
        target = root / datetime.now(timezone.utc).strftime(BACKUP_NAME)
        # Publish without overwriting any existing file or exposing a partial copy.
        publish(staged,target)
        return target,result


class Recovery:
    """At most one local job per server. No provider access or scheduled OS task."""
    def __init__(self,path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.status = {"job":"idle"}
        self.next_check = 0

    def files(self):
        copies = []
        for path in folder(self.path).glob("merit-????????T????????????Z.db"):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                backup_stamp(path)
            except ValueError:
                continue
            copies.append(path)
        return sorted(copies)

    def report(self):
        with self.lock:
            status = dict(self.status)
        files = self.files()
        daily=(folder(self.path)/"daily.enabled").is_file()
        age=None
        if files:
            try:
                stamp = backup_stamp(files[-1])
                age=math.floor(time.time()-stamp.timestamp())
            except (ValueError,OverflowError,OSError):
                pass
        return dict(status,copies=len(files),latest=files[-1].name if files else None,
                    daily=daily,age_seconds=age,paused=daily and len(files)>=7)

    def schedule(self, enabled):
        root = folder(self.path)
        root.mkdir(mode=0o700,exist_ok=True)
        flag = root/"daily.enabled"
        if enabled:
            if not flag.exists():
                with flag.open("x",encoding="ascii") as out:
                    out.write("Daily while MERIT desktop is running.\n")
            self.next_check = 0
        else:
            flag.unlink(missing_ok=True)

    def tick(self):
        if time.monotonic()<self.next_check:
            return
        self.next_check = time.monotonic()+300
        try:
            if not (folder(self.path)/"daily.enabled").is_file():
                return
            report=self.report()
            if report["paused"]:
                return
            if report["age_seconds"] is None or report["age_seconds"]>=86400:
                self.start("backup")
        except (OSError, ValueError, RuntimeError):
            with self.lock:
                if self.status["job"]!="running":
                    self.status={"job":"failed"}

    def start(self, operation):
        if operation not in ("backup","drill"):
            raise ValueError("Unknown recovery operation.")
        with self.lock:
            if self.status["job"]=="running":
                raise ValueError("A recovery check is already running.")
            self.status={"job":"running","operation":operation}
        try:
            threading.Thread(target=self._work,args=(operation,),daemon=False,
                             name="MERIT recovery").start()
        except RuntimeError:
            with self.lock:
                self.status={"job":"failed"}
            raise ValueError("Could not start recovery check.") from None

    def _work(self, operation):
        status={"job":"failed","operation":operation}
        try:
            if operation=="backup":
                target, result = snapshot(self.path)
            else:
                target = self.files()[-1]
                result = drill(target)
            status=dict(job="verified" if result["legacy"]==0 else "legacy",
                        operation=operation, checked=target.name, **result)
        except (OSError,ValueError,sqlite3.Error,IndexError,RuntimeError):
            pass
        finally:
            with self.lock:
                self.status=status
