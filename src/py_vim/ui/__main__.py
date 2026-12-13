"""`python -m py_vim.ui [options] [file ...]`: the UI, until main() calls ui.app.run (the RM's)."""
import sys

from py_vim.ui.app import run

sys.exit(run())
