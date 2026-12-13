"""io.swap: unsaved work is kept in a swap file outside the project; a crash's work is offered
back when the file is opened again; a live owner is only warned about."""
import json
import os
import subprocess
import sys

import pytest

from py_vim.io import swap
from py_vim.keys.editor import open_editor
from py_vim.keys.notation import parse


@pytest.fixture(autouse=True)
def state_dir(tmp_path, monkeypatch):
    d = tmp_path / "state"
    monkeypatch.setenv("PY_VIM_STATE_DIR", str(d))
    return d


def make(tmp_path, text=b"one\ntwo\n"):
    p = tmp_path / "proj" / "f.txt"
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(text)
    ed = open_editor([str(p)])
    t = [0.0]
    k = swap.Keeper(ed, interval=2.0, clock=lambda: t[0])
    return p, ed, k, t


def test_written_while_modified_and_removed_on_save(tmp_path):
    p, ed, k, t = make(tmp_path)
    k.poll()
    sp = swap.swap_path(str(p))
    assert not os.path.exists(sp)                # clean: no swap
    ed.feed(parse("Ax<Esc>"))
    k.poll()
    d = swap.read(sp)
    assert d["lines"] == ["onex", "two"] and d["pid"] == os.getpid()
    assert os.path.dirname(sp) == swap.swap_dir()
    assert sorted(os.listdir(p.parent)) == ["f.txt"]     # nothing beside the file
    if os.name != "nt":
        assert oct(os.stat(swap.swap_dir()).st_mode & 0o777) == "0o700"
    ed.feed(parse("Ay<Esc>"))
    t[0] = 1.0
    k.poll()
    assert swap.read(sp)["lines"] == ["onex", "two"]     # within INTERVAL: not yet
    t[0] = 2.5
    k.poll()
    assert swap.read(sp)["lines"] == ["onexy", "two"]
    assert ed.save()
    k.poll()
    assert not os.path.exists(sp)


def test_close_removes_this_sessions_swaps(tmp_path):
    p, ed, k, _ = make(tmp_path)
    ed.feed(parse("Ax<Esc>"))
    k.poll()
    k.close()
    assert not os.path.exists(swap.swap_path(str(p)))


def dead_pid():
    pr = subprocess.Popen([sys.executable, "-c", "pass"])
    pr.wait()
    return pr.pid


def plant(p, lines, pid):
    os.makedirs(swap.swap_dir(), exist_ok=True)
    with open(swap.swap_path(str(p)), "w", encoding="utf-8") as f:
        json.dump({"v": 1, "path": str(p), "pid": pid, "time": 1.0, "encoding": "utf-8",
                   "bom": False, "eol": "\n", "lines": lines}, f)


def test_crash_work_is_offered_and_recovered(tmp_path):
    p = tmp_path / "proj" / "f.txt"
    p.parent.mkdir()
    p.write_bytes(b"one\ntwo\n")
    plant(p, ["one", "two", "lost work"], dead_pid())
    ed = open_editor([str(p)])
    k = swap.Keeper(ed)
    k.poll()
    f = k.found()
    assert f is not None and f.lines[-1] == "lost work" and not f.alive
    assert any("ended" in m.text for m in ed.messages)
    k.poll()                                      # pending: the crash's swap is not overwritten
    assert swap.read(swap.swap_path(str(p)))["lines"][-1] == "lost work"
    assert k.act("swap.recover")
    assert ed.buf.lines == ["one", "two", "lost work"] and ed.buf.modified
    ed.feed(parse("u"))                           # one undo step
    assert ed.buf.lines == ["one", "two"]
    ed.feed(parse("<C-r>"))
    k.poll()                                      # now this session's swap, same place
    assert swap.read(swap.swap_path(str(p)))["pid"] == os.getpid()
    assert ed.save()
    k.poll()
    assert not os.path.exists(swap.swap_path(str(p)))
    assert p.read_bytes() == b"one\ntwo\nlost work\n"


def test_crash_work_discarded(tmp_path):
    p = tmp_path / "f.txt"
    p.write_bytes(b"a\n")
    plant(p, ["b"], dead_pid())
    ed = open_editor([str(p)])
    k = swap.Keeper(ed)
    k.poll()
    assert k.act("swap.discard")
    assert not os.path.exists(swap.swap_path(str(p))) and ed.buf.lines == ["a"]
    assert k.found() is None and not k.act("swap.recover")


def test_swap_with_the_same_text_is_just_removed(tmp_path):
    p = tmp_path / "f.txt"
    p.write_bytes(b"a\n")
    plant(p, ["a"], dead_pid())
    ed = open_editor([str(p)])
    k = swap.Keeper(ed)
    k.poll()
    assert k.found() is None and not os.path.exists(swap.swap_path(str(p)))


def test_live_owner_is_warned_not_touched(tmp_path):
    p = tmp_path / "f.txt"
    p.write_bytes(b"a\n")
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        plant(p, ["theirs"], other.pid)
        ed = open_editor([str(p)])
        k = swap.Keeper(ed)
        k.poll()
        assert k.found() is None
        assert any(f"pid {other.pid}" in m.text for m in ed.messages)
        assert swap.read(swap.swap_path(str(p)))["lines"] == ["theirs"]
    finally:
        other.kill()
        other.wait()


def test_swap_names_are_distinct_and_safe(tmp_path):
    a = swap.swap_path(str(tmp_path / "a b" / "中.txt"))
    b = swap.swap_path(str(tmp_path / "a_b" / "中.txt"))
    assert a != b and a.endswith(swap.SUFFIX)
    assert os.sep not in os.path.basename(a) and ":" not in os.path.basename(a)
