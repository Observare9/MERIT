"""Offline release and rollback rehearsal using only disposable synthetic journals.

Run python -I -B experiments/release_rehearsal.py [--archive VERIFIED.zip].
The older desktop fixture models a room journal from before call_links existed.
It exercises migrations using the staged runtime. It does not install or run an older binary.
"""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ONLY = {".editorconfig", ".gitattributes", ".github/pull_request_template.md",
               ".vscode/tasks.json", "MERIT-OVERNIGHT.md", "source-files.txt"}
GENERATED = {"MERIT-Travel.html", "web/icon192.png", "web/icon512.png", "web/merit.ico"}
PEOPLE = {"ollama:fixture": ("Fixture", "fixture", "local-only")}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


@contextmanager
def rejected(error):
    try:
        yield
    except error:
        return
    raise RuntimeError("A negative control unexpectedly succeeded")


def stage(root):
    """Independently reconstruct the expected release from the source manifest."""
    sys.path.insert(0, str(ROOT))
    try:
        import check_index
    finally:
        sys.path.pop(0)
    manifest = check_index.app_manifest(ROOT)
    require(manifest == sorted(set(manifest)) and len(set(n.casefold() for n in manifest)) == len(manifest),
            "Ambiguous source manifest")
    files = {n for n in manifest if not n.startswith("experiments/")} - SOURCE_ONLY
    # Keep the workflow fixture in the standalone archive for preflight tests.
    workflow = ".github/workflows/verify.yml"
    files.add(workflow)
    for name in sorted(files):
        base = ROOT.parent if name == workflow else ROOT
        src = base / name
        require(re.fullmatch(r"[A-Za-z0-9_./-]+", name) and src.resolve() == src
                and src.is_relative_to(base) and not set(name.split("/")) & {"", ".", "..", ".git"}
                and src.is_file() and src.stat().st_size <= 2_000_000,
                "Unacceptable source path")
        check_index.validate(name, "100644", b"", files)
        raw = src.read_bytes()
        check_index.validate(name, "100644", raw, files)
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(raw)
    sys.path.insert(0, str(root))
    import build_icons
    import build_travel
    build_icons.build()
    build_travel.build(root / "MERIT-Travel.html")
    expected = files | GENERATED
    require({p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} == expected,
            "Unexpected staging contents")
    return {"MERIT/" + n: (root / n).read_bytes() for n in sorted(expected)}


def compare_archive(path, expected):
    """Never extract an archive or run code from it. Compare the full member set and bytes."""
    require(not path.as_posix().startswith("//") and path.suffix.lower() == ".zip"
            and path.is_file() and path.stat().st_size <= 64_000_000,
            "Expected a local MERIT release ZIP")
    with zipfile.ZipFile(path) as package:
        entries = package.infolist()
        require(len(entries) == len(expected) and set(package.namelist()) == expected.keys(),
                "Missing, duplicate or unexpected archive member")
        for item in entries:
            raw = expected[item.filename]
            mode = item.external_attr >> 16
            require(item.orig_filename == item.filename
                    and stat.S_IFMT(mode) in (0, stat.S_IFREG) and not item.flag_bits & 1
                    and item.compress_type in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED),
                    "Unexpected release member metadata")
            if item.filename == "MERIT/Open-MERIT.command":
                require(mode & 0o111, "Launcher executable flag missing")
            require(item.file_size == len(raw) and package.read(item) == raw,
                    "Release differs from clean staging at " + item.filename)


def turn(db, run, number, *, replay=False):
    import workspace_app as app
    payload = dict(run=run, provider="ollama:fixture", request_id=f"turn-{number}",
                   text=f"Fixture question {number}", return_reply=True)
    reply = f"Fixture answer {number}"
    with patch.object(app.consult, "ask", return_value=("Fixture", "local", reply, {})) as ask:
        result = app.send(db, payload, PEOPLE)
        require(ask.call_count == int(not replay) and result["answer"] == reply,
                "Saved conversation failed replay")
    return result["seq"]


def interrupt_write(active, run, *, wal=False):
    """Exit with dirty pages spilled to disk, before SQLite can commit or close."""
    code = """
import os, sqlite3, sys
db = sqlite3.connect("active.db")
mode = db.execute("PRAGMA journal_mode").fetchone()[0]
if mode != sys.argv[2]:
    raise RuntimeError("Wrong SQLite journal mode")
db.execute("PRAGMA synchronous=FULL")
db.execute("PRAGMA cache_size=4")
db.execute("BEGIN IMMEDIATE")
for i in range(128):
    db.execute("INSERT INTO events(run,client,request_id,kind,body,thread) VALUES(?,?,?,?,?,?)",
               (sys.argv[1], "fixture", str(i), "note", "interrupted " * 250, "drill"))
if mode == "wal":
    with open("writer-ready", "xb"):
        pass
    if sys.stdin.buffer.read(1) != b"x":
        os._exit(74)
os._exit(73)
"""
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
    command = [sys.executable, "-I", "-S", "-B", "-c", code, run, "wal" if wal else "delete"]
    if wal:
        with closing(sqlite3.connect(active, timeout=0)) as reader:
            require(reader.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal", "WAL unavailable")
            reader.execute("BEGIN")
            query = "SELECT COUNT(*) FROM events"
            seen = reader.execute(query).fetchone()
            with subprocess.Popen(command, cwd=active.parent, env=env, stdin=subprocess.PIPE) as proc:
                try:
                    deadline = time.monotonic() + 15
                    while not (active.parent / "writer-ready").exists():
                        require(proc.poll() is None and time.monotonic() < deadline, "Writer failed to pause")
                        time.sleep(.02)
                    require(active.with_name(active.name + "-wal").stat().st_size > 32,
                            "Dirty pages did not reach the WAL")
                    require(reader.execute(query).fetchone() == seen, "Reader observed uncommitted data")
                    with closing(sqlite3.connect(active, timeout=0)) as other:
                        try:
                            other.execute("BEGIN IMMEDIATE")
                        except sqlite3.OperationalError as error:
                            require(error.sqlite_errorcode == sqlite3.SQLITE_BUSY, "Unexpected contention error")
                        else:
                            raise RuntimeError("Concurrent writer admitted")
                    proc.communicate(b"x", timeout=10)
                    require(proc.returncode == 73, "WAL writer did not terminate as expected")
                finally:
                    if proc.poll() is None:
                        proc.kill()
            require(reader.execute(query).fetchone() == seen, "Pinned reader changed after abrupt exit")
            reader.rollback()
            require(reader.execute(query).fetchone() == seen, "Dirty rows persisted after reader restart")
            require(reader.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0),
                    "WAL still contains pages")
            require(reader.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete",
                    "Could not close the WAL")
        return
    result = subprocess.run(command, cwd=active.parent, env=env, stdin=subprocess.DEVNULL, timeout=20)
    journal = active.with_name(active.name + "-journal")
    require(result.returncode == 73 and journal.stat().st_size > 512, "Missing interrupted transaction")
    # SQLite needs a writable connection to recover a hot rollback journal.
    with closing(sqlite3.connect(active)) as db:
        require(db.execute("SELECT count(*) FROM events WHERE thread='drill'").fetchone()[0] == 0,
                "Uncommitted messages survived a crash")
    require(not journal.exists(), "Rollback journal still active")


def rehearse(folder):
    import merit
    import operations
    import verify_upgrade as upgrade
    import workspace_app as app

    require(all(Path(module.__file__).resolve().parent == folder / "MERIT"
                for module in (merit, operations, app, app.rooms, upgrade)), "Runtime outside clean stage")
    active = folder / "active.db"
    # Core v1 journal with a note and a linked checkpoint. Upgrade a separate copy first.
    base = folder / "v1.db"
    merit.initialize(base, "Synthetic release drill")
    with closing(merit.connect(base, True)) as db:
        rid = merit.create(db, "Fixture notes")
        seq = merit.record(db, rid, "writer", "first", "Initial decision")
        merit.record(db, rid, "operator", "second", "Reviewed", source=seq)
    core = upgrade.content_digest(base)
    report = upgrade.rehearse(base, core)
    require(report["new_tables"] > 0, "No core migration was exercised")
    candidate = folder / "candidate.db"
    operations.copy_db(base, candidate)
    with rejected(OSError), patch.object(app.rooms, "setup", side_effect=OSError("Injected setup failure")):
        app.setup(candidate)
    require(upgrade.content_digest(candidate) != core, "Migration never started")
    upgrade.verify_match(base, core)
    # Never promote the partially migrated candidate. Restart from the clean baseline.
    operations.copy_db(base, active)
    app.setup(active)
    with closing(merit.connect(active, True)) as db:
        chats = [app.rooms.create(db, dict(mode="selected", members=list(PEOPLE)), PEOPLE)["run"]
                 for _ in range(2)]
        saved = [turn(db, run, i) for i, run in enumerate(chats)]
        db.execute("DROP TABLE call_links")
    before = upgrade.content_digest(active)
    old, old_counts = operations.snapshot(active)
    require(old_counts["linked"] == 2, "Legacy conversation links missing")
    upgrade.verify_match(old, before)
    old_bytes = sha256(old.read_bytes()).digest()
    # Reject an unknown version and an incomplete file before replacing anything.
    wrong = folder / "wrong.db"
    operations.copy_db(old, wrong)
    with closing(sqlite3.connect(wrong)) as db:
        db.execute("PRAGMA user_version=999")
    with rejected(ValueError):
        app.setup(wrong)
    broken = folder / "partial.db"
    broken.write_bytes(old.read_bytes()[:128])
    with rejected(sqlite3.DatabaseError):
        operations.check_copy(broken)
    upgrade.verify_match(active, before)
    migration = upgrade.rehearse(old, before)
    require(migration["new_tables"] == 1, "Expected one absent desktop table")
    staged = folder / "upgrade.db"
    operations.copy_db(old, staged)
    app.setup(staged)
    upgraded = upgrade.content_digest(staged)
    require(upgraded != before and operations.check_copy(staged) == old_counts, "Upgrade changed receipts")
    os.replace(staged, active)
    with closing(merit.connect(active, True)) as db:
        require([turn(db, run, i, replay=True) for i, run in enumerate(chats)] == saved,
                "Legacy reply IDs changed")
        turn(db, chats[0], 2)
    after = upgrade.content_digest(active)
    interrupt_write(active, rid)
    upgrade.verify_match(active, after)
    interrupt_write(active, rid, wal=True)
    counts = upgrade.verify_match(active, after)
    # One short turn commits three events (prompt, reply and receipt).
    require(counts["linked"] == 3 and counts["events"] == old_counts["events"] + 3,
            "Committed post-upgrade turn missing")
    # Refuse the wrong but internally valid backup. Keep a restorable post-upgrade copy.
    preserved, post_counts = operations.snapshot(active)
    require(post_counts == counts, "Post-upgrade snapshot incomplete")
    with rejected(ValueError):
        upgrade.verify_match(preserved, before)
    upgrade.verify_match(preserved, after)
    restore = folder / "restore.db"
    operations.copy_db(old, restore)
    upgrade.verify_match(restore, before)
    os.replace(restore, active)
    require(upgrade.verify_match(active, before) == old_counts, "Rollback changed the original journal")
    require(sha256(old.read_bytes()).digest() == old_bytes, "Baseline backup was modified")
    recovered = folder / "post-upgrade.db"
    operations.copy_db(preserved, recovered)
    require(upgrade.verify_match(recovered, after) == counts, "Post-upgrade restore failed")
    with closing(merit.connect(recovered, True)) as db:
        turn(db, chats[0], 2, replay=True)
    upgrade.verify_match(recovered, after)
    return dict(version=merit.VERSION, core_tables_added=report["new_tables"], conversations=len(chats),
                rollback=old_counts, preserved_post_upgrade=counts,
                interrupted_writes=["rollback_journal", "wal_with_active_reader_and_blocked_writer"],
                rejected=["partial_setup", "unknown_version", "truncated_copy", "wrong_snapshot"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Verified release ZIP to compare against this checkout")
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    with tempfile.TemporaryDirectory(prefix="merit-release-") as tmp, \
            patch("socket.socket", side_effect=AssertionError("Unexpected network access")), \
            patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected name lookup")):
        folder = Path(tmp).resolve()
        expected = stage(folder / "MERIT")
        if args.archive:
            compare_archive(args.archive, expected)
        result = rehearse(folder)
        result.update(staged_files=len(expected), archive="exact" if args.archive else "not_requested")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
