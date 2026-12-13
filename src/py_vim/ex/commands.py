"""The ``:`` commands other than ``:s`` and ``:g`` (substitute.py), on the engine's Editor API.

Where the cursor ends is Vim's (measured by the oracle): after ``:d :m :t :j :> :< :pu`` on
the first non-blank of the line Vim names; ``:y`` leaves it alone.
"""
from __future__ import annotations

import re

from py_vim.core.buffer import Pos
from py_vim.ex import files as F
from py_vim.ex import info as I
from py_vim.ex import parse as X
from py_vim.ex import pattern as P
from py_vim.ex.errors import ExError
from py_vim.ex.substitute import _beginline, global_, state, substitute

HANDLERS = {}


def handler(*names):
    def deco(fn):
        for n in names:
            HANDLERS[n] = fn
        return fn
    return deco


def _lines_text(editor, a: int, b: int) -> str:
    return "\n".join(editor.lines[a:b + 1]) + "\n"


def _dest(editor, cmd) -> int:
    """The address after :m :t :co (0-based line, -1 for 0)."""
    arg = cmd.arg.strip()
    if not arg:
        raise ExError(14, "Invalid address")
    line, i = X._address(arg, 0, _ctx(editor), editor.cursor.line)
    if line is None or arg[i:].strip():
        raise ExError(14, "Invalid address")
    if line < -1 or line >= len(editor.lines):
        raise ExError(16, "Invalid range")
    return line


# -- a range alone ---------------------------------------------------------------------------

@handler("")
def _goto(editor, cmd):
    if not cmd.addr_count:
        return
    ln = max(cmd.line2, 0)
    editor.set_mark("'", editor.cursor)    # a jump: :3 then Ctrl-O comes back (Vim)
    if editor.options.startofline:
        _beginline(editor, ln)
    else:
        editor.cursor = Pos(ln, min(editor.cursor.col, max(len(editor.lines[ln]) - 1, 0)))


# -- lines -----------------------------------------------------------------------------------

@handler("delete")
def _delete(editor, cmd):
    a, b = cmd.line1, cmd.line2
    editor.registers.delete(cmd.reg, _lines_text(editor, a, b), "V", big=True)
    editor.cursor = Pos(a, 0)          # Vim is on the first line it deletes (undo comes back there)
    editor.buf.delete_lines(a, b)
    _beginline(editor, min(a, len(editor.lines) - 1))
    n = b - a + 1
    if n > editor.options.report:
        editor.msg(f"{n} fewer lines")


@handler("yank")
def _yank(editor, cmd):
    a, b = cmd.line1, cmd.line2
    editor.registers.yank(cmd.reg, _lines_text(editor, a, b), "V")
    n = b - a + 1
    if n > editor.options.report:
        editor.msg(f"{n} lines yanked")


@handler("put")
def _put(editor, cmd):
    name = cmd.reg or '"'
    r = editor.registers.get(name)
    if not r.text:
        raise ExError(353, f"Nothing in register {name}")
    new = r.lines()
    after = cmd.line2 - 1 if cmd.bang else cmd.line2      # :pu! puts above
    editor.buf.insert_lines(after + 1, new)
    _beginline(editor, after + len(new))


@handler("move")
def _move(editor, cmd):
    a, b = cmd.line1, cmd.line2
    dest = _dest(editor, cmd)
    if a <= dest < b:
        raise ExError(134, "Cannot move a range of lines into itself")
    if dest in (a - 1, b):
        _beginline(editor, b)
        return
    text = editor.lines[a:b + 1]
    buf = editor.buf
    n = b - a + 1
    if dest > b:
        buf.insert_lines(dest + 1, text)
        buf.delete_lines(a, b)
        last = dest
    else:
        buf.delete_lines(a, b)
        buf.insert_lines(dest + 1, text)
        last = dest + n
    _beginline(editor, last)
    if n > editor.options.report:
        editor.msg(f"{n} lines moved")


@handler("t", "copy")
def _copy(editor, cmd):
    a, b = cmd.line1, cmd.line2
    dest = _dest(editor, cmd)
    text = editor.lines[a:b + 1]
    editor.buf.insert_lines(dest + 1, text)
    _beginline(editor, dest + len(text))


@handler("join")
def _join(editor, cmd):
    a, b = cmd.line1, cmd.line2
    if cmd.count is None and a == b:
        b = a + 1
    n = len(editor.lines)
    if b >= n:
        if a >= n - 1:
            return
        b = n - 1
    if a == b:
        return
    editor.join_lines(a, b, spaces=not cmd.bang)
    _beginline(editor, a)


@handler(">", "<")
def _shift(editor, cmd):
    from py_vim.core.motions import first_nonblank_pos
    a, b = cmd.line1, cmd.line2
    before = editor.lines[a:b + 1]
    editor.shift_lines(a, b, cmd.name == ">", cmd.times)
    # Vim (measured): the last line of the range, at the first-non-blank column of the last
    # line the shift changed (or of the last line when none changed)
    changed = [a + i for i, t in enumerate(before) if editor.lines[a + i] != t]
    col = first_nonblank_pos(editor.lines, changed[-1] if changed else b).col
    line = editor.lines[b]
    editor.cursor = Pos(b, min(col, max(len(line) - 1, 0)))
    n = b - a + 1
    if n > editor.options.report:
        t = cmd.times
        editor.msg(f"{n} lines {cmd.name}ed {t} time{'s' if t > 1 else ''}")


@handler("normal")
def _normal(editor, cmd):
    keys = cmd.arg.lstrip(" \t")
    if not keys:
        raise ExError(471, "Argument required")
    toks = list(keys)
    if cmd.addr_count:
        for ln in range(cmd.line1, cmd.line2 + 1):
            if ln >= len(editor.lines):
                break
            editor.cursor = Pos(ln, 0)
            _run_normal(editor, toks, cmd.bang)
    else:
        _run_normal(editor, toks, cmd.bang)


def _run_normal(editor, toks, bang: bool) -> None:
    """``:normal!`` does not use mappings (measured: ``:nmap x dd`` then ``:normal! x``
    deletes one character)."""
    try:
        editor.normal(toks, remap=not bang)
    except TypeError:                  # an engine without mappings: nothing to skip
        editor.normal(toks)


@handler("sort")
def _sort(editor, cmd):
    a, b = cmd.line1, cmd.line2
    arg = cmd.arg
    flags = ""
    pat = None
    i = 0
    while i < len(arg):
        c = arg[i]
        if c in " \t":
            i += 1
        elif c in "nuirxfbo":
            flags += c
            i += 1
        elif not c.isalnum() and c not in '\\"|':
            pat, rest = P.split_delim(arg[i + 1:], c)
            if pat == "":
                pat = editor.last_pattern
                if pat is None:
                    raise ExError(35, "No previous regular expression")
            i = len(arg) - len(rest) if rest is not None else len(arg)
        else:
            raise ExError(474, f"Invalid argument: {arg[i:]}")
    rx = P.compile(pat, ignorecase=bool(editor.options.ignorecase),
                   smartcase=bool(editor.options.smartcase),
                   magic=bool(editor.options.magic)) if pat else None
    lines = editor.lines[a:b + 1]
    kind = next((f for f in "nxfbo" if f in flags), "")
    num_rx = {"n": r"-?\d+", "x": r"-?(?:0[xX])?[0-9a-fA-F]+", "f": r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?",
              "b": r"[01]+", "o": r"[0-7]+"}.get(kind)

    def key_text(s: str) -> str | None:
        if rx is None:
            return s
        m = rx.search(s)
        if not m:
            return None
        st, en = P.span(m)
        return s[st:en] if "r" in flags else s[en:]

    def key(s: str):
        t = key_text(s)
        if num_rx:
            m = re.search(num_rx, t if t is not None else s if rx is None else "")
            if not m:
                return (0, 0)
            v = m.group()
            base = {"n": 10, "x": 16, "b": 2, "o": 8}.get(kind)
            val = float(v) if kind == "f" else int(v.replace("0x", "").replace("0X", ""), base)
            return (1, val)
        if t is None:
            t = ""
        return t.lower() if "i" in flags else t

    if rx is not None and not num_rx:
        matched = [s for s in lines if key_text(s) is not None]
        unmatched = [s for s in lines if key_text(s) is None]
        srt = sorted(matched, key=key, reverse=cmd.bang)
        new = (srt + unmatched) if cmd.bang else (unmatched + srt)
    else:
        new = sorted(lines, key=key, reverse=cmd.bang)
    if "u" in flags:
        # unique: a line equal to the one before it (the whole line; case ignored with i)
        def same(x: str, y: str) -> bool:
            return x.lower() == y.lower() if "i" in flags else x == y
        out = []
        for s in new:
            if not (out and same(out[-1], s)):
                out.append(s)
        new = out
    if new != lines:
        buf = editor.buf
        buf.replace(Pos(a, 0), Pos(b, len(buf.lines[b])), "\n".join(new))
    deleted = len(lines) - len(new)
    if deleted > editor.options.report:
        editor.msg(f"{deleted} fewer lines")
    _beginline(editor, a)


# -- marks, printing ---------------------------------------------------------------------------

@handler("k", "mark")
def _mark(editor, cmd):
    name = cmd.arg.strip()
    if not name:
        raise ExError(471, "Argument required")
    if len(name) > 1:
        raise ExError(488, f"Trailing characters: {name[1:]}")
    if not (name.isascii() and name.isalpha() or name in "'`[]<>"):
        raise ExError(191, "Argument must be a letter or forward/backward quote")
    editor.set_mark(name, Pos(cmd.line2, 0))


@handler("print", "Print", "number", "#", "list")
def _print(editor, cmd):
    for ln in range(cmd.line1, cmd.line2 + 1):
        text = editor.lines[ln]
        if cmd.name in ("number", "#"):
            text = f"{ln + 1:>3} {text}"
        editor.msg(text)
    _beginline(editor, cmd.line2)


@handler("=")
def _equal(editor, cmd):
    editor.msg(str((cmd.line2 if cmd.addr_count else len(editor.lines) - 1) + 1))


# -- options, search highlight, help ---------------------------------------------------------

@handler("set", "setlocal", "setglobal")
def _set(editor, cmd):
    from py_vim.keys.options import OptionError
    try:
        shown = editor.options.set(cmd.arg.strip()) if cmd.arg.strip() else []
    except OptionError as e:
        code = int(str(e.code).lstrip("E") or 0)
        raise ExError(code, str(e).split(": ", 1)[-1]) from None
    for s in shown:
        editor.msg(s)


@handler("nohlsearch")
def _noh(editor, cmd):
    editor.no_hlsearch = True       # the UI hides the search highlight until the next search


@handler("help")
def _help(editor, cmd):
    editor.requests.append("help.overview")


@handler("undo", "redo")
def _undo(editor, cmd):
    if cmd.arg.strip():                # ":undo N": to change N, not here
        raise ExError(319, "Sorry, the command is not available in this version")
    # Vim closes the change being made first: ":2d|undo" takes back the :2d
    editor.undotree().split(editor.cursor)
    fn = getattr(editor, cmd.name, None)
    if callable(fn):
        fn(1)
    else:                              # an engine before its public undo()/redo()
        editor.normal(["u" if cmd.name == "undo" else "\x12"])


@handler("marks")
def _marks(editor, cmd):
    I.marks(editor, cmd)


@handler("registers", "display")
def _registers(editor, cmd):
    I.registers(editor, cmd)


@handler("messages")
def _messages(editor, cmd):
    I.messages(editor, cmd)


@handler("syntax")
def _syntax(editor, cmd):
    I.syntax(editor, cmd)


@handler("colorscheme")
def _colorscheme(editor, cmd):
    I.colorscheme(editor, cmd)


@handler("comment")
def _comment(editor, cmd):
    pass


def _map_or_var(editor, cmd):
    """The map family and :let / :unlet: the engine runs the whole command (its parsing,
    <leader>, the listing) through ``editor.run_var_or_map``."""
    run = getattr(editor, "run_var_or_map", None)
    if run is None:
        raise ExError(492, f"Not an editor command: {cmd.text.strip().lstrip(':')}")
    try:
        run(cmd.name, cmd.bang, cmd.arg.lstrip(" \t"))   # a trailing space is the map's
    except ExError:
        raise
    except Exception as e:             # noqa: BLE001 - the engine's MapError: "E31: No such mapping"
        code = str(getattr(e, "code", "") or "")
        text = str(e)
        if not code and text[:1] == "E" and ":" in text:
            code = text.split(":", 1)[0]
        if not code[1:].isdigit():
            raise
        raise ExError(int(code[1:]), text.split(": ", 1)[-1]) from None


# -- write and quit ----------------------------------------------------------------------------

def _write(editor, cmd, buf=None) -> bool:
    arg = cmd.arg.strip()
    partial = cmd.addr_count and not (cmd.line1 == 0 and cmd.line2 == len(editor.lines) - 1)
    if arg.startswith("!") or arg.startswith(">>") or partial:
        return F.write_part(editor, cmd, arg)
    return _save(editor, buf, F._expand(editor, arg) if arg else None, cmd.bang)


def _save(editor, buf, path=None, force=False) -> bool:
    """``editor.save``; with ``!`` it may write a read-only file (``force``, engine batch 5)."""
    import inspect
    try:
        takes = "force" in inspect.signature(editor.save).parameters
    except (TypeError, ValueError):
        takes = False
    return editor.save(buf, path, force=force) if takes else editor.save(buf, path)


def _more_windows(editor) -> bool:
    return sum(len(t.windows) for t in editor.tabs) > 1


@handler("write")
def _w(editor, cmd):
    _write(editor, cmd)


@handler("wq", "xit", "exit")
def _wq(editor, cmd):
    arg = cmd.arg.strip()
    if cmd.name == "wq" or editor.buf.modified or arg:
        if not _write(editor, cmd):
            return
    if _more_windows(editor):
        F._close(editor)
        return
    editor.requests.append("app.quit")


@handler("quit")
def _q(editor, cmd):
    if F.quit_window(editor, cmd):
        return
    _quit_all(editor, cmd)


@handler("qall", "quitall")
def _quit_all(editor, cmd):
    if not cmd.bang:
        mod = editor.modified_buffers()
        if mod:
            if cmd.name == "quit" and editor.buf.modified:
                raise ExError(37, "No write since last change (add ! to override)")
            b = mod[0]
            raise ExError(162, f'No write since last change for buffer "{b.path or "[No Name]"}"')
    editor.requests.append("app.quit")


@handler("wall")
def _wa(editor, cmd):
    for b in list(editor.modified_buffers()):
        _save(editor, b, None, cmd.bang)


@handler("wqall", "xall")
def _wqa(editor, cmd):
    if all(_save(editor, b, None, cmd.bang) for b in list(editor.modified_buffers())):
        editor.requests.append("app.quit")


# -- windows, tabs, buffers, files, the shell (files.py) ------------------------------------------

for _names, _fn in [
    (("edit",), F.edit), (("enew",), F.enew), (("split", "vsplit", "new", "vnew"), F.split),
    (("close",), F.close), (("only",), F.only),
    (("tabnew", "tabedit"), F.tabnew), (("tabnext",), F.tabnext),
    (("tabprevious", "tabNext"), F.tabprev), (("tabfirst", "tabrewind", "tablast"), F.tabfirst),
    (("tabclose",), F.tabclose), (("tabonly",), F.tabonly),
    (("buffer",), F.buffer), (("bnext", "bprevious", "bNext"), F.bnext),
    (("bdelete", "bwipeout"), F.bdelete), (("ls", "buffers", "files"), F.ls),
    (("!",), F.bang),
]:
    for _n in _names:
        HANDLERS[_n] = _fn


@handler("read")
def _read(editor, cmd):
    if cmd.bang:                       # ":r!cmd" is ":r !cmd"
        cmd.arg = "!" + cmd.arg
    F.read(editor, cmd)


# -- :s :g -------------------------------------------------------------------------------------

@handler("substitute", "&", "&&", "~")
def _s(editor, cmd):
    return substitute(editor, cmd)


@handler("global", "vglobal")
def _g(editor, cmd):
    from py_vim.ex import execute
    global_(editor, cmd, execute)


# -- the context address parsing needs ---------------------------------------------------------

class _Marks:
    def __init__(self, editor):
        self.editor = editor

    def get(self, name):
        return self.editor.get_mark(name)


def _ctx(editor) -> X.Ctx:
    o = editor.options
    return X.Ctx(lines=editor.lines, cursor_line=editor.cursor.line, marks=_Marks(editor),
                 last_pattern=editor.last_pattern, last_sub_pattern=state(editor).pattern,
                 opts={"ignorecase": bool(o.ignorecase), "smartcase": bool(o.smartcase),
                       "magic": bool(o.magic), "wrapscan": bool(o.wrapscan)})


def run_one(editor, line: str) -> str | None:
    """Run the first command of ``line``; returns what follows its ``|``."""
    ctx = _ctx(editor)
    cmd = X.parse(line, ctx)
    if ctx.found_pattern is not None:
        editor.last_pattern = ctx.found_pattern
    fn = HANDLERS.get(cmd.name)
    if fn is None:
        raise ExError(492, f"Not an editor command: {line.strip()}")
    after = fn(editor, cmd)
    return after if cmd.name in ("substitute", "&", "&&", "~") else cmd.rest


for _spec in X.MAP_NAMES:
    HANDLERS[_spec.replace("[", "").replace("]", "")] = _map_or_var
