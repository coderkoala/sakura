"""CLI for read-only PA self-health checks."""

import sys
from typing import Any

from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .selfhealth import FAILED_LOOKBACK_DAYS, OVERDUE_GRACE_SECONDS, health_lines


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "self-health",
        help="PA self-health: timer/worker/model endpoints, overdue/failed jobs and reminder delivery",
    )
    parser.add_argument("--grace-seconds", type=int, default=OVERDUE_GRACE_SECONDS)
    parser.add_argument("--lookback-days", type=int, default=FAILED_LOOKBACK_DAYS)
    _add_json(parser)
    parser.set_defaults(func=_cmd_self_health)


def _cmd_self_health(app: SakuraApp, args) -> int:
    try:
        payload = {
            "grace_seconds": args.grace_seconds,
            "lookback_days": args.lookback_days,
        }
        result = app.executor.execute("pa.health", payload, actor="user", source="cli")
        if args.json:
            _emit_json(result.to_dict())
        else:
            print_proof(provenance_execution(result))
            if result.status == "succeeded" and result.output:
                for line in health_lines(result.output):
                    print(line)
                if result.verification:
                    state = "passed" if result.verification.get("passed") else "failed"
                    print_proof(f"verification: {state} — {result.verification.get('message')}", always=state == "failed")
            elif result.error:
                print(f"error: {result.error}")
        if result.status != "succeeded":
            return 1
        return 0 if result.output and result.output.get("status") == "green" else 1
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
