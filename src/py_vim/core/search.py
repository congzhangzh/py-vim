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
    """``"two/e"`` -> (``"two"``, ``"e"``); an escaped separator stays in the pattern."""
    i = 0
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == sep:
            return text[:i], text[i + 1:]
        i += 1
    return text, None


def find(lines: list[str], rx: re.Pattern, start: Pos, forward: bool, count: int = 1,
         wrapscan: bool = True, accept_at_cursor: bool = False) -> tuple[Pos, Pos, bool]:
    """The count-th match after (before) ``start``: (match start, match end exclusive,
    wrapped). Raises SearchError when there is none."""
    pos = start
    wrapped = False
    n = len(lines)
    for k in range(count):
        found = None
        if forward:
            # the rest of the cursor line, then the following lines, then wrap
            order = [(pos.line, pos.col + (0 if accept_at_cursor and k == 0 else 1))]
            order += [(ln, 0) for ln in range(pos.line + 1, n)]
            wrap_order = [(ln, 0) for ln in range(0, pos.line + 1)]
            for seq, wraps in ((order, False), (wrap_order, True)):
                if wraps and not wrapscan:
                    break
                for ln, c0 in seq:
                    s = lines[ln]
                    m = _search_from(rx, s, c0)
                    if wraps and ln == pos.line and m and m.start() > pos.col:
                        m = None if m.start() > pos.col else m
                    if m:
                        found = (ln, m)
                        break
                if found:
                    wrapped = wrapped or wraps
                    break
        else:
            order = [(pos.line, pos.col)] + [(ln, None) for ln in range(pos.line - 1, -1, -1)]
            wrap_order = [(ln, None) for ln in range(n - 1, pos.line - 1, -1)]
            for seq, wraps in ((order, False), (wrap_order, True)):
                if wraps and not wrapscan:
                    break
                for ln, lim in seq:
                    m = _last_before(rx, lines[ln], lim)
                    if m:
                        found = (ln, m)
                        break
                if found:
                    wrapped = wrapped or wraps
                    break
        if not found:
            if not wrapscan:
                raise SearchError("E385" if forward else "E384",
                                  "Search hit BOTTOM without match for: " if forward else
                                  "Search hit TOP without match for: ")
            raise SearchError("E486", "Pattern not found: ")
        ln, m = found
        pos = Pos(ln, m.start())
        end = _end_pos(lines, ln, m)
    return pos, end, wrapped


def _search_from(rx: re.Pattern, s: str, c0: int):
    if c0 > len(s):
        return None
    return rx.search(s, c0)


def _last_before(rx: re.Pattern, s: str, limit: int | None):
    """The last match in ``s`` that starts before ``limit`` (None: anywhere)."""
    best = None
    i = 0
    while i <= len(s):
        m = rx.search(s, i)
        if not m or (limit is not None and m.start() >= limit):
            break
        best = m
        i = m.start() + 1
    return best


def _end_pos(lines, ln: int, m) -> Pos:
    return Pos(ln, m.end())


def word_pattern(word: str, whole: bool, iskeyword_word: bool) -> str:
    """``*``/``#``: the pattern for the word under the cursor (``\\<word\\>`` for keywords)."""
    esc = "".join("\\" + c if c in "\\/.*$^~[]" else c for c in word)
    if whole and iskeyword_word:
        return "\\<" + esc + "\\>"
    return esc
