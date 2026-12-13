"""The undo tree (``:help undo-tree``): ``u``, Ctrl-R, ``U``, as typed.

The tree listens to its buffer. The editor opens a block when a command starts
(``begin(cursor)``) and closes it when the command ends (``end()``); every Change in between
is that block's. ``u`` takes the current block back and moves to its parent; Ctrl-R goes down
again to the child made or visited last (Vim's "curhead" walk). Undo and redo are themselves
replace() calls, which the tree knows not to record.

The cursor after undo/redo (measured against Vim): when the cursor from before the change is
in the changed region, or on the line just above or below it, it goes back there; otherwise to the first
line that changed, at its first non-blank.

``U`` (line undo) keeps the last changed line as it was before the changes on it; ``U``
puts it back (a change of its own, so ``u`` takes a ``U`` back), and ``U`` again swaps.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from py_vim.core.buffer import Buffer, Change, Pos, end_of
from py_vim.core.chars import first_nonblank


@dataclass(eq=False)
class Block:
    changes: list[Change] = field(default_factory=list)
    cursor: Pos = Pos(0, 0)                  # the cursor when the block began
    parent: "Block | None" = None
    children: list["Block"] = field(default_factory=list)
    cur_child: "Block | None" = None         # the child Ctrl-R goes to
    seq: int = 0
    modified_before: bool = False


class UndoTree:
    def __init__(self, buffer: Buffer, levels: int = 1000) -> None:
        self.buffer = buffer
        self.root = Block()
        self.cur = self.root                 # the block whose changes are in the text
        self.levels = levels
        self._open: Block | None = None
        self._depth = 0
        self._busy = False                   # undo/redo replaying: do not record
        self._seq = 0
        # U: the line, its text before the changes on it, the column then
        self.uline: int | None = None
        self.utext = ""
        self.ucol = 0
        self._cursor_for_u: Pos = Pos(0, 0)
        # the editor's cursor when a block's first change happens (Vim keeps that one)
        self.cursor_fn: Callable[[], Pos | None] = lambda: None
        buffer.listeners.append(self._heard)

    # -- recording --------------------------------------------------------------------------
    def begin(self, cursor: Pos) -> None:
        """Open a block (nested begin/end pairs make one block)."""
        self._depth += 1
        if self._depth == 1:
            self._open = Block(cursor=Pos(*cursor), modified_before=self.buffer.modified)
            self._cursor_for_u = Pos(*cursor)

    def end(self) -> None:
        if self._depth == 0:
            return
        self._depth -= 1
        if self._depth == 0:
            self._close()

    def split(self, cursor: Pos) -> None:
        """Close the open block and start a new one (insert mode's arrows, Ctrl-G u)."""
        if self._depth:
            self._close()
            self._open = Block(cursor=Pos(*cursor), modified_before=self.buffer.modified)

    def set_cursor(self, cursor: Pos) -> None:
        """Set the open block's remembered cursor (before its first change)."""
        if self._open is not None and not self._open.changes:
            self._open.cursor = Pos(*cursor)
        self._cursor_for_u = Pos(*cursor)

    @property
    def recording(self) -> bool:
        return self._depth > 0

    def _close(self) -> None:
        blk, self._open = self._open, None
        if blk is None or not blk.changes:
            return
        self._seq += 1
        blk.seq = self._seq
        blk.parent = self.cur
        self.cur.children.append(blk)
        self.cur.cur_child = blk
        self.cur = blk

    def _heard(self, ch: Change) -> None:
        if self._busy:
            return
        self._track_uline(ch)
        if self._open is None:
            # a change with no command around it (an API call): a block of its own
            self._open = Block(cursor=Pos(ch.start.line, ch.start.col),
                               modified_before=self.buffer.modified)
            self._open.changes.append(ch)
            self._close()
            return
        if not self._open.changes:
            cur = self.cursor_fn()
            if cur is not None:
                self._open.cursor = Pos(*cur)
        self._open.changes.append(ch)

    def _track_uline(self, ch: Change) -> None:
        cur = self.cursor_fn()
        if cur is not None:
            self._cursor_for_u = Pos(*cur)
        if ch.start.line == ch.old_end.line == ch.new_end.line:
            ln = ch.start.line
            if self.uline != ln:
                now = self.buffer.lines[ln]
                self.uline = ln
                self.utext = now[:ch.start.col] + ch.old_text + now[ch.new_end.col:]
                self.ucol = self._cursor_for_u.col if self._cursor_for_u.line == ln else 0
        else:
            n_old = ch.old_end.line - ch.start.line
            n_new = ch.new_end.line - ch.start.line
            if self.uline is not None and self.uline > ch.start.line:
                if self.uline <= ch.old_end.line:
                    self.uline = None
                else:
                    self.uline += n_new - n_old
            elif self.uline == ch.start.line:
                self.uline = None

    # -- u, Ctrl-R --------------------------------------------------------------------------
    def can_undo(self) -> bool:
        return self.cur is not self.root

    def undo(self) -> Pos | None:
        """Take the current block back; the cursor to use, or None (nothing to undo)."""
        if self.cur is self.root:
            return None
        blk = self.cur
        self._busy = True
        try:
            done = []
            for ch in reversed(blk.changes):
                done.append(self.buffer.replace(ch.start, ch.new_end, ch.old_text))
        finally:
            self._busy = False
        self.cur = blk.parent or self.root
        self.cur.cur_child = blk
        self.buffer.modified = blk.modified_before if self.cur is self.root else True
        self.uline = None
        return self._cursor_after(done, blk.cursor)

    def redo(self) -> Pos | None:
        nxt = self.cur.cur_child
        if nxt is None:
            return None
        self._busy = True
        try:
            done = []
            for ch in nxt.changes:
                done.append(self.buffer.replace(ch.start, end_of(ch.start, ch.old_text), ch.text))
        finally:
            self._busy = False
        self.cur = nxt
        self.buffer.modified = True
        self.uline = None
        return self._cursor_after(done, nxt.cursor)

    def _cursor_after(self, done: list[Change], saved: Pos) -> Pos:
        lines = self.buffer.lines
        first = min(c.start.line for c in done)
        last = max(c.new_end.line for c in done)
        # a change that starts at the end of a line and only adds or removes whole lines
        # leaves that line itself alone
        top = first
        for c in done:
            if c.start.line == first and c.start.col >= len(lines[first]) and \
                    (c.text.startswith("\n") or c.old_text.startswith("\n")) and \
                    first + 1 < len(lines):
                top = first + 1 if c.text.startswith("\n") else first
        size = last - first + 1
        if first - 1 <= saved.line <= first + size:
            line = min(max(saved.line, 0), len(lines) - 1)
            text = lines[line]
            col = min(saved.col, max(len(text) - 1, 0))
            return Pos(line, col)
        line = min(top, len(lines) - 1)
        return Pos(line, first_nonblank(lines[line]) if lines[line].strip() else
                   max(len(lines[line]) - 1, 0))

    # -- U ----------------------------------------------------------------------------------
    def undo_line(self, cursor: Pos) -> Pos | None:
        """``U``: the remembered line back as it was (a change of its own)."""
        ln = self.uline
        if ln is None or ln >= len(self.buffer.lines):
            return None
        old = self.buffer.lines[ln]
        col = self.ucol
        newcol = cursor.col if cursor.line == ln else self.ucol
        self.begin(cursor)
        self.buffer.set_line(ln, self.utext)
        self.end()
        self.uline, self.utext, self.ucol = ln, old, newcol
        text = self.buffer.lines[ln]
        return Pos(ln, min(col, max(len(text) - 1, 0)))
