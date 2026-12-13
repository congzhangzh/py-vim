#!/usr/bin/env python3
"""The integrated check for "ready to test": a real py-vim, headless, driven only through its IPC
channel by py-vim-ctl, on this machine or on every machine named, over ssh. On Linux, macOS and
Windows alike; any Python 3 runs it (it imports no py_vim). Owner: comp-io. The shape is
py-htop's release/mesh_check.py @ 133933a (one JSON line of checks, exit 0/1).

Usage:
  release/mesh_check.py [py-vim command...]      this machine (default: py-vim from PATH)
      e.g. `python -m py_vim`, `.venv/bin/py-vim`, `bundle/bin/py-vim`; the py-vim-ctl beside
      it (or `-m py_vim.ctl`) runs the server (`py-vim-ctl headless`) and every check.
  release/mesh_check.py --ssh USER@HOST [--ssh ...] [--ref HEAD]
      each machine: this checkout's commit (`git archive` + scp + tar, SOURCE_COMMIT kept
      beside it) unpacked in ~/tmp/py-vim-mesh/<sha> there, then this script run there by the
      machine's own Python >= 3.14 with PYTHONPATH=src (py-vim has no dependencies: no install,
      no network). The tree is removed after the run unless --keep.
      Machines are given on the command line only: no address lives in the repo.

Checks (each on a fresh file in a temp folder, removed at the end):
  starts        the server prints its channel; hello answers with its pid
  first frame   a frame is drawn; the screen shows the file's first line
  open at line  `file:line:col` puts the cursor there
  utf-8 cjk     a CJK + emoji line is shown and edited; the save is UTF-8, LF, byte for byte
  crlf          a CRLF file edited and saved stays CRLF, every other byte the same
  gbk           a GBK file is read as GBK and written back as GBK
  utf-16 bom    a UTF-16 LE file with a BOM is written back with it
  state         mode, cursor and the buffer's fields (encoding, eol, modified) read back
  q exits       `:q` ends it with 0, its channel gone
Output: one JSON line of results (with --ssh: one per machine, then a summary line).
Exit 0 = every check passed (on every machine), 1 = not.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

WIN = sys.platform == "win32"
ENV = dict(os.environ, PYTHONUTF8="1")
T0 = time.monotonic()
checks: dict = {}


class Stop(Exception):
    """A check failed that later ones depend on."""


def check(name, ok, detail="", fatal=False):
    checks[name] = {"ok": bool(ok), "detail": str(detail)[:500]}
    if not ok and fatal:
        raise Stop(name)
    return bool(ok)


def ctl_command(argv):
    """py-vim-ctl for this py-vim command."""
    if "-m" in argv and argv[argv.index("-m") + 1:][:1] == ["py_vim"]:
        i = argv.index("-m")
        return [*argv[:i], "-m", "py_vim.ctl"]
    exe = shutil.which(argv[0] if argv else "py-vim")
    if not exe:
        sys.exit(f"mesh_check: no {argv[0] if argv else 'py-vim'} found")
    d = os.path.dirname(exe)
    ext = ".exe" if exe.lower().endswith(".exe") else ""
    ctl = shutil.which("py-vim-ctl" + ext, path=d) or shutil.which("py-vim-ctl", path=d)
    if not ctl:
        sys.exit(f"mesh_check: no py-vim-ctl beside {exe}")
    return [ctl]


CTL = []
SERVER_PID = 0


def ctl(*args, timeout=60):
    r = subprocess.run([*CTL, "--pid", str(SERVER_PID), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=ENV, timeout=timeout)
    return r.returncode, r.stdout, r.stderr.strip()


def ctl_json(*args):
    rc, out, err = ctl(*args)
    if rc:
        raise Stop(f"ctl {' '.join(args)}: rc {rc}: {err}")
    return json.loads(out)


def ctl_ok(*args):
    rc, _, err = ctl(*args)
    return "" if rc == 0 else f"rc {rc}: {err}"


def screen():
    rc, out, err = ctl("screen")
    if rc:
        raise Stop(f"ctl screen: rc {rc}: {err}")
    return out.splitlines()


class Server:
    """One headless py-vim on one file; its channel's pid in SERVER_PID while it runs."""

    def __init__(self, arg):
        global SERVER_PID
        self.p = subprocess.Popen([*CTL, "headless", "80x24", arg, "--seconds", "300"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  encoding="utf-8", errors="replace", env=ENV)
        box = {}
        t = threading.Thread(target=lambda: box.update(line=self.p.stdout.readline()),
                             daemon=True)
        t.start()
        t.join(60)
        line = box.get("line", "")
        if not line.startswith("py-vim ipc "):
            err = self.p.stderr.read() if self.p.poll() is not None else "no line in 60 s"
            self.stop()
            raise Stop(f"no channel: {line.strip() or err}")
        _, _, spid, self.address = line.strip().split(" ", 3)
        SERVER_PID = int(spid)
        end = time.monotonic() + 60
        while ctl_json("hello").get("frames", 0) < 1 and time.monotonic() < end:
            time.sleep(0.1)

    def quit(self):
        err = ctl_ok("keys", "<Esc>:q!<CR>")
        try:
            rc = self.p.wait(30)
        except subprocess.TimeoutExpired:
            rc = None
        return err, rc

    def stop(self):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()


def shows(rows, text):
    """The screen shows text on some row (a menu bar, a gutter or a frame may be around it)."""
    return any(text in r for r in rows)


def edit_and_save(path, keys):
    """Open path, type keys (Vim notation), :w; return (state, screen rows)."""
    s = Server(path)
    try:
        err = ctl_ok("keys", keys) or ctl_ok("keys", ":w<CR>")
        if err:
            raise Stop(err)
        st = ctl_json("state", "--text")
        rows = screen()
    finally:
        s.quit()
        s.stop()
    return st, rows


def _tmp_root():
    """~/tmp when the machine has one (the owner's machines keep temp files there, /tmp has a
    small quota), else the system's temp folder."""
    d = os.path.join(os.path.expanduser("~"), "tmp")
    return d if os.path.isdir(d) else None


def local(argv):
    global CTL
    CTL = ctl_command(argv)
    version = ""
    work = tempfile.mkdtemp(prefix="pv-mesh-", dir=_tmp_root())
    try:
        # -- the server is up, on a channel of its own; a file opened at a location ---------
        f = os.path.join(work, "loc.txt")
        with open(f, "wb") as fh:
            fh.write(b"line one\nline two\nline three\n")
        s = Server(f"{f}:2:6")
        try:
            hello = ctl_json("hello")
            check("starts", hello.get("pid") == SERVER_PID, json.dumps(hello))
            version = hello.get("version") or ""
            rows = screen()
            check("first frame", hello.get("frames", 0) >= 1 and shows(rows, "line one"),
                  f"frames {hello.get('frames')}, rows {rows[:3]}")
            st = ctl_json("state")
            check("open at line", st.get("cursor") == [2, 6], f"cursor {st.get('cursor')}")
            check("state", st.get("mode") == "normal" and st["buffer"]["lines"] == 3
                  and st["buffer"]["encoding"] == "utf-8" and st["buffer"]["eol"] == "LF"
                  and st["buffer"]["modified"] is False, json.dumps(st)[:400])
            # -- q ends it, the channel goes with it ----------------------------------------
            err = ctl_ok("keys", ":q<CR>")
            try:
                rc = s.p.wait(30)
            except subprocess.TimeoutExpired:
                rc = None
            rc2, _, err2 = ctl("hello")
            gone = rc2 == 2 and (WIN or not os.path.exists(s.address))
            check("q exits", not err and rc == 0 and gone,
                  f"{err} exit {rc}; hello after: rc {rc2} {err2}")
        finally:
            s.stop()

        # -- UTF-8 with CJK and emoji ------------------------------------------------------
        f = os.path.join(work, "cjk.txt")
        with open(f, "wb") as fh:
            fh.write("中文 text 😀\nsecond\n".encode("utf-8"))
        st, rows = edit_and_save(f, "A 好<Esc>")
        with open(f, "rb") as fh:
            got = fh.read()
        check("utf-8 cjk", got == "中文 text 😀 好\nsecond\n".encode("utf-8")
              and shows(rows, "中文 text 😀 好") and st["buffer"]["modified"] is False,
              f"bytes {got!r}; rows {rows[:3]}")

        # -- CRLF stays CRLF -----------------------------------------------------------------
        f = os.path.join(work, "crlf.txt")
        with open(f, "wb") as fh:
            fh.write(b"alpha\r\nbeta\r\n")
        st, _ = edit_and_save(f, "jx")
        with open(f, "rb") as fh:
            got = fh.read()
        check("crlf", got == b"alpha\r\neta\r\n" and st["buffer"]["eol"] == "CRLF",
              f"bytes {got!r}, eol {st['buffer']['eol']}")

        # -- GBK in, GBK out -----------------------------------------------------------------
        f = os.path.join(work, "gbk.txt")
        with open(f, "wb") as fh:
            fh.write("第一行\n".encode("gbk"))
        st, _ = edit_and_save(f, "A二<Esc>")
        with open(f, "rb") as fh:
            got = fh.read()
        check("gbk", got == "第一行二\n".encode("gbk") and st["buffer"]["encoding"] == "gbk",
              f"bytes {got!r}, encoding {st['buffer']['encoding']}")

        # -- UTF-16 LE with its BOM ----------------------------------------------------------
        f = os.path.join(work, "u16.txt")
        with open(f, "wb") as fh:
            fh.write(b"\xff\xfe" + "a\r\n".encode("utf-16-le"))
        st, _ = edit_and_save(f, "Ab<Esc>")
        with open(f, "rb") as fh:
            got = fh.read()
        check("utf-16 bom", got == b"\xff\xfe" + "ab\r\n".encode("utf-16-le")
              and st["buffer"]["bom"] is True, f"bytes {got!r}")
    except Stop as e:
        checks.setdefault("stopped", {"ok": False, "detail": str(e)[:500]})
    except Exception as e:                           # report it, as a check, in the one line
        checks["stopped"] = {"ok": False, "detail": f"{type(e).__name__}: {e}"[:500]}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    ok = bool(checks) and all(c["ok"] for c in checks.values())
    print(json.dumps({"ok": ok, "os": sys.platform, "version": version, "pid": SERVER_PID,
                      "seconds": round(time.monotonic() - T0, 1), "checks": checks},
                     ensure_ascii=True))         # ASCII: the same bytes in any console code page
    return 0 if ok else 1


# -- over ssh: ship this commit to each machine and run the local check there ------------------
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]


def remote(hosts, ref, keep=False):
    repo = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                          text=True, encoding="utf-8", check=True).stdout.strip()
    sha = subprocess.run(["git", "-C", repo, "rev-parse", ref], capture_output=True, text=True,
                         encoding="utf-8", check=True).stdout.strip()
    work = tempfile.mkdtemp(prefix="pv-mesh-", dir=_tmp_root())
    tar = os.path.join(work, f"py-vim-{sha[:12]}.tar")
    subprocess.run(["git", "-C", repo, "archive", "--format=tar", "-o", tar, sha], check=True)
    results, ok_all = [], True
    try:
        for host in hosts:
            d = f"tmp/py-vim-mesh/{sha[:12]}"
            r = _on_host(host, tar, d, sha, keep)
            print(json.dumps(r, ensure_ascii=True), flush=True)
            results.append(r)
            ok_all = ok_all and r.get("ok", False)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(json.dumps({"ok": ok_all, "commit": sha[:12],
                      "hosts": {r["host"]: r.get("ok", False) for r in results}},
                     ensure_ascii=True))
    return 0 if ok_all else 1


def _on_host(host, tar, d, sha, keep=False):
    def run(cmd, timeout=600):
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
    t0 = time.monotonic()
    prep = (f"mkdir -p {d} && rm -rf {d}/src {d}/tests {d}/release && "
            f"tar -xf {d}.tar -C {d} && echo {sha} > {d}/SOURCE_COMMIT && rm -f {d}.tar")
    up = run([*SSH, "-n", host, f"mkdir -p {shlex.quote(os.path.dirname(d))}"], timeout=60)
    if up.returncode == 0:
        up = run(["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", tar,
                  f"{host}:{d}.tar"])
    if up.returncode:
        return {"host": host, "ok": False, "stage": "copy", "detail": up.stderr.strip()[:500]}
    r = run([*SSH, "-n", host, prep])
    if r.returncode:
        return {"host": host, "ok": False, "stage": "unpack", "detail": r.stderr.strip()[:500]}
    # py-vim has no dependencies: the machine's own Python >= 3.14 runs it from src/, no
    # install and no network (a machine whose way to PyPI hangs still gets checked)
    go = (f'cd {d} && for p in python3.15 python3.14 python3; do '
          'command -v $p >/dev/null 2>&1 && $p -c "import sys; sys.exit(sys.version_info < (3, 14))" '
          '&& break; p=""; done; [ -n "$p" ] || { echo "no Python >= 3.14" >&2; exit 3; }; '
          'PYTHONPATH=src $p release/mesh_check.py $p -m py_vim')
    r = run([*SSH, "-n", host, go])
    if not keep:                                 # clean as we go: one tree per commit otherwise
        run([*SSH, "-n", host, f"rm -rf {d}; rmdir tmp/py-vim-mesh 2>/dev/null; true"], timeout=60)
    last = (r.stdout.strip().splitlines() or [""])[-1]
    try:
        got = json.loads(last)
    except ValueError:
        return {"host": host, "ok": False, "stage": "run",
                "detail": (r.stderr.strip() or last)[-500:]}
    got["host"] = host
    got["commit"] = sha[:12]
    got["wall"] = round(time.monotonic() - t0, 1)
    return got


def main():
    args = sys.argv[1:]
    hosts, ref, rest, keep = [], "HEAD", [], False
    while args:
        a = args.pop(0)
        if a == "--ssh" and args:
            hosts.append(args.pop(0))
        elif a == "--ref" and args:
            ref = args.pop(0)
        elif a == "--keep":
            keep = True
        else:
            rest.append(a)
    if hosts:
        return remote(hosts, ref, keep)
    return local(rest)


if __name__ == "__main__":
    sys.exit(main())
