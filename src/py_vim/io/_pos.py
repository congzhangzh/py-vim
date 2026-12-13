"""The Pos io builds: the engine's when it is there, else io's stand-in (same NamedTuple)."""
try:
    from py_vim.core.buffer import Pos
except ImportError:                              # pragma: no cover - before the engine's merge
    from py_vim.io._minibuf import Pos

__all__ = ["Pos"]
