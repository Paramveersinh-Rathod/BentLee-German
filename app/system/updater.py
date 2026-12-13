"""In-app updates from GitHub Releases.

Release tags look like v0.2.0. The update:
1. backs up the database,
2. installs the release's code into APP_DIR (git checkout if this is a git
   clone, otherwise the release zip),
3. installs any new Python packages,
4. restarts; database migrations run automatically on start.
User data in DATA_DIR is never touched.
"""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import httpx

from ..core import config, db

# Paths inside APP_DIR that an update must never overwrite or delete.
PROTECTED = {".git", ".venv", "venv", "__pycache__"}
# Folders fully owned by the app: files a new release no longer contains are deleted.
MANAGED_DIRS = ("app", "tests", "evals", "docs")
# Files removed or moved by past releases (cleaned up on start, e.g. after unzipping over an old copy).
OBSOLETE_FILES = [
    # v0.3.1 restructure
    "app/config.py", "app/db.py", "app/gemini.py", "app/prompts.py", "app/memory.py",
    "app/scenarios.py", "app/tts.py", "app/updater.py", "app/static/app.js",
]


class UpdateError(RuntimeError):
    pass


def parse_version(tag: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", tag or "")
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def is_newer(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def _headers(token: str) -> dict:
    h = {"Accept": "application/vnd.github+json", "User-Agent": "german-voice-tutor"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def check(repo: str, token: str = "", http=None) -> dict:
    current = config.version()
    if not repo:
        return {"current": current, "configured": False, "update_available": False}
    http = http or httpx.Client(timeout=15, follow_redirects=True)
    resp = http.get(f"https://api.github.com/repos/{repo}/releases/latest", headers=_headers(token))
    if resp.status_code == 404:
        return {"current": current, "configured": True, "update_available": False,
                "message": "No releases yet (or the repo is private and needs a token)."}
    if resp.status_code >= 400:
        raise UpdateError(f"GitHub returned {resp.status_code}: {resp.text[:200]}")
    rel = resp.json()
    latest = rel.get("tag_name", "")
    return {
        "current": current,
        "configured": True,
        "latest": latest,
        "name": rel.get("name") or latest,
        "notes": rel.get("body") or "",
        "zip_url": rel.get("zipball_url"),
        "update_available": is_newer(latest, current),
    }


def apply(repo: str, token: str = "", http=None) -> dict:
    info = check(repo, token, http=http)
    if not info.get("update_available"):
        raise UpdateError("Already on the latest version.")
    backup_path = db.backup(f"before-{info['latest']}")

    if (config.APP_DIR / ".git").exists() and shutil.which("git"):
        _git_update(info["latest"])
        method = "git"
    else:
        _zip_update(info["zip_url"], token, http=http)
        method = "zip"

    _pip_install()
    return {"updated_to": info["latest"], "method": method, "backup": backup_path}


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, cwd=config.APP_DIR, capture_output=True, text=True)
    if proc.returncode != 0:
        raise UpdateError(f"{' '.join(cmd[:3])} failed: {(proc.stderr or proc.stdout)[-400:]}")


def _git_update(tag: str) -> None:
    _run(["git", "fetch", "--tags", "--force", "origin"])
    _run(["git", "checkout", "--force", f"tags/{tag}"])


def _zip_update(zip_url: str, token: str, http=None) -> None:
    if not zip_url:
        raise UpdateError("Release has no download link.")
    http = http or httpx.Client(timeout=120, follow_redirects=True)
    resp = http.get(zip_url, headers=_headers(token))
    if resp.status_code >= 400:
        raise UpdateError(f"Download failed ({resp.status_code}).")
    install_zip(resp.content, config.APP_DIR)


def install_zip(data: bytes, target: Path) -> None:
    """Extract a GitHub zipball over target, skipping protected paths."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for member in zf.namelist():
                resolved = (tmp_path / member).resolve()
                if not str(resolved).startswith(str(tmp_path.resolve())):
                    raise UpdateError("Unsafe path in update archive.")
            zf.extractall(tmp_path)
        roots = [p for p in tmp_path.iterdir() if p.is_dir()]
        src = roots[0] if len(roots) == 1 else tmp_path  # GitHub wraps files in one folder
        if not (src / "VERSION").exists() or not (src / "app").is_dir():
            raise UpdateError("Update archive does not look like this app.")
        for item in src.iterdir():
            if item.name in PROTECTED:
                continue
            dest = target / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns(*PROTECTED))
            else:
                shutil.copy2(item, dest)
        _delete_removed(src, target)


def _delete_removed(src: Path, target: Path) -> None:
    """Delete files in managed folders that the new release no longer has."""
    for folder in MANAGED_DIRS:
        root = target / folder
        if not root.is_dir() or not (src / folder).is_dir():
            continue
        for path in sorted(root.rglob("*"), reverse=True):
            rel = path.relative_to(target)
            if any(part in PROTECTED for part in rel.parts):
                continue
            if path.is_file() and not (src / rel).exists():
                path.unlink()
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()


def remove_obsolete_files(target: Path | None = None) -> list[str]:
    """Remove files that old releases left behind. Safe to call on every start."""
    target = target or config.APP_DIR
    removed = []
    for rel in OBSOLETE_FILES:
        path = target / rel
        if path.is_file():
            try:
                path.unlink()
                removed.append(rel)
            except OSError:
                pass
    return removed


def _pip_install() -> None:
    req = config.APP_DIR / "requirements.txt"
    if req.exists():
        _run([sys.executable, "-m", "pip", "install", "-q", "-r", str(req)])
