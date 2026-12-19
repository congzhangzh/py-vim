# py-vim

A Vim you can `uvx` anywhere: as simple as nano, blue as the DOS Editor, mouse first, the same on
Linux, macOS and Windows (x64 and ARM), built for a day with AI agents.

![Opening shop.py at line 12, column 5, as an agent prints it; renaming a function with ciw and :%s, then undo and redo; the help overview of the keys; a split with notes in Chinese, Japanese and French beside the code; Simple mode, where Ctrl+S saves and Ctrl+Q quits](https://raw.githubusercontent.com/congzhangzh/py-vim/main/docs/demo.v1.gif)

(Recorded in a container with made-up files: see [The demo](#the-demo).)

## Install, with uv only

py-vim needs nothing but [uv](https://docs.astral.sh/uv/): uv fetches Python 3.14 for it if your
machine has none. On PyPI its name is
[**py-editor-vim**](https://pypi.org/project/py-editor-vim/) (`pyvim` and `pvim` there are other
projects); the commands are `py-vim` and `pvim`.

**1. Get uv** (once):

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh                                   # Linux, macOS
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"  # Windows
```

**2. Try it** without installing anything:

```sh
uvx py-editor-vim notes.md
```

**3. Install it**, for the commands `py-vim` and its short name `pvim` (plus `py-vim-ctl` for agents):

```sh
uv tool install py-editor-vim
pvim src/app.py:120:5          # open at line 120, column 5, as compilers and agents print it
```

**Update** with `uv tool upgrade py-editor-vim` (`py-vim --version` shows yours; every version is on the
[releases page](https://github.com/congzhangzh/py-vim/releases)); **remove** it with
`uv tool uninstall py-editor-vim`.

Installed it from GitHub before 20261219.1? Run `uv tool uninstall py-vim` first: the package was
called py-vim then, and uv won't replace another package's commands.

Tips:
- `uvx` keeps what it fetched in uv's cache: the second run starts at once.
  `uvx py-editor-vim@latest` looks for a newer version.
- Straight from GitHub, at a release tag or a branch:
  `uvx --from git+https://github.com/congzhangzh/py-vim@main py-vim notes.md`.
- `uv tool list` shows what you installed; `uv tool dir --bin` is the folder that must be on your
  `PATH` (`uv tool update-shell` adds it).
- Each release also has archives with their own Python inside: unpack and run `bin/py-vim`
  (`py-vim.exe` on Windows), no uv needed.

## What it does

- **Vim editing:** motions, operators, counts, text objects, Visual (char, line, block), registers,
  undo and redo, `.`, macros, marks, the jump list (Ctrl-O / Ctrl-I), search with Vim's patterns,
  mappings (`:map` family, `<leader>`).
- **The `:` line:** ranges, `:s` with Vim's flags, `:g` / `:v`, `:d :y :m :t :j :normal :sort`,
  `:set`, windows (`:sp :vs :close :only`), tabs, buffers (`:e :ls :b :bd`), `:r` and `:!` filters,
  `:undo :marks :reg :messages`, Tab completion.
- **Simple mode** (`--simple`, or Options → Simple): no modes; Ctrl+S save, Ctrl+Q quit, Ctrl+F find,
  Ctrl+G go to line, Ctrl+Z / Ctrl+Y undo / redo, Ctrl+C / X / V, Shift+arrows select.
- **The blue screen:** a menu bar (click, F10, Alt+letter), a clickable bottom bar with the keys and
  the status, syntax colours, splits and tabs you click and drag, the mouse everywhere, F1 for the keys,
  F12 for what a frame costs. English, 中文, 日本語, Français.
- **Files as they are:** their own encoding (UTF-8, GBK, UTF-16/32, Latin-1) and line endings, saved
  byte for byte and atomically; a save that would lose characters is refused.
- **With agents:** when an agent changes a file you have open, py-vim shows the new text at once and
  marks the changed lines in the gutter; with unsaved changes of yours, a banner asks: Alt+K keep mine,
  Alt+T take theirs, Alt+C compare. Unsaved work is kept in a swap file and offered back after a crash
  (Alt+R recover). `--ipc` + `py-vim-ctl` let an agent read the screen and the state and send keys;
  `py-vim f.py:42:5` opens where an agent points.


Tested on real machines (Linux x64 and arm64, Windows x64) before each release, and on all five
targets by CI. What differs from Vim on purpose is in [docs/differences.md](https://github.com/congzhangzh/py-vim/blob/main/docs/differences.md).

## How "behaves like Vim" is measured

`release/vim_oracle.py` types each test's keys into real Vim and records what Vim did;
`tests/test_oracle.py` holds py-vim to it. All 759 cases match Vim today.

## The demo

The GIF above is recorded with [vhs](https://github.com/charmbracelet/vhs) from
[`docs/demo.tape`](https://github.com/congzhangzh/py-vim/blob/main/docs/demo.tape): `docs/record-demo.sh docs/demo.tape` builds py-vim from the
checkout, starts a container (podman, no network) as user `demo` on host `demo-box` with made-up
files ([`docs/demo/files/`](https://github.com/congzhangzh/py-vim/tree/main/docs/demo/files)), and records a shell that runs only inside it, so
anyone can record it again and get the same film. A new take gets a new version (`demo.v2.gif`)
beside the old one.

MIT licence.
