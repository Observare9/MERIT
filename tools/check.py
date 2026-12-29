"""Check the reviewed index locally. Add --history on a clean commit."""
import argparse
import posixpath
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
sys.path.insert(0, str(APP))
import check_index
import preflight


def links(path, text, files):
    for dest in re.findall(r"\]\(([^)\n]+)\)", text):
        if dest.startswith(("https://", "#")):
            continue
        relative = dest.split("#")[0].removesuffix("?raw=true")
        target = posixpath.normpath(posixpath.join(posixpath.dirname(path), relative))
        if target not in files:
            raise ValueError(f"Broken or untracked link in {path} to {dest}")


def check_tree(history):
    if check_index.git("ls-files", "--others", "--exclude-standard", "-z"):
        raise ValueError("Review untracked files with git status before proceeding")
    if check_index.git("diff", "--no-ext-diff", "--no-textconv", "--name-only", "-z"):
        raise ValueError("Unstaged changes would make the tests differ from the index")
    if history and check_index.git("diff", "--cached", "--name-only", "-z", "HEAD"):
        raise ValueError("Commit staged changes before checking history")


def run(*args, cwd=ROOT):
    subprocess.run([sys.executable, "-I", "-B", *args], cwd=cwd, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", action="store_true", help="check the current commit and its ancestry")
    parser.add_argument("--full", action="store_true", help="run the Windows desktop and release batch")
    opts = parser.parse_args()
    check_tree(opts.history)
    check_index.main()
    files = set(check_index.git("show", ":source-files.txt").decode().splitlines())
    for path in sorted(files):
        if path.endswith(".md") and not path.startswith("app/"):
            links(path, check_index.git("show", ":"+path).decode(), files)
    preflight.workflow_policy(check_index.git("show", ":"+preflight.WORKFLOW).decode())
    if opts.history:
        _, result = preflight.assess(ROOT)
        statuses = result["checks"]
        print("Committed checks", statuses, flush=True)
        if any(statuses[k] != "passed" for k in ("source", "workflow", "history_patterns")):
            raise ValueError("Inspect the full committed checkout with app/preflight.py")
        if result["commit"] != check_index.git("rev-parse", "HEAD").decode().strip():
            raise ValueError("HEAD moved during inspection")
        print("Reviewed", result["commit"], flush=True)
    run("tools/test_repository.py")
    run("tools/test_demo.py")
    run("tools/test_conversations.py")
    run("tools/test_bench.py")
    if opts.full:
        subprocess.run([sys.executable, "-B", "build_icons.py"], cwd=APP, check=True)
        run("tools/test_replay_ui.py")
        run("experiments/os_launch.py", "--check", cwd=APP)
        run("experiments/batch_checks.py", "--release", cwd=APP)
    check_tree(opts.history)
    print("Local checks passed. Dedicated scans and live experiments are separate.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc))
