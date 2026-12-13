"""Marks of one buffer (``:help mark-motions``): ``a-z`` and the special ones (``[ ] < > ' " ^
.``). They listen to the buffer, so they move with the text: lines put in above a mark push it
down, a deleted line takes its marks with it (Vim's rule), a change inside a line moves a mark
after it along that line.

Upper-case marks (``A-Z``, across files) live in the editor, as (buffer, Pos); they are moved by
the same listener of the buffer they point into.
"""
from __future__ import annotations

from py_vim.core.buffer import Buffer, Change, Pos


class Marks:
    KEEP_IN_DELETED = set("[]<>'\"^.")    # special marks stay (clamped), as Vim keeps them

    def __init__(self, buffer: Buffer) -> None:
        self.buffer = buffer
        self.m: dict[str, Pos] = {}
        buffer.listeners.append(self._heard)

    def get(self, name: str) -> Pos | None:
        p = self.m.get(name)
        if p is None:
            return None
        return self.buffer.clamp(p)

    def set(self, name: str, p: Pos) -> None:
        self.m[name] = Pos(*p)

    def delete(self, name: str) -> None:
        self.m.pop(name, None)

    def _heard(self, ch: Change) -> None:
        for name, p in list(self.m.items()):
            new = moved(p, ch, self.buffer.lines)
            if new is None:
                if name in self.KEEP_IN_DELETED:
                    self.m[name] = Pos(min(ch.start.line, len(self.buffer.lines) - 1), 0)
                else:
                    del self.m[name]
            else:
                self.m[name] = new


def moved(p: Pos, ch: Change, lines: list[str]) -> Pos | None:
    """Where a mark at ``p`` goes after ``ch`` (``lines``: the buffer after it); None when the
    change deleted the mark's whole line."""
    s, oe, ne = ch.start, ch.old_end, ch.new_end
    if p < s:
        return p
    if p >= oe:
        if p.line == oe.line:
            return Pos(ne.line, ne.col + (p.col - oe.col))
        return Pos(p.line + ne.line - oe.line, p.col)
    # inside the replaced text
    if not ch.text and _line_removed(p.line, ch, lines):
        return None
    if p.line - s.line <= ch.text.count("\n"):
        q = Pos(p.line, p.col)
        return q if q < ne else ne
    return ne


def _line_removed(ln: int, ch: Change, lines: list[str]) -> bool:
    """Did a deletion take line ``ln`` (old numbering) away whole, with a line break?"""
    s, oe = ch.start, ch.old_end
    if (ln, 0) < s:
        return False
    if ln < oe.line:
        return True
    if ln == oe.line and s.line < ln:
        tail = ch.old_text[ch.old_text.rfind("\n") + 1:]
        old_len = len(tail) + len(lines[ch.new_end.line]) - ch.new_end.col
        return oe.col >= old_len
    return False
