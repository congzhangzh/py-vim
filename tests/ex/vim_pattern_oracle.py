#!/usr/bin/env python3
"""The pattern oracle: real Vim decides what each Vim pattern matches.

Reads tests/ex/pattern_cases.toml, runs every case in one real Vim (``vim -Nu NONE -i NONE -n
-es``) and writes what Vim did to tests/ex/pattern_expected.json; tests/test_ex_pattern.py holds
py_vim.ex.pattern to it, with no Vim needed.

A case's ``mode``:
  s      (default) ``:%s<pat>\\=Rec()<flags g e>`` on the text: Rec() records submatch(0..9) of
         every match and puts ``[`` ``]`` around it, so the lines show where each match was.
  ml     ``matchlist(text[0], pat)`` and the character index of ``match()`` (for ``~``: a case's
         ``prev`` is made the previous substitute string first; matchlist ignores 'magic').
  first  ``searchpos(pat, 'cW')`` from line 1 col 1 and ``searchpos(pat, 'cenW')`` (start and
         end, 1-based line and character col): for patterns that cross lines.
A Vim error is recorded as its E-number (``err``).

    uv run python tests/ex/vim_pattern_oracle.py            # regenerate pattern_expected.json
    uv run python tests/ex/vim_pattern_oracle.py --check    # real Vim still agrees (exit 1 if not)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = HERE / "pattern_cases.toml"
EXPECTED = HERE / "pattern_expected.json"

SCRIPT = r"""
set encoding=utf-8
let s:cases = json_decode(join(readfile('{cases}'), "\n"))
let s:out = {}
func! Rec()
  call add(s:recs, map(range(10), 'submatch(v:val)'))
  return '[' . submatch(0) . ']'
endfunc
func! s:Pos(p)
  if a:p[0] == 0
    return [0, 0]
  endif
  return [a:p[0], charidx(getline(a:p[0]), a:p[1] - 1) + 1]
endfunc
for s:c in s:cases
  let &ignorecase = s:c.ic
  let &smartcase = s:c.scs
  let &magic = s:c.magic
  let s:recs = []
  let s:res = {}
  silent %d _
  call setline(1, s:c.text)
  try
    if s:c.prev isnot v:null
      execute "silent s\x01\\%$\\%^NEVER\x01" . s:c.prev . "\x01e"
    endif
    if s:c.mode == 's'
      execute "silent keeppatterns %s\x01" . s:c.pat . "\x01\\=Rec()\x01ge"
      let s:res = {'lines': getline(1, '$'), 'recs': s:recs}
    elseif s:c.mode == 'ml'
      let s:t = s:c.text[0]
      let s:at = match(s:t, s:c.pat)
      let s:res = {'ml': matchlist(s:t, s:c.pat), 'at': s:at < 0 ? -1 : charidx(s:t, s:at)}
    else
      call cursor(1, 1)
      let s:b = s:Pos(searchpos(s:c.pat, 'cW'))
      call cursor(1, 1)
      let s:e = s:Pos(searchpos(s:c.pat, 'cenW'))
      let s:res = {'start': s:b, 'end': s:e}
    endif
  catch
    let s:res = {'err': str2nr(matchstr(v:exception, 'E\zs\d\+')), 'msg': v:exception}
  endtry
  let s:out[s:c.id] = s:res
endfor
call writefile([json_encode(s:out)], '{out}')
qa!
"""


def load_cases(path: Path = CASES) -> list[dict]:
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    texts = doc.get("texts", {})
    out, seen = [], set()
    for g in doc["group"]:
        for c in g["case"]:
            c = {"ic": False, "scs": False, "magic": True, "prev": None, "mode": "s",
                 "unsupported": False, "gap": "", **c, "group": g["name"]}
            if c["id"] in seen:
                raise ValueError(f"case id {c['id']!r} twice")
            seen.add(c["id"])
            if isinstance(c["text"], str):
                c["text"] = texts[c["text"]]
            out.append(c)
    return out


def fingerprint(c: dict) -> str:
    key = json.dumps([c["pat"], c["text"], c["ic"], c["scs"], c["magic"], c["prev"], c["mode"]],
                     ensure_ascii=False)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def generate() -> dict:
    vim = shutil.which("vim") or sys.exit("vim_pattern_oracle: no vim on PATH")
    cases = load_cases()
    with tempfile.TemporaryDirectory(prefix="vim-pat.", dir=os.environ.get("PY_VIM_TMP")) as t:
        work = Path(t)
        cj = work / "cases.json"
        cj.write_text(json.dumps([{k: c[k] for k in ("id", "pat", "text", "ic", "scs", "magic",
                                                      "prev", "mode")} for c in cases],
                                 ensure_ascii=False), encoding="utf-8")
        out = work / "out.json"
        vs = work / "run.vim"
        vs.write_text(SCRIPT.replace("{cases}", str(cj)).replace("{out}", str(out)),
                      encoding="utf-8")
        r = subprocess.run([vim, "-Nu", "NONE", "-i", "NONE", "-n", "-es", "-S", str(vs)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
        if not out.exists():
            sys.exit(f"vim_pattern_oracle: vim wrote nothing (rc={r.returncode}) {r.stdout[-500:]}")
        res = json.loads(out.read_text(encoding="utf-8"))
        ver = subprocess.run([vim, "--version"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace").stdout.splitlines()
    v = ver[0].split("(")[0].replace("VIM - Vi IMproved", "").strip()
    p = next((ln.split(":")[1].strip() for ln in ver if ln.startswith("Included patches")), "?")
    return {"vim": f"{v} patches {p}",
            "how": "vim -Nu NONE -i NONE -n -es; tests/ex/vim_pattern_oracle.py",
            "cases": {c["id"]: {"in": fingerprint(c), **res[c["id"]]} for c in cases}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="compare real Vim with the expected file")
    a = ap.parse_args()
    new = generate()
    if a.check:
        old = json.loads(EXPECTED.read_text(encoding="utf-8"))
        bad = [i for i in new["cases"] if old["cases"].get(i) != new["cases"][i]]
        bad += [i for i in old["cases"] if i not in new["cases"]]
        for i in bad:
            print(f"differs: {i}")
        print(f"vim_pattern_oracle --check: {len(new['cases'])} cases, {len(bad)} differ")
        return 1 if bad else 0
    EXPECTED.write_text(json.dumps(new, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8", newline="\n")
    errs = sum(1 for r in new["cases"].values() if "err" in r)
    print(f"vim_pattern_oracle: {len(new['cases'])} cases ({errs} Vim errors) from Vim "
          f"{new['vim']} -> {EXPECTED.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
