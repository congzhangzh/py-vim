"""py-vim: a Vim you can `uvx` anywhere, the same on Linux, macOS and Windows, built for a day
with AI agents. The commands `py-vim` and `pvim` run main(); `py-vim-ctl` is the IPC client."""
from __future__ import annotations

import sys

__all__ = ["main", "version"]


def version() -> str:
    from py_vim.about import version as _v
    return _v()


USAGE = """usage: py-vim [options] [file[:line[:col]] ...]

  --version     print the version and exit
  -h, --help    this help

The editor is being built (Linux phase). See https://github.com/congzhangzh/py-vim
"""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--version" in args:
        print(f"py-vim {version()}")
        return 0
    if "-h" in args or "--help" in args:
        print(USAGE, end="")
        return 0
    print("py-vim: the editor is not built yet; see --help", file=sys.stderr)
    return 2
