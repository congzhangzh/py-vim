"""Batch 3: splits and tabs from the layout tree (interfaces v3 §8), focus by mouse (win=),
the borders dragged, Ctrl-W resize requests, the tab line, the debug overlay and What's new."""
from __future__ import annotations

import pytest

from py_vim.term.caps import MODERN
from py_vim.term.input import Key, Mouse, ScriptedInput
from py_vim.ui import i18n, layout as L, whatsnew
from py_vim.ui.app import App
from py_vim.ui.fake import Buffer, FakeEditor, Pos


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    i18n.set_lang("en")
    yield
    i18n.set_lang("en")


def mk(lines=None, size=(60, 20)) -> App:
    lines = lines or [f"line {i}" for i in range(40)]
    a = App(FakeEditor([Buffer(list(lines), "a.py")]), ScriptedInput(size=size), None, MODERN)
    a.step()
    return a


def frame(a) -> list[str]:
    a._dirty = True
    a.step()
    return [r.rstrip() for r in a.screen.text()]


def keys(a, notation: str) -> None:
    """Keys, then a frame: the layout (and the window sizes) are the last frame's."""
    a.feed_keys(notation)
    frame(a)


def click(a, x, y, button=0):
    a.handle(Mouse(x, y, "press", button))
    a.handle(Mouse(x, y, "release", button))
    a.step()


def rect(a, win):
    return next((x, y, w, h) for (x, y, w, h, g, ww) in a.layout["windows"] if ww is win)


# -- the geometry -----------------------------------------------------------------------------
def test_share():
    assert L.share(20, [None, None], 2) == [10, 10]
    assert L.share(21, [None, None, None], 2) == [7, 7, 7]
    assert L.share(20, [15, None], 2) == [15, 5]
    assert L.share(20, [19, None], 2) == [18, 2]                  # the other keeps its least
    assert L.share(20, [5, 5], 2) == [5, 15]                       # all wanted: the last absorbs
    assert L.share(3, [None, None], 2) == [2, 1]                   # too small for all: equal
    for total in range(6, 30):                                     # room for the least each
        for wants in ([None, 3, None], [10, 10, 10], [1, None, 40]):
            out = L.share(total, wants, 2)
            assert sum(out) == total and min(out) >= 2


def test_rects_cover_the_area():
    w1, w2, w3, w4 = (object() for _ in range(4))
    tree = ("row", [("col", [w1, w2]), w3, ("col", [w4])])
    rs, bs = L.rects(tree, 0, 1, 61, 20, {})
    cells = sum(r.w * r.h for r in rs) + sum(b.length for b in bs if b.kind == "v")
    assert cells == 61 * 20
    assert [b.kind for b in bs].count("v") == 2 and [b.kind for b in bs].count("h") == 1
    assert {id(r.win) for r in rs} == {id(w1), id(w2), id(w3), id(w4)}


# -- the stand-in's tree, as the engine keeps it ------------------------------------------------
def test_splits_build_vims_frames():
    a = mk()
    ed = a.editor
    first = ed.win
    keys(a, ":vs<CR>")
    assert ed.tab.layout[0] == "row" and len(ed.tab.windows) == 2
    keys(a, ":sp<CR>")                                         # a column inside the row
    kind, kids = ed.tab.layout
    assert kind == "row" and kids[0][0] == "col" and kids[1] is first
    keys(a, ":sp<CR>")                                         # same direction: a sibling
    assert len(ed.tab.layout[1][0][1]) == 3
    keys(a, ":only<CR>")
    assert ed.tab.layout is ed.win and ed.tab.windows == [ed.win]


def test_close_collapses_the_tree():
    a = mk()
    ed = a.editor
    keys(a, ":vs<CR>:sp<CR>")
    keys(a, ":q<CR>")
    kind, kids = ed.tab.layout
    assert kind == "row" and len(kids) == 2 and not isinstance(kids[0], tuple)
    keys(a, ":q<CR>")
    assert ed.tab.layout is ed.win
    keys(a, ":close<CR>")
    assert "E444" in ed.messages[-1].text and not a.state.quit


# -- drawing ------------------------------------------------------------------------------------
def test_vertical_split_draws_a_bar_joined_to_the_rules():
    a = mk()
    keys(a, ":vs<CR>:sp<CR>")
    r = frame(a)
    bar = next(b for b in a.layout["borders"] if b.kind == "v")
    assert r[bar.y][bar.x] == "┬"                                  # the title rules meet it
    h = next(b for b in a.layout["borders"] if b.kind == "h")
    assert r[h.y][bar.x] == "┤" and r[h.y + 1][bar.x] == "│"
    assert r[bar.y].count(" a.py ") == 2 and r[h.y].count(" a.py ") == 1
    ed = a.editor
    for w in ed.tab.windows:                                       # §7: text sizes set by the UI
        x, y, ww, hh = rect(a, w)
        assert w.height == hh and w.width < ww


def test_each_window_keeps_its_own_view():
    a = mk()
    keys(a, ":sp<CR>")
    top, bottom = a.editor.tab.windows
    keys(a, "G")                                               # the top (current) one moves
    frame(a)
    assert top.top > 0 and bottom.top == 0
    x, y, w, h = rect(a, bottom)
    assert a.screen.text()[y].startswith(" line 0")


def test_the_current_title_is_marked():
    a = mk()
    keys(a, ":sp<CR>")
    frame(a)
    th = a.theme
    (tx, ty, tw, w1), (_, ty2, _, w2) = a.layout["titles"]
    mid = tx + tw // 2
    assert a.screen.styles[ty][mid] is th["title_name"] and a.screen.styles[ty2][mid] is th["title_name_nc"]


# -- the mouse ----------------------------------------------------------------------------------
def test_click_in_another_window_focuses_it_there():
    a = mk()
    keys(a, ":vs<CR>")
    left, right = a.editor.tab.windows
    assert a.editor.win is left
    x, y, w, h = rect(a, right)
    click(a, x + 3, y + 5)
    assert a.editor.win is right and right.cursor == Pos(5, 2)
    assert left.cursor == Pos(0, 0)


def test_click_on_a_title_focuses():
    a = mk()
    keys(a, ":sp<CR>")
    top, bottom = a.editor.tab.windows
    tx, ty, tw, _ = next(t for t in a.layout["titles"] if t[3] is bottom)
    click(a, tx + 2, ty)                                           # not dragged: just focus
    assert a.editor.win is bottom


def test_a_drag_stays_in_its_window():
    a = mk()
    keys(a, ":vs<CR>")
    left, right = a.editor.tab.windows
    x, y, w, h = rect(a, right)
    a.handle(Mouse(x + 1, y + 1, "press", 0))
    a.handle(Mouse(0, y + 3, "move", 0))                          # over the left window
    assert a.editor.win is right and a.editor.mode == "visual"
    assert a.editor.visual[1].line == 3


def test_drag_the_vertical_bar():
    a = mk()
    keys(a, ":vs<CR>")
    left, right = a.editor.tab.windows
    b = next(b for b in a.layout["borders"] if b.kind == "v")
    a.handle(Mouse(b.x, b.y + 4, "press", 0))
    a.handle(Mouse(b.x - 10, b.y + 4, "move", 0))
    a.handle(Mouse(b.x - 12, b.y + 4, "move", 0))
    a.handle(Mouse(b.x - 12, b.y + 4, "release", 0))
    frame(a)
    assert rect(a, left)[2] == (b.x - 12) - b.start_a                # the bar is where it was let go
    assert rect(a, left)[2] + 1 + rect(a, right)[2] == 60
    a.handle(Mouse(rect(a, left)[2], 5, "press", 0))
    a.handle(Mouse(0, 5, "move", 0))                              # never below the least
    frame(a)
    assert rect(a, left)[2] == L.MIN_W
    assert a.editor.win is left                                    # a drag focuses nothing


def test_drag_a_title_rule_between_two_windows():
    a = mk()
    keys(a, ":sp<CR>")
    top, bottom = a.editor.tab.windows
    b = next(b for b in a.layout["borders"] if b.kind == "h")
    a.handle(Mouse(5, b.y, "press", 0))
    a.handle(Mouse(5, b.y + 4, "move", 0))
    a.handle(Mouse(5, b.y + 4, "release", 0))
    frame(a)
    assert rect(a, top)[3] == b.y + 4 - b.start_a - 1            # text rows: less its title
    assert rect(a, top)[3] + rect(a, bottom)[3] == b.total - 2
    assert a.editor.win is top


def test_right_click_in_another_window_focuses_first():
    a = mk()
    keys(a, ":vs<CR>")
    left, right = a.editor.tab.windows
    x, y, w, h = rect(a, right)
    click(a, x + 2, y + 2, button=2)
    assert a.editor.win is right and a.state.menu == "context"


def test_mouse_actions_carry_win_for_the_engine():
    """§8: the engine gets win= and makes it current; one that does not take it yet still
    works (the UI makes the window current itself)."""
    a = mk()
    keys(a, ":vs<CR>")
    left, right = a.editor.tab.windows
    seen = []
    real = a.editor.act

    def act(name, **kw):
        seen.append((name, kw.get("win")))
        return real(name, **kw)
    a.editor.act = act
    x, y, w, h = rect(a, right)
    click(a, x + 2, y + 2)
    assert seen[-1] == ("mouse.click", right)

    def old(name, pos=None, **kw):                                 # no win= at all
        if "win" in kw:
            raise TypeError("unexpected keyword argument 'win'")
        return real(name, pos=pos)
    a.editor.act = old
    x, y, w, h = rect(a, left)
    click(a, x + 2, y + 1)
    assert a.editor.win is left and a.editor.tab.win is left and left.cursor == Pos(1, 1)


# -- Ctrl-W resize (the engine's request) ---------------------------------------------------------
def test_ctrl_w_resize_requests():
    a = mk()
    keys(a, ":sp<CR>")
    top, bottom = a.editor.tab.windows
    h0 = top.height
    keys(a, "<C-w>+")                                              # each a keystroke, with its frame
    keys(a, "<C-w>+")
    frame(a)
    assert top.height == h0 + 2 and top.height + bottom.height + 2 == 18 - 1
    keys(a, "<C-w>_")                                          # as tall as it can be
    frame(a)
    assert bottom.height == L.MIN_H - 1
    keys(a, "<C-w>=")
    frame(a)
    assert abs(top.height - bottom.height) <= 1 and a.sizes == {}
    keys(a, "<C-w>v")
    keys(a, "<C-w><")
    frame(a)
    w1 = a.editor.win
    other = next(w for w in a.editor.tab.windows if w is not w1 and rect(a, w)[1] == rect(a, w1)[1])
    assert w1.width < other.width


def test_ctrl_w_w_cycles():
    a = mk()
    keys(a, ":sp<CR>")
    top, bottom = a.editor.tab.windows
    keys(a, "<C-w>w")
    assert a.editor.win is bottom


def test_sizes_forget_closed_windows():
    a = mk()
    keys(a, ":sp<CR><C-w>+")
    frame(a)
    assert a.sizes
    keys(a, ":only<CR>")
    frame(a)
    assert a.sizes == {}


# -- tabs -------------------------------------------------------------------------------------------
def test_tab_line_and_click():
    a = mk()
    assert not a.layout["tabs"]                                    # one tab: no tab line
    keys(a, ":sp<CR>:tabnew<CR>")
    r = frame(a)
    assert a.layout["tabs"] and "1·2 a.py" in r[1] and "2 [No Name]" in r[1]
    x0, x1, i = a.layout["tabs"][0]
    click(a, x0 + 1, 1)
    assert a.editor.tab is a.editor.tabs[0]
    assert a.screen.styles[1][x0 + 1] is a.theme["tabline_sel"]
    x0, x1, i = a.layout["tabs"][1]
    click(a, x0 + 1, 1)
    assert a.editor.tab is a.editor.tabs[1] and len(a.editor.tab.windows) == 1


def test_tab_line_without_the_menu_bar():
    a = mk()
    keys(a, ":tabnew<CR>")
    a.act("view.menubar")
    r = frame(a)
    assert "2 [No Name]" in r[0]
    click(a, a.layout["tabs"][0][0] + 1, 0)
    assert a.editor.tab is a.editor.tabs[0]


# -- the debug overlay ----------------------------------------------------------------------------
def test_debug_overlay_by_f12_and_menu():
    a = mk()
    a.handle(Key("f12"))
    r = frame(a)
    assert any("draw" in ln and "ms" in ln for ln in r) and any("bytes" in ln for ln in r)
    assert a.state.debug
    from py_vim.ui.menus import items
    it = next(e for e in items(a, "view") if e and e.target == "view.debug")
    assert it.checked is True and it.key == "F12"
    a.handle(Key("f12"))
    assert not any("bytes" in ln for ln in frame(a))


def test_syntax_toggle_in_the_view_menu():
    a = mk()
    from py_vim.ui.menus import items
    it = next(e for e in items(a, "view") if e and e.target == "view.syntax")
    assert it.checked is True
    a.run_target("view.syntax")
    assert a.state.syntax is False


# -- What's new ------------------------------------------------------------------------------------
def release(monkeypatch, v="20261213.1"):
    monkeypatch.setattr(whatsnew, "current_version", lambda: v)


def test_whatsnew_once_per_version(monkeypatch, tmp_path):
    release(monkeypatch)
    assert whatsnew.items("20261213.1")                            # the RM's file is shipped
    a = mk(size=(80, 24))
    a.whatsnew_check = True
    a.step()                                                       # after the first frame
    r = frame(a)
    assert a.state.overlay == "whatsnew"
    assert any("What's new in py-vim 20261213.1" in ln for ln in r)
    assert any("Simple mode" in ln for ln in r) and any("any key closes" in ln for ln in r)
    st = (tmp_path / "state" / "py-vim" / "state.toml").read_text(encoding="utf-8")
    assert 'whatsnew_seen = "20261213.1"' in st
    a.handle(Key("x"))                                             # one key closes
    assert a.state.overlay is None
    b = mk()
    b.whatsnew_check = True
    b.step(); b.step()
    assert b.state.overlay is None                                 # seen: not again
    release(monkeypatch, "20261214.1")
    assert not whatsnew.due()                                      # no lines for it: no box


def test_whatsnew_never_for_a_checkout(monkeypatch):
    monkeypatch.setattr("py_vim.version", lambda: "dev · 1a2b3c4")
    assert whatsnew.current_version() == "" and not whatsnew.due()
    monkeypatch.setattr("py_vim.version", lambda: "20261213.1 · 1a2b3c4")
    assert whatsnew.current_version() == "20261213.1"


def test_whatsnew_turned_off_in_options(monkeypatch):
    release(monkeypatch)
    a = mk()
    from py_vim.ui.menus import items
    it = next(e for e in items(a, "options") if e and e.target == "ui:whatsnew")
    assert it.checked is True
    a.run_target("ui:whatsnew")
    assert not whatsnew.enabled() and not whatsnew.due()
    a.whatsnew_check = True
    a.step(); a.step()
    assert a.state.overlay is None
    a.act("help.whatsnew")                                         # the Help menu still shows it
    assert a.state.overlay == "whatsnew"


def test_whatsnew_in_chinese_and_fallback(monkeypatch):
    release(monkeypatch)
    assert whatsnew.items("20261213.1", "zh")[0].startswith("第一个 py-vim")
    assert whatsnew.items("20261213.1", "fr") == whatsnew.items("20261213.1", "en")
    i18n.set_lang("zh")
    a = mk(size=(80, 24))
    a.act("help.whatsnew")
    r = frame(a)
    assert any("py-vim 20261213.1 新功能" in ln for ln in r) and any("简单模式" in ln for ln in r)


def test_whatsnew_state_paths(tmp_path):
    env = {"XDG_STATE_HOME": str(tmp_path / "x")}
    assert whatsnew.state_path(env) == tmp_path / "x" / "py-vim" / "state.toml"
    assert whatsnew.state_path({"HOME": str(tmp_path)}) == tmp_path / ".local" / "state" / "py-vim" / "state.toml"
    whatsnew.save_state({"whatsnew_seen": 'a"b', "whatsnew": False}, env)
    assert whatsnew.load_state(env) == {"whatsnew_seen": 'a"b', "whatsnew": False}
    (tmp_path / "x" / "py-vim" / "state.toml").write_text("broken = [", encoding="utf-8")
    assert whatsnew.load_state(env) == {} and whatsnew.enabled(env)


def test_whatsnew_wraps_long_lines_in_a_narrow_box(monkeypatch):
    release(monkeypatch)
    a = mk(size=(40, 24))
    a.act("help.whatsnew")
    r = frame(a)
    x, y, w, h = a.layout["whatsnew"]
    assert w <= 40 and all(len(ln) <= 40 for ln in r)
    assert sum(1 for ln in r[y + 2:y + h - 2] if ln[x + 3:x + 5] == "• ") == 4


def test_an_engine_that_ignores_win_still_clicks_in_the_right_window():
    """The engine's actions take **kw: win= is silently ignored until it is built. The UI makes
    the window current first, so the click never moves the other window's cursor."""
    a = mk()
    keys(a, ":vs<CR>")
    left, right = a.editor.tab.windows
    real = a.editor.act
    a.editor.act = lambda name, **kw: real(name, **{k: v for k, v in kw.items() if k != "win"})
    x, y, w, h = rect(a, right)
    click(a, x + 2, y + 3)
    assert a.editor.win is right and right.cursor == Pos(3, 1) and left.cursor == Pos(0, 0)


# -- 16 and 256 colours ------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["blue", "dark", "light"])
@pytest.mark.parametrize("caps", ["ansi16", "256"])
def test_every_theme_in_16_and_256_colours(name, caps):
    """A busy frame (syntax colours, splits, tabs, the debug box, a drop-down) in each theme:
    16 colours send only the 16 SGR colours, 256 only palette indexes; never 24-bit."""
    import io as _io
    from py_vim.term.caps import ANSI16, PLAIN
    from py_vim.term.render import DiffRenderer
    cp = ANSI16 if caps == "ansi16" else PLAIN
    out = _io.BytesIO()
    r = DiffRenderer(out, cp)
    ed = FakeEditor([Buffer(['import os  # c', 'def f(x):', '    return "s" + 1'], "a.py")])
    a = App(ed, ScriptedInput(size=(70, 20)), r, cp, theme=name)
    r.start()
    a.step()
    keys(a, ":vs<CR>:tabnew<CR>:tabp<CR>")
    a.act("view.debug")
    a.open_menu("view")
    frame(a)
    data = out.getvalue().decode("utf-8")
    assert "38;2;" not in data and "48;2;" not in data
    import re
    if caps == "ansi16":
        assert "38;5;" not in data and "48;5;" not in data
        codes = {int(c) for m in re.findall(r"\x1b\[([0-9;]*)m", data) for c in m.split(";") if c}
        assert codes <= {0, 1, 2, 3, 4, 7, 22, 23, 24, 27} | set(range(30, 38)) | set(range(90, 98)) \
            | set(range(40, 48)) | {39, 49}, codes
    else:
        assert "38;5;" in data


def test_blue_syntax_colours_are_exact_in_16():
    """The blue theme's colours are the VGA 16 themselves: a 16-colour terminal shows them
    exactly, not a nearest guess."""
    from py_vim.term.render import VGA16
    from py_vim.ui.theme import Theme
    th = Theme("blue")
    for role in ("syn_comment", "syn_string", "syn_number", "syn_keyword", "syn_constant",
                 "syn_function", "syn_builtin", "syn_preproc", "tabline", "tabline_sel", "debug"):
        st = th[role]
        assert st.fg in VGA16 and st.bg in VGA16, role


def test_help_menu_shows_the_newest_notes_in_a_checkout(monkeypatch):
    monkeypatch.setattr("py_vim.version", lambda: "dev · 1a2b3c4")
    assert not whatsnew.due()                                      # never at start
    a = mk(size=(80, 24))
    a.act("help.whatsnew")                                         # but asked for: the newest
    r = frame(a)
    newest = next(iter(whatsnew._notes()))                         # the file is newest first
    assert a.state.overlay == "whatsnew" and any(newest in ln for ln in r)


# -- the number gutter, Vim's way; options the editor lacks ------------------------------------------
def test_relativenumber_gutter_like_vim():
    a = mk(["one", "two", "three"], size=(40, 10))
    keys(a, ":set rnu<CR>j")
    r = frame(a)
    assert [ln[:5] for ln in r[2:5]] == ["   1 ", "   0 ", "   1 "]      # rnu alone: 0 on the cursor
    keys(a, ":set nu<CR>")
    r = frame(a)
    assert [ln[:5] for ln in r[2:5]] == ["   1 ", " 2   ", "   1 "]      # nu+rnu: its number, left


def test_an_option_the_editor_lacks_never_crashes():
    from py_vim.ui.view import opt

    class Strict:                                   # an Options whose get() raises for unknown names
        def __getattr__(self, name):
            raise AttributeError(name)

        def get(self, name):
            raise AttributeError(name)

    class Ed:
        options = Strict()
    assert opt(Ed(), "numberwidth", 4) == 4
    a = mk(["x"])
    a.editor.options = Strict()
    frame(a)                                        # draws with the defaults
