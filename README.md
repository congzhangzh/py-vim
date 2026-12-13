# py-vim

A Vim you can `uvx` anywhere, as simple as nano and blue as the DOS Editor, mouse first, the same on
Linux, macOS and Windows (x64 and ARM), built for a day with AI agents.

## Run it

Needs [uv](https://docs.astral.sh/uv/). Not on PyPI yet: straight from GitHub, a release tag or `main`.

```sh
uvx --from git+https://github.com/congzhangzh/py-vim@20261213.1 py-vim FILE        # try it
uv tool install git+https://github.com/congzhangzh/py-vim@20261213.1               # py-vim and pvim
py-vim src/app.py:120:5                                                            # open at line 120, column 5
```

(`git+ssh://git@github.com/congzhangzh/py-vim@<tag>` works too.) Each release on GitHub also has
ready-to-use archives with their own Python: unpack and run `bin/py-vim` (`py-vim.exe` on Windows).

## What it does today

- Vim editing: motions, operators, counts, text objects, Visual (char, line, block), registers, undo
  and redo, `.`, macros, marks, search (literal for now). `:w :q :q! :wq :x :wa :qa`.
- Simple mode (`--simple`, or Options → Simple): no modes; Ctrl+S save, Ctrl+Q quit, Ctrl+F find,
  Ctrl+G go to line, Ctrl+Z / Ctrl+Y undo / redo, Ctrl+C / X / V, Shift+arrows select.
- The blue screen: menu bar (click, F10, Alt+letter), a clickable bottom bar with the keys and the
  status, a scroll bar, the mouse everywhere, F1 for the keys of the mode. English, 中文, 日本語, Français.
- Files in their own encoding (UTF-8, GBK, UTF-16/32, Latin-1) and line endings, saved byte for byte,
  atomically; a save that would lose characters is refused.
- `--ipc` + `py-vim-ctl`: agents read the screen and the state and send keys.

Next: the `:` commands (`:s`, `:g`, ranges...), following files that agents change, the change gutter,
colours. Linux is tested on real machines (x64 and arm64); Windows and macOS come next.

## How "behaves like Vim" is measured

`release/vim_oracle.py` types each test's keys into real Vim and records the result;
`tests/test_oracle.py` holds py-vim to it (462 of 500 cases pass today; the rest wait on `:` commands).

MIT licence.
