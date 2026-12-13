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

DOUBLE_CLICK = 0.4      # seconds between clicks that make a double or triple click (batch 2)


@dataclass(slots=True)
class State:
    quit: bool = False
    show_menu: bool = True       # the menu bar (View -> Menu bar, batch 2)
    show_motto: bool = True      # the motto in the bottom bar's blank space
    overlay: str | None = None   # "overview" "about" "whats_new" (batch 2-3), None: the editor
    debug: bool = False          # the debug overlay (batch 3)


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
        self._signs: tuple[object, int, dict[int, str]] | None = None
        self._t0 = time.perf_counter()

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
        if self.state.overlay is not None:       # any key closes an overlay (batch 2: its own keys)
            self.state.overlay = None
            return
        act = keys.ui_action(k, getattr(self.editor, "mode", "normal"))
        if act:
            return self.act(act)
        tok = keys.token(k)
        if tok is not None:
            self.editor.feed([tok])

    def feed_keys(self, notation: str) -> None:
        """Keys in Vim notation, through the same path as typed ones (the IPC's `keys`)."""
        from py_vim.keys.notation import parse
        self._dirty = True
        toks = parse(notation)
        self.timings.key(len(toks))
        ui = {f"<F{n}>": a for n, a in ((1, "help.overview"), (2, "file.save"), (3, "file.open"),
                                        (7, "search.find"), (10, "menu.open"))}
        batch: list[str] = []
        for tok in toks:
            act = ui.get(tok)
            if tok == "\x1a" and getattr(self.editor, "mode", "normal") != "simple":
                act = "app.suspend"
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

    def _mouse(self, m: Mouse) -> None:
        """Batch 1: a click on a bar's button or status, the wheel. The rest is batch 2."""
        if m.kind in ("wheel_up", "wheel_down"):
            for (x, y, w, h, gut, win) in self.layout.get("windows", []):
                if x <= m.x < x + w and y <= m.y < y + h:
                    n = len(win.buffer.lines)
                    step = 3 if m.kind == "wheel_down" else -3
                    win.top = max(0, min(win.top + step, n - 1))
                    c = win.cursor                         # the cursor stays on the page (Vim's way)
                    line = min(max(c.line, win.top), win.top + max(h - 1, 0), n - 1)
                    if line != c.line:
                        win.cursor = type(c)(line, 0)
            return
        if m.kind != "press" or m.button != 0:
            return
        for x0, x1, y, target in self.layout.get("buttons", []) + self.layout.get("status", []):
            if y == m.y and x0 <= m.x < x1:
                return self.run_target(target)

    def run_target(self, target: str) -> None:
        if target.startswith("keys:"):
            self.feed_keys(target[5:])
        else:
            self.act(target)

    # -- actions -------------------------------------------------------------------------
    UI_ACTIONS = ("help.overview", "help.about", "menu.open", "app.suspend", "app.quit",
                  "view.menubar")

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
            pass                                 # batch 2: the menus
        elif name == "view.menubar":
            self.state.show_menu = not self.state.show_menu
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

    # -- io's change marks, cached per change ---------------------------------------------
    def signs(self, buffer) -> dict[int, str]:
        tick = getattr(buffer, "changedtick", 0)
        if self._signs and self._signs[0] is buffer and self._signs[1] == tick:
            return self._signs[2]
        marks: dict[int, str] = {}
        try:
            from py_vim.io.gutter import changes   # comp-io's (interfaces §5)
        except ImportError:
            changes = None
        if changes is not None:
            try:
                for first, last, kind in changes(buffer):
                    for ln in range(first, max(first, last) + 1):
                        marks[ln] = kind
            except Exception:                      # the gutter is a help, never a crash
                marks = {}
        self._signs = (buffer, tick, marks)
        return marks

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
        try:
            while not self.state.quit:
                wait = 1.0
                if server is not None:
                    server.poll()
                    if self.state.quit:
                        break
                    wait = 0.1
                self.step(timeout=wait)
            if server is not None:
                server.poll()
        finally:
            if self.renderer is not None:
                self.renderer.stop()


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
        server = None
        if a.ipc:
            try:
                from py_vim.ipc import serve        # comp-io's
                server = serve(app)
            except ImportError:
                print("py-vim: --ipc is not built in yet", file=sys.stderr)
        app.run(server)
    return 0
