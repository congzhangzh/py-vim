"""The command line: ``:`` commands, ranges, ``:s :g :v :normal``, history and Tab completion,
the Vim-pattern translator (``py_vim.ex.pattern``) and the vimrc subset (interfaces §4).

    execute(editor, line)            # one ":" line; raises ExError(code, text)
    pattern.compile(pat, ...)        # Vim pattern -> re.Pattern, or PatternError
"""
from __future__ import annotations

from py_vim.ex import pattern
from py_vim.ex.errors import ExError
from py_vim.ex.pattern import PatternError

__all__ = ["ExError", "PatternError", "execute", "pattern"]


def execute(editor, line: str) -> None:
    """Run one ``:`` line on the editor. Not built yet (comes after the pattern batch): every
    line is E492, as Vim says for a command it does not know."""
    from py_vim.ex import _bridge          # the RM's save/quit bridge for 20261213.1
    if _bridge.run(editor, line):
        return
    raise ExError(492, f"Not an editor command: {line}")
