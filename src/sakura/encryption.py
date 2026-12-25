"""Age-encrypted local exports (ciphertext at rest; explicit recipient/identity boundaries).

Uses the `age` CLI already required for the age-encrypted secrets store. Plaintext bundle
text is passed through a pipe to `age` on export and returned from `age -d` on restore/
verify; the encrypted file is written atomically with owner-only 0600 permissions.
"""

import os
import re
import shutil
import tempfile
from pathlib import Path

from .privacy import create_private_folders, redact_secrets
from .proc import run_process

AGE_HEADER = b"age-encryption.org/v1"
RECIPIENT_RE = re.compile(r"^age1[0-9a-z]{20,}$")
MAX_EXPORT_CHARS = 50_000_000


class EncryptionError(RuntimeError):
    pass


def age_available() -> bool:
    return bool(shutil.which("age"))


def age_keygen_available() -> bool:
    return bool(shutil.which("age-keygen"))


def _age() -> str:
    binary = shutil.which("age")
    if not binary:
        raise EncryptionError("age is not installed; run ./install.sh --only packages or install age")
    return binary


def validate_recipient(value: str) -> str:
    if isinstance(value, str):
        value = value.strip()
    if not isinstance(value, str) or not RECIPIENT_RE.fullmatch(value):
        raise EncryptionError("age recipient must look like age1...")
    return value


def is_age_file(path: str | Path) -> bool:
    try:
        with Path(path).expanduser().open("rb") as handle:
            head = handle.read(len(AGE_HEADER) + 16)
    except OSError:
        return False
    return head.startswith(AGE_HEADER)


def _detail(proc: object) -> str:
    text = str(
        getattr(proc, "error", None)
        or getattr(proc, "stderr", None)
        or getattr(proc, "stdout", None)
        or "age failed"
    ).strip()
    return redact_secrets(text)[0][:200]


def encrypt_text(text: str, target: str | Path, recipients: list[str] | tuple[str, ...]) -> Path:
    if not isinstance(text, str) or not text:
        raise EncryptionError("nothing to encrypt")
    if not recipients:
        raise EncryptionError("at least one age recipient (--recipient age1...) is required")
    clean = list(dict.fromkeys(validate_recipient(item) for item in recipients))
    age = _age()
    path = Path(target).expanduser()
    try:
        create_private_folders(path.parent)
    except OSError as exc:
        raise EncryptionError(f"could not prepare export folder {path.parent}: {exc}") from exc
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    os.close(fd)
    temp = Path(temp_name)
    try:
        os.chmod(temp, 0o600)
        argv = [age]
        for recipient in clean:
            argv.extend(["-r", recipient])
        argv.extend(["-o", str(temp)])
        proc = run_process(argv, input_text=text, timeout_s=30.0)
        if proc.returncode != 0 or proc.timed_out or proc.error:
            raise EncryptionError(f"age could not encrypt the export: {_detail(proc)}")
        if temp.stat().st_size < 20:
            raise EncryptionError("age produced an empty encrypted file")
        os.chmod(temp, 0o600)
        os.replace(temp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return path
    except OSError as exc:
        raise EncryptionError(f"could not write encrypted export: {exc}") from exc
    finally:
        try:
            temp.unlink()
        except OSError:
            pass


def decrypt_text(path: str | Path, identity: str | Path | None) -> str:
    source = Path(path).expanduser()
    if not source.is_file():
        raise EncryptionError(f"encrypted file not found: {source}")
    if identity is None or not str(identity).strip():
        raise EncryptionError("an age identity file (--identity PATH) is required")
    key = Path(identity).expanduser()
    if not key.is_file():
        raise EncryptionError(f"age identity file not found: {key}")
    age = _age()
    proc = run_process(
        [age, "-d", "-i", str(key), str(source)],
        timeout_s=60.0,
        max_output_chars=MAX_EXPORT_CHARS,
    )
    if proc.returncode != 0 or proc.timed_out or proc.error:
        raise EncryptionError(f"age could not decrypt the export: {_detail(proc)}")
    return proc.stdout
