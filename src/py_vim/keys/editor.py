"""The Editor (docs/interfaces.v1.md §3): windows over buffers, the mode machine, registers,
marks, ``.``, macros. The UI and io drive it with ``feed(tokens)`` and ``act(name)``.

How keys flow: ``feed`` puts tokens on the typeahead (marked "typed"); macros (``@a``) and
``.`` put theirs in front (not typed). One loop takes tokens off the typeahead and sends each
into the *machine*, a generator that reads keys with ``yield`` and runs one command after the
other (normal.py, insert.py). A failing command (Vim's beep) throws away the typeahead that
was not typed, which is what stops a macro at its first failure (``9@a``).

``Editor.normal(keys)`` runs keys in a machine of their own and ends what they leave
unfinished, as ``:normal`` does (ex calls it).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import NamedTuple

from py_vim.core.buffer import Buffer, Pos
from py_vim.core.marks import Marks
from py_vim.core.registers import Registers
from py_vim.core.undo import UndoTree
from py_vim.keys.commands import CommandsMixin
from py_vim.keys.insert import InsertMixin
from py_vim.keys.normal import NormalMixin
from py_vim.keys.options import Options
from py_vim.keys import notation


class EditorError(Exception):
    """A failed command: Vim's beep, with a message when it has one (``E486: ...``)."""

    def __init__(self, text: str = "", code: str = ""):
        super().__init__(text)
        self.text = text
        self.code = code


class Message(NamedTuple):
    text: str
    kind: str = "info"          # info | error | warning


@dataclass(eq=False)
class Window:
    buffer: Buffer
    cursor: Pos = Pos(0, 0)
    top: int = 0
    leftcol: int = 0
    height: int = 24
    width: int = 80
    curswant: float = 0          # the wanted screen column (inf: the end of the line)
    jumps: list[Pos] = field(default_factory=list)


@dataclass(eq=False)
class Tab:
    windows: list[Window]
    win: Window


@dataclass(slots=True)
class Dot:
    """What ``.`` repeats: the command's keys with its count taken out."""
    keys: list[str]
    count: int                   # 0: none was given
    reg: str | None = None


class Editor(NormalMixin, CommandsMixin, InsertMixin):
    def __init__(self, buffer: Buffer | None = None, options: Options | None = None) -> None:
        buf = buffer if buffer is not None else Buffer([""])
        self.options = options or Options()
        self.registers = Registers()
        self.buffers: list[Buffer] = []
        self._undo: dict[int, UndoTree] = {}
        self._marks: dict[int, Marks] = {}
        self.global_marks: dict[str, tuple[Buffer, Pos]] = {}
        self.vars: dict[str, str] = {"mapleader": "\\"}
        self._add_buffer(buf)
        win = Window(buf)
        self.tabs: list[Tab] = [Tab([win], win)]
        self.tab = self.tabs[0]
        self.mode = "normal"
        self.cmdline: str | None = None
        self.cmdline_cursor = 0
        self.cmdline_kind = ""             # ":" "/" "?"
        self.showcmd = ""
        self.messages: list[Message] = []
        self.visual_mode: str | None = None    # "v" "V" "\x16"
        self.visual_start = Pos(0, 0)
        self.last_visual: tuple[str, Pos, Pos, float] | None = None
        self.history: dict[str, list[str]] = {":": [], "/": []}
        self.bells = 0
        # search and f/t state
        self.last_pattern: str | None = None
        self.last_offset = ""
        self.last_dir_forward = True
        self.last_find: tuple[str, bool, bool] | None = None   # (char, forward, till)
        self.last_sub_line: str | None = None
        # repeat, macros
        self.dot: Dot | None = None
        self.recording: str | None = None
        self._rec_keys: list[str] = []
        self.last_macro: str | None = None
        self.last_insert = ""
        # the machine
        self._typeahead: deque[tuple[str, bool]] = deque()
        self._machine_gen = self._machine()
        next(self._machine_gen)
        self._running = False
        self.requests: list[str] = []      # for the UI: app.quit app.suspend help.overview ...
        self._pending = False
        self._cmd_keys: list[str] = []

    # -- buffers, windows -------------------------------------------------------------------
    def _add_buffer(self, buf: Buffer) -> None:
        if buf in self.buffers:
            return
        self.buffers.append(buf)
        tree = UndoTree(buf, self.options.undolevels)
        tree.cursor_fn = lambda b=buf: self._cursor_in(b)
        self._undo[id(buf)] = tree
        self._marks[id(buf)] = Marks(buf)

    @property
    def win(self) -> Window:
        return self.tab.win

    @win.setter
    def win(self, w: Window) -> None:
        self.tab.win = w

    @property
    def buf(self) -> Buffer:
        return self.tab.win.buffer

    @property
    def lines(self) -> list[str]:
        return self.tab.win.buffer.lines

    @property
    def cursor(self) -> Pos:
        return self.tab.win.cursor

    @cursor.setter
    def cursor(self, p: Pos) -> None:
        self.tab.win.cursor = Pos(*p)

    def _cursor_in(self, buf: Buffer) -> Pos | None:
        for tab in self.tabs:
            if tab.win.buffer is buf:
                return tab.win.cursor
            for w in tab.windows:
                if w.buffer is buf:
                    return w.cursor
        return None

    def undotree(self, buf: Buffer | None = None) -> UndoTree:
        b = buf or self.buf
        if id(b) not in self._undo:
            self._add_buffer(b)
        return self._undo[id(b)]

    def marks(self, buf: Buffer | None = None) -> Marks:
        b = buf or self.buf
        if id(b) not in self._marks:
            self._add_buffer(b)
        return self._marks[id(b)]

    def get_mark(self, name: str) -> Pos | None:
        """A mark's position in the current buffer (upper-case marks only when they point into
        it); ``'<`` and ``'>`` are the last Visual area's corners."""
        if name.isupper():
            got = self.global_marks.get(name)
            if got and got[0] is self.buf:
                return self.buf.clamp(got[1])
            return None
        if name in "`'":
            name = "'"
        return self.marks().get(name)

    def set_mark(self, name: str, p: Pos) -> None:
        if name.isupper():
            self.global_marks[name] = (self.buf, Pos(*p))
            return
        if name in "`'":
            name = "'"
        self.marks().set(name, p)

    def undo_block(self):
        """``with editor.undo_block():`` makes the buffer changes inside one undo step (a reload
        from disk, an action)."""
        ed = self

        class _Blk:
            def __enter__(self_inner):
                ed.undotree().begin(ed.cursor)

            def __exit__(self_inner, *exc):
                ed.undotree().end()
        return _Blk()

    @property
    def visual(self) -> tuple[Pos, Pos] | None:
        if self.visual_mode is None:
            return None
        return (self.visual_start, self.cursor)

    # -- messages ---------------------------------------------------------------------------
    def msg(self, text: str, kind: str = "info") -> None:
        self.messages.append(Message(text, kind))
        del self.messages[:-200]

    def error(self, text: str, code: str = "") -> EditorError:
        return EditorError(text, code)

    # -- keys in ----------------------------------------------------------------------------
    def feed(self, tokens: list[str] | str) -> None:
        """Typed keys (tokens from ``notation.parse``; a str is parsed first)."""
        if isinstance(tokens, str):
            tokens = notation.parse(tokens)
        self._typeahead.extend((t, True) for t in tokens)
        self._run()

    def stuff(self, tokens: list[str], front: bool = True) -> None:
        """Keys that were not typed (a macro, ``.``, a mapping): run before the typeahead."""
        if front:
            self._typeahead.extendleft((t, False) for t in reversed(tokens))
        else:
            self._typeahead.extend((t, False) for t in tokens)

    def _run(self) -> None:
        if self._running:
            return
        self._running = True
        try:
            while self._typeahead:
                tok, typed = self._typeahead.popleft()
                if self.recording is not None and typed:
                    self._rec_keys.append(tok)
                self._machine_gen.send(tok)
        finally:
            self._running = False

    def flush_untyped(self) -> None:
        """A failure: drop the keys a macro or ``.`` put in (Vim's flush on a beep)."""
        while self._typeahead and not self._typeahead[0][1]:
            self._typeahead.popleft()

    def normal(self, keys: list[str] | str) -> None:
        """Run keys as ``:normal`` does: in a machine of their own; whatever they leave
        unfinished is ended (an insert is left, an operator dropped)."""
        if isinstance(keys, str):
            keys = notation.parse(keys)
        saved = (self._typeahead, self._machine_gen, self._running)
        self._typeahead = deque((t, True) for t in keys)
        self._machine_gen = self._machine()
        next(self._machine_gen)
        self._running = False
        try:
            self._run()
            for _ in range(3):
                if self.mode == "normal" and not self._pending:
                    break
                self._typeahead.append(("\x1b", True))
                self._run()
        finally:
            self._typeahead, self._machine_gen, self._running = saved

    # -- the machine ------------------------------------------------------------------------
    def _machine(self):
        """Runs commands forever: each ``yield`` takes one key."""
        while True:
            try:
                yield from self._command()
            except EditorError as e:
                self._fail(e)
            except Exception as e:   # noqa: BLE001 - another area's error (ex): show it, go on
                code = getattr(e, "code", "")
                self._fail(EditorError(str(e), code))

    def _fail(self, e: EditorError) -> None:
        self.bells += 1
        if e.text:
            self.msg(e.text, "error")
        self.flush_untyped()
        self._end_command(failed=True)

    # helpers the command code uses -------------------------------------------------------------
    def _getkey(self):
        """``k = yield from self._getkey()``: the next key, recorded for ``.``."""
        k = yield
        self._cmd_keys.append(k)
        return k
