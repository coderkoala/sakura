"""A file of the owner by the name that somebody says: "copy the household spreadsheet to my downloads". Only when it can be one file and no other."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .capabilities import is_sensitive_path
from .instant_caps import SKIP_DIRS
from .said import MORE_TO_DO

KINDS: dict[str, tuple[str, ...]] = {
    "file": (), "document": (".docx", ".doc", ".odt", ".rtf", ".txt", ".md", ".pdf"), "text": (".txt", ".md"), "letter": (".docx", ".doc", ".odt", ".rtf", ".txt", ".md", ".pdf"),
    "spreadsheet": (".xlsx", ".xls", ".ods", ".csv"), "table": (".xlsx", ".xls", ".ods", ".csv"), "pdf": (".pdf",), "presentation": (".pptx", ".ppt", ".odp"), "slides": (".pptx", ".ppt", ".odp"),
    "photo": (".jpg", ".jpeg", ".png", ".heic", ".webp"), "picture": (".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif", ".svg"), "image": (".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif", ".svg"),
    "video": (".mp4", ".mkv", ".webm", ".mov"), "film": (".mp4", ".mkv", ".webm", ".mov"), "folder": (),
}
PLACES = {"downloads": "Downloads", "download": "Downloads", "documents": "Documents", "desktop": "Desktop", "pictures": "Pictures", "photos": "Pictures", "music": "Music", "videos": "Videos"}
MOST = 20_000
_IT = r"(?:it|that|this|that file|this file|the file)"
SAYS = (
    ("files.copy", re.compile(r"(?:copy|duplicate) (?P<what>.+?) (?:to|into|onto|in|on) (?P<place>.+)", re.I)),
    ("files.copy", re.compile(r"(?:make a copy of|duplicate) (?P<what>.+)", re.I)),
    ("files.to_pdf", re.compile(r"(?:convert|turn|make|save|export) (?P<what>.+?) (?:in ?to|to|as) (?:a )?pdf", re.I)),
    ("files.to_pdf", re.compile(r"make (?:a )?pdf (?:of|from|out of) (?P<what>.+)", re.I)),
    ("files.move", re.compile(r"(?:move|put) (?P<what>.+?) (?:to|into|in|onto|on) (?P<place>.+)", re.I)),
    ("files.rename", re.compile(r"rename (?P<what>.+?) (?:to|as|into) (?P<name>.+)", re.I)),
    ("files.size", re.compile(r"(?:how (?:big|large) is|what(?:'s| is) the size of) (?P<what>.+)", re.I)),
    ("files.open", re.compile(r"open (?:up )?(?P<what>.+)", re.I)),
    ("files.print", re.compile(r"print (?:out )?(?P<what>.+)", re.I)),
)


@dataclass
class Wanted:
    tool: str
    args: dict[str, str]


def _tokens(name: str) -> set[str]:
    return {each.removesuffix("s") if len(each) > 3 else each for each in re.findall(r"[^\W_]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).lower())}


def _all(home: Path) -> list[Path]:
    """Files and folders that are not hidden, three folders deep. None when there are too many to be sure."""
    found: list[Path] = []
    for current, folders, names in os.walk(home, followlinks=False):
        here = Path(current)
        folders[:] = [each for each in folders if not each.startswith(".") and each not in SKIP_DIRS and not (here / each).is_symlink() and not is_sensitive_path(here / each)]
        found += [here / each for each in (*folders, *names) if not each.startswith(".") and not (here / each).is_symlink()]
        if len(here.relative_to(home).parts) >= 3:
            folders[:] = []
        if len(found) > MOST:
            return []
    return [each for each in found if not is_sensitive_path(each)]


def find(what: str, home: Path, there: list[Path] | None = None) -> Path | None:
    """The one file or folder with these words in its name."""
    said = " ".join(re.sub(r"'s\b", "", what.lower().replace("’", "'")).split())
    said = re.sub(r"^(?:the|my|our) ", "", said)
    kind = next((each for each in KINDS if re.search(rf"\b{each}s?$", said)), "")
    named = re.sub(rf" ?\b{kind}s?$", "", said).strip() if kind else said
    if kind in ("", "folder") and named in PLACES:
        return place if (place := home / PLACES[named]).is_dir() else None
    asked = _tokens(re.sub(r"\b(?:called|named)\b", " ", named))
    if not asked or not kind and len(asked) < 2 and "." not in named:
        return None  # one word without "file" may be anything
    fits = [each for each in (there if there is not None else _all(home)) if asked <= _tokens(each.name if "." in named else each.stem) and
            ((each.is_dir() if kind == "folder" else each.is_file()) and (not KINDS.get(kind) or each.suffix.lower() in KINDS[kind]) if kind else each.is_file())]
    near = [each for each in fits if each.relative_to(home).parts[0] in PLACES.values()]  # a backup somewhere else is not what is meant
    fits = near if len(near) == 1 else fits
    return fits[0] if len(fits) == 1 else None


def wanted(text: str, home: Path, last: Path | None = None) -> Wanted | None:
    """The tool and its paths. `last` is the file that the request before was about."""
    plain = re.sub(r"^(?:please |can you |could you )+|(?:,? please)?[.!?]*$", "", " ".join(text.split()), flags=re.I)
    if MORE_TO_DO.search(plain) or len(plain.split()) > 16:
        return None
    there: list[Path] | None = None
    for tool, says in SAYS:
        if not (match := says.fullmatch(plain)):
            continue
        said = match.groupdict()
        if tool == "files.open" and re.search(r"^(?:my|the|our) | folder$|^(?:downloads|documents)$", said["what"], re.I) and (folder := _place(said["what"], home)):
            return Wanted(tool, {"path": str(folder)})  # "open my downloads"
        if tool in ("files.copy", "files.move") and said.get("place") and not _place(said["place"], home):
            there = _all(home) if there is None else there
            folder = find(said["place"], home, there) if re.search(r"\bfolder$", said["place"], re.I) else None
        else:
            folder = _place(said["place"], home) if said.get("place") else None
        if said.get("place") and folder is None:
            continue
        if re.fullmatch(_IT, said["what"], re.I):
            source = last if last is not None and last.exists() else None
        else:
            there = _all(home) if there is None else there
            source = find(said["what"], home, there)
        if tool == "files.open" and not re.fullmatch(_IT, said["what"], re.I) and not re.search(rf"\b(?:{'|'.join(KINDS)})s?$|\.\w{{2,4}}$", said["what"], re.I):
            continue  # a program or a page may have that name, too
        if source is None or source.is_dir() and tool in ("files.to_pdf", "files.print"):
            continue
        args = {"path": str(source)}
        if folder is not None:
            args["folder"] = str(folder)
        if said.get("name"):
            name = said["name"].strip(" \"'")
            if "/" in name or name.startswith("."):
                return None
            args["name"] = name if source.is_dir() or Path(name).suffix.lower() == source.suffix.lower() else name + source.suffix
        return Wanted(tool, args)
    return None


def _place(said: str, home: Path) -> Path | None:
    plain = re.sub(r"^(?:the|my|our) | folder$", "", " ".join(said.lower().split()))
    return place if plain in PLACES and (place := home / PLACES[plain]).is_dir() else None


_NTH = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3, "fifth": 4, "5th": 4, "last": -1}
_THE_NTH = re.compile(rf"\bthe (?P<nth>{'|'.join(_NTH)}) (?:one|file)\b", re.I)


def nth(text: str, answers: list[str], home: Path) -> tuple[str, Path] | None:
    """ "Open the second one" after an answer that names several files: the sentence with "it", and the file. The names are taken in the order in which they were told.
    An answer about one file in between does not count: "the first one" is still the first of the list."""
    if not (match := _THE_NTH.search(text)):
        return None
    files: list[Path] | None = None
    for answer in reversed(answers):
        if not re.search(r"\.\w{2,5}\b", answer):
            if "?" not in answer and not re.search(r"\b(?:left it|won't)\b", answer):
                return None  # about something else since
            continue
        files = _all(home) if files is None else files
        at: dict[str, tuple[int, list[Path]]] = {}
        for each in files:
            if each.name in answer and each.is_file():
                at.setdefault(each.name, (answer.index(each.name), []))[1].append(each)
        names = sorted((name for name in at if not any(name != other and name in other and at[other][0] <= at[name][0] < at[other][0] + len(other) for other in at)), key=lambda name: at[name][0])
        if len(names) < 2:
            continue
        place = _NTH[match["nth"].lower()]
        if place >= len(names) or len(same := at[names[place]][1]) != 1:
            return None  # there is no such one, or two files have this name
        return f"{text[:match.start()]}it{text[match.end():]}", same[0]
    return None
