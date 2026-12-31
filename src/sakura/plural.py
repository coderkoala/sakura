"""One day, two days. It said "7 day(s)", which nobody writes and which sounds silly read aloud."""

import re
from typing import Any


def many(number: Any, one: str) -> str:
    """The number with its word in the right form."""
    if str(number) == "1":
        return f"{number} {one}"
    return f"{number} {one[:-1]}ies" if re.search(r"[^aeiou]y$", one) else f"{number} {one}es" if re.search(r"(?:s|x|ch|sh)$", one) else f"{number} {one}s"
