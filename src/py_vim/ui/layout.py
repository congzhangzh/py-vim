"""Splits: the engine's layout tree (interfaces v3 §8) to window rectangles, and the borders the
mouse can drag. Pure geometry, no drawing.

A node is ("col", [children]) (stacked, :sp) or ("row", [children]) (side by side, :vs); a leaf
is a Window. In a column each window's own title rule is the border between it and the one
above (dragging it moves that border); in a row a one-cell bar "│" separates the children.
The UI owns the sizes: `sizes` maps (the child's first window, "h" | "w") to the rows or
columns it was given by a drag (or Ctrl-W + - < > _ |); a child with none shares what is left
equally. A window is never smaller than MIN_H rows (its title and one text row) or MIN_W
columns.
"""
from __future__ import annotations

from dataclasses import dataclass

MIN_H = 2
MIN_W = 8


@dataclass(slots=True)
class Rect:
    win: object
    x: int
    y: int
    w: int
    h: int


@dataclass(slots=True)
class Border:
    kind: str           # "h": a row to drag up and down (a column's), "v": a bar to drag sideways
    x: int
    y: int
    length: int         # cells along it
    key_a: tuple        # the sizes key of the child before it and after it
    key_b: tuple
    start_a: int        # where the child before it starts (y for "h", x for "v")
    total: int          # the two children's size together (with the bar for "v")


def first_leaf(node):
    while isinstance(node, tuple):
        node = node[1][0]
    return node


def leaves(node) -> list:
    if not isinstance(node, tuple):
        return [node]
    return [w for c in node[1] for w in leaves(c)]


def size_keys(node) -> set:
    """The sizes keys this tree uses: each split child's first window, "h" in a column, "w" in a row."""
    out: set = set()
    if isinstance(node, tuple) and len(node[1]) > 1:
        k = "h" if node[0] == "col" else "w"
        out |= {(first_leaf(c), k) for c in node[1]}
    if isinstance(node, tuple):
        for c in node[1]:
            out |= size_keys(c)
    return out


def tree_of(tab) -> object:
    """The tab's layout tree; a tab without one (an older engine, the stand-in) stacks its windows."""
    t = getattr(tab, "layout", None)
    if t is not None:
        return t
    wins = list(getattr(tab, "windows", None) or [tab.win])
    return wins[0] if len(wins) == 1 else ("col", wins)


def share(total: int, wants: list[int | None], least: int) -> list[int]:
    """Split `total` among children: a wanted size is kept where it fits, the rest share equally,
    each at least `least` (when there is room for that), and the sizes add up to `total`."""
    n = len(wants)
    if n == 0:
        return []
    if total < least * n:                       # too small for all: equal, as far as it goes
        base, extra = divmod(max(total, 0), n)
        return [base + (1 if i < extra else 0) for i in range(n)]
    out = [max(w, least) if w is not None else None for w in wants]
    fixed = sum(v for v in out if v is not None)
    free_n = sum(1 for v in out if v is None)
    room = total - fixed
    if free_n and room >= least * free_n:
        base, extra = divmod(room, free_n)
        k = 0
        for i, v in enumerate(out):
            if v is None:
                out[i] = base + (1 if k < extra else 0)
                k += 1
    else:                                       # the wanted sizes take too much: scale them
        out = [v if v is not None else least for v in out]
    diff = total - sum(out)
    while diff != 0:                            # give or take from the largest (or the last)
        i = max(range(n), key=lambda j: (out[j], j)) if diff < 0 else n - 1
        step = max(diff, least - out[i]) if diff < 0 else diff
        if diff < 0 and out[i] + step < least:
            step = least - out[i]
        if step == 0:
            break
        out[i] += step
        diff -= step
    return out


def rects(node, x: int, y: int, w: int, h: int, sizes: dict) -> tuple[list[Rect], list[Border]]:
    if not isinstance(node, tuple):
        return [Rect(node, x, y, w, h)], []
    kind, kids = node[0], list(node[1])
    if not kids:
        return [], []
    if len(kids) == 1:
        return rects(kids[0], x, y, w, h, sizes)
    out: list[Rect] = []
    borders: list[Border] = []
    if kind == "col":
        keys = [(first_leaf(c), "h") for c in kids]
        hs = share(h, [sizes.get(k) for k in keys], MIN_H)
        yy = y
        for i, (c, ch) in enumerate(zip(kids, hs, strict=True)):
            if i:
                borders.append(Border("h", x, yy, w, keys[i - 1], keys[i], yy - hs[i - 1],
                                      hs[i - 1] + ch))
            r, b = rects(c, x, yy, w, ch, sizes)
            out += r
            borders += b
            yy += ch
    else:
        keys = [(first_leaf(c), "w") for c in kids]
        ws = share(w - (len(kids) - 1), [sizes.get(k) for k in keys], MIN_W)
        xx = x
        for i, (c, cw) in enumerate(zip(kids, ws, strict=True)):
            r, b = rects(c, xx, y, cw, h, sizes)
            out += r
            borders += b
            xx += cw
            if i < len(kids) - 1:
                borders.append(Border("v", xx, y, h, keys[i], keys[i + 1], xx - cw,
                                      cw + 1 + ws[i + 1]))
                xx += 1
    return out, borders
