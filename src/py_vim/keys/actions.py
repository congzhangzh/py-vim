"""The named actions (docs/interfaces.v1.md §3): the one list behind the menus, the bottom-bar
buttons, the right-click menu, Simple-mode keys and the mouse. The UI draws ``ACTIONS`` and
calls ``Editor.act(name, **kw)``; it never does an action itself.

Each entry: (name, the i18n label key, the key shown for it in Vim mode, in Simple mode).
"""
from __future__ import annotations

from typing import NamedTuple

from py_vim.core.buffer import Pos
from py_vim.core.registers import Register


class Action(NamedTuple):
    name: str
    label: str          # i18n key (py_vim.ui.i18n), e.g. "act.file.save"
    vim_key: str        # shown in Vim mode ("" when none)
    simple_key: str     # shown in Simple mode


ACTIONS: tuple[Action, ...] = (
    Action("file.save", "act.file.save", "F2 :w", "^S"),
    Action("file.open", "act.file.open", "F3", "F3"),
    Action("file.quit", "act.file.quit", ":q", "^Q"),
    Action("edit.undo", "act.edit.undo", "u", "^Z"),
    Action("edit.redo", "act.edit.redo", "^R", "^Y"),
    Action("edit.cut", "act.edit.cut", "d", "^X"),
    Action("edit.copy", "act.edit.copy", "y", "^C"),
    Action("edit.paste", "act.edit.paste", "p", "^V"),
    Action("edit.select_all", "act.edit.select_all", "ggVG", "^A"),
    Action("search.find", "act.search.find", "/ F7", "^F"),
    Action("search.replace", "act.search.replace", ":s", "^R"),
    Action("search.goto_line", "act.search.goto_line", ":N", "^G"),
    Action("view.split", "act.view.split", ":sp", ""),
    Action("options.mode_toggle", "act.options.mode_toggle", "", ""),
    Action("help.overview", "act.help.overview", "F1", "F1"),
    Action("help.about", "act.help.about", "", ""),
)
# not in the menus, called by the UI with arguments
OTHER_ACTIONS = ("edit.paste_text", "mouse.click", "mouse.drag", "mouse.select_word",
                 "mouse.select_line", "tab.select")
NAMES = frozenset(a.name for a in ACTIONS) | frozenset(OTHER_ACTIONS)


def t(key: str, default: str, **kw) -> str:
    """A string for people, through the UI's i18n when it has the key."""
    try:
        from py_vim.ui.i18n import t as _t
        s = _t(key, **kw)
        if s and s != key:
            return s
    except Exception:   # noqa: BLE001 - the UI's strings not there: English
        pass
    try:
        return default.format(**kw)
    except (KeyError, IndexError):
        return default


class ActionsMixin:
    def act(self, name: str, **kw) -> None:
        """A named action (ACTIONS, OTHER_ACTIONS), from a menu, a button, a key or the mouse."""
        fn = _ACT.get(name)
        # io's file watcher and swap keeper own their actions (io batch 2)
        owner = {"follow": "follower", "swap": "swap"}.get(name.split(".")[0])
        if fn is None and owner and getattr(self, owner, None) is not None:
            getattr(self, owner).act(name)
            return
        if fn is None:
            self.msg(t("msg.unknown_action", "Unknown action: {name}", name=name), "error")
            return
        fn(self, **kw)
        if self.mode not in ("insert", "replace", "cmdline", "simple"):
            self._clamp()

    # -- saving and quitting -----------------------------------------------------------------
    def save(self, buf=None, path: str | None = None, force: bool = False) -> bool:
        """Write a buffer (io's atomic save when it is there); ``force`` is ``:w!`` (a read-only
        file). False with a message on failure."""
        b = buf or self.buf
        target = path or b.path
        if not target:
            self.msg("E32: No file name", "error")
            return False
        try:
            from py_vim.io import files  # type: ignore[attr-defined]
            files.save(b, target, force=force)
        except ImportError:
            _plain_save(b, target)
        except Exception as e:   # noqa: BLE001 - a failed write is a message, not a crash
            if type(e).__name__ == "SaveError" and getattr(e, "code", ""):
                self.msg(str(e), "error")        # io's own E-number and wording (E513 E505 E502)
            else:
                self.msg(f"E212: Can't open file for writing: {e}", "error")
            return False
        b.path = b.path or target
        b.modified = False
        n = len(b.lines)
        self.msg(t("msg.written", '"{name}" {lines}L written', name=target, lines=n))
        return True

    def modified_buffers(self) -> list:
        return [b for b in self.buffers if b.modified]


def _plain_save(b, path: str) -> None:
    """Until io lands: the text in the buffer's encoding, BOM and line ends (no atomic rename)."""
    data = b.eol.join(b.lines) + b.eol
    raw = data.encode(b.encoding or "utf-8")
    if b.bom and (b.encoding or "utf-8").lower().replace("_", "-") in ("utf-8", "utf8"):
        raw = b"\xef\xbb\xbf" + raw
    with open(path, "wb") as f:
        f.write(raw)


# =============================================================================================
# the actions
# =============================================================================================

_ACT: dict = {}


def action(name):
    def deco(fn):
        _ACT[name] = fn
        return fn
    return deco


def _vim(ed) -> bool:
    return ed.mode != "simple" and not ed.options.simple


@action("file.save")
def _save(ed, **kw):
    ed.save(path=kw.get("path"))


@action("file.open")
def _open(ed, **kw):
    path = kw.get("path")
    if path:
        ed._run_ex_or_msg("e " + path.replace(" ", "\\ "))
        return
    ed.feed([":", "e", " "])


@action("file.quit")
def _quit(ed, **kw):
    if kw.get("force"):
        ed.requests.append("app.quit")
        return
    mods = ed.modified_buffers()
    if not mods:
        ed.requests.append("app.quit")
        return
    if ed.mode == "simple" or ed.options.simple:
        if getattr(ed, "_quit_armed", False):
            ed.requests.append("app.quit")
            return
        ed._quit_armed = True
        ed.msg(t("msg.quit_unsaved", "Unsaved changes: Ctrl+S saves, Ctrl+Q again quits without saving"),
               "warning")
        return
    ed.msg("E37: No write since last change (add ! to override)", "error")


@action("edit.undo")
def _undo(ed, **kw):
    if ed.mode == "simple":
        ed._simple_undo(redo=False)
    else:
        _normal_keys(ed, ["u"])


@action("edit.redo")
def _redo(ed, **kw):
    if ed.mode == "simple":
        ed._simple_undo(redo=True)
    else:
        _normal_keys(ed, ["\x12"])


@action("edit.copy")
def _copy(ed, **kw):
    if ed.mode == "simple":
        ed._simple_copy(cut=False)
    elif ed.visual_mode:
        ed.feed(['"', "+", "y"])
    else:
        ed.feed(['"', "+", "y", "y"])


@action("edit.cut")
def _cut(ed, **kw):
    if ed.mode == "simple":
        ed._simple_copy(cut=True)
    elif ed.visual_mode:
        ed.feed(['"', "+", "d"])
    else:
        ed.feed(['"', "+", "d", "d"])


@action("edit.paste")
def _paste(ed, **kw):
    if ed.mode == "simple":
        r = ed.registers.get("+")
        ed._simple_insert(r.text, one_step=True)
    elif ed.mode in ("insert", "replace"):
        ed.feed(["\x12", "+"])
    else:
        ed.feed(['"', "+", "p" if ed.mode == "normal" or ed.visual_mode else "P"])


@action("edit.paste_text")
def _paste_text(ed, **kw):
    """A bracketed paste: typed text in Insert / Simple (one undo step, no auto-indent), put
    like ``"*p`` in Normal / Visual."""
    text = kw.get("text", "").replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        return
    if ed.mode == "simple":
        ed._simple_insert(text, one_step=True)
        return
    if ed.mode in ("insert", "replace"):
        tree = ed.undotree()
        tree.split(ed.cursor)
        p = ed.cursor
        ch = ed.buf.replace(p, p, text)
        ed.cursor = ch.new_end
        tree.split(ed.cursor)
        return
    if ed.mode == "cmdline":
        return
    reg = Register(text, "V" if text.endswith("\n") else "v")
    with ed.undo_block():
        if ed.visual_mode:
            region = ed._visual_region()
            ed._end_visual()
            ed._visual_put(region, None, 1, False, text_reg=reg)
        else:
            ed._put(None, 1, True, text_reg=reg)
    ed._clamp()


@action("edit.select_all")
def _select_all(ed, **kw):
    last = len(ed.lines) - 1
    if ed.mode == "simple":
        ed.visual_start = Pos(0, 0)
        ed.cursor = Pos(last, len(ed.lines[last]))
        ed.simple_selecting = True
        return
    ed.visual_mode = "V"
    ed.mode = "visual_line"
    ed.visual_start = Pos(0, 0)
    ed.cursor = Pos(last, 0)


@action("search.find")
def _find(ed, **kw):
    pat = kw.get("pattern")
    if ed.mode == "simple":
        ed.feed(["\x06"] if pat is None else ["\x06", *pat, "\r"])
        return
    _leave_to_normal(ed)
    ed.feed(["/"] + ([*pat, "\r"] if pat is not None else []))


@action("search.replace")
def _replace(ed, **kw):
    if ed.mode == "simple":
        ed.feed(["\x12"])
        return
    _leave_to_normal(ed)
    ed.feed([":", "%", "s", "/"])


@action("search.goto_line")
def _goto(ed, **kw):
    line = kw.get("line")
    if line is None:
        if ed.mode == "simple":
            ed.feed(["\x07"])
        else:
            _leave_to_normal(ed)
            ed.feed([":"])
        return
    ln = min(max(int(line) - 1, 0), len(ed.lines) - 1)
    ed.set_mark("'", ed.cursor)
    ed.cursor = ed._first_nonblank(ln) if ed.mode != "simple" else Pos(ln, 0)
    if ed.mode == "simple":
        ed.simple_selecting = False


@action("view.split")
def _split(ed, **kw):
    ed.split(vertical=bool(kw.get("vertical")))


@action("options.mode_toggle")
def _toggle(ed, **kw):
    ed.set_simple(not (ed.mode == "simple"))


@action("tab.select")
def _tab_select(ed, **kw):
    ed.select_tab(int(kw.get("index", 0)))


@action("help.overview")
def _help(ed, **kw):
    ed.requests.append("help.overview")


@action("help.about")
def _about(ed, **kw):
    ed.requests.append("help.about")


# -- the mouse ---------------------------------------------------------------------------------

def _pos(ed, kw) -> Pos:
    if kw.get("win") is not None:
        ed.focus(kw["win"])          # interfaces v3 §8: a click makes its window current
    p = kw.get("pos")
    if p is None:
        p = Pos(kw.get("line", 0), kw.get("col", 0))
    ln = min(max(p.line, 0), len(ed.lines) - 1)
    s = ed.lines[ln]
    past = ed.mode in ("insert", "replace", "simple")
    from py_vim.core.chars import cluster_start, last_col
    col = min(max(p.col, 0), len(s) if past else last_col(s))
    return Pos(ln, cluster_start(s, col))


@action("mouse.click")
def _click(ed, **kw):
    p = _pos(ed, kw)
    if ed.mode == "simple":
        ed.simple_selecting = False
        ed.cursor = p
        ed._simple_break()
        return
    if ed.visual_mode:
        ed._end_visual()
    if ed.mode in ("insert", "replace"):
        ed.undotree().split(p)
        ed._ins_start = p
    ed.cursor = p
    ed._update_want()


@action("mouse.drag")
def _drag(ed, **kw):
    p = _pos(ed, kw)
    if ed.mode == "simple":
        if not getattr(ed, "simple_selecting", False):
            ed.visual_start = ed.cursor
            ed.simple_selecting = True
        ed.cursor = p
        return
    if ed.mode in ("insert", "replace"):
        ed.feed(["\x1b"])
    if not ed.visual_mode:
        ed.visual_mode = "v"
        ed.mode = "visual"
        ed.visual_start = ed.cursor
    ed.cursor = p
    ed._update_want()


@action("mouse.select_word")
def _sel_word(ed, **kw):
    p = _pos(ed, kw)
    ed.cursor = p
    r = ed._text_object("iw", 1)
    if r is None or r.kind != "char":
        return
    from py_vim.core.chars import prev_col
    end = Pos(r.end.line, prev_col(ed.lines[r.end.line], r.end.col)) if r.end.col else r.end
    if ed.mode == "simple":
        ed.visual_start = r.start
        ed.cursor = r.end
        ed.simple_selecting = True
        return
    if ed.mode in ("insert", "replace"):
        ed.feed(["\x1b"])
    ed.visual_mode = "v"
    ed.mode = "visual"
    ed.visual_start = r.start
    ed.cursor = end


@action("mouse.select_line")
def _sel_line(ed, **kw):
    p = _pos(ed, kw)
    if ed.mode == "simple":
        ed.visual_start = Pos(p.line, 0)
        nxt = p.line + 1
        ed.cursor = Pos(nxt, 0) if nxt < len(ed.lines) else Pos(p.line, len(ed.lines[p.line]))
        ed.simple_selecting = True
        return
    if ed.mode in ("insert", "replace"):
        ed.feed(["\x1b"])
    ed.visual_mode = "V"
    ed.mode = "visual_line"
    ed.visual_start = Pos(p.line, 0)
    ed.cursor = Pos(p.line, min(p.col, max(len(ed.lines[p.line]) - 1, 0)))


def _leave_to_normal(ed) -> None:
    if ed.mode in ("insert", "replace"):
        ed.feed(["\x1b"])
    elif ed.visual_mode:
        ed.feed(["\x1b"])


def _normal_keys(ed, keys: list[str]) -> None:
    _leave_to_normal(ed)
    ed.feed(keys)
