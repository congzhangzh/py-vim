"""py-vim's engine against real Vim: every case in tests/oracle/cases.toml, expected results in
expected.json (written by release/vim_oracle.py from real Vim; no Vim needed here).

Two tests per case: `<id>` (text + cursor) and `<id>:regs` (the registers). tests/oracle/pending.txt
lists the ones the engine does not pass yet. It is a ratchet: a listed test that now passes FAILS
(take it off the list: progress is kept), and an unlisted test that fails, fails.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
from vim_oracle import fingerprint, load_cases  # noqa: E402

from py_vim.testing import run_keys  # noqa: E402

ORACLE = ROOT / "tests" / "oracle"
CASES = load_cases(ORACLE / "cases.toml")
EXPECTED = json.loads((ORACLE / "expected.json").read_text(encoding="utf-8"))
PENDING = {ln.split("#")[0].strip() for ln in (ORACLE / "pending.txt").read_text(encoding="utf-8").splitlines()} - {""}
ALL_IDS = {c["id"] for c in CASES} | {c["id"] + ":regs" for c in CASES}


def test_expected_is_current():
    stale = [c["id"] for c in CASES
             if EXPECTED["cases"].get(c["id"], {}).get("in") != fingerprint(c)]
    assert not stale, f"run `uv run python release/vim_oracle.py`: stale or missing {stale[:10]}"


def test_pending_names_real_tests():
    assert not PENDING - ALL_IDS, f"pending.txt names unknown tests: {sorted(PENDING - ALL_IDS)[:10]}"


_results: dict[str, object] = {}


def _run(case):
    if case["id"] not in _results:
        try:
            _results[case["id"]] = run_keys(list(case["text"]), tuple(case["cursor"]), case["keys"],
                                            case.get("set", ""))
        except Exception as e:  # noqa: BLE001 - a crash is a failed case, reported as such
            _results[case["id"]] = e
    return _results[case["id"]]


def _check(tid: str, got_ok: bool, detail: str):
    if tid in PENDING:
        if got_ok:
            pytest.fail(f"{tid} passes now: take it off tests/oracle/pending.txt")
        pytest.xfail(f"pending: {detail}")
    assert got_ok, detail


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_text_and_cursor(case):
    exp = EXPECTED["cases"][case["id"]]
    r = _run(case)
    if isinstance(r, Exception):
        return _check(case["id"], False, f"{type(r).__name__}: {r}")
    ok = r.lines == exp["lines"] and list(r.cursor) == exp["cursor"]
    _check(case["id"], ok, f"keys {case['keys']!r}: got {r.lines} {list(r.cursor)}, "
                           f"Vim {exp['lines']} {exp['cursor']}")


@pytest.mark.parametrize("case", CASES, ids=[c["id"] + ":regs" for c in CASES])
def test_registers(case):
    exp = EXPECTED["cases"][case["id"]]
    r = _run(case)
    tid = case["id"] + ":regs"
    if isinstance(r, Exception):
        return _check(tid, False, f"{type(r).__name__}: {r}")
    got = {k: list(v) for k, v in r.regs.items()}
    _check(tid, got == exp["regs"], f"keys {case['keys']!r}: got {got}, Vim {exp['regs']}")
