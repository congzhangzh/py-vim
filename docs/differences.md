# Where py-vim differs from Vim on purpose

One row per difference; a test that depends on one says so. Anything not listed here that differs
from real Vim is a bug (the oracle, tests/oracle/, measures it).

| Area | Vim does | py-vim does | Why | Since |
|---|---|---|---|---|
| io: save | A buffer of one empty line that was read from a file of one newline writes that newline back; an empty file stays empty | An empty buffer (`[""]`) always saves as an empty file (0 bytes) | The Buffer has no "no lines" state apart from `[""]`; empty files (`__init__.py`) are far more common than files of exactly one newline. tests/test_io_files.py | batch io-1 |
| io: new file EOL | A new file's 'fileformat' is the first of 'fileformats': `dos` on Windows, `unix` elsewhere | LF on every OS | The same file on five targets; git and agents expect LF. An existing file keeps its own EOL everywhere | batch io-1 |
| io: GBK | Reads GBK through 'fileencodings' only on a system whose locale is Chinese (`default` = cp936) | Tries GBK, then GB18030, after UTF-8 on every system, before Latin-1 | The owner's files are Chinese, on machines in any locale; a candidate wins only if it writes back byte for byte | batch io-1 |
