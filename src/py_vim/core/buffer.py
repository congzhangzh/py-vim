"""The buffer: the text of one file, and the one way to change it.

FROZEN (docs/interfaces.v1.md §2). Every change (typing, an operator, undo, ``:s``, a reload
from disk, a paste) goes through ``Buffer.replace()``; listeners (undo, marks, the change
gutter, the syntax cache) hear a ``Change``. No one edits ``lines`` directly.

Positions are ``Pos(line, col)``, 0-based, ``col`` in characters (code points). A position
may be one past the last character of a line (``col == len(line)``: the end of the line), and
``Pos(len(lines) - 1, len(lines[-1]))`` is the end of the buffer. Text crosses lines with
``"\\n"``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, NamedTuple


class Pos(NamedTuple):
    line: int
    col: int

    # equal to any position-like object with the same line and col (a tuple, or another
    # area's stand-in Pos), so code written against a stand-in keeps working
    def __eq__(self, other: object) -> bool:
        if isinstance(other, tuple):
            return tuple.__eq__(self, other)
        line = getattr(other, "line", None)
        if line is None:
            return NotImplemented
        return self[0] == line and self[1] == getattr(other, "col", None)

    def __ne__(self, other: object) -> bool:
        r = self.__eq__(other)
        return r if r is NotImplemented else not r

    __hash__ = tuple.__hash__


@dataclass(frozen=True, slots=True)
class Change:
    """One replace(): the text between ``start`` and ``old_end`` (``old_text``) became ``text``,
    which now ends at ``new_end``."""
    start: Pos
    old_end: Pos
    new_end: Pos
    old_text: str
    text: str


def end_of(start: Pos, text: str) -> Pos:
    """Where ``text`` ends when it is put at ``start``."""
    n = text.count("\n")
    if not n:
        return Pos(start.line, start.col + len(text))
    return Pos(start.line + n, len(text) - text.rfind("\n") - 1)


@dataclass(eq=False)
class Buffer:
    lines: list[str] = field(default_factory=lambda: [""])
    path: str | None = None
    encoding: str = "utf-8"
    bom: bool = False
    eol: str = "\n"
    modified: bool = False
    changedtick: int = 0
    listeners: list[Callable[[Change], None]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.lines:
            self.lines = [""]

    # -- reading ----------------------------------------------------------------------------
    def text(self, start: Pos, end: Pos) -> str:
        """The text from ``start`` up to (not including) ``end``."""
        if start.line == end.line:
            return self.lines[start.line][start.col:end.col]
        parts = [self.lines[start.line][start.col:]]
        parts.extend(self.lines[start.line + 1:end.line])
        parts.append(self.lines[end.line][:end.col])
        return "\n".join(parts)

    def end(self) -> Pos:
        return Pos(len(self.lines) - 1, len(self.lines[-1]))

    def clamp(self, p: Pos) -> Pos:
        line = min(max(p.line, 0), len(self.lines) - 1)
        return Pos(line, min(max(p.col, 0), len(self.lines[line])))

    # -- THE mutation -----------------------------------------------------------------------
    def replace(self, start: Pos, end: Pos, text: str) -> Change:
        """Replace the text from ``start`` to ``end`` (exclusive) with ``text`` (lines joined by
        ``"\\n"``). Returns the Change all listeners heard."""
        start, end = Pos(*start), Pos(*end)
        if end < start:
            start, end = end, start
        old = self.text(start, end)
        head = self.lines[start.line][:start.col]
        tail = self.lines[end.line][end.col:]
        new = (head + text + tail).split("\n")
        self.lines[start.line:end.line + 1] = new
        ch = Change(start, end, end_of(start, text), old, text)
        self.modified = True
        self.changedtick += 1
        for fn in list(self.listeners):
            fn(ch)
        return ch

    # -- conveniences on top of replace() ------------------------------------------------------
    def set_line(self, n: int, text: str) -> Change:
        return self.replace(Pos(n, 0), Pos(n, len(self.lines[n])), text)

    def insert_lines(self, n: int, new: list[str]) -> Change:
        """Put ``new`` lines before line ``n`` (``n == len(lines)``: after the last)."""
        if n >= len(self.lines):
            last = len(self.lines) - 1
            return self.replace(Pos(last, len(self.lines[last])), Pos(last, len(self.lines[last])),
                                "\n" + "\n".join(new))
        return self.replace(Pos(n, 0), Pos(n, 0), "\n".join(new) + "\n")

    def delete_lines(self, first: int, last: int) -> Change:
        """Delete lines ``first..last`` (inclusive); the buffer keeps at least one line."""
        if last >= len(self.lines) - 1:
            if first == 0:
                return self.replace(Pos(0, 0), self.end(), "")
            return self.replace(Pos(first - 1, len(self.lines[first - 1])), self.end(), "")
        return self.replace(Pos(first, 0), Pos(last + 1, 0), "")
