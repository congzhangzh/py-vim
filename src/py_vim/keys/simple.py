"""The Simple mode (vision v2): edit like nano or the DOS Editor. No modes: typing writes;
arrows, Home / End, PgUp / PgDn move; Shift + arrows select; Ctrl+S save, Ctrl+Q quit,
Ctrl+F find, Ctrl+R replace, Ctrl+G go to line, Ctrl+Z / Ctrl+Y undo / redo,
Ctrl+C / X / V copy / cut / paste, Ctrl+A select all. The same buffer, undo and clipboard as
the Vim mode; ``options.mode_toggle`` switches.

Ctrl+H cannot be replace (vision v2's wish): every terminal sends it as Backspace, and Vim
key notation spells ``<C-h>`` as Backspace too (docs/differences.md). Ctrl+R does it.

Undo: a run of typing is one undo step, as in other simple editors; a move, a delete key,
a paste or any Ctrl key ends the run.

The selection is ``editor.visual`` while ``simple_selecting``: from ``visual_start`` up to the
cursor, the cursor's character not included.
"""
from __future__ import annotations

import re

from py_vim.core import motions as M
from py_vim.core import search as S
from py_vim.core.buffer import Pos
from py_vim.core.chars import first_nonblank, next_col, prev_col

_MOVES = {"<Left>", "<Right>", "<Up>", "<Down>", "<Home>", "<End>", "<PageUp>", "<PageDown>",
          "<C-Home>", "<C-End>", "<C-Left>", "<C-Right>"}
_SHIFT_MOVES = {"<S-Left>": "<Left>", "<S-Right>": "<Right>", "<S-Up>": "<Up>",
                "<S-Down>": "<Down>", "<S-Home>": "<Home>", "<S-End>": "<End>",
                "<S-PageUp>": "<PageUp>", "<S-PageDown>": "<PageDown>",
                "<C-S-Left>": "<C-Left>", "<C-S-Right>": "<C-Right>",
                "<C-S-Home>": "<C-Home>", "<C-S-End>": "<C-End>"}


class SimpleMixin:
    simple_selecting = False

    def set_simple(self, on: bool) -> None:
        """Switch between the Simple mode and Vim's Normal mode."""
        self._simple_break()
        if on:
            if self.visual_mode:
                self._end_visual()
            self.mode = "simple"
            self.options.simple = True
        else:
            self.simple_selecting = False
            self.options.simple = False
            self.mode = "normal"
            self._clamp()
        self._update_want()

    # -- the key loop (called by NormalMixin._command in Simple mode) ---------------------------
    def _simple_command(self):
        self._cmd_keys = []
        self._dot_ok = False
        k = yield from self._getkey()
        if k != "\x11":
            self._quit_armed = False
        if len(k) == 1 and (k >= " " or k == "\t") and k != "\x7f":
            self._simple_type(k)
            return
        if k in ("\r", "\n"):
            self._simple_type("\n")
            return
        self._simple_break()
        if k in ("\x08", "\x7f", "<BS>"):
            self._simple_delete(back=True)
        elif k == "<Del>":
            self._simple_delete(back=False)
        elif k in _MOVES:
            self.simple_selecting = False
            self._simple_move(k)
        elif k in _SHIFT_MOVES:
            if not self.simple_selecting:
                self.visual_start = self.cursor
                self.simple_selecting = True
            self._simple_move(_SHIFT_MOVES[k])
        elif k == "\x13":
            self.act("file.save")
        elif k == "\x11":
            self.act("file.quit")
        elif k == "\x1a":
            self._simple_undo(redo=False)
        elif k == "\x19":
            self._simple_undo(redo=True)
        elif k == "\x03":
            self._simple_copy(cut=False)
        elif k == "\x18":
            self._simple_copy(cut=True)
        elif k == "\x16":
            r = self.registers.get("+")
            self._simple_insert(r.text, one_step=True)
        elif k == "\x01":
            self.act("edit.select_all")
        elif k == "\x1b":
            self.simple_selecting = False
        elif k == "\x06":
            yield from self._simple_find()
        elif k == "\x12":
            yield from self._simple_replace()
        elif k == "\x07":
            yield from self._simple_goto()
        elif k == "<F1>":
            self.requests.append("help.overview")
        # other keys: nothing

    # -- typing -----------------------------------------------------------------------------------
    def _simple_type(self, ch: str) -> None:
        tree = self.undotree()
        if not getattr(self, "_simple_run", False):
            tree.begin(self.cursor)
            self._simple_run = True
        if self.simple_selecting:
            self._simple_delete_selection()
        p = self.cursor
        if ch == "\n" and self.options.autoindent:
            line = self.lines[p.line]
            ch = "\n" + line[:min(first_nonblank(line), p.col)]
        if ch == "\t" and self.options.expandtab:
            sw = self.options.softtabstop or self.options.shiftwidth or self.options.tabstop
            vc = M.screen_col(self.lines[p.line], p.col, self.options.tabstop)
            ch = " " * (sw - vc % sw)
        c = self.buf.replace(p, p, ch)
        self.cursor = c.new_end
        self._update_want()

    def _simple_break(self) -> None:
        """End a typing run: the next typing is a new undo step."""
        if getattr(self, "_simple_run", False):
            self._simple_run = False
            tree = self.undotree()
            while tree.recording:
                tree.end()

    def _simple_insert(self, text: str, one_step: bool = True) -> None:
        self._simple_break()
        if not text:
            return
        with self.undo_block():
            if self.simple_selecting:
                self._simple_delete_selection()
            p = self.cursor
            c = self.buf.replace(p, p, text)
            self.cursor = c.new_end
        self._update_want()

    def _simple_selection(self) -> tuple[Pos, Pos] | None:
        if not self.simple_selecting or self.visual_start == self.cursor:
            return None
        a, b = self.visual_start, self.cursor
        return (a, b) if a <= b else (b, a)

    def _simple_delete_selection(self) -> str:
        sel = self._simple_selection()
        self.simple_selecting = False
        if sel is None:
            return ""
        a, b = sel
        text = self.buf.text(a, b)
        self.buf.replace(a, b, "")
        self.cursor = a
        return text

    def _simple_delete(self, back: bool) -> None:
        with self.undo_block():
            if self._simple_selection() is not None:
                self._simple_delete_selection()
                return
            self.simple_selecting = False
            p = self.cursor
            line = self.lines[p.line]
            if back:
                if p.col > 0:
                    a = Pos(p.line, prev_col(line, p.col))
                elif p.line > 0:
                    a = Pos(p.line - 1, len(self.lines[p.line - 1]))
                else:
                    return
                self.buf.replace(a, p, "")
                self.cursor = a
            else:
                if p.col < len(line):
                    b = Pos(p.line, next_col(line, p.col))
                elif p.line < len(self.lines) - 1:
                    b = Pos(p.line + 1, 0)
                else:
                    return
                self.buf.replace(p, b, "")
        self._update_want()

    def _simple_copy(self, cut: bool) -> None:
        sel = self._simple_selection()
        if sel is None:
            # nothing selected: the whole line, as many editors do
            ln = self.cursor.line
            text = self.lines[ln] + "\n"
            self.registers.set("+", text, "V")
            self.registers.set('"', text, "V") if False else None
            if cut:
                with self.undo_block():
                    self.buf.delete_lines(ln, ln)
                    self.cursor = Pos(min(ln, len(self.lines) - 1), 0)
            return
        a, b = sel
        text = self.buf.text(a, b)
        self.registers.set("+", text, "v")
        if cut:
            with self.undo_block():
                self._simple_delete_selection()
        self._update_want()

    def _simple_undo(self, redo: bool) -> None:
        self._simple_break()
        self.simple_selecting = False
        tree = self.undotree()
        p = tree.redo() if redo else tree.undo()
        if p is None:
            self.msg("Already at newest change" if redo else "Already at oldest change")
            return
        self.cursor = p

    # -- moving -----------------------------------------------------------------------------------
    def _simple_move(self, k: str) -> None:
        p = self.cursor
        lines = self.lines
        line = lines[p.line]
        ts = self.options.tabstop
        vertical = False
        if k == "<Left>":
            if p.col > 0:
                p = Pos(p.line, prev_col(line, p.col))
            elif p.line > 0:
                p = Pos(p.line - 1, len(lines[p.line - 1]))
        elif k == "<Right>":
            if p.col < len(line):
                p = Pos(p.line, next_col(line, p.col))
            elif p.line < len(lines) - 1:
                p = Pos(p.line + 1, 0)
        elif k in ("<Up>", "<Down>", "<PageUp>", "<PageDown>"):
            step = max(self.win.height - 1, 1) if "Page" in k else 1
            ln = p.line + (-step if k in ("<Up>", "<PageUp>") else step)
            ln = min(max(ln, 0), len(lines) - 1)
            want = self.win.curswant
            other = lines[ln]
            c = M.col_for_want(other, want, ts)
            if want >= M.screen_col(other, len(other), ts):
                c = len(other)
            p = Pos(ln, c)
            vertical = True
            if "Page" in k:
                self.win.top = min(max(self.win.top + (ln - self.cursor.line), 0), len(lines) - 1)
        elif k == "<Home>":
            fnb = first_nonblank(line)
            p = Pos(p.line, 0 if p.col == fnb else fnb)
        elif k == "<End>":
            p = Pos(p.line, len(line))
        elif k == "<C-Home>":
            p = Pos(0, 0)
        elif k == "<C-End>":
            p = Pos(len(lines) - 1, len(lines[-1]))
        elif k == "<C-Left>":
            q = M.word_back(lines, p, 1, False, self.options.iskeyword)
            p = q if q is not None else Pos(0, 0)
        elif k == "<C-Right>":
            q, _ok = M.word_forward(lines, p, 1, False, self.options.iskeyword)
            p = q
        self.cursor = p
        if not vertical:
            self._update_want()

    # -- prompts ----------------------------------------------------------------------------------
    def _simple_find(self, text: str | None = None):
        from py_vim.keys.actions import t
        if text is None:
            self.msg(t("prompt.find", "Find:"))
            text = yield from self._read_cmdline("/")
            self.mode = "simple"
            if text is None:
                return
        if not text:
            text = getattr(self, "_simple_last_find", "")
            if not text:
                return
        self._simple_last_find = text
        rx = re.compile(re.escape(text), re.IGNORECASE if text.islower() else 0)
        start = self.cursor
        try:
            ms, me, wrapped = S.find(self.lines, rx, start, True, 1, True)
        except S.SearchError:
            self.msg(t("msg.not_found", "Not found: {text}", text=text), "error")
            return
        self.visual_start = ms
        self.cursor = me
        self.simple_selecting = True
        if wrapped:
            self.msg(t("msg.wrapped", "Search wrapped to the top"), "warning")

    def _simple_replace(self):
        from py_vim.keys.actions import t
        self.msg(t("prompt.replace_find", "Replace, find:"))
        old = yield from self._read_cmdline("/")
        self.mode = "simple"
        if not old:
            return
        self.msg(t("prompt.replace_with", "Replace with:"))
        new = yield from self._read_cmdline("/")
        self.mode = "simple"
        if new is None:
            return
        rx = re.compile(re.escape(old))
        n = 0
        with self.undo_block():
            for ln, s in enumerate(self.lines):
                if old in s:
                    t2, k = rx.subn(lambda m: new, s)
                    n += k
                    self.buf.set_line(ln, t2) if "\n" not in new else \
                        self.buf.replace(Pos(ln, 0), Pos(ln, len(s)), t2)
        self.simple_selecting = False
        self.cursor = self.buf.clamp(self.cursor)
        self.msg(t("msg.replaced", "{n} replaced", n=n))

    def _simple_goto(self):
        from py_vim.keys.actions import t
        self.msg(t("prompt.goto", "Go to line:"))
        text = yield from self._read_cmdline(":")
        self.mode = "simple"
        if not text:
            return
        m = re.match(r"\s*(\d+)(?:[:,]\s*(\d+))?\s*$", text)
        if not m:
            self.msg(t("msg.bad_line", "Not a line number: {text}", text=text), "error")
            return
        ln = min(max(int(m.group(1)) - 1, 0), len(self.lines) - 1)
        col = int(m.group(2)) - 1 if m.group(2) else 0
        self.simple_selecting = False
        self.cursor = Pos(ln, min(max(col, 0), len(self.lines[ln])))
        self._update_want()
