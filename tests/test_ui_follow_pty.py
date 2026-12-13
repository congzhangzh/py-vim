"""The flagship agent feature through the REAL interactive loop: `python -m py_vim FILE` in a pty,
its output applied to a terminal simulator (vtsim). Not headless(), not run_keys: the bug these
catch (20261213.5: a file rewritten on disk stayed old on screen until :e) lived in the loop,
which waited for a key and never asked io's Follower.

1. a clean buffer, the file rewritten from outside, NO key sent: the new text within ~1.5 s;
2. unsaved changes, the file rewritten: the banner; Alt+T takes the disk's version;
3. kill -9 with unsaved text, open again: the recover banner; Alt+R brings the text back.
"""
from __future__ import annotations

import os
import re
import signal
import sys
import time

import pytest

from vtsim import VTSim

pytestmark = pytest.mark.skipif(os.name == "nt", reason="pty: POSIX only; Windows is checked on the mesh")

COLS, ROWS = 100, 20
_OTHER_ESC = re.compile(rb"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[78=>]|\x1b\[\?[0-9;]*[hl]|\x1b\[[0-9]* q")


class Editor:
    """py-vim in a pty, its screen as vtsim sees it."""

    def __init__(self, path, state):
        import fcntl
        import pty
        import struct
        import termios
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            env = dict(os.environ, TERM="xterm-256color", PY_VIM_NO_QUERY="1", PY_VIM_COLORS="256",
                       COLUMNS=str(COLS), LINES=str(ROWS), PY_VIM_STATE_DIR=str(state),
                       XDG_STATE_HOME=str(state), PYTHONUTF8="1")
            os.execvpe(sys.executable, [sys.executable, "-m", "py_vim", str(path)], env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
        self.vt = VTSim(COLS, ROWS)
        self.raw = b""
        self.held = b""                 # an escape or a UTF-8 character cut by the read
        self.feeding = True

    def pump(self, secs: float) -> None:
        import select
        end = time.monotonic() + secs
        while time.monotonic() < end:
            r, _, _ = select.select([self.fd], [], [], 0.02)
            if r:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                self.raw += data
                if self.feeding:
                    self._feed(data)

    def _feed(self, data: bytes) -> None:
        buf = self.held + data
        cut = len(buf)
        esc = buf.rfind(b"\x1b")
        if esc != -1 and not re.match(rb"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[78=>])",
                                      buf[esc:]):
            cut = esc                                   # the sequence goes on in the next read
        try:
            buf[:cut].decode("utf-8")
        except UnicodeDecodeError as e:                 # a UTF-8 character cut in two
            cut = e.start
        self.held = buf[cut:]
        self.vt.feed(_OTHER_ESC.sub(b"", buf[:cut]))

    def text(self) -> str:
        return "\n".join("".join(r) for r in self.vt.chars)

    def wait_for(self, what: str, secs: float = 10.0) -> float:
        """Seconds until `what` is on the screen; fails with the screen when it never comes."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            if what in self.text():
                return time.monotonic() - t0
            self.pump(0.05)
        raise AssertionError(f"{what!r} never on screen; it shows:\n{self.text()}")

    def send(self, data: bytes) -> None:
        os.write(self.fd, data)

    def quit(self) -> int:
        self.send(b"\x1b")                              # alone: ESC then ":" would be Alt+:
        self.pump(0.2)
        self.feeding = False                            # leaving restores the terminal: not a screen
        self.send(b":qa!\r")
        end = time.monotonic() + 10
        while time.monotonic() < end:
            self.pump(0.05)
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                return status
        os.kill(self.pid, signal.SIGKILL)
        os.waitpid(self.pid, 0)
        raise AssertionError("py-vim did not quit")

    def kill9(self) -> None:
        os.kill(self.pid, signal.SIGKILL)
        os.waitpid(self.pid, 0)
        os.close(self.fd)


def rewrite(path, text: str) -> None:
    """An agent's write: new bytes, and a stamp that surely moved (coarse mtime filesystems)."""
    st = path.stat()
    path.write_text(text, encoding="utf-8")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))


def test_a_clean_buffer_follows_the_disk_without_a_key(tmp_path):
    f = tmp_path / "f.txt"
    f.write_text("old one\nold two\n", encoding="utf-8")
    ed = Editor(f, tmp_path / "state")
    try:
        ed.wait_for("old one")
        ed.pump(0.3)
        rewrite(f, "NEW FROM AN AGENT\nsecond line\n")
        took = ed.wait_for("NEW FROM AN AGENT", secs=5)          # no key sent at all
        assert took < 1.5, f"the reload took {took:.2f} s"
        assert "old one" not in ed.text()
    finally:
        assert ed.quit() == 0


def test_unsaved_changes_get_the_banner_and_take_theirs(tmp_path):
    f = tmp_path / "f.txt"
    f.write_text("base text\n", encoding="utf-8")
    ed = Editor(f, tmp_path / "state")
    try:
        ed.wait_for("base text")
        ed.send(b"iMINE \x1b")                                    # an unsaved change
        ed.wait_for("MINE base text")
        rewrite(f, "THEIRS on disk\n")
        took = ed.wait_for("changed on disk", secs=5)
        assert took < 1.5 and "Take theirs" in ed.text() and "Keep mine" in ed.text()
        assert "MINE base text" in ed.text()                      # nothing taken without asking
        ed.send(b"\x1bt")                                         # Alt+T
        ed.wait_for("THEIRS on disk")
        ed.pump(0.3)
        assert "changed on disk" not in ed.text() and "MINE" not in ed.text()
    finally:
        assert ed.quit() == 0


def test_a_killed_session_offers_its_work_back(tmp_path):
    f = tmp_path / "f.txt"
    f.write_text("saved line\n", encoding="utf-8")
    state = tmp_path / "state"
    ed = Editor(f, state)
    ed.wait_for("saved line")
    ed.send(b"oUNSAVED WORK\x1b")
    ed.wait_for("UNSAVED WORK")
    end = time.monotonic() + 5
    while time.monotonic() < end and not list(state.rglob("*.pvswp")):
        ed.pump(0.1)                                              # the Keeper writes its swap
    assert list(state.rglob("*.pvswp")), "no swap file was written"
    ed.kill9()                                                    # a crash: no clean exit
    assert f.read_text(encoding="utf-8") == "saved line\n"
    ed2 = Editor(f, state)
    try:
        ed2.wait_for("session that ended")
        assert "Recover" in ed2.text() and "UNSAVED WORK" not in ed2.text()
        ed2.send(b"\x1br")                                        # Alt+R
        ed2.wait_for("UNSAVED WORK")
        ed2.send(b":w\r")
        ed2.pump(0.5)
        assert f.read_text(encoding="utf-8") == "saved line\nUNSAVED WORK\n"
    finally:
        assert ed2.quit() == 0
    assert not list(state.rglob("*.pvswp")), "a clean exit leaves no swap"


# -- the same, in-process: the banner's buttons by mouse, IPC keys, a narrow window ---------------
def _app(tmp_path, monkeypatch, text="base\n", size=(90, 12)):
    from py_vim.keys.editor import open_editor
    from py_vim.term.caps import MODERN
    from py_vim.term.input import ScriptedInput
    from py_vim.ui.app import App
    monkeypatch.setenv("PY_VIM_STATE_DIR", str(tmp_path / "state"))
    f = tmp_path / "f.txt"
    f.write_text(text, encoding="utf-8")
    a = App(open_editor([str(f)]), ScriptedInput(size=size), None, MODERN)
    a.attach_io()
    a.step()
    return a, f


def _conflict(a, f):
    a.feed_keys("iX<Esc>")
    rewrite(f, "DISK\n")
    a.follower.poll(force=True)
    a.poll_io()
    a.step()


def test_banner_buttons_by_mouse(tmp_path, monkeypatch):
    from py_vim.term.input import Mouse
    a, f = _app(tmp_path, monkeypatch)
    _conflict(a, f)
    btn = next(b for b in a.layout["buttons"] if b[3] == "follow.take")
    a.handle(Mouse(btn[0] + 1, btn[2], "press", 0))
    a.handle(Mouse(btn[0] + 1, btn[2], "release", 0))
    a.step()
    assert a.editor.buf.lines == ["DISK"] and a.follower.banner(a.editor.buf) is None


def test_banner_keys_over_ipc_and_keep(tmp_path, monkeypatch):
    a, f = _app(tmp_path, monkeypatch)
    _conflict(a, f)
    a.feed_keys("<M-k>")                                       # keep mine
    a.step()
    assert a.editor.buf.lines == ["Xbase"] and a.follower.banner(a.editor.buf) is None
    assert not any(b[3].startswith("follow.") for b in a.layout["buttons"])
    a.feed_keys("<M-k>")                                       # no banner: Alt+K is no button
    assert a.editor.buf.lines == ["Xbase"]


def test_banner_in_a_narrow_window_keeps_its_buttons(tmp_path, monkeypatch):
    a, f = _app(tmp_path, monkeypatch, size=(50, 10))
    _conflict(a, f)
    row = next(r for r in a.screen.text() if "Alt+K" in r)
    assert "Alt+T" in row and len(row) == 50


def test_io_trouble_is_a_message_not_a_crash(tmp_path, monkeypatch):
    a, f = _app(tmp_path, monkeypatch)

    def boom(*a_, **k):
        raise OSError("disk on fire")
    a.follower.poll = boom
    a.poll_io()
    a.poll_io()
    a.step()
    msgs = [m.text for m in a.editor.messages if "file watch failed" in m.text]
    assert len(msgs) == 1 and "disk on fire" in msgs[0]
