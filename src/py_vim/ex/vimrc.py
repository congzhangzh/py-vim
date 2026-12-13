"""``py_vim.ex.vimrc.load(editor, path) -> list[str]``: the vimrc subset (interfaces §4).

Runs the lines py-vim understands: ``:set`` (all forms), the map family, ``:let`` / ``:unlet``
(``mapleader`` and the rest the engine keeps), ``:syntax``, ``:colorscheme``, ``:noh``. Comments
(``"``), blank lines and Vim's line continuation (a line starting with ``\\``) are read as Vim
does. Anything else (``if``, ``function``, ``autocmd``, plugins, ``filetype`` …) is skipped, never
half-run: each skipped line, and each line that failed, is in the returned list and in the
messages (``:messages``), so nothing is lost silently.
"""
from __future__ import annotations

from py_vim.ex.parse import COMMANDS, MAP_NAMES, lookup

_RUN = {"set", "setlocal", "setglobal", "syntax", "colorscheme", "nohlsearch"} | {
    s.replace("[", "").replace("]", "") for s in MAP_NAMES}
# blocks: everything up to the matching end is skipped as one
_BLOCKS = {"if": "endif", "fu": "endfunction", "function": "endfunction", "for": "endfor",
           "while": "endwhile", "try": "endtry", "augroup": "augroup END"}


def _lines(text: str) -> list[tuple[int, str]]:
    """(line number, logical line): continuation lines (``\\`` first) joined, comments out."""
    out: list[tuple[int, str]] = []
    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if s.startswith("\\") and out:
            ln, prev = out[-1]
            out[-1] = (ln, prev + s[1:])
            continue
        if s.startswith('"\\ '):           # a comment inside a continued line
            continue
        out.append((n, s))
    return [(n, s) for n, s in out if s and not s.startswith('"')]


def _name(line: str) -> str:
    s = line.lstrip(": \t")
    j = 0
    while j < len(s) and s[j].isalpha():
        j += 1
    typed = s[:j]
    if not typed:
        return ""
    return lookup(typed) or (typed if typed in _BLOCKS else "?" + typed)


def load(editor, path: str) -> list[str]:
    """Run the vimrc at ``path``; the lines it skipped or that failed (``"line N: text"``)."""
    from py_vim.ex import execute
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    skipped: list[str] = []
    block: list[str] = []
    for n, line in _lines(text):
        name = _name(line)
        word = line.lstrip(": \t").split()[0] if line.lstrip(": \t") else ""
        if block:
            if word in _BLOCKS:
                block.append(_BLOCKS[word])
            elif word.startswith("end") or line.lower().startswith("augroup end"):
                block.pop()
            skipped.append(f"line {n}: {line}")
            continue
        if word in _BLOCKS and not (word == "augroup" and line.split()[-1].upper() == "END"):
            block.append(_BLOCKS[word])
            skipped.append(f"line {n}: {line}")
            continue
        if name not in _RUN:
            skipped.append(f"line {n}: {line}")
            continue
        err = _run_checked(editor, line)
        if err:
            skipped.append(f"line {n}: {line} ({err})")
    for s in skipped:
        editor.msg(f"vimrc {s}", "warning")
    return skipped


def _run_checked(editor, line: str) -> str | None:
    """Run the commands of one line, each only if it is in the subset: ``set nu | !rm x`` runs
    the :set and refuses the rest. The reason it stopped, or None."""
    from py_vim.ex import commands as C
    from py_vim.ex import parse as X
    rest: str | None = line
    while rest is not None and rest.strip():
        try:
            cmd = X.parse(rest, C._ctx(editor))
        except Exception as e:   # noqa: BLE001
            return str(e)
        if cmd.name not in _RUN:
            return f"not in the vimrc subset: {rest.strip()}"
        piece = rest if cmd.rest is None else rest[:len(rest) - len(cmd.rest) - 1]
        try:
            C.run_one(editor, piece)
        except Exception as e:   # noqa: BLE001 - one bad line never stops the rest (as Vim)
            return str(e)
        rest = cmd.rest
    return None


_ = COMMANDS
