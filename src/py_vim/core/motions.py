"""Cursor motions over a list of lines: pure functions, no editor state.

The model is Vim's: a position may sit on the end of a line (``col == len(line)``, where Vim
has its NUL), and that end counts as white space, which is how word motions cross lines. An
empty line is a word of its own for ``w b e ge``.

Each function takes ``lines`` and a ``Pos`` (and a count) and returns the new ``Pos``, or
``None`` when Vim would fail (beep). Whether a motion is inclusive, exclusive or linewise is
the caller's business (py_vim.keys.motion_table).
"""
from __future__ import annotations

from py_vim.core.buffer import Pos
from py_vim.core.chars import (DEFAULT_ISKEYWORD, cls as _cls, first_nonblank, last_col,
                               next_col, prev_col)

FAIL = -1


class Cursor:
    """A movable position with Vim's inc()/dec() steps (used by the word motions)."""

    __slots__ = ("lines", "line", "col", "isk", "big")

    def __init__(self, lines: list[str], p: Pos, isk: str = DEFAULT_ISKEYWORD, big: bool = False):
        self.lines, self.line, self.col, self.isk, self.big = lines, p.line, p.col, isk, big

    @property
    def pos(self) -> Pos:
        return Pos(self.line, self.col)

    def char(self) -> str:
        s = self.lines[self.line]
        return s[self.col] if self.col < len(s) else ""

    def cls(self) -> int:
        c = self.char()
        return 0 if not c else _cls(c, self.isk, self.big)

    def at_empty_line(self) -> bool:
        return self.col == 0 and not self.lines[self.line]

    def inc(self) -> int:
        """One step forward: 0 moved in the line, 2 moved onto the line's end, 1 moved to the
        next line, -1 at the end of the buffer (did not move)."""
        s = self.lines[self.line]
        if self.col < len(s):
            self.col = next_col(s, self.col)
            return 2 if self.col >= len(s) else 0
        if self.line < len(self.lines) - 1:
            self.line += 1
            self.col = 0
            return 1
        return FAIL

    def dec(self) -> int:
        """One step back: 0 in the line, 1 onto the end of the previous line, -1 at the start."""
        if self.col > 0:
            s = self.lines[self.line]
            self.col = prev_col(s, min(self.col, len(s)))
            return 0
        if self.line > 0:
            self.line -= 1
            self.col = len(self.lines[self.line])
            return 1
        return FAIL

    def skip(self, c: int, forward: bool) -> bool:
        """Move while the class is ``c``; True when the buffer's edge stopped it."""
        while self.cls() == c:
            if (self.inc() if forward else self.dec()) == FAIL:
                return True
        return False


def word_forward(lines, p: Pos, count: int, big=False, isk=DEFAULT_ISKEYWORD,
                 stop_at_eol=False) -> tuple[Pos, bool]:
    """``w``/``W``. Returns (position, ok). ``stop_at_eol``: an operator is pending, so the
    last word stops at the end of its line. The position may be a line's end (the caller
    steps back from it, making the motion inclusive)."""
    c = Cursor(lines, p, isk, big)
    while count > 0:
        count -= 1
        start_class = c.cls()
        last_line = c.line == len(lines) - 1
        i = c.inc()
        if i == FAIL or (i >= 1 and last_line):
            return c.pos, False
        if i >= 1 and stop_at_eol and count == 0:
            return c.pos, True
        if start_class != 0:
            while c.cls() == start_class:
                i = c.inc()
                if i == FAIL or (i >= 1 and stop_at_eol and count == 0):
                    return c.pos, True
        while c.cls() == 0:
            if c.at_empty_line():
                break
            i = c.inc()
            if i == FAIL or (i >= 1 and stop_at_eol and count == 0):
                return c.pos, True
    return c.pos, True


def word_end(lines, p: Pos, count: int, big=False, isk=DEFAULT_ISKEYWORD,
             stop=False, empty=False) -> Pos | None:
    """``e``/``E``. ``stop``: stay when already at the end of a word (``cw``)."""
    c = Cursor(lines, p, isk, big)
    while count > 0:
        count -= 1
        start_class = c.cls()
        if c.inc() == FAIL:
            return None
        done = False
        if c.cls() == start_class and start_class != 0:
            if c.skip(start_class, True):
                return None
        elif not stop or start_class == 0:
            while c.cls() == 0:
                if c.at_empty_line() and empty:
                    done = True
                    break
                if c.inc() == FAIL:
                    return None
            if not done and c.skip(c.cls(), True):
                return None
        if not done:
            c.dec()
        stop = False
    return c.pos


def word_back(lines, p: Pos, count: int, big=False, isk=DEFAULT_ISKEYWORD,
              stop=False) -> Pos | None:
    """``b``/``B``."""
    c = Cursor(lines, p, isk, big)
    while count > 0:
        count -= 1
        start_class = c.cls()
        if c.dec() == FAIL:
            return None
        done = False
        if not stop or start_class == c.cls() or start_class == 0:
            while c.cls() == 0:
                if c.at_empty_line():
                    done = True
                    break
                if c.dec() == FAIL:
                    return c.pos
            if not done and c.skip(c.cls(), False):
                return c.pos
        if not done:
            c.inc()
        stop = False
    return c.pos


def word_end_back(lines, p: Pos, count: int, big=False, isk=DEFAULT_ISKEYWORD,
                  eol=False) -> Pos | None:
    """``ge``/``gE``."""
    c = Cursor(lines, p, isk, big)
    while count > 0:
        count -= 1
        start_class = c.cls()
        i = c.dec()
        if i == FAIL:
            return None
        if eol and i == 1:
            return c.pos
        if start_class != 0:
            while c.cls() == start_class:
                i = c.dec()
                if i == FAIL or (eol and i == 1):
                    return c.pos
        while c.cls() == 0:
            if c.at_empty_line():
                break
            i = c.dec()
            if i == FAIL or (eol and i == 1):
                return c.pos
    return c.pos


# -- in the line --------------------------------------------------------------------------------

def find_char(line: str, col: int, ch: str, count: int, forward: bool, till: bool,
              repeat: bool = False) -> int | None:
    """``f t F T`` (and ``; ,``): the column, or None. ``repeat``: a ``;``/``,`` of a ``t``:
    skip a match right next to the cursor, so it does not get stuck."""
    c = col
    n = count
    while n > 0:
        if forward:
            c = line.find(ch, c + 1 + (1 if till and repeat and n == count and
                                       c + 1 < len(line) and line[c + 1] == ch else 0))
        else:
            if till and repeat and n == count and c - 1 >= 0 and line[c - 1] == ch:
                c -= 1
            c = line.rfind(ch, 0, c)
        if c < 0:
            return None
        n -= 1
    if till:
        c = c - 1 if forward else c + 1
    return c


def to_column(line: str, n: int, ts: int = 8) -> int:
    """``|``: screen column n (1-based) with tabs, as character offset."""
    from py_vim.term.text import char_width
    w = 0
    for i, ch in enumerate(line):
        cw = ts - w % ts if ch == "\t" else max(char_width(ch), 1)
        if w + cw >= n:
            return i
        w += cw
    return last_col(line)


def line_end(lines, p: Pos, count: int) -> Pos | None:
    """``$`` with a count: the end of line count-1 below (the line's end, caller adjusts)."""
    ln = p.line + count - 1
    if ln >= len(lines):
        return None
    return Pos(ln, len(lines[ln]))


# -- brackets ----------------------------------------------------------------------------------

def _pairs(matchpairs: str) -> dict[str, tuple[str, bool]]:
    out = {}
    for item in matchpairs.split(","):
        if len(item) == 3 and item[1] == ":":
            o, c = item[0], item[2]
            out[o] = (c, True)
            out[c] = (o, False)
    return out


def match_pair(lines, p: Pos, matchpairs: str = "(:),{:},[:]") -> Pos | None:
    """``%`` without a count: from the bracket under or after the cursor (in its line) to its
    match."""
    pairs = _pairs(matchpairs)
    line = lines[p.line]
    col = p.col
    while col < len(line) and line[col] not in pairs:
        col += 1
    if col >= len(line):
        return None
    ch = line[col]
    other, forward = pairs[ch]
    depth = 0
    ln, c = p.line, col
    while True:
        s = lines[ln]
        if forward:
            c += 1
            while c >= len(s):
                ln += 1
                if ln >= len(lines):
                    return None
                s, c = lines[ln], 0
                if s:
                    break
            if c >= len(s):
                continue
        else:
            c -= 1
            while c < 0:
                ln -= 1
                if ln < 0:
                    return None
                s = lines[ln]
                c = len(s) - 1
        x = s[c]
        if x == ch:
            depth += 1
        elif x == other:
            if depth == 0:
                return Pos(ln, c)
            depth -= 1


def unmatched(lines, p: Pos, open_: str, close: str, count: int, forward: bool) -> Pos | None:
    """``[( [{ ]) ]}``: the count-th unmatched bracket around the cursor."""
    ln, c = p.line, p.col
    depth = 0
    n = count
    while True:
        if forward:
            c += 1
            while c >= len(lines[ln]):
                ln += 1
                if ln >= len(lines):
                    return None
                c = 0
                if lines[ln]:
                    break
            if c >= len(lines[ln]):
                continue
        else:
            c -= 1
            while c < 0:
                ln -= 1
                if ln < 0:
                    return None
                c = len(lines[ln]) - 1
        x = lines[ln][c]
        if x == (open_ if forward else close):
            depth += 1
        elif x == (close if forward else open_):
            if depth == 0:
                n -= 1
                if n == 0:
                    return Pos(ln, c)
            else:
                depth -= 1


# -- paragraphs and sentences ------------------------------------------------------------------

def _para_start(lines, ln: int) -> bool:
    return lines[ln] == "" or lines[ln].startswith("\f")


def paragraph(lines, p: Pos, count: int, forward: bool) -> tuple[Pos, bool] | None:
    """``}``/``{``: (position, reached the buffer's edge). None when it cannot move at all."""
    ln = p.line
    last = len(lines) - 1
    for i in range(count):
        if forward:
            if ln >= last:
                if i == 0 and p.col >= max(len(lines[last]) - 1, 0):
                    return None
                return Pos(last, len(lines[last])), True
            while ln < last and _para_start(lines, ln):
                ln += 1
            while ln < last and not _para_start(lines, ln):
                ln += 1
            if not _para_start(lines, ln):
                return Pos(last, len(lines[last])), True
        else:
            if ln <= 0:
                if i == 0 and p.col == 0:
                    return None
                return Pos(0, 0), True
            while ln > 0 and _para_start(lines, ln):
                ln -= 1
            while ln > 0 and not _para_start(lines, ln):
                ln -= 1
            if not _para_start(lines, ln):
                return Pos(0, 0), True
    return Pos(ln, 0), False


_END = ".!?"
_CLOSE = ")]\"'"


def _is_sentence_end(lines, ln: int, c: int) -> int | None:
    """When a sentence ends at (ln, c) (a .!? there), the column after its closers."""
    s = lines[ln]
    if c >= len(s) or s[c] not in _END:
        return None
    j = c + 1
    while j < len(s) and s[j] in _CLOSE:
        j += 1
    if j >= len(s) or s[j] in " \t":
        return j
    return None


def sentence_starts(lines) -> list[Pos]:
    """Every sentence start in the buffer (and the empty lines between paragraphs)."""
    out: list[Pos] = []
    new = True
    for ln, s in enumerate(lines):
        if not s:
            out.append(Pos(ln, 0))
            new = True
            continue
        c = 0
        while c < len(s):
            if new:
                while c < len(s) and s[c] in " \t":
                    c += 1
                if c >= len(s):
                    break
                out.append(Pos(ln, c))
                new = False
            j = _is_sentence_end(lines, ln, c)
            if j is not None:
                new = True
                c = j
                continue
            c += 1
    return out


def sentence(lines, p: Pos, count: int, forward: bool) -> Pos | None:
    """``)``/``(``."""
    starts = sentence_starts(lines)
    cur = p
    for _ in range(count):
        if forward:
            nxt = [s for s in starts if s > cur]
            if not nxt:
                last = len(lines) - 1
                end = Pos(last, last_col(lines[last]))
                if cur >= end:
                    return None
                cur = end
            else:
                cur = nxt[0]
        else:
            prv = [s for s in starts if s < cur]
            if not prv:
                if cur == Pos(0, 0):
                    return None
                cur = Pos(0, 0)
            else:
                cur = prv[-1]
    return cur


# -- lines ---------------------------------------------------------------------------------------

def first_nonblank_pos(lines, ln: int) -> Pos:
    ln = min(max(ln, 0), len(lines) - 1)
    s = lines[ln]
    c = first_nonblank(s)
    if c >= len(s):
        c = last_col(s)
    return Pos(ln, c)


def col_for_want(line: str, want: float, ts: int = 8) -> int:
    """The column for the wanted column (``curswant``), in screen cells as Vim keeps it."""
    from py_vim.term.text import char_width
    if want == float("inf"):
        return last_col(line)
    w = 0
    for i, ch in enumerate(line):
        cw = ts - w % ts if ch == "\t" else max(char_width(ch), 1)
        if w + cw > want:
            return i
        w += cw
    return last_col(line)


def screen_col(line: str, col: int, ts: int = 8) -> int:
    """The screen cell where character ``col`` starts (tabs at 'tabstop' 8)."""
    from py_vim.term.text import char_width
    w = 0
    for ch in line[:col]:
        w += ts - w % ts if ch == "\t" else max(char_width(ch), 1)
    return w
