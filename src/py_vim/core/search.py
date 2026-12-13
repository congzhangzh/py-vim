"""Search in a buffer: ``/ ? n N * #``, offsets (``/pat/e+1``), 'wrapscan'.

Patterns are Vim's, compiled by ``py_vim.ex.pattern.compile`` (the ex area). Until that is
there, a small stand-in takes literal text plus ``\\< \\> ^ $ . * [..] \\c \\C``, and refuses
anything else (``PatternError``): never a wrong match.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from py_vim.core.buffer import Pos


class PatternError(ValueError):
    pass


class SearchError(Exception):
    """E486 (not found), E384/E385 (hit top/bottom without 'wrapscan')."""

    def __init__(self, code: str, text: str):
        super().__init__(f"{code}: {text}")
        self.code = code


def compile_pattern(pat: str, *, ignorecase=False, smartcase=False, magic=True,
                    iskeyword: str | None = None) -> re.Pattern:
    try:
        from py_vim.ex import pattern as expat  # type: ignore[attr-defined]
        fn = expat.compile
    except Exception:   # noqa: BLE001 - ex not there yet
        fn = None
    if fn is not None:
        try:
            return fn(pat, ignorecase=ignorecase, smartcase=smartcase, magic=magic)
        except Exception as e:   # noqa: BLE001 - ex's PatternError, shown as an error
            raise PatternError(str(e)) from e
    return _standin(pat, ignorecase=ignorecase, smartcase=smartcase)


_KW = r"[0-9A-Za-z_À-ÿĀ-\U0010ffff]"


def _standin(pat: str, *, ignorecase: bool, smartcase: bool) -> re.Pattern:
    out: list[str] = []
    icase: bool | None = None
    i = 0
    has_upper = False
    while i < len(pat):
        c = pat[i]
        if c == "\\":
            if i + 1 >= len(pat):
                out.append(re.escape("\\"))
                i += 1
                continue
            n = pat[i + 1]
            if n == "<":
                out.append(rf"(?<!{_KW})(?={_KW})")
            elif n == ">":
                out.append(rf"(?<={_KW})(?!{_KW})")
            elif n == "c":
                icase = True
            elif n == "C":
                icase = False
            elif n in "\\/.*[]~^$":
                out.append(re.escape(n))
            else:
                raise PatternError(f"E867: pattern item \\{n} needs the pattern translator (ex)")
            i += 2
            continue
        if c == "^" and i == 0:
            out.append("^")
        elif c == "$" and i == len(pat) - 1:
            out.append("$")
        elif c == ".":
            out.append(".")
        elif c == "*" and i > 0:
            out.append("*")
        elif c == "[":
            j = pat.find("]", i + 2 if i + 1 < len(pat) and pat[i + 1] in "^]" else i + 1)
            if j < 0:
                out.append(re.escape(c))
            else:
                body = pat[i + 1:j]
                if "\\" in body or "[:" in body:
                    raise PatternError("E867: this [] needs the pattern translator (ex)")
                out.append("[" + body.replace("[", r"\[") + "]")
                i = j + 1
                continue
        elif c == "~":
            raise PatternError("E867: ~ needs the pattern translator (ex)")
        else:
            if c.isupper():
                has_upper = True
            out.append(re.escape(c))
        i += 1
    if icase is None:
        icase = ignorecase and not (smartcase and has_upper)
    return re.compile("".join(out), re.IGNORECASE if icase else 0)


@dataclass(slots=True)
class Offset:
    """A search offset: ``e``/``s``/``b`` with a number, or a line offset."""
    kind: str = ""        # "" (lines) | "e" | "s"
    n: int = 0
    given: bool = False   # any offset at all (a line offset makes the motion linewise)

    @classmethod
    def parse(cls, s: str) -> "Offset":
        if not s:
            return cls()
        kind = ""
        if s[0] in "esb":
            kind = "s" if s[0] == "b" else s[0]
            s = s[1:]
        n = 0
        if s:
            if s in "+-":
                n = 1 if s == "+" else -1
            else:
                try:
                    n = int(s)
                except ValueError:
                    n = 0
        return cls(kind, n, True)


def split_offset(text: str, sep: str) -> tuple[str, str | None]:
    """``"two/e"`` -> (``"two"``, ``"e"``); an escaped separator stays in the pattern (ex's
    split_delim when it is there: it skips ``[...]`` and turns ``\\?`` into ``?`` for ``?``)."""
    P = _pattern_api()
    if P is not None and hasattr(P, "split_delim"):
        return P.split_delim(text, sep)
    i = 0
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == sep:
            return text[:i], text[i + 1:]
        i += 1
    return text, None


def _pattern_api():
    try:
        from py_vim.ex import pattern as P  # type: ignore[attr-defined]
    except Exception:   # noqa: BLE001 - ex not there: the stand-in's plain matches
        return None
    return P


def span(m) -> tuple[int, int]:
    """Where Vim's match is (``\\zs`` / ``\\ze`` honoured when ex's patterns are in use)."""
    P = _pattern_api()
    if P is not None and hasattr(P, "span"):
        return P.span(m)
    return m.start(), m.end()


def _crosses(rx) -> bool:
    P = _pattern_api()
    return bool(P is not None and hasattr(P, "crosses_lines") and P.crosses_lines(rx))


def _matches_in(rx, s: str):
    """The matches in ``s`` as (start, end) spans, in order and not overlapping: after a
    match the search goes on from its end (Vim's 'cpoptions' flag c, in the default). Each
    search sees the whole string, so a lookbehind or ``^`` sees the text before it."""
    i = 0
    last = -1
    n = len(s)
    while i <= n:
        m = rx.search(s, i)
        if not m:
            return
        a, b = span(m)
        if a != last and a >= 0:
            yield a, b
            last = a
        i = max(m.end(), m.start() + 1)


def all_matches(lines: list[str], rx) -> list[tuple[Pos, Pos]]:
    """Every match in the buffer, (start, end exclusive), for highlighting and ``:s``-like use."""
    out = []
    if _crosses(rx):
        text = "\n".join(lines) + "\n"
        starts = _line_starts(lines)
        for a, b in _matches_in(rx, text):
            out.append((_to_pos(starts, lines, a), _to_pos(starts, lines, b)))
        return out
    for ln, s in enumerate(lines):
        for a, b in _matches_in(rx, s):
            out.append((Pos(ln, a), Pos(ln, b)))
    return out


def _line_starts(lines: list[str]) -> list[int]:
    out, k = [], 0
    for s in lines:
        out.append(k)
        k += len(s) + 1
    return out


def _to_pos(starts: list[int], lines: list[str], idx: int) -> Pos:
    import bisect
    ln = bisect.bisect_right(starts, idx) - 1
    ln = min(max(ln, 0), len(lines) - 1)
    return Pos(ln, min(idx - starts[ln], len(lines[ln]) + 1))


def find(lines: list[str], rx: re.Pattern, start: Pos, forward: bool, count: int = 1,
         wrapscan: bool = True, accept_at_cursor: bool = False) -> tuple[Pos, Pos, bool]:
    """The count-th match after (before) ``start``: (match start, match end exclusive,
    wrapped). Raises SearchError when there is none."""
    pos = start
    wrapped = False
    end = start
    for k in range(count):
        got = _find_one(lines, rx, pos, forward, wrapscan, accept_at_cursor and k == 0)
        if got is None:
            if not wrapscan:
                raise SearchError("E385" if forward else "E384",
                                  "Search hit BOTTOM without match for: " if forward else
                                  "Search hit TOP without match for: ")
            raise SearchError("E486", "Pattern not found: ")
        pos, end, w = got
        wrapped = wrapped or w
    return pos, end, wrapped


def _find_one(lines, rx, pos: Pos, forward: bool, wrapscan: bool, at_cursor: bool):
    if _crosses(rx):
        ms = all_matches(lines, rx)
        if forward:
            after = [m for m in ms if (m[0] >= pos if at_cursor else m[0] > pos)]
            if after:
                return after[0][0], after[0][1], False
            if wrapscan and ms:
                return ms[0][0], ms[0][1], True
        else:
            before = [m for m in ms if m[0] < pos]
            if before:
                return before[-1][0], before[-1][1], False
            if wrapscan and ms:
                return ms[-1][0], ms[-1][1], True
        return None
    n = len(lines)
    if forward:
        for ln in range(pos.line, n):
            for a, b in _matches_in(rx, lines[ln]):
                if ln > pos.line or a > pos.col or (at_cursor and a == pos.col):
                    return Pos(ln, a), Pos(ln, b), False
        if wrapscan:
            for ln in range(0, pos.line + 1):
                for a, b in _matches_in(rx, lines[ln]):
                    if ln < pos.line or a <= pos.col:
                        return Pos(ln, a), Pos(ln, b), True
        return None
    for ln in range(pos.line, -1, -1):
        best = None
        for a, b in _matches_in(rx, lines[ln]):
            if ln < pos.line or a < pos.col:
                best = (a, b)
        if best:
            return Pos(ln, best[0]), Pos(ln, best[1]), False
    if wrapscan:
        for ln in range(n - 1, pos.line - 1, -1):
            best = None
            for a, b in _matches_in(rx, lines[ln]):
                if ln > pos.line or a >= pos.col:
                    best = (a, b)
            if best:
                return Pos(ln, best[0]), Pos(ln, best[1]), True
    return None


def word_pattern(word: str, whole: bool, iskeyword_word: bool) -> str:
    """``*``/``#``: the pattern for the word under the cursor (``\\<word\\>`` for keywords)."""
    esc = "".join("\\" + c if c in "\\/.*$^~[]" else c for c in word)
    if whole and iskeyword_word:
        return "\\<" + esc + "\\>"
    return esc
