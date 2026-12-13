"""Drawing one frame: the menu bar, the window (its title rule, gutter, text and scroll bar), the
command line and the bottom bar, from the Editor's state (interfaces §3) into app.screen.

Everything clickable records where it was drawn in app.layout, so the mouse finds it again
(app.py): "menus" [(x0, x1, name)], "buttons" and "status" [(x0, x1, y, target)], "windows"
[(x, y, w, h, gutter, win)], with a target being a named action ("file.save") or keys ("keys:y").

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
    v = getattr(o, name, None) if not isinstance(o, dict) else o.get(name)
    if v is None and not isinstance(o, dict) and hasattr(o, "get"):
        v = o.get(name)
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
    app.layout = {"menus": [], "buttons": [], "status": [], "windows": []}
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
    _window(app, ed.win, 0, y0, s.cols, bottom - y0, current=True)
    if show_cmd:
        _cmdline(app, bottom)
    if show_bar:
        _bottombar(app, rows - 1)


def _menubar(app: "App", y: int) -> None:
    s, th = app.screen, app.theme
    s.put(0, y, " " * s.cols, th["menubar"])
    x = 1
    for name, hot in MENUS:
        label = t("menu." + name)
        first = unicodedata.normalize("NFD", label[:1])[:1].upper()
        x0 = x
        x = s.put(x, y, " ", th["menubar"])
        if first == hot:
            x = s.put(x, y, label[:1], th["menubar_hot"])
            x = s.put(x, y, label[1:], th["menubar"])
        else:                                     # 文件(F): the key is the English letter everywhere
            x = s.put(x, y, label + "(", th["menubar"])
            x = s.put(x, y, hot, th["menubar_hot"])
            x = s.put(x, y, ")", th["menubar"])
        x = s.put(x, y, " ", th["menubar"])
        app.layout["menus"].append((x0, x, name))
        if x >= s.cols:
            break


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
            row += 1
            continue
        line = lines[ln]
        shown, widths, starts, total, special = cells(line, ts, g)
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
                    if rnu and ln != cur.line:
                        num = abs(ln - cur.line)
                    else:
                        num = ln + 1
                    st = th["gutter_cur"] if ln == cur.line and current else th["gutter"]
                    s.put(x + 1, yy, str(num).rjust(nw - 1) + " ", st)
            last = row_starts[r + 1] if r + 1 < len(row_starts) else len(widths)
            vc = sum(widths[:first])
            cx = 0 if wrap else -win.leftcol
            if not wrap:
                vc = 0
            for i in range(first, last):
                wd = widths[i]
                if cx + wd > tw:
                    break
                if cx >= 0:
                    sh = shown[i]
                    st = nontext if i in special else text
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
        _scrollbar(app, x + w - 1, ty, th_rows, win.top, n)
    if current and getattr(ed, "cmdline", None) is None and app.state.overlay is None:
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


def _scrollbar(app: "App", x: int, y: int, h: int, top: int, total: int) -> None:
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
    app.layout["scroll"] = (x, y, h, pos, size)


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
