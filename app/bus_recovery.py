"""Verify two detached Hermes backups on a trusted offline host (Python 3.11+).

Use SQLite's .backup into a private staging directory when taking each
snapshot. Retain its SHA-256 separately at backup time. Never copy an open
database by hand. Supply only the two detached files, named state.db and
orchestrator.db. The scratch directory must be on private local storage.

python -B bus_recovery.py SNAPSHOT_DIR --state-sha256 HASH --orchestrator-sha256 HASH

Only disposable copies are opened with SQLite. This checks each snapshot
individually. It cannot prove cross-database consistency or service startup.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile


class Refused(ValueError):
    """Only fixed, data-free reasons are safe to display."""


def _local(path):
    raw = os.fspath(path)
    candidate = Path(raw)
    if (not raw or raw.replace("\\", "/").startswith("//") or ".." in candidate.parts
            or (os.name == "nt" and (":" in os.path.splitdrive(raw)[1]
                                     or bool(candidate.anchor) != candidate.is_absolute()))):
        raise Refused("unsafe_path")
    path = candidate.absolute()
    for parent in (*reversed(path.parents), path):
        info = parent.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise Refused("linked_path")
    return path


def _snapshot(path):
    info = _local(path).lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size < 512:
        raise Refused("invalid_snapshot")
    for ext in ("-wal", "-shm", "-journal"):
        try:
            path.with_name(path.name+ext).lstat()
        except FileNotFoundError:
            continue
        raise Refused("sidecar_present")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _verify(restored, expected):
    with restored.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise Refused("content_mismatch")
    uri = restored.as_uri()+"?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' "
                          "AND name NOT GLOB 'sqlite_*' LIMIT 1").fetchone():
            raise Refused("empty_schema")
        if db.execute("PRAGMA integrity_check").fetchmany(2) != [("ok",)]:
            raise Refused("integrity_failed")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise Refused("foreign_key_failed")
    return {"content": "passed", "integrity": "passed", "foreign_keys": "passed"}


def drill(directory, state_sha256, orchestrator_sha256):
    expected = {"state": state_sha256, "orchestrator": orchestrator_sha256}
    if not all(isinstance(d, str) and re.fullmatch("[0-9a-fA-F]{64}", d) for d in expected.values()):
        raise Refused("invalid_digest")
    if state_sha256.lower() == orchestrator_sha256.lower():
        raise Refused("duplicate_snapshot")
    root = _local(directory)
    sources = {name: root/(name+".db") for name in expected}
    identity = {name: _snapshot(path) for name, path in sources.items()}
    results = {}
    with tempfile.TemporaryDirectory(prefix="merit-restore-", dir=_local(tempfile.gettempdir())) as work:
        for name, path in sources.items():
            target = Path(work)/path.name
            with path.open("rb") as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst, length=1024*1024)
            results[name] = _verify(target, expected[name].lower())
        if any(_snapshot(path) != identity[name] for name, path in sources.items()):
            raise Refused("snapshot_changed")
    return {"status": "passed", "snapshots": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory")
    parser.add_argument("--state-sha256", required=True)
    parser.add_argument("--orchestrator-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        result = drill(args.directory, args.state_sha256, args.orchestrator_sha256)
    except Refused as exc:
        result = {"status": "failed", "reason": str(exc)}
    except (OSError, sqlite3.Error, ValueError, OverflowError):
        result = {"status": "failed", "reason": "snapshot_unreadable"}
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
