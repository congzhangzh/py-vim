#!/usr/bin/env python3
"""Smoke-test an installed py-vim (the release's wheel, not the checkout), on Linux, macOS and
Windows alike, with no terminal: the version and the help; once the editor runs, one headless
edit through the real command (comp-io adds it with --ipc / --screen).

Usage: release/smoke.py [py-vim command...]   (default: py-vim from PATH)
Exit 0 = ok, 1 = failed. Adapted from py-htop's release/smoke.py @ 133933a.
"""
import os, shutil, subprocess, sys

exe = shutil.which(sys.argv[1] if len(sys.argv) > 1 else "py-vim")
if not exe:
    sys.exit(f"smoke: no {sys.argv[1] if len(sys.argv) > 1 else 'py-vim'} found")
cmd = [exe, *sys.argv[2:]]
env = dict(os.environ, PYTHONUTF8="1", PY_VIM_LANG="en")


def run(*args: str, exe_cmd: list[str] | None = None) -> str:
    r = subprocess.run([*(exe_cmd or cmd), *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=60)
    if r.returncode:
        sys.exit(f"smoke: {' '.join(args)} exited {r.returncode}: {r.stderr.strip()[-500:]}")
    return r.stdout


v = run("--version")
assert v.startswith("py-vim "), v
assert "usage: py-vim" in run("--help")
if len(cmd) == 1:  # an installed tool or a bundle: the short command sits beside py-vim
    short = shutil.which("pvim", path=os.path.dirname(exe))
    assert short, f"smoke: pvim is missing beside {exe}"
    assert run("--version", exe_cmd=[short]) == v
    ctl = shutil.which("py-vim-ctl", path=os.path.dirname(exe))
    assert ctl, f"smoke: py-vim-ctl is missing beside {exe}"
print(f"smoke ok: {v.strip()}")
