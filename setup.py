"""The build stamp for installs straight from git (`uv tool install git+ssh://...py-vim[@tag]`):
when the source tree is a git checkout and release.yml has not written src/py_vim/_build.py,
write it into the built package from git, so `py-vim --version` says `<tag> · <commit>` (or
`dev · <commit>`) from a git install too. release.yml writes the file itself for its builds."""
import subprocess
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parent


def _git(*args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


class StampedBuild(build_py):
    def run(self):
        super().run()
        if (ROOT / "src" / "py_vim" / "_build.py").exists() or not (ROOT / ".git").exists():
            return
        sha = _git("rev-parse", "HEAD")
        if not sha:
            return
        dirty = bool(_git("status", "--porcelain", "--untracked-files=no"))
        tag = "" if dirty else _git("describe", "--tags", "--exact-match", "HEAD")
        out = Path(self.build_lib) / "py_vim" / "_build.py"
        out.write_text(f'COMMIT = "{sha}"\nVERSION = "{tag}"\n', encoding="utf-8")


setup(cmdclass={"build_py": StampedBuild})
