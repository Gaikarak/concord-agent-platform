"""Verify or update the vendored component snapshots.

    python scripts/components.py verify    # every vendored file must equal upstream at the pinned commit
    python scripts/components.py update    # move every pin to the current head of main and re-copy the files

`verify` downloads each pinned commit from GitHub (public repositories, no token needed) and compares the files that
are vendored under src/<package>. CI runs it, so a hand edit to a vendored package, or a lock entry that does not
match the files, fails the build. `update` is the only supported way to change a vendored package.
"""

from __future__ import annotations

import io
import json
import os
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "components.lock.json"
SRC = ROOT / "src"


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "concord-components"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and "api.github.com" in url:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def head_commit(repo: str) -> str:
    return json.loads(_get(f"https://api.github.com/repos/{repo}/commits/main"))["sha"]


def upstream_files(repo: str, commit: str, package: str) -> dict[str, bytes]:
    """Files of <package>/ at <commit>, keyed by path relative to the package."""
    z = zipfile.ZipFile(io.BytesIO(_get(f"https://codeload.github.com/{repo}/zip/{commit}")))
    prefix = f"{repo.split('/')[1]}-{commit}/{package}/"
    return {
        n[len(prefix) :]: z.read(n)
        for n in z.namelist()
        if n.startswith(prefix) and not n.endswith("/") and "__pycache__" not in n
    }


def _norm(b: bytes) -> bytes:
    return b.replace(b"\r\n", b"\n")  # checkout line endings differ by platform, content does not


def local_files(package: str) -> dict[str, bytes]:
    base = SRC / package
    return {
        p.relative_to(base).as_posix(): p.read_bytes()
        for p in base.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }


def verify() -> int:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    bad = 0
    for c in lock["components"]:
        up = upstream_files(c["repo"], c["commit"], c["package"])
        mine = local_files(c["package"])
        problems = [
            f"{c['package']}/{name}: {'not in upstream' if name not in up else 'differs from upstream'}"
            for name, data in sorted(mine.items())
            if name not in up or _norm(up[name]) != _norm(data)
        ]
        status = "ok" if not problems else "MISMATCH"
        print(f"{status:9} {c['package']:10} {len(mine):3} files  {c['repo']}@{c['commit'][:7]}")
        for p in problems:
            print("          " + p)
        bad += bool(problems)
    return 1 if bad else 0


def update() -> int:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for c in lock["components"]:
        new = head_commit(c["repo"])
        mine = local_files(c["package"])  # only the files this platform vendors are refreshed
        up = upstream_files(c["repo"], new, c["package"])
        missing = [n for n in mine if n not in up]
        if missing:
            print(f"{c['package']}: upstream no longer has {missing}; resolve by hand", file=sys.stderr)
            return 1
        for name in mine:
            (SRC / c["package"] / name).write_bytes(up[name])
        print(f"{c['package']:10} {c['commit'][:7]} -> {new[:7]}  ({len(mine)} files)")
        c["commit"] = new
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "verify"
    sys.exit({"verify": verify, "update": update}[cmd]())
