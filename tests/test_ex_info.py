"""ex's last batch: :undo :redo :marks :reg :messages :syntax :colorscheme, comments, the map
family's route to the engine, :normal!, vimrc.load and complete(). The listing formats are
Vim's, measured with execute('marks') / execute('reg') (Vim 9.2)."""
from __future__ import annotations

import os

import pytest

from py_vim.core.buffer import Buffer, Pos
from py_vim.ex import ExError, complete, execute, vimrc
from py_vim.keys.editor import Editor


def ed(lines, cur=(0, 0)):
    e = Editor(Buffer(list(lines)))
    e.registers.use_clipboard = False
    e.cursor = Pos(*cur)
    return e


def shown(e, n):
    return [m.text for m in e.messages[-n:]]


# -- :undo :redo ---------------------------------------------------------------------------

def test_undo_redo_are_u_and_ctrl_r():
    e = ed(["abc"])
    e.feed("x")
    execute(e, "undo")
    assert e.lines == ["abc"]
    execute(e, "redo")
    assert e.lines == ["bc"]
    execute(e, "u|u")
    assert e.messages[-1].text == "Already at oldest change"
    with pytest.raises(ExError) as x:
        execute(e, "undo 3")
    assert x.value.code == 319


# -- listings (Vim's formats) ----------------------------------------------------------------

def test_marks_listing():
    e = ed(["  abc", "def ghi", "x"], (1, 4))
    e.feed("ma")
    e.cursor = Pos(2, 0)
    e.feed("mB")
    execute(e, "marks aB")
    assert shown(e, 3) == ["mark line  col file/text", " a      2    4 def ghi",
                           " B      3    0 x"]
    with pytest.raises(ExError) as x:
        execute(e, "marks q")
    assert str(x.value) == 'E283: No marks matching "q"'


def test_registers_listing():
    e = ed(["  abc", "def ghi"], (0, 2))
    e.feed('"ayy"byw')
    e.registers.set("c", "one\ntwo", "\x163")
    execute(e, "reg abc")
    assert shown(e, 4) == ["Type Name Content", '  l  "a     abc^J', '  c  "b   abc',
                           '  b  "c   one^Jtwo']
    execute(e, "di a")
    assert shown(e, 2) == ["Type Name Content", '  l  "a     abc^J']


def test_messages_again_and_clear():
    e = ed(["a"])
    e.msg("one")
    e.msg("E1: two", "error")
    n = len(e.messages)
    execute(e, "messages")
    assert [(m.text, m.kind) for m in e.messages[n:]] == [(m.text, m.kind) for m in e.messages[:n]]
    execute(e, "mes clear")
    assert e.messages == []


def test_syntax_and_colorscheme_set_vims_variables():
    e = ed(["a"])
    execute(e, "syntax on")
    assert e.vars["syntax_on"] == "1"
    execute(e, "sy off")
    assert "syntax_on" not in e.vars
    execute(e, "colo dark")
    assert e.vars["colors_name"] == "dark"
    with pytest.raises(ExError) as x:
        execute(e, "colorscheme nosuch")
    assert str(x.value) == "E185: Cannot find color scheme 'nosuch'"


def test_comment_line_does_nothing():
    e = ed(["a", "b"])
    execute(e, '" d')
    execute(e, '  :" anything | d')
    assert e.lines == ["a", "b"]


# -- the map family: the engine's whole command ----------------------------------------------

class _Maps:
    def __init__(self):
        self.calls = []

    def __call__(self, name, bang, arg):
        self.calls.append((name, bang, arg))
        if arg == "nosuch":
            class MapError(Exception):
                code = "E31"
            raise MapError("E31: No such mapping")


def test_map_family_goes_to_the_engine_raw():
    e = ed(["a"])
    e.run_var_or_map = m = _Maps()
    execute(e, r'nn <leader>x a\|b"c | let mapleader = ","')
    execute(e, "map! jj <Esc>")
    execute(e, "unl! g:x")
    assert m.calls == [("nnoremap", False, r'<leader>x a\|b"c '),
                       ("let", False, 'mapleader = ","'),
                       ("map", True, "jj <Esc>"), ("unlet", True, "g:x")]
    with pytest.raises(ExError) as x:
        execute(e, "nunmap nosuch")
    assert str(x.value) == "E31: No such mapping"
    with pytest.raises(ExError) as x:
        execute(e, "nmap! a b")
    assert x.value.code == 477


def test_map_without_engine_support_is_e492():
    e = ed(["a"])
    if hasattr(e, "run_var_or_map"):
        pytest.skip("the engine has mappings")
    with pytest.raises(ExError) as x:
        execute(e, "nmap x dd")
    assert x.value.code == 492


def test_normal_bang_asks_for_no_mappings():
    e = ed(["abc"])
    seen = []
    real = e.normal

    def normal(keys, remap=True):
        seen.append(remap)
        real(keys)
    e.normal = normal
    execute(e, "normal x")
    execute(e, "normal! x")
    assert seen == [True, False] and e.lines == ["c"]


# -- vimrc.load ------------------------------------------------------------------------------

def test_vimrc_subset(tmp_path):
    p = tmp_path / "vimrc"
    p.write_text('" my vimrc\nset nu\nset ts=4\n  \\ sw=4\nsyntax on\ncolorscheme dark\n'
                 'if has("gui")\n  set nonu\nendif\nfiletype plugin on\nset nosuchopt\n'
                 'set ic | !touch HACKED\n', encoding="utf-8")
    e = ed(["a"])
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        skipped = vimrc.load(e, str(p))
    finally:
        os.chdir(cwd)
    o = e.options
    assert o.number and o.tabstop == 4 and o.shiftwidth == 4 and o.ignorecase
    assert e.vars["syntax_on"] == "1" and e.vars["colors_name"] == "dark"
    assert not (tmp_path / "HACKED").exists()
    assert [s.split(":")[0] for s in skipped] == ["line 7", "line 8", "line 9", "line 10",
                                                  "line 11", "line 12"]
    assert "E518" in skipped[4] and "not in the vimrc subset" in skipped[5]
    assert e.messages[-1].kind == "warning" and e.messages[-1].text.startswith("vimrc line 12")


# -- complete() ------------------------------------------------------------------------------

def test_complete_command_names():
    e = ed(["a"])
    assert complete(e, "tabn", 4) == ["tabnew", "tabnext"]
    assert complete(e, ":3,4j", 5) == [":3,4join"]
    assert "colorscheme" in complete(e, "col", 3)


def test_complete_options():
    e = ed(["a"])
    assert complete(e, "set ignorec", 11) == ["set ignorecase"]
    assert complete(e, "se noig", 7) == ["se noignorecase"]
    assert complete(e, "set nosh", 8) == ["set noshiftround", "set noshowcmd", "set noshowmode"]
    assert complete(e, "set ts=", 7) == []


def test_complete_paths_keeps_the_rest(tmp_path):
    (tmp_path / "alpha.txt").write_text("", encoding="utf-8")
    (tmp_path / "also").mkdir()
    (tmp_path / ".hidden").write_text("", encoding="utf-8")
    e = ed(["a"])
    d = str(tmp_path) + os.sep
    line = f"e {d}al | echo"
    got = complete(e, line, len(f"e {d}al"))
    assert got == [f"e {d}alpha.txt", f"e {d}also{os.sep}"]
    assert complete(e, f"sp {d}", len(f"sp {d}")) == [f"sp {d}alpha.txt", f"sp {d}also{os.sep}"]


def test_complete_colorscheme_and_syntax():
    e = ed(["a"])
    assert complete(e, "colo d", 6) == ["colo dark", "colo default"]
    assert complete(e, "syntax o", 8) == ["syntax off", "syntax on"]
