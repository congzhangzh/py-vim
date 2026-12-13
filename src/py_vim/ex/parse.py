"""Reading a ``:`` line: the range, the command name, ``!``, the argument, a count, ``|``.

Vim's rules (``:help cmdline-ranges``, ``:help :bar``), measured by the oracle:

- An address is ``N . $ 'x /pat/ ?pat? \\/ \\? \\&``, then any number of ``+N -N + -``
  (a bare ``+N`` is ``.+N``); ``%`` is ``1,$``. Addresses are separated by ``,`` (each from the
  cursor) or ``;`` (the next one from this one). Of more than two, the last two count.
- A command name is its letters (``:s``, ``:sort``), or one of ``& && ~ < > ! = # @ *``;
  each command has a shortest form (``:d[elete]``, ``:sor[t]``).
- ``|`` ends a command and starts the next, except for ``:g :v :normal :!`` (the rest of the line
  is theirs) and inside ``:s``'s pattern and replacement; a ``\\|`` is a literal ``|``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from py_vim.ex import pattern as P
from py_vim.ex.errors import ExError

# full name -> (shortest form, flags). Flags: R range, B bang, C count, X register,
# W whole rest (| is the argument's), A default range is the whole file, Z range 0 allowed,
# M the map family and :let (| ends it unless \ or Ctrl-V is before it; both are kept, the
# engine reads them; '"' is text, not a comment).
COMMANDS: dict[str, tuple[str, str]] = {}


def _cmd(spec: str, flags: str = "") -> None:
    if "[" in spec:
        short, rest = spec.split("[", 1)
        full = short + rest.rstrip("]")
    else:
        short = full = spec
    COMMANDS[full] = (short, flags)


for _spec, _flags in [
    ("s[ubstitute]", "RCW"), ("&&", "RCW"), ("&", "RCW"), ("~", "RCW"),
    ("g[lobal]", "RBWA"), ("v[global]", "RWA"),
    ("d[elete]", "RCX"), ("y[ank]", "RCX"), ("pu[t]", "RBXZ"),
    ("m[ove]", "R"), ("t", "R"), ("co[py]", "R"), ("j[oin]", "RBC"),
    (">", "RC"), ("<", "RC"), ("norm[al]", "RBW"), ("sor[t]", "RBA"),
    ("k", "R"), ("ma[rk]", "R"), ("p[rint]", "RC"), ("P[rint]", "RC"), ("nu[mber]", "RC"),
    ("#", "RC"), ("l[ist]", "RC"), ("=", "R"),
    ("w[rite]", "RBA"), ("wq", "RBA"), ("x[it]", "RBA"), ("exi[t]", "RBA"),
    ("q[uit]", "B"), ("wa[ll]", "B"), ("qa[ll]", "B"), ("quita[ll]", "B"),
    ("wqa[ll]", "B"), ("xa[ll]", "B"),
    ("noh[lsearch]", ""), ("se[t]", ""), ("setl[ocal]", ""), ("setg[lobal]", ""),
    ("u[ndo]", ""), ("red[o]", ""), ("h[elp]", "B"),
    ("e[dit]", "B"), ("ene[w]", "B"), ("sp[lit]", "R"), ("vs[plit]", "R"), ("new", "R"),
    ("vne[w]", "R"), ("clo[se]", "BR"), ("on[ly]", "BR"),
    ("tabnew", "R"), ("tabe[dit]", "R"), ("tabn[ext]", "R"), ("tabp[revious]", "R"),
    ("tabN[ext]", "R"), ("tabfir[st]", ""), ("tabr[ewind]", ""), ("tabl[ast]", ""),
    ("tabc[lose]", "BR"), ("tabo[nly]", "BR"),
    ("b[uffer]", "BR"), ("bn[ext]", "BR"), ("bp[revious]", "BR"), ("bN[ext]", "BR"),
    ("bd[elete]", "BR"), ("bw[ipeout]", "BR"), ("ls", "B"), ("buffers", "B"), ("files", "B"),
    ("r[ead]", "RBZ"), ("!", "RW"),
    ("marks", ""), ("reg[isters]", ""), ("di[splay]", ""), ("mes[sages]", ""),
    ("sy[ntax]", ""), ("colo[rscheme]", ""),
]:
    _cmd(_spec, _flags)

# The map family and :let / :unlet run in the engine (py_vim.keys.mappings, whole commands);
# the names are Vim's, the same as the engine's MAP_COMMANDS / VAR_COMMANDS.
MAP_NAMES = (
    "map", "nm[ap]", "vm[ap]", "xm[ap]", "smap", "om[ap]", "im[ap]", "lm[ap]", "cm[ap]",
    "no[remap]", "nn[oremap]", "vn[oremap]", "xn[oremap]", "snor[emap]", "ono[remap]",
    "ino[remap]", "ln[oremap]", "cno[remap]",
    "unm[ap]", "nun[map]", "vu[nmap]", "xu[nmap]", "sunm[ap]", "ou[nmap]", "iu[nmap]",
    "lu[nmap]", "cu[nmap]",
    "mapc[lear]", "nmapc[lear]", "vmapc[lear]", "xmapc[lear]", "smapc[lear]", "omapc[lear]",
    "imapc[lear]", "lmapc[lear]", "cmapc[lear]",
    "let", "unl[et]",
)
for _spec in MAP_NAMES:
    _full_name = _spec.replace("[", "").replace("]", "")
    _cmd(_spec, "MB" if _full_name in ("map", "noremap", "unmap", "mapclear", "unlet") else "M")

_SYMBOLS = ("&&", "&", "~", "<", ">", "=", "#", "!")


def lookup(name: str) -> str | None:
    """The full name of the command ``name`` abbreviates, or None."""
    if name in COMMANDS:
        return name
    best = None
    for full, (short, _) in COMMANDS.items():
        if full.startswith(name) and name.startswith(short):
            if best is None or len(COMMANDS[best][0]) > len(short):
                best = full
    return best


@dataclass
class Cmd:
    name: str                     # the full name ("" for a range alone)
    bang: bool = False
    arg: str = ""
    line1: int = 0                # 0-based, inclusive
    line2: int = 0
    addr_count: int = 0           # how many addresses were given
    reg: str | None = None
    count: int | None = None
    times: int = 1                # ":>>>" shifts three times
    flags: str = ""
    text: str = ""                # the command as typed (for messages)
    rest: str | None = None       # what follows a '|'


@dataclass
class Ctx:
    """What address parsing needs from the editor."""
    lines: list[str]
    cursor_line: int
    marks: object                 # get(name) -> Pos | None
    last_pattern: str | None
    last_sub_pattern: str | None
    opts: dict = field(default_factory=dict)   # ignorecase smartcase magic wrapscan
    found_pattern: str | None = None           # the last /pat/ used, for n


def _skip_white(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t":
        i += 1
    return i


def _number(s: str, i: int) -> tuple[int | None, int]:
    j = i
    while j < len(s) and s[j].isdigit():
        j += 1
    return (int(s[i:j]), j) if j > i else (None, i)


def _search_line(ctx: Ctx, pat: str, start: int, forward: bool) -> int:
    """The line of the first match of ``pat`` after (before) line ``start``, wrapping as
    'wrapscan' says. E486 when there is none."""
    o = ctx.opts
    rx = P.compile(pat, ignorecase=o.get("ignorecase", False),
                   smartcase=o.get("smartcase", False), magic=o.get("magic", True))
    n = len(ctx.lines)
    if P.crosses_lines(rx):
        joined = "\n".join(ctx.lines) + "\n"
        starts = [0]
        for ln in ctx.lines:
            starts.append(starts[-1] + len(ln) + 1)

        def hit(ln: int) -> bool:
            m = rx.search(joined, starts[ln])
            return bool(m) and P.span(m)[0] < starts[ln + 1]
    else:
        def hit(ln: int) -> bool:
            return rx.search(ctx.lines[ln]) is not None
    step = 1 if forward else -1
    order = [(start + step * k) % n for k in range(1, n + 1)]
    if not o.get("wrapscan", True):
        order = [ln for ln in order if (ln > start if forward else ln < start)]
    for ln in order:
        if hit(ln):
            return ln
    if not o.get("wrapscan", True):
        raise ExError(385 if forward else 384,
                      f"Search hit {'BOTTOM' if forward else 'TOP'} without match for: {pat}")
    raise ExError(486, f"Pattern not found: {pat}")


def _address(s: str, i: int, ctx: Ctx, base: int) -> tuple[int | None, int]:
    """One address at s[i:] (0-based line, may be -1 for "0"), or None when there is none."""
    i = _skip_white(s, i)
    line: int | None = None
    if i < len(s):
        c = s[i]
        if c == ".":
            line, i = base, i + 1
        elif c == "$":
            line, i = len(ctx.lines) - 1, i + 1
        elif c.isdigit():
            n, i = _number(s, i)
            line = n - 1
        elif c == "'":
            if i + 1 >= len(s):
                raise ExError(20, "Mark not set")
            name = s[i + 1]
            i += 2
            if name == "<" or name == ">" or name.isalpha() or name in "'`[]\"^.":
                p = ctx.marks.get(name) if ctx.marks else None
                if p is None:
                    raise ExError(20, "Mark not set")
                line = p.line if hasattr(p, "line") else p[0]
            else:
                raise ExError(20, "Mark not set")
        elif c in "/?":
            pat, rest = P.split_delim(s[i + 1:], c)
            i = len(s) - len(rest) if rest is not None else len(s)
            if pat == "":
                if ctx.last_pattern is None:
                    raise ExError(35, "No previous regular expression")
                pat = ctx.last_pattern
            line = _search_line(ctx, pat, base, c == "/")
            ctx.found_pattern = pat
        elif c == "\\" and i + 1 < len(s) and s[i + 1] in "/?&":
            k = s[i + 1]
            pat = ctx.last_sub_pattern if k == "&" else ctx.last_pattern
            if pat is None:
                raise ExError(35, "No previous regular expression")
            line = _search_line(ctx, pat, base, k != "?")
            i += 2
    # offsets: +N -N + - (a bare offset is from the cursor line)
    while True:
        i = _skip_white(s, i)
        if i < len(s) and s[i] in "+-":
            sign = 1 if s[i] == "+" else -1
            n, j = _number(s, i + 1)
            if line is None:
                line = base
            line += sign * (1 if n is None else n)
            i = j
        elif i < len(s) and s[i].isdigit() and line is not None:
            n, i = _number(s, i)           # "+3" written ".3" in Vim: a number after an address
            line += n
        else:
            break
    return line, i


def parse(line: str, ctx: Ctx) -> Cmd:
    """One command from the start of ``line`` (its ``|`` rest in ``Cmd.rest``)."""
    s = line
    i = 0
    while i < len(s) and s[i] in " \t:":
        i += 1
    # -- the range
    addrs: list[int] = []
    base = ctx.cursor_line
    if i < len(s) and s[i] == "%":
        addrs = [0, len(ctx.lines) - 1]
        i += 1
    while True:
        a, i = _address(s, i, ctx, base)
        i = _skip_white(s, i)
        if i < len(s) and s[i] in ",;":
            if a is None:
                a = base
            addrs.append(a)
            if s[i] == ";":
                if a < 0 or a >= len(ctx.lines):
                    raise ExError(16, "Invalid range")
                base = a
            i += 1
            continue
        if a is not None:
            addrs.append(a)
        break
    addrs = addrs[-2:]
    # -- the name ('"' there starts a comment: the line does nothing)
    i = _skip_white(s, i)
    if i < len(s) and s[i] == '"':
        cmd = Cmd(name="comment", text=line)
        return cmd
    j = i
    if j < len(s) and s[j].isalpha():
        while j < len(s) and s[j].isalpha() and s[j].isascii():
            j += 1
        typed = s[i:j]
    else:
        typed = next((sym for sym in _SYMBOLS if s.startswith(sym, i)), "")
        j = i + len(typed)
    name = lookup(typed) if typed else ""
    if typed and name is None:
        # ":ka": the mark command and its letter, written together
        if typed[0] == "k" and len(typed) == 2:
            name, j = "k", i + 1
        # ":s" with flags written together (":sg" is not Vim's; only these few)
        else:
            raise ExError(492, f"Not an editor command: {line.strip()}")
    cmd = Cmd(name or "", text=line.strip())
    _, flags = COMMANDS.get(cmd.name, ("", "R"))
    cmd.flags = flags
    # '>' and '<' repeat: ":>>>" shifts three times
    if cmd.name in (">", "<"):
        while j < len(s) and s[j] in " \t" + cmd.name:
            if s[j] == cmd.name:
                cmd.times += 1
            j += 1
    if j < len(s) and s[j] == "!" and cmd.name not in ("", ">", "<", "&", "&&", "~", "=", "!"):
        if "B" not in flags:
            raise ExError(477, "No ! allowed")
        cmd.bang = True
        j += 1
    # -- the argument, up to '|' unless the command takes the rest
    rest_s = s[j:]
    if "W" in flags or cmd.name == "":
        arg, rest = rest_s, None
        if cmd.name == "":
            arg, rest = _split_bar(rest_s)
    elif "M" in flags:
        arg, rest = _split_bar_raw(rest_s)
    else:
        arg, rest = _split_bar(rest_s)
    cmd.arg, cmd.rest = arg, rest
    # -- lines
    n = len(ctx.lines)
    cmd.addr_count = len(addrs)
    if not addrs:
        if "A" in flags:
            cmd.line1, cmd.line2 = 0, n - 1
        else:
            cmd.line1 = cmd.line2 = ctx.cursor_line
    elif len(addrs) == 1:
        cmd.line1 = cmd.line2 = addrs[0]
    else:
        cmd.line1, cmd.line2 = addrs
    if cmd.addr_count and "R" not in flags:
        raise ExError(481, "No range allowed")
    lo_ok = -1 if ("Z" in flags or cmd.name in ("move", "t", "copy", "")) else 0
    if cmd.addr_count and (min(cmd.line1, cmd.line2) < lo_ok or max(cmd.line1, cmd.line2) >= n):
        raise ExError(16, "Invalid range")
    if cmd.line1 > cmd.line2:
        # Vim asks "Backwards range given, OK to swap (y/n)?"; we refuse, as Vim does silently
        raise ExError(493, "Backwards range given")
    # -- register and count
    a = cmd.arg.strip()
    if "X" in flags and a and not a[0].isdigit() and (a[0].isalnum() or a[0] in '"-*+_'):
        if not (cmd.name == "put" and a[0] in "!"):
            cmd.reg, a = a[0], a[1:].strip()
    if "C" in flags and cmd.name not in ("substitute", "&", "&&", "~"):
        num, k = _number(a, 0)
        if num is not None:
            if num == 0:
                raise ExError(939, "Positive count required")
            cmd.count = num
            a = a[k:].strip()
            start = cmd.line2
            cmd.line1, cmd.line2 = start, min(start + num - 1, n - 1)
    cmd.arg = a if ("X" in flags or "C" in flags) and cmd.name not in (
        "substitute", "&", "&&", "~") else cmd.arg
    return cmd


def _split_bar_raw(s: str) -> tuple[str, str | None]:
    """Split at the first '|' with no backslash or Ctrl-V before it; the text is kept as is."""
    i = 0
    while i < len(s):
        c = s[i]
        if c in "\\\x16" and i + 1 < len(s):
            i += 2
            continue
        if c == "|":
            return s[:i], s[i + 1:]
        i += 1
    return s, None


def _split_bar(s: str) -> tuple[str, str | None]:
    """Split at the first '|' that has no backslash before it; '\\|' becomes '|'."""
    out = []
    i = 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            out.append("|")
            i += 2
            continue
        if c == "|":
            return "".join(out), s[i + 1:]
        out.append(c)
        i += 1
    return "".join(out), None
