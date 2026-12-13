# py-vim: the interfaces between the areas, v4 (2026-12-13, py-vim-rel-g1)

What one area may rely on in another. **FROZEN** means: changed only through the RM, in a new

**v4 changes from v3** (17:03Z): §8 names the shape of `editor.resize_wish`, as the engine built it and
the UI reads it. v1-v3 stay beside this file.

**v3 changes from v2** (asked by comp-ui for splits, 2026-12-13): §8, the window layout tree, focus by
mouse, tab.select, What's new. v1 and v2 stay beside this file.

**v2 changes from v1** (asked by comp-ui after its batch 1; v1 stays beside this file): §7, how the
UI builds and drives the Editor. Everything in v1 still holds.
version of this file (`interfaces.v2.md` beside this one), and every area told. Everything
not listed here is the owning area's own to shape.

Areas (one comp each, worktree `~/projects/py-vim-wt/<area>`, branch `feature-<area>`):

| Area | Owns (packages) |
|---|---|
| **engine** | `core/` (buffer, undo, marks, registers, motions, text objects, search), `keys/` (the mode machine, operators, `.`, macros, mappings, insert keys, completion, the Simple mode, the window/tab model, named actions), `testing.py` |
| **ex** | `ex/` (command line: parser, ranges, every `:` command, `:s :g :v :normal`, history + Tab completion data, the Vim-pattern translator, the vimrc subset) |
| **ui** | `term/` (from py-htop @ 133933a), `ui/` (app loop, layout drawing, views, gutter drawing, menu bar, bottom bar, scroll bars, mouse, themes with the blue default, syntax colours, i18n en/zh/ja/fr, overview/help/About/What's new, debug overlay) |
| **io** | `io/` (load/save: encodings, BOM, CRLF, atomic save, swap; clipboard incl. OSC 52; follow the disk; change-gutter data; `file:line[:col]`), `ipc/`, `ctl.py`, `release/mesh_check.py` |
| **RM** | `about.py`, `__init__.py` (`main`, `--version`), `setup.py`, `release/`, `.github/`, `tests/oracle/`, `docs/` |

## 1. Keys and the oracle (FROZEN, written)

- `py_vim.keys.notation.parse(str) -> list[str]`: Vim key notation to tokens (one character, or
  `<Name>` for a key with none). The engine eats tokens; tests, mappings and IPC send-keys write
  notation.
- `py_vim.testing.run_keys(lines, cursor, keys, options="") -> Result(lines, cursor, regs)`: see
  its docstring. tests/test_oracle.py holds it to real Vim; `tests/oracle/pending.txt` is the
  ratchet (only shrinks). Cases: `tests/oracle/cases.toml`; anyone may add cases, then
  `uv run python release/vim_oracle.py` and commit both files (the RM checks `--check` on merge).

## 2. Buffer (FROZEN, engine provides; everyone reads)

```python
class Buffer:
    lines: list[str]            # no newline characters; an empty buffer is [""]
    path: str | None
    encoding: str               # "utf-8", "utf-16-le", "gbk", ...  (io sets it)
    bom: bool
    eol: str                    # "\n" or "\r\n"
    modified: bool
    changedtick: int            # +1 on every change, as Vim's b:changedtick
    listeners: list[Callable[[Change], None]]
    def replace(self, start: Pos, end: Pos, text: str) -> Change   # THE one mutation
```

- `Pos(line, col)`: 0-based, `col` counts characters (code points). The UI turns characters
  into cells and grapheme clusters (`term/text.py`); the cursor never stops inside a cluster
  (the engine asks `py_vim.term.text` for cluster bounds).
- Every change (undo, `:s`, a reload from disk, a paste) goes through `replace()`; listeners
  (undo, marks, change gutter, syntax cache) hear `Change(start, old_end, new_end, old_text,
  text)`. No one edits `lines` directly.

## 3. Editor (FROZEN, engine provides; ui and io drive it)

```python
class Editor:
    def feed(self, tokens: list[str]) -> None       # keys, already parsed
    def act(self, name: str, **kw) -> None          # a named action (below)
    mode: str          # normal insert replace visual visual_line visual_block cmdline
                       # op_pending simple
    tabs: list[Tab]; tab: Tab; win: Window          # the window model (Ctrl-W, :sp, :tabnew)
    cmdline: str | None; cmdline_cursor: int        # while typing a : / ? line
    showcmd: str                                    # pending keys ("2d")
    messages: list[Message]                         # (text, kind: info|error|warning)
    visual: tuple[Pos, Pos] | None
    options: Options                                # :set values, as Vim's names
    registers: Registers                            # "+ and "* call io's clipboard
class Window:
    buffer: Buffer; cursor: Pos; top: int; leftcol: int
    height: int; width: int                         # the UI sets these after its layout
```

- Screen motions (`H M L`, Ctrl-D/U/F/B/E/Y, `zz zt zb`, `gj gk`) read `win.top/height/width`;
  headless (`run_keys`) uses a fixed 80x24 window.
- **Named actions** (`Editor.act`): the one list behind the menus, the bottom-bar buttons, the
  right-click menu, Simple-mode keys and mouse. Names `<menu>.<item>`: `file.save`,
  `file.open`, `file.quit`, `edit.undo`, `edit.redo`, `edit.cut`, `edit.copy`, `edit.paste`,
  `edit.select_all`, `search.find`, `search.replace`, `search.goto_line`, `view.split`,
  `options.mode_toggle` (Simple ⇄ Vim), `help.overview`, `help.about`, plus
  `mouse.click(pos)`, `mouse.drag(pos)`, `mouse.select_word(pos)`, `mouse.select_line(pos)`.
  engine owns the list (`py_vim.keys.actions.ACTIONS`: name, label key for i18n, key shown);
  ui draws it, never re-implements an action.
- `:` lines go to `py_vim.ex.execute(editor, line)`.

## 4. Ex (FROZEN, ex provides)

- `py_vim.ex.execute(editor, line: str) -> None`; raises `py_vim.ex.ExError(code, text)` with
  Vim's E-number (`E492: Not an editor command`), which the engine shows as an error message.
- `py_vim.ex.pattern.compile(pat, *, ignorecase=False, smartcase=False, magic=True) ->
  re.Pattern`: Vim's pattern syntax for the common cases (`\v \m \V \< \> \( \) \{n,m} \+ \= \?
  \zs \ze \c \C`, character classes); anything else raises `PatternError` (shown as an
  error): **never a wrong match**. The engine's `/ ? * # n N` use it.
- `py_vim.ex.complete(editor, line, cursor) -> list[str]` for Tab completion (commands, paths,
  options).
- `py_vim.ex.vimrc.load(editor, path) -> list[str]`: the lines it skipped, for `:messages`.

## 5. Files and agents (FROZEN, io provides)

- `py_vim.io.files.load(path) -> Buffer`, `save(buffer, path=None)` (atomic: temp + fsync +
  rename, the file's mode kept; written back in its own encoding, BOM and EOL).
- `py_vim.io.location.parse(arg) -> (path, line|None, col|None)` for `file:line[:col]` (a file
  that really has `:` in its name wins).
- `py_vim.io.follow.Follower(editor).poll()` a few times a second from the UI loop (stat only);
  a clean buffer reloads through `Buffer.replace` (a line diff, so cursor and marks stay on
  the same text); a modified one gets a banner (ui draws, actions `follow.keep`,
  `follow.take`, `follow.compare`).
- `py_vim.io.gutter.changes(buffer) -> list[(first, last, kind)]`, kind `add|change|delete`,
  against git HEAD, else the file as opened; `]c [c` are engine motions over it.
- `py_vim.io.clipboard.get() / set(text, regtype)`: OS clipboard locally, OSC 52 over ssh / in pys
  (the bytes go out through ui's renderer).
- IPC: `py-vim --ipc` + `py-vim-ctl` as py-htop's (owner-only Unix socket / named pipe, JSON
  lines): `screen` (text), `state` (mode, cursor, buffer, messages), `keys <notation>`,
  `timings`. `release/mesh_check.py` drives it on every machine before a tag.

## 6. Start and the UI (ui provides)

- `py_vim.ui.app.run(args) -> int` (main() calls it): the terminal in raw mode with **IXON off**
  (Ctrl+S and Ctrl+Q reach us), Ctrl+C a key (not quit), Ctrl+Z suspends; `--screen WxH`
  (headless, one frame as text, like py-htop), `--ipc`, `--debug`, `--lang`, `--simple`.
- Strings shown to people go through `py_vim.ui.i18n` (en, zh, ja, fr), the motto and slogan come
  from `py_vim.about` (dim motto in the bottom bar only when it fits whole; the slogan top right
  in the overview, Help and About; a setting turns it off).

## 7. The UI and the Editor (FROZEN, v2)

- **Building it:** `py_vim.keys.editor.open_editor(paths: list[str], *, simple: bool = False) -> Editor` (engine).
  Each path is already split by `io.location.parse` (the UI passes `(path, line, col)` tuples or plain paths; engine
  loads with `io.files.load`, an absent file is a new empty buffer with that path, as Vim).
- **Requests the UI ends:** `editor.requests: list[str]`, appended by the engine/ex, drained by the UI each step:
  `app.quit` (`:q`, `:wq`, `:x`, Ctrl+Q after the engine's own unsaved-check), `app.suspend` (Ctrl+Z in a Vim
  mode, `:suspend`/`:stop`), `help.overview` (`:help`, F1), `help.about`, `menu.open`. New names only through
  the RM.
- **Bracketed paste:** the UI calls `editor.act("edit.paste_text", text=...)`: inserted as typed text in insert and
  Simple mode (at the cursor, never auto-indented, one undo step), put like `"*p` in Normal / Visual.
- **The command line:** `editor.cmdline` includes its leading `:`, `/` or `?`; `cmdline_cursor` counts characters
  into that whole string.
- **The view:** the UI keeps the cursor on screen before each draw (adjusts `win.top` / `win.leftcol`, scrolloff
  0 until `:set so` lands) and sets `win.width` to the text cells (without gutter and scroll bar) and
  `win.height` to the text rows, so `gj gk H M L` and Ctrl-D/U act where it draws. The engine moves `win.top` only
  for screen motions and Ctrl-E/Y/D/U/F/B, `zz zt zb`.
- **Ctrl+Z:** in Simple mode it is a key for the engine (undo); in Vim modes the engine posts `app.suspend` (the
  UI calls `Terminal.suspend()`).

## 8. Splits, focus, What's new (FROZEN, v3)

- **Layout:** `Tab.layout` is a tree kept by the engine on every split, close and `:only`: a node is
  `("col", [children])` (stacked, as `:sp`) or `("row", [children])` (side by side, as `:vs`); a leaf is a
  `Window`. Vim's frames: a split in the same direction as its parent adds a sibling, otherwise a new node.
  `tab.windows` stays (the leaves, in order). The UI draws the tree and owns the sizes (it sets each
  `win.height` / `win.width`, as §7); Ctrl-W `+ - < > = _ |` ask the UI through `editor.requests`
  (`win.resize`; `editor.resize_wish = (window, ("height" | "width", n))`, or `(window, None)` for
  Ctrl-W `=`: all equal).
- **Focus by mouse:** `mouse.click(pos, win=w)`, and `mouse.drag`, `mouse.select_word`, `mouse.select_line`
  take `win=` too (default: the current window); the engine makes `w` current (`tab.win`, `editor.win`).
  `act("tab.select", index=i)` for a click on the tab line (0-based).
- **What's new:** the text is the RM's, `src/py_vim/whatsnew.toml`: one table per release,
  `["<version>"]` (a plain table, one per release) with `en = ["…", …]` and optional `zh`, `ja`, `fr` (the UI falls back to en). The UI shows
  the box once per new version (the seen version in `$XDG_STATE_HOME/py-vim/state.toml`, else
  `~/.local/state/py-vim/`; `%LOCALAPPDATA%\py-vim\state.toml` on Windows), one key closes it, an Options
  item turns it off. A checkout (`dev · sha`) never shows it.
