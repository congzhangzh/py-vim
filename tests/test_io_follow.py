"""io.linediff, io.follow and io.gutter: an agent changes the file, the buffer follows on the same
text; a buffer with unsaved changes gets the banner; the gutter marks what changed against git
HEAD or the file as opened."""
import os
import random
import shutil
import subprocess

import pytest

from py_vim.io import files, follow, gutter, linediff
from py_vim.io._minibuf import Buffer as MiniBuffer
from py_vim.keys.editor import open_editor
from py_vim.keys.notation import parse


# -- linediff --------------------------------------------------------------------------------
def test_apply_random_edits_reaches_the_target():
    rnd = random.Random(7)
    words = ["a", "b", "c", "", "d", "中", "😀"]
    for _ in range(400):
        old = [rnd.choice(words) for _ in range(rnd.randint(1, 12))]
        new = [rnd.choice(words) for _ in range(rnd.randint(1, 12))]
        b = MiniBuffer(list(old))
        heard = []
        b.listeners.append(heard.append)
        ops = linediff.apply(b, new)
        assert b.lines == new, (old, new)
        assert len(heard) <= len(linediff.hunks(ops)) + 1


def test_opcodes_cut_head_and_tail():
    a = [str(i) for i in range(10000)]
    b = a[:5000] + ["new"] + a[5000:]
    ops = linediff.opcodes(a, b)
    assert linediff.hunks(ops) == [("insert", 5000, 5000, 5000, 5001)]
    assert linediff.map_line(ops, 7000) == 7001 and linediff.map_line(ops, 10) == 10


def test_map_line_in_a_deleted_region():
    ops = linediff.opcodes(["a", "b", "c", "d"], ["a", "d"])
    assert linediff.map_line(ops, 2) == 0 and linediff.map_line(ops, 3) == 1


# -- follow on the engine's Editor ----------------------------------------------------------
def write(p, text, enc="utf-8"):
    """An agent's write: a new file renamed over (a new inode and mtime)."""
    tmp = str(p) + ".agent"
    with open(tmp, "wb") as f:
        f.write(text.encode(enc) if isinstance(text, str) else text)
    os.replace(tmp, p)


def setup_editor(tmp_path, text="one\ntwo\nthree\nfour\n"):
    p = tmp_path / "f.txt"
    p.write_bytes(text.encode())
    ed = open_editor([str(p)])
    fol = follow.Follower(ed, interval=0)
    fol.poll()                                   # first sight
    return p, ed, fol


def test_clean_buffer_reloads_on_the_same_text(tmp_path):
    p, ed, fol = setup_editor(tmp_path)
    ed.feed(parse("jjma"))                       # cursor on "three", mark a there
    write(p, "zero\none\ntwo\nthree\nfour\n")
    assert fol.poll() == 1
    assert ed.buf.lines == ["zero", "one", "two", "three", "four"]
    assert not ed.buf.modified and ed.win.cursor.line == 3
    ed.feed(parse("gg'a"))
    assert ed.win.cursor.line == 3               # the mark moved with its text
    ed.feed(parse("u"))                          # one undo step takes the whole reload back
    assert ed.buf.lines == ["one", "two", "three", "four"]
    assert any("reloaded" in m.text for m in ed.messages)


def test_our_own_save_is_no_change(tmp_path):
    p, ed, fol = setup_editor(tmp_path)
    ed.feed(parse("Ax<Esc>"))
    assert ed.save()
    assert fol.poll() == 0 and fol.reloads == 0 and not fol.conflicts


def test_touch_with_same_text_is_no_change(tmp_path):
    p, ed, fol = setup_editor(tmp_path)
    tick = ed.buf.changedtick
    write(p, "one\ntwo\nthree\nfour\n")
    assert fol.poll() == 0 and ed.buf.changedtick == tick


def test_encoding_and_eol_follow_the_file(tmp_path):
    p, ed, fol = setup_editor(tmp_path)
    write(p, "one\r\n二\r\n", "gbk")
    fol.poll()
    b = ed.buf
    assert b.lines == ["one", "二"] and (b.encoding, b.eol) == ("gbk", "\r\n")
    assert not b.modified


def test_modified_buffer_gets_the_banner_then_keep(tmp_path):
    p, ed, fol = setup_editor(tmp_path)
    ed.feed(parse("ggAmine<Esc>"))
    write(p, "theirs\n")
    assert fol.poll() == 1
    c = fol.banner()
    assert c is not None and c.disk.lines == ["theirs"] and ed.buf.lines[0] == "onemine"
    assert fol.poll() == 0                       # the same change: no second banner
    assert fol.act("follow.keep")
    assert fol.banner() is None and ed.buf.lines[0] == "onemine" and ed.buf.modified
    assert fol.poll() == 0


def test_banner_take_theirs(tmp_path):
    p, ed, fol = setup_editor(tmp_path)
    ed.feed(parse("ggAmine<Esc>"))
    write(p, "one\ntwo\nTHREE\nfour\n")
    fol.poll()
    assert fol.act("follow.take")
    assert ed.buf.lines == ["one", "two", "THREE", "four"] and not ed.buf.modified
    assert fol.banner() is None and fol.poll() == 0


def test_banner_compare_opens_disk_version_beside(tmp_path):
    p, ed, fol = setup_editor(tmp_path)
    ed.feed(parse("ggAmine<Esc>"))
    write(p, "theirs\n")
    fol.poll()
    n = len(ed.tab.windows)
    assert fol.act("follow.compare")
    assert len(ed.tab.windows) == n + 1 and ed.win.buffer.lines == ["theirs"]
    assert fol.banner(ed.buffers[0]) is not None  # still to answer: keep or take


def test_saving_yours_answers_the_banner(tmp_path):
    p, ed, fol = setup_editor(tmp_path)
    ed.feed(parse("ggAmine<Esc>"))
    write(p, "theirs\n")
    fol.poll()
    assert ed.save()
    fol.poll()
    assert fol.banner() is None and p.read_bytes() == b"onemine\ntwo\nthree\nfour\n"


def test_deleted_file_keeps_the_text(tmp_path):
    p, ed, fol = setup_editor(tmp_path)
    os.remove(p)
    fol.poll()
    assert ed.buf.lines == ["one", "two", "three", "four"]
    assert any("deleted" in m.text for m in ed.messages)


def test_poll_is_rate_limited(tmp_path):
    p, ed, _ = setup_editor(tmp_path)
    t = [0.0]
    fol = follow.Follower(ed, interval=0.25, clock=lambda: t[0])
    fol.poll()
    write(p, "x\n")
    t[0] = 0.1
    assert fol.poll() == 0
    t[0] = 0.3
    assert fol.poll() == 1


def test_editor_knows_its_follower(tmp_path):
    _, ed, fol = setup_editor(tmp_path)
    assert ed.follower is fol


# -- the gutter ----------------------------------------------------------------------------
def test_gutter_against_the_file_as_opened(tmp_path):
    p = tmp_path / "plain.txt"
    p.write_bytes(b"a\nb\nc\nd\n")
    b = files.load(str(p))
    assert gutter.changes(b) == []
    b.replace((1, 0), (1, 1), "B")               # change line 2
    b.replace((3, 1), (3, 1), "\nnew")           # add a line after d
    b.replace((0, 0), (1, 0), "")                # delete line 1
    assert gutter.changes(b) == [(0, 0, "change"), (3, 3, "add")]  # a, b -> B; d + new


GIT = shutil.which("git")


@pytest.mark.skipif(GIT is None, reason="no git")
def test_gutter_against_git_head(tmp_path):
    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t",
                        "-c", "user.email=t@example.invalid", *a], check=True,
                       capture_output=True)
    git("init", "-q")
    p = tmp_path / "t.py"
    p.write_bytes(b"one\r\ntwo\r\nthree\r\n")        # CRLF in the tree compares with git's
    git("add", "t.py")
    git("commit", "-q", "-m", "c1")
    p.write_bytes(b"one\r\nTWO\r\nthree\r\nfour\r\n")   # an agent's change before we open it
    b = files.load(str(p))
    assert gutter.changes(b) == [(1, 1, "change"), (3, 3, "add")]
    b.replace((0, 0), (1, 0), "")                        # delete line one in the buffer
    assert gutter.changes(b) == [(0, 0, "change"), (2, 2, "add")]   # one, two -> TWO
    git("commit", "-q", "-am", "c2")                     # HEAD moves: the base follows it
    b2 = files.load(str(p))
    assert gutter.changes(b2) == []


@pytest.mark.skipif(GIT is None, reason="no git")
def test_gutter_untracked_in_a_repo_uses_as_opened(tmp_path):
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    p = tmp_path / "new.txt"
    p.write_bytes(b"x\n")
    b = files.load(str(p))
    assert gutter.changes(b) == []
    b.replace((0, 1), (0, 1), "\ny")
    assert gutter.changes(b) == [(1, 1, "add")]


def test_gutter_is_cached_per_changedtick(tmp_path, monkeypatch):
    p = tmp_path / "c.txt"
    p.write_bytes(b"a\n")
    b = files.load(str(p))
    gutter.changes(b)
    calls = []
    real = linediff.opcodes
    monkeypatch.setattr(linediff, "opcodes", lambda a, c: calls.append(1) or real(a, c))
    gutter.changes(b)
    gutter.changes(b)
    assert calls == []
    b.replace((0, 1), (0, 1), "!")
    gutter.changes(b)
    assert calls == [1]
