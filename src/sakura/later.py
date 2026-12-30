"""Patterns that are built when they are first used. There are hundreds for spoken sentences, and building them took nearly half of every start."""

import re
from typing import Any


class Pattern:
    """Stands for `re.compile(text, flags)`, for its methods and attributes. `re.sub(pattern, ...)` does not take it: use `pattern.sub(...)`."""

    __slots__ = ("_flags", "_made", "_text")

    def __init__(self, text: str, flags: int = 0):
        self._text, self._flags, self._made = text, flags, None

    def __getattr__(self, name: str) -> Any:
        if self._made is None:
            self._made = re.compile(self._text, self._flags)
        return getattr(self._made, name)
