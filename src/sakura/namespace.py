"""Deterministic offline routing for the `?` assistant namespace and friendly CLI forms.

Parsing never evaluates shell code. Tokens are already shell-split (or split with
shlex for text) and mapped onto registered typed capabilities.
"""

import re
import shlex
from dataclasses import dataclass, field
from typing import Any

from .builtins import MEDIA_FORMATS, SERVICE_PATTERN

NAMESPACES = ("sakura", "sysadmin", "music", "files", "git", "tidy", "pdf", "undo")
REPORTS = ("why", "recap", "status")
KNOWN_EXTENSIONS = {
    "pdf",
    "doc",
    "docx",
    "txt",
    "md",
    "png",
    "jpg",
    "jpeg",
    "webp",
    "gif",
    "bmp",
    "svg",
    "mp4",
    "mkv",
    "webm",
    "mov",
    "mp3",
    "wav",
    "flac",
    "ogg",
    "opus",
    "aac",
    "m4a",
    "zip",
    "tar",
    "gz",
    "bz2",
    "xz",
    "json",
    "csv",
    "yaml",
    "yml",
    "xml",
    "html",
    "epub",
    "log",
    "py",
    "rs",
    "js",
    "ts",
    "toml",
    "db",
    "sqlite",
    "iso",
    "img",
}


@dataclass
class RouteResult:
    kind: str  # gateway | capability | ask | remember | remember_last | continue | persona | reasoning | message | unknown | manifest | report
    capability_id: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    text: str | None = None
    message: str | None = None
    manifest: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "kind": self.kind,
            "capability_id": self.capability_id,
            "args": self.args,
            "text": self.text,
            "message": self.message,
        }
        if self.manifest is not None:
            payload["manifest"] = self.manifest
        return payload


def _help_unknown(message: str) -> RouteResult:
    return RouteResult(kind="unknown", message=message)


def note_to_remember(words: list[str]) -> str | None:
    """The note in `remember [that] ...`, or None when this is not a request to remember something."""
    if len(words) < 2 or words[0].lower() != "remember" or words[-1].endswith("?"):
        return None
    if words[1].lower() == "to":
        return " ".join(words)
    return " ".join(words[2:] if words[1].lower() == "that" and len(words) > 2 else words[1:])


def remember_this(words: list[str]) -> tuple[bool, str | None]:
    """`remember this` / `remember this as TITLE`: save the previous answer, not literal text."""
    if len(words) < 2 or words[0].lower() != "remember" or words[1].lower() != "this":
        return False, None
    rest = words[2:]
    if not rest:
        return True, None
    if rest[0].lower() == "as" and len(rest) >= 2:
        title = " ".join(rest[1:]).strip().strip("\"'" )
        return True, title or None
    return False, None


def _route_checkup(tokens: list[str]) -> RouteResult:
    if tokens:
        return _help_unknown("usage: ?checkup")
    return RouteResult("capability", "system.checkup", {})


def _route_single_path(capability_id: str, name: str, tokens: list[str]) -> RouteResult:
    if len(tokens) > 1:
        return _help_unknown(f"usage: ?{name} [path]")
    return RouteResult("capability", capability_id, {"path": tokens[0]} if tokens else {})


def _route_log(tokens: list[str]) -> RouteResult:
    if not tokens:
        return _help_unknown("usage: ?log <file or app name>")
    return RouteResult("capability", "log.check", {"target": " ".join(tokens)})


def _route_compare(tokens: list[str]) -> RouteResult:
    if len(tokens) != 2:
        return _help_unknown("usage: ?compare <file1> <file2>")
    return RouteResult("capability", "docs.compare", {"left": tokens[0], "right": tokens[1]})


def _route_work_capability(prefix: str, tokens: list[str], kind: str) -> RouteResult:
    if not tokens:
        return _help_unknown(f"usage: ?{kind} <name> [key=value ...]")
    name = tokens[0]
    if kind == "routine" and not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", name):
        return _help_unknown("routine name must be lowercase letters, digits and hyphens")
    if kind == "local" and not re.fullmatch(r"[a-z][a-z0-9-]{0,23}", name):
        return _help_unknown("local command name must be lowercase letters, digits and hyphens")
    args: dict[str, Any] = {}
    for token in tokens[1:]:
        if "=" not in token:
            return _help_unknown(f"usage: ?{kind} <name> [key=value ...]")
        key, value = token.split("=", 1)
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", key):
            return _help_unknown(f"invalid argument name: {key!r}")
        args[key] = value
    return RouteResult("capability", f"{prefix}.{name}", args)


def _route_undo(tokens: list[str]) -> RouteResult:
    if [each for each in tokens if each.lower().strip(".!") not in ("that", "it", "this", "the", "last", "one", "change", "thing", "please")]:
        return _help_unknown("usage: ?undo")
    return RouteResult("capability", "undo.last", {})


def _route_tidy(tokens: list[str]) -> RouteResult:
    usage = (
        "usage: ?tidy sort <folder> [by kind|extension|date] | "
        "?tidy clean <folder> [--older-than N] [--ext tmp,log] [--max N] | "
        "?tidy convert <folder> to <format>"
    )
    if not tokens:
        return _help_unknown(usage)
    action = tokens[0].lower()
    if action == "sort":
        if len(tokens) == 2:
            return RouteResult("capability", "tidy.sort", {"path": tokens[1]})
        if len(tokens) == 4 and tokens[2].lower() == "by" and tokens[3].lower() in ("kind", "extension", "date"):
            return RouteResult("capability", "tidy.sort", {"path": tokens[1], "by": tokens[3].lower()})
        return _help_unknown(usage)
    if action == "clean":
        if len(tokens) < 2:
            return _help_unknown(usage)
        args: dict[str, Any] = {"path": tokens[1]}
        i = 2
        while i < len(tokens):
            flag = tokens[i].lower()
            if "=" in flag:
                flag, value = flag.split("=", 1)
                i += 1
            else:
                if i + 1 >= len(tokens):
                    return _help_unknown(usage)
                value = tokens[i + 1]
                i += 2
            if flag == "--older-than":
                if not value.isdigit():
                    return _help_unknown("--older-than needs a whole number of days")
                args["older_than_days"] = int(value)
            elif flag == "--max":
                if not value.isdigit():
                    return _help_unknown("--max needs a whole number")
                args["max_files"] = int(value)
            elif flag == "--ext":
                args["extensions"] = [part.strip() for part in value.split(",") if part.strip()]
            else:
                return _help_unknown(usage)
        return RouteResult("capability", "tidy.clean", args)
    if action == "convert":
        if len(tokens) == 4 and tokens[2].lower() == "to":
            fmt = tokens[3].lower()
        elif len(tokens) == 3:
            fmt = tokens[2].lower()
        else:
            return _help_unknown(usage)
        if fmt not in MEDIA_FORMATS:
            return _help_unknown(f"supported formats: {', '.join(sorted(MEDIA_FORMATS))}")
        return RouteResult("capability", "tidy.convert", {"root": tokens[1], "format": fmt})
    return _help_unknown(usage)


def _route_pdf(tokens: list[str]) -> RouteResult:
    usage = "usage: ?pdf merge <output.pdf> <input1.pdf> <input2.pdf> ... | ?pdf split <input.pdf> [output-folder]"
    if len(tokens) >= 4 and tokens[0].lower() == "merge":
        return RouteResult("capability", "pdf.merge", {"output": tokens[1], "inputs": tokens[2:]})
    if len(tokens) in (2, 3) and tokens[0].lower() == "split":
        args = {"input": tokens[1]}
        if len(tokens) == 3:
            args["output"] = tokens[2]
        return RouteResult("capability", "pdf.split", args)
    return _help_unknown(usage)


def _route_sysadmin(tokens: list[str], cwd: str) -> RouteResult:
    if not tokens:
        return _help_unknown("usage: ?sysadmin status | ?sysadmin restart <service>")
    verb = tokens[0].lower()
    if verb in ("status", "state", "show"):
        if len(tokens) == 1:
            return RouteResult("capability", "system.status", {})
        if len(tokens) == 2:
            return RouteResult("capability", "service.status", {"service": tokens[1], "scope": "system"})
        return _help_unknown("usage: ?sysadmin status [service]")
    if verb == "restart":
        if len(tokens) != 2:
            return _help_unknown("usage: ?sysadmin restart <service>")
        service = tokens[1]
        if not re.fullmatch(SERVICE_PATTERN, service):
            return _help_unknown(f"invalid service name: {service!r}")
        return RouteResult("capability", "service.restart", {"service": service, "scope": "system"})
    return _help_unknown(
        "offline sysadmin requests: ?sysadmin status | ?sysadmin restart <service>"
    )


def _route_music(tokens: list[str], cwd: str) -> RouteResult:
    if not tokens or tokens[0].lower() not in ("convert", "conv"):
        return _help_unknown("usage: ?music convert <input-file> to <format> [--force]")
    args_tokens = tokens[1:]
    force = False
    if "--force" in args_tokens:
        force = True
        args_tokens = [token for token in args_tokens if token != "--force"]
    if "to" in [token.lower() for token in args_tokens]:
        index = [token.lower() for token in args_tokens].index("to")
        if index != 1 or len(args_tokens) != 3:
            return _help_unknown("usage: ?music convert <input-file> to <format> [--force]")
        input_name = args_tokens[0]
        fmt = args_tokens[2].lower()
    elif len(args_tokens) == 2:
        input_name = args_tokens[0]
        fmt = args_tokens[1].lower()
    else:
        return _help_unknown("usage: ?music convert <input-file> to <format> [--force]")
    if fmt not in MEDIA_FORMATS:
        return _help_unknown(
            f"supported formats: {', '.join(sorted(MEDIA_FORMATS))}"
        )
    return RouteResult(
        "capability",
        "media.convert",
        {
            "input": input_name,
            "format": fmt,
            **({"force": True} if force else {}),
        },
    )


def _route_files(tokens: list[str], cwd: str) -> RouteResult:
    if not tokens or tokens[0].lower() not in ("find", "search"):
        return _help_unknown(
            "usage: ?files find [large] [EXTENSIONS] [in DIR] | ?files find *.pdf [in DIR]"
        )
    rest = list(tokens[1:])
    extensions: list[str] = []
    min_size = 0
    root = "."
    name_contains = None
    i = 0
    while i < len(rest):
        token = rest[i]
        low = token.lower()
        if low == "large":
            min_size = max(min_size, 10 * 1024 * 1024)
            i += 1
            continue
        if low == "in":
            if i + 1 >= len(rest):
                return _help_unknown("missing directory after 'in'")
            root = rest[i + 1]
            i += 2
            continue
        ext_candidate = low
        if ext_candidate.startswith("*."):
            ext_candidate = ext_candidate[2:]
        if ext_candidate.endswith("s") and ext_candidate[:-1] in KNOWN_EXTENSIONS:
            ext_candidate = ext_candidate[:-1]
        if ext_candidate in KNOWN_EXTENSIONS:
            extensions.append(ext_candidate)
            i += 1
            continue
        if low.startswith("name:"):
            name_contains = token.split(":", 1)[1]
            i += 1
            continue
        return _help_unknown(
            f"unrecognized files search token {token!r}; use ?files find [large] [pdf|docx|...] [in DIR]"
        )
    args: dict[str, Any] = {"root": root}
    if extensions:
        args["extensions"] = sorted(set(extensions))
    if min_size:
        args["min_size"] = min_size
    if name_contains:
        args["name_contains"] = name_contains
    return RouteResult("capability", "files.search", args)


def _route_git(tokens: list[str], cwd: str) -> RouteResult:
    if not tokens or tokens[0].lower() == "status":
        if len(tokens) <= 2:
            args = {"path": tokens[1]} if len(tokens) == 2 else {"path": "."}
            return RouteResult("capability", "git.status", args)
        return _help_unknown("usage: ?git status [path]")
    return _help_unknown("usage: ?git status [path]")


def route_argv(
    argv: list[str],
    cwd: str = ".",
    *,
    manifest_bridge: Any = None,
) -> RouteResult:
    tokens = [str(token) for token in argv]
    if not tokens:
        return RouteResult("gateway")
    first = tokens[0]
    if first == "?":
        if len(tokens) == 1:
            return RouteResult("gateway")
        rest = tokens[1:]
        if rest and rest[0].lower() in NAMESPACES:
            if rest[0].lower() == "sakura":
                return RouteResult("gateway")
            first = rest[0]
            tokens = rest
        else:
            matched, title = remember_this(rest)
            if matched:
                return RouteResult("remember_last", text=title or "")
            if rest and rest[0].lower() == "continue":
                return RouteResult("continue", text=" ".join(rest[1:]) or None)
            note = note_to_remember(rest)
            return RouteResult("remember", text=note) if note else RouteResult("ask", text=" ".join(rest))
    if first.startswith("?"):
        name = first[1:]
        tokens = tokens[1:]
        if name.lower() == "continue":
            return RouteResult("continue", text=" ".join(tokens) or None)
    elif first in NAMESPACES:
        name = first
        tokens = tokens[1:]
    else:
        return _help_unknown(
            "not a Sakura namespace; use ?sakura, ?sysadmin, ?music, ?files, ?git, or sakura do <capability>"
        )
    name = name.lower()
    if name == "sakura":
        return RouteResult("gateway")
    if name in REPORTS:
        if tokens:
            return _help_unknown(f"usage: ?{name}")
        return RouteResult("report", text=name)
    if name == "persona":
        return RouteResult("persona", text=" ".join(tokens))
    if name == "reasoning":
        return RouteResult("reasoning", text=" ".join(tokens))
    if name == "checkup":
        return _route_checkup(tokens)
    if name == "disk":
        return _route_single_path("disk.space", "disk", tokens)
    if name == "backup":
        return _route_single_path("backup.check", "backup", tokens)
    if name == "project":
        return _route_single_path("project.overview", "project", tokens)
    if name == "log":
        return _route_log(tokens)
    if name == "compare":
        return _route_compare(tokens)
    if name == "undo":
        return _route_undo(tokens)
    if name == "local":
        return _route_work_capability("local", tokens, "local")
    if name == "routine":
        return _route_work_capability("routine", tokens, "routine")
    if name == "tidy":
        return _route_tidy(tokens)
    if name == "pdf":
        return _route_pdf(tokens)
    builtin_routes = {
        "sysadmin": _route_sysadmin,
        "music": _route_music,
        "files": _route_files,
        "git": _route_git,
    }
    if name in builtin_routes:
        result = builtin_routes[name](tokens, cwd)
        if (
            result.kind == "unknown"
            and not tokens
            and manifest_bridge is not None
        ):
            namespace = manifest_bridge.find_namespace(name)
            if namespace is not None:
                payload = manifest_bridge.namespace_payload(namespace)
                return RouteResult(
                    "manifest",
                    message=namespace.description,
                    manifest=payload,
                )
        return result
    if manifest_bridge is not None and manifest_bridge.find_namespace(name) is not None:
        payload = manifest_bridge.resolve_route(name, tokens)
        return RouteResult(
            "manifest",
            message=payload.get("error") or payload.get("note"),
            manifest=payload,
        )
    available = "?sakura, ?sysadmin, ?music, ?files, ?git, ?tidy, ?pdf, ?undo, ?local, ?routine, ?reasoning, ?persona, ?checkup, ?disk, ?backup, ?project, ?log, ?compare"
    if manifest_bridge is not None and getattr(manifest_bridge, "namespaces", ()):
        manifest_names = [
            namespace.alias
            for namespace in manifest_bridge.namespaces
            if not namespace.shadowed_by_builtin
        ]
        if manifest_names:
            available += "; manifest: " + ", ".join(manifest_names)
    return _help_unknown(f"unknown Sakura namespace ?{name}; available: {available}")


def route_text(
    text: str,
    cwd: str = ".",
    *,
    manifest_bridge: Any = None,
) -> RouteResult:
    stripped = text.strip()
    if stripped.startswith("?"):
        try:
            tokens = shlex.split(stripped, posix=True)
        except ValueError as exc:
            return _help_unknown(f"could not parse command: {exc}")
        return route_argv(tokens, cwd=cwd, manifest_bridge=manifest_bridge)
    if not stripped:
        return RouteResult("gateway")
    tokens = stripped.split()
    if tokens[0] in NAMESPACES:
        return route_argv(tokens, cwd=cwd, manifest_bridge=manifest_bridge)
    return RouteResult("ask", text=stripped)
