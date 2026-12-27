"""CLI for the read-only deterministic daily brief."""

import sys
from typing import Any

from .app import SakuraApp
from .brief import brief_lines
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "brief",
        help="deterministic daily brief of calendar, reminders, commitments, goals, waiting, mail, captures, watchers and wellbeing",
    )
    parser.add_argument("--on", help="report date YYYY-MM-DD (default today)")
    parser.add_argument(
        "--days", type=int, default=None,
        help="number of local days starting on the report date (default 3; 1 = today only)",
    )
    _add_json(parser)
    parser.set_defaults(func=_cmd_brief)


def _cmd_brief(app: SakuraApp, args: Any) -> int:
    try:
        payload: dict[str, Any] = {}
        if getattr(args, "on", None):
            payload["on"] = args.on
        if getattr(args, "days", None) is not None:
            payload["days"] = args.days
        result = app.executor.execute("brief.daily", payload, actor="user", source="cli")
        if args.json:
            _emit_json(result.to_dict())
        else:
            print_proof(provenance_execution(result))
            if result.status == "succeeded" and result.output:
                for line in brief_lines(result.output):
                    print(line)
                if result.verification:
                    state = "passed" if result.verification.get("passed") else "failed"
                    print_proof(f"verification: {state} — {result.verification.get('message')}", always=state == "failed")
            elif result.error:
                print(f"error: {result.error}")
        return 0 if result.status in ("succeeded", "preview") else 1
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
