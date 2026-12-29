"""Collect public GitHub metadata and a commit-pinned inventory without running repository code."""
from __future__ import annotations

import http.client
import json
import re
from datetime import datetime, timezone
from urllib.parse import quote


_HOST = "api.github.com"
_PART = re.compile(r"[A-Za-z0-9._-]{1,100}")
_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
_SECRET = re.compile(r"(?:github_pat_|gh[pousr]_|sk-)[\w-]{12,}", re.I)
_CONFIG = {
    "pyproject.toml", "requirements.txt", "package.json", "package-lock.json",
    "yarn.lock", "uv.lock", "pnpm-lock.yaml", "cargo.toml", "go.mod", "dockerfile",
    "makefile", "setup.py", "setup.sh", "install.sh", "setup", "agents.md",
    ".gitmodules", "plugin.json", "mcp.json", ".mcp.json", "action.yml", "action.yaml",
}


def _valid_part(s):
    return bool(_PART.fullmatch(s)) and s not in {".", ".."} and not s.endswith(".")


def _parse(value):
    error = "Use owner/repo or https://github.com/owner/repo/tree/main/folder."
    if not isinstance(value, str) or len(value) > 440 or _SECRET.search(value):
        raise ValueError(error)
    parts = value.removeprefix("https://github.com/").removesuffix("/").split("/")
    if (len(parts) < 2 or len(parts) > 18 or not _OWNER.fullmatch(parts[0])
            or "--" in parts[0] or not all(_valid_part(p) for p in parts[1:])):
        raise ValueError(error)
    if len(parts) != 2 and (len(parts) < 4 or parts[2] != "tree" or ".." in parts[3]
                            or parts[3].startswith(".") or parts[3].endswith(".lock")):
        raise ValueError(error)
    return "/".join(parts[:2]), parts[3] if len(parts) >= 4 else "", "/".join(parts[4:])


def _get(path, limit=512_000):
    # HTTPSConnection never follows redirects or reads .netrc, cookies or proxy credentials.
    conn = http.client.HTTPSConnection(_HOST, timeout=8)
    try:
        conn.request("GET", path, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "MERIT-public-research/1.0",
        })
        response = conn.getresponse()
        status = response.status
        if status in (403, 429):
            raise ValueError("GitHub denied access or rate-limited this request. Try later.")
        if status in (404, 409, 422):
            raise ValueError("Public repository or revision unavailable. Check the path and ref.")
        if 300 <= status < 400:
            raise ValueError("GitHub redirected this repository. Enter its current public name.")
        if status != 200:
            raise ValueError(f"GitHub returned HTTP {status}. Try again later.")
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("The GitHub response exceeds the local size limit.")
        return json.loads(data.decode("utf-8"))
    except (OSError, http.client.HTTPException):
        raise ValueError("GitHub is unreachable. Check network access and try again.") from None
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("GitHub returned invalid JSON.") from None
    finally:
        conn.close()


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("GitHub did not provide a valid revision.")
    return value


def _inventory(tree, folder):
    prefix = folder + "/" if folder else ""
    seen_scope = not folder
    files, workflows, configs, skills = [], [], [], []
    if not isinstance(tree["tree"], list) or type(tree["truncated"]) is not bool:
        raise ValueError("Malformed GitHub file inventory.")
    for row in tree["tree"]:
        path = row["path"]
        if not isinstance(path, str):
            raise ValueError("Malformed GitHub file path.")
        if row["type"] == "tree" and path == folder:
            seen_scope = True
        # Only index regular files. Links and submodules are never followed.
        if row["type"] != "blob" or row["mode"] not in {"100644", "100755"}:
            continue
        if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path, re.I):
            workflows.append(path)
        if not path.startswith(prefix):
            continue
        seen_scope = True
        files.append(path)
        name = path.split("/")[-1].lower()
        if name in _CONFIG:
            configs.append(path)
        if name == "skill.md":
            skills.append(path)
    if not seen_scope:
        raise ValueError("Directory not found in the returned tree. Check the ref and path.")
    return files, workflows, configs, skills


def _pick(paths):
    return sorted((s for s in paths if len(s) <= 210 and not _SECRET.search(s)
                   and all(_valid_part(p) for p in s.split("/"))),
                  key=lambda s: (s.count("/"), len(s), s))


def inspect_repo(repo: str) -> dict:
    """Inspect owner/repo or owner/repo/tree/<single-segment-ref>/<folder>."""
    name, ref, scope = _parse(repo)
    base = "/repos/" + name
    try:
        meta = _get(base)
        if meta["private"] is not False or meta["full_name"].lower() != name.lower():
            raise ValueError("Only matching public repositories are accepted.")
        query = "?per_page=1" + ("&sha=" + quote(ref, safe="") if ref else "")
        heads = _get(base + "/commits" + query)
        if not isinstance(heads, list) or not heads:
            raise ValueError("No public commit found for this ref.")
        sha = _sha(heads[0]["sha"])
        if re.fullmatch(r"[A-Fa-f0-9]{40}", ref) and sha != ref.lower():
            raise ValueError("Returned revision does not match the requested commit.")
        tree_sha = _sha(heads[0]["commit"]["tree"]["sha"])
        tree = _get(f"{base}/git/trees/{tree_sha}?recursive=1", limit=7_000_000)
        if _sha(tree["sha"]) != tree_sha:
            raise ValueError("GitHub tree did not match the pinned commit.")
        files, workflows, configs, skills = _inventory(tree, scope)
        license_id = (meta.get("license") or {}).get("spdx_id")
        if (not isinstance(license_id, str) or license_id == "NOASSERTION"
                or not re.fullmatch(r"[A-Za-z0-9.+-]{1,64}", license_id)):
            license_id = "unknown"
        state = meta.get("archived")
        archive = ("yes" if state else "no") if type(state) is bool else "unknown"
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ValueError("GitHub returned incomplete repository metadata.") from None

    home = "https://github.com/" + name
    url = home + "/commit/" + sha
    pinned = home + "/tree/" + sha + ("/" + scope if scope else "")
    checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
    coverage = "partial (GitHub truncated the tree)" if tree["truncated"] else "returned tree"
    lines = [
        f"GitHub · {name} · {checked}",
        "Untrusted repository data. File names show presence only. Contents and behavior unverified.",
        f"Current repository metadata · SPDX {license_id} · archived {archive}",
        f"https://{_HOST}{base}",
        f"Revision · {url}",
        f"Scope · {pinned}",
        f"Inventory ({coverage}) · {len(files)} regular files in scope · {len(skills)} SKILL.md",
        f"{len(configs)} recognized configs in scope · {len(workflows)} repository workflow files",
        "Selected paths at this revision",
    ]
    docs = [p for p in files if p.split("/")[-1].lower().startswith(("readme", "license", "security."))]
    for paths, count in ((docs, 3), (workflows, 2), (configs, 4), (skills, 3)):
        for path in _pick(paths)[:count]:
            link = f"{home}/blob/{sha}/{path}"
            if len("\n".join(lines)) + len(link) + 1 < 3500:
                lines.append(link)
    if lines[-1] == "Selected paths at this revision":
        lines[-1] = "No eligible source links selected from the returned inventory."
    return {"repo": name, "sha": sha, "url": url, "scope": scope, "text": "\n".join(lines),
            "archived": state if type(state) is bool else None, "license": license_id,
            "truncated": tree["truncated"], "files": len(files), "workflows": len(workflows),
            "skills": len(skills), "configs": len(configs), "checked_at": checked}
