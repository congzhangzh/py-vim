"""The IPC channel and py-vim-ctl, on every OS: an app served in this process (the loop on this
thread, the client on another), and a headless py-vim in a child process driven by py-vim-ctl
as the mesh drives one over ssh. From py-htop's tests/test_ipc.py @ 133933a."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time

import pytest

from py_vim import ctl, ipc
from py_vim.ipc.headless import MiniApp, MiniEditor, make_app as make_headless
from py_vim.ipc.proto import literal

WIN = sys.platform == "win32"


@pytest.fixture
def chan_dir(monkeypatch, tmp_path):
    """POSIX: the channels go to a folder of the test's own (short: macOS caps a socket's path
    at 104 bytes), never the user's real one."""
    if WIN:
        yield None
        return
    base = str(tmp_path)
    if len(base) > 60:
        base = tempfile.mkdtemp(prefix="pvt-", dir="/tmp")
    monkeypatch.setenv("XDG_RUNTIME_DIR", base)
    yield os.path.join(base, "py-vim")


def make_app(tmp_path, text=b"hello\nworld\n", cols=40, rows=10):
    p = tmp_path / "f.txt"
    p.write_bytes(text)
    return MiniApp(MiniEditor(str(p)), cols, rows), p


def drive(app, server, client_fn, limit=20.0):
    """Run client_fn on a thread while this thread runs the app's loop; return its result."""
    box = {}

    def run():
        try:
            box["v"] = client_fn()
        except BaseException as e:                     # re-raised on the test's thread
            box["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    end = time.monotonic() + limit
    while t.is_alive() and time.monotonic() < end:
        server.poll()
        app.step(0)
        time.sleep(0.005)
    t.join(1)
    if "e" in box:
        raise box["e"]
    assert "v" in box, "the client did not finish"
    return box["v"]


def test_literal_escapes_lt():
    from py_vim.keys.notation import parse
    assert parse(literal("a<Esc>b")) == list("a<Esc>b")


def test_serve_answers_keys_and_saves(chan_dir, tmp_path):
    app, p = make_app(tmp_path)
    with ipc.serve(app) as server:
        def client():
            with ipc.Client(server.address) as c:
                hello = c.request({"cmd": "hello"})
                k = c.request({"cmd": "keys", "keys": "jA!<Esc>"})
                st = c.request({"cmd": "state", "text": True})
                w = c.request({"cmd": "keys", "keys": [":w", "<CR>"]})
                st2 = c.request({"cmd": "state"})
                scr = c.request({"cmd": "screen"})
                tim = c.request({"cmd": "timings"})
                return hello, k, st, w, st2, scr, tim
        hello, k, st, w, st2, scr, tim = drive(app, server, client)
    assert hello["pid"] == os.getpid() and (hello["cols"], hello["rows"]) == (40, 10)
    assert k == {"ok": True, "n": 4} and w == {"ok": True, "n": 3}
    assert st["text"] == ["hello", "world!"] and st["cursor"] == [2, 6]
    assert st["mode"] == "normal" and st["buffer"]["modified"]
    assert not st2["buffer"]["modified"] and "written" in st2["messages"][-1][0]
    assert p.read_bytes() == b"hello\nworld!\n"
    assert len(scr["rows"]) == 10 and scr["rows"][1] == "world!"
    assert tim["frames"] >= 2


def test_type_is_literal(chan_dir, tmp_path):
    app, _ = make_app(tmp_path, b"\n")
    with ipc.serve(app) as server:
        def client():
            with ipc.Client(server.address) as c:
                c.request({"cmd": "keys", "keys": "i"})
                c.request({"cmd": "keys", "text": "a<Esc>中"})
                c.request({"cmd": "keys", "keys": "<Esc>"})
                return c.request({"cmd": "state", "text": True})
        st = drive(app, server, client)
    assert st["text"] == ["a<Esc>中"] and st["mode"] == "normal"


def send_raw(c, data: bytes) -> dict:
    c.c.sendall(data)
    while b"\n" not in c.buf:
        c.buf += c.c.recv(65536)
    line, c.buf = c.buf.split(b"\n", 1)
    return json.loads(line)


def test_errors_never_stop_the_app(chan_dir, tmp_path):
    app, _ = make_app(tmp_path)
    with ipc.serve(app) as server:
        def client():
            with ipc.Client(server.address) as c:
                return (send_raw(c, b"not json\n"), send_raw(c, b"[1, 2]\n"),
                        c.request({"cmd": "nope"}),
                        c.request({"cmd": "keys", "keys": 5}),
                        c.request({"cmd": "keys", "keys": ""}),
                        c.request({"cmd": "keys", "text": 3}),
                        c.request({"cmd": "act", "name": 3}),
                        c.request({"cmd": "resize"}),
                        c.request({"cmd": "state"}))
        *errs, st = drive(app, server, client)
    for e in errs:
        assert set(e) == {"error"}, e
    assert st["mode"] == "normal" and not app.state.quit


def test_act_and_resize(chan_dir, tmp_path):
    app, p = make_app(tmp_path)
    with ipc.serve(app) as server:
        def client():
            with ipc.Client(server.address) as c:
                c.request({"cmd": "keys", "keys": "x"})
                a = c.request({"cmd": "act", "name": "file.save"})
                r = c.request({"cmd": "resize", "cols": 30, "rows": 5})
                return a, r, c.request({"cmd": "screen"})
        a, r, scr = drive(app, server, client)
    assert a == r == {"ok": True} and len(scr["rows"]) == 5
    assert p.read_bytes() == b"ello\nworld\n"


def test_no_answer_when_not_polled(chan_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(ipc, "ANSWER_WAIT", 0.3)
    app, _ = make_app(tmp_path)
    with ipc.serve(app) as server:
        with ipc.Client(server.address, timeout=5) as c:
            got = c.request({"cmd": "state"})           # nobody calls poll()
            hello = c.request({"cmd": "hello"})         # answered without the app's thread
            tim = c.request({"cmd": "timings"})
    assert "did not answer" in got["error"]
    assert hello["pid"] == os.getpid() and hello["frames"] == 0 and tim["frames"] == 0


def test_poll_is_cheap_when_idle(chan_dir, tmp_path):
    app, _ = make_app(tmp_path)
    with ipc.serve(app) as server:
        t0 = time.perf_counter()
        for _ in range(10000):
            server.poll()
        per = (time.perf_counter() - t0) / 10000
    assert per < 50e-6, f"{per * 1e6:.1f} µs a poll"


@pytest.mark.skipif(WIN, reason="the Unix socket's modes")
def test_socket_is_owner_only_and_removed(chan_dir, tmp_path):
    app, _ = make_app(tmp_path)
    server = ipc.serve(app)
    try:
        assert stat.S_IMODE(os.stat(chan_dir).st_mode) == 0o700
        assert stat.S_IMODE(os.stat(server.address).st_mode) == 0o600
        assert server.address == os.path.join(chan_dir, f"{os.getpid()}.sock")
        assert [c.pid for c in ipc.channels()] == [os.getpid()]
    finally:
        server.close()
    assert not os.path.exists(server.address)
    assert ipc.channels() == []


@pytest.mark.skipif(WIN, reason="the Unix socket's folder")
def test_stale_sockets_are_skipped_and_cleaned(chan_dir, tmp_path):
    import socket
    os.makedirs(chan_dir, mode=0o700, exist_ok=True)
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    stale = os.path.join(chan_dir, f"{dead.pid}.sock")
    s = socket.socket(socket.AF_UNIX)
    s.bind(stale)
    s.close()
    assert ipc.channels() == []                         # its process has ended
    with ipc.serve(make_app(tmp_path)[0]):
        assert not os.path.exists(stale)


@pytest.mark.skipif(not WIN, reason="the named pipe's DACL")
def test_pipe_is_owner_only(tmp_path):
    from py_vim.ipc import _win
    with ipc.serve(make_app(tmp_path)[0]) as server:
        assert server.address == f"\\\\.\\pipe\\py-vim-{_win.my_sid()}-{os.getpid()}"
        assert os.getpid() in [c.pid for c in ipc.channels()]
        with pytest.raises(OSError):                     # the name is taken: no second server
            _win.PipeListener(server.address)
    assert os.getpid() not in [c.pid for c in ipc.channels()]


def test_close_leaves_no_thread(chan_dir, tmp_path):
    before = set(threading.enumerate())
    app, _ = make_app(tmp_path)
    with ipc.serve(app) as server:
        def client():
            with ipc.Client(server.address) as c:
                return c.request({"cmd": "state"})
        drive(app, server, client)
    left = [t.name for t in set(threading.enumerate()) - before if t.is_alive()]
    assert not left, left


def test_hello_pays_no_version_lookup_before_the_first_frame(monkeypatch, tmp_path):
    import py_vim
    from py_vim.ipc.proto import Answerer
    calls = []
    monkeypatch.setattr(py_vim, "version", lambda: calls.append(1) or "9.9")
    app, _ = make_app(tmp_path)
    a = Answerer(app)
    assert a.answer({"cmd": "hello"})["version"] is None and calls == []
    app.step(0)
    assert a.answer({"cmd": "hello"})["version"] == "9.9"
    a.answer({"cmd": "hello"})
    assert calls == [1]


def test_headless_opens_at_location(tmp_path):
    p = tmp_path / "f.txt"
    p.write_bytes(b"one\ntwo\nthree\n")
    app = make_headless(30, 6, f"{p}:3:2")
    from py_vim.ipc.proto import _pos
    assert _pos(app.editor.win.cursor) == (2, 1)


def test_ctl_drives_a_headless_py_vim(chan_dir, tmp_path, capsys):
    """The mesh's way: a headless py-vim in its own process, py-vim-ctl against it."""
    p = tmp_path / "crlf.txt"
    p.write_bytes("一\r\ntwo\r\n".encode("utf-8"))
    proc = subprocess.Popen([sys.executable, "-m", "py_vim.ipc", "--headless", "50x8",
                             f"{p}:2", "--seconds", "60"], stdout=subprocess.PIPE, text=True,
                            encoding="utf-8")
    pid = ""
    try:
        line = proc.stdout.readline()
        assert line.startswith("py-vim ipc "), line
        pid = line.split()[2]                          # not proc.pid: a venv launcher on Windows
        assert ctl.main(["--pid", pid, "hello"]) == 0
        assert '"rows": 8' in capsys.readouterr().out
        assert ctl.main(["--pid", pid, "keys", "A", "<lt>3", "<Esc>"]) == 0
        assert ctl.main(["--pid", pid, "type", ":w"]) == 0
        assert ctl.main(["--pid", pid, "keys", "<CR>"]) == 0
        assert ctl.main(["--pid", pid, "state", "--text"]) == 0
        st = json.loads(capsys.readouterr().out)
        assert st["text"] == ["一", "two<3"] and st["buffer"]["eol"] == "CRLF"
        assert not st["buffer"]["modified"]
        assert p.read_bytes() == "一\r\ntwo<3\r\n".encode("utf-8")
        assert ctl.main(["--pid", pid, "screen"]) == 0
        rows = capsys.readouterr().out.splitlines()
        assert len(rows) == 8 and any("two<3" in r for r in rows)   # ui: menu bar, gutter
        assert ctl.main(["--pid", pid, "keys", ":q<CR>"]) == 0
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert ctl.main(["--pid", pid, "screen"]) == 2
    assert "no py-vim --ipc running" in capsys.readouterr().err


def test_ctl_bad_use(chan_dir, capsys):
    assert ctl.main(["keys"]) == 2
    assert ctl.main(["resize", "big"]) == 2
    assert ctl.main(["screen"]) == 2                    # nothing running in this folder


def test_state_changes_banner_and_follow_act(chan_dir, tmp_path):
    """io batch 2 through the channel: the gutter's changes, the banner, follow.take routed to
    the editor's Follower (run_headless's loop polls it, as ui's does)."""
    from py_vim.io.follow import Follower
    app, p = make_app(tmp_path, b"a\nb\n")
    fol = Follower(app.editor, interval=0)
    fol.poll()
    with ipc.serve(app) as server:
        def client():
            with ipc.Client(server.address) as c:
                c.request({"cmd": "keys", "keys": "Ax<Esc>"})
                tmp = str(p) + ".agent"
                with open(tmp, "wb") as f:
                    f.write(b"theirs\n")
                os.replace(tmp, p)
                fol.poll(force=True)          # a poll between the client's requests
                st = c.request({"cmd": "state", "changes": True})
                take = c.request({"cmd": "act", "name": "follow.take"})
                again = c.request({"cmd": "act", "name": "follow.keep"})
                return st, take, again, c.request({"cmd": "state", "text": True})
        st, take, again, st2 = drive(app, server, client)
    assert st["changes"] == [[0, 0, "change"]] and st["banner"]["gone"] is False
    assert st["swap_found"] is None
    assert take == {"ok": True} and "nothing to answer" in again["error"]
    assert st2["text"] == ["theirs"] and st2["banner"] is None
