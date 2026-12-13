"""Every error the engine shows is one of Vim's ("E486: Pattern not found: x"), never a Python
exception's text: the oracle compares text, cursor and registers but not messages, so this guard
runs every oracle case and looks at what was shown (20261213.1 showed "Editor.error() missing 1
required positional argument" for a plain bell; the RM fixed it in 43b2417)."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from py_vim.keys.editor import Editor
from py_vim.testing import run_keys

CASES = Path(__file__).parent / "oracle" / "cases.toml"
VIM_ERROR = re.compile(r"E\d+: ")


def _cases():
    d = tomllib.loads(CASES.read_text(encoding="utf-8"))
    for g in d["group"]:
        for c in g["case"]:
            yield d["texts"][c["text"]], c


def test_only_vim_errors_are_shown(monkeypatch):
    shown: list[tuple[str, str]] = []
    real = Editor.msg

    def spy(self, text, kind="info"):
        shown.append((kind, text))
        return real(self, text, kind)

    monkeypatch.setattr(Editor, "msg", spy)
    bad = []
    for text, c in _cases():
        shown.clear()
        run_keys(list(text), tuple(c["cursor"]), c["keys"], c.get("set", ""))
        bad += [(c["id"], t) for k, t in shown if k == "error" and not VIM_ERROR.match(t)]
    assert not bad, bad[:10]


@pytest.mark.parametrize("keys", ["5x" * 3, "dk", "yk", "cj<Esc>", "<C-w>c", "@z", "`z", "/zzz<CR>n",
                                  "999<C-o>", "gv", "u", "<C-r>", "q", "\"=", "Zx"])
def test_more_failing_keys_show_no_python_text(keys, monkeypatch):
    shown = []
    real = Editor.msg
    monkeypatch.setattr(Editor, "msg", lambda self, t, k="info": (shown.append((k, t)), real(self, t, k))[1])
    run_keys(["ab"], (1, 1), keys)
    assert all(VIM_ERROR.match(t) for k, t in shown if k == "error"), shown
