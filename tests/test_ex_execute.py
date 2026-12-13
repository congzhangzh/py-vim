"""py_vim.ex.execute: errors with Vim's E-numbers, messages, and what the oracle cannot see.
(Text and cursor results are held to real Vim by tests/oracle, groups "ex" and "ex2".)"""
from __future__ import annotations

import pytest

from py_vim.core.buffer import Buffer, Pos
from py_vim.ex import ExError, execute
from py_vim.keys.editor import Editor


def ed(*lines):
    e = Editor(Buffer(list(lines) or [""]))
    e.registers.use_clipboard = False
    return e


@pytest.mark.parametrize("line,code", [
    ("frobnicate", 492), ("5d", 16), ("$+1", 16), ("'q", 20), ("2,1d", 493),
    ("/zzz/d", 486), ("s/zzz/x/", 486), ("&", 35), ("s//x/", 35), ("g//d", 35),
    ("1,2m1", 134), ("pu x", 353), ("2noh", 481), ("noh!", 477),
    (r"s/\(a/x/", 54), ("normal", 471), ("k", 471), ("k1", 191), ("d 0", 939),
    ("g/a/g/b/d", 147), ("s/a/b/x", 488), ("sort q", 474), ("m", 14),
    (r"s/a/\=1/", 383), ("s/a/b/c", 383),
])
def test_errors(line, code):
    e = ed("a", "b", "c")
    with pytest.raises(ExError) as err:
        execute(e, line)
    assert err.value.code == code, str(err.value)


def test_error_stops_the_rest_of_a_bar_line():
    e = ed("a", "b", "c")
    with pytest.raises(ExError):
        execute(e, "3d|frob|1d")
    assert e.lines == ["a", "b"]


def test_report_messages():
    e = ed("a a a", "a", "b", "c", "d")
    execute(e, "%s/a/x/g")
    assert e.messages[-1].text == "4 substitutions on 2 lines"
    execute(e, "%s/x//gn")
    assert e.messages[-1].text == "4 matches on 2 lines"
    execute(e, "1,3d")
    assert e.messages[-1].text == "3 fewer lines"


def test_g_with_no_match_is_a_message_not_an_error():
    e = ed("a", "b")
    execute(e, "g/zzz/d")
    assert e.messages[-1].text == "Pattern not found: zzz" and e.lines == ["a", "b"]
    execute(e, "v/./d")
    assert e.messages[-1].text == "Pattern found in every line: ."


def test_s_sets_last_pattern_for_n_and_ampersand_state():
    e = ed("foo bar", "foo")
    execute(e, "s/foo/X/")
    assert e.last_pattern == "foo" and e.ex_state.raw == "X"


def test_set_and_query():
    e = ed("a")
    execute(e, "set sw=3 et")
    assert e.options.shiftwidth == 3 and e.options.expandtab
    execute(e, "set sw?")
    assert e.messages[-1].text.strip() == "shiftwidth=3"


def test_help_and_q_requests():
    e = ed("a")
    execute(e, "help")
    execute(e, "q")
    assert e.requests == ["help.overview", "app.quit"]


def test_equal_and_print():
    e = ed("a", "b", "c")
    execute(e, "=")
    assert e.messages[-1].text == "3"
    execute(e, "2p")
    assert e.messages[-1].text == "b" and e.cursor == Pos(1, 0)


def test_empty_line_and_comment_colons_do_nothing():
    e = ed("a", "b")
    execute(e, "")
    execute(e, "  :  ")
    assert e.lines == ["a", "b"]
