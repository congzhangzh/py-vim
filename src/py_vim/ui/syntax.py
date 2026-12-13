"""Syntax colours with Pygments: only the lines on screen (and what leads to them), cached per
line, re-lexed from the changed line until the lexer's state meets the cache again (Vim's way).

Why not just `pygments.highlight` the file: 200 lines take ~12 ms to lex and a keystroke has
16 ms in all; and `get_lexer_for_filename` scans installed plugins (importlib.metadata), ~90 ms
before the first screen. So:

- **Lexer lookup** from Pygments' own table (`pygments.lexers._mapping.LEXERS`, by file name
  pattern, then the `#!` line), no plugin scan; done after the first frame is on screen.
- **Per-line cache**: each line keeps (its text, the lexer's state stack at its start, its
  spans, the state at its end). The buffer's listener (interfaces §2) splices the cache when
  lines come or go, so entries stay on their lines. A frame needs lines first..last: lexing
  starts at the nearest line above whose cached state is known (at most SYNC lines up; else
  Pygments' root state, a guess, as Vim's `syn sync minlines`), runs as one text (so a
  pattern that spans lines still matches), and stops past `last` once the state at a line's
  start equals what the cache had there: the lines below are still right.
- **The state at a line's start** is Pygments' own `statestack`, read from the lexing
  generator's frame at the first token that starts the line (RegexLexer yields a match before
  it applies the match's state change). A lexer that is no RegexLexer, or a line that starts
  inside a token, has no known state: lexing then starts from further up.
- Lines longer than SYNMAXCOL characters are not coloured (Vim's 'synmaxcol'), so one
  minified line never stalls a frame.
"""
from __future__ import annotations

import fnmatch
import functools
import os
import time

SYNC = 200            # lines lexed above the first visible line when no state is known there
SYNMAXCOL = 3000      # longer lines are not coloured (and lexed as empty)
CONVERGE_MAX = 1500   # lines lexed past the screen to settle a change (a new `"""`), at most

_ROLE_CACHE: dict = {}


def role_of(ttype) -> str | None:
    """The theme role for a Pygments token type (None: the plain text colour)."""
    r = _ROLE_CACHE.get(ttype, 0)
    if r != 0:
        return r
    from pygments import token as T
    t, role = ttype, None
    while t is not None:
        if t in (T.Comment.Preproc, T.Comment.PreprocFile, T.Name.Decorator):
            role = "syn_preproc"
        elif t is T.Comment:
            role = "syn_comment"
        elif t is T.Keyword.Constant or t is T.Name.Constant or t is T.Name.Builtin.Pseudo:
            role = "syn_constant"
        elif (t is T.Keyword or t is T.Operator.Word or t is T.Name.Tag or t is T.Generic.Heading
              or t is T.Generic.Subheading):
            role = "syn_keyword"
        elif t is T.String or t is T.Name.Attribute:
            role = "syn_string" if t is T.String else "syn_function"
        elif t is T.Number:
            role = "syn_number"
        elif t in (T.Name.Function, T.Name.Class, T.Name.Function.Magic):
            role = "syn_function"
        elif t is T.Name.Builtin:
            role = "syn_builtin"
        elif t is T.Generic.Inserted:
            role = "syn_add"
        elif t is T.Generic.Deleted or t is T.Error or t is T.Generic.Error:
            role = "syn_delete" if t is T.Generic.Deleted else "syn_error"
        if role:
            break
        t = t.parent
    _ROLE_CACHE[ttype] = role
    return role


# -- the lexer for a file ----------------------------------------------------------------------
_SHEBANG = {"python": "python", "python3": "python", "bash": "bash", "sh": "bash", "zsh": "bash",
            "node": "javascript", "perl": "perl", "ruby": "ruby", "pwsh": "powershell"}


def lexer_for(path: str | None, first_line: str = ""):
    """A Pygments lexer for this file, or None. Never scans plugins."""
    try:
        from pygments.lexers._mapping import LEXERS
    except ImportError:                       # Pygments missing: plain text, never a crash
        return None
    name = os.path.basename(path or "")
    if name:
        exact, ext, globs, keys = _patterns()
        hits = [exact.get(name, _NONE)]
        dot = name.find(".", 1)
        while dot != -1:                                    # ".tar.gz", then ".gz"
            hits.append(ext.get(name[dot:], _NONE))
            dot = name.find(".", dot + 1)
        hits += [i for i, pat in globs if fnmatch.fnmatchcase(name, pat)]
        best = min(hits)
        if best != _NONE:                                   # the first in Pygments' order, as its scan
            key = keys[best]
            return _load(LEXERS[key][0], key)
    if first_line.startswith("#!"):
        # "#!/bin/bash -e", "#!/usr/bin/env python3", "#!/usr/bin/env -S node --x": the program
        # is the interpreter's name, or the first word after env that is no option or VAR=x
        words = first_line[2:].split()
        prog = os.path.basename(words[0]) if words else ""
        if prog == "env":
            prog = next((w for w in words[1:] if not w.startswith("-") and "=" not in w), "")
            prog = os.path.basename(prog)
        alias = _SHEBANG.get(prog) or _SHEBANG.get(prog.rstrip("0123456789."))
        if alias:
            for key, (modname, _t, aliases, _p, _m) in LEXERS.items():
                if alias in aliases:
                    return _load(modname, key)
    return None


_NONE = 1 << 30


@functools.cache
def _patterns():
    """Pygments' file name patterns as dicts (one lookup, not 900 fnmatch regexes compiled:
    that cost ~60 ms): exact names, "*.ext" by its ".ext", and the few true globs; each to
    the lexer's place in Pygments' table, so the first match wins as in its own scan."""
    from pygments.lexers._mapping import LEXERS
    exact: dict[str, int] = {}
    ext: dict[str, int] = {}
    globs: list[tuple[int, str]] = []
    keys = list(LEXERS)
    for i, key in enumerate(keys):
        for pat in LEXERS[key][3]:
            if pat.startswith("*.") and not any(c in pat[2:] for c in "*?["):
                ext.setdefault(pat[1:], i)
            elif not any(c in pat for c in "*?["):
                exact.setdefault(pat, i)
            else:
                globs.append((i, pat))
    return exact, ext, globs, keys


def _load(modname: str, clsname: str):
    import importlib
    try:
        cls = getattr(importlib.import_module(modname), clsname)
        return cls(stripnl=False, stripall=False, ensurenl=False)
    except Exception:                          # a broken lexer: plain text
        return None


# -- the per-line cache -------------------------------------------------------------------------
class _Entry:
    __slots__ = ("text", "start", "spans", "end")

    def __init__(self, text: str, start, spans, end):
        self.text, self.start, self.spans, self.end = text, start, spans, end


class Highlighter:
    """Spans for a buffer's lines: {line: [(first code point, past the last, role), …]}."""

    def __init__(self, buffer, lexer):
        from pygments.lexer import ExtendedRegexLexer, RegexLexer
        self.buffer, self.lexer = buffer, lexer
        self.stateful = isinstance(lexer, RegexLexer) and not isinstance(lexer, ExtendedRegexLexer)
        self.cache: list[_Entry | None] = [None] * len(buffer.lines)
        self.lex_ms = 0.0                      # the last frame's lexing time (the debug overlay)
        self.lexed = 0                         # lines lexed for the last frame
        listeners = getattr(buffer, "listeners", None)
        if listeners is not None:
            listeners.append(self._changed)

    def close(self) -> None:
        ls = getattr(self.buffer, "listeners", None)
        if ls is not None and self._changed in ls:
            ls.remove(self._changed)

    def _changed(self, ch) -> None:
        a, b, c = ch.start.line, ch.old_end.line, ch.new_end.line
        self.cache[a:b + 1] = [None] * (c - a + 1)

    def _ok(self, i: int, lines: list[str]) -> bool:
        e = self.cache[i] if i < len(self.cache) else None
        return e is not None and e.text is lines[i] or (e is not None and e.text == lines[i])

    def spans(self, first: int, last: int) -> dict[int, list[tuple[int, int, str]]]:
        lines = self.buffer.lines
        n = len(lines)
        if len(self.cache) != n:                         # a buffer without listeners: start over
            self.cache = (self.cache + [None] * n)[:n]
        last = min(last, n - 1)
        t0 = time.perf_counter()
        self.lexed = 0
        if not all(self._ok(i, lines) for i in range(first, last + 1)):
            self._update(first, last, lines)
        self.lex_ms = (time.perf_counter() - t0) * 1000
        out = {}
        for i in range(first, last + 1):
            e = self.cache[i]
            if e is not None and e.spans:
                out[i] = e.spans
        return out

    def _start(self, k: int, lines: list[str]) -> tuple[int, tuple | None]:
        """Where to start lexing for line k, and the state there (None: the lexer's root)."""
        if not self.stateful:
            return max(0, k - SYNC), None
        lo = max(0, k - SYNC)
        for j in range(k, lo - 1, -1):
            e = self.cache[j]
            if j == 0:
                return 0, None
            if e is not None and e.start is not None and e.text == lines[j]:
                return j, e.start
        return lo, None

    def _update(self, first: int, last: int, lines: list[str]) -> None:
        """Re-lex from each changed (or never lexed) line on screen until the state at a line's
        start meets the cache again; past the screen, go on (at most CONVERGE_MAX lines) so the
        cached states below are never stale."""
        prev = -1
        while True:
            k = next((i for i in range(first, last + 1) if not self._ok(i, lines)), None)
            if k is None or k <= prev:              # all good (or no progress: never loop)
                return
            prev = k
            j, stack = self._start(k, lines)
            if self._lex(j, last, stack, lines, settle_from=k + 1):
                continue                             # settled on screen: look for the next change
            limit = min(len(lines) - 1, last + CONVERGE_MAX)
            end = last
            while self.stateful and end < limit:
                e = self.cache[end]
                stack = e.end if e is not None else None
                if stack is None:
                    return
                j, end = end + 1, min(limit, end + 256)
                o = self.cache[j]
                if o is None:
                    return                           # never lexed below: nothing there is stale
                if o.start == stack and o.text == lines[j]:
                    return                           # the old state below still holds
                if self._lex(j, end, stack, lines, settle_from=j + 1):
                    return
            return

    def _lex(self, j: int, end: int, stack, lines: list[str], settle_from: int) -> bool:
        """Lex lines j..end (+1, for the state at end's end) as one text; store their entries.
        Returns True when the state at a line ≥ settle_from met the old cache (the rest holds)."""
        last_line = min(end + 1, len(lines) - 1)
        texts = [ln if len(ln) <= SYNMAXCOL else "" for ln in lines[j:last_line + 1]]
        starts, pos = [], 0
        for tx in texts:
            starts.append(pos)
            pos += len(tx) + 1
        text = "\n".join(texts) + "\n"
        old = {i: self.cache[i] for i in range(settle_from, last_line + 1) if i < len(self.cache)}
        line_spans: list[list[tuple[int, int, str]]] = [[] for _ in texts]
        line_start: list[tuple | None] = [None] * len(texts)
        line_start[0] = stack if stack is not None else (("root",) if self.stateful else None)
        gen = (self.lexer.get_tokens_unprocessed(text, stack) if self.stateful and stack is not None
               else self.lexer.get_tokens_unprocessed(text))
        frame_ok = self.stateful
        li = 0
        nlines = len(texts)
        try:
            for p, ttype, val in gen:
                while li + 1 < nlines and p >= starts[li + 1]:
                    li += 1
                    if p == starts[li] and frame_ok:   # a token starts the line: its state is known
                        try:
                            ss = gen.gi_frame.f_locals.get("statestack")
                        except Exception:              # not CPython's frames: no states, still colours
                            ss, frame_ok = None, False
                        line_start[li] = tuple(ss) if ss is not None else None
                if not val:
                    continue
                role = role_of(ttype)
                if role is None:
                    continue
                # split at the newlines the token spans
                q, L = p, li
                rest = val
                while rest:
                    line_end = starts[L] + len(texts[L])
                    seg = min(len(rest), line_end - q)
                    if seg > 0:
                        line_spans[L].append((q - starts[L], q - starts[L] + seg, role))
                    rest = rest[seg:]
                    q += seg
                    if rest:                                # past the newline: the next line
                        rest = rest[1:]
                        q += 1
                        L += 1
                        if L >= nlines:
                            break
        except Exception:                                   # a lexer that fails: plain text
            pass
        settled = False
        for off, _tx in enumerate(texts):
            i = j + off
            if i > end:
                break
            nxt = line_start[off + 1] if off + 1 < nlines else None
            self.cache[i] = _Entry(lines[i], line_start[off],
                                   [s for s in line_spans[off]] if len(lines[i]) <= SYNMAXCOL else [], nxt)
            self.lexed += 1
            if i + 1 >= settle_from and nxt is not None:
                o = old.get(i + 1)
                if o is not None and o.start == nxt and o.text == lines[i + 1]:
                    settled = True
                    break
        if last_line == len(lines) - 1:
            settled = True                                  # nothing below to settle
        return settled
