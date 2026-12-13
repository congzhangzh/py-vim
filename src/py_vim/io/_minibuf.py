"""A stand-in Buffer with only the FROZEN fields (interfaces.v1.md §2), used until the engine's
`py_vim.core.buffer.Buffer` is on this branch. Same constructor as the engine's:
`Buffer(lines, *, path=None, encoding="utf-8", bom=False, eol="\\n")`. Owner: comp-io; it goes
away once engine's batch 1 is merged (files._make_buffer then always finds the real one)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, NamedTuple


class Pos(NamedTuple):
    line: int
    col: int


class Change(NamedTuple):
    start: Pos
    old_end: Pos
    new_end: Pos
    old_text: str
    text: str


@dataclass(eq=False)
class Buffer:
    lines: list[str]
    path: str | None = None
    encoding: str = "utf-8"
    bom: bool = False
    eol: str = "\n"
    modified: bool = False
    changedtick: int = 0
    listeners: list[Callable[[Change], None]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.lines:
            self.lines = [""]

    def text(self, start: Pos, end: Pos) -> str:
        if start.line == end.line:
            return self.lines[start.line][start.col:end.col]
        parts = [self.lines[start.line][start.col:]]
        parts += self.lines[start.line + 1:end.line]
        parts.append(self.lines[end.line][:end.col])
        return "\n".join(parts)

    def end(self) -> Pos:
        return Pos(len(self.lines) - 1, len(self.lines[-1]))

    def replace(self, start: Pos, end: Pos, text: str) -> Change:
        start, end = Pos(*start), Pos(*end)
        old = self.text(start, end)
        head = self.lines[start.line][:start.col]
        tail = self.lines[end.line][end.col:]
        new = (head + text + tail).split("\n")
        self.lines[start.line:end.line + 1] = new
        last = start.line + len(new) - 1
        new_end = Pos(last, len(new[-1]) - len(tail))
        ch = Change(start, end, new_end, old, text)
        self.modified = True
        self.changedtick += 1
        for f in list(self.listeners):
            f(ch)
        return ch
