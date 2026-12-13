"""Syntax colours: the lexer for a file, token roles, the per-line cache re-lexing only what a
change touches and settling as soon as the state meets the cache, a multi-line construct
opened and closed, long lines, and the first frame drawn plain."""
from __future__ import annotations

import pytest

pytest.importorskip("pygments")

from py_vim.term.caps import MODERN
from py_vim.term.input import ScriptedInput
from py_vim.ui import i18n, syntax
from py_vim.ui.app import App
from py_vim.ui.fake import Buffer, FakeEditor, Pos


@pytest.fixture(autouse=True)
def _english():
    i18n.set_lang("en")


def roles(hl, line: int) -> dict[str, str]:
    """{text of a span: role} for one line."""
    text = hl.buffer.lines[line]
    return {text[a:b]: r for a, b, r in hl.spans(line, line).get(line, [])}


def test_lexer_lookup_by_name_and_shebang():
    assert type(syntax.lexer_for("a/b/x.py")).__name__ == "PythonLexer"
    assert type(syntax.lexer_for("Makefile")).__name__.startswith("Makefile")
    assert type(syntax.lexer_for("run", "#!/usr/bin/env python3")).__name__ == "PythonLexer"
    assert type(syntax.lexer_for("run", "#!/bin/bash")).__name__ == "BashLexer"
    assert type(syntax.lexer_for("run", "#!/bin/bash -e")).__name__ == "BashLexer"
    assert type(syntax.lexer_for("run", "#!/usr/bin/env -S python3.14 -u")).__name__ == "PythonLexer"
    assert type(syntax.lexer_for("run", "#! /usr/bin/python3")).__name__ == "PythonLexer"
    assert syntax.lexer_for("run", "#!") is None and syntax.lexer_for("run", "#!/usr/bin/env") is None
    assert syntax.lexer_for("notes", "hello") is None and syntax.lexer_for(None) is None


def test_roles():
    from pygments import token as T
    assert syntax.role_of(T.Keyword.Namespace) == "syn_keyword"
    assert syntax.role_of(T.Operator.Word) == "syn_keyword"
    assert syntax.role_of(T.String.Double) == "syn_string"
    assert syntax.role_of(T.Comment.Single) == "syn_comment" and syntax.role_of(T.Comment.Preproc) == "syn_preproc"
    assert syntax.role_of(T.Name.Function) == "syn_function" and syntax.role_of(T.Name) is None
    assert syntax.role_of(T.Keyword.Constant) == "syn_constant"


def py_hl(lines):
    b = Buffer(list(lines), "x.py")
    return b, syntax.Highlighter(b, syntax.lexer_for("x.py"))


def test_python_line_roles():
    b, hl = py_hl(['import os', 'def f(x):  # note', '    return "s" if x in (1, 2.5) else None'])
    assert roles(hl, 0) == {"import": "syn_keyword", "os": "syn_keyword"} or roles(hl, 0)["import"] == "syn_keyword"
    r1 = roles(hl, 1)
    assert r1["def"] == "syn_keyword" and r1["f"] == "syn_function" and r1["# note"] == "syn_comment"
    r2 = roles(hl, 2)
    assert r2['"'] == "syn_string" or any(v == "syn_string" for v in r2.values())
    assert r2["in"] == "syn_keyword" and r2["1"] == "syn_number" and r2["None"] == "syn_constant"


def test_edit_relexes_only_the_changed_line():
    b, hl = py_hl([f"x{i} = {i}  # c" for i in range(400)])
    hl.spans(300, 340)
    assert hl.lexed > 40                                   # first visit: the sync lines above too
    hl.spans(300, 340)
    assert hl.lexed == 0                                   # nothing changed: the cache
    b.replace(Pos(320, 0), Pos(320, 0), "y")               # a change in the middle
    hl.spans(300, 340)
    assert 1 <= hl.lexed <= 3                              # that line (and the one it settles on)
    b.replace(Pos(310, 0), Pos(311, 0), "")                # a line gone: the cache shifts with it
    sp = hl.spans(300, 340)
    # the joined line (2: it and the line above, for its state) and the line pulled up into the
    # last row, never lexed before (2 again)
    assert hl.lexed == 4 and len(b.lines) == 399 and sp[330]


def test_an_opened_string_runs_down_and_closing_it_restores():
    b, hl = py_hl([f"x{i} = {i}" for i in range(60)])
    assert roles(hl, 30)["30"] == "syn_number"
    b.replace(Pos(10, 0), Pos(10, 0), '"""')               # a docstring opens at line 10
    hl.spans(0, 50)
    assert all(r == "syn_string" for r in roles(hl, 30).values())
    b.replace(Pos(40, 0), Pos(40, 0), '"""')               # and closes at line 40
    hl.spans(0, 59)
    assert all(r == "syn_string" for r in roles(hl, 30).values())
    assert roles(hl, 45)["45"] == "syn_number"
    b.replace(Pos(10, 0), Pos(10, 3), "")                  # the opener goes: back to code
    hl.spans(0, 59)
    assert roles(hl, 30)["30"] == "syn_number"


def test_a_comment_across_lines_in_c():
    b = Buffer(["int a = 1;", "/* one", "   two", "*/", "int b = 2;"], "x.c")
    hl = syntax.Highlighter(b, syntax.lexer_for("x.c"))
    assert all(r == "syn_comment" for r in roles(hl, 2).values())
    assert roles(hl, 4)["int"] == "syn_keyword"


def test_scrolling_far_needs_no_lexing_from_the_top():
    b, hl = py_hl([f"x{i} = {i}" for i in range(20000)])
    hl.spans(15000, 15050)
    assert hl.lexed <= syntax.SYNC + 52


def test_long_lines_are_not_coloured():
    b, hl = py_hl(["x = 1", "y = '" + "a" * (syntax.SYNMAXCOL + 10) + "'", "z = 2"])
    sp = hl.spans(0, 2)
    assert 1 not in sp and roles(hl, 2)["2"] == "syn_number"


def test_first_frame_plain_then_coloured():
    ed = FakeEditor([Buffer(["def f():", "    return 1"], "x.py")])
    a = App(ed, ScriptedInput(size=(40, 10)), None, MODERN)
    a.step()
    assert a.screen.styles[2][1] is a.theme["text"]         # "d" of def: plain on frame 1
    a.step()
    assert a.screen.styles[2][1] is a.theme["syn_keyword"] and a.timings.frames == 2
    a.state.syntax = False
    a._dirty = True
    a.step()
    assert a.screen.styles[2][1] is a.theme["text"]


def test_fast_lookup_matches_pygments_own_scan():
    """The dict lookup (ui/syntax.py _patterns) picks what a first-match fnmatch scan of
    Pygments' table picks, without compiling ~900 patterns."""
    import fnmatch
    from pygments.lexers._mapping import LEXERS
    for n in ["x.py", "Makefile", "a.tar.gz", "x.c", "x.h", "foo.bash_profile", ".bashrc", "x.php5",
              "README.md", "x.rs", "x.nope", "Kconfig.debug", "CMakeLists.txt", "x.json", "x.toml",
              "x.1", "Makefile.am", "x.xpm", "main.go", "x.tsx", "Dockerfile", "x.hpp", "x.lasso9"]:
        lx = syntax.lexer_for(n)
        scan = next((k for k, v in LEXERS.items() if any(fnmatch.fnmatchcase(n, p) for p in v[3])), None)
        assert (type(lx).__name__ if lx else None) == scan, n
