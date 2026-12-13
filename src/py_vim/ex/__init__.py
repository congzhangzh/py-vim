"""The command line: ``:`` commands, ranges, ``:s :g :v :normal``, history and Tab completion,
the Vim-pattern translator (``py_vim.ex.pattern``) and the vimrc subset (interfaces §4).

    execute(editor, line)            # one ":" line; raises ExError(code, text)
    complete(editor, line, cursor)   # Tab: each candidate is the new text before the cursor
    vimrc.load(editor, path)         # the vimrc subset; returns the lines it skipped
    pattern.compile(pat, ...)        # Vim pattern -> re.Pattern, or PatternError
"""
from __future__ import annotations

from py_vim.ex import pattern
from py_vim.ex.complete import complete
from py_vim.ex.errors import ExError
from py_vim.ex.pattern import PatternError

__all__ = ["ExError", "PatternError", "complete", "execute", "pattern", "vimrc"]


def __getattr__(name: str):
    if name == "vimrc":                # py_vim.ex.vimrc without importing it first
        import importlib
        return importlib.import_module("py_vim.ex.vimrc")
    raise AttributeError(name)


def execute(editor, line: str) -> None:
    """Run one ``:`` line on the editor (commands separated by ``|`` run in turn); raises
    ExError with Vim's E-number when one fails (the rest of the line is not run)."""
    from py_vim.ex.commands import run_one
    rest: str | None = line
    while rest is not None:
        if not rest.strip(" \t:"):
            return
        rest = run_one(editor, rest)
