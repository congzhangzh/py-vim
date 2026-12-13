"""Vim's key notation (`:help key-notation`), the one way keys are written in tests, mappings and
the IPC's send-keys: ``"ciwX<Esc>"``, ``"<C-r>"``, ``":s/a/b/<CR>"``.

FROZEN (docs/interfaces.v1.md). The editing engine reads keys as a list of tokens: a token is one
character (control characters included: ``<C-r>`` is ``"\\x12"``, ``<Esc>`` is ``"\\x1b"``,
``<CR>`` is ``"\\r"``) or, for a key that has no character, its canonical name in angle
brackets (``"<Up>"``, ``"<S-Left>"``, ``"<F5>"``, ``"<C-Home>"``).

`release/vim_oracle.py` uses `vim_dq()` to hand the very same keys to real Vim, so a test's keys
mean the same thing to both.
"""
from __future__ import annotations

# name (lower case) -> the character it stands for
_CHARS = {
    "esc": "\x1b", "cr": "\r", "return": "\r", "enter": "\r", "nl": "\n", "lf": "\n",
    "tab": "\t", "bs": "\x08", "space": " ", "lt": "<", "bar": "|", "bslash": "\\",
    "nul": "\x00",
}
# keys with no character: lower case -> canonical spelling
_NAMED = {n.lower(): n for n in (
    "Up", "Down", "Left", "Right", "Home", "End", "PageUp", "PageDown", "Insert", "Del",
    *(f"F{i}" for i in range(1, 13)),
)}
_NAMED["delete"] = "Del"
_MODS = {"c": "C", "s": "S", "m": "M", "a": "M"}   # <A-x> is <M-x>


def _token(body: str) -> str | None:
    """The token for the text between < and >, or None when it is no key name (then the < is
    a plain character, as in Vim)."""
    parts = body.split("-")
    mods: list[str] = []
    while len(parts) > 1 and len(parts[0]) == 1 and parts[0].lower() in _MODS:
        mods.append(_MODS[parts.pop(0).lower()])
    name = "-".join(parts)
    if not name:
        return None
    low = name.lower()
    if low in _NAMED:
        base = _NAMED[low]
    elif low in _CHARS:
        base = _CHARS[low]
    elif len(name) == 1:
        base = name
    else:
        return None
    if not mods:
        return base if len(base) == 1 else f"<{base}>"
    if mods == ["C"] and len(base) == 1 and base.isascii():
        c = base.upper()
        if "@" <= c <= "_":                      # <C-a> .. <C-z>, <C-[> = Esc, <C-@> = NUL
            return chr(ord(c) - 64)
        if c == "?":
            return "\x7f"
    if mods == ["S"] and len(base) == 1 and base.isascii() and base.isprintable():
        return base.upper() if base.isalpha() else base
    order = "".join(m for m in "CSM" if m in mods)
    return f"<{'-'.join(order)}-{_CHAR_NAMES.get(base, base)}>"


_CHAR_NAMES = {"\x1b": "Esc", "\r": "CR", "\t": "Tab", "\x08": "BS", " ": "Space", "\n": "NL",
               "<": "lt", "|": "Bar", "\\": "Bslash"}


def parse(keys: str) -> list[str]:
    """``"d2w<C-r>."`` -> ``["d", "2", "w", "\\x12", "."]``."""
    out: list[str] = []
    i = 0
    while i < len(keys):
        c = keys[i]
        if c == "<":
            j = keys.find(">", i + 1)
            if j > i + 1:
                tok = _token(keys[i + 1:j])
                if tok is not None:
                    out.append(tok)
                    i = j + 1
                    continue
        out.append(c)
        i += 1
    return out


def vim_dq(keys: str) -> str:
    """The keys as the body of a Vim double-quoted string (``"\\<Esc>"``), for feedkeys()."""
    out: list[str] = []
    i = 0
    while i < len(keys):
        c = keys[i]
        if c == "<":
            j = keys.find(">", i + 1)
            if j > i + 1 and _token(keys[i + 1:j]) is not None:
                out.append("\\" + keys[i:j + 1])
                i = j + 1
                continue
        out.append({"\\": "\\\\", '"': '\\"'}.get(c, c))
        i += 1
    return "".join(out)
