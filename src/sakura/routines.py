"""Named routines: reusable, typed task plans such as morning, full-disk and share.

Built-in routines are always present. The owner may declare more in `routines.toml` with
`steps` (each a capability id and arguments, using `{arg}` placeholders) and optional
`defaults`. A routine becomes a typed capability `routine.<name>` with a preview of its steps,
one exact approval for all steps that need one (reusing the plan approval flow), task
checkpoints and independent verification read back from the audit log. A routine can also be
scheduled as a job (`sakura jobs submit --capability routine.morning ...`).
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from .plural import many
from . import declared
from .capabilities import (
    ArgValidationError,
    ArgSpec,
    Capability,
    CapabilityContext,
    CapabilityError,
    CapabilityRegistry,
)
from .plans import format_step, PLAN_ID
from .verify import VerificationResult

ROUTINE_NAME = re.compile(r"[a-z][a-z0-9-]{0,31}")
PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]{0,23})\}")
MAX_ROUTINE_STEPS = 20

TEMPLATE = """\
# Named routines for Sakura. Each routine is a typed task plan. A mistake here disables the
# whole file (built-in routines still work); `sakura routines list` says what happened.

[routines.tidy-downloads]
description = "Tidy the Downloads folder by kind and show its size"
# Any placeholder not given a default under .defaults is a required argument.
[routines.tidy-downloads.defaults]
path = "~/Downloads"

[[routines.tidy-downloads.steps]]
capability_id = "tidy.sort"
[routines.tidy-downloads.steps.args]
path = "{path}"
by = "kind"

[[routines.tidy-downloads.steps]]
capability_id = "disk.space"
[routines.tidy-downloads.steps.args]
path = "{path}"
"""


@dataclass(frozen=True)
class Routine:
    name: str
    description: str
    steps: tuple[dict[str, Any], ...]
    defaults: dict[str, str] = field(default_factory=dict)
    builtin: bool = False

    @property
    def capability_id(self) -> str:
        return f"routine.{self.name}"

    def argument_names(self) -> list[str]:
        names = set(self.defaults)
        for step in self.steps:
            names |= set(_placeholders(step.get("args") or {}))
        return sorted(names)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "builtin": self.builtin,
            "defaults": dict(self.defaults),
            "args": self.argument_names(),
            "steps": [{"capability_id": step["capability_id"], "args": dict(step.get("args") or {})} for step in self.steps],
            "capability": self.capability_id,
        }


@dataclass(frozen=True)
class RoutineConfig:
    path: Path
    routines: dict[str, Routine] = field(default_factory=dict)
    problem: str = ""


BUILTIN_ROUTINES: tuple[Routine, ...] = (
    Routine(
        name="morning",
        description="Morning brief: check this computer, whether the last backup is readable, and this project",
        steps=(
            {"capability_id": "system.checkup", "args": {}},
            {"capability_id": "backup.check", "args": {}},
            {"capability_id": "project.overview", "args": {"path": "."}},
        ),
        builtin=True,
    ),
    Routine(
        name="full-disk",
        description="Find what fills the disk: computer check-up and the largest folders/files under a path",
        steps=(
            {"capability_id": "system.checkup", "args": {}},
            {"capability_id": "disk.space", "args": {"path": "{path}"}},
        ),
        defaults={"path": "~"},
        builtin=True,
    ),
    Routine(
        name="share",
        description="Prepare a folder to share: overview and size, then sort files into kind folders (asks approval)",
        steps=(
            {"capability_id": "project.overview", "args": {"path": "{path}"}},
            {"capability_id": "disk.space", "args": {"path": "{path}"}},
            {"capability_id": "tidy.sort", "args": {"path": "{path}", "by": "kind"}},
        ),
        defaults={"path": "."},
        builtin=True,
    ),
)


def builtins() -> dict[str, Routine]:
    return {routine.name: routine for routine in BUILTIN_ROUTINES}


def _placeholders(value: Any) -> list[str]:
    if isinstance(value, str):
        return PLACEHOLDER.findall(value)
    if isinstance(value, dict):
        return [name for item in value.values() for name in _placeholders(item)]
    if isinstance(value, (list, tuple)):
        return [name for item in value for name in _placeholders(item)]
    return []


def _fill(value: Any, args: dict[str, Any]) -> Any:
    if isinstance(value, str):
        return PLACEHOLDER.sub(lambda match: str(args[match[1]]), value)
    if isinstance(value, dict):
        return {key: _fill(item, args) for key, item in value.items()}
    if isinstance(value, list):
        return [_fill(item, args) for item in value]
    return value


def load_routines(path: Path) -> RoutineConfig:
    """Built-ins plus the owner's routines file. A broken user file is ignored and named."""
    routines = builtins()
    try:
        data = declared.read(path)
        if data is None:
            return RoutineConfig(path, routines)
        declared.only_keys(data, {"routines"}, "the file")
        table = declared.table(data.get("routines", {}), "routines")
        user: dict[str, Routine] = {}
        for name, value in table.items():
            routine = _parse_routine(name, value)
            if name in routines:
                raise declared.DeclarationError(f"routine {name!r} is built in; choose another name")
            user[name] = routine
        routines.update(user)
        return RoutineConfig(path, routines)
    except declared.DeclarationError as exc:
        return RoutineConfig(path, routines, problem=str(exc))


def _parse_routine(name: str, value: Any) -> Routine:
    where = f"routine {name!r}"
    if not ROUTINE_NAME.fullmatch(name):
        raise declared.DeclarationError(f"{where}: routine name must be lowercase letters, digits and hyphens (max 32)")
    table = declared.table(value, where)
    declared.only_keys(table, {"description", "defaults", "steps"}, where)
    description = table.get("description", f"Run routine {name}")
    if not isinstance(description, str) or declared.CONTROL.search(description) or not description.strip():
        raise declared.DeclarationError(f"{where}: description must be one line of text")
    defaults_raw = declared.table(table.get("defaults", {}), f"{where}: defaults")
    defaults: dict[str, str] = {}
    for key, default in defaults_raw.items():
        if not PLACEHOLDER.fullmatch("{" + key + "}"):
            raise declared.DeclarationError(f"{where}: default name {key!r} must be lowercase letters, digits and underscores")
        if not isinstance(default, str) or declared.CONTROL.search(default) or len(default) > 1024:
            raise declared.DeclarationError(f"{where}: default for {key} must be one line of text")
        defaults[key] = default
    steps_raw = table.get("steps")
    if not isinstance(steps_raw, list) or not steps_raw or len(steps_raw) > MAX_ROUTINE_STEPS:
        raise declared.DeclarationError(f"{where}: steps must be a list of 1 to {MAX_ROUTINE_STEPS} tables")
    steps: list[dict[str, Any]] = []
    for index, item in enumerate(steps_raw, 1):
        step = declared.table(item, f"{where}: step {index}")
        declared.only_keys(step, {"capability_id", "args"}, f"{where}: step {index}")
        capability_id = step.get("capability_id")
        if not isinstance(capability_id, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*(\.[a-z][a-z0-9_-]*)+", capability_id):
            raise declared.DeclarationError(f"{where}: step {index} needs a capability_id such as system.checkup")
        if PLACEHOLDER.search(capability_id):
            raise declared.DeclarationError(f"{where}: step {index} capability_id cannot contain an argument")
        args = declared.table(step.get("args", {}), f"{where}: step {index}: args")
        for key in args:
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", key):
                raise declared.DeclarationError(f"{where}: step {index} argument {key!r} is not a valid name")
        if any(declared.CONTROL.search(text) for text in _strings(args)):
            raise declared.DeclarationError(f"{where}: step {index} arguments may not contain control characters")
        steps.append({"capability_id": capability_id, "args": dict(args)})
    return Routine(name=name, description=description.strip()[:240], steps=tuple(steps), defaults=defaults)


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def routine_lines(config: RoutineConfig) -> list[str]:
    lines: list[str] = []
    if config.problem:
        lines.append(f"error: {config.path} is ignored: {config.problem}")
    routines = config.routines.values()
    if not routines:
        return [*lines, f"No routines are declared in {config.path}."] if not config.problem else lines
    for routine in routines:
        args = " ".join(f"{name.upper()}" for name in routine.argument_names())
        source = "built-in" if routine.builtin else str(config.path)
        lines.append(f"{routine.name:12} {routine.description[:72]} [{len(routine.steps)} steps{', ' + args if args else ''}] ({source})")
    return lines


def routine_facts(config: RoutineConfig) -> dict[str, Any]:
    return {
        "path": str(config.path),
        "problem": config.problem,
        "routines": [routine.to_dict() for routine in config.routines.values()],
    }


def _what_happened(state: str, done: list[dict[str, Any]]) -> str:
    finished = sum(item["status"] == "succeeded" for item in done)
    stopped = next((item for item in done if item["status"] not in ("succeeded", "not run")), None)
    left = [item["step"] for item in done if item["status"] == "not run"]
    text = f"stopped after {finished} of {len(done)} steps"
    if stopped:
        text += f". {stopped['step']}: {stopped.get('error') or stopped['status']}"
    else:
        text += f": {state}"
    return text + (f". Not run: {'; '.join(left)}" if left else "")


def routine_capability(routine: Routine, registry: CapabilityRegistry, tasks: Any) -> Capability:
    names = routine.argument_names()

    def normalized(args: dict[str, Any]) -> dict[str, Any]:
        if any(not isinstance(key, str) for key in args):
            raise ArgValidationError("routine arguments must be strings")
        return {key: str(value) for key, value in args.items()}

    def planned_steps(args: dict[str, Any], ctx: CapabilityContext):
        planned = []
        for index, raw in enumerate(routine.steps, 1):
            capability = registry.get(raw["capability_id"])
            if capability.id == PLAN_ID or capability.steps_fn is not None:
                raise CapabilityError(f"routine step {index} cannot be a plan or another routine")
            values = _fill(raw.get("args") or {}, args)
            try:
                checked = capability.prepare(values, ctx.cwd) if capability.paths else capability.validate(values)
            except CapabilityError as exc:
                raise CapabilityError(f"routine step {index} ({capability.id}) is invalid: {exc}") from exc
            planned.append((capability, checked))
        return planned

    def preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        planned = planned_steps(args, ctx)
        shown = [
            {"step": format_step(capability, values), **capability.preview(values, ctx)}
            for capability, values in planned
        ]
        confirms = sorted({facts["confirm"] for facts in shown if facts.get("confirm")})
        return {
            "mutates": any(facts.get("mutates") for facts in shown),
            "effect": f"run routine {routine.name}: {many(len(shown), 'step')} in order and stop at the first failure",
            "routine": routine.name,
            "steps": shown,
            **({"confirm": " ".join(confirms)} if confirms else {}),
        }

    def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        planned = planned_steps(args, ctx)
        try:
            task = tasks.create_plan(
                {
                    "name": f"routine: {routine.name}"[:200],
                    "steps": [
                        {"capability_id": capability.id, "args": values}
                        for capability, values in planned
                    ],
                },
                cwd=ctx.cwd,
            )
            if ctx.approval_id:
                tasks.approve_steps(task["id"], ctx.approval_id)
            task = tasks.run(task["id"], cancel_token=ctx.cancel_token, on_event=ctx.on_event)
            if task["state"] == "waiting_approval":
                task = tasks.cancel(task["id"])
        except Exception as exc:
            raise CapabilityError(str(exc)) from exc
        done = []
        for (capability, values), step in zip(planned, task["steps"]):
            facts = {
                "step": format_step(capability, values),
                "status": "not run" if step["status"] == "pending" else step["status"],
            }
            facts.update({name: step[key] for name, key in (("error", "error"), ("output", "result")) if step.get(key)})
            done.append(facts)
        output = {"routine": routine.name, "task": task["id"], "steps": done}
        if task["state"] != "succeeded":
            raise CapabilityError(_what_happened(task["state"], done), output)
        return output

    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        task = tasks.get(output["task"])
        records = [
            tasks.executor.audit.get(step["audit_id"])
            for step in task["steps"]
            if step.get("audit_id")
        ]
        checked = sum(bool(((record or {}).get("verification") or {}).get("passed")) for record in records)
        wanted = len(routine.steps)
        return VerificationResult(
            task["state"] == "succeeded" and checked == wanted,
            f"{checked} of {wanted} steps done and checked",
        )

    specs = {
        name: ArgSpec(
            "str",
            f"argument {name} for the routine",
            required=name not in routine.defaults,
            default=routine.defaults.get(name),
            pattern=r"(?!-).{1,1024}",
            max_length=1024,
        )
        for name in names
    }
    return Capability(
        id=routine.capability_id,
        description=f"Routine {routine.name}: {routine.description}",
        args=specs,
        risk=frozenset({"read"}),
        permission=f"run routine {routine.name}; its changing steps need exact approval",
        idempotency="depends on the steps",
        rollback="none for the routine as a whole; finished steps stay done",
        preview_fn=preview,
        run_fn=run,
        verify_fn=verify,
        normalize_fn=normalized,
        steps_fn=planned_steps,
        timeout_s=min(3600.0, 60.0 * max(1, len(routine.steps))),
        on_shelf=True,
        phrases=(routine.name, f"{routine.name} routine", routine.description),
    )


def routine_capabilities(config: RoutineConfig, registry: CapabilityRegistry, tasks: Any) -> list[Capability]:
    return [routine_capability(routine, registry, tasks) for routine in config.routines.values()]
