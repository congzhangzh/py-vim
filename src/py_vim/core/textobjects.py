"""Vim's text objects: ``iw aw iW aW is as ip ap``, the bracket blocks ``i( a( i[ a[ i{ a{ i< a<``
(and their aliases ``ib ab iB aB i) a) i] a] i} a} i> a>``), the quotes ``i" a" i' a' i` a```
and the tags ``it at``, with counts, as Vim 9.2 does them with ``vim -Nu NONE``.

Pure: ``select()`` reads the lines and returns where the object is; the operator or Visual mode
does the rest. Every behaviour here was measured on real Vim (tests/test_textobjects.py holds the
measured cases); none of it is taken from Vim's source.

Conventions of the result (``TextObject``):

- ``start`` is the first character, ``end`` the last one, INCLUSIVE. ``end.col == len(line)``
  means the line break after that line is part of the object (Vim selects it when an object
  ends at a line end, e.g. ``3iw`` over an empty line, or ``vi(`` on a block whose ``)``
  starts a line).
- ``empty``: the object holds no text (``di(`` on ``()``, ``diw`` on an empty line); ``start``
  is where it would begin and ``end == start``. The operator then changes nothing (Vim does
  not beep), unlike ``None``, which means Vim fails (beeps) and the operator is cancelled.
- ``linewise``: whole lines ``start.line .. end.line``; both columns are 0. Operator-pending
  objects become linewise the way Vim's operators make them: ``ip``/``ap`` always, and an
  exclusive object that ends in column 0 of a later line and starts in the indent
  (``:help exclusive-linewise``), e.g. ``di(`` on a block whose ``(`` ends a line and whose ``)``
  starts one.
- Visual mode (``visual=(anchor, cursor)``): the result is the new selection. The cursor goes
  to ``end`` and the anchor to ``start``; when ``backward`` is set, the other way round.
  ``linewise`` says whether Visual mode is (now) linewise (``vip`` switches to ``V``, ``viw``
  in ``V`` mode switches back to ``v``). A repeated object extends the selection
  (``viwiw``, ``vi(i(``, ``vipip``). ``None``: Vim beeps and the selection stays.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from py_vim.core.buffer import Pos
from py_vim.core.chars import DEFAULT_ISKEYWORD, cls, cluster_start, last_col, next_col, prev_col

__all__ = ["TextObject", "select", "NAMES"]


@dataclass(frozen=True, slots=True)
class TextObject:
    start: Pos          # first character
    end: Pos            # last character, INCLUSIVE (col == len(line): the line break)
    linewise: bool = False
    empty: bool = False
    backward: bool = False   # Visual mode only: the cursor goes to ``start``, the anchor to ``end``


_BRACKETS = {"(": ("(", ")"), ")": ("(", ")"), "b": ("(", ")"),
             "[": ("[", "]"), "]": ("[", "]"),
             "{": ("{", "}"), "}": ("{", "}"), "B": ("{", "}"),
             "<": ("<", ">"), ">": ("<", ">")}
_QUOTES = {'"', "'", "`"}
NAMES = frozenset(p + k for p in "ia" for k in ("w", "W", "s", "p", "t", *_BRACKETS, *_QUOTES))

_PARAGRAPHS = "IPLPPPQPP TPHPLIPpLpItpplpipbp"   # Vim's default 'paragraphs'
_SECTIONS = "SHNHH HUnhsh"                       # Vim's default 'sections'
_QUOTEESCAPE = "\\"                              # Vim's default 'quoteescape'


def select(lines: list[str], cursor: Pos, name: str, count: int = 1, *,
           visual: tuple[Pos, Pos] | None = None, visual_linewise: bool = False,
           iskeyword: str = DEFAULT_ISKEYWORD, matchpairs: str = "(:),{:},[:]") -> TextObject | None:
    """Where the text object ``name`` (``"iw"``, ``"a("``, ``'i"'``...) is, ``count`` times.

    ``visual``: (anchor, cursor) when in Visual mode (``visual_linewise`` for ``V``).
    Returns None when Vim fails (beeps). ``matchpairs`` is accepted for the caller's
    convenience: Vim's block objects do not depend on it (``i<`` works without ``<:>``).
    """
    if len(name) != 2 or name[0] not in "ia" or name not in NAMES:
        raise ValueError(f"not a text object: {name!r}")
    if not lines:
        lines = [""]
    count = max(1, count)
    # Normal mode keeps the cursor on a character; Visual mode may put it on the line end
    cursor = _clamp(lines, cursor, visual is not None)
    if visual is not None:
        visual = (_clamp(lines, visual[0], True), cursor)
    include = name[0] == "a"
    kind = name[1]
    t = _Text(lines, iskeyword)
    if kind in "wW":
        t.big = kind == "W"
        return _word(t, cursor, count, include, visual, visual_linewise)
    if kind == "p":
        return _paragraph(t, cursor, count, include, visual, visual_linewise)
    if kind == "s":
        return _sentence(t, cursor, count, include, visual, visual_linewise)
    if kind in _BRACKETS:
        op, cl = _BRACKETS[kind]
        return _block(t, cursor, count, include, op, cl, visual)
    if kind in _QUOTES:
        return _quote(t, cursor, count, include, kind, visual)
    return _tag(t, cursor, count, include, visual)


def _clamp(lines: list[str], p: Pos, past_end: bool) -> Pos:
    ln = min(max(p.line, 0), len(lines) - 1)
    s = lines[ln]
    col = min(max(p.col, 0), len(s))
    if col == len(s) and not past_end:
        col = last_col(s)
    return Pos(ln, cluster_start(s, col))


# -- walking the text ---------------------------------------------------------------------------

class _Text:
    """The lines, with Vim-like steps: a position may sit on the end of a line (col == len),
    which Vim calls the NUL. Step results: 0 moved within the line, 2 moved onto the end of
    the line, 1 moved to the next/previous line, -1 could not move."""

    def __init__(self, lines: list[str], iskeyword: str) -> None:
        self.lines = lines
        self.isk = iskeyword
        self.big = False

    def ch(self, p: Pos) -> str:
        s = self.lines[p.line]
        return s[p.col] if p.col < len(s) else ""

    def cl(self, p: Pos) -> int:
        c = self.ch(p)
        return cls(c, self.isk, self.big) if c else 0

    def empty_line(self, p: Pos) -> bool:
        return not self.lines[p.line]

    def last(self) -> int:
        return len(self.lines) - 1

    def inc(self, p: Pos) -> tuple[Pos, int]:
        s = self.lines[p.line]
        if p.col < len(s):
            c = next_col(s, p.col)
            return Pos(p.line, c), (0 if c < len(s) else 2)
        if p.line < len(self.lines) - 1:
            return Pos(p.line + 1, 0), 1
        return p, -1

    def dec(self, p: Pos) -> tuple[Pos, int]:
        if p.col > 0:
            s = self.lines[p.line]
            return Pos(p.line, prev_col(s, min(p.col, len(s)))), 0
        if p.line > 0:
            return Pos(p.line - 1, len(self.lines[p.line - 1])), 1
        return p, -1

    def incl(self, p: Pos) -> tuple[Pos, int]:
        """inc(), not stopping on the end of a non-empty line."""
        p, r = self.inc(p)
        if r >= 1 and p.col:
            p, r = self.inc(p)
        return p, r

    def decl(self, p: Pos) -> tuple[Pos, int]:
        p, r = self.dec(p)
        if r == 1 and p.col:
            p, r = self.dec(p)
        return p, r

    def in_indent(self, p: Pos, extra: int) -> bool:
        """Only blanks before ``p`` (``extra`` 1: up to and including ``p``)."""
        s = self.lines[p.line]
        n = len(s) - len(s.lstrip(" \t"))
        return n >= p.col + extra


def _op_result(t: _Text, start: Pos, end: Pos, inclusive: bool) -> TextObject:
    """The text an operator gets from ``start`` to ``end`` (inclusive or exclusive), as Vim's
    operators adjust it (``:help exclusive``, ``:help exclusive-linewise``)."""
    lines = t.lines
    if not inclusive:
        if end.col == 0 and end.line > start.line:
            eline = end.line - 1
            if t.in_indent(start, 0):
                return TextObject(Pos(start.line, 0), Pos(eline, 0), linewise=True)
            if lines[eline]:
                return TextObject(start, Pos(eline, prev_col(lines[eline], len(lines[eline]))))
            end = Pos(eline, 0)       # still exclusive, on an empty line
            if eline == start.line:
                return TextObject(start, start, empty=True)
            return TextObject(start, Pos(eline - 1, len(lines[eline - 1])))
        if end <= start:
            return TextObject(start, start, empty=True)
        if end.col > 0:
            return TextObject(start, Pos(end.line, prev_col(lines[end.line], end.col)))
        return TextObject(start, Pos(end.line - 1, len(lines[end.line - 1])))
    # inclusive
    s = lines[end.line]
    if end.col >= len(s):
        if s:   # on the end of a non-empty line: up to its last character
            end = Pos(end.line, prev_col(s, len(s)))
        elif end.line == start.line:
            return TextObject(start, start, empty=True)
        else:   # on an empty line: the line break before it
            end = Pos(end.line - 1, len(lines[end.line - 1]))
    if end < start:
        return TextObject(start, start, empty=True)
    return TextObject(start, end)


def _vis(anchor: Pos, cur: Pos, linewise: bool = False) -> TextObject:
    if cur < anchor:
        return TextObject(cur, anchor, linewise=linewise, backward=True)
    return TextObject(anchor, cur, linewise=linewise)


# -- words --------------------------------------------------------------------------------------

def _back_in_line(t: _Text, p: Pos) -> Pos:
    """Back to the first character of the run (same class) that holds ``p``, in its line."""
    c = t.cl(p)
    while p.col > 0:
        q, _ = t.dec(p)
        if t.cl(q) != c:
            break
        p = q
    return p


def _skip_class(t: _Text, p: Pos, c: int, forward: bool) -> tuple[Pos, bool]:
    """Past the run of class ``c``. False: hit the end of the buffer."""
    step = t.inc if forward else t.dec
    while t.cl(p) == c:
        p, r = step(p)
        if r == -1:
            return p, False
    return p, True


def _next_word_start(t: _Text, p: Pos, eol: bool) -> tuple[Pos, bool]:
    """Like ``w``; ``eol``: stop at the end of the line."""
    c = t.cl(p)
    last_line = p.line == t.last()
    p, r = t.inc(p)
    if r == -1 or (r >= 1 and last_line):
        return p, False
    if r >= 1 and eol:
        return p, True
    if c != 0:
        while t.cl(p) == c:
            p, r = t.inc(p)
            if r == -1 or (r >= 1 and eol):
                return p, True
    while t.cl(p) == 0:
        if p.col == 0 and t.empty_line(p):
            break
        p, r = t.inc(p)
        if r == -1 or (r >= 1 and eol):
            return p, True
    return p, True


def _word_end(t: _Text, p: Pos) -> tuple[Pos, bool]:
    """Like ``e``, but from the last character of a word it stops on the run after it, and it
    stops on an empty line."""
    c = t.cl(p)
    p, r = t.inc(p)
    if r == -1:
        return p, False
    if t.cl(p) == c and c != 0:
        p, ok = _skip_class(t, p, c, True)
        if not ok:
            return p, False
    elif c == 0:
        while t.cl(p) == 0:
            if p.col == 0 and t.empty_line(p):
                return p, True
            p, r = t.inc(p)
            if r == -1:
                return p, False
        p, ok = _skip_class(t, p, t.cl(p), True)
        if not ok:
            return p, False
    p, _ = t.dec(p)
    return p, True


def _prev_word_start(t: _Text, p: Pos) -> tuple[Pos, bool]:
    """Like ``b``, stopping on the run before (and on an empty line)."""
    c = t.cl(p)
    p, r = t.dec(p)
    if r == -1:
        return p, False
    if c == t.cl(p) or c == 0:
        while t.cl(p) == 0:
            if p.col == 0 and t.empty_line(p):
                return p, True
            p, r = t.dec(p)
            if r == -1:
                return p, True
        p, ok = _skip_class(t, p, t.cl(p), False)
        if not ok:
            return p, True
    p, _ = t.inc(p)
    return p, True


def _prev_word_end(t: _Text, p: Pos) -> tuple[Pos, bool]:
    """Like ``ge``, stopping at the start of the line."""
    c = t.cl(p)
    p, r = t.dec(p)
    if r == -1:
        return p, False
    if r == 1:
        return p, True
    if c != 0:
        while t.cl(p) == c:
            p, r = t.dec(p)
            if r == -1 or r == 1:
                return p, True
    while t.cl(p) == 0:
        if p.col == 0 and t.empty_line(p):
            break
        p, r = t.dec(p)
        if r == -1 or r == 1:
            return p, True
    return p, True


def _word(t: _Text, cur: Pos, count: int, include: bool, visual: tuple[Pos, Pos] | None,
          visual_linewise: bool) -> TextObject | None:
    anchor = visual[0] if visual else cur
    p = cur
    start = cur
    include_white = False
    inclusive = True
    if visual is None or anchor == cur:
        p = start = _back_in_line(t, p)
        if (t.cl(p) == 0) == include:
            # on a blank run for "aw", on a word for "iw": to the end of the run after / this one
            p, ok = _word_end(t, p)
            if not ok:
                return None
        else:
            # on a word for "aw", on blanks for "iw": up to the next word's start
            p, _ = _next_word_start(t, p, True)
            if p.col == 0:
                p, _ = t.decl(p)
            else:
                p = Pos(p.line, prev_col(t.lines[p.line], p.col))
            include_white = include
        anchor = start
        count -= 1
    def fail() -> TextObject | None:
        # Vim beeps, but in Visual mode the cursor keeps where the failed step left it
        if visual is None or (p == cur and anchor == visual[0]):
            return None
        return _vis(anchor, p, visual_linewise)

    while count > 0:
        inclusive = True
        if visual is not None and p < anchor:
            p, r = t.decl(p)
            if r == -1:
                return fail()
            if include != (t.cl(p) != 0):
                p, ok = _prev_word_start(t, p)
                if not ok:
                    return fail()
            else:
                p, ok = _prev_word_end(t, p)
                if not ok:
                    return fail()
                p, _ = t.incl(p)
        else:
            p, r = t.incl(p)
            if r == -1:
                return fail()
            if include != (t.cl(p) == 0):
                p, ok = _next_word_start(t, p, True)
                if not ok and count > 1:
                    return fail()
                if p.col == 0:
                    inclusive = False
                else:
                    p = Pos(p.line, prev_col(t.lines[p.line], p.col))
            else:
                p, ok = _word_end(t, p)
                if not ok:
                    return fail()
        count -= 1
    if include_white and (t.cl(p) != 0 or (p.col == 0 and not inclusive)):
        # no white space after the word(s): take the white space before instead
        if start.col > 0:
            q = _back_in_line(t, Pos(start.line, prev_col(t.lines[start.line], start.col)))
            if t.cl(q) == 0 and q.col > 0:
                start = anchor = q
    if visual is not None:
        return _vis(anchor, p)
    return _op_result(t, start, p, inclusive)


# -- paragraphs ---------------------------------------------------------------------------------

def _line_white(t: _Text, ln: int) -> bool:
    return not t.lines[ln].strip(" \t")


def _in_macro(opt: str, s: str) -> bool:
    a = s[0] if s else ""
    b = s[1] if len(s) > 1 else ""
    for i in range(0, len(opt), 2):
        m0, m1 = opt[i], opt[i + 1] if i + 1 < len(opt) else ""
        if (m0 == a or (m0 == " " and a in ("", " "))) and \
                (m1 == b or (m1 in ("", " ") and (a == "" or b in ("", " ")))):
            return True
    return False


def _starts_ps(t: _Text, ln: int) -> bool:
    """A paragraph or section starts on this line (an empty line, a form feed, a nroff macro)."""
    s = t.lines[ln]
    if not s or s[0] == "\f":
        return True
    return s[0] == "." and (_in_macro(_SECTIONS, s[1:]) or _in_macro(_PARAGRAPHS, s[1:]))


def _paragraph(t: _Text, cur: Pos, count: int, include: bool, visual: tuple[Pos, Pos] | None,
               visual_linewise: bool) -> TextObject | None:
    last = t.last()
    sl = cur.line
    if visual is not None and visual[0].line != cur.line:
        return _paragraph_extend(t, cur, count, include, visual, visual_linewise)
    white_front = _line_white(t, sl)
    while sl > 0:
        if white_front:
            if not _line_white(t, sl - 1):
                break
        elif _line_white(t, sl - 1) or _starts_ps(t, sl):
            break
        sl -= 1
    el = sl
    while el <= last and _line_white(t, el):
        el += 1
    el -= 1
    i = count
    if not include and white_front:
        i -= 1
    while i > 0:
        i -= 1
        if el == last:
            return None
        do_white = False
        if not include:
            do_white = _line_white(t, el + 1)
        if include or not do_white:
            el += 1
            while el < last and not _line_white(t, el + 1) and not _starts_ps(t, el + 1):
                el += 1
        if i == 0 and white_front and include:
            break
        if include or do_white:
            while el < last and _line_white(t, el + 1):
                el += 1
    if not white_front and not _line_white(t, el) and include:
        while sl > 0 and _line_white(t, sl - 1):
            sl -= 1
    if visual is not None:
        if visual_linewise and sl == cur.line:
            return _paragraph_extend(t, cur, count, include, visual, visual_linewise)
        anchor = visual[0]
        a = anchor if anchor.line == sl else Pos(sl, 0)
        return TextObject(a, Pos(el, 0), linewise=True)
    return TextObject(Pos(sl, 0), Pos(el, 0), linewise=True)


def _paragraph_extend(t: _Text, cur: Pos, count: int, include: bool, visual: tuple[Pos, Pos],
                      visual_linewise: bool) -> TextObject | None:
    anchor = visual[0]
    last = t.last()
    sl = cur.line
    d = -1 if sl < anchor.line else 1
    edge = 0 if d < 0 else last
    for _ in range(count):
        if sl == edge:
            break
        prev_white = None
        for _t in range(2):
            sl += d
            white = _line_white(t, sl)
            if prev_white == white:
                sl -= d
                break
            while sl != edge:
                if white != _line_white(t, sl + d) or \
                        (not white and _starts_ps(t, sl + (1 if d > 0 else 0))):
                    break
                sl += d
            if not include or sl == edge:
                break
            prev_white = white
    # at the first or last line Vim beeps, but the cursor still goes to column 0
    if sl == cur.line and cur.col == 0:
        return None
    return _vis(anchor, Pos(sl, 0), visual_linewise)


# -- sentences ----------------------------------------------------------------------------------

def _is_white(c: str) -> bool:
    return c in (" ", "\t")


def _find_sentence(t: _Text, p: Pos, forward: bool) -> tuple[Pos, bool]:
    """Like ``)`` (forward) or ``(``: the start of the next / this-or-previous sentence."""
    step = t.incl if forward else t.decl
    noskip = False
    found = False
    if t.ch(p) == "":
        # on an empty line: skip up to a non-empty line
        while True:
            p, r = step(p)
            if r == -1 or t.ch(p) != "":
                break
        if forward:
            found = True
    elif forward and p.col == 0 and _starts_ps(t, p.line):
        if p.line == t.last():
            return p, False
        p = Pos(p.line + 1, 0)
        found = True
    elif not forward:
        p, _ = t.decl(p)
    if not found:
        # go back to the previous non-white, non-punctuation character
        found_dot = False
        while True:
            c = t.ch(p)
            if not (_is_white(c) or (c and c in ".!?)]\"'")):
                break
            q, r = t.decl(p)
            if r == -1 or (t.empty_line(q) and forward):
                break
            if found_dot:
                break
            if c in ".!?":
                found_dot = True
            if c in ")]\"'" and t.ch(q) not in tuple(".!?)]\"'"):
                break
            p, _ = t.decl(p)
        start_line = p.line
        while True:   # to the end of the sentence
            c = t.ch(p)
            if c == "" or (p.col == 0 and _starts_ps(t, p.line)):
                if not forward and p.line != start_line:
                    p = Pos(p.line + 1, 0)
                break
            if c in ".!?":
                q = p
                while True:
                    q, r = t.inc(q)
                    if r == -1:
                        break
                    c2 = t.ch(q)
                    if not (c2 and c2 in ")]\"'"):
                        break
                if r == -1 or t.ch(q) in ("", " ", "\t"):
                    p = q
                    if t.ch(p) == "":
                        p, _ = t.inc(p)
                    break
            p, r = step(p)
            if r == -1:
                noskip = True
                break
    while not noskip and _is_white(t.ch(p)):
        p, r = t.incl(p)
        if r == -1:
            break
    return p, True


def _first_blank(t: _Text, p: Pos) -> Pos:
    """Back to the first of the blanks before ``p``."""
    while True:
        q, r = t.decl(p)
        if r == -1:
            return p
        p = q
        if not _is_white(t.ch(p)):
            p, _ = t.incl(p)
            return p


def _sentence_fwd(t: _Text, p: Pos, count: int, at_start: bool) -> Pos:
    while count > 0:
        count -= 1
        p, _ = _find_sentence(t, p, True)
        if at_start:
            p = _first_blank(t, p)
        if count == 0 or at_start:
            p, _ = t.decl(p)
        at_start = not at_start
    return p


def _sentence(t: _Text, cur: Pos, count: int, include: bool,
              visual: tuple[Pos, Pos] | None, visual_linewise: bool) -> TextObject | None:
    start = cur
    nxt, _ = _find_sentence(t, cur, True)
    if visual is not None and visual[0] != cur:
        return _sentence_extend(t, cur, cur, nxt, count, include, visual[0], visual_linewise)
    pos = cur
    while _is_white(t.ch(pos)):
        pos, _ = t.incl(pos)
    if pos == nxt:
        # on the blanks just before a sentence: they are the first part
        start_blank = True
        start = _first_blank(t, start)
        p = nxt
    else:
        start_blank = False
        start, _ = _find_sentence(t, nxt, False)
        p = start
    if include:
        n = count * 2
    else:
        n = count - (1 if start_blank else 0)
    if n > 0:
        p = _sentence_fwd(t, p, n, True)
    else:
        p, _ = t.decl(p)
    if include:
        if start_blank:
            p = _first_blank(t, p)
            if _is_white(t.ch(p)):
                p, _ = t.decl(p)
        elif not _is_white(t.ch(p)):
            start = _first_blank(t, start)
    if visual is not None:
        if start == p:      # e.g. "is" on a single blank: extend instead of getting stuck
            return _sentence_extend(t, pos, start, p, count, include, visual[0], visual_linewise)
        return _vis(start, p)
    q, r = t.incl(p)
    if r == -1:
        return _op_result(t, start, p, True)
    return _op_result(t, start, q, False)


def _sentence_extend(t: _Text, pos: Pos, cur: Pos, p: Pos, count: int, include: bool,
                     anchor: Pos, linewise: bool) -> TextObject | None:
    """Visual mode with more than one character: grow the selection. ``cur``: where the
    selection's moving end starts from; ``p``: the cursor now (after a forward sentence
    search); ``pos``: the scan start for "where are we" (the first cursor, past blanks)."""
    if cur < anchor:
        at_start = True
        pos, _ = t.decl(pos)
        while pos < p:
            if not _is_white(t.ch(pos)):
                at_start = False
                break
            pos, _ = t.incl(pos)
        if not at_start:
            p, _ = _find_sentence(t, p, False)
            if p == cur:
                at_start = True
            else:
                p, _ = _find_sentence(t, p, True)
        if include:
            count *= 2
        while count > 0:
            count -= 1
            if at_start:
                p = _first_blank(t, p)
            if not at_start or (not include and not _is_white(t.ch(p))):
                p, _ = _find_sentence(t, p, False)
            at_start = not at_start
    else:
        pos, _ = t.incl(pos)
        at_start = True
        if pos != p:
            at_start = False
            while pos < p:
                if not _is_white(t.ch(pos)):
                    at_start = True
                    break
                pos, _ = t.incl(pos)
            if at_start:
                p, _ = _find_sentence(t, p, False)
            else:
                p = cur
        p = _sentence_fwd(t, p, count * 2 if include else count, at_start)
    return _vis(anchor, p, linewise)     # extending keeps the Visual mode, "V" too


# -- bracket blocks -----------------------------------------------------------------------------

def _escaped(s: str, col: int) -> bool:
    n = 0
    while col - n - 1 >= 0 and s[col - n - 1] == "\\":
        n += 1
    return n % 2 == 1


def _find_bracket(t: _Text, p: Pos, want: str, nest: str, forward: bool) -> Pos | None:
    """From ``p`` (not included), the first ``want`` not paired with a ``nest`` met before it.
    Backslash-escaped brackets do not count."""
    lines = t.lines
    ln, col = p
    depth = 0
    while True:
        if forward:
            col += 1
            if col >= len(lines[ln]):
                if ln == len(lines) - 1:
                    return None
                ln += 1
                col = -1
                continue
        else:
            col -= 1
            if col < 0:
                if ln == 0:
                    return None
                ln -= 1
                col = len(lines[ln])
                continue
        s = lines[ln]
        c = s[col]
        if c != want and c != nest:
            continue
        if _escaped(s, col):
            continue
        if c == nest:
            depth += 1
        elif depth == 0:
            return Pos(ln, col)
        else:
            depth -= 1


def _block(t: _Text, cur: Pos, count: int, include: bool, op: str, cl: str,
           visual: tuple[Pos, Pos] | None) -> TextObject | None:
    old_start = old_end = cur
    p = cur
    vis_fresh = visual is None or visual[0] == cur
    if vis_fresh:
        if op == "{":   # skip the indent
            while t.in_indent(p, 1):
                p, r = t.inc(p)
                if r != 0:
                    break
        if t.ch(p) == op:
            p = Pos(p.line, p.col + 1)
    elif visual[0] < cur:
        old_start = visual[0]
        p = visual[0]
    else:
        old_end = visual[0]
    start: Pos | None = None
    if _find_bracket(t, p, op, cl, False) is not None:
        for _ in range(count):
            q = _find_bracket(t, p, op, cl, False)
            if q is None:
                start = None
                break
            p = start = q
    else:
        for _ in range(count):
            q = _find_bracket(t, p, op, cl, True)
            if q is None:
                start = None
                break
            p = start = q
    if start is None:
        return None
    end = _find_bracket(t, start, cl, op, True)
    if end is None:
        return None
    sol = False
    while not include:
        start, _ = t.incl(start)
        sol = end.col == 0
        end, _ = t.decl(end)
        while t.in_indent(end, 1):
            sol = True
            end, r = t.decl(end)
            if r != 0:
                break
        # in Visual mode, when this is not bigger than before, take the next block out
        if visual is not None and not start < old_start and not old_end < end and start != end:
            q, _ = t.decl(old_start)
            s2 = _find_bracket(t, q, op, cl, False)
            if s2 is None:
                return None
            e2 = _find_bracket(t, s2, cl, op, True)
            if e2 is None:
                return None
            start, end = s2, e2
            old_start = old_end = Pos(-1, 0)   # exclude again; this round is accepted
            continue
        break
    if visual is not None:
        if end < start:     # nothing between the brackets: Vim beeps
            return None
        if sol and t.ch(end) != "":
            end, _ = t.inc(end)
        return TextObject(start, end)
    if sol:
        e, _ = t.incl(end)
        return _op_result(t, start, e, False)
    if start <= end:
        return _op_result(t, start, end, True)
    return TextObject(start, start, empty=True)


# -- quotes -------------------------------------------------------------------------------------

def _next_quote(s: str, col: int, q: str, escape: str | None) -> int:
    while True:
        if col >= len(s):
            return -1
        c = s[col]
        if escape and c in escape:
            col += 1
            if col >= len(s):
                return -1
        elif c == q:
            return col
        col += 1


def _prev_quote(s: str, col: int, q: str, escape: str | None) -> int:
    while col > 0:
        col -= 1
        n = 0
        if escape:
            while col - n > 0 and s[col - n - 1] in escape:
                n += 1
        if n & 1:
            col -= n
        elif s[col] == q:
            break
    return col


def _quote(t: _Text, cur: Pos, count: int, include: bool, q: str,
           visual: tuple[Pos, Pos] | None) -> TextObject | None:
    s = t.lines[cur.line]
    at = lambda i: s[i] if 0 <= i < len(s) else ""  # noqa: E731
    esc = _QUOTEESCAPE
    col_start = cur.col
    col_end = cur.col
    inside = False
    selected_quote = False
    vis_bef = False
    vis_empty = True
    anchor = visual[0] if visual else cur
    if visual is not None:
        if anchor.line != cur.line:
            return None
        vis_bef = anchor < cur
        vis_empty = anchor == cur
        if not vis_empty:
            if vis_bef:
                inside = anchor.col > 0 and at(anchor.col - 1) == q and at(cur.col) != "" \
                    and at(cur.col + 1) == q
                i, col_end = anchor.col, cur.col
            else:
                inside = cur.col > 0 and at(cur.col - 1) == q and at(anchor.col) != "" \
                    and at(anchor.col + 1) == q
                i, col_end = cur.col, anchor.col
            while i <= col_end:
                if at(i) == "":
                    break
                i += 1
                if at(i - 1) == q:
                    selected_quote = True
                    break
    if not vis_empty and at(col_start) == q:
        # already selecting something and on a quote: the next quoted string
        if vis_bef:
            col_start = _next_quote(s, col_start + 1, q, None)
            if col_start < 0:
                return None
            col_end = _next_quote(s, col_start + 1, q, esc)
            if col_end < 0:
                col_end, col_start = col_start, cur.col
        else:
            col_end = _prev_quote(s, col_start, q, None)
            if at(col_end) != q:
                return None
            col_start = _prev_quote(s, col_end, q, esc)
            if at(col_start) != q:
                col_start, col_end = col_end, cur.col
    elif at(col_start) == q or not vis_empty:
        first = col_start
        if not vis_empty:
            first = _next_quote(s, col_start, q, None) if vis_bef else _prev_quote(s, col_start, q, None)
        # which quote is the cursor on? pair them up from the line's start
        col_start = 0
        while True:
            col_start = _next_quote(s, col_start, q, None)
            if col_start < 0 or col_start > first:
                return None
            col_end = _next_quote(s, col_start + 1, q, esc)
            if col_end < 0:
                return None
            if col_start <= first <= col_end:
                break
            col_start = col_end + 1
    else:
        col_start = _prev_quote(s, col_start, q, esc)
        if at(col_start) != q:
            col_start = _next_quote(s, col_start, q, None)
            if col_start < 0:
                return None
        col_end = _next_quote(s, col_start + 1, q, esc)
        if col_end < 0:
            return None
    if include:
        if _is_white(at(col_end + 1)):
            while _is_white(at(col_end + 1)):
                col_end += 1
        else:
            while col_start > 0 and _is_white(at(col_start - 1)):
                col_start -= 1
    if not include and count < 2 and (vis_empty or not inside):
        col_start += 1
    ln = cur.line
    new_anchor = anchor
    if visual is not None:
        if vis_empty or (vis_bef and not selected_quote and (
                inside or (at(anchor.col) != q and (anchor.col == 0 or at(anchor.col - 1) != q)))):
            new_anchor = Pos(ln, col_start)
    # the end
    e = col_end
    grow = include or count > 1 or (not vis_empty and inside)
    if visual is not None:
        if grow:
            e = col_end + 1
        if vis_empty or vis_bef:
            e -= 1   # the cursor on the last character
            return _vis(new_anchor, Pos(ln, max(e, 0)))
        if inside or (not selected_quote and at(anchor.col) != q
                      and (at(anchor.col) == "" or at(anchor.col + 1) != q)):
            new_anchor = Pos(ln, e - 1)
        return _vis(new_anchor, Pos(ln, col_start))
    start = Pos(ln, col_start)
    if grow:
        e = col_end + 1
        if e >= len(s):   # on the end of the line: inclusive
            return _op_result(t, start, Pos(ln, len(s)), True)
    return _op_result(t, start, Pos(ln, e), False)


# -- tags ---------------------------------------------------------------------------------------

_TAG_START = r"<[^ \t>/!\n]+(?:[ \t\n][^>]*?[^/\n]>|(?=\n|\Z)|[ \t\n]?>)"
_TAG_END = r"</[^>]*>"


class _Flat:
    """The lines as one string, for the tag patterns, with offset <-> Pos."""

    def __init__(self, lines: list[str]) -> None:
        self.text = "\n".join(lines)
        self.starts = []
        o = 0
        for s in lines:
            self.starts.append(o)
            o += len(s) + 1

    def off(self, p: Pos) -> int:
        return self.starts[p.line] + p.col

    def pos(self, o: int) -> Pos:
        lo, hi = 0, len(self.starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.starts[mid] <= o:
                lo = mid
            else:
                hi = mid - 1
        return Pos(lo, o - self.starts[lo])


@lru_cache(maxsize=64)
def _pair_re(start: str, end: str, flags: int) -> re.Pattern[str]:
    return re.compile(f"({start})|({end})", flags)


def _search_pair(fl: _Flat, p: Pos, start: str, end: str, forward: bool, flags: int = 0) -> Pos | None:
    """Like Vim's searchpair(): the ``start`` (backward) or ``end`` (forward) that pairs with
    the cursor's level, skipping nested pairs. Matches at the cursor are not used."""
    rx = _pair_re(start, end, flags)
    o = fl.off(p)
    text = fl.text
    nest = 1
    rng = range(o + 1, len(text) + 1) if forward else range(o - 1, -1, -1)
    for i in rng:
        m = rx.match(text, i)
        if not m:
            continue
        is_start = m.group(1) is not None
        if forward == is_start:     # a nested pair
            nest += 1
        else:
            nest -= 1
            if nest == 0:
                return fl.pos(i)
    return None


def _in_html_tag(t: _Text, p: Pos, end_tag: bool) -> bool:
    s = t.lines[p.line]
    i = min(p.col, len(s))
    while i > 0:
        if i < len(s) and s[i] == "<":
            break
        i -= 1
        if s[i] == ">":
            break
    if i >= len(s) or s[i] != "<":
        return False
    if end_tag:
        return i + 1 < len(s) and s[i + 1] == "/"
    if i + 1 < len(s) and s[i + 1] == "/":
        return False
    q = Pos(p.line, i)
    lc = ""
    while True:
        q, r = t.inc(q)
        if r < 0:
            return False
        c = t.ch(q)
        if c == ">":
            break
        lc = c
    return lc != "/"


def _tag(t: _Text, cur: Pos, count_arg: int, include: bool,
         visual: tuple[Pos, Pos] | None) -> TextObject | None:
    fl = _Flat(t.lines)
    p = cur
    old_start = old_end = cur
    if visual is None:
        old_end, _ = t.decl(old_end)
    if visual is None or visual[0] == cur:
        while t.in_indent(p, 1):
            p, r = t.inc(p)
            if r != 0:
                break
        if _in_html_tag(t, p, False):
            while t.ch(p) != ">":
                p, r = t.inc(p)
                if r < 0:
                    break
        elif _in_html_tag(t, p, True):
            while t.ch(p) != "<":
                p, r = t.dec(p)
                if r < 0:
                    break
            p, _ = t.dec(p)
            old_end = p
    elif visual[0] < cur:
        old_start = visual[0]
        p = visual[0]
    else:
        old_end = visual[0]
    count = count_arg
    do_include = include
    inclusive = True
    while True:   # "again"
        for _ in range(count):
            q = _search_pair(fl, p, _TAG_START, _TAG_END, False)
            if q is None:
                return None
            p = q
        start = p
        nm, _ = t.inc(p)
        s = t.lines[nm.line]
        j = nm.col
        while j < len(s) and s[j] != ">" and not _is_white(s[j]):
            j += 1
        name = s[nm.col:j]
        if not name:
            return None
        n = re.escape(name)
        spat = f"<{n}\\b(?:[ \\t\\n][^>]*?[^/]>|[ \\t\\n]?>)"
        epat = f"</{n}>"
        e = _search_pair(fl, nm, spat, epat, True, re.IGNORECASE)
        if e is None or e < old_end:
            count = 1
            p = start
            continue
        p = e
        if do_include:
            while t.ch(p) != ">":
                p, r = t.inc(p)
                if r < 0:
                    break
        else:
            if t.ch(p) == "<" and visual is None and p.col == 0:
                inclusive = False
            elif t.ch(p) == "<":
                p, _ = t.dec(p)
        end = p
        if not do_include:
            q = start
            while True:
                q, r = t.inc(q)
                if r < 0:
                    break
                if t.ch(q) == ">":
                    q, _ = t.inc(q)
                    start = q
                    break
            if visual is not None and start == old_start and end == old_end:
                do_include = True
                p = old_start
                count = count_arg
                continue
        break
    if visual is not None:
        c = start if end < start else end
        return TextObject(start, c)
    if end < start:
        return TextObject(start, start, empty=True)
    if not inclusive:
        # the end tag starts a line: the line break before it is taken, and (unlike other
        # exclusive objects) Vim does not move the end back or make it linewise
        if end == start:
            return TextObject(start, start, empty=True)
        return TextObject(start, Pos(end.line - 1, len(t.lines[end.line - 1])))
    return _op_result(t, start, end, True)
