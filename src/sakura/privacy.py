"""Private local-storage and export helpers (owner-only permissions, atomic writes), and finding secrets in text."""

import json
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Any

PRIVATE_DIR_MODE = 0o700
PRIVATE_FILE_MODE = 0o600

_SECRET_KEY_VALUE = re.compile(
    r"(?i)(?<![A-Za-z0-9])(api[_-]?key|auth(?:orization)?|token|secret|password|passwd)"
    r"[\"']?\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/\-=]+")
_IN_ADDRESS = re.compile(r"(?<=://)([^\s:/@]*):[^\s/@]+@")  # postgres://me:secret@host
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL,
)
_TOKEN = re.compile(
    r"(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|"
    r"AKIA[0-9A-Z]{16}|AGE-SECRET-KEY-1[0-9A-Z]{20,}|age1[0-9a-z]{20,})(?![A-Za-z0-9])"
)


# A line of a configuration such as "WEBPASSWORD: hunter2", where the name only ends with the word. A variable in its place is no secret.
_IN_CONFIG = re.compile(r"""(?im)^([ \t]*(?:-[ \t]+)?(?:export[ \t]+)?["']?[A-Z0-9_.-]*[A-Z0-9](?:password|passwd|passphrase|secret|token|api_?key)["']?[ \t]*[:=][ \t]*)(?!["']?(?:[$<]|(?:true|false|null|none|yes|no)\b))(?:"[^"\n]{3,}"|'[^'\n]{3,}'|[^\s"'#,(\[]{3,})(?=[ \t]*(?:[,#].*)?$)""")


def redact_secrets(text: str) -> tuple[str, dict[str, int]]:
    """`text` without keys, tokens and passwords, and how many of each were taken out."""
    counts: dict[str, int] = {}
    for category, pattern, replacement in (
        ("private_key", _PRIVATE_KEY, "<redacted-private-key>"),
        ("secret", _IN_ADDRESS, r"\1:<redacted-secret>@"),
        ("token", _BEARER, "Bearer <redacted-token>"),
        ("secret", _IN_CONFIG, r"\1<redacted-secret>"),
        ("secret", _SECRET_KEY_VALUE, r"\1=<redacted-secret>"),
        ("token", _TOKEN, "<redacted-token>"),
    ):
        text, found = pattern.subn(replacement, text)
        if found:
            counts[category] = counts.get(category, 0) + found
    return text, counts


def ensure_private_dir(path: str | Path) -> Path:
    target = Path(path).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    os.chmod(target, PRIVATE_DIR_MODE)
    return target


def create_private_folders(folder: Path) -> None:
    """Create what is missing of a path for the owner only. A folder that exists keeps its permissions."""
    for path in reversed([folder, *folder.parents]):
        if not path.exists():
            path.mkdir(mode=PRIVATE_DIR_MODE, exist_ok=True)


def tighten_private_file(path: str | Path) -> Path:
    target = Path(path).expanduser()
    if target.exists():
        os.chmod(target, PRIVATE_FILE_MODE)
    return target


def tighten_database_files(db_path: str | Path) -> None:
    base = Path(db_path).expanduser()
    for candidate in (base, Path(str(base) + "-wal"), Path(str(base) + "-shm")):
        tighten_private_file(candidate)


def atomic_write_text(
    path: str | Path,
    text: str,
    *,
    mode: int = PRIVATE_FILE_MODE,
    encoding: str = "utf-8",
) -> Path:
    """Write text via fsync + atomic replace without ever exposing a wider temp mode."""
    target = Path(path).expanduser()
    create_private_folders(target.parent)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        os.chmod(tmp_path, mode)
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, target)
        try:
            os.chmod(target, mode)
        except OSError:
            pass
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    return target


def write_private_text(path: str | Path, text: str) -> Path:
    return atomic_write_text(path, text, mode=PRIVATE_FILE_MODE)


def write_private_json(path: str | Path, payload: Any) -> Path:
    return write_private_text(
        path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    )


def file_mode(path: str | Path) -> int:
    return stat.S_IMODE(Path(path).expanduser().stat().st_mode)


def mode_string(mode: int) -> str:
    return f"{mode:04o}"


def is_owner_only(mode: int) -> bool:
    return (mode & 0o077) == 0
