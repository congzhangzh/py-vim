"""A key that fails (h at column 1, k on line 1, x on an empty line) rings the bell quietly, as in
Vim: no error message. Found by Boss Cong on 20261213.1 (the message was a TypeError's)."""
import pytest

from py_vim.keys.editor import Editor
from py_vim.core.buffer import Buffer
from py_vim.keys.notation import parse


@pytest.mark.parametrize("keys", ["h", "k", "<Up>", "<Left>", "jjjj", "0x" * 5, "<BS>", "dk"])
def test_failing_keys_ring_the_bell_without_a_message(keys):
    ed = Editor(Buffer(["ab"]))
    before = ed.bells
    ed.feed(parse(keys))
    assert ed.bells > before, keys
    assert not [m for m in ed.messages if m.kind == "error"], [m.text for m in ed.messages]
