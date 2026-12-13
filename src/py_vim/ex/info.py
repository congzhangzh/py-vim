"""``:undo :redo :marks :reg[isters] :di[splay] :mes[sages]``.

The listings are Vim's (measured: ``execute('marks')``, ``execute('reg')``), one message per line.
"""
from __future__ import annotations

from py_vim.ex.errors import ExError

# -- :undo :redo -------------------------------------------------------------------------------


def undo(editor, cmd) -> None:
    """``:u`` is ``u`` and ``:red`` is Ctrl-R, the engine's own keys (same cursor, same
    messages). ``:undo N`` (jump to change N) is not here."""
    if cmd.arg.strip():
        raise ExError(319, "Sorry, the command is not available in this version")
    editor.normal(["u" if cmd.name == "undo" else "\x12"])


# -- :marks ----------------------------------------------------------------------------------

_ORDER = "'" + "abcdefghijklmnopqrstuvwxyz" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "0123456789" + \
    "\"[]^.<>"


def _mark_pos(editor, name: str):
    """(line, col, text or file name) of a mark, or None."""
    if name.isupper() or name.isdigit():
        got = getattr(editor, "global_marks", {}).get(name)
        if not got:
            return None
        buf, p = got
        if buf is editor.buf:
            return p.line, p.col, editor.lines[min(p.line, len(editor.lines) - 1)].lstrip()
        return p.line, p.col, buf.path or "[No Name]"
    p = editor.marks().get(name)
    if p is None:
        return None
    return p.line, p.col, editor.lines[min(p.line, len(editor.lines) - 1)].lstrip()


def marks(editor, cmd) -> None:
    want = cmd.arg.replace(" ", "")
    rows = []
    for name in _ORDER:
        if want and name not in want:
            continue
        got = _mark_pos(editor, name)
        if got is None:
            continue
        line, col, text = got
        rows.append(f" {name} {line + 1:>6} {col:>4} {_show(text)}")
    if not rows:
        if want:
            raise ExError(283, f'No marks matching "{want}"')
        return
    editor.msg("mark line  col file/text")
    for r in rows:
        editor.msg(r)


# -- :reg ------------------------------------------------------------------------------------

_REGS = '"0123456789abcdefghijklmnopqrstuvwxyz-*+.:%#/'


def _show(text: str) -> str:
    """Vim's printable form: a control character as ^X, newline as ^J."""
    out = []
    for c in text:
        o = ord(c)
        if o < 32:
            out.append("^" + chr(o + 64))
        elif o == 127:
            out.append("^?")
        else:
            out.append(c)
    return "".join(out)


def _reg_content(editor, name: str) -> tuple[str, str] | None:
    if name == "%":
        p = editor.buf.path
        return (p, "v") if p else None
    if name == "#":
        from py_vim.ex.substitute import state
        alt = getattr(state(editor), "alt", None)
        return (alt.path, "v") if alt is not None and alt.path else None
    if name == "/":
        pat = getattr(editor, "last_pattern", None)
        if pat:
            return pat, "v"
    try:
        r = editor.registers.get(name)
    except Exception:   # noqa: BLE001 - the clipboard failing hides "+ and "*, as Vim does
        return None
    if not r.text:
        return None
    return r.text, r.type


def registers(editor, cmd) -> None:
    want = cmd.arg.replace(" ", "")
    rows = []
    for name in _REGS:
        if want and name not in want and not (name == '"' and '"' in want):
            continue
        got = _reg_content(editor, name)
        if got is None:
            continue
        text, typ = got
        kind = "l" if typ == "V" else "b" if typ.startswith("\x16") else "c"
        rows.append(f"  {kind}  \"{name}   {_show(text)}")
    editor.msg("Type Name Content")
    for r in rows:
        editor.msg(r)


# -- :messages -------------------------------------------------------------------------------

def messages(editor, cmd) -> None:
    """The message history again; ``:messages clear`` empties it."""
    a = cmd.arg.strip()
    if a == "clear":
        del editor.messages[:]
        return
    if a:
        raise ExError(474, "Invalid argument")
    for m in list(editor.messages):
        editor.msg(m.text, m.kind)


# -- :syntax :colorscheme --------------------------------------------------------------------
# Kept where Vim keeps them, as variables the UI reads: g:syntax_on (set while on) and
# g:colors_name (the scheme). The schemes are the UI's themes; "default" is its blue one.

SCHEMES = ("blue", "dark", "light", "default")


def syntax(editor, cmd) -> None:
    a = cmd.arg.strip()
    if a in ("on", "enable"):
        editor.vars["syntax_on"] = "1"
    elif a in ("off", "clear", "manual"):
        editor.vars.pop("syntax_on", None)
    elif not a:
        editor.msg("syntax on" if "syntax_on" in editor.vars else "syntax off")
    else:
        raise ExError(410, f"Invalid :syntax subcommand: {a}")


def colorscheme(editor, cmd) -> None:
    a = cmd.arg.strip()
    if not a:
        editor.msg(editor.vars.get("colors_name", "default"))
        return
    if a not in SCHEMES:
        raise ExError(185, f"Cannot find color scheme '{a}'")
    editor.vars["colors_name"] = a
