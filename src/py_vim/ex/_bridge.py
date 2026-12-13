"""The smallest `:` commands, so the first release can save and quit: `:w [file]`, `:w!`,
`:q`, `:q!`, `:wq`, `:x`, `:wa`, `:qa`, `:qa!`, `:wqa`, `:xa` (and their long names).
A bridge by the RM (2026-12-13, for 20261213.1): ex's full `execute` replaces it, then this
file goes. It uses only the engine's frozen API: `save()`, `modified_buffers()`, `requests`.
"""
from __future__ import annotations

import re

from py_vim.ex.errors import ExError

_CMD = re.compile(r"^\s*(w|write|q|quit|wq|x|xit|exit|wa|wall|qa|qall|quita|quitall|wqa|wqall|xa|xall)"
                  r"(!?)(?:\s+(.*?))?\s*$")
_NAMES = {"write": "w", "quit": "q", "xit": "x", "exit": "x", "wall": "wa", "qall": "qa",
          "quita": "qa", "quitall": "qa", "wqall": "wqa", "xall": "wqa", "xa": "wqa"}


def run(editor, line: str) -> bool:
    """Run `line` when it is one of the bridge's commands; False when it is not."""
    m = _CMD.match(line)
    if not m:
        return False
    cmd, bang, arg = _NAMES.get(m.group(1), m.group(1)), m.group(2) == "!", m.group(3) or None
    if cmd == "w":
        editor.save(None, arg)
    elif cmd in ("wq", "x"):
        if (cmd == "wq" or editor.buf.modified or arg) and not editor.save(None, arg):
            return True
        editor.requests.append("app.quit")
    elif cmd == "wa":
        for b in list(editor.modified_buffers()):
            editor.save(b)
    elif cmd == "wqa":
        if all(editor.save(b) for b in list(editor.modified_buffers())):
            editor.requests.append("app.quit")
    elif cmd in ("q", "qa"):
        if not bang and editor.modified_buffers():
            raise ExError(37, "No write since last change (add ! to override)")
        editor.requests.append("app.quit")
    return True
