"""Vim's pattern syntax, translated to Python's ``re``: the common cases, and an error for the rest.

    rx = compile(r"\\<foo\\>", ignorecase=True)       # an re.Pattern
    m = rx.search(line, col)
    start, end = span(m)                            # \\zs and \\ze honoured
    group(m, 1)                                     # Vim's \\1

The rule is **never a wrong match**: what is translated matches exactly what Vim matches (the
pattern oracle, tests/ex/, holds it to real Vim), and anything else raises ``PatternError``.

How the translation reads a pattern (Vim's documented rules, ``:help pattern``):

- Four magic levels, ``\\v`` very magic, ``\\m`` magic (the default), ``\\M`` nomagic, ``\\V`` very
  nomagic; a backslash toggles whether a character that can be special is special.
- ``^`` is start-of-line only at the start of a branch (after ``\\( \\%( \\| \\& \\n``), ``$`` only at
  its end (before ``\\| \\) \\& \\n`` or the end); elsewhere they are literal (in ``\\v`` always
  anchors; in ``\\V`` only ``\\^ \\$`` are).
- ``*`` at the start of a branch, or right after a starting ``^``, is a literal ``*``.
- The class atoms (``\\k \\i \\f \\p \\a \\l \\u ... [:alpha:] ...``) and ``\\< \\>`` use the
  character classes measured from real Vim (``_classes.py``, made by tests/ex/gen_classes.py),
  so they agree with Vim on every code point, CJK and emoji included. Class atoms ignore
  'ignorecase' (as in Vim); ranges like ``[a-z]`` follow it.
- A match is made against one line, or, when the pattern can cross lines (``\\n \\_x \\%^ \\%$``;
  ``crosses_lines(rx)`` says so), against **all the lines joined with "\\n", plus a final "\\n"**
  (``"\\n".join(lines) + "\\n"``: in Vim ``\\n`` matches at the end of the last line too).
  Negated classes never match the newline, as in Vim (only the ``\\_`` forms do).

Python's groups: Vim's ``\\1``..``\\9`` are the named groups ``g1``..``g9``; ``\\zs`` and ``\\ze``
are empty groups ``zs`` and ``ze``. Read them with ``group()`` and ``span()``, not ``m.group(n)``.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from functools import lru_cache

from py_vim.ex._classes import ATOMS, CHARCLASS
from py_vim.ex.errors import ExError

__all__ = ["PatternError", "compile", "span", "group", "crosses_lines", "has_upper",
           "split_delim", "iter_line"]


class PatternError(ExError):
    """A pattern Vim rejects (Vim's E-number), or one py-vim does not translate
    (``unsupported`` is True: E383 with the reason)."""

    def __init__(self, code: int, text: str, *, unsupported: bool = False):
        super().__init__(code, text)
        self.unsupported = unsupported


def _unsupported(what: str) -> PatternError:
    return PatternError(383, f"Invalid search string: {what} (not supported by py-vim yet)",
                        unsupported=True)


# ---------------------------------------------------------------------------------------------
# character sets from the measured classes

_NL = 0x0A


def _cp(c: int) -> str:
    return f"\\U{c:08x}" if c > 0xFFFF else f"\\u{c:04x}"


def _set_body(ranges) -> str:
    return "".join(_cp(a) if a == b else f"{_cp(a)}-{_cp(b)}" for a, b in ranges)


def _without_nl(ranges) -> list[tuple[int, int]]:
    out = []
    for a, b in ranges:
        if a <= _NL <= b:
            if a < _NL:
                out.append((a, _NL - 1))
            if _NL < b:
                out.append((_NL + 1, b))
        else:
            out.append((a, b))
    return out


_CLASS_LETTERS = "iIkKfFpPsSdDwWaAlLuUxXoOhH"
_POSIX = {name[2:-2] for name in ATOMS if name.startswith("[:")}


def _atom_ranges(name: str, newline: bool) -> list[tuple[int, int]]:
    r = _without_nl(ATOMS[name])
    return r + [(_NL, _NL)] if newline else r


def _word_sets() -> list[str]:
    by_class: dict[int, list[tuple[int, int]]] = {}
    for a, b, k in CHARCLASS:
        if k >= 2:
            by_class.setdefault(k, []).append((a, b))
    return [f"[{_set_body(r)}]" for _, r in sorted(by_class.items())]


_WORD_SETS = _word_sets()
# start of a word: the next character is a word character (class >= 2) of a class other than
# the one before it; the end of a word: the reverse (Vim's \< and \>, word motions alike)
_BOW = "(?-i:" + "|".join(f"(?<!{s})(?={s})" for s in _WORD_SETS) + ")"
_EOW = "(?-i:" + "|".join(f"(?<={s})(?!{s})" for s in _WORD_SETS) + ")"

_ML_MARK = "(?#ml)"     # put first in a pattern that can match across lines


# ---------------------------------------------------------------------------------------------
# the translator

_TOGGLE = frozenset("()|+=?{@%<>&.[~*")      # the characters a backslash makes (un)special
_PLAIN_OPS = {"v": frozenset("()|+=?{@%<>&.[~*"), "m": frozenset(".[~*"),
              "M": frozenset(), "V": frozenset()}
_MULTI = frozenset("*+=?{@")
_CHAR_ESC = {"t": "\t", "e": "\x1b", "r": "\r", "b": "\x08"}
_LEVELS = frozenset("vmMV")
_ZW = "zw"          # an item no multi may follow (anchors, \< \>, \zs \ze)
_UNIT = "unit"      # an atom a multi may follow
_DONE = "done"      # an atom that already has its multi


class _Parser:
    def __init__(self, pat: str, magic: bool, prev_sub: str | None, joined: bool = False):
        self.joined = joined        # 2nd pass of a pattern that crosses lines (see compile())
        self.star_misplaced = False  # the next branch start follows \%( : '*' there is E866
        self.s = pat
        self.i = 0
        self.level = "m" if magic else "M"
        self.prev_sub = prev_sub
        self.case: str | None = None        # "c" or "C" from \c \C
        self.ngroups = 0
        self.depth = 0
        self.zs = self.ze = False
        self.multiline = False

    # -- tokens --------------------------------------------------------------------------

    def token(self) -> tuple[str, str, int]:
        """(kind, value, end): kind lit (a character), op (a special character), bs (a backslash
        and a letter, digit or _), eof."""
        s, i = self.s, self.i
        if i >= len(s):
            return "eof", "", i
        c = s[i]
        if c == "\\":
            if i + 1 >= len(s):
                return "lit", "\\", i + 1            # a trailing backslash is itself
            d = s[i + 1]
            if d in _TOGGLE:
                return ("lit" if d in _PLAIN_OPS[self.level] else "op"), d, i + 2
            if d in "^$":
                return ("op" if self.level == "V" else "lit"), d, i + 2
            if d == "_" or (d.isascii() and d.isalnum()) or not d.isascii():
                return "bs", d, i + 2
            return "lit", d, i + 2
        if c in "^$":
            return ("lit" if self.level == "V" else "op"), c, i + 1
        if c in _PLAIN_OPS[self.level]:
            return "op", c, i + 1
        return "lit", c, i + 1

    def dollar_ends(self) -> bool:
        """Is the '$' just read at the end of a branch (so an anchor in \\m and \\M)?"""
        s, i = self.s, self.i
        very = self.level == "v"
        while s.startswith("\\", i) and i + 1 < len(s) and s[i + 1] in "cCmMvVZ":
            if s[i + 1] == "v":
                very = True
            elif s[i + 1] in "mMV":
                very = False
            i += 2
        if i >= len(s):
            return True
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] in "|&)n":
            return True
        return very and s[i] in "|&)"

    # -- structure -----------------------------------------------------------------------

    def parse(self) -> str:
        body = self.alternation()
        kind, v, _ = self.token()
        if kind == "op" and v == ")":
            raise PatternError(55, "Unmatched \\)" if self.level != "v" else "Unmatched )")
        assert kind == "eof", (kind, v)
        return body

    def alternation(self) -> str:
        branches = [self.branch()]
        while True:
            kind, v, j = self.token()
            if kind == "op" and v == "|":
                self.i = j
                branches.append(self.branch())
                continue
            return "|".join(branches)

    def branch(self) -> str:
        concats = [self.concat()]
        while True:
            kind, v, j = self.token()
            if kind == "op" and v == "&":
                self.i = j
                concats.append(self.concat())
                continue
            break
        return "".join(f"(?={c})" for c in concats[:-1]) + concats[-1]

    def concat(self) -> str:
        items: list[list[str]] = []          # [python, kind]
        at_start = True
        after_bol = False                    # just after a '^' that started the branch
        star_misplaced, self.star_misplaced = self.star_misplaced, False
        while True:
            kind, v, j = self.token()
            if kind == "eof" or (kind == "op" and v in "|&)"):
                break
            self.i = j
            if kind == "op" and v in _MULTI:
                if v == "*" and (at_start and star_misplaced):
                    raise PatternError(866, "Misplaced *")
                if v == "*" and (at_start or after_bol):
                    items.append(["\\*", _UNIT])
                    at_start = after_bol = False
                    continue
                if not items:
                    raise PatternError(866, f"Misplaced {v}")
                if items[-1][1] == _ZW:
                    raise _unsupported(f"a multi ({v}) after an anchor, \\< \\> or \\zs")
                if items[-1][1] == _DONE:
                    raise PatternError(871, "Can't have a multi follow a multi")
                items[-1] = self.multi(v, items[-1][0])
                continue
            got = self.atom(kind, v, at_start)
            if got is None:                       # \c \C \v \m \M \V: nothing to match
                continue
            items.append(list(got))
            # after a starting '^' a '*' is a literal ('^*'), a second '^' too ('^^')
            after_bol = at_start and got == ("^", _ZW)
            at_start = kind == "bs" and v == "n"
        return "".join(p for p, _ in items)

    # -- multis --------------------------------------------------------------------------

    def multi(self, v: str, atom: str) -> list[str]:
        if v == "*":
            return [atom + "*", _DONE]
        if v == "+":
            return [atom + "+", _DONE]
        if v in "=?":
            return [atom + "?", _DONE]
        if v == "{":
            return [atom + self.brace(), _DONE]
        # v == "@"
        s, i = self.s, self.i
        if s.startswith(">", i):
            self.i = i + 1
            return [f"(?>{atom})", _DONE]
        if s.startswith("=", i):
            self.i = i + 1
            return [f"(?={atom})", _DONE]
        if s.startswith("!", i):
            self.i = i + 1
            return [f"(?!{atom})", _DONE]
        if s.startswith("<=", i):
            self.i = i + 2
            return [f"(?<={atom})", _DONE]
        if s.startswith("<!", i):
            self.i = i + 2
            return [f"(?<!{atom})", _DONE]
        if i < len(s) and s[i].isdigit():
            raise _unsupported("\\@N<= (a look-behind limit)")
        raise PatternError(869, f"Unknown operator after \\@: {s[i:i + 1]}")

    def brace(self) -> str:
        s, i = self.s, self.i
        close = s.find("}", i)
        if close < 0:
            raise PatternError(554, "Syntax error in \\{...}")
        body = s[i:close]
        if body.endswith("\\"):
            body = body[:-1]
        m = re.fullmatch(r"(-?)(\d*)(?:(,)(\d*))?", body)
        if not m:
            raise PatternError(554, "Syntax error in \\{...}")
        self.i = close + 1
        lazy, lo, comma, hi = m.group(1), m.group(2), m.group(3), m.group(4)
        if not comma:
            q = f"{{{int(lo)}}}" if lo else "*"
            return q + "?" if lazy and not lo else q
        a = int(lo) if lo else 0
        b = int(hi) if hi else None
        if b is not None and a > b:
            a, b = b, a
        q = f"{{{a},{'' if b is None else b}}}"
        return q + "?" if lazy else q

    # -- atoms ---------------------------------------------------------------------------

    def atom(self, kind: str, v: str, at_start: bool) -> tuple[str, str] | None:
        if kind == "lit":
            return re.escape(v), _UNIT
        if kind == "op":
            if v == "^":
                if self.level == "v" or at_start:
                    return self.bol(), _ZW
                if self.level == "V":
                    raise _unsupported("\\V\\^ after the start")
                return "\\^", _UNIT
            if v == "$":
                if self.level == "v" or self.dollar_ends():
                    return self.eol(), _ZW
                if self.level == "V":
                    raise _unsupported("\\V\\$ before the end")
                return "\\$", _UNIT
            if v == ".":
                return ".", _UNIT
            if v == "[":
                got = self.collection(newline=False)
                return got if got else ("\\[", _UNIT)
            if v == "~":
                if self.prev_sub is None:
                    raise PatternError(33, "No previous substitute regular expression")
                return f"(?:{re.escape(self.prev_sub)})", _UNIT
            if v == "(":
                return self.group(capture=True), _UNIT
            if v == "%":
                return self.percent()
            if v == "<":
                return _BOW, _ZW
            if v == ">":
                return _EOW, _ZW
            raise AssertionError(v)
        # kind == "bs": a backslash and a letter, a digit or _
        if v in _CLASS_LETTERS:
            return f"(?-i:[{_set_body(_atom_ranges(v, False))}])", _UNIT
        if v == "n":
            self.multiline = True
            return "\\n", _UNIT
        if v in _CHAR_ESC:
            return re.escape(_CHAR_ESC[v]), _UNIT
        if v in "cC":
            if self.case != "c":         # \c wins over \C, wherever they are
                self.case = v
            return None
        if v in _LEVELS:
            self.level = v
            return None
        if v == "z":
            c = self.s[self.i:self.i + 1]
            self.i += 1
            if c in ("s", "e"):
                if self.depth:
                    raise _unsupported(f"\\z{c} inside a group")
                if (self.zs if c == "s" else self.ze):
                    raise _unsupported(f"\\z{c} twice")
                if c == "s":
                    self.zs = True
                else:
                    self.ze = True
                return f"(?P<z{c}>)", _ZW
            raise _unsupported(f"\\z{c}")
        if v == "_":
            return self.underscore()
        if v in "123456789":
            n = int(v)
            if n > self.ngroups:
                raise PatternError(65, "Illegal back reference")
            # a group that did not take part matches empty, as in Vim
            return f"(?:(?(g{n})(?P=g{n})))", _UNIT
        raise _unsupported(f"\\{v}")

    def bol(self) -> str:
        # also right after the final "\n" of joined text: Vim's '^' matches there too
        return "^"

    def eol(self) -> str:
        return "(?=\\n)" if self.joined else "$"

    def group(self, capture: bool) -> str:
        if capture:
            self.ngroups += 1
            if self.ngroups > 9:
                raise PatternError(872, "Too many '('")
            n = self.ngroups
        self.depth += 1
        body = self.alternation()
        self.depth -= 1
        kind, v, j = self.token()
        if not (kind == "op" and v == ")"):
            if capture:
                raise PatternError(54, "Unmatched \\(" if self.level != "v" else "Unmatched (")
            raise PatternError(53, "Unmatched \\%(")
        self.i = j
        return f"(?P<g{n}>{body})" if capture else f"(?:{body})"

    def percent(self) -> tuple[str, str]:
        s = self.s
        c = s[self.i:self.i + 1]
        self.i += 1
        if c == "(":
            self.star_misplaced = True
            return self.group(capture=False), _UNIT
        if c == "^":
            self.multiline = True
            return "\\A", _ZW
        if c == "$":
            self.multiline = True
            return "(?=\\n\\Z)" if self.joined else "\\Z", _ZW
        if c == "[":
            return self.optional_seq(), _UNIT
        if c in "dxouU":
            ch = self.number(c)
            if ch is None:
                raise PatternError(678, "Invalid character after \\%[dxouU]")
            return re.escape(ch), _UNIT
        raise _unsupported(f"\\%{c}")

    def number(self, base: str) -> str | None:
        """The character after \\%d \\%x \\%o \\%u \\%U (also inside [...]), or None."""
        digits = {"d": "0123456789", "o": "01234567"}.get(base, "0123456789abcdefABCDEF")
        most = {"x": 2, "u": 4, "U": 8}.get(base, 99)
        s, i = self.s, self.i
        j = i
        while j < len(s) and j - i < most and s[j] in digits:
            j += 1
        if j == i:
            return None
        n = int(s[i:j], {"d": 10, "o": 8}.get(base, 16))
        if n > 0x10FFFF or n == 0:
            raise _unsupported(f"the character number {n}")
        self.i = j
        return chr(n)

    def optional_seq(self) -> str:
        s = self.s
        close = s.find("]", self.i)
        body = s[self.i:close] if close >= 0 else ""
        if close < 0:
            raise PatternError(69, "Missing ] after \\%[")
        if not body:
            raise PatternError(70, "Empty \\%[]")
        if any(c in "\\[]" for c in body):
            raise _unsupported("\\%[...] with more than plain characters")
        self.i = close + 1
        out = ""
        for c in reversed(body):
            out = f"(?:{re.escape(c)}{out})?"
        return out

    def underscore(self) -> tuple[str, str]:
        c = self.s[self.i:self.i + 1]
        self.i += 1
        if c == "^":
            return self.bol(), _ZW
        if c == "$":
            return self.eol(), _ZW
        self.multiline = True
        if c == ".":
            return "(?s:.)", _UNIT
        if c == "[":
            got = self.collection(newline=True)
            if got is None:
                raise PatternError(769, "Missing ] after \\_[")
            return got
        if c and c in _CLASS_LETTERS:
            return f"(?-i:[{_set_body(_atom_ranges(c, True))}])", _UNIT
        raise PatternError(877, f"Invalid character class: {ord(c) if c else 0}")

    # -- [...] ---------------------------------------------------------------------------

    def collection(self, newline: bool) -> tuple[str, str] | None:
        """[...] just after its '['; None when it has no ']' (then the '[' is a literal)."""
        s = self.s
        start = i = self.i
        neg = False
        if s.startswith("^", i):
            neg = True
            i += 1
        chars: list[tuple[int, int]] = []
        classes: list[tuple[int, int]] = []
        if s.startswith("]", i):
            chars.append((0x5D, 0x5D))
            i += 1
        while True:
            if i >= len(s):
                self.i = start
                return None
            if s[i] == "]":
                i += 1
                break
            m = re.match(r"\[:([a-z]+):\]", s[i:])
            if m and m.group(1) in _POSIX:
                classes += _without_nl(ATOMS[f"[:{m.group(1)}:]"])
                i += m.end()
                continue
            if s.startswith("[=", i) and "=]" in s[i + 2:i + 8]:
                raise _unsupported("[=x=] (an equivalence class)")
            m = re.match(r"\[\.(.)\.\]", s[i:])
            if m:
                a, i = ord(m.group(1)), i + m.end()
            else:
                a, i = self.coll_char(i)
            # a range a-b ('-' at the end is a literal)
            if s.startswith("-", i) and i + 1 < len(s) and s[i + 1] != "]":
                if s.startswith("[:", i + 1) or s.startswith("[=", i + 1):
                    raise _unsupported("a range ending in a class")
                b, i = self.coll_char(i + 1)
                if b < a:
                    raise PatternError(944, "Reverse range in character class")
                chars.append((a, b))
            else:
                chars.append((a, a))
        self.i = i
        has_nl = any(a <= _NL <= b for a, b in chars)
        if newline and not neg:
            chars.append((_NL, _NL))
        if newline or (has_nl and not neg):
            self.multiline = True
        # classes ignore 'ignorecase', characters and ranges follow it
        cls = f"(?-i:[{'^' if neg else ''}{_set_body(classes)}{'' if newline or not neg else _cp(_NL)}])"
        chs = f"[{'^' if neg else ''}{_set_body(chars)}{'' if newline or not neg else _cp(_NL)}]"
        if not classes:
            return chs, _UNIT
        if not chars:
            return cls, _UNIT
        if not neg:
            return f"(?:(?-i:[{_set_body(classes)}])|[{_set_body(chars)}])", _UNIT
        anyc = "(?s:.)" if newline else "."
        return f"(?:(?!(?-i:[{_set_body(classes)}])|[{_set_body(chars)}]){anyc})", _UNIT

    def coll_char(self, i: int) -> tuple[int, int]:
        """One character in [...] at i: (code point, next index)."""
        s = self.s
        c = s[i]
        if c != "\\" or i + 1 >= len(s):
            return ord(c), i + 1
        d = s[i + 1]
        if d in _CHAR_ESC:
            return ord(_CHAR_ESC[d]), i + 2
        if d == "n":
            return _NL, i + 2
        if d in "\\]^-":
            return ord(d), i + 2
        if d in "dxouU":
            save = self.i
            self.i = i + 2
            ch = self.number(d)
            j, self.i = self.i, save
            if ch is not None:
                return ord(ch), j
        return 0x5C, i + 1          # any other backslash is itself; the next char is read next


# ---------------------------------------------------------------------------------------------
# the API

def has_upper(pat: str) -> bool:
    """Does the pattern have an upper-case letter, for 'smartcase'? A character after a
    backslash does not count (``\\S``), nor the one after ``\\_`` or ``\\%`` (``\\%V``)."""
    i, n = 0, len(pat)
    while i < n:
        c = pat[i]
        if c == "\\":
            if i + 2 < n and pat[i + 1] in "_%":
                i += 3
            else:
                i += 2
            continue
        if c.isupper():
            return True
        i += 1
    return False


@lru_cache(maxsize=512)
def _compile(pat: str, ignorecase: bool, smartcase: bool, magic: bool,
             prev_sub: str | None) -> re.Pattern:
    p = _Parser(pat, magic, prev_sub)
    body = p.parse()
    if p.multiline:
        p = _Parser(pat, magic, prev_sub, joined=True)
        body = p.parse()
    icase = ignorecase and not (smartcase and has_upper(pat))
    if p.case == "c":
        icase = True
    elif p.case == "C":
        icase = False
    py = (_ML_MARK if p.multiline else "") + body
    try:
        return re.compile(py, re.MULTILINE | (re.IGNORECASE if icase else 0))
    except re.error as e:
        raise _unsupported(f"{pat!r} ({e})") from None
    except RecursionError:
        raise _unsupported(f"{pat!r} (too deep)") from None


def compile(pat: str, *, ignorecase: bool = False, smartcase: bool = False, magic: bool = True,
            prev_sub: str | None = None) -> re.Pattern:
    """Vim pattern -> re.Pattern, or PatternError.

    ``ignorecase``/``smartcase``/``magic`` are Vim's options (smartcase only for a typed pattern:
    ``/ ? :s :g``, not ``* #``); ``\\c`` ``\\C`` in the pattern win over them. ``prev_sub`` is the
    last substitute string, for ``~`` (None: ``~`` is E33, as in Vim before any ``:s``).
    """
    return _compile(pat, ignorecase, smartcase, magic, prev_sub)


def crosses_lines(rx: re.Pattern) -> bool:
    """Can a match span lines (``\\n``, ``\\_x``, ``\\%^``, ``\\%$``)? Then match
    ``"\\n".join(lines) + "\\n"``; otherwise one line at a time is enough."""
    return rx.pattern.startswith(_ML_MARK)


def span(m: re.Match) -> tuple[int, int]:
    """Where Vim's match is: the regex's match, narrowed by \\zs and \\ze."""
    gi = m.re.groupindex
    s = m.start("zs") if "zs" in gi and m.start("zs") >= 0 else m.start()
    e = m.start("ze") if "ze" in gi and m.start("ze") >= 0 else m.end()
    return s, max(s, e)


def group(m: re.Match, n: int) -> str:
    """Vim's submatch n: 0 is the whole match (\\zs \\ze honoured), 1-9 the \\( \\) groups
    ("" when the group did not take part, as in Vim)."""
    if n == 0:
        s, e = span(m)
        return m.string[s:e]
    name = f"g{n}"
    if name not in m.re.groupindex:
        return ""
    return m.group(name) or ""


def split_delim(text: str, delim: str) -> tuple[str, str | None]:
    """Split a ``/pat/rest`` argument at the first unescaped ``delim`` (not inside [...]):
    ``(pattern, rest)``, rest None when there is no closing delimiter. For ``?`` a ``\\?`` in
    the pattern becomes ``?``, as Vim does for a backward search."""
    i, n = 0, len(text)
    out: list[str] = []
    while i < n:
        c = text[i]
        if c == delim:
            return "".join(out), text[i + 1:]
        if c == "\\" and i + 1 < n:
            if delim == "?" and text[i + 1] == "?":
                out.append("?")
            else:
                out.append(text[i:i + 2])
            i += 2
            continue
        if c == "[":
            j = _skip_collection(text, i)
            if j > i + 1:
                out.append(text[i:j])
                i = j
                continue
        out.append(c)
        i += 1
    return "".join(out), None


def _skip_collection(text: str, i: int) -> int:
    """The index after a complete [...] starting at i, or i + 1 when it does not close."""
    j = i + 1
    n = len(text)
    if j < n and text[j] == "^":
        j += 1
    if j < n and text[j] == "]":
        j += 1
    while j < n:
        c = text[j]
        if c == "]":
            return j + 1
        if c == "\\" and j + 1 < n:
            j += 2
            continue
        if c == "[" and j + 1 < n and text[j + 1] in ":=.":
            end = text.find(text[j + 1] + "]", j + 2)
            if end > 0:
                j = end + 2
                continue
        j += 1
    return i + 1


def iter_line(rx: re.Pattern, text: str, pos: int = 0) -> Iterator[re.Match]:
    """The matches ``:s///g`` replaces on one line, in order, as Vim finds them (measured by the
    pattern oracle): each search starts where the previous match ended; an empty match right
    where the previous one ended is skipped, one character on; and once a match or a skip
    reaches the end of the line, the line is done (so ``x*`` on ``abc`` matches before a, b and
    c, not after c)."""
    n = len(text)
    last_end = -1
    while True:
        m = rx.search(text, pos)
        if not m:
            return
        s, e = span(m)
        if s == e == last_end:
            pos = s + 1
        else:
            yield m
            last_end = pos = e
        if pos >= n:
            return
