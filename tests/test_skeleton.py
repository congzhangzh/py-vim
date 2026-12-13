import subprocess
import sys

import py_vim
from py_vim.keys.notation import parse, vim_dq


def test_version_runs():
    r = subprocess.run([sys.executable, "-m", "py_vim", "--version"], capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode == 0 and r.stdout.startswith("py-vim "), r


def test_main_help():
    assert py_vim.main(["--help"]) == 0


def test_notation_chars():
    assert parse("ciwX<Esc>") == ["c", "i", "w", "X", "\x1b"]
    assert parse("<C-r><c-a><C-[><CR><cr><BS><Tab><Space><lt><Bar><Bslash>") == \
        ["\x12", "\x01", "\x1b", "\r", "\r", "\x08", "\t", " ", "<", "|", "\\"]
    assert parse("<S-a><M-x><A-x>") == ["A", "<M-x>", "<M-x>"]


def test_notation_named_and_plain_lt():
    assert parse("<Up><s-left><C-Home><F5><Del>") == ["<Up>", "<S-Left>", "<C-Home>", "<F5>", "<Del>"]
    assert parse("a<b c<>d<x") == list("a<b c<>d<x")   # not key names: plain characters
    assert parse("<lt>Esc>") == ["<", "E", "s", "c", ">"]


def test_vim_dq():
    assert vim_dq('a"b\\c<Esc><notakey>') == 'a\\"b\\\\c\\<Esc><notakey>'


def test_about_version_in_checkout():
    from py_vim import about
    v = about.version()
    assert v == "dev" or (v.startswith(("dev ·", "2")) and "·" in v), v   # "dev": no commit to name
    assert about.SLOGAN.startswith(about.MOTTO + " · by CZ")


def test_notation_modified_specials_spelled_as_vim():
    assert parse("<M-lt><M-Bar><M-Bslash><C-S-Esc>") == ["<M-lt>", "<M-Bar>", "<M-Bslash>", "<C-S-Esc>"]


def test_main_runs_the_ui_headless(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("hello\n", encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "py_vim", "--screen", "40x6", str(f)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0 and "hello" in r.stdout, r


def test_whatsnew_parses_and_has_english():
    import tomllib
    from importlib.resources import files
    d = tomllib.loads(files("py_vim").joinpath("whatsnew.toml").read_text(encoding="utf-8"))
    assert d and all(v["en"] for v in d.values())
