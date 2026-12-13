"""Line diffs for follow (reload through `Buffer.replace`) and the change gutter. Owner: comp-io.

`opcodes(a, b)` is difflib's SequenceMatcher opcodes over lists of lines, with the common head
and tail cut off first, so the usual case (an agent changed a few lines of a big file) costs
the changed region, not the file. `apply(buffer, new)` turns a buffer's lines into `new` with
one replace() per hunk, bottom-up (the earlier hunks' line numbers stay valid), so listeners
(undo, marks, other windows) hear small changes and keep their places on the same text.
`map_line(ops, line)` says where an old line went.
"""
from __future__ import annotations

from difflib import SequenceMatcher

Op = tuple[str, int, int, int, int]          # (tag, i1, i2, j1, j2) as difflib's


def opcodes(a: list[str], b: list[str]) -> list[Op]:
    n, m = len(a), len(b)
    head = 0
    while head < n and head < m and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < n - head and tail < m - head and a[n - 1 - tail] == b[m - 1 - tail]:
        tail += 1
    ops: list[Op] = []
    if head:
        ops.append(("equal", 0, head, 0, head))
    mid_a, mid_b = a[head:n - tail], b[head:m - tail]
    if mid_a or mid_b:
        if not mid_a:
            ops.append(("insert", head, head, head, m - tail))
        elif not mid_b:
            ops.append(("delete", head, n - tail, head, head))
        else:
            for tag, i1, i2, j1, j2 in SequenceMatcher(None, mid_a, mid_b,
                                                       autojunk=False).get_opcodes():
                ops.append((tag, i1 + head, i2 + head, j1 + head, j2 + head))
    if tail:
        ops.append(("equal", n - tail, n, m - tail, m))
    return ops


def hunks(ops: list[Op]) -> list[Op]:
    return [o for o in ops if o[0] != "equal"]


def map_line(ops: list[Op], line: int) -> int:
    """Where old line ``line`` is after the diff: the same text when it stayed, else the start
    of what replaced it (the line before a deletion's end, clamped by the caller)."""
    for tag, i1, i2, j1, j2 in ops:
        if i1 <= line < i2:
            if tag == "equal":
                return j1 + (line - i1)
            if j2 > j1:
                return j1 + min(line - i1, j2 - j1 - 1)
            return max(j1 - 1, 0) if j1 >= 1 else 0
    if ops:
        return ops[-1][4]
    return line


def apply(buffer, new: list[str], ops: list[Op] | None = None) -> list[Op]:
    """Make ``buffer.lines`` equal ``new`` through replace(), hunk by hunk from the bottom."""
    from py_vim.io._pos import Pos
    if ops is None:
        ops = opcodes(buffer.lines, new)
    for tag, i1, i2, j1, j2 in reversed(hunks(ops)):
        lines = buffer.lines
        repl = new[j1:j2]
        if i1 < i2 and repl:                      # replace lines i1..i2-1 by repl
            buffer.replace(Pos(i1, 0), Pos(i2 - 1, len(lines[i2 - 1])), "\n".join(repl))
        elif i1 < i2:                             # delete lines i1..i2-1
            if i2 < len(lines):
                buffer.replace(Pos(i1, 0), Pos(i2, 0), "")
            elif i1 > 0:
                buffer.replace(Pos(i1 - 1, len(lines[i1 - 1])), Pos(i2 - 1, len(lines[i2 - 1])), "")
            else:
                buffer.replace(Pos(0, 0), Pos(i2 - 1, len(lines[i2 - 1])), "")
        else:                                     # insert repl before old line i1
            if i1 < len(lines):
                buffer.replace(Pos(i1, 0), Pos(i1, 0), "\n".join(repl) + "\n")
            else:
                last = len(lines) - 1
                buffer.replace(Pos(last, len(lines[last])), Pos(last, len(lines[last])),
                               "\n" + "\n".join(repl))
    if buffer.lines != new:                       # the [""] corner: an empty buffer gaining lines
        buffer.replace(Pos(0, 0), Pos(len(buffer.lines) - 1, len(buffer.lines[-1])),
                       "\n".join(new))
    return ops
