"""Local Git worktrees for trusted MERIT checkouts. Never execute a worker or merge.

Run 'add task-name' from the primary checkout after committing reviewed sources.
Run 'status' for counts only. Worktrees share Git metadata and OS permissions.
They isolate edits, not credentials or processes. Retain and inspect failed adds.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

from check_index import ROOT, check_paths, validate


PREFIX = "merit-task/"
SLUG = re.compile("[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
DEVICE = re.compile("con|prn|aux|nul|com[0-9]|lpt[0-9]")


def task_name(name):
    if type(name) is not str or len(name) > 40 or not SLUG.fullmatch(name) or DEVICE.fullmatch(name):
        raise ValueError("Use a short lowercase task name beginning with a letter.")
    return name


def plain(path):
    if path.is_symlink() or path.is_junction() or path.resolve() != path.absolute():
        raise ValueError("Links and junctions are not allowed.")
    return path


def git(folder, *args, data=b""):
    # Ignore inherited alternate indexes, repositories, credentials and command overrides.
    env = {k:v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    cmd = ["git", "-C", str(folder), "-c", "core.hooksPath=" + os.devnull,
           "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false",
           "-c", "protocol.allow=never", *args]
    result = subprocess.run(cmd, env=env, input=data, capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError("Git refused the operation. Check the local checkout and reserved task name.")
    return result.stdout


def primary():
    root = plain(ROOT)
    if not plain(root / ".git").is_dir():
        raise ValueError("Start from the primary Git checkout.")
    plain(root / ".git" / "worktrees")
    if Path(git(root, "rev-parse", "--show-toplevel").decode().strip()) != root:
        raise ValueError("Unexpected checkout root.")
    keys = git(root, "config", "--local", "--includes", "--name-only", "--list").lower()
    if any(key.startswith(b"filter.") for key in keys.splitlines()):
        raise ValueError("Review local Git filters separately before using worktrees.")
    return root, plain(plain(root / "out") / "worktrees")


def reviewed_head(root):
    head = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    # A clean index makes HEAD and the staged manifest the same source snapshot.
    git(root, "diff", "--cached", "--quiet", "--no-ext-diff", "--no-textconv", head)
    if git(root, "status", "--porcelain=v1", "-z", "--untracked-files=normal"):
        raise ValueError("Commit the reviewed source before starting a worker.")
    records = git(root, "ls-tree", "-rlz", head).rstrip(b"\0").split(b"\0")
    entries = []
    size = 0
    for record in records:
        meta, name = record.split(b"\t", 1)
        mode, kind, oid, length = meta.split()
        if kind != b"blob" or mode not in (b"100644", b"100755") or int(length) > 2_000_000:
            raise ValueError("Unsupported tree entry.")
        size += int(length)
        if size > 32_000_000:
            raise ValueError("Review large source trees separately.")
        entries.append((name.decode(), mode.decode(), oid, int(length)))
    check_paths((mode, name) for name, mode, _, _ in entries)
    names = {name for name, _, _, _ in entries}
    if "source-files.txt" not in names:
        raise ValueError("Missing source manifest.")
    manifest = git(root, "show", head + ":source-files.txt").decode().splitlines()
    if manifest != sorted(names):
        raise ValueError("Committed paths do not match the sorted source manifest.")
    # Use the primary process's validator without running code from a worker.
    raw = git(root, "cat-file", "--batch", data=b"".join(x[2]+b"\n" for x in entries))
    pos = 0
    for name, mode, oid, length in entries:
        end = raw.index(b"\n", pos)
        if raw[pos:end].split() != [oid, b"blob", str(length).encode()]:
            raise ValueError("Git object mismatch.")
        pos = end + 1
        validate(name, mode, raw[pos:pos+length], names)
        pos += length + 1
    if pos != len(raw):
        raise ValueError("Unexpected Git object stream.")
    return head


def registered(root, base):
    entries = git(root, "worktree", "list", "--porcelain", "-z").split(b"\0\0")
    for entry in entries:
        fields = entry.split(b"\0")
        if not fields[0].startswith(b"worktree "):
            continue
        path = Path(os.fsdecode(fields[0][9:]))
        if path.parent != base:
            continue
        name = task_name(path.name)
        if ("branch refs/heads/" + PREFIX + name).encode() not in fields:
            raise ValueError("An isolated worktree has changed branches. Inspect it locally.")
        marker = plain(plain(path) / ".git")
        if not marker.is_file() or marker.stat().st_size > 4096:
            raise ValueError("Missing worktree metadata.")
        line = marker.read_text(encoding="utf-8").strip()
        admin = Path(line.removeprefix("gitdir: "))
        if (not line.startswith("gitdir: ") or admin.parent != root / ".git" / "worktrees"
                or not plain(admin).is_dir()):
            raise ValueError("Worktree metadata is outside the primary checkout.")
        if git(path, "symbolic-ref", "HEAD").strip() != ("refs/heads/" + PREFIX + name).encode():
            raise ValueError("Unexpected task branch.")
        yield path


def add(name):
    task_name(name)
    root, base = primary()
    target = plain(base / name)
    branch = PREFIX + name
    if target.exists() or git(root, "for-each-ref", "--format=%(refname)", "refs/heads/" + branch):
        raise ValueError("Task name is already in use.")
    head = reviewed_head(root)
    git(root, "check-ignore", "-q", "--", "out/worktrees/" + name + "/")
    for parent in (base.parent, base):
        parent.mkdir(exist_ok=True)
        plain(parent)
    target.mkdir()  # Exclusive reservation. Never adopt an existing directory.
    plain(target)
    git(root, "worktree", "add", "--no-track", "-b", branch, str(target), head)
    if target not in set(registered(root, base)) or git(target, "rev-parse", "HEAD").decode().strip() != head:
        raise ValueError("Review incomplete worktree creation locally.")
    if git(target, "status", "--porcelain=v1", "-z", "--untracked-files=normal"):
        raise ValueError("Unexpected differences in new worktree. Inspect locally.")
    return dict(task=name, branch=branch, base=head, folder="out/worktrees/" + name)


def status():
    root, base = primary()
    current = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    tasks = []
    for path in sorted(registered(root, base)):
        behind, ahead = git(path, "rev-list", "--left-right", "--count", current + "...HEAD").split()
        flags = git(path, "status", "--porcelain=v1", "-z", "--no-renames",
                    "--untracked-files=all").rstrip(b"\0").split(b"\0")
        flags = [f[:2] for f in flags if f]
        # Relative to the fork point. Excludes untracked content, filenames and raw diffs.
        fork = git(path, "merge-base", current, "HEAD").decode().strip()
        changes = git(path, "diff", "--numstat", "-z", "--no-ext-diff", "--no-textconv",
                      "--no-renames", fork, "--").split(b"\0")
        added = removed = files = binary = 0
        for change in filter(None, changes):
            a, b, _ = change.split(b"\t", 2)
            files += 1
            if a == b"-":
                binary += 1
            else:
                added += int(a)
                removed += int(b)
        tasks.append(dict(task=path.name, ahead=int(ahead), behind=int(behind),
                          staged=sum(f[0:1] not in (b" ", b"?") for f in flags),
                          unstaged=sum(f[1:2] not in (b" ", b"?") for f in flags),
                          untracked=sum(f == b"??" for f in flags),
                          conflicts=sum(f in (b"DD", b"AU", b"UD", b"UA", b"DU", b"AA", b"UU") for f in flags),
                          files=files, added=added, removed=removed, binary=binary))
    return tasks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Show local change counts.").set_defaults(name=None)
    commands.add_parser("add", help="Create one branch and worktree.").add_argument("name")
    args = parser.parse_args()
    try:
        print(json.dumps(status() if args.command == "status" else add(args.name), indent=2))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        parser.exit(2, "Worktree operation refused. Check primary checkout, source manifest, "
                    "staged content, task name and path. Inspect any partial worktree manually.\n")


if __name__ == "__main__":
    main()
