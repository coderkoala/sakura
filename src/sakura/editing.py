"""Change one passage of a text file: a port in a compose file, a word in the notes. The rest of the file is not touched, not even shown to anybody, so a password that Sakura may not read stays as it is."""

import ast
import hashlib
import json
import os
import re
import shutil
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .documents import SPECIAL_TEXT_NAMES, TEXT_EXTENSIONS
from .privacy import redact_secrets
from .verify import VerificationResult

MOST = 1024 * 1024  # bytes of a file
HIDDEN = re.compile(r"<redacted-[a-z-]+>")


def text_of(path: Path) -> str:
    """All of it, with its line ends, so that every byte can be written again."""
    try:
        if path.stat().st_size > MOST:
            raise CapabilityError(f"{path.name} is too large to be changed here")
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CapabilityError(f"{path.name} is no plain text") from exc
    except OSError as exc:
        raise CapabilityError(f"{path.name} cannot be read: {exc.strerror}") from exc


def put(path: Path, text: str) -> None:
    """The new file takes the place of the old one in one step, and keeps its rights: a script stays one that can be run."""
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(text.encode("utf-8"))
        shutil.copymode(path, name)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sound(path: Path, text: str) -> bool:
    """Whether a program could read it. What has no checker here counts as sound."""
    try:
        match path.suffix.lower():
            case ".json":
                json.loads(text)
            case ".toml":
                tomllib.loads(text)
            case ".py":
                ast.parse(text)
    except (ValueError, SyntaxError, RecursionError):
        return False
    return True


def _change(args: dict[str, Any]) -> tuple[Path, str, str, int]:
    """The file, its text now and then, and where the passage begins."""
    from .opening import _movable

    path, old, new = Path(args["path"]), args["old"], args["new"]
    _movable(path)
    if path.is_symlink() or not path.is_file():
        raise CapabilityError(f"{path} is no file" + (" but a link to one" if path.is_symlink() else ". A new one is written with files.write"))
    if path.suffix.lower() not in TEXT_EXTENSIONS and path.name not in SPECIAL_TEXT_NAMES:
        raise CapabilityError(f"{path.name} is no text file that is changed here")
    if HIDDEN.search(old + new) or any(redact_secrets(each)[0] != each for each in (old, new)):
        raise CapabilityError("there is a password or key in this passage. Those are changed only by the owner. Take a shorter passage without it")
    if old == new:
        raise CapabilityError("the old and the new text are the same")
    text = text_of(path)
    if "\r\n" in text and "\r\n" not in old:
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
    many = text.count(old)
    if not many:
        raise CapabilityError(f"this passage is not in {path.name} exactly so. Read it with files.read and copy it, best a single line")
    if many > 1:
        raise CapabilityError(f"this passage is {many} times in {path.name}. Take more of the lines around it, so that only one place fits")
    at = text.index(old)
    after = text[:at] + new + text[at + len(old) :]
    if _sound(path, text) and not _sound(path, after):
        raise CapabilityError(f"{path.name} could no longer be read as {path.suffix[1:]} after this change")
    return path, text, after, at


def _lines(text: str, at: int, size: int) -> str:
    """The whole lines around a passage, without a password that stands on them."""
    begin, end = text.rfind("\n", 0, at) + 1, text.find("\n", at + size)
    return redact_secrets(text[begin : end if end >= 0 else len(text)])[0].rstrip("\r")


def _preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    path, text, after, at = _change(args)
    crlf = "\r\n" in text and "\r\n" not in args["old"]
    was, will = len(args["old"]) + crlf * args["old"].count("\n"), len(args["new"]) + crlf * args["new"].count("\n")
    return {"mutates": True, "effect": f"change {path}, line {text.count(chr(10), 0, at) + 1}", "before": _lines(text, at, was), "after": _lines(after, at, will)}


def _binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    """A yes counts for this file as it was when the question was asked."""
    return fingerprint(_change(args)[0])


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path, text, after, at = _change(args)
    try:
        put(path, after)
    except OSError as exc:
        raise CapabilityError(f"it could not be written: {exc.strerror}") from exc
    old, new = (each.replace("\n", "\r\n") if "\r\n" in text and "\r\n" not in args["old"] else each for each in (args["old"], args["new"]))
    print_ = fingerprint(path)
    return {"path": str(path), "line": text.count("\n", 0, at) + 1, "sha256": print_,
            "_undo": [{"kind": "passage", "path": str(path), "at": at, "from": new, "to": old, "after": print_}], "_undo_summary": f"change {path.name}"}


def _verified(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = fingerprint(Path(output["path"])) == output["sha256"]
    return VerificationResult(good, "only this passage is different" if good else "the file holds something else")


def swap(path: Path, at: int, now: str, then: str) -> None:
    """Puts one passage back. It has to stand just there."""
    text = text_of(path)
    if text[at : at + len(now)] != now:
        raise CapabilityError(f"{path.name} was changed there")
    put(path, text[:at] + then + text[at + len(now) :])


def editing_capabilities() -> list[Capability]:
    return [Capability(
        id="files.edit", description="Change one passage of a text file that is there: a port in a compose file, a line of a script, a word in notes. Nothing else in it is touched. Read it with files.read before.",
        args={"path": ArgSpec("str", "the file", required=True), "old": ArgSpec("text", "the passage as it stands there, exactly, and no more than it takes to be the only one, such as one line", required=True, max_length=4000),
              "new": ArgSpec("text", "what stands there afterwards. Empty takes the passage out", required=True, max_length=8000)},
        risk=frozenset({"modify"}), permission="change one passage of a file", idempotency="not safe to repeat", rollback="?undo", preview_fn=_preview, binding_fn=_binding, run_fn=_run, verify_fn=_verified,
        answer_fn=lambda ctx, args, output: f"{Path(output['path']).name} is changed in line {output['line']}. ?undo takes it back.",
        phrases=("change the file", "edit the file", "fix it in the file", "fix the config", "replace in the file", "change the port", "correct the script"), timeout_s=20.0, on_shelf=True)]
