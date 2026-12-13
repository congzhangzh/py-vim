"""Mappings: the ``:map`` family's table and arguments, and how keys in the typeahead are replaced.

Modes are Vim's letters: ``n`` Normal, ``x`` Visual, ``s`` Select, ``o`` Operator-pending, ``i``
Insert (and Replace), ``c`` the command line, ``l`` language (kept, not used). ``:map`` is
``nxso``, ``:map!`` is ``ic``, ``:vmap`` is ``xs``.

What is mapped (measured on Vim 9.2): the first key of a command and its count digits (but not a
``0`` after a count), the key after an operator, every key in Insert mode and on the command line.
Never a character argument (``f``x, ``r``x, ``"``x, ``m``x) nor the key after ``g z [ ] Ctrl-W``.
An rhs that starts with its own lhs does not map that part again; ``noremap`` maps nothing of its
rhs; a mapping that keeps producing mappings stops at 'maxmapdepth' with E223.

ex owns the ``:`` line and sends the family here: ``editor.map_command(name, bang, arg)`` with the
full command name (``"nnoremap"``), and ``editor.let_command(arg)`` for ``:let mapleader = ","``.
``MAP_COMMANDS`` lists the names with their shortest forms, as ex's table writes them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from py_vim.keys import notation

MAP_COMMANDS = (
    "map", "nm[ap]", "vm[ap]", "xm[ap]", "smap", "om[ap]", "im[ap]", "lm[ap]", "cm[ap]",
    "no[remap]", "nn[oremap]", "vn[oremap]", "xn[oremap]", "snor[emap]", "ono[remap]",
    "ino[remap]", "ln[oremap]", "cno[remap]",
    "unm[ap]", "nun[map]", "vu[nmap]", "xu[nmap]", "sunm[ap]", "ou[nmap]", "iu[nmap]",
    "lu[nmap]", "cu[nmap]",
    "mapc[lear]", "nmapc[lear]", "vmapc[lear]", "xmapc[lear]", "smapc[lear]", "omapc[lear]",
    "imapc[lear]", "lmapc[lear]", "cmapc[lear]",
)
VAR_COMMANDS = ("let", "unl[et]")

ALL_MODES = "nxsoicl"
NOREMAP = 1          # typeahead flags: this key is not mapped again
FROM_MAP = 2         # ... it came out of a mapping (counts towards 'maxmapdepth')


def _full(spec: str) -> tuple[str, str]:
    short, _, rest = spec.partition("[")
    return short + rest.rstrip("]"), short


_NAMES = dict(_full(s) for s in MAP_COMMANDS + VAR_COMMANDS)


def lookup(name: str) -> str | None:
    """The full name of a map-family (or let) command ``name`` abbreviates, or None."""
    if name in _NAMES:
        return name
    for full, short in _NAMES.items():
        if full.startswith(name) and name.startswith(short):
            return full
    return None


@dataclass
class Mapping:
    lhs: tuple[str, ...]
    rhs: tuple[str, ...]
    noremap: bool = False
    silent: bool = False
    nowait: bool = False
    buffer: bool = False
    text: str = ""            # the rhs as written, for listing


class MapError(Exception):
    def __init__(self, code: int, text: str) -> None:
        super().__init__(f"E{code}: {text}")
        self.code = f"E{code}"


def _split_name(full: str, bang: bool) -> tuple[str, str]:
    """``"nnoremap"`` -> (``"n"``, ``"noremap"``)."""
    for kind in ("mapclear", "noremap", "unmap", "map"):
        if full.endswith(kind):
            pre = full[: -len(kind)]
            if kind == "noremap" and pre == "" and full == "noremap":
                pass
            break
    else:
        raise MapError(492, f"Not an editor command: {full}")
    if kind == "noremap" and full in ("snoremap",):
        pre = "s"
    modes = {"": "ic" if bang else "nxso", "n": "n", "v": "xs", "x": "x", "s": "s", "o": "o",
             "i": "i", "l": "l", "c": "c"}.get(pre)
    if modes is None:
        raise MapError(492, f"Not an editor command: {full}")
    return modes, kind


def _unescape_bar(s: str) -> str:
    return re.sub(r"\\\|", "|", s).replace("\x16|", "|")


def _keys(text: str, leader: str, localleader: str) -> tuple[str, ...]:
    def lead(v: str) -> str:
        return "<lt>" if v == "<" else v
    text = re.sub(r"(?i)<leader>", lambda m: lead(leader), text)
    text = re.sub(r"(?i)<localleader>", lambda m: lead(localleader), text)
    text = re.sub(r"(?i)<nop>", "", text)
    return tuple(notation.parse(text))


def _shown(keys: tuple[str, ...]) -> str:
    return notation.unparse(list(keys)) if hasattr(notation, "unparse") else "".join(
        k if len(k) > 1 or k >= " " else "^" + chr(ord(k) + 64) for k in keys)


class Maps:
    def __init__(self) -> None:
        self.global_: dict[str, dict[tuple, Mapping]] = {m: {} for m in ALL_MODES}
        self.local: dict[int, dict[str, dict[tuple, Mapping]]] = {}

    def tables(self, mode: str, buf_id: int):
        loc = self.local.get(buf_id)
        if loc and loc[mode]:
            yield loc[mode]
        if self.global_[mode]:
            yield self.global_[mode]

    def any(self, mode: str, buf_id: int) -> bool:
        return any(True for _ in self.tables(mode, buf_id))

    def match(self, mode: str, buf_id: int, seq: list[str]):
        """(the longest full match, whether a longer lhs could still match) for keys ``seq``."""
        full: Mapping | None = None
        more = False
        n = len(seq)
        for table in self.tables(mode, buf_id):
            for lhs, m in table.items():
                k = len(lhs)
                if k <= n:
                    if tuple(seq[:k]) == lhs and (full is None or k > len(full.lhs)):
                        full = m
                elif tuple(seq) == lhs[:n] and not (full is not None and full.nowait):
                    more = True
            if full is not None and full.buffer and full.nowait:
                more = False
        return full, more


class MappingsMixin:
    """The editor's side: ``map_command``, ``let_command`` and the typeahead expansion."""

    def _maps_init(self) -> None:
        self.maps = Maps()
        self.pending_map = False          # keys wait for a longer mapping: call map_timeout()
        self._map_depth = 0
        self._map_resolve = False
        self._keymode: str | None = None
        self._nozero = False

    # -- :map and friends ----------------------------------------------------------------------
    def map_command(self, name: str, bang: bool, arg: str) -> None:
        full = lookup(name) or name
        modes, kind = _split_name(full, bang)
        arg = arg.lstrip(" \t")
        if kind == "mapclear":
            buffer = arg.strip() == "<buffer>"
            if arg.strip() and not buffer:
                raise MapError(474, "Invalid argument")
            for m in modes:
                tab = self._local_maps()[m] if buffer else self.maps.global_[m]
                tab.clear()
            return
        flags = set()
        while True:
            mt = re.match(r"<(buffer|nowait|silent|special|script|expr|unique)>[ \t]*", arg)
            if not mt:
                break
            flags.add(mt.group(1))
            arg = arg[mt.end():]
        # the lhs ends at the first white space not escaped by Ctrl-V
        i = 0
        while i < len(arg) and arg[i] not in " \t":
            i += 2 if arg[i] == "\x16" else 1
        lhs_text, rest = arg[:i], arg[i:].lstrip(" \t")
        leader = self.vars.get("mapleader", "\\") or "\\"
        local = self.vars.get("maplocalleader", "\\") or "\\"
        lhs = _keys(_unescape_bar(lhs_text).replace("\x16", ""), leader, local)
        buffer = "buffer" in flags
        if kind == "unmap":
            if not lhs:
                raise MapError(474, "Invalid argument")
            found = False
            for m in modes:
                tab = self._local_maps()[m] if buffer else self.maps.global_[m]
                if tab.pop(lhs, None) is not None:
                    found = True
            if not found:
                raise MapError(31, "No such mapping")
            return
        if not rest:
            self._list_maps(modes, lhs, buffer)
            return
        if not lhs:
            raise MapError(474, "Invalid argument")
        text = _unescape_bar(rest)
        if "expr" in flags:
            mt = re.fullmatch(r"\s*(\"((?:[^\"\\]|\\.)*)\"|'((?:[^']|'')*)')\s*", text)
            if not mt:
                raise MapError(15, f"Invalid expression: \"{text}\"")
            text = (re.sub(r"\\(.)", r"\1", mt.group(2)) if mt.group(2) is not None
                    else mt.group(3).replace("''", "'"))
        rhs = _keys(text, leader, local)
        for m in modes:
            tab = self._local_maps()[m] if buffer else self.maps.global_[m]
            if "unique" in flags and lhs in tab:
                raise MapError(227, f"Mapping already exists for {lhs_text}")
        for m in modes:
            tab = self._local_maps()[m] if buffer else self.maps.global_[m]
            tab[lhs] = Mapping(lhs, rhs, kind == "noremap", "silent" in flags, "nowait" in flags,
                               buffer, rest)

    def _local_maps(self):
        return self.maps.local.setdefault(id(self.buf), {m: {} for m in ALL_MODES})

    def _list_maps(self, modes: str, prefix: tuple, buffer: bool) -> None:
        seen: dict[tuple, list] = {}
        for m in modes:
            tabs = [self._local_maps()[m]] if buffer else list(self.maps.tables(m, id(self.buf)))
            for tab in tabs:
                for lhs, mp in tab.items():
                    if lhs[:len(prefix)] == prefix:
                        seen.setdefault((lhs, id(mp)), [mp, ""])[1] += m
        if not seen:
            self.msg("No mapping found")
            return
        names = {"nxso": " ", "xs": "v", "ic": "!"}
        for (lhs, _), (mp, ms) in sorted(seen.items(), key=lambda kv: kv[0][0]):
            shown = names.get(ms, ms)
            self.msg(f"{shown:<3}{_shown(lhs):<13}{'*' if mp.noremap else ' '}"
                     f"{'@' if mp.buffer else ' '}{mp.text}")

    def let_command(self, arg: str) -> None:
        """``:let [g:]name = "text" | 'text' | number`` (the variables mappings read)."""
        mt = re.fullmatch(r"\s*(?:g:)?([A-Za-z_]\w*)\s*=\s*(.*?)\s*", arg)
        if not mt:
            raise MapError(15, f"Invalid expression: \"{arg.strip()}\"")
        name, val = mt.groups()
        s = re.fullmatch(r"\"((?:[^\"\\]|\\.)*)\"|'((?:[^']|'')*)'|(-?\d+)", val)
        if not s:
            raise MapError(15, f"Invalid expression: \"{val}\"")
        if s.group(1) is not None:
            v = re.sub(r"\\(.)", r"\1", s.group(1))
        elif s.group(2) is not None:
            v = s.group(2).replace("''", "'")
        else:
            v = s.group(3)
        self.vars[name] = v

    def unlet_command(self, arg: str, bang: bool = False) -> None:
        for name in arg.split():
            name = name.removeprefix("g:")
            if self.vars.pop(name, None) is None and not bang:
                raise MapError(108, f"No such variable: \"{name}\"")

    def run_var_or_map(self, full: str, bang: bool, arg: str) -> None:
        """One entry for ex's handler: a map-family command, ``:let`` or ``:unlet``."""
        if full == "let":
            self.let_command(arg)
        elif full == "unlet":
            self.unlet_command(arg, bang)
        else:
            self.map_command(full, bang, arg)

    # -- the typeahead ---------------------------------------------------------------------------
    def map_timeout(self) -> None:
        """The UI calls this when keys waited 'timeoutlen' ms for a longer mapping
        (``pending_map`` is true): the longest full match is used, else the keys as they are."""
        if not self.pending_map:
            return
        self._map_resolve = True
        try:
            self._run()
        finally:
            self._map_resolve = False

    def _try_map(self) -> bool:
        """Replace mapped keys at the front of the typeahead; True when it did (or must wait)."""
        mode = self._keymode
        self.pending_map = False
        if not mode or self.mode == "simple" or not self.maps.any(mode, id(self.buf)):
            return False
        seq = []
        ended = True
        for tok, _typed, flags in self._typeahead:
            if flags & NOREMAP:
                ended = False
                break
            seq.append(tok)
        if not seq or (self._nozero and seq[0] == "0"):
            return False
        full, more = self.maps.match(mode, id(self.buf), seq)
        if more and ended and not self._map_resolve and self.options.timeout:
            self.pending_map = True
            return True
        if full is None:
            return False
        self._map_depth += 1
        if self._map_depth > self.options.maxmapdepth:
            self._map_depth = 0
            self._typeahead.clear()
            from py_vim.keys.editor import EditorError
            self._fail(EditorError("E223: Recursive mapping", "E223"))
            return True
        for _ in full.lhs:
            self._pop_key()
        rhs = list(full.rhs)
        keep = len(full.lhs) if (not full.noremap and tuple(rhs[:len(full.lhs)]) == full.lhs) else 0
        items = [(t, False, FROM_MAP | (NOREMAP if full.noremap or i < keep else 0))
                 for i, t in enumerate(rhs)]
        self._typeahead.extendleft(reversed(items))
        return True
