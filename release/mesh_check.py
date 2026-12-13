#!/usr/bin/env python3
"""The integrated check for "ready to test": a real py-vim, headless, driven only through its IPC
channel by py-vim-ctl, on this machine or on every machine named, over ssh. On Linux, macOS and
Windows alike; any Python 3 runs it (it imports no py_vim). Owner: comp-io. The shape is
py-htop's release/mesh_check.py @ 133933a (one JSON line of checks, exit 0/1).

Usage:
  release/mesh_check.py [py-vim command...]      this machine (default: py-vim from PATH)
      e.g. `python -m py_vim`, `.venv/bin/py-vim`, `bundle/bin/py-vim`; the py-vim-ctl beside
      it (or `-m py_vim.ctl`) runs the server (`py-vim-ctl headless`) and every check.
  release/mesh_check.py --ssh USER@HOST [--ssh ...] [--ref HEAD] [--keep]
      each machine (Linux, macOS, Windows: any OpenSSH, any login shell): this checkout's
      commit (`git archive`, scp'd to the home folder) unpacked in ~/tmp/py-vim-mesh/<sha> there
      (SOURCE_COMMIT beside it), then this script run there by the machine's own Python >= 3.14
      with PYTHONPATH=src (py-vim has no dependencies: no install, no network). The remote side
      gets no shell syntax: `<python> -V` probes, then one Python script on ssh's stdin unpacks,
      runs and cleans up. The tree is removed after the run unless --keep.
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
  follow        an agent rewrites the open file: the clean buffer reloads, unmodified
  gutter        the state's changes mark the changed and the added line
  banner take   a modified buffer gets the banner; follow.take loads the disk's version
  swap recover  unsaved work is in a swap file; after a hard kill, a new py-vim on the
                file finds it, swap.recover + :w puts it in the file, no swap left
Output: JSON lines of one shape, {"host", "ok", "os", "version", "commit", "seconds",
"checks": {name: {"ok", "detail"}}}: host "local" here; with --ssh one line per machine (a
machine that fails before its checks has one check named after the stage: python, copy,
unpack, run), then host "all", whose checks are the machines.
Exit 0 = every check passed (on every machine), 1 = not.
"""
import json
import os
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

    def __init__(self, arg, env=None):
        global SERVER_PID
        self.p = subprocess.Popen([*CTL, "headless", "80x24", arg, "--seconds", "300"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  encoding="utf-8", errors="replace", env=env or ENV)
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

    def crash(self):
        """End the editor at once, as a crash would: its own pid (on Windows a venv's
        launcher is not the editor), no clean exit, no swap removed."""
        import signal
        try:
            os.kill(SERVER_PID, signal.SIGTERM if WIN else signal.SIGKILL)
        except OSError:
            pass
        try:
            self.p.wait(30)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


def agent_write(path, data):
    """Write as an agent does: a new file renamed over the old one."""
    tmp = path + ".agent"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def wait_state(pred, seconds=10, **flags):
    args = ["state"] + [f"--{k}" for k, v in flags.items() if v]
    end = time.monotonic() + seconds
    st = ctl_json(*args)
    while not pred(st) and time.monotonic() < end:
        time.sleep(0.2)
        st = ctl_json(*args)
    return st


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

        # -- follow the disk, the gutter, the banner ------------------------------------------
        f = os.path.join(work, "follow.txt")
        with open(f, "wb") as fh:
            fh.write(b"a\nb\n")
        s = Server(f)
        try:
            time.sleep(0.5)                          # the follower's first sight
            agent_write(f, b"a\nB\nc\n")
            st = wait_state(lambda x: x.get("text") == ["a", "B", "c"], text=True, changes=True)
            check("follow", st.get("text") == ["a", "B", "c"]
                  and st["buffer"]["modified"] is False, f"text {st.get('text')}")
            check("gutter", st.get("changes") == [[1, 1, "change"], [2, 2, "add"]],
                  f"changes {st.get('changes')}")
            ctl_ok("keys", "ggAx<Esc>")
            agent_write(f, b"theirs\n")
            st = wait_state(lambda x: x.get("banner") is not None)
            err = ctl_ok("act", "follow.take")
            st2 = ctl_json("state", "--text")
            check("banner take", st.get("banner") is not None and not err
                  and st2.get("text") == ["theirs"] and st2["buffer"]["modified"] is False,
                  f"banner {st.get('banner')}; {err}; text {st2.get('text')}")
        finally:
            s.quit()
            s.stop()

        # -- a crash never loses work: the swap file, recovered --------------------------------
        f = os.path.join(work, "swap.txt")
        with open(f, "wb") as fh:
            fh.write(b"kept\n")
        env = dict(ENV, PY_VIM_STATE_DIR=os.path.join(work, "state"))
        s = Server(f, env)
        swapdir = os.path.join(work, "state", "swap")
        try:
            ctl_ok("keys", "olost work<Esc>")
            end = time.monotonic() + 15
            while time.monotonic() < end and not (os.path.isdir(swapdir) and os.listdir(swapdir)):
                time.sleep(0.25)
            had = os.listdir(swapdir) if os.path.isdir(swapdir) else []
            s.crash()
        finally:
            s.stop()
        s = Server(f, env)
        try:
            st = wait_state(lambda x: x.get("swap_found") is not None, seconds=5)
            err = ctl_ok("act", "swap.recover") or ctl_ok("keys", ":w<CR>")
            time.sleep(0.3)
            with open(f, "rb") as fh:
                got = fh.read()
        finally:
            s.quit()
            s.stop()
        left = os.listdir(swapdir) if os.path.isdir(swapdir) else []
        check("swap recover", bool(had) and st.get("swap_found") is not None and not err
              and got == b"kept\nlost work\n" and not left,
              f"swap {had}; found {st.get('swap_found')}; {err}; bytes {got!r}; left {left}")
    except Stop as e:
        checks.setdefault("stopped", {"ok": False, "detail": str(e)[:500]})
    except Exception as e:                           # report it, as a check, in the one line
        checks["stopped"] = {"ok": False, "detail": f"{type(e).__name__}: {e}"[:500]}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    ok = bool(checks) and all(c["ok"] for c in checks.values())
    emit(record("local", ok, sys.platform, version, _commit(), time.monotonic() - T0, checks))
    return 0 if ok else 1


# -- one shape for every line --------------------------------------------------------------------
def record(host, ok, os_, version, commit, seconds, checks_):
    """Every line this script prints, local, per machine or the summary, has these keys, so a
    reader parses them all alike; `checks` maps a name to {"ok", "detail"} (in the summary a
    machine's name to its result)."""
    return {"host": host, "ok": bool(ok), "os": os_ or "", "version": version or "",
            "commit": commit or "", "seconds": round(seconds, 1), "checks": checks_}


def emit(rec):
    print(json.dumps(rec, ensure_ascii=True), flush=True)   # ASCII: any console code page


def _commit():
    """The commit this tree is: SOURCE_COMMIT when shipped by --ssh, else git's HEAD."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(here, "SOURCE_COMMIT"), encoding="utf-8") as f:
            return f.read().strip()[:12]
    except OSError:
        pass
    try:
        r = subprocess.run(["git", "-C", here, "rev-parse", "--short=12", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


# -- over ssh: ship this commit to each machine and run the local check there ------------------
# Any machine with OpenSSH: Linux and macOS (sh), Windows (PowerShell or cmd). The remote side is
# never given shell syntax: plain commands (`<python> -V`, scp) and one Python script on ssh's
# stdin (`<python> -`) that unpacks, runs, and cleans up. No shell quoting, no `&&`.
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
PYTHONS = (["python3.15"], ["python3.14"], ["python3"], ["python"], ["py", "-3"])

REMOTE = """
import json, os, shutil, subprocess, sys, tarfile
SHA, NAME, KEEP = {sha!r}, {name!r}, {keep!r}
home = os.path.expanduser("~")
root = os.path.join(home, "tmp", "py-vim-mesh")
d = os.path.join(root, SHA[:12])
tar = os.path.join(home, NAME)
try:
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    with tarfile.open(tar) as t:
        t.extractall(d, filter="data")
    os.remove(tar)
    with open(os.path.join(d, "SOURCE_COMMIT"), "w", encoding="utf-8") as f:
        f.write(SHA + "\\n")
except Exception as e:
    print("MESH-UNPACK " + json.dumps(type(e).__name__ + ": " + str(e)))
    sys.exit(3)
env = dict(os.environ, PYTHONPATH=os.path.join(d, "src"), PYTHONUTF8="1")
try:
    r = subprocess.run([sys.executable, os.path.join("release", "mesh_check.py"),
                        sys.executable, "-m", "py_vim"], cwd=d, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=900)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr[-2000:])
    code = r.returncode
except subprocess.TimeoutExpired:
    print("MESH-RUN " + json.dumps("no result in 900 s"))
    code = 4
finally:
    if not KEEP:
        shutil.rmtree(d, ignore_errors=True)
        try:
            os.rmdir(root)
        except OSError:
            pass
sys.exit(code)
"""


def _run(cmd, timeout=600, stdin=None):
    try:
        return subprocess.run(cmd, input=stdin, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out after {timeout} s")


def find_python(host):
    """The first Python >= 3.14 that really answers on host (a name can be a broken shim)."""
    import re
    tried = []
    for cand in PYTHONS:
        r = _run([*SSH, "-n", host, *cand, "-V"], timeout=60)
        if r.returncode == 255:                    # ssh itself failed: the machine is not there
            return None, r.stderr.strip()
        m = re.search(r"Python (\d+)\.(\d+)", r.stdout + r.stderr)
        if m and (int(m.group(1)), int(m.group(2))) >= (3, 14):
            return cand, ""
        tried.append(f"{' '.join(cand)}: {(r.stdout + r.stderr).strip()[:60]}")
    return None, "no Python >= 3.14: " + "; ".join(tried)


def remote(hosts, ref, keep=False):
    repo = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                          text=True, encoding="utf-8", check=True).stdout.strip()
    sha = subprocess.run(["git", "-C", repo, "rev-parse", ref], capture_output=True, text=True,
                         encoding="utf-8", check=True).stdout.strip()
    work = tempfile.mkdtemp(prefix="pv-mesh-", dir=_tmp_root())
    name = f"py-vim-mesh-{sha[:12]}.tar"
    tar = os.path.join(work, name)
    subprocess.run(["git", "-C", repo, "archive", "--format=tar", "-o", tar, sha], check=True)
    results = []
    try:
        for host in hosts:
            r = _on_host(host, tar, name, sha, keep)
            emit(r)
            results.append(r)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    ok_all = bool(results) and all(r["ok"] for r in results)
    summary = {r["host"]: {"ok": r["ok"], "detail": f"{r['os']} {r['seconds']} s: " + ", ".join(
        k for k, v in r["checks"].items() if not v["ok"]) if not r["ok"] else
        f"{r['os']} {r['seconds']} s: {len(r['checks'])} checks"} for r in results}
    emit(record("all", ok_all, "", "", sha[:12], time.monotonic() - T0, summary))
    return 0 if ok_all else 1


def _on_host(host, tar, name, sha, keep=False):
    t0 = time.monotonic()

    def fail(stage, detail):
        return record(host, False, "", "", sha[:12], time.monotonic() - t0,
                      {stage: {"ok": False, "detail": str(detail).strip()[-500:]}})
    py, why = find_python(host)
    if py is None:
        return fail("python", why)
    up = _run(["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", tar,
               f"{host}:{name}"])                 # scp's relative path: the user's home, any OS
    if up.returncode:
        return fail("copy", up.stderr)
    script = REMOTE.format(sha=sha, name=name, keep=keep)
    r = _run([*SSH, host, *py, "-"], timeout=1000, stdin=script)
    lines = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    for ln in lines:
        if ln.startswith("MESH-UNPACK "):
            return fail("unpack", json.loads(ln[12:]))
        if ln.startswith("MESH-RUN "):
            return fail("run", json.loads(ln[9:]))
    try:
        got = json.loads(lines[-1])
    except (IndexError, ValueError):
        return fail("run", r.stderr.strip() or (lines[-1] if lines else "no output"))
    got["host"] = host
    got["seconds"] = round(time.monotonic() - t0, 1)   # the whole round: probe, copy, run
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
