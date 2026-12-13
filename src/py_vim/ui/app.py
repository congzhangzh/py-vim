"""The app: the terminal, the Editor (interfaces §3) and the frame, one step at a time.

    py_vim.ui.app.run(argv) -> int        # main() calls it (interfaces §6)

App(editor, input, renderer, caps) needs no terminal: tests and the IPC drive it with
ScriptedInput and read App.screen, so the UI is checked headless on any machine (py-htop's way,
its app.py @ 133933a). The loop waits in input.read() until a key, the mouse, a resize or the
IPC, so it never spins; a frame is drawn only when something changed, and the renderer sends
only the cells that changed.

What the IPC (comp-io, py_vim.ipc) relies on, agreed 2026-12-13:
- app.screen.text() -> list[str]; app.timings.frames, app.timings.as_dict();
- app.editor; app.feed_keys(notation) (the same path as typed keys); app.handle(event)
  (Key, Mouse, Resize, Paste); app.state.quit stops the loop; app.step(timeout);
- app.out_of_band.append(seq): bytes that are not cells (OSC 52), written after the next frame.
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import asdict, dataclass, field

from py_vim.term.caps import MODERN, Caps
from py_vim.term.input import InputSource, Key, Mouse, Paste, Resize, ScriptedInput
from py_vim.term.screen import Screen
from py_vim.ui import i18n
from py_vim.ui.theme import Theme

DOUBLE_CLICK = 0.4      # seconds between clicks that make a double or triple click
_HOT = {"F": "file", "E": "edit", "S": "search", "V": "view", "O": "options", "H": "help"}  # Alt+letter


@dataclass(slots=True)
class State:
    quit: bool = False
    show_menu: bool = True       # the menu bar (View -> Menu bar, batch 2)
    show_motto: bool = True      # the motto in the bottom bar's blank space
    overlay: str | None = None   # "overview" "about" ("whats_new" in batch 3), None: the editor
    debug: bool = False          # the debug overlay (F12, --debug)
    syntax: bool = True          # syntax colours (Options menu)
    menu: str | None = None      # the open drop-down: file edit search view options help context
    menu_sel: int = 0            # its highlighted entry
    menu_at: tuple[int, int] = (0, 0)   # where the right-click menu opened


@dataclass(slots=True)
class Timings:
    frames: int = 0
    draw_ms: float = 0.0
    present_ms: float = 0.0
    bytes_out: int = 0
    keys: int = 0
    keys_per_s: float = 0.0
    first_frame_ms: float = 0.0  # from process start (or App()) to the first frame presented
    caps: str = ""
    _mark: tuple[float, int] = field(default=(0.0, 0), repr=False)

    def key(self, n: int = 1) -> None:
        self.keys += n
        now = time.monotonic()
        t0, k0 = self._mark
        if now - t0 >= 1.0:
            self.keys_per_s = (self.keys - k0) / (now - t0) if t0 else 0.0
            self._mark = (now, self.keys)

    def as_dict(self) -> dict:
        d = asdict(self)
        d.pop("_mark", None)
        return d


class App:
    def __init__(self, editor, input: InputSource, renderer=None, caps: Caps = MODERN, *,
                 terminal=None, theme: str = "blue"):
        self.editor, self.input, self.renderer, self.caps = editor, input, renderer, caps
        self.terminal = terminal                 # term.Terminal (suspend), None headless
        cols, rows = input.size()
        self.screen = Screen(cols, rows)
        self.state = State()
        self.theme = Theme(theme)
        self.timings = Timings(caps=caps.name)
        self.layout: dict = {}                   # where view.py drew things, for the mouse
        self.out_of_band: list[str] = []         # OSC 52 and the like, after the next frame
        self._dirty = True
        self._t0 = time.perf_counter()
        self._hl: dict[int, tuple] = {}         # id(buffer) -> (buffer, path, Highlighter | None)
        self._syntax_due = False
        self._click = (0.0, -1, -1, 0)           # the last press: time, x, y, how many in a row
        self._drag: tuple | None = None          # ("text", win) or ("thumb", win, grab row)
        # the split sizes the user chose (a drag, Ctrl-W + - < > _ |): {(window, "h"|"w"): cells};
        # a child of a split is keyed by its first window (ui/layout.py)
        self.sizes: dict[tuple, int] = {}
        self.whatsnew_check = False             # run() sets it: the box once per new version
        self.follower = None                    # io's Follower and Keeper (attach_io, in run())
        self.keeper = None
        self._io_failed = False

    # -- input ---------------------------------------------------------------------------
    def handle(self, ev) -> None:
        self._dirty = True
        if isinstance(ev, Resize):
            self.screen = Screen(ev.cols, ev.rows)
            if self.renderer is not None and hasattr(self.renderer, "invalidate"):
                self.renderer.invalidate()
        elif isinstance(ev, Key):
            self._key(ev)
        elif isinstance(ev, Paste):
            self.editor.act("edit.paste_text", text=ev.text)
        elif isinstance(ev, Mouse):
            self._mouse(ev)
        self._requests()

    def _key(self, k: Key) -> None:
        from py_vim.ui import keys
        self.timings.key()
        st = self.state
        if st.overlay is not None:
            # the overview closes with its keys only (a stray key must not lose it); About with any
            if st.overlay != "overview" or k.key in ("esc", "f1", "q", "enter", "space"):
                st.overlay = None
            return
        if st.menu is not None:
            return self._menu_key(k)
        if k.alt and not k.ctrl and len(k.key) == 1:
            target = self._banner_keys().get(k.key.lower())
            if target:                                     # the banner's buttons: Alt+K/T/C, R/D
                return self.act(target)
        if k.alt and not k.ctrl and len(k.key) == 1 and k.key.upper() in _HOT:
            return self.open_menu(_HOT[k.key.upper()])
        act = keys.ui_action(k, getattr(self.editor, "mode", "normal"))
        if act:
            return self.act(act)
        tok = keys.token(k)
        if tok is not None:
            self.editor.feed([tok])

    def feed_keys(self, notation: str) -> None:
        """Keys in Vim notation, through the same path as typed ones (the IPC's `keys`)."""
        from py_vim.keys.notation import parse
        from py_vim.ui.keys import key_of
        self._dirty = True
        toks = parse(notation)
        ui = {f"<F{n}>": a for n, a in ((1, "help.overview"), (2, "file.save"), (3, "file.open"),
                                        (7, "search.find"), (10, "menu.open"))}
        batch: list[str] = []
        for tok in toks:
            if self.state.overlay is not None or self.state.menu is not None or (
                    tok.startswith("<M-") and len(tok) == 5 and (
                        tok[3].upper() in _HOT or tok[3].lower() in self._banner_keys())):
                if batch:                                  # a menu or the overview has the keys
                    self.editor.feed(batch)
                    batch = []
                self._key(key_of(tok))
                self._requests()
                continue
            self.timings.key()
            act = ui.get(tok)
            if act:
                if batch:
                    self.editor.feed(batch)
                    batch = []
                self.act(act)
            else:
                batch.append(tok)
        if batch:
            self.editor.feed(batch)
        self._requests()

    # -- the mouse -------------------------------------------------------------------------
    def _mouse(self, m: Mouse) -> None:
        st, lay = self.state, self.layout
        if st.overlay is not None:
            if m.kind == "press":
                st.overlay = None
            return
        if st.menu is not None:
            return self._menu_mouse(m)
        if m.kind in ("wheel_up", "wheel_down"):
            for (x, y, w, h, gut, win) in lay.get("windows", []):
                if x <= m.x < x + w and y <= m.y < y + h:
                    self.scroll(win, win.top + (3 if m.kind == "wheel_down" else -3), h)
            return
        if m.kind == "release":
            d, self._drag = self._drag, None
            if d is not None and d[0] == "border" and d[2] is not None and d[2] is not self.editor.win:
                self._mouse_act("mouse.click", d[2], pos=d[2].cursor)   # a click on its title
            return
        if m.kind == "move":
            return self._drag_to(m)
        if m.kind != "press":
            return
        if m.button == 2:                                   # the right-click menu
            if self._win_at(m.x, m.y) is not None:
                hit = self.pos_at(m.x, m.y)
                if hit is not None and hit[0] is not self.editor.win:   # in another window: there
                    self._mouse_act("mouse.click", hit[0], pos=hit[1])
                st.menu, st.menu_at = "context", (m.x, m.y)
                from py_vim.ui import menus
                st.menu_sel = menus.first(menus.items(self, "context"))
            return
        if m.button != 0:
            return
        if self.state.show_menu and m.y == 0:
            for x0, x1, name in lay.get("menus", []):
                if x0 <= m.x < x1:
                    self._drag = ("menu",)                 # release over an item runs it
                    return self.open_menu(name)
            return
        for x0, x1, y, target in lay.get("buttons", []) + lay.get("status", []):
            if y == m.y and x0 <= m.x < x1:
                return self.run_target(target)
        tabs = lay.get("tabs", [])
        if tabs and m.y == self._tabline_y():
            for x0, x1, i in tabs:
                if x0 <= m.x < x1:
                    return self.act("tab.select", index=i)
            return
        title = next((win for tx, ty, tw, win in lay.get("titles", [])
                      if m.y == ty and tx <= m.x < tx + tw), None)
        for b in lay.get("borders", []):
            if (b.kind == "h" and m.y == b.y and b.x <= m.x < b.x + b.length) or (
                    b.kind == "v" and m.x == b.x and b.y <= m.y < b.y + b.length):
                self._drag = ("border", b, title)          # unmoved at release: focus the title's
                return
        for tx, ty, tw, win in lay.get("titles", []):        # a window's title: focus it
            if m.y == ty and tx <= m.x < tx + tw:
                if win is not self.editor.win:
                    self._mouse_act("mouse.click", win, pos=win.cursor)
                return
        for sx, sy, h, pos, size, win in lay.get("scrollbars", []):
            if m.x == sx and sy <= m.y < sy + h:
                return self._scrollbar_press(m.y - sy, h, pos, size, win)
        hit = self.pos_at(m.x, m.y)
        if hit is None:
            return
        win, p = hit
        t0, x0, y0, n = self._click
        now = time.monotonic()
        n = n % 3 + 1 if now - t0 < DOUBLE_CLICK and abs(m.x - x0) <= 1 and m.y == y0 else 1
        self._click = (now, m.x, m.y, n)
        self._drag = ("text", win)
        self._mouse_act(("mouse.click", "mouse.select_word", "mouse.select_line")[n - 1], win, pos=p)

    def _mouse_act(self, name: str, win, **kw) -> None:
        """A mouse action in `win` (interfaces v3 §8: win= makes it current). The window is made
        current first through the editor's own `win` setter (the engine's sets tab.win), so an
        engine that ignores win= (its actions take **kw) never moves the cursor of the wrong
        window; one whose action refuses win= gets the call without it."""
        ed = self.editor
        if win is None or win is ed.win:
            return self.act(name, **kw)
        tab = getattr(ed, "tab", None)
        if tab is not None and win in (getattr(tab, "windows", None) or ()):
            tab.win = win
        ed.win = win
        try:
            self.act(name, win=win, **kw)
        except TypeError:
            self.act(name, **kw)

    def _win_at(self, x: int, y: int):
        """(the window's left x, the window) whose text area holds the cell, or None."""
        for (wx, wy, w, h, gut, win) in self.layout.get("windows", []):
            if wx <= x < wx + w and wy <= y < wy + h:
                return wx, win
        return None

    def _tabline_y(self) -> int:
        return 1 if self.state.show_menu and self.screen.rows >= 6 else 0

    def pos_at(self, x: int, y: int, clamp_win=None):
        """(window, Pos) under a cell of the text (the gutter: the line's start; below the last
        line: the last line's end), or None. clamp_win: a drag holds to its window's rows."""
        from py_vim.ui.view import cells, opt
        rowmap = self.layout.get("rowmap", {})
        if clamp_win is not None:
            box = next(((wx, wy, wh) for (wx, wy, ww, wh, g, w) in self.layout.get("windows", [])
                        if w is clamp_win), None)
            if box is None or box[2] <= 0:
                return None
            wx, wy, wh = box
            y = min(max(y, wy), wy + wh - 1)
        else:
            at = self._win_at(x, y)
            if at is None:
                return None
            wx = at[0]
        e = rowmap.get((wx, y))
        if e is None:
            return None
        win, ln, first, last, tx, leftcol = e
        lines = win.buffer.lines
        P = type(win.cursor)
        if ln is None:
            ln = len(lines) - 1
            return win, P(ln, len(lines[ln]))
        if x < tx:
            return win, P(ln, 0)
        from py_vim.term.text import grapheme_mode
        line = lines[ln]
        _, widths, starts, _, _ = cells(line, int(opt(self.editor, "tabstop", 8)) or 8, grapheme_mode())
        target = x - tx + leftcol                            # cells into this row (nowrap: the line)
        acc, i = 0, first
        while i < last:
            if acc + widths[i] > target:
                return win, P(ln, starts[i])
            acc += widths[i]
            i += 1
        if last < len(starts):                               # past a wrapped row's end: its last cell
            return win, P(ln, starts[max(last - 1, first)])
        return win, P(ln, len(line))

    def _drag_to(self, m: Mouse) -> None:
        d = self._drag
        if d is None or m.button != 0:
            return
        if d[0] == "text":
            hit = self.pos_at(m.x, m.y, clamp_win=d[1])
            if hit is not None:
                self._mouse_act("mouse.drag", hit[0], pos=hit[1])
        elif d[0] == "border":
            from py_vim.ui.layout import MIN_H, MIN_W
            b = d[1]
            if b.kind == "h":
                a = min(max(m.y - b.start_a, MIN_H), b.total - MIN_H)
                self.sizes[b.key_a], self.sizes[b.key_b] = a, b.total - a
            else:
                a = min(max(m.x - b.start_a, MIN_W), b.total - 1 - MIN_W)
                self.sizes[b.key_a], self.sizes[b.key_b] = a, b.total - 1 - a
            # the border's place moves with it: keep the drag's record current
            self._drag = ("border", b, None)                # moved: a drag, not a click
            for nb in self.layout.get("borders", []):
                if nb.key_a == b.key_a and nb.key_b == b.key_b:
                    self._drag = ("border", nb, None)
        elif d[0] == "thumb":
            _, win, grab = d
            for sx, sy, h, pos, size, w in self.layout.get("scrollbars", []):
                if w is win:
                    track = h - 2
                    span = max(len(win.buffer.lines) - h, 0)
                    if track > size and span:
                        new = min(max(m.y - sy - 1 - grab, 0), track - size)
                        self.scroll(win, round(new * span / (track - size)), h)

    def _scrollbar_press(self, row: int, h: int, pos: int, size: int, win) -> None:
        if h < 3:
            return
        if row == 0:
            self.scroll(win, win.top - 1, h)
        elif row == h - 1:
            self.scroll(win, win.top + 1, h)
        elif row - 1 < pos:
            self.scroll(win, win.top - h, h)                # page up
        elif row - 1 >= pos + size:
            self.scroll(win, win.top + h, h)                # page down
        else:
            self._drag = ("thumb", win, row - 1 - pos)

    def resize(self, wish) -> None:
        """Ctrl-W + - < > = _ | (interfaces v3 §8, the engine's shape): editor.resize_wish is
        (window, ("height" | "width", text rows | text cells)), or (window, None) for = (all
        equal)."""
        from py_vim.ui import layout as L
        win, size = wish if wish else (None, None)
        if not size:
            self.sizes.clear()
            return
        dim, n = size
        tab = getattr(self.editor, "tab", None)
        tree = L.tree_of(tab) if tab is not None else win
        kind, key = ("col", "h") if dim.startswith("h") else ("row", "w")
        node, child = _ancestor(tree, win, kind)
        if node is None:
            return
        extra = 1                                            # the title row
        if key == "w":
            extra = next((w - win.width for (x, y, w, h, g, ww) in self.layout.get("windows", [])
                          if ww is win), 0)
        kids = node[1]
        i = next(j for j, c in enumerate(kids) if c is child)
        self.sizes[(L.first_leaf(child), key)] = max(int(n) + extra, 1)
        other = kids[i + 1] if i + 1 < len(kids) else kids[i - 1]   # a neighbour gives the room
        self.sizes.pop((L.first_leaf(other), key), None)

    def scroll(self, win, top: int, h: int) -> None:
        """Move the view; the cursor stays on the page (Vim's way with the wheel)."""
        n = len(win.buffer.lines)
        win.top = max(0, min(top, n - 1))
        c = win.cursor
        line = min(max(c.line, win.top), win.top + max(h - 1, 0), n - 1)
        if line != c.line:
            win.cursor = type(c)(line, 0)

    # -- the menus ---------------------------------------------------------------------------
    def open_menu(self, name: str | None) -> None:
        from py_vim.ui import menus
        st = self.state
        if name is None or name == st.menu:
            st.menu = None
            return
        st.menu = name
        st.menu_sel = menus.first(menus.items(self, name))

    def _menu_key(self, k: Key) -> None:
        from py_vim.ui import menus
        st = self.state
        entries = menus.items(self, st.menu)
        if k.key in ("esc", "f10") or (k.key == "c" and k.ctrl):
            st.menu = None
        elif k.alt and len(k.key) == 1 and k.key.upper() in _HOT:
            self.open_menu(_HOT[k.key.upper()])
        elif k.key in ("left", "right") and st.menu != "context":
            order = menus.ORDER
            i = order.index(st.menu) + (1 if k.key == "right" else -1)
            self.open_menu(order[i % len(order)])
        elif k.key in ("up", "down"):
            step = 1 if k.key == "down" else -1
            st.menu_sel = menus.first(entries, st.menu_sel + step, step)
        elif k.key == "home":
            st.menu_sel = menus.first(entries, 0, 1)
        elif k.key == "end":
            st.menu_sel = menus.first(entries, len(entries) - 1, -1)
        elif k.key in ("enter", "space"):
            self._menu_run(st.menu_sel)

    def _menu_run(self, i: int) -> None:
        from py_vim.ui import menus
        entries = menus.items(self, self.state.menu)
        self.state.menu = None
        if 0 <= i < len(entries) and entries[i] is not None:
            self.run_target(entries[i].target)

    def _menu_mouse(self, m: Mouse) -> None:
        st, lay = self.state, self.layout
        dd = lay.get("dropdown")
        inside = None
        if dd is not None:
            x, y, w, h, rows = dd
            if x <= m.x < x + w:
                inside = next((i for yy, i in rows if yy == m.y), None)
        if m.kind == "move" and inside is not None:
            st.menu_sel = inside                             # a held button runs over the items
            return
        if m.kind == "release" and inside is not None and self._drag == ("menu",):
            self._drag = None
            return self._menu_run(inside)                    # press on a title, release on an item
        if m.kind != "press":
            return
        if inside is not None and m.button in (0, 2):
            return self._menu_run(inside)
        if st.show_menu and m.y == 0 and st.menu != "context":
            for x0, x1, name in lay.get("menus", []):
                if x0 <= m.x < x1:
                    self._drag = ("menu",)
                    return self.open_menu(name)
        st.menu = None                                       # a click anywhere else closes it

    def run_target(self, target: str) -> None:
        if target.startswith("keys:"):
            self.feed_keys(target[5:])
        elif target.startswith("ex:"):
            self.ex(target[3:])
        elif target.startswith("ui:theme:"):
            self.theme = Theme(target[9:])
            if self.renderer is not None and hasattr(self.renderer, "invalidate"):
                self.renderer.invalidate()
        elif target.startswith("ui:lang:"):
            i18n.set_lang(target[8:])
        elif target == "ui:whatsnew":
            from py_vim.ui import whatsnew
            whatsnew.set_enabled(not whatsnew.enabled())
        else:
            self.act(target)
        self._dirty = True

    def ex(self, line: str) -> None:
        """An Ex line from a menu: py_vim.ex.execute (interfaces §4); its error is shown as Vim
        shows it."""
        fn = getattr(self.editor, "_ex", None)             # the stand-in runs its own lines:
        if fn is not None:                                 # ex.execute drives the real Editor
            fn(line)
            self._requests()
            return
        try:
            from py_vim.ex import execute
        except ImportError:
            return
        try:
            execute(self.editor, line)
        except Exception as e:                             # ExError: "E518: Unknown option: …"
            msgs = getattr(self.editor, "messages", None)
            if msgs is not None:
                from py_vim.ui.fake import Message
                msgs.append(Message(str(e), "error"))
        self._requests()

    # -- actions -------------------------------------------------------------------------
    UI_ACTIONS = ("help.overview", "help.about", "menu.open", "app.suspend", "app.quit",
                  "view.menubar", "view.debug", "view.syntax", "win.resize", "help.whatsnew")

    def act(self, name: str, **kw) -> None:
        """A named action: the UI's own (overlays, the menu, suspend), else the Editor's."""
        self._dirty = True
        if name == "app.quit":
            self.state.quit = True
        elif name == "app.suspend":
            self.suspend()
        elif name == "help.overview":
            self.state.overlay = "overview"      # drawn in batch 2
        elif name == "help.about":
            self.state.overlay = "about"
        elif name == "menu.open":
            self.open_menu(None if self.state.menu else "file")
        elif name == "view.menubar":
            self.state.show_menu = not self.state.show_menu
        elif name == "view.debug":
            self.state.debug = not self.state.debug
        elif name == "view.syntax":
            self.state.syntax = not self.state.syntax
        elif name == "help.whatsnew":
            from py_vim.ui import whatsnew
            if whatsnew.items(whatsnew.to_show()):
                self.state.overlay = "whatsnew"
        elif name == "win.resize":
            self.resize(getattr(self.editor, "resize_wish", None))
        elif name.startswith("follow.") and self.follower is not None:
            self.follower.act(name)
        elif name.startswith("swap.") and self.keeper is not None:
            self.keeper.act(name)
        else:
            self.editor.act(name, **kw)
        self._requests()

    def _requests(self) -> None:
        """What the Editor asked of the UI (`:q` -> app.quit, `:help` -> help.overview …)."""
        reqs = getattr(self.editor, "requests", None)
        while reqs:
            r = reqs.pop(0)
            if r in self.UI_ACTIONS:
                self.act(r)

    def suspend(self) -> None:
        if self.terminal is not None and self.terminal.suspend():
            if self.renderer is not None:
                self.renderer.invalidate()
            self._dirty = True

    # -- syntax colours (ui/syntax.py) -----------------------------------------------------
    def highlighter(self, buffer):
        """The buffer's highlighter, or None (colours off, no lexer, or the first frame: that
        one is drawn plain so it is never late; the colours follow at once)."""
        if not self.state.syntax:
            return None
        if self.timings.frames == 0:
            self._syntax_due = True
            return None
        path = getattr(buffer, "path", None)
        ent = self._hl.get(id(buffer))
        if ent is not None and ent[0] is buffer and ent[1] == path:
            return ent[2]
        if ent is not None and ent[2] is not None:
            ent[2].close()
        from py_vim.ui import syntax
        lx = syntax.lexer_for(path, buffer.lines[0] if buffer.lines else "")
        hl = syntax.Highlighter(buffer, lx) if lx is not None else None
        self._hl[id(buffer)] = (buffer, path, hl)
        return hl

    # -- io's change marks, cached per change ---------------------------------------------
    def signs(self, buffer) -> dict[int, str]:
        """io's change marks for a buffer, {line: add|change|delete}. io caches them per buffer,
        changedtick and base (git HEAD or the file as opened), so asking every frame is cheap and
        a reload, a save or a commit shows at once."""
        try:
            from py_vim.io.gutter import changes   # comp-io's (interfaces §5)
        except ImportError:
            return {}
        marks: dict[int, str] = {}
        try:
            for first, last, kind in changes(buffer):
                for ln in range(first, max(first, last) + 1):
                    marks[ln] = kind
        except Exception:                          # the gutter is a help, never a crash
            return {}
        return marks

    # -- io: follow the disk and keep swap files (interfaces §5, io batch 2) ----------------
    def attach_io(self) -> None:
        """io's Follower (a file changed on disk: reload, or a banner when the buffer has
        unsaved changes) and Keeper (swap files; a crashed session's work offered at open)."""
        try:
            from py_vim.io.follow import Follower
            from py_vim.io.swap import Keeper
        except ImportError:
            return
        ed = self.editor
        self.follower = getattr(ed, "follower", None) or Follower(ed)
        self.keeper = getattr(ed, "swap", None) or Keeper(ed)
        self.poll_io()

    def _io_sig(self) -> tuple:
        f, k, ed = self.follower, self.keeper, self.editor
        ms = getattr(ed, "messages", None) or []
        bufs = [w.buffer for t in (getattr(ed, "tabs", None) or []) for w in (getattr(t, "windows", None) or [])]
        return (getattr(f, "reloads", 0), tuple(sorted(getattr(f, "conflicts", {}) or {})),
                tuple(sorted(getattr(k, "pending", {}) or {})), len(ms), id(ms[-1]) if ms else 0,
                tuple(getattr(b, "changedtick", 0) for b in bufs))

    def poll_io(self) -> bool:
        """One turn of io's watchers (stat only; they pace themselves). Marks the frame dirty
        when they changed anything: a reload, a banner, a message."""
        if self.follower is None and self.keeper is None:
            return False
        before = self._io_sig()
        for w in (self.follower, self.keeper):
            if w is None:
                continue
            try:
                w.poll()
            except Exception as e:                 # io's trouble is shown, never fatal
                if not self._io_failed:
                    self._io_failed = True
                    say = getattr(self.editor, "msg", None)
                    if say is not None:
                        say(f"py-vim: file watch failed: {e}", "error")
        if self._io_sig() != before:
            self._dirty = True
            return True
        return False

    def banner(self, buffer):
        """What io asks the user about this buffer, or None: (text, [(label, alt key, target)])."""
        f, k = self.follower, self.keeper
        name = (getattr(buffer, "path", None) or "").replace("\\", "/").rsplit("/", 1)[-1]
        c = f.banner(buffer) if f is not None else None
        if c is not None:
            if c.disk is None:
                text = i18n.t("bn.deleted", name=name)
            elif c.compared:
                text = i18n.t("bn.compared", name=name)
            else:
                text = i18n.t("bn.changed", name=name)
            btns = [(i18n.t("bn.keep"), "K", "follow.keep"), (i18n.t("bn.take"), "T", "follow.take")]
            if c.disk is not None and not c.compared:
                btns.append((i18n.t("bn.compare"), "C", "follow.compare"))
            return text, btns
        found = k.found(buffer) if k is not None else None
        if found is not None:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(found.time)) if found.time else "?"
            return (i18n.t("bn.swap", name=name, when=when, lines=len(found.lines)),
                    [(i18n.t("bn.recover"), "R", "swap.recover"), (i18n.t("bn.discard"), "D", "swap.discard")])
        return None

    def _banner_keys(self) -> dict[str, str]:
        """Alt+letter -> target for the current window's banner (never steals a plain key)."""
        if self.follower is None and self.keeper is None:
            return {}
        bn = self.banner(self.editor.win.buffer)
        return {key.lower(): target for _l, key, target in bn[1]} if bn else {}

    # -- one frame -----------------------------------------------------------------------
    def draw(self) -> None:
        from py_vim.ui import view
        t0 = time.perf_counter()
        view.draw(self)
        self.timings.draw_ms = (time.perf_counter() - t0) * 1000
        if self.renderer is not None:
            t0 = time.perf_counter()
            n = self.renderer.present(self.screen)
            if self.out_of_band:
                for seq in self.out_of_band:
                    n += self.renderer.emit(seq)
            self.timings.bytes_out = n
            self.timings.present_ms = (time.perf_counter() - t0) * 1000
        self.out_of_band.clear()
        if self.timings.frames == 0:
            self.timings.first_frame_ms = (time.perf_counter() - self._t0) * 1000
        self.timings.frames += 1
        if self._syntax_due:                     # the first frame went out plain: colour it now
            self._syntax_due = False
            self._dirty = True
        if self.whatsnew_check:                  # after the first frame: never delays it
            self.whatsnew_check = False
            from py_vim.ui import whatsnew
            v = whatsnew.current_version()
            if whatsnew.due(v) and self.state.overlay is None:
                self.state.overlay = "whatsnew"
                whatsnew.mark_seen(v)
                self._dirty = True

    def step(self, timeout: float = 0.0) -> bool:
        """Wait at most `timeout` for input, handle it, draw if anything changed. Returns whether
        a frame was drawn. A frame that is due (the first, or after an IPC request) is drawn
        before waiting: input never delays it."""
        if self._dirty:
            timeout = 0.0
        for ev in self.input.read(timeout):
            self.handle(ev)
            if self.state.quit:
                break
        if self.state.quit:
            return False
        if self._dirty:
            self._dirty = False
            self.draw()
            return True
        return False

    def run(self, server=None) -> None:
        """The real loop. The renderer's start()/stop() bracket it, so the terminal is restored
        on every way out. server: the IPC (ipc.serve(self)), polled every turn; while it serves,
        a turn waits at most 0.1 s so a request is answered within that."""
        if self.renderer is not None:
            self.renderer.start()
        if self.follower is None and self.keeper is None:
            self.attach_io()
        clean = False
        try:
            while not self.state.quit:
                # a turn ends on a key or after TICK: the disk is watched while nobody types
                wait = TICK
                if server is not None:
                    server.poll()
                    if self.state.quit:
                        break
                    wait = min(wait, 0.1)
                self.poll_io()
                self.step(timeout=wait)
            if server is not None:
                server.poll()
            clean = True
        finally:
            if self.renderer is not None:
                self.renderer.stop()
            if clean and self.keeper is not None:
                try:
                    self.keeper.close()                    # a clean end: no swap left behind
                except Exception:                          # noqa: BLE001 - leaving anyway
                    pass


TICK = 0.25   # the loop's longest wait for a key: io's Follower stats files at this pace


# -- start ---------------------------------------------------------------------------------
USAGE = """usage: py-vim [options] [file[:line[:col]] ...]

  --simple          start in Simple mode (no modes: type to write, Ctrl+S saves, Ctrl+Q quits)
  --vim             start in Vim mode (the default)
  --lang LANG       en, zh, ja or fr (default: from the environment)
  --theme NAME      blue (default), dark or light
  --screen WxH      draw one frame headless and print it as text (no terminal)
  --ipc             serve py-vim-ctl (screen, state, keys) on an owner-only socket
  --debug           the debug overlay (draw ms, bytes per frame, keys/s)
  --version         print the version and exit
"""


@dataclass(slots=True)
class Args:
    files: list[str] = field(default_factory=list)
    simple: bool = False
    lang: str | None = None
    theme: str = "blue"
    screen: str | None = None
    ipc: bool = False
    debug: bool = False


def parse_args(argv: list[str]) -> Args:
    a = Args()
    i = 0
    while i < len(argv):
        s = argv[i]
        val = None
        if s.startswith("--") and "=" in s:
            s, val = s.split("=", 1)
        if s in ("--lang", "--theme", "--screen"):
            if val is None:
                i += 1
                if i >= len(argv):
                    raise SystemExit(f"py-vim: {s} needs a value\n\n{USAGE}")
                val = argv[i]
            setattr(a, s[2:], val)
        elif s == "--simple":
            a.simple = True
        elif s == "--vim":
            a.simple = False
        elif s == "--ipc":
            a.ipc = True
        elif s == "--debug":
            a.debug = True
        elif s == "--":
            a.files += argv[i + 1:]
            break
        elif s.startswith("-") and s != "-":
            raise SystemExit(f"py-vim: unknown option {s}\n\n{USAGE}")
        else:
            a.files.append(s)
        i += 1
    return a


def _location(arg: str) -> tuple[str, int | None, int | None]:
    try:
        from py_vim.io.location import parse   # comp-io's (interfaces §5)
        return parse(arg)
    except ImportError:
        pass
    if os.path.exists(arg):
        return arg, None, None
    parts = arg.rsplit(":", 2)
    nums = [p for p in parts[1:] if p.isdigit()]
    if len(nums) == len(parts) - 1 and nums:
        return parts[0], int(nums[0]), int(nums[1]) if len(nums) > 1 else None
    return arg, None, None


def make_editor(a: Args):
    """The engine's Editor when it is there; until then the UI's stand-in (ui/fake.py).
    The seam the engine fills: `py_vim.keys.editor.open_editor(paths, simple=...)` (proposed to
    the RM, 2026-12-13); anything else falls back to the stand-in, so the UI always starts."""
    locs = [_location(f) for f in a.files]
    try:
        from py_vim.keys.editor import open_editor   # type: ignore[import-not-found]
    except ImportError:
        open_editor = None
    if open_editor is not None:
        ed = open_editor([p for p, _, _ in locs], simple=a.simple)
    else:
        from py_vim.ui.fake import Buffer, FakeEditor
        bufs = [Buffer.load(p) for p, _, _ in locs] or None
        ed = FakeEditor(bufs, simple=a.simple)
    if locs and locs[0][1]:
        _, line, col = locs[0]
        b = ed.win.buffer
        ln = max(0, min(line - 1, len(b.lines) - 1))
        cl = max(0, min((col or 1) - 1, max(len(b.lines[ln]) - 1, 0)))
        ed.win.cursor = type(ed.win.cursor)(ln, cl)
    return ed


def headless(a: Args, editor=None) -> App:
    cols, rows = 80, 24
    if a.screen:
        try:
            cols, rows = (int(v) for v in a.screen.lower().split("x"))
        except ValueError:
            raise SystemExit(f"py-vim: --screen wants WxH (e.g. 120x40), not {a.screen!r}")
    app = App(editor or make_editor(a), ScriptedInput(size=(cols, rows)), None, MODERN, theme=a.theme)
    app.state.debug = a.debug
    return app


def run(argv: list[str] | None = None) -> int:
    a = parse_args(sys.argv[1:] if argv is None else list(argv))
    i18n.set_lang(a.lang)
    if a.screen:
        app = headless(a)
        app.step()
        sys.stdout.write("\n".join(r.rstrip() for r in app.screen.text()) + "\n")
        return 0
    editor = make_editor(a)
    from py_vim import term
    try:
        t = term.open(signals=False)
    except RuntimeError as e:                     # stdin/stdout not a terminal
        print(f"py-vim: {e}; try --screen WxH", file=sys.stderr)
        return 2
    with t:
        app = App(editor, t.input, t.renderer, t.caps, terminal=t, theme=a.theme)
        app.state.debug = a.debug
        app.whatsnew_check = True
        server = None
        if a.ipc:
            try:
                from py_vim.ipc import serve        # comp-io's
                server = serve(app)
            except ImportError:
                print("py-vim: --ipc is not built in yet", file=sys.stderr)
        app.run(server)
    return 0


def _ancestor(node, win, kind):
    """The nearest node of `kind` above `win`, and its child that holds `win`; (None, None)."""
    from py_vim.ui.layout import leaves
    if not isinstance(node, tuple):
        return None, None
    for c in node[1]:
        if c is win or (isinstance(c, tuple) and win in leaves(c)):
            deeper = _ancestor(c, win, kind) if isinstance(c, tuple) else (None, None)
            if deeper[0] is not None:
                return deeper
            return (node, c) if node[0] == kind else (None, None)
    return None, None
