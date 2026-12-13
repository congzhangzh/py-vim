"""Batch 2, headless: the menus by keys and by mouse, the right-click menu, the mouse in the
text (click, double, triple, drag, gutter, past the end, a wrapped row, CJK), the scroll bar,
the overview and About, and the same paths through feed_keys (the IPC)."""
from __future__ import annotations

from py_vim.ui.menus import items as menus_items

import pytest

from py_vim.term import text
from py_vim.term.caps import MODERN
from py_vim.term.input import Key, Mouse, ScriptedInput
from py_vim.term.render import _modes_off, _modes_on
from py_vim.ui import app as app_mod, i18n
from py_vim.ui.app import App
from py_vim.ui.fake import Buffer, FakeEditor, Pos


@pytest.fixture(autouse=True)
def _state_home(tmp_path, monkeypatch):
    """The What's-new toggle writes the user's state file: never the real one."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)


@pytest.fixture(autouse=True)
def _english():
    i18n.set_lang("en")
    text.set_grapheme_mode(True)
    yield
    i18n.set_lang("en")


def mk(lines, size=(80, 24), **kw) -> App:
    a = App(FakeEditor([Buffer(list(lines), "f.txt")], **kw), ScriptedInput(size=size), None, MODERN)
    a.step()
    return a


def rows(a):
    a._dirty = True
    a.step()
    return [r.rstrip() for r in a.screen.text()]


def press(a, x, y, button=0):
    a.handle(Mouse(x, y, "press", button))
    a.handle(Mouse(x, y, "release", button))
    a.step()


# -- the menus by keys ---------------------------------------------------------------------------
def test_f10_arrows_enter_run_an_item():
    a = mk(["abc"])
    a.handle(Key("f10"))
    r = rows(a)
    assert a.state.menu == "file" and "│   Open…" in r[2] and a.screen.cursor is None
    a.handle(Key("right")); a.handle(Key("right")); a.handle(Key("right"))   # View
    assert a.state.menu == "view"
    a.handle(Key("down"))                                  # past the line, onto Line numbers
    entries = __import__("py_vim.ui.menus", fromlist=["items"]).items(a, "view")
    assert entries[a.state.menu_sel].target == "ex:set invnumber"
    a.handle(Key("enter"))
    assert a.state.menu is None and a.editor.options.number is True
    assert rows(a)[2].startswith("   1 abc")
    a.handle(Key("f10")); a.handle(Key("esc"))
    assert a.state.menu is None


def test_alt_letter_and_checks_and_themes_and_language():
    a = mk(["abc"], size=(100, 24))
    a.handle(Key("o", alt=True))
    assert a.state.menu == "options"
    r = rows(a)
    assert any("✓ Blue theme" in line for line in r) and any("✓ English" in line for line in r)
    for _ in range(2):
        a.handle(Key("down"))                              # Simple, (a line), Blue, Dark
    a.handle(Key("enter"))
    assert a.theme.name == "dark"
    a.handle(Key("o", alt=True))
    a.handle(Key("end"))                                   # What's new after an update
    a.handle(Key("up")); a.handle(Key("up")); a.handle(Key("up"))   # Français, 日本語, 中文
    a.handle(Key("enter"))
    assert rows(a)[0].split()[0] == "文件(F)"


def test_left_wraps_and_ctrl_c_closes():
    a = mk(["abc"])
    a.handle(Key("f10")); a.handle(Key("left"))
    assert a.state.menu == "help"
    a.handle(Key("c", ctrl=True))
    assert a.state.menu is None and a.editor.messages == []   # closed, not sent to the editor


def test_menu_keys_shown_per_mode():
    from py_vim.ui.menus import items
    a = mk(["abc"])
    save = next(e for e in items(a, "file") if e and e.target == "file.save")
    assert save.key == "F2 :w"
    a.act("options.mode_toggle")
    save = next(e for e in items(a, "file") if e and e.target == "file.save")
    assert save.key == "^S"


# -- the menus by mouse -----------------------------------------------------------------------
def test_click_title_item_and_outside():
    a = mk(["abc"])
    x0, x1, name = next(m for m in a.layout["menus"] if m[2] == "help")
    press(a, x0 + 1, 0)
    assert a.state.menu == "help"
    x, y, w, h, items = a.layout["dropdown"]
    at = next(i for i, e in enumerate(menus_items(a, "help")) if e and e.target == "help.about")
    about_row = next(yy for yy, i in items if i == at)
    press(a, x + 3, about_row)
    assert a.state.menu is None and a.state.overlay == "about"
    r = rows(a)
    assert any("About py-vim" in line for line in r) and any("[ OK ]" in line for line in r)
    a.handle(Key("x"))                                     # any key closes About
    assert a.state.overlay is None and a.editor.win.buffer.lines == ["abc"]
    press(a, x0 + 1, 0)
    press(a, 40, 10)                                       # outside: closed, nothing else
    assert a.state.menu is None and a.editor.win.cursor == Pos(0, 0)


def test_press_title_drag_release_on_item():
    a = mk(["abc"])
    x0, _, _ = next(m for m in a.layout["menus"] if m[2] == "view")
    a.handle(Mouse(x0 + 1, 0, "press", 0)); a.step()
    x, y, w, h, items = a.layout["dropdown"]
    yy = next(yy for yy, i in items if i == 2)             # Line numbers
    a.handle(Mouse(x + 3, yy, "move", 0)); a.step()
    assert a.state.menu_sel == 2
    a.handle(Mouse(x + 3, yy, "release", 0))
    assert a.state.menu is None and a.editor.options.number is True


def test_right_click_menu():
    a = mk(["one two", "three"])
    press(a, 3, 3, button=2)
    assert a.state.menu == "context"
    x, y, w, h, items = a.layout["dropdown"]
    assert y == 4 and x == 3                               # just below the click
    yy = next(yy for yy, i in items if i == 4)              # Select all
    press(a, x + 2, yy)
    assert a.editor.mode == "visual_line" and a.editor.visual == (Pos(0, 0), Pos(1, 0))


# -- the mouse in the text -------------------------------------------------------------------
def test_click_places_the_cursor_cjk_gutter_and_past_the_end():
    a = mk(["ab中文x", "\tz", "end"])
    a.editor.options.number = True
    rows(a)
    tx = a.layout["rowmap"][(0, 2)][4]                         # the text's first column
    press(a, tx + 3, 2)                                    # the right half of 中
    assert a.editor.win.cursor == Pos(0, 2)
    press(a, tx + 5, 2)                                    # 文 (its left half)
    assert a.editor.win.cursor == Pos(0, 3)
    press(a, tx + 4, 3)                                    # inside the Tab: the Tab
    assert a.editor.win.cursor == Pos(1, 0)
    press(a, 1, 4)                                         # the gutter: the line's start
    assert a.editor.win.cursor == Pos(2, 0)
    a.editor.mode = "insert"
    press(a, 60, 10)                                       # below the text: the end of the last line
    assert a.editor.win.cursor == Pos(2, 3)


def test_click_on_a_wrapped_row():
    a = mk(["a" * 30 + "XYZ"], size=(20, 8))               # 18 text cells a row
    press(a, 1 + 13, 3)                                    # second row, 13th cell: column 18 + 13
    assert a.editor.win.cursor == Pos(0, 31)


def test_double_triple_and_slow_clicks(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(app_mod.time, "monotonic", lambda: clock[0])
    a = mk(["hello world_x foo"])
    press(a, 1 + 8, 2)
    clock[0] += 0.1
    press(a, 1 + 8, 2)
    assert a.editor.mode == "visual" and a.editor.visual == (Pos(0, 6), Pos(0, 12))   # world_x
    clock[0] += 0.1
    press(a, 1 + 8, 2)
    assert a.editor.mode == "visual_line"
    clock[0] += 1.0                                        # too slow: a single click again
    press(a, 1 + 2, 2)
    assert a.editor.mode == "normal" and a.editor.win.cursor == Pos(0, 2)


def test_drag_selects_and_holds_to_its_window():
    a = mk(["abcdef", "ghijkl"])
    a.handle(Mouse(2, 2, "press", 0))
    a.handle(Mouse(4, 3, "move", 0))
    assert a.editor.mode == "visual" and a.editor.visual == (Pos(0, 1), Pos(1, 3))
    a.handle(Mouse(4, 23, "move", 0))                      # over the bottom bar: held to the text,
    assert a.editor.win.cursor == Pos(1, 5)                # below the last line: its end
    a.handle(Mouse(4, 23, "release", 0))
    a.handle(Mouse(2, 2, "move", 0))                       # released: moves do nothing
    assert a.editor.win.cursor == Pos(1, 5)


def test_scroll_bar_arrows_pages_and_thumb():
    a = mk([str(i) for i in range(200)], size=(40, 24))
    w = a.editor.win
    sx, sy, h, pos, size, win = a.layout["scrollbars"][0]
    assert win is w and h == 20 and pos == 0
    press(a, sx, sy + h - 1)                               # ▼
    assert w.top == 1
    press(a, sx, sy)                                       # ▲
    assert w.top == 0
    press(a, sx, sy + h - 2)                               # the track below the thumb: a page
    assert w.top == 20 and w.cursor.line == 20
    sx, sy, h, pos, size, win = a.layout["scrollbars"][0]
    a.handle(Mouse(sx, sy + 1 + pos, "press", 0))          # grab the thumb
    a.handle(Mouse(sx, sy + h - 2, "move", 0))             # to the bottom
    a.handle(Mouse(sx, sy + h - 2, "release", 0))
    assert w.top == 200 - 20


# -- the overview and About ------------------------------------------------------------------
def test_overview_keys_and_columns():
    a = mk(["abc"], size=(160, 30))
    a.handle(Key("f1"))
    r = rows(a)
    assert a.state.overlay == "overview" and r[0].startswith(" py-vim · Overview · Vim keys")
    assert r[0].endswith("near the magnet")                # the slogan, top right
    assert a.layout["overview_columns"] == (2, 2) and "Mouse" in "".join(r)
    a.handle(Key("x"))                                     # a stray key: still open
    assert a.state.overlay == "overview"
    a.handle(Key("q"))
    assert a.state.overlay is None and a.editor.win.buffer.lines == ["abc"]
    a = mk(["abc"], size=(60, 20))
    a.handle(Key("f1"))
    r = rows(a)
    shown, total = a.layout["overview_columns"]
    assert shown < total and "a wider window shows more" in r[-1]
    a.act("options.mode_toggle")
    a.state.overlay = "overview"
    assert "Simple mode" in rows(a)[0]


def test_ipc_keys_drive_menus_and_overview():
    a = mk(["abc"])
    a.feed_keys("<F10><Right><Right><Right><Down><CR>")    # View, Line numbers
    assert a.state.menu is None and a.editor.options.number is True
    a.feed_keys("<F1>x")
    assert a.state.overlay == "overview"
    a.feed_keys("<Esc>x")                                   # closes, then x reaches the editor
    assert a.state.overlay is None and a.editor.win.buffer.lines == ["bc"]
    a.feed_keys("<M-h><CR>")                               # Help, Overview
    assert a.state.overlay == "overview"


def test_mouse_drags_reported():
    assert "\x1b[?1002h" in _modes_on(MODERN, False) and "\x1b[?1002l" in _modes_off(MODERN, False)
