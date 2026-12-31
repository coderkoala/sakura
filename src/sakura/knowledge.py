"""Bounded local knowledge retrieval before a local model answer: notes, indexed documents and project files."""

import os
import re
import time
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any

from . import guides
from .deeper import another, article_for, closer
from .reference import around
from .capabilities import is_sensitive_path
from .context import fence_untrusted
from .documents import SPECIAL_TEXT_NAMES, TEXT_EXTENSIONS
from .urgent import danger

MAX_SOURCES = 6
MAX_NOTES = 2
MAX_DOCUMENTS = 2
MAX_FILES = 2
MAX_FILE_BYTES = 512 * 1024
MAX_SCAN_FILES = 1500
MAX_SCAN_BYTES = 6 * 1024 * 1024
MAX_SCAN_SECONDS = 0.35
MAX_DEPTH = 4
MAX_SNIPPET = 240
MAX_PASSAGE = 900
SKIP_DIRS = frozenset({
    "node_modules", "__pycache__", "venv", "dist", "build", "target", "coverage",
    "htmlcov", "site-packages", ".git", ".hg", ".svn",
})
STOP_WORDS = frozenset(word for word in """
a an and are as at be been being about above after again against all am any because before below between both by can
could did do does doing done down during each few for from further had has have having he her here hers herself him
himself his how i if in into is it its itself just me more most my myself no nor not now of off on once only or other
our ours ourselves out over own please same she should so some such tell than that the their theirs them themselves
then there these they this those through to too under until up very was we were what when where which while who whom
why will with would you your yours yourself yourselves know recall remember note notes note note decided decide
decision decisions agreed agree agreement said say says think thought find show give get got make made also still
maybe really actually thing things project projects file files document documents
hello hi hey thanks thank yes yeah okay ok sure open close click press type scroll navigate browse
look around run start stop restart convert delete create send read read write write list
""".split())


PROJECT_CUE = re.compile(
    r"\b(?:decid\w*|agree\w*|note[sd]?|remember\w*|polic(?:y|ies)|rules?|conventions?|documents?|docs?|files?|"
    r"projects?|readme|design|explain\w*|why|how|where|find|search\w*|look(?:ing)?\s+up|process|procedure|plan|"
    r"code|implement\w*|architecture|config\w*|setup|install\w*)\b",
    re.I,
)


def query_terms(question: str) -> list[str]:
    """Content words of a question, without question/intent words, in first-seen order."""
    cleaned = re.sub(r"https?://\S+|www\.\S+", " ", str(question))
    tokens = re.findall(r"[^\W_]+", cleaned.casefold(), flags=re.UNICODE)
    terms: list[str] = []
    for token in tokens:
        if len(token) < 2 or token in STOP_WORDS or token in terms:
            continue
        terms.append(token)
    return terms[:10]


def _date_from_iso(value: Any) -> str:
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.astimezone().strftime("%Y-%m-%d")


def _file_date(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone().strftime("%Y-%m-%d")
    except (OSError, ValueError, OverflowError):
        return ""


def _matching_lines(content: str, terms: list[str], limit: int = MAX_SNIPPET) -> str:
    lines = content.splitlines()
    scored = []
    for number, line in enumerate(lines):
        lowered = line.casefold()
        score = sum(1 for term in terms if term in lowered)
        if score:
            scored.append((score, number, line))
    if not scored:
        return _compact(content, limit)
    scored.sort(key=lambda item: (-item[0], item[1]))
    picked = sorted(set(number for _, number, _ in scored[:3]))
    text = " ".join(line.strip() for line in (lines[i] for i in picked) if line.strip())
    return _compact(text, limit)


def _compact(text: Any, limit: int = MAX_SNIPPET) -> str:
    value = " ".join(str(text or "").split())
    value = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", value)
    value = re.sub(r"[\[\]]", "", value)
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _project_path(value: Any) -> Path | None:
    if not value:
        return None
    try:
        return Path(str(value)).expanduser().resolve(strict=False)
    except (OSError, ValueError):
        return None


def _project_matches(item: dict[str, Any], roots: list[Path]) -> bool:
    if item.get("scope") != "project":
        return True
    project = _project_path(item.get("project_path"))
    if project is None:
        return False
    for root in roots:
        try:
            if root == project or root.is_relative_to(project) or project.is_relative_to(root):
                return True
        except (OSError, ValueError):
            continue
    return False


def _search_notes(memory: Any, terms: list[str], roots: list[Path], limit: int) -> list[dict[str, Any]]:
    try:
        items = memory.list(include_sensitive=False)
    except Exception:
        return []
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for item in items:
        if not isinstance(item, dict) or item.get("sensitivity") == "sensitive" or item.get("redacted"):
            continue
        if not _project_matches(item, roots):
            continue
        content = str(item.get("content") or "")
        lowered = content.casefold()
        matches = sum(1 for term in terms if term in lowered)
        if not matches:
            continue
        scored.append((matches, int(item.get("id") or 0), item))
    scored.sort(key=lambda entry: (-entry[0], -entry[1]))
    results: list[dict[str, Any]] = []
    for _, _, item in scored[:limit]:
        content = str(item.get("content") or "")
        results.append({
            "kind": "note",
            "id": item.get("id"),
            "scope": item.get("scope"),
            "project_path": item.get("project_path"),
            "date": _date_from_iso(item.get("updated_at") or item.get("created_at")),
            "snippet": _matching_lines(content, terms),
        })
    return results


def _search_documents(documents: Any, terms: list[str], limit: int) -> list[dict[str, Any]]:
    if documents is None:
        return []
    try:
        found = documents.search(" ".join(terms[:8]), limit=limit * 2, use_embeddings=False)
    except Exception:
        return []
    results: list[dict[str, Any]] = []
    for item in found.get("results", []):
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "")
        if not path:
            continue
        snippet = _compact(item.get("snippet"))
        if not snippet:
            continue
        date = _date_from_iso(item.get("modified_at")) or _date_from_iso(item.get("indexed_at"))
        if not date:
            date = _file_date(Path(path))
        results.append({
            "kind": "document",
            "path": path,
            "start_line": int(item.get("start_line") or 1),
            "end_line": int(item.get("end_line") or item.get("start_line") or 1),
            "date": date,
            "snippet": snippet,
        })
        if len(results) >= limit:
            break
    return results


def _supported_text(path: Path) -> bool:
    return path.name in SPECIAL_TEXT_NAMES or path.suffix.lower() in TEXT_EXTENSIONS


def _roots_for_files(cwd: str | Path, active_projects: tuple[str, ...] | list[str]) -> list[Path]:
    roots: list[Path] = []
    seen: set[Path] = set()
    for raw in (cwd, *active_projects):
        try:
            root = Path(str(raw)).expanduser().resolve(strict=False)
        except (OSError, ValueError):
            continue
        if root in seen or not root.is_dir() or is_sensitive_path(root):
            continue
        seen.add(root)
        roots.append(root)
    return roots


def _scan_file_hits(
    path: Path,
    date: str,
    terms: list[str],
    *,
    budget: list[float],
    scan_bytes: list[int],
    seen_paths: set[str],
    limit: int,
) -> list[dict[str, Any]]:
    try:
        stat = path.stat()
    except OSError:
        return []
    if not os.path.isfile(path) or stat.st_size > MAX_FILE_BYTES or stat.st_size == 0:
        return []
    if scan_bytes[0] + stat.st_size > MAX_SCAN_BYTES:
        return []
    try:
        raw = path.read_bytes()
    except OSError:
        return []
    if b"\x00" in raw[:4096]:
        return []
    scan_bytes[0] += len(raw)
    text = raw.decode("utf-8", errors="replace")
    hits: list[dict[str, Any]] = []
    best: list[tuple[int, int, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        lowered = line.casefold()
        matched = [term for term in terms if term in lowered]
        if not matched:
            continue
        best.append((len(matched), number, line))
        if len(best) > limit:
            best.sort(key=lambda item: (-item[0], item[1]))
            del best[limit:]
    for _, number, line in sorted(best, key=lambda item: (-item[0], item[1])):
        snippet = _compact(line)
        if not snippet:
            continue
        hits.append({
            "kind": "file",
            "path": str(path),
            "line": number,
            "date": date,
            "snippet": snippet,
        })
    if hits:
        seen_paths.add(str(path))
    return hits


def _search_project_files(roots: list[Path], terms: list[str], limit: int) -> list[dict[str, Any]]:
    if not roots or not terms:
        return []
    started = time.monotonic()
    budget = [0.0]
    scan_bytes = [0]
    scanned = 0
    seen_paths: set[str] = set()
    candidates: list[tuple[int, str, int, dict[str, Any]]] = []
    for root in roots:
        if time.monotonic() - started > MAX_SCAN_SECONDS:
            break
        for current, dirs, names in os.walk(root, followlinks=False):
            current_path = Path(current)
            try:
                depth = len(current_path.relative_to(root).parts)
            except ValueError:
                continue
            dirs[:] = sorted(
                name for name in dirs
                if depth < MAX_DEPTH and not name.startswith(".")
                and name not in SKIP_DIRS
                and not is_sensitive_path(current_path / name)
                and not (current_path / name).is_symlink()
            )
            for name in sorted(names):
                if scanned >= MAX_SCAN_FILES or time.monotonic() - started > MAX_SCAN_SECONDS:
                    break
                path = current_path / name
                if name.startswith(".") or path.is_symlink() or is_sensitive_path(path):
                    continue
                if str(path) in seen_paths or not _supported_text(path):
                    continue
                scanned += 1
                date = _file_date(path)
                hits = _scan_file_hits(
                    path, date, terms, budget=budget, scan_bytes=scan_bytes,
                    seen_paths=seen_paths, limit=2,
                )
                for hit in hits:
                    lowered = hit["snippet"].casefold()
                    score = sum(1 for term in terms if term in lowered)
                    candidates.append((-score, hit["path"], hit["line"], hit))
            if scanned >= MAX_SCAN_FILES or time.monotonic() - started > MAX_SCAN_SECONDS:
                break
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    results: list[dict[str, Any]] = []
    used: set[tuple[str, int]] = set()
    for _, _, _, hit in candidates:
        key = (hit["path"], hit["line"])
        if key in used:
            continue
        used.add(key)
        results.append(hit)
        if len(results) >= limit:
            break
    return results


def is_example(path: str | Path) -> bool:
    """A test is full of made-up people, dates and papers. They must not be told as facts about the owner."""
    path = Path(path)
    return bool({"tests", "test", "fixtures", "__tests__", "testdata", "bench-results", "benchmarks", "evals"} & {part.lower() for part in path.parts[-6:-1]}) or bool(re.match(r"(?i)(?:test_.*|.*heldout.*|.*[._]test\.\w+|.*\.spec\.\w+|conftest\.py)$", path.name))


def gather(
    question: str,
    *,
    cwd: str | Path | None = None,
    memory: Any = None,
    documents: Any = None,
    active_projects: tuple[str, ...] | list[str] = (),
    allow_memory: bool = True,
    allow_documents: bool = True,
    allow_files: bool = True,
) -> list[dict[str, Any]]:
    """Find up to six local sources for a question, from notes, indexed documents and project files."""
    terms = query_terms(question)
    if not terms:
        return []
    folder = Path(cwd or os.getcwd()).expanduser().resolve(strict=False)
    roots = _roots_for_files(folder, active_projects)
    notes = _search_notes(memory, terms, roots, MAX_NOTES) if allow_memory and memory is not None else []
    asks_knowledge = bool(PROJECT_CUE.search(question))
    docs = _search_documents(documents, terms, MAX_DOCUMENTS) if allow_documents and documents is not None and asks_knowledge else []
    files = _search_project_files(roots, terms, MAX_FILES * 4) if allow_files and asks_knowledge else []
    own = Path(__file__).resolve().parents[2]  # Sakura's own source holds questions and answers for trying her. They are nothing of the owner's, unless the work is on Sakura
    if (own / "src" / "sakura").is_dir() and not folder.is_relative_to(own):
        files = [each for each in files if not Path(each["path"]).is_relative_to(own)]
    if not re.search(r"\btests?\b", question, re.I):
        files = [each for each in files if not is_example(each["path"])]
    files = files[:MAX_FILES]
    sources = [*notes, *docs, *files]
    return sources[:MAX_SOURCES]


ASKS = re.compile(r"\s*(?:what|how|which|who|when|where|why|is|are|do|does|did|can|could|should|may|must|tell me|explain|plan|suggest|recommend|symptoms|side effects|first aid)\b", re.I)
WHAT_IS = re.compile(r"\s*(?:what(?:'s| is| are)|explain|tell me about) (?:an? |the )?[\w-]+(?: mean)?\s*[?.!]?\s*", re.I)
WONDERS = re.compile(r"\s*(?:why\b|how come\b|how (?:do|does|did|is|are) (?!(?:i|we|you|one|people)\b))", re.I)
ANYBODY = re.compile(r"\bmakes? (?:you|us)\b|\bdo we\b", re.I)  # "why do we yawn" is not about the owner
TRIP = re.compile(r"\b(?:trip|visit|holiday|vacation|journey|weekend|itinerary|days?)\b.*?\b(?:to|in|for) (?P<place>(?!(?:the|a|my)\b)[^\W\d_][\w' -]+?)(?: (?:in|with|for|next|on)\b.*)?[?.!]?\s*$", re.I)
OWN = re.compile(r"\b(?:my|mine|our|ours|we|today|tomorrow|yesterday|tonight|this week|you|your)\b", re.I)


A_THING = re.compile(r"\W*what(?:'?s| is| are) an? \w+\W*", re.I)


WHY_SO = re.compile(r"\W*(?:why|how come|how (?:do|does|did|can)|what makes)\b", re.I)


def from_reference(question: str, reference: Any) -> list[dict[str, Any]]:
    """What the manuals and libraries on this computer say about a question of general knowledge. A small model rarely thinks of looking there itself."""
    urgent = danger(question)
    if urgent and reference is not None:
        with suppress(Exception):
            return [_passage(each) for each in reference.search(f"what to do {urgent[0]}", "medicine", 2)[:2] if each.get("named")] if "medicine" in reference.books.slugs() else []
        return []
    if reference is not None and len(question) <= 200 and guides.asked(question) and not guides.NOT_ASKED.search(question):  # "my washing machine does not drain"
        with suppress(Exception):
            found = reference.search(question, "repair", 3) if "repair" in reference.books.slugs() else []
            if meant := [each for each in found if each["full"]]:
                first = {**_passage(meant[0]), "snippet": meant[0]["text"]}
                return [first, *({**_passage(each), "snippet": "Another guide. Its text: reference.read"} for each in meant[1:])]
            if near := [each for each in found if each["covers"] > 1 or len(guides.telling(re.findall(r"\w+", question.lower()))) < 5]:
                return [{**_passage(each), "snippet": "A guide that only comes near. If it may help, name it and read it with reference.read"} for each in near]
    if reference is None or not (ASKS.match(question) or question.rstrip().endswith("?")) or OWN.search(ANYBODY.sub(" ", question) if WONDERS.match(question) else question) or len(question) > 200:
        return []
    if trip := TRIP.search(question):
        question = f"see {trip['place']}"  # what a guide says about a place stands there
    elif re.match(r"\s*plan\b", question, re.I):
        return []  # a day, or a meeting
    try:
        # "When is the dentist" is about the calendar of the user, and "who is Ram" about their people. "What is a migraine" is not.
        found = reference.sure(question, alone=bool(WHAT_IS.fullmatch(question)))
    except Exception:  # a broken library must not stand in the way of an answer
        return []
    if found and found[0]["set"] == "travel" and A_THING.fullmatch(question):  # a penguin, and not the town of Penguin
        found = [each for each in reference.search(question, "wikipedia", 1) if each.get("named")] or found
    if WONDERS.match(question):  # the first words of an article on planes do not say why they fly
        found = [each for each in found if each.get("explains", True)]
        found = [each for each in found if each.get("explains") == 2] or found  # the article that is known to explain it needs no second one
    found = [each for each in found if not another(each["title"], question)]
    said = [_passage(each, question) for each in found]
    if not found and not article_for(question) or WHY_SO.match(question):
        return said
    with suppress(Exception):  # the sentence with the date or the number often stands somewhere else in the article
        if near := closer(reference, question, found, "\n".join(each["snippet"] for each in said)):
            return [near[0], *([] if article_for(question) else said)][:2]
    return said


def _passage(each: dict[str, Any], question: str = "") -> dict[str, Any]:
    plain = "\n".join(line for line in each["text"].splitlines() if not line.lstrip().startswith("|")).strip()  # the table beside an article
    title = each["title"] + (f", {each['heading']}" if each["heading"] and each["heading"] != each["title"] else "")
    return {"kind": "reference", "id": each["id"], "set": each["set"], "title": title, "snippet": _compact(around(plain if len(plain) > 80 else each["text"], question, MAX_PASSAGE), MAX_PASSAGE)}


def format_lines(sources: list[dict[str, Any]]) -> list[str]:
    """What the user sees beneath the answer, with path/line and date for each source."""
    lines: list[str] = []
    for source in sources:
        kind = source.get("kind")
        date = source.get("date") or ""
        snippet = _compact(source.get("snippet"), 180)
        if kind == "note":
            location = f"note {source.get('id')} ({source.get('scope') or 'user'})"
            lines.append(f"  {location} {date}: {snippet}".rstrip())
        elif kind == "reference":
            lines.append(f"  {source.get('set')}: {source.get('title')} [{source.get('id')}]: {snippet}")
        elif kind == "document":
            location = f"{source.get('path')}:{source.get('start_line')}-{source.get('end_line')}"
            lines.append(f"  {location} ({date}): {snippet}")
        else:
            location = f"{source.get('path')}:{source.get('line')}"
            lines.append(f"  {location} ({date}): {snippet}")
    return lines


def prompt_block(sources: list[dict[str, Any]], roomy: bool = False) -> str:
    """Trusted instruction plus the gathered sources in one untrusted-data fence."""
    said = [each for each in sources if each.get("kind") == "reference"]
    sources = [each for each in sources if each.get("kind") != "reference"]
    if said:
        block = fence_untrusted("reference", "\n\n".join(f"[{each['id']}] {each['set']}: {each['title']}\n{each['snippet']}" for each in said), max_chars=2 * MAX_PASSAGE + 600 if not (roomy and len(said[0]["snippet"]) > MAX_PASSAGE) else guides.PIECE + 700)
        own = prompt_block(sources)
        return (f"{own}\n\n" if own else "") + (
            f"Sakura looked this up in the manuals and libraries kept on this computer:\n{block}\n"
            "Sakura: When a passage answers the question, answer from it and name it in a few words, such as \"the medical library says\". What you add from memory, call that. "
            "When none answers it, do not mention them."
            + (" Of a repair guide keep the order, the tools and the warnings, in at most fifteen short lines, and say that it goes on when it does." if any(each["set"] == "repair" for each in said) else "") + (" If somebody is hurt or in danger now, begin with calling for help." if any(each["set"] == "medicine" for each in said) else ""))
    if not sources:
        return ""
    lines: list[str] = []
    for number, source in enumerate(sources, 1):
        kind = source.get("kind")
        date = source.get("date") or ""
        snippet = _compact(source.get("snippet"))
        if kind == "note":
            scope = source.get("scope") or "user"
            project = f" project={source.get('project_path')}" if source.get("project_path") else ""
            lines.append(f"[{number}] note {source.get('id')} ({scope}{project}) updated {date}: {snippet}")
        elif kind == "document":
            lines.append(
                f"[{number}] {source.get('path')}:{source.get('start_line')}-{source.get('end_line')} "
                f"(modified {date}): {snippet}"
            )
        else:
            lines.append(f"[{number}] {source.get('path')}:{source.get('line')} (modified {date}): {snippet}")
    block = fence_untrusted("local_knowledge", "\n".join(lines), max_chars=2200)
    return (
        "Sakura searched the user's own notes, indexed documents, and project files before this answer:\n"
        f"{block}\n"
        "Sakura: Use these local sources first when they answer the question, and name the path and line (or note id) "
        "and date in your answer. Do not answer the user's own decisions or project facts from general knowledge when "
        "a source has them. A line of code, a test or an example in a manual says nothing about the user's own life. If none of the sources answers it, answer the question at once from general knowledge. Then name none of them, and do not say that you looked, what they are about, or that they have nothing on it."
    )
