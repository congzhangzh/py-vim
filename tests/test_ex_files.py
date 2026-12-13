"""ex's window, tab, buffer, file and shell commands on the real engine. Cursor rules measured
from normal Vim (not Ex mode): :r file -> first new line, :r !cmd -> last, filter -> line1."""
from __future__ import annotations

import os
import sys

import pytest

from py_vim.core.buffer import Pos
from py_vim.ex import ExError, execute
from py_vim.keys.editor import open_editor

posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell tools")


def files(tmp_path, **contents):
    out = {}
    for name, text in contents.items():
        p = tmp_path / name
        p.write_text(text, encoding="utf-8", newline="\n")
        out[name] = str(p)
    return out


def editor(tmp_path, first="a.txt", **contents):
    f = files(tmp_path, **contents)
    ed = open_editor([f[first]])
    ed.registers.use_clipboard = False
    return ed, f


def nwin(ed):
    return sum(len(t.windows) for t in ed.tabs)


# -- :e ------------------------------------------------------------------------------------------

def test_edit_other_file_and_back_with_hash(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a1\na2\n", "b.txt": "b1\n"})
    execute(ed, "e " + f["b.txt"])
    assert ed.lines == ["b1"] and ed.messages[-1].text.endswith('b.txt" 1L')
    execute(ed, "e #")
    assert ed.lines == ["a1", "a2"]


def test_edit_refuses_to_leave_changes_and_bang_does(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a1\n", "b.txt": "b1\n"})
    ed.feed("x")
    with pytest.raises(ExError) as e:
        execute(ed, "e " + f["b.txt"])
    assert e.value.code == 37
    execute(ed, "e! " + f["b.txt"])
    assert ed.lines == ["b1"]


def test_edit_bang_reloads_from_disk(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "one\ntwo\n"})
    ed.feed("ddx")
    with pytest.raises(ExError) as e:
        execute(ed, "e")
    assert e.value.code == 37
    execute(ed, "e!")
    assert ed.lines == ["one", "two"] and not ed.buf.modified
    ed.feed("u")          # the reload is one undo step
    assert ed.lines == ["wo"]


def test_edit_file_line_col(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n", "c.py": "x\n    y = 1\nz\n"})
    execute(ed, f"e {f['c.py']}:2:5")
    assert ed.cursor == Pos(1, 4)
    execute(ed, f"e {f['a.txt']}")
    execute(ed, f"e {f['c.py']}:2")
    assert ed.cursor == Pos(1, 4)        # the first non-blank


def test_edit_new_file(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n"})
    execute(ed, "e " + str(tmp_path / "new.txt"))
    assert ed.lines == [""] and ed.messages[-1].text.endswith("[New]")


def test_enew(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n"})
    execute(ed, "enew")
    assert ed.lines == [""] and ed.buf.path is None and len(ed.buffers) == 2


# -- windows and tabs --------------------------------------------------------------------------

def test_split_vsplit_new_close_only(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n", "b.txt": "b\n"})
    execute(ed, "sp")
    assert nwin(ed) == 2 and ed.tab.layout[0] == "col"
    execute(ed, "vs " + f["b.txt"])
    assert nwin(ed) == 3 and ed.lines == ["b"]
    execute(ed, "new")
    assert nwin(ed) == 4 and ed.lines == [""]
    execute(ed, "close")
    assert nwin(ed) == 3
    execute(ed, "only")
    assert nwin(ed) == 1


def test_close_last_window_is_e444(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n"})
    with pytest.raises(ExError) as e:
        execute(ed, "close")
    assert e.value.code == 444


def test_q_closes_a_window_then_quits(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n"})
    execute(ed, "sp")
    ed.feed("x")
    execute(ed, "q")                 # the buffer is still shown in the other window
    assert nwin(ed) == 1 and ed.requests == []
    with pytest.raises(ExError) as e:
        execute(ed, "q")
    assert e.value.code == 37
    execute(ed, "q!")
    assert ed.requests == ["app.quit"]


def test_only_keeps_changed_buffers_without_bang(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n", "b.txt": "b\n"})
    execute(ed, "sp " + f["b.txt"])
    ed.feed("x")
    ed.focus(ed.tab.windows[1])
    with pytest.raises(ExError) as e:
        execute(ed, "only")
    assert e.value.code == 445
    execute(ed, "only!")
    assert nwin(ed) == 1 and any(b.modified for b in ed.buffers)


def test_tabs(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n", "b.txt": "b\n"})
    execute(ed, "tabnew " + f["b.txt"])
    execute(ed, "tabnew")
    assert len(ed.tabs) == 3 and ed.tabs.index(ed.tab) == 2
    execute(ed, "tabn")
    assert ed.tabs.index(ed.tab) == 0
    execute(ed, "tabp")
    assert ed.tabs.index(ed.tab) == 2
    execute(ed, "tabn 2")
    assert ed.lines == ["b"]
    execute(ed, "tabclose")
    assert len(ed.tabs) == 2
    execute(ed, "tabonly")
    assert len(ed.tabs) == 1
    with pytest.raises(ExError) as e:
        execute(ed, "tabclose")
    assert e.value.code == 784


# -- buffers ---------------------------------------------------------------------------------

def test_buffer_list_and_moves(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n", "b.txt": "b\n", "c.txt": "c\n"})
    execute(ed, "e " + f["b.txt"])
    execute(ed, "e " + f["c.txt"])
    execute(ed, "ls")
    shown = [m.text for m in ed.messages[-3:]]
    assert shown[0].startswith("  1  h") and shown[1].startswith("  2 #h")   # # = the one before
    assert shown[2].startswith("  3 %a") and "line 1" in shown[2]
    execute(ed, "bn")
    assert ed.lines == ["a"]
    execute(ed, "bp")
    assert ed.lines == ["c"]
    execute(ed, "b 2")
    assert ed.lines == ["b"]
    execute(ed, "b c.txt")
    assert ed.lines == ["c"]
    with pytest.raises(ExError) as e:
        execute(ed, "b .txt")
    assert e.value.code == 93
    with pytest.raises(ExError) as e:
        execute(ed, "b 9")
    assert e.value.code == 86


def test_bn_refuses_changes_and_bd_bang(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n", "b.txt": "b\n"})
    execute(ed, "e " + f["b.txt"])
    ed.feed("x")
    with pytest.raises(ExError) as e:
        execute(ed, "bn")
    assert e.value.code == 37
    with pytest.raises(ExError) as e:
        execute(ed, "bd")
    assert e.value.code == 89
    execute(ed, "bd!")
    assert ed.lines == ["a"] and len(ed.buffers) == 1


def test_bd_last_buffer_leaves_an_empty_one(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n"})
    execute(ed, "bd")
    assert ed.lines == [""] and len(ed.buffers) == 1


# -- :r, :w parts ------------------------------------------------------------------------------

def test_read_file_cursor_on_first_new_line(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\nb\nc\n", "r.txt": "  r1\nr2\n"})
    ed.cursor = Pos(1, 0)
    execute(ed, "r " + f["r.txt"])
    assert ed.lines == ["a", "b", "  r1", "r2", "c"] and ed.cursor == Pos(2, 2)
    execute(ed, "0r " + f["r.txt"])
    assert ed.lines[:2] == ["  r1", "r2"] and ed.cursor == Pos(0, 2)
    with pytest.raises(ExError) as e:
        execute(ed, "r " + str(tmp_path / "nosuch"))
    assert e.value.code == 484


def test_write_part_and_append(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\nb\nc\n"})
    out = str(tmp_path / "o.txt")
    execute(ed, f"2,3w {out}")
    assert open(out, encoding="utf-8").read() == "b\nc\n"
    with pytest.raises(ExError) as e:
        execute(ed, f"1w {out}")
    assert e.value.code == 13
    execute(ed, f"1w >> {out}")
    assert open(out, encoding="utf-8").read() == "b\nc\na\n"
    with pytest.raises(ExError) as e:
        execute(ed, "1w")
    assert e.value.code == 140


# -- the shell -------------------------------------------------------------------------------

@posix
def test_filter_whole_and_part(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "c\n  a\nb\nz\n"})
    execute(ed, "1,3!sort")
    assert ed.lines == ["  a", "b", "c", "z"] and ed.cursor == Pos(0, 2)
    execute(ed, "2,3!tr a-z A-Z")
    assert ed.lines == ["  a", "B", "C", "z"] and ed.cursor == Pos(1, 0)
    ed.feed("u")
    assert ed.lines == ["  a", "b", "c", "z"]


@posix
def test_filter_empty_output_deletes(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\nb\nc\n"})
    execute(ed, "2!true")
    assert ed.lines == ["a", "c"]
    execute(ed, "%!false")
    assert ed.lines == [""] and ed.messages[-1].text == "shell returned 1"


@posix
def test_read_command_cursor_on_last_new_line(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\nb\nc\n"})
    execute(ed, r"r !printf 'p\n  q\n'")
    assert ed.lines == ["a", "p", "  q", "b", "c"] and ed.cursor == Pos(2, 2)
    execute(ed, "$r!echo end")
    assert ed.lines[-1] == "end"


@posix
def test_bang_output_percent_and_repeat(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "hello\n"})
    execute(ed, "!cat %")
    assert ed.messages[-1].text == "hello"
    execute(ed, "!!")
    assert ed.messages[-1].text == "hello"
    execute(ed, r"!echo 50\%")
    assert ed.messages[-1].text == "50%"
    execute(ed, "w !wc -l")
    assert ed.messages[-1].text.strip() == "1"


@posix
def test_shell_text_is_utf8(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "中文\n"})
    execute(ed, "%!cat")
    assert ed.lines == ["中文"]


def test_bang_needs_a_command(tmp_path):
    ed, f = editor(tmp_path, **{"a.txt": "a\n"})
    with pytest.raises(ExError) as e:
        execute(ed, "!")
    assert e.value.code == 471
    _ = os
