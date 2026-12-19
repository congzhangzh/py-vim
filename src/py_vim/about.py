"""What this py-vim is and who made it: the version line, the motto (dim in the bottom bar when it
fits whole) and the slogan (top right of the overview, Help and About; a setting turns it off).
The family's way, from py-screen's about.py @ its 2026-12 main.

The version and commit are this running code's:
- a release (wheel or bundle): the version in the package metadata, the commit in _build.py
  (release.yml writes it): `20261214.1 · 1a2b3c4`;
- a git install (`uv tool install git+ssh://...`): _build.py written at build time by setup.py,
  VERSION = the tag when the commit is a tag, else empty: `20261214.1 · 1a2b3c4` or `dev · 1a2b3c4`;
- a checkout (editable install, worktree): asks git: `dev · 1a2b3c4` (+ `, changed`).
Read once per process.
"""
from __future__ import annotations

import functools
import importlib.metadata
import subprocess
from pathlib import Path

MOTTO = "many agent teams, one plain page"   # the PO's proposal (2026-12-13); Boss Cong may change it
SLOGAN = f"{MOTTO} · by CZ, an engineer for engineers, near the magnet"


def _git(repo: Path, *args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


@functools.cache
def version() -> str:
    repo = Path(__file__).resolve().parents[2]
    if (repo / ".git").exists() and (repo / "pyproject.toml").exists():   # a checkout
        sha = _git(repo, "rev-parse", "--short=7", "HEAD")
        if sha:
            dirty = bool(_git(repo, "status", "--porcelain", "--untracked-files=no"))
            tag = "" if dirty else _git(repo, "describe", "--tags", "--exact-match", "HEAD")
            return f"{tag or 'dev'} · {sha}" + (", changed" if dirty else "")
        return "dev"
    try:
        from py_vim._build import COMMIT
    except ImportError:
        COMMIT = ""
    try:
        from py_vim._build import VERSION as v      # a git install: the tag, or "" = dev
        v = v or "dev"
    except ImportError:
        try:
            v = importlib.metadata.version("py-editor-vim")
        except importlib.metadata.PackageNotFoundError:
            v = "dev"
    return f"{v} · {COMMIT[:7]}" if COMMIT else v


def line() -> str:
    """For beside a "py-vim …" title: the version and the slogan."""
    return f"{version()} — {SLOGAN}"
