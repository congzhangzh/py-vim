"""py_vim.ex.pattern's helpers (the oracle cases are in test_ex_pattern.py)."""
from __future__ import annotations

import pytest

from py_vim.ex import ExError
from py_vim.ex import pattern as P


def test_error_is_an_ex_error_with_vims_number():
    with pytest.raises(P.PatternError) as e:
        P.compile(r"\(a")
    assert isinstance(e.value, ExError) and e.value.code == 54 and not e.value.unsupported
    assert str(e.value) == r"E54: Unmatched \("


def test_unsupported_says_so():
    with pytest.raises(P.PatternError) as e:
        P.compile(r"\%Vfoo")
    assert e.value.unsupported and e.value.code == 383 and "\\%V" in str(e.value)


def test_cached():
    assert P.compile("a.c") is P.compile("a.c")
    assert P.compile("a.c") is not P.compile("a.c", ignorecase=True)


def test_span_and_group_honour_zs_ze():
    m = P.compile(r"\(foo\)-\zs\d\+\ze;").search("x foo-42; y")
    assert P.span(m) == (6, 8) and P.group(m, 0) == "42" and P.group(m, 1) == "foo"
    assert P.group(m, 2) == ""


def test_crosses_lines():
    assert not P.crosses_lines(P.compile("a$"))
    assert P.crosses_lines(P.compile(r"a\nb"))
    assert P.crosses_lines(P.compile(r"a\_s*b"))
    assert not P.crosses_lines(P.compile(r"[^\n]"))


@pytest.mark.parametrize("pat,up", [("foo", False), ("Foo", True), (r"\Sfoo", False),
                                    (r"\%Vfoo", False), (r"\_Xa", False), ("мир", False),
                                    ("Мир", True), (r"a\\B", True)])
def test_has_upper(pat, up):
    assert P.has_upper(pat) is up


@pytest.mark.parametrize("text,delim,want", [
    ("foo/bar/g", "/", ("foo", "bar/g")),
    (r"a\/b/c", "/", (r"a\/b", "c")),
    ("a[/]b/c", "/", ("a[/]b", "c")),
    ("a[]/]b/c", "/", ("a[]/]b", "c")),
    ("a[^]/]b/c", "/", ("a[^]/]b", "c")),
    ("a[[:alpha:]/]b/c", "/", ("a[[:alpha:]/]b", "c")),
    ("foo", "/", ("foo", None)),
    (r"a\?b?e", "?", ("a?b", "e")),
    ("x#y#", "#", ("x", "y#")),
])
def test_split_delim(text, delim, want):
    assert P.split_delim(text, delim) == want


def test_iter_line_like_vims_s_g():
    def marks(pat, text):
        out, last = [], 0
        for m in P.iter_line(P.compile(pat), text):
            s, e = P.span(m)
            out.append(text[last:s] + "[" + text[s:e] + "]")
            last = e
        return "".join(out) + text[last:]
    assert marks("x*", "abc") == "[]a[]b[]c"
    assert marks("x*", "axc") == "[]a[x]c"
    assert marks("x*", "") == "[]"
    assert marks(r"a\zs", "aaaa") == "a[]a[]a[]a[]"
    assert marks("$", "ab") == "ab[]"
