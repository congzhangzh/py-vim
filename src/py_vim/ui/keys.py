"""From what the terminal sent (term.input.Key) to what the engine eats (Vim key tokens,
interfaces §1), and the few keys the UI takes for itself first.

A token is one character (control characters included: Ctrl+R is "\\x12", Esc "\\x1b", Enter
"\\r") or, for a key with none, its canonical Vim name: "<Up>", "<S-Left>", "<C-Home>", "<F5>",
"<M-x>". The UI's own keys (UI_KEYS) become named actions: F1 help, F2 save, F3 open, F7 find,
F10 the menu; they work in every mode and Vim leaves them free. Ctrl+Z is the engine's
(interfaces v2 §7: in Vim's modes it posts app.suspend, in Simple mode it undoes).
"""
from __future__ import annotations

from py_vim.keys.notation import parse
from py_vim.term.input import Key

_NAMES = {"up": "Up", "down": "Down", "left": "Left", "right": "Right", "home": "Home",
          "end": "End", "pgup": "PageUp", "pgdn": "PageDown", "insert": "Insert",
          "delete": "Del", "begin": "Home", **{f"f{i}": f"F{i}" for i in range(1, 13)}}
_CHARS = {"enter": "\r", "esc": "\x1b", "tab": "\t", "backspace": "\x08", "space": " "}
_CHAR_NAMES = {"\r": "CR", "\x1b": "Esc", "\t": "Tab", "\x08": "BS", " ": "Space"}

UI_KEYS = {"f1": "help.overview", "f2": "file.save", "f3": "file.open", "f7": "search.find",
           "f10": "menu.open", "f12": "view.debug"}


def token(k: Key) -> str | None:
    """The Vim token for a key (None for one Vim has no name for). With modifiers the key is
    spelled in notation and parsed by keys.notation, so a key typed and the same key written
    in a test or sent over IPC are one token."""
    name = k.key
    if name in _NAMES:
        base = _NAMES[name]
    elif name in _CHARS or len(name) == 1:
        ch = _CHARS.get(name, name)
        if not (k.ctrl or k.alt or (k.shift and ch == "\t")):
            return ch
        base = _CHAR_NAMES.get(ch) or {"<": "lt", "\\": "Bslash", "|": "Bar"}.get(ch, ch)
        if base == "-":
            return None
    else:
        return None
    mods = "".join(m + "-" for m, on in (("C", k.ctrl), ("S", k.shift), ("M", k.alt)) if on)
    toks = parse(f"<{mods}{base}>")
    return toks[0] if len(toks) == 1 else None


def ui_action(k: Key, mode: str) -> str | None:
    """The named action the UI runs itself for this key, before the engine sees it."""
    if not (k.ctrl or k.alt or k.shift) and k.key in UI_KEYS:
        return UI_KEYS[k.key]
    return None


# a token back to a key, for the IPC's keys while a menu or the overview has the keys
_TOKEN_KEYS = {"\x1b": Key("esc"), "\r": Key("enter"), " ": Key("space"), "\t": Key("tab"),
               "<Up>": Key("up"), "<Down>": Key("down"), "<Left>": Key("left"), "<Right>": Key("right"),
               "<Home>": Key("home"), "<End>": Key("end"),
               **{f"<F{i}>": Key(f"f{i}") for i in range(1, 13)}}


def key_of(tok: str) -> Key:
    if tok in _TOKEN_KEYS:
        return _TOKEN_KEYS[tok]
    if tok.startswith("<M-") and len(tok) == 5:
        return Key(tok[3], alt=True)
    return Key(tok)
