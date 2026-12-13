"""The menus: what each drop-down holds, the key each item shows (so the menu teaches the keys),
and the right-click menu. Every item runs a target, never code of its own:
- a named action of the Editor (interfaces §3): "file.save", "edit.copy" …;
- "ex:<line>": an Ex command line, through py_vim.ex.execute (":set invnumber");
- "ui:theme:<name>", "ui:lang:<code>", "ui:whatsnew", "view.menubar", "view.syntax",
  "view.debug": the UI's own settings.

The key shown comes from the engine's list (py_vim.keys.actions.ACTIONS: name, label key, the
key in Vim mode, the key in Simple mode) when it has the action, else from the tables below.
"""
from __future__ import annotations

from dataclasses import dataclass

from py_vim.ui.i18n import t

# (label i18n key, target, Vim key, Simple key)
_FILE = [("mi.open", "file.open", "F3", "F3"), ("mi.save", "file.save", "F2 :w", "^S"),
         None, ("mi.quit", "file.quit", ":q", "^Q")]
_EDIT = [("mi.undo", "edit.undo", "u", "^Z"), ("mi.redo", "edit.redo", "^R", "^Y"), None,
         ("mi.cut", "edit.cut", "d", "^X"), ("mi.copy", "edit.copy", "y", "^C"),
         ("mi.paste", "edit.paste", "p", "^V"), None,
         ("mi.select_all", "edit.select_all", "ggVG", "^A")]
_SEARCH = [("mi.find", "search.find", "/ F7", "^F"), ("mi.replace", "search.replace", ":s", "^R"),
           ("mi.goto", "search.goto_line", ":N", "^G")]
_VIEW = [("mi.split", "view.split", ":sp", ""), None,
         ("mi.numbers", "ex:set invnumber", ":set nu", ""),
         ("mi.relative", "ex:set invrelativenumber", ":set rnu", ""),
         ("mi.wrap", "ex:set invwrap", ":set wrap", ""), ("mi.syntax", "view.syntax", "", ""), None,
         ("mi.menubar", "view.menubar", "", ""), ("mi.debug", "view.debug", "F12", "F12")]
_OPTIONS = [("mi.simple", "options.mode_toggle", "", ""), None,
            ("mi.theme_blue", "ui:theme:blue", "", ""), ("mi.theme_dark", "ui:theme:dark", "", ""),
            ("mi.theme_light", "ui:theme:light", "", ""), None,
            ("lang.en", "ui:lang:en", "", ""), ("lang.zh", "ui:lang:zh", "", ""),
            ("lang.ja", "ui:lang:ja", "", ""), ("lang.fr", "ui:lang:fr", "", ""), None,
            ("mi.whatsnew_auto", "ui:whatsnew", "", "")]
_HELP = [("mi.overview", "help.overview", "F1", "F1"), ("mi.whatsnew", "help.whatsnew", "", ""),
         ("mi.about", "help.about", "", "")]
_CONTEXT = [("mi.cut", "edit.cut", "d", "^X"), ("mi.copy", "edit.copy", "y", "^C"),
            ("mi.paste", "edit.paste", "p", "^V"), None,
            ("mi.select_all", "edit.select_all", "ggVG", "^A")]

MENUS = {"file": _FILE, "edit": _EDIT, "search": _SEARCH, "view": _VIEW, "options": _OPTIONS,
         "help": _HELP, "context": _CONTEXT}
ORDER = ("file", "edit", "search", "view", "options", "help")
HOT = {"file": "F", "edit": "E", "search": "S", "view": "V", "options": "O", "help": "H"}


@dataclass(slots=True)
class Item:
    label: str
    target: str
    key: str
    checked: bool | None          # None: not a toggle


def _engine_keys() -> dict[str, tuple[str, str]]:
    """name -> (Vim key, Simple key) from the engine's ACTIONS."""
    try:
        from py_vim.keys.actions import ACTIONS   # the engine's (interfaces §3)
    except ImportError:
        return {}
    out: dict[str, tuple[str, str]] = {}
    for a in ACTIONS:
        name = getattr(a, "name", None) or a[0]
        vim = getattr(a, "vim_key", None) if hasattr(a, "vim_key") else (a[2] if len(a) > 2 else "")
        simple = getattr(a, "simple_key", None) if hasattr(a, "simple_key") else (a[3] if len(a) > 3 else vim)
        out[name] = (vim or "", simple or "")
    return out


def _checked(app, target: str) -> bool | None:
    from py_vim.ui.i18n import lang
    from py_vim.ui.view import opt
    ed = app.editor
    if target.startswith("ex:set inv"):
        return bool(opt(ed, target[len("ex:set inv"):], False))
    if target == "view.menubar":
        return app.state.show_menu
    if target == "view.syntax":
        return app.state.syntax
    if target == "view.debug":
        return app.state.debug
    if target == "ui:whatsnew":
        from py_vim.ui import whatsnew
        return whatsnew.enabled()
    if target == "options.mode_toggle":
        return getattr(ed, "mode", "") == "simple"
    if target.startswith("ui:theme:"):
        return app.theme.name == target[9:]
    if target.startswith("ui:lang:"):
        return lang() == target[8:]
    return None


def items(app, name: str) -> list[Item | None]:
    simple = getattr(app.editor, "mode", "") == "simple"
    engine = _engine_keys()
    out: list[Item | None] = []
    for e in MENUS.get(name, []):
        if e is None:
            out.append(None)
            continue
        label, target, vk, sk = e
        if target in engine:
            vk, sk = engine[target]
        key = sk if simple else vk
        out.append(Item(t(label), target, key, _checked(app, target)))
    return out


def first(entries: list[Item | None], start: int = 0, step: int = 1) -> int:
    """The next selectable entry from `start` in direction `step` (wrapping), skipping lines."""
    n = len(entries)
    if n == 0:
        return 0
    i = start % n
    for _ in range(n):
        if entries[i] is not None:
            return i
        i = (i + step) % n
    return 0
