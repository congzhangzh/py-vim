"""``py_vim.ex.complete(editor, line, cursor) -> list[str]``: Tab completion data (interfaces §4).

Each candidate is the new text *before the cursor* (the UI replaces ``line[:cursor]`` with it,
puts the cursor at its end and keeps what followed), sorted as Vim lists them. Completed:
command names, option names after ``:set`` (``no``/``inv`` for the on/off ones), paths after the
file commands, buffer names after ``:b``, schemes after ``:colorscheme``, ``:syntax``'s words.
"""
from __future__ import annotations

import os
import re

from py_vim.ex.parse import COMMANDS, lookup

_RANGE = re.compile(r"[\s:]*(?:[0-9.,;$%+\-\s]|'.|/(?:\\.|[^/])*/|\?(?:\\.|[^?])*\?)*")
_FILE_CMDS = {"edit", "split", "vsplit", "new", "vnew", "tabnew", "tabedit", "read", "write",
              "wq", "xit", "exit", "!"}
_SET_CMDS = {"set", "setlocal", "setglobal"}


def complete(editor, line: str, cursor: int | None = None) -> list[str]:
    head = line[:len(line) if cursor is None else cursor]
    if head.startswith(":"):
        head = head[1:]
        lead = ":"
    else:
        lead = ""
    m = _RANGE.match(head)
    i = m.end() if m else 0
    j = i
    while j < len(head) and head[j].isalpha() and head[j].isascii():
        j += 1
    typed = head[i:j]
    if j == len(head):                               # the cursor is in the name
        names = sorted(n for n in COMMANDS if n.startswith(typed) and n.isalpha())
        return [lead + head[:i] + n for n in names]
    name = lookup(typed) if typed else ("!" if head[i:i + 1] == "!" else None)
    if name is None:
        return []
    k = j
    if k < len(head) and head[k] == "!":
        k += 1
    if k >= len(head) or head[k] not in " \t":
        return []
    arg = head[k:]
    word = re.split(r"(?<!\\)\s", arg)[-1]
    before = lead + head[:len(head) - len(word)]
    if name in _SET_CMDS:
        got = _options(word)
    elif name in _FILE_CMDS:
        got = _paths(word)
    elif name in ("buffer", "bdelete", "bwipeout"):
        got = sorted({b.path for b in editor.buffers if b.path and word in b.path})
    elif name == "colorscheme":
        from py_vim.ex.info import SCHEMES
        got = sorted(s for s in SCHEMES if s.startswith(word))
    elif name == "syntax":
        got = [w for w in ("clear", "enable", "manual", "off", "on") if w.startswith(word)]
    else:
        got = []
    return [before + g for g in got]


def _option_table():
    try:
        from py_vim.keys import options as O
    except ImportError:
        return {}
    return getattr(O, "_DEFS", {})


def _options(word: str) -> list[str]:
    if "=" in word or ":" in word:
        return []
    defs = _option_table()
    pre = ""
    for p in ("no", "inv"):
        if word.startswith(p) and not any(n.startswith(word) for n in defs):
            pre, word = p, word[len(p):]
            break
    out = []
    for n, (default, _) in sorted(defs.items()):
        if n.startswith(word) and (not pre or isinstance(default, bool)):
            out.append(pre + n)
    if not pre and "all".startswith(word):
        out.insert(0, "all")
    return out


def _paths(word: str) -> list[str]:
    d, base = os.path.split(word)
    real = os.path.expanduser(d) if d else "."
    try:
        names = os.listdir(real)
    except OSError:
        return []
    out = []
    for n in sorted(names):
        if not n.startswith(base) or (n.startswith(".") and not base.startswith(".")):
            continue
        full = os.path.join(d, n) if d else n
        if os.path.isdir(os.path.join(real, n)):
            full += os.sep
        out.append(full)
    return out
