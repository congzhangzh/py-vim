"""Normal and Visual mode: counts, registers, the motion table, operators, and the commands
(``x p J r ~ u . q @ :`` ...). A mixin of the Editor (editor.py); every method that reads keys
is a generator (``k = yield from self._getkey()``).

The rules that make operators behave like Vim (``:help exclusive``, ``:help exclusive-linewise``,
``:help cw``) are here, each measured against Vim by tests/oracle.
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import NamedTuple

from py_vim.core import motions as M
from py_vim.core import search as S
from py_vim.core.buffer import Pos
from py_vim.core.chars import (cls, cluster_start, first_nonblank, is_keyword, last_col,
                               next_col, prev_col)
from py_vim.core.registers import BLOCK, Register, block_type
from py_vim.term.text import char_width

ESC = "\x1b"
CTRL_V = "\x16"
INF = float("inf")
# motions whose deletes always go to "1 (:help quote1)
_BIG_MOTIONS = {"%", "(", ")", "`", "/", "?", "n", "N", "{", "}"}
_OPERATORS = {"d", "c", "y", "<", ">", "=", "!", "g~", "gu", "gU", "g?", "gq", "gw", "zf", "g@"}
_REGISTER_NAMES = set('"0123456789-abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_+*/.:%#=')


class Motion(NamedTuple):
    pos: Pos
    kind: str                 # "excl" | "incl" | "line"
    jump: bool = False
    want: float | None = None # curswant to set (None: from the new column)
    keep_want: bool = False   # j k: keep the wanted column
    key: str = ""             # the motion's key ("w", "}", "/"), for the special cases


@dataclass(slots=True)
class Region:
    kind: str                 # "char" | "line" | "block"
    start: Pos                # first character / first line
    end: Pos                  # char: exclusive end; line: last line; block: last line
    vcols: tuple[int, int] = (0, 0)   # block: screen columns [from, to)
    visual: bool = False
    want_end: bool = False    # block with $: each line to its end
    cursor: Pos | None = None # where the cursor goes for y/g~ (the motion's start)


class NormalMixin:
    # =========================================================================================
    # one command
    # =========================================================================================
    def _command(self):
        # the mode is decided when the first key arrives, not before: an act() between keys
        # (options.mode_toggle) may have switched it while the machine waited
        self._cmd_keys: list[str] = []
        first = yield from self._getkey(None if self.mode == "simple" else
                                        "x" if self.visual_mode else "n")
        if self.mode == "simple":
            yield from self._simple_command(first)
            return
        self._pending = False
        self._dot_ok = True
        self._set_want = True
        self.showcmd = ""
        buf = self.buf
        tick = buf.changedtick
        self.undotree().begin(self.cursor)
        reg, count, k = yield from self._prefix(first)
        self._pending = True
        if self.visual_mode:
            yield from self._visual_key(k, count, reg)
        else:
            yield from self._normal_key(k, count, reg)
        changed = buf.changedtick != tick
        self._end_command()
        if changed and self._dot_ok:
            from py_vim.keys.editor import Dot
            self.dot = Dot(list(self._cmd_keys), self._dot_count, reg)

    def _end_command(self, failed: bool = False) -> None:
        tree = self.undotree()
        while tree.recording:
            tree.end()
        self._pending = False
        self.showcmd = ""
        if self.mode in ("op_pending", "insert", "replace", "cmdline"):
            if failed and self.mode in ("insert", "replace"):
                pass
            self.mode = "normal" if not self.visual_mode else self.mode
        if self.mode == "cmdline":
            self.mode = "normal"
        self.cmdline = None
        if failed and self.visual_mode and getattr(self, "_visual_fail_ends", False):
            self._end_visual()
        if self.mode == "normal" or self.visual_mode:
            self._clamp(insert=False)
        if self._set_want and self.mode in ("normal", "visual", "visual_line", "visual_block"):
            self._update_want()

    def _prefix(self, first: str | None = None):
        reg = None
        count = 0
        while True:
            if first is not None:
                k, first = first, None
            else:
                k = yield from self._getkey("x" if self.visual_mode else "n", nozero=bool(count))
            if k == '"':
                r = yield from self._getkey()
                if r not in _REGISTER_NAMES:
                    raise self.error()
                reg = r
                self.showcmd = '"' + r
                continue
            if k.isdigit() and (k != "0" or count):
                count = min(count * 10 + int(k), 99999999)
                self._cmd_keys.pop()
                self.showcmd += k
                continue
            self._dot_count = count
            return reg, count, k

    def _getcount2(self):
        """A count after an operator: (count, next key)."""
        n = 0
        while True:
            k = yield from self._getkey("o", nozero=bool(n))
            if k.isdigit() and (k != "0" or n):
                n = n * 10 + int(k)
                self._cmd_keys.pop()
                continue
            return n, k

    # =========================================================================================
    # Normal mode keys
    # =========================================================================================
    def _normal_key(self, k: str, count: int, reg: str | None):
        n = count or 1
        if k in ("g", "z", "Z", "[", "]"):
            k2 = yield from self._getkey()
            k = k + k2
        if k in _OPERATORS:
            return (yield from self._operator(k, count, reg))
        fn = _NORMAL.get(k)
        if fn is not None:
            r = fn(self, count, reg)
            if inspect.isgenerator(r):
                r = yield from r
            return r
        mo = _MOTIONS.get(k)
        if mo is not None:
            self._dot_ok = False
            m = yield from self._run_motion(mo, k, count, None)
            if m is None:
                raise self.error()
            self._move_to(m)
            return
        self._dot_ok = False
        raise self.error()

    def _move_to(self, m: Motion) -> None:
        if m.jump:
            self.set_mark("'", self.cursor)
        p = m.pos
        line = self.lines[p.line]
        if m.kind == "line" and m.keep_want:
            col = M.col_for_want(line, self.win.curswant, self.options.tabstop)
            p = Pos(p.line, col)
            self._set_want = False
        elif m.want is not None:
            self.win.curswant = m.want
            self._set_want = False
        self.cursor = p
        self._clamp(insert=False)

    def _run_motion(self, fn, key: str, count: int, op: str | None):
        r = fn(self, count, op)
        if inspect.isgenerator(r):
            r = yield from r
        if r is not None and not r.key:
            r = r._replace(key=key)
        return r

    # -- cursor helpers -----------------------------------------------------------------------
    def _clamp(self, insert: bool = False) -> None:
        lines = self.lines
        ln = min(max(self.cursor.line, 0), len(lines) - 1)
        s = lines[ln]
        if insert or self.mode in ("insert", "replace"):
            col = min(max(self.cursor.col, 0), len(s))
        else:
            col = min(max(self.cursor.col, 0), last_col(s))
            if self.visual_mode and self.options.selection == "exclusive":
                col = min(max(self.cursor.col, 0), len(s))
            elif self.visual_mode == "v" and self.win.curswant == INF and s:
                col = len(s)                 # v$: the line break is in the selection
        col = cluster_start(s, col)
        self.cursor = Pos(ln, col)

    def _update_want(self) -> None:
        line = self.lines[self.cursor.line]
        self.win.curswant = M.screen_col(line, self.cursor.col, self.options.tabstop)

    def _first_nonblank(self, ln: int) -> Pos:
        return M.first_nonblank_pos(self.lines, ln)

    def _vcol(self, p: Pos) -> int:
        return M.screen_col(self.lines[p.line], p.col, self.options.tabstop)

    # =========================================================================================
    # operators
    # =========================================================================================
    def _operator(self, op: str, count: int, reg: str | None, visual_region: Region | None = None):
        if visual_region is not None:
            return (yield from self._apply(op, visual_region, count, reg, None))
        self.mode = "op_pending"
        self.showcmd += op
        count2, k = yield from self._getcount2()
        total = (count or 1) * (count2 or 1) if (count or count2) else 0
        self._dot_count = total
        n = total or 1
        force = None
        while k in ("v", "V", CTRL_V):
            force = k
            k = yield from self._getkey()
        if k in ("g", "z", "[", "]") and not (op == "g~" and k == "~"):
            k2 = yield from self._getkey()
            k = k + k2
        # the doubled operator: dd yy cc >> g~~ g~g~ guu gugu gUU gUgU
        if k == op[-1] or (len(op) == 2 and k == op):
            last = self.cursor.line + n - 1
            if last >= len(self.lines):
                # past the end: up to the last line, unless it starts there (Vim)
                if self.cursor.line == len(self.lines) - 1:
                    raise self.error()
                last = len(self.lines) - 1
            start = self.cursor if op == "y" else self._first_nonblank(self.cursor.line)
            region = Region("line", Pos(self.cursor.line, 0), Pos(last, 0), cursor=start)
            if op in ("d", "<", ">") or op[0] == "g":
                region.cursor = self._first_nonblank(self.cursor.line)
            return (yield from self._apply(op, region, n, reg, k))
        if k in ("i", "a"):
            k2 = yield from self._getkey()
            obj = self._text_object(k + k2, n)
            if obj is None:
                raise self.error()
            return (yield from self._apply(op, obj, n, reg, k + k2))
        if k == ESC:
            self._dot_ok = False
            self.mode = "normal"
            return None
        if op == "c" and k in ("w", "W"):
            m = self._cw(n, k == "W")
        else:
            fn = _MOTIONS.get(k)
            if fn is None:
                raise self.error()
            m = yield from self._run_motion(fn, k, total, op)
        if m is None:
            raise self.error()
        region = self._motion_region(m, op, force)
        if region is None:
            return None
        if m.jump:
            self.set_mark("'", self.cursor)
        return (yield from self._apply(op, region, n, reg, k))

    def _cw(self, n: int, big: bool) -> Motion | None:
        """``cw`` is ``ce`` on a word (``:help cw``); on white space it is ``dw``'s motion."""
        line = self.lines[self.cursor.line]
        c = self.cursor.col
        if c < len(line) and line[c] not in " \t":
            p = M.word_end(self.lines, self.cursor, n, big, self.options.iskeyword, stop=True)
            if p is None:
                return None
            return Motion(p, "incl", key="e")
        if n == 1 and self.options.flag("cpoptions", "w") and c < len(line):
            return Motion(Pos(self.cursor.line, c), "incl", key="w")
        return self._word_motion(n, big, "c")

    def _motion_region(self, m: Motion, op: str, force: str | None) -> Region | None:
        cur = self.cursor
        p = m.pos
        kind = m.kind
        if m.keep_want and kind == "line":
            p = Pos(p.line, M.col_for_want(self.lines[p.line], self.win.curswant,
                                           self.options.tabstop))
        if force == "v":
            kind = "excl" if kind in ("incl", "line") and kind == "incl" else (
                "incl" if kind == "excl" else "excl")
        elif force == "V":
            kind = "line"
        a, b = (cur, p) if cur <= p else (p, cur)
        if kind == "line":
            return Region("line", Pos(a.line, 0), Pos(b.line, 0), cursor=a)
        if force == CTRL_V:
            va, vb = sorted((self._vcol(cur), self._vcol(p)))
            return Region("block", Pos(a.line, 0), Pos(b.line, 0), (va, vb + 1), cursor=a)
        lines = self.lines
        if kind == "incl":
            end = Pos(b.line, next_col(lines[b.line], b.col) if b.col < len(lines[b.line])
                      else len(lines[b.line]))
        else:
            end = b
            if force is None and end.col == 0 and end.line > a.line and a != b:
                # :help exclusive-linewise
                if a.col <= first_nonblank(lines[a.line]) and m.key != "}" or \
                        (m.key == "}" and a.col <= first_nonblank(lines[a.line])):
                    return Region("line", Pos(a.line, 0), Pos(end.line - 1, 0), cursor=a)
                end = Pos(end.line - 1, len(lines[end.line - 1]))
        if op == "d" and end.line > a.line and force is None:
            rest = lines[end.line][end.col:]
            if not rest.strip() and a.col <= first_nonblank(lines[a.line]):
                return Region("line", Pos(a.line, 0), Pos(end.line, 0), cursor=a)
        return Region("char", a, end, cursor=a)

    # -- doing it ------------------------------------------------------------------------------
    def _apply(self, op: str, r: Region, count: int, reg: str | None, key: str | None):
        self.mode = "normal" if not self.visual_mode else self.mode
        if op == "d":
            self._op_delete(r, reg, key)
        elif op == "y":
            self._op_yank(r, reg)
        elif op == "c":
            yield from self._op_change(r, reg, key)
        elif op in ("<", ">"):
            times = count if r.visual else 1
            self._op_shift(r, op == ">", times)
        elif op in ("g~", "gu", "gU", "g?"):
            self._op_case(r, op)
        elif op == "=":
            self._op_indent(r)
        elif op in ("gq", "gw"):
            self._op_format(r, op == "gw")
        elif op == "J":
            self._join(r.start.line, max(r.end.line, r.start.line + 1), True)
        elif op == "gJ":
            self._join(r.start.line, max(r.end.line, r.start.line + 1), False)
        elif op == "!":
            self._dot_ok = False
            first, last = r.start.line + 1, r.end.line + 1
            rng = "." if first == last == self.cursor.line + 1 else (
                f".,.+{last - first}" if first == self.cursor.line + 1 else f"{first},{last}")
            line = yield from self._read_cmdline(":", rng + "!")
            if line is not None:
                self._ex(line)
        elif op == "zf":
            pass
        else:
            raise self.error()
        return None

    def _region_text(self, r: Region) -> tuple[str, str]:
        lines = self.lines
        if r.kind == "line":
            return "\n".join(lines[r.start.line:r.end.line + 1]) + "\n", "V"
        if r.kind == "block":
            parts = [self._block_part(ln, r)[2] for ln in range(r.start.line, r.end.line + 1)]
            return "\n".join(parts), block_type(parts)
        return self.buf.text(r.start, r.end), "v"

    def _block_part(self, ln: int, r: Region) -> tuple[int, int, str]:
        """The characters of line ``ln`` inside the block: (from col, to col, text)."""
        s = self.lines[ln]
        va, vb = r.vcols
        ts = self.options.tabstop
        c0 = c1 = None
        w = 0
        for i, ch in enumerate(s):
            cw = ts - w % ts if ch == "\t" else max(char_width(ch), 1)
            if c0 is None and w + cw > va:
                c0 = i
            if w >= vb if not r.want_end else False:
                c1 = i
                break
            w += cw
        if c0 is None:
            c0 = len(s)
        if c1 is None:
            c1 = len(s)
        return c0, max(c1, c0), s[c0:max(c1, c0)]

    def _op_delete(self, r: Region, reg: str | None, key: str | None) -> None:
        text, typ = self._region_text(r)
        if r.kind == "char" and r.start == r.end:
            return
        big = typ == "V" or "\n" in text or (key in _BIG_MOTIONS and not r.visual)
        self.registers.delete(reg, text, typ, big)
        if r.kind == "line":
            first, last = r.start.line, r.end.line
            self.buf.delete_lines(first, last)
            self.cursor = self._first_nonblank(min(first, len(self.lines) - 1))
        elif r.kind == "block":
            for ln in range(r.end.line, r.start.line - 1, -1):
                c0, c1, _ = self._block_part(ln, r)
                if c1 > c0:
                    self.buf.replace(Pos(ln, c0), Pos(ln, c1), "")
            self.cursor = Pos(r.start.line, self._block_part(r.start.line, r)[0])
        else:
            self.buf.replace(r.start, r.end, "")
            self.cursor = r.start
        self._clamp()
        self._mark_change(r.start, self.cursor)

    def _op_yank(self, r: Region, reg: str | None) -> None:
        text, typ = self._region_text(r)
        self.registers.yank(reg, text, typ)
        if r.kind == "block":
            self.cursor = Pos(r.start.line, self._block_part(r.start.line, r)[0])
        else:
            self.cursor = r.cursor or r.start
        self._clamp()
        self.set_mark("[", r.start)
        self.set_mark("]", r.end)
        n = text.count("\n") + (0 if typ == "V" else 1)
        if typ == "V" and n > self.options.report:
            self.msg(f"{n} lines yanked")

    def _op_change(self, r: Region, reg: str | None, key: str | None):
        text, typ = self._region_text(r)
        if r.kind == "line":
            big = True
            self.registers.delete(reg, text, typ, big)
            first, last = r.start.line, r.end.line
            indent = ""
            if self.options.autoindent:
                s = self.lines[first]
                indent = s[:first_nonblank(s)]
            self.buf.replace(Pos(first, 0), Pos(last, len(self.lines[last])), indent)
            self.cursor = Pos(first, len(indent))
            self._did_ai = bool(indent)
            yield from self._insert_session("c", 1)
            return
        if r.kind == "block":
            self.registers.delete(reg, text, typ, True)
            for ln in range(r.end.line, r.start.line - 1, -1):
                c0, c1, _ = self._block_part(ln, r)
                if c1 > c0:
                    self.buf.replace(Pos(ln, c0), Pos(ln, c1), "")
            col = self._block_part(r.start.line, r)[0]
            self.cursor = Pos(r.start.line, col)
            self._block_left = col
            yield from self._insert_session("c", 1, block=(r.start.line, r.end.line, r.vcols[0], False))
            return
        big = "\n" in text or (key in _BIG_MOTIONS and not r.visual)
        if r.start != r.end:
            self.registers.delete(reg, text, typ, big)
            self.buf.replace(r.start, r.end, "")
        self.cursor = r.start
        yield from self._insert_session("c", 1)

    def _op_shift(self, r: Region, right: bool, times: int) -> None:
        first, last = r.start.line, r.end.line
        sw = self.options.shiftwidth or self.options.tabstop
        for ln in range(first, last + 1):
            s = self.lines[ln]
            if not s:
                continue
            ind = first_nonblank(s)
            w = M.screen_col(s, ind, self.options.tabstop)
            for _ in range(times):
                if right:
                    w = (w // sw + 1) * sw if self.options.shiftround else w + sw
                else:
                    w = ((w - 1) // sw) * sw if self.options.shiftround and w % sw else max(w - sw, 0)
                    w = max(w, 0)
            new = self._indent_str(w) + s[ind:]
            if new != s:
                self.buf.set_line(ln, new)
        self.cursor = self._first_nonblank(first)
        n = last - first + 1
        if n > self.options.report:
            self.msg(f"{n} lines {'>' if right else '<'}ed {times} time{'s' if times > 1 else ''}")

    def _indent_str(self, w: int) -> str:
        if self.options.expandtab:
            return " " * w
        ts = self.options.tabstop
        return "\t" * (w // ts) + " " * (w % ts)

    def _op_case(self, r: Region, op: str) -> None:
        fn = {"g~": str.swapcase, "gu": str.lower, "gU": str.upper, "g?": _rot13}[op]
        if r.kind == "line":
            for ln in range(r.start.line, r.end.line + 1):
                s = self.lines[ln]
                t = _case_map(s, fn)
                if t != s:
                    self.buf.set_line(ln, t)
            self.cursor = r.cursor or r.start
        elif r.kind == "block":
            for ln in range(r.start.line, r.end.line + 1):
                c0, c1, part = self._block_part(ln, r)
                t = _case_map(part, fn)
                if t != part:
                    self.buf.replace(Pos(ln, c0), Pos(ln, c1), t)
            self.cursor = Pos(r.start.line, self._block_part(r.start.line, r)[0])
        else:
            text = self.buf.text(r.start, r.end)
            t = _case_map(text, fn)
            if t != text:
                self.buf.replace(r.start, r.end, t)
            self.cursor = r.start
        self._clamp()

    def _op_indent(self, r: Region) -> None:
        """``=``: each line takes the indent of the line above it that has text (a plain
        auto-indent; Vim's C-indenting is not done: docs/differences.md)."""
        first, last = r.start.line, r.end.line
        for ln in range(first, last + 1):
            s = self.lines[ln]
            if not s.strip():
                if s:
                    self.buf.set_line(ln, "")
                continue
            prev = ln - 1
            while prev >= 0 and not self.lines[prev].strip():
                prev -= 1
            ind = self.lines[prev][:first_nonblank(self.lines[prev])] if prev >= 0 else ""
            new = ind + s.lstrip(" \t")
            if new != s:
                self.buf.set_line(ln, new)
        self.cursor = self._first_nonblank(first)

    def _op_format(self, r: Region, keep_cursor: bool) -> None:
        import textwrap
        tw = self.options.textwidth or 79
        first, last = r.start.line, r.end.line
        out: list[str] = []
        para: list[str] = []

        def flush():
            if para:
                ind = para[0][:first_nonblank(para[0])]
                words = " ".join(s.strip() for s in para)
                out.extend(textwrap.wrap(words, tw, initial_indent=ind, subsequent_indent=ind,
                                         break_long_words=False, break_on_hyphens=False) or [""])
                para.clear()
        for s in self.lines[first:last + 1]:
            if s.strip():
                para.append(s)
            else:
                flush()
                out.append(s)
        flush()
        saved = self.cursor
        self.buf.replace(Pos(first, 0), Pos(last, len(self.lines[last])), "\n".join(out))
        if keep_cursor:
            self.cursor = saved
        else:
            self.cursor = self._first_nonblank(min(first + len(out), len(self.lines) - 1))
        self._clamp()

    def _mark_change(self, start: Pos, end: Pos) -> None:
        self.set_mark("[", start)
        self.set_mark("]", end)
        self.set_mark(".", start)

    # =========================================================================================
    # text objects (core/textobjects.py when it is there)
    # =========================================================================================
    def _text_object(self, name: str, count: int, visual: tuple[Pos, Pos] | None = None) -> Region | None:
        try:
            from py_vim.core import textobjects as T
        except ImportError:
            T = None
        if T is None or not hasattr(T, "select"):
            obj = _word_object(self, name, count)
            if obj is None:
                return None
            a, b, linewise = obj
        else:
            o = T.select(self.lines, self.cursor, name, count, visual=visual,
                         visual_linewise=self.visual_mode == "V",
                         iskeyword=self.options.iskeyword, matchpairs=self.options.matchpairs)
            if o is None:
                return None
            if o.linewise:
                return Region("line", Pos(o.start.line, 0), Pos(o.end.line, 0), cursor=o.start)
            if o.empty:
                return Region("char", o.start, o.start, cursor=o.start)
            a = o.start
            line = self.lines[o.end.line]
            b = Pos(o.end.line, next_col(line, o.end.col) if o.end.col < len(line) else len(line))
            return Region("char", a, b, cursor=a)
        if linewise:
            return Region("line", Pos(a.line, 0), Pos(b.line, 0), cursor=a)
        return Region("char", a, b, cursor=a)

    # =========================================================================================
    # motions
    # =========================================================================================
    def _word_motion(self, n: int, big: bool, op: str | None) -> Motion | None:
        p, ok = M.word_forward(self.lines, self.cursor, n, big, self.options.iskeyword,
                               stop_at_eol=op is not None)
        if not ok and op is None:
            return None
        line = self.lines[p.line]
        if p > self.cursor and p.col >= len(line) and line:
            # landed on a line's end: step back onto its last character (inclusive)
            q = Pos(p.line, last_col(line))
            if op is not None:
                return Motion(q, "incl", key="w")
            return Motion(q, "excl", key="w")
        if not ok and p == self.cursor:
            return None
        return Motion(p, "excl", key="w")


# =============================================================================================
# the tables
# =============================================================================================

def _n(count: int) -> int:
    return count or 1


def _m_h(ed, count, op):
    if ed.cursor.col == 0:
        return None
    line = ed.lines[ed.cursor.line]
    c = ed.cursor.col
    for _ in range(_n(count)):
        if c == 0:
            break
        c = prev_col(line, c)
    return Motion(Pos(ed.cursor.line, c), "excl")


def _m_l(ed, count, op):
    line = ed.lines[ed.cursor.line]
    c = ed.cursor.col
    limit = len(line) if (op is not None or ed.visual_mode and ed.options.selection != "inclusive"
                          ) else last_col(line)
    if not line or c >= limit:
        if op is not None and line and c < len(line):
            return Motion(Pos(ed.cursor.line, len(line)), "excl")
        return None
    for _ in range(_n(count)):
        if c >= limit:
            break
        c = next_col(line, c)
    return Motion(Pos(ed.cursor.line, min(c, limit)), "excl")


def _m_bs(ed, count, op):
    """<BS>: back, across lines when 'whichwrap' has b."""
    p = ed.cursor
    wrap = "b" in ed.options.whichwrap.split(",")
    for i in range(_n(count)):
        if p.col > 0:
            p = Pos(p.line, prev_col(ed.lines[p.line], p.col))
        elif wrap and p.line > 0:
            ln = p.line - 1
            p = Pos(ln, len(ed.lines[ln]) if op is not None else last_col(ed.lines[ln]))
        elif i == 0:
            return None
        else:
            break
    return Motion(p, "excl")


def _m_space(ed, count, op):
    p = ed.cursor
    wrap = "s" in ed.options.whichwrap.split(",")
    for i in range(_n(count)):
        line = ed.lines[p.line]
        if p.col < last_col(line) and line:
            p = Pos(p.line, next_col(line, p.col))
        elif op is not None and line and p.col < len(line):
            p = Pos(p.line, len(line))
        elif wrap and p.line < len(ed.lines) - 1:
            p = Pos(p.line + 1, 0)
        elif i == 0:
            return None
        else:
            break
    return Motion(p, "excl")


def _m_j(ed, count, op):
    last = len(ed.lines) - 1
    if ed.cursor.line >= last:
        return None
    ln = min(ed.cursor.line + _n(count), last)
    return Motion(Pos(ln, ed.cursor.col), "line", keep_want=True)


def _m_k(ed, count, op):
    if ed.cursor.line == 0:
        return None
    ln = max(ed.cursor.line - _n(count), 0)
    return Motion(Pos(ln, ed.cursor.col), "line", keep_want=True)


def _m_plus(ed, count, op):
    ln = ed.cursor.line + _n(count)
    if ln >= len(ed.lines):
        return None
    return Motion(ed._first_nonblank(ln), "line")


def _m_minus(ed, count, op):
    ln = ed.cursor.line - _n(count)
    if ln < 0:
        return None
    return Motion(ed._first_nonblank(ln), "line")


def _m_underscore(ed, count, op):
    ln = ed.cursor.line + _n(count) - 1
    if ln >= len(ed.lines):
        return None
    return Motion(ed._first_nonblank(ln), "line")


def _m_zero(ed, count, op):
    return Motion(Pos(ed.cursor.line, 0), "excl")


def _m_caret(ed, count, op):
    line = ed.lines[ed.cursor.line]
    c = first_nonblank(line)
    if c >= len(line):
        c = last_col(line) if op is None else len(line)
    return Motion(Pos(ed.cursor.line, c), "excl")


def _m_dollar(ed, count, op):
    p = M.line_end(ed.lines, ed.cursor, _n(count))
    if p is None:
        return None
    line = ed.lines[p.line]
    q = Pos(p.line, last_col(line))
    if op is not None and not line:
        return Motion(Pos(p.line, 0), "excl", want=INF)
    return Motion(q, "incl", want=INF)


def _m_g_underscore(ed, count, op):
    ln = ed.cursor.line + _n(count) - 1
    if ln >= len(ed.lines):
        return None
    s = ed.lines[ln]
    c = len(s.rstrip(" \t")) - 1
    return Motion(Pos(ln, max(c, 0)), "incl")


def _m_pipe(ed, count, op):
    line = ed.lines[ed.cursor.line]
    c = M.to_column(line, _n(count), ed.options.tabstop)
    return Motion(Pos(ed.cursor.line, c), "excl", want=_n(count) - 1)


def _m_w(big):
    def fn(ed, count, op):
        return ed._word_motion(_n(count), big, op)
    return fn


def _m_e(big):
    def fn(ed, count, op):
        p = M.word_end(ed.lines, ed.cursor, _n(count), big, ed.options.iskeyword)
        return None if p is None else Motion(p, "incl")
    return fn


def _m_b(big):
    def fn(ed, count, op):
        p = M.word_back(ed.lines, ed.cursor, _n(count), big, ed.options.iskeyword)
        if p is None:
            return None
        line = ed.lines[p.line]
        if p.col >= len(line) and line:
            p = Pos(p.line, last_col(line))
        return Motion(p, "excl")
    return fn


def _m_ge(big):
    def fn(ed, count, op):
        p = M.word_end_back(ed.lines, ed.cursor, _n(count), big, ed.options.iskeyword)
        if p is None:
            return None
        line = ed.lines[p.line]
        if p.col >= len(line):
            p = Pos(p.line, last_col(line))
        return Motion(p, "incl")
    return fn


def _m_find(forward: bool, till: bool):
    def fn(ed, count, op):
        ch = yield from ed._getkey()
        if ch == ESC:
            return None
        ch = _literal_key(ch)
        if ch is None:
            return None
        ed.last_find = (ch, forward, till)
        return _do_find(ed, count, ch, forward, till, False)
    return fn


def _do_find(ed, count, ch, forward, till, repeat):
    line = ed.lines[ed.cursor.line]
    c = M.find_char(line, ed.cursor.col, ch, _n(count), forward, till,
                    repeat=repeat and not ed.options.flag("cpoptions", ";"))
    if c is None:
        return None
    return Motion(Pos(ed.cursor.line, c), "incl" if forward else "excl")


def _m_repeat_find(reverse: bool):
    def fn(ed, count, op):
        if ed.last_find is None:
            return None
        ch, forward, till = ed.last_find
        if reverse:
            forward = not forward
        return _do_find(ed, count, ch, forward, till, True)
    return fn


def _m_percent(ed, count, op):
    if count:
        if count > 100:
            return None
        ln = (count * len(ed.lines) + 99) // 100 - 1
        return Motion(ed._first_nonblank(ln), "line", jump=True)
    p = M.match_pair(ed.lines, ed.cursor, ed.options.matchpairs)
    if p is None:
        return None
    return Motion(p, "incl", jump=True)


def _m_G(ed, count, op):
    ln = (count or len(ed.lines)) - 1
    ln = min(max(ln, 0), len(ed.lines) - 1)
    if ed.options.startofline:
        return Motion(ed._first_nonblank(ln), "line", jump=True)
    return Motion(Pos(ln, ed.cursor.col), "line", jump=True, keep_want=True)


def _m_gg(ed, count, op):
    ln = min(max((count or 1) - 1, 0), len(ed.lines) - 1)
    if ed.options.startofline:
        return Motion(ed._first_nonblank(ln), "line", jump=True)
    return Motion(Pos(ln, ed.cursor.col), "line", jump=True, keep_want=True)


def _m_para(forward: bool):
    def fn(ed, count, op):
        r = M.paragraph(ed.lines, ed.cursor, _n(count), forward)
        if r is None:
            return None
        p, edge = r
        if edge and forward:
            line = ed.lines[p.line]
            if op is not None:
                return Motion(Pos(p.line, max(len(line) - 1, 0)), "incl" if line else "excl",
                              jump=True)
            return Motion(Pos(p.line, last_col(line)), "excl", jump=True)
        return Motion(p, "excl", jump=True)
    return fn


def _m_sentence(forward: bool):
    def fn(ed, count, op):
        p = M.sentence(ed.lines, ed.cursor, _n(count), forward)
        return None if p is None else Motion(p, "excl", jump=True)
    return fn


def _m_screen(which: str):
    def fn(ed, count, op):
        w = ed.win
        top = w.top
        bot = min(top + w.height - 1, len(ed.lines) - 1)
        if which == "H":
            ln = min(top + _n(count) - 1, bot)
        elif which == "L":
            ln = max(bot - _n(count) + 1, top)
        else:
            ln = (top + bot) // 2
        return Motion(ed._first_nonblank(ln), "line", jump=True)
    return fn


def _m_search_next(reverse: bool):
    def fn(ed, count, op):
        if not ed.last_pattern:
            raise ed.error("E35: No previous regular expression", "E35")
        forward = ed.last_dir_forward != reverse
        return ed._search_motion(ed.last_pattern, ed.last_offset, forward, _n(count),
                                 typed=getattr(ed, "_last_typed", True))
    return fn


def _m_star(forward: bool, whole: bool):
    def fn(ed, count, op):
        line = ed.lines[ed.cursor.line]
        c = ed.cursor.col
        isk = ed.options.iskeyword
        # the keyword under or after the cursor, else the non-blank word
        i = c
        while i < len(line) and not is_keyword(line[i], isk):
            i += 1
        if i < len(line):
            a = i
            while a > 0 and is_keyword(line[a - 1], isk):
                a -= 1
            b = i
            while b < len(line) and is_keyword(line[b], isk):
                b += 1
            word, kw = line[a:b], True
        else:
            i = c
            while i < len(line) and line[i] in " \t":
                i += 1
            if i >= len(line):
                raise ed.error("E348: No string under cursor", "E348")
            a = i
            while a > 0 and line[a - 1] not in " \t":
                a -= 1
            b = i
            while b < len(line) and line[b] not in " \t":
                b += 1
            word, kw = line[a:b], False
            a = i if a > c else a
        pat = S.word_pattern(word, whole, kw)
        ed.last_pattern = pat
        ed.last_offset = ""
        ed.last_dir_forward = forward
        ed.registers.set("/", pat, "v")
        ed._history_add("/", pat)
        start = Pos(ed.cursor.line, a) if a <= c else ed.cursor
        ed._last_typed = False
        return ed._search_motion(pat, "", forward, _n(count), start=start, typed=False)
    return fn


def _m_search(forward: bool):
    def fn(ed, count, op):
        kind = "/" if forward else "?"
        text = yield from ed._read_cmdline(kind)
        if text is None:
            return None
        pat, off = S.split_offset(text, kind)
        if not pat:
            if not ed.last_pattern:
                raise ed.error("E35: No previous regular expression", "E35")
            pat = ed.last_pattern
            if off is None:
                off = ed.last_offset
        ed.last_pattern = pat
        ed.last_offset = off or ""
        ed.last_dir_forward = forward
        ed._last_typed = True
        ed.registers.set("/", pat, "v")
        return ed._search_motion(pat, off or "", forward, _n(count))
    return fn


def _m_mark(linewise: bool):
    def fn(ed, count, op):
        name = yield from ed._getkey()
        if name == ESC:
            return None
        if name in "[]<>'`\"^.":
            p = ed.get_mark(name)
        elif name.isalpha() or name.isdigit():
            p = ed.get_mark(name)
        else:
            raise ed.error("E78: Unknown mark", "E78")
        if p is None:
            raise ed.error("E20: Mark not set", "E20")
        if linewise:
            return Motion(ed._first_nonblank(p.line), "line", jump=True)
        return Motion(p, "excl", jump=True)
    return fn


def _m_unmatched(open_: str, close: str, forward: bool):
    def fn(ed, count, op):
        p = M.unmatched(ed.lines, ed.cursor, open_, close, _n(count), forward)
        return None if p is None else Motion(p, "incl" if forward else "excl", jump=True)
    return fn


def _m_change_hunk(forward: bool):
    def fn(ed, count, op):
        try:
            from py_vim.io import gutter  # type: ignore[attr-defined]
            hunks = gutter.changes(ed.buf)
        except Exception:   # noqa: BLE001 - io not there yet
            return None
        starts = sorted({h[0] for h in hunks})
        cur = ed.cursor.line
        n = _n(count)
        cands = [s for s in starts if (s > cur if forward else s < cur)]
        if not cands:
            return None
        ln = cands[min(n, len(cands)) - 1] if forward else cands[-min(n, len(cands))]
        ln = min(ln, len(ed.lines) - 1)
        return Motion(ed._first_nonblank(ln), "line", jump=True)
    return fn


_MOTIONS = {
    "h": _m_h, "<Left>": _m_h, "\x08": _m_bs, "<BS>": _m_bs,
    "l": _m_l, "<Right>": _m_l, " ": _m_space,
    "j": _m_j, "<Down>": _m_j, "\x0e": _m_j, "\n": _m_j, "gj": _m_j, "g<Down>": _m_j,
    "k": _m_k, "<Up>": _m_k, "\x10": _m_k, "gk": _m_k, "g<Up>": _m_k,
    "+": _m_plus, "\r": _m_plus, "-": _m_minus, "_": _m_underscore,
    "0": _m_zero, "<Home>": _m_zero, "g0": _m_zero, "^": _m_caret, "g^": _m_caret,
    "$": _m_dollar, "<End>": _m_dollar, "g$": _m_dollar, "g_": _m_g_underscore, "|": _m_pipe,
    "w": _m_w(False), "W": _m_w(True), "<S-Right>": _m_w(False), "<C-Right>": _m_w(True),
    "e": _m_e(False), "E": _m_e(True),
    "b": _m_b(False), "B": _m_b(True), "<S-Left>": _m_b(False), "<C-Left>": _m_b(True),
    "ge": _m_ge(False), "gE": _m_ge(True),
    "f": _m_find(True, False), "F": _m_find(False, False),
    "t": _m_find(True, True), "T": _m_find(False, True),
    ";": _m_repeat_find(False), ",": _m_repeat_find(True),
    "%": _m_percent, "G": _m_G, "gg": _m_gg, "<C-End>": _m_G, "<C-Home>": _m_gg,
    "}": _m_para(True), "{": _m_para(False), ")": _m_sentence(True), "(": _m_sentence(False),
    "H": _m_screen("H"), "M": _m_screen("M"), "L": _m_screen("L"),
    "n": _m_search_next(False), "N": _m_search_next(True),
    "*": _m_star(True, True), "#": _m_star(False, True),
    "g*": _m_star(True, False), "g#": _m_star(False, False),
    "/": _m_search(True), "?": _m_search(False),
    "'": _m_mark(True), "`": _m_mark(False),
    "[(": _m_unmatched("(", ")", False), "[{": _m_unmatched("{", "}", False),
    "])": _m_unmatched("(", ")", True), "]}": _m_unmatched("{", "}", True),
    "]c": _m_change_hunk(True), "[c": _m_change_hunk(False),
}


def _literal_key(k: str) -> str | None:
    """The character a key stands for in ``f x``, ``r x``: None for a key with none."""
    if len(k) == 1:
        return k
    return None


def _case_map(s: str, fn) -> str:
    # str.upper may change the length ("ß" -> "SS"); Vim keeps one character for one
    out = []
    for ch in s:
        t = fn(ch)
        out.append(t if len(t) == 1 else ch)
    return "".join(out)


def _rot13(s: str) -> str:
    import codecs
    return codecs.encode(s, "rot13")


def _word_object(ed, name: str, count: int):
    """A small ``iw``/``aw`` for before core/textobjects.py lands."""
    if name not in ("iw", "aw", "iW", "aW"):
        return None
    big = name[1] == "W"
    line = ed.lines[ed.cursor.line]
    if not line:
        return None
    c = min(ed.cursor.col, len(line) - 1)
    isk = ed.options.iskeyword
    k = cls(line[c], isk, big)
    a = c
    while a > 0 and cls(line[a - 1], isk, big) == k:
        a -= 1
    b = c
    while b < len(line) and cls(line[b], isk, big) == k:
        b += 1
    if name[0] == "a":
        if k == 0:
            k2 = cls(line[b], isk, big) if b < len(line) else None
            while b < len(line) and cls(line[b], isk, big) == k2:
                b += 1
        elif b < len(line) and line[b] in " \t":
            while b < len(line) and line[b] in " \t":
                b += 1
        else:
            while a > 0 and line[a - 1] in " \t":
                a -= 1
    ln = ed.cursor.line
    return Pos(ln, a), Pos(ln, b), False


# the Normal-mode commands live in commands.py; it fills _NORMAL
_NORMAL: dict = {}
from py_vim.keys import commands as _commands  # noqa: E402,F401  (fills _NORMAL)
