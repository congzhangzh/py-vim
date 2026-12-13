"""The save/quit commands (first the RM's bridge for 20261213.1, now py_vim.ex) on the real engine."""
import pytest

from py_vim.ex import ExError, execute
from py_vim.keys.editor import open_editor
from py_vim.keys.notation import parse


def ed_on(tmp_path, data=b"abc\n"):
    p = tmp_path / "f.txt"
    p.write_bytes(data)
    return open_editor([str(p)]), p


def test_w_saves_and_q_quits(tmp_path):
    ed, p = ed_on(tmp_path)
    ed.feed(parse("Ax<Esc>:w<CR>"))
    assert p.read_bytes() == b"abcx\n" and not ed.buf.modified
    ed.feed(parse(":q<CR>"))
    assert ed.requests == ["app.quit"]


def test_q_refuses_unsaved_and_q_bang_quits(tmp_path):
    ed, p = ed_on(tmp_path)
    ed.feed(parse("x"))
    with pytest.raises(ExError) as e:
        execute(ed, "q")
    assert "E37" in str(e.value) and ed.requests == []
    execute(ed, "q!")
    assert ed.requests == ["app.quit"] and p.read_bytes() == b"abc\n"


def test_wq_x_and_w_file(tmp_path):
    ed, p = ed_on(tmp_path)
    ed.feed(parse("x"))
    execute(ed, "w " + str(tmp_path / "other.txt"))
    assert (tmp_path / "other.txt").read_bytes() == b"bc\n"
    execute(ed, "x")
    assert ed.requests == ["app.quit"]


def test_gbk_round_trip_on_the_engine(tmp_path):
    ed, p = ed_on(tmp_path, "第一行\r\n".encode("gbk"))
    ed.feed(parse("A!<Esc>:wq<CR>"))
    assert p.read_bytes() == "第一行!\r\n".encode("gbk") and ed.requests == ["app.quit"]
