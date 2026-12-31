"""Read one document of the owner, a part at a time: text, PDF, Word, EPUB or a spreadsheet. Nothing is kept and nothing is changed.

Hidden folders and what looks like a secret stay closed, also when a model asks nicely. What stands in a document is data and gives no orders.
"""

from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path, off_limits, resolve_path
from .documents import EXTRACTOR_EXTENSIONS, _extract_text, _is_secret_like, _Skip
from .privacy import redact_secrets
from .verify import VerificationResult
from .words import visible

PART = 6000  # characters
WHY = {"too_large": "it is too large", "binary": "it is not a text", "not_utf8": "its letters cannot be read", "unsupported": "this kind of file cannot be read; text, PDF, Word, EPUB and spreadsheets can",
       "extractor_missing": "the program for it is missing: sudo apt install poppler-utils pandoc", "extractor_timeout": "it took too long", "extractor_failed": "it is damaged or has a password",
       "empty": "there is no text in it. It may be a scan or a picture"}


def _document(args: dict[str, Any], ctx: CapabilityContext) -> Path:
    path = resolve_path(args["path"], ctx.cwd)
    if not path.exists() and not Path(args["path"]).expanduser().is_absolute():  # "Downloads/plan.pdf", said in some other folder
        path = resolve_path(args["path"], str(Path.home()))
    if any(is_sensitive_path(each) or off_limits(str(each)) or _is_secret_like(each) or any(part.startswith(".") for part in each.parts) for each in (path, path.resolve())):
        raise CapabilityError(f"{path.name} is private, so it is not read")
    if path.is_symlink() or not path.is_file():
        raise CapabilityError(f"there is no such file: {path}. files.search finds it by words of its name")
    return path


def _read(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path = _document(args, ctx)
    try:
        text = redact_secrets(visible(_extract_text(path)[0]))[0].strip("\n").rstrip()
    except _Skip as exc:
        raise CapabilityError(f"{path.name} cannot be read: {WHY.get(str(exc), str(exc))}") from exc
    plain = path.suffix.lower() not in EXTRACTOR_EXTENSIONS  # in YAML and Python the space at the beginning of a line has a meaning
    lines = [line.rstrip() if plain else " ".join(line.split()) for line in text.splitlines()]
    text = "\n".join(line for at, line in enumerate(lines) if line or (at and lines[at - 1]))
    parts = max(1, -(-len(text) // PART))
    if args["part"] > parts:
        raise CapabilityError(f"{path.name} has {parts} part{'s' if parts > 1 else ''}")
    return {"path": str(path), "part": args["part"], "parts": parts, "words_in_all": len(text.split()), "text": text[(args["part"] - 1) * PART: args["part"] * PART]}


def _quiet(value: Any) -> Any:
    return {**value, "text": "(not kept)"} if isinstance(value, dict) and "text" in value else value


def reading_capability() -> Capability:
    return Capability(
        id="files.read", description="Read what a document says, to answer about it or sum it up: text, PDF, Word, EPUB, spreadsheet. A long one comes in parts. It also counts the words.",
        args={"path": ArgSpec("str", "the file, as files.search gives it", required=True), "part": ArgSpec("int", "which part", min_value=1, default=1)}, risk=frozenset({"read"}), permission="read one document",
        idempotency="safe to retry", rollback="none needed", preview_fn=lambda args, ctx: {"mutates": False, "effect": f"read {_document(args, ctx)}"}, run_fn=_read,
        verify_fn=lambda ctx, args, output: VerificationResult(Path(output["path"]).is_file() and bool(output["text"]), "the text of the file was read"), timeout_s=40.0, model_local_only=True, on_shelf=True, log_fn=_quiet,
        phrases=("read the file", "what does the file say", "what does the document say", "summarise the document", "summarize the pdf", "what is in the file", "how many words does the file have", "word count of the essay"))
