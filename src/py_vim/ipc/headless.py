"""A py-vim with no terminal, served on its IPC channel: for the mesh over ssh and the tests.
Owner: comp-io.

`make_app(cols, rows, arg)` gives ui's headless App when it is there
(`py_vim.ui.app.headless(Args(screen=..., files=[...]))`), else io's MiniApp: the same surface as
ui's App for the IPC (screen, timings, editor, feed_keys, handle, state.quit, step), over a
MiniEditor that knows just enough Vim for io's own checks (move, insert, x, dd, o, :w :q :e!).
MiniEditor is a stand-in, not the engine: it goes when engine's Editor and ui's App land.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from py_vim.io import files
from py_vim.term.input import Resize
from py_vim.term.screen import Screen


@dataclass
class Message:
    text: str
    kind: str = "info"


@dataclass
class Window:
    buffer: object
    cursor: tuple = (0, 0)
    top: int = 0
    leftcol: int = 0
    height: int = 22
    width: int = 80


@dataclass
class Tab:
    windows: list = field(default_factory=list)


class MiniEditor:
    """Enough Vim to open, edit, save and quit a file through the IPC (see the module doc)."""

    def __init__(self, path: str | None = None) -> None:
        buf = files.load(path) if path else files._make_buffer([""])
        self.win = Window(buf)
        self.tab = Tab([self.win])
        self.tabs = [self.tab]
        self.mode = "normal"
        self.cmdline: str | None = None
        self.cmdline_cursor = 0
        self.showcmd = ""
        self.messages: list[Message] = []
        self.requests: list[str] = []            # interfaces v2 §7: "app.quit" for the UI
        if path:
            self._info(self._file_info())

    # -- helpers -----------------------------------------------------------------------------
    @property
    def buf(self):
        return self.win.buffer

    def _pos(self, line: int, col: int):
        from py_vim.io._minibuf import Pos
        return Pos(line, col)

    def _info(self, text: str) -> None:
        self.messages.append(Message(text))

    def _error(self, text: str) -> None:
        self.messages.append(Message(text, "error"))

    def _file_info(self) -> str:
        b = self.buf
        exists = b.path and os.path.exists(b.path)
        extra = "" if exists else " [New]"
        fmt = " [dos]" if b.eol == "\r\n" else ""
        enc = "" if b.encoding == "utf-8" and not b.bom else f" [{b.encoding}{'+bom' if b.bom else ''}]"
        return f'"{b.path}"{extra}{enc}{fmt} {len(b.lines)}L'

    def _clamp(self, line: int, col: int, insert: bool = False) -> None:
        lines = self.buf.lines
        line = max(0, min(line, len(lines) - 1))
        n = len(lines[line])
        col = max(0, min(col, n if insert else max(n - 1, 0)))
        self.win.cursor = (line, col)

    # -- the FROZEN surface -----------------------------------------------------------------
    def act(self, name: str, **kw) -> None:
        if name == "file.save":
            self._ex("w")
        elif name == "file.quit":
            self._ex("q")
        else:
            self._error(f"E492: not in the stand-in editor: {name}")

    def feed(self, tokens: list[str]) -> None:
        for t in tokens:
            if self.mode == "insert":
                self._insert(t)
            elif self.mode == "cmdline":
                self._cmd(t)
            else:
                self._normal(t)

    # -- modes -------------------------------------------------------------------------------
    def _normal(self, t: str) -> None:
        line, col = self.win.cursor
        pending, self.showcmd = self.showcmd, ""
        b = self.buf
        if pending == "d":
            if t == "d":
                if len(b.lines) == 1:
                    b.replace(self._pos(0, 0), self._pos(0, len(b.lines[0])), "")
                elif line == len(b.lines) - 1:
                    b.replace(self._pos(line - 1, len(b.lines[line - 1])),
                              self._pos(line, len(b.lines[line])), "")
                    line -= 1
                else:
                    b.replace(self._pos(line, 0), self._pos(line + 1, 0), "")
                self._clamp(line, 0)
            return
        if pending == "g":
            if t == "g":
                self._clamp(0, 0)
            return
        if t in ("h", "<Left>"):
            self._clamp(line, col - 1)
        elif t in ("l", "<Right>"):
            self._clamp(line, col + 1)
        elif t in ("j", "<Down>"):
            self._clamp(line + 1, col)
        elif t in ("k", "<Up>"):
            self._clamp(line - 1, col)
        elif t == "0":
            self._clamp(line, 0)
        elif t == "$":
            self._clamp(line, len(b.lines[line]))
        elif t == "G":
            self._clamp(len(b.lines) - 1, 0)
        elif t in ("d", "g"):
            self.showcmd = t
        elif t == "x":
            if b.lines[line]:
                b.replace(self._pos(line, col), self._pos(line, col + 1), "")
                self._clamp(line, col)
        elif t in ("i", "a", "A", "I", "o", "O"):
            if t == "a":
                col = min(col + 1, len(b.lines[line]))
            elif t == "A":
                col = len(b.lines[line])
            elif t == "I":
                col = len(b.lines[line]) - len(b.lines[line].lstrip())
            elif t == "o":
                b.replace(self._pos(line, len(b.lines[line])),
                          self._pos(line, len(b.lines[line])), "\n")
                line, col = line + 1, 0
            elif t == "O":
                b.replace(self._pos(line, 0), self._pos(line, 0), "\n")
                col = 0
            self.mode = "insert"
            self.win.cursor = (line, col)
        elif t == ":":
            self.mode, self.cmdline, self.cmdline_cursor = "cmdline", ":", 1

    def _insert(self, t: str) -> None:
        line, col = self.win.cursor
        b = self.buf
        if t == "\x1b":
            self.mode = "normal"
            self._clamp(line, col - 1)
        elif t in ("\r", "\n"):
            b.replace(self._pos(line, col), self._pos(line, col), "\n")
            self.win.cursor = (line + 1, 0)
        elif t in ("\x08", "\x7f"):
            if col > 0:
                b.replace(self._pos(line, col - 1), self._pos(line, col), "")
                self.win.cursor = (line, col - 1)
            elif line > 0:
                n = len(b.lines[line - 1])
                b.replace(self._pos(line - 1, n), self._pos(line, 0), "")
                self.win.cursor = (line - 1, n)
        elif len(t) == 1 and (t.isprintable() or t == "\t"):
            b.replace(self._pos(line, col), self._pos(line, col), t)
            self.win.cursor = (line, col + 1)

    def _cmd(self, t: str) -> None:
        if t == "\x1b":
            self.mode, self.cmdline = "normal", None
        elif t in ("\r", "\n"):
            line, self.mode, self.cmdline = (self.cmdline or ":")[1:], "normal", None
            self._ex(line)
        elif t in ("\x08", "\x7f"):
            if (self.cmdline or ":") == ":":
                self.mode, self.cmdline = "normal", None
            else:
                self.cmdline = self.cmdline[:-1]
        elif len(t) == 1 and t.isprintable():
            self.cmdline = (self.cmdline or ":") + t
        self.cmdline_cursor = len(self.cmdline or "")

    def _ex(self, line: str) -> None:
        cmd, _, arg = line.strip().partition(" ")
        arg = arg.strip()
        bang = cmd.endswith("!")
        cmd = cmd.rstrip("!")
        try:
            if cmd in ("w", "write", "wq", "x"):
                if cmd == "x" and not self.buf.modified and self.buf.path \
                        and os.path.exists(self.buf.path):
                    self.requests.append("app.quit")
                    return
                files.save(self.buf, arg or None, force=bang)
                st = os.stat(arg or self.buf.path)
                self._info(f'"{arg or self.buf.path}" {len(self.buf.lines)}L, {st.st_size}B '
                           "written")
                if cmd in ("wq", "x"):
                    self.requests.append("app.quit")
            elif cmd in ("q", "quit"):
                if self.buf.modified and not bang:
                    self._error("E37: No write since last change (add ! to override)")
                else:
                    self.requests.append("app.quit")
            elif cmd in ("e", "edit") and bang and not arg:
                path = self.buf.path
                self.win.buffer = files.load(path)
                self._clamp(*self.win.cursor)
                self._info(self._file_info())
            else:
                self._error(f"E492: Not an editor command: {line.strip()}")
        except files.SaveError as e:
            self._error(str(e))
        except OSError as e:
            self._error(f"E212: Can't open file for writing: {e}")


@dataclass
class Timings:
    frames: int = 0
    draw_ms: float = 0.0
    keys: int = 0

    def as_dict(self) -> dict:
        return {"frames": self.frames, "draw_ms": round(self.draw_ms, 3), "keys": self.keys,
                "app": "io-headless"}


@dataclass
class State:
    quit: bool = False


class MiniApp:
    """ui's App surface for the IPC, drawing the MiniEditor as plain text."""

    def __init__(self, editor, cols: int = 80, rows: int = 24) -> None:
        self.editor = editor
        self.screen = Screen(cols, rows)
        self.timings = Timings()
        self.state = State()
        self.out_of_band: list[str] = []
        self.dirty = True

    def feed_keys(self, notation: str) -> None:
        from py_vim.keys.notation import parse
        toks = parse(notation)
        self.timings.keys += len(toks)
        self.editor.feed(toks)
        self.dirty = True

    def handle(self, ev) -> None:
        if isinstance(ev, Resize):
            self.screen = Screen(ev.cols, ev.rows)
            self.dirty = True

    def step(self, timeout: float = 0) -> None:
        reqs = getattr(self.editor, "requests", [])
        if "app.quit" in reqs:
            self.state.quit = True
        reqs.clear()
        if not self.dirty:
            return
        t0 = time.perf_counter()
        self.draw()
        self.out_of_band.clear()                 # headless: nowhere to send them
        self.timings.draw_ms = (time.perf_counter() - t0) * 1000
        self.timings.frames += 1
        self.dirty = False

    def draw(self) -> None:
        s, ed = self.screen, self.editor
        win = ed.win
        s.clear()
        h = max(1, s.rows - 2)
        win.height, win.width = h, s.cols
        line, col = win.cursor
        if line < win.top:
            win.top = line
        elif line >= win.top + h:
            win.top = line - h + 1
        lines = win.buffer.lines
        for y in range(h):
            n = win.top + y
            s.put(0, y, lines[n] if n < len(lines) else "~")
        b = win.buffer
        name = b.path or "[No Name]"
        status = (f"{name}{' [+]' if b.modified else ''}  {ed.mode.upper()}  "
                  f"Ln {line + 1}, Col {col + 1}  {b.encoding.upper()}{' BOM' if b.bom else ''}  "
                  f"{'CRLF' if b.eol == chr(13) + chr(10) else 'LF'}")
        s.put(0, s.rows - 2, status)
        if ed.cmdline is not None:
            s.put(0, s.rows - 1, ed.cmdline)
        elif ed.messages:
            s.put(0, s.rows - 1, ed.messages[-1].text)


def make_app(cols: int, rows: int, arg: str | None = None):
    """ui's headless App when it is there, else io's MiniApp over a MiniEditor. ``arg`` is a
    command-line file argument, `file:line[:col]` allowed."""
    try:
        from py_vim.ui.app import Args, headless
    except ImportError:
        pass
    else:
        return headless(Args(screen=f"{cols}x{rows}", files=[arg] if arg else []))
    from py_vim.io import location
    path, line, col = location.parse(arg) if arg else (None, None, None)
    ed = MiniEditor(path)
    if line is not None:
        ed._clamp(line - 1, (col or 1) - 1)
    return MiniApp(ed, cols, rows)
