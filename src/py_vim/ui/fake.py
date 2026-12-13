"""A stand-in Editor that keeps to docs/interfaces.v1.md §2-§3, so the UI is drawn, driven and
tested before the engine lands. It is not an editor: a few Vim keys (hjkl and the arrows, i a o
A I, Esc, x, dd, gg G 0 $, typing, Backspace, Enter, `:w` `:q` `:q!` `:wq`), the Simple mode's
arrows and typing, and the named actions the UI calls. The real Editor replaces it as soon as
`py_vim.ui.app.make_editor` finds the engine.

What the UI reads beyond the frozen §3 (proposed to the RM, 2026-12-13; the real Editor may name
them differently and app.py adapts):
- `requests: list[str]`: what the editor asks of the UI, drained each step: "app.quit",
  "app.suspend", "help.overview", "help.about", "menu.open".
- `act("edit.paste_text", text=...)`: a bracketed paste, inserted as text, no auto-indent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from py_vim.ui.i18n import t


@dataclass(slots=True, frozen=True, order=True)
class Pos:
    line: int
    col: int


@dataclass(slots=True, frozen=True)
class Change:
    start: Pos
    old_end: Pos
    new_end: Pos
    old_text: str
    text: str


@dataclass(slots=True)
class Message:
    text: str
    kind: str = "info"           # info | error | warning


class Buffer:
    def __init__(self, lines: list[str] | None = None, path: str | None = None):
        self.lines: list[str] = lines if lines else [""]
        self.path = path
        self.encoding = "utf-8"
        self.bom = False
        self.eol = "\n"
        self.modified = False
        self.changedtick = 1
        self.listeners: list[Callable[[Change], None]] = []

    def _text(self, a: Pos, b: Pos) -> str:
        if a.line == b.line:
            return self.lines[a.line][a.col:b.col]
        parts = [self.lines[a.line][a.col:]] + self.lines[a.line + 1:b.line] + [self.lines[b.line][:b.col]]
        return "\n".join(parts)

    def replace(self, start: Pos, end: Pos, text: str) -> Change:
        old = self._text(start, end)
        head = self.lines[start.line][:start.col]
        tail = self.lines[end.line][end.col:]
        new = (head + text + tail).split("\n")
        self.lines[start.line:end.line + 1] = new
        last = new[-1]
        new_end = Pos(start.line + len(new) - 1, len(last) - len(tail))
        ch = Change(start, end, new_end, old, text)
        self.modified = True
        self.changedtick += 1
        for fn in self.listeners:
            fn(ch)
        return ch

    lossy = False                # read with replacement characters: never written back

    @classmethod
    def load(cls, path: str):
        """io's load (interfaces §5: every encoding, BOM and EOL kept byte for byte) when io is
        there; else a strict read of its own: UTF-8 and BOM-marked UTF-8/UTF-16 round-trip, and
        anything else is shown with replacement characters and marked lossy, so save refuses it
        (a GBK file came back as U+FFFD before, found by comp-io's mesh_check, 2026-12-13)."""
        files = _io_files()
        b = cls(None, path)
        if files is not None:                         # io's decoding, on this Buffer (comp-io's shape)
            try:
                raw = Path(path).read_bytes()
            except FileNotFoundError:
                return b
            d = files.decode(raw)
            b.lines, b.encoding, b.bom, b.eol = d.lines, d.encoding, d.bom, d.eol
            return b
        p = Path(path)
        if not p.exists():
            return b
        raw = p.read_bytes()
        for mark, enc in _BOMS:
            if raw.startswith(mark):
                b.bom, b.encoding, raw = True, enc, raw[len(mark):]
                break
        try:
            text = raw.decode(b.encoding)
        except UnicodeDecodeError:
            text, b.lossy = raw.decode(b.encoding, "replace"), True
        if "\r\n" in text:
            b.eol = "\r\n"
            text = text.replace("\r\n", "\n")
        if text.endswith("\n"):
            text = text[:-1]
        b.lines = text.split("\n")
        return b

    def save(self, path: str | None = None, force: bool = False) -> None:
        """io's encode and atomic write when io is there (its SaveError: E513 lossy, E505
        read-only); else our own, which raises SaveError("E513") rather than write a byte the
        file did not have."""
        path = path or self.path
        if not path:
            raise SaveError("E32", "No file name")
        files = _io_files()
        if files is not None:
            files.write_file(path, files.encode(self.lines, self.encoding, self.bom, self.eol), force=force)
            if self.path is None:
                self.path = path
            self.modified = False
            return
        if self.lossy:
            raise SaveError("E513", "write error, conversion failed (the file is not UTF-8; "
                                    "py-vim's io writes it back in its own encoding)")
        try:
            data = (self.eol.join(self.lines) + self.eol).encode(self.encoding)
        except UnicodeEncodeError:
            raise SaveError("E513", f"write error, conversion failed ({self.encoding})") from None
        bom = next((m for m, e in _BOMS if e == self.encoding), b"") if self.bom else b""
        Path(path).write_bytes(bom + data)
        self.path = path
        self.modified = False


_BOMS = ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"))


class SaveError(OSError):
    def __init__(self, code: str, text: str) -> None:
        super().__init__(f"{code}: {text}")
        self.code, self.text = code, text


def _io_files():
    try:
        from py_vim.io import files      # comp-io's (interfaces §5)
    except ImportError:
        return None
    return files


@dataclass(slots=True, eq=False)
class Window:
    buffer: Buffer
    cursor: Pos = Pos(0, 0)
    top: int = 0
    leftcol: int = 0
    height: int = 22
    width: int = 80


@dataclass(slots=True, eq=False)
class Tab:
    windows: list[Window]
    win: Window
    layout: object = None       # interfaces v3 §8: ("col"|"row", [children]) or a Window

    def __post_init__(self) -> None:
        if self.layout is None:
            self.layout = self.windows[0] if len(self.windows) == 1 else ("col", list(self.windows))


def _parent(node, w):
    """(the node holding w, its index there), or (None, -1) when w is the root."""
    if isinstance(node, tuple):
        for i, c in enumerate(node[1]):
            if c is w:
                return node, i
            found = _parent(c, w)
            if found[0] is not None:
                return found
    return None, -1


def _leaves(node) -> list:
    return [w for c in node[1] for w in _leaves(c)] if isinstance(node, tuple) else [node]


def tree_split(tab: Tab, w: Window, new: Window, kind: str) -> None:
    """Vim's frames: a split in its parent's direction adds a sibling (above / left of w),
    else w becomes a new node of that kind."""
    par, i = _parent(tab.layout, w)
    if par is not None and par[0] == kind:
        par[1].insert(i, new)
    elif par is not None:
        par[1][i] = (kind, [new, w])
    else:
        tab.layout = (kind, [new, w])
    tab.windows = _leaves(tab.layout)


def tree_close(tab: Tab, w: Window) -> None:
    par, i = _parent(tab.layout, w)
    if par is None:
        return
    del par[1][i]
    if len(par[1]) == 1:                       # a node of one: its child takes its place
        gp, j = _parent(tab.layout, par)
        if gp is None:
            tab.layout = par[1][0]
        else:
            gp[1][j] = par[1][0]
    tab.windows = _leaves(tab.layout)


class Options(dict):
    """`:set` values by Vim's names; read as attributes or as a mapping."""

    def __getattr__(self, name: str):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name: str, value) -> None:
        self[name] = value


DEFAULTS = {"number": False, "relativenumber": False, "wrap": True, "tabstop": 8,
            "list": False, "scrolloff": 0, "ruler": True, "showcmd": True}


@dataclass(slots=True)
class Registers:
    regs: dict[str, tuple[str, str]] = field(default_factory=dict)


class FakeEditor:
    def __init__(self, buffers: list[Buffer] | None = None, *, simple: bool = False):
        bufs = buffers or [Buffer()]
        w = Window(bufs[0])
        self.buffers = bufs
        self.tabs = [Tab([w], w)]
        self.tab = self.tabs[0]
        self.win = w
        self.mode = "simple" if simple else "normal"
        self.cmdline: str | None = None
        self.cmdline_cursor = 0
        self.showcmd = ""
        self.messages: list[Message] = []
        self.visual: tuple[Pos, Pos] | None = None
        self.options = Options(DEFAULTS)
        self.registers = Registers()
        self.requests: list[str] = []
        self.resize_wish = None                 # interfaces v3 §8, with the "win.resize" request
        self._ctrl_w = False
        self.fake = True

    # -- helpers ---------------------------------------------------------------------------
    @property
    def buf(self) -> Buffer:
        return self.win.buffer

    def _move(self, line: int, col: int, *, past_end: bool | None = None) -> None:
        b = self.buf
        line = max(0, min(line, len(b.lines) - 1))
        n = len(b.lines[line])
        if past_end is None:
            past_end = self.mode in ("insert", "replace", "simple")
        col = max(0, min(col, n if past_end else max(n - 1, 0)))
        self.win.cursor = Pos(line, col)

    def _insert(self, text: str) -> None:
        c = self.win.cursor
        ch = self.buf.replace(c, c, text)
        self.win.cursor = ch.new_end

    def _msg(self, text: str, kind: str = "info") -> None:
        self.messages.append(Message(text, kind))

    # -- §3 --------------------------------------------------------------------------------
    def feed(self, tokens: list[str]) -> None:
        for tok in tokens:
            self._key(tok)

    def _key(self, k: str) -> None:
        self._key1(k)
        if self.visual is not None and self.mode.startswith("visual"):
            self.visual = (self.visual[0], self.win.cursor)

    def _key1(self, k: str) -> None:
        if self.cmdline is not None:
            return self._cmd_key(k)
        c, b = self.win.cursor, self.buf
        move = {"<Left>": (0, -1), "<Right>": (0, 1), "<Up>": (-1, 0), "<Down>": (1, 0)}
        if k == "\x1a" and self.mode != "simple":
            return self.requests.append("app.suspend")      # interfaces v2 §7
        if self._ctrl_w:                                    # Ctrl-W <key>: the windows
            self._ctrl_w = False
            return self._wincmd(k)
        if k == "\x17" and self.mode not in ("insert", "simple", "replace"):
            self._ctrl_w = True
            return
        if self.mode in ("insert", "simple", "replace"):
            if k in move:
                dy, dx = move[k]
                return self._move(c.line + dy, c.col + dx)
            if k == "\x1b" and self.mode != "simple":
                self.mode = "normal"
                return self._move(c.line, c.col - 1, past_end=False)
            if k == "\x03" and self.mode != "simple":
                self.mode = "normal"
                return self._move(c.line, c.col - 1, past_end=False)
            if k == "\r":
                return self._insert("\n")
            if k in ("\x08", "\x7f"):
                if c.col:
                    b.replace(Pos(c.line, c.col - 1), c, "")
                    self.win.cursor = Pos(c.line, c.col - 1)
                elif c.line:
                    n = len(b.lines[c.line - 1])
                    b.replace(Pos(c.line - 1, n), c, "")
                    self.win.cursor = Pos(c.line - 1, n)
                return
            if self.mode == "simple":
                if k == "\x13":
                    return self.act("file.save")
                if k == "\x11":
                    return self.act("file.quit")
            if k == "<Home>":
                return self._move(c.line, 0)
            if k == "<End>":
                return self._move(c.line, len(b.lines[c.line]))
            if len(k) == 1 and (k >= " " or k == "\t"):
                return self._insert(k)
            return
        # normal (and the visual modes, as normal here)
        if self.showcmd:
            seq, self.showcmd = self.showcmd + k, ""
            if seq == "dd":
                if len(b.lines) == 1:
                    b.replace(Pos(0, 0), Pos(0, len(b.lines[0])), "")
                elif c.line == len(b.lines) - 1:
                    b.replace(Pos(c.line - 1, len(b.lines[c.line - 1])), Pos(c.line, len(b.lines[c.line])), "")
                else:
                    b.replace(Pos(c.line, 0), Pos(c.line + 1, 0), "")
                return self._move(c.line, 0)
            if seq == "gg":
                return self._move(0, 0)
            return
        hjkl = {"h": "<Left>", "l": "<Right>", "k": "<Up>", "j": "<Down>", "\x08": "<Left>", " ": "<Right>"}
        k = hjkl.get(k, k)
        if k in move:
            dy, dx = move[k]
            return self._move(c.line + dy, c.col + dx)
        if k == "i":
            self.mode = "insert"
        elif k == "a":
            self.mode = "insert"
            self._move(c.line, c.col + (1 if b.lines[c.line] else 0))
        elif k == "A":
            self.mode = "insert"
            self._move(c.line, len(b.lines[c.line]))
        elif k == "I":
            self.mode = "insert"
            self._move(c.line, len(b.lines[c.line]) - len(b.lines[c.line].lstrip()))
        elif k == "o":
            self.mode = "insert"
            b.replace(Pos(c.line, len(b.lines[c.line])), Pos(c.line, len(b.lines[c.line])), "\n")
            self._move(c.line + 1, 0)
        elif k == "x" and b.lines[c.line]:
            b.replace(c, Pos(c.line, c.col + 1), "")
            self._move(c.line, c.col)
        elif k in ("d", "g"):
            self.showcmd = k
        elif k == "G":
            self._move(len(b.lines) - 1, 0)
        elif k in ("0", "<Home>"):
            self._move(c.line, 0)
        elif k in ("$", "<End>"):
            self._move(c.line, len(b.lines[c.line]))
        elif k == "v":
            self.mode, self.visual = "visual", (c, c)
        elif k == "V":
            self.mode, self.visual = "visual_line", (c, c)
        elif k == "\x1b" and self.mode.startswith("visual"):
            self.mode, self.visual = "normal", None
        elif k == ":":
            self.cmdline, self.cmdline_cursor = ":", 1
        elif k == "\x03":
            self._msg(t("msg.ctrl_c"))

    def _cmd_key(self, k: str) -> None:
        line = self.cmdline or ""
        if k in ("\x1b", "\x03"):
            self.cmdline = None
        elif k == "\r":
            self.cmdline = None
            self._ex(line[1:])
        elif k in ("\x08", "\x7f"):
            if len(line) <= 1:
                self.cmdline = None
            else:
                self.cmdline = line[:-1]
                self.cmdline_cursor = len(self.cmdline)
        elif len(k) == 1 and k >= " ":
            self.cmdline = line + k
            self.cmdline_cursor = len(self.cmdline)

    # -- windows and tabs (the engine's model, interfaces v3 §8) ------------------------------
    def focus(self, win: Window) -> None:
        for tab in self.tabs:
            if win in tab.windows:
                self.tab, tab.win, self.win = tab, win, win
                return

    def split(self, vertical: bool = False) -> Window:
        cur = self.win
        w = Window(cur.buffer, cur.cursor, cur.top, cur.leftcol)
        tree_split(self.tab, cur, w, "row" if vertical else "col")
        self.focus(w)
        return w

    def close(self) -> bool:
        """Close the current window (the tab when it is its last); False when it is the last."""
        tab = self.tab
        if len(tab.windows) > 1:
            i = tab.windows.index(self.win)
            tree_close(tab, self.win)
            self.focus(tab.windows[max(i - 1, 0)])
            return True
        if len(self.tabs) > 1:
            i = self.tabs.index(tab)
            self.tabs.remove(tab)
            t2 = self.tabs[max(i - 1, 0)]
            self.focus(t2.win)
            return True
        return False

    def tabnew(self) -> None:
        w = Window(Buffer())
        t2 = Tab([w], w)
        self.tabs.insert(self.tabs.index(self.tab) + 1, t2)
        self.focus(w)

    def _wincmd(self, k: str) -> None:
        wins = self.tab.windows
        i = wins.index(self.win)
        if k in ("w", "\x17"):
            self.focus(wins[(i + 1) % len(wins)])
        elif k == "W":
            self.focus(wins[i - 1])
        elif k in ("s", "S"):
            self.split()
        elif k == "v":
            self.split(vertical=True)
        elif k in ("c", "q"):
            self._ex("q" if k == "q" else "close")
        elif k == "o":
            self._ex("only")
        elif k in ("+", "-", "<", ">", "=", "_", "|"):
            w = self.win
            if k == "=":                                    # the engine's shape (keys/windows.py)
                self.resize_wish = (w, None)
            elif k in "+-_":
                self.resize_wish = (w, ("height", 10 ** 6 if k == "_" else w.height + (1 if k == "+" else -1)))
            else:
                self.resize_wish = (w, ("width", 10 ** 6 if k == "|" else w.width + (1 if k == ">" else -1)))
            self.requests.append("win.resize")

    def _ex(self, cmd: str) -> None:
        cmd = cmd.strip()
        if cmd in ("sp", "split", "new", "vs", "vsplit", "vnew"):
            w = self.split(vertical=cmd.startswith("v"))
            if cmd.endswith("new"):
                w.buffer, w.cursor, w.top = Buffer(), Pos(0, 0), 0
                self.buffers.append(w.buffer)
            return
        if cmd in ("tabnew", "tabe", "tabedit"):
            return self.tabnew()
        if cmd in ("tabn", "tabnext", "tabp", "tabprevious", "gt", "gT"):
            i = self.tabs.index(self.tab) + (1 if cmd in ("tabn", "tabnext", "gt") else -1)
            return self.focus(self.tabs[i % len(self.tabs)].win)
        if cmd in ("close", "clo"):
            if not self.close():
                self._msg("E444: Cannot close last window", "error")
            return
        if cmd in ("only", "on"):
            keep = self.win
            for w in list(self.tab.windows):
                if w is not keep:
                    tree_close(self.tab, w)
            return
        if cmd in ("q", "q!") and (len(self.tab.windows) > 1 or len(self.tabs) > 1) and (
                cmd == "q!" or not self.buf.modified or any(
                    w.buffer is self.buf for t2 in self.tabs for w in t2.windows if w is not self.win)):
            self.close()
            return
        if cmd in ("w", "wq", "x"):
            self.act("file.save")
            if cmd != "w" and not self.buf.modified:
                self.requests.append("app.quit")
        elif cmd in ("q", "q!", "qa", "qa!"):
            if self.buf.modified and not cmd.endswith("!"):
                self._msg("E37: No write since last change (add ! to override)", "error")
            else:
                self.requests.append("app.quit")
        elif cmd in ("help", "h"):
            self.requests.append("help.overview")
        elif cmd.startswith("set "):
            for arg in cmd[4:].split():
                if "=" in arg:
                    name, val = arg.split("=", 1)
                    self.options[name] = int(val) if val.isdigit() else val
                else:
                    short = {"nu": "number", "rnu": "relativenumber"}
                    if arg.endswith("!") or arg.startswith("inv"):
                        name = short.get(arg.rstrip("!").removeprefix("inv"), arg.rstrip("!").removeprefix("inv"))
                        self.options[name] = not self.options.get(name, False)
                    elif arg.startswith("no"):
                        self.options[short.get(arg[2:], arg[2:])] = False
                    else:
                        self.options[short.get(arg, arg)] = True
        elif cmd:
            self._msg(f"E492: Not an editor command: {cmd}", "error")

    def act(self, name: str, **kw) -> None:
        if name == "options.mode_toggle":
            self.mode = "normal" if self.mode == "simple" else "simple"
            self.visual = None
        elif name == "file.save":
            b = self.buf
            if not b.path:
                return self._msg(t("msg.no_name"), "error")
            try:
                b.save()
            except OSError as e:                     # io's SaveError and ours: E513, E505 …
                code, text = getattr(e, "code", ""), getattr(e, "text", str(e))
                return self._msg(f"{code}: {text}" if code else text, "error")
            self._msg(t("msg.saved", name=b.path, lines=len(b.lines)))
        elif name == "file.quit":
            if self.buf.modified:
                self._msg("E37: No write since last change (add ! to override)", "error")
            else:
                self.requests.append("app.quit")
        elif name == "edit.paste_text":
            text = kw.get("text", "").replace("\r\n", "\n").replace("\r", "\n")
            if self.mode == "normal":                   # like "*p: after the cursor
                c = self.win.cursor
                self.mode = "insert"
                self._move(c.line, c.col + (1 if self.buf.lines[c.line] else 0))
                self._insert(text)
                self.mode = "normal"
                c = self.win.cursor
                self._move(c.line, c.col - 1)
            else:
                self._insert(text)
        elif name == "search.goto_line":
            self._move(int(kw.get("line", 1)) - 1, 0)
        elif name in ("help.overview", "help.about", "app.suspend"):
            self.requests.append(name)
        elif name == "edit.select_all":
            b = self.buf
            self.mode, self.visual = "visual_line", (Pos(0, 0), Pos(len(b.lines) - 1, 0))
            self.win.cursor = Pos(len(b.lines) - 1, 0)
        elif name == "tab.select":
            i = int(kw["index"])
            if 0 <= i < len(self.tabs):
                self.focus(self.tabs[i].win)
            return
        if name.startswith("mouse.") and kw.get("win") is not None and kw["win"] is not self.win:
            if self.mode.startswith("visual"):
                self.mode, self.visual = "normal", None
            self.focus(kw["win"])
        if name == "mouse.click":
            if self.mode.startswith("visual"):
                self.mode, self.visual = "normal", None
            p = kw["pos"]
            self._move(p.line, p.col)
        elif name == "mouse.drag":
            p = kw["pos"]
            if not self.mode.startswith("visual"):
                self.mode, self.visual = "visual", (self.win.cursor, self.win.cursor)
            self._move(p.line, p.col, past_end=False)
            self.visual = (self.visual[0], self.win.cursor)
        elif name in ("mouse.select_word", "mouse.select_line"):
            p = kw["pos"]
            line = self.buf.lines[p.line]
            if name == "mouse.select_line":
                self.mode, self.visual = "visual_line", (Pos(p.line, 0), Pos(p.line, 0))
                self.win.cursor = Pos(p.line, 0)
                return
            a = b_ = min(p.col, max(len(line) - 1, 0))
            word = (lambda ch: ch.isalnum() or ch == "_") if line[a:a + 1].isalnum() or line[a:a + 1] == "_" \
                else (lambda ch: not ch.isspace() and not (ch.isalnum() or ch == "_"))
            while a > 0 and word(line[a - 1]):
                a -= 1
            while b_ + 1 < len(line) and word(line[b_ + 1]):
                b_ += 1
            self.mode, self.visual = "visual", (Pos(p.line, a), Pos(p.line, b_))
            self.win.cursor = Pos(p.line, b_)
        # other actions: not in the stand-in
