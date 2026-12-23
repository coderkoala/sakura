"""Read-only typed bridge for manifest-declared commands and gateway namespaces.

The machine profile (sakura.machine-profile v1) is untrusted local JSON. This module
turns only its declared `commands` and `gateway_namespaces` into validated typed records
for CLI/gateway discovery and exact invocation previews. It never executes a manifest
command, never evaluates shell text, never performs network calls, and never overrides a
built-in Sakura namespace. Missing/invalid/outdated/incompatible manifests yield an
empty bridge with warnings instead of blocking anything.
"""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from .capabilities import is_sensitive_path
from .manifest import PROFILE_SCHEMA, ManifestLoad

BRIDGE_SCHEMA = "sakura.manifest-bridge/v1"
SAFE_TOKEN_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
SKILL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_TEXT_CHARS = 300
MAX_EXTRA_ARGS = 32
MAX_ARG_CHARS = 512
MAX_OPERATIONS = 128


def _clean_text(value: Any, *, limit: int = MAX_TEXT_CHARS) -> str:
    text = "" if value is None else str(value)
    text = "".join(ch if ch >= " " and ch != "\x7f" else " " for ch in text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _safe_token(value: Any, what: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{what} must be a string")
    token = value.strip().lower()
    if not SAFE_TOKEN_RE.fullmatch(token):
        raise ValueError(f"{what} must match [a-z0-9][a-z0-9_-]{{0,63}}: {value!r}")
    return token


@dataclass(frozen=True)
class ManifestCommand:
    name: str
    namespace: str
    path: str
    path_absolute: bool
    available: bool
    runnable: bool
    operations: tuple[str, ...]
    dependencies: tuple[str, ...]
    invocation: str
    deprecated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "namespace": self.namespace,
            "path": self.path,
            "path_absolute": self.path_absolute,
            "available": self.available,
            "runnable": self.runnable,
            "operations": list(self.operations),
            "dependencies": list(self.dependencies),
            "invocation": self.invocation,
            "deprecated": self.deprecated,
        }


@dataclass(frozen=True)
class ManifestNamespace:
    name: str
    alias: str
    skill: str | None
    description: str
    source: str  # manifest | commands | manifest+commands
    shadowed_by_builtin: bool
    commands: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "alias": self.alias,
            "skill": self.skill,
            "description": self.description,
            "source": self.source,
            "shadowed_by_builtin": self.shadowed_by_builtin,
            "commands": list(self.commands),
        }


def _is_runnable(path_text: str, *, available: bool, deprecated: bool) -> tuple[bool, bool]:
    raw = Path(path_text).expanduser()
    absolute = raw.is_absolute()
    if not absolute:
        return False, False
    try:
        resolved = raw.resolve(strict=False)
        if is_sensitive_path(resolved):
            return True, False
        regular = resolved.is_file()
        executable = os.access(resolved, os.X_OK)
    except OSError:
        return True, False
    return True, bool(available and not deprecated and regular and executable)


def _parse_command(raw: Any, index: int) -> ManifestCommand:
    if not isinstance(raw, dict):
        raise ValueError("entry must be an object")
    name = _safe_token(raw.get("name"), "name")
    namespace = _safe_token(raw.get("namespace"), "namespace")
    path_raw = raw.get("path")
    if not isinstance(path_raw, str) or not path_raw.strip():
        raise ValueError("path must be a non-empty string")
    path_text = path_raw.strip()
    if "\x00" in path_text or any(ord(ch) < 32 or ord(ch) == 127 for ch in path_text):
        raise ValueError("path contains control characters")
    available = raw.get("available")
    if not isinstance(available, bool):
        raise ValueError("available must be a boolean")
    operations_raw = raw.get("operations")
    if not isinstance(operations_raw, list):
        raise ValueError("operations must be an array")
    if len(operations_raw) > MAX_OPERATIONS:
        raise ValueError("too many operations")
    operations: list[str] = []
    for op in operations_raw:
        token = _safe_token(op, "operation")
        if token not in operations:
            operations.append(token)
    if not operations:
        raise ValueError("operations must not be empty")
    dependencies_raw = raw.get("dependencies", [])
    if not isinstance(dependencies_raw, list) or not all(isinstance(item, str) for item in dependencies_raw):
        raise ValueError("dependencies must be an array of strings")
    dependencies = tuple(_clean_text(item, limit=80) for item in dependencies_raw if _clean_text(item, limit=80))
    invocation_raw = raw.get("invocation", name)
    if not isinstance(invocation_raw, str) or not invocation_raw.strip():
        raise ValueError("invocation must be a non-empty string")
    invocation = _clean_text(invocation_raw)
    deprecated = bool(raw.get("deprecated", False))
    absolute, runnable = _is_runnable(
        path_text, available=available, deprecated=deprecated
    )
    return ManifestCommand(
        name=name,
        namespace=namespace,
        # Keep symlinks: multi-call programs choose what to do from argv[0].
        path=os.path.normpath(Path(path_text).expanduser()) if absolute else path_text,
        path_absolute=absolute,
        available=available,
        runnable=runnable,
        operations=tuple(operations),
        dependencies=dependencies,
        invocation=invocation,
        deprecated=deprecated,
    )


def _parse_namespace(raw: Any, index: int) -> ManifestNamespace:
    if not isinstance(raw, dict):
        raise ValueError("entry must be an object")
    name = _safe_token(raw.get("name"), "name")
    alias_raw = raw.get("alias")
    if not isinstance(alias_raw, str):
        raise ValueError("alias must be a string")
    alias_clean = alias_raw.strip().lower()
    if not alias_clean.startswith("?"):
        raise ValueError("alias must start with '?'")
    alias_name = alias_clean[1:]
    if not SAFE_TOKEN_RE.fullmatch(alias_name):
        raise ValueError(f"alias has invalid namespace name: {alias_raw!r}")
    skill_raw = raw.get("skill")
    skill: str | None = None
    if skill_raw is not None:
        if not isinstance(skill_raw, str) or not SKILL_RE.fullmatch(skill_raw.strip().lower()):
            raise ValueError(f"skill is invalid: {skill_raw!r}")
        skill = skill_raw.strip().lower()
    description_raw = raw.get("description")
    if not isinstance(description_raw, str) or not description_raw.strip():
        raise ValueError("description must be a non-empty string")
    description = _clean_text(description_raw)
    if not description:
        raise ValueError("description must contain visible text")
    return ManifestNamespace(
        name=name,
        alias=f"?{alias_name}",
        skill=skill,
        description=description,
        source="manifest",
        shadowed_by_builtin=False,
        commands=(),
    )


@dataclass(frozen=True)
class ManifestBridge:
    status: str = "absent"
    usable: bool = False
    source_version: Any = None
    warnings: tuple[str, ...] = ()
    commands: tuple[ManifestCommand, ...] = ()
    namespaces: tuple[ManifestNamespace, ...] = ()

    def _find_namespace_record(self, token: str) -> ManifestNamespace | None:
        requested = str(token).strip().lower().lstrip("?")
        for namespace in self.namespaces:
            if namespace.name == requested or namespace.alias == f"?{requested}":
                return namespace
        return None

    def find_namespace(self, token: str) -> ManifestNamespace | None:
        return self._find_namespace_record(token)

    def find_command(self, name: str) -> ManifestCommand | None:
        requested = str(name).strip().lower()
        for command in self.commands:
            if command.name == requested:
                return command
        return None

    def namespace_commands(self, namespace: ManifestNamespace | str) -> list[ManifestCommand]:
        name = namespace.name if isinstance(namespace, ManifestNamespace) else str(namespace).strip().lower()
        return [command for command in self.commands if command.namespace == name]

    def namespace_payload(self, namespace: ManifestNamespace) -> dict[str, Any]:
        commands = self.namespace_commands(namespace)
        return {
            "ok": True,
            "kind": "manifest_namespace",
            "executed": False,
            "namespace": namespace.to_dict(),
            "commands": [command.to_dict() for command in commands],
            "note": "Read-only manifest namespace bridge; nothing was executed.",
        }

    def _error(
        self,
        message: str,
        *,
        namespace: ManifestNamespace | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": False,
            "kind": "manifest_error",
            "executed": False,
            "error": message,
        }
        if namespace is not None:
            payload["namespace"] = namespace.to_dict()
            payload["commands"] = [
                command.to_dict() for command in self.namespace_commands(namespace)
            ]
        return payload

    def _preview(
        self,
        command: ManifestCommand,
        operation: str,
        extra_args: Sequence[str],
    ) -> dict[str, Any]:
        namespace = self._find_namespace_record(command.namespace)
        if not command.path_absolute:
            return self._error(
                f"manifest command {command.name!r} path must be absolute: {command.path!r}",
                namespace=namespace,
            )
        if command.deprecated:
            return self._error(
                f"manifest command {command.name!r} is marked deprecated",
                namespace=namespace,
            )
        if not command.available:
            return self._error(
                f"manifest command {command.name!r} is declared unavailable",
                namespace=namespace,
            )
        if not command.runnable:
            return self._error(
                f"manifest command {command.name!r} is not a runnable executable: {command.path}",
                namespace=namespace,
            )
        extra: list[str] = []
        if len(extra_args) > MAX_EXTRA_ARGS:
            return self._error(
                f"too many command arguments (max {MAX_EXTRA_ARGS})",
                namespace=namespace,
            )
        for token in extra_args:
            if not isinstance(token, str) or not token:
                return self._error("command arguments must be non-empty strings", namespace=namespace)
            if len(token) > MAX_ARG_CHARS:
                return self._error(
                    f"command argument is too long (max {MAX_ARG_CHARS} characters)",
                    namespace=namespace,
                )
            if any(ord(ch) < 32 or ord(ch) == 127 for ch in token):
                return self._error(
                    "command arguments must not contain control characters",
                    namespace=namespace,
                )
            extra.append(token)
        argv = [command.path, operation, *extra]
        return {
            "ok": True,
            "kind": "manifest_command",
            "executed": False,
            "namespace": namespace.to_dict() if namespace is not None else None,
            "manifest_command": command.to_dict(),
            "operation": operation,
            "extra_args": extra,
            "argv": argv,
            "command_line": shlex.join(argv),
            "note": "Read-only manifest bridge: nothing was executed. Run the printed command explicitly if you want to invoke it.",
        }

    def _resolve_command_typed(
        self,
        command: ManifestCommand,
        raw_operation: str,
        extra_args: Sequence[str],
    ) -> dict[str, Any]:
        try:
            operation = _safe_token(raw_operation, "operation")
        except ValueError as exc:
            return self._error(
                f"{exc}; valid operations: {', '.join(command.operations)}",
                namespace=self._find_namespace_record(command.namespace),
            )
        if operation not in command.operations:
            return self._error(
                f"operation {raw_operation!r} is not declared for manifest command {command.name!r}; "
                f"valid operations: {', '.join(command.operations)}",
                namespace=self._find_namespace_record(command.namespace),
            )
        return self._preview(command, operation, extra_args)

    def resolve_route(self, token: str, rest: Sequence[str] = ()) -> dict[str, Any]:
        namespace = self._find_namespace_record(token)
        if namespace is None:
            return self._error(f"unknown manifest namespace: ?{str(token).strip().lstrip('?')}")
        if namespace.shadowed_by_builtin:
            payload = self.namespace_payload(namespace)
            payload["note"] = (
                f"{namespace.alias} is a built-in Sakura namespace; manifest metadata is informational only."
            )
            return payload
        commands = self.namespace_commands(namespace)
        args = [str(item) for item in rest]
        if not args:
            return self.namespace_payload(namespace)
        if not commands:
            return self._error(
                f"namespace {namespace.alias} has no declared manifest commands; manifest metadata only",
                namespace=namespace,
            )
        command: ManifestCommand | None = None
        operation: str | None = None
        extra: list[str] = []
        if len(commands) == 1:
            command = commands[0]
            if args and args[0].lower() == command.name and len(args) >= 2:
                operation = args[1]
                extra = args[2:]
            else:
                operation = args[0]
                extra = args[1:]
        else:
            match = next((item for item in commands if item.name == args[0].lower()), None)
            if match is None:
                return self._error(
                    f"namespace {namespace.alias} has multiple commands; choose one of: "
                    + ", ".join(item.name for item in commands),
                    namespace=namespace,
                )
            if len(args) < 2:
                return self._error(
                    f"usage: {namespace.alias} {match.name} <operation> [args...]",
                    namespace=namespace,
                )
            command = match
            operation = args[1]
            extra = args[2:]
        assert command is not None and operation is not None
        return self._resolve_command_typed(command, operation, extra)

    def resolve_command(
        self,
        name: str,
        operation: str,
        extra_args: Sequence[str] = (),
    ) -> dict[str, Any]:
        command = self.find_command(name)
        if command is None:
            return self._error(f"unknown manifest command: {name!r}")
        return self._resolve_command_typed(command, operation, extra_args)

    def to_dict(self, *, include_commands: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "schema_version": BRIDGE_SCHEMA,
            "manifest": {
                "schema": PROFILE_SCHEMA,
                "schema_version": self.source_version,
                "status": self.status,
                "usable": self.usable,
                "warnings": list(self.warnings),
            },
            "execution": "disabled",
            "namespaces": [namespace.to_dict() for namespace in self.namespaces],
        }
        if include_commands:
            payload["commands"] = [command.to_dict() for command in self.commands]
        payload["warnings"] = list(self.warnings)
        return payload


def build_manifest_bridge(loaded: ManifestLoad) -> ManifestBridge:
    """Build a typed read-only bridge from one manifest load. Never executes anything."""
    warnings = list(loaded.warnings)
    version = None
    if loaded.manifest is not None:
        version = loaded.manifest.get("schema_version")
    if not loaded.usable or loaded.manifest is None:
        return ManifestBridge(
            status=loaded.status,
            usable=False,
            source_version=version,
            warnings=tuple(warnings),
            commands=(),
            namespaces=(),
        )
    manifest = loaded.manifest
    commands: list[ManifestCommand] = []
    seen_names: set[str] = set()
    raw_commands = manifest.get("commands")
    if not isinstance(raw_commands, list):
        warnings.append("manifest commands is not an array; ignored")
        raw_commands = []
    for index, raw in enumerate(raw_commands):
        try:
            command = _parse_command(raw, index)
        except ValueError as exc:
            warnings.append(f"ignored invalid manifest command[{index}]: {exc}")
            continue
        if command.name in seen_names:
            warnings.append(f"ignored duplicate manifest command name: {command.name}")
            continue
        seen_names.add(command.name)
        commands.append(command)

    declared: dict[str, ManifestNamespace] = {}
    seen_aliases: set[str] = set()
    raw_namespaces = manifest.get("gateway_namespaces")
    if not isinstance(raw_namespaces, list):
        warnings.append("manifest gateway_namespaces is not an array; ignored")
        raw_namespaces = []
    for index, raw in enumerate(raw_namespaces):
        try:
            namespace = _parse_namespace(raw, index)
        except ValueError as exc:
            warnings.append(f"ignored invalid manifest gateway_namespaces[{index}]: {exc}")
            continue
        if namespace.name in declared:
            warnings.append(f"ignored duplicate manifest namespace name: {namespace.name}")
            continue
        if namespace.alias in seen_aliases:
            warnings.append(f"ignored duplicate manifest namespace alias: {namespace.alias}")
            continue
        seen_aliases.add(namespace.alias)
        declared[namespace.name] = namespace

    from .namespace import NAMESPACES as BUILTIN_NAMESPACES

    command_names_by_namespace: dict[str, list[str]] = {}
    for command in commands:
        command_names_by_namespace.setdefault(command.namespace, []).append(command.name)

    taken = set(declared) | set(command_names_by_namespace)
    combined: dict[str, ManifestNamespace] = {}
    for name, namespace in declared.items():
        alias_name = namespace.alias[1:]
        if alias_name != name and (alias_name in taken or alias_name in BUILTIN_NAMESPACES):
            warnings.append(
                f"ignored manifest namespace {name}: alias {namespace.alias} belongs to another namespace"
            )
            continue
        command_names = tuple(command_names_by_namespace.get(name, ()))
        combined[name] = ManifestNamespace(
            name=name,
            alias=namespace.alias,
            skill=namespace.skill,
            description=namespace.description,
            source="manifest+commands" if command_names else "manifest",
            shadowed_by_builtin=name in BUILTIN_NAMESPACES,
            commands=command_names,
        )
    for name, command_names in command_names_by_namespace.items():
        if name in combined:
            continue
        description = "Manifest commands: " + ", ".join(command_names)
        combined[name] = ManifestNamespace(
            name=name,
            alias=f"?{name}",
            skill=None,
            description=_clean_text(description),
            source="commands",
            shadowed_by_builtin=name in BUILTIN_NAMESPACES,
            commands=tuple(command_names),
        )
    namespaces = tuple(combined[name] for name in sorted(combined))
    return ManifestBridge(
        status=loaded.status,
        usable=True,
        source_version=version,
        warnings=tuple(warnings),
        commands=tuple(commands),
        namespaces=namespaces,
    )


def format_bridge_payload(payload: dict[str, Any]) -> list[str]:
    """Human-readable lines for a manifest route/resolve payload; never executes."""
    kind = payload.get("kind")
    namespace = payload.get("namespace") if isinstance(payload.get("namespace"), dict) else {}
    if kind == "manifest_namespace":
        alias = namespace.get("alias") or "?"
        name = namespace.get("name") or "-"
        lines = [
            f"namespace: {alias} ({name})",
            f"description: {namespace.get('description') or '-'}",
            f"skill: {namespace.get('skill') or '-'}",
            f"source: {namespace.get('source') or '-'}",
        ]
        if namespace.get("shadowed_by_builtin"):
            lines.append("shadowed by built-in namespace: yes")
        commands = payload.get("commands") or []
        if commands:
            lines.append("declared commands:")
            for command in commands:
                lines.append(
                    "  {name} [{namespace}] available={available} runnable={runnable} "
                    "operations={operations} invocation={invocation}".format(
                        name=command.get("name"),
                        namespace=command.get("namespace"),
                        available=str(bool(command.get("available"))).lower(),
                        runnable=str(bool(command.get("runnable"))).lower(),
                        operations=",".join(command.get("operations") or []),
                        invocation=command.get("invocation") or "-",
                    )
                )
        else:
            lines.append("declared commands: none")
        lines.append(
            "note: read-only manifest namespace bridge; nothing is executed automatically"
        )
        return lines
    if kind == "manifest_command":
        command = payload.get("manifest_command") if isinstance(payload.get("manifest_command"), dict) else {}
        lines = [
            f"namespace: {namespace.get('alias') or '-'} ({namespace.get('name') or '-'})",
            f"command: {command.get('name') or '-'}",
            f"operation: {payload.get('operation') or '-'}",
            f"argv: {payload.get('argv') or []}",
            f"command line: {payload.get('command_line') or '-'}",
            "executed: no",
            f"note: {payload.get('note') or 'read-only manifest preview'}",
        ]
        return lines
    lines = ["manifest bridge error"]
    if payload.get("error"):
        lines.append(f"error: {payload['error']}")
    if namespace:
        lines.append(
            f"namespace: {namespace.get('alias') or '-'} ({namespace.get('name') or '-'})"
        )
    if payload.get("commands"):
        lines.append("available commands:")
        for command in payload["commands"]:
            lines.append(
                f"  {command.get('name')} operations={','.join(command.get('operations') or [])}"
            )
    return lines


def format_bridge_catalog(payload: dict[str, Any], *, include_commands: bool = True) -> list[str]:
    manifest = payload.get("manifest") if isinstance(payload.get("manifest"), dict) else {}
    lines = [
        f"manifest: {manifest.get('status') or 'unknown'} "
        f"schema_version={manifest.get('schema_version')} usable={str(bool(manifest.get('usable'))).lower()}",
        f"execution: {payload.get('execution') or 'disabled'}",
    ]
    for warning in payload.get("warnings") or []:
        lines.append(f"warning: {warning}")
    namespaces = payload.get("namespaces") or []
    if not namespaces:
        lines.append("manifest namespaces: none")
    else:
        lines.append("manifest namespaces:")
    for namespace in namespaces:
        extra = " (shadowed by built-in)" if namespace.get("shadowed_by_builtin") else ""
        lines.append(
            "  {alias} {name} source={source} skill={skill} commands={commands}{extra} — {description}".format(
                alias=namespace.get("alias") or "?",
                name=namespace.get("name") or "-",
                source=namespace.get("source") or "-",
                skill=namespace.get("skill") or "-",
                commands=",".join(namespace.get("commands") or []) or "-",
                extra=extra,
                description=namespace.get("description") or "-",
            )
        )
    if include_commands:
        commands = payload.get("commands") or []
        if not commands:
            lines.append("manifest commands: none")
        else:
            lines.append("manifest commands:")
        for command in commands:
            lines.append(
                "  {namespace}/{name} available={available} runnable={runnable} "
                "operations={operations} invocation={invocation}".format(
                    namespace=command.get("namespace") or "-",
                    name=command.get("name") or "-",
                    available=str(bool(command.get("available"))).lower(),
                    runnable=str(bool(command.get("runnable"))).lower(),
                    operations=",".join(command.get("operations") or []) or "-",
                    invocation=command.get("invocation") or "-",
                )
            )
    return lines


def bridge_provenance() -> str:
    return "provenance: optional manifest bridge (read-only, untrusted declaration; nothing executed)"
