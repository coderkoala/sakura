"""Typed capability contract and registry.

A capability is the only action surface available to deterministic routing and model
planning. It declares typed arguments, risk flags, preview/dry-run behavior, timeout,
structured execution, independent verification and idempotency/rollback metadata.
"""

from __future__ import annotations

import difflib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .proc import CancelToken
from .verify import VerificationResult


class CapabilityError(RuntimeError):
    """Capability execution failed. `output` is what it had produced until then."""

    def __init__(self, message: str, output: dict[str, Any] | None = None):
        super().__init__(message)
        self.output = output


class VerificationError(CapabilityError):
    """Independent verification failed inside a capability run step."""

    def __init__(self, message: str, result: VerificationResult | None = None):
        super().__init__(message)
        self.result = result


class ArgValidationError(CapabilityError):
    """Capability arguments failed typed validation."""


RISK_FLAGS = frozenset({"read", "modify", "destructive", "privileged", "external", "irreversible"})
SENSITIVE_PARTS = frozenset(
    {
        ".ssh",
        ".aws",
        ".gnupg",
        ".password-store",
        ".kube",
        ".docker",
        ".secrets.local",
        ".age",
    }
)
SENSITIVE_NAMES = frozenset({"sudo.pass", "askpass", "id_rsa", "id_ed25519", "authorized_keys", ".netrc", ".pgpass", ".git-credentials", ".pypirc", "credentials.json"})
KEYS_OF_A_PROJECT = re.compile(r"\.env(?:rc)?(?:\.(?!example$|sample$|template$|dist$|defaults?$)[\w.-]+)?|.+\.pem")  # .env, .env.local, but not .env.example
SENSITIVE_CONFIG_DIRS = (".config/sakura", ".config/himalaya", ".config/gh")


def check_sensitive_path(path: Path) -> None:
    if is_sensitive_path(path):
        raise ArgValidationError(f"refusing sensitive path: {path}")


OWNER_PATHS: tuple[str, ...] = ()  # the owner's own list, never.txt (limits.py)
OWNER_WORDS: tuple[str, ...] = ()


def off_limits(text: str) -> str | None:
    """The first of the owner's words that a text holds."""
    def spaced(words: str) -> str:
        return " " + " ".join(re.findall(r"[^\W_]+", words)) + " "

    said = spaced(text.casefold()) if OWNER_WORDS else ""
    return next((each for each in OWNER_WORDS if spaced(each) in said), None)


def is_sensitive_path(path: Path | str) -> bool:
    p = Path(path).expanduser()
    if OWNER_PATHS and any(each == own or each.startswith(own + os.sep) for each in (os.path.abspath(p), os.path.realpath(p)) for own in OWNER_PATHS):
        return True
    parts = set(p.parts)
    if parts & SENSITIVE_PARTS:
        return True
    if p.name in SENSITIVE_NAMES or KEYS_OF_A_PROJECT.fullmatch(p.name) or p.name.endswith(".age") or p.name.endswith(".pass"):
        return True
    text = str(p)
    for rel in SENSITIVE_CONFIG_DIRS:
        if rel in text.replace("\\", "/"):
            return True
    return False


def missing(path: Path) -> str:
    """That something is not there, and what is there under nearly the same name."""
    try:
        names = [each.name for each in path.parent.iterdir() if not is_sensitive_path(each)]
    except OSError:
        names = []
    near = difflib.get_close_matches(path.name, names, n=3)
    return f"there is no {path}" + (f". Close to it: {', '.join(near)}" if near else "")


def resolve_path(raw: str, cwd: str) -> Path:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw or "\n" in raw or "\r" in raw:
        raise ArgValidationError("path must be a non-empty single-line string")
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = Path(cwd) / p
    return p.resolve(strict=False)


PATH_ARGUMENT_KEYS = ("input", "inputs", "output", "root", "path")


def resolve_path_arguments(args: dict[str, Any], cwd: str, extra_keys: tuple[str, ...] = ()) -> dict[str, Any]:
    """Resolve relative path arguments against cwd before digest/approval binding.

    Approval digests must bind to the effective target, not a relative string that can
    mean a different file under another working directory.
    """
    normalized = dict(args)
    for key in (*PATH_ARGUMENT_KEYS, *extra_keys):
        value = normalized.get(key)
        if isinstance(value, str):
            normalized[key] = str(resolve_path(value, cwd))
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            normalized[key] = [str(resolve_path(item, cwd)) for item in value]
    return normalized


def _object(value: Any) -> Any:
    """What a JSON object holds, given as it is or as text. Nothing given is an empty one."""
    if not isinstance(value, str):
        return {} if value is None else value
    try:
        return json.loads(value or "{}")
    except ValueError:
        return None


@dataclass(frozen=True)
class ArgSpec:
    type: str
    description: str = ""
    required: bool = False
    default: Any = None
    choices: tuple[str, ...] | None = None
    min_value: int | float | None = None
    max_value: int | float | None = None
    pattern: str | None = None
    max_items: int | None = None
    schema: Any = None  # for "json", an argument of somebody else's tool: what that tool says about it,
    root: Any = None  # and the whole of what it says about its arguments
    max_length: int | None = None  # characters, for "str" and "text"
    lines: bool = False  # for "list[str]": an item may have line breaks, as a mail in a plan does
    as_json: bool = False  # a "text" that holds a JSON object: the object itself is taken too

    def validate(self, name: str, value: Any) -> Any:
        if self.type == "json":  # checked as a whole, by `normalize_fn`
            return value
        if self.type == "str" and isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) != float("inf"):
            value = str(value)  # sleep_hours=6: a model writes a number where the text of one is wanted
        if self.type == "str":
            if not isinstance(value, str):
                raise ArgValidationError(f"argument {name!r} must be a string")
            if "\x00" in value or "\n" in value or "\r" in value:
                raise ArgValidationError(f"argument {name!r} contains control characters")
            if self.max_length is not None and len(value) > self.max_length:
                raise ArgValidationError(f"argument {name!r} must be at most {self.max_length} characters")
            if self.pattern is not None and re.fullmatch(self.pattern, value) is None:
                raise ArgValidationError(f"argument {name!r} has invalid format")
            if self.choices is not None and value not in self.choices:
                raise ArgValidationError(
                    f"argument {name!r} must be one of: {', '.join(self.choices)}"
                )
            return value
        if self.type == "text":
            if self.as_json and isinstance(value, dict):
                value = json.dumps(value, ensure_ascii=False)
            if not isinstance(value, str):
                raise ArgValidationError(f"argument {name!r} must be text")
            if "\x00" in value or any(ord(char) < 32 and char not in "\n\r\t" for char in value):
                raise ArgValidationError(f"argument {name!r} contains control characters")
            value = value.replace("\r\n", "\n").replace("\r", "\n")
            if self.max_length is not None and len(value) > self.max_length:
                raise ArgValidationError(f"argument {name!r} must be at most {self.max_length} characters")
            if self.pattern is not None and re.fullmatch(self.pattern, value, re.DOTALL) is None:
                raise ArgValidationError(f"argument {name!r} has invalid format")
            if self.choices is not None and value not in self.choices:
                raise ArgValidationError(
                    f"argument {name!r} must be one of: {', '.join(self.choices)}"
                )
            return value
        if self.type == "int":
            if isinstance(value, str) and re.fullmatch(r"-?\d{1,18}", value):  # small models put numbers in quotes
                value = int(value)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ArgValidationError(f"argument {name!r} must be an integer")
            if self.min_value is not None and value < self.min_value:
                raise ArgValidationError(f"argument {name!r} must be >= {self.min_value}")
            if self.max_value is not None and value > self.max_value:
                raise ArgValidationError(f"argument {name!r} must be <= {self.max_value}")
            return value
        if self.type == "bool":
            if not isinstance(value, bool):
                raise ArgValidationError(f"argument {name!r} must be a boolean")
            return value
        if self.type == "list[str]":
            if not isinstance(value, (list, tuple)):
                raise ArgValidationError(f"argument {name!r} must be a list of strings")
            if self.max_items is not None and len(value) > self.max_items:
                raise ArgValidationError(f"argument {name!r} allows at most {self.max_items} items")
            items = []
            for item in value:
                if not isinstance(item, str):
                    raise ArgValidationError(f"argument {name!r} items must be strings")
                if any(ord(char) < 32 and not (self.lines and char == "\n") for char in item if char != "\t"):
                    raise ArgValidationError(f"argument {name!r} contains control characters")
                if self.pattern is not None and re.fullmatch(self.pattern, item) is None:
                    raise ArgValidationError(f"argument {name!r} items have invalid format")
                if self.choices is not None and item not in self.choices:
                    raise ArgValidationError(
                        f"argument {name!r} items must be one of: {', '.join(self.choices)}"
                    )
                items.append(item)
            return items
        raise ArgValidationError(f"unsupported argument type {self.type!r}")

    def json_schema(self) -> dict[str, Any]:
        schema: dict[str, Any] = {"description": self.description}
        if self.type in ("str", "text"):
            schema["type"] = "string"
            if self.choices:
                schema["enum"] = list(self.choices)
            if self.pattern:
                schema["pattern"] = self.pattern
            if self.max_length is not None:
                schema["maxLength"] = self.max_length
        elif self.type == "int":
            schema["type"] = "integer"
            if self.min_value is not None:
                schema["minimum"] = self.min_value
            if self.max_value is not None:
                schema["maximum"] = self.max_value
        elif self.type == "bool":
            schema["type"] = "boolean"
        elif self.type == "json":
            return {**(self.schema if isinstance(self.schema, dict) else {}), **({"description": self.description} if self.description else {})}
        elif self.type == "list[str]":
            schema["type"] = "array"
            schema["items"] = {"type": "string"}
            if self.choices:
                schema["items"]["enum"] = list(self.choices)
            if self.max_items is not None:
                schema["maxItems"] = self.max_items
        return schema


@dataclass
class CapabilityContext:
    env: dict[str, str] = field(default_factory=lambda: dict(os.environ))
    cwd: str = field(default_factory=os.getcwd)
    cancel_token: CancelToken = field(default_factory=CancelToken)
    default_timeout_s: float = 30.0
    memory: Any = None
    documents: Any = None
    contacts: Any = None
    drafts: Any = None
    calendar: Any = None
    waiting: Any = None
    commitments: Any = None
    renewals: Any = None
    mail: Any = None
    captures: Any = None
    watchers: Any = None
    goals: Any = None
    wellbeing: Any = None
    records: Any = None
    voice: Any = None
    web: Any = None  # what the question that is being answered may look up (web.Lookups)
    undo_store: Any = None  # newest reversible local file changes, for undo.last
    ask_user: Any = None  # interactive callback for a question from somebody else's tool (MCP elicitation)
    seen: dict[str, Any] = field(default_factory=dict)  # what this one request has looked at, so that approval and run mean the same
    max_output_chars: int = 12000
    # Set by the executor for the run itself.
    actor: str = ""
    approval_id: str | None = None
    on_event: Callable[[str, dict[str, Any]], None] | None = None
    app: Any = None


@dataclass
class Capability:
    id: str
    description: str
    args: dict[str, ArgSpec]
    risk: frozenset[str]
    permission: str
    idempotency: str
    rollback: str
    preview_fn: Callable[[dict[str, Any], CapabilityContext], dict[str, Any]]
    run_fn: Callable[[CapabilityContext, dict[str, Any]], dict[str, Any]]
    verify_fn: Callable[[CapabilityContext, dict[str, Any], dict[str, Any]], VerificationResult]
    timeout_s: float = 30.0
    # A cloud model gets no tool unless the owner decides so for one: what a tool returns would leave the computer.
    model_local_only: bool = True
    dynamic_risk_fn: Callable[[dict[str, Any], CapabilityContext], frozenset[str]] | None = None
    # Checks and rewrites arguments after their types were checked.
    normalize_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    # Anything besides the arguments that decides what would happen. An approval is void when it changes.
    binding_fn: Callable[[dict[str, Any], CapabilityContext], str] | None = None
    # Only as a request of its own, while the user looks on: never as a step of a plan or a task, and never in a job.
    alone: bool = False
    # Only on the owner's own words, matched without a model. No model is told of it, and one that asks for it is refused.
    owner_only: bool = False
    # Whether arguments called path, root, input and output are files on this computer. For somebody else's tool they may be anything.
    paths: bool = True
    # The argument with `as_json` that takes names which are no arguments: a model puts the fields of a record next to `fields`.
    gathers: str = ""
    # The owner declared that it only looks, although it may reach outside this computer (`looks` in mcp.toml).
    only_looks: bool = False
    # Always needs the user's exact-argument approval, whoever asks (used for model note suggestions).
    always_approval: bool = False
    # What the owner gave to the program behind it, such as the folder it works in. These words are no secret to it.
    given: str = ""
    # Extra argument names that hold filesystem paths for just this capability (for example "left"/"right").
    path_args: tuple[str, ...] = ()
    # What the log keeps of the arguments, the preview, the output and an error. Without it, all of them.
    log_fn: Callable[[Any], Any] | None = None
    # For the library (kit.py): what a user would type to get this, and that a model finds it on the shelf (shelf.py).
    phrases: tuple[str, ...] = ()
    on_shelf: bool = False
    # Example questions/commands with the arguments they should produce, other words for the same thing,
    # and a short plain answer for instant answers that need no model.
    examples: tuple[tuple[str, dict[str, Any]], ...] = ()
    aliases: tuple[tuple[str, str], ...] = ()
    answer_fn: Callable[[CapabilityContext, dict[str, Any], dict[str, Any]], Any] | None = None
    # For a capability that only runs others: which, with which arguments. Policy judges it by them.
    steps_fn: Callable[[dict[str, Any], CapabilityContext], "list[tuple[Capability, dict[str, Any]]]"] | None = None

    def __post_init__(self) -> None:
        if not self.id or not re.fullmatch(r"[a-z][a-z0-9_-]*(\.[a-z][a-z0-9_-]*)+", self.id):
            raise ValueError(f"capability id must be dotted lowercase: {self.id!r}")
        unknown = set(self.risk) - RISK_FLAGS
        if unknown:
            raise ValueError(f"capability {self.id} has unknown risks: {sorted(unknown)}")

    def validate(self, args: Any) -> dict[str, Any]:
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise ArgValidationError("capability arguments must be a JSON object")
        unknown = sorted(set(args) - set(self.args))
        if unknown and self.gathers and isinstance(inside := _object(args.get(self.gathers)), dict) and not set(unknown) & set(inside):
            args = {**{name: value for name, value in args.items() if name not in unknown}, self.gathers: {**inside, **{name: args[name] for name in unknown}}}
            unknown = []
        if unknown:
            raise ArgValidationError(f"unknown argument(s) for {self.id}: {', '.join(unknown)}. It has: {', '.join(self.args) or 'none'}")
        normalized: dict[str, Any] = {}
        for name, spec in self.args.items():
            if name in args:
                normalized[name] = spec.validate(name, args[name])
            elif spec.required:
                raise ArgValidationError(f"missing required argument {name!r} for {self.id}")
            elif spec.default is not None:
                normalized[name] = spec.default
        return self.normalize_fn(normalized) if self.normalize_fn else normalized

    @property
    def changes(self) -> bool:
        return bool(self.risk & {"modify", "destructive", "privileged", "irreversible"})

    def prepare(self, args: Any, cwd: str) -> dict[str, Any]:
        """The checked arguments, with paths made whole, as approvals are bound to them."""
        values = self.validate(args)
        return resolve_path_arguments(values, cwd, self.path_args) if self.paths else values

    def steps(self, args: dict[str, Any], ctx: CapabilityContext) -> "list[tuple[Capability, dict[str, Any]]]":
        return self.steps_fn(args, ctx) if self.steps_fn else []

    def dynamic_risk(self, args: dict[str, Any], ctx: CapabilityContext) -> frozenset[str]:
        own = self.dynamic_risk_fn(args, ctx) if self.dynamic_risk_fn else frozenset()
        return self.risk.union(own, *(step.dynamic_risk(values, ctx) for step, values in self.steps(args, ctx)))

    def preview(self, args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        payload = self.preview_fn(args, ctx)
        payload.setdefault("capability", self.id)
        if self.steps_fn is None:  # each step of a plan says this for itself
            payload.setdefault("on", "this computer")
        payload["risk"] = sorted(self.dynamic_risk(args, ctx))
        payload["permission"] = self.permission
        payload["idempotency"] = self.idempotency
        payload["rollback"] = self.rollback
        return payload

    def run(self, ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        return self.run_fn(ctx, args)

    def verify(
        self, ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]
    ) -> VerificationResult:
        return self.verify_fn(ctx, args, output)

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "risk": sorted(self.risk),
            "always_approval": self.always_approval,
            "permission": self.permission,
            "idempotency": self.idempotency,
            "rollback": self.rollback,
            "timeout_s": self.timeout_s,
            "model_local_only": self.model_local_only,
            "args": {
                name: {
                    "type": spec.type,
                    "required": spec.required,
                    "default": spec.default,
                    "choices": list(spec.choices) if spec.choices else None,
                    "min_value": spec.min_value,
                    "max_value": spec.max_value,
                    "max_length": spec.max_length,
                    "description": spec.description,
                }
                for name, spec in self.args.items()
            },
        }

    def model_tool_name(self) -> str:
        return "cap_" + self.id.replace(".", "__")

    def model_tool(self) -> dict[str, Any]:
        properties = {name: spec.json_schema() for name, spec in self.args.items()}
        required = [name for name, spec in self.args.items() if spec.required]
        return {
            "type": "function",
            "function": {
                "name": self.model_tool_name(),
                "description": f"[{self.id}] {self.description} (risk: {', '.join(sorted(self.risk))})",
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                    "additionalProperties": False,
                },
            },
        }


class CapabilityRegistry:
    def __init__(self) -> None:
        self._capabilities: dict[str, Capability] = {}
        self._tool_names: dict[str, str] = {}

    def register(self, capability: Capability) -> None:
        if capability.id in self._capabilities:
            raise ValueError(f"duplicate capability id: {capability.id}")
        self._capabilities[capability.id] = capability
        self._tool_names[capability.model_tool_name()] = capability.id

    def remove(self, capability_id: str) -> None:
        del self._tool_names[self._capabilities.pop(capability_id).model_tool_name()]

    def get(self, capability_id: str) -> Capability:
        if capability_id not in self._capabilities:
            raise CapabilityError(
                f"unknown capability {capability_id!r}; available: {', '.join(sorted(self._capabilities))}"
            )
        return self._capabilities[capability_id]

    def has(self, capability_id: str) -> bool:
        return capability_id in self._capabilities

    def list(self) -> list[Capability]:
        return [self._capabilities[key] for key in sorted(self._capabilities)]

    def search(self, text: str) -> "list[Capability]":
        """Those that have every word of a text in their name, description or phrases. All of them for no text."""
        wanted = text.lower().split()
        return [
            capability for capability in self.list()
            if all(word in " ".join([capability.id, capability.description, *capability.phrases]).lower() for word in wanted)
        ]

    def model_tools(self, *, locality: str | None = None) -> list[dict[str, Any]]:
        """The tools that are always in the prompt. The others are found on the shelf."""
        return [
            cap.model_tool()
            for cap in self.list()
            if not cap.on_shelf and not cap.owner_only and not (cap.model_local_only and locality not in (None, "local"))
        ]

    def capability_for_tool_name(
        self, tool_name: str, *, locality: str | None = None
    ) -> str | None:
        capability_id = self._tool_names.get(tool_name)
        if capability_id is None:
            return None
        capability = self._capabilities[capability_id]
        if capability.owner_only or capability.model_local_only and locality not in (None, "local"):
            return None
        return capability_id
