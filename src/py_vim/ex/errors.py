"""The ex area's errors: Vim's E-numbers, shown by the engine as an error message."""
from __future__ import annotations


class ExError(Exception):
    """An ex command failed, as Vim would say it: ``ExError(492, "Not an editor command: foo")``.

    ``str(e)`` is the message Vim shows (``"E492: Not an editor command: foo"``).
    """

    def __init__(self, code: int, text: str):
        super().__init__(code, text)
        self.code = code
        self.text = text

    def __str__(self) -> str:
        return f"E{self.code}: {self.text}"
