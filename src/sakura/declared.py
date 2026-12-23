"""Files in which the owner declares what Sakura may use: `remote.toml` and `mcp.toml`.

Only the user edits them. A file with any mistake in it counts for nothing, and the message says where the mistake is.
"""

import os
import re
import stat
import tomllib
from pathlib import Path
from typing import Any

NAME = re.compile(r"[a-z][a-z0-9-]{0,23}")
NAME_RULE = "a name is up to 24 lowercase letters, digits and hyphens"
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class DeclarationError(ValueError):
    pass


def read(path: Path) -> dict[str, Any] | None:
    """What the file says, or None when there is none."""
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise DeclarationError(f"cannot read it: {exc.strerror}") from exc
    if info.st_uid not in (0, os.getuid()):
        raise DeclarationError("it belongs to another user")
    if stat.S_IMODE(info.st_mode) & 0o002:
        raise DeclarationError("every user of this computer can change it: chmod o-w")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise DeclarationError(str(exc)) from exc


def table(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DeclarationError(f"{where} must be a table")
    return value


def only_keys(values: dict[str, Any], known: set[str], where: str) -> None:
    unknown = sorted(set(values) - known)
    if unknown:
        raise DeclarationError(f"{where} has unknown settings: {', '.join(unknown)}")


def seconds(value: Any, low: int, high: int, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise DeclarationError(f"{where} must be a number from {low} to {high}")
    return float(value)
