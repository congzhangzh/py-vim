"""The terminal: what it can do (caps), a grid of cells (screen), the bytes that bring the
real terminal to that grid (render), and the keys and mouse it sends (input).

FROZEN (interfaces.md). Owner: comp-term. `open()` (tty.py) is the real terminal: raw mode,
the input source, the diff renderer and the queried caps, with a close() that restores it.
`python -m py_vim.term` checks a real terminal by hand (`--selftest` without hands).
"""
from __future__ import annotations


def open(env=None, *, query: bool = True, signals: bool = True):  # noqa: A001
    """The real terminal in raw mode: a Terminal with .input .renderer .caps .suspend() .close().
    signals=False (the editor): Ctrl+C, Ctrl+Z and Ctrl+\\ are keys, never signals."""
    from py_vim.term.tty import open as _open
    return _open(env, query=query, signals=signals)
