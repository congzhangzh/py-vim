"""The IPC protocol: one JSON object per line each way. Owner: comp-io (interfaces.v1.md §5).
From py-htop's src/py_htop/ipc/proto.py @ 133933a, keys rewritten for Vim's key notation.

Requests and answers:
  {"cmd": "hello"}                  -> {"pid", "version", "frames", "cols", "rows"}
                                       version: null before the first frame (importlib.metadata
                                       costs ~60 ms: never in a start)
  {"cmd": "screen"}                 -> {"rows": [...]}            the screen as text
  {"cmd": "state"}                  -> {"mode", "cursor": [line, col] (1-based, col in
                                       characters, as Vim's getcharpos), "buffer": {"path",
                                       "lines", "modified", "changedtick", "encoding", "bom",
                                       "eol": "LF"|"CRLF"}, "cmdline", "showcmd", "messages":
                                       [[text, kind], ...], "windows", "tabs"}
  {"cmd": "state", "text": true}    -> the same + "text": the buffer's lines
  {"cmd": "state", "changes": true} -> the same + "changes": io.gutter's [first, last, kind]
                                       (0-based lines); "banner" (follow's conflict: null or
                                       {"path", "gone"}) and "swap_found" (a crashed
                                       session's work: null or {"pid", "lines"}) always
  {"cmd": "timings"}                -> the app's Timings.as_dict()
  {"cmd": "keys", "keys": "ciwX<Esc>"}      Vim key notation (py_vim.keys.notation); a list
                                       of strings is joined. -> {"ok": true, "n": <tokens>}
  {"cmd": "keys", "text": "a<b"}    literal text, each character a key ("<" is no notation)
  {"cmd": "act", "name": "file.save", "kw": {...}}   a named action (Editor.act) -> {"ok": true}
                                       follow.keep|take|compare and swap.recover|discard go
                                       to io's Follower / Keeper (editor.follower, .swap)
  {"cmd": "resize", "cols": 100, "rows": 30} -> {"ok": true}
Anything wrong -> {"error": "<what>"}; the app never stops for a bad request.
`screen` and `state` asked after `keys`, `act` or `resize` wait for the next frame drawn, so a
client reads what its keys did (read-after-write), at most FRESH_WAIT seconds.

The app served (ui's App, or ipc.headless.MiniApp until it lands) has: `screen.text()`,
`screen.cols/rows`, `timings.frames`, `timings.as_dict()`, `editor` (interfaces §3),
`feed_keys(notation)`, `handle(event)`, `state.quit`, `step(timeout)`.
"""
from __future__ import annotations

import json
from typing import Any

FRESH_WAIT = 2.0                  # seconds a screen/state waits for the frame after keys
MAX_LINE = 1 << 20                # a request longer than this is refused


def encode(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":")).encode(
        "utf-8") + b"\n"


def decode(line: bytes) -> Any:
    return json.loads(line.decode("utf-8"))


def literal(text: str) -> str:
    """Literal text as key notation: every character a key, `<` included."""
    return text.replace("<", "<lt>")


def editor_state(editor, text: bool = False, changes: bool = False) -> dict:
    """The state an agent checks, read from the Editor's FROZEN surface (interfaces §3)."""
    win = editor.win
    buf = win.buffer
    line, col = _pos(win.cursor)
    d: dict[str, Any] = {
        "mode": editor.mode,
        "cursor": [line + 1, col + 1],
        "buffer": {"path": buf.path, "lines": len(buf.lines), "modified": bool(buf.modified),
                   "changedtick": buf.changedtick, "encoding": buf.encoding,
                   "bom": bool(buf.bom), "eol": "CRLF" if buf.eol == "\r\n" else "LF"},
        "cmdline": getattr(editor, "cmdline", None),
        "showcmd": getattr(editor, "showcmd", ""),
        "messages": [_msg(m) for m in getattr(editor, "messages", [])],
    }
    tabs = getattr(editor, "tabs", None)
    if tabs is not None:
        d["tabs"] = len(tabs)
        tab = getattr(editor, "tab", None)
        wins = getattr(tab, "windows", None)
        if wins is not None:
            d["windows"] = len(wins)
    if text:
        d["text"] = list(buf.lines)
    if changes:
        from py_vim.io import gutter
        d["changes"] = [list(m) for m in gutter.changes(buf)]
    fol = getattr(editor, "follower", None)
    c = fol.banner(buf) if fol is not None else None
    d["banner"] = None if c is None else {"path": c.path, "gone": c.disk is None}
    sw = getattr(editor, "swap", None)
    f = sw.found(buf) if sw is not None else None
    d["swap_found"] = None if f is None else {"pid": f.pid, "lines": len(f.lines)}
    return d


def _pos(p) -> tuple[int, int]:
    """(line, col) of a Pos: the engine's NamedTuple, a dataclass, or a plain tuple."""
    if hasattr(p, "line"):
        return p.line, p.col
    return p[0], p[1]


def _msg(m) -> list:
    if isinstance(m, (list, tuple)):
        return [str(m[0]), str(m[1]) if len(m) > 1 else "info"]
    return [str(getattr(m, "text", m)), str(getattr(m, "kind", "info"))]


class Answerer:
    """Answers requests against an app, on the app's own thread (from Server.poll)."""

    def __init__(self, app) -> None:
        self.app = app
        self.fresh_after: int | None = None     # the frame count a reader must wait for
        self._version: str | None = None        # py_vim.version(), once, after frame 1

    def ready(self, req: Any, waited: float) -> bool:
        """False while a screen/state must wait for the frame after the last keys."""
        if not isinstance(req, dict) or req.get("cmd") not in ("screen", "state") \
                or self.fresh_after is None:
            return True
        return self.app.timings.frames >= self.fresh_after or waited >= FRESH_WAIT

    def answer(self, req: Any) -> dict:
        try:
            return self._answer(req)
        except Exception as e:                       # never let a request stop the app
            return {"error": f"{type(e).__name__}: {e}"}

    def _changed(self) -> None:
        self.fresh_after = self.app.timings.frames + 1

    def _answer(self, req: Any) -> dict:
        if not isinstance(req, dict):
            return {"error": "a request is a JSON object"}
        app, cmd = self.app, req.get("cmd")
        if cmd == "hello":
            import os
            frames = app.timings.frames
            if self._version is None and frames >= 1:
                from py_vim import version
                self._version = version()
            return {"pid": os.getpid(), "version": self._version, "frames": frames,
                    "cols": app.screen.cols, "rows": app.screen.rows}
        if cmd == "screen":
            return {"rows": [r.rstrip() for r in app.screen.text()]}
        if cmd == "state":
            return editor_state(app.editor, text=bool(req.get("text")),
                                changes=bool(req.get("changes")))
        if cmd == "timings":
            return app.timings.as_dict()
        if cmd == "keys":
            if "text" in req:
                if not isinstance(req["text"], str):
                    return {"error": "keys: text is a string"}
                keys = literal(req["text"])
            else:
                keys = req.get("keys")
                if isinstance(keys, list) and all(isinstance(k, str) for k in keys):
                    keys = "".join(keys)
                if not isinstance(keys, str) or not keys:
                    return {"error": "keys: Vim key notation, e.g. \"ihello<Esc>\""}
            from py_vim.keys.notation import parse
            n = len(parse(keys))                     # a bad notation fails before any key
            app.feed_keys(keys)
            self._changed()
            return {"ok": True, "n": n}
        if cmd == "act":
            name, kw = req.get("name"), req.get("kw") or {}
            if not isinstance(name, str) or not isinstance(kw, dict):
                return {"error": "act: a name and a kw object"}
            owner = {"follow": "follower", "swap": "swap"}.get(name.split(".")[0])
            if owner is not None and getattr(app.editor, owner, None) is not None:
                if not getattr(app.editor, owner).act(name):
                    return {"error": f"act: {name}: nothing to answer"}
            else:
                app.editor.act(name, **kw)
            self._changed()
            return {"ok": True}
        if cmd == "resize":
            from py_vim.term.input import Resize
            cols, rows = int(req.get("cols", 0)), int(req.get("rows", 0))
            if not (1 <= cols <= 1000 and 1 <= rows <= 1000):
                return {"error": "resize: cols and rows in 1..1000"}
            app.handle(Resize(cols, rows))
            self._changed()
            return {"ok": True}
        return {"error": f"unknown cmd: {cmd!r}"}
