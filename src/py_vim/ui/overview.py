"""The overview (F1, :help): a full-screen cheat sheet of the current mode's keys in columns, the
slogan top right, in the user's language, no search (ghostty-for-windows's overview). The keys
column is never translated (they are what you type); the words are.
"""
from __future__ import annotations

# (section title key, [(keys as typed, what it does: i18n key)])
VIM = [
    ("ov.move", [("h j k l", "ov.hjkl"), ("w b e", "ov.words"), ("0 ^ $", "ov.line"),
                 ("gg G", "ov.file_ends"), ("42G  :42", "ov.goto"), ("Ctrl-D Ctrl-U", "ov.half"),
                 ("%", "ov.match")]),
    ("ov.edit", [("i a o", "ov.insert"), ("Esc", "ov.normal"), ("x  dd", "ov.delete"),
                 ("cw  ciw", "ov.change"), ("yy  p P", "ov.yank_put"), ("u  Ctrl-R", "ov.undo"),
                 (".", "ov.repeat"), (">>  <<", "ov.indent")]),
    ("ov.files", [(":w  F2", "ov.save"), (":q  :q!", "ov.quit"), (":wq", "ov.save_quit"),
                  (":e file", "ov.open"), (":e file:42", "ov.open_line")]),
    ("ov.search", [("/text ?text", "ov.find"), ("n N", "ov.next"), ("* #", "ov.star"),
                   (":%s/a/b/g", "ov.subst")]),
    ("ov.select", [("v V Ctrl-V", "ov.visual"), ("y d c", "ov.vis_ops"), ("> <", "ov.vis_indent")]),
    ("ov.agents", [("]c  [c", "ov.changes"), ("py-vim f:42:5", "ov.jump")]),
    ("ov.windows", [(":sp  :vs", "ov.split"), ("Ctrl-W w", "ov.next_win"), (":tabnew  gt", "ov.tabs")]),
    ("ov.mouse", [("click", "ov.click"), ("drag", "ov.drag"), ("2× 3×", "ov.word_line"),
                  ("wheel", "ov.wheel"), ("right", "ov.right")]),
]

SIMPLE = [
    ("ov.move", [("← → ↑ ↓", "ov.arrows"), ("Home End", "ov.home_end"), ("PgUp PgDn", "ov.pages"),
                 ("Ctrl+G", "ov.goto")]),
    ("ov.edit", [("abc…", "ov.type"), ("Shift+←→↑↓", "ov.shift_select"), ("Ctrl+A", "ov.select_all"),
                 ("Ctrl+X C V", "ov.cut_copy_paste"), ("Ctrl+Z Ctrl+Y", "ov.undo")]),
    ("ov.search", [("Ctrl+F", "ov.find"), ("Ctrl+H", "ov.replace")]),
    ("ov.files", [("Ctrl+S  F2", "ov.save"), ("F3", "ov.open"), ("Ctrl+Q", "ov.quit_ask")]),
    ("ov.mouse", [("click", "ov.click"), ("drag", "ov.drag"), ("2× 3×", "ov.word_line"),
                  ("wheel", "ov.wheel"), ("right", "ov.right")]),
    ("ov.vimkeys", [("SIMPLE ▸", "ov.to_vim"), ("F10", "ov.menu")]),
]


def sections(mode: str):
    """The sections, the most needed first: a narrow window shows the first ones whole."""
    return SIMPLE if mode == "simple" else VIM


def columns(secs, rows: int) -> list[list]:
    """Sections flowed top to bottom into columns of `rows` rows (a section is never split)."""
    cols: list[list] = [[]]
    used = 0
    for sec in secs:
        need = len(sec[1]) + 1 + (1 if cols[-1] else 0)     # its title, its rows, a gap before
        if cols[-1] and used + need > rows:
            cols.append([])
            used, need = 0, len(sec[1]) + 1
        cols[-1].append(sec)
        used += need
    return cols
