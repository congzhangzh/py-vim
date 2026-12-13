"""Load and save files, written back as they were. Owner: comp-io (interfaces.v1.md §5, FROZEN:
`load(path) -> Buffer`, `save(buffer, path=None)`).

Reading (`decode`), as Vim's 'fileencodings' = "ucs-bom,utf-8,default,latin1" with the default
of a Chinese system:
  1. a byte-order mark: UTF-32 LE/BE, UTF-8, UTF-16 LE/BE (``bom=True``);
  2. UTF-16 without a mark, when every other byte is NUL (Windows tools write such files);
  3. UTF-8;  4. GBK, then GB18030;  5. Latin-1, which takes any bytes.
  A candidate wins only if it decodes strictly AND encodes back to the very same bytes, so a
  save of an unchanged buffer is the file byte for byte (the BOM and the EOL included).
The end of line, as Vim's 'fileformats' = "unix,dos": CRLF when every line ends in CR LF,
otherwise LF, and a lone CR stays in the text (shown as ^M), so mixed files survive a save.

Writing (`save`): atomic, a temp file beside the target, fsync, rename over it, fsync the
folder. The file's mode, owner (when allowed) and, on Windows, its attributes are kept. A
symlink is written through (the link stays a link); a file with other hard links is written in
place (a rename would split the links), as is one in a folder we may not create files in.
A character the file's encoding cannot hold stops the save (E513), never a lossy write.

Two differences from Vim, on purpose (docs/differences.md): an empty buffer saves as an empty
file (Vim writes one newline if the buffer once had a line), and a new file is LF on every OS.
"""
from __future__ import annotations

import codecs
import os
import stat
import sys
import threading
from dataclasses import dataclass

WIN = sys.platform == "win32"

_BOMS = (                                       # longest first: UTF-32 LE starts like UTF-16 LE
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)
_BOM_OF = {name: bom for bom, name in _BOMS}
FALLBACKS = ("utf-8", "gbk", "gb18030", "latin-1")


class SaveError(OSError):
    """A save that did not happen; ``code`` is Vim's E-number, the text Vim's wording."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(f"{code}: {text}")
        self.code, self.text = code, text


@dataclass(frozen=True, slots=True)
class Decoded:
    lines: list[str]
    encoding: str
    bom: bool
    eol: str


@dataclass(frozen=True, slots=True)
class Stamp:
    """What a file looked like on disk: Follow compares it with a later stat."""
    mtime_ns: int
    size: int
    ino: int

    @classmethod
    def of(cls, st: os.stat_result) -> "Stamp":
        return cls(st.st_mtime_ns, st.st_size, st.st_ino)


# -- bytes <-> lines ----------------------------------------------------------------------------
def _utf16_guess(data: bytes) -> str | None:
    """UTF-16 without a BOM: in the first 4 KB, NUL in nearly every odd (LE) or even (BE) byte
    and almost never in the other. Plain text with a stray NUL does not pass."""
    head = data[:4096]
    pairs = len(head) // 2
    if pairs < 2 or len(data) % 2:
        return None
    even = sum(1 for i in range(0, 2 * pairs, 2) if head[i] == 0)
    odd = sum(1 for i in range(1, 2 * pairs, 2) if head[i] == 0)
    if odd >= 0.7 * pairs and even <= 0.05 * pairs:
        return "utf-16-le"
    if even >= 0.7 * pairs and odd <= 0.05 * pairs:
        return "utf-16-be"
    return None


def _try(data: bytes, encoding: str) -> str | None:
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        return None
    try:
        if text.encode(encoding) != data:        # e.g. GBK's few one-way mappings
            return None
    except UnicodeEncodeError:
        return None
    return text


def split_lines(text: str) -> tuple[list[str], str]:
    """Text -> (lines, eol). CRLF only when every newline is CR LF; a final newline ends the
    last line rather than starting an empty one."""
    if "\n" not in text:
        return [text], "\n"
    n = text.count("\n")
    eol = "\r\n" if text.count("\r\n") == n else "\n"
    lines = text.split(eol)
    if lines[-1] == "":
        lines.pop()
    return lines or [""], eol


def decode(data: bytes) -> Decoded:
    """File bytes -> lines, encoding, BOM and EOL (see the module's docstring)."""
    for bom, enc in _BOMS:
        if data.startswith(bom):
            text = _try(data[len(bom):], enc)
            if text is not None:
                lines, eol = split_lines(text)
                return Decoded(lines, enc, True, eol)
    guess = _utf16_guess(data)
    candidates = ((guess,) if guess else ()) + FALLBACKS
    for enc in candidates:
        text = _try(data, enc)
        if text is not None:
            lines, eol = split_lines(text)
            return Decoded(lines, enc, False, eol)
    raise AssertionError("latin-1 takes any bytes")   # pragma: no cover


def encode(lines: list[str], encoding: str = "utf-8", bom: bool = False,
           eol: str = "\n") -> bytes:
    """Lines -> file bytes: each line ends in eol; an empty buffer is an empty file. Raises
    SaveError E513 naming the first line with a character the encoding cannot hold."""
    if lines == [""]:
        body = b""
    else:
        try:
            body = (eol.join(lines) + eol).encode(encoding)
        except UnicodeEncodeError:
            for i, line in enumerate(lines):
                try:
                    line.encode(encoding)
                except UnicodeEncodeError as e:
                    ch = line[e.start]
                    raise SaveError("E513", f"write error, conversion failed in line {i + 1} "
                                    f"({ch!r} U+{ord(ch):04X} is not in {encoding})") from None
            raise
    if bom:
        b = _BOM_OF.get(_canon(encoding))
        if b is not None:
            body = b + body
    return body


def _canon(encoding: str) -> str:
    return codecs.lookup(encoding).name.replace("_", "-")


# -- the engine's Buffer ------------------------------------------------------------------------
def _make_buffer(lines: list[str], **fields):
    """The engine's Buffer when it is there, else io's stand-in (same constructor)."""
    try:
        from py_vim.core.buffer import Buffer
    except ImportError:
        from py_vim.io._minibuf import Buffer
    return Buffer(lines, **fields)


def load(path: str):
    """Read a file into a Buffer. A path that does not exist gives an empty, new buffer with
    that path (as `vim newfile`); a folder raises IsADirectoryError."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return _make_buffer([""], path=path)
    d = decode(data)
    _opened[os.path.realpath(path)] = list(d.lines)    # the gutter's "as opened" (strings shared)
    return _make_buffer(d.lines, path=path, encoding=d.encoding, bom=d.bom, eol=d.eol)


_opened: dict[str, list[str]] = {}


def opened(path: str) -> list[str] | None:
    """The lines load() read from path last (None if it never loaded it)."""
    return _opened.get(os.path.realpath(path))


# -- saving -------------------------------------------------------------------------------------
_umask: int | None = None
_umask_lock = threading.Lock()


def umask() -> int:
    """The process's umask, read without changing it where the OS allows (Linux)."""
    global _umask
    if _umask is None:
        try:
            with open("/proc/self/status", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("Umask:"):
                        _umask = int(line.split()[1], 8)
                        break
        except OSError:
            pass
        if _umask is None:
            with _umask_lock:
                old = os.umask(0o022)
                os.umask(old)
                _umask = old
    return _umask


def _fsync_dir(d: str) -> None:
    if WIN:
        return                                   # no folder handles to fsync on Windows
    try:
        fd = os.open(d, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_fd(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]
    os.fsync(fd)


def _in_place(real: str, data: bytes) -> None:
    fd = os.open(real, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0),
                 0o666)
    try:
        _write_fd(fd, data)
    finally:
        os.close(fd)


def _atomic(real: str, data: bytes, st: os.stat_result | None) -> None:
    d = os.path.dirname(real) or "."
    base = os.path.basename(real)
    tmp = None
    for n in range(100):
        cand = os.path.join(d, f".{base}.{os.getpid()}.{n}.pvtmp")
        try:
            fd = os.open(cand, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_BINARY", 0), 0o600)
        except FileExistsError:
            continue
        tmp = cand
        break
    else:
        raise SaveError("E212", f"can't open file for writing: {real}")
    try:
        try:
            _write_fd(fd, data)
        finally:
            os.close(fd)
        mode = stat.S_IMODE(st.st_mode) if st is not None else 0o666 & ~umask()
        os.chmod(tmp, mode)
        if st is not None and not WIN:
            try:
                os.chown(tmp, st.st_uid, st.st_gid)
            except OSError:
                pass                             # not ours to give away: the file becomes ours
        attrs = _win_attrs(real) if WIN and st is not None else None
        if attrs:
            _win_set_attrs(real, 0x80)           # FILE_ATTRIBUTE_NORMAL: let the rename through
        os.replace(tmp, real)
        tmp = None
        if attrs:
            _win_set_attrs(real, attrs)
        _fsync_dir(d)
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


_written: dict[str, Stamp] = {}                 # realpath -> the stamp our last write left


def written(path: str) -> Stamp | None:
    """What our own last write to path left on disk (Follow: our save is no outside change)."""
    return _written.get(os.path.realpath(path))


def stamp(path: str) -> Stamp | None:
    """The file's stamp now, None when it is not there."""
    try:
        return Stamp.of(os.stat(path))
    except OSError:
        return None


def write_file(path: str, data: bytes, *, force: bool = False) -> Stamp:
    """Write bytes to path the way save() does; returns what the file looks like now."""
    real = os.path.realpath(path)
    try:
        st: os.stat_result | None = os.stat(real)
    except FileNotFoundError:
        st = None
    if st is not None and stat.S_ISDIR(st.st_mode):
        raise SaveError("E502", f'"{path}" is a directory')
    if st is not None and not force and not os.access(real, os.W_OK):
        raise SaveError("E505", f'"{path}" is read-only (add ! to override)')
    if st is not None and st.st_nlink > 1:
        _in_place(real, data)
    else:
        try:
            _atomic(real, data, st)
        except PermissionError:
            if st is None:
                raise
            _in_place(real, data)                # a folder we may not create files in
    st_after = Stamp.of(os.stat(real))
    _written[real] = st_after
    return st_after


def save(buffer, path: str | None = None, *, force: bool = False) -> Stamp:
    """Write the buffer to path (default: its own) in its encoding, BOM and EOL; atomic.
    After a save to its own path the buffer is unmodified; a buffer with no path takes this
    one (as Vim's `:w name` on a no-name buffer)."""
    target = path or buffer.path
    if not target:
        raise SaveError("E32", "No file name")
    data = encode(buffer.lines, buffer.encoding, buffer.bom, buffer.eol)
    stamp = write_file(target, data, force=force)
    if buffer.path is None:
        buffer.path = target
    if os.path.realpath(target) == os.path.realpath(buffer.path):
        buffer.modified = False
    return stamp


# -- Windows file attributes (hidden, system, archive...) ---------------------------------------
def _win_attrs(path: str) -> int:
    import ctypes
    f = ctypes.windll.kernel32.GetFileAttributesW
    f.restype = ctypes.c_uint32
    a = f(ctypes.c_wchar_p(path))
    return 0 if a == 0xFFFFFFFF else a & 0x2F27   # RO HIDDEN SYSTEM ARCHIVE NORMAL NOT_INDEXED...


def _win_set_attrs(path: str, attrs: int) -> None:
    import ctypes
    ctypes.windll.kernel32.SetFileAttributesW(ctypes.c_wchar_p(path), ctypes.c_uint32(attrs))
