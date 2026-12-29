"""Local, explicitly selected export sources for history.py. No automatic scanning."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
import time
import zipfile
import zlib

from history import _body, _check, _clean, _CONTROL, _LABELS, _parse_json, _records


_MAX_TEXT = 256 * 1024**2
_MAX_CONTAINER = 2 * 1024**3
_MAX_LINE = 16 * 1024**2
_MAX_NATIVE_STREAM = 16 * 1024**3
_MAX_NATIVE_VISIBLE = 64 * 1024**2
_CODEX_INTERNAL = re.compile(
    rb'^\s*\{\s*(?:"timestamp"\s*:\s*"[^"]+"\s*,\s*)?"type"\s*:\s*"(?:event_msg|response_item)"'
    rb'\s*,\s*"payload"\s*:\s*\{\s*"type"\s*:\s*"(?:function_call_output|custom_tool_call_output|'
    rb'function_call|custom_tool_call|exec_command_end|agent_reasoning|reasoning|token_count)"')
_SQLITE = b"SQLite format 3\x00"
_ZSTD = bytes.fromhex("28b52ffd")
_INJECTED = re.compile(
    r"^(?:# AGENTS\.md instructions|<(?:(?:environment|app)_context|turn_aborted|"
    r"permissions instructions|skills_instructions|subagent_notification|system-reminder|"
    r"local-command-(?:stdout|stderr|caveat)|command-name|task-notification|ide_opened_file)\b)", re.I)


def native_format(text, source):
    if source in ("codex", "claude-code"):
        return source
    if not text.startswith("{"):
        return None
    for i, line in enumerate(io.StringIO(text)):
        if i >= 32 or len(line) > _MAX_LINE:
            break
        if not line.strip():
            continue
        try:
            row = _parse_json(line)
        except json.JSONDecodeError:
            return None
        if not isinstance(row, dict):
            return None
        if row.get("type") in ("session_meta", "event_msg", "response_item", "turn_context") and "payload" in row:
            return "codex"
        if row.get("type") in ("assistant", "user") and isinstance(row.get("message"), dict):
            return "claude-code"
    return None


def _visible(role, text, counters=None):
    if role not in ("user", "assistant") or text is None:
        return ""
    if isinstance(text, list):
        text = [block for block in text if isinstance(block, str) or (
            isinstance(block, dict) and block.get("type") in ("text", "input_text", "output_text")
            and not block.get("thought"))]
    if counters is not None:
        # Native sessions can include terminal control bytes or JSON-escaped
        # lone surrogates. Replace only those, preserving tabs and newlines.
        if isinstance(text, dict):
            text = [text]
        if isinstance(text, list):
            text = "\n".join(x if isinstance(x, str) else x["text"] for x in text
                             if isinstance(x, str) or (x.get("type") in ("text", "input_text", "output_text")
                             and isinstance(x.get("text"), str) and not x.get("thought")))
        if not isinstance(text, str):
            return ""
        if len(text) > 4_000_000:
            counters["oversized_lines"] += 1
            return ""
        if _CONTROL.search(text):
            counters["normalized_messages"] += 1
            text = _CONTROL.sub("\ufffd", text)
    text = _body(text).strip()
    if role == "user":
        text = re.sub(r"^<in-app-browser-context\b[^>]*>.*?</in-app-browser-context>\s*(?:## My request:\s*)?",
                      "", text, flags=re.S).strip()
        if _INJECTED.match(text):
            return ""
    if re.search(r"<(?:think|thinking|analysis|reasoning)\b", text, re.I):
        return ""
    return text


def native_records(text, kind):
    yield from _native_stream(io.StringIO(text), kind, dict(oversized_lines=0, normalized_messages=0))


def _native_stream(lines, kind, counters):
    """Prefer Codex's visible event stream over duplicate model-side records."""
    sessions = defaultdict(list)
    fallback = defaultdict(list)
    current = ""
    recognized = False
    total = 0
    for line in lines:
        if not line.strip():
            continue
        _check(len(line) <= _MAX_LINE)
        row = _parse_json(line)
        _check(isinstance(row, dict))
        category = row.get("type")
        if kind == "codex":
            payload = row.get("payload")
            if not isinstance(payload, dict):
                continue
            if category == "session_meta":
                current = _clean(payload.get("id") or "", 256)
                recognized = True
                continue
            if category == "event_msg":
                message_type = payload.get("type")
                if message_type not in ("user_message", "agent_message"):
                    continue
                recognized = True
                role = "user" if message_type == "user_message" else "assistant"
                value = payload.get("message")
                dest = sessions
            elif category == "response_item" and payload.get("type") == "message":
                recognized = True
                if current in sessions:
                    continue
                role, value = payload.get("role"), payload.get("content")
                dest = fallback
            else:
                continue
            if payload.get("phase") not in (None, "final_answer", "final") or payload.get("channel") not in (None, "final"):
                continue
        else:
            if category not in ("user", "assistant") or not isinstance(row.get("message"), dict):
                continue
            recognized = True
            if any(row.get(x) for x in ("isSidechain", "isMeta", "isCompactSummary", "toolUseResult", "isApiErrorMessage")):
                continue
            msg = row["message"]
            if msg.get("role", category) != category:
                continue
            current = _clean(row.get("sessionId") or "", 256)
            role, value, dest = category, msg.get("content"), sessions
        body = _visible(role, value, counters)
        if body:
            if dest is sessions and current in fallback:
                total -= sum(len(item) for _, item in fallback.pop(current))
            total += len(body)
            if total > _MAX_NATIVE_VISIBLE:
                raise ValueError("Split the native session into batches under 64 million visible characters.")
            dest[current].append((role, body))
    _check(recognized)
    for key in dict.fromkeys([*sessions, *fallback]):
        turns = sessions.get(key) or fallback[key]
        title = next((body.splitlines()[0][:155] for role, body in turns if role == "user"), "Conversation")
        yield _LABELS[kind], title, turns


def _hermes(path):
    """Read a standalone snapshot, never attach an untrusted DB to the journal."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_LINE)
        if hasattr(db, "setconfig") and hasattr(sqlite3, "SQLITE_DBCONFIG_DEFENSIVE"):
            db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        deadline = time.monotonic() + 90
        db.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
        tables = {name for name, ddl in db.execute("""SELECT name,sql FROM sqlite_schema
            WHERE type='table' AND name IN ('messages','sessions')""")
            if ddl and re.match(r"CREATE\s+TABLE\b", ddl, re.I)}
        _check("messages" in tables)
        cols = {r[1] for r in db.execute("PRAGMA table_xinfo(messages)") if r[6] == 0}
        _check({"id", "session_id", "role", "content"} <= cols)
        where = ["m.role IN ('user','assistant')", "typeof(m.content)='text'"]
        for key in ("tool_name", "tool_call_id", "tool_calls"):
            if key in cols:
                where.append(f"(m.{key} IS NULL OR m.{key} IN ('','[]','null'))")
        if "active" in cols:
            where.append("m.active=1")
        if "display_kind" in cols:
            where.append("(m.display_kind IS NULL OR m.display_kind IN ('','text','message','chat'))")
        if "compacted" in cols:
            where.append("coalesce(m.compacted,0)=0")
        join, title = "", "NULL"
        if "sessions" in tables:
            scols = {r[1] for r in db.execute("PRAGMA table_xinfo(sessions)") if r[6] == 0}
            _check("id" in scols)
            join = " JOIN sessions s ON m.session_id=s.id"
            if "title" in scols:
                title = "s.title"
            if "source" in scols:
                where.append("lower(coalesce(s.source,'')) NOT IN ('cron','kanban','subagent','webhook','tool')")
        query = (f"SELECT m.session_id,m.role,m.content,{title} FROM messages m" + join +
                 " WHERE " + " AND ".join(where) + " ORDER BY m.session_id,m.id")
        last = None
        turns = []
        total = 0
        for sid, role, body, heading in db.execute(query):
            _check(isinstance(sid, str) and 0 < len(sid) <= 256)
            if sid != last:
                if turns:
                    yield "Hermes", name, turns
                name = _clean(heading or "", 4096).strip()[:240] or (
                    "Hermes conversation " + sha256(sid.encode()).hexdigest()[:10])
                turns, last = [], sid
            total += len(body)
            _check(total <= _MAX_TEXT)
            if body.lstrip().startswith(("[", "{")):
                try:
                    obj = _parse_json(body)
                except json.JSONDecodeError:
                    obj = None
                if isinstance(obj, list) and any(isinstance(x, dict) and "type" in x for x in obj):
                    body = obj
                elif isinstance(obj, dict) and "type" in obj:
                    body = [obj]
            text = _visible(role, body)
            if text:
                turns.append((role, text))
        if turns:
            yield "Hermes", name, turns


def _zip(stream, source):
    _check(source in ("auto", "chatgpt", "claude", "gemini", "json"))
    with zipfile.ZipFile(stream) as archive:
        items = archive.infolist()
        _check(len(items) <= 20000)
        chosen, total = set(), 0
        for item in items:
            name = item.filename.replace("\\", "/").casefold()
            parts = name.split("/")
            if item.is_dir() or "__macosx" in parts:
                continue
            activity = parts[-1] in ("myactivity.json", "my activity.json")
            conversations = re.fullmatch(r"conversations(?:[-_]\d+)?\.json", parts[-1])
            if not (conversations or activity):
                continue
            if activity and source in ("claude", "chatgpt"):
                continue
            if activity and len(parts)>1 and not re.search(r"\b(?:bard|gemini)\b", name):
                continue
            if source == "gemini" and not activity:
                continue
            total += item.file_size
            _check(total <= _MAX_TEXT and name not in chosen and len(chosen) < 1024
                   and not item.flag_bits & 1 and not stat.S_ISLNK(item.external_attr >> 16)
                   and not any(x in ("", ".", "..") or ":" in x for x in parts)
                   and item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                   and item.file_size <= 250 * max(item.compress_size, 1))
            chosen.add(name)
            # Never extract paths, attachments or unrecognized side files.
            with archive.open(item) as member:
                blob = member.read(item.file_size + 1)
            _check(len(blob) == item.file_size)
            text = blob.decode("utf-8-sig").strip()
            if text == "[]":
                continue
            _check(text.startswith(("[", "{")))
            yield from _records(text, "gemini" if activity else source)
        if not chosen:
            raise ValueError("Choose an export ZIP containing conversations JSON or Gemini MyActivity.json.")


def _native_lines(stream, counters):
    """Drain oversized tool records in small blocks. Never parse a partial row."""
    total = 0
    while True:
        line = stream.readline(_MAX_LINE + 1)
        if not line:
            break
        total += len(line)
        if total > _MAX_NATIVE_STREAM:
            raise ValueError("The native session exceeds the streaming size limit.")
        if len(line) > _MAX_LINE:
            counters["oversized_lines"] += 1
            terminated = line.endswith(b"\n")
            del line
            while not terminated:
                tail = stream.readline(64 * 1024)
                total += len(tail)
                if total > _MAX_NATIVE_STREAM:
                    raise ValueError("The native session exceeds the streaming size limit.")
                terminated = not tail or tail.endswith(b"\n")
            continue
        if _CODEX_INTERNAL.match(line, 0, 512):
            continue
        yield line.decode("utf-8-sig")


def _local_native(stream, source, counters):
    lines = _native_lines(stream, counters)
    if source in ("codex", "claude-code"):
        yield from _native_stream(lines, source, counters)
        return
    # Recognize the first few records before committing to a native parser.
    # Keep only a bounded prefix for the generic JSONL fallback.
    import itertools
    prefix = []
    size = 0
    for line in lines:
        prefix.append(line)
        size += len(line)
        kind = native_format(line.strip(), "auto")
        if kind:
            yield from _native_stream(itertools.chain(prefix, lines), kind, counters)
            return
        if len(prefix) >= 32 or size > _MAX_LINE:
            break
    for line in lines:
        size += len(line)
        if size > _MAX_TEXT:
            raise ValueError("Select Codex or Claude Code to stream a large native session.")
        prefix.append(line)
    _check(not counters["oversized_lines"])
    yield from _records("".join(prefix).strip(), "jsonl")


def _load(stream, source, name, path=None, counters=None):
    try:
        header = stream.read(16)
        stream.seek(0)
        if header.startswith(b"PK\x03\x04"):
            yield from _zip(stream, source)
            return
        if header == _SQLITE:
            _check(source in ("auto", "hermes"))
            if path is not None:
                if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal")):
                    raise ValueError("Select a standalone Hermes SQLite backup instead of a live database.")
                yield from _hermes(path)
            else:
                with tempfile.TemporaryDirectory() as directory:
                    temp = Path(directory) / "snapshot.db"
                    temp.write_bytes(stream.read())
                    yield from _hermes(temp)
            return
        native = path and (source in ("codex", "claude-code") or (
            source in ("auto", "jsonl") and name.lower().endswith((".jsonl", ".jsonl.zst"))))
        if header.startswith(_ZSTD):
            _check(source in ("auto", "codex", "claude-code", "jsonl"))
            try:
                from compression import zstd
            except ImportError:
                raise ValueError("Compressed JSONL imports need Python 3.14 or a decompressed copy.") from None
            try:
                with zstd.open(stream, "rb", options={zstd.DecompressionParameter.window_log_max: 26}) as f:
                    if native:
                        yield from _local_native(f, source, counters)
                        return
                    blob = f.read(_MAX_TEXT + 1)
            except zstd.ZstdError:
                raise ValueError("Invalid or oversized compressed transcript.") from None
        else:
            if native:
                yield from _local_native(stream, source, counters)
                return
            blob = stream.read(_MAX_TEXT + 1)
        if len(blob) > _MAX_TEXT:
            raise ValueError("Split transcript files into batches under 256 MiB.")
        text = blob.decode("utf-8-sig").strip()
        _check(text)
        if source == "hermes-memory" or (source == "auto" and name.lower() in ("memory.md", "user.md")):
            label = {"memory.md": "Hermes memory", "user.md": "Hermes user profile"}.get(name.lower(), "Hermes memory")
            yield "Hermes memory", label, [("text", _clean(text))]
            return
        if source == "auto" and name.lower().endswith((".json", ".jsonl", ".zst")):
            _check(text.startswith(("[", "{")))
        yield from _records(text, source)
    except (zipfile.BadZipFile, zlib.error, EOFError, UnicodeError, sqlite3.Error, RuntimeError, OSError):
        raise ValueError("Unreadable or unsupported export. Use a complete standalone copy.") from None


def byte_records(source, name, raw):
    _check(isinstance(name, str) and 0 < len(name) <= 255
           and not any(x in name for x in ("\\", "/", ":", "\0")))
    yield from _load(io.BytesIO(raw), source, name)


def path_records(source, path, counters):
    path = Path(path)
    _check(not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= _MAX_CONTAINER)
    with path.open("rb") as stream:
        yield from _load(stream, source, path.name, path, counters)
