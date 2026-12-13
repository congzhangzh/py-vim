"""Windows, tabs, buffers, files and the shell: ``:sp :vs :new :vne :close :only :tabnew
:tabn :tabp :tabc :tabo :e :ene :bn :bp :b :bd :ls :r :!cmd :{range}!filter :w !cmd``.

On the engine's window API (interfaces §3, §8) and io's ``files.load`` / ``location.parse``.
Where Vim's behaviour was measured (normal Vim, not Ex mode): ``:r file`` leaves the cursor
on the first new line, ``:r !cmd`` on the last, a filter on the first line of its range, each
on its first non-blank. Vim's 'hidden' is off: a buffer with changes is not left behind
without ``!`` (E37), unless another window shows it.
"""
from __future__ import annotations

import os
import subprocess
import sys

from py_vim.core.buffer import Buffer, Pos
from py_vim.ex.errors import ExError
from py_vim.ex.substitute import _beginline, state

# -- buffers ---------------------------------------------------------------------------------


def bufnr(editor, b) -> int:
    """Vim's buffer number: given once, in the order buffers are first seen, never reused."""
    st = state(editor)
    nums = st.__dict__.setdefault("bufnrs", {})
    for x in editor.buffers:
        if id(x) not in nums:
            nums[id(x)] = len(nums) + 1
    if id(b) not in nums:
        nums[id(b)] = len(nums) + 1
    return nums[id(b)]


def _add(editor, b: Buffer) -> Buffer:
    add = getattr(editor, "add_buffer", None) or editor._add_buffer
    add(b)
    bufnr(editor, b)
    return b


def _windows(editor):
    for t in editor.tabs:
        yield from t.windows


def _shown_elsewhere(editor, b) -> bool:
    return any(w.buffer is b and w is not editor.win for w in _windows(editor))


def _can_leave(editor, bang: bool) -> None:
    """E37 when the current buffer has changes, no other window shows it and no ``!``."""
    b = editor.buf
    if not bang and b.modified and not _shown_elsewhere(editor, b):
        raise ExError(37, "No write since last change (add ! to override)")


def _name(b) -> str:
    return b.path or "[No Name]"


def _same_path(a: str | None, b: str | None) -> bool:
    return bool(a and b) and os.path.abspath(a) == os.path.abspath(b)


def _expand(editor, arg: str) -> str:
    """``%`` the current file, ``#`` the alternate one (alone, as an argument)."""
    a = arg.strip()
    if a == "%":
        if not editor.buf.path:
            raise ExError(499, "Empty file name for '%' or '#', only works with \":p:h\"")
        return editor.buf.path
    if a == "#":
        alt = getattr(state(editor), "alt", None)
        if alt is None or alt.path is None:
            raise ExError(23, "No alternate file")
        return alt.path
    return a


def _load(editor, path: str) -> Buffer:
    for b in editor.buffers:
        if _same_path(b.path, path):
            return b
    try:
        from py_vim.io import files
        b = files.load(path)
    except IsADirectoryError:
        raise ExError(17, f'"{path}" is a directory') from None
    except OSError as e:
        raise ExError(484, f"Can't open file {path} ({e.strerror})") from None
    if b.path is None:
        b.path = path
    return _add(editor, b)


def _file_msg(editor, b: Buffer, new: bool) -> None:
    editor.msg(f'"{_name(b)}" [New]' if new else f'"{_name(b)}" {len(b.lines)}L')


def _show(editor, b: Buffer, line: int | None = None, col: int | None = None) -> None:
    """Show ``b`` in the current window; the old buffer becomes the alternate one."""
    if b is not editor.buf:
        state(editor).alt = editor.buf
        editor.edit(b)
    if line is not None:
        ln = max(0, min(line - 1, len(b.lines) - 1))
        if col:
            editor.cursor = Pos(ln, max(0, min(col - 1, max(len(b.lines[ln]) - 1, 0))))
        else:
            _beginline(editor, ln)


def _location(arg: str):
    try:
        from py_vim.io import location
        return location.parse(arg)
    except ImportError:
        return arg, None, None


def edit(editor, cmd) -> None:
    """``:e[!] [file[:line[:col]]]``: another file in this window, or this one again from disk."""
    arg = cmd.arg.strip()
    if arg in ("%", "#") and arg == "#":
        arg = _expand(editor, arg)
    if not arg or _same_path(_location(arg)[0], editor.buf.path) or arg == "%":
        path, line, col = (_location(arg) if arg and arg != "%" else (editor.buf.path, None, None))
        b = editor.buf
        if not b.path:
            raise ExError(32, "No file name")
        if b.modified and not cmd.bang:
            raise ExError(37, "No write since last change (add ! to override)")
        _reload(editor, b)
        if line is not None:
            _show(editor, b, line, col)
        return
    _can_leave(editor, cmd.bang)
    path, line, col = _location(arg)
    existed = os.path.exists(path)
    b = _load(editor, path)
    _show(editor, b, line, col)
    _file_msg(editor, b, not existed)


def _reload(editor, b: Buffer) -> None:
    from py_vim.io import files
    try:
        fresh = files.load(b.path)
    except OSError as e:
        raise ExError(484, f"Can't open file {b.path} ({e.strerror})") from None
    cur = editor.cursor
    b.replace(Pos(0, 0), b.end(), "\n".join(fresh.lines))
    b.encoding, b.bom, b.eol = fresh.encoding, fresh.bom, fresh.eol
    b.modified = False
    ln = min(cur.line, len(b.lines) - 1)
    _beginline(editor, ln)
    _file_msg(editor, b, False)


def enew(editor, cmd) -> None:
    _can_leave(editor, cmd.bang)
    _show(editor, _add(editor, Buffer([""])))


def split(editor, cmd) -> None:
    """``:sp [file]`` ``:vs [file]`` ``:new`` ``:vne``."""
    vertical = cmd.name in ("vsplit", "vnew")
    arg = _expand(editor, cmd.arg) if cmd.arg.strip() else ""
    line = col = None
    if cmd.name in ("new", "vnew") and not arg:
        b = _add(editor, Buffer([""]))
    elif arg:
        path, line, col = _location(arg)
        existed = os.path.exists(path)
        b = _load(editor, path)
        _file_msg(editor, b, not existed)
    else:
        b = None
    editor.split(vertical=vertical, buffer=b)
    if line is not None:
        _show(editor, editor.buf, line, col)


def _close(editor, win=None) -> None:
    try:
        editor.close_window(win)
    except Exception as e:   # noqa: BLE001 - the engine's EditorError: E444
        code = getattr(e, "code", "") or "E444"
        raise ExError(int(str(code).lstrip("E") or 444),
                      str(e).split(": ", 1)[-1]) from None


def close(editor, cmd) -> None:
    b = editor.buf
    if not cmd.bang and b.modified and not _shown_elsewhere(editor, b):
        raise ExError(37, "No write since last change (add ! to override)")
    _close(editor)


def only(editor, cmd) -> None:
    keep = editor.win
    if not cmd.bang:
        for w in editor.tab.windows:
            if w is not keep and w.buffer.modified and w.buffer is not keep.buffer and \
                    not any(x.buffer is w.buffer for x in _windows(editor)
                            if x not in editor.tab.windows):
                raise ExError(445, "Other window contains changes")
    editor.only()


def quit_window(editor, cmd) -> bool:
    """``:q`` with other windows open: close this one (True); False when it is the last."""
    if sum(1 for _ in _windows(editor)) <= 1:
        return False
    close(editor, cmd)
    return True


# -- tabs ----------------------------------------------------------------------------------

def tabnew(editor, cmd) -> None:
    arg = cmd.arg.strip()
    if arg:
        path, line, col = _location(_expand(editor, arg))
        existed = os.path.exists(path)
        b = _load(editor, path)
        editor.tabnew(b)
        _file_msg(editor, b, not existed)
        if line is not None:
            _show(editor, b, line, col)
    else:
        editor.tabnew(_add(editor, Buffer([""])))


def _tab_index(editor) -> int:
    return editor.tabs.index(editor.tab)


def tabnext(editor, cmd) -> None:
    n = len(editor.tabs)
    a = cmd.arg.strip()
    if a:
        if not a.isdigit() or not 1 <= int(a) <= n:
            raise ExError(475, f"Invalid argument: {a}")
        editor.select_tab(int(a) - 1)
    else:
        editor.select_tab((_tab_index(editor) + 1) % n)


def tabprev(editor, cmd) -> None:
    a = cmd.arg.strip()
    k = int(a) if a.isdigit() else 1
    editor.select_tab((_tab_index(editor) - k) % len(editor.tabs))


def tabfirst(editor, cmd) -> None:
    editor.select_tab(0 if cmd.name in ("tabfirst", "tabrewind") else len(editor.tabs) - 1)


def tabclose(editor, cmd) -> None:
    if len(editor.tabs) == 1:
        raise ExError(784, "Cannot close last tab page")
    t = editor.tab
    others = [w for x in editor.tabs if x is not t for w in x.windows]
    if not cmd.bang:
        for w in t.windows:
            if w.buffer.modified and not any(o.buffer is w.buffer for o in others):
                raise ExError(445, "Other window contains changes")
    for w in list(t.windows):
        _close(editor, w)


def tabonly(editor, cmd) -> None:
    keep = editor.tab
    for t in [t for t in editor.tabs if t is not keep]:
        editor.tab = t
        tabclose(editor, cmd)
    editor.tab = keep


# -- the buffer list -------------------------------------------------------------------------

def _by_arg(editor, arg: str) -> Buffer:
    a = arg.strip()
    if a == "#":
        alt = getattr(state(editor), "alt", None)
        if alt is None or alt not in editor.buffers:
            raise ExError(23, "No alternate file")
        return alt
    if a == "%":
        return editor.buf
    if a.isdigit():
        for b in editor.buffers:
            if bufnr(editor, b) == int(a):
                return b
        raise ExError(86, f"Buffer {a} does not exist")
    hits = [b for b in editor.buffers if b.path and (_same_path(b.path, a) or a in b.path)]
    exact = [b for b in hits if b.path and (b.path == a or os.path.basename(b.path) == a)]
    if len(exact) == 1:
        return exact[0]
    if len(hits) > 1:
        raise ExError(93, f"More than one match for {a}")
    if not hits:
        raise ExError(94, f"No matching buffer for {a}")
    return hits[0]


def buffer(editor, cmd) -> None:
    a = cmd.arg.strip()
    if not a and cmd.addr_count:
        a = str(cmd.line2 + 1)        # ":3b" is ":b 3" (the count is read as a line number)
    if not a:
        return
    b = _by_arg(editor, a)
    if b is editor.buf:
        return
    _can_leave(editor, cmd.bang)
    _show(editor, b)


def bnext(editor, cmd) -> None:
    a = cmd.arg.strip()
    k = int(a) if a.isdigit() else 1
    bufs = editor.buffers
    if len(bufs) < 2:
        return
    _can_leave(editor, cmd.bang)
    i = bufs.index(editor.buf)
    step = -k if cmd.name in ("bprevious", "bNext") else k
    _show(editor, bufs[(i + step) % len(bufs)])


def bdelete(editor, cmd) -> None:
    a = cmd.arg.strip()
    b = _by_arg(editor, a) if a else editor.buf
    if b.modified and not cmd.bang:
        raise ExError(89, f"No write since last change for buffer {bufnr(editor, b)} "
                          "(add ! to override)")
    rest = [x for x in editor.buffers if x is not b]
    alt = getattr(state(editor), "alt", None)
    nxt = alt if alt in rest else (rest[0] if rest else None)
    if nxt is None:
        nxt = _add(editor, Buffer([""]))
    cur = editor.win
    for w in list(_windows(editor)):
        if w.buffer is b:
            editor.focus(w)
            editor.edit(nxt)
    editor.focus(cur)
    if b in editor.buffers:
        editor.buffers.remove(b)
    if getattr(state(editor), "alt", None) is b:
        state(editor).alt = None


def ls(editor, cmd) -> None:
    alt = getattr(state(editor), "alt", None)
    shown = {id(w.buffer) for w in _windows(editor)}
    for b in editor.buffers:
        flag = "%" if b is editor.buf else "#" if b is alt else " "
        active = "a" if id(b) in shown else "h"
        mod = "+" if b.modified else " "
        cur = editor.cursor.line + 1 if b is editor.buf else 1
        head = f"{bufnr(editor, b):>3} {flag}{active} {mod} \"{_name(b)}\""
        editor.msg(f"{head:<40} line {cur}")


# -- reading, the shell --------------------------------------------------------------------------

def _shell_cmd(editor, text: str) -> str:
    """Vim's expansions in a shell command: ``%`` the file, ``#`` the alternate, ``!`` the
    previous command (a backslash makes each literal)."""
    st = state(editor)
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text) and text[i + 1] in "%#!":
            out.append(text[i + 1])
            i += 2
            continue
        if c == "%":
            out.append(_quote_path(_expand(editor, "%")))
        elif c == "#":
            out.append(_quote_path(_expand(editor, "#")))
        elif c == "!":
            prev = getattr(st, "last_shell", None)
            if prev is None:
                raise ExError(34, "No previous command")
            out.append(prev)
        else:
            out.append(c)
        i += 1
    cmdline = "".join(out)
    st.last_shell = cmdline
    return cmdline


def _quote_path(p: str) -> str:
    return p if all(ch.isalnum() or ch in "/._-:\\" for ch in p) else f'"{p}"'


def run_shell(cmdline: str, stdin: str | None = None) -> tuple[list[str], int]:
    """Run a shell command (sh -c / cmd /c): its output lines (stdout and stderr, as Vim's
    'shellredir' does) and its exit code."""
    env = dict(os.environ, PYTHONUTF8="1")
    r = subprocess.run(cmdline, shell=True, input=stdin, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env,
                       stdin=None if stdin is not None else subprocess.DEVNULL)
    out = (r.stdout or "") + (r.stderr or "")
    out = out.replace("\r\n", "\n")
    if out.endswith("\n"):
        out = out[:-1]
    return (out.split("\n") if out else []), r.returncode


def bang(editor, cmd) -> None:
    """``:!cmd`` (output to messages) and ``:{range}!filter`` (the lines through the command)."""
    text = cmd.arg
    if not text.strip():
        raise ExError(471, "Argument required")
    cmdline = _shell_cmd(editor, text)
    if not cmd.addr_count:
        lines, rc = run_shell(cmdline)
        for ln in lines:
            editor.msg(ln)
        if rc:
            editor.msg(f"shell returned {rc}", "warning")
        return
    a, b = cmd.line1, cmd.line2
    data = "\n".join(editor.lines[a:b + 1]) + "\n"
    lines, rc = run_shell(cmdline, data)
    buf = editor.buf
    if lines:
        buf.replace(Pos(a, 0), Pos(b, len(buf.lines[b])), "\n".join(lines))
    else:
        buf.delete_lines(a, b)
    _beginline(editor, min(a, len(editor.lines) - 1))
    n = b - a + 1
    if n > editor.options.report:
        editor.msg(f"{n} lines filtered")
    if rc:
        editor.msg(f"shell returned {rc}", "warning")


def read(editor, cmd) -> None:
    """``:r [file]`` / ``:r !cmd``: put the lines below the line (``:0r`` at the top)."""
    arg = cmd.arg.strip()
    at = cmd.line2                     # -1 for ":0r"
    if arg.startswith("!"):
        lines, rc = run_shell(_shell_cmd(editor, arg[1:]))
        if rc:
            editor.msg(f"shell returned {rc}", "warning")
        if not lines:
            return
        editor.buf.insert_lines(at + 1, lines)
        _beginline(editor, at + len(lines))
        return
    path = _expand(editor, arg) if arg else editor.buf.path
    if not path:
        raise ExError(32, "No file name")
    try:
        from py_vim.io import files
        if os.path.isdir(path):
            raise ExError(17, f'"{path}" is a directory')
        if not os.path.exists(path):
            raise ExError(484, f"Can't open file {path}")
        lines = files.load(path).lines
    except OSError as e:
        raise ExError(484, f"Can't open file {path} ({e.strerror})") from None
    editor.buf.insert_lines(at + 1, lines)
    _beginline(editor, at + 1)
    editor.msg(f'"{path}" {len(lines)}L')


def write_part(editor, cmd, arg: str) -> bool:
    """``:{range}w[!] file`` and ``:w !cmd``: some lines to a file, or all to a command."""
    a, b = cmd.line1, cmd.line2
    text_lines = editor.lines[a:b + 1]
    if arg.startswith("!"):
        lines, rc = run_shell(_shell_cmd(editor, arg[1:]), "\n".join(text_lines) + "\n")
        for ln in lines:
            editor.msg(ln)
        if rc:
            editor.msg(f"shell returned {rc}", "warning")
        return True
    append = arg.startswith(">>")
    path = arg[2:].strip() if append else arg
    if not path:
        path = editor.buf.path or ""
        if not path:
            raise ExError(32, "No file name")
    if not append and os.path.exists(path) and not cmd.bang and not _same_path(path, editor.buf.path):
        raise ExError(13, "File exists (add ! to override)")
    if not append and _same_path(path, editor.buf.path) and not cmd.bang:
        raise ExError(140, "Use ! to write partial buffer")
    b0 = editor.buf
    try:
        from py_vim.io import files
        data = files.encode(text_lines, b0.encoding, b0.bom and not append, b0.eol)
    except (ImportError, AttributeError, TypeError):
        data = (b0.eol.join(text_lines) + b0.eol).encode(b0.encoding or "utf-8")
    with open(path, "ab" if append else "wb") as f:
        f.write(data)
    editor.msg(f'"{path}" {len(text_lines)}L {"appended" if append else "written"}')
    return True


_ = sys
