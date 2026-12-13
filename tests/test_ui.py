"""The UI, headless: the frame (menu bar, title, gutter, text, scroll bar, command line, bottom
bar), the blue theme, keys to tokens, the app's paths (keys, paste, mouse on the bars, the
Editor's requests), CJK / emoji / Tab cells and the cursor, narrow screens, the renderer's
cursor and 16 colours, and the terminal under a pty with Ctrl+C / Ctrl+Z as keys."""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import time

import pytest

from py_vim import about
from py_vim.term import text
from py_vim.term.caps import ANSI16, MODERN, detect
from py_vim.term.input import Key, Mouse, Paste, Resize, ScriptedInput
from py_vim.term.render import DiffRenderer, sgr
from py_vim.term.screen import Screen, Style
from py_vim.ui import i18n, theme
from py_vim.ui.app import App, Args, headless, make_editor, parse_args, run
from py_vim.ui.fake import Buffer, FakeEditor, Pos
from py_vim.ui.keys import token
from py_vim.ui.view import cells, vcol_of, wrap_rows


@pytest.fixture(autouse=True)
def _english():
    i18n.set_lang("en")
    text.set_grapheme_mode(True)
    yield
    i18n.set_lang("en")


def app_with(lines: list[str], size=(80, 24), **kw) -> App:
    ed = FakeEditor([Buffer(list(lines), kw.pop("path", "src/app.py"))], **kw)
    a = App(ed, ScriptedInput(size=size), None, MODERN)
    a.step()
    return a


def rows(a: App) -> list[str]:
    return [r.rstrip() for r in a.screen.text()]


# -- the frame ------------------------------------------------------------------------------
def test_frame_layout_blue():
    a = app_with(['def main():', '    print("hello")'])
    r = rows(a)
    assert r[0].split() == ["File", "Edit", "Search", "View", "Options", "Help"]
    assert " src/app.py " in r[1] and r[1].startswith("─")
    assert r[2] == ' def main():' + " " * 67 + "▲"
    assert r[3].startswith('     print("hello")')
    assert r[4].startswith(" ~")
    assert r[22] == ""                                     # the command line, empty
    assert r[23].startswith(" F1 Help  F2 Save  F3 Open  F7 Find   ")     # 80 cells: 4 fit whole
    assert r[23].endswith(" NORMAL  Ln 1, Col 1 │ UTF-8 │ LF")
    th = theme.Theme("blue")
    assert a.screen.styles[5][10] is th["text"] and th["text"].bg == theme.BLUE   # the blue page
    assert a.screen.styles[0][30] is th["menubar"] and th["menubar"].bg == theme.GREY
    assert a.screen.styles[0][2] is th["menubar_hot"]                            # the F of File
    assert a.screen.cursor == (1, 2) and a.screen.cursor_shape == "block"
    w = a.editor.win
    assert (w.height, w.width) == (20, 78)                 # 24 - menu, title, cmdline, bar; 80 - sign, scroll


def test_motto_only_whole_and_unsaved_dot():
    a = app_with(["x"], size=(140, 10))
    assert about.MOTTO in a.screen.text()[9]
    a = app_with(["x"], size=(100, 10))
    assert about.MOTTO not in a.screen.text()[9] and "many" not in a.screen.text()[9]
    assert rows(a)[9].startswith(" F1 Help  F2 Save  F3 Open  F7 Find  F10 Menu  :q Quit ")
    a.feed_keys("x")
    a.step()
    assert rows(a)[9].endswith("LF ●")


def test_four_languages_and_no_missing_key():
    ks = i18n.keys()
    assert all(ks[lang] == ks["en"] for lang in i18n.LANGS), {l: ks["en"] ^ ks[l] for l in ks}
    for lang, first in (("zh", "文件(F)"), ("ja", "ファイル(F)"), ("fr", "Fichier")):
        i18n.set_lang(lang)
        a = app_with(["x"], size=(100, 10))
        assert rows(a)[0].split()[0] == first
    i18n.set_lang("fr")
    a = app_with(["x"], size=(100, 10))
    assert "Recherche(S)" in rows(a)[0]                     # the key letter stays S everywhere
    assert i18n.detect({"LANG": "zh_CN.UTF-8"}) == "zh" and i18n.detect({"LANG": "de_DE.UTF-8"}) == "en"
    assert i18n.detect({"LC_ALL": "C", "LANG": "ja_JP.UTF-8"}) == "ja"


def test_numbers_signs_and_relative(monkeypatch):
    a = app_with([f"line {i}" for i in range(12)], size=(40, 12))
    a.editor.options.number = True
    a.feed_keys("jj")
    a.step()
    r = rows(a)
    assert r[2].startswith("   1 line 0") and r[4].startswith("   3 line 2")   # numberwidth 4
    assert a.screen.styles[4][3] is a.theme["gutter_cur"]
    a.editor.options.relativenumber = True
    a._dirty = True
    a.step()
    r = rows(a)
    assert r[2].startswith("   2 line 0") and r[4].startswith("   3 line 2") and r[5].startswith("   1 line 3")
    import types
    fake_gutter = types.ModuleType("py_vim.io.gutter")
    fake_gutter.changes = lambda buf: [(0, 0, "add"), (2, 3, "change"), (5, 5, "delete")]
    monkeypatch.setitem(sys.modules, "py_vim.io.gutter", fake_gutter)
    a.editor.feed(["x"])                                    # a change: the marks are asked again
    a._dirty = True
    a.step()
    r = rows(a)
    assert [r[y][0] for y in (2, 3, 4, 5, 7)] == ["▌", " ", "▌", "▌", "▁"]
    assert a.screen.styles[2][0] is a.theme["sign_add"] and a.screen.styles[7][0] is a.theme["sign_delete"]


def test_simple_mode_has_no_tildes_and_its_own_buttons():
    a = app_with(["x"], size=(100, 10), simple=True)
    r = rows(a)
    assert r[3].strip() == "█" and "~" not in "".join(r)
    assert r[9].startswith(" F1 Help  ^S Save  F3 Open  ^F Find  ^G Go to  F10 Menu  ^Q Quit")
    assert " SIMPLE " in r[9] and a.screen.cursor_shape == "bar"


@pytest.mark.parametrize("cols,rows_", [(1, 1), (2, 2), (5, 3), (10, 4), (20, 6), (12, 30), (300, 2)])
def test_tiny_screens_never_break(cols, rows_):
    a = app_with(["中文 text", "\tx"], size=(cols, rows_))
    assert len(a.screen.text()) == rows_
    a.feed_keys("ihello<Esc>")
    a.step()
    a.handle(Resize(cols + 3, rows_ + 1))
    a.step()
    assert len(a.screen.text()) == rows_ + 1


def test_narrow_bar_drops_whole_buttons_status_stays():
    a = app_with(["x"], size=(50, 8))
    bar = rows(a)[7]
    assert bar.startswith(" F1 Help ") and "NORMAL" in bar and "Ln 1, Col 1" in bar
    assert "F3 Op" not in bar or "F3 Open" in bar
    a = app_with(["x"], size=(30, 8))
    bar = rows(a)[7]
    assert "NORMAL" in bar and "UTF-8" not in bar           # the encoding went first
    for x0, x1, y, target in a.layout["buttons"]:
        assert x1 <= 30


# -- text as cells ---------------------------------------------------------------------------
def test_cells_tabs_controls_wide():
    shown, widths, starts, total, special = cells("a\tb中\x01", 8, True)
    assert shown == ("a", " " * 7, "b", "中", "^A") and widths == (1, 7, 1, 2, 2)
    assert starts == (0, 1, 2, 3, 4) and total == 13 and special == frozenset({4})
    fam = "👨‍👩‍👧"
    shown, widths, starts, total, _ = cells(f"x{fam}y", 8, True)
    assert shown == ("x", fam, "y") and widths == (1, 2, 1) and starts == (0, 1, 1 + len(fam))
    assert vcol_of(f"x{fam}y", 1 + len(fam), 8) == 3
    assert vcol_of(f"x{fam}y", 2, 8) == 1                   # inside the cluster: its start
    assert vcol_of("\tx", 0, 8) == 0 and vcol_of("\tx", 0, 8, end_of_tab=True) == 7
    assert vcol_of("abc", 3, 8) == 3                         # past the end (insert mode)
    assert wrap_rows((1, 1, 2, 1), 3) == [0, 2]


def test_wrap_and_wide_char_at_the_edge():
    # 20 cells wide: 1 sign + 18 text + 1 scroll bar; "a"*17 then 中 does not fit: ">" and down
    a = app_with(["a" * 17 + "中b"], size=(20, 8))
    r = rows(a)
    assert r[2] == " " + "a" * 17 + ">▲"
    assert r[3].startswith(" 中b")
    a.feed_keys("$")
    a.step()
    assert a.screen.cursor == (3, 3)                        # on the b, second row


def test_nowrap_scrolls_sideways():
    a = app_with(["0123456789" * 5], size=(20, 8))
    a.editor.options.wrap = False
    a.feed_keys("$")
    a.step()
    w = a.editor.win
    assert w.leftcol == 50 - 18 and a.screen.cursor == (18, 2)
    assert rows(a)[2].startswith(" 23456789")


def test_cursor_on_cjk_and_tab():
    a = app_with(["中文x", "\tz"], size=(40, 8))
    a.feed_keys("ll")
    a.step()
    assert a.screen.cursor == (5, 2)                         # 中 文 are 2 cells each
    a.feed_keys("j0")
    a.step()
    assert a.screen.cursor == (8, 3)                         # normal mode: the Tab's last cell
    a.feed_keys("i")
    a.step()
    assert a.screen.cursor == (1, 3) and a.screen.cursor_shape == "bar"


def test_scroll_keeps_the_cursor_on_screen():
    a = app_with([str(i) for i in range(100)], size=(40, 12))
    a.feed_keys("G")
    a.step()
    w = a.editor.win
    assert w.top == 100 - w.height and a.screen.cursor[1] == 2 + w.height - 1
    a.feed_keys("gg")
    a.step()
    assert w.top == 0
    a.handle(Mouse(5, 5, "wheel_down"))
    a.step()
    assert w.top == 3 and w.cursor.line == 3                 # the cursor stays on the page
    assert "█" in "".join(r[-1] for r in rows(a)[3:10])      # the thumb moved off the top


def test_visual_selection_is_drawn():
    a = app_with(["abcdef", "ghij"], size=(80, 8))
    a.feed_keys("lvlj")
    a.step()
    st = a.screen.styles
    vis = a.theme["visual"]
    assert [st[2][x] is vis for x in range(1, 8)] == [False, True, True, True, True, True, False]
    assert [st[3][x] is vis for x in range(1, 5)] == [True, True, True, False]
    assert rows(a)[7].startswith(" y Copy  d Cut ")


# -- the app's paths --------------------------------------------------------------------------
def test_keys_to_tokens():
    K = Key
    assert token(K("q")) == "q" and token(K("中")) == "中"
    assert token(K("r", ctrl=True)) == "\x12" and token(K("c", ctrl=True)) == "\x03"
    assert token(K("up")) == "<Up>" and token(K("left", shift=True)) == "<S-Left>"
    assert token(K("home", ctrl=True)) == "<C-Home>" and token(K("pgdn")) == "<PageDown>"
    assert token(K("x", alt=True)) == "<M-x>" and token(K("x", ctrl=True, alt=True)) == "<C-M-x>"
    assert token(K("enter")) == "\r" and token(K("esc")) == "\x1b" and token(K("backspace")) == "\x08"
    assert token(K("tab", shift=True)) == "<S-Tab>" and token(K("delete")) == "<Del>"
    assert token(K("f5")) == "<F5>" and token(K("space")) == " "


def test_typing_and_quit_paths():
    a = app_with(["abc"])
    for k in [Key("i"), Key("X"), Key("esc"), Key(":"), Key("q"), Key("enter")]:
        a.input.push(k)
    a.step()
    assert a.editor.win.buffer.lines == ["Xabc"]
    assert not a.state.quit and "E37" in rows(a)[22]          # modified: Vim's refusal shown
    a.feed_keys(":q!<CR>")
    assert a.state.quit


def test_cmdline_shown_with_its_cursor():
    a = app_with(["abc"])
    a.feed_keys(":set nu")
    a.step()
    assert rows(a)[22] == ":set nu" and a.screen.cursor == (7, 22)
    assert rows(a)[23].startswith(" Enter Run  Esc Cancel  Tab Complete") and " COMMAND " in rows(a)[23]
    a.feed_keys("<CR>")
    a.step()
    assert rows(a)[2].startswith("   1 abc")


def test_ctrl_c_is_a_key_and_ctrl_z_suspends_only_in_vim_modes():
    a = app_with(["abc"])
    a.handle(Key("c", ctrl=True))
    a.step()
    assert ":qa!" in rows(a)[22]                              # the engine's answer, no quit
    calls = []

    class T:
        def suspend(self):
            calls.append(1)
            return True
    a.terminal = T()
    a.handle(Key("z", ctrl=True))
    assert calls == [1]
    a.act("options.mode_toggle")
    a.handle(Key("z", ctrl=True))                             # Simple: Ctrl+Z is the engine's (undo)
    assert calls == [1]


def test_paste_is_text_not_keys():
    a = app_with(["ab"])
    a.handle(Paste("x:q<CR>\n  y"))
    assert a.editor.win.buffer.lines == ["ax:q<CR>", "  yb"] and not a.state.quit   # like "*p (§7)


def test_click_the_bars():
    a = app_with(["abc"], size=(100, 10))
    x0, x1, y, target = next(b for b in a.layout["status"] if b[3] == "options.mode_toggle")
    a.handle(Mouse(x0 + 1, y, "press", 0))
    assert a.editor.mode == "simple"
    a.step()
    x0, x1, y, target = next(b for b in a.layout["buttons"] if b[3] == "help.overview")
    a.handle(Mouse(x0, y, "press", 0))
    assert a.state.overlay == "overview"
    a.handle(Key("esc"))
    assert a.state.overlay is None


def test_f2_saves_and_file_line_col(tmp_path):
    p = tmp_path / "f.txt"
    p.write_text("one\r\ntwo 中\r\n", encoding="utf-8")
    ed = make_editor(parse_args([f"{p}:2:5"]))
    assert ed.win.cursor == Pos(1, 4) and ed.win.buffer.eol == "\r\n"
    a = App(ed, ScriptedInput(size=(80, 10)), None, MODERN)
    a.step()
    assert rows(a)[9].endswith("Ln 2, Col 5 │ UTF-8 │ CRLF")
    a.feed_keys("x")
    a.handle(Key("f2"))
    assert p.read_bytes() == "one\r\ntwo \r\n".encode("utf-8")
    a.step()
    assert "2L" in rows(a)[8]


def test_screen_flag_prints_the_frame(tmp_path):
    p = tmp_path / "hello.py"
    p.write_text('print("hi")\n', encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "py_vim.ui", "--screen", "60x8", "--lang", "ja", str(p)],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert len(lines) == 8 and lines[0].split()[0] == "ファイル(F)" and lines[2].startswith(' print("hi")')
    assert "ノーマル" in lines[7]


def test_args():
    a = parse_args(["--simple", "--lang=zh", "--screen", "80x24", "--", "-weird"])
    assert (a.simple, a.lang, a.screen, a.files) == (True, "zh", "80x24", ["-weird"])
    with pytest.raises(SystemExit):
        parse_args(["--nope"])


def test_out_of_band_written_after_the_frame():
    out = io.BytesIO()
    ed = FakeEditor([Buffer(["x"])])
    r = DiffRenderer(out, MODERN)
    a = App(ed, ScriptedInput(size=(20, 6)), r, MODERN)
    r.start()
    a.out_of_band.append("\x1b]52;c;eA==\x07")
    a.step()
    data = out.getvalue()
    assert data.endswith(b"\x1b]52;c;eA==\x07") and not a.out_of_band


# -- the renderer: the cursor and 16 colours -----------------------------------------------------
def test_renderer_cursor_moves_and_hides():
    out = io.BytesIO()
    r = DiffRenderer(out, MODERN)
    r.start()
    s = Screen(10, 3)
    s.put(0, 0, "abc")
    s.cursor, s.cursor_shape = (1, 2), "bar"
    r.present(s)
    data = out.getvalue()
    assert data.endswith(b"\x1b[6 q\x1b[3;2H\x1b[?25h\x1b[?2026l")
    out.seek(0), out.truncate()
    assert r.present(s) == 0                                  # nothing changed: nothing sent
    s.cursor = (2, 2)
    r.present(s)
    assert out.getvalue() == b"\x1b[?2026h\x1b[C\x1b[?2026l"
    out.seek(0), out.truncate()
    s.cursor = None
    r.present(s)
    assert out.getvalue() == b"\x1b[?2026h\x1b[?25l\x1b[?2026l"
    out.seek(0), out.truncate()
    r.stop()
    assert out.getvalue().startswith(b"\x1b[0 q")             # the user's own cursor shape back


def test_sixteen_colours():
    assert sgr(Style(theme.GREY, theme.BLUE), ANSI16) == "\x1b[0;37;44m"
    assert sgr(Style(theme.WHITE, theme.LBLUE), ANSI16) == "\x1b[0;97;44m"   # no bright background
    assert sgr(Style(0x1C1C1C, 0xD0D0D0), ANSI16) == "\x1b[0;30;47m"
    assert detect({"TERM": "linux"}).ansi16 and detect({"TERM": "vt220"}).ansi16
    assert not detect({"TERM": "xterm-256color"}).ansi16
    assert detect({"TERM": "xterm-256color", "PY_VIM_COLORS": "16"}).ansi16


def test_draw_speed_10000_lines():
    lines = [f"    def f{i}(x):  # 中文 {'y' * (i % 90)}" for i in range(10_000)]
    a = app_with(lines, size=(160, 50))
    a.editor.options.number = True
    t0 = time.perf_counter()
    for _ in range(30):
        a.feed_keys("j")
        a.step()
    per = (time.perf_counter() - t0) / 30 * 1000
    assert per < 16, f"{per:.1f} ms per keystroke frame"


# -- the terminal under a pty, as the editor opens it ------------------------------------------
@pytest.mark.skipif(os.name == "nt", reason="pty: POSIX only; Windows is checked on the mesh")
def test_keys_mode_under_pty():
    """signals=False: Ctrl+\\ and Ctrl+C come as keys (no SIGQUIT, no KeyboardInterrupt), Ctrl+Z
    as a key that suspends through Terminal.suspend() and comes back; modes restored after."""
    import pty
    import select
    pid, fd = pty.fork()
    if pid == 0:
        env = dict(os.environ, PY_VIM_NO_QUERY="1")
        os.execvpe(sys.executable, [sys.executable, "-m", "py_vim.term", "--events", "30", "--keys"], env)
    got = b""

    def pump(until: bytes, since: int) -> None:
        nonlocal got
        end = time.monotonic() + 20
        while time.monotonic() < end and until not in got[since:]:
            r, _, _ = select.select([fd], [], [], 0.05)
            if r:
                try:
                    got += os.read(fd, 65536)
                except OSError:
                    break
        assert until in got[since:], f"no {until!r}; got {got[since:][-300:]!r}"

    pump(b"READY", 0)
    for data, until in ((b"\x1c", b"EV Key(key='\\\\'"), (b"a", b"EV Key(key='a'")):
        mark = len(got)
        os.write(fd, data)
        pump(until, mark)
    mark = len(got)
    os.write(fd, b"\x1a")
    pump(b"EV Key(key='z', ctrl=True", mark)
    pump(b"\x1b[?1049h", mark + 1)                            # left (1049l) and came back
    mark2 = len(got)
    os.write(fd, b"y")
    pump(b"EV Key(key='y'", mark2)
    os.write(fd, b"\x03")
    pump(b"EVENTS", mark2)
    os.waitpid(pid, 0)
    res = json.loads(re.search(rb"EVENTS (\{.*\})", got).group(1))
    assert res["modes_restored"] is True
    assert res["events"][-1] == "Key(key='c', ctrl=True, alt=False, shift=False)"
    assert "KeyboardInterrupt" not in res["events"]
    after_z = got[mark:]
    assert after_z.index(b"\x1b[?1049l") < after_z.index(b"\x1b[?1049h")


@pytest.mark.skipif(os.name == "nt", reason="the POSIX backend")
def test_unsized_terminal_falls_back(monkeypatch):
    """A pty nobody sized reports 0x0: $COLUMNS x $LINES, else 80x24, never an empty frame."""
    from py_vim.term.tty import PosixBackend
    b = object.__new__(PosixBackend)
    monkeypatch.setattr(os, "get_terminal_size", lambda fd: os.terminal_size((0, 0)))
    monkeypatch.delenv("COLUMNS", raising=False)
    monkeypatch.delenv("LINES", raising=False)
    assert b.size() == (80, 24)
    monkeypatch.setenv("COLUMNS", "132")
    monkeypatch.setenv("LINES", "43")
    assert b.size() == (132, 43)
    monkeypatch.setattr(os, "get_terminal_size", lambda fd: os.terminal_size((100, 30)))
    assert b.size() == (100, 30)


# -- the stand-in never writes a file lossy (comp-io's mesh_check, 2026-12-13: GBK came back U+FFFD)
def _standin_save(path) -> App:
    """The stand-in Editor itself (make_editor picks the engine's once it is merged)."""
    a = App(FakeEditor([Buffer.load(str(path))]), ScriptedInput(size=(80, 10)), None, MODERN)
    a.feed_keys("A二<Esc>:w<CR>")
    a.step()
    return a


@pytest.fixture
def no_io(monkeypatch):
    from py_vim.ui import fake
    monkeypatch.setattr(fake, "_io_files", lambda: None)


def test_standin_without_io_refuses_what_it_could_not_read_exactly(tmp_path, no_io):
    p = tmp_path / "gbk.txt"
    raw = "第一行\n".encode("gbk")
    p.write_bytes(raw)
    a = _standin_save(p)
    assert p.read_bytes() == raw                              # nothing written
    assert "E513" in rows(a)[8] and a.screen.styles[8][0] is a.theme["msg_error"]


def test_standin_without_io_round_trips_utf16_bom_crlf(tmp_path, no_io):
    p = tmp_path / "u16.txt"
    p.write_bytes(b"\xff\xfe" + "第一行\r\nb\r\n".encode("utf-16-le"))
    a = _standin_save(p)
    assert p.read_bytes() == b"\xff\xfe" + "第一行二\r\nb\r\n".encode("utf-16-le")
    assert rows(a)[9].endswith("UTF-16-LE BOM │ CRLF")


@pytest.mark.parametrize("raw,want", [
    ("第一行\n".encode("gbk"), "第一行二\n".encode("gbk")),
    (b"\xff\xfe" + "a\r\nb\r\n".encode("utf-16-le"), b"\xff\xfe" + "a二\r\nb\r\n".encode("utf-16-le")),
])
def test_standin_with_io_keeps_every_byte(tmp_path, raw, want):
    pytest.importorskip("py_vim.io.files")
    p = tmp_path / "f.txt"
    p.write_bytes(raw)
    a = _standin_save(p)
    assert p.read_bytes() == want and not a.editor.win.buffer.modified, rows(a)[8]


def test_standin_shows_io_errors(tmp_path, monkeypatch):
    import types
    from py_vim.ui import fake
    calls = []

    class SaveError(OSError):
        def __init__(self, code, text):
            super().__init__(f"{code}: {text}")
            self.code, self.text = code, text

    def decode(data):
        calls.append(("decode", data))
        return types.SimpleNamespace(lines=[data.decode("gbk")], encoding="gbk", bom=False, eol="\n")

    def encode(lines, encoding, bom, eol):
        calls.append(("encode", lines[:], encoding, bom, eol))
        return "".join(l + eol for l in lines).encode(encoding)

    def write_file(path, data, force=False):
        calls.append(("write", data))
        raise SaveError("E505", f"\"{path}\" is read-only (add ! to override)")
    files = types.SimpleNamespace(decode=decode, encode=encode, write_file=write_file, SaveError=SaveError)
    monkeypatch.setattr(fake, "_io_files", lambda: files)
    p = tmp_path / "x.txt"
    p.write_bytes("第一行".encode("gbk"))
    a = _standin_save(p)
    assert calls == [("decode", "第一行".encode("gbk")), ("encode", ["第一行二"], "gbk", False, "\n"),
                     ("write", "第一行二\n".encode("gbk"))]
    assert "E505" in rows(a)[8] and "GBK" in rows(a)[9] and a.editor.win.buffer.modified
