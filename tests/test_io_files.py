"""io.files: every encoding, BOM and EOL read and written back byte for byte; the atomic save
keeps the file's mode, its links and its owner; a lossy save never happens."""
import codecs
import os
import stat
import sys

import pytest

from py_vim.io import files
from py_vim.io.files import SaveError, decode, encode

WIN = sys.platform == "win32"

# (bytes on disk, lines, encoding, bom, eol)
CASES = [
    (b"", [""], "utf-8", False, "\n"),
    (b"a\nb\n", ["a", "b"], "utf-8", False, "\n"),
    (b"a\r\nb\r\n", ["a", "b"], "utf-8", False, "\r\n"),
    ("中文\n😀\n".encode(), ["中文", "😀"], "utf-8", False, "\n"),
    (codecs.BOM_UTF8 + "é\r\n".encode(), ["é"], "utf-8", True, "\r\n"),
    (codecs.BOM_UTF16_LE + "a\r\n中\r\n".encode("utf-16-le"), ["a", "中"], "utf-16-le", True,
     "\r\n"),
    (codecs.BOM_UTF16_BE + "a\n中\n".encode("utf-16-be"), ["a", "中"], "utf-16-be", True, "\n"),
    (codecs.BOM_UTF32_LE + "a\n".encode("utf-32-le"), ["a"], "utf-32-le", True, "\n"),
    ("hello\r\nworld\r\n".encode("utf-16-le"), ["hello", "world"], "utf-16-le", False, "\r\n"),
    ("hello\nworld\n".encode("utf-16-be"), ["hello", "world"], "utf-16-be", False, "\n"),
    ("第一行\r\n第二行\r\n".encode("gbk"), ["第一行", "第二行"], "gbk", False, "\r\n"),
    ("中文 text\n".encode("gbk"), ["中文 text"], "gbk", False, "\n"),
    (b"caf\xe9\n", ["café"], "latin-1", False, "\n"),
    (b"caf\xe9 \xff\x80\n", ["café ÿ\x80"], "latin-1", False, "\n"),
    (b"\xff\xfea\x00\n\x00", ["a"], "utf-16-le", True, "\n"),   # FF FE is a BOM, as Vim's ucs-bom
]


@pytest.mark.parametrize("data,lines,enc,bom,eol", CASES)
def test_decode_and_back_byte_for_byte(data, lines, enc, bom, eol):
    d = decode(data)
    assert (d.lines, d.encoding, d.bom, d.eol) == (lines, enc, bom, eol)
    assert encode(d.lines, d.encoding, d.bom, d.eol) == data


def test_mixed_eol_stays_lf_with_the_cr_kept():
    d = decode(b"a\r\nb\nc\r\n")
    assert d.eol == "\n" and d.lines == ["a\r", "b", "c\r"]
    assert encode(d.lines, d.encoding, d.bom, d.eol) == b"a\r\nb\nc\r\n"


def test_lone_cr_is_text():
    d = decode(b"a\rb\n")
    assert d.lines == ["a\rb"] and d.eol == "\n"


def test_no_final_newline_gets_one_as_vim_fixeol():
    d = decode(b"a\nb")
    assert d.lines == ["a", "b"]
    assert encode(d.lines) == b"a\nb\n"


def test_only_newline_splits_lines():
    # form feed, vertical tab, U+2028: text, not line breaks (str.splitlines would split them)
    d = decode("a\x0cb\x0bc d\n".encode())
    assert d.lines == ["a\x0cb\x0bc d"]


def test_lossy_save_is_refused_with_e513():
    with pytest.raises(SaveError) as e:
        encode(["ok", "中😀"], "gbk")
    assert e.value.code == "E513" and "line 2" in e.value.text and "U+1F600" in e.value.text


def test_load_missing_file_is_a_new_buffer(tmp_path):
    b = files.load(str(tmp_path / "new.txt"))
    assert b.lines == [""] and b.path == str(tmp_path / "new.txt") and not b.modified


def test_load_folder_raises(tmp_path):
    with pytest.raises(IsADirectoryError if not WIN else PermissionError):
        files.load(str(tmp_path))


@pytest.mark.parametrize("data,lines,enc,bom,eol", CASES)
def test_load_save_round_trip(tmp_path, data, lines, enc, bom, eol):
    p = tmp_path / "f.txt"
    p.write_bytes(data)
    b = files.load(str(p))
    assert (b.lines, b.encoding, b.bom, b.eol) == (lines, enc, bom, eol)
    files.save(b)
    assert p.read_bytes() == data
    assert not list(tmp_path.glob("*.pvtmp"))


def test_save_after_edit_keeps_encoding_and_eol(tmp_path):
    p = tmp_path / "f.txt"
    p.write_bytes(codecs.BOM_UTF16_LE + "一\r\n二\r\n".encode("utf-16-le"))
    b = files.load(str(p))
    b.replace((1, 1), (1, 1), "三")
    assert b.modified
    stamp = files.save(b)
    assert not b.modified
    assert p.read_bytes() == codecs.BOM_UTF16_LE + "一\r\n二三\r\n".encode("utf-16-le")
    st = os.stat(p)
    assert (stamp.size, stamp.mtime_ns) == (st.st_size, st.st_mtime_ns)


def test_save_no_name_takes_the_path(tmp_path):
    b = files._make_buffer(["x"])
    with pytest.raises(SaveError) as e:
        files.save(b)
    assert e.value.code == "E32"
    files.save(b, str(tmp_path / "n.txt"))
    assert b.path == str(tmp_path / "n.txt") and (tmp_path / "n.txt").read_bytes() == b"x\n"


def test_save_as_other_path_keeps_buffer_modified(tmp_path):
    p = tmp_path / "a.txt"
    p.write_bytes(b"a\n")
    b = files.load(str(p))
    b.replace((0, 1), (0, 1), "b")
    files.save(b, str(tmp_path / "copy.txt"))
    assert b.modified and b.path == str(p)      # as Vim's `:w other`: still unsaved here


def test_save_fails_cleanly_leaves_file_alone(tmp_path):
    p = tmp_path / "g.txt"
    p.write_bytes("中\n".encode("gbk"))
    b = files.load(str(p))
    b.replace((0, 1), (0, 1), "😀")
    with pytest.raises(SaveError):
        files.save(b)
    assert p.read_bytes() == "中\n".encode("gbk") and b.modified
    assert sorted(x.name for x in tmp_path.iterdir()) == ["g.txt"]


@pytest.mark.skipif(WIN, reason="POSIX modes")
def test_save_keeps_mode(tmp_path):
    p = tmp_path / "run.sh"
    p.write_bytes(b"echo hi\n")
    os.chmod(p, 0o751)
    ino = os.stat(p).st_ino
    b = files.load(str(p))
    b.replace((0, 7), (0, 7), "!")
    files.save(b)
    st = os.stat(p)
    assert stat.S_IMODE(st.st_mode) == 0o751 and p.read_bytes() == b"echo hi!\n"
    assert st.st_ino != ino                      # it was a rename: atomic


@pytest.mark.skipif(WIN, reason="POSIX umask")
def test_new_file_mode_follows_umask(tmp_path):
    b = files._make_buffer(["x"])
    files.save(b, str(tmp_path / "new.txt"))
    assert stat.S_IMODE(os.stat(tmp_path / "new.txt").st_mode) == 0o666 & ~files.umask()


@pytest.mark.skipif(WIN, reason="symlinks need a privilege on Windows")
def test_symlink_stays_a_link(tmp_path):
    real = tmp_path / "real.txt"
    real.write_bytes(b"a\n")
    link = tmp_path / "link.txt"
    link.symlink_to(real)
    b = files.load(str(link))
    b.replace((0, 1), (0, 1), "b")
    files.save(b)
    assert link.is_symlink() and real.read_bytes() == b"ab\n"


def test_hard_link_written_in_place(tmp_path):
    a = tmp_path / "a.txt"
    a.write_bytes(b"a\n")
    os.link(a, tmp_path / "b.txt")
    b = files.load(str(a))
    b.replace((0, 1), (0, 1), "!")
    files.save(b)
    assert (tmp_path / "b.txt").read_bytes() == b"a!\n"      # both names see the change


@pytest.mark.skipif(WIN or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="POSIX permissions; root writes anything")
def test_read_only_file_needs_force(tmp_path):
    p = tmp_path / "ro.txt"
    p.write_bytes(b"a\n")
    os.chmod(p, 0o444)
    b = files.load(str(p))
    b.replace((0, 1), (0, 1), "b")
    with pytest.raises(SaveError) as e:
        files.save(b)
    assert e.value.code == "E505" and p.read_bytes() == b"a\n"
    files.save(b, force=True)
    assert p.read_bytes() == b"ab\n" and stat.S_IMODE(os.stat(p).st_mode) == 0o444


@pytest.mark.skipif(WIN or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="POSIX permissions; root writes anything")
def test_folder_not_writable_writes_in_place(tmp_path):
    d = tmp_path / "locked"
    d.mkdir()
    p = d / "f.txt"
    p.write_bytes(b"a\n")
    os.chmod(d, 0o555)
    try:
        b = files.load(str(p))
        b.replace((0, 1), (0, 1), "b")
        files.save(b)
        assert p.read_bytes() == b"ab\n"
    finally:
        os.chmod(d, 0o755)


def test_save_to_a_folder_is_refused(tmp_path):
    b = files._make_buffer(["x"])
    with pytest.raises(SaveError) as e:
        files.save(b, str(tmp_path))
    assert e.value.code == "E502"


def test_big_file_round_trip_speed(tmp_path):
    """20 MB of lines: load + save stays well within seconds (100 MB is batch 3's)."""
    import time
    p = tmp_path / "big.txt"
    p.write_bytes(b"".join(b"line %07d some text here\n" % i for i in range(800_000)))
    t0 = time.perf_counter()
    b = files.load(str(p))
    files.save(b, str(tmp_path / "big2.txt"))
    took = time.perf_counter() - t0
    assert len(b.lines) == 800_000
    assert (tmp_path / "big2.txt").read_bytes() == p.read_bytes()
    assert took < 5, f"{took:.2f} s"
