"""Windows and tab pages (docs/interfaces.v3.md §8): the layout tree, split / close / only, the
Ctrl-W keys, ``gt gT``, and the resize wishes the UI fulfils.

``Tab.layout`` is a tree: ``("col", [children])`` stacks its children (``:sp``), ``("row",
[children])`` puts them side by side (``:vs``), a leaf is a ``Window``. Vim's frame rule: a split in
the direction of the window's parent adds a sibling; otherwise the window's leaf becomes a new
node of the two. ``tab.windows`` is always the leaves in order. The UI owns the sizes: Ctrl-W
``+ - < > = _ |`` put ``(window, size)`` on ``editor.resize_wish`` and ask ``win.resize``.
"""
from __future__ import annotations

from py_vim.core.buffer import Buffer, Pos
from py_vim.core.marks import moved

ESC = "\x1b"


def leaves(node) -> list:
    if isinstance(node, tuple):
        out = []
        for ch in node[1]:
            out.extend(leaves(ch))
        return out
    return [node]


def _parent(node, target, parent=None):
    """(parent node, index in it) of ``target`` (parent None: target is the root)."""
    if node is target:
        return parent, None
    if isinstance(node, tuple):
        for i, ch in enumerate(node[1]):
            if ch is target:
                return node, i
            got = _parent(ch, target, node)
            if got is not None and got != (None, None) and got[0] is not None:
                return got
    return None


def _first_leaf(node, last: bool = False):
    while isinstance(node, tuple):
        node = node[1][-1 if last else 0]
    return node


class WindowsMixin:
    resize_wish = None

    # -- the tree -------------------------------------------------------------------------------
    def _relayout(self, tab=None) -> None:
        t = tab or self.tab
        t.windows = leaves(t.layout)

    def _ancestors(self, win, tab=None):
        """[(node, index of the child on the path)] from the root down to ``win``."""
        t = tab or self.tab
        path = []

        def walk(node):
            if node is win:
                return True
            if isinstance(node, tuple):
                for i, ch in enumerate(node[1]):
                    path.append((node, i))
                    if walk(ch):
                        return True
                    path.pop()
            return False
        walk(t.layout)
        return path

    def _set_win(self, w) -> None:
        if w is self.win:
            return
        if self.visual_mode:
            self._end_visual()
        self.tab.prev_win = self.win
        self.tab.win = w

    # -- split, close, only -----------------------------------------------------------------------
    def split(self, vertical: bool = False, buffer: Buffer | None = None):
        """``:sp`` (above) / ``:vs`` (left): a new window on the same buffer or ``buffer``; it
        becomes the current one."""
        from py_vim.keys.editor import Window
        cur = self.win
        b = buffer or cur.buffer
        self._add_buffer(b)
        same = b is cur.buffer
        w = Window(b, cur.cursor if same else Pos(0, 0), cur.top if same else 0,
                   cur.leftcol if same else 0, cur.height, cur.width, cur.curswant if same else 0)
        kind = "row" if vertical else "col"
        path = self._ancestors(cur)
        if path and path[-1][0][0] == kind:
            node, i = path[-1]
            node[1].insert(i, w)
        else:
            new = (kind, [w, cur])
            if path:
                node, i = path[-1]
                node[1][i] = new
            else:
                self.tab.layout = new
        self._relayout()
        self._set_win(w)
        return w

    def close_window(self, win=None, force: bool = False) -> bool:
        """``Ctrl-W c`` / ``:close``: False (E444) when it is the last window of the last tab."""
        w = win or self.win
        t = self._tab_of(w)
        if len(t.windows) == 1:
            if len(self.tabs) == 1:
                raise self.error("E444: Cannot close last window", "E444")
            self.tabs.remove(t)
            if self.tab is t:
                self.tab = self.tabs[0]
            return True
        order = t.windows
        idx = order.index(w)
        path = self._ancestors(w, t)
        node, i = path[-1]
        del node[1][i]
        nxt = node[1][min(i, len(node[1]) - 1)]
        if len(node[1]) == 1:
            only = node[1][0]
            if len(path) >= 2:
                gp, gi = path[-2]
                if isinstance(only, tuple) and only[0] == gp[0]:
                    gp[1][gi:gi + 1] = only[1]          # same direction: flatten
                else:
                    gp[1][gi] = only
            else:
                t.layout = only
        self._relayout(t)
        if t.win is w:
            # Vim gives the room (and the focus) to the window that took it: the neighbour
            cand = _first_leaf(nxt)
            t.win = cand if cand in t.windows else t.windows[min(idx, len(t.windows) - 1)]
        return True

    def only(self) -> None:
        """``Ctrl-W o`` / ``:only``."""
        self.tab.layout = self.win
        self._relayout()

    def tabnew(self, buffer: Buffer | None = None):
        from py_vim.keys.editor import Tab, Window
        b = buffer or Buffer([""])
        self._add_buffer(b)
        w = Window(b)
        t = Tab([w], w)
        self.tabs.insert(self.tabs.index(self.tab) + 1, t)
        self.tab = t
        return t

    def _tab_of(self, win):
        for t in self.tabs:
            if win in t.windows:
                return t
        return self.tab

    def select_tab(self, index: int) -> None:
        if 0 <= index < len(self.tabs):
            if self.visual_mode:
                self._end_visual()
            self.tab = self.tabs[index]

    def focus(self, win) -> None:
        """Make ``win`` current (its tab too)."""
        if win is None or win is self.win:
            return
        t = self._tab_of(win)
        if t is not self.tab:
            self.tab = t
        self._set_win(win)

    # -- other windows follow changes to their buffer -------------------------------------------------
    def _follow_changes(self, buf: Buffer):
        def heard(ch):
            cur = self.win
            for t in self.tabs:
                for w in t.windows:
                    if w.buffer is not buf:
                        continue
                    if w.jumps:
                        # jump-list entries follow the text; one in deleted lines goes to the
                        # first line after them (Vim)
                        js = []
                        for q in w.jumps:
                            m = moved(q, ch, buf.lines)
                            js.append(buf.clamp(m if m is not None else Pos(ch.start.line, q.col)))
                        w.jumps = js
                    if w is cur:
                        continue
                    p = moved(w.cursor, ch, buf.lines)
                    w.cursor = buf.clamp(p if p is not None else Pos(ch.start.line, 0))
                    if w.top > 0 and ch.start.line < w.top:
                        dl = ch.new_end.line - ch.old_end.line
                        w.top = max(min(w.top + dl, len(buf.lines) - 1), 0)
        return heard

    # -- Ctrl-W ---------------------------------------------------------------------------------------
    def _ctrl_w(self, count: int):
        k = yield from self._getkey()
        if k in ("g",):
            k += yield from self._getkey()
        self._dot_ok = False
        n = count or 0
        ws = self.tab.windows
        if k in ("s", "S", "\x13"):
            self.split(False)
        elif k in ("v", "\x16"):
            self.split(True)
        elif k in ("n", "\x0e"):
            self.split(False, Buffer([""]))
        elif k in ("w", "\x17"):
            i = ws.index(self.win)
            self._set_win(ws[n - 1] if n and n <= len(ws) else ws[(i + 1) % len(ws)])
        elif k == "W":
            i = ws.index(self.win)
            self._set_win(ws[n - 1] if n and n <= len(ws) else ws[(i - 1) % len(ws)])
        elif k in ("p", "\x10"):
            p = getattr(self.tab, "prev_win", None)
            if p is None or p not in ws:
                raise self.error()
            self._set_win(p)
        elif k in ("t", "\x14"):
            self._set_win(ws[0])
        elif k in ("b", "\x02"):
            self._set_win(ws[-1])
        elif k in ("h", "j", "k", "l", "\x08", "\x0a", "\x0b", "\x0c", "<Left>", "<Down>", "<Up>", "<Right>"):
            d = {"\x08": "h", "<Left>": "h", "\x0a": "j", "<Down>": "j", "\x0b": "k", "<Up>": "k",
                 "\x0c": "l", "<Right>": "l"}.get(k, k)
            for _ in range(max(n, 1)):
                w = self._neighbour(d)
                if w is None:
                    break
                self._set_win(w)
        elif k in ("c", "\x03"):
            self.close_window()
        elif k in ("q", "\x11"):
            if len(ws) == 1 and len(self.tabs) == 1:
                self.act("file.quit")
            else:
                self.close_window()
        elif k in ("o", "\x0f"):
            self.only()
        elif k in ("T",):
            if len(ws) > 1:
                w = self.win
                self.close_window(w)
                from py_vim.keys.editor import Tab
                t = Tab([w], w)
                self.tabs.insert(self.tabs.index(self.tab) + 1, t)
                self.tab = t
        elif k in ("x", "\x18", "r", "\x12", "R"):
            self._exchange(k)
        elif k in ("+", "-", "<", ">", "=", "_", "|"):
            w = self.win
            if k == "=":
                size = None
            elif k in ("+", "-"):
                size = ("height", w.height + (max(n, 1) if k == "+" else -max(n, 1)))
            elif k in ("<", ">"):
                size = ("width", w.width + (max(n, 1) if k == ">" else -max(n, 1)))
            elif k == "_":
                size = ("height", n if n else 10 ** 6)
            else:
                size = ("width", n if n else 10 ** 6)
            self.resize_wish = (w, size)
            self.requests.append("win.resize")
        elif k in (ESC, "\x03"):
            return
        else:
            raise self.error()

    def _neighbour(self, d: str):
        """The window next to the current one in direction h j k l (through the tree)."""
        kind = "col" if d in "jk" else "row"
        step = 1 if d in "jl" else -1
        path = self._ancestors(self.win)
        for node, i in reversed(path):
            if node[0] == kind and 0 <= i + step < len(node[1]):
                return _first_leaf(node[1][i + step])
        return None

    def _exchange(self, k: str) -> None:
        path = self._ancestors(self.win)
        if not path:
            return
        node, i = path[-1]
        kids = node[1]
        if k in ("x", "\x18"):
            j = i + 1 if i + 1 < len(kids) else i - 1
            if j < 0 or isinstance(kids[j], tuple):
                return
            kids[i], kids[j] = kids[j], kids[i]
        elif k in ("r", "\x12"):
            kids.insert(0, kids.pop())
        else:
            kids.append(kids.pop(0))
        self._relayout()

    # -- tab keys -------------------------------------------------------------------------------------
    def _tab_next(self, count: int, back: bool) -> None:
        self._dot_ok = False
        i = self.tabs.index(self.tab)
        if count and not back:
            self.select_tab(count - 1)
            return
        step = -(count or 1) if back else 1
        self.select_tab((i + step) % len(self.tabs))
