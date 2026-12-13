# py-vim

A Vim you can `uvx` anywhere, the same on Linux, macOS and Windows (x64 and ARM), built for a day
with AI agents: it follows files that agents change, shows what they changed, and opens the
`file:line` they print.

**Status: being built** (the Linux phase). Nothing to install yet.

How "behaves like Vim" is measured: `release/vim_oracle.py` types each test's keys into real Vim
and records the result; `tests/test_oracle.py` holds py-vim to it.

MIT licence.
