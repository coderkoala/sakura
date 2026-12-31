"""Read one document of the owner, a part at a time: text, PDF, Word, EPUB or a spreadsheet. Nothing is kept and nothing is changed.

Hidden folders and what looks like a secret stay closed, also when a model asks nicely. What stands in a document is data and gives no orders.
"""

import re
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path, off_limits, resolve_path
from .documents import EXTRACTOR_EXTENSIONS, _extract_text, _is_secret_like, _read_text_document, _Skip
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


def outline(text: str) -> list[tuple[int, str]]:
    """Where each chapter of a Markdown text begins, and its heading. A # in a block of code is none."""
    out, at, code = [], 0, False
    for line in text.split("\n"):
        code ^= line.lstrip().startswith("```")
        if not code and (found := re.match(r"#{1,3} +(\S.*)", line)):
            out.append((at, found[1].strip(" #*")[:80]))
        at += len(line) + 1
    return out


NUMBERED = re.compile(r"(?:(?:chapter|part|unit|lecture|section|module|lesson|appendix|week) (?:\d{1,2}|[ivxl]{1,6}|[a-h])\b[.:]?(?: *[-\u2013\u2014:]? *\S.*)?|\d{1,2}(?:\.\d{1,2}){0,2}[.)]? +[A-Z\u0900-\u097f].*)", re.I)


def printed(text: str) -> list[tuple[int, str]]:
    """The chapters of a PDF, by the way they are written: "Chapter 3: Waves" or "3.1 Standing waves" alone on a line.

    Not a line of the table of contents, which ends in its page, no sentence and no entry of a numbered list. What stands at the head of every page counts once."""
    lines, found, at = text.split("\n"), [], 0
    for number, line in enumerate(lines):
        said, before = line.strip(), lines[number - 1].strip() if number else ""
        after = lines[number + 1].strip() if number + 1 < len(lines) else ""
        lonely = (not before or before.isdigit() or (number < 4 and len(before) < 80 and not NUMBERED.fullmatch(before))) and not NUMBERED.fullmatch(after)
        named = bool(re.match(r"[a-z]", said, re.I))
        if lonely and 3 <= len(said) <= 80 and NUMBERED.fullmatch(said) and (named or re.match(r"[\d.)]+ +[A-Z\u0900-\u097f]", said)) and not re.search(r"\.{3,}|[.;,?!]$", said) and not (re.search(r"\D \d{1,3}$", said) and not re.fullmatch(r"\w+ \d{1,2}", said)):
            if said.casefold() not in {name.casefold() for _, name in found}:
                found.append((at, said))
        at += len(line) + 1
    return found


def styled(path: Path, text: str) -> list[tuple[int, str]]:
    """The headings of a Word, OpenDocument or EPUB file, from their styles, and where each stands in the plain text."""
    import shutil

    from .documents import _run_extractor

    if not (binary := shutil.which("pandoc")):
        return []
    try:
        marked = _run_extractor([binary, "-t", "gfm", "--wrap=none", str(path)], "")[0]
    except _Skip:
        return []
    out, begin, plain = [], 0, "\n" + text + "\n"
    for _, name in outline(marked):
        name = " ".join(re.sub(r"<[^>]+>|[*_`\\]", "", name).split())
        if name and (there := plain.find(f"\n{name}", begin)) >= 0:  # a very long heading was cut, so its end is not asked for
            out.append((there, name))
            begin = there + len(name)
    return out


def chapters_of(path: Path, text: str) -> list[tuple[int, str]]:
    kind = path.suffix.lower()
    if kind in (".md", ".markdown"):
        return outline(text)
    if len(text) <= PART:
        return []
    return printed(text) if kind == ".pdf" else styled(path, text) or printed(text) if kind in (".docx", ".odt", ".epub") else []


def passages(text: str, words: str, chapters: list[tuple[int, str]]) -> list[str]:
    """The paragraphs that speak of these words, those with all of them first, each with its chapter."""
    wanted = [each.lower()[:-1] if len(each) > 4 and each.endswith("s") else each.lower() for each in re.findall(r"\w+", words) if len(each) > 2] or [words.lower().strip()]
    found, at = [], 0
    for part in re.split(r"(\n\s*\n)", text):
        there = sum(each in part.lower() for each in wanted)
        if there and part.strip() and not re.fullmatch(r"#{1,6} .*", part.strip()):
            inside = next((name for begins, name in reversed(chapters) if begins <= at), "")
            under = sum(each in inside.lower() for each in wanted)
            found.append((-there - under, at, f"[{inside}, part {at // PART + 1}]\n{part.strip()[:1500]}" if inside else f"[part {at // PART + 1}]\n{part.strip()[:1500]}"))
        at += len(part)
    out, left = [], PART
    for _, _, passage in sorted(found):
        if len(passage) > left:
            break
        out.append(passage)
        left -= len(passage)
    return out


def _read(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path = _document(args, ctx)
    try:
        text = redact_secrets(visible((_read_text_document(path) if path.suffix.lower() == ".log" else _extract_text(path))[0]))[0].strip("\n").rstrip()
    except _Skip as exc:
        raise CapabilityError(f"{path.name} cannot be read: {WHY.get(str(exc), str(exc))}") from exc
    plain = path.suffix.lower() not in EXTRACTOR_EXTENSIONS  # in YAML and Python the space at the beginning of a line has a meaning
    lines = [line.rstrip() if plain else " ".join(line.split()) for line in text.splitlines()]
    text = "\n".join(line for at, line in enumerate(lines) if line or (at and lines[at - 1]))
    parts = max(1, -(-len(text) // PART))
    chapters = chapters_of(path, text)
    if args.get("find"):
        there = passages(text, args["find"], chapters)
        if not there:
            raise CapabilityError(f"{path.name} says nothing with the words {args['find']!r}. Read its parts, or try other words")
        return {"path": str(path), "part": 1, "parts": parts, "words_in_all": len(text.split()), "found": args["find"], "text": "\n\n".join(there)}
    if args["part"] > parts:
        raise CapabilityError(f"{path.name} has {parts} part{'s' if parts > 1 else ''}")
    return {"path": str(path), "part": args["part"], "parts": parts, "words_in_all": len(text.split()), **_places(text, chapters, args["part"], parts), "text": text[(args["part"] - 1) * PART: args["part"] * PART]}


def _places(text: str, chapters: list[tuple[int, str]], part: int, parts: int) -> dict[str, Any]:
    """The chapters of a long text with their words, and in which one this part begins. Without them a model takes the order and the length of the parts for those of the chapters."""
    if parts < 2 or len(chapters) < 2:
        return {}
    ends = [at for at, _ in chapters[1:]] + [len(text)]
    begins = (part - 1) * PART
    return {"chapters": [f"{name}: part {at // PART + 1}, {len(text[at:end].split())} words" for (at, name), end in zip(chapters, ends)][:40],
            **({"begins_in": inside} if (inside := next((name for at, name in reversed(chapters) if at <= begins), "")) and part > 1 else {})}


def _quiet(value: Any) -> Any:
    return {**value, "text": "(not kept)"} if isinstance(value, dict) and "text" in value else value


def reading_capability() -> Capability:
    return Capability(
        id="files.read", description="Read what a document says, to answer about it or sum it up: text, PDF, Word, EPUB, spreadsheet. A long one comes in parts. For one question about a long one give `find`: only the passages with these words come. It also counts the words.",
        args={"path": ArgSpec("str", "the file, as files.search gives it", required=True), "part": ArgSpec("int", "which part", min_value=1, default=1), "find": ArgSpec("str", "only the passages with these words, such as: bridge", max_length=100)}, risk=frozenset({"read"}), permission="read one document",
        idempotency="safe to retry", rollback="none needed", preview_fn=lambda args, ctx: {"mutates": False, "effect": f"read {_document(args, ctx)}"}, run_fn=_read,
        verify_fn=lambda ctx, args, output: VerificationResult(Path(output["path"]).is_file() and bool(output["text"]), "the text of the file was read"), timeout_s=40.0, model_local_only=True, on_shelf=True, log_fn=_quiet,
        phrases=("read the file", "what does the file say", "what does the document say", "summarise the document", "summarize the pdf", "what is in the file", "how many words does the file have", "word count of the essay"))
