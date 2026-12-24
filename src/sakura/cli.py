"""Canonical `sakura` CLI: shell-first, deterministic offline behavior, optional models."""

import argparse
import json
import os
import re
import shlex
import shutil
import sys
import tomllib
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import PRODUCT_NAME, __version__
from .app import SakuraApp
from .approvals import approve_command
from .browser_cli import COMMANDS as BROWSER_COMMANDS
from .browser_cli import add_parser as add_browser_parser
from .config import ConfigError, ROLE_NAMES, WEB_MODES, default_config
from .data import DataError
from .db import DatabaseUnavailable
from .diagnostics import (
    DiagnosticsError,
    build_diagnostics,
    write_diagnostics_bundle,
)
from .documents import DocumentError
from .evals import CATEGORIES, run_evals
from .executor import ExecutionResult
from .gateway import Gateway, ask_on_screen
from .instant import InstantAnswer, answer_now
from .jobs import JobApprovalRequired, JobError, parse_duration_seconds, parse_when
from .kit_cli import add_parser as add_kit_parser
from .web_cli import add_parser as add_web_parser
from .manifest import load_manifest
from .manifest_bridge import (
    bridge_provenance,
    build_manifest_bridge,
    format_bridge_catalog,
    format_bridge_payload,
)
from .mcp import mcp_problem
from .mcp_cli import ACTIONS as MCP_ACTIONS
from .mcp_cli import add_parser as add_mcp_parser
from .memory import MemoryError
from .model_packages import ModelPackageError
from .namespace import NAMESPACES, route_argv
from .piped import NO_QUESTION, Piped, PipedError, incoming, left_unread, take_in
from .planner import PlanResult
from .plans import route_remote
from .privacy import create_private_folders, ensure_private_dir, write_private_json, write_private_text
from .proc import CancelToken, sigint_cancel
from .remote import TEMPLATE as REMOTE_TEMPLATE
from .remote import remote_facts, remote_lines
from .render import (
    capability_lines,
    provenance_documents,
    provenance_execution,
    provenance_memory,
    provenance_plan,
    sources_and_doubts,
)
from .service import ModelServiceError
from .session import SessionError
from .profiles import PROFILES, get_profile
from .providers import LlamaCppProvider
from .tasks import TaskError
from .terminal import Theme, clean, is_screen, safe_output, styled_output

SUBCOMMANDS = [
    "gateway",
    "ask",
    "do",
    "preview",
    "capabilities",
    "kit",
    "permissions",
    "approvals",
    "models",
    "memory",
    "conversations",
    "data",
    "jobs",
    "tasks",
    "docs",
    "session",
    "audit",
    "manifest",
    "remote",
    "mcp",
    "web",
    "browser",
    "status",
    "shell",
    "config",
    "health",
    "diagnostics",
    "eval",
    "dispatch",
    "complete",
]


def _add_json(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON output")


def _emit_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def _parse_kv_args(args_json: str | None, arg_list: list[str] | None) -> dict[str, Any]:
    args: dict[str, Any] = {}
    if args_json:
        parsed = json.loads(args_json)
        if not isinstance(parsed, dict):
            raise ValueError("--args must be a JSON object")
        args.update(parsed)
    for item in arg_list or []:
        if "=" not in item:
            raise ValueError(f"--arg expects key=value, got {item!r}")
        key, raw = item.split("=", 1)
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        args[key] = value
    return args


def _interactive_approver(json_output: bool):
    if json_output or not sys.stdin.isatty():
        return None

    def approve(payload: dict[str, Any]) -> bool | str:
        print("Approval required for exact arguments:")
        print(f"  capability: {payload['capability_id']}")
        print(f"  digest:     {payload['args_digest']}")
        print(f"  args:       {json.dumps(payload['args'], ensure_ascii=False, sort_keys=True)}")
        if payload.get("preview"):
            print(
                f"  preview:    {json.dumps(payload['preview'], ensure_ascii=False, sort_keys=True)}"
            )
        for reason in payload.get("reasons", []):
            print(f"  reason:     {reason}")
        wanted = (payload.get("preview") or {}).get("confirm")
        question = f"This changes production. To approve, type {wanted}: " if wanted else "Approve these exact arguments? [y/N] "
        try:
            answer = input(question).strip()
        except (EOFError, KeyboardInterrupt):
            return False
        return answer if answer == wanted else not wanted and answer.lower() in ("y", "yes")

    return approve


def _print_execution(result: ExecutionResult, json_output: bool) -> int:
    if json_output:
        _emit_json(result.to_dict())
    elif result.status == "preview":
        print(provenance_execution(result))
        print(f"Preview: {result.capability_id}")
        print(f"args digest: {result.args_digest}")
        print(json.dumps({"args": result.args, "preview": result.preview, "policy": result.policy}, indent=2, ensure_ascii=False))
    elif result.status == "approval_required":
        print(provenance_execution(result))
        print(f"Approval required: {result.capability_id}")
        print(f"approval id: {result.approval_id}")
        print(f"args digest: {result.args_digest}")
        for reason in (result.policy or {}).get("reasons", []):
            print(f"reason: {reason}")
        if result.preview:
            print("preview:")
            print(json.dumps(result.preview, indent=2, ensure_ascii=False, sort_keys=True))
        print(f"approve with: {approve_command(result.approval_id, result.args_digest, result.preview)}")
        arguments = shlex.quote(json.dumps(result.args, ensure_ascii=False, sort_keys=True))
        print(f"then run: sakura do {result.capability_id} --args {arguments} --approval-id {result.approval_id}")
    else:
        print(provenance_execution(result))
        print(f"status: {result.status}")
        if result.error:
            print(f"error: {result.error}")
        if result.verification:
            state = "passed" if result.verification.get("passed") else "failed"
            print(f"verification: {state} — {result.verification.get('message')}")
        if result.output is not None:
            print(json.dumps(result.output, indent=2, ensure_ascii=False, default=str))
    if result.status in ("succeeded", "preview"):
        return 0
    if result.status == "approval_required":
        return 2
    return 1


def _print_plan(
    result: PlanResult,
    json_output: bool,
    *,
    suppress_answer: bool = False,
    include_provenance: bool = True,
) -> int:
    if json_output:
        _emit_json(result.to_dict())
    elif result.status == "succeeded":
        if include_provenance:
            print(provenance_plan(result))
        if not suppress_answer:
            print(result.answer or "")
        for line in sources_and_doubts(result):
            print(line)
    elif result.status == "approval_required":
        if include_provenance:
            print(provenance_plan(result))
        print(f"Approval required: {result.error}")
        if result.approval:
            print(f"approval id: {result.approval.get('approval_id')}")
            print(f"args digest: {result.approval.get('args_digest')}")
            print(f"capability: {result.approval.get('capability_id')}")
            print(
                f"preview: {json.dumps(result.approval.get('preview'), ensure_ascii=False, sort_keys=True)}"
            )
    else:
        if include_provenance:
            print(provenance_plan(result))
        print(f"status: {result.status}")
        if result.error:
            print(f"error: {result.error}")
        if result.status == "model_unavailable":
            print(
                "No model server is available for this request. Deterministic Sakura commands still work: "
                "`sakura capabilities`, `sakura status`, `sakura do ...`, `sakura memory`, `sakura jobs`."
            )
    return _plan_exit_code(result)


def _print_instant(instant: InstantAnswer, json_output: bool) -> int:
    ok = instant.result.status == "succeeded"
    if json_output:
        _emit_json(
            {
                "kind": "instant",
                "status": instant.result.status,
                "ok": ok,
                "capability_id": instant.capability_id,
                "args": instant.args,
                "answer": instant.answer,
                "lines": instant.lines,
                "provenance": instant.provenance,
                "elapsed_ms": instant.elapsed_ms,
                "audit_id": getattr(instant.result, "audit_id", None),
            }
        )
    else:
        for line in instant.lines:
            print(line)
    return 0 if ok else 1


def _plan_exit_code(result: PlanResult) -> int:
    codes = {"succeeded": 0, "approval_required": 2, "model_unavailable": 3, "cancelled": 130, "timed_out": 124}
    return codes.get(result.status, 1)


def _ask_metrics_line(result: PlanResult) -> str:
    ttft = f"{result.ttft_ms}ms" if result.ttft_ms is not None else "n/a"
    elapsed = f"{result.elapsed_ms}ms" if result.elapsed_ms is not None else "n/a"
    streamed = "yes" if result.streamed else "no"
    completion = result.usage.get("completion_tokens") if isinstance(result.usage, dict) else None
    tokens = str(completion) if isinstance(completion, (int, float)) else "n/a"
    return f"[sakura ask] ttft={ttft} total={elapsed} streamed={streamed} tokens={tokens}"


def _run_planner_command(
    app: SakuraApp,
    text: str,
    *,
    role: str | None = None,
    explicit_provider: str | None = None,
    save: bool = False,
    extended_context: bool | None = None,
    timeout_s: float | None = None,
    stream: bool = True,
    json_output: bool = False,
    piped: Piped | None = None,
) -> int:
    if stream and not json_output and app.config.gateway_style == "auto" and is_screen(sys.stdout):
        theme = Theme(not os.environ.get("NO_COLOR"))
        ask = partial(
            app.planner.ask,
            text,
            role=role,
            explicit_provider=explicit_provider,
            save=save,
            extended_context=extended_context,
            timeout_s=timeout_s,
            piped=piped,
        )
        with styled_output():
            result = ask_on_screen(app, ask, theme, app.config.gateway_width, decide="open ?sakura and type approve")
            _print_trouble(result, piped)
        return _plan_exit_code(result)
    token = CancelToken()
    printed_chunks = False

    def writer(chunk: str) -> None:
        nonlocal printed_chunks
        if chunk:
            printed_chunks = True
            sys.stdout.write(chunk)
            sys.stdout.flush()

    on_text = writer if (stream and not json_output) else None
    with sigint_cancel(token):
        result = app.planner.ask(
            text,
            role=role,
            explicit_provider=explicit_provider,
            save=save,
            extended_context=extended_context,
            stream=stream,
            on_text=on_text,
            cancel_token=token,
            timeout_s=timeout_s,
            piped=piped,
        )
    if printed_chunks:
        sys.stdout.write("\n")
        sys.stdout.flush()
    if not json_output:
        print(provenance_plan(result), file=sys.stderr)
    if not json_output and result.status in (
        "succeeded",
        "approval_required",
        "cancelled",
        "timed_out",
        "max_steps_exceeded",
    ):
        print(_ask_metrics_line(result), file=sys.stderr)
    code = _print_plan(
        result,
        json_output,
        suppress_answer=printed_chunks,
        include_provenance=False,
    )
    if not json_output:
        _print_trouble(result, piped)
    return code


def _print_trouble(result: PlanResult, piped: Piped | None) -> None:
    """Without a model, what was piped in is not for nothing: the lines that look like the reason."""
    if piped is None or result.status not in ("model_unavailable", "model_verification_failed"):
        return
    where = piped.trouble
    if where:
        print("No model has read it. These lines look like trouble:")
        for at in where[:8]:
            print(f"  {piped.numbers[at]}: {clean(piped.lines[at])[:200]}")
        if len(where) > 8:
            print(f"  and {len(where) - 8} more")
    else:
        print("No model has read it, and no line of it looks like trouble.")


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        parts = [f"{_toml_key(key)} = {_toml_value(item)}" for key, item in value.items()]
        return "{ " + ", ".join(parts) + " }"
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _toml_key(key: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_-]+", key):
        return key
    text = str(key).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _toml_dumps(data: dict[str, Any], prefix: str = "") -> str:
    lines: list[str] = []
    scalars = {k: v for k, v in data.items() if not isinstance(v, dict)}
    tables = {k: v for k, v in data.items() if isinstance(v, dict)}
    if prefix and scalars:
        lines.append(f"[{prefix}]")
    for key, value in scalars.items():
        lines.append(f"{_toml_key(key)} = {_toml_value(value)}")
    if scalars and (tables or prefix):
        lines.append("")
    for key, value in tables.items():
        sub = f"{prefix}.{_toml_key(key)}" if prefix else _toml_key(key)
        lines.append(_toml_dumps(value, sub))
    return "\n".join(lines).strip() + "\n"


# ---------------------------------------------------------------------------
# dispatch / ask / do


def _open_gateway(app: SakuraApp, *, interactive: bool) -> int:
    with styled_output():
        return Gateway(app, interactive=interactive).run()


def _ask_about(app: SakuraApp, text: str, fd: int, **options: Any) -> int:
    """Ask about what is piped in, or say why there is no use in asking."""
    try:
        piped = take_in(fd, lambda: print("Waiting for what is piped in. Ctrl-C stops.", file=sys.stderr) if sys.stderr.isatty() else None)
    except PipedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 130
    return _run_planner_command(app, text, piped=piped, **options)


def _run_dispatch(app: SakuraApp, tokens: list[str], *, dry_run: bool, approval_id: str | None, json_output: bool) -> int:
    if tokens and tokens[0] == "--":
        tokens = tokens[1:]
    bridge = app.manifest_bridge()
    route = route_argv(tokens, cwd=os.getcwd(), manifest_bridge=bridge)
    if route.kind == "ask":
        route = route_remote(route.text or "", app.registry, app.remote) or route
    if route.kind in ("gateway", "ask") and (fd := incoming()) is not None:
        # Never the gateway: that would take each line for something the user typed.
        return _ask_about(app, route.text or NO_QUESTION, fd, json_output=json_output)
    if left_unread(or_coming=True):
        print(f"{tokens[0] if tokens and tokens[0] != '?' else 'This'} does not read what is piped in. To ask about it: ... | ? your question", file=sys.stderr)
    if route.kind == "gateway":
        return _open_gateway(app, interactive=sys.stdin.isatty() and not json_output)
    if route.kind == "ask":
        instant = answer_now(app, route.text or "")
        if instant is not None:
            return _print_instant(instant, json_output)
    if route.kind == "message":
        _emit_json(route.to_dict()) if json_output else print(route.message)
        return 1
    if route.kind == "capability":
        result = app.executor.execute(
            route.capability_id,
            route.args,
            actor="user",
            source="deterministic",
            dry_run=dry_run,
            approval_id=approval_id,
            interactive_approver=None if dry_run else _interactive_approver(json_output),
        )
        return _print_execution(result, json_output)
    if route.kind == "ask":
        return _run_planner_command(app, route.text or "", json_output=json_output)
    if route.kind == "remember":
        try:
            item = app.memory.add("user", route.text or "", source="gateway")
        except MemoryError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if json_output:
            _emit_json(item)
        else:
            print(f"Saved as note {item['id']}. To remove it: sakura memory delete {item['id']}")
        return 0
    if route.kind == "manifest":
        payload = route.manifest or {}
        if json_output:
            _emit_json(route.to_dict())
        else:
            print(bridge_provenance())
            for line in format_bridge_payload(payload):
                print(line)
        return 0 if payload.get("ok") else 1
    if json_output:
        _emit_json(route.to_dict())
    else:
        print(route.message or "Unknown request")
        print("Try: ?sakura, ?sysadmin status, ?music convert INPUT to FORMAT, ?files find large PDFs, ?git status")
    return 1


def _cmd_dispatch(app: SakuraApp, args) -> int:
    return _run_dispatch(
        app,
        list(args.tokens),
        dry_run=args.dry_run,
        approval_id=args.approval_id,
        json_output=bool(args.json),
    )


def _cmd_ask(app: SakuraApp, args) -> int:
    text = " ".join(args.text).strip()
    options = dict(
        role=args.role,
        explicit_provider=args.provider,
        save=bool(getattr(args, "save", False)),
        extended_context=True if getattr(args, "extended_context", False) else None,
        timeout_s=getattr(args, "timeout", None),
        stream=not getattr(args, "no_stream", False),
        json_output=bool(args.json),
    )
    if args.piped:
        fd = incoming(sockets=True)
        if fd is not None:
            return _ask_about(app, text, fd, **options)
        print("error: --piped, and nothing is piped in", file=sys.stderr)
        return 1
    if left_unread():  # a program may have an input that never ends, or that is the rest of a loop
        print("There is text on the input that was not read. To ask about it: sakura ask --piped ...", file=sys.stderr)
    return _run_planner_command(app, text, **options)


def _cmd_do(app: SakuraApp, args, *, force_preview: bool = False) -> int:
    try:
        capability_args = _parse_kv_args(args.args, args.arg)
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    dry_run = force_preview or bool(getattr(args, "dry_run", False))
    result = app.executor.execute(
        args.capability,
        capability_args,
        actor="user",
        source="cli",
        dry_run=dry_run,
        approval_id=getattr(args, "approval_id", None),
        interactive_approver=None if dry_run else _interactive_approver(bool(args.json)),
    )
    return _print_execution(result, bool(args.json))


# ---------------------------------------------------------------------------
# discovery / models / approvals


def _cmd_capabilities(app: SakuraApp, args) -> int:
    text = " ".join(args.words)
    if app.registry.has(text):
        described = app.registry.get(text).describe()
        _emit_json(described) if args.json else print(json.dumps(described, indent=2, ensure_ascii=False))
        return 0
    found = app.registry.search(text)
    if not found:
        print(f"error: no capability matches {text!r}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json([cap.describe() for cap in found])
    else:
        print("\n".join(capability_lines(found)))
    return 0


def _cmd_permissions(app: SakuraApp, args) -> int:
    payload = {
        "requires_approval_risks": ["destructive", "privileged", "external", "irreversible"],
        "model_modify_requires_approval": True,
        "model_self_approval": False,
        "approval_binding": "sha256 canonical capability+args, single-use, expiring",
        "model_path_policy": "restricted to current workspace; sensitive paths denied",
        "shell_policy": "typed capabilities only; no arbitrary shell strings",
        "provider_policy": "local providers loopback only; no silent cloud fallback; cloud requires configured provider and explicit --provider",
        "approval_ttl_seconds": app.config.approval_ttl_seconds,
        "pending_approvals": len(app.approvals.list("pending")),
    }
    if args.json:
        _emit_json(payload)
    else:
        for key, value in payload.items():
            print(f"{key}: {value}")
    return 0


def _cmd_approvals(app: SakuraApp, args) -> int:
    try:
        if args.approvals_command == "list":
            items = app.approvals.list(args.status)
            if args.json:
                _emit_json(items)
            else:
                for item in items:
                    print(
                        f"{item['id']}  {item['status']:9} {item['capability_id']} digest={item['args_digest']} expires={item['expires_at']}"
                    )
                if not items:
                    print("No approvals.")
            return 0
        if args.approvals_command == "show":
            item = app.approvals.get(args.id)
            if args.json:
                _emit_json(item)
            else:
                print(json.dumps(item, indent=2, ensure_ascii=False, default=str))
            return 0
        if args.approvals_command == "approve":
            item = app.approvals.approve(args.id, args.digest, confirm=args.confirm)
        elif args.approvals_command == "deny":
            item = app.approvals.deny(args.id, args.digest)
        else:
            return 2
        if args.json:
            _emit_json(item)
        else:
            print(f"{item['id']} is now {item['status']}")
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_remote(app: SakuraApp, args) -> int:
    if args.remote_command == "template":
        print(REMOTE_TEMPLATE, end="")
        return 0
    remote = app.remote
    if args.remote_command != "check" or remote.problem or not remote.hosts:
        _emit_json(remote_facts(remote)) if args.json else print("\n".join(remote_lines(remote)))
        return 1 if remote.problem else 0
    if args.host and args.host not in remote.hosts:
        print(f"error: {args.host} is not declared in {remote.path}", file=sys.stderr)
        return 1
    results = []
    for name in [args.host] if args.host else remote.hosts:
        result = app.executor.execute(f"remote.{name}.status", {}, actor="user", source="cli")
        results.append(result)
        if not args.json:
            output = result.output or {}
            print(f"ok     {name}: {output['hostname']}, load {output['load_average'][0]}" if result.ok else f"failed {result.error}")
    if args.json:
        _emit_json([result.to_dict() for result in results])
    return 0 if all(result.ok for result in results) else 1


def _service_status_lines(payload: dict[str, Any]) -> list[str]:
    if payload.get("installed"):
        match = "matches config" if payload.get("unit_matches_config") else "differs from config"
        lines = [
            f"unit: {payload['unit_name']} at {payload['unit_path']} (installed, {match})"
        ]
    else:
        lines = [f"unit: {payload['unit_name']} at {payload['unit_path']} (not installed)"]
    package = payload.get("package_verification")
    if isinstance(package, dict):
        lines.append(
            "package verification: "
            f"{package.get('status')} license={package.get('license') or '-'} "
            f"digest={package.get('package_digest') or '-'}"
        )
    lines.extend(
        [
            f"role: {payload['role']} provider={payload['provider_id']} model={payload['model']}",
            f"alias: {payload['alias']}",
            f"profile: {payload['profile']} context={payload['context_length']} port={payload['port']}",
            f"binary: {payload['binary']}",
            f"model path: {payload['model_path']} ({'exists' if payload.get('model_exists') else 'missing'})",
        ]
    )
    systemd = payload.get("systemd") or {}
    if systemd.get("available"):
        lines.append(
            "systemd: "
            f"load={systemd.get('load_state') or '-'} "
            f"active={systemd.get('active_state') or '-'} "
            f"substate={systemd.get('sub_state') or '-'} "
            f"enabled={'yes' if systemd.get('enabled') else 'no'} "
            f"file_state={systemd.get('unit_file_state') or '-'}"
        )
    else:
        lines.append(f"systemd: unavailable ({systemd.get('error') or 'unknown error'})")
    health = payload.get("health") or {}
    endpoint = health.get("endpoint_url") or payload.get("endpoint_url")
    if health.get("probed"):
        if health.get("ok"):
            present = health.get("model_present")
            present_text = "unknown" if present is None else ("yes" if present else "no")
            lines.append(
                f"endpoint: {endpoint} reachable (model_present={present_text})"
            )
        else:
            lines.append(f"endpoint: {endpoint} unavailable ({health.get('detail')})")
    else:
        lines.append(f"endpoint: {endpoint} (probe disabled)")
    return lines


def _cmd_models_service(app: SakuraApp, args) -> int:
    action = args.service_command
    spec_kwargs = {
        "profile": getattr(args, "profile", None),
        "model_path": getattr(args, "model_path", None),
        "alias": getattr(args, "alias", None),
        "port": getattr(args, "port", None),
        "extended_context": bool(getattr(args, "extended_context", False)),
    }
    role = getattr(args, "role", None) or "primary"
    try:
        if action == "render":
            result = app.model_service.render(
                role,
                allow_missing_model=bool(getattr(args, "allow_missing_model", False)),
                **spec_kwargs,
            )
            if args.json:
                _emit_json(result)
            else:
                sys.stdout.write(result["unit"])
            return 0
        if action == "install":
            target = Path(args.dir).expanduser() if getattr(args, "dir", None) else None
            result = app.model_service.install(
                role,
                directory=target,
                dry_run=bool(getattr(args, "dry_run", False)),
                force=bool(getattr(args, "force", False)),
                allow_missing_model=bool(getattr(args, "allow_missing_model", False)),
                **spec_kwargs,
            )
            if args.json:
                _emit_json(result)
            else:
                if result["dry_run"]:
                    if not result["existing"]:
                        state = "Would install"
                    else:
                        state = "Would update" if result["changed"] else "Already up to date"
                elif result["written"]:
                    state = "Installed"
                elif result["unchanged"]:
                    state = "Already up to date"
                else:
                    state = "Not written"
                print(f"{state}: {result['unit_path']}")
                print(f"digest: {result['digest']}")
                for step in result.get("next_steps", []):
                    print(f"  next: {step}")
            return 0
        if action == "status":
            result = app.model_service.status(
                role,
                probe=not bool(getattr(args, "no_probe", False)),
                **spec_kwargs,
            )
            if args.json:
                _emit_json(result)
            else:
                for line in _service_status_lines(result):
                    print(line)
            return 0

        lifecycle = getattr(app.model_service, action)
        result = lifecycle(dry_run=bool(getattr(args, "dry_run", False)))
        if args.json:
            _emit_json(result)
        else:
            state = "dry-run" if result["dry_run"] else ("ok" if result["ok"] else "failed")
            print(f"{action}: {state} ({result['unit_name']})")
            for command in result.get("commands", []):
                print(f"  command: {shlex.join(command)}")
            for path in result.get("planned_removals", []):
                if result.get("removed"):
                    note = "removed"
                elif result["dry_run"]:
                    note = "planned removal"
                else:
                    note = "not removed"
                print(f"  remove: {path} ({note})")
            for record in result.get("results", []):
                if record.get("stdout"):
                    print(f"  stdout: {record['stdout']}")
                if record.get("stderr"):
                    print(f"  stderr: {record['stderr']}")
            if result.get("error"):
                print(f"error: {result['error']}", file=sys.stderr)
        return 0 if result["ok"] else 1
    except ModelServiceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _package_verify_lines(result: dict[str, Any]) -> list[str]:
    role = result.get("role")
    label = result.get("catalog_entry") or "-"
    if role:
        label = f"{label} (role={role})"
    if not result.get("applicable"):
        return [f"model package: {label} — not applicable (no local package)"]
    lines = [
        f"model package: {label} model={result.get('model') or '-'}",
        f"status: {result.get('status')} ok={'yes' if result.get('ok') else 'no'}",
        f"license: {result.get('license') or '-'}",
        f"package digest: {result.get('package_digest') or '-'}",
        f"model path: {result.get('model_path') or '-'}",
    ]
    if result.get("verified_at"):
        lines.append(f"verified at: {result['verified_at']}")
    if result.get("error"):
        lines.append(f"error: {result['error']}")
    files = result.get("files") or result.get("expected_files") or []
    for item in files:
        expected_sha = item.get("expected_sha256") or item.get("sha256") or "-"
        actual_sha = item.get("sha256") if "expected_sha256" in item else None
        expected_size = item.get("expected_size_bytes", item.get("size_bytes"))
        actual_size = item.get("size_bytes") if "expected_sha256" in item else None
        detail = f"  {item.get('path')} [{item.get('role', 'model')}]"
        if "ok" in item:
            detail += f" ok={'yes' if item.get('ok') else 'no'}"
        if actual_size is not None:
            detail += f" size={actual_size}/{expected_size}"
        if expected_sha != "-":
            detail += f" sha256={expected_sha}"
            if actual_sha and actual_sha != expected_sha:
                detail += f" actual={actual_sha}"
        if item.get("error"):
            detail += f" error={item['error']}"
        lines.append(detail)
    return lines


def _cmd_models_verify(app: SakuraApp, args) -> int:
    try:
        if args.all:
            if args.role:
                print("error: --all cannot be combined with a role", file=sys.stderr)
                return 1
            results = app.model_packages.verify_all()
            payload = {
                "ok": all(item.get("ok") for item in results),
                "packages": results,
            }
            if args.json:
                _emit_json(payload)
            else:
                for item in results:
                    for line in _package_verify_lines(item):
                        print(line)
                if not results:
                    print("No local model packages configured.")
            return 0 if payload["ok"] else 1
        role = args.role or app.config.default_role
        result = app.model_packages.verify_role(role)
        if args.json:
            _emit_json(result)
        else:
            for line in _package_verify_lines(result):
                print(line)
        return 0 if result.get("ok") else 1
    except ModelPackageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_models(app: SakuraApp, args) -> int:
    sub = getattr(args, "models_command", None) or "status"
    if sub == "service":
        return _cmd_models_service(app, args)
    if sub == "verify":
        return _cmd_models_verify(app, args)
    if sub == "endpoint":
        role = args.role
        try:
            resolved = app.models.resolve(role)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        payload = {
            "role": role,
            "model": resolved.entry.model,
            "revision": resolved.entry.revision,
            "provider_id": resolved.provider_config.id,
            "provider_type": resolved.provider_config.type,
            "locality": resolved.provider_config.locality,
            "base_url": resolved.provider_config.base_url,
            "api_style": "openai-compatible",
            "context_length": resolved.entry.context_length,
            "context_extended": resolved.entry.context_extended,
            "context_mode": app.config.context_mode,
            "effective_context_length": app.config.role_context_length(role),
            "note": "Aider/other OpenAI-compatible clients can use base_url + model; no Pi dependency",
            "package_verification": app.model_packages.inspect_role(role),
        }
        if args.json:
            _emit_json(payload)
        else:
            print(f"role: {payload['role']}")
            print(f"model: {payload['model']}")
            print(f"provider: {payload['provider_id']} ({payload['provider_type']}, {payload['locality']})")
            print(f"openai-compatible base URL: {payload['base_url']}")
            print(f"context: {payload['context_length']} (explicit extended mode: {payload['context_extended']})")
        return 0
    if sub == "profiles":
        profiles = []
        for name in sorted(PROFILES):
            item = PROFILES[name].to_dict()
            item["default"] = name == app.config.inference_profile
            profiles.append(item)
        if args.json:
            _emit_json({"default_profile": app.config.inference_profile, "profiles": profiles})
        else:
            for item in profiles:
                marker = "*" if item["default"] else " "
                print(f"{marker} {item['name']:18} {item['description']}")
        return 0
    if sub == "launch-command":
        role = args.role
        try:
            resolved = app.models.resolve(role)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if not isinstance(resolved.provider, LlamaCppProvider):
            print(
                f"error: role {role!r} uses provider {resolved.provider_config.id!r} "
                f"({resolved.provider_config.type}); launch-command is for type='llama_cpp' providers",
                file=sys.stderr,
            )
            return 1
        model_path = (
            args.model_path
            or resolved.entry.model_path
            or resolved.provider_config.model_path
        )
        if not model_path:
            print(
                "error: no model_path configured for provider and --model-path not supplied",
                file=sys.stderr,
            )
            return 1
        profile_name = args.profile or app.config.inference_profile
        try:
            profile = get_profile(profile_name)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        context_length = profile.context_length
        if args.extended_context:
            context_length = app.config.role_model(role).context_extended
        elif args.profile is None:
            context_length = app.config.role_context_length(role)
        argv = resolved.provider.launch_command(
            model_path,
            port=args.port,
            profile=profile,
            context_length=context_length,
            model_alias=args.alias or resolved.entry.model,
        )
        payload = {
            "role": role,
            "provider_id": resolved.provider_config.id,
            "model": resolved.entry.model,
            "alias": args.alias or resolved.entry.model,
            "profile": profile.name,
            "model_path": str(Path(model_path).expanduser()),
            "base_url": resolved.provider_config.base_url,
            "context_length": context_length,
            "argv": argv,
            "command": " ".join(shlex.quote(part) for part in argv),
            "package_verification": app.model_packages.inspect_role(role),
        }
        if args.json:
            _emit_json(payload)
        else:
            print(payload["command"])
        return 0
    if sub == "show":
        role = args.role
        try:
            status = app.models.active_status(role=role, probe=not args.no_probe)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        payload = status.to_dict()
        payload["package_verification"] = app.model_packages.inspect_role(role)
        if args.json:
            _emit_json(payload)
        else:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    statuses = app.models.status(probe=not args.no_probe)
    rows = [
        {**status.to_dict(), "package_verification": app.model_packages.inspect_role(status.role)}
        for status in statuses
    ]
    if args.json:
        _emit_json(rows)
    else:
        for row in rows:
            marker = "*" if row["role"] == app.config.default_role else " "
            state = "available" if row["available"] else "unavailable"
            package = row.get("package_verification") or {}
            package_text = f" package={package.get('status')}" if package.get("applicable") else ""
            print(
                f"{marker} {row['role']:10} {row['model'] or '-':58} provider={row['provider_id'] or '-'} "
                f"locality={row['locality'] or '-'} {state}: {row['detail']}{package_text}"
            )
    return 0


# ---------------------------------------------------------------------------
# memory / conversations


def _parse_expiry_args(args) -> dict[str, Any]:
    if getattr(args, "clear_expiry", False):
        return {"expires_at": None}
    expires_in = getattr(args, "expires_in", None)
    expires_at = getattr(args, "expires_at", None)
    if expires_in:
        return {"expires_at": parse_when("+" + str(expires_in))}
    if expires_at:
        return {"expires_at": parse_when(str(expires_at))}
    return {}


def _cmd_memory(app: SakuraApp, args) -> int:
    try:
        sub = args.memory_command
        if sub == "add":
            content = " ".join(args.content)
            expiry = _parse_expiry_args(args)
            item = app.memory.add(
                args.scope,
                content,
                project_path=args.project,
                source=getattr(args, "source", None) or "cli",
                sensitivity="sensitive" if getattr(args, "sensitive", False) else "normal",
                expires_at=expiry.get("expires_at"),
            )
            if args.json:
                _emit_json(item)
            else:
                print(f"Stored memory {item['id']} ({item['scope']}).")
            return 0
        if sub == "list":
            items = app.memory.list(
                scope=args.scope,
                project_path=args.project,
                include_expired=getattr(args, "include_expired", False),
            )
            if args.json:
                _emit_json(items)
            else:
                if items:
                    print(provenance_memory())
                for item in items:
                    location = f" project={item['project_path']}" if item.get("project_path") else ""
                    flags = []
                    if item.get("sensitivity") == "sensitive":
                        flags.append("sensitive")
                    if item.get("expired"):
                        flags.append("expired")
                    marker = f" ({','.join(flags)})" if flags else ""
                    print(
                        f"{item['id']:4} [{item['scope']}]{location}{marker}: {item['content']}"
                    )
                if not items:
                    print("No memories.")
            return 0
        if sub == "search":
            query = " ".join(args.query)
            items = app.memory.search(
                query,
                scope=args.scope,
                project_path=args.project,
                limit=args.limit,
                include_expired=getattr(args, "include_expired", False),
                include_sensitive=True,
                reveal_sensitive=False,
            )
            if args.json:
                _emit_json(items)
            else:
                if items:
                    print(provenance_memory())
                for item in items:
                    snippet = item.get("snippet") or item["content"]
                    print(f"{item['id']:4} [{item['scope']}]: {snippet}")
                if not items:
                    print("No matching memories.")
            return 0
        if sub == "show":
            item = app.memory.get(
                args.id, reveal_sensitive=getattr(args, "reveal", False)
            )
            if args.json:
                _emit_json(item)
            else:
                print(provenance_memory(item.get("source")))
                print(json.dumps(item, indent=2, ensure_ascii=False))
            return 0
        if sub == "edit":
            expiry = _parse_expiry_args(args)
            item = app.memory.edit(
                args.id,
                " ".join(args.content),
                sensitivity=getattr(args, "sensitivity", None),
                **expiry,
            )
            if args.json:
                _emit_json(item)
            else:
                print(f"Updated memory {item['id']}.")
            return 0
        if sub == "delete":
            removed = app.memory.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print("Deleted." if removed else "Memory not found.")
            return 0 if removed else 1
        if sub == "export":
            include_sensitive = getattr(args, "include_sensitive", False)
            if args.out:
                path = app.memory.export_to(
                    args.out, include_sensitive=include_sensitive
                )
                if args.json:
                    _emit_json({"exported_to": str(path)})
                else:
                    print(f"Exported memories to {path}")
            else:
                _emit_json(app.memory.export_data(include_sensitive=include_sensitive))
            return 0
        if sub == "import":
            count = app.memory.import_from(args.file)
            if args.json:
                _emit_json({"imported": count})
            else:
                print(f"Imported {count} memory item(s).")
            return 0
        return 2
    except (MemoryError, JobError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_conversations(app: SakuraApp, args) -> int:
    try:
        sub = args.conversations_command
        if sub == "list":
            items = app.conversations.list_conversations()
            if args.json:
                _emit_json(items)
            else:
                for item in items:
                    print(f"{item['conversation_id']} messages={item['messages']} last={item['last_at']}")
                if not items:
                    print("No conversations.")
            return 0
        if sub == "show":
            messages = app.conversations.get_messages(args.id)
            if args.json:
                _emit_json(messages)
            else:
                for message in messages:
                    print(f"[{message['created_at']}] {message['role']}: {message['content']}")
            return 0
        if sub == "delete":
            count = app.conversations.delete(args.id)
            if args.json:
                _emit_json({"deleted": count, "conversation_id": args.id})
            else:
                print(f"Deleted {count} message(s).")
            return 0 if count else 1
        if sub == "export":
            if args.out:
                path = app.conversations.export_to(args.out, args.id)
                if args.json:
                    _emit_json({"exported_to": str(path)})
                else:
                    print(f"Exported conversations to {path}")
            else:
                _emit_json(app.conversations.export_data(args.id))
            return 0
        if sub == "prune":
            if getattr(args, "apply", False) and getattr(args, "dry_run", False):
                print("error: --apply and --dry-run are mutually exclusive", file=sys.stderr)
                return 2
            seconds = parse_duration_seconds(args.older_than)
            cutoff = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(
                timespec="seconds"
            )
            apply = bool(args.apply and not getattr(args, "dry_run", False))
            result = app.conversations.prune_before(cutoff, apply=apply)
            if args.json:
                _emit_json(result)
            else:
                verb = "Deleted" if apply else "Would delete"
                print(
                    f"{verb} {result['messages']} message(s) across "
                    f"{result['conversations']} conversation(s) older than {result['cutoff']}."
                )
                if not apply:
                    print("Dry-run preview; pass --apply to delete.")
            return 0
        return 2
    except (JobError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_data(app: SakuraApp, args) -> int:
    try:
        sub = args.data_command
        apply = bool(getattr(args, "apply", False))
        dry_run = bool(getattr(args, "dry_run", False))
        if apply and dry_run:
            print("error: --apply and --dry-run are mutually exclusive", file=sys.stderr)
            return 2
        if sub == "export":
            if args.out:
                bundle = app.data.export_data(
                    include_sensitive=getattr(args, "include_sensitive", False)
                )
                path = write_private_json(args.out, bundle)
                payload = {
                    "exported_to": str(path),
                    "schema_version": bundle["schema_version"],
                    "memories": len(bundle["memories"]),
                    "conversations": len(bundle["conversations"]),
                    "omitted_sensitive_memories": bundle["omitted_sensitive_memories"],
                    "omitted_expired_memories": bundle["omitted_expired_memories"],
                }
                if args.json:
                    _emit_json(payload)
                else:
                    print(f"Exported data bundle to {path}")
            else:
                _emit_json(
                    app.data.export_data(
                        include_sensitive=getattr(args, "include_sensitive", False)
                    )
                )
            return 0
        if sub == "restore":
            result = app.data.restore_from(
                args.file,
                apply=apply and not dry_run,
                replace=bool(args.replace),
                confirm_replace=bool(args.confirm_replace),
            )
            if args.json:
                _emit_json(result)
            else:
                state = "Applied" if result["applied"] else "Dry-run preview"
                print(f"{state} restore ({result['mode']}) from {result['file']}.")
                print(
                    f"  memories: add {result['memories']['to_add']}, "
                    f"skip existing {result['memories']['skipped_existing']}"
                )
                print(
                    f"  conversations: add {result['conversations']['to_add']}, "
                    f"skip existing {result['conversations']['skipped_existing']} "
                    f"({result['conversations']['messages_to_add']} message(s))"
                )
                for warning in result.get("warnings", []):
                    print(f"warning: [{warning['code']}] {warning['message']}")
                if not result["applied"]:
                    print(
                        "No changes made; pass --apply to restore "
                        "(replace also requires --confirm-replace)."
                    )
            return 0
        if sub == "delete":
            result = app.data.delete(args.scope, apply=apply and not dry_run)
            if args.json:
                _emit_json(result)
            else:
                state = "Deleted" if result["applied"] else "Dry-run preview"
                print(
                    f"{state}: scope={result['scope']} memories={result['memories']} "
                    f"conversations={result['conversations']} messages={result['messages']}"
                )
                if not result["applied"]:
                    print("No changes made; pass --apply to delete.")
            return 0
        if sub == "prune":
            result = app.data.prune(apply=apply and not dry_run)
            if args.json:
                _emit_json(result)
            else:
                state = "Applied" if result["applied"] else "Dry-run preview"
                print(f"{state} prune.")
                print(f"  expired memories: {result['memories']['count']}")
                conversations = result["conversations"]
                if conversations.get("enabled"):
                    print(
                        f"  conversations older than {conversations['cutoff']}: "
                        f"{conversations['messages']} message(s) across "
                        f"{conversations['conversations']} conversation(s)"
                    )
                else:
                    print(
                        "  conversation retention: disabled (conversation_retention_days=0); "
                        "use `sakura conversations prune --older-than ...` explicitly."
                    )
                if not result["applied"]:
                    print("No changes made; pass --apply to prune.")
            return 0
        if sub == "verify":
            report = (
                app.data.verify_file(args.file)
                if getattr(args, "file", None)
                else app.data.verify_live()
            )
            if args.json:
                _emit_json(report)
            else:
                print(f"ok: {report['ok']}")
                if report.get("file"):
                    print(f"file: {report['file']}")
                    perms = report["checks"]["permissions"]
                    print(
                        f"permissions: mode={perms.get('mode')} "
                        f"expected={perms.get('expected', '0600')} ok={perms['ok']}"
                    )
                    if report.get("summary"):
                        summary = report["summary"]
                        print(
                            f"memories: {summary['memories']} (sensitive={summary['sensitive_memories']})  "
                            f"conversations: {summary['conversations']}  messages: {summary['messages']}"
                        )
                else:
                    print(
                        f"database: integrity={report['checks']['database']['integrity']} "
                        f"secure_delete={report['checks']['database']['secure_delete']}  "
                        f"fts_ok={report['checks']['fts']['ok']}"
                    )
                    summary = report["summary"]
                    print(
                        f"memories: total={summary['memories_total']} active={summary['memories_active']} "
                        f"expired={summary['memories_expired']} sensitive={summary['memories_sensitive']}  "
                        f"conversations: {summary['conversations']}  messages: {summary['messages']}"
                    )
                for error in report.get("errors", []):
                    print(f"  error [{error['code']}]: {error['message']}")
                for warning in report.get("warnings", []):
                    print(f"  warning [{warning['code']}]: {warning['message']}")
            return 0 if report["ok"] else 1
        return 2
    except (DataError, MemoryError, JobError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


# ---------------------------------------------------------------------------
# jobs / audit / manifest / status / health


def _task_exit_code(task: dict[str, Any]) -> int:
    state = task.get("state")
    if state in ("succeeded", "queued", "paused", "running"):
        return 0
    if state == "waiting_approval":
        return 2
    return 1


def _print_task(task: dict[str, Any], json_output: bool) -> None:
    if json_output:
        _emit_json(task)
        return
    progress = task["progress"]
    print(f"task: {task['id']}")
    print(f"name: {task['name']}")
    print(f"state: {task['state']}")
    print(f"progress: {progress['completed']}/{progress['total']} completed")
    if task.get("error"):
        print(f"error: {task['error']}")
    for step in task["steps"]:
        print(
            f"  {step['step_index'] + 1}. {step['step_id']} [{step['status']}] "
            f"{step['capability_id']} attempts={step['attempts']}"
        )
        if step.get("approval_id"):
            print(f"     approval: {step['approval_id']} digest={step.get('args_digest')}")
        if step.get("audit_id") is not None:
            print(f"     audit: {step['audit_id']}")
        if step.get("error"):
            print(f"     error: {step['error']}")


def _cmd_tasks(app: SakuraApp, args) -> int:
    try:
        sub = args.tasks_command
        if sub == "create":
            if args.plan == "-":
                raw = sys.stdin.read()
            else:
                raw = Path(args.plan).expanduser().read_text(encoding="utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise TaskError(f"invalid task plan JSON: {exc}") from exc
            task = app.tasks.create_plan(payload, cwd=os.getcwd())
            _print_task(task, bool(args.json))
            return 0
        if sub == "list":
            tasks = app.tasks.list(state=args.state, limit=args.limit)
            if args.json:
                _emit_json(tasks)
            else:
                for task in tasks:
                    progress = task["progress"]
                    print(
                        f"{task['id']}  {task['state']:16} "
                        f"{progress['completed']}/{progress['total']}  {task['name']}"
                    )
                if not tasks:
                    print("No tasks.")
            return 0
        if sub == "show":
            _print_task(app.tasks.get(args.id), bool(args.json))
            return 0
        if sub == "run":
            task = app.tasks.run(args.id, max_steps=args.max_steps)
            _print_task(task, bool(args.json))
            return _task_exit_code(task)
        if sub == "resume":
            task = app.tasks.resume(args.id, max_steps=args.max_steps)
            _print_task(task, bool(args.json))
            return _task_exit_code(task)
        if sub == "pause":
            task = app.tasks.pause(args.id)
            _print_task(task, bool(args.json))
            return 0
        if sub == "cancel":
            task = app.tasks.cancel(args.id)
            _print_task(task, bool(args.json))
            return 0
        if sub == "retry":
            task = app.tasks.retry(
                args.id, step=args.step, max_steps=args.max_steps
            )
            _print_task(task, bool(args.json))
            return _task_exit_code(task)
        if sub == "delete":
            removed = app.tasks.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print("Deleted." if removed else "Task not found.")
            return 0 if removed else 1
        return 2
    except (TaskError, OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _print_index_reports(report: dict[str, Any], json_output: bool) -> None:
    if json_output:
        _emit_json(report)
        return
    reports = report.get("roots") if isinstance(report.get("roots"), list) else [report]
    for item in reports:
        if item.get("error"):
            print(f"root: {item.get('root')} error={item['error']}")
        else:
            print(
                f"root: {item['root']} indexed={item['indexed']} updated={item['updated']} "
                f"unchanged={item['unchanged']} removed={item['removed']} "
                f"documents={item['documents']} chunks={item['chunks']} vectors={item['vectors']} "
                f"embeddings={'on' if item.get('embeddings_enabled') else 'off'}"
            )
            skipped = item.get("skipped_counts") or {}
            if skipped:
                print(
                    "  skipped: "
                    + ", ".join(f"{key}={value}" for key, value in sorted(skipped.items()))
                )
        for warning in item.get("warnings", []):
            print(f"  warning: {warning}")
    totals = report.get("totals")
    if isinstance(totals, dict):
        print(
            f"totals: roots={totals['roots']} indexed={totals['indexed']} "
            f"updated={totals['updated']} unchanged={totals['unchanged']} "
            f"removed={totals['removed']} documents={totals['documents']} "
            f"chunks={totals['chunks']} vectors={totals['vectors']}"
        )


def _cmd_docs(app: SakuraApp, args) -> int:
    try:
        sub = args.docs_command
        if sub == "add":
            report = app.documents.add(
                args.root, embeddings=bool(args.embeddings), cwd=os.getcwd()
            )
            _print_index_reports(report, bool(args.json))
            return 0
        if sub == "list":
            roots = app.documents.list_roots()
            if args.json:
                _emit_json(roots)
            else:
                for root in roots:
                    print(
                        f"{root['root_path']}  documents={root['documents']} chunks={root['chunks']} "
                        f"vectors={root['vectors']} embeddings={'on' if root['embeddings_enabled'] else 'off'} "
                        f"last={root.get('last_indexed_at') or '-'}"
                    )
                if not roots:
                    print("No document roots granted.")
            return 0
        if sub == "status":
            status = app.documents.status()
            if args.json:
                _emit_json(status)
            else:
                print(
                    f"roots: {status['roots']}  documents: {status['documents']}  "
                    f"chunks: {status['chunks']}  vectors: {status['vectors']}  fts_rows: {status['fts_rows']}"
                )
                embeddings = status["embeddings"]
                if embeddings.get("configured"):
                    print(
                        f"embeddings: configured model={embeddings['model']} "
                        f"provider={embeddings['provider_id']} base_url={embeddings['base_url']}"
                    )
                else:
                    print(f"embeddings: unavailable ({embeddings.get('detail')})")
                models = embeddings.get("vector_models") or {}
                if models:
                    print(
                        "vector models: "
                        + ", ".join(f"{name}={count}" for name, count in sorted(models.items()))
                    )
            return 0
        if sub == "search":
            result = app.documents.search(
                " ".join(args.query),
                limit=args.limit,
                root=args.root,
                use_embeddings=not args.no_embeddings,
                cwd=os.getcwd(),
            )
            if args.json:
                _emit_json(result)
            else:
                print(provenance_documents(result))
                embeddings = result.get("embeddings", {})
                if str(embeddings.get("status", "")).startswith("unavailable:"):
                    print(f"warning: embeddings {embeddings['status']}", file=sys.stderr)
                if not result["results"]:
                    print("No matching documents.")
                for item in result["results"]:
                    print(f"{item['citation']}  score={item['score']}  {item['snippet']}")
            return 0
        if sub == "refresh":
            report = app.documents.refresh(
                args.root,
                embeddings=args.embeddings,
                cwd=os.getcwd(),
            )
            _print_index_reports(report, bool(args.json))
            return 0
        if sub == "rebuild":
            report = app.documents.rebuild(
                args.root,
                embeddings=args.embeddings,
                cwd=os.getcwd(),
            )
            _print_index_reports(report, bool(args.json))
            return 0
        if sub == "remove":
            report = app.documents.remove(args.root, cwd=os.getcwd())
            if args.json:
                _emit_json(report)
            else:
                print(
                    f"Removed root {report['removed_root']} "
                    f"(documents={report['documents_removed']} chunks={report['chunks_removed']} "
                    f"vectors={report['vectors_removed']})"
                )
            return 0
        if sub == "clear":
            report = app.documents.clear()
            if args.json:
                _emit_json(report)
            else:
                cleared = report["cleared"]
                print(
                    f"Cleared document index: roots={cleared['roots']} documents={cleared['documents']} "
                    f"chunks={cleared['chunks']} vectors={cleared['vectors']}"
                )
            return 0
        if sub == "verify":
            report = app.documents.verify()
            if args.json:
                _emit_json(report)
            else:
                print(f"ok: {report['ok']}")
                summary = report["summary"]
                print(
                    f"roots: {summary['roots']}  documents: {summary['documents']}  "
                    f"chunks: {summary['chunks']}  fts_rows: {summary['fts_rows']}  "
                    f"vectors: {summary['vectors']}"
                )
                for error in report.get("errors", []):
                    print(f"  error [{error['code']}]: {error['message']}")
            return 0 if report["ok"] else 1
        return 2
    except (DocumentError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _session_human_lines(session: dict[str, Any]) -> list[str]:
    allowed = session.get("allowed_capabilities")
    allowed_text = "unrestricted" if allowed is None else ", ".join(allowed) or "none"
    usage = session.get("usage", {})
    window_usage = session.get("rate_window_usage", {})

    def limit(value: Any) -> str:
        value = int(value or 0)
        return "unlimited" if value == 0 else str(value)

    lines = [
        f"session: {session['name']}",
        f"allowed capabilities: {allowed_text}",
        "per-ask budgets: "
        f"model={limit(session['max_model_calls_per_ask'])} "
        f"tool={limit(session['max_tool_calls_per_ask'])} "
        f"mutating={limit(session['max_mutating_calls_per_ask'])}",
        f"task call budget: {limit(session['max_task_calls'])}",
        f"rate limits ({session['rate_window_seconds']}s window): "
        f"model={limit(session['max_model_calls_per_window'])} "
        f"tool={limit(session['max_tool_calls_per_window'])} "
        f"mutating={limit(session['max_mutating_calls_per_window'])}",
        f"usage: model_calls={usage.get('model_calls', 0)} "
        f"tool_calls={usage.get('tool_calls', 0)} "
        f"mutating_calls={usage.get('mutating_calls', 0)}",
        f"rate window usage: model={window_usage.get('model', 0)} "
        f"tool={window_usage.get('tool', 0)} "
        f"mutating={window_usage.get('mutating', 0)}",
    ]
    return lines


def _cmd_session(app: SakuraApp, args) -> int:
    try:
        sub = args.session_command
        if sub == "start":
            defaults = app.config.session_defaults
            if args.allow_capability is not None:
                raw_allowed = list(args.allow_capability)
            else:
                raw_allowed = list(defaults.get("allow_capabilities", []))
            allowed: list[str] = []
            for capability_id in raw_allowed:
                try:
                    app.registry.get(capability_id)
                except Exception as exc:
                    raise SessionError(f"unknown capability in session allowlist: {capability_id}") from exc
                if capability_id not in allowed:
                    allowed.append(capability_id)
            values = {
                "max_model_calls_per_ask": (
                    args.max_model_calls_per_ask
                    if args.max_model_calls_per_ask is not None
                    else defaults["max_model_calls_per_ask"]
                ),
                "max_tool_calls_per_ask": (
                    args.max_tool_calls_per_ask
                    if args.max_tool_calls_per_ask is not None
                    else defaults["max_tool_calls_per_ask"]
                ),
                "max_mutating_calls_per_ask": (
                    args.max_mutating_calls_per_ask
                    if args.max_mutating_calls_per_ask is not None
                    else defaults["max_mutating_calls_per_ask"]
                ),
                "max_task_calls": (
                    args.max_task_calls
                    if args.max_task_calls is not None
                    else defaults["max_task_calls"]
                ),
                "rate_window_seconds": (
                    args.rate_window_seconds
                    if args.rate_window_seconds is not None
                    else defaults["rate_window_seconds"]
                ),
                "max_model_calls_per_window": (
                    args.max_model_calls_per_window
                    if args.max_model_calls_per_window is not None
                    else defaults["max_model_calls_per_window"]
                ),
                "max_tool_calls_per_window": (
                    args.max_tool_calls_per_window
                    if args.max_tool_calls_per_window is not None
                    else defaults["max_tool_calls_per_window"]
                ),
                "max_mutating_calls_per_window": (
                    args.max_mutating_calls_per_window
                    if args.max_mutating_calls_per_window is not None
                    else defaults["max_mutating_calls_per_window"]
                ),
            }
            session = app.sessions.create(
                args.name,
                allowed_capabilities=[] if args.allow_none else allowed or None,
                use=not args.no_use,
                **values,
            )
            if args.json:
                _emit_json(session)
            else:
                for line in _session_human_lines(session):
                    print(line)
                if args.no_use:
                    print("current: not changed (--no-use)")
            return 0
        if sub == "use":
            session = app.sessions.set_current(args.name)
            if args.json:
                _emit_json(session)
            else:
                print(f"current session: {session['name']}")
                for line in _session_human_lines(session):
                    print(line)
            return 0
        if sub == "stop":
            app.sessions.set_current(None)
            if args.json:
                _emit_json({"current": None})
            else:
                print("No session active (unlimited defaults).")
            return 0
        if sub == "status":
            name = args.name
            current_name = app.sessions.current_name()
            if name:
                record = app.sessions.get(name)
            elif current_name:
                record = app.sessions.current()
            else:
                record = None
            payload = {"current": current_name, "session": record}
            if args.json:
                _emit_json(payload)
            elif record is None:
                print("No session active (unlimited defaults).")
            else:
                for line in _session_human_lines(record):
                    print(line)
                print(f"current: {current_name or '-'}")
            return 0
        if sub == "list":
            records = app.sessions.list()
            if args.json:
                _emit_json(records)
            else:
                for record in records:
                    marker = "*" if record.get("current") else " "
                    allowed = record.get("allowed_capabilities")
                    allowed_text = "unrestricted" if allowed is None else ",".join(allowed) or "none"
                    usage = record.get("usage", {})
                    print(
                        f"{marker} {record['name']:24} allowed={allowed_text} "
                        f"usage=model:{usage.get('model_calls', 0)},tool:{usage.get('tool_calls', 0)},"
                        f"mutating:{usage.get('mutating_calls', 0)}"
                    )
                if not records:
                    print("No sessions.")
            return 0
        if sub == "reset":
            session = app.sessions.reset(args.name)
            if args.json:
                _emit_json(session)
            else:
                print(f"Reset usage for session: {session['name']}")
                for line in _session_human_lines(session):
                    print(line)
            return 0
        if sub == "delete":
            app.sessions.delete(args.name)
            if args.json:
                _emit_json({"deleted": True, "name": args.name})
            else:
                print(f"Deleted session: {args.name}")
            return 0
        return 2
    except SessionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_jobs(app: SakuraApp, args) -> int:
    sub = args.jobs_command
    try:
        if sub == "submit":
            due_at = args.at
            interval = parse_duration_seconds(args.every) if args.every else None
            if args.capability:
                capability_args = _parse_kv_args(args.args, args.arg)
                job = app.jobs.submit_capability(
                    args.capability,
                    capability_args,
                    due_at=due_at,
                    interval_seconds=interval,
                    approval_id=args.approval_id,
                )
            elif args.reminder:
                job = app.jobs.submit_reminder(
                    args.reminder, due_at=due_at, interval_seconds=interval
                )
            elif args.exec:
                rest = list(args.rest)
                if rest and rest[0] == "--":
                    rest = rest[1:]
                if not rest:
                    raise JobError("--exec requires a command after `--`")
                if not args.verify_argv:
                    raise JobError(
                        "command jobs require --verify-argv '<json argv list>' for independent verification"
                    )
                verify_argv = json.loads(args.verify_argv)
                if not isinstance(verify_argv, list) or not all(isinstance(x, str) for x in verify_argv):
                    raise JobError("--verify-argv must be a JSON list of strings")
                job = app.jobs.submit_command(
                    rest,
                    verify_argv,
                    cwd=args.cwd,
                    due_at=due_at,
                    interval_seconds=interval,
                )
            else:
                return 2
            if args.json:
                _emit_json(job)
            else:
                print(f"Submitted job {job['id']} ({job['state']}) due={job.get('due_at')}")
            return 0
        if sub == "list":
            jobs = app.jobs.list(state=args.state, limit=args.limit)
            if args.json:
                _emit_json(jobs)
            else:
                for job in jobs:
                    print(
                        f"{job['id']}  {job['state']:20} {job['kind']:10} due={job.get('due_at') or '-'} "
                        f"attempts={job.get('attempts', 0)} error={job.get('error') or '-'}"
                    )
                if not jobs:
                    print("No jobs.")
            return 0
        if sub == "status":
            job = app.jobs.get(args.id)
            if args.json:
                _emit_json(job)
            else:
                print(json.dumps(job, indent=2, ensure_ascii=False, default=str))
            return 0
        if sub == "logs":
            lines = app.jobs.logs(args.id, tail=args.tail)
            if args.json:
                _emit_json(lines)
            else:
                for line in lines:
                    print(f"[{line['ts']}] {line['stream']}: {line['line']}")
            return 0
        if sub == "cancel":
            job = app.jobs.cancel(args.id)
            if args.json:
                _emit_json(job)
            else:
                print(f"Job {job['id']} state={job['state']} cancel_requested={job['cancel_requested']}")
            return 0
        if sub == "retry":
            job = app.jobs.retry(args.id)
            if args.json:
                _emit_json(job)
            else:
                print(f"Job {job['id']} requeued (state={job['state']})")
            return 0
        if sub == "worker":
            if args.daemon:
                return app.jobs.worker(
                    once=False,
                    poll_interval=args.poll,
                )
            processed = app.jobs.worker(
                once=True, poll_interval=args.poll, max_jobs=args.max_jobs
            )
            if args.json:
                _emit_json({"processed": processed})
            else:
                print(f"Processed {processed} job(s).")
            return 0
        if sub == "systemd":
            action = args.systemd_command
            if action == "render":
                units = app.jobs.render_systemd_units()
                if args.json:
                    _emit_json(units)
                else:
                    for name, content in units.items():
                        print(f"# {name}\n{content}")
                return 0
            if action == "install":
                target = Path(args.dir).expanduser() if args.dir else None
                result = app.jobs.install_systemd(
                    directory=target, dry_run=args.dry_run
                )
                if args.json:
                    _emit_json(result)
                else:
                    print(
                        f"{'Would install' if args.dry_run else 'Installed'} systemd user units in {result['directory']}"
                    )
                    for name, path in result["files"].items():
                        print(f"  {name}: {path}")
                    for step in result["next_steps"]:
                        print(f"  next: {step}")
                return 0
            return 2
        return 2
    except JobApprovalRequired as exc:
        if args.json:
            _emit_json(
                {
                    "status": "approval_required",
                    "approval_id": exc.approval_id,
                    "args_digest": exc.digest,
                    "preview": exc.preview,
                    "error": str(exc),
                }
            )
        else:
            print(f"Approval required: {exc}")
            print(f"approval id: {exc.approval_id}")
            print(f"args digest: {exc.digest}")
        return 2
    except JobError as exc:
        if args.json:
            _emit_json({"status": "error", "error": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_audit(app: SakuraApp, args) -> int:
    sub = args.audit_command or "list"
    if sub == "list":
        records = app.audit.list(limit=args.limit)
        if args.json:
            _emit_json(records)
        else:
            for record in records:
                suffix = ""
                details = record.get("details")
                if isinstance(details, dict):
                    package = details.get("model_package")
                    if isinstance(package, dict) and package.get("package_digest"):
                        suffix = f" model_pkg={package['package_digest']}"
                print(
                    f"{record['id']:4} {record['started_at']} {record['status']:18} "
                    f"{record['capability_id']} actor={record['actor']} policy={record['policy_decision']} "
                    f"approval={record.get('approval_id') or '-'}{suffix}"
                )
            if not records:
                print("No audit records.")
        return 0
    if sub == "show":
        record = app.audit.get(args.id)
        if record is None:
            print("Audit record not found.", file=sys.stderr)
            return 1
        if args.json:
            _emit_json(record)
        else:
            print(json.dumps(record, indent=2, ensure_ascii=False, default=str))
        return 0
    if sub == "verify":
        result = app.audit.verify_chain()
        if args.json:
            _emit_json(result)
        else:
            print(f"audit chain: {'OK' if result['ok'] else 'FAILED'} ({result['records']} records) — {result['message']}")
        return 0 if result["ok"] else 1
    return 2


def _cmd_manifest(app: SakuraApp, args) -> int:
    sub = args.manifest_command or "show"
    path = getattr(args, "path", None) or str(app.paths.manifest_path)
    loaded = load_manifest(path, max_age_days=getattr(args, "max_age_days", 30))
    payload = loaded.to_dict()
    bridge = build_manifest_bridge(loaded)
    if sub in ("bridge", "namespaces"):
        include_commands = sub == "bridge"
        bridge_payload = bridge.to_dict(include_commands=include_commands)
        if args.json:
            _emit_json(bridge_payload)
        else:
            for line in format_bridge_catalog(
                bridge_payload, include_commands=include_commands
            ):
                print(line)
        return 0
    if sub == "resolve":
        resolved = bridge.resolve_command(
            args.command,
            args.operation,
            extra_args=list(getattr(args, "extra_args", None) or []),
        )
        if args.json:
            _emit_json(resolved)
        else:
            print(bridge_provenance())
            for line in format_bridge_payload(resolved):
                print(line)
        return 0 if resolved.get("ok") else 1
    if sub == "commands":
        commands = loaded.commands()
        if args.json:
            _emit_json(
                {
                    "status": loaded.status,
                    "usable": loaded.usable,
                    "path": loaded.path,
                    "warnings": loaded.warnings,
                    "commands": commands,
                }
            )
        else:
            if not loaded.usable:
                print(f"manifest: {loaded.status} ({loaded.path}) — no usable commands")
                for warning in loaded.warnings:
                    print(f"warning: {warning}")
            elif not commands:
                print("No deterministic dotfiles commands declared.")
            else:
                for command in commands:
                    print(
                        f"{command.get('name')} [{command.get('namespace')}] available={command.get('available')} "
                        f"invocation={command.get('invocation')} operations={','.join(command.get('operations') or [])}"
                    )
        return 0
    if args.json:
        _emit_json(payload)
    else:
        print(f"manifest: {loaded.status} ({loaded.path}) usable={loaded.usable}")
        for warning in loaded.warnings:
            print(f"warning: {warning}")
        if loaded.manifest is not None:
            print(json.dumps(loaded.manifest, indent=2, ensure_ascii=False))
    if sub == "validate":
        return 0 if loaded.status in ("ok", "absent", "outdated") else 1
    return 0


def _cmd_status(app: SakuraApp, args) -> int:
    result = app.executor.execute("system.status", {}, actor="user", source="deterministic")
    if args.json:
        _emit_json(result.to_dict())
    elif result.status == "succeeded" and result.output:
        out = result.output
        mem = out.get("memory", {})
        disk = out.get("disk") or {}
        print(f"host: {out.get('hostname')} kernel={out.get('kernel')} cpus={out.get('cpu_count')}")
        print(
            f"memory: {round(mem.get('available_bytes', 0) / 1024**3, 2)} GiB available / "
            f"{round(mem.get('total_bytes', 0) / 1024**3, 2)} GiB total; swap total "
            f"{round(mem.get('swap_total_bytes', 0) / 1024**3, 2)} GiB"
        )
        if disk:
            print(
                f"disk /: {round(disk.get('free_bytes', 0) / 1024**3, 2)} GiB free / "
                f"{round(disk.get('total_bytes', 0) / 1024**3, 2)} GiB total"
            )
        for gpu in out.get("gpus", []):
            print(
                f"gpu: {gpu.get('name')} vram={gpu.get('memory_free_mib')}/{gpu.get('memory_total_mib')} MiB "
                f"power_limit={gpu.get('power_limit_w')}W max={gpu.get('power_max_limit_w')}W "
                f"driver={gpu.get('driver_version')} temp={gpu.get('temperature_c')}C"
            )
        print(f"verification: {result.verification.get('message') if result.verification else '-'}")
    else:
        return _print_execution(result, False)
    return 0 if result.status == "succeeded" else 1


def _cmd_health(app: SakuraApp, args) -> int:
    checks: dict[str, Any] = {}
    checks["python"] = sys.version.split()[0]
    checks["config"] = "ok"
    checks["database"] = str(app.paths.db_path)
    checks["inference_profile"] = app.config.inference_profile
    checks["capabilities"] = len(app.registry.list())
    checks["library"] = {"capabilities": len(app.library.capabilities), "left_out": app.library.problems}
    checks["memory_items"] = app.memory.count()
    checks["conversations"] = len(app.conversations.list_conversations())
    checks["jobs"] = len(app.jobs.list(limit=1000))
    checks["tasks"] = len(app.tasks.list(limit=1000))
    doc_status = app.documents.status()
    checks["documents"] = {
        "roots": doc_status["roots"],
        "documents": doc_status["documents"],
        "chunks": doc_status["chunks"],
        "vectors": doc_status["vectors"],
    }
    checks["audit_chain"] = app.audit.verify_chain()
    manifest = app.manifest()
    checks["manifest"] = {"status": manifest.status, "warnings": manifest.warnings}
    checks["remote"] = {"hosts": len(app.remote.hosts), "problem": app.remote.problem}
    checks["mcp"] = {"servers": len(app.mcp.config.servers), "problem": mcp_problem(app.mcp)}
    checks["web"] = {"mode": app.web.mode, "problem": app.web.problem() if app.web.enabled else ""}
    checks["browser"] = {"mode": app.browser.mode, "problem": app.browser.missing() if app.browser.enabled else ""}
    checks["model_roles"] = {
        role: {
            "configured": bool(app.config.roles.get(role)),
            "model": app.config.catalog[app.config.roles[role]].model if app.config.roles.get(role) else None,
        }
        for role in ROLE_NAMES
    }
    checks["providers"] = {
        status.role: {"provider": status.provider_id, "locality": status.locality, "available": status.available, "detail": status.detail}
        for status in app.models.status(probe=True, timeout_s=0.4)
    }
    checks["model_packages"] = app.model_packages.summary()
    checks["shell_integration"] = str(app.paths.repo_root / "shell" / "sakura.bash")
    checks["privacy"] = app.data.verify_live()

    def binary_present(binary: str) -> bool:
        expanded = Path(binary).expanduser()
        if os.sep in binary or binary.startswith("~"):
            return expanded.is_file() and os.access(expanded, os.X_OK)
        return shutil.which(binary) is not None

    llama_binaries = [
        provider.binary or "llama-server"
        for provider in app.config.providers.values()
        if provider.type == "llama_cpp"
    ]
    checks["tools"] = {
        "systemctl": shutil.which("systemctl") is not None,
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
        "git": shutil.which("git") is not None,
        "atuin": shutil.which("atuin") is not None,
        "llama-server": any(binary_present(binary) for binary in llama_binaries),
    }
    if args.json:
        _emit_json(checks)
    else:
        print(f"python: {checks['python']}")
        print(f"config: {app.paths.config_file}")
        print(f"database: {checks['database']}")
        print(f"inference profile: {checks['inference_profile']}")
        print(f"capabilities: {checks['capabilities']}")
        left_out = app.library.problems
        count = f", {len(left_out)} file{'s' if len(left_out) > 1 else ''} left out" if left_out else ""
        print(f"library: {len(app.library.capabilities)} capabilities{count}")
        for file, problem in left_out.items():
            print(f"  - {file}: {problem}")
        print(f"memory items: {checks['memory_items']}  conversations: {checks['conversations']}  jobs: {checks['jobs']}  tasks: {checks['tasks']}")
        docs = checks["documents"]
        print(f"documents: roots={docs['roots']} documents={docs['documents']} chunks={docs['chunks']} vectors={docs['vectors']}")
        print(f"audit chain: {'OK' if checks['audit_chain']['ok'] else 'FAILED'}")
        privacy = checks["privacy"]
        print(f"privacy: {'OK' if privacy['ok'] else 'FAILED'}")
        for error in privacy.get("errors", []):
            print(f"  - [{error['code']}] {error['message']}")
        print(f"other computers: {f'{app.remote.path} is ignored: {app.remote.problem}' if app.remote.problem else len(app.remote.hosts)}")
        print(f"mcp servers: {checks['mcp']['servers']}" + (f", {checks['mcp']['problem']}" if checks["mcp"]["problem"] else ""))
        for name in ("web", "browser"):
            print(f"{name}: {checks[name]['mode']}" + (f", but {checks[name]['problem']}" if checks[name]["problem"] else ""))
        print(f"manifest: {manifest.status}")
        print("model roles:")
        for role, info in checks["providers"].items():
            state = "available" if info["available"] else "unavailable"
            print(f"  {role:10} {info['provider'] or '-':16} {state}: {info['detail']}")
        print("model packages:")
        if not checks["model_packages"]:
            print("  none configured")
        for name, package in checks["model_packages"].items():
            print(
                f"  {name:24} {package['status']:18} "
                f"license={package.get('license') or '-'} "
                f"digest={package.get('package_digest') or '-'}"
            )
            if package.get("error"):
                print(f"    {package['error']}")
        print("tools:")
        for name, present in checks["tools"].items():
            print(f"  {name}: {'yes' if present else 'no'}")
    return 0


def _cmd_diagnostics(app: SakuraApp, args) -> int:
    try:
        bundle = build_diagnostics(app)
        if args.out:
            receipt = write_diagnostics_bundle(app, bundle, args.out, force=args.force)
            if args.json:
                _emit_json(receipt)
            else:
                print(
                    f"Wrote diagnostics bundle to {receipt['path']} "
                    f"(mode {receipt['mode']}, sha256 {receipt['digest']}, {receipt['bytes']} bytes)"
                )
            return 0
        _emit_json(bundle)
        return 0
    except (DiagnosticsError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_eval(args) -> int:
    json_output = bool(getattr(args, "json", False))
    if args.list:
        report = run_evals(list_only=True)
        if json_output:
            _emit_json(report)
        else:
            for check in report["checks"]:
                print(f"{check['id']:36} {check['title']}")
        return 0

    def show(check: dict[str, Any]) -> None:
        if json_output:
            return
        print(f"{check['status'].upper():8} {check['id']:36} {check['title']} ({check['duration_ms']} ms)", flush=True)
        if check["detail"]:
            print(f"         {check['detail']}", flush=True)

    report = run_evals(args.category, strict=args.strict, on_result=show)
    if json_output:
        _emit_json(report)
    else:
        summary = report["summary"]
        note = " (strict: skipped checks count as failures)" if args.strict and summary["skipped"] else ""
        print(f"{summary['passed']} passed, {summary['failed']} failed, {summary['skipped']} skipped{note}")
    return 0 if report["ok"] else 1


def _shell_integration(app: SakuraApp) -> tuple[Path | None, str | None]:
    repo_script = app.paths.repo_root / "shell" / "sakura.bash"
    if repo_script.is_file():
        return repo_script, repo_script.read_text(encoding="utf-8")
    try:
        from importlib import resources

        resource = resources.files("sakura").joinpath("sakura.bash")
        if resource.is_file():
            return Path(str(resource)), resource.read_text(encoding="utf-8")
    except Exception:
        pass
    return None, None


def _shell_ble_paths() -> list[Path]:
    home = Path.home()
    xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (home / ".local" / "share")).expanduser()
    candidates = [
        xdg_data / "blesh" / "ble.sh",
        home / ".local" / "share" / "blesh" / "ble.sh",
        home / ".local" / "share" / "ble.sh" / "ble.sh",
        home / ".local" / "share" / "ble" / "ble.sh",
        Path("/usr/share/blesh/ble.sh"),
        Path("/usr/local/share/blesh/ble.sh"),
        home / ".ble.sh",
    ]
    seen: set[str] = set()
    paths: list[Path] = []
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            paths.append(candidate)
    return paths


def _shell_ble_config_paths() -> list[Path]:
    home = Path.home()
    xdg_config = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config")).expanduser()
    return [home / ".blerc", xdg_config / "blesh" / "init.sh"]


def _atuin_config_path() -> tuple[Path, bool]:
    home = Path.home()
    candidates: list[Path] = []
    config_dir = os.environ.get("ATUIN_CONFIG_DIR")
    if config_dir:
        candidates.append(Path(config_dir).expanduser() / "config.toml")
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config:
        candidates.append(Path(xdg_config).expanduser() / "atuin" / "config.toml")
    candidates.append(home / ".config" / "atuin" / "config.toml")
    candidates.append(home / ".atuin" / "config.toml")
    for candidate in candidates:
        if candidate.exists():
            return candidate, True
    return candidates[0], False


def _is_loopback_address(value: Any) -> bool | None:
    if not isinstance(value, str) or not value.strip():
        return None
    parsed = urlparse(value if "://" in value else f"//{value}")
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return host in {"localhost", "127.0.0.1", "::1"} or host.startswith("127.")


def _atuin_shell_diagnostics(
    atuin_installed: bool,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    config_path, config_present = _atuin_config_path()
    settings: dict[str, Any] = {
        "auto_sync": None,
        "update_check": None,
        "sync_address_loopback": None,
        "hub_address_loopback": None,
        "ai_enabled": None,
        "secrets_filter": None,
    }
    info: dict[str, Any] = {
        "config_path": str(config_path),
        "config_present": config_present,
        "local_only": None,
        "settings": settings,
    }
    warnings: list[dict[str, str]] = []
    if not config_present:
        if atuin_installed:
            warnings.append(
                {
                    "code": "atuin_config_missing",
                    "severity": "warning",
                    "message": "Atuin is installed but no config.toml was found; local-only and ?-key posture is unverified.",
                    "hint": "Set auto_sync=false, update_check=false, loopback sync/hub addresses and disable AI in Atuin config.",
                }
            )
        return info, warnings
    try:
        data = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        warnings.append(
            {
                "code": "atuin_config_unreadable",
                "severity": "warning",
                "message": f"Could not read Atuin config ({type(exc).__name__}); local-only posture is unverified.",
                "hint": f"Check that {config_path} is readable valid TOML.",
            }
        )
        return info, warnings
    if not isinstance(data, dict):
        data = {}
    auto_sync = data.get("auto_sync")
    update_check = data.get("update_check")
    secrets_filter = data.get("secrets_filter")
    settings["auto_sync"] = auto_sync if isinstance(auto_sync, bool) else None
    settings["update_check"] = update_check if isinstance(update_check, bool) else None
    settings["secrets_filter"] = secrets_filter if isinstance(secrets_filter, bool) else None
    sync_loopback = _is_loopback_address(data.get("sync_address"))
    hub_loopback = _is_loopback_address(data.get("hub_address"))
    settings["sync_address_loopback"] = sync_loopback
    settings["hub_address_loopback"] = hub_loopback
    ai = data.get("ai")
    ai_enabled = (
        ai.get("enabled") if isinstance(ai, dict) and isinstance(ai.get("enabled"), bool) else None
    )
    settings["ai_enabled"] = ai_enabled

    if settings["auto_sync"] is not False:
        warnings.append(
            {
                "code": "atuin_auto_sync_not_disabled",
                "severity": "warning",
                "message": "Atuin auto_sync is not explicitly disabled.",
                "hint": "Set auto_sync = false in the Atuin config for a local-only setup.",
            }
        )
    if settings["update_check"] is not False:
        warnings.append(
            {
                "code": "atuin_update_check_not_disabled",
                "severity": "warning",
                "message": "Atuin update_check is not explicitly disabled.",
                "hint": "Set update_check = false to avoid update-check egress.",
            }
        )
    if sync_loopback is not True:
        warnings.append(
            {
                "code": "atuin_sync_address_not_loopback",
                "severity": "warning",
                "message": "Atuin sync_address is not an explicit loopback address.",
                "hint": "Use a loopback address such as http://127.0.0.1:1 (and keep auto_sync disabled).",
            }
        )
    if hub_loopback is not True:
        warnings.append(
            {
                "code": "atuin_hub_address_not_loopback",
                "severity": "warning",
                "message": "Atuin hub_address is not an explicit loopback address.",
                "hint": "Use a loopback address such as http://127.0.0.1:1.",
            }
        )
    if ai_enabled is True:
        warnings.append(
            {
                "code": "atuin_ai_enabled",
                "severity": "warning",
                "message": "Atuin AI is enabled and may compete for `?` or call its configured endpoint.",
                "hint": "Set [ai] enabled = false and pass --disable-ai to `atuin init bash` where supported.",
            }
        )
    if settings["secrets_filter"] is False:
        warnings.append(
            {
                "code": "atuin_secrets_filter_disabled",
                "severity": "warning",
                "message": "Atuin secrets_filter is disabled.",
                "hint": "Set secrets_filter = true to keep recognized credentials out of history.",
            }
        )
    info["local_only"] = bool(
        settings["auto_sync"] is False
        and settings["update_check"] is False
        and sync_loopback is True
        and hub_loopback is True
    )
    return info, warnings


def _cmd_shell(app: SakuraApp, args) -> int:
    sub = args.shell_command
    script, text = _shell_integration(app)
    if sub == "init":
        if text is None:
            print("error: shell integration asset missing from installation", file=sys.stderr)
            return 1
        sys.stdout.write(text)
        return 0
    if sub == "status":
        atuin_path = shutil.which("atuin")
        atuin_installed = atuin_path is not None
        atuin_active = (
            os.environ.get("SAKURA_SHELL_ATUIN_ACTIVE") == "1"
            or bool(os.environ.get("ATUIN_SESSION"))
            or bool(os.environ.get("ATUIN_SHELL"))
        )
        ble_path = next((path for path in _shell_ble_paths() if path.exists()), None)
        ble_installed = ble_path is not None
        ble_active = (
            os.environ.get("SAKURA_SHELL_BLE_ACTIVE") == "1"
            or bool(os.environ.get("BLE_VERSION"))
            or os.environ.get("SAKURA_SHELL_LINE_EDITOR") == "ble.sh"
        )
        line_editor = os.environ.get("SAKURA_SHELL_LINE_EDITOR")
        if line_editor not in {"ble.sh", "readline"}:
            line_editor = "ble.sh" if ble_active else "readline"
        history_backend = os.environ.get("SAKURA_HISTORY_BACKEND")
        if history_backend not in {"atuin", "shell"}:
            history_backend = "atuin" if (atuin_installed or atuin_active) else "shell"
        order = os.environ.get("SAKURA_SHELL_ATUIN_BLE_ORDER")
        if order not in {"ok", "conflict", "not_applicable"}:
            order = "not_applicable" if not (atuin_active and ble_active) else "unknown"
        atuin_info, warnings = _atuin_shell_diagnostics(atuin_installed)
        atuin_info.update(
            {"installed": atuin_installed, "path": atuin_path, "active": atuin_active}
        )
        ble_info = {
            "installed": ble_installed,
            "installed_path": str(ble_path) if ble_path else None,
            "active": ble_active,
            "version": os.environ.get("SAKURA_SHELL_BLE_VERSION") or None,
            "config_present": any(path.exists() for path in _shell_ble_config_paths()),
        }
        if order == "conflict":
            warnings.append(
                {
                    "code": "atuin_blesh_source_order",
                    "severity": "warning",
                    "message": "Atuin was initialized before ble.sh; bash-preexec fallback is present alongside ble.sh.",
                    "hint": "Source ble.sh with --attach=none before `atuin init bash` (or defer Atuin init until integration/fzf-key-bindings loads), then call ble-attach.",
                }
            )
        payload = {
            "shell": "bash",
            "script": str(script) if script else None,
            "exists": text is not None,
            "atuin_installed": atuin_installed,
            "ble_sh_installed": ble_installed,
            "history_storage": "none added by Sakura; shell history/Atuin remains authoritative",
            "shell_integration_loaded": os.environ.get("SAKURA_SHELL_LOADED") == "bash",
            "history_backend": history_backend,
            "line_editor": line_editor,
            "sakura_history_writes": False,
            "sakura_keybindings_changed": False,
            "atuin": atuin_info,
            "ble_sh": ble_info,
            "keybindings": {
                "sakura_owned": [],
                "atuin_blesh_order": order,
            },
            "warnings": warnings,
        }
        if args.json:
            _emit_json(payload)
        else:
            print(f"shell: {payload['shell']}")
            print(f"script: {payload['script']}")
            print(f"exists: {payload['exists']}")
            print(f"atuin_installed: {payload['atuin_installed']}")
            print(f"ble_sh_installed: {payload['ble_sh_installed']}")
            print(f"history_storage: {payload['history_storage']}")
            print(f"shell_integration_loaded: {payload['shell_integration_loaded']}")
            print(f"history_backend: {payload['history_backend']}")
            print(f"line_editor: {payload['line_editor']}")
            print(
                "sakura_history_writes: "
                f"{payload['sakura_history_writes']}  sakura_keybindings_changed: "
                f"{payload['sakura_keybindings_changed']}"
            )
            print(f"atuin_active: {atuin_info['active']}")
            print(
                f"atuin_config: {atuin_info['config_path']} "
                f"(present={atuin_info['config_present']}, local_only={atuin_info['local_only']})"
            )
            print(
                f"ble_sh_active: {ble_info['active']} "
                f"(version={ble_info['version'] or '-'}, config_present={ble_info['config_present']})"
            )
            print(f"atuin_blesh_order: {order}")
            if warnings:
                print("warnings:")
                for warning in warnings:
                    print(f"  - [{warning['code']}] {warning['message']}")
                    if warning.get("hint"):
                        print(f"    hint: {warning['hint']}")
            else:
                print("warnings: none")
        return 0
    return 2


def _cmd_config(app: SakuraApp, args) -> int:
    if args.config_command == "init":
        toml_text = _toml_dumps(app.config.to_dict())
        if args.stdout:
            sys.stdout.write(toml_text)
            return 0
        path = app.paths.config_file
        if path.exists() and not args.force:
            print(f"config already exists: {path} (use --force to overwrite)", file=sys.stderr)
            return 1
        config_dir = app.paths.config_dir.resolve(strict=False)
        if path.resolve(strict=False).parent == config_dir:
            ensure_private_dir(path.parent)
        else:
            create_private_folders(path.parent)
        write_private_text(path, toml_text)
        print(f"Wrote default config to {path}")
        return 0
    return 2


def _completion_candidates(app: SakuraApp, words: list[str]) -> list[str]:
    bridge = app.manifest_bridge()
    builtin_aliases = ["?" + ns for ns in NAMESPACES]
    manifest_aliases = [
        ns.alias
        for ns in bridge.namespaces
        if not ns.shadowed_by_builtin and ns.alias not in builtin_aliases
    ]
    all_aliases = builtin_aliases + manifest_aliases
    if not words:
        return SUBCOMMANDS + all_aliases
    prefix = words[-1]
    prior = words[:-1]
    candidates: list[str] = []
    if not prior or prior[-1] == "sakura":
        if prior and prior[0] in NAMESPACES:
            pass
        candidates.extend(SUBCOMMANDS)
        candidates.extend(all_aliases)
    elif prior[0] == "sakura" and len(prior) >= 2:
        sub = prior[1]
        if sub in ("do", "preview", "capability"):
            candidates.extend(cap.id for cap in app.registry.list())
        elif sub == "models":
            candidates.extend(
                [
                    "status",
                    "roles",
                    "show",
                    "endpoint",
                    "profiles",
                    "launch-command",
                    "service",
                    "verify",
                ]
            )
            if len(prior) >= 3 and prior[2] == "service":
                candidates.extend(
                    [
                        "render",
                        "install",
                        "start",
                        "stop",
                        "restart",
                        "status",
                        "enable",
                        "disable",
                        "uninstall",
                    ]
                )
        elif sub == "memory":
            candidates.extend(["add", "list", "search", "show", "edit", "delete", "export", "import"])
        elif sub == "conversations":
            candidates.extend(["list", "show", "delete", "export", "prune"])
        elif sub == "data":
            candidates.extend(["export", "restore", "delete", "prune", "verify"])
        elif sub == "jobs":
            candidates.extend(["submit", "list", "status", "logs", "cancel", "retry", "worker", "systemd"])
        elif sub == "tasks":
            candidates.extend(["create", "list", "show", "run", "resume", "pause", "cancel", "retry", "delete"])
        elif sub == "docs":
            candidates.extend(["add", "list", "status", "search", "refresh", "rebuild", "remove", "clear", "verify"])
        elif sub == "session":
            candidates.extend(["start", "use", "stop", "status", "list", "reset", "delete"])
        elif sub == "shell":
            candidates.extend(["init", "status"])
        elif sub == "audit":
            candidates.extend(["list", "show", "verify"])
        elif sub == "approvals":
            candidates.extend(["list", "show", "approve", "deny"])
        elif sub == "remote":
            candidates.extend(app.remote.hosts if prior[-1] == "check" else ["list", "check", "template"])
        elif sub == "mcp":
            candidates.extend(app.mcp.config.servers if prior[-1] in ("check", "trust", "forget") else MCP_ACTIONS)
        elif sub == "web":
            candidates.extend(WEB_MODES)
        elif sub == "browser":
            candidates.extend(BROWSER_COMMANDS)
        elif sub == "manifest":
            candidates.extend(["show", "validate", "commands", "bridge", "namespaces", "resolve"])
        elif sub == "diagnostics":
            candidates.extend(["--out", "--force"])
        elif sub == "eval":
            candidates.extend(["--list", "--category", "--strict"])
    elif prior and prior[0].startswith("?"):
        namespace = bridge.find_namespace(prior[0])
        if namespace is not None:
            commands = bridge.namespace_commands(namespace)
            if len(prior) == 1:
                if len(commands) == 1:
                    candidates.extend(commands[0].operations)
                else:
                    candidates.extend(command.name for command in commands)
            elif len(commands) > 1 and len(prior) == 2:
                command = next(
                    (item for item in commands if item.name == prior[1].lower()), None
                )
                if command is not None:
                    candidates.extend(command.operations)
            elif len(commands) == 1:
                candidates.extend(commands[0].operations)
        else:
            candidates.extend(all_aliases)
    elif prior[0] in NAMESPACES:
        candidates.extend(all_aliases)
    else:
        candidates.extend(SUBCOMMANDS + all_aliases)
    seen: set[str] = set()
    result = []
    for item in candidates:
        if prefix and not item.startswith(prefix):
            continue
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _cmd_complete(app: SakuraApp, args) -> int:
    words = list(args.words)
    if words and words[0] == "--":
        words = words[1:]
    # Shell passes COMP_WORDS including command name; drop leading `sakura` for lookup
    # while keeping `?` namespace forms.
    if words and words[0] == "sakura":
        pass
    for item in _completion_candidates(app, words):
        print(item)
    return 0


# ---------------------------------------------------------------------------
# parser construction


def _add_service_spec_args(sp: argparse.ArgumentParser, *, allow_missing_model: bool = False) -> None:
    sp.add_argument("role", nargs="?", choices=list(ROLE_NAMES), default="primary")
    sp.add_argument("--profile", help="named inference profile (see `sakura models profiles`)")
    sp.add_argument("--model-path")
    sp.add_argument("--alias")
    sp.add_argument("--port", type=int)
    sp.add_argument("--extended-context", action="store_true")
    if allow_missing_model:
        sp.add_argument(
            "--allow-missing-model",
            action="store_true",
            help="render/install even when the configured model file is missing",
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sakura",
        description="Sakura: local-first personal assistant with typed capabilities, policy, memory, jobs and shell UX.",
        epilog=(
            "Examples:\n"
            "  sakura                                  open discoverable interactive gateway\n"
            "  sakura capabilities                     list typed capabilities (works offline)\n"
            "  sakura status                           local system status (read-only)\n"
            "  make 2>&1 | ? why did this fail          in the shell: ask about what a command says\n"
            "  sakura dispatch -- ?files find large PDFs\n"
            "  sakura dispatch -- ?music convert podcast.mp3 to opus\n"
            "  sakura dispatch -- ?sysadmin restart nginx   (approval required)\n"
            "  sakura do files.search --args '{\"root\":\".\"}'\n"
            "  sakura preview media.convert --args '{\"input\":\"a.mp3\",\"format\":\"opus\"}'\n"
            "  sakura memory add --scope user \"prefers tea\"\n"
            "  sakura jobs submit --reminder \"stretch\" --at '+10m'\n"
            "  sakura jobs systemd install --dry-run\n"
            "  sakura shell init bash\n"
            "  sakura diagnostics [--out FILE]         redacted local support bundle\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", help="path to Sakura config.toml")
    parser.add_argument("--session", help="persistent named session to attach")
    parser.add_argument("--json", action="store_true", default=False, help="JSON output")
    parser.add_argument("--version", action="version", version=f"{PRODUCT_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_gateway = sub.add_parser("gateway", help="open the discoverable interactive gateway")
    _add_json(p_gateway)
    p_gateway.set_defaults(func=lambda app, args: _open_gateway(app, interactive=True))

    p_dispatch = sub.add_parser("dispatch", help="route ?namespace tokens or free-form request offline")
    p_dispatch.add_argument("--dry-run", action="store_true")
    p_dispatch.add_argument("--approval-id")
    _add_json(p_dispatch)
    p_dispatch.add_argument("tokens", nargs=argparse.REMAINDER)
    p_dispatch.set_defaults(func=_cmd_dispatch)

    p_ask = sub.add_parser("ask", help="ask optional local model to plan over typed capabilities")
    p_ask.add_argument("--role", choices=list(ROLE_NAMES), default=None)
    p_ask.add_argument("--provider", default=None, help="explicit provider id (required to invoke a cloud provider)")
    save_group = p_ask.add_mutually_exclusive_group()
    save_group.add_argument("--save", action="store_true", help="store this question and answer in the local conversation log (off by default)")
    save_group.add_argument("--no-save", action="store_true", help="kept for compatibility: conversations are not saved by default")
    p_ask.add_argument("--extended-context", action="store_true", help="explicit 16K context mode (default is 8K)")
    p_ask.add_argument("--timeout", type=float, help="overall ask deadline in seconds (default: planner.ask_timeout_s)")
    p_ask.add_argument("--no-stream", action="store_true", help="disable SSE streaming (blocking request)")
    p_ask.add_argument("--piped", action="store_true", help="also read what is piped in, to its end, as the text that the question is about")
    _add_json(p_ask)
    p_ask.add_argument("text", nargs="+")
    p_ask.set_defaults(func=_cmd_ask)

    p_do = sub.add_parser("do", help="execute a typed capability")
    p_do.add_argument("capability")
    p_do.add_argument("--args", default="{}", help="JSON object arguments")
    p_do.add_argument("--arg", action="append", default=[], help="key=value argument (repeatable)")
    p_do.add_argument("--approval-id")
    p_do.add_argument("--dry-run", action="store_true")
    _add_json(p_do)
    p_do.set_defaults(func=_cmd_do)

    p_preview = sub.add_parser("preview", help="dry-run preview of a capability")
    p_preview.add_argument("capability")
    p_preview.add_argument("--args", default="{}")
    p_preview.add_argument("--arg", action="append", default=[])
    _add_json(p_preview)
    p_preview.set_defaults(func=lambda app, args: _cmd_do(app, args, force_preview=True))

    p_caps = sub.add_parser("capabilities", help="list, find or inspect what Sakura can do")
    p_caps.add_argument("words", nargs="*", help="one id for its details, or words to look for")
    _add_json(p_caps)
    p_caps.set_defaults(func=_cmd_capabilities)

    add_kit_parser(sub)
    add_mcp_parser(sub)
    add_web_parser(sub)
    add_browser_parser(sub)

    p_perm = sub.add_parser("permissions", help="show policy/approval rules")
    _add_json(p_perm)
    p_perm.set_defaults(func=_cmd_permissions)

    p_appr = sub.add_parser("approvals", help="list/show/approve/deny exact-argument approvals")
    appr_sub = p_appr.add_subparsers(dest="approvals_command")
    sp = appr_sub.add_parser("list")
    sp.add_argument("--status")
    _add_json(sp)
    sp = appr_sub.add_parser("show")
    sp.add_argument("id")
    _add_json(sp)
    for action in ("approve", "deny"):
        sp = appr_sub.add_parser(action)
        sp.add_argument("id")
        sp.add_argument("--digest", required=True)
        if action == "approve":
            sp.add_argument("--confirm", default="", metavar="HOST", help="the production host's name, when the request asks for it")
        _add_json(sp)
    p_appr.set_defaults(func=_cmd_approvals)

    p_remote = sub.add_parser("remote", help="other computers: what Sakura may run there (remote.toml)")
    remote_sub = p_remote.add_subparsers(dest="remote_command")
    _add_json(p_remote)
    _add_json(remote_sub.add_parser("list", help="declared hosts and commands"))
    sp = remote_sub.add_parser("check", help="connect to every declared host, or to one, and show its status")
    sp.add_argument("host", nargs="?")
    _add_json(sp)
    remote_sub.add_parser("template", help="print an example remote.toml")
    p_remote.set_defaults(func=_cmd_remote)

    p_models = sub.add_parser("models", help="show model roles, providers and availability")
    models_sub = p_models.add_subparsers(dest="models_command")
    for action in ("status", "roles"):
        sp = models_sub.add_parser(action)
        sp.add_argument("--no-probe", action="store_true")
        _add_json(sp)
    sp = models_sub.add_parser("show")
    sp.add_argument("role", choices=list(ROLE_NAMES))
    sp.add_argument("--no-probe", action="store_true")
    _add_json(sp)
    sp = models_sub.add_parser("endpoint")
    sp.add_argument("role", nargs="?", choices=list(ROLE_NAMES), default="primary")
    _add_json(sp)
    sp = models_sub.add_parser("profiles", help="list named direct llama.cpp inference profiles")
    _add_json(sp)
    sp = models_sub.add_parser("launch-command", help="print direct llama.cpp launch command")
    sp.add_argument("role", nargs="?", choices=list(ROLE_NAMES), default="primary")
    sp.add_argument("--model-path")
    sp.add_argument("--alias")
    sp.add_argument("--profile", help="named inference profile (see `sakura models profiles`)")
    sp.add_argument("--port", type=int, default=8080)
    sp.add_argument("--extended-context", action="store_true")
    _add_json(sp)
    service_parser = models_sub.add_parser(
        "service", help="manage the user systemd unit for the local llama.cpp server"
    )
    service_sub = service_parser.add_subparsers(dest="service_command", required=True)
    sp = service_sub.add_parser("render", help="print the generated user unit without writing")
    _add_service_spec_args(sp, allow_missing_model=True)
    _add_json(sp)
    sp = service_sub.add_parser("install", help="install the user unit (does not start/enable it)")
    _add_service_spec_args(sp, allow_missing_model=True)
    sp.add_argument("--dir", help="target directory (default: user systemd unit directory)")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--force", action="store_true", help="replace an existing different unit file")
    _add_json(sp)
    sp = service_sub.add_parser("status", help="show unit state and probe the local endpoint")
    _add_service_spec_args(sp)
    sp.add_argument("--no-probe", action="store_true")
    _add_json(sp)
    for action in ("start", "stop", "restart", "enable", "disable", "uninstall"):
        sp = service_sub.add_parser(action)
        sp.add_argument("--dry-run", action="store_true")
        _add_json(sp)
    service_parser.set_defaults(func=_cmd_models)

    sp = models_sub.add_parser(
        "verify", help="verify local model package digest/size/license metadata and cache proof"
    )
    sp.add_argument("role", nargs="?", choices=list(ROLE_NAMES))
    sp.add_argument("--all", action="store_true", help="verify all local model catalog packages")
    _add_json(sp)
    p_models.add_argument("--no-probe", action="store_true", default=False)
    _add_json(p_models)
    p_models.set_defaults(func=_cmd_models)

    p_memory = sub.add_parser("memory", help="explicit local user/project memory")
    mem_sub = p_memory.add_subparsers(dest="memory_command")
    sp = mem_sub.add_parser("add")
    sp.add_argument("--scope", choices=("user", "project"), required=True)
    sp.add_argument("--project")
    sp.add_argument("--sensitive", action="store_true", help="mark memory sensitive (hidden/redacted by default)")
    sp.add_argument("--source", help="provenance label (default: cli)")
    exp = sp.add_mutually_exclusive_group()
    exp.add_argument("--expires-in", help="expire after a duration such as 7d or 12h")
    exp.add_argument("--expires-at", help="expire at ISO time or relative form such as +2h")
    _add_json(sp)
    sp.add_argument("content", nargs="+")
    sp = mem_sub.add_parser("list")
    sp.add_argument("--scope", choices=("user", "project"))
    sp.add_argument("--project")
    sp.add_argument("--include-expired", action="store_true")
    _add_json(sp)
    sp = mem_sub.add_parser("search")
    sp.add_argument("--scope", choices=("user", "project"))
    sp.add_argument("--project")
    sp.add_argument("--limit", type=int, default=20)
    sp.add_argument("--include-expired", action="store_true")
    _add_json(sp)
    sp.add_argument("query", nargs="+")
    sp = mem_sub.add_parser("show")
    sp.add_argument("id", type=int)
    sp.add_argument("--reveal", action="store_true", help="reveal sensitive content")
    _add_json(sp)
    sp = mem_sub.add_parser("edit")
    sp.add_argument("id", type=int)
    sens = sp.add_mutually_exclusive_group()
    sens.add_argument("--sensitive", action="store_const", const="sensitive", dest="sensitivity")
    sens.add_argument("--normal", action="store_const", const="normal", dest="sensitivity")
    exp = sp.add_mutually_exclusive_group()
    exp.add_argument("--expires-in")
    exp.add_argument("--expires-at")
    exp.add_argument("--clear-expiry", action="store_true")
    _add_json(sp)
    sp.add_argument("content", nargs="+")
    sp = mem_sub.add_parser("delete")
    sp.add_argument("id", type=int)
    _add_json(sp)
    sp = mem_sub.add_parser("export")
    sp.add_argument("--out")
    sp.add_argument("--include-sensitive", action="store_true")
    _add_json(sp)
    sp = mem_sub.add_parser("import")
    sp.add_argument("file")
    _add_json(sp)
    p_memory.set_defaults(func=_cmd_memory)

    p_conv = sub.add_parser("conversations", help="inspect/delete/export/prune local conversations")
    conv_sub = p_conv.add_subparsers(dest="conversations_command")
    sp = conv_sub.add_parser("list")
    _add_json(sp)
    sp = conv_sub.add_parser("show")
    sp.add_argument("id")
    _add_json(sp)
    sp = conv_sub.add_parser("delete")
    sp.add_argument("id")
    _add_json(sp)
    sp = conv_sub.add_parser("export")
    sp.add_argument("id", nargs="?")
    sp.add_argument("--out")
    _add_json(sp)
    sp = conv_sub.add_parser("prune")
    sp.add_argument("--older-than", required=True, help="delete messages older than a duration such as 30d or 12h")
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)
    p_conv.set_defaults(func=_cmd_conversations)

    p_data = sub.add_parser("data", help="private data export/restore/delete/prune/verify")
    data_sub = p_data.add_subparsers(dest="data_command", required=True)
    sp = data_sub.add_parser("export")
    sp.add_argument("--out")
    sp.add_argument("--include-sensitive", action="store_true")
    _add_json(sp)
    sp = data_sub.add_parser("restore")
    sp.add_argument("file")
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--replace", action="store_true")
    sp.add_argument("--confirm-replace", action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)
    sp = data_sub.add_parser("delete")
    sp.add_argument("--scope", choices=("memories", "conversations", "all"), required=True)
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)
    sp = data_sub.add_parser("prune")
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)
    sp = data_sub.add_parser("verify")
    sp.add_argument("file", nargs="?")
    _add_json(sp)
    p_data.set_defaults(func=_cmd_data)

    p_jobs = sub.add_parser("jobs", help="persistent local jobs and reminders")
    jobs_sub = p_jobs.add_subparsers(dest="jobs_command")
    sp = jobs_sub.add_parser("submit")
    group = sp.add_mutually_exclusive_group(required=True)
    group.add_argument("--capability")
    group.add_argument("--reminder")
    group.add_argument("--exec", action="store_true")
    sp.add_argument("--args", default="{}")
    sp.add_argument("--arg", action="append", default=[])
    sp.add_argument("--verify-argv", help="JSON argv list for independent verification of --exec jobs")
    sp.add_argument("--cwd")
    sp.add_argument("--at")
    sp.add_argument("--every")
    sp.add_argument("--approval-id")
    _add_json(sp)
    sp.add_argument("rest", nargs=argparse.REMAINDER)
    sp = jobs_sub.add_parser("list")
    sp.add_argument("--state")
    sp.add_argument("--limit", type=int, default=100)
    _add_json(sp)
    sp = jobs_sub.add_parser("status")
    sp.add_argument("id")
    _add_json(sp)
    sp = jobs_sub.add_parser("logs")
    sp.add_argument("id")
    sp.add_argument("--tail", type=int)
    _add_json(sp)
    sp = jobs_sub.add_parser("cancel")
    sp.add_argument("id")
    _add_json(sp)
    sp = jobs_sub.add_parser("retry")
    sp.add_argument("id")
    _add_json(sp)
    sp = jobs_sub.add_parser("worker")
    sp.add_argument("--once", action="store_true")
    sp.add_argument("--daemon", action="store_true")
    sp.add_argument("--poll", type=float, default=1.0)
    sp.add_argument("--max-jobs", type=int)
    _add_json(sp)
    sp = jobs_sub.add_parser("systemd")
    systemd_sub = sp.add_subparsers(dest="systemd_command", required=True)
    r = systemd_sub.add_parser("render")
    _add_json(r)
    i = systemd_sub.add_parser("install")
    i.add_argument("--dir")
    i.add_argument("--dry-run", action="store_true")
    _add_json(i)
    p_jobs.set_defaults(func=_cmd_jobs)

    p_tasks = sub.add_parser("tasks", help="durable multi-step typed capability tasks")
    tasks_sub = p_tasks.add_subparsers(dest="tasks_command")
    sp = tasks_sub.add_parser("create")
    sp.add_argument("--plan", required=True, help="task plan JSON file (or '-' for stdin)")
    _add_json(sp)
    sp = tasks_sub.add_parser("list")
    sp.add_argument("--state")
    sp.add_argument("--limit", type=int, default=50)
    _add_json(sp)
    sp = tasks_sub.add_parser("show")
    sp.add_argument("id")
    _add_json(sp)
    for action in ("run", "resume"):
        sp = tasks_sub.add_parser(action)
        sp.add_argument("id")
        sp.add_argument("--max-steps", type=int)
        _add_json(sp)
    for action in ("pause", "cancel", "delete"):
        sp = tasks_sub.add_parser(action)
        sp.add_argument("id")
        _add_json(sp)
    sp = tasks_sub.add_parser("retry")
    sp.add_argument("id")
    sp.add_argument("--step", help="step id or 1-based index (default: first incomplete step)")
    sp.add_argument("--max-steps", type=int)
    _add_json(sp)
    p_tasks.set_defaults(func=_cmd_tasks)

    p_docs = sub.add_parser("docs", help="opt-in local document index with citations")
    docs_sub = p_docs.add_subparsers(dest="docs_command")
    sp = docs_sub.add_parser("add")
    sp.add_argument("root")
    sp.add_argument("--embeddings", action="store_true")
    _add_json(sp)
    sp = docs_sub.add_parser("list")
    _add_json(sp)
    sp = docs_sub.add_parser("status")
    _add_json(sp)
    sp = docs_sub.add_parser("search")
    sp.add_argument("--limit", type=int, default=10)
    sp.add_argument("--root")
    sp.add_argument("--no-embeddings", action="store_true")
    _add_json(sp)
    sp.add_argument("query", nargs="+")
    for action in ("refresh", "rebuild"):
        sp = docs_sub.add_parser(action)
        sp.add_argument("root", nargs="?")
        group = sp.add_mutually_exclusive_group()
        group.add_argument("--embeddings", dest="embeddings", action="store_true")
        group.add_argument("--no-embeddings", dest="embeddings", action="store_false")
        sp.set_defaults(embeddings=None)
        _add_json(sp)
    sp = docs_sub.add_parser("remove")
    sp.add_argument("root")
    _add_json(sp)
    sp = docs_sub.add_parser("clear")
    _add_json(sp)
    sp = docs_sub.add_parser("verify")
    _add_json(sp)
    p_docs.set_defaults(func=_cmd_docs)

    p_session = sub.add_parser("session", help="persistent named capability-ceiling/budget sessions")
    session_sub = p_session.add_subparsers(dest="session_command")
    sp = session_sub.add_parser("start")
    sp.add_argument("name")
    allow = sp.add_mutually_exclusive_group()
    allow.add_argument("--allow-capability", action="append", dest="allow_capability", help="allowed capability id (repeatable)")
    allow.add_argument("--allow-none", action="store_true", help="allow no capability at all: Sakura can only talk")
    sp.add_argument("--max-model-calls", dest="max_model_calls_per_ask", type=int)
    sp.add_argument("--max-tool-calls", dest="max_tool_calls_per_ask", type=int)
    sp.add_argument("--max-mutating-calls", dest="max_mutating_calls_per_ask", type=int)
    sp.add_argument("--max-task-calls", dest="max_task_calls", type=int)
    sp.add_argument("--rate-window-seconds", dest="rate_window_seconds", type=int)
    sp.add_argument("--rate-model-calls", dest="max_model_calls_per_window", type=int)
    sp.add_argument("--rate-tool-calls", dest="max_tool_calls_per_window", type=int)
    sp.add_argument("--rate-mutating-calls", dest="max_mutating_calls_per_window", type=int)
    sp.add_argument("--no-use", action="store_true")
    _add_json(sp)
    sp = session_sub.add_parser("use")
    sp.add_argument("name")
    _add_json(sp)
    sp = session_sub.add_parser("stop")
    _add_json(sp)
    sp = session_sub.add_parser("status")
    sp.add_argument("name", nargs="?")
    _add_json(sp)
    sp = session_sub.add_parser("list")
    _add_json(sp)
    sp = session_sub.add_parser("reset")
    sp.add_argument("name", nargs="?")
    _add_json(sp)
    sp = session_sub.add_parser("delete")
    sp.add_argument("name")
    _add_json(sp)
    p_session.set_defaults(func=_cmd_session)

    p_audit = sub.add_parser("audit", help="independent execution audit records and hash-chain verification")
    audit_sub = p_audit.add_subparsers(dest="audit_command")
    sp = audit_sub.add_parser("list")
    sp.add_argument("--limit", type=int, default=20)
    _add_json(sp)
    sp = audit_sub.add_parser("show")
    sp.add_argument("id", type=int)
    _add_json(sp)
    sp = audit_sub.add_parser("verify")
    _add_json(sp)
    p_audit.set_defaults(func=_cmd_audit)

    p_manifest = sub.add_parser("manifest", help="optional dotfiles machine manifest status/validation")
    manifest_sub = p_manifest.add_subparsers(dest="manifest_command")
    for action in ("show", "validate", "commands", "bridge", "namespaces"):
        sp = manifest_sub.add_parser(action)
        sp.add_argument("--path")
        sp.add_argument("--max-age-days", type=int, default=30)
        _add_json(sp)
    sp = manifest_sub.add_parser("resolve")
    sp.add_argument("command")
    sp.add_argument("operation")
    sp.add_argument("--arg", action="append", dest="extra_args", default=[])
    sp.add_argument("--path")
    sp.add_argument("--max-age-days", type=int, default=30)
    _add_json(sp)
    p_manifest.set_defaults(func=_cmd_manifest)

    p_status = sub.add_parser("status", help="local system status (read-only)")
    _add_json(p_status)
    p_status.set_defaults(func=_cmd_status)

    p_health = sub.add_parser("health", help="check installation, storage, roles, tools and manifest")
    _add_json(p_health)
    p_health.set_defaults(func=_cmd_health)

    p_diagnostics = sub.add_parser(
        "diagnostics", help="produce a redacted local diagnostics bundle (stdout or --out FILE)"
    )
    p_diagnostics.add_argument("--out", help="write JSON bundle to FILE (owner-only 0600; refuses overwrite without --force)")
    p_diagnostics.add_argument("--force", action="store_true", help="overwrite an existing --out file")
    _add_json(p_diagnostics)
    p_diagnostics.set_defaults(func=_cmd_diagnostics)

    p_eval = sub.add_parser("eval", help="offline safety and reliability checks in a throwaway home (no model needed)")
    p_eval.add_argument("--category", action="append", choices=CATEGORIES, help="run only this category (repeatable)")
    p_eval.add_argument("--strict", action="store_true", help="fail when a check has to be skipped")
    p_eval.add_argument("--list", action="store_true", help="list checks without running them")
    _add_json(p_eval)

    p_shell = sub.add_parser("shell", help="Bash shell integration (`?` namespace + completion)")
    shell_sub = p_shell.add_subparsers(dest="shell_command", required=True)
    sp = shell_sub.add_parser("init")
    sp.add_argument("shell_name", nargs="?", choices=("bash",), default="bash")
    _add_json(sp)
    sp = shell_sub.add_parser("status")
    _add_json(sp)
    p_shell.set_defaults(func=_cmd_shell)

    p_config = sub.add_parser("config", help="configuration helpers")
    config_sub = p_config.add_subparsers(dest="config_command", required=True)
    sp = config_sub.add_parser("init")
    sp.add_argument("--stdout", action="store_true")
    sp.add_argument("--force", action="store_true")
    _add_json(sp)
    p_config.set_defaults(func=_cmd_config)

    p_complete = sub.add_parser("complete", help=argparse.SUPPRESS)
    _add_json(p_complete)
    p_complete.add_argument("words", nargs=argparse.REMAINDER)
    p_complete.set_defaults(func=_cmd_complete)

    return parser


def _open_app(config_path: str | None, session_name: str | None = None) -> SakuraApp:
    # A missing default config means defaults; a missing file the user named is a mistake to report.
    if config_path is not None and not Path(config_path).expanduser().is_file():
        raise ConfigError(f"config file not found: {config_path}")
    return SakuraApp.create(config_path=config_path, session_name=session_name)


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Convenience: `sakura ?sysadmin ...`, `sakura ?sakura`, `sakura files ...` route offline.
    if raw_argv and (
        raw_argv[0].startswith("?") or raw_argv[0] in NAMESPACES
    ):
        json_output = "--json" in raw_argv
        dry_run = "--dry-run" in raw_argv
        tokens = [token for token in raw_argv if token not in ("--json", "--dry-run")]
        config_path = None
        if "--config" in tokens:
            idx = tokens.index("--config")
            if idx + 1 < len(tokens):
                config_path = tokens[idx + 1]
                tokens = tokens[:idx] + tokens[idx + 2 :]
        try:
            app = _open_app(config_path)
        except (ConfigError, DatabaseUnavailable) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        try:
            with safe_output():
                return _run_dispatch(
                    app, tokens, dry_run=dry_run, approval_id=None, json_output=json_output
                )
        finally:
            app.close()

    parser = build_parser()
    args = parser.parse_args(raw_argv)
    if not getattr(args, "command", None):
        if args.json or not (sys.stdin.isatty() and sys.stdout.isatty()):
            if left_unread():
                print("What is piped in was not read. To ask about it: ... | sakura ask --piped your question", file=sys.stderr)
            parser.print_help()
            return 0
        args = parser.parse_args([*raw_argv, "gateway"])
    if args.command == "eval":
        return _cmd_eval(args)  # never opens the user's config or database
    try:
        app = _open_app(args.config, args.session)
    except (ConfigError, DatabaseUnavailable) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    try:
        try:
            app.sessions.current_name()
        except SessionError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        with safe_output():
            return int(args.func(app, args) or 0)
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
