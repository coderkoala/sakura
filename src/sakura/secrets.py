"""Credentials stored in the owner's age-encrypted dotfiles store, never in the Sakura database."""

import os
import re
import shutil
import tempfile
from pathlib import Path

from .proc import run_process

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. -]{0,63}$")
MAX_SECRET_CHARS = 65536
STORE_SUBPATH = Path("home") / ".config" / "sakura" / "secrets"


class SecretError(RuntimeError):
    pass


def secrets_dir() -> Path:
    raw = (
        os.environ.get("SAKURA_DOTFILES_SECRETS_DIR")
        or os.environ.get("DOTFILES_SECRETS_DIR")
        or "~/dotfiles/secrets"
    )
    return Path(raw).expanduser().resolve(strict=False)


def _validate_name(name: str) -> str:
    if isinstance(name, str):
        name = name.strip()
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or name in (".", ".."):
        raise SecretError("secret name must start with a letter or digit and use only letters, digits, '_', '-' or '.'")
    return name


def _recipient(root: Path) -> str:
    try:
        for line in (root / "recipients.txt").read_text(encoding="utf-8").splitlines():
            if line.startswith("age1"):
                return line.strip()
    except OSError as exc:
        raise SecretError(f"no dotfiles age secrets store at {root} (missing recipients.txt)") from exc
    raise SecretError(f"no age recipient in {root / 'recipients.txt'}")


def secret_path(name: str, root: Path | None = None) -> Path:
    return (root or secrets_dir()) / STORE_SUBPATH / f"{_validate_name(name)}.age"


def save_secret(name: str, value: str, root: Path | None = None) -> Path:
    """Encrypt a value with age into the dotfiles secrets store; plaintext never touches the disk."""
    _validate_name(name)
    if not isinstance(value, str) or not value:
        raise SecretError("secret value must be non-empty")
    if "\x00" in value or len(value) > MAX_SECRET_CHARS:
        raise SecretError(f"secret value must be at most {MAX_SECRET_CHARS} characters and contain no NUL")
    root = root or secrets_dir()
    recipient = _recipient(root)
    target = secret_path(name, root)
    folder = target.parent
    try:
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
    except OSError as exc:
        raise SecretError(f"could not create secrets folder {folder}: {exc}") from exc
    age = shutil.which("age")
    if not age:
        raise SecretError("age is not installed; run ./install.sh --only packages or install age")
    fd, temp_name = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=str(folder))
    os.close(fd)
    temp = Path(temp_name)
    try:
        proc = run_process([age, "-r", recipient, "-o", str(temp)], input_text=value, timeout_s=15.0)
        if proc.returncode != 0 or proc.timed_out or proc.error:
            detail = (proc.error or proc.stderr or proc.stdout or "age failed").strip()[:200]
            raise SecretError(f"age could not encrypt the secret: {detail}")
        if temp.stat().st_size < 20:
            raise SecretError("age produced an empty encrypted file")
        os.chmod(temp, 0o600)
        os.replace(temp, target)
        return target
    except OSError as exc:
        raise SecretError(f"could not write encrypted secret: {exc}") from exc
    finally:
        try:
            temp.unlink()
        except OSError:
            pass


def list_secrets(root: Path | None = None) -> list[str]:
    folder = (root or secrets_dir()) / STORE_SUBPATH
    if not folder.is_dir():
        return []
    names = []
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.name.endswith(".age") and NAME_RE.fullmatch(path.name[:-4]):
            names.append(path.name[:-4])
    return names


def forget_secret(name: str, root: Path | None = None) -> bool:
    path = secret_path(name, root)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise SecretError(f"could not remove secret: {exc}") from exc
