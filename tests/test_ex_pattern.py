"""py_vim.ex.pattern against real Vim: every case in tests/ex/pattern_cases.toml, Vim's results in
tests/ex/pattern_expected.json (written by tests/ex/vim_pattern_oracle.py; no Vim needed here).

The rule is never a wrong match: where Vim matches, we match the same; where Vim errors, we raise
PatternError with its E-number; a case marked ``unsupported`` is one Vim takes and we refuse on
purpose (PatternError, unsupported=True).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "ex"))
from vim_pattern_oracle import fingerprint, load_cases  # noqa: E402

from py_vim.ex import pattern as P  # noqa: E402

CASES = load_cases()
EXPECTED = json.loads((ROOT / "tests" / "ex" / "pattern_expected.json").read_text(encoding="utf-8"))


def test_expected_is_current():
    stale = [c["id"] for c in CASES if EXPECTED["cases"].get(c["id"], {}).get("in") != fingerprint(c)]
    assert not stale, f"run `uv run python tests/ex/vim_pattern_oracle.py`: stale {stale[:10]}"


def _pos(lines: list[str], off: int) -> list[int]:
    n = 0
    for i, ln in enumerate(lines):
        if off <= n + len(ln):
            return [i + 1, off - n + 1]
        n += len(ln) + 1
    return [len(lines), len(lines[-1]) + 1]


def emulate(c: dict, rx) -> dict:
    if c["mode"] == "ml":
        t = c["text"][0]
        m = rx.search(t)
        if not m:
            return {"ml": [], "at": -1}
        return {"ml": [P.group(m, i) for i in range(10)], "at": P.span(m)[0]}
    if c["mode"] == "first":
        lines = c["text"]
        m = rx.search("\n".join(lines) + "\n")
        if not m:
            return {"start": [0, 0], "end": [0, 0]}
        s, e = P.span(m)
        return {"start": _pos(lines, s), "end": _pos(lines, max(s, e - 1))}
    assert not P.crosses_lines(rx), "mode s cannot check a pattern that crosses lines yet"
    recs, out = [], []
    for line in c["text"]:
        new, last = [], 0
        for m in P.iter_line(rx, line):
            s, e = P.span(m)
            recs.append([P.group(m, i) for i in range(10)])
            # a CR or NL in what Rec() returns breaks the line, as in Vim's \= replacement
            new.append(line[last:s] + "[" + line[s:e].replace("\r", "\0").replace("\n", "\0") + "]")
            last = e
        out.extend(("".join(new) + line[last:]).split("\0"))
    return {"lines": out, "recs": recs}


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_pattern(case):
    if case.get("gap"):
        pytest.xfail(f"known gap: {case['gap']}")
    exp = {k: v for k, v in EXPECTED["cases"][case["id"]].items() if k != "in"}
    try:
        rx = P.compile(case["pat"], ignorecase=case["ic"], smartcase=case["scs"],
                       magic=case["magic"], prev_sub=case["prev"])
    except P.PatternError as e:
        if "err" in exp:
            assert not e.unsupported and e.code == exp["err"], \
                f"Vim: {exp['msg']}; we: {e} (unsupported={e.unsupported})"
            return
        assert case["unsupported"] and e.unsupported, f"Vim takes it ({exp}); we: {e}"
        return
    assert "err" not in exp, f"Vim errors ({exp['msg']}), we compiled {rx.pattern[:200]!r}"
    assert not case["unsupported"], "marked unsupported, but it compiles: take the mark off"
    got = emulate(case, rx)
    assert got == exp, f"pattern {case['pat']!r} -> {rx.pattern[:300]!r}"
