"""Options, by Vim's names (``options.shiftwidth``, ``options.sw`` the same), with Vim's
``:set`` argument syntax (``"sw=4 et noai ts+=2 invlist list? sw&"``).

The defaults are those of ``vim -Nu NONE`` (tests/oracle/expected.json "options"), plus
py-vim's own (``simple``: the modeless Simple mode, ``mouse``...). Buffer- and window-local
options are kept global for now: one value each.
"""
from __future__ import annotations

from typing import Any

# name: (default, short names)
_DEFS: dict[str, tuple[Any, tuple[str, ...]]] = {
    "autoindent": (False, ("ai",)),
    "backspace": ("indent,eol,start", ("bs",)),
    "clipboard": ("", ("cb",)),
    "cpoptions": ("aABceFsz", ("cpo",)),
    "expandtab": (False, ("et",)),
    "gdefault": (False, ("gd",)),
    "hlsearch": (False, ("hls",)),
    "ignorecase": (False, ("ic",)),
    "incsearch": (False, ("is",)),
    "iskeyword": ("@,48-57,_,192-255", ("isk",)),
    "joinspaces": (True, ("js",)),
    "list": (False, ()),
    "magic": (True, ()),
    "matchpairs": ("(:),{:},[:]", ("mps",)),
    "modified": (False, ("mod",)),
    "nrformats": ("bin,octal,hex", ("nf",)),
    "number": (False, ("nu",)),
    "numberwidth": (4, ("nuw",)),
    "relativenumber": (False, ("rnu",)),
    "numberwidth": (4, ("nuw",)),          # Vim's default; the UI's gutter reads it
    "report": (2, ()),
    "ruler": (False, ("ru",)),
    "scrolloff": (0, ("so",)),
    "selection": ("inclusive", ("sel",)),
    "shiftround": (False, ("sr",)),
    "shiftwidth": (8, ("sw",)),
    "showcmd": (False, ("sc",)),
    "showmode": (True, ("smd",)),
    "sidescroll": (0, ("ss",)),
    "smartcase": (False, ("scs",)),
    "smartindent": (False, ("si",)),
    "softtabstop": (0, ("sts",)),
    "startofline": (True, ("sol",)),
    "tabstop": (8, ("ts",)),
    "textwidth": (0, ("tw",)),
    "tildeop": (False, ("top",)),
    "timeout": (True, ("to",)),
    "timeoutlen": (1000, ("tm",)),
    "maxmapdepth": (1000, ("mmd",)),
    "undolevels": (1000, ("ul",)),
    "virtualedit": ("", ("ve",)),
    "whichwrap": ("b,s", ("ww",)),
    "wrap": (True, ()),
    "wrapscan": (True, ("ws",)),
    # py-vim's own
    "simple": (False, ()),          # the modeless Simple mode (options.mode_toggle)
    "mouse": ("a", ()),
}
_ALIAS = {short: name for name, (_, shorts) in _DEFS.items() for short in shorts}
_ALIAS.update({name: name for name in _DEFS})


class OptionError(ValueError):
    """``:set`` rejected an argument; ``code`` is Vim's E-number ("E518")."""

    def __init__(self, code: str, text: str):
        super().__init__(f"{code}: {text}")
        self.code = code


def full_name(name: str) -> str | None:
    return _ALIAS.get(name)


class Options:
    def __init__(self) -> None:
        object.__setattr__(self, "_v", {n: d for n, (d, _) in _DEFS.items()})

    def __getattr__(self, name: str) -> Any:
        full = _ALIAS.get(name)
        if full is None:
            raise AttributeError(name)
        return self._v[full]

    def __setattr__(self, name: str, value: Any) -> None:
        full = _ALIAS.get(name)
        if full is None:
            raise AttributeError(name)
        self._v[full] = value

    def get(self, name: str) -> Any:
        return getattr(self, name)

    def names(self) -> list[str]:
        return sorted(self._v)

    def flag(self, name: str, ch: str) -> bool:
        """A one-letter flag of a flag list option ('cpoptions' has 'w'?)."""
        return ch in self._v[_ALIAS[name]]

    def set(self, arg: str) -> list[str]:
        """Apply a ``:set`` argument string; returns the lines ``:set x?`` asks to show."""
        shown: list[str] = []
        for item in _split_args(arg):
            shown.extend(self._set_one(item))
        return shown

    def _set_one(self, item: str) -> list[str]:
        for op in ("+=", "-=", "^=", "=", ":"):
            if op in item:
                name, val = item.split(op, 1)
                break
        else:
            name, op, val = item, "", ""
        if not op:
            show = name.endswith("?")
            reset = name.endswith("&")
            toggle = name.endswith("!")
            base = name.rstrip("?&!")
            if base.startswith("inv"):
                base, toggle = base[3:], True
            neg = False
            full = _ALIAS.get(base)
            if full is None and base.startswith("no") and _ALIAS.get(base[2:]):
                full, neg = _ALIAS[base[2:]], True
            if full is None:
                raise OptionError("E518", f"Unknown option: {base}")
            cur = self._v[full]
            if show or (not isinstance(cur, bool) and not reset):
                if isinstance(cur, bool):
                    return [("" if cur else "no") + full]
                return [f"{full}={cur}"]
            if reset:
                self._v[full] = _DEFS[full][0]
            elif not isinstance(cur, bool):
                raise OptionError("E474", f"Invalid argument: {item}")
            elif toggle:
                self._v[full] = not cur
            else:
                self._v[full] = not neg
            return []
        full = _ALIAS.get(name)
        if full is None:
            raise OptionError("E518", f"Unknown option: {name}")
        cur = self._v[full]
        if isinstance(cur, bool):
            raise OptionError("E474", f"Invalid argument: {item}")
        if isinstance(cur, int):
            try:
                n = int(val)
            except ValueError:
                raise OptionError("E521", f"Number required after =: {item}") from None
            new = {"=": n, ":": n, "+=": cur + n, "-=": cur - n, "^=": cur * n}[op]
            if new < 0 and full in ("shiftwidth", "tabstop", "textwidth", "undolevels"):
                raise OptionError("E487", "Argument must be positive")
            if full == "tabstop" and new == 0:
                raise OptionError("E487", "Argument must be positive")
            self._v[full] = new
            return []
        if op in ("=", ":"):
            self._v[full] = val
        elif op == "+=":
            self._v[full] = (cur + "," + val) if cur and "," in _DEFS[full][0] + cur else cur + val
        elif op == "^=":
            self._v[full] = (val + "," + cur) if cur else val
        else:
            parts = cur.split(",")
            self._v[full] = ",".join(p for p in parts if p != val) if val in parts else cur.replace(val, "", 1)
        return []


def _split_args(arg: str) -> list[str]:
    """Split on blanks not escaped with a backslash."""
    out: list[str] = []
    cur: list[str] = []
    i = 0
    while i < len(arg):
        c = arg[i]
        if c == "\\" and i + 1 < len(arg):
            cur.append(arg[i + 1])
            i += 2
            continue
        if c in " \t":
            if cur:
                out.append("".join(cur))
                cur = []
        else:
            cur.append(c)
        i += 1
    if cur:
        out.append("".join(cur))
    return out
