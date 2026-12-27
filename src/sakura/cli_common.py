"""Shared CLI output, dispatch, and planner helpers."""

import argparse
import json
import os
import re
import shlex
import sys
from functools import partial
from typing import Any

from .app import SakuraApp
from .approvals import approve_command
from . import fleet as fleet_report
from .executor import ExecutionResult
from .gateway import Gateway, ask_on_screen
from .instant import InstantAnswer, answer_now
from .manifest_bridge import (
    bridge_provenance,
    format_bridge_payload,
)
from .mcp import ask_question_terminal
from .memory import MemoryError
from .namespace import route_argv
from .piped import NO_QUESTION, Piped, PipedError, incoming, left_unread, take_in
from .planner import PlanResult
from .plans import route_remote
from .proc import CancelToken, sigint_cancel
from .remote import TEMPLATE as REMOTE_TEMPLATE
from .remote import remote_facts, remote_lines
from .reports import report_lines
from .personas import command_lines as persona_lines
from .reasoning import command_lines as reasoning_lines
from .render import (
    capability_lines,
    capability_route_lines,
    provenance_execution,
    provenance_plan,
    sources_and_doubts,
)
from .terminal import Theme, clean, is_screen, styled_output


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
    "contacts",
    "drafts",
    "calendar",
    "waiting",
    "commitments",
    "renewals",
    "mail",
    "capture",
    "self-health",
    "nepal",
    "watchers",
    "goals",
    "review",
    "ledger",
    "trust",
    "wellbeing",
    "records",
    "log",
    "todo",
    "focus",
    "quiet",
    "history",
    "about",
    "journal",
    "evening",
    "sheet",
    "template",
    "money",
    "repos",
    "machine",
    "dash",
    "keep",
    "bookmarks",
    "feeds",
    "pages",
    "trip",
    "missed",
    "year",
    "invoices",
    "sick",
    "prompt",
    "seen",
    "privacy",
    "voice",
    "brief",
    "spending",
    "conversations",
    "data",
    "jobs",
    "tasks",
    "docs",
    "session",
    "audit",
    "manifest",
    "local",
    "routines",
    "rules",
    "remind",
    "clip",
    "file",
    "claim",
    "ci",
    "phone",
    "board",
    "say",
    "advisories",
    "rounds",
    "ahead",
    "scan",
    "watch",
    "every",
    "paper",
    "mute",
    "trial",
    "evidence",
    "buddy",
    "retire",
    "deadlines",
    "lasttime",
    "lakh",
    "never",
    "seal",
    "slot",
    "birthdays",
    "month",
    "deploys",
    "unseal",
    "try",
    "palette",
    "sites",
    "nudges",
    "take",
    "dearer",
    "receipt",
    "media",
    "after",
    "again",
    "links",
    "everywhere",
    "top",
    "whatif",
    "tuning",
    "taxdates",
    "send",
    "backups",
    "up",
    "prs",
    "incident",
    "forms",
    "tray",
    "remote",
    "mcp",
    "web",
    "browser",
    "screen",
    "hotkey",
    "code",
    "status",
    "undo",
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


def _request_text(payload: dict[str, Any]) -> list[str]:
    """What is asked for, in plain lines: the effect first, then every value that the approval is bound to."""
    preview = dict(payload.get("preview") or {})
    effect = clean(str(preview.pop("effect", ""))).replace("\n", " ")
    lines = [f"Approval required: {payload['capability_id']}", *([f"  {effect[:1].upper()}{effect[1:]}", ""] if effect else [])]
    facts = [("arguments", payload["args"]), *((key, value) for key, value in preview.items() if key not in ("capability", "confirm", "idempotency", "mutates", "permission", "risk")),
             ("reasons", "; ".join(payload.get("reasons") or [])), ("digest", payload["args_digest"])]
    for key, value in facts:
        if value in (None, "", [], {}):
            continue
        name = f"  {'undo' if key == 'rollback' else key.replace('_', ' ')}:"
        if isinstance(value, list):
            lines += [name, *(f"    {clean(each if isinstance(each, str) else json.dumps(each, ensure_ascii=False, sort_keys=True))}" for each in value)]
        else:
            lines.append(f"{name} {clean(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True))}")
    return lines


def _interactive_approver(json_output: bool):
    if json_output or not sys.stdin.isatty():
        return None

    def approve(payload: dict[str, Any]) -> bool | str:
        for line in _request_text(payload):
            print(line)
        wanted = (payload.get("preview") or {}).get("confirm")
        question = f"This changes production. To approve, type {wanted}: " if wanted else "Approve these exact arguments? [y/N] "
        try:
            answer = input(question).strip()
        except (EOFError, KeyboardInterrupt):
            return False
        return answer if answer == wanted else not wanted and answer.lower() in ("y", "yes")

    return approve


def _interactive_questioner(json_output: bool):
    """A terminal callback for an MCP server's own question (form mode), or None when nobody can answer."""
    if json_output or not sys.stdin.isatty():
        return None

    def ask(question: dict[str, Any]) -> dict[str, Any]:
        def show(lines: list[str]) -> None:
            print(f"MCP server question: {question['server']}")
            for line in lines:
                print(line)

        return ask_question_terminal(question, input, show, tell=print)

    return ask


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
        if result.status == "model_verification_failed" and result.suggestions:
            print("Without the model, these work here:")
            for example in result.suggestions:
                print(f"  {example}")
        if result.status == "model_unavailable":
            started = result.model_start or {}
            if started.get("ok"):
                print("The local model was not running. Sakura started it; ask again in a moment.")
                print("Deterministic Sakura commands still work without it:")
            elif started:
                print("The local model is not running. Deterministic Sakura commands still work without it.")
                print(f"Could not start it: {started.get('error') or 'unknown error'}")
            else:
                print("No model server is available for this request. Deterministic Sakura commands still work:")
            if result.suggestions:
                print("Without the model, these work here:")
                for example in result.suggestions:
                    print(f"  {example}")
            elif not started:
                print("`sakura capabilities`, `sakura status`, `sakura do ...`, `sakura memory`, `sakura jobs`.")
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


def _at_a_terminal(piped: Piped | None) -> bool:
    return piped is None and is_screen(sys.stdout) and sys.stdin.isatty()


def _decide_now(app: SakuraApp, result: PlanResult) -> int:
    """At a terminal nobody should have to open the gateway to say yes. The card with the exact request, and its own question, is the gateway's."""
    from .gateway import Gateway, _reply
    from .gateway_render import one_yes

    if one_yes(app, result.paused.approval_id):
        gateway = Gateway(app)
        gateway._paused, gateway._waiting = result.paused, result.paused.approval_id
        gateway.handle_approve([], at_once=True)
        return 0
    try:
        said = _reply(input("See it in full and decide? [y/n] "))
    except (EOFError, KeyboardInterrupt):
        said = ""
        print()
    gateway = Gateway(app)
    gateway._paused, gateway._waiting = result.paused, result.paused.approval_id
    if said == "yes":
        gateway.handle_approve([])
        return 0
    if said == "no":
        gateway.decline()
    else:
        print("It still waits. To decide later: open ?sakura and type approve")
    return _plan_exit_code(result)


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
    persona: str | None = None,
    conversation_id: str | None = None,
) -> int:
    if conversation_id is not None:
        save = True
    if stream and not json_output and app.config.gateway_style == "auto" and is_screen(sys.stdout):
        theme = Theme(not os.environ.get("NO_COLOR"))
        ask = partial(
            app.planner.ask,
            text,
            role=role,
            explicit_provider=explicit_provider,
            save=save,
            conversation_id=conversation_id,
            extended_context=extended_context,
            timeout_s=timeout_s,
            piped=piped,
            persona=persona,
            ask_user=_interactive_questioner(False),
        )
        with styled_output():
            here = _at_a_terminal(piped)
            result = ask_on_screen(app, ask, theme, app.config.gateway_width, decide="You decide below." if here else "To decide: open ?sakura and type approve", here=here)
            _print_trouble(result, piped)
            if here and result.status == "approval_required" and result.paused:
                return _decide_now(app, result)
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
            conversation_id=conversation_id,
            piped=piped,
            persona=persona,
            ask_user=_interactive_questioner(json_output),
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
    if route.kind == "remember_last":
        print("remember this needs a live gateway conversation; run ?sakura, ask a question, then type: remember this")
        return 1
    if route.kind == "continue":
        conversations = app.conversations.list_conversations(limit=1)
        if not conversations:
            print("There is no earlier conversation. Save one first (for example with: sakura ask --save ...)")
            return 1
        conversation_id = conversations[0]["conversation_id"]
        if not route.text:
            messages = app.conversations.get_messages(conversation_id)
            asked = [message["content"] for message in messages if message["role"] == "user"]
            when = conversations[0].get("last_at") or "-"
            print(f"Latest saved conversation {conversation_id} ({when}). Last asked: {(asked[-1] if asked else '')[:200]}")
            print("To continue here: ?continue <question>   Or open ?sakura and use resume")
            return 0
        return _run_planner_command(app, route.text, save=True, json_output=json_output)
    if route.kind == "report":
        lines = report_lines(app, route.text or "")
        if json_output:
            _emit_json({"kind": "report", "report": route.text, "lines": lines})
        else:
            for line in lines:
                print(line)
        return 0
    if route.kind == "persona":
        lines, ok = persona_lines(app, route.text or "")
        if json_output:
            _emit_json({"kind": "persona", "ok": ok, "lines": lines})
        else:
            for line in lines:
                print(line)
        return 0 if ok else 1
    if route.kind == "reasoning":
        lines, ok = reasoning_lines(app, route.text or "")
        if json_output:
            _emit_json({"kind": "reasoning", "ok": ok, "lines": lines})
        else:
            for line in lines:
                print(line)
        return 0 if ok else 1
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
            ask_user=None if dry_run else _interactive_questioner(json_output),
        )
        if not json_output:
            lines = capability_route_lines(result, app.registry, app.executor.context())
            if lines:
                print("\n".join(lines))
                return 0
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
    conversation_id = getattr(args, "conversation", None)
    if conversation_id is not None:
        if getattr(args, "no_save", False):
            print("error: --conversation saves the new turns in that conversation; --no-save cannot be used with it", file=sys.stderr)
            return 2
        if str(conversation_id).strip().lower() in ("last", "latest"):
            saved = app.conversations.list_conversations(limit=1)
            if not saved:
                print("error: there is no saved conversation to continue", file=sys.stderr)
                return 1
            conversation_id = saved[0]["conversation_id"]
        elif not app.conversations.get_messages(conversation_id):
            print(f"error: there is no saved conversation {conversation_id!r}; use --conversation last or sakura conversations list", file=sys.stderr)
            return 1
        conversation_id = str(conversation_id)
    options = dict(
        role=args.role,
        explicit_provider=args.provider,
        save=bool(getattr(args, "save", False)),
        conversation_id=conversation_id,
        extended_context=True if getattr(args, "extended_context", False) else None,
        timeout_s=getattr(args, "timeout", None),
        stream=not getattr(args, "no_stream", False),
        json_output=bool(args.json),
        persona=getattr(args, "persona", None),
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


def _cmd_undo(app: SakuraApp, args) -> int:
    result = app.executor.execute(
        "undo.last",
        {},
        actor="user",
        source="deterministic",
        dry_run=bool(getattr(args, "dry_run", False)),
    )
    return _print_execution(result, bool(getattr(args, "json", False)))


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
        ask_user=None if dry_run else _interactive_questioner(bool(args.json)),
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
    if args.remote_command == "fleet":
        if remote.problem:
            _emit_json(fleet_report.report(app)) if args.json else print("\n".join(fleet_report.lines(fleet_report.report(app))))
            return 1
        if args.host and args.host not in remote.hosts:
            print(f"error: {args.host} is not declared in {remote.path}", file=sys.stderr)
            return 1
        payload = fleet_report.report(app, args.host)
        if args.json:
            _emit_json(payload)
        else:
            print("\n".join(fleet_report.lines(payload)))
        return 0 if payload["verdict"] in ("ok", "warning", "empty") else 1
    if args.remote_command == "pick" and not remote.problem:
        names = [name for name, host in remote.hosts.items() if args.command_name in host.commands]
        if not names:
            print(f"error: no computer in {remote.path} has the command {args.command_name!r}", file=sys.stderr)
            return 1
        found = fleet_report.order(fleet_report.report(app), names)
        if not args.json:
            print("\n".join(fleet_report.order_line(each) for each in found) or "None of them answers.")
        if args.look or not found:
            if args.json:
                _emit_json(found)
            return 0 if found else 1
        result = app.executor.execute(f"remote.{found[0]['name']}.{args.command_name}", _parse_kv_args(args.args, args.arg), actor="user", source="cli", interactive_approver=_interactive_approver(bool(args.json)))
        return _print_execution(result, bool(args.json))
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
