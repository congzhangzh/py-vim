#!/usr/bin/env python3
"""The Vim oracle: real Vim decides what "behaves like Vim" means.

Reads the cases (tests/oracle/cases.toml: a start text, a cursor, keys), types each case's keys
into real Vim (``vim -Nu NONE -i NONE -n -es``, the keys through ``feedkeys(..., "xt")``, so
undo blocks and ``.`` are as typed) and writes what Vim ends with (text, cursor, registers) to
tests/oracle/expected.json. tests/test_oracle.py then checks py-vim's engine against that file,
on every OS, with no Vim needed.

    uv run python release/vim_oracle.py            # regenerate expected.json
    uv run python release/vim_oracle.py --check    # real Vim still agrees with expected.json
                                                   # (exit 1 if not): the RM's gate on this box

Left out on purpose: keys whose result depends on the screen (H M L, Ctrl-D/U/F/B/E/Y, zz zt
zb, gj gk): Vim runs with no real window here. They are tested in the UI's own tests.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from py_vim.keys.notation import vim_dq  # noqa: E402

CASES = ROOT / "tests" / "oracle" / "cases.toml"
EXPECTED = ROOT / "tests" / "oracle" / "expected.json"
OPTIONS = ("shiftwidth", "tabstop", "softtabstop", "expandtab", "autoindent", "backspace",
           "whichwrap", "selection", "cpoptions", "ignorecase", "smartcase", "wrapscan", "magic",
           "joinspaces", "nrformats", "startofline", "textwidth", "shiftround", "tildeop",
           "iskeyword", "matchpairs", "virtualedit", "undolevels", "gdefault", "report")
REGS = ['"', "0", "1", "-"]

SCRIPT = r"""
set encoding=utf-8
{set}
call cursor({line}, 1)
call setcursorcharpos({line}, {col})
clearjumps
call feedkeys("{keys}", "xt")
let s:r = {{}}
for s:n in ['"', '0', '1', '-'] + map(range(char2nr('a'), char2nr('z')), 'nr2char(v:val)')
  let s:t = getreg(s:n)
  if index(['"', '0', '1', '-'], s:n) >= 0 || s:t != ''
    let s:r[s:n] = [s:t, getregtype(s:n)]
  endif
endfor
let s:p = getcursorcharpos()
call writefile([json_encode({{'lines': getline(1, '$'), 'cursor': [s:p[1], s:p[2]], 'regs': s:r}})], '{out}')
qa!
"""

OPTS_SCRIPT = r"""
set encoding=utf-8
let s:o = {{}}
for s:n in {names}
  execute 'let s:o[s:n] = &' . s:n
endfor
call writefile([json_encode({{'version': v:version, 'patch': {patch}, 'options': s:o}})], '{out}')
qa!
"""


def vim_path() -> str:
    vim = shutil.which("vim")
    if not vim:
        sys.exit("vim_oracle: no vim on PATH")
    return vim


def run_vim(script: str, start: str, work: Path, name: str) -> dict:
    src = work / f"{name}.txt"
    src.write_text(start, encoding="utf-8", newline="\n")
    out = work / f"{name}.out.json"
    vs = work / f"{name}.vim"
    vs.write_text(script.replace("{out}", str(out).replace("'", "''")), encoding="utf-8")
    r = subprocess.run([vim_path(), "-Nu", "NONE", "-i", "NONE", "-n", "-es",
                        "--cmd", "set encoding=utf-8 fileencodings=utf-8", str(src), "-S", str(vs)],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=20)
    if not out.exists():
        raise RuntimeError(f"vim wrote nothing (rc={r.returncode}): {r.stdout[-300:]} {r.stderr[-300:]}")
    return json.loads(out.read_text(encoding="utf-8"))


def fingerprint(case: dict) -> str:
    key = json.dumps([case["text"], case["cursor"], case["keys"], case.get("set", "")],
                     ensure_ascii=False)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def load_cases(path: Path = CASES) -> list[dict]:
    """Every case, its text resolved from [texts], in file order (tests/test_oracle.py uses it too)."""
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    texts = doc.get("texts", {})
    cases: list[dict] = []
    seen: set[str] = set()
    for g in doc["group"]:
        for c in g["case"]:
            c = dict(c, group=g["name"])
            if c["id"] in seen:
                raise ValueError(f"case id {c['id']!r} twice")
            seen.add(c["id"])
            if isinstance(c["text"], str):
                c["text"] = texts[c["text"]]
            cases.append(c)
    return cases


def one(case: dict, work: Path) -> dict:
    line, col = case["cursor"]
    setline = f"set {case['set']}" if case.get("set") else ""
    script = SCRIPT.format(set=setline, line=line, col=col, keys=vim_dq(case["keys"]), out="{out}")
    start = "\n".join(case["text"]) + "\n"
    res = run_vim(script, start, work, case["id"])
    res["cursor"] = list(res["cursor"])
    return {"in": fingerprint(case), **res}


def generate() -> dict:
    cases = load_cases()
    with tempfile.TemporaryDirectory(prefix="vim-oracle.", dir=os.environ.get("PY_VIM_TMP")) as t:
        work = Path(t)
        meta = run_vim(OPTS_SCRIPT.format(names=json.dumps(list(OPTIONS)),
                                          patch="max(filter(range(1, 2000), 'has(\"patch\" . v:val)'))",
                                          out="{out}"), "\n", work, "_options")
        with cf.ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as ex:
            futs = {c["id"]: ex.submit(one, c, work) for c in cases}
            results = {i: f.result() for i, f in futs.items()}
    v = meta["version"]
    return {
        "vim": f"{v // 100}.{v % 100} patches 1-{meta['patch']}",
        "how": "vim -Nu NONE -i NONE -n -es; keys via feedkeys(keys, 'xt'); release/vim_oracle.py",
        "options": meta["options"],
        "cases": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="compare real Vim with expected.json")
    a = ap.parse_args()
    new = generate()
    if a.check:
        old = json.loads(EXPECTED.read_text(encoding="utf-8"))
        bad = [i for i in new["cases"] if old["cases"].get(i) != new["cases"][i]]
        gone = [i for i in old["cases"] if i not in new["cases"]]
        if old["options"] != new["options"]:
            bad.append("<options>")
        for i in bad + gone:
            print(f"differs: {i}")
        print(f"vim_oracle --check: {len(new['cases'])} cases, {len(bad) + len(gone)} differ "
              f"(expected.json from {old['vim']}, this Vim {new['vim']})")
        return 1 if bad or gone else 0
    EXPECTED.write_text(json.dumps(new, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8", newline="\n")
    print(f"vim_oracle: {len(new['cases'])} cases from Vim {new['vim']} -> {EXPECTED.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
