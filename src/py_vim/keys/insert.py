"""Insert and Replace mode: one session from ``i a o c R ...`` to ``<Esc>``, with its count
(``3ia<Esc>``), autoindent, and the insert keys (``<BS> <C-w> <C-u> <C-r> <C-o> <C-t> <C-d>
<Tab> <CR>`` arrows ...). A mixin of the Editor.

The keys a session applied are kept as a list of steps (one key, or a key and its argument),
so a count can apply them again, and a Visual-block ``I``/``A``/``c`` can copy the text typed
to the other lines.
"""
from __future__ import annotations

from py_vim.core import motions as M
from py_vim.core.buffer import Pos
from py_vim.core.chars import cls, first_nonblank, last_col, next_col, prev_col

ESC = "\x1b"
_LITERAL_ARGS = {"\x12", "\x16", "\x11", "\x0b"}    # Ctrl-R, Ctrl-V, Ctrl-Q, Ctrl-K take a key


class InsertMixin:
    def _insert_session(self, kind: str, count: int = 1, block=None):
        """Type until <Esc>. ``kind``: i a I A o O c R gI gi s (the command that began it);
        the cursor is where typing starts (a line already opened for o/O)."""
        replace = kind == "R"
        self.mode = "replace" if replace else "insert"
        self._ins_start = self.cursor
        self._ins_steps: list[tuple[str, ...]] = []
        self._replaced: list[str | None] = []      # Replace mode: what each typed char replaced
        self._did_ai = getattr(self, "_did_ai", False)
        self.set_mark("[", self.cursor)
        start_line = self.cursor.line
        while True:
            k = yield from self._getkey("i")
            if k in (ESC, "\x03"):
                break
            if k in ("<Insert>",):
                replace = not replace
                self.mode = "replace" if replace else "insert"
                continue
            if k == "\x0f":                         # Ctrl-O: one Normal-mode command
                yield from self._ctrl_o()
                continue
            if k in ("<Left>", "<Right>", "<Up>", "<Down>", "<Home>", "<End>", "<S-Left>",
                     "<S-Right>", "<C-Left>", "<C-Right>", "<PageUp>", "<PageDown>",
                     "<C-Home>", "<C-End>"):
                self._ins_move(k)
                self.undotree().split(self.cursor)
                self._ins_steps = []
                self._ins_start = self.cursor
                count = 1
                continue
            if k == "\x00":                         # Ctrl-@: last inserted text, then stop
                self._ins_apply(("\x01",), replace)
                self._ins_steps.append(("\x01",))
                break
            step: tuple[str, ...] = (k,)
            if k in _LITERAL_ARGS:
                a = yield from self._getkey()
                if a == ESC and k != "\x16":
                    continue
                step = (k, a)
                if k == "\x12" and a in ("\x12", "\x0f", "\x10"):    # Ctrl-R Ctrl-R x
                    b = yield from self._getkey()
                    step = (k, b)
            self._ins_apply(step, replace)
            self._ins_steps.append(step)
        # <Esc>: the count, the block, the cursor
        steps = list(self._ins_steps)
        if count > 1 and kind not in ("R",) or (kind == "R" and count > 1):
            for _ in range(count - 1):
                if kind in ("o", "O"):
                    self._open_line(below=True, steps_follow=True)
                for st in steps:
                    self._ins_apply(st, replace)
        self._remove_lone_ai()
        if block is not None:
            if steps:
                self._block_replicate(block, steps)
        self.last_insert = self._typed_text(steps)
        self.registers.set(".", self.last_insert, "v") if self.last_insert else None
        self.set_mark("^", self.cursor)
        self.set_mark("]", self.cursor)
        self.set_mark(".", self.cursor)
        self.mode = "normal"
        if self.cursor.col > 0:
            line = self.lines[self.cursor.line]
            self.cursor = Pos(self.cursor.line, prev_col(line, min(self.cursor.col, len(line))))
        if block is not None and kind != "c":
            # a block insert leaves the cursor at the block's top-left
            first, _last, vcol, _append = block
            self.cursor = Pos(first, self._block_left)
        self._clamp()
        self._update_want()
        _ = start_line

    # -- one step --------------------------------------------------------------------------
    def _ins_apply(self, step: tuple[str, ...], replace: bool = False) -> None:
        k = step[0]
        if k == "\x12":                             # Ctrl-R {reg}
            name = step[1]
            if name == "=":
                return
            r = self.registers.get(name)
            text = r.text
            for ch in text:
                if ch == "\n":
                    self._ins_newline()
                else:
                    self._ins_char(ch, replace)
            return
        if k in ("\x16", "\x11"):                    # Ctrl-V {char}: literally
            ch = step[1] if len(step[1]) == 1 else ""
            if ch:
                self._ins_char(ch, replace)
            return
        if k == "\x0b":                              # Ctrl-K: no digraphs; the second char
            return
        if k == "\x01":                              # Ctrl-A: the last inserted text
            for ch in self.last_insert:
                if ch == "\n":
                    self._ins_newline()
                else:
                    self._ins_char(ch, replace)
            return
        if k in ("\r", "\n", "<kEnter>"):
            self._ins_newline()
            return
        if k in ("\x08", "<BS>", "\x7f"):
            self._ins_bs(replace)
            return
        if k == "<Del>":
            self._ins_del()
            return
        if k == "\x17":
            self._ins_ctrl_w()
            return
        if k == "\x15":
            self._ins_ctrl_u()
            return
        if k == "\t":
            self._ins_tab(replace)
            return
        if k in ("\x14", "\x04"):                    # Ctrl-T / Ctrl-D
            self._ins_shift(k == "\x14")
            return
        if k in ("\x05", "\x19"):                    # Ctrl-E / Ctrl-Y: the char below / above
            ln = self.cursor.line + (1 if k == "\x05" else -1)
            if 0 <= ln < len(self.lines):
                vc = M.screen_col(self.lines[self.cursor.line], self.cursor.col, self.options.tabstop)
                other = self.lines[ln]
                c = M.col_for_want(other, vc, self.options.tabstop)
                if M.screen_col(other, c, self.options.tabstop) == vc and c < len(other):
                    self._ins_char(other[c], replace)
            return
        if k in ("\x0e", "\x10"):                    # Ctrl-N / Ctrl-P: word completion
            self._complete_word(k == "\x0e")
            return
        if len(k) == 1 and (k >= " " or k == "\t"):
            self._ins_char(k, replace)
            return
        # another named key or control: nothing (as Vim inserts nothing for most)

    def _ins_char(self, ch: str, replace: bool = False) -> None:
        p = self.cursor
        line = self.lines[p.line]
        self._did_ai = False
        if replace and p.col < len(line):
            nc = next_col(line, p.col)
            self._replaced.append(line[p.col:nc])
            self.buf.replace(p, Pos(p.line, nc), ch)
        else:
            if replace:
                self._replaced.append(None)
            self.buf.replace(p, p, ch)
        self.cursor = Pos(p.line, p.col + len(ch))
        tw = self.options.textwidth
        if tw and ch != " ":
            self._auto_wrap(tw)

    def _auto_wrap(self, tw: int) -> None:
        line = self.lines[self.cursor.line]
        if M.screen_col(line, len(line), self.options.tabstop) <= tw:
            return
        # break at the last blank before the margin
        cut = None
        for i in range(min(len(line), self.cursor.col) - 1, 0, -1):
            if line[i] == " " and M.screen_col(line, i, self.options.tabstop) <= tw:
                cut = i
                break
        if cut is None:
            return
        a = cut
        while a > 0 and line[a - 1] == " ":
            a -= 1
        indent = line[:first_nonblank(line)] if self.options.autoindent else ""
        ln = self.cursor.line
        after = self.cursor.col - (cut + 1)
        self.buf.replace(Pos(ln, a), Pos(ln, cut + 1), "\n" + indent)
        self.cursor = Pos(ln + 1, len(indent) + after)

    def _ins_newline(self) -> None:
        p = self.cursor
        line = self.lines[p.line]
        if self.mode == "replace":
            pass
        indent = ""
        if self.options.autoindent:
            indent = line[:first_nonblank(line)]
            if self._did_ai and not line.strip():
                # the indent of a line nobody typed on goes away
                self.buf.replace(Pos(p.line, 0), Pos(p.line, len(line)), "")
                p = Pos(p.line, 0)
        # white space before the cursor at the break goes when autoindent is on
        head_end = p.col
        if self.options.autoindent:
            while head_end > 0 and self.lines[p.line][head_end - 1] in " \t" and \
                    self.lines[p.line][:head_end].strip():
                head_end -= 1
        tail_start = p.col
        if self.options.autoindent:
            s = self.lines[p.line]
            while tail_start < len(s) and s[tail_start] in " \t":
                tail_start += 1
        self.buf.replace(Pos(p.line, head_end), Pos(p.line, tail_start), "\n" + indent)
        self.cursor = Pos(p.line + 1, len(indent))
        self._did_ai = bool(indent)

    def _ins_bs(self, replace: bool) -> None:
        p = self.cursor
        bs = self.options.backspace
        if replace:
            if not self._replaced:
                if p.col > 0:
                    self.cursor = Pos(p.line, prev_col(self.lines[p.line], p.col))
                return
            orig = self._replaced.pop()
            pc = prev_col(self.lines[p.line], p.col)
            if orig is None:
                self.buf.replace(Pos(p.line, pc), p, "")
            else:
                self.buf.replace(Pos(p.line, pc), p, orig)
            self.cursor = Pos(p.line, pc)
            return
        if p.col == 0:
            if p.line == 0 or ("eol" not in bs and bs not in ("2", "3")):
                return
            if p <= self._ins_start and "start" not in bs and bs not in ("2", "3"):
                return
            prev = self.lines[p.line - 1]
            self.buf.replace(Pos(p.line - 1, len(prev)), p, "")
            self.cursor = Pos(p.line - 1, len(prev))
            return
        if p <= self._ins_start and "start" not in bs and bs not in ("2", "3"):
            return
        line = self.lines[p.line]
        sts = self.options.softtabstop
        if sts < 0:
            sts = self.options.shiftwidth
        if sts and line[p.col - 1] == " ":
            vc = M.screen_col(line, p.col, self.options.tabstop)
            want = ((vc - 1) // sts) * sts
            c = p.col
            while c > 0 and line[c - 1] == " " and M.screen_col(line, c - 1, self.options.tabstop) >= want:
                c -= 1
            if c < p.col:
                self.buf.replace(Pos(p.line, c), p, "")
                self.cursor = Pos(p.line, c)
                return
        pc = prev_col(line, p.col)
        self.buf.replace(Pos(p.line, pc), p, "")
        self.cursor = Pos(p.line, pc)

    def _ins_del(self) -> None:
        p = self.cursor
        line = self.lines[p.line]
        if p.col < len(line):
            self.buf.replace(p, Pos(p.line, next_col(line, p.col)), "")
        elif p.line < len(self.lines) - 1:
            self.buf.replace(p, Pos(p.line + 1, 0), "")

    def _ins_ctrl_w(self) -> None:
        p = self.cursor
        if p.col == 0:
            self._ins_bs(False)
            return
        line = self.lines[p.line]
        stop = 0
        if p.line == self._ins_start.line and p.col > self._ins_start.col:
            stop = self._ins_start.col
        c = p.col
        while c > stop and line[c - 1] in " \t":
            c -= 1
        if c > stop:
            k = cls(line[c - 1], self.options.iskeyword)
            while c > stop and line[c - 1] not in " \t" and cls(line[c - 1], self.options.iskeyword) == k:
                c -= 1
        self.buf.replace(Pos(p.line, c), p, "")
        self.cursor = Pos(p.line, c)

    def _ins_ctrl_u(self) -> None:
        p = self.cursor
        line = self.lines[p.line]
        if p.line == self._ins_start.line and p.col > self._ins_start.col:
            stop = self._ins_start.col
        else:
            stop = first_nonblank(line) if p.col > first_nonblank(line) else 0
        if p.col == 0:
            self._ins_bs(False)
            return
        self.buf.replace(Pos(p.line, stop), p, "")
        self.cursor = Pos(p.line, stop)

    def _ins_tab(self, replace: bool) -> None:
        o = self.options
        sts = o.softtabstop if o.softtabstop >= 0 else o.shiftwidth
        if not o.expandtab and not sts:
            self._ins_char("\t", replace)
            return
        line = self.lines[self.cursor.line]
        vc = M.screen_col(line, self.cursor.col, o.tabstop)
        step = sts or o.tabstop
        want = (vc // step + 1) * step
        if o.expandtab:
            self._ins_char(" " * (want - vc), replace)
            return
        # softtabstop without expandtab: spaces, turned into tabs where they fill one
        self._ins_char(" " * (want - vc), replace)
        line = self.lines[self.cursor.line]
        c = self.cursor.col
        a = c
        while a > 0 and line[a - 1] in " \t":
            a -= 1
        va = M.screen_col(line, a, o.tabstop)
        vb = M.screen_col(line, c, o.tabstop)
        ts = o.tabstop
        out = ""
        v = va
        while (v // ts + 1) * ts <= vb:
            out += "\t"
            v = (v // ts + 1) * ts
        out += " " * (vb - v)
        if out != line[a:c]:
            self.buf.replace(Pos(self.cursor.line, a), Pos(self.cursor.line, c), out)
            self.cursor = Pos(self.cursor.line, a + len(out))

    def _ins_shift(self, right: bool) -> None:
        ln = self.cursor.line
        line = self.lines[ln]
        ind = first_nonblank(line)
        sw = self.options.shiftwidth or self.options.tabstop
        w = M.screen_col(line, ind, self.options.tabstop)
        w = (w // sw + 1) * sw if right else (((w - 1) // sw) * sw if w else 0)
        new_ind = self._indent_str(max(w, 0))
        self.buf.replace(Pos(ln, 0), Pos(ln, ind), new_ind)
        self.cursor = Pos(ln, max(self.cursor.col + len(new_ind) - ind, len(new_ind)
                                  if self.cursor.col <= ind else 0))

    def _ins_move(self, k: str) -> None:
        p = self.cursor
        line = self.lines[p.line]
        if k == "<Left>":
            if p.col > 0:
                self.cursor = Pos(p.line, prev_col(line, p.col))
        elif k == "<Right>":
            if p.col < len(line):
                self.cursor = Pos(p.line, next_col(line, p.col))
        elif k in ("<Up>", "<Down>", "<PageUp>", "<PageDown>"):
            ln = p.line + (-1 if k in ("<Up>", "<PageUp>") else 1)
            if 0 <= ln < len(self.lines):
                vc = M.screen_col(line, p.col, self.options.tabstop)
                other = self.lines[ln]
                c = M.col_for_want(other, vc, self.options.tabstop)
                if vc >= M.screen_col(other, len(other), self.options.tabstop):
                    c = len(other)
                self.cursor = Pos(ln, c)
        elif k == "<Home>":
            self.cursor = Pos(p.line, 0)
        elif k == "<End>":
            self.cursor = Pos(p.line, len(line))
        elif k == "<C-Home>":
            self.cursor = Pos(0, 0)
        elif k == "<C-End>":
            self.cursor = Pos(len(self.lines) - 1, len(self.lines[-1]))
        elif k in ("<S-Left>", "<C-Left>"):
            q = M.word_back(self.lines, p, 1, k == "<C-Left>", self.options.iskeyword)
            if q is not None:
                self.cursor = q
        elif k in ("<S-Right>", "<C-Right>"):
            q, _ok = M.word_forward(self.lines, p, 1, k == "<C-Right>", self.options.iskeyword)
            self.cursor = q

    def _ctrl_o(self):
        """Ctrl-O: one Normal-mode command, then typing goes on."""
        line = self.lines[self.cursor.line]
        at_eol = self.cursor.col >= len(line) and bool(line)
        self.mode = "normal"
        if at_eol:
            self.cursor = Pos(self.cursor.line, prev_col(line, len(line)))
        saved_keys = self._cmd_keys
        self._insert_ctrl_o = True
        try:
            reg, count, k = yield from self._prefix()
            yield from self._normal_key(k, count, reg)
        finally:
            self._insert_ctrl_o = False
            self._cmd_keys = saved_keys
        if self.mode not in ("insert", "replace"):
            self.mode = "insert"
        line = self.lines[self.cursor.line]
        if line and self.cursor.col == len(line) - 1 and (
                self.win.curswant == float("inf") or (at_eol and self.cursor.line == self.cursor.line)):
            self.cursor = Pos(self.cursor.line, len(line))
        self._ins_start = self.cursor

    def _remove_lone_ai(self) -> None:
        """<Esc> right after an autoindent: the indent goes (Vim's rule)."""
        if self._did_ai:
            ln = self.cursor.line
            s = self.lines[ln]
            if s and not s.strip():
                self.buf.replace(Pos(ln, 0), Pos(ln, len(s)), "")
                self.cursor = Pos(ln, 0)
        self._did_ai = False

    def _typed_text(self, steps) -> str:
        out = []
        for st in steps:
            k = st[0]
            if len(st) == 2 and k in ("\x16", "\x11"):
                out.append(st[1])
            elif k in ("\r", "\n"):
                out.append("\n")
            elif len(k) == 1 and k >= " " or k == "\t":
                out.append(k)
        return "".join(out)

    def _block_replicate(self, block, steps) -> None:
        """Visual-block I / A / c: the text typed on the first line goes to the others."""
        first, last, vcol, append = block
        text = self._typed_text(steps)
        if not text or "\n" in text:
            return
        ts = self.options.tabstop
        for ln in range(first + 1, last + 1):
            s = self.lines[ln]
            endv = M.screen_col(s, len(s), ts)
            if vcol < 0:                     # $A: each line's own end
                self.buf.replace(Pos(ln, len(s)), Pos(ln, len(s)), text)
                continue
            if endv < vcol:
                if not append:
                    continue
                self.buf.replace(Pos(ln, len(s)), Pos(ln, len(s)), " " * (vcol - endv) + text)
                continue
            c = M.col_for_want(s, vcol, ts) if vcol < endv else len(s)
            if vcol >= endv:
                c = len(s)
            self.buf.replace(Pos(ln, c), Pos(ln, c), text)

    def _open_line(self, below: bool, steps_follow: bool = False) -> None:
        ln = self.cursor.line
        line = self.lines[ln]
        indent = line[:first_nonblank(line)] if self.options.autoindent else ""
        if below:
            self.buf.replace(Pos(ln, len(line)), Pos(ln, len(line)), "\n" + indent)
            self.cursor = Pos(ln + 1, len(indent))
        else:
            self.buf.replace(Pos(ln, 0), Pos(ln, 0), indent + "\n")
            self.cursor = Pos(ln, len(indent))
        self._did_ai = bool(indent)

    def _complete_word(self, forward: bool) -> None:
        """Ctrl-N / Ctrl-P: complete the word before the cursor from the open buffers."""
        p = self.cursor
        line = self.lines[p.line]
        isk = self.options.iskeyword
        a = p.col
        while a > 0 and cls(line[a - 1], isk) >= 2:
            a -= 1
        prefix = line[a:p.col]
        st = getattr(self, "_compl", None)
        if st is None or st["pos"] != (p.line, a) or st["text"] != line[a:p.col] and \
                line[a:p.col] not in st["cands"]:
            cands: list[str] = []
            seen = {prefix}
            import re
            order = list(range(p.line, -1, -1)) + list(range(len(self.lines) - 1, p.line, -1))
            if forward:
                order = list(range(p.line, len(self.lines))) + list(range(0, p.line))
            for b in [self.buf] + [x for x in self.buffers if x is not self.buf]:
                for ln in (order if b is self.buf else range(len(b.lines))):
                    for m in re.finditer(r"\w+", b.lines[ln]):
                        w = m.group()
                        if b is self.buf and ln == p.line and m.start() == a:
                            continue
                        if w.startswith(prefix) and w not in seen and w != prefix:
                            seen.add(w)
                            cands.append(w)
            st = {"pos": (p.line, a), "prefix": prefix, "cands": cands, "i": -1,
                  "text": line[a:p.col]}
            self._compl = st
        if not st["cands"]:
            self.msg("Pattern not found", "error")
            return
        st["i"] = (st["i"] + (1 if forward else -1)) % len(st["cands"])
        w = st["cands"][st["i"]]
        cur = line[a:p.col]
        self.buf.replace(Pos(p.line, a), p, w)
        self.cursor = Pos(p.line, a + len(w))
        st["text"] = w
        _ = cur
        _ = last_col
