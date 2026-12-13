"""py-vim-ctl: drive a running py-vim through its IPC channel (`py-vim --ipc`), as `pys capture` /
`pys send` drive a window: read the screen as text, the state, the timings; send keys.
Owner: comp-io. From py-htop's src/py_htop/ctl.py @ 133933a, keys in Vim's notation.

    py-vim-ctl screen                   the screen as text
    py-vim-ctl state [--text] [--changes] | timings | hello
                                        JSON (--text: the buffer's lines, --changes: the gutter's)
    py-vim-ctl keys 'ciwnew<Esc>' ':w<CR>'           Vim key notation; the arguments are joined
    py-vim-ctl type 'a <b> c'           literal text, each character a key (no notation)
    py-vim-ctl act file.save            a named action (the menus' list)
    py-vim-ctl resize 100x30
    py-vim-ctl headless 80x24 [file[:line[:col]]] [--seconds N]
                                        run a py-vim with no terminal, served on its channel
    py-vim-ctl list                     this user's channels, the newest first
It talks to the newest py-vim of this user unless --pid or --address says which.
Exit: 0 done, 1 the app answered with an error, 2 no channel / bad use.
"""
from __future__ import annotations

import argparse
import json
import sys


def _out(obj) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=1, default=str) + "\n")


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):              # CJK text on any console code page
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:] if argv is None else list(argv)
    if args[:1] == ["headless"]:                    # the server side, from any install form
        from py_vim.ipc.__main__ import main as headless
        rest = args[1:]
        size = [rest.pop(0)] if rest and "x" in rest[0] and rest[0][:1].isdigit() else []
        return headless(["--headless", *size, *rest] if size else rest)
    ap = argparse.ArgumentParser(prog="py-vim-ctl", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pid", type=int, help="the py-vim with this pid")
    ap.add_argument("--address", help="a socket path or pipe name")
    ap.add_argument("--timeout", type=float, default=15.0)
    ap.add_argument("--text", action="store_true", help="state: the buffer's lines too")
    ap.add_argument("--changes", action="store_true", help="state: the gutter's changes too")
    ap.add_argument("cmd", choices=["screen", "state", "timings", "hello", "keys", "type", "act",
                                    "resize", "list"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args(args)
    from py_vim import ipc
    if a.cmd == "list":
        for c in ipc.channels():
            print(f"{c.pid}\t{c.started:.0f}\t{c.address}")
        return 0
    if a.cmd == "keys":
        if not a.args:
            print("py-vim-ctl: keys needs Vim key notation, e.g. 'ihello<Esc>'", file=sys.stderr)
            return 2
        req: dict = {"cmd": "keys", "keys": "".join(a.args)}
    elif a.cmd == "type":
        req = {"cmd": "keys", "text": " ".join(a.args)}
    elif a.cmd == "act":
        if not a.args:
            print("py-vim-ctl: act NAME (e.g. file.save)", file=sys.stderr)
            return 2
        req = {"cmd": "act", "name": a.args[0]}
    elif a.cmd == "resize":
        try:
            cols, rows = (int(v) for v in a.args[0].lower().split("x"))
        except (IndexError, ValueError):
            print("py-vim-ctl: resize COLSxROWS", file=sys.stderr)
            return 2
        req = {"cmd": "resize", "cols": cols, "rows": rows}
    elif a.cmd == "state":
        req = {"cmd": "state"}
        if a.text:
            req["text"] = True
        if a.changes:
            req["changes"] = True
    else:
        req = {"cmd": a.cmd}
    if a.address:
        addresses = [a.address]
    else:
        chans = ipc.channels()
        if a.pid is not None:
            chans = [c for c in chans if c.pid == a.pid]
        if not chans:
            who = f"with pid {a.pid}" if a.pid is not None else "of this user"
            print(f"py-vim-ctl: no py-vim --ipc running {who}", file=sys.stderr)
            return 2
        addresses = [c.address for c in chans]
    got, err = None, None
    for address in addresses:                       # a pid reused by another process: next one
        try:
            with ipc.Client(address, timeout=a.timeout) as c:
                got = c.request(req)
            break
        except ConnectionRefusedError as e:
            err = f"{address}: {e}"
        except OSError as e:
            print(f"py-vim-ctl: {address}: {e}", file=sys.stderr)
            return 2
    if got is None:
        print(f"py-vim-ctl: {err}", file=sys.stderr)
        return 2
    if "error" in got:
        print(f"py-vim-ctl: {got['error']}", file=sys.stderr)
        return 1
    if a.cmd == "screen":
        sys.stdout.write("\n".join(got.get("rows", [])) + "\n")
    elif a.cmd in ("keys", "type", "act", "resize"):
        pass
    else:
        _out(got)
    return 0


if __name__ == "__main__":
    sys.exit(main())
