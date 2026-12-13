# Where py-vim differs from Vim on purpose

One row per difference; a test that depends on one says so. Anything not listed here that differs
from real Vim is a bug (the oracle, tests/oracle/, measures it).

| Area | Vim does | py-vim does | Why | Since |
|---|---|---|---|---|
| io: save | A buffer of one empty line that was read from a file of one newline writes that newline back; an empty file stays empty | An empty buffer (`[""]`) always saves as an empty file (0 bytes) | The Buffer has no "no lines" state apart from `[""]`; empty files (`__init__.py`) are far more common than files of exactly one newline. tests/test_io_files.py | batch io-1 |
| io: new file EOL | A new file's 'fileformat' is the first of 'fileformats': `dos` on Windows, `unix` elsewhere | LF on every OS | The same file on five targets; git and agents expect LF. An existing file keeps its own EOL everywhere | batch io-1 |
| io: GBK | Reads GBK through 'fileencodings' only on a system whose locale is Chinese (`default` = cp936) | Tries GBK, then GB18030, after UTF-8 on every system, before Latin-1 | The owner's files are Chinese, on machines in any locale; a candidate wins only if it writes back byte for byte | batch io-1 |
| engine: Simple mode | (no Simple mode in Vim; vision v2 asks Ctrl+H for replace, as editors on Windows do) | Replace is Ctrl+R; Ctrl+H is Backspace | Every terminal sends Ctrl+H as the Backspace byte (0x08), and Vim key notation spells `<C-h>` as `<BS>`: the editor cannot tell them apart. Agreed with the RM 2026-12-13 | 20261213.2 |
| engine: `=` | Re-indents with C-indenting (or 'indentexpr', 'lisp') | Each line takes the indent of the line above it that has text | C-indenting is a large engine of its own; the simple rule fixes the common case. No oracle case depends on it | 20261213.2 |
| io: swap | `.name.swp` beside the file (or in 'directory') | One per-user folder (PY_VIM_STATE_DIR, else $XDG_STATE_HOME/py-vim/swap; %LOCALAPPDATA%\py-vim\swap on Windows; ~/Library/Application Support/py-vim/swap on macOS), the file's path in its name | Agents run `git status` all day: a swap beside the file is noise in every repo. tests/test_io_swap.py | batch io-2 |
| io: follow | Asks `W11: Warning: File has changed` on focus | A buffer without unsaved changes reloads at once (one undo step); with unsaved changes a banner offers keep / take / compare | Agents change files while they are open: the editor follows them (the product's "Follow the disk") | batch io-2 |
