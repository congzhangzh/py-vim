#!/usr/bin/env python3
"""Measure Vim's character classes, code point by code point, into src/py_vim/ex/_classes.py.

The Vim-pattern translator (py_vim.ex.pattern) needs to know which characters Vim's class atoms
(``\\k \\i \\f \\p \\a ... [:alpha:] ...``) match, and the "character class" Vim's word motions and
``\\< \\>`` use (``charclass()``: 0 blank, 1 punctuation, 2 word, 3 emoji, more for CJK, kana,
...). Nothing is taken from Vim's source: real Vim (``vim -Nu NONE``, default 'iskeyword',
'isident', 'isfname', 'isprint') is asked about every code point, and the answers are stored as
ranges.

    uv run python tests/ex/gen_classes.py           # regenerate src/py_vim/ex/_classes.py
    uv run python tests/ex/gen_classes.py --check   # real Vim still agrees (exit 1 if not)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "src" / "py_vim" / "ex" / "_classes.py"
LAST = 0x10FFFF

# name -> Vim pattern matching exactly one character of the class (case matters: =~#)
ATOMS = {
    "i": r"\i", "I": r"\I", "k": r"\k", "K": r"\K", "f": r"\f", "F": r"\F", "p": r"\p", "P": r"\P",
    "s": r"\s", "S": r"\S", "d": r"\d", "D": r"\D", "w": r"\w", "W": r"\W", "a": r"\a", "A": r"\A",
    "l": r"\l", "L": r"\L", "u": r"\u", "U": r"\U", "x": r"\x", "X": r"\X", "o": r"\o", "O": r"\O",
    "h": r"\h", "H": r"\H",
    "[:alnum:]": "[[:alnum:]]", "[:alpha:]": "[[:alpha:]]", "[:blank:]": "[[:blank:]]",
    "[:cntrl:]": "[[:cntrl:]]", "[:digit:]": "[[:digit:]]", "[:graph:]": "[[:graph:]]",
    "[:lower:]": "[[:lower:]]", "[:print:]": "[[:print:]]", "[:punct:]": "[[:punct:]]",
    "[:space:]": "[[:space:]]", "[:upper:]": "[[:upper:]]", "[:xdigit:]": "[[:xdigit:]]",
    "[:return:]": "[[:return:]]", "[:tab:]": "[[:tab:]]", "[:escape:]": "[[:escape:]]",
    "[:backspace:]": "[[:backspace:]]", "[:ident:]": "[[:ident:]]", "[:keyword:]": "[[:keyword:]]",
    "[:fname:]": "[[:fname:]]",
}

SCRIPT = r"""
set encoding=utf-8
let s:atoms = json_decode(join(readfile('{atoms}'), ''))
let s:res = {{}}
let s:chars = map(range(1, {last}), 'nr2char(v:val)')
" surrogates have no UTF-8 form; nr2char gives them anyway, they are left out on the Python side
let s:res['charclass'] = map(copy(s:chars), 'charclass(v:val)')
for [s:name, s:pat] in items(s:atoms)
  let s:p = '^' . s:pat . '$'
  let s:res[s:name] = map(copy(s:chars), 'v:val =~# s:p')
endfor
let s:out = []
for [s:name, s:vals] in items(s:res)
  " ranges: [first, last, value] for runs of equal values, 1-based code points
  let s:runs = []
  let s:start = 1
  let s:prev = s:vals[0]
  let s:n = 1
  for s:v in s:vals[1:]
    let s:n += 1
    if s:v != s:prev
      call add(s:runs, [s:start, s:n - 1, s:prev])
      let s:start = s:n
      let s:prev = s:v
    endif
  endfor
  call add(s:runs, [s:start, s:n, s:prev])
  call add(s:out, [s:name, s:runs])
endfor
call writefile([json_encode(s:out)], '{out}')
qa!
"""


def measure() -> dict[str, list[list[int]]]:
    vim = shutil.which("vim") or sys.exit("gen_classes: no vim on PATH")
    with tempfile.TemporaryDirectory(prefix="vim-classes.", dir=os.environ.get("PY_VIM_TMP")) as t:
        work = Path(t)
        (work / "atoms.json").write_text(json.dumps(ATOMS), encoding="utf-8")
        out = work / "out.json"
        (work / "m.vim").write_text(SCRIPT.format(atoms=work / "atoms.json", last=LAST, out=out),
                                    encoding="utf-8")
        r = subprocess.run([vim, "-Nu", "NONE", "-i", "NONE", "-n", "-es", "-S", str(work / "m.vim")],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=900)
        if not out.exists():
            sys.exit(f"gen_classes: vim wrote nothing (rc={r.returncode}) {r.stdout[-300:]}")
        raw = json.loads(out.read_text(encoding="utf-8"))
        ver = subprocess.run([vim, "--version"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace").stdout.splitlines()
    data: dict[str, list[list[int]]] = {}
    for name, runs in raw:
        if name == "charclass":
            data[name] = [[a, b, v] for a, b, v in runs]
        else:   # keep only the matching runs: [first, last]
            data[name] = [[a, b] for a, b, v in runs if v]
    vline = next((ln for ln in ver if ln.startswith("VIM - ")), "?")
    pline = next((ln for ln in ver if ln.startswith("Included patches")), "")
    return data, f"{vline.split('(')[0].strip()} {pline}".strip()


def render(data: dict, vim: str) -> str:
    lines = [
        '"""Vim\'s character classes, measured from real Vim code point by code point (generated).',
        "",
        f"By tests/ex/gen_classes.py from {vim}, vim -Nu NONE (default 'iskeyword', 'isident',",
        "'isfname', 'isprint'). Do not edit: rerun the script. NUL (0) is not measured: Vim's lines",
        "hold none.",
        "",
        "CHARCLASS: (first, last, class) runs, Vim's charclass(): 0 blank, 1 punctuation, 2 word,",
        "3 emoji, larger numbers a script of its own (CJK, kana, ...). ATOMS: per class atom, the",
        "(first, last) runs of code points it matches (case-sensitive).",
        '"""',
        "",
        "CHARCLASS = (",
    ]
    for a, b, v in data["charclass"]:
        lines.append(f"    (0x{a:X}, 0x{b:X}, {v}),")
    lines += [")", "", "ATOMS = {"]
    for name in ATOMS:
        runs = ", ".join(f"(0x{a:X}, 0x{b:X})" for a, b in data[name])
        lines.append(f"    {name!r}: ({runs},),")
    lines += ["}", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    data, vim = measure()
    text = render(data, vim)
    if a.check:
        same = OUT.read_text(encoding="utf-8").split('"""', 2)[2] == text.split('"""', 2)[2]
        print(f"gen_classes --check: {'same' if same else 'DIFFERS'} ({vim})")
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"gen_classes: {len(data['charclass'])} charclass runs, {len(ATOMS)} atoms -> "
          f"{OUT.relative_to(ROOT)} ({OUT.stat().st_size} bytes, {vim})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
