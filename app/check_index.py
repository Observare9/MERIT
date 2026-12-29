"""Check the complete Git index, including staged additions outside the release."""
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys
from release_checks import KEY


APP = Path(__file__).resolve().parent
ROOT = APP.parent if APP.name == "app" else APP


def app_manifest(folder):
    """Return app-relative paths in a checkout or an exported lab directory."""
    if folder.name == "app":
        source = (folder.parent / "source-files.txt").read_text("utf8").splitlines()
        if source != sorted(set(source)):
            raise ValueError("Expected a sorted source inventory without duplicates")
        return [name[4:] for name in source if name.startswith("app/")]
    return (folder / "source-files.txt").read_text("utf8").splitlines()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


COMPONENT = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_.-]*")
DEVICE = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", re.I)
FORBIDDEN = frozenset("""
    .git .gitmodules .venv .cache __pycache__ .pytest_cache node_modules
    data private exports backups imports logs out artifacts sessions userdata
""".split())

# Review the visible contents, remove metadata and inspect the final bytes
# before adding a pin. Keep the current SHA-256 first. Older pins at the same
# path are accepted only when checking ancestry, never for a staged update.
REVIEWED_MEDIA = {
    "docs/open-floor.png": ("74668296a22ffea1bef2c128c9a6b69800eb0a75a842afa93b354db51abc9fd0",),
    "docs/open-floor.mp4": ("041cd5137e19df882763a1f2427e711dfd6039ec9200e76582ba4aac7e86018d",),
    "docs/desktop.png": ("0872205a97b52a4e113ccd609a29b953ff1726e92983dfedb1effcad0620dadf", "de3dce3b9f152bd95f039233c34e615b5876cde6fb7cb860c5299bcda3851844",),
    "docs/discussion.gif": ("15157c5e1c4a2c8efd751dff250b79748eb25c751ef101e5fd9a73d108c572f3",),
}


def size_limit(name):
    # Only the reviewed two-minute recording exceeds the source limit.
    if name == "docs/open-floor.mp4":
        return 3_072_405
    return 1_999_999 if name in REVIEWED_MEDIA else 2_000_000


def check_paths(entries):
    """Check exact Git spellings before any filesystem normalization."""
    prefixes = {}
    for mode, name in entries:
        if mode not in ("100644", "100755") or len(name) > 200:
            raise ValueError("Unsupported file mode or path length")
        parts = name.split("/")
        for i, part in enumerate(parts, 1):
            if (not COMPONENT.fullmatch(part) or part.endswith(".") or DEVICE.fullmatch(part)
                    or part.lower() in FORBIDDEN or part.lower().startswith(".env")):
                raise ValueError("Nonportable or reserved path component")
            key = "/".join(parts[:i]).lower()
            leaf = i == len(parts)
            prior = prefixes.get(key)
            if prior and (prior != (part, leaf) or leaf):
                raise ValueError("Duplicate, case collision or file/directory conflict")
            prefixes[key] = part, leaf


def validate(name, mode, blob, permitted, *, historical=False):
    check_paths([(mode, name)])
    if name not in permitted or mode not in ("100644","100755"):
        raise ValueError("Unlisted path or unsupported mode")
    if len(blob) > size_limit(name):
        raise ValueError("Oversized source")
    if KEY.search(blob) or re.search(rb"(?i)(?:-----BEGIN [A-Z ]*PRIVATE KEY|(?:\b(?:password|secret|api_key|token)\s*[:=]\s*['" + b'"]' + rb"[\w-]{16,})|[A-Z]:[\\/]Users[\\/][^\\/\s]+[\\/])", blob):
        raise ValueError("Review sensitive pattern privately")
    if name in REVIEWED_MEDIA:
        pins = REVIEWED_MEDIA[name]
        # Pin the entire payload, including metadata and any trailing bytes.
        start, end = {
            ".png": (b"\x89PNG\r\n\x1a\n", b"\0\0\0\0IEND\xaeB\x60\x82"),
            ".gif": (b"GIF89a", b";"),
            ".mp4": (b"\0\0\0 ftypisom", b""),  # No fixed MP4 footer.
        }[Path(name).suffix]
        if (mode != "100644"
                or not blob.startswith(start) or not blob.endswith(end)
                or sha256(blob).hexdigest() not in (pins if historical else pins[:1])):
            raise ValueError("Media requires exact path, non-executable mode and reviewed bytes")
        return
    p = Path(name)
    if (p.is_absolute() or p.drive or "\\" in name or ":" in name
            or any(part.lower() in {"..","data","private","exports","backups","imports","logs","out","artifacts","node_modules"}
                   or part.lower().startswith(".env") for part in p.parts)
            or name not in {".gitignore",".gitattributes",".editorconfig",".vscode/tasks.json","app/.vscode/tasks.json","app/.gitignore","source-files.txt"}
            and p.suffix.lower() not in {".md",".py",".pyw",".cs",".command",".cmd",".js",".ts",".css",".html",
                                         ".hpp",".cpp",".svg",".webmanifest",".yml"}):
        raise ValueError("Runtime, private or unsupported path")
    blob.decode("utf-8")
    if b"\0" in blob:
        raise ValueError("Binary payload")


def main():
    if Path(git("rev-parse","--show-toplevel").decode().strip()).resolve()!=ROOT:
        raise ValueError("Run inside the MERIT repository")
    manifest=git("show",":source-files.txt").decode().splitlines()
    if manifest != sorted(set(manifest)):
        raise ValueError("Source inventory must be sorted and unique")
    permitted=set(manifest)
    records=git("ls-files","-s","-z").decode().strip("\0").split("\0")
    entries = [(r.split(" ", 1)[0], r.split("\t", 1)[1]) for r in records]
    check_paths(entries)
    indexed=set()
    failures=[]
    # Read the staged objects in one process. Working copies can differ.
    with subprocess.Popen(["git","cat-file","--batch"],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        for record in records:
            meta,name=record.split("\t",1)
            mode,oid,stage=meta.split()
            indexed.add(name)
            if stage != "0":
                raise ValueError("Resolve index conflicts first")
            proc.stdin.write(oid.encode()+b"\n")
            proc.stdin.flush()
            header=proc.stdout.readline().split()
            if len(header)!=3 or header[:2]!=[oid.encode(), b"blob"] or int(header[2]) > size_limit(name):
                raise ValueError("Resolve index conflicts first")
            blob=proc.stdout.read(int(header[2]))
            if len(blob)!=int(header[2]) or proc.stdout.read(1)!=b"\n":
                raise ValueError("Object read failed")
            try:
                validate(name,mode,blob,permitted)
            except ValueError as e:
                failures.append(name+" ("+str(e)+")")
        proc.stdin.close()
        if proc.wait():
            raise ValueError("Git read incomplete")
    if permitted!=indexed or failures:
        raise ValueError("Review the source manifest and staged files: "+", ".join(failures+sorted(permitted-indexed)))
    print(f"Reviewed {len(indexed)} staged sources. No blocked paths or recognized credentials.")


if __name__=="__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(str(error))
