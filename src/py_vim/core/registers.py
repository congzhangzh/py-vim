"""Registers (``:help registers``): ``"`` ``0-9`` ``-`` ``a-z`` (``A-Z`` append) ``_`` ``/``
``:`` ``.`` ``+`` ``*``.

A register holds Vim's getreg() text and getregtype() type: ``v`` (characters), ``V`` (lines:
the text ends in ``"\\n"``) or ``"\\x16<width>"`` (a block: lines joined by ``"\\n"``, no
trailing newline). ``"+`` and ``"*`` go to io's clipboard when it is there.

Who writes where (as Vim does, measured by the oracle):

- a yank: the named register if one was given, else ``"0``;
- a delete or change: the named register if one was given; a linewise or multi-line delete
  (or one over ``% ( ) ` / ? n N { }``) also shifts ``"1``..``"9`` and lands in ``"1``; any
  other unnamed delete lands in ``"-``;
- ``""`` names the register written last (``"_`` never changes it).
"""
from __future__ import annotations

from dataclasses import dataclass

BLOCK = "\x16"


@dataclass(slots=True)
class Register:
    text: str = ""
    type: str = ""          # "", "v", "V", "\x16<width>"

    @property
    def linewise(self) -> bool:
        return self.type == "V"

    @property
    def blockwise(self) -> bool:
        return self.type.startswith(BLOCK)

    def lines(self) -> list[str]:
        """The text as lines (a linewise text's last "\\n" dropped)."""
        t = self.text[:-1] if self.type == "V" and self.text.endswith("\n") else self.text
        return t.split("\n")


def block_type(lines: list[str]) -> str:
    from py_vim.term.text import width
    return BLOCK + str(max((width(s) for s in lines), default=0))


def _clipboard():
    try:
        from py_vim.io import clipboard  # type: ignore[attr-defined]
    except Exception:   # noqa: BLE001 - io not there yet: keep "+ and "* in memory
        return None
    return clipboard


class Registers:
    WRITABLE = set('"0123456789-abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_+*/')
    READABLE = WRITABLE | set(".:%#=")

    def __init__(self) -> None:
        self._r: dict[str, Register] = {}
        self.unnamed = "0"          # the register "" stands for
        self.use_clipboard = True   # False in tests: "+ and "* stay in memory

    # -- reading ----------------------------------------------------------------------------
    def get(self, name: str = '"') -> Register:
        """The register's content (an empty Register when unset)."""
        if name == '"':
            name = self.unnamed
        name = name.lower()
        if name in "+*" and self.use_clipboard:
            cb = _clipboard()
            if cb is not None:
                try:
                    got = cb.get()
                except Exception:   # noqa: BLE001 - the clipboard failing is not an edit failing
                    got = None
                if got is not None:
                    text, typ = got if isinstance(got, tuple) else (got, "")
                    if not typ:
                        typ = "V" if text.endswith("\n") else "v"
                    return Register(text, typ)
        return self._r.get(name, Register())

    def getreg(self, name: str) -> tuple[str, str]:
        r = self.get(name)
        return r.text, r.type

    # -- writing ----------------------------------------------------------------------------
    def set(self, name: str, text: str, type_: str, follow: bool = True) -> None:
        """Write one register (an upper-case name appends), no shifting; ``""`` follows it
        (unless ``follow`` is False: a recorded macro leaves ``""`` alone)."""
        if name == "_":
            return
        if name == '"':
            name = "0" if self.unnamed == "0" else self.unnamed
        if name.isupper():
            low = name.lower()
            old = self._r.get(low)
            if old and old.text:
                text, type_ = _append(old, text, type_)
            name = low
        if type_ == "V" and not text.endswith("\n"):
            text += "\n"
        self._r[name] = Register(text, type_)
        if name in "+*" and self.use_clipboard:
            cb = _clipboard()
            if cb is not None:
                try:
                    cb.set(text, type_)
                except Exception:   # noqa: BLE001
                    pass
        if name not in "/:." and follow:
            self.unnamed = name

    def yank(self, name: str | None, text: str, type_: str) -> None:
        if name == "_":
            return
        if name and name != '"':
            self.set(name, text, type_)
            return
        self.set("0", text, type_)

    def delete(self, name: str | None, text: str, type_: str, big: bool) -> None:
        """A delete or change put ``text`` away. ``big``: one of the motions that always use
        ``"1`` (``% ( ) ` / ? n N { }``). A linewise or multi-line text always shifts into
        ``"1``; a text within one line goes to ``"-`` (and to ``"1`` too when ``big``)."""
        if name == "_":
            return
        named = bool(name) and name != '"'
        multi = type_ == "V" or "\n" in text
        if named:
            self.set(name, text, type_)
        if multi or (big and not named):
            for i in range(9, 1, -1):
                prev = self._r.get(str(i - 1))
                if prev is not None:
                    self._r[str(i)] = prev
            self._r["1"] = Register(text + ("\n" if type_ == "V" and not text.endswith("\n") else ""),
                                    type_)
            if not named:
                self.unnamed = "1"
        if not named and not multi:
            self.set("-", text, type_)
            if big:
                self.unnamed = "1"
        if named:
            self.unnamed = name.lower()

    def oracle(self) -> dict[str, list[str]]:
        """The registers as tests/oracle records them."""
        out = {}
        for n in ['"', "0", "1", "-"]:
            r = self.get(n)
            out[n] = [r.text, r.type]
        for n in "abcdefghijklmnopqrstuvwxyz":
            r = self._r.get(n)
            if r is not None and r.text:
                out[n] = [r.text, r.type]
        return out


def _append(old: Register, text: str, type_: str) -> tuple[str, str]:
    """Vim's rule for an upper-case register: a line-wise part makes the whole line-wise."""
    if old.type == "V":
        if type_ == "V":
            return old.text + text, "V"
        return old.text + text + "\n", "V"
    if type_ == "V":
        return old.text + "\n" + text, "V"
    if old.blockwise or type_.startswith(BLOCK):
        lines = old.text.split("\n") + text.split("\n")
        return "\n".join(lines), block_type(lines)
    return old.text + text, old.type or type_
