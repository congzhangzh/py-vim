"""Text objects against real Vim 9.2 (``vim -Nu NONE``).

Every expected value below was measured on Vim, not written by hand: the cursor was put with
``setcursorcharpos()``, the keys typed with ``feedkeys(..., "xt")``, and the result read back
(``getreg()``/``getregtype()``/``getcharpos("'[")`` after ``y<obj>``, the lines after
``d<obj>``/``c<obj>``, ``getcharpos('v')``/``getcharpos('.')``/``visualmode()`` in Visual
mode). Positions are 0-based (line, col), col in characters.

- ``y…`` cases: (register type, yanked text, start) or None when Vim fails (beeps).
- ``d…``/``c…`` cases: the lines left after the operator.
- ``v…``/``V…`` cases: (Visual mode, anchor, cursor) after the keys; ``h l j k o`` move first.
"""
from __future__ import annotations

import re

import pytest

from py_vim.core.buffer import Pos
from py_vim.core.textobjects import NAMES, TextObject, select

TEXTS = {
    'T1': ['foo bar baz', 'one two three', '  indented line', '', 'last.line here'],
    'T2': ['def f(a, b):', '    return (a + b) * [c, d]', 's = "he said \'hi\' there"', 'x = {k: v}', '<a><b>tag text</b></a>'],
    'T3': ['foo.bar(baz) qux-quux', 'a_b c,d e'],
    'T4': ['para one a', 'para one b', '', 'para two a', 'para two b', '', 'para three'],
    'T5': ['héllo wörld', '中文 字符 测试', 'emoji 😀 here'],
    'T9': ['One two. Three four. Five six.', 'f(a, g(b, c))'],
    'WS': ['  foo   bar  ', 'baz', '', '', 'qux quux'],
    'PW': ['', '', 'a', 'b', '', '  ', 'c', '', ''],
    'NR': ['text a', '.PP', 'text b', '\x0cpage', 'more', '.SH NAME', 'c'],
    'FN': ['f(', '  a,', '  b', ')'],
    'BR': ['if (x) { y(1, (2)); }', '()', 'a [ b ] c'],
    'ES': ['x ( ) y', '\\(a\\) (b)'],
    'AN': ['a < b > c <d<e>>'],
    'IF': ['  if (a) {', '    b;', '  } else {', '    c;', '  }'],
    'QS': ['a "b c" d "e" f', "x 'y' z", 'say "a\\"b" ok', '"x"', 'no quotes', 'one " only', '  "lead"', '"a" "b"  "c"', "it's 'x'", 'a `b` c', '"" e'],
    'TG': ['<a><b>tag text</b></a>', '<div>', '  <p>x</p>', '</div>', '<br/> <i>q</i>', '<a></a>'],
    'TA': ['<div class="a b"', '  id=x>in', 'side</div>', '<p/> <q>z</q> </r>', '<A>up</a>'],
    'SE': ['Hello world.  This is it!  Really?', 'Next line here.', '', 'New para. End'],
    'SQ': ['He said "Go." Then (left.) ok', 'a.b c. d'],
}

# (text, line, col, keys, (regtype, text, start) | None)
YANK = [
    ('T1', 0, 5, 'yiw', ('v', 'bar', (0, 4))),
    ('T4', 3, 0, 'yap', ('V', 'para two a\npara two b\n\n', (3, 0))),
    ('T1', 1, 12, 'yaw', ('v', ' three', (1, 7))),
    ('T1', 1, 5, 'y3iw', ('v', 'two three', (1, 4))),
    ('T1', 1, 3, 'yaw', ('v', ' two', (1, 3))),
    ('T1', 3, 0, 'yiw', ('v', '', (3, 0))),
    ('T1', 3, 0, 'yaw', ('v', '\nlast', (3, 0))),
    ('T1', 2, 0, 'yiw', ('v', '  ', (2, 0))),
    ('T1', 2, 0, 'yaw', ('v', '  indented', (2, 0))),
    ('T1', 0, 8, 'y2aw', ('v', 'baz\none ', (0, 8))),
    ('WS', 0, 5, 'y3aw', ('v', '   bar  \nbaz\n\n', (0, 5))),
    ('WS', 1, 0, 'y2iw', ('V', 'baz\n\n', (1, 0))),
    ('WS', 0, 11, 'y3iw', ('v', '  \nbaz\n', (0, 11))),
    ('WS', 4, 4, 'y2iw', None),
    ('WS', 0, 2, 'yaw', ('v', 'foo   ', (0, 2))),
    ('WS', 2, 0, 'y2iw', ('V', '\n\n', (2, 0))),
    ('WS', 3, 0, 'y3aw', None),
    ('T3', 0, 3, 'yiw', ('v', '.', (0, 3))),
    ('T3', 0, 3, 'yaw', ('v', '.', (0, 3))),
    ('T3', 0, 14, 'yiW', ('v', 'qux-quux', (0, 13))),
    ('T3', 1, 5, 'y2aW', ('v', ' c,d e', (1, 3))),
    ('T5', 0, 2, 'yiw', ('v', 'héllo', (0, 0))),
    ('T5', 1, 0, 'yiw', ('v', '中文', (1, 0))),
    ('T5', 1, 3, 'yaw', ('v', '字符 ', (1, 3))),
    ('T5', 2, 6, 'yiw', ('v', '😀', (2, 6))),
    ('T5', 2, 6, 'yaw', ('v', '😀 ', (2, 6))),
    ('T4', 2, 0, 'yip', ('V', '\n', (2, 0))),
    ('T4', 2, 0, 'yap', ('V', '\npara two a\npara two b\n', (2, 0))),
    ('T4', 6, 0, 'yap', ('V', '\npara three\n', (5, 0))),
    ('T4', 0, 0, 'y2ap', ('V', 'para one a\npara one b\n\npara two a\npara two b\n\n', (0, 0))),
    ('T4', 0, 0, 'y3ip', ('V', 'para one a\npara one b\n\npara two a\npara two b\n', (0, 0))),
    ('T4', 6, 0, 'y2ip', None),
    ('PW', 4, 0, 'yip', ('V', '\n  \n', (4, 0))),
    ('PW', 5, 0, 'yap', ('V', '\n  \nc\n', (4, 0))),
    ('PW', 2, 0, 'yap', ('V', 'a\nb\n\n  \n', (2, 0))),
    ('PW', 7, 0, 'yip', ('V', '\n\n', (7, 0))),
    ('PW', 7, 0, 'yap', None),
    ('PW', 0, 0, 'yap', ('V', '\n\na\nb\n', (0, 0))),
    ('NR', 0, 0, 'yip', ('V', 'text a\n', (0, 0))),
    ('NR', 2, 0, 'yap', ('V', '.PP\ntext b\n', (1, 0))),
    ('NR', 4, 0, 'yip', ('V', '\x0cpage\nmore\n', (3, 0))),
    ('FN', 1, 2, 'yi(', ('V', '  a,\n  b\n', (1, 0))),
    ('FN', 1, 2, 'ya(', ('v', '(\n  a,\n  b\n)', (0, 1))),
    ('FN', 0, 1, 'yi(', ('V', '  a,\n  b\n', (1, 0))),
    ('FN', 3, 0, 'yab', ('v', '(\n  a,\n  b\n)', (0, 1))),
    ('T2', 0, 5, 'yi(', ('v', 'a, b', (0, 6))),
    ('T2', 0, 10, 'yi)', ('v', 'a, b', (0, 6))),
    ('T2', 0, 0, 'yi(', ('v', 'a, b', (0, 6))),
    ('T2', 0, 0, 'y2i(', None),
    ('T2', 1, 23, 'ya]', ('v', '[c, d]', (1, 21))),
    ('T9', 0, 0, 'yi(', ('v', 'a, g(b, c)', (1, 2))),
    ('T9', 1, 8, 'y3i(', None),
    ('T9', 1, 1, 'y2a(', None),
    ('BR', 1, 0, 'yi(', ('v', '', (1, 1))),
    ('BR', 1, 0, 'ya(', ('v', '()', (1, 0))),
    ('BR', 0, 0, 'y2i(', ('v', '2', (0, 15))),
    ('BR', 0, 12, 'yiB', ('v', ' y(1, (2)); ', (0, 8))),
    ('BR', 0, 12, 'y2i(', None),
    ('ES', 1, 1, 'yi(', ('v', 'b', (1, 7))),
    ('ES', 0, 6, 'yi(', ('v', 'b', (1, 7))),
    ('AN', 0, 13, 'yi<', ('v', 'e', (0, 13))),
    ('AN', 0, 13, 'y2i<', ('v', 'd<e>', (0, 11))),
    ('AN', 0, 13, 'ya>', ('v', '<e>', (0, 12))),
    ('AN', 0, 3, 'y2i<', None),
    ('IF', 1, 4, 'yi{', ('V', '    b;\n', (1, 0))),
    ('IF', 1, 4, 'ya{', ('v', '{\n    b;\n  }', (0, 9))),
    ('IF', 0, 0, 'yi{', ('V', '    b;\n', (1, 0))),
    ('IF', 4, 1, 'yi{', ('V', '    c;\n', (3, 0))),
    ('IF', 3, 0, 'yi{', ('V', '    c;\n', (3, 0))),
    ('QS', 0, 0, 'yi"', ('v', 'b c', (0, 3))),
    ('QS', 0, 3, 'yi"', ('v', 'b c', (0, 3))),
    ('QS', 0, 3, 'ya"', ('v', '"b c" ', (0, 2))),
    ('QS', 0, 3, 'y2i"', ('v', '"b c"', (0, 2))),
    ('QS', 0, 8, 'yi"', ('v', ' d ', (0, 7))),
    ('QS', 0, 12, 'ya"', ('v', '"e" ', (0, 10))),
    ('QS', 0, 6, 'yi"', ('v', 'b c', (0, 3))),
    ('QS', 2, 6, 'yi"', ('v', 'a\\"b', (2, 5))),
    ('QS', 2, 9, 'ya"', ('v', '"a\\"b" ', (2, 4))),
    ('QS', 5, 1, 'yi"', None),
    ('QS', 6, 4, 'ya"', ('v', '  "lead"', (6, 0))),
    ('QS', 7, 4, 'ya"', ('v', '"b"  ', (7, 4))),
    ('QS', 7, 9, 'ya"', ('v', '  "c"', (7, 7))),
    ('QS', 8, 1, "yi'", ('v', 's ', (8, 3))),
    ('QS', 8, 6, "yi'", ('v', 'x', (8, 6))),
    ('QS', 9, 3, 'ya`', ('v', '`b` ', (9, 2))),
    ('QS', 10, 0, 'yi"', ('v', '', (10, 1))),
    ('QS', 3, 1, 'ya"', ('v', '"x"', (3, 0))),
    ('QS', 1, 0, "y3i'", ('v', "'y'", (1, 2))),
    ('T2', 4, 0, 'yit', ('v', '<b>tag text</b>', (4, 3))),
    ('T2', 4, 7, 'y2it', ('v', '<b>tag text</b>', (4, 3))),
    ('T2', 4, 7, 'y3it', None),
    ('T2', 4, 15, 'yat', ('v', '<b>tag text</b>', (4, 3))),
    ('TG', 2, 4, 'yit', ('v', 'x', (2, 5))),
    ('TG', 1, 0, 'yit', ('v', '\n  <p>x</p>\n', (1, 5))),
    ('TG', 2, 4, 'y2at', ('v', '<div>\n  <p>x</p>\n</div>', (1, 0))),
    ('TG', 4, 7, 'yit', ('v', 'q', (4, 9))),
    ('TG', 4, 1, 'yit', None),
    ('TG', 5, 1, 'yit', ('v', '', (5, 3))),
    ('TG', 5, 1, 'yat', ('v', '<a></a>', (5, 0))),
    ('TA', 1, 7, 'yit', ('v', 'in\nside', (1, 7))),
    ('TA', 0, 3, 'yat', ('v', '<div class="a b"\n  id=x>in\nside</div>', (0, 0))),
    ('TA', 3, 7, 'yit', ('v', 'z', (3, 8))),
    ('TA', 4, 2, 'yit', ('v', 'up', (4, 3))),
    ('T9', 0, 0, 'yis', ('v', 'One two.', (0, 0))),
    ('T9', 0, 0, 'yas', ('v', 'One two. ', (0, 0))),
    ('T9', 0, 8, 'yis', ('v', ' ', (0, 8))),
    ('T9', 0, 8, 'yas', ('v', ' Three four.', (0, 8))),
    ('T9', 0, 0, 'y2is', ('v', 'One two. ', (0, 0))),
    ('T9', 0, 25, 'yas', ('v', ' Five six.', (0, 20))),
    ('T9', 0, 25, 'y2as', ('v', ' Five six.\nf(a, g(b, c))', (0, 20))),
    ('T9', 1, 3, 'yis', ('v', 'f(a, g(b, c))', (1, 0))),
    ('SE', 0, 14, 'yas', ('v', 'This is it!  ', (0, 14))),
    ('SE', 0, 12, 'yis', ('v', '  ', (0, 12))),
    ('SE', 1, 3, 'yas', ('V', 'Next line here.\n', (1, 0))),
    ('SE', 2, 0, 'yis', ('V', '\n', (2, 0))),
    ('SE', 3, 2, 'y2as', ('v', 'New para. End', (3, 0))),
    ('SQ', 0, 14, 'yis', ('v', 'Then (left.)', (0, 14))),
    ('SQ', 0, 3, 'yas', ('v', 'He said "Go." ', (0, 0))),
    ('SQ', 1, 2, 'yis', ('v', 'ok\na.b c.', (0, 27))),
    ('T1', 3, 0, 'yas', ('V', '\n', (3, 0))),
    ('T1', 4, 2, 'yis', ('v', 'last.line here', (4, 0))),
]

# (text, line, col, keys, lines after)
CHANGE = [
    ('T1', 0, 5, 'diw', ['foo  baz', 'one two three', '  indented line', '', 'last.line here']),
    ('T1', 0, 3, 'diw', ['foobar baz', 'one two three', '  indented line', '', 'last.line here']),
    ('T1', 0, 5, 'daw', ['foo baz', 'one two three', '  indented line', '', 'last.line here']),
    ('T1', 0, 9, 'daw', ['foo bar', 'one two three', '  indented line', '', 'last.line here']),
    ('T2', 1, 15, 'di(', ['def f(a, b):', '    return () * [c, d]', 's = "he said \'hi\' there"', 'x = {k: v}', '<a><b>tag text</b></a>']),
    ('T2', 1, 15, 'da(', ['def f(a, b):', '    return  * [c, d]', 's = "he said \'hi\' there"', 'x = {k: v}', '<a><b>tag text</b></a>']),
    ('T2', 0, 7, 'dib', ['def f():', '    return (a + b) * [c, d]', 's = "he said \'hi\' there"', 'x = {k: v}', '<a><b>tag text</b></a>']),
    ('T2', 1, 24, 'ci[', ['def f(a, b):', '    return (a + b) * []', 's = "he said \'hi\' there"', 'x = {k: v}', '<a><b>tag text</b></a>']),
    ('T2', 3, 5, 'di{', ['def f(a, b):', '    return (a + b) * [c, d]', 's = "he said \'hi\' there"', 'x = {}', '<a><b>tag text</b></a>']),
    ('T2', 3, 5, 'da{', ['def f(a, b):', '    return (a + b) * [c, d]', 's = "he said \'hi\' there"', 'x = ', '<a><b>tag text</b></a>']),
    ('T2', 2, 7, 'di"', ['def f(a, b):', '    return (a + b) * [c, d]', 's = ""', 'x = {k: v}', '<a><b>tag text</b></a>']),
    ('T2', 2, 7, 'da"', ['def f(a, b):', '    return (a + b) * [c, d]', 's =', 'x = {k: v}', '<a><b>tag text</b></a>']),
    ('T2', 2, 0, 'ci"', ['def f(a, b):', '    return (a + b) * [c, d]', 's = ""', 'x = {k: v}', '<a><b>tag text</b></a>']),
    ('T2', 2, 14, "di'", ['def f(a, b):', '    return (a + b) * [c, d]', 's = "he said \'\' there"', 'x = {k: v}', '<a><b>tag text</b></a>']),
    ('T2', 4, 7, 'dit', ['def f(a, b):', '    return (a + b) * [c, d]', 's = "he said \'hi\' there"', 'x = {k: v}', '<a><b></b></a>']),
    ('T2', 4, 7, 'dat', ['def f(a, b):', '    return (a + b) * [c, d]', 's = "he said \'hi\' there"', 'x = {k: v}', '<a></a>']),
    ('T3', 0, 4, 'diW', [' qux-quux', 'a_b c,d e']),
    ('T3', 0, 4, 'daW', ['qux-quux', 'a_b c,d e']),
    ('T4', 0, 0, 'dap', ['para two a', 'para two b', '', 'para three']),
    ('T4', 3, 0, 'dip', ['para one a', 'para one b', '', '', 'para three']),
    ('T9', 1, 8, 'd2i(', ['One two. Three four. Five six.', 'f()']),
    ('T9', 0, 10, 'das', ['One two. Five six.', 'f(a, g(b, c))']),
    ('T9', 0, 10, 'dis', ['One two.  Five six.', 'f(a, g(b, c))']),
]

# (text, line, col, keys, (mode, anchor, cursor))
VISUAL = [
    ('T1', 0, 5, 'viw', ('v', (0, 4), (0, 6))),
    ('T1', 0, 5, 'viwiw', ('v', (0, 4), (0, 7))),
    ('T1', 0, 5, 'viwiwiw', ('v', (0, 4), (0, 10))),
    ('T1', 0, 5, 'v3iw', ('v', (0, 4), (0, 10))),
    ('T1', 0, 6, 'vhiw', ('v', (0, 6), (0, 4))),
    ('T1', 0, 6, 'vhiwiw', ('v', (0, 6), (0, 3))),
    ('T1', 1, 12, 'vaw', ('v', (1, 7), (1, 12))),
    ('T1', 0, 0, 'vawaw', ('v', (0, 0), (0, 7))),
    ('T1', 4, 10, 'viwiw', ('v', (4, 10), (4, 14))),
    ('T9', 0, 12, 'Vjiw', ('V', (0, 12), (1, 13))),
    ('T1', 0, 5, 'Viw', ('v', (0, 4), (0, 6))),
    ('T1', 0, 5, 'vjaw', ('v', (0, 5), (1, 7))),
    ('WS', 0, 11, 'v2aw', ('v', (0, 11), (3, 0))),
    ('T4', 0, 0, 'vip', ('V', (0, 0), (1, 0))),
    ('T4', 0, 0, 'vipip', ('V', (0, 0), (2, 0))),
    ('T4', 0, 0, 'vapap', ('V', (0, 0), (5, 0))),
    ('T4', 3, 0, 'Vjip', ('V', (3, 0), (5, 0))),
    ('T4', 4, 0, 'vkap', ('v', (4, 0), (0, 0))),
    ('T1', 1, 1, 'vkip', ('v', (1, 1), (0, 0))),
    ('PW', 4, 0, 'vipipip', ('V', (4, 0), (8, 0))),
    ('T4', 6, 0, 'vip', ('V', (6, 0), (6, 0))),
    ('T2', 1, 15, 'vi(', ('v', (1, 12), (1, 16))),
    ('T9', 1, 8, 'vi(i(', ('v', (1, 2), (1, 11))),
    ('T9', 1, 8, 'va(a(', ('v', (1, 1), (1, 12))),
    ('FN', 1, 2, 'vi(', ('v', (1, 0), (2, 3))),
    ('FN', 1, 2, 'vi(i(', ('v', (1, 0), (2, 3))),
    ('BR', 1, 0, 'vi(', ('v', (1, 0), (1, 0))),
    ('BR', 0, 16, 'vli(', ('v', (0, 15), (0, 15))),
    ('IF', 1, 4, 'vi{i{', ('v', (1, 0), (1, 6))),
    ('T2', 1, 23, 'vi[i[', ('v', (1, 22), (1, 25))),
    ('QS', 0, 3, 'vi"', ('v', (0, 3), (0, 5))),
    ('QS', 0, 3, 'vi"i"', ('v', (0, 2), (0, 6))),
    ('QS', 0, 3, 'va"', ('v', (0, 2), (0, 7))),
    ('QS', 0, 4, 'vhi"', ('v', (0, 5), (0, 3))),
    ('QS', 0, 3, 'vi"i"i"', ('v', (0, 2), (0, 11))),
    ('QS', 0, 3, 'vjoi"', ('v', (1, 3), (0, 3))),
    ('T2', 4, 7, 'vit', ('v', (4, 6), (4, 13))),
    ('T2', 4, 7, 'vitit', ('v', (4, 3), (4, 17))),
    ('T2', 4, 7, 'vatat', ('v', (4, 0), (4, 21))),
    ('TG', 2, 4, 'vitit', ('v', (2, 2), (2, 9))),
    ('T9', 0, 10, 'vis', ('v', (0, 9), (0, 19))),
    ('T9', 0, 10, 'visis', ('v', (0, 9), (0, 20))),
    ('T9', 0, 10, 'vasas', ('v', (0, 9), (0, 29))),
    ('T9', 0, 8, 'vis', ('v', (0, 8), (0, 8))),
    ('SE', 1, 3, 'vhis', ('v', (1, 3), (1, 0))),
    ('SE', 0, 3, 'Vjis', ('V', (0, 3), (1, 14))),
]


def text_of(lines: list[str], o: TextObject) -> str:
    """The text an operator gets: what Vim yanks."""
    if o.empty:
        return ""
    if o.linewise:
        return "\n".join(lines[o.start.line:o.end.line + 1]) + "\n"
    flat = "\n".join(lines)
    off = lambda p: sum(len(s) + 1 for s in lines[:p.line]) + p.col  # noqa: E731
    return flat[off(o.start):off(o.end) + 1]


def delete(lines: list[str], o: TextObject) -> list[str]:
    if o.empty:
        return list(lines)
    if o.linewise:
        return lines[:o.start.line] + lines[o.end.line + 1:] or [""]
    flat = "\n".join(lines)
    off = lambda p: sum(len(s) + 1 for s in lines[:p.line]) + p.col  # noqa: E731
    return (flat[:off(o.start)] + flat[off(o.end) + 1:]).split("\n")


_OP = re.compile(r"[ydc](\d*)([ia].)")


def op_select(lines: list[str], line: int, col: int, keys: str) -> TextObject | None:
    m = _OP.fullmatch(keys)
    assert m, keys
    return select(lines, Pos(line, col), m.group(2), int(m.group(1) or 1))


@pytest.mark.parametrize("text,line,col,keys,expected", YANK, ids=[f"{r[0]}-{r[1]}.{r[2]}-{r[3]}" for r in YANK])
def test_yank(text, line, col, keys, expected):
    lines = TEXTS[text]
    o = op_select(lines, line, col, keys)
    if expected is None:
        assert o is None
        return
    assert o is not None
    regtype, yanked, start = expected
    assert ("V" if o.linewise else "v") == regtype
    assert text_of(lines, o) == yanked
    if o.linewise:
        assert o.start.line == start[0]
    else:
        assert tuple(o.start) == start


@pytest.mark.parametrize("text,line,col,keys,expected", CHANGE, ids=[f"{r[0]}-{r[1]}.{r[2]}-{r[3]}" for r in CHANGE])
def test_delete_change(text, line, col, keys, expected):
    lines = TEXTS[text]
    o = op_select(lines, line, col, keys)
    assert o is not None
    after = delete(lines, o)
    if keys[0] == "c" and o.linewise:   # "c" keeps one empty line
        after = after[:o.start.line] + [""] + after[o.start.line:]
    assert after == expected


_VOBJ = re.compile(r"(\d*)([ia].)")


def visual(lines: list[str], line: int, col: int, keys: str) -> tuple[str, tuple, tuple]:
    """Type ``keys`` (v/V, then h l j k o and objects) the way Visual mode uses select()."""
    a = c = Pos(line, col)
    lw = keys[0] == "V"
    want_col = col
    i = 1
    while i < len(keys):
        k = keys[i]
        if k == "o":
            a, c = c, a
        elif k == "h":
            c = Pos(c.line, max(c.col - 1, 0))
        elif k == "l":
            c = Pos(c.line, min(c.col + 1, len(lines[c.line])))   # Visual mode may go onto the line end
        elif k in "jk":
            n = c.line + (1 if k == "j" else -1)
            if 0 <= n < len(lines):
                c = Pos(n, min(want_col, len(lines[n])))
        else:
            m = _VOBJ.match(keys, i)
            o = select(lines, c, m.group(2), int(m.group(1) or 1), visual=(a, c), visual_linewise=lw)
            i = m.end()
            if o is not None:
                lw = o.linewise
                a, c = (o.end, o.start) if o.backward else (o.start, o.end)
            continue
        i += 1
    return ("V" if lw else "v", tuple(a), tuple(c))


@pytest.mark.parametrize("text,line,col,keys,expected", VISUAL, ids=[f"{r[0]}-{r[1]}.{r[2]}-{r[3]}" for r in VISUAL])
def test_visual(text, line, col, keys, expected):
    assert visual(TEXTS[text], line, col, keys) == expected


def test_names():
    assert len(NAMES) == 2 * 18     # w W s p t, ( ) b [ ] { } B < >, " ' `
    for n in ("iw", "aW", "is", "ap", "ib", "aB", "i>", 'a"', "i`", "at"):
        assert n in NAMES
    with pytest.raises(ValueError):
        select(["x"], Pos(0, 0), "ix")


def test_empty_buffer_and_clamped_cursor():
    assert select([""], Pos(0, 0), "iw") == TextObject(Pos(0, 0), Pos(0, 0), empty=True)
    assert select(["foo"], Pos(5, 9), "iw") == TextObject(Pos(0, 0), Pos(0, 2))


def test_iskeyword_option():
    lines = ["foo-bar baz"]
    assert select(lines, Pos(0, 1), "iw") == TextObject(Pos(0, 0), Pos(0, 2))
    assert select(lines, Pos(0, 1), "iw", iskeyword="@,48-57,_,-") == TextObject(Pos(0, 0), Pos(0, 6))
