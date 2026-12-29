"""Local MERIT readiness checks against committed HEAD. No installations or downloads.

Run python -B preflight.py to inspect prerequisites. Add --scan to use trusted
local scanner binaries and --trivy-cache DIR to select a prepopulated cache.
Exit 0 means the requested checks passed, 1 incomplete, 2 blocked or failed.
No scanner output, paths, account names or source contents appear in the report.
The built-in history check covers unique text revisions and commit messages.
Legacy icons get the binary-safe key pattern check only. Dedicated scans are
still required for a complete result.
"""
import argparse
import ast
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from check_index import REVIEWED_MEDIA, ROOT, check_paths, size_limit, validate
from release_checks import KEY


WORKFLOW = ".github/workflows/verify.yml"
# Add an exact former path here only after reviewing its entire history.
# Old text still goes through the same content rules and scanner gates.
RETIRED = frozenset({"docs/discussion.gif"})
LEGACY = {"web/merit.ico", "web/icon192.png", "web/icon512.png"}
TOOLS = ("git", "gitleaks", "trivy")
FINDINGS = 42
LAB_SOURCE = "app/experiments/dbos_compare.py"
LAB_TARGET = "app/experiments/dbos/requirements.txt"


def workflow_policy(text):
    """Recognize the repository's narrow workflow format. Reject unfamiliar YAML.

    Checks pin syntax and selected metadata only. This does not establish that
    the SHA exists, that an action is trustworthy or that hosted checks passed.
    """
    lines = [s.rstrip() for s in text.splitlines() if s.strip() and not s.lstrip().startswith("#")]
    if lines[:16] != [
            "name: Verify MERIT", "on:", "  pull_request:", "  push:",
            "    branches: [main]", "  workflow_dispatch:", "permissions:", "  contents: read",
            "jobs:", "  journal:", "    runs-on: windows-2022", "    timeout-minutes: 15", "    defaults:",
            "      run:", "        working-directory: app", "    steps:"]:
        raise ValueError("Unexpected workflow metadata")
    actions = []
    checkout = []
    context = None
    for line in lines[16:]:
        use = re.fullmatch(r"      - uses: (actions/[a-z-]+)@[0-9a-f]{40}", line)
        if use:
            context = use[1]
            actions.append(context)
        elif re.fullmatch(r"      - (?:run|name): .+", line):
            context = "run"
        elif context == "run" and (line.startswith("          ") or
                                   line in ("        shell: cmd", "        run: |")):
            continue
        elif context and context != "run" and (
                line == "        with:" or re.fullmatch(r'          [a-z-]+: [a-z0-9."]+', line)):
            if context == "actions/checkout":
                checkout.append(line.strip())
        else:
            raise ValueError("Unrecognized workflow step")
    if (actions != ["actions/checkout", "actions/setup-python", "actions/setup-node"]
            or checkout != ["with:", "fetch-depth: 0", "persist-credentials: false"]):
        raise ValueError("Unexpected actions or checkout metadata")
    return len(actions)


def _tool(name, root):
    found = shutil.which(name)
    if not found or not Path(found).is_absolute() or found.startswith(("//", "\\\\")):
        return None
    p = Path(found).resolve()
    if p.is_relative_to(root) or (os.name == "nt" and p.suffix.lower() != ".exe"):
        return None
    return str(p)


def _environment(git, scratch):
    # Exclude inherited provider, remote Git, plugin and scanner configuration.
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
    env.update(PATH=str(Path(git).parent), HOME=str(scratch), USERPROFILE=str(scratch),
               TMP=str(scratch), TEMP=str(scratch), TMPDIR=str(scratch),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1",
               GIT_OPTIONAL_LOCKS="0", TRIVY_SKIP_VERSION_CHECK="true", TRIVY_DISABLE_TELEMETRY="true")
    return env


def _git(root, env, *args, data=None):
    return subprocess.run([str(Path(env["PATH"])/("git.exe" if os.name == "nt" else "git")),
                           "-c", "core.fsmonitor=false", "-c", "protocol.allow=never", *args],
                          cwd=root, env=env, input=data or b"", stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, check=True, timeout=60).stdout


def _contents(root, env, revisions):
    """Read size-checked blobs in bounded batches, checking the object framing."""
    if not revisions:
        return
    request = "".join(oid+"\n" for oid, _ in revisions).encode()
    raw = _git(root, env, "cat-file", "--batch", data=request)
    offset = 0
    for oid, size in revisions:
        header = f"{oid} blob {size}\n".encode()
        if not raw.startswith(header, offset):
            raise ValueError("Missing Git blob")
        start = offset+len(header)
        offset = start+size+1
        if raw[offset-1:offset] != b"\n":
            raise ValueError("Truncated Git blob")
        yield oid, raw[start:offset-1]
    if offset != len(raw):
        raise ValueError("Unexpected Git output")


def _history(root, env, head, entries):
    """Read each revision once but apply every distinct path and mode policy."""
    current = {(oid, name, mode) for name, (oid, _, mode) in entries.items()}
    records = _git(root, env, "log", "--root", "--format=", "--raw", "--no-abbrev", "-z",
                   "--no-renames", "--no-ext-diff", "--no-textconv", "-m", head, "--").decode().split("\0")
    if len(records) % 2 != 1 or records[-1]:
        raise ValueError("Invalid history metadata")
    prior = {}
    for i in range(0, len(records)-1, 2):
        _, mode, _, oid, _ = records[i].split()
        name = records[i+1]
        if name not in entries and name not in LEGACY and name not in RETIRED:
            raise ValueError("Unexpected historical path. Review privately.")
        if mode == "000000":
            continue
        if mode not in ("100644", "100755") or len(oid) != len(head) or not re.fullmatch("[0-9a-f]+", oid):
            raise ValueError("Unsupported historical entry")
        # A binary at an approved path today may have appeared as source in
        # an older commit, or under a different mode. Verify those uses too.
        if (oid, name, mode) not in current:
            prior.setdefault(oid, set()).add((name, mode))
    return prior


def _prior_contents(root, env, ids, uses=None):
    """Check historical object sizes before reading the contents into memory."""
    for start in range(0, len(ids), 256):
        batch = ids[start:start+256]
        sizes = _git(root, env, "cat-file", "--batch-check",
                     data="".join(oid+"\n" for oid in batch).encode()).decode().splitlines()
        revisions = []
        total = 0
        for oid, row in zip(batch, sizes, strict=True):
            actual, kind, length = row.split()
            size = int(length)
            limit = min(size_limit(name) for name, _ in uses[oid]) if uses else 2_000_000
            if actual != oid or kind != "blob" or not 0 <= size <= limit:
                raise ValueError("Unsupported historical object")
            if total+size > 8_000_000:
                yield from _contents(root, env, revisions)
                revisions = []
                total = 0
            revisions.append((oid, size))
            total += size
        yield from _contents(root, env, revisions)


def _check_history(root, env, head, prior, permitted):
    messages = _git(root, env, "log", "--format=%B", "-z", head, "--").split(b"\0")
    if len(messages) < 2 or messages.pop():
        raise ValueError("Missing commit messages")
    for message in messages:
        # Apply the same text and credential rules without writing messages to disk.
        validate("message.md", "100644", message, {"message.md"})
    icons = media = text = 0
    allowed = set(permitted) | RETIRED
    for key, blob in _prior_contents(root, env, list(prior), prior):
        uses = prior[key]
        for name, mode in uses:
            if name in LEGACY:
                if KEY.search(blob):
                    raise ValueError("Review historical binary privately")
            else:
                validate(name, mode, blob, allowed, historical=True)
        icons += any(name in LEGACY for name, _ in uses)
        media += any(name in REVIEWED_MEDIA for name, _ in uses)
        text += any(name not in LEGACY and name not in REVIEWED_MEDIA for name, _ in uses)
    report = dict(commit_messages=len(messages), prior_text_blobs=text, legacy_icons=icons)
    if media:
        report["prior_media_blobs"] = media
    return report


def inspect_source(root, env):
    """Read committed blobs only. Working and ignored files cannot enter the scan."""
    if Path(_git(root, env, "rev-parse", "--show-toplevel").decode().strip()).resolve() != root:
        raise ValueError("Unexpected repository")
    if _git(root, env, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("Missing history")
    head = _git(root, env, "rev-parse", "--verify", "HEAD").decode().strip()
    if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", head):
        raise ValueError("Invalid revision")
    entries = {}
    total = 0
    for record in _git(root, env, "ls-tree", "-zrl", head).split(b"\0"):
        if not record:
            continue
        meta, name = record.decode().split("\t", 1)
        mode, kind, oid, size = meta.split()
        if (kind != "blob" or mode not in ("100644", "100755") or int(size) > size_limit(name)
                or not re.fullmatch(r"[A-Za-z0-9_./-]+", name)
                or any(p.lower() in ("", ".", "..", ".git") or p.endswith(".") for p in name.split("/"))):
            raise ValueError("Unsupported Git entry")
        entries[name] = (oid, int(size), mode)
        total += int(size)
    if (total > 64_000_000 or len(entries) > 4096 or
            len({x.lower() for x in entries}) != len(entries)):
        raise ValueError("Unsupported tree size or ambiguous names")
    check_paths((mode, name) for name, (_, _, mode) in entries.items())
    manifest = _git(root, env, "show", head+":source-files.txt").decode().splitlines()
    permitted = set(manifest)
    if manifest != sorted(permitted) or permitted != entries.keys():
        raise ValueError("Manifest mismatch")
    prior = _history(root, env, head, entries)
    if {n for n in entries if n.lower().startswith(".github/workflows/")} != {WORKFLOW}:
        raise ValueError("Unexpected workflow set")
    revisions = [(oid, size) for oid, size, _ in entries.values()]
    blobs = {}
    for name, (_, blob) in zip(entries, _contents(root, env, revisions), strict=True):
        mode = entries[name][2]
        validate(name, mode, blob, permitted)
        blobs[name] = blob
    return head, blobs, prior


def _name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def lab_inventory(blobs):
    """Read the optional lab's literal pip declarations from Git without importing the lab."""
    tree = ast.parse(blobs.get(LAB_SOURCE, b""))
    pins = [n.value for n in tree.body if isinstance(n, ast.Assign)
            and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "PINS"]
    stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "PINS"
              and not isinstance(n.ctx, ast.Load)]
    if (len(pins) != 1 or len(stores) != 1 or not isinstance(pins[0], ast.Constant)
            or type(pins[0].value) is not str):
        raise ValueError("Missing or ambiguous lab inventory")
    result = {}
    for line in pins[0].value.splitlines():
        item = re.fullmatch(r"([A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*)==([0-9]+(?:\.[0-9]+)+) --hash=sha256:[a-f0-9]{64}", line)
        if not item or _name(item[1]) in result:
            raise ValueError("Review unexpected lab requirement")
        result[_name(item[1])] = item[2]
    if "dbos" not in result:
        raise ValueError("Missing DBOS package")
    return result


def _invoke(cmd, cwd, env, json_output=False, expected=None):
    try:
        result = subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE if json_output else subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=180)
        if result.returncode == FINDINGS:
            return "findings"
        if result.returncode != 0:
            return "failed"
        if json_output:
            report = json.loads(result.stdout)
            if type(report) is not dict or type(report.get("Results", [])) is not list:
                return "failed"
            inventory = None
            for result in report.get("Results", []):
                if type(result) is not dict:
                    return "failed"
                if result.get("Secrets") or result.get("Vulnerabilities"):
                    return "findings"
                target = result.get("Target")
                if (type(target) is not str or target.replace("\\", "/") != LAB_TARGET
                        or result.get("Class") != "lang-pkgs" or result.get("Type") != "pip"):
                    continue
                packages = result.get("Packages", [])
                if inventory is not None or type(packages) is not list:
                    return "failed"
                inventory = {}
                for package in packages:
                    if (type(package) is not dict or type(package.get("Name")) is not str
                            or type(package.get("Version")) is not str):
                        return "failed"
                    name = _name(package["Name"])
                    if name in inventory:
                        return "failed"
                    inventory[name] = package["Version"]
            if not expected or inventory != expected:
                return "no_dependency_inventory"
        return "passed"
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
        return "failed"


def _scan(root, env, tools, scratch, cache, head, blobs, checks, expected):
    if tools["gitleaks"]:
        # A temporary repo has no remotes, live journal, hooks or local scan overrides.
        bundle = scratch/"source.bundle"
        history = scratch/"history"
        _git(root, env, "bundle", "create", str(bundle), "HEAD")
        if _git(root, env, "bundle", "list-heads", str(bundle)).split() != [head.encode(), b"HEAD"]:
            raise ValueError("Branch moved during scan")
        _git(scratch, env, "init", "--template=", str(history))
        _git(history, env, "bundle", "unbundle", str(bundle))
        _git(history, env, "update-ref", "HEAD", head)
        checks["gitleaks"] = _invoke([tools["gitleaks"], "git", "--no-banner", "--redact=100",
                                      "--exit-code", str(FINDINGS), str(history)], scratch, env)
    if tools["trivy"]:
        if cache is None or str(cache).startswith(("//", "\\\\")) or not (cache/"db"/"trivy.db").is_file():
            checks["trivy"] = "cache_missing"
            return
        target = scratch/"source"
        for name, body in blobs.items():
            f = target/name
            f.parent.mkdir(exist_ok=True, parents=True)
            with f.open("xb") as out:
                out.write(body)
        # Scanner input only. Pip still uses the original hashed wheel constraints.
        inventory = target/LAB_TARGET
        inventory.parent.mkdir(parents=True, exist_ok=True)
        with inventory.open("x", encoding="ascii", newline="\n") as output:
            for name, version in sorted(expected.items()):
                output.write(f"{name}=={version}\n")
        checks["trivy"] = _invoke([tools["trivy"], "fs", "--offline-scan", "--skip-db-update",
                                    "--skip-java-db-update", "--skip-check-update", "--disable-telemetry",
                                    "--cache-dir", str(cache.resolve()), "--scanners", "vuln,secret",
                                    "--format", "json", "--list-all-pkgs", "--exit-code", str(FINDINGS),
                                    "--quiet", str(target)], scratch, env, json_output=True, expected=expected)


def assess(root=ROOT, *, scan=False, cache=None):
    """Return (exit code, aggregate report). Never run external scanners by default."""
    root = Path(root).resolve()
    tools = {k: _tool(k, root) for k in TOOLS}
    checks = {"source": "not_run", "workflow": "not_run", "history_patterns": "not_run"}
    checks.update({k: "not_run" if tools[k] else "missing" for k in ("gitleaks", "trivy")})
    report = dict(version=1, scope="committed_head_and_ancestry", scan_requested=scan,
                  installed={k: bool(v) for k, v in tools.items()}, checks=checks)
    if tools["git"] and (root/".git").exists():
        phase = "source"
        try:
            with tempfile.TemporaryDirectory() as td:
                scratch = Path(td)
                env = _environment(tools["git"], scratch)
                head, blobs, prior = inspect_source(root, env)
                expected = lab_inventory(blobs)
                report["dependency_scope"] = dict(optional_dbos_lab_pins=len(expected))
                checks["source"] = "passed"
                report.update(commit=head, tracked=len(blobs))
                phase = "workflow"
                report["pinned_actions"] = workflow_policy(blobs[WORKFLOW].decode())
                checks["workflow"] = "passed"
                phase = "history_patterns"
                report["history"] = _check_history(root, env, head, prior, blobs)
                checks[phase] = "passed"
                if scan:
                    phase = "isolation"
                    _scan(root, env, tools, scratch, cache, head, blobs, checks, expected)
        except (OSError, subprocess.SubprocessError, ValueError, SyntaxError, RecursionError):
            checks[phase] = "failed"
    else:
        checks["source"] = "checkout_or_git_missing"
    blocked = any(status in ("findings", "failed") for status in checks.values())
    complete = all(status == "passed" for status in checks.values())
    report["status"] = "blocked" if blocked else "passed" if complete else "incomplete"
    return (2 if blocked else 0 if complete else 1), report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scan", action="store_true", help="Run the available local scanners")
    p.add_argument("--trivy-cache", type=Path, help="Existing offline Trivy cache with db/trivy.db")
    args = p.parse_args()
    code, report = assess(scan=args.scan, cache=args.trivy_cache)
    print(json.dumps(report, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
