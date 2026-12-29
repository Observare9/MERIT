"""Local document search and a transport format for selected journal data.

Documents and imported observations are untrusted text. Even an imported
operator checkpoint is only evidence until reviewed by the local operator.
"""
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
import re

import merit


_IMPORTED = "Imported-checkpoint"
_VERSION = 1
_FORMAT = "merit-journal"
_EXTRA_SECRET = re.compile(
    r"(?:gh[ours]_|xox[baprs]-|AIza|AKIA)[\w-]{12,}|"
    r"://[^\s/:]+:[^\s/]+@|[?&](?:access_token|signature|sig|key)=[^\s&]+", re.I
)


@contextmanager
def _atomic(db, write=True):
    """Preserve the caller's transaction if the caller already has one."""
    nested = db.in_transaction
    db.execute("SAVEPOINT knowledge" if nested else ("BEGIN IMMEDIATE" if write else "BEGIN"))
    try:
        yield
        db.execute("RELEASE knowledge" if nested else "COMMIT")
    except BaseException:
        if db.in_transaction:
            if nested:
                db.execute("ROLLBACK TO knowledge")
                db.execute("RELEASE knowledge")
            else:
                db.rollback()
        raise


def setup(db):
    with _atomic(db):
        db.execute("""CREATE TABLE IF NOT EXISTS documents(
            id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
            created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')))""")
        db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS document_words
            USING fts5(title,body,content='documents',content_rowid='rowid')""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS index_document AFTER INSERT ON documents BEGIN
            INSERT INTO document_words(rowid,title,body) VALUES(new.rowid,new.title,new.body);
            END""")
        db.execute("""CREATE TABLE IF NOT EXISTS run_origins(
            run TEXT PRIMARY KEY REFERENCES runs(id), project TEXT NOT NULL)""")


def _text(value, bound, identifier=False):
    merit.clean(value, bound, identifier=identifier)
    if _EXTRA_SECRET.search(value):
        raise ValueError("Possible credential. Remove it before saving or transferring.")
    return value


def _doc_id(title, body):
    _text(title, 140)
    _text(body, 250_000)
    return sha256((title + "\0" + body).encode("utf-8")).hexdigest()


def _doc_meta(row):
    data = dict(row)
    data.update(kind="document", citation=f"Document {data['id'][:16]} · {data['title']}")
    return data


def _insert_doc(db, key, title, body, created=None):
    row = db.execute("SELECT title,body FROM documents WHERE id=?", (key,)).fetchone()
    if row:
        if tuple(row) != (title, body):
            raise ValueError("Document identifier conflict. No changes saved.")
        return False
    db.execute("""INSERT INTO documents(id,title,body,created)
        VALUES(?,?,?,coalesce(?,strftime('%Y-%m-%dT%H:%M:%fZ','now')))""",
        (key, title, body, created))
    return True


def add(db, title: str, body: str) -> dict:
    key = _doc_id(title, body)
    with _atomic(db):
        inserted = _insert_doc(db, key, title, body)
        data = read(db, key)
    data.pop("body")
    return dict(data, duplicate=not inserted)


def listing(db) -> list[dict]:
    return [_doc_meta(row) for row in db.execute(
        "SELECT id,title,created,length(body) chars FROM documents ORDER BY created DESC,rowid DESC")]


def read(db, doc_id: str) -> dict:
    if not isinstance(doc_id, str) or not re.fullmatch(r"[0-9a-f]{64}", doc_id):
        raise ValueError("Invalid document ID.")
    row = db.execute("SELECT id,title,body,created,length(body) chars FROM documents WHERE id=?",
                     (doc_id,)).fetchone()
    if row is None:
        raise ValueError("Document missing from this project.")
    return _doc_meta(row)


def search(db, terms: str) -> list[dict]:
    tokens = re.findall(r"[^\W_]+", _text(terms, 140))
    if not tokens:
        raise ValueError("Enter a search term.")
    expr = " AND ".join('"' + t + '"' for t in dict.fromkeys(tokens))
    # Separate FTS corpora have incomparable BM25 scores. Rank each independently.
    hits = []
    for row in db.execute("""SELECT e.run,e.seq,r.title,e.created,
            snippet(words,0,'[',']',' … ',32) excerpt FROM words
            JOIN events e ON e.seq=words.rowid JOIN runs r ON e.run=r.id
            WHERE words MATCH ? AND e.kind='checkpoint'
            ORDER BY rank,e.seq DESC LIMIT 10""", (expr,)):
        hit = dict(row)
        hit.update(kind="checkpoint", id=f"{row['run']}:{row['seq']}",
                   citation=f"Checkpoint #{row['seq']} · {row['title']}")
        hits.append(hit)
    for row in db.execute("""SELECT d.id,d.title,d.created,
            snippet(document_words,1,'[',']',' … ',32) excerpt
            FROM document_words JOIN documents d ON d.rowid=document_words.rowid
            WHERE document_words MATCH ?
            ORDER BY bm25(document_words,4.0,1.0),d.rowid DESC LIMIT 20""", (expr,)):
        hits.append(dict(_doc_meta(row), run=None, seq=None))
    for hit in hits:
        hit["excerpt"] = hit["excerpt"][:600]
    return hits


def _expect(condition):
    if not condition:
        raise ValueError("Invalid journal bundle. No changes saved.")


def _fields(row, fields):
    _expect(isinstance(row, dict) and set(row) == set(fields.split()))


def _stamp(value):
    _expect(isinstance(value, str) and
            re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", value, re.ASCII))
    datetime.fromisoformat(value)


def _validate(bundle):
    _fields(bundle, "format version project runs events documents")
    _expect(bundle["format"] == _FORMAT and type(bundle["version"]) is int
            and bundle["version"] == _VERSION)
    _text(bundle["project"], 100)
    for k in ("runs", "events", "documents"):
        _expect(isinstance(bundle[k], list))
    runs, docs, receipts = set(), set(), set()
    by_run = defaultdict(list)
    prior = {}
    for run in bundle["runs"]:
        _fields(run, "id title created origin")
        rid = _text(run["id"], 80, True)
        _expect(rid not in runs)
        runs.add(rid)
        _text(run["title"], 140)
        _text(run["origin"], 100)
        _stamp(run["created"])
    last = 0
    for e in bundle["events"]:
        _fields(e, "seq run client request_id kind body thread source created")
        seq, source = e["seq"], e["source"]
        _expect(type(seq) is int and last < seq < 2**63)
        last = seq
        _stamp(e["created"])
        rid = _text(e["run"], 80, True)
        _expect(rid in runs)
        actor = _text(e["client"], 80, True)
        key = _text(e["request_id"], 80, True)
        _text(e["body"], 4000)
        if e["thread"] != "":
            _text(e["thread"], 80, True)
        if e["kind"] == "checkpoint":
            _expect(actor == "operator" and source is not None)
            actor = _IMPORTED
        else:
            _expect(e["kind"] == "note" and actor != "operator")
        if source is not None:
            _expect(actor == _IMPORTED and type(source) is int and prior.get(source) == rid)
        _expect((rid, actor, key) not in receipts)
        receipts.add((rid, actor, key))
        if e["kind"] == "note":
            prior[seq] = rid
        by_run[rid].append(e)
    for doc in bundle["documents"]:
        _fields(doc, "id title body created")
        key = _doc_id(doc["title"], doc["body"])
        _expect(key == doc["id"] and key not in docs)
        docs.add(key)
        _stamp(doc["created"])
    return by_run


def export_bundle(db) -> dict:
    """A consistent, allowlisted JSON snapshot. No provider settings or send records."""
    with _atomic(db, write=False):
        project = db.execute("SELECT name FROM project WHERE id=1").fetchone()[0]
        bundle = {
            "format": _FORMAT, "version": _VERSION, "project": project,
            "runs": [dict(r) for r in db.execute("""SELECT r.id,r.title,r.created,
                coalesce(o.project,?) origin FROM runs r LEFT JOIN run_origins o ON o.run=r.id
                ORDER BY r.rowid""", (project,))],
            "events": [dict(r) for r in db.execute("""SELECT seq,run,client,request_id,kind,
                body,thread,source,created FROM events ORDER BY seq""")],
            "documents": [dict(r) for r in db.execute(
                "SELECT id,title,body,created FROM documents ORDER BY rowid")],
        }
    _validate(bundle)
    return bundle


def _signature(events):
    # Source sequence numbers are project-local. Compare by position in this run.
    pos = {e["seq"]: i for i, e in enumerate(events)}
    return [(e["client"] if e["kind"] == "note" else _IMPORTED, e["request_id"],
             e["body"], e["thread"], e["created"], pos.get(e["source"])) for e in events]


def import_bundle(db, bundle: dict) -> dict:
    """Merge new runs, leave local additions intact, and reject divergent histories."""
    by_run = _validate(bundle)
    result = dict(runs=0, events=0, documents=0, skipped=0, untrusted_checkpoints=0, run_ids=[])
    added = set()
    with _atomic(db):
        for run in bundle["runs"]:
            rid = run["id"]
            existing = db.execute("""SELECT r.title,r.created,coalesce(o.project,p.name)
                FROM runs r CROSS JOIN project p LEFT JOIN run_origins o ON r.id=o.run
                WHERE r.id=?""", (rid,)).fetchone()
            if existing:
                incoming = by_run[rid]
                local = db.execute("SELECT * FROM events WHERE run=? ORDER BY seq LIMIT ?",
                                   (rid, len(incoming))).fetchall()
                if (tuple(existing) != (run["title"], run["created"], run["origin"])
                        or _signature(local) != _signature(incoming)):
                    raise ValueError("Existing run differs from this bundle. No changes saved.")
                result["skipped"] += 1
                continue
            db.execute("INSERT INTO runs(id,title,created) VALUES(?,?,?)",
                       (rid, run["title"], run["created"]))
            db.execute("INSERT INTO run_origins(run,project) VALUES(?,?)", (rid, run["origin"]))
            result["run_ids"].append(rid)
            added.add(rid)
        result["runs"] = len(added)
        local_seq = {}
        for e in bundle["events"]:
            if e["run"] not in added:
                continue
            actor = e["client"]
            if e["kind"] == "checkpoint":
                actor = _IMPORTED
                result["untrusted_checkpoints"] += 1
            cur = db.execute("""INSERT INTO events(run,client,request_id,kind,body,thread,source,created)
                VALUES(?,?,?,'note',?,?,?,?)""",
                (e["run"], actor, e["request_id"], e["body"], e["thread"],
                 local_seq.get(e["source"]), e["created"]))
            local_seq[e["seq"]] = cur.lastrowid
            result["events"] += 1
        for d in bundle["documents"]:
            ok = _insert_doc(db, d["id"], d["title"], d["body"], d["created"])
            result["documents" if ok else "skipped"] += 1
    return result
