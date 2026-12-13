"""The headless entry the Vim oracle tests call: keys on a text -> the text, cursor and registers.

FROZEN (docs/interfaces.v1.md). Owners: comp-core + comp-keys fill `run_keys`; its signature and
its result's shape do not change without the RM.

    run_keys(lines, cursor, keys, options="") -> Result

- ``lines``: the buffer, one str per line, no newlines (an empty buffer is ``[""]``).
- ``cursor``: ``(line, col)``, both 1-based, col counted in characters (Vim's ``getcharpos``).
- ``keys``: Vim key notation (``py_vim.keys.notation``), typed in Normal mode, as if typed by a
  person (undo blocks and ``.`` as typed). The keys of a test end in Normal mode.
- ``options``: a ``:set`` argument string applied first (``"sw=4 et"``); the rest are the
  defaults of ``vim -Nu NONE`` (listed in tests/oracle/expected.json, "options").
- ``Result.regs``: the registers the oracle records: ``"``, ``0``, ``1``, ``-`` and any non-empty
  ``a``-``z``, each ``[text, type]`` with Vim's getreg()/getregtype() values (type ``v``, ``V``
  or ``"\\x16<width>"``; a linewise text ends in ``"\\n"``). Unset registers: ``["", ""]``.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class Result:
    lines: list[str]
    cursor: tuple[int, int]
    regs: dict[str, list[str]] = field(default_factory=dict)


def run_keys(lines: list[str], cursor: tuple[int, int], keys: str, options: str = "") -> Result:
    from py_vim.core.buffer import Buffer, Pos
    from py_vim.core.chars import last_col
    from py_vim.keys.editor import Editor
    from py_vim.keys.notation import parse

    ed = Editor(Buffer(list(lines) or [""]))
    ed.registers.use_clipboard = False
    if options:
        ed.options.set(options)
    ln = min(max(cursor[0] - 1, 0), len(ed.lines) - 1)
    ed.cursor = Pos(ln, min(max(cursor[1] - 1, 0), last_col(ed.lines[ln])))
    ed._update_want()
    ed.feed(parse(keys))
    ed.map_timeout()      # the end of the keys: a key waiting for a longer mapping is resolved (Vim)
    c = ed.cursor
    return Result(list(ed.lines), (c.line + 1, c.col + 1), ed.registers.oracle())
