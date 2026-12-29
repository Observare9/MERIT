"""Offline source checks. Report locations and counts, never matching text."""
import argparse
import ast
from pathlib import Path
import re
import subprocess
import sys

# Conservative format checks, not proof that every credential is absent.
KEY = re.compile(rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|"
                 rb"(?:sk-(?:proj-|ant-|svcacct-)?|gh[pousr]_|github_pat_|AIza)[A-Za-z0-9_-]{24,}|"
                 rb"AKIA[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{24,}")


def audit(paths):
    root=Path(__file__).resolve().parent
    local={p.stem for p in paths if p.suffix in (".py",".pyw") and p.resolve().parent==root}
    local.update(p.parent.name for p in paths if p.name=="__init__.py" and p.resolve().parent.parent==root)
    imports=set()
    for path in paths:
        raw=path.read_bytes()
        if KEY.search(raw):
            raise ValueError("Credential-shaped data in "+path.name+". Review privately.")
        if path.suffix in (".py",".pyw"):
            tree=ast.parse(raw,filename=path.name)
            for node in ast.walk(tree):
                if isinstance(node,ast.Import):
                    imports.update(a.name.partition(".")[0] for a in node.names)
                elif isinstance(node,ast.ImportFrom) and node.module:
                    imports.add(node.module.partition(".")[0])
    unexpected=imports-sys.stdlib_module_names-local
    if unexpected:
        raise ValueError("Review new Python dependencies: "+", ".join(sorted(unexpected)))
    print("Release files checked for credential patterns and new Python imports.",flush=True)


def history():
    from check_index import ROOT
    if not (ROOT / ".git").exists():
        raise RuntimeError("No Git metadata in this project. History check unavailable.")
    if subprocess.check_output(["git","-C",str(ROOT),"rev-parse","--is-shallow-repository"]).strip()!=b"false":
        raise RuntimeError("Full history required.")
    matches=0
    with subprocess.Popen(["git","-C",str(ROOT),"log","--all","--no-ext-diff","--no-textconv",
                           "--format=%B","--patch","--no-color","--unified=0"],
                          stdout=subprocess.PIPE) as proc:
        for line in proc.stdout:
            matches+=int(bool(KEY.search(line)))
        if proc.wait():
            raise RuntimeError("History scan incomplete.")
    if matches:
        raise ValueError(f"Review {matches} possible credential lines in Git history privately.")
    print("No known credential patterns in available Git text history.")


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("--history",action="store_true")
    flags=args.parse_args()
    if flags.history:
        history()
    else:
        audit([p for folder in (Path("."),Path("sentinel")) for p in folder.glob("*.py*") if p.is_file()])
