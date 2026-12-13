"""What's new (interfaces v3 §8): the RM's lines for this release, shown once per new version.

- The text: `py_vim/whatsnew.toml` (package data), one plain table per version,
  `["20261213.1"]` with `en = ["…", …]` and optional `zh`, `ja`, `fr` (else en).
- Shown once: the version last shown is kept in the user's state file,
  `$XDG_STATE_HOME/py-vim/state.toml` (else `~/.local/state/py-vim/state.toml`),
  `%LOCALAPPDATA%\\py-vim\\state.toml` on Windows: `whatsnew_seen = "<version>"`;
  `whatsnew = false` there (the Options menu's item) turns the box off.
- Never for a checkout (`dev · sha`): only a release has lines to show.
- Checked after the first frame (asking git for a checkout's version costs a few ms); a broken
  or missing file only means no box, never a crash.
"""
from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

from py_vim.ui import i18n


def current_version() -> str:
    """The release this is ("20261213.1"), or "" for a checkout or an unknown build."""
    try:
        from py_vim import version
        v = version().split(" · ", 1)[0].strip()
    except Exception:                      # noqa: BLE001 - no version: no box
        return ""
    return "" if not v or v.startswith("dev") else v


def _notes() -> dict:
    try:
        from importlib.resources import files
        return tomllib.loads(files("py_vim").joinpath("whatsnew.toml").read_text(encoding="utf-8"))
    except Exception:                      # noqa: BLE001 - no notes: no box
        return {}


def to_show() -> str:
    """The version the Help menu's item shows: this release, or (a checkout, or a release
    without lines) the newest in the file. The box at start never uses this: see due()."""
    v = current_version()
    if v and items(v, "en"):
        return v
    return next(iter(_notes()), "")


def items(version: str, lang: str | None = None) -> list[str]:
    if not version:
        return []
    entry = _notes().get(version)
    if not isinstance(entry, dict):
        return []
    lines = entry.get(lang or i18n.lang()) or entry.get("en") or []
    return [str(x) for x in lines if isinstance(x, str)]


def state_path(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    if sys.platform == "win32" and env.get("LOCALAPPDATA"):
        return Path(env["LOCALAPPDATA"]) / "py-vim" / "state.toml"
    base = env.get("XDG_STATE_HOME") or str(Path(env.get("HOME") or Path.home()) / ".local" / "state")
    return Path(base) / "py-vim" / "state.toml"


def load_state(env: dict | None = None) -> dict:
    try:
        return tomllib.loads(state_path(env).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return {}


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int | float):
        return repr(v)
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"'


def save_state(state: dict, env: dict | None = None) -> bool:
    """Write the state file (flat keys only), atomically; False when it could not be written."""
    p = state_path(env)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".toml.tmp")
        tmp.write_text("".join(f"{k} = {_toml_value(v)}\n" for k, v in sorted(state.items())
                               if isinstance(v, str | int | float | bool)), encoding="utf-8")
        os.replace(tmp, p)
        return True
    except OSError:
        return False


def enabled(env: dict | None = None) -> bool:
    return load_state(env).get("whatsnew", True) is not False


def set_enabled(on: bool, env: dict | None = None) -> None:
    st = load_state(env)
    st["whatsnew"] = bool(on)
    save_state(st, env)


def due(version: str | None = None, env: dict | None = None) -> bool:
    """Show the box now? A release with lines, not shown before, not turned off."""
    v = current_version() if version is None else version
    if not v or not items(v, "en"):
        return False
    st = load_state(env)
    return st.get("whatsnew", True) is not False and st.get("whatsnew_seen") != v


def mark_seen(version: str, env: dict | None = None) -> None:
    st = load_state(env)
    st["whatsnew_seen"] = version
    save_state(st, env)
