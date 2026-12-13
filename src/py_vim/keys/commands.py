"""The Normal-mode commands that are not motions or operators (``x p J r ~ u . q @ m :`` ...),
Visual mode, put, join, Ctrl-A/Ctrl-X, and the command-line input for ``: / ?``.

``_NORMAL`` maps a key (or a two-key name such as ``"gJ"``) to a function ``(editor, count,
register)``; a function that reads more keys is a generator.
"""
from __future__ import annotations

import re

from py_vim.core import motions as M
from py_vim.core import search as S
from py_vim.core.buffer import Pos
from py_vim.core.chars import first_nonblank, last_col, next_col, prev_col
from py_vim.core.registers import BLOCK, block_type
from py_vim.keys.normal import (_MOTIONS, _NORMAL, _OPERATORS, CTRL_V, ESC, INF, Motion,
                                Region, _case_map, _literal_key)

_VISUAL_DOT = "\x00vis"


def cmd(*keys):
    def deco(fn):
        for k in keys:
            _NORMAL[k] = fn
        return fn
    return deco


def _n(count: int) -> int:
    return count or 1


# =============================================================================================
# simple changes
# =============================================================================================

@cmd("x", "<Del>")
def _x(ed, count, reg):
    line = ed.lines[ed.cursor.line]
    if not line:
        raise ed.error()
    yield from ed._operator_on("d", "l", count, reg)


@cmd("X")
def _X(ed, count, reg):
    if ed.cursor.col == 0:
        raise ed.error()
    yield from ed._operator_on("d", "h", count, reg)


@cmd("D")
def _D(ed, count, reg):
    yield from ed._operator_on("d", "$", count, reg)


@cmd("C")
def _C(ed, count, reg):
    yield from ed._operator_on("c", "$", count, reg)


@cmd("s")
def _s(ed, count, reg):
    line = ed.lines[ed.cursor.line]
    if not line:
        yield from ed._insert_session("i", 1)
        return
    yield from ed._operator_on("c", "l", count, reg)


@cmd("S")
def _S(ed, count, reg):
    yield from ed._operator_on("c", "c", count, reg)


@cmd("Y")
def _Y(ed, count, reg):
    yield from ed._operator_on("y", "y", count, reg)


@cmd("r")
def _r(ed, count, reg):
    ed.mode = "op_pending"
    ch = yield from ed._getkey()
    ed.mode = "normal"
    if ch == ESC:
        ed._dot_ok = False
        return
    if ch in ("\x16", "\x11"):
        ch = yield from ed._getkey()
    n = _n(count)
    p = ed.cursor
    line = ed.lines[p.line]
    cols = [p.col]
    for _ in range(n - 1):
        cols.append(next_col(line, cols[-1]))
    if cols[-1] >= len(line):
        raise ed.error()
    end = next_col(line, cols[-1])
    if ch in ("\r", "\n"):
        indent = line[:first_nonblank(line)] if ed.options.autoindent else ""
        head = line[:p.col].rstrip(" \t")
        ed.buf.replace(Pos(p.line, len(head)), Pos(p.line, end), "\n" + indent)
        ed.cursor = Pos(p.line + 1, len(indent))
        return
    c = _literal_key(ch)
    if c is None:
        raise ed.error()
    ed.buf.replace(p, Pos(p.line, end), c * n)
    ed.cursor = Pos(p.line, p.col + len(c) * (n - 1))


@cmd("~")
def _tilde(ed, count, reg):
    if ed.options.tildeop:
        yield from ed._operator("g~", count, reg)
        return
    p = ed.cursor
    line = ed.lines[p.line]
    if not line:
        raise ed.error()
    end = p.col
    for _ in range(_n(count)):
        if end >= len(line):
            break
        end = next_col(line, end)
    part = line[p.col:end]
    t = _case_map(part, str.swapcase)
    if t != part:
        ed.buf.replace(p, Pos(p.line, end), t)
    ed.cursor = Pos(p.line, end)


@cmd("J")
def _J(ed, count, reg):
    n = max(_n(count), 2)
    if ed.cursor.line + 1 >= len(ed.lines):
        raise ed.error()
    last = min(ed.cursor.line + n - 1, len(ed.lines) - 1)
    ed._join(ed.cursor.line, last, True)


@cmd("gJ")
def _gJ(ed, count, reg):
    n = max(_n(count), 2)
    if ed.cursor.line + 1 >= len(ed.lines):
        raise ed.error()
    last = min(ed.cursor.line + n - 1, len(ed.lines) - 1)
    ed._join(ed.cursor.line, last, False)


@cmd("\x01", "\x18")
def _ctrl_a(ed, count, reg):
    if not ed._increment(_n(count)):
        raise ed.error()


# put
@cmd("p", "P", "gp", "gP", "]p", "[p", "]P", "[P")
def _put_cmd(ed, count, reg):
    k = ed._cmd_keys[-1]
    full = "".join(ed._cmd_keys[-2:]) if len(ed._cmd_keys) >= 2 and ed._cmd_keys[-2] in "g[]" else k
    after = full in ("p", "gp", "]p")
    ed._put(reg, _n(count), after, gp=full.startswith("g"))


# =============================================================================================
# inserting
# =============================================================================================

@cmd("i", "<Insert>")
def _i(ed, count, reg):
    yield from ed._insert_session("i", _n(count))


@cmd("a")
def _a(ed, count, reg):
    line = ed.lines[ed.cursor.line]
    if line:
        ed.cursor = Pos(ed.cursor.line, next_col(line, ed.cursor.col))
    yield from ed._insert_session("a", _n(count))


@cmd("A")
def _A(ed, count, reg):
    ed.cursor = Pos(ed.cursor.line, len(ed.lines[ed.cursor.line]))
    yield from ed._insert_session("A", _n(count))


@cmd("I")
def _I(ed, count, reg):
    line = ed.lines[ed.cursor.line]
    ed.cursor = Pos(ed.cursor.line, first_nonblank(line))
    yield from ed._insert_session("I", _n(count))


@cmd("gI")
def _gI(ed, count, reg):
    ed.cursor = Pos(ed.cursor.line, 0)
    yield from ed._insert_session("gI", _n(count))


@cmd("gi")
def _gi(ed, count, reg):
    p = ed.get_mark("^")
    if p is not None:
        ed.cursor = Pos(p.line, min(p.col, len(ed.lines[p.line])))
    yield from ed._insert_session("i", _n(count))


@cmd("o")
def _o(ed, count, reg):
    ed._open_line(below=True)
    yield from ed._insert_session("o", _n(count))


@cmd("O")
def _O(ed, count, reg):
    ed._open_line(below=False)
    yield from ed._insert_session("O", _n(count))


@cmd("R")
def _R(ed, count, reg):
    yield from ed._insert_session("R", _n(count))


# =============================================================================================
# undo, repeat, macros, marks
# =============================================================================================

@cmd("u", "g-")
def _u(ed, count, reg):
    ed._dot_ok = False
    ed.undo(_n(count))


@cmd("\x12", "g+")
def _redo(ed, count, reg):
    ed._dot_ok = False
    ed.redo(_n(count))


@cmd("U")
def _U(ed, count, reg):
    ed._dot_ok = False
    p = ed.undotree().undo_line(ed.cursor)
    if p is None:
        raise ed.error()
    ed.cursor = p
    ed._clamp()


@cmd(".")
def _dot(ed, count, reg):
    ed._dot_ok = False
    d = ed.dot
    if d is None:
        raise ed.error()
    keys = list(d.keys)
    n = count or d.count
    if keys and keys[0] == _VISUAL_DOT:
        ed.stuff(keys[:4] + ([str(n)] if count else []) + keys[4:])
        return
    pre = []
    # a register stays in front of the count: "a3dw
    if len(keys) >= 2 and keys[0] == '"':
        pre, keys = keys[:2], keys[2:]
        if pre[1].isdigit() and pre[1] != "0" and pre[1] != "9":
            # "1p... : the next . puts "2
            pre = ['"', str(int(pre[1]) + 1)]
    ed.stuff(pre + (list(str(n)) if n else []) + keys)


@cmd(_VISUAL_DOT)
def _visual_dot(ed, count, reg):
    """``.`` after a Visual operator: the same size of area from the cursor."""
    mode = yield from ed._getkey()
    nl = int((yield from ed._getkey()))
    nc = int((yield from ed._getkey()))
    p = ed.cursor
    last = min(p.line + nl, len(ed.lines) - 1)
    ed.visual_mode = mode
    ed.visual_start = p
    if mode == "V":
        end = Pos(last, p.col)
    elif mode == "v":
        if nl == 0:
            line = ed.lines[p.line]
            c = p.col
            for _ in range(nc):
                c = next_col(line, c) if c < len(line) - 1 else c
            end = Pos(p.line, c)
        else:
            end = Pos(last, min(nc, last_col(ed.lines[last])))
    else:
        vc = ed._vcol(p) + nc
        end = Pos(last, M.col_for_want(ed.lines[last], vc, ed.options.tabstop))
    ed.cursor = end
    ed.mode = {"v": "visual", "V": "visual_line", CTRL_V: "visual_block"}[mode]
    reg2, count2, k = yield from ed._prefix()
    yield from ed._visual_key(k, count2, reg2 or reg)
    keys = ed._cmd_keys
    ed._cmd_keys = [_VISUAL_DOT, mode, str(nl), str(nc)] + keys[4:]


@cmd("q")
def _q(ed, count, reg):
    ed._dot_ok = False
    if ed.recording is not None:
        keys = ed._rec_keys[:-1]       # the q that ends it is not part of it
        name = ed.recording
        ed.recording = None
        text = _keys_to_text(keys)
        ed.registers.set(name, text, "v", follow=False)
        return
    name = yield from ed._getkey()
    if name == ESC:
        return
    if not (name.isalnum() and name.isascii() or name == '"'):
        raise ed.error()
    ed.recording = name
    ed._rec_keys = []


@cmd("@")
def _at(ed, count, reg):
    ed._dot_ok = False
    name = yield from ed._getkey()
    if name == "@":
        if ed.last_macro is None:
            raise ed.error("E748: No previously used register", "E748")
        name = ed.last_macro
    if name == ":":
        line = ed.history[":"][-1] if ed.history[":"] else None
        if line is None:
            raise ed.error("E30: No previous command line", "E30")
        ed.last_macro = ":"
        for _ in range(_n(count)):
            ed._ex(line)
        return
    if not (name.isalnum() or name in '"-*+.'):
        raise ed.error()
    r = ed.registers.get(name.lower())
    ed.last_macro = name
    toks = _text_to_keys(r.text)
    ed.stuff(toks * _n(count))


@cmd("m")
def _m(ed, count, reg):
    ed._dot_ok = False
    name = yield from ed._getkey()
    if name == ESC:
        return
    if name.isalpha() and name.isascii() or name in "'`[]<>":
        ed.set_mark(name, ed.cursor)
        return
    raise ed.error()


# =============================================================================================
# command line, search repeats
# =============================================================================================

@cmd(":")
def _colon(ed, count, reg):
    ed._dot_ok = False
    pre = ""
    if count:
        pre = ".,.+" + str(count - 1) if count > 1 else "."
    line = yield from ed._read_cmdline(":", pre)
    if line is None:
        return
    tick = ed.buf.changedtick
    ed._ex(line)
    _ = tick


@cmd("&")
def _amp(ed, count, reg):
    ed._ex("s")


@cmd("g&")
def _gamp(ed, count, reg):
    ed._ex("%s//~/&")


@cmd("ZZ")
def _ZZ(ed, count, reg):
    ed._dot_ok = False
    ed._ex("x")


@cmd("ZQ")
def _ZQ(ed, count, reg):
    ed._dot_ok = False
    ed._ex("q!")


@cmd("\x07")
def _ctrl_g(ed, count, reg):
    ed._dot_ok = False
    b = ed.buf
    n = len(b.lines)
    name = b.path or "[No Name]"
    mod = " [Modified]" if b.modified else ""
    pct = (ed.cursor.line + 1) * 100 // n
    ed.msg(f'"{name}"{mod} {n} line{"s" if n != 1 else ""} --{pct}%--')


@cmd("ga")
def _ga(ed, count, reg):
    ed._dot_ok = False
    line = ed.lines[ed.cursor.line]
    if not line:
        ed.msg("NUL")
        return
    ch = line[ed.cursor.col]
    o = ord(ch)
    ed.msg(f"<{ch}> {o}, Hex {o:02x}, Oct {o:03o}" if o < 0x10000 else f"<{ch}> {o}, Hex {o:08x}")


@cmd("\x1b", "\x03")
def _esc(ed, count, reg):
    ed._dot_ok = False
    if ed._cmd_keys == ["\x1b"] and not count:
        ed.bells += 1


@cmd("\x0c")
def _ctrl_l(ed, count, reg):
    ed._dot_ok = False


@cmd("\x1a")
def _ctrl_z(ed, count, reg):
    ed._dot_ok = False
    ed.requests.append("app.suspend")


@cmd("\x17")
def _ctrl_w_cmd(ed, count, reg):
    yield from ed._ctrl_w(count)


@cmd("gt", "<C-PageDown>")
def _gt(ed, count, reg):
    ed._tab_next(count, back=False)


@cmd("gT", "<C-PageUp>")
def _gT(ed, count, reg):
    ed._tab_next(count, back=True)


@cmd("\x0f")
def _ctrl_o(ed, count, reg):
    ed._dot_ok = False
    ed.jump_older(_n(count))


@cmd("\t", "<Tab>")
def _ctrl_i(ed, count, reg):
    ed._dot_ok = False
    ed.jump_newer(_n(count))


@cmd("<F1>")
def _f1(ed, count, reg):
    ed._dot_ok = False
    ed.requests.append("help.overview")


# =============================================================================================
# scrolling (screen keys: they read win.top/height)
# =============================================================================================

def _scroll(ed, delta: int, move_cursor: bool):
    w = ed.win
    last = len(ed.lines) - 1
    top = min(max(w.top + delta, 0), max(last, 0))
    w.top = top
    if move_cursor:
        ln = min(max(ed.cursor.line + delta, 0), last)
        ed.cursor = ed._first_nonblank(ln) if ed.options.startofline else Pos(ln, ed.cursor.col)
    bot = top + w.height - 1
    if ed.cursor.line < top:
        ed.cursor = Pos(top, ed.cursor.col)
    elif ed.cursor.line > bot:
        ed.cursor = Pos(min(bot, last), ed.cursor.col)
    ed._clamp()


@cmd("\x05")
def _ctrl_e(ed, count, reg):
    ed._dot_ok = False
    _scroll(ed, _n(count), False)


@cmd("\x19")
def _ctrl_y(ed, count, reg):
    ed._dot_ok = False
    _scroll(ed, -_n(count), False)


@cmd("\x04", "\x15")
def _ctrl_du(ed, count, reg):
    ed._dot_ok = False
    k = ed._cmd_keys[-1]
    if count:
        ed.options.scroll = count if hasattr(ed.options, "scroll") else None
    half = max(ed.win.height // 2, 1)
    _scroll(ed, half if k == "\x04" else -half, True)


@cmd("\x06", "<PageDown>", "<S-Down>")
def _ctrl_f(ed, count, reg):
    ed._dot_ok = False
    _scroll(ed, _n(count) * max(ed.win.height - 2, 1), True)


@cmd("\x02", "<PageUp>", "<S-Up>")
def _ctrl_b(ed, count, reg):
    ed._dot_ok = False
    _scroll(ed, -_n(count) * max(ed.win.height - 2, 1), True)


@cmd("zz", "zt", "zb", "z\r", "z.", "z-")
def _z(ed, count, reg):
    ed._dot_ok = False
    k = "".join(ed._cmd_keys[-2:])
    w = ed.win
    if count:
        ed.cursor = Pos(min(count - 1, len(ed.lines) - 1), ed.cursor.col)
    ln = ed.cursor.line
    if k in ("zt", "z\r"):
        w.top = ln
    elif k in ("zz", "z."):
        w.top = max(ln - w.height // 2, 0)
    else:
        w.top = max(ln - w.height + 1, 0)
    if k in ("z\r", "z.", "z-"):
        ed.cursor = ed._first_nonblank(ln)


# =============================================================================================
# Visual mode
# =============================================================================================

@cmd("v", "V", CTRL_V)
def _visual_start(ed, count, reg):
    ed._dot_ok = False
    k = ed._cmd_keys[-1]
    ed.visual_mode = k
    ed.visual_start = ed.cursor
    ed.mode = {"v": "visual", "V": "visual_line", CTRL_V: "visual_block"}[k]
    if count and ed.last_visual is not None:
        pass


@cmd("gv")
def _gv(ed, count, reg):
    ed._dot_ok = False
    if ed.last_visual is None:
        raise ed.error()
    mode, a, b, want = ed.last_visual
    if ed.visual_mode:
        ed.last_visual = (ed.visual_mode, ed.visual_start, ed.cursor, ed.win.curswant)
    ed.visual_mode = mode
    ed.visual_start = ed.buf.clamp(a)
    ed.cursor = ed.buf.clamp(b)
    ed.win.curswant = want
    ed._set_want = False
    ed.mode = {"v": "visual", "V": "visual_line", CTRL_V: "visual_block"}[mode]


class CommandsMixin:
    # -- helpers for commands that are an operator and a motion ----------------------------------
    def _operator_on(self, op: str, motion: str, count: int, reg):
        """``x`` = ``dl``, ``D`` = ``d$``, ``S`` = ``cc``, ``Y`` = ``yy`` (with their count)."""
        self.stuff_inner = None
        n = _n(count)
        if motion == op[-1] or motion in ("c", "y") and op in ("c", "y"):
            last = self.cursor.line + n - 1
            if last >= len(self.lines):
                if self.cursor.line == len(self.lines) - 1:
                    raise self.error()
                last = len(self.lines) - 1
            start = self.cursor if op == "y" else self._first_nonblank(self.cursor.line)
            r = Region("line", Pos(self.cursor.line, 0), Pos(last, 0), cursor=start)
            yield from self._apply(op, r, n, reg, motion)
            return
        m = yield from self._run_motion(_MOTIONS[motion], motion, count, op)
        if m is None:
            raise self.error()
        r = self._motion_region(m, op, None)
        yield from self._apply(op, r, n, reg, motion)

    # -- join ------------------------------------------------------------------------------------
    def _join(self, first: int, last: int, spaces: bool) -> None:
        if last <= first:
            last = first + 1
        if last >= len(self.lines):
            raise self.error()
        col = 0
        for _ in range(last - first):
            cur = self.lines[first]
            nxt = self.lines[first + 1]
            if spaces:
                body = nxt.lstrip(" \t")
                cut = len(nxt) - len(body)
                if not body or not cur:
                    sp = ""
                elif cur.endswith((" ", "\t")):
                    sp = ""
                elif body.startswith(")"):
                    sp = ""
                elif self.options.joinspaces and cur.endswith((".", "!", "?")):
                    sp = "  "
                else:
                    sp = " "
                # trailing white space of the line stays; leading of the next goes
                self.buf.replace(Pos(first, len(cur)), Pos(first + 1, cut), sp)
                col = len(cur) if sp or not body else len(cur)
                if not sp and cur.endswith((" ", "\t")) and body:
                    col = len(cur) - 1
                if not body:
                    col = max(len(cur) - (1 if cur.endswith((" ", "\t")) else 0), 0)
                    col = len(cur)
            else:
                self.buf.replace(Pos(first, len(cur)), Pos(first + 1, 0), "")
                col = len(cur)
        line = self.lines[first]
        self.cursor = Pos(first, min(col, last_col(line)))
        self.set_mark("[", Pos(first, 0))
        self.set_mark("]", self.cursor)

    # -- put -------------------------------------------------------------------------------------
    def _put(self, reg, count: int, after: bool, gp: bool = False, text_reg=None) -> None:
        r = text_reg if text_reg is not None else self.registers.get(reg or '"')
        if not r.text and not r.type:
            raise self.error(f"E353: Nothing in register {reg or chr(34)}", "E353")
        p = self.cursor
        if r.type == "V":
            lines = r.lines() * count
            at = p.line + 1 if after else p.line
            self.buf.insert_lines(at, lines)
            end_line = at + len(lines) - 1
            self.set_mark("[", Pos(at, 0))
            self.set_mark("]", Pos(end_line, 0))
            if gp:
                self.cursor = Pos(min(end_line + 1, len(self.lines) - 1), 0)
                if end_line + 1 >= len(self.lines):
                    self.cursor = Pos(len(self.lines) - 1, 0)
            else:
                self.cursor = self._first_nonblank(at)
            return
        if r.blockwise:
            self._put_block(r, count, after, gp)
            return
        text = r.text * count
        line = self.lines[p.line]
        col = p.col
        if after and line:
            col = next_col(line, p.col)
        start = Pos(p.line, col)
        ch = self.buf.replace(start, start, text)
        self.set_mark("[", start)
        self.set_mark("]", Pos(ch.new_end.line, max(ch.new_end.col - 1, 0)))
        if gp:
            self.cursor = ch.new_end
            self.mode = self.mode
            if self.cursor.col >= len(self.lines[self.cursor.line]):
                # past the end: Vim leaves it there in Normal mode only for gp at a line end
                self.cursor = Pos(self.cursor.line, len(self.lines[self.cursor.line]))
                self._gp_eol = True
        elif "\n" in text:
            self.cursor = start
        else:
            self.cursor = Pos(ch.new_end.line, prev_col(self.lines[ch.new_end.line], ch.new_end.col))

    def _put_block(self, r, count: int, after: bool, gp: bool) -> None:
        parts = r.lines()
        width = int(r.type[1:] or 0)
        p = self.cursor
        line = self.lines[p.line]
        ts = self.options.tabstop
        vcol = M.screen_col(line, p.col, ts)
        if after and line:
            vcol = M.screen_col(line, next_col(line, p.col), ts)
        from py_vim.term.text import width as twidth
        for i, part in enumerate(parts):
            ln = p.line + i
            if ln >= len(self.lines):
                self.buf.insert_lines(len(self.lines), [""])
            s = self.lines[ln]
            endv = M.screen_col(s, len(s), ts)
            piece = (part + " " * (width - twidth(part))) * count
            if endv < vcol:
                self.buf.replace(Pos(ln, len(s)), Pos(ln, len(s)), " " * (vcol - endv) + piece.rstrip(" ")
                                 if i == len(parts) - 1 or True else piece)
                continue
            c = M.col_for_want(s, vcol, ts) if vcol < endv else len(s)
            if c >= len(s):
                piece = piece.rstrip(" ")
            self.buf.replace(Pos(ln, c), Pos(ln, c), piece)
        col = M.col_for_want(self.lines[p.line], vcol, ts)
        self.cursor = Pos(p.line, col)
        if gp:
            last = p.line + len(parts) - 1
            self.cursor = Pos(min(last, len(self.lines) - 1), col + width * count)

    # -- Ctrl-A / Ctrl-X ---------------------------------------------------------------------------
    def _increment(self, n: int) -> bool:
        k = self._cmd_keys[-1]
        if k == "\x18":
            n = -n
        p = self.cursor
        line = self.lines[p.line]
        nf = self.options.nrformats.split(",")
        found = _find_number(line, p.col, "hex" in nf, "bin" in nf, "octal" in nf)
        if found is None:
            return False
        a, b, kind = found
        text = line[a:b]
        if kind == "hex":
            digits = text[2:]
            v = int(digits, 16) + n
            v %= 1 << 64
            s = format(v, "x")
            if any(c.isupper() for c in digits) and not any(c.islower() for c in digits):
                s = s.upper()
            s = text[:2] + s.rjust(len(digits), "0")
        elif kind == "bin":
            digits = text[2:]
            v = (int(digits, 2) + n) % (1 << 64)
            s = text[:2] + format(v, "b").rjust(len(digits), "0")
        elif kind == "octal":
            v = (int(text, 8) + n) % (1 << 64)
            s = "0" + format(v, "o").rjust(len(text) - 1, "0")
        else:
            v = int(text) + n
            s = str(v)
            if text.startswith("-") and len(text) > 1 and text[1] == "0" or \
                    (not text.startswith("-") and text.startswith("0") and len(text) > 1):
                width = len(text.lstrip("-"))
                s = ("-" if v < 0 else "") + str(abs(v)).rjust(width, "0")
        self.buf.replace(Pos(p.line, a), Pos(p.line, b), s)
        self.cursor = Pos(p.line, a + len(s) - 1)
        return True

    # -- the command line --------------------------------------------------------------------------
    def _read_cmdline(self, kind: str, text: str = ""):
        """Read a ``:``/``/``/``?`` line; the text, or None when it was left with <Esc>."""
        saved_mode = self.mode
        self.mode = "cmdline"
        self.cmdline_kind = kind
        buf = text
        cur = len(buf)
        hist = self.history.setdefault(":" if kind == ":" else "/", [])
        hi = len(hist)
        typed_prefix = None
        try:
            while True:
                self.cmdline = kind + buf
                self.cmdline_cursor = cur + 1
                k = yield from self._getkey("c")
                if k in ("\r", "\n", "<kEnter>"):
                    if buf:
                        if buf in hist:
                            hist.remove(buf)
                        hist.append(buf)
                    return buf
                if k in (ESC, "\x03"):
                    return None
                if k in ("\x08", "<BS>", "\x7f"):
                    if not buf:
                        return None
                    if cur > 0:
                        buf = buf[:cur - 1] + buf[cur:]
                        cur -= 1
                    continue
                if k == "<Del>":
                    if cur < len(buf):
                        buf = buf[:cur] + buf[cur + 1:]
                    elif not buf:
                        return None
                    continue
                if k == "\x15":
                    buf = buf[cur:]
                    cur = 0
                    continue
                if k == "\x17":
                    a = cur
                    while a > 0 and buf[a - 1] == " ":
                        a -= 1
                    if a > 0 and re.match(r"\w", buf[a - 1]):
                        while a > 0 and re.match(r"\w", buf[a - 1]):
                            a -= 1
                    elif a > 0:
                        a -= 1
                    buf = buf[:a] + buf[cur:]
                    cur = a
                    continue
                if k in ("<Left>",):
                    cur = max(cur - 1, 0)
                    continue
                if k in ("<Right>",):
                    cur = min(cur + 1, len(buf))
                    continue
                if k in ("<Home>", "\x02"):
                    cur = 0
                    continue
                if k in ("<End>", "\x05"):
                    cur = len(buf)
                    continue
                if k in ("<Up>", "<Down>", "\x10", "\x0e"):
                    if typed_prefix is None:
                        typed_prefix = buf
                    step = -1 if k in ("<Up>", "\x10") else 1
                    j = hi + step
                    while 0 <= j < len(hist) and not hist[j].startswith(typed_prefix):
                        j += step
                    if 0 <= j < len(hist):
                        hi = j
                        buf = hist[j]
                    elif j >= len(hist):
                        hi = len(hist)
                        buf = typed_prefix
                    cur = len(buf)
                    continue
                if k == "\x12":
                    name = yield from self._getkey()
                    if name == "\x17":
                        ins = _word_at(self)
                    else:
                        ins = self.registers.get(name).text.rstrip("\n").replace("\n", "\r")
                    buf = buf[:cur] + ins + buf[cur:]
                    cur += len(ins)
                    continue
                if k in ("\x16", "\x11"):
                    lit = yield from self._getkey()
                    if len(lit) == 1:
                        buf = buf[:cur] + lit + buf[cur:]
                        cur += 1
                    continue
                if k == "\t" and kind == ":":
                    done = self._cmdline_complete(buf, cur)
                    if done is not None:
                        buf, cur = done
                    continue
                if len(k) == 1 and (k >= " " or k == "\t"):
                    buf = buf[:cur] + k + buf[cur:]
                    cur += 1
                    typed_prefix = None
                    hi = len(hist)
        finally:
            self.cmdline = None
            self.cmdline_cursor = 0
            self.mode = saved_mode if saved_mode != "cmdline" else "normal"

    def _cmdline_complete(self, buf: str, cur: int):
        try:
            from py_vim import ex
            got = ex.complete(self, buf, cur)
        except Exception:   # noqa: BLE001 - ex not there yet
            return None
        if not got:
            return None
        st = getattr(self, "_tab_state", None)
        if st is None or st[0] != buf:
            st = [buf, got, -1]
        st[2] = (st[2] + 1) % len(st[1])
        new = st[1][st[2]]
        self._tab_state = [new, st[1], st[2]]
        return new, len(new)

    def _history_add(self, kind: str, text: str) -> None:
        h = self.history.setdefault(kind, [])
        if text in h:
            h.remove(text)
        h.append(text)

    def _ex(self, line: str) -> None:
        """A ``:`` line: ex.execute (the ex area); an ex error is shown and fails the command."""
        try:
            from py_vim import ex
            execute = ex.execute
        except (ImportError, AttributeError):
            raise self.error(f"E492: Not an editor command: {line}", "E492") from None
        self.registers.set(":", line, "v")
        try:
            execute(self, line)
        except Exception as e:   # noqa: BLE001 - ex's error, unless it is a map command ex lacks
            if str(getattr(e, "code", "")).lstrip("E") != "492" or not self._map_fallback(line):
                raise

    def _map_fallback(self, line: str) -> bool:
        """The map family, :let and :unlet while ex's table has no entry for them (ex sends
        them to ``run_var_or_map`` once it has): False when ``line`` is not one of them."""
        import re
        from py_vim.keys.mappings import lookup
        m = re.match(r"[\s:]*([a-z]+)(!?)", line)
        full = lookup(m.group(1)) if m else None
        if full is None:
            return False
        rest = line[m.end():]
        # the command ends at a '|' not escaped by a backslash or Ctrl-V
        i, cut = 0, None
        while i < len(rest):
            if rest[i] in "\\\x16" and i + 1 < len(rest):
                i += 2
                continue
            if rest[i] == "|":
                cut = i
                break
            i += 1
        arg, after = (rest, None) if cut is None else (rest[:cut], rest[cut + 1:])
        self.run_var_or_map(full, bool(m.group(2)), arg)
        if after and after.strip():
            self._ex(after)
        return True

    # -- search as a motion ---------------------------------------------------------------------------
    def _search_motion(self, pat: str, off: str, forward: bool, count: int, start: Pos | None = None,
                       typed: bool = True):
        o = self.options
        try:
            # 'smartcase' is for a typed / ? only, never * # (Vim)
            rx = S.compile_pattern(pat, ignorecase=o.ignorecase, smartcase=o.smartcase and typed,
                                   magic=o.magic)
        except S.PatternError as e:
            raise self.error(str(e)) from None
        offset = S.Offset.parse(off)
        begin = start if start is not None else self.cursor
        # an offset moves where the search starts (across lines), so the place it lands is
        # past the cursor; stopped by the buffer's edge, a match right there counts
        at_edge = False
        if offset.given and offset.kind and offset.n:
            cur = M.Cursor(self.lines, begin)
            back = (offset.n > 0) == forward
            for _ in range(abs(offset.n)):
                if (cur.dec() if back else cur.inc()) == M.FAIL:
                    at_edge = True
                    break
            begin = cur.pos
        try:
            if offset.kind == "e":
                # judged by its end: the first match whose last character is past the start
                ms, me, wrapped = S.find(self.lines, rx, begin, forward, 1, o.wrapscan,
                                         accept_at_cursor=forward)
                guard = 0
                while guard < 10000:
                    last = Pos(me.line, max(me.col - 1, 0))
                    if (last > begin) if forward else (last < begin):
                        break
                    ms, me, w2 = S.find(self.lines, rx, ms, forward, 1, o.wrapscan)
                    wrapped = wrapped or w2
                    guard += 1
                for _ in range(count - 1):
                    ms, me, w2 = S.find(self.lines, rx, ms, forward, 1, o.wrapscan)
                    wrapped = wrapped or w2
            else:
                ms, me, wrapped = S.find(self.lines, rx, begin, forward, count, o.wrapscan,
                                         accept_at_cursor=at_edge)
        except S.SearchError as e:
            raise self.error(str(e) + pat, e.code) from None
        if wrapped:
            self.msg("search hit BOTTOM, continuing at TOP" if forward else
                     "search hit TOP, continuing at BOTTOM", "warning")
        if not offset.given:
            return Motion(ms, "excl", jump=True)
        if offset.kind == "":
            ln = min(max(ms.line + offset.n, 0), len(self.lines) - 1)
            return Motion(self._first_nonblank(ln), "line", jump=True)
        if offset.kind == "e":
            line = self.lines[me.line]
            c = prev_col(line, me.col) if me.col > 0 else 0
            for _ in range(abs(offset.n)):
                c = next_col(line, c) if offset.n > 0 else prev_col(line, c)
            return Motion(Pos(me.line, min(c, max(len(line) - 1, 0))), "incl", jump=True)
        line = self.lines[ms.line]
        c = ms.col
        for _ in range(abs(offset.n)):
            c = next_col(line, c) if offset.n > 0 else prev_col(line, c)
        return Motion(Pos(ms.line, c), "excl" if offset.n <= 0 else "incl", jump=True)

    # -- Visual mode ------------------------------------------------------------------------------------
    def _visual_region(self) -> Region:
        a0, b0 = self.visual_start, self.cursor
        a, b = (a0, b0) if a0 <= b0 else (b0, a0)
        lines = self.lines
        if self.visual_mode == "V":
            return Region("line", Pos(a.line, 0), Pos(b.line, 0), visual=True, cursor=Pos(a.line, 0))
        if self.visual_mode == CTRL_V:
            ts = self.options.tabstop
            va = M.screen_col(lines[a0.line], a0.col, ts)
            vb = M.screen_col(lines[b0.line], b0.col, ts)
            lo, hi = min(va, vb), max(va, vb)
            # the right edge includes the whole character there
            for p in (a0, b0):
                s = lines[p.line]
                if M.screen_col(s, p.col, ts) == hi and p.col < len(s):
                    ch = s[p.col]
                    from py_vim.term.text import char_width
                    hi = max(hi, M.screen_col(s, p.col, ts) + (ts - hi % ts if ch == "\t" else
                                                                 max(char_width(ch), 1)) - 1)
            want_end = self.win.curswant == INF
            r = Region("block", Pos(min(a0.line, b0.line), 0), Pos(max(a0.line, b0.line), 0),
                       (lo, hi + 1 if not want_end else 1 << 30), visual=True, want_end=want_end)
            r.cursor = Pos(r.start.line, self._block_part(r.start.line, r)[0])
            return r
        end_line = lines[b.line]
        if b.col >= len(end_line):
            end = Pos(b.line + 1, 0) if b.line + 1 < len(lines) else Pos(b.line, len(end_line))
        else:
            end = Pos(b.line, next_col(end_line, b.col))
        if self.options.selection == "exclusive" and b == b0:
            end = b
        return Region("char", a, end, visual=True, cursor=a)

    def _end_visual(self) -> None:
        if self.visual_mode is None:
            return
        a, b = self.visual_start, self.cursor
        self.last_visual = (self.visual_mode, a, b, self.win.curswant)
        lo, hi = (a, b) if a <= b else (b, a)
        if self.visual_mode == "V":
            lo = Pos(lo.line, 0)
            hi = Pos(hi.line, max(len(self.lines[hi.line]) - 1, 0))
        elif self.visual_mode == CTRL_V:
            lo, hi = Pos(min(a.line, b.line), min(a.col, b.col)), Pos(max(a.line, b.line), max(a.col, b.col))
        self.set_mark("<", lo)
        self.set_mark(">", hi)
        self.visual_mode = None
        self.mode = "normal"

    def _visual_key(self, k: str, count: int, reg):
        if k in ("g", "z", "[", "]"):
            k2 = yield from self._getkey()
            k = k + k2
        vm = self.visual_mode
        if k in (ESC, "\x03"):
            self._dot_ok = False
            self._end_visual()
            return
        if k in ("v", "V", CTRL_V):
            self._dot_ok = False
            if k == vm:
                self._end_visual()
            else:
                self.visual_mode = k
                self.mode = {"v": "visual", "V": "visual_line", CTRL_V: "visual_block"}[k]
            return
        if k in ("o", "O"):
            self._dot_ok = False
            if k == "O" and vm == CTRL_V:
                a, b = self.visual_start, self.cursor
                self.visual_start = Pos(a.line, b.col)
                self.cursor = Pos(b.line, a.col)
            else:
                self.visual_start, self.cursor = self.cursor, self.visual_start
            return
        if k == "gv":
            yield from _gv(self, count, reg) or iter(())
            return
        if k in ("i", "a"):
            self._dot_ok = False
            k2 = yield from self._getkey()
            r = self._text_object(k + k2, _n(count), visual=(self.visual_start, self.cursor))
            if r is None:
                raise self.error()
            if r.kind == "line":
                if vm == "v":
                    self.visual_mode = "V"
                    self.mode = "visual_line"
                if self.visual_start <= self.cursor or self.visual_start == self.cursor:
                    self.visual_start = Pos(min(r.start.line, self.visual_start.line), 0) \
                        if self.visual_start != self.cursor else Pos(r.start.line, 0)
                    self.cursor = Pos(r.end.line, 0)
                else:
                    self.cursor = Pos(r.start.line, 0)
            else:
                line = self.lines[r.end.line]
                end = Pos(r.end.line, prev_col(line, r.end.col) if r.end.col > 0 else 0) \
                    if r.end > r.start else r.end
                if r.end.col == 0 and r.end > r.start and r.end.line > r.start.line:
                    end = Pos(r.end.line - 1, len(self.lines[r.end.line - 1]))
                if self.visual_start == self.cursor or self.visual_start < self.cursor:
                    if self.visual_start == self.cursor or r.start < self.visual_start:
                        self.visual_start = r.start if self.visual_start == self.cursor or \
                            r.start < self.visual_start else self.visual_start
                    self.cursor = end
                else:
                    self.cursor = r.start
                if vm == "V":
                    self.visual_mode = "v"
                    self.mode = "visual"
            return
        if k == ":":
            self._dot_ok = False
            self._end_visual()
            line = yield from self._read_cmdline(":", "'<,'>")
            if line is not None:
                self._ex(line)
            return
        # operators and the commands that work on the area
        region = self._visual_region()
        op = {"d": "d", "x": "d", "<Del>": "d", "y": "y", "c": "c", "s": "c", "<": "<", ">": ">",
              "=": "=", "~": "g~", "u": "gu", "U": "gU", "g~": "g~", "gu": "gu", "gU": "gU",
              "g?": "g?", "gq": "gq", "gw": "gw", "!": "!", "J": "J", "gJ": "gJ"}.get(k)
        if k in ("X", "D", "Y", "C", "S", "R"):
            if vm == CTRL_V and k in ("D", "X", "C"):
                region.want_end = True
                region.vcols = (region.vcols[0], 1 << 30)
            elif not (vm == CTRL_V and k == "Y"):
                region = Region("line", Pos(region.start.line, 0),
                                Pos(region.end.line - (1 if region.kind == "char" and region.end.col == 0
                                                       and region.end.line > region.start.line else 0), 0),
                                visual=True, cursor=Pos(region.start.line, 0))
            op = {"X": "d", "D": "d", "Y": "y", "C": "c", "S": "c", "R": "c"}[k]
        if op is not None:
            nl = region.end.line - region.start.line
            ncols = (region.end.col - region.start.col - 1) if region.kind == "char" and nl == 0 else (
                region.end.col if region.kind == "char" else region.vcols[1] - region.vcols[0] - 1)
            if region.kind == "char" and nl > 0:
                ncols = max(prev_col(self.lines[region.end.line], region.end.col), 0) \
                    if region.end.col > 0 else 0
            mode = vm
            self._end_visual()
            if op == "J" or op == "gJ":
                last = max(region.end.line, region.start.line + 1)
                if region.kind == "char" and region.end.col == 0 and region.end.line > region.start.line:
                    last = max(region.end.line - 1, region.start.line + 1)
                if last >= len(self.lines):
                    raise self.error()
                self._join(region.start.line, last, op == "J")
            elif op == "c" and mode == CTRL_V and region.kind == "block":
                yield from self._op_change(region, reg, k)
            elif op in ("<", ">") and region.kind == "block":
                self._block_shift(region, op == ">", _n(count))
            elif op in ("<", ">"):
                self._op_shift(region, op == ">", _n(count))
            else:
                yield from self._apply(op, region, _n(count), reg, k)
            keys = [k] if len(k) == 1 else list(k)
            more = self._cmd_keys[self._cmd_keys.index(keys[-1]) + 1:] if keys[-1] in self._cmd_keys else []
            if op in ("c",):
                more = self._cmd_keys[len(self._cmd_keys) - len(more):]
            self._cmd_keys = [_VISUAL_DOT, mode, str(nl), str(max(ncols, 0))] + keys + more
            if op == "y":
                self._dot_ok = False
            return
        if k == "r":
            ch = yield from self._getkey()
            if ch == ESC:
                self._end_visual()
                return
            mode = vm
            self._end_visual()
            if region.kind == "line":
                for ln in range(region.start.line, region.end.line + 1):
                    s = self.lines[ln]
                    if s:
                        self.buf.set_line(ln, ch * len(s))
                self.cursor = Pos(region.start.line, 0)
            elif region.kind == "block":
                for ln in range(region.start.line, region.end.line + 1):
                    c0, c1, part = self._block_part(ln, region)
                    if part:
                        self.buf.replace(Pos(ln, c0), Pos(ln, c1), ch * len(part))
                self.cursor = Pos(region.start.line, self._block_part(region.start.line, region)[0])
            else:
                text = self.buf.text(region.start, region.end)
                new = "".join(c if c == "\n" else ch for c in text)
                self.buf.replace(region.start, region.end, new)
                self.cursor = region.start
            self._cmd_keys = [_VISUAL_DOT, mode, "0", "0", "r", ch]
            return
        if k in ("p", "P"):
            mode = vm
            self._end_visual()
            self._visual_put(region, reg, _n(count), k == "P")
            _ = mode
            self._dot_ok = False
            return
        if k in ("I", "A") and vm == CTRL_V:
            self._end_visual()
            first, last = region.start.line, region.end.line
            self._block_left = self._block_part(first, region)[0]
            if k == "I":
                vcol = region.vcols[0]
                c = self._block_part(first, region)[0]
                self.cursor = Pos(first, c)
                yield from self._insert_session("I", 1, block=(first, last, vcol, False))
            else:
                if region.want_end:
                    self.cursor = Pos(first, len(self.lines[first]))
                    yield from self._insert_session("A", 1, block=(first, last, -1, True))
                else:
                    vcol = region.vcols[1]
                    s = self.lines[first]
                    endv = M.screen_col(s, len(s), self.options.tabstop)
                    if endv < vcol:
                        self.buf.replace(Pos(first, len(s)), Pos(first, len(s)), " " * (vcol - endv))
                    c = M.col_for_want(self.lines[first], vcol, self.options.tabstop) \
                        if vcol < M.screen_col(self.lines[first], len(self.lines[first]),
                                               self.options.tabstop) else len(self.lines[first])
                    self.cursor = Pos(first, c)
                    yield from self._insert_session("A", 1, block=(first, last, vcol, True))
            self._dot_ok = False
            return
        if k in ("I", "A"):
            self._end_visual()
            if k == "I":
                self.cursor = Pos(region.start.line, first_nonblank(self.lines[region.start.line])
                                  if vm == "V" else region.start.col)
            else:
                ln = region.end.line if region.kind == "line" else self.cursor.line
                if region.kind == "char":
                    e = region.end
                    self.cursor = e
                else:
                    self.cursor = Pos(ln, len(self.lines[ln]))
            yield from self._insert_session(k, 1)
            return
        if k == "\x01" or k == "\x18" or k in ("g\x01", "g\x18"):
            self._dot_ok = False
            self._end_visual()
            return
        fn = _MOTIONS.get(k)
        if fn is not None:
            self._dot_ok = False
            m = yield from self._run_motion(fn, k, count, None)
            if m is None:
                raise self.error()
            self._move_to(m)
            if m.want == INF:
                self.win.curswant = INF
            return
        nf = _NORMAL.get(k)
        if nf is not None and k in ("m", "q", "@", "\x07", "zz", "zt", "zb", "\x05", "\x19",
                                    "\x04", "\x15", "\x06", "\x02", '"'):
            r = nf(self, count, reg)
            import inspect
            if inspect.isgenerator(r):
                yield from r
            return
        self._dot_ok = False
        raise self.error()

    def _visual_put(self, region: Region, reg, count: int, keep: bool, text_reg=None) -> None:
        """``p`` in Visual: the area is replaced with the register (deleted into ``"``
        unless ``P``)."""
        r = text_reg if text_reg is not None else self.registers.get(reg or '"')
        from py_vim.core.registers import Register
        saved = Register(r.text, r.type)
        if not saved.text and not saved.type:
            raise self.error()
        text, typ = self._region_text(region)
        if region.kind == "line":
            first, last = region.start.line, region.end.line
            if not keep:
                self.registers.delete(None, text, typ, True)
            self.buf.delete_lines(first, last)
            if saved.type == "V":
                at = first
                lines = saved.lines() * count
                if first >= len(self.lines):
                    self.buf.insert_lines(len(self.lines), lines)
                    at = len(self.lines) - len(lines)
                else:
                    self.buf.insert_lines(first, lines)
                self.cursor = self._first_nonblank(at)
            else:
                at = min(first, len(self.lines))
                if first >= len(self.lines):
                    self.buf.insert_lines(len(self.lines), [""])
                else:
                    self.buf.insert_lines(first, [""])
                self.cursor = Pos(at, 0)
                self._put(None, count, False, text_reg=saved)
            return
        if region.kind == "char":
            if not keep:
                self.registers.delete(None, text, typ, "\n" in text)
            self.buf.replace(region.start, region.end, "")
            self.cursor = region.start
            if saved.type == "V":
                ln = region.start.line
                s = self.lines[ln]
                c = region.start.col
                self.buf.replace(Pos(ln, c), Pos(ln, c), "\n")
                self.buf.insert_lines(ln + 1, saved.lines() * count)
                self.cursor = self._first_nonblank(ln + 1)
                _ = s
                return
            after = False
            line = self.lines[region.start.line]
            if region.start.col >= len(line) and line:
                self.cursor = Pos(region.start.line, len(line) - 1)
                after = True
            self._put(None, count, after, text_reg=saved)
            return
        # block
        if not keep:
            self.registers.delete(None, text, typ, True)
        self._op_delete_quiet(region)
        self._put(None, count, False, text_reg=saved)

    def _block_shift(self, r: Region, right: bool, times: int) -> None:
        """``>``/``<`` on a Visual block: white space added (taken) at the block's left edge."""
        ts = self.options.tabstop
        sw = (self.options.shiftwidth or ts) * times
        for ln in range(r.start.line, r.end.line + 1):
            s = self.lines[ln]
            c0 = self._block_part(ln, r)[0]
            if c0 >= len(s):
                continue
            e = c0
            while e < len(s) and s[e] in " \t":
                e += 1
            if not right and e == c0:
                continue
            vs = M.screen_col(s, c0, ts)
            ve = M.screen_col(s, e, ts)
            width = (ve - vs) + sw if right else max(ve - vs - sw, 0)
            if right and e >= len(s):
                continue
            ws = _fill(vs, vs + width, ts, self.options.expandtab)
            if ws != s[c0:e]:
                self.buf.replace(Pos(ln, c0), Pos(ln, e), ws)
        self.cursor = Pos(r.start.line, self._block_part(r.start.line, r)[0])

    def _op_delete_quiet(self, region: Region) -> None:
        for ln in range(region.end.line, region.start.line - 1, -1):
            c0, c1, _ = self._block_part(ln, region)
            if c1 > c0:
                self.buf.replace(Pos(ln, c0), Pos(ln, c1), "")
        self.cursor = Pos(region.start.line, self._block_part(region.start.line, region)[0])


# =============================================================================================
# helpers
# =============================================================================================

def _find_number(line: str, col: int, hex_: bool, bin_: bool, octal: bool):
    """The number at or after ``col``: (start, end, kind) with kind dec|hex|bin|octal."""
    n = len(line)
    # hex/bin: the cursor may be on the 0x prefix, or in the digits
    i = col
    if hex_ or bin_:
        for m in re.finditer(r"0[xX][0-9a-fA-F]+|0[bB][01]+", line):
            kind = "hex" if m.group()[1] in "xX" else "bin"
            if (kind == "hex" and not hex_) or (kind == "bin" and not bin_):
                continue
            if m.start() <= col < m.end():
                return m.start(), m.end(), kind
    # a decimal number under the cursor, or the first after it
    i = col
    if i < n and line[i].isdigit():
        a = i
        while a > 0 and line[a - 1].isdigit():
            a -= 1
    else:
        while i < n and not line[i].isdigit():
            i += 1
        if i >= n:
            return None
        a = i
    # a hex/bin literal starting here
    if (hex_ or bin_) and line[a] == "0" and a + 2 <= n:
        m = re.match(r"0[xX][0-9a-fA-F]+|0[bB][01]+", line[a:])
        if m:
            kind = "hex" if m.group()[1] in "xX" else "bin"
            if (kind == "hex" and hex_) or (kind == "bin" and bin_):
                return a, a + m.end(), kind
    b = a
    while b < n and line[b].isdigit():
        b += 1
    text = line[a:b]
    if octal and len(text) > 1 and text[0] == "0" and all(c in "01234567" for c in text):
        return a, b, "octal"
    if a > 0 and line[a - 1] == "-" and not (a > 1 and re.match(r"\w", line[a - 2])):
        a -= 1
    return a, b, "dec"


def _fill(v0: int, v1: int, ts: int, expandtab: bool) -> str:
    """White space from screen column v0 to v1: tabs where they fit (unless 'expandtab')."""
    if expandtab:
        return " " * (v1 - v0)
    out = ""
    v = v0
    while (v // ts + 1) * ts <= v1:
        out += "\t"
        v = (v // ts + 1) * ts
    return out + " " * (v1 - v)


def _keys_to_text(keys: list[str]) -> str:
    """Recorded keys as register text: a key with no character is written ``\\x80<Name>``."""
    return "".join(k if len(k) == 1 else "\x80" + k for k in keys)


def _text_to_keys(text: str) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\x80" and i + 1 < len(text) and text[i + 1] == "<":
            j = text.find(">", i + 1)
            if j > 0:
                out.append(text[i + 1:j + 1])
                i = j + 1
                continue
        out.append(c)
        i += 1
    return out


def _word_at(ed) -> str:
    line = ed.lines[ed.cursor.line]
    m = None
    for m in re.finditer(r"\w+", line):
        if m.end() > ed.cursor.col:
            return m.group()
    return m.group() if m else ""


_ = (BLOCK, block_type, _OPERATORS, last_col)
