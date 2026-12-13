"""`file:line[:col]` as agents and compilers print it. Owner: comp-io (interfaces.v1.md §5, FROZEN:
`parse(arg) -> (path, line|None, col|None)`).

    parse("src/app.py")          -> ("src/app.py", None, None)
    parse("src/app.py:120")      -> ("src/app.py", 120, None)
    parse("src/app.py:120:5")    -> ("src/app.py", 120, 5)
    parse("src/app.py:120:5:")   -> ("src/app.py", 120, 5)   # grep -n / gcc's "file:l:c: msg"
    parse("C:\\x\\a.py:3")       -> ("C:\\x\\a.py", 3, None)  # a drive letter is no location

Line and column are 1-based as printed (col counts characters, as Vim's `getcharpos`); the
caller clamps them to the buffer. Which wins when both readings are possible:
  1. the whole argument names a file that exists (a real `notes:12`) -> that file, no location;
  2. `a:12:5` where the file `a:12` exists and `a` does not -> `a:12`, line 5;
  3. otherwise the location reading, whether or not the file exists yet (an agent's path to a
     file about to be made is far more likely than a new file named `x:12`).
"""
from __future__ import annotations

import os
import re

_LOC = re.compile(r"^(?P<path>.+?):(?P<line>\d+)(?::(?P<col>\d+))?:?$")


def parse(arg: str) -> tuple[str, int | None, int | None]:
    m = _LOC.match(arg)
    if m is None or os.path.exists(arg):
        return arg, None, None
    path = m.group("path")
    if _is_drive(path):                          # "C:12": a Windows drive-relative path
        return arg, None, None
    line, col = m.group("line"), m.group("col")
    if col and not os.path.exists(path) and os.path.exists(f"{path}:{line}"):
        return f"{path}:{line}", int(col), None
    return path, int(line), int(col) if col else None


def _is_drive(path: str) -> bool:
    return len(path) == 1 and path.isalpha()
