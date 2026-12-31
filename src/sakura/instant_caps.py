"""Read-only built-ins for instant answers: ports, installed programs, lookups, media commands and numbers.

They are matched by examples without a model (not listed in the fixed prompt), and run only through the executor and policy.
"""

import json
import os
import re
import shutil
import time
from contextlib import suppress
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .plural import many
from .knowledge import is_example
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path
from .documents import citation_text
from .memory import MemoryError as NoteError
from .verify import VerificationResult

PROC = Path("/proc")
SKIP_DIRS = frozenset(
    {
        ".git", ".hg", ".svn", ".ssh", ".gnupg", ".aws", ".kube", ".docker", ".config", ".local",
        ".cache", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", "target",
        ".mypy_cache", ".pytest_cache", ".ruff_cache", "site-packages",
    }
)
TEXT_SUFFIXES = frozenset({".md", ".txt", ".org", ".rst", ".adoc", ".csv", ".tsv", ".json", ".toml", ".yml", ".yaml", ".log", ".py"})
METADATA = "metadata"
MEDIA_EXTS = frozenset({"mp4", "mkv", "webm", "mov", "avi", "mp3", "wav", "flac", "ogg", "opus", "aac", "m4a", "png", "jpg", "jpeg", "webp", "gif", "bmp", "tiff", "svg"})
MEDIA_TARGETS = {
    "mp3": "ogg", "wav": "flac", "flac": "wav", "ogg": "mp3", "opus": "mp3", "aac": "mp3", "m4a": "mp3",
    "mp4": "webm", "mkv": "mp4", "webm": "mp4", "mov": "mp4", "avi": "mp4",
    "png": "jpg", "jpg": "png", "jpeg": "png", "webp": "png", "gif": "png", "bmp": "png", "tiff": "png",
}
TARGET_FORMATS = ("opus", "mp3", "wav", "flac", "ogg", "aac", "mp4", "webm", "gif", "png", "jpg", "webp")


def _human_bytes(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "unknown"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(number) < 1024 or unit == "TiB":
            return f"{number:.0f} {unit}" if unit == "B" else f"{number:.1f} {unit}"
        number /= 1024
    return f"{number:.1f} TiB"


# ---------------------------------------------------------------------------
# ports


def _port_of(address: str) -> int | None:
    try:
        return int(address.rsplit(":", 1)[1], 16)
    except (IndexError, ValueError):
        return None


def _proc_owners(proc: Path) -> dict[str, list[dict[str, Any]]]:
    owners: dict[str, list[dict[str, Any]]] = {}
    try:
        process_dirs = [entry for entry in proc.iterdir() if entry.name.isdigit()]
    except OSError:
        return owners
    for entry in process_dirs:
        try:
            name = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
            fd_dir = entry / "fd"
            for fd in fd_dir.iterdir():
                try:
                    target = os.readlink(fd)
                except OSError:
                    continue
                if target.startswith("socket:[") and target.endswith("]"):
                    inode = target[8:-1]
                    owners.setdefault(inode, []).append({"pid": int(entry.name), "name": name})
        except OSError:
            continue  # hidden processes of other users or processes that ended
    return owners


def _listeners(proc: Path | None = None) -> list[dict[str, Any]]:
    proc = PROC if proc is None else proc
    found: dict[int, dict[str, Any]] = {}
    for table, protocol in (("tcp", "tcp"), ("tcp6", "tcp6")):
        path = proc / "net" / table
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) < 10 or parts[3] != "0A":  # 0A is TCP LISTEN
                continue
            port = _port_of(parts[1])
            if port is None:
                continue
            item = found.setdefault(port, {"port": port, "protocols": set(), "inodes": set()})
            item["protocols"].add(protocol)
            if parts[9] and parts[9] != "0":
                item["inodes"].add(parts[9])
    owners = _proc_owners(proc)
    result = []
    for port in sorted(found):
        item = found[port]
        processes: list[dict[str, Any]] = []
        seen: set[tuple[int, str]] = set()
        for inode in sorted(item["inodes"]):
            for owner in owners.get(inode, []):
                key = (owner["pid"], owner["name"])
                if key not in seen:
                    seen.add(key)
                    processes.append(dict(owner))
        result.append(
            {
                "port": port,
                "protocols": sorted(item["protocols"]),
                "processes": processes,
                "visible": bool(processes),
            }
        )
    return result


def _ports_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    rows = output.get("listeners") if "listeners" in output else [output]
    if not isinstance(rows, list):
        return VerificationResult(False, "port output missing listeners")
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("port"), int) or not 1 <= row["port"] <= 65535:
            return VerificationResult(False, "invalid port record")
        if not isinstance(row.get("processes"), list):
            return VerificationResult(False, "invalid port process list")
        for process in row["processes"]:
            if not isinstance(process, dict) or not isinstance(process.get("pid"), int) or not isinstance(process.get("name"), str):
                return VerificationResult(False, "invalid port process")
    return VerificationResult(True, f"{many(len(rows), 'listening port')} checked")


def _ports_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    everything = _listeners()
    port = args.get("port")
    if port is None:
        return {"listeners": everything}
    found = [row for row in everything if row["port"] == port]
    return {
        "port": port,
        "listening": bool(found),
        "protocols": found[0]["protocols"] if found else [],
        "processes": found[0]["processes"] if found else [],
        "visible": found[0]["visible"] if found else False,
    }


def _ports_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if "port" in args:
        return {"mutates": False, "effect": f"read which process is listening on port {args['port']}"}
    return {"mutates": False, "effect": "read the listening TCP ports"}


def _ports_port_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    port = output.get("port", args.get("port"))
    if not output.get("listening"):
        return f"Nothing is listening on port {port}."
    processes = output.get("processes") or []
    if not processes:
        return f"Port {port} is listening, but the process that owns it is not visible."
    who = ", ".join(f"{item['name']} (pid {item['pid']})" for item in processes[:6])
    return f"Port {port} is used by {who}."


def _ports_list_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    rows = output.get("listeners") or []
    if not rows:
        return "Nothing is listening on a TCP port."
    parts = []
    for row in rows[:20]:
        names = [item["name"] for item in row.get("processes", [])[:2]]
        parts.append(f"{row['port']}" + (f" ({', '.join(names)})" if names else ""))
    more = f" and {len(rows) - 20} more" if len(rows) > 20 else ""
    return "Listening TCP ports: " + ", ".join(parts) + more + "."


def ports_capabilities() -> list[Capability]:
    port_spec = ArgSpec("int", "TCP port number", required=True, min_value=1, max_value=65535)
    return [
        Capability(
            id="ports.port",
            description="Show which process is listening on a TCP port on this computer.",
            args={"port": port_spec},
            risk=frozenset({"read"}),
            permission="read /proc to see what listens on a port",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_ports_preview,
            run_fn=_ports_run,
            verify_fn=_ports_verify,
            timeout_s=5.0,
            on_shelf=True,
            examples=(
                ("what is using port 8080", {"port": 8080}),
                ("which process is listening on 8080", {"port": 8080}),
                ("which process is listening on port 8080", {"port": 8080}),
                ("what is on port 3000", {"port": 3000}),
                ("anything listening on port 5432", {"port": 5432}),
                ("what is using port 443", {"port": 443}),
                ("which process is using port 8080", {"port": 8080}),
                ("what process is on port 8080", {"port": 8080}),
                ("who is listening on port 8080", {"port": 8080}),
                ("what is listening on port 8080", {"port": 8080}),
                ("is port 8080 in use", {"port": 8080}),
                ("is port 8080 listening", {"port": 8080}),
                ("is anything on port 8080", {"port": 8080}),
                ("what is running on port 8080", {"port": 8080}),
                ("which process uses port 8080", {"port": 8080}),
                ("what service is on port 80", {"port": 80}),
                ("what is using port 80", {"port": 80}),
                ("what is bound to port 8080", {"port": 8080}),
                ("is anything running on port 8080", {"port": 8080}),
                ("what process is on 8080", {"port": 8080}),
                ("check port 8080", {"port": 8080}),
            ),
            aliases=(("port", "ports"),),
            answer_fn=_ports_port_answer,
        ),
        Capability(
            id="ports.listening",
            description="List the TCP ports that are listening on this computer.",
            args={},
            risk=frozenset({"read"}),
            permission="read /proc to list listening ports",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_ports_preview,
            run_fn=_ports_run,
            verify_fn=_ports_verify,
            timeout_s=5.0,
            on_shelf=True,
            examples=(
                ("which ports are listening", {}),
                ("which ports are open", {}),
                ("which ports are in use", {}),
                ("what ports are open", {}),
                ("show listening ports", {}),
                ("listening ports", {}),
                ("what ports are in use", {}),
                ("list open ports", {}),
                ("check listening ports", {}),
            ),
            aliases=(("port", "ports"),),
            answer_fn=_ports_list_answer,
        ),
    ]


# ---------------------------------------------------------------------------
# installed programs


def _installed_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    program = args["program"]
    path = shutil.which(program, path=ctx.env.get("PATH"))
    return {"program": program, "installed": path is not None, "path": path}


def _installed_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    program = output.get("program")
    installed = output.get("installed")
    path = output.get("path")
    if program != args["program"] or not isinstance(installed, bool):
        return VerificationResult(False, "installed program record invalid")
    if installed:
        if not isinstance(path, str) or not Path(path).is_file() or not os.access(path, os.X_OK):
            return VerificationResult(False, f"program path does not exist: {path}")
        return VerificationResult(True, f"{program} is at {path}")
    if path is not None:
        return VerificationResult(False, "a program that is not installed has no path")
    found = shutil.which(program, path=ctx.env.get("PATH"))
    if found is not None:
        return VerificationResult(False, f"{program} was found at {found} after all")
    return VerificationResult(True, f"{program} is not installed")


def _installed_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": f"look for {args['program']} on PATH"}


def _installed_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    program = output["program"]
    if output.get("installed"):
        return f"{program} is installed at {output.get('path')}."
    return f"{program} is not installed."


def installed_capability() -> Capability:
    return Capability(
        id="programs.installed",
        description="Show whether a program is installed and where it is.",
        args={
            "program": ArgSpec(
                "str", "program name", required=True, pattern=r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}"
            )
        },
        risk=frozenset({"read"}),
        permission="look up a program name on PATH",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_installed_preview,
        run_fn=_installed_run,
        verify_fn=_installed_verify,
        timeout_s=5.0,
        on_shelf=True,
        examples=(
            ("is ffmpeg installed", {"program": "ffmpeg"}),
            ("is git installed", {"program": "git"}),
            ("do i have git installed", {"program": "git"}),
            ("do you have docker installed", {"program": "docker"}),
            ("is the git program installed", {"program": "git"}),
            ("is vim installed", {"program": "vim"}),
            ("is firefox installed", {"program": "firefox"}),
            ("is git available", {"program": "git"}),
            ("is ffmpeg available", {"program": "ffmpeg"}),
            ("is nginx installed", {"program": "nginx"}),
        ),
        answer_fn=_installed_answer,
    )


# ---------------------------------------------------------------------------
# where is X / find notes about X


def _lookup_terms(query: str) -> list[str]:
    return [word for word in re.findall(r"[^\W_]+", query.casefold()) if word not in {"my", "the", "a", "an", "of", "for", "about", "now"}]


def _of_sakura(folder: Path, root: Path) -> bool:
    """Whether this is a copy of her own source. The guide has examples such as "The spare key is with Asha", which say nothing about the owner."""
    return any((each / "src/sakura/instant_caps.py").is_file() for each in (folder, *folder.parents) if each == root or root in each.parents)


def _lookup_files(ctx: CapabilityContext, query: str, terms: list[str]) -> tuple[list[dict[str, Any]], bool]:
    roots: list[Path] = []
    for candidate in (Path.home(), Path(ctx.cwd)):
        try:
            resolved = candidate.resolve(strict=False)
        except OSError:
            continue
        if resolved.is_dir() and all(resolved != each for each in roots):
            roots.append(resolved)
    files: list[dict[str, Any]] = []
    line_hits: list[dict[str, Any]] = []
    scanned = content_scanned = 0
    for root in roots:
        for current, dirs, names in os.walk(root, followlinks=False):
            depth = len(Path(current).relative_to(root).parts)
            own = _of_sakura(Path(current), root)
            dirs[:] = sorted(
                name for name in dirs
                if depth < 3 and not name.startswith(".") and name not in SKIP_DIRS
                and not is_sensitive_path(Path(current) / name)
            )
            for filename in sorted(names):
                path = Path(current) / filename
                if path.is_symlink():
                    continue
                try:
                    resolved = path.resolve(strict=False)
                    resolved.relative_to(root)
                except (OSError, ValueError):
                    continue
                if is_sensitive_path(path) or is_sensitive_path(resolved):
                    continue
                scanned += 1
                if scanned > 4000:
                    break
                lower = filename.casefold()
                if terms and (query.casefold() in lower or all(term in lower for term in terms)):
                    score = 0 if lower == query.casefold() else 1 if lower.startswith(query.casefold()) else 2
                    files.append({"kind": "file", "path": str(path), "name": filename, "_score": (score, depth, str(path))})
                if (
                    len(line_hits) < 5
                    and content_scanned < 120
                    and path.suffix.lower() in TEXT_SUFFIXES
                    and not is_example(path)
                    and not own
                    and terms
                ):
                    try:
                        if path.stat().st_size > 128 * 1024:
                            continue
                    except OSError:
                        continue
                    content_scanned += 1
                    try:
                        text = path.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    for number, line in enumerate(text.splitlines(), 1):
                        # "the helpline of my insurance": one word is the name of the file, the other is in it
                        if any(term in (low := line.casefold()) for term in terms) and all(term in low or term in lower for term in terms):
                            line_hits.append({"kind": "line", "path": str(path), "line": number, "text": line.strip()[:200]})
                            if len(line_hits) >= 5:
                                break
            if scanned > 4000:
                break
    if not files and scanned > 4000 and terms:  # a large home: the names alone are looked at faster
        files = [{"kind": "file", "path": path, "name": Path(path).name, "_score": (3, 0, path)} for path in named(terms, ends=("",)) if all(term in Path(path).name.casefold() for term in terms)]
    files.sort(key=lambda item: item["_score"])
    for item in files:
        item.pop("_score", None)
    named = {item["path"] for item in files}
    hits = [item for item in line_hits if item["path"] not in named]
    # A path without the query in its name still helps when the text has it, after direct name matches.
    return [*files[:6], *hits[:3]], scanned > 4000


READABLE = (".pdf", ".docx", ".odt", ".epub", ".xlsx", ".ods", ".txt", ".md", ".csv")
PAPERS = ("Documents", "Downloads", "Desktop", "Pictures")  # where people keep them; a home with projects has tens of thousands of other files


def named(words: list[str], most: int = 4, seconds: float = 0.7, ends: tuple[str, ...] = READABLE) -> list[str]:
    """Files of the owner with one of these words in their names: those with more of the words first, then the newest. Only names are looked at."""
    home, until = Path.home(), time.monotonic() + seconds
    found: dict[str, tuple[int, float]] = {}
    for root in (*(home / each for each in PAPERS), home):
        for current, dirs, names in os.walk(root, followlinks=False):
            depth = len(Path(current).relative_to(root).parts)
            dirs[:] = [each for each in dirs if depth < 4 and not each.startswith(".") and each not in SKIP_DIRS and not (current == str(home) and each in PAPERS)]
            for name in names:
                lower = name.casefold()
                if name.startswith(".") or not lower.endswith(ends) or not (many := sum(word in lower for word in words)):
                    continue
                path = Path(current) / name
                if path.is_symlink() or is_sensitive_path(path) or is_example(path) or str(path) in found:
                    continue
                with suppress(OSError):
                    found[str(path)] = (many, path.stat().st_mtime)
            if time.monotonic() > until:
                break
        if len(found) >= most or time.monotonic() > until:  # what lies among the papers comes before what lies among the projects
            break
    return sorted(found, key=lambda each: found[each], reverse=True)[:most]


def files_that_may_say(ctx: CapabilityContext, query: str) -> dict[str, Any]:
    """For a search that found nothing: the owner's files with one of the words in their names. "Rent" is in "Rental contract.pdf"."""
    found = named([each for each in _lookup_terms(query) if len(each) >= 4][:4])
    return {"files_that_may_say_it": found, "next": "read the one that fits with files.read before you answer that nothing is known"} if found else {}


def _lookup_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    query = args["query"]
    terms = _lookup_terms(query)
    file_results, truncated = _lookup_files(ctx, query, terms)
    note_results: list[dict[str, Any]] = []
    if ctx.memory is not None:
        try:
            for item in ctx.memory.search(query, limit=5):
                content = str(item.get("content", ""))
                line = next((row.strip() for row in content.splitlines() if any(term in row.casefold() for term in terms)), content.strip())
                note_results.append(
                    {"kind": "note", "id": item.get("id"), "text": line[:200], "scope": item.get("scope")}
                )
        except Exception:
            note_results = []
    document_results: list[dict[str, Any]] = []
    indexed = False
    if ctx.documents is not None:
        try:
            indexed = bool(ctx.documents.list_roots())
            if indexed:
                found = ctx.documents.search(query, limit=5, use_embeddings=False, cwd=ctx.cwd)
                for item in found.get("results", []):
                    document_results.append(
                        {
                            "kind": "document",
                            "path": item["path"],
                            "start_line": item["start_line"],
                            "end_line": item["end_line"],
                            "citation": item["citation"],
                            "snippet": str(item.get("snippet", ""))[:200],
                        }
                    )
        except Exception:
            document_results = []
    # A thing with its place on record comes first: "where is my passport" is seldom about a file.
    record_results: list[dict[str, Any]] = []
    if ctx.records is not None and terms:
        for item in ctx.records.list(words=" ".join(terms))[:20]:
            place = item["fields"].get("place") or item["fields"].get("file")
            if place:
                record_results.append({"kind": "record", "id": item["id"], "text": f"{item['title']}: {place}"[:200]})
        for item in ctx.records.list(words=" ".join(terms))[:20]:  # what is only called so: "the gate thing" is a task
            if all(each["id"] != item["id"] for each in record_results) and all(term in item["title"].casefold() for term in terms):
                record_results.append({"kind": "record", "id": item["id"], "text": f"{item['title']} ({item['kind']}" + (f", due {item['next_due']}" if item.get("next_due") else "") + ")"})
    # A file that is called so: "the invoice from Himal Traders", also when some other file has these words in it.
    called = [each for each in named([each for each in terms if len(each) >= 4][:4]) if sum(term in Path(each).name.casefold() for term in terms) >= 2]
    name_results = [{"kind": "file", "path": each, "line": 0, "text": f"called {Path(each).name}: read it with files.read"} for each in called[:2]]
    file_results = [each for each in file_results if each.get("path") not in called[:2] or each["kind"] != "file"]
    results = [*record_results[:3], *name_results, *document_results[:3], *note_results[:3], *file_results[:6]]
    return {
        "query": query,
        "results": results,
        "documents_indexed": indexed,
        "truncated": truncated,
        "found": bool(results),
    }


def _lookup_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    results = output.get("results")
    if not isinstance(results, list):
        return VerificationResult(False, "lookup results missing")
    for item in results:
        kind = item.get("kind")
        if kind == "record":
            known = {each["id"]: each["title"] for each in ctx.records.list()} if ctx.records is not None else {}
            if not str(item.get("text", "")).startswith(known.get(item.get("id"), "\0")[:200]):
                return VerificationResult(False, f"record result is not there: #{item.get('id')}")
        elif kind == "file":
            path = Path(str(item.get("path", "")))
            if is_sensitive_path(path) or not path.is_file():
                return VerificationResult(False, f"file result is not there: {path}")
        elif kind == "line":
            path = Path(str(item.get("path", "")))
            number = item.get("line")
            if is_sensitive_path(path) or not path.is_file() or not isinstance(number, int) or number < 1:
                return VerificationResult(False, f"line result invalid: {item}")
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                return VerificationResult(False, f"line result unreadable: {path}")
            if number > len(lines) or lines[number - 1].strip()[:200] != str(item.get("text", "")):
                return VerificationResult(False, f"line result does not stand in {path}:{number}")
        elif kind == "note":
            if ctx.memory is None:
                return VerificationResult(False, "memory store is not available")
            try:
                saved = ctx.memory.get(item.get("id"))["content"]
            except (NoteError, TypeError):
                return VerificationResult(False, f"note {item.get('id')} is not there")
            if str(item.get("text", "")) not in saved:
                return VerificationResult(False, f"note {item.get('id')} does not say that")
        elif kind == "document":
            path = str(item.get("path", ""))
            start, end = item.get("start_line"), item.get("end_line")
            if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end < start:
                return VerificationResult(False, "document result line range invalid")
            if item.get("citation") != citation_text(path, start, end):
                return VerificationResult(False, "document result citation invalid")
            if ctx.documents is None or not ctx.documents.holds(path, start, end, str(item.get("snippet", ""))):
                return VerificationResult(False, f"the index does not hold {item.get('citation')} with that text")
        else:
            return VerificationResult(False, f"unknown result kind: {kind!r}")
    return VerificationResult(True, f"lookup found {many(len(results), 'verified result')}", {"count": len(results)})


def _lookup_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": f"look for {args['query']!r} in file names, notes and indexed documents"}


def _lookup_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str] | None:
    results = output.get("results") or []
    if not results:
        return None
    lines: list[str] = []
    for item in results[:8]:
        if item["kind"] == "file":
            lines.append(f"file: {item['path']}")
        elif item["kind"] == "line":
            lines.append(f"{item['path']}:{item['line']}: {item['text']}")
        elif item["kind"] == "note":
            lines.append(f"note {item['id']}: {item['text']}")
        elif item["kind"] == "record":
            lines.append(f"{item['text']} (record #{item['id']})")
        elif item["kind"] == "document":
            lines.append(f"{item['citation']}: {item['snippet']}")
    if len(results) > 8:
        lines.append(f"... and {len(results) - 8} more")
    return lines


def lookup_capability() -> Capability:
    return Capability(
        id="lookup.find",
        description="Where or what something is: a thing, task or bill of the owner by its name, a file, a note or a line in a document.",
        args={
            "query": ArgSpec(
                "str", "name or words", required=True, pattern=r"(?!-).{1,100}"
            )
        },
        risk=frozenset({"read"}),
        permission="read local file names, notes and the opt-in document index",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_lookup_preview,
        run_fn=_lookup_run,
        verify_fn=_lookup_verify,
        timeout_s=10.0,
        on_shelf=True,
        examples=(
            ("where is my cv", {"query": "cv"}),
            ("where did i save my cv", {"query": "cv"}),
            ("where did i put my tax documents", {"query": "tax documents"}),
            ("where are my tax documents", {"query": "tax documents"}),
            ("where is my tax documents", {"query": "tax documents"}),
            ("where is the file report", {"query": "report"}),
            ("where is the report file", {"query": "report"}),
            ("find notes about deploy", {"query": "deploy"}),
            ("find my cv", {"query": "cv"}),
            ("find tax documents", {"query": "tax documents"}),
            ("where did i save my tax documents", {"query": "tax documents"}),
            ("find deploy notes", {"query": "deploy"}),
            ("where is the report", {"query": "report"}),
            ("where is my report", {"query": "report"}),
            ("where can i find my cv", {"query": "cv"}),
            ("where is my tax document", {"query": "tax documents"}),
            ("search notes for deploy", {"query": "deploy"}),
            ("find documents about deploy", {"query": "deploy"}),
        ),
        aliases=(("on", "about"), ("regarding", "about"), ("locate", "find"), ("search", "find")),
        phrases=("where did i put", "where is my", "कहाँ"),
        model_local_only=True,
        answer_fn=_lookup_answer,
    )


# ---------------------------------------------------------------------------
# convert this file: show the command, run nothing


def _media_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "show what can be converted in this folder and the command, without running it"}


def _media_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    folder = Path(ctx.cwd)
    files: list[dict[str, Any]] = []
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        entries = []
    for path in entries:
        if path.name.startswith(".") or not path.is_file() or is_sensitive_path(path):
            continue
        ext = path.suffix.lower().lstrip(".")
        if ext not in MEDIA_EXTS:
            continue
        target = args.get("format") or MEDIA_TARGETS.get(ext, "mp3")
        if target == ext and args.get("format") is None:
            target = "mp3" if ext != "mp3" else "ogg"
        quoted = json.dumps(path.name)
        command = f"?music convert {quoted} to {target}"
        files.append({"name": path.name, "format": target, "command": command})
        if len(files) >= 10:
            break
    return {"folder": str(folder), "files": files}


def _media_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    folder = Path(str(output.get("folder", "")))
    files = output.get("files")
    if not folder.is_dir() or not isinstance(files, list):
        return VerificationResult(False, "convertible file list invalid")
    for item in files:
        if not isinstance(item, dict):
            return VerificationResult(False, "convertible file record invalid")
        path = folder / str(item.get("name", ""))
        if not path.is_file() or path.name.startswith(".") or is_sensitive_path(path):
            return VerificationResult(False, f"not a convertible file here: {path}")
        if path.suffix.lower().lstrip(".") not in MEDIA_EXTS:
            return VerificationResult(False, f"not a media file: {path}")
        if f'"{path.name}"' not in str(item.get("command", "")) and json.dumps(path.name) not in str(item.get("command", "")):
            return VerificationResult(False, f"command does not quote the file name: {item.get('command')}")
    return VerificationResult(True, f"{many(len(files), 'convertible file')} in {folder}")


def _media_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str | list[str]:
    files = output.get("files") or []
    if not files:
        return "No media files are in this folder."
    lines = []
    for item in files:
        lines.append(f"Convert: {item['name']}")
        lines.append(f"  {item['command']}")
    lines.append("Nothing was run.")
    return lines


def media_capability() -> Capability:
    return Capability(
        id="media.suggest",
        description="Name media files here and print a conversion command, running nothing.",
        args={
            "format": ArgSpec(
                "str",
                "target format",
                choices=TARGET_FORMATS,
            )
        },
        risk=frozenset({"read"}),
        permission="list media files in the current folder and print a command",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_media_preview,
        run_fn=_media_run,
        verify_fn=_media_verify,
        timeout_s=5.0,
        on_shelf=True,
        examples=(
            ("convert this file", {}),
            ("convert this file to mp3", {"format": "mp3"}),
            ("convert this file to opus", {"format": "opus"}),
            ("convert this file to mp4", {"format": "mp4"}),
            ("convert this file to png", {"format": "png"}),
            ("convert the file to ogg", {"format": "ogg"}),
            ("convert the file", {}),
            ("convert this media file", {}),
            ("convert the media file", {}),
        ),
        answer_fn=_media_answer,
    )


# ---------------------------------------------------------------------------
# numbers: arithmetic, percentages, sums, counting, dates, units


NUMBER_PATTERN = r"[+-]?\d+(?:\.\d+)?"
DATE_PATTERN = r"[A-Za-z0-9 /-]{1,40}"


def _decimal(text: str) -> Decimal:
    raw = str(text).strip().lower().replace(",", "").replace("percent", "").replace("%", "").strip()
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", raw):
        raise ValueError(raw)
    return Decimal(raw)


def _format_decimal(value: Decimal) -> str:
    if value == value.to_integral_value():
        return str(int(value))
    try:
        rounded = value.quantize(Decimal("0.000001"))
    except InvalidOperation:
        rounded = value
    text = format(rounded.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _arithmetic_capability() -> Capability:
    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        left, right = Decimal(args["left"]), Decimal(args["right"])
        op = args["operation"]
        if op == "plus":
            value = left + right
        elif op == "minus":
            value = left - right
        elif op == "times":
            value = left * right
        else:
            if right == 0:
                raise CapabilityError("cannot divide by zero")
            value = left / right
        return {"left": args["left"], "right": args["right"], "operation": op, "result": _format_decimal(value)}

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        try:
            left, right = Decimal(str(output["left"])), Decimal(str(output["right"]))
            op = output["operation"]
            expected = {"plus": left + right, "minus": left - right, "times": left * right}.get(op)
            if op == "divided":
                expected = left / right if right != 0 else None
            if expected is None or _format_decimal(expected) != str(output.get("result")):
                return VerificationResult(False, "arithmetic result does not match its operands")
        except (KeyError, InvalidOperation, ValueError, ZeroDivisionError):
            return VerificationResult(False, "arithmetic result invalid")
        return VerificationResult(True, f"{output['left']} {op} {output['right']} = {output['result']}")

    def answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
        words = {"plus": "plus", "minus": "minus", "times": "times", "divided": "divided by"}
        return f"{output['left']} {words.get(output['operation'], output['operation'])} {output['right']} = {output['result']}."

    return Capability(
        id="numbers.arithmetic",
        description="Add, subtract, multiply or divide numbers.",
        args={
            "left": ArgSpec("str", "first number", required=True, pattern=NUMBER_PATTERN),
            "right": ArgSpec("str", "second number", required=True, pattern=NUMBER_PATTERN),
            "operation": ArgSpec("str", "operation", required=True, choices=("plus", "minus", "times", "divided")),
        },
        risk=frozenset({"read"}),
        permission="calculate two numbers",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": "calculate with two numbers"},
        run_fn=run,
        verify_fn=verify,
        timeout_s=5.0,
        on_shelf=True,
        examples=(
            ("what is 12 plus 7", {"left": "12", "right": "7", "operation": "plus"}),
            ("what is 12 minus 5", {"left": "12", "right": "5", "operation": "minus"}),
            ("what is 12 times 7", {"left": "12", "right": "7", "operation": "times"}),
            ("what is 12 divided by 4", {"left": "12", "right": "4", "operation": "divided"}),
            ("what is 9 plus 11", {"left": "9", "right": "11", "operation": "plus"}),
            ("what is 48271 times 9137", {"left": "48271", "right": "9137", "operation": "times"}),
            ("divide 20 by 4", {"left": "20", "right": "4", "operation": "divided"}),
            ("multiply 12 by 7", {"left": "12", "right": "7", "operation": "times"}),
        ),
        aliases=(
            ("over", "divided"),
            ("multiplied", "times"),
            ("multiply", "times"),
            ("add", "plus"),
            ("subtract", "minus"),
            ("multiply", "times"),
            ("divide", "divided"),
        ),
        answer_fn=answer,
    )


def _percent_capability() -> Capability:
    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        percent = _decimal(str(args["percent"]))
        value = _decimal(str(args["value"]))
        result = value * percent / Decimal(100)
        return {"percent": _format_decimal(percent), "value": _format_decimal(value), "result": _format_decimal(result)}

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        try:
            expected = _decimal(str(output["value"])) * _decimal(str(output["percent"])) / Decimal(100)
            if _format_decimal(expected) != str(output.get("result")):
                return VerificationResult(False, "percentage result does not match")
        except (KeyError, InvalidOperation, ValueError):
            return VerificationResult(False, "percentage result invalid")
        return VerificationResult(True, f"{output['percent']}% of {output['value']} is {output['result']}")

    def answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
        return f"{output['percent']}% of {output['value']} is {output['result']}."

    return Capability(
        id="numbers.percent",
        description="Work out a percentage of a number.",
        args={
            "percent": ArgSpec("str", "percentage", required=True, pattern=r"\d+(?:\.\d+)?%?"),
            "value": ArgSpec("str", "number", required=True, pattern=NUMBER_PATTERN),
        },
        risk=frozenset({"read"}),
        permission="calculate a percentage",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": "calculate a percentage"},
        run_fn=run,
        verify_fn=verify,
        timeout_s=5.0,
        on_shelf=True,
        examples=(
            ("what is 17.5% of 23480", {"percent": "17.5%", "value": "23480"}),
            ("what is 20 percent of 80", {"percent": "20", "value": "80"}),
            ("what is 15 percent of 60", {"percent": "15", "value": "60"}),
            ("what is 10% of 50", {"percent": "10%", "value": "50"}),
        ),
        answer_fn=answer,
    )


def _sum_capability() -> Capability:
    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        total = Decimal(args["a"]) + Decimal(args["b"])
        return {"a": args["a"], "b": args["b"], "result": _format_decimal(total)}

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        try:
            expected = _format_decimal(Decimal(str(output["a"])) + Decimal(str(output["b"])))
        except (KeyError, InvalidOperation, ValueError):
            return VerificationResult(False, "sum invalid")
        if expected != output.get("result"):
            return VerificationResult(False, "sum does not add up")
        return VerificationResult(True, f"{output['a']} + {output['b']} = {output['result']}")

    def answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
        return f"{output['a']} + {output['b']} = {output['result']}."

    return Capability(
        id="numbers.sum",
        description="Add two numbers together.",
        args={
            "a": ArgSpec("str", "first number", required=True, pattern=NUMBER_PATTERN),
            "b": ArgSpec("str", "second number", required=True, pattern=NUMBER_PATTERN),
        },
        risk=frozenset({"read"}),
        permission="add two numbers",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": "add two numbers"},
        run_fn=run,
        verify_fn=verify,
        timeout_s=5.0,
        on_shelf=True,
        examples=(
            ("what is the sum of 12 and 34", {"a": "12", "b": "34"}),
            ("what is the total of 12 and 34", {"a": "12", "b": "34"}),
            ("add 12 and 34", {"a": "12", "b": "34"}),
            ("sum 12 and 34", {"a": "12", "b": "34"}),
            ("sum of 12 and 34", {"a": "12", "b": "34"}),
            ("total of 12 and 34", {"a": "12", "b": "34"}),
        ),
        answer_fn=answer,
    )


def _letters_capability() -> Capability:
    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        text = str(args["text"])
        letter = args.get("letter")
        if letter:
            count = sum(1 for char in text.casefold() if char == str(letter).casefold())
            return {"text": text, "letter": str(letter).lower(), "count": count}
        return {"text": text, "letter": None, "count": sum(1 for char in text if char.isalpha())}

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        text = args["text"]
        if output.get("text") != text:
            return VerificationResult(False, "counted text differs")
        letter = output.get("letter")
        count = sum(1 for char in text.casefold() if char == str(letter).casefold()) if letter else sum(1 for char in text if char.isalpha())
        if output.get("count") != count:
            return VerificationResult(False, "letter count differs")
        return VerificationResult(True, f"{text!r} has {many(count, 'letter')}")

    def answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
        if output.get("letter"):
            return f"{output['text']!r} has {many(output['count'], 'letter')} {output['letter']!r}."
        return f"{output['text']!r} has {output['count']} letters."

    return Capability(
        id="numbers.letters",
        description="Count letters in text or a chosen letter in it.",
        args={
            "text": ArgSpec("str", "text", required=True, pattern=r"(?!-).{1,200}"),
            "letter": ArgSpec("str", "letter to count", pattern=r"[A-Za-z]"),
        },
        risk=frozenset({"read"}),
        permission="count letters",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": "count letters"},
        run_fn=run,
        verify_fn=verify,
        timeout_s=5.0,
        on_shelf=True,
        examples=(
            ("how many letters are in strawberry", {"text": "strawberry"}),
            ("how many letters are in hello world", {"text": "hello world"}),
            ("how many r letters are in strawberry", {"letter": "r", "text": "strawberry"}),
            ("how many r are in strawberry", {"letter": "r", "text": "strawberry"}),
            ("how many r's are in strawberry", {"letter": "r", "text": "strawberry"}),
            ("how many s letters are in strawberry", {"letter": "s", "text": "strawberry"}),
            ("how many letters in strawberry", {"text": "strawberry"}),
            ("how many letters in hello world", {"text": "hello world"}),
            ("how many r letters in strawberry", {"letter": "r", "text": "strawberry"}),
            ("how many r in strawberry", {"letter": "r", "text": "strawberry"}),
            ("how many r's in strawberry", {"letter": "r", "text": "strawberry"}),
            ("how many times does r appear in strawberry", {"letter": "r", "text": "strawberry"}),
            ("how many letters does strawberry have", {"text": "strawberry"}),
            ("how many letters does hello world have", {"text": "hello world"}),
            ("how many r letters does strawberry have", {"letter": "r", "text": "strawberry"}),
        ),
        answer_fn=answer,
    )


def _words_capability() -> Capability:
    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        text = str(args["text"])
        return {"text": text, "count": len(text.split())}

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        if output.get("text") != args["text"] or output.get("count") != len(args["text"].split()):
            return VerificationResult(False, "word count differs")
        return VerificationResult(True, f"{args['text']!r} has {output['count']} words")

    def answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
        return f"{output['text']!r} has {output['count']} word{'' if output['count'] == 1 else 's'}."

    return Capability(
        id="numbers.words",
        description="Count words in a phrase.",
        args={"text": ArgSpec("str", "the phrase itself, never the name of a file", required=True, pattern=r"(?!-)(?!\S+\.[A-Za-z]{1,5}$)(?!(?:(?:my|the|this) )?(?:essay|text|report|thesis|paper|letter|draft|article|document|file|story|notes?)$).{1,200}")},
        risk=frozenset({"read"}),
        permission="count words",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": "count words"},
        run_fn=run,
        verify_fn=verify,
        timeout_s=5.0,
        on_shelf=True,
        examples=(
            ("how many words are in hello world", {"text": "hello world"}),
            ("how many words are in the quick brown fox", {"text": "the quick brown fox"}),
            ("how many words are in this sentence", {"text": "this sentence"}),
            ("count the words in hello world", {"text": "hello world"}),
            ("how many words in hello world", {"text": "hello world"}),
            ("how many words in the quick brown fox", {"text": "the quick brown fox"}),
            ("how many words in this sentence", {"text": "this sentence"}),
            ("how many words does this sentence have", {"text": "this sentence"}),
            ("how many words does hello world have", {"text": "hello world"}),
        ),
        answer_fn=answer,
    )


def _parse_date(text: str) -> date:
    raw = " ".join(str(text).strip().split())
    for fmt in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(raw)


def _days_capability() -> Capability:
    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        try:
            end = _parse_date(args["end"])
            start = _parse_date(args["start"]) if args.get("start") else date.today()
        except ValueError:
            return {"supported": False}
        return {
            "supported": True,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "days": (end - start).days,
        }

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        if output.get("supported") is False:
            return VerificationResult(True, "date could not be read; the model gets the question")
        try:
            start, end = date.fromisoformat(output["start"]), date.fromisoformat(output["end"])
        except (KeyError, ValueError):
            return VerificationResult(False, "date result invalid")
        if output.get("days") != (end - start).days:
            return VerificationResult(False, "day difference differs")
        return VerificationResult(True, f"{output['days']} days from {start} to {end}")

    def answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str | None:
        if output.get("supported") is False:
            return None
        days = output["days"]
        unit = "day" if days == 1 else "days"
        if args.get("start"):
            return f"{days} {unit} between {output['start']} and {output['end']}."
        return f"{days} {unit} until {output['end']}."

    return Capability(
        id="numbers.days",
        description="Count days between dates or until a date.",
        args={
            "start": ArgSpec("str", "first date, or today", pattern=DATE_PATTERN),
            "end": ArgSpec("str", "other date", required=True, pattern=DATE_PATTERN),
        },
        risk=frozenset({"read"}),
        permission="count days between dates",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": "count days between dates"},
        run_fn=run,
        verify_fn=verify,
        timeout_s=5.0,
        on_shelf=True,
        examples=(
            ("how many days between 2024-01-01 and 2025-01-01", {"start": "2024-01-01", "end": "2025-01-01"}),
            ("how many days from 2024-01-01 to 2025-01-01", {"start": "2024-01-01", "end": "2025-01-01"}),
            ("days between 2024-01-01 and 2025-01-01", {"start": "2024-01-01", "end": "2025-01-01"}),
            ("how many days until 2026-12-25", {"end": "2026-12-25"}),
            ("days until 2026-12-25", {"end": "2026-12-25"}),
            ("how many days are between 2024-01-01 and 2025-01-01", {"start": "2024-01-01", "end": "2025-01-01"}),
            ("days from 2024-01-01 to 2025-01-01", {"start": "2024-01-01", "end": "2025-01-01"}),
        ),
        answer_fn=answer,
    )


UNITS: dict[str, tuple[str, Decimal]] = {}
# These are money (`money.rates`) and no units.
CURRENCY = "(?:npr|usd|eur|gbp|inr|chf|aud|cad|sgd|jpy|cny|sar|qar|thb|aed|myr|krw|sek|dkk|hkd|kwd|bhd|omr)"


def _unit_table() -> dict[str, tuple[str, Decimal]]:
    if UNITS:
        return UNITS
    groups = {
        "length": ("m", {
            "mm": "0.001", "millimeter": "0.001", "millimeters": "0.001",
            "cm": "0.01", "centimeter": "0.01", "centimeters": "0.01",
            "m": "1", "meter": "1", "meters": "1",
            "km": "1000", "kilometer": "1000", "kilometers": "1000",
            "in": "0.0254", "inch": "0.0254", "inches": "0.0254",
            "ft": "0.3048", "foot": "0.3048", "feet": "0.3048",
            "yd": "0.9144", "yard": "0.9144", "yards": "0.9144",
            "mi": "1609.344", "mile": "1609.344", "miles": "1609.344",
        }),
        "mass": ("kg", {
            "mg": "0.000001", "g": "0.001", "gram": "0.001", "grams": "0.001",
            "kg": "1", "kilogram": "1", "kilograms": "1", "kilo": "1", "kilos": "1",
            "oz": "0.0283495", "ounce": "0.0283495", "ounces": "0.0283495",
            "lb": "0.453592", "lbs": "0.453592", "pound": "0.453592", "pounds": "0.453592",
        }),
        "time": ("s", {
            "s": "1", "sec": "1", "second": "1", "seconds": "1",
            "min": "60", "minute": "60", "minutes": "60",
            "h": "3600", "hr": "3600", "hour": "3600", "hours": "3600",
            "day": "86400", "days": "86400", "week": "604800", "weeks": "604800",
        }),
        "volume": ("l", {
            "ml": "0.001", "milliliter": "0.001", "milliliters": "0.001",
            "l": "1", "liter": "1", "liters": "1", "litre": "1", "litres": "1",
            "gal": "3.78541", "gallon": "3.78541", "gallons": "3.78541",
        }),
        "data": ("byte", {
            "byte": "1", "bytes": "1", "kb": "1000", "mb": "1000000", "gb": "1000000000", "tb": "1000000000000",
            "kib": "1024", "mib": "1048576", "gib": "1073741824", "tib": "1099511627776",
        }),
        "temperature": ("c", {"c": "1", "celsius": "1", "f": "1", "fahrenheit": "1", "k": "1", "kelvin": "1"}),
    }
    for group, (_base, table) in groups.items():
        for name, factor in table.items():
            UNITS[name] = (group, Decimal(factor))
            if name.endswith(("meter", "meters", "liter", "liters")):  # a model of a recogniser may write it the British way
                UNITS[re.sub(r"er(s?)$", r"re\1", name)] = UNITS[name]
    return UNITS


def _convert_units(amount: Decimal, source: str, target: str) -> Decimal | None:
    table = _unit_table()
    a, b = source.lower(), target.lower()
    if a not in table or b not in table or table[a][0] != table[b][0]:
        return None
    group = table[a][0]
    if group == "temperature":
        celsius = {"c": amount, "f": (amount - Decimal(32)) * Decimal(5) / Decimal(9), "k": amount - Decimal("273.15")}[a[0]]
        return amount if a[0] == b[0] else {"c": celsius, "f": celsius * Decimal(9) / Decimal(5) + Decimal(32), "k": celsius + Decimal("273.15")}[b[0]]
    return amount * table[a][1] / table[b][1]


def _units_capability() -> Capability:
    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        try:
            amount = Decimal(args["amount"])
            result = _convert_units(amount, args["from"], args["to"])
        except (InvalidOperation, ValueError):
            result = None
        if result is None:
            return {"supported": False}
        return {
            "supported": True,
            "amount": _format_decimal(amount),
            "from": args["from"],
            "to": args["to"],
            "result": _format_decimal(result),
        }

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        if output.get("supported") is False:
            return VerificationResult(True, "unit conversion unknown; the model gets the question")
        try:
            expected = _convert_units(Decimal(str(output["amount"])), str(output["from"]), str(output["to"]))
        except (InvalidOperation, ValueError):
            expected = None
        if expected is None or _format_decimal(expected) != str(output.get("result")):
            return VerificationResult(False, "unit conversion does not match")
        return VerificationResult(True, f"{output['amount']} {output['from']} = {output['result']} {output['to']}")

    def answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str | None:
        if output.get("supported") is False:
            return None
        return f"{output['amount']} {output['from']} is {output['result']} {output['to']}."

    return Capability(
        id="numbers.units",
        description="Convert common units of length, mass, time, volume, data or temperature.",
        args={
            "amount": ArgSpec("str", "amount", required=True, pattern=r"[+-]?\d+(?:\.\d+)?"),
            "from": ArgSpec("str", "source unit", required=True, pattern=rf"(?!{CURRENCY}$)[a-z]+"),
            "to": ArgSpec("str", "target unit", required=True, pattern=rf"(?!{CURRENCY}$)[a-z]+"),
        },
        risk=frozenset({"read"}),
        permission="convert units",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": "convert units"},
        run_fn=run,
        verify_fn=verify,
        timeout_s=5.0,
        on_shelf=True,
        examples=(
            ("how many km are in 5 miles", {"amount": "5", "from": "miles", "to": "km"}),
            ("how many miles are in 5 km", {"amount": "5", "from": "km", "to": "miles"}),
            ("how many minutes are in 2 hours", {"amount": "2", "from": "hours", "to": "minutes"}),
            ("convert 5 miles to km", {"amount": "5", "from": "miles", "to": "km"}),
            ("convert 5 km to miles", {"amount": "5", "from": "km", "to": "miles"}),
            ("5 km in miles", {"amount": "5", "from": "km", "to": "miles"}),
            ("what is 5 km in miles", {"amount": "5", "from": "km", "to": "miles"}),
            ("how many km in 5 miles", {"amount": "5", "from": "miles", "to": "km"}),
            ("how many miles in 5 km", {"amount": "5", "from": "km", "to": "miles"}),
            ("how many minutes in 2 hours", {"amount": "2", "from": "hours", "to": "minutes"}),
            ("10 km to miles", {"amount": "10", "from": "km", "to": "miles"}),
            ("convert 10 km to miles", {"amount": "10", "from": "km", "to": "miles"}),
        ),
        aliases=(("kilometres", "km"), ("kilometre", "km"), ("kilometers", "km"), ("kilometer", "km"), ("into", "to")),
        answer_fn=answer,
    )


def numbers_capabilities() -> list[Capability]:
    return [
        _arithmetic_capability(),
        _percent_capability(),
        _sum_capability(),
        _letters_capability(),
        _words_capability(),
        _days_capability(),
        _units_capability(),
    ]


def instant_capabilities() -> list[Capability]:
    return [
        *ports_capabilities(),
        installed_capability(),
        lookup_capability(),
        media_capability(),
        *numbers_capabilities(),
    ]
