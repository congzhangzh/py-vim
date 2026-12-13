"""The change gutter's data: which lines are added, changed or removed. Owner: comp-io
(interfaces.v2.md §5: `changes(buffer) -> list[(first, last, kind)]`, 0-based inclusive lines of
the buffer, kind add|change|delete; a delete sits on the line above the removed ones, or 0).

Against what:
  - git HEAD, when the file is tracked there (`git show HEAD:./<name>`, read as bytes and
    decoded as io reads files, so CRLF in the work tree and LF in git compare equal);
  - else the file as io.files.load read it (as opened), so an agent's changes since you opened
    it show; a buffer load() never read, as the gutter first saw it; a file not on disk yet
    compares with one empty line.
Cheap enough for every frame: the result is cached per buffer and changedtick; git runs only
when HEAD may have moved (the stat signature of the repository's HEAD, logs/HEAD and index),
and the diff costs the changed region (io.linediff cuts the common head and tail). A buffer
of more than MAX_LINES lines gets no marks.
"""
from __future__ import annotations

import os
import subprocess
import time
import weakref

from py_vim.io import files, linediff

MAX_LINES = 200_000
REPO_RECHECK = 10.0              # seconds before a folder "not in git" is asked again
Mark = tuple[int, int, str]


class _Repo:
    __slots__ = ("gitdir", "checked")

    def __init__(self, gitdir: str | None, checked: float) -> None:
        self.gitdir, self.checked = gitdir, checked


_repos: dict[str, _Repo] = {}                           # folder -> its git dir (or None)
_heads: dict[str, tuple[tuple, list[str] | None]] = {}  # realpath -> (signature, HEAD's lines)
_opened: dict[int, tuple[object, list[str]]] = {}       # id(buffer) -> (ref, lines first seen)
_cache: dict[int, tuple[object, tuple, list[str], list[Mark]]] = {}   # ref, key, base, marks


def _git(args: list[str], cwd: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, timeout=5,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _repo(folder: str) -> str | None:
    now = time.monotonic()
    r = _repos.get(folder)
    if r is not None and (r.gitdir is not None or now - r.checked < REPO_RECHECK):
        return r.gitdir
    p = _git(["rev-parse", "--absolute-git-dir"], folder)
    gitdir = p.stdout.decode("utf-8", "replace").strip() if p and p.returncode == 0 else None
    _repos[folder] = _Repo(gitdir or None, now)
    return gitdir or None


def _signature(gitdir: str) -> tuple:
    sig = []
    for name in ("HEAD", os.path.join("logs", "HEAD"), "index"):
        try:
            st = os.stat(os.path.join(gitdir, name))
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    return tuple(sig)


def head_lines(path: str) -> list[str] | None:
    """The file's lines in git HEAD, or None (not in a repository, not tracked, no commit)."""
    real = os.path.realpath(path)
    folder = os.path.dirname(real)
    gitdir = _repo(folder)
    if gitdir is None:
        return None
    sig = _signature(gitdir)
    got = _heads.get(real)
    if got is not None and got[0] == sig:
        return got[1]
    p = _git(["show", f"HEAD:./{os.path.basename(real)}"], folder)
    lines = files.decode(p.stdout).lines if p is not None and p.returncode == 0 else None
    _heads[real] = (sig, lines)
    return lines


def _ref(buffer):
    try:
        return weakref.ref(buffer)
    except TypeError:                            # not weak-referable: compare by id only
        return None


def _alive(ref, buffer) -> bool:
    return ref is None or ref() is buffer


def _as_opened(buffer) -> list[str]:
    got = _opened.get(id(buffer))
    if got is not None and _alive(got[0], buffer):
        return got[1]
    lines = files.opened(buffer.path) if buffer.path else None
    if lines is None:
        if buffer.modified and buffer.path:
            try:
                with open(buffer.path, "rb") as f:
                    lines = files.decode(f.read()).lines
            except OSError:
                lines = [""]
        else:
            lines = list(buffer.lines)
    _opened[id(buffer)] = (_ref(buffer), lines)
    return lines


def base(buffer) -> list[str]:
    """What the buffer is compared with (see the module's docstring)."""
    if buffer.path:
        head = head_lines(buffer.path)
        if head is not None:
            _as_opened(buffer)                   # remember it too, should git go away
            return head
    return _as_opened(buffer)


def marks(ops: list[linediff.Op]) -> list[Mark]:
    out: list[Mark] = []
    for tag, i1, i2, j1, j2 in linediff.hunks(ops):
        if tag == "insert":
            out.append((j1, j2 - 1, "add"))
        elif tag == "delete":
            at = max(j1 - 1, 0)
            out.append((at, at, "delete"))
        else:
            n = min(i2 - i1, j2 - j1)
            out.append((j1, j1 + n - 1, "change"))
            if j2 - j1 > n:
                out.append((j1 + n, j2 - 1, "add"))
    return out


def changes(buffer) -> list[Mark]:
    """The change marks of a buffer (cached per changedtick and base)."""
    b = base(buffer)
    key = (getattr(buffer, "changedtick", 0), len(buffer.lines))
    got = _cache.get(id(buffer))
    if got is not None and got[1] == key and got[2] is b and _alive(got[0], buffer):
        return got[3]
    if len(buffer.lines) > MAX_LINES or len(b) > MAX_LINES:
        res: list[Mark] = []
    else:
        res = marks(linediff.opcodes(b, buffer.lines))
    _cache[id(buffer)] = (_ref(buffer), key, b, res)
    return res


def forget(buffer) -> None:
    """Drop what is kept for a buffer (the UI may call it when one is wiped)."""
    _opened.pop(id(buffer), None)
    _cache.pop(id(buffer), None)
