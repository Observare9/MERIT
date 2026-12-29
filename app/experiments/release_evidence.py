"""Check one local ZIP against a clean checkout and freshly executed offline scans.

Run python -I -B experiments/release_evidence.py --archive PATH [--trivy-cache DIR].
No downloads, publication, credentials or imported status reports. The scanners
cover committed source/history as documented by preflight. ZIP verification is
a separate comparison against regenerated desktop contents. Use a trusted clone.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from check_index import ROOT
import preflight
import release_rehearsal as rehearsal

REQUIRED = frozenset(("source", "workflow", "history_patterns", "gitleaks", "trivy"))
CRLF_LAUNCHERS = frozenset(("app/Install-MERIT.cmd", "app/Start-MERIT.cmd"))


def snapshot(path, env):
    head, blobs, _ = preflight.inspect_source(ROOT, env)
    if preflight._git(ROOT, env, "status", "--porcelain=v1", "--untracked-files=normal"):
        raise ValueError("Clean checkout required")
    for name, blob in blobs.items():
        item = ROOT / name
        # Git stores LF and .gitattributes checks these two files out with CRLF.
        # Construct the expected bytes without normalizing the observed file.
        expected = blob
        if name in CRLF_LAUNCHERS:
            if b"\r" in blob:
                raise ValueError("Expected LF in committed launcher")
            expected = blob.replace(b"\n", b"\r\n")
        if item.resolve() != item or item.read_bytes() != expected:
            raise ValueError("Checkout differs from commit")
    if not path.is_file() or path.stat().st_size > 64_000_000:
        raise ValueError("Missing or oversized package")
    return head, sha256(path.read_bytes()).hexdigest()


def decision(before, after, scan):
    code, report = scan
    commit, digest = before
    checks = report.get("checks")
    if (before != after or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or report.get("commit") != commit or report.get("scan_requested") is not True
            or report.get("scope") != "committed_head_and_ancestry"
            or report.get("version") != 1 or not checks or set(checks) != REQUIRED):
        return 2, "blocked"
    if code == 0 and report.get("status") == "passed" and all(v == "passed" for v in checks.values()):
        return 0, "passed"
    if (code == 1 and report.get("status") == "incomplete"
            and any(v != "passed" for v in checks.values())
            and all(v in ("passed", "missing", "not_run", "cache_missing") for v in checks.values())):
        return 1, "incomplete"
    return 2, "blocked"


def check(archive, cache):
    if archive.as_posix().startswith("//") or archive.suffix.lower() != ".zip":
        raise ValueError("Local ZIP required")
    path = archive.resolve(strict=True)
    git = preflight._tool("git", ROOT)
    if not git or path.as_posix().startswith("//"):
        raise ValueError("Local checkout and ZIP required")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp).resolve()
        env = preflight._environment(git, folder)
        before = snapshot(path, env)
        # Compare a fixed copy so replacing the original during the scan cannot
        # substitute a different file between digest computation and ZIP parsing.
        candidate = folder / "candidate.zip"
        candidate.write_bytes(path.read_bytes())
        if sha256(candidate.read_bytes()).hexdigest() != before[1]:
            raise ValueError("Archive changed")
        expected = rehearsal.stage(folder / "MERIT")
        rehearsal.compare_archive(candidate, expected)
        scan = preflight.assess(ROOT, scan=True, cache=cache)
        after = snapshot(path, env)
        code, status = decision(before, after, scan)
        return code, dict(status=status, commit=before[0], archive_sha256=before[1],
                          unchanged=before == after, exact_members=len(expected),
                          dependency_scope=scan[1].get("dependency_scope"),
                          committed_source_checks=scan[1]["checks"])


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--trivy-cache", type=Path)
    args = p.parse_args()
    try:
        code, report = check(args.archive, args.trivy_cache)
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError, zipfile.BadZipFile) as exc:
        code, report = 2, dict(status="blocked", reason=type(exc).__name__,
                               message="Verify the clean checkout, exact local ZIP and scanner prerequisites.")
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
