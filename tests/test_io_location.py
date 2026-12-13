"""io.location.parse: `file:line[:col]` as agents print it; a real file wins."""
import os

import pytest

from py_vim.io.location import parse


@pytest.mark.parametrize("arg,want", [
    ("src/app.py", ("src/app.py", None, None)),
    ("src/app.py:120", ("src/app.py", 120, None)),
    ("src/app.py:120:5", ("src/app.py", 120, 5)),
    ("src/app.py:120:5:", ("src/app.py", 120, 5)),
    ("src/app.py:120:", ("src/app.py", 120, None)),
    ("a:b:3", ("a:b", 3, None)),
    ("C:\\x\\a.py:3", ("C:\\x\\a.py", 3, None)),
    ("C:\\x\\a.py:3:7", ("C:\\x\\a.py", 3, 7)),
    ("C:12", ("C:12", None, None)),
    ("file:abc", ("file:abc", None, None)),
    ("中文.txt:9", ("中文.txt", 9, None)),
])
def test_parse(arg, want):
    assert parse(arg) == want


def test_real_file_with_colon_wins(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    if os.name == "nt":
        pytest.skip("':' is not allowed in Windows file names")
    (tmp_path / "notes:12").write_bytes(b"x\n")
    assert parse("notes:12") == ("notes:12", None, None)
    assert parse("notes:12:5") == ("notes:12", 5, None)      # `a:12` exists, `a` does not
    (tmp_path / "notes").write_bytes(b"y\n")
    assert parse("notes:12:5") == ("notes", 12, 5)           # both: the location reading
