"""Private offline transcript archive. No model, attachment, network or journal access.

Records are plaintext, just like the rest of the local SQLite file. This module
indexes visible text only. Imported chat content is never treated as authority.
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
import hermes_link


MAX_BYTES = 64 * 1024 * 1024
_LABELS = {"chatgpt": "ChatGPT", "claude": "Claude", "gemini": "Gemini",
           "text": "Manual", "json": "JSON", "jsonl": "JSONL", "codex": "Codex",
           "claude-code": "Claude Code", "hermes": "Hermes", "hermes-memory": "Hermes memory"}
_ROLES = {"user": "user", "human": "user", "you": "user",
          "assistant": "assistant", "model": "assistant", "ai": "assistant",
          "chatgpt": "assistant", "claude": "assistant", "gemini": "assistant"}
_SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:github_pat_|gh[pousr]_|sk-|xox[baprs]-|AIza|AKIA)"
    r"[\w-]{16,}|Bearer\s+[\w.+/-]{24,}|S[UAO][A-Z2-7]{54,}", re.ASCII)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")
_CREDENTIAL = re.compile(
    r"""\b(?:api[_-]?key|api_server_key|merit_hermes_key|password|authorization|access_token|refresh_token)\b["']?\s*[:=]\s*["']?[^\s"']{6,}"""
    r"|\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{10,}", re.I)
_META = "t.id,t.source,t.title,t.created,t.count,t.chars"


@contextmanager
def _save(db):
    db.execute("SAVEPOINT archive_operation")
    try:
        yield
        db.execute("RELEASE archive_operation")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK TO archive_operation")
            db.execute("RELEASE archive_operation")
        raise


def setup(db):
    """Create a separate external-content index. No transcript enters journal FTS."""
    with _save(db):
        db.execute("""CREATE TABLE IF NOT EXISTS archive_threads(
            id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
            created TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            count INTEGER NOT NULL, chars INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS archive_lines(
            seq INTEGER PRIMARY KEY, thread TEXT NOT NULL REFERENCES archive_threads(id),
            pos INTEGER NOT NULL, role TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(thread,pos))""")
        db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS archive_words
            USING fts5(body,content='archive_lines',content_rowid='seq')""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS archive_insert AFTER INSERT ON archive_lines
            BEGIN INSERT INTO archive_words(rowid,body) VALUES(new.seq,new.body); END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS archive_delete AFTER DELETE ON archive_lines
            BEGIN INSERT INTO archive_words(archive_words,rowid,body)
            VALUES('delete',old.seq,old.body); END""")


def _check(ok):
    if not ok:
        raise ValueError("Unsupported transcript structure. Check the selected format and fields.")


def _clean(text, limit=4_000_000):
    _check(isinstance(text, str) and len(text) <= limit and not _CONTROL.search(text))
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _body(value):
    """Extract text blocks only, never attachments, reasoning, system or tool data."""
    if isinstance(value, str):
        return _clean(value)
    if isinstance(value, dict):
        value = [value]
    _check(isinstance(value, list))
    chunks = []
    for item in value:
        if isinstance(item, str):
            chunks.append(item)
        elif isinstance(item, dict) and item.get("type", "text") in ("text", "input_text", "output_text"):
            chunks.append(_clean(item.get("text", "")))
    return _clean("\n".join(chunks))


def _chatgpt(row):
    mapping = row.get("mapping")
    _check(isinstance(mapping, dict) and mapping)
    key = row.get("current_node")
    if key is None:
        parents = set()
        for node in mapping.values():
            _check(isinstance(node, dict))
            parent = node.get("parent")
            _check(parent is None or isinstance(parent, str))
            parents.add(parent)
        leaves = mapping.keys() - parents
        _check(len(leaves) == 1)
        key = leaves.pop()
    seen, turns = set(), []
    while key is not None:
        _check(isinstance(key, str) and key not in seen and key in mapping)
        seen.add(key)
        node = mapping[key]
        _check(isinstance(node, dict))
        msg, key = node.get("message"), node.get("parent")
        if msg is None:
            continue
        _check(isinstance(msg, dict) and isinstance(msg.get("author"), dict))
        role = msg["author"].get("role")
        meta = msg.get("metadata") or {}
        _check(isinstance(meta, dict))
        if (role not in ("user", "assistant") or meta.get("is_visually_hidden_from_conversation")
                or msg.get("recipient") not in ("all", None)
                or msg.get("channel") in ("analysis", "commentary")):
            continue
        content = msg.get("content")
        if isinstance(content, dict):
            if content.get("content_type", "text") not in ("text", "multimodal_text"):
                continue
            content = content.get("parts", content.get("text", ""))
        if content is not None:
            turns.append((role, _body(content)))
    return list(reversed(turns))


def _standard(row, kind):
    messages = row.get("chat_messages" if kind == "claude" and "chat_messages" in row else "messages")
    _check(isinstance(messages, list))
    turns = []
    for msg in messages:
        _check(isinstance(msg, dict))
        role = msg.get("role", msg.get("sender"))
        _check(isinstance(role, str))
        if role.lower() in ("system", "developer", "tool", "function", "thinking"):
            continue
        _check(role.lower() in _ROLES)
        body = msg.get("text") or msg.get("content", msg.get("parts"))
        _check(body is not None or msg.get("text") == "")
        turns.append((_ROLES[role.lower()], _body(body if body is not None else "")))
    return turns


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        elif tag in ("br", "p", "li", "div"):
            self.chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.chunks.append(data)


def _gemini(row):
    # My Activity records often provide no thread identity or corresponding answer.
    prompt = _clean(row.get("title", "")).removeprefix("Prompted ").strip()
    if not prompt or prompt.lower() in ("used gemini apps", "used gemini", "used bard"):
        return []
    turns = [("user", prompt)]
    blocks = row.get("safeHtmlItem") or []
    if isinstance(blocks, dict):
        blocks = [blocks]
    _check(isinstance(blocks, list))
    for block in blocks:
        _check(isinstance(block, dict))
        parser = _VisibleText()
        parser.feed(_clean(block.get("html", "")))
        parser.close()
        turns.append(("assistant", "".join(parser.chunks).strip()))
    return turns


def _plain(text):
    labels = list(re.finditer(r"^(User|Human|You|Assistant|AI|ChatGPT|Gemini|Claude):[ \t]*",
                              text, re.M | re.I))
    if not labels or text[:labels[0].start()].strip():
        return [("text", _clean(text))]
    return [(_ROLES[m[1].lower()], _clean(text[m.end():end]).rstrip("\r\n"))
            for m, end in zip(labels, [p.start() for p in labels[1:]] + [len(text)])]


def _pairs(items):
    data = dict(items)
    _check(len(data) == len(items))
    return data


def _parse_json(text):
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=lambda _: _check(False))


def _records(text, source):
    if source == "hermes-memory":
        yield "Hermes memory", "Hermes memory", [("text", _clean(text))]
        return
    if source in ("codex", "claude-code", "auto", "jsonl"):
        from history_sources import native_format, native_records
        native = native_format(text, source)
        if native:
            yield from native_records(text, native)
            return
    if source == "text" or (source == "auto" and text[0] not in "[{"):
        yield "Manual", "Pasted transcript", _plain(text)
        return
    if source != "jsonl":
        try:
            data = _parse_json(text)
        except json.JSONDecodeError:
            if source != "auto":
                raise
            source = "jsonl"
    if source == "jsonl":
        data = [_parse_json(line) for line in text.split("\n") if line.strip()]
    if isinstance(data, dict):
        data = data.get("conversations", [data])
    _check(isinstance(data, list) and data and all(isinstance(r, dict) for r in data))
    if all(("role" in r or "sender" in r) and "messages" not in r for r in data):
        grouped = defaultdict(list)
        for msg in data:
            name = msg.get("conversation_id", msg.get("thread_id", ""))
            grouped[_clean(name, 256)].append(msg)
        data = [{"title": ms[0].get("title"), "messages": ms} for ms in grouped.values()]
    for row in data:
        kind = source
        if source in ("auto", "json", "jsonl"):
            if "mapping" in row:
                kind = "chatgpt"
            elif "chat_messages" in row:
                kind = "claude"
            elif ("header" in row or "products" in row) and "messages" not in row:
                kind = "gemini"
            elif source == "auto":
                kind = "json"
        title = row.get("title") or row.get("name") or "Untitled conversation"
        if kind == "chatgpt":
            turns = _chatgpt(row)
        elif kind == "gemini" and "messages" not in row:
            products = row.get("products", [])
            _check(isinstance(products, list))
            relevant = any(isinstance(s, str) and re.search(r"\b(gemini|bard)\b", s, re.I)
                           for s in [row.get("header"), *products])
            if not relevant and (products or row.get("header") or source != "gemini"):
                yield "Gemini", "", []
                continue
            stamp = _clean(row.get("time", ""), 100)
            title = ("Gemini activity " + stamp).strip()
            turns = _gemini(row)
        else:
            turns = _standard(row, kind)
        yield _LABELS[kind], _clean(title, 4096).strip()[:240], turns


def _format(source):
    _check(isinstance(source, str))
    source = source.strip().lower()
    source = {"manual": "text", "generic": "json", "takeout": "gemini",
              "gemini takeout": "gemini"}.get(source, source)
    _check(source == "auto" or source in _LABELS)
    return source


def ingest(db, source: str, text: str) -> dict:
    source = _format(source)
    _check(isinstance(text, str))
    if len(text) > MAX_BYTES or len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Split the export into batches of at most 64 MiB.")
    text = text.lstrip("\ufeff").strip()
    if not text:
        raise ValueError("Paste a transcript or choose an extracted export.")
    return _store(db, _records(text, source))


def ingest_file(db, source, name, raw):
    """User-provided bytes only. No caller-supplied path is opened here."""
    from history_sources import byte_records
    _check(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES)
    return _store(db, byte_records(_format(source), name, raw))


def ingest_path(db, source, path):
    """For the local operator only. Never expose a path input over HTTP."""
    from history_sources import path_records
    counters = dict(oversized_lines=0, normalized_messages=0)
    result = _store(db, path_records(_format(source), path, counters))
    return dict(result, **counters)


def _sensitive(text):
    return _SECRET.search(text) or _CREDENTIAL.search(text) or hermes_link.contains_key(text)


def _store(db, records):
    stats = dict(conversations=0, messages=0, skipped=0, duplicates=0, sensitive=0, ids=[])
    labels = set()
    try:
        with _save(db):
            for label, title, turns in records:
                labels.add(label)
                turns = [(r, t) for r, t in turns if t.strip()]
                if not turns:
                    stats["skipped"] += 1
                    continue
                if _sensitive(title) or any(_sensitive(t) for _, t in turns):
                    stats["skipped"] += 1
                    stats["sensitive"] += 1
                    continue
                digest = sha256()
                for value in [(label, title), *turns]:
                    digest.update(json.dumps(value, ensure_ascii=False).encode("utf-8"))
                key = digest.hexdigest()
                cur = db.execute("""INSERT INTO archive_threads(id,source,title,count,chars)
                    VALUES(?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
                    (key, label, title, len(turns), sum(len(t) for _, t in turns)))
                if not cur.rowcount:
                    stats["duplicates"] += 1
                    continue
                db.executemany("INSERT INTO archive_lines(thread,pos,role,body) VALUES(?,?,?,?)",
                    ((key, i, role, body) for i, (role, body) in enumerate([("title", title), *turns])))
                stats["ids"].append(key)
                stats["conversations"] += 1
                stats["messages"] += len(turns)
    except (json.JSONDecodeError, RecursionError, OverflowError, AssertionError) as exc:
        raise ValueError("The export could not be parsed. Check its format.") from exc
    stats["source"] = next(iter(labels)) if len(labels) == 1 else "Mixed"
    return stats


def listing(db, *, offset=0, source=""):
    _check(type(offset) is int and 0 <= offset < 2**63)
    return [dict(r) for r in db.execute(f"""SELECT {_META} FROM archive_threads t
        WHERE (?='' OR t.source=?) ORDER BY t.rowid DESC LIMIT 500 OFFSET ?""", (source,source,offset))]


def search(db, q, source=""):
    terms = re.findall(r"[^\W_]+", _clean(q, 180))
    if not terms:
        raise ValueError("Enter a search term.")
    expr = " AND ".join('"' + word + '"' for word in dict.fromkeys(terms))
    rows = db.execute(f"""SELECT {_META},l.pos,l.role,
        snippet(archive_words,0,'[',']',' … ',32) excerpt FROM archive_words
        JOIN archive_lines l ON l.seq=archive_words.rowid
        JOIN archive_threads t ON t.id=l.thread WHERE archive_words MATCH ?
        AND (?='' OR t.source=?) ORDER BY rank""", (expr,source,source))
    results = {}
    for row in rows:
        if row["id"] not in results:
            results[row["id"]] = dict(dict(row), excerpt=row["excerpt"][:600])
            if len(results) == 50:
                break
    return list(results.values())


def _id(key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Invalid transcript ID.")
    return key


def read(db, id):
    with _save(db):
        row = db.execute(f"SELECT {_META} FROM archive_threads t WHERE t.id=?", (_id(id),)).fetchone()
        if not row:
            raise ValueError("Transcript not found.")
        messages = [dict(m) for m in db.execute("""SELECT role,body text FROM archive_lines
            WHERE thread=? AND pos>0 ORDER BY pos""", (id,))]
    return dict(dict(row), messages=messages)


def remove(db, id):
    with _save(db):
        db.execute("DELETE FROM archive_lines WHERE thread=?", (_id(id),))
        if not db.execute("DELETE FROM archive_threads WHERE id=?", (id,)).rowcount:
            raise ValueError("Transcript not found.")
    return {"id": id, "removed": True}
