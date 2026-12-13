"""Drawing one frame: the menu bar, the tab line (more than one tab), the windows of the tab's
layout tree (interfaces v3 §8; each its title rule, gutter, text and scroll bar, "│" between
side-by-side ones), the command line and the bottom bar, then the overlays (a drop-down, the
overview, About, What's new, the debug box), from the Editor's state into app.screen.

Everything clickable records where it was drawn in app.layout, so the mouse finds it again
(app.py): "menus" [(x0, x1, name)], "buttons" and "status" [(x0, x1, y, target)], "tabs"
[(x0, x1, index)], "borders" [layout.Border], "titles" [(x, y, w, win)], "windows"
[(x, y, w, h, gutter, win)], "rowmap" {(window's x, y): (win, line|None, first cluster, end cluster, text x,
leftcol)}, "scrollbars" [(x, y, h, thumb pos, thumb size, win)], "dropdown" (x, y, w, items),
with a target being a named action ("file.save"), keys ("keys:y") or an Ex line ("ex:set nu").

Text is measured by display cells and grapheme clusters (term/text.py): a CJK character or an
emoji takes two cells and the cursor never lands inside one; a Tab goes to the next 'tabstop';
a control character shows as ^X; a wide character that would be cut by a wrap leaves a ">"
(Vim's way) and goes whole to the next row.
"""
from __future__ import annotations

import unicodedata
from functools import lru_cache
from typing import TYPE_CHECKING

from py_vim import about
from py_vim.term.text import _clusters, cluster_width, grapheme_mode, is_control, width
from py_vim.ui.i18n import lang, t

if TYPE_CHECKING:
    from py_vim.ui.app import App

MENUS = (("file", "F"), ("edit", "E"), ("search", "S"), ("view", "V"), ("options", "O"),
         ("help", "H"))

# the bottom bar's buttons per mode: (key shown, i18n label, target)
BUTTONS: dict[str, list[tuple[str, str, str]]] = {
    "normal": [("F1", "btn.help", "help.overview"), ("F2", "btn.save", "file.save"),
               ("F3", "btn.open", "file.open"), ("F7", "btn.find", "search.find"),
               ("F10", "btn.menu", "menu.open"), (":q", "btn.quit", "file.quit")],
    "insert": [("Esc", "btn.normal", "keys:<Esc>"), ("F1", "btn.help", "help.overview"),
               ("F2", "btn.save", "file.save"), ("F7", "btn.find", "search.find"),
               ("F10", "btn.menu", "menu.open")],
    "visual": [("y", "btn.copy", "keys:y"), ("d", "btn.cut", "keys:d"), (">", "btn.indent", "keys:>"),
               ("Esc", "btn.cancel", "keys:<Esc>"), ("F1", "btn.help", "help.overview")],
    "cmdline": [("Enter", "btn.run", "keys:<CR>"), ("Esc", "btn.cancel", "keys:<Esc>"),
                ("Tab", "btn.complete", "keys:<Tab>")],
    "simple": [("F1", "btn.help", "help.overview"), ("^S", "btn.save", "file.save"),
               ("F3", "btn.open", "file.open"), ("^F", "btn.find", "search.find"),
               ("^G", "btn.goto", "search.goto_line"), ("F10", "btn.menu", "menu.open"),
               ("^Q", "btn.quit", "file.quit")],
}
_BUTTON_MODE = {"replace": "insert", "visual_line": "visual", "visual_block": "visual",
                "op_pending": "normal"}
_MODE_STYLE = {"normal": "mode_normal", "op_pending": "mode_normal", "insert": "mode_insert",
               "replace": "mode_replace", "visual": "mode_visual", "visual_line": "mode_visual",
               "visual_block": "mode_visual", "cmdline": "mode_cmdline", "simple": "mode_simple"}


def opt(editor, name: str, default):
    """An option by Vim's name, from an Options object or a mapping."""
    o = getattr(editor, "options", None)
    if o is None:
        return default
    try:                                   # an option the editor lacks never kills the screen
        v = getattr(o, name, None) if not isinstance(o, dict) else o.get(name)
        if v is None and not isinstance(o, dict) and hasattr(o, "get"):
            v = o.get(name)
    except (AttributeError, KeyError, TypeError):
        v = None
    return default if v is None else v


# -- a line as cells -----------------------------------------------------------------------
@lru_cache(maxsize=8192)
def cells(line: str, ts: int, grapheme: bool) -> tuple[tuple[str, ...], tuple[int, ...], tuple[int, ...], int, frozenset[int]]:
    """(what each cluster shows, its width, its first code point's index, the line's width, the
    clusters shown in the NonText colour). A Tab shows as spaces up to the next tab stop; a
    control character as ^X (2 cells)."""
    if line.isascii() and line.isprintable():
        n = len(line)
        return tuple(line), (1,) * n, tuple(range(n)), n, frozenset()
    special: set[int] = set()
    shown: list[str] = []
    widths: list[int] = []
    starts: list[int] = []
    vcol = cp = 0
    for g in (tuple(line) if line.isascii() else _clusters(line, grapheme)):
        starts.append(cp)
        cp += len(g)
        if g == "\t":
            w = ts - vcol % ts if ts > 0 else 1
            shown.append(" " * w)
        elif is_control(g):
            special.add(len(shown))
            o = ord(g[0])
            shown.append("^" + ("?" if o == 0x7F else chr((o + 64) & 0x7F)) if o < 0x80 or o == 0x7F
                         else "<%02x>" % o)
            w = len(shown[-1])
        else:
            w = cluster_width(g)
            if w == 0:                      # a lone combining mark: on a space, as Vim shows it
                g, w = " " + g, 1
            shown.append(g)
        widths.append(w)
        vcol += w
    return tuple(shown), tuple(widths), tuple(starts), vcol, frozenset(special)


def vcol_of(line: str, col: int, ts: int, *, end_of_tab: bool = False) -> int:
    """The cell where code point `col` is drawn (normal mode puts the cursor on a Tab's last cell)."""
    shown, widths, starts, total, _ = cells(line, ts, grapheme_mode())
    if col >= len(line):
        return total
    i = _cluster_at(starts, col)
    v = sum(widths[:i])
    if end_of_tab and shown[i].startswith(" ") and line[starts[i]] == "\t":
        v += widths[i] - 1
    return v


def _cluster_at(starts: tuple[int, ...], col: int) -> int:
    lo, hi = 0, len(starts) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if starts[mid] <= col:
            lo = mid
        else:
            hi = mid - 1
    return lo


def wrap_rows(widths: tuple[int, ...], tw: int) -> list[int]:
    """The cluster index each screen row starts at, for a line wrapped at tw cells."""
    rows = [0]
    used = 0
    for i, w in enumerate(widths):
        if used + w > tw and used > 0:
            rows.append(i)
            used = 0
        used += w
    return rows


# -- the frame -----------------------------------------------------------------------------
def draw(app: "App") -> None:
    s, th, ed = app.screen, app.theme, app.editor
    s.clear(th["text"])
    s.cursor = None
    app.layout = {"menus": [], "buttons": [], "status": [], "windows": [], "rowmap": {},
                  "scrollbars": [], "dropdown": None, "tabs": [], "borders": [], "titles": []}
    rows = s.rows
    if rows <= 0 or s.cols <= 0:
        return
    show_menu = app.state.show_menu and rows >= 6
    show_bar = rows >= 3
    show_cmd = rows >= 4
    y0 = 1 if show_menu else 0
    bottom = rows - (1 if show_bar else 0) - (1 if show_cmd else 0)
    if show_menu:
        _menubar(app, 0)
    tabs = list(getattr(ed, "tabs", None) or [])
    if len(tabs) > 1 and bottom - y0 >= 3:                 # the tab line (Vim's showtabline=1)
        _tabline(app, tabs, y0)
        y0 += 1
    _windows(app, y0, bottom - y0)
    if app.state.debug:
        _debug(app, y0)
    if show_cmd:
        _cmdline(app, bottom)
    if show_bar:
        _bottombar(app, rows - 1)
    if app.state.menu is not None:
        _dropdown(app)
    if app.state.overlay == "overview":
        _overview(app)
    elif app.state.overlay == "about":
        _about(app)
    elif app.state.overlay == "whatsnew":
        _whatsnew(app)


def _windows(app: "App", y: int, h: int) -> None:
    """The tab's layout tree (interfaces v3 §8) as rectangles; the sizes are the UI's own."""
    from py_vim.ui import layout as L
    s, ed = app.screen, app.editor
    tab = getattr(ed, "tab", None)
    tree = L.tree_of(tab) if tab is not None else ed.win
    here = set(map(id, L.leaves(tree)))
    keys = L.size_keys(tree)
    alive = {id(w) for tb in (getattr(ed, "tabs", None) or []) for w in (getattr(tb, "windows", None) or [])}
    for k in [k for k in app.sizes if (id(k[0]) in here and k not in keys) or
              (id(k[0]) not in here and id(k[0]) not in alive)]:
        del app.sizes[k]          # a closed window's sizes go, and those of a split no more there
    rects, borders = L.rects(tree, 0, y, s.cols, h, app.sizes)
    app.layout["borders"] = borders
    cur = ed.win
    for r in rects:
        _window(app, r.win, r.x, r.y, r.w, r.h, current=r.win is cur)
        app.layout["titles"].append((r.x, r.y, r.w, r.win))
    st = app.theme["title"]
    for b in borders:
        if b.kind == "v":
            for yy in range(b.y, b.y + b.length):
                s.put(b.x, yy, "│", st)
    for b in borders:                                        # join the bars and the rules
        if b.kind != "v":
            continue
        for yy in range(b.y, b.y + b.length):
            left = b.x > 0 and s.chars[yy][b.x - 1] in _RULE_RIGHT
            right = b.x + 1 < s.cols and s.chars[yy][b.x + 1] in _RULE_LEFT
            up = yy > b.y or (yy > 0 and s.chars[yy - 1][b.x] in _BAR_DOWN)
            down = yy < b.y + b.length - 1
            if left or right:
                s.put(b.x, yy, _JOIN[(up, down, left, right)], st)


_RULE_RIGHT = "─┬┼├┌└"      # a cell whose rule runs on to its right
_RULE_LEFT = "─┬┼┤┐┘"       # … to its left
_BAR_DOWN = "│┬┼├┤┌┐"       # … down
_JOIN = {(u, d, l, r): ch for (u, d, l, r), ch in {
    (True, True, True, True): "┼", (True, True, False, True): "├", (True, True, True, False): "┤",
    (False, True, True, True): "┬", (False, True, False, True): "┌", (False, True, True, False): "┐",
    (True, False, True, True): "┴", (True, False, False, True): "└", (True, False, True, False): "┘",
    (False, False, True, True): "─", (False, False, False, True): "─", (False, False, True, False): "─",
}.items()}


def _tabline(app: "App", tabs: list, y: int) -> None:
    """One label per tab, the current one bright; clickable (act "tab.select")."""
    s, th, ed = app.screen, app.theme, app.editor
    s.put(0, y, " " * s.cols, th["tabline"])
    x = 0
    for i, tab in enumerate(tabs):
        win = getattr(tab, "win", None)
        b = getattr(win, "buffer", None)
        name = (getattr(b, "path", None) or t("title.noname")).replace("\\", "/").rsplit("/", 1)[-1]
        mod = " +" if getattr(b, "modified", False) else ""
        n = len(getattr(tab, "windows", ()) or ())
        label = f" {i + 1}{f'·{n}' if n > 1 else ''} {name}{mod} "
        if x + width(label) > s.cols:
            s.put(max(s.cols - 2, 0), y, " >", th["tabline"])
            break
        x1 = s.put(x, y, label, th["tabline_sel" if tab is getattr(ed, "tab", None) else "tabline"])
        app.layout["tabs"].append((x, x1, i))
        x = x1 + 1


def _debug(app: "App", y: int) -> None:
    """F12 / --debug: how fast the last frame was, top right over the text."""
    s, th = app.screen, app.theme
    tm = app.timings
    hl = [e[2] for e in app._hl.values() if e[2] is not None]
    lex = sum(h.lex_ms for h in hl)
    lines = [
        f"draw  {tm.draw_ms:6.2f} ms",
        f"out   {tm.present_ms:6.2f} ms",
        f"bytes {tm.bytes_out:6d}",
        f"lex   {lex:6.2f} ms",
        f"keys  {tm.keys_per_s:6.1f} /s",
        f"frame {tm.frames:6d}",
        f"first {tm.first_frame_ms:6.1f} ms",
    ]
    w = max(map(len, lines)) + 2
    x = max(s.cols - w - 1, 0)
    for i, ln in enumerate(lines):
        if y + i >= s.rows - 2:
            break
        s.put(x, y + i, f" {ln} ".ljust(w), th["debug"])


def menu_titles() -> list[tuple[int, int, str, str, bool]]:
    """Each menu's title on the bar: (x0, x1, name, text, the hot letter leads it). The same
    places whether the bar is shown or not, so F10 opens a drop-down where its title would be."""
    out = []
    x = 1
    for name, hot in MENUS:
        label = t("menu." + name)
        leads = unicodedata.normalize("NFD", label[:1])[:1].upper() == hot
        text = label if leads else f"{label}({hot})"   # 文件(F): the English letter everywhere
        w = width(text) + 2
        out.append((x, x + w, name, text, leads))
        x += w
    return out


def _menubar(app: "App", y: int) -> None:
    s, th = app.screen, app.theme
    s.put(0, y, " " * s.cols, th["menubar"])
    open_ = app.state.menu
    for x0, x1, name, text, leads in menu_titles():
        if x0 >= s.cols:
            break
        base = th["menu_sel"] if name == open_ else th["menubar"]
        hot = th["menu_sel_hot"] if name == open_ else th["menubar_hot"]
        x = s.put(x0, y, " ", base)
        if leads:
            x = s.put(x, y, text[:1], hot)
            x = s.put(x, y, text[1:], base)
        else:
            x = s.put(x, y, text[:-2], base)
            x = s.put(x, y, text[-2], hot)
            x = s.put(x, y, ")", base)
        s.put(x, y, " ", base)
        app.layout["menus"].append((x0, x1, name))


def _banner(app: "App", bn, x: int, y: int, w: int) -> None:
    """A row over the text: io's question (a file changed on disk under your unsaved changes, a
    crashed session's work) and its buttons, clickable and on Alt+letter. The buttons are drawn
    first from the right, so a narrow window keeps them and cuts the text."""
    s, th = app.screen, app.theme
    text, btns = bn
    s.put(x, y, " " * w, th["banner"])
    labels = [(f" Alt+{key} {label} ", target) for label, key, target in btns]
    total = sum(width(lb) + 1 for lb, _ in labels)
    bx = x + max(w - total, 0)
    room = bx - x - 1
    if room > 2:
        msg = " " + text
        if width(msg) > room:
            while msg and width(msg + "…") > room:
                msg = msg[:-1]
            msg += "…"
        s.put(x, y, msg, th["banner"])
    for lb, target in labels:
        if bx + width(lb) > x + w:
            break
        x1 = s.put(bx, y, lb, th["banner_key"])
        app.layout["buttons"].append((bx, x1, y, target))
        bx = x1 + 1


def _title(app: "App", win, x: int, y: int, w: int, current: bool) -> None:
    s, th = app.screen, app.theme
    s.put(x, y, "─" * w, th["title"])
    b = win.buffer
    name = b.path or t("title.noname")
    if width(name) + 4 > w:
        name = name.replace("\\", "/").rsplit("/", 1)[-1]
    label = f" {name} "
    lw = width(label)
    if lw <= w:
        s.put(x + (w - lw) // 2, y, label, th["title_name" if current else "title_name_nc"])


def _scroll_to_cursor(win, lines: list[str], th_rows: int, tw: int, ts: int, wrap: bool,
                      end_of_tab: bool) -> None:
    c = win.cursor
    n = len(lines)
    win.top = max(0, min(win.top, n - 1))
    if c.line < win.top:
        win.top = c.line
    if not wrap:
        v = vcol_of(lines[c.line], c.col, ts, end_of_tab=end_of_tab) if c.line < n else 0
        if v < win.leftcol:
            win.leftcol = v
        elif v >= win.leftcol + tw:
            win.leftcol = v - tw + 1
        if c.line >= win.top + th_rows:
            win.top = c.line - th_rows + 1
        return
    win.leftcol = 0
    g = grapheme_mode()
    # the cursor's own row within its line, then walk back while the rows still fit
    line = lines[c.line] if c.line < n else ""
    widths = cells(line, ts, g)[1]
    v = vcol_of(line, c.col, ts, end_of_tab=end_of_tab)
    starts = wrap_rows(widths, tw)
    row = 0
    acc = 0
    for r in range(1, len(starts)):
        acc = sum(widths[:starts[r]])
        if v >= acc:
            row = r
    need = row + 1
    top = c.line
    while top > win.top:
        h = len(wrap_rows(cells(lines[top - 1], ts, g)[1], tw))
        if need + h > th_rows:
            break
        need += h
        top -= 1
    if top > win.top:
        win.top = top


def _selection(ed, mode: str, ts: int):
    """A test (line, code point index, cell) -> selected, or None without a selection."""
    vis = getattr(ed, "visual", None)
    if not vis or not mode.startswith("visual"):
        return None
    a, b = sorted(vis, key=lambda p: (p.line, p.col))
    if mode == "visual_line":
        return lambda ln, cp, vc: a.line <= ln <= b.line
    if mode == "visual_block":
        lines = ed.win.buffer.lines
        va = vcol_of(lines[vis[0].line], vis[0].col, ts)
        vb = vcol_of(lines[vis[1].line], vis[1].col, ts)
        lo, hi = min(va, vb), max(va, vb)
        return lambda ln, cp, vc: a.line <= ln <= b.line and lo <= vc <= hi

    def char(ln: int, cp: int, vc: int) -> bool:
        if ln < a.line or ln > b.line:
            return False
        if ln == a.line and cp < a.col:
            return False
        if ln == b.line and cp > b.col:
            return False
        return True
    return char


def _window(app: "App", win, x: int, y: int, w: int, h: int, current: bool) -> None:
    s, th, ed = app.screen, app.theme, app.editor
    if h <= 0 or w <= 0:
        return
    _title(app, win, x, y, w, current)
    ty, th_rows = y + 1, h - 1
    if th_rows <= 0:
        return
    b = win.buffer
    bn = app.banner(b)
    if bn is not None and th_rows >= 2:              # io asks about this buffer: one row for it
        _banner(app, bn, x, ty, w)
        ty, th_rows = ty + 1, th_rows - 1
    lines = b.lines
    n = len(lines)
    number, rnu = bool(opt(ed, "number", False)), bool(opt(ed, "relativenumber", False))
    nw = max(int(opt(ed, "numberwidth", 4)), len(str(n)) + 1) if (number or rnu) else 0
    gut = 1 + nw                                   # the change-mark column, then the numbers
    sb = 1 if w - gut >= 4 else 0                  # the scroll bar
    tw = max(w - gut - sb, 1)
    win.height, win.width = th_rows, tw
    ts = int(opt(ed, "tabstop", 8)) or 8
    wrap = bool(opt(ed, "wrap", True))
    mode = getattr(ed, "mode", "normal")
    end_of_tab = mode not in ("insert", "replace", "simple")
    _scroll_to_cursor(win, lines, th_rows, tw, ts, wrap, end_of_tab)
    app.layout["windows"].append((x, ty, w, th_rows, gut, win))
    signs = app.signs(b)
    hl = app.highlighter(b)
    colours = hl.spans(win.top, min(n - 1, win.top + th_rows)) if hl is not None else {}
    sel = _selection(ed, mode, ts) if current else None
    g = grapheme_mode()
    text, nontext, visual = th["text"], th["nontext"], th["visual"]
    cur = win.cursor
    ln = win.top
    row = 0
    tildes = mode != "simple"
    while row < th_rows:
        yy = ty + row
        if ln >= n:
            if tildes:
                s.put(x + gut, yy, "~", nontext)
            app.layout["rowmap"][(x, yy)] = (win, None, 0, 0, x + gut, 0)
            row += 1
            continue
        line = lines[ln]
        shown, widths, starts, total, special = cells(line, ts, g)
        spans = colours.get(ln, ())
        row_starts = wrap_rows(widths, tw) if wrap else [0]
        kind = signs.get(ln)
        for r, first in enumerate(row_starts):
            if row >= th_rows:
                break
            yy = ty + row
            if r == 0:
                if kind:
                    s.put(x, yy, "▁" if kind == "delete" else "▌", th["sign_" + kind])
                if nw:
                    # Vim: 'rnu' alone shows 0 on the cursor line; 'nu' + 'rnu' shows its
                    # number there, left-aligned
                    if rnu and ln != cur.line:
                        label = str(abs(ln - cur.line)).rjust(nw - 1)
                    elif rnu and not number:
                        label = "0".rjust(nw - 1)
                    elif rnu:
                        label = str(ln + 1).ljust(nw - 1)
                    else:
                        label = str(ln + 1).rjust(nw - 1)
                    st = th["gutter_cur"] if ln == cur.line and current else th["gutter"]
                    s.put(x + 1, yy, label + " ", st)
            last = row_starts[r + 1] if r + 1 < len(row_starts) else len(widths)
            app.layout["rowmap"][(x, yy)] = (win, ln, first, last, x + gut, 0 if wrap else win.leftcol)
            vc = sum(widths[:first])
            cx = 0 if wrap else -win.leftcol
            if not wrap:
                vc = 0
            k = 0
            for i in range(first, last):
                wd = widths[i]
                if cx + wd > tw:
                    break
                if cx >= 0:
                    sh = shown[i]
                    st = nontext if i in special else text
                    if spans:                           # the syntax colour of this character
                        cp = starts[i]
                        while k < len(spans) and spans[k][1] <= cp:
                            k += 1
                        if k < len(spans) and spans[k][0] <= cp and st is text:
                            st = th[spans[k][2]]
                    if sel is not None and sel(ln, starts[i], vc):
                        st = visual
                    s.put(x + gut + cx, yy, sh, st)
                elif cx + wd > 0:               # a wide one cut by the left edge
                    s.put(x + gut, yy, " " * (cx + wd), text)
                cx += wd
                vc += wd
            if wrap and last < len(widths) and cx < tw:
                s.put(x + gut + cx, yy, ">" * (tw - cx), nontext)   # the wide one went down
            if sel is not None and mode == "visual_line" and sel(ln, 0, 0) and cx < tw and r == len(row_starts) - 1:
                s.put(x + gut + cx, yy, " ", visual)                 # the line's end is selected too
            row += 1
        ln += 1
    if sb:
        _scrollbar(app, x + w - 1, ty, th_rows, win.top, n, win)
    if (current and getattr(ed, "cmdline", None) is None and app.state.overlay is None
            and app.state.menu is None):
        _place_cursor(app, win, x + gut, ty, tw, th_rows, ts, wrap, end_of_tab)


def _place_cursor(app: "App", win, x: int, y: int, tw: int, th_rows: int, ts: int, wrap: bool,
                  end_of_tab: bool) -> None:
    s, ed = app.screen, app.editor
    lines, c = win.buffer.lines, win.cursor
    if not lines or c.line < win.top:
        return
    g = grapheme_mode()
    row = 0
    for ln in range(win.top, min(c.line, len(lines))):
        row += len(wrap_rows(cells(lines[ln], ts, g)[1], tw)) if wrap else 1
    line = lines[c.line] if c.line < len(lines) else ""
    v = vcol_of(line, c.col, ts, end_of_tab=end_of_tab)
    if wrap:
        widths = cells(line, ts, g)[1]
        starts = wrap_rows(widths, tw)
        r = 0
        for k in range(1, len(starts)):
            if v >= sum(widths[:starts[k]]):
                r = k
        col = v - sum(widths[:starts[r]])
        if col >= tw:                          # past the end of a full row: the next row's start
            r, col = r + 1, 0
        row += r
    else:
        col = v - win.leftcol
    if 0 <= row < th_rows and 0 <= col < tw:
        s.cursor = (x + col, y + row)
        mode = getattr(ed, "mode", "normal")
        s.cursor_shape = ("bar" if mode in ("insert", "simple") else
                          "underline" if mode == "replace" else "block")


def _scrollbar(app: "App", x: int, y: int, h: int, top: int, total: int, win=None) -> None:
    s, th = app.screen, app.theme
    track, thumb = th["scroll"], th["scroll_thumb"]
    if h < 3:
        for r in range(h):
            s.put(x, y + r, "░", track)
        return
    s.put(x, y, "▲", track)
    s.put(x, y + h - 1, "▼", track)
    th_len = h - 2
    for r in range(th_len):
        s.put(x, y + 1 + r, "░", track)
    if total <= 0:
        return
    size = max(1, min(th_len, th_len * h // max(total, 1)))
    span = max(total - h, 0)
    pos = 0 if span == 0 else round((th_len - size) * min(top, span) / span)
    for r in range(size):
        s.put(x, y + 1 + pos + r, "█", thumb)
    app.layout["scrollbars"].append((x, y, h, pos, size, win))


def _cmdline(app: "App", y: int) -> None:
    s, th, ed = app.screen, app.theme, app.editor
    s.put(0, y, " " * s.cols, th["cmdline"])
    cl = getattr(ed, "cmdline", None)
    if cl is not None:
        s.put(0, y, cl, th["cmdline"])
        cur = getattr(ed, "cmdline_cursor", len(cl))
        cx = width(cl[:cur])
        if cx < s.cols:
            s.cursor = (cx, y)
            s.cursor_shape = "bar"
    else:
        msgs = getattr(ed, "messages", None) or []
        if msgs:
            m = msgs[-1]
            text = getattr(m, "text", None) or (m[0] if isinstance(m, tuple) else str(m))
            kind = getattr(m, "kind", None) or (m[1] if isinstance(m, tuple) and len(m) > 1 else "info")
            st = th["msg_error"] if kind == "error" else th["msg_warning"] if kind == "warning" else th["cmdline"]
            s.put(0, y, text, st)
    sc = getattr(ed, "showcmd", "")
    if sc and opt(ed, "showcmd", True) and s.cols > 24:
        s.put(s.cols - 11, y, sc[-10:], th["showcmd"])


def _status(app: "App") -> list[tuple[str, str, str]]:
    """The right side of the bottom bar: (text, style role, click target)."""
    ed = app.editor
    b = ed.win.buffer
    c = ed.win.cursor
    mode = getattr(ed, "mode", "normal")
    if getattr(ed, "cmdline", None) is not None and mode not in ("cmdline",):
        mode = "cmdline"
    enc = (getattr(b, "encoding", "utf-8") or "utf-8").upper()
    if getattr(b, "bom", False):
        enc += " BOM"
    eol = "CRLF" if getattr(b, "eol", "\n") == "\r\n" else "LF"
    out = [(f" {t('mode.' + mode)} ", _MODE_STYLE.get(mode, "mode_normal"), "options.mode_toggle"),
           (f" {t('status.pos', line=c.line + 1, col=c.col + 1)} ", "status", "search.goto_line"),
           (f"│ {enc} ", "status", "file.encoding"),
           (f"│ {eol} ", "status", "file.eol")]
    if getattr(b, "modified", False):
        out.append(("● ", "status_unsaved", "file.save"))
    return out


def _bottombar(app: "App", y: int) -> None:
    s, th, ed = app.screen, app.theme, app.editor
    s.put(0, y, " " * s.cols, th["bar"])
    status = _status(app)
    # on a narrow screen the encoding and the line ending go first, then the position
    while len(status) > 1 and sum(width(t_) for t_, _, _ in status) > s.cols:
        drop = next((i for i, (_, _, tg) in enumerate(status) if tg in ("file.encoding", "file.eol")), None)
        if drop is None:
            drop = next((i for i, (_, _, tg) in enumerate(status) if tg == "search.goto_line"), len(status) - 1)
        status.pop(drop)
    sw = sum(width(t_) for t_, _, _ in status)
    sx = max(s.cols - sw, 0)
    x = sx
    for text, role, target in status:
        x0 = x
        x = s.put(x, y, text, th[role])
        app.layout["status"].append((x0, x, y, target))
    mode = getattr(ed, "mode", "normal")
    if getattr(ed, "cmdline", None) is not None:
        mode = "cmdline"
    buttons = BUTTONS.get(_BUTTON_MODE.get(mode, mode), BUTTONS["normal"])
    room = sx - 1
    x = 0
    for key, label, target in buttons:
        lab = t(label)
        need = width(key) + 2 + width(lab) + 1
        if x + need > room:
            break                                   # whole buttons only: the rest drop
        x0 = x
        x = s.put(x, y, f" {key} ", th["bar_key"])
        x = s.put(x, y, f"{lab} ", th["bar"])
        app.layout["buttons"].append((x0, x, y, target))
    motto = about.MOTTO
    gap = sx - x
    if app.state.show_motto and width(motto) + 4 <= gap and lang() in ("en", "zh", "ja", "fr"):
        s.put(x + (gap - width(motto)) // 2, y, motto, th["bar_dim"])


# -- drop-downs, the overview, About ------------------------------------------------------------
def shadow(app: "App", x: int, y: int, w: int, h: int) -> None:
    """The DOS shadow: one cell right and one row below a box, what was there dimmed."""
    s, st = app.screen, app.theme["shadow"]
    for yy in range(y + 1, y + h + 1):
        for xx in (x + w, x + w + 1) if yy < y + h else range(x + 2, x + w + 2):
            if 0 <= yy < s.rows and 0 <= xx < s.cols:
                ch = s.chars[yy][xx]
                s.put(xx, yy, ch if ch and ch.isprintable() and width(ch) == 1 else " ", st)


def box(app: "App", x: int, y: int, w: int, h: int, role: str = "menu") -> None:
    s, st = app.screen, app.theme[role]
    s.put(x, y, "┌" + "─" * (w - 2) + "┐", st)
    for r in range(1, h - 1):
        s.put(x, y + r, "│" + " " * (w - 2) + "│", st)
    s.put(x, y + h - 1, "└" + "─" * (w - 2) + "┘", st)


def _dropdown(app: "App") -> None:
    from py_vim.ui import menus
    s, th, st = app.screen, app.theme, app.state
    entries = menus.items(app, st.menu)
    if not entries:
        return
    lw = max(width(e.label) for e in entries if e)
    kw = max((width(e.key) for e in entries if e), default=0)
    w = 2 + 2 + lw + (2 + kw if kw else 0) + 2          # border, check, label, key, border
    h = len(entries) + 2
    if st.menu == "context":
        x, y = st.menu_at
        x = min(x, max(s.cols - w - 2, 0))
        y = y + 1 if y + 1 + h <= s.rows else max(y - h, 0)
    else:
        x = next((x0 for x0, _, name, _, _ in menu_titles() if name == st.menu), 1)
        x = min(x, max(s.cols - w - 2, 0))
        y = 1 if app.state.show_menu else 0
    w = min(w, s.cols - x)
    h = min(h, s.rows - y)
    if w < 6 or h < 3:
        return
    shadow(app, x, y, w, h)
    box(app, x, y, w, h)
    rows = []
    for i, e in enumerate(entries[:h - 2]):
        yy = y + 1 + i
        if e is None:
            s.put(x, yy, "├" + "─" * (w - 2) + "┤", th["menu"])
            continue
        sel = i == st.menu_sel
        row_st = th["menu_sel"] if sel else th["menu"]
        s.put(x + 1, yy, " " * (w - 2), row_st)
        mark = "✓" if e.checked else " "
        s.put(x + 2, yy, mark, row_st)
        s.put(x + 4, yy, e.label, row_st)
        if e.key:
            s.put(x + w - 2 - width(e.key), yy, e.key, th["menu_sel_key"] if sel else th["menu_key"])
        rows.append((yy, i))
    app.layout["dropdown"] = (x, y, w, h, rows)


def _overview(app: "App") -> None:
    from py_vim.ui import overview
    s, th, ed = app.screen, app.theme, app.editor
    page = th["ov_text"]
    s.clear(page)
    s.cursor = None
    mode = getattr(ed, "mode", "normal")
    head = f" py-vim · {t('ov.title')} · {t('ov.simple_mode' if mode == 'simple' else 'ov.vim')}"
    s.put(0, 0, " " * s.cols, th["ov_head"])
    x = s.put(0, 0, head, th["ov_head"])
    for slogan in (about.SLOGAN, about.MOTTO):        # the slogan top right, the motto if it is too long
        if app.state.show_motto and x + 2 + width(slogan) + 1 <= s.cols:
            s.put(s.cols - width(slogan) - 1, 0, slogan, th["ov_slogan"])
            break
    top, bottom = 2, s.rows - 1
    x, shown = 1, 0
    cols = overview.columns(overview.sections(mode), max(bottom - top, 1))
    for col in cols:                                   # each column as wide as its own text
        kw = max(width(k) for _, items in col for k, _ in items)
        cw = max([kw + 2 + width(t(d)) for _, items in col for _, d in items]
                 + [width(t(title)) for title, _ in col])
        if x + cw > s.cols and shown:
            break                                      # only whole columns: the rest needs room
        y = top
        for title, items in col:
            if y > top:
                y += 1
            s.put(x, y, t(title), th["ov_title"])
            y += 1
            for keys_, desc in items:
                if y < bottom:
                    s.put(x, y, keys_, th["ov_key"])
                    s.put(x + kw + 2, y, t(desc), page)
                y += 1
        x += cw + 3
        shown += 1
    s.put(0, s.rows - 1, " " * s.cols, th["bar"])
    xx = s.put(0, s.rows - 1, " Esc F1 q ", th["bar_key"])
    xx = s.put(xx, s.rows - 1, f" {t('ov.close')}", th["bar"])
    if shown < len(cols):
        more = t("ov.more")
        s.put(max(s.cols - width(more) - 1, xx + 2), s.rows - 1, more, th["bar_dim"])
    app.layout["overview_columns"] = (shown, len(cols))


def _about(app: "App") -> None:
    s, th = app.screen, app.theme
    by = about.SLOGAN[len(about.MOTTO) + 3:] if about.SLOGAN.startswith(about.MOTTO) else ""
    lines = ["py-vim", about.version(), "", about.MOTTO, by]
    ok = f"[ {t('about.ok')} ]"
    w = min(max(max(width(l) for l in lines), width(t("about.title"))) + 6, s.cols)
    h = min(len(lines) + 5, s.rows)
    x, y = max((s.cols - w) // 2, 0), max((s.rows - h) // 2, 0)
    if w < 8 or h < 4:
        return
    shadow(app, x, y, w, h)
    box(app, x, y, w, h)
    title = f" {t('about.title')} "
    s.put(x + max((w - width(title)) // 2, 1), y, title, th["menu"])
    for i, l in enumerate(lines):
        if y + 2 + i < y + h - 2:
            s.put(x + max((w - width(l)) // 2, 1), y + 2 + i, l, th["menu_title" if i == 0 else "menu"])
    s.put(x + (w - width(ok)) // 2, y + h - 2, ok, th["menu_sel"])
    app.layout["about"] = (x, y, w, h)
    s.cursor = None


def _whatsnew(app: "App") -> None:
    """The RM's lines for this release (ui/whatsnew.py), in a box like About's; any key closes."""
    from py_vim.ui import whatsnew
    s, th = app.screen, app.theme
    v = whatsnew.to_show()
    lines = whatsnew.items(v)
    if not lines:
        app.state.overlay = None
        return
    title = f" {t('wn.title', version=v)} "
    w = min(max(64, width(title) + 4), s.cols)
    inner = max(w - 6, 4)
    rows: list[str] = []
    for ln in lines:                                         # wrap each line at the box, by cells
        words, cur = ln.split(" ") if " " in ln else list(ln), ""
        sep = " " if " " in ln else ""
        first = True
        for wd in words:
            cand = wd if not cur else cur + sep + wd
            if width(("• " if first else "  ") + cand) > inner and cur:
                rows.append(("• " if first else "  ") + cur)
                first, cur = False, wd
            else:
                cur = cand
        rows.append(("• " if first else "  ") + cur)
    h = min(len(rows) + 5, s.rows)
    x, y = max((s.cols - w) // 2, 0), max((s.rows - h) // 2, 0)
    if w < 12 or h < 5:
        return
    shadow(app, x, y, w, h)
    box(app, x, y, w, h)
    s.put(x + max((w - width(title)) // 2, 1), y, title, th["menu_title"])
    for i, r in enumerate(rows):
        if y + 2 + i >= y + h - 2:
            break
        s.put(x + 3, y + 2 + i, r, th["menu"])
    hint = t("wn.close")
    s.put(x + max((w - width(hint)) // 2, 1), y + h - 2, hint, th["menu_key"])
    app.layout["whatsnew"] = (x, y, w, h)
    s.cursor = None
