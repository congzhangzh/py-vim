"""Characters as Vim's motions see them: word classes ('iskeyword'), blanks, and the
grapheme-cluster bounds the cursor must respect.

Class numbers follow Vim's idea (``:help word``): 0 blank, 1 punctuation, 2 keyword
characters; characters above 0xff get a class per script (CJK ideographs, kana, hangul...), so
"中文" is one word and "中文abc" is two; emoji are class 3.
"""
from __future__ import annotations

import unicodedata
from functools import lru_cache

from py_vim.term.text import graphemes

DEFAULT_ISKEYWORD = "@,48-57,_,192-255"


@lru_cache(maxsize=32)
def _keyword_set(spec: str) -> tuple[frozenset[int], bool]:
    """(the code points below 256 that are keyword characters, '@' given)."""
    out: set[int] = set()
    alpha = False
    parts = spec.split(",")
    i = 0
    while i < len(parts):
        p = parts[i]
        if p == "" and i + 1 < len(parts) and parts[i + 1] == "":   # ",," means a comma
            out.add(ord(","))
            i += 2
            continue
        neg = p.startswith("^") and len(p) > 1
        if neg:
            p = p[1:]
        if p == "@":
            items = {c for c in range(256) if chr(c).isalpha()}
            alpha = not neg
        elif p == "@-@":
            items = {ord("@")}
        elif "-" in p[1:]:
            a, b = p.split("-", 1) if not p.startswith("-") else ("-", p[2:])
            lo = int(a) if a.isdigit() else ord(a)
            hi = int(b) if b.isdigit() else ord(b)
            items = set(range(lo, hi + 1))
        elif p.isdigit():
            items = {int(p)}
        elif len(p) == 1:
            items = {ord(p)}
        else:
            items = set()
        if neg:
            out -= items
        else:
            out |= items
        i += 1
    return frozenset(out), alpha


# ranges above 0xff with a class of their own (Vim's utf_class idea)
_RANGES = (
    (0x037e, 0x037e, 1), (0x0387, 0x0387, 1), (0x055a, 0x055f, 1), (0x0589, 0x0589, 1),
    (0x2000, 0x200b, 0), (0x200c, 0x2027, 1), (0x2028, 0x2029, 0), (0x202a, 0x202e, 1),
    (0x202f, 0x202f, 0), (0x2030, 0x205e, 1), (0x205f, 0x205f, 0), (0x2060, 0x27ff, 1),
    (0x2070, 0x207f, 0x2070), (0x2080, 0x2094, 0x2080), (0x20a0, 0x27ff, 1),
    (0x2800, 0x28ff, 0x2800), (0x2900, 0x2998, 1), (0x29d8, 0x29db, 1), (0x29fc, 0x29fd, 1),
    (0x2e00, 0x2e7f, 1), (0x3000, 0x3000, 0), (0x3001, 0x3020, 1), (0x3030, 0x3030, 1),
    (0x303d, 0x303d, 1), (0x3040, 0x309f, 0x3040), (0x30a0, 0x30ff, 0x30a0),
    (0x3300, 0x9fff, 0x4e00), (0xac00, 0xd7a3, 0xac00), (0xf900, 0xfaff, 0x4e00),
    (0xfd3e, 0xfd3f, 1), (0xfe30, 0xfe6b, 1), (0xff00, 0xff0f, 1), (0xff1a, 0xff20, 1),
    (0xff3b, 0xff40, 1), (0xff5b, 0xff65, 1), (0x1d000, 0x1d24f, 1), (0x1d400, 0x1d7ff, 1),
    (0x1f000, 0x1faff, 3), (0x20000, 0x2a6df, 0x4e00), (0x2a700, 0x2b73f, 0x4e00),
    (0x2b740, 0x2b81f, 0x4e00), (0x2f800, 0x2fa1f, 0x4e00),
)


@lru_cache(maxsize=4096)
def _wide_class(o: int) -> int:
    for lo, hi, cls in _RANGES:
        if lo <= o <= hi:
            return cls
    if 0x2600 <= o <= 0x27bf:
        return 3
    cat = unicodedata.category(chr(o))
    if cat.startswith("Z"):
        return 0
    if cat[0] in "PS":
        return 1
    return 2


def cls(ch: str, iskeyword: str = DEFAULT_ISKEYWORD, big: bool = False) -> int:
    """The class of the first character of ``ch``. ``big``: WORDs (blank or not)."""
    if not ch:
        return 0
    o = ord(ch[0])
    if ch[0] in " \t":
        return 0
    if big:
        return 0 if ch[0] in " \t" else 1
    if o < 256:
        keys, _ = _keyword_set(iskeyword)
        return 2 if o in keys else 1
    if 0x3000 == o or 0x2000 <= o <= 0x200b:
        return 0
    return _wide_class(o)


def is_keyword(ch: str, iskeyword: str = DEFAULT_ISKEYWORD) -> bool:
    return cls(ch, iskeyword) >= 2


def is_blank(ch: str) -> bool:
    return ch in (" ", "\t")


def first_nonblank(line: str) -> int:
    i = 0
    while i < len(line) and line[i] in " \t":
        i += 1
    return i


# -- grapheme clusters --------------------------------------------------------------------------

@lru_cache(maxsize=1024)
def cluster_starts(line: str) -> tuple[int, ...]:
    """The character offsets where a grapheme cluster starts (every offset for ASCII)."""
    if line.isascii():
        return tuple(range(len(line)))
    out = []
    i = 0
    for g in graphemes(line):
        out.append(i)
        i += len(g)
    return tuple(out)


def cluster_start(line: str, col: int) -> int:
    """The start of the cluster that holds ``col`` (``col`` itself for ASCII)."""
    if col <= 0 or line.isascii() or col >= len(line):
        return col
    starts = cluster_starts(line)
    lo, hi = 0, len(starts) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if starts[mid] <= col:
            lo = mid
        else:
            hi = mid - 1
    return starts[lo]


def next_col(line: str, col: int) -> int:
    """The start of the cluster after the one at ``col`` (may be ``len(line)``)."""
    if line.isascii():
        return col + 1
    for s in cluster_starts(line):
        if s > col:
            return s
    return len(line)


def prev_col(line: str, col: int) -> int:
    """The start of the cluster before the one at ``col`` (0 stays 0)."""
    if col <= 0:
        return 0
    if line.isascii():
        return col - 1
    return cluster_start(line, col - 1)


def last_col(line: str) -> int:
    """The start of the last cluster: where Normal mode's cursor stops (0 on an empty line)."""
    if not line:
        return 0
    return prev_col(line, len(line))
