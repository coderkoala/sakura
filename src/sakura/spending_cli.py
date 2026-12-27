"""CLI for the read-only deterministic spending summary."""

import sys
from typing import Any

from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .spending import spending_lines


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "spending",
        help="read-only spending summary from local captured expenses, grouped by currency",
    )
    parser.add_argument("--days", type=int, default=None, help="look back this many days (default 30)")
    parser.add_argument("--on", help="report window ending on this date YYYY-MM-DD (default today)")
    parser.add_argument("--currency", help="only this 3-letter currency code (for example NPR)")
    _add_json(parser)
    parser.set_defaults(func=_cmd_spending)


def _cmd_spending(app: SakuraApp, args: Any) -> int:
    try:
        payload: dict[str, Any] = {}
        if getattr(args, "days", None) is not None:
            payload["days"] = args.days
        if getattr(args, "on", None):
            payload["on"] = args.on
        if getattr(args, "currency", None):
            payload["currency"] = args.currency
        result = app.executor.execute("spending.summary", payload, actor="user", source="cli")
        if args.json:
            _emit_json(result.to_dict())
        else:
            print_proof(provenance_execution(result))
            if result.status == "succeeded" and result.output:
                for line in spending_lines(result.output):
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
