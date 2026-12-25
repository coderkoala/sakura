"""CLI commands for declared local commands and named routines."""

import sys

from .app import SakuraApp
from .cli_common import _emit_json, _interactive_approver, _print_execution
from .local_commands import TEMPLATE as LOCAL_TEMPLATE, local_facts, local_lines
from .routines import TEMPLATE as ROUTINES_TEMPLATE, routine_facts, routine_lines


def _string_args(pairs: list[str] | None) -> dict[str, str]:
    args: dict[str, str] = {}
    for item in pairs or []:
        if "=" not in item:
            raise ValueError(f"--arg expects key=value, got {item!r}")
        key, value = item.split("=", 1)
        if not key:
            raise ValueError(f"--arg expects key=value, got {item!r}")
        args[key] = value
    return args


def _cmd_local(app: SakuraApp, args) -> int:
    sub = getattr(args, "local_command", None) or "list"
    if sub == "template":
        print(LOCAL_TEMPLATE, end="")
        return 0
    if sub == "list":
        if getattr(args, "json", False):
            _emit_json(local_facts(app.local))
        else:
            for line in local_lines(app.local):
                print(line)
        return 1 if app.local.problem else 0
    if sub == "run":
        try:
            values = _string_args(getattr(args, "arg", None))
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        result = app.executor.execute(
            f"local.{args.name}",
            values,
            actor="user",
            source="cli",
            dry_run=bool(getattr(args, "dry_run", False)),
            interactive_approver=None if getattr(args, "dry_run", False) or getattr(args, "json", False) else _interactive_approver(False),
        )
        return _print_execution(result, bool(getattr(args, "json", False)))
    return 2


def _cmd_routines(app: SakuraApp, args) -> int:
    sub = getattr(args, "routines_command", None) or "list"
    if sub == "template":
        print(ROUTINES_TEMPLATE, end="")
        return 0
    if sub == "list":
        if getattr(args, "json", False):
            _emit_json(routine_facts(app.routines))
        else:
            for line in routine_lines(app.routines):
                print(line)
        return 1 if app.routines.problem else 0
    if sub == "show":
        routine = app.routines.routines.get(args.name)
        if routine is None:
            print(f"error: there is no routine named {args.name!r}", file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            _emit_json(routine.to_dict())
        else:
            print(f"{routine.name}: {routine.description}")
            print(f"capability: {routine.capability_id}")
            print(f"arguments: {', '.join(routine.argument_names()) or 'none'}")
            for index, step in enumerate(routine.steps, 1):
                print(f"  {index}. {step['capability_id']} {step.get('args') or ''}".rstrip())
        return 0
    if sub == "run":
        try:
            values = _string_args(getattr(args, "arg", None))
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        result = app.executor.execute(
            f"routine.{args.name}",
            values,
            actor="user",
            source="cli",
            dry_run=bool(getattr(args, "dry_run", False)),
            interactive_approver=None if getattr(args, "dry_run", False) or getattr(args, "json", False) else _interactive_approver(False),
        )
        return _print_execution(result, bool(getattr(args, "json", False)))
    return 2
