"""What the owner never wants indexed, sent or shown: folders, files and words. And notes that are kept only encrypted."""

import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from . import capabilities
from .encryption import EncryptionError, encrypt_text
from .privacy import create_private_folders, write_private_text
from .records import RecordError
from .secrets import SecretError, _recipient, secrets_dir

HEAD = "# One line each: a folder or file that begins with / or ~, or words. Sakura never opens, indexes, sends or shows what they name.\n"


def limits_path(app: Any) -> Path:
    return app.paths.config_dir / "never.txt"


def load(path: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Paths and words. A list that cannot be read is an error and not an empty list."""
    if not path.exists():
        return (), ()
    said = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")]
    paths = [str(Path(each).expanduser()) for each in said if each[0] in "/~"]
    return tuple(dict.fromkeys(every for each in paths for every in (os.path.abspath(each), os.path.realpath(each)))), tuple(" ".join(each.casefold().split()) for each in said if each[0] not in "/~")


def apply(path: Path) -> None:
    """From here on `is_sensitive_path` and `off_limits` know the owner's list, and with them everything that opens files."""
    capabilities.OWNER_PATHS, capabilities.OWNER_WORDS = load(path)


def change(app: Any, what: str, *, drop: bool = False) -> int:
    """Add or drop one line. What was indexed before and is off limits now leaves the index. How many documents that were."""
    text, path = " ".join(what.split()), limits_path(app)
    if text[:1] in ("/", "~"):
        text = os.path.abspath(Path(text).expanduser())
        if Path(text) in (Path("/"), Path.home()):
            raise RecordError("that would close off everything")
    elif len(text) < 3 or text.startswith("#"):
        raise RecordError("give a path that begins with / or ~, or words of at least 3 letters")
    kept = [line for line in (path.read_text(encoding="utf-8").splitlines() if path.exists() else []) if line.strip() and not line.startswith("#")]
    same = [each for each in kept if each.casefold() == text.casefold()]
    if drop and not same:
        raise RecordError(f"{text!r} is not in the list")
    kept = [each for each in kept if each not in same] + ([] if drop else [text])
    write_private_text(path, HEAD + "".join(f"{each}\n" for each in kept))
    apply(path)
    return 0 if drop else sweep(app)


def sweep(app: Any) -> int:
    gone = {row["id"] for row in app.db.conn.execute("SELECT id, path FROM doc_documents").fetchall() if capabilities.is_sensitive_path(row["path"])}
    gone |= {row["document_id"] for row in app.db.conn.execute("SELECT document_id, content FROM doc_chunks").fetchall() if capabilities.off_limits(row["content"])} if capabilities.OWNER_WORDS else set()
    for number in gone:
        app.documents._delete_document(number)
    app.db.conn.commit()
    return len(gone)


def without(value: Any) -> Any:
    """The same answer without the entries that hold words of the owner's list."""
    if not capabilities.OWNER_WORDS:
        return value
    if isinstance(value, dict):
        return {key: without(each) for key, each in value.items()}
    if isinstance(value, list):
        return [without(each) for each in value if not capabilities.off_limits(str(each))]
    return "(private)" if isinstance(value, str) and capabilities.off_limits(value) else value


# ---------------------------------------------------------------------------
# sealed notes


def _folder(app: Any) -> Path:
    return app.paths.data_dir / "sealed"


def sealed(app: Any) -> list[dict[str, str]]:
    out = []
    for path in sorted(_folder(app).glob("*.age")) if _folder(app).is_dir() else []:
        stamp, _, title = path.name.removesuffix(".age").partition(" ")
        out.append({"number": str(len(out) + 1), "at": stamp, "title": title, "file": str(path)})
    return out


def seal(app: Any, title: str, text: str, now: datetime | None = None) -> Path:
    """Encrypted for the key of the owner's secrets store before it is written. Only the title and the time can be read without that key."""
    name = " ".join(re.sub(r"[^\w .,()-]", " ", title).split())[:80].strip(". ")
    if not name:
        raise RecordError("give it a title")
    if not text.strip():
        raise RecordError("there is nothing to seal")
    folder = _folder(app)
    create_private_folders(folder)
    try:
        return encrypt_text(text.rstrip() + "\n", folder / f"{(now or datetime.now()).strftime('%Y-%m-%dT%H%M%S')} {name}.age", [_recipient(secrets_dir())])
    except (SecretError, EncryptionError) as exc:
        raise RecordError(str(exc)) from exc


def unseal(app: Any, number: str, identity: str = "") -> int:
    """`age` writes to the terminal itself: the text does not pass through Sakura, its log or its database."""
    found = [each for each in sealed(app) if each["number"] == str(number)]
    if not found:
        raise RecordError(f"there is no sealed note {number}")
    key = Path(identity or os.environ.get("DOTFILES_AGE_IDENTITY") or secrets_dir() / "identity.age").expanduser()
    if not key.is_file():
        raise RecordError(f"the key {key} is not here. Give another one with --identity FILE")
    try:
        return subprocess.run(["age", "-d", "-i", str(key), found[0]["file"]], check=False, cwd=tempfile.gettempdir()).returncode
    except FileNotFoundError as exc:
        raise RecordError("age is not installed") from exc
