"""`python -m py_vim.ipc --headless 80x24 [file[:line[:col]]] [--seconds N]`: a py-vim with no
terminal, driven only through its IPC channel (py-vim-ctl). For the mesh over ssh and the
tests; the interactive `py-vim --ipc` serves the same channel from the real loop.
From py-htop's src/py_htop/ipc/__main__.py @ 133933a."""
from __future__ import annotations

import argparse
import os
import sys
import time


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m py_vim.ipc")
    ap.add_argument("--headless", metavar="COLSxROWS", default="80x24")
    ap.add_argument("--seconds", type=float, default=None, help="stop after this long")
    ap.add_argument("file", nargs="?")
    a = ap.parse_args(argv)
    from py_vim import ipc
    from py_vim.ipc.headless import make_app
    cols, rows = (int(v) for v in a.headless.lower().split("x"))
    app = make_app(cols, rows, a.file)
    with ipc.serve(app) as server:
        # its own pid: on Windows a venv's python.exe is a launcher, the pid a parent sees is not it
        print(f"py-vim ipc {os.getpid()} {server.address}", flush=True)
        until = time.monotonic() + a.seconds if a.seconds else None
        ipc.run_headless(app, server, until=until)
    return 0


if __name__ == "__main__":
    sys.exit(main())
