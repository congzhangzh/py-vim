"""The engine's parts real Vim cannot measure (tests/oracle covers the Vim keys): windows and
tabs (interfaces v3 §8), the named actions, the Simple mode, open_editor (interfaces v2 §7)."""
from __future__ import annotations

from py_vim.core.buffer import Buffer, Pos
from py_vim.keys.editor import Editor, open_editor


def ed(*lines: str) -> Editor:
    e = Editor(Buffer(list(lines) or [""]))
    e.registers.use_clipboard = False
    return e


def shape(e: Editor, node=None):
    node = e.tab.layout if node is None else node
    if isinstance(node, tuple):
        return (node[0], [shape(e, c) for c in node[1]])
    return e.tab.windows.index(node)


# -- windows -----------------------------------------------------------------------------------
def test_split_frames_follow_vims_rule():
    e = ed("a", "b", "c")
    e.feed("<C-w>s")
    assert shape(e) == ("col", [0, 1]) and e.tab.windows.index(e.win) == 0
    e.feed("<C-w>s")                       # same direction: a sibling, not a new node
    assert shape(e) == ("col", [0, 1, 2])
    e.feed("<C-w>v")                       # across: the window becomes a row node
    assert shape(e) == ("col", [("row", [0, 1]), 2, 3])
    assert e.tab.windows == [w for w in e.tab.windows]


def test_moves_close_only():
    e = ed("a")
    e.feed("<C-w>v<C-w>s")
    assert shape(e) == ("row", [("col", [0, 1]), 2])
    e.feed("<C-w>j")
    assert e.tab.windows.index(e.win) == 1
    e.feed("<C-w>l")
    assert e.tab.windows.index(e.win) == 2
    e.feed("<C-w>h")
    assert e.tab.windows.index(e.win) in (0, 1)
    e.feed("<C-w>c")
    assert len(e.tab.windows) == 2
    e.feed("<C-w>o")
    assert e.tab.layout is e.win and e.tab.windows == [e.win]
    e.feed("<C-w>c")                       # the last window: E444, nothing closed
    assert e.messages[-1].text.startswith("E444") and e.tab.windows == [e.win]


def test_close_collapses_and_flattens():
    e = ed("a")
    e.feed("<C-w>s<C-w>v")                 # col[row[0,1], 2]
    assert shape(e) == ("col", [("row", [0, 1]), 2])
    e.feed("<C-w>c")                       # row left with one child: it collapses
    assert shape(e) == ("col", [0, 1])


def test_other_windows_follow_a_shared_buffer():
    e = ed("one", "two", "three")
    e.feed("G<C-w>s")
    top, bottom = e.tab.windows
    assert top is e.win and bottom.cursor == Pos(2, 0)
    e.feed("ggdd")
    assert bottom.cursor == Pos(1, 0) and e.lines == ["two", "three"]


def test_resize_is_a_wish_for_the_ui():
    e = ed("a")
    e.feed("<C-w>s5<C-w>+")
    assert e.requests == ["win.resize"] and e.resize_wish == (e.win, ("height", e.win.height + 5))


def test_mouse_focuses_its_window_and_tab_select():
    e = ed("a", "b")
    e.feed("<C-w>s")
    other = e.tab.windows[1]
    e.act("mouse.click", pos=Pos(1, 0), win=other)
    assert e.win is other and e.cursor == Pos(1, 0)
    e.tabnew()
    assert len(e.tabs) == 2 and e.tab is e.tabs[1]
    e.act("tab.select", index=0)
    assert e.tab is e.tabs[0]
    e.feed("gt")
    assert e.tab is e.tabs[1]


# -- actions -------------------------------------------------------------------------------------
def test_paste_text_by_mode():
    e = ed("ab")
    e.act("edit.paste_text", text="X\nY")            # Normal: put after the cursor
    assert e.lines == ["aX", "Yb"]
    e.feed("u")
    assert e.lines == ["ab"]
    e.feed("A")
    e.act("edit.paste_text", text="  q\r\n  r")      # Insert: as typed, no auto-indent
    e.feed("<Esc>")
    assert e.lines == ["ab  q", "  r"]
    e.feed("u")                                       # one undo step for the paste
    assert e.lines == ["ab"]


def test_quit_and_save(tmp_path):
    p = tmp_path / "f.txt"
    e = open_editor([str(p)])
    assert e.lines == [""] and e.buf.path == str(p)  # a new file: an empty buffer with its path
    e.feed("ihi<Esc>")
    e.act("file.quit")
    assert e.requests == [] and e.messages[-1].text.startswith("E37")
    e.act("file.save")
    assert p.read_bytes() == b"hi\n" and not e.buf.modified
    e.act("file.quit")
    assert e.requests == ["app.quit"]


def test_open_editor_location(tmp_path):
    p = tmp_path / "g.txt"
    p.write_text("one\ntwo three\n", encoding="utf-8")
    e = open_editor([(str(p), 2, 5)])
    assert e.cursor == Pos(1, 4) and e.mode == "normal"
    assert open_editor([str(p)], simple=True).mode == "simple"


def test_ctrl_z_suspends_in_vim_modes():
    e = ed("a")
    e.feed("<C-z>")
    assert e.requests == ["app.suspend"]


# -- Simple mode ---------------------------------------------------------------------------------
def test_simple_typing_is_one_undo_step():
    e = ed("abc")
    e.set_simple(True)
    e.feed("<End>xyz<CR>w")
    assert e.lines == ["abcxyz", "w"] and e.mode == "simple"
    e.feed("<C-z>")
    assert e.lines == ["abc"]
    e.feed("<C-y>")
    assert e.lines == ["abcxyz", "w"]


def test_simple_select_copy_paste_cut():
    e = ed("hello world")
    e.set_simple(True)
    e.feed("<S-Right><S-Right><S-Right><S-Right><S-Right>")
    assert e.visual == (Pos(0, 0), Pos(0, 5))
    e.feed("<C-c><End><C-v>")
    assert e.lines == ["hello worldhello"]
    e.feed("<Home><S-End><C-x>")
    assert e.lines == [""] and e.registers.get("+").text == "hello worldhello"


def test_simple_backspace_is_ctrl_h_and_replace_is_ctrl_r():
    e = ed("foo bar foo")
    e.set_simple(True)
    e.feed("<End><BS>")
    assert e.lines == ["foo bar fo"]
    e.feed("<C-r>fo<CR>X<CR>")
    assert e.lines == ["Xo bar X"]
    e.feed("<C-z>")
    assert e.lines == ["foo bar fo"]


def test_simple_find_goto_and_quit():
    e = ed("one", "two", "three")
    e.set_simple(True)
    e.feed("<C-f>thr<CR>")
    assert e.visual == (Pos(2, 0), Pos(2, 3))
    e.feed("<C-g>2<CR>")
    assert e.cursor == Pos(1, 0)
    e.feed("x<C-q>")                       # unsaved: the first Ctrl+Q warns, the second quits
    assert e.requests == []
    e.feed("<C-q>")
    assert e.requests == ["app.quit"]


def test_mode_toggle_keeps_buffer_and_undo():
    e = ed("abc")
    e.act("options.mode_toggle")
    assert e.mode == "simple"
    e.feed("x")
    e.act("options.mode_toggle")
    assert e.mode == "normal" and e.lines == ["xabc"]
    e.feed("u")
    assert e.lines == ["abc"]


# -- mappings: what the UI needs (the oracle covers the rest, group engine-maps) ---------------------
def test_ambiguous_mapping_waits_for_the_timeout():
    e = ed("abc")
    e.map_command("nmap", False, "a x")
    e.map_command("nmap", False, "ab dd")
    e.feed("a")
    assert e.pending_map and e.lines == ["abc"]       # waits: "ab" may follow
    e.map_timeout()                                    # the UI calls it after 'timeoutlen'
    assert not e.pending_map and e.lines == ["bc"]
    e.feed("a")
    e.feed("b")                                        # the second key arrives in time
    assert e.lines == [""]


def test_map_errors_and_listing():
    e = ed("abc")
    e.feed(":nunmap q<CR>")
    assert e.messages[-1].text == "E31: No such mapping"
    e.feed(":nnoremap <lt>leader>w dd<CR>:nmap \\<CR>")
    assert e.messages[-1].text.split() == ["n", "\\w", "*", "dd"]
    e.feed(":nnoremap <lt>unique> \\w x<CR>")
    assert e.messages[-1].text.startswith("E227:")


def test_no_mappings_in_simple_mode():
    e = ed("abc")
    e.map_command("map", False, "a x")
    e.set_simple(True)
    e.feed("a")
    assert e.lines == ["aabc"]


# -- io's requests ---------------------------------------------------------------------------------
def test_numberwidth_option():
    e = ed("a")
    assert e.options.numberwidth == 4
    e.feed(":set nu nuw=6<CR>")
    assert e.options.nuw == 6 and e.options.number


def test_io_actions_are_routed():
    e = ed("a")
    got = []

    class Owner:
        def act(self, name):
            got.append(name)
    e.follower, e.swap = Owner(), Owner()
    e.act("follow.compare")
    e.act("swap.discard")
    assert got == ["follow.compare", "swap.discard"]


def test_jump_list_follows_edits():
    e = ed("a", "b", "c", "d")
    e.feed("3G1G")
    e.feed("dd<C-o>")
    assert e.cursor == Pos(1, 0)          # the entry for line 3 moved up with its text
