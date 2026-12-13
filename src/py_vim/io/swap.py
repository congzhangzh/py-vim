"""Swap files: a crash never loses work. Owner: comp-io.

    keeper = Keeper(editor)      # once; sets editor.swap (the engine routes swap.* actions)
    keeper.poll()                # every UI turn (cheap): writes what changed, finds old swaps
    keeper.close()               # on a clean exit: removes this session's swap files
    keeper.found(buffer)         # a crashed session's work for this buffer, or None
    keeper.act("swap.recover")   # take it into the buffer (then :w), or "swap.discard"

While a buffer has unsaved changes its text is written, at most every INTERVAL seconds, to a
swap file; it is removed once the buffer is saved (unmodified) or closed. The swap files live
in one folder of the user's (PY_VIM_STATE_DIR, else $XDG_STATE_HOME/py-vim/swap, else
~/.local/state/py-vim/swap; on Windows %LOCALAPPDATA%\\py-vim\\swap; on macOS
~/Library/Application Support/py-vim/swap), never beside the file: an agent's `git status`
stays clean (a difference from Vim's `.name.swp`, docs/differences.md). The name is the
file's full path made safe, plus a hash.

A swap file is one JSON object: {"v": 1, "path", "pid", "time", "encoding", "bom", "eol",
"lines"}, written atomically (temp + fsync + rename). Opening a file whose swap belongs to a
process that is gone offers its work (a message; `swap.recover` / `swap.discard`); one whose
process still runs is another py-vim editing the same file (a warning, nothing touched).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass

from py_vim.io import linediff
from py_vim.io.follow import buffers, say

INTERVAL = 2.0                    # seconds between writes of a changing buffer
MAX_LINES = 200_000               # a bigger buffer gets no swap (said once)
SUFFIX = ".pvswp"


def swap_dir(create: bool = False) -> str:
    d = os.environ.get("PY_VIM_STATE_DIR")
    if d:
        d = os.path.join(d, "swap")
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"),
                                                              "AppData", "Local")
        d = os.path.join(base, "py-vim", "swap")
    elif sys.platform == "darwin":
        d = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "py-vim",
                         "swap")
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"),
                                                                ".local", "state")
        d = os.path.join(base, "py-vim", "swap")
    if create:
        os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def swap_path(path: str) -> str:
    real = os.path.realpath(path)
    safe = re.sub(r"[^\w.-]", "%", real)[-120:]
    h = hashlib.sha1(real.encode("utf-8", "surrogatepass")).hexdigest()[:10]
    return os.path.join(swap_dir(), f"{safe}.{h}{SUFFIX}")


@dataclass
class Found:
    """A swap file of another session for a buffer's file."""
    swap: str
    pid: int
    time: float
    lines: list[str]
    alive: bool                   # its process still runs: another py-vim edits this file


def read(swap: str) -> dict | None:
    try:
        with open(swap, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("v") != 1 or not isinstance(d.get("lines"), list):
        return None
    return d


def _alive(pid: int) -> bool:
    from py_vim.ipc import _alive as alive
    return alive(pid)


class Keeper:
    def __init__(self, editor, *, interval: float = INTERVAL, clock=time.monotonic) -> None:
        self.editor = editor
        self.interval = interval
        self.clock = clock
        self._written: dict[int, tuple[object, str, int, float]] = {}  # id -> buf, swap, tick, t
        self._seen: set[int] = set()
        self._big: set[int] = set()
        self.pending: dict[int, tuple[object, Found]] = {}
        try:
            editor.swap = self
        except AttributeError:
            pass

    # -- the UI's side ---------------------------------------------------------------------
    def poll(self) -> None:
        now = self.clock()
        live = {}
        for buf in self._buffers():
            path = getattr(buf, "path", None)
            if not path:
                continue
            live[id(buf)] = buf
            if id(buf) not in self._seen:
                self._seen.add(id(buf))
                self._look(buf, path)
            self._keep(buf, path, now)
        for k in [k for k in self._written if k not in live]:      # closed buffers
            self._remove(k)
        self._seen &= set(live)

    def close(self) -> None:
        for k in list(self._written):
            self._remove(k)

    def found(self, buffer=None):
        if buffer is None:
            buffer = getattr(getattr(self.editor, "win", None), "buffer", None)
        got = self.pending.get(id(buffer))
        return got[1] if got else None

    def act(self, name: str, buffer=None) -> bool:
        if buffer is None:
            buffer = getattr(getattr(self.editor, "win", None), "buffer", None)
        got = self.pending.get(id(buffer))
        if got is None and buffer is None and self.pending:
            got = next(iter(self.pending.values()))
        if got is None:
            return False
        buf, f = got
        del self.pending[id(buf)]
        if name == "swap.recover":
            block = getattr(self.editor, "undo_block", None)
            if block is not None:
                with block():
                    linediff.apply(buf, list(f.lines))
            else:
                linediff.apply(buf, list(f.lines))
            buf.modified = True
            # the buffer is modified now: the next poll writes this session's swap over the
            # same file, and a save removes it
            self._msg(f"recovered {len(f.lines)}L from the session that ended; :w to keep it")
        elif name == "swap.discard":
            _unlink(f.swap)
            self._msg("the crashed session's work is discarded")
        else:
            raise ValueError(f"not a swap action: {name}")
        return True

    # -- the work --------------------------------------------------------------------------
    def _look(self, buf, path: str) -> None:
        sp = swap_path(path)
        d = read(sp)
        if d is None or d.get("pid") == os.getpid():
            return
        pid = int(d.get("pid") or 0)
        lines = [str(x) for x in d["lines"]]
        f = Found(sp, pid, float(d.get("time") or 0), lines, bool(pid) and _alive(pid))
        if f.alive:
            self._msg(f'"{path}" is also being edited by py-vim pid {pid}', "warning")
            return
        if lines == buf.lines:
            _unlink(sp)                          # nothing was lost: the file has it all
            return
        self.pending[id(buf)] = (buf, f)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(f.time)) if f.time else "?"
        self._msg(f'"{path}": unsaved work from a session that ended ({when}): '
                  "recover it or discard it", "warning")

    def _keep(self, buf, path: str, now: float) -> None:
        k = id(buf)
        w = self._written.get(k)
        if not buf.modified:
            if w is not None:
                self._remove(k)
            return
        if len(buf.lines) > MAX_LINES:
            if k not in self._big:
                self._big.add(k)
                self._msg(f'"{path}" is too big for a swap file ({len(buf.lines)}L)', "warning")
            return
        if w is not None and (w[2] == buf.changedtick or now - w[3] < self.interval):
            return
        sp = swap_path(path)
        if k in self.pending:                    # never overwrite a crash's work before asked
            return
        data = {"v": 1, "path": os.path.realpath(path), "pid": os.getpid(), "time": time.time(),
                "encoding": buf.encoding, "bom": bool(buf.bom), "eol": buf.eol,
                "lines": list(buf.lines)}
        try:
            swap_dir(create=True)
            _write(sp, json.dumps(data, ensure_ascii=False).encode("utf-8"))
        except OSError as e:
            self._msg(f"E303: unable to write the swap file: {e}", "error")
            return
        self._written[k] = (buf, sp, buf.changedtick, now)

    def _remove(self, k: int) -> None:
        w = self._written.pop(k, None)
        if w is not None:
            _unlink(w[1])

    def _buffers(self) -> list:
        return buffers(self.editor)

    def _msg(self, text: str, kind: str = "info") -> None:
        say(self.editor, text, kind)


def _write(path: str, data: bytes) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
