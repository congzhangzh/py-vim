"""Follow the disk: a file an agent changes is reloaded at once when the buffer has no unsaved
changes; with unsaved changes the UI shows a banner (keep mine / take theirs / compare).
Owner: comp-io (interfaces.v2.md §5: `Follower(editor).poll()` a few times a second from the
UI loop, stat only; actions `follow.keep`, `follow.take`, `follow.compare`).

    follower = Follower(editor)        # once; sets editor.follower (the engine routes follow.*)
    follower.poll()                    # every UI turn: stats each file at most every `interval`
    follower.banner(buffer)            # the conflict to draw for a buffer, or None
    follower.act("follow.take")        # the banner's buttons (or Editor.act -> here)

How a change is seen: each buffer's file is stat'ed (mtime_ns, size, inode), no watcher and no
dependency. Our own save is not a change (io.files records the stamp each write leaves). A
stamp that moved with the same text (a touch, an agent rewriting the same bytes) is no change.

A reload is a line diff applied through `Buffer.replace`, one hunk at a time from the bottom
(io.linediff), inside `editor.undo_block()` when the editor has one, so `u` undoes the whole
reload and marks stay on their text; every window on the buffer keeps its cursor and its top
line on the same text. The buffer is unmodified afterwards and takes the file's encoding, BOM
and EOL (an agent may have changed them).
"""
from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass

from py_vim.io import files, linediff

ACTIONS = ("follow.keep", "follow.take", "follow.compare")


@dataclass
class Conflict:
    """A buffer with unsaved changes whose file changed on disk: what the banner shows."""
    buffer: object
    path: str
    disk: files.Decoded | None          # None: the file was deleted
    stamp: files.Stamp | None
    compared: bool = False


@dataclass
class _Seen:
    stamp: files.Stamp | None


class Follower:
    def __init__(self, editor, *, interval: float = 0.25, clock=time.monotonic) -> None:
        self.editor = editor
        self.interval = interval
        self.clock = clock
        self._last = float("-inf")
        self._seen: dict[int, _Seen] = {}
        self.conflicts: dict[int, Conflict] = {}
        self.reloads = 0
        try:
            editor.follower = self
        except AttributeError:                  # a slotted stand-in: the UI routes the actions
            pass

    # -- the UI's side ---------------------------------------------------------------------
    def poll(self, force: bool = False) -> int:
        """Stat each buffer's file (at most every `interval`); reload or flag what changed.
        Returns the number of buffers reloaded or newly in conflict."""
        now = self.clock()
        if not force and now - self._last < self.interval:
            return 0
        self._last = now
        n = 0
        live = set()
        for buf in self._buffers():
            path = getattr(buf, "path", None)
            if not path:
                continue
            live.add(id(buf))
            n += self._check(buf, path)
        for k in [k for k in self._seen if k not in live]:
            del self._seen[k]
            self.conflicts.pop(k, None)
        return n

    def banner(self, buffer=None) -> Conflict | None:
        if buffer is None:
            buffer = self._current_buffer()
        return self.conflicts.get(id(buffer))

    def act(self, name: str, buffer=None) -> bool:
        """follow.keep / follow.take / follow.compare on the buffer's conflict (default: the
        current window's, else the first one). False when there is none."""
        c = self.banner(buffer)
        if c is None and buffer is None and self.conflicts:
            c = next(iter(self.conflicts.values()))
        if c is None:
            return False
        buf = c.buffer
        if name == "follow.keep":
            self._seen[id(buf)] = _Seen(c.stamp)
            del self.conflicts[id(buf)]
            self._msg(f'"{c.path}": kept your changes; the file on disk differs', "warning")
        elif name == "follow.take":
            del self.conflicts[id(buf)]
            if c.disk is None:
                self._msg(f'"{c.path}" is gone from disk: nothing to take', "error")
                self._seen[id(buf)] = _Seen(None)
                return True
            self._reload(buf, c.disk)
            self._seen[id(buf)] = _Seen(c.stamp)
            self._msg(f'"{c.path}": took the version on disk ({len(buf.lines)}L)')
        elif name == "follow.compare":
            if c.disk is None:
                self._msg(f'"{c.path}" is gone from disk', "error")
                return True
            split = getattr(self.editor, "split", None)
            if split is None:
                self._msg("compare needs windows (not in this editor)", "error")
                return True
            other = files._make_buffer(list(c.disk.lines), encoding=c.disk.encoding,
                                       bom=c.disk.bom, eol=c.disk.eol)
            split(True, other)
            c.compared = True
            self._msg(f'"{c.path}": yours and the version on disk side by side; '
                      "then keep or take")
        else:
            raise ValueError(f"not a follow action: {name}")
        return True

    # -- the work --------------------------------------------------------------------------
    def _check(self, buf, path: str) -> int:
        now = files.stamp(path)
        seen = self._seen.get(id(buf))
        if seen is None:                         # first sight: what it is now is the base
            self._seen[id(buf)] = _Seen(now)
            return 0
        if now == seen.stamp:
            return 0
        if now is not None and now == files.written(path):
            seen.stamp = now                     # our own save
            self.conflicts.pop(id(buf), None)    # saving yours answers the banner
            return 0
        if now is None:                          # deleted (or renamed away)
            seen.stamp = None
            if buf.modified:
                self.conflicts[id(buf)] = Conflict(buf, path, None, None)
                return 1
            self._msg(f'"{path}" was deleted on disk; the buffer keeps its text', "warning")
            return 0
        try:
            with open(path, "rb") as f:
                d = files.decode(f.read())
        except OSError:
            return 0                             # mid-write or locked: the next poll sees it
        same = (d.lines == buf.lines and (d.encoding, d.bom, d.eol)
                == (buf.encoding, buf.bom, buf.eol))
        if same:
            seen.stamp = now
            self.conflicts.pop(id(buf), None)
            return 0
        if buf.modified:
            c = self.conflicts.get(id(buf))
            fresh = c is None
            self.conflicts[id(buf)] = Conflict(buf, path, d, now, c.compared if c else False)
            seen.stamp = now
            if fresh:
                self._msg(f'"{path}" changed on disk and you have unsaved changes: '
                          "keep yours, take theirs, or compare", "warning")
            return 1 if fresh else 0
        self._reload(buf, d)
        seen.stamp = now
        self._msg(f'"{path}" changed on disk: reloaded ({len(buf.lines)}L)')
        return 1

    def _reload(self, buf, d: files.Decoded) -> None:
        wins = self._windows(buf)
        before = [(w, _line_col(w.cursor), getattr(w, "top", 0)) for w in wins]
        ops = linediff.opcodes(buf.lines, d.lines)
        block = getattr(self.editor, "undo_block", None)
        with (block() if block else contextlib.nullcontext()):
            linediff.apply(buf, d.lines, ops)
        buf.encoding, buf.bom, buf.eol = d.encoding, d.bom, d.eol
        buf.modified = False
        last = len(buf.lines) - 1
        for w, (line, col), top in before:
            nl = min(linediff.map_line(ops, line), last)
            nc = min(col, max(len(buf.lines[nl]) - 1, 0))
            w.cursor = _same_kind(w.cursor, nl, nc)
            if hasattr(w, "top"):
                w.top = min(linediff.map_line(ops, top), last)
        self.reloads += 1

    # -- the editor, read through its FROZEN surface -----------------------------------------
    def _buffers(self) -> list:
        return buffers(self.editor)

    def _all_windows(self) -> list:
        return all_windows(self.editor)

    def _windows(self, buf) -> list:
        return [w for w in all_windows(self.editor) if w.buffer is buf]

    def _current_buffer(self):
        return getattr(getattr(self.editor, "win", None), "buffer", None)

    def _msg(self, text: str, kind: str = "info") -> None:
        say(self.editor, text, kind)


# -- shared with io.swap: the editor's buffers and windows, and its messages --------------------
def all_windows(editor) -> list:
    out = []
    for t in getattr(editor, "tabs", None) or []:
        out.extend(getattr(t, "windows", None) or [])
    win = getattr(editor, "win", None)
    if win is not None and all(win is not w for w in out):
        out.append(win)
    return out


def buffers(editor) -> list:
    bufs = list(getattr(editor, "buffers", None) or [])
    for w in all_windows(editor):
        if all(w.buffer is not b for b in bufs):
            bufs.append(w.buffer)
    return bufs


def say(editor, text: str, kind: str = "info") -> None:
    msg = getattr(editor, "msg", None)
    if msg is not None:
        msg(text, kind)
        return
    ms = getattr(editor, "messages", None)
    if ms is not None:
        try:
            from py_vim.ipc.headless import Message
            ms.append(Message(text, kind))
        except ImportError:                      # pragma: no cover
            ms.append((text, kind))


def _line_col(p) -> tuple[int, int]:
    if hasattr(p, "line"):
        return p.line, p.col
    return p[0], p[1]


def _same_kind(p, line: int, col: int):
    """A position of the same type as p (the engine's NamedTuple, a dataclass, a tuple)."""
    t = type(p)
    if t is tuple:
        return (line, col)
    return t(line, col)
