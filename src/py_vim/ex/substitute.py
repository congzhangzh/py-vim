"""``:s``, ``:&``, ``:&&``, ``:~``, ``:g`` and ``:v``.

The replacement string (``:help sub-replace-special``), with 'magic' on (off: ``\\&`` ``\\~``
are the special ones and ``& ~`` literal):

    &  \\0      the whole match           \\1..\\9   a group
    ~          the previous replacement  \\u \\l    the next character upper / lower case
    \\U \\L      upper / lower until \\E \\e   \\r <CR>  a line break   \\n  a NUL   \\t  a Tab
    \\\\         a backslash               \\x        x (any other character)
"""
from __future__ import annotations

from dataclasses import dataclass

from py_vim.ex import pattern as P
from py_vim.ex.errors import ExError

FLAG_CHARS = "&cegiInp#lr"


@dataclass
class SubState:
    """Kept on the editor (``editor.ex_state``): what ``:s``, ``&`` and ``~`` repeat."""
    pattern: str | None = None      # the last substitute pattern
    raw: str | None = None          # the last replacement string, ~ already expanded
    flags: str = ""
    global_busy: bool = False       # inside :g
    cursor_at: object = None        # a cursor position the last :s chose itself
    need_beginline: bool = False    # a command inside :g wants the cursor on a first non-blank


def state(editor) -> SubState:
    st = getattr(editor, "ex_state", None)
    if st is None:
        st = editor.ex_state = SubState()
    return st


# -- the replacement -------------------------------------------------------------------------

def expand_tilde(raw: str, prev: str | None, magic: bool) -> str:
    """Put the previous replacement in for ``~`` (``\\~`` when 'nomagic')."""
    out = []
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == "\\" and i + 1 < len(raw):
            if not magic and raw[i + 1] == "~":
                out.append(prev or "")
            else:
                out.append(raw[i:i + 2])
            i += 2
            continue
        if c == "~" and magic:
            out.append(prev or "")
        else:
            out.append(c)
        i += 1
    return "".join(out)


def parse_replacement(raw: str, magic: bool) -> list[tuple[str, object]]:
    """The replacement as items: ("t", text) ("g", n) ("c", one of u l U L E) ("nl", None)."""
    if raw.startswith("\\="):
        raise ExError(383, "Invalid search string: \\= (no Vim script in py-vim)")
    items: list[tuple[str, object]] = []
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == "\\" and i + 1 < len(raw):
            d = raw[i + 1]
            i += 2
            if d.isdigit():
                items.append(("g", int(d)))
            elif d == "&":
                items.append(("g", 0) if not magic else ("t", "&"))
            elif d in "uUlLeE":
                items.append(("c", d.upper() if d in "eE" else d))
            elif d in "r\r":
                items.append(("nl", None) if d == "r" else ("t", "\r"))
            elif d == "n":
                items.append(("t", "\x00"))
            elif d == "t":
                items.append(("t", "\t"))
            else:
                items.append(("t", d))
            continue
        if c == "&" and magic:
            items.append(("g", 0))
        elif c == "\r":
            items.append(("nl", None))
        else:
            items.append(("t", c))
        i += 1
    return items


def render(items, m) -> str:
    """The replacement for one match; a line break is "\\n" (the buffer splits there)."""
    out: list[str] = []
    one = ""          # "u" or "l": the next character only
    lasting = ""      # "U" or "L": until \E
    for kind, v in items:
        if kind == "c":
            if v in "ul":
                one = v
            elif v in "UL":
                lasting = v
            else:
                lasting = one = ""
            continue
        if kind == "nl":
            out.append("\n")
            continue
        text = P.group(m, v) if kind == "g" else v
        for ch in text:
            if one:
                ch = ch.upper() if one == "u" else ch.lower()
                one = ""
            elif lasting:
                ch = ch.upper() if lasting == "U" else ch.lower()
            out.append(ch)
    return "".join(out)


# -- :s -------------------------------------------------------------------------------------

def _scan_to(s: str, delim: str) -> tuple[str, str | None]:
    """The text up to an unescaped ``delim`` (a backslash pair is kept whole)."""
    i = 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            i += 2
            continue
        if s[i] == delim:
            return s[:i], s[i + 1:]
        i += 1
    return s, None


def _flags_count(s: str, old_flags: str) -> tuple[str, int | None, str | None]:
    """Flags, a count and what follows ``|``, from the end of a ``:s`` line."""
    i = 0
    flags = ""
    if s.startswith("&"):
        flags = old_flags
        i = 1
    while i < len(s) and s[i] in FLAG_CHARS and s[i] != "&":
        flags += s[i]
        i += 1
    while i < len(s) and s[i] in " \t":
        i += 1
    count = None
    j = i
    while j < len(s) and s[j].isdigit():
        j += 1
    if j > i:
        count = int(s[i:j])
        if count == 0:
            raise ExError(939, "Positive count required")
        i = j
    while i < len(s) and s[i] in " \t":
        i += 1
    rest = None
    if i < len(s):
        if s[i] == "|":
            rest = s[i + 1:]
        elif s[i] == '"':
            pass
        else:
            raise ExError(488, f"Trailing characters: {s[i:]}")
    return flags, count, rest


def substitute(editor, cmd) -> str | None:
    """``:s`` ``:&`` ``:&&`` ``:~``; returns what followed a ``|``."""
    st = state(editor)
    o = editor.options
    magic = bool(o.magic)
    arg = cmd.arg
    a0 = arg[:1]
    if cmd.name == "substitute" and a0 and not (a0.isalnum() or a0 in '\\"| \t'):
        delim = a0
        pat, rest = P.split_delim(arg[1:], delim) if delim != "?" else _scan_to(arg[1:], "?")
        if rest is None:
            raw, tail = "", ""
        else:
            raw, tail = _scan_to(rest, delim)
            tail = tail or ""
        if pat == "":
            pat = editor.last_pattern
            if pat is None:
                raise ExError(35, "No previous regular expression")
        raw = expand_tilde(raw, st.raw, magic)
        st.raw = raw
        flags, count, after = _flags_count(tail, st.flags)
    else:
        # :s [flags] [count], :& :&& :~ - the last substitute again
        if cmd.name == "~":
            pat = editor.last_pattern
        else:
            pat = st.pattern
        if pat is None or st.raw is None:
            raise ExError(35, "No previous regular expression")
        raw = st.raw
        s = arg.lstrip()
        if cmd.name == "&&":
            s = "&" + s
        flags, count, after = _flags_count(s, st.flags)
    st.pattern = pat
    st.flags = flags.replace("&", "")
    editor.last_pattern = pat
    line1, line2 = cmd.line1, cmd.line2
    if count is not None:
        line1 = line2
        line2 = min(line2 + count - 1, len(editor.lines) - 1)
    _do_sub(editor, pat, raw, st.flags, line1, line2)
    return after


def _compile(editor, pat: str, flags: str, typed: bool = True):
    o = editor.options
    ic = bool(o.ignorecase)
    for f in flags:
        if f == "i":
            ic = True
        elif f == "I":
            ic = False
    st = state(editor)
    return P.compile(pat, ignorecase=ic, smartcase=bool(o.smartcase) and typed and "i" not in flags
                     and "I" not in flags, magic=bool(o.magic), prev_sub=st.raw)


def _do_sub(editor, pat: str, raw: str, flags: str, line1: int, line2: int) -> None:
    st = state(editor)
    o = editor.options
    if "c" in flags:
        raise ExError(383, "Invalid search string: the c flag (confirm) is not supported yet")
    rx = _compile(editor, pat, flags)
    items = parse_replacement(raw, bool(o.magic))
    do_all = bool(o.gdefault)
    for f in flags:
        if f == "g":
            do_all = not do_all
    count_only = "n" in flags
    buf = editor.buf
    nsubs = nlines = 0
    last_line = None
    st.cursor_at = None
    if P.crosses_lines(rx):
        nsubs, nlines, last_line = _sub_multiline(editor, rx, items, do_all, count_only,
                                                  line1, line2)
    else:
        ln, end = line1, line2
        while ln <= end:
            text = buf.lines[ln]
            pieces, last, n = [], 0, 0
            for m in P.iter_line(rx, text):
                s, e = P.span(m)
                n += 1
                if not count_only:
                    pieces.append(text[last:s] + render(items, m))
                    last = e
                if not do_all:
                    break
            if not n:
                ln += 1
                continue
            nsubs += n
            nlines += 1
            if count_only:
                last_line = ln
                ln += 1
                continue
            new = "".join(pieces) + text[last:]
            buf.set_line(ln, new)
            added = new.count("\n")
            end += added
            last_line = ln + added
            ln += added + 1
    if not nsubs:
        if "e" not in flags and not st.global_busy:
            raise ExError(486, f"Pattern not found: {pat}")
        return
    if not count_only:
        _beginline(editor, last_line)
        if st.cursor_at is not None:
            from py_vim.core.buffer import Pos
            at = st.cursor_at
            line = editor.lines[at.line]
            editor.cursor = Pos(at.line, min(at.col, max(len(line) - 1, 0)))
    st.cursor_at = None
    if count_only or (nsubs > o.report and not st.global_busy):
        what = ("match" if nsubs == 1 else "matches") if count_only else \
            ("substitution" if nsubs == 1 else "substitutions")
        editor.msg(f"{nsubs} {what} on {nlines} line{'s' if nlines != 1 else ''}")


def _sub_multiline(editor, rx, items, do_all, count_only, line1, line2):
    """:s with a pattern that crosses lines, on the lines joined with "\\n" plus a final "\\n"
    (measured from Vim): the range counts the lines as they were, a line a match ran into is
    searched on from where the match ended, and the buffer's final newline can be matched too
    (replaced, the buffer still ends with an implicit newline)."""
    from py_vim.core.buffer import Pos
    buf = editor.buf
    lines = buf.lines
    joined = "\n".join(lines) + "\n"
    starts = [0]
    for x in lines:
        starts.append(starts[-1] + len(x) + 1)
    reps: list[tuple[int, int, str]] = []
    nlines = 0
    pos = starts[line1]
    last_end = -1
    for ln in range(line1, line2 + 1):
        lo, hi = starts[ln], starts[ln + 1]
        p = max(pos, lo)
        got = False
        while p < hi:
            m = rx.search(joined, p)
            if not m:
                break
            s, e = P.span(m)
            if s >= hi:
                break
            if s == e == last_end:
                p = s + 1
                continue
            reps.append((s, e, "" if count_only else render(items, m)))
            got = True
            last_end = e
            p = e if e > s else s + 1
            if not do_all:
                break
        if got:
            nlines += 1
        pos = max(pos, p if got else pos)
    if not reps or count_only:
        return len(reps), nlines, None
    start = starts[line1]
    end = max(starts[line2 + 1], max(e for _, e, _ in reps))
    out, last = [], start
    for s, e, t in reps:
        out.append(joined[last:s] + t)
        last = e
    out.append(joined[last:end])
    new = "".join(out)
    if end >= len(joined):                   # up to the buffer's own final newline
        end_pos = Pos(len(lines) - 1, len(lines[-1]))
        if new.endswith("\n"):
            new = new[:-1]
    else:
        end_pos = _off_pos(lines, end)
    # where the last replacement is, after the change
    s_last, e_last, t_last = reps[-1]
    shift = sum(len(t) - (e - s) for s, e, t in reps[:-1])
    buf.replace(Pos(line1, 0), end_pos, new)
    at = _off_pos(buf.lines, s_last + shift)
    at_end = _off_pos(buf.lines, s_last + shift + len(t_last))
    st = state(editor)
    if t_last == "" and "\n" in joined[s_last:e_last] and not st.global_busy:
        st.cursor_at = at                    # a join with nothing put in: the cursor stays there
    return len(reps), nlines, min(at_end.line, len(buf.lines) - 1)


def _off_pos(lines, off: int):
    from py_vim.core.buffer import Pos
    n = 0
    for i, ln in enumerate(lines):
        if off <= n + len(ln):
            return Pos(i, off - n)
        n += len(ln) + 1
    return Pos(len(lines), 0)


def _beginline(editor, ln: int) -> None:
    """The cursor to line ln, on its first non-blank (Vim's beginline after :s :d ...);
    inside :g only at its end."""
    from py_vim.core.buffer import Pos
    from py_vim.core.motions import first_nonblank_pos
    ln = min(max(ln, 0), len(editor.lines) - 1)
    st = state(editor)
    if st.global_busy:
        editor.cursor = Pos(ln, 0)
        st.need_beginline = True
        return
    editor.cursor = first_nonblank_pos(editor.lines, ln)


# -- :g :v ----------------------------------------------------------------------------------

def global_(editor, cmd, run_line) -> None:
    """``:g/pat/cmd`` and ``:v`` (``:g!``): mark the lines, then run cmd on each that is still
    there (a deleted line is unmarked). ``run_line(editor, line)`` runs one ``:`` line."""
    from py_vim.core.buffer import Pos
    st = state(editor)
    if st.global_busy:
        raise ExError(147, "Cannot do :global recursive")
    invert = cmd.name == "vglobal" or cmd.bang
    arg = cmd.arg.lstrip()
    if not arg:
        raise ExError(476, "Invalid command")       # Vim: E476 for ":g" alone
    delim = arg[0]
    if delim.isalnum() or delim in '\\"|':
        raise ExError(146, "Regular expressions can't be delimited by letters")
    pat, rest = P.split_delim(arg[1:], delim)
    command = rest if rest is not None and rest.strip() else "p"
    if pat == "":
        pat = editor.last_pattern
        if pat is None:
            raise ExError(35, "No previous regular expression")
    editor.last_pattern = pat
    rx = _compile(editor, pat, "")
    buf = editor.buf
    if P.crosses_lines(rx):
        joined = "\n".join(buf.lines) + "\n"
        starts = [0]
        for x in buf.lines:
            starts.append(starts[-1] + len(x) + 1)

        def hit(ln):
            m = rx.search(joined, starts[ln])
            return bool(m) and P.span(m)[0] < starts[ln + 1]
    else:
        def hit(ln):
            return rx.search(buf.lines[ln]) is not None
    marked = [ln for ln in range(cmd.line1, cmd.line2 + 1) if hit(ln) != invert]
    if not marked:
        editor.msg(f"Pattern found in every line: {pat}" if invert else f"Pattern not found: {pat}")
        return
    pending = list(marked)

    def follow(ch) -> None:
        old_lines = ch.old_end.line - ch.start.line
        new_lines = ch.new_end.line - ch.start.line
        delta = new_lines - old_lines
        # whole lines (a change from column 0 to column 0): lines start..old_end-1 are gone and
        # the line at old_end moves; otherwise lines start+1..old_end merge into line start
        whole = ch.start.col == 0 and ch.old_end.col == 0
        lo, hi = (ch.start.line, ch.old_end.line - 1) if whole else (ch.start.line + 1, ch.old_end.line)
        keep = []
        for p in pending:
            if lo <= p <= hi:
                continue
            keep.append(p + delta if p > hi else p)
        pending[:] = keep

    buf.listeners.append(follow)
    st.global_busy = True
    st.need_beginline = False
    try:
        while pending:
            ln = pending.pop(0)
            editor.cursor = Pos(ln, 0)
            run_line(editor, command)
    finally:
        st.global_busy = False
        if follow in buf.listeners:
            buf.listeners.remove(follow)
    if st.need_beginline:
        _beginline(editor, editor.cursor.line)
    st.need_beginline = False
