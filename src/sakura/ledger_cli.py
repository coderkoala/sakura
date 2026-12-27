"""CLI for the read-only action ledger and trust-level view."""

import sys
from typing import Any

from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .ledger import ledger_lines, trust_lines


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "ledger",
        help="read-only action ledger from local audit, approvals, undo and jobs records",
    )
    parser.add_argument("--on", help="single local date YYYY-MM-DD to report")
    parser.add_argument("--days", type=int, help="number of local days ending today (1 = today; default 7)")
    parser.add_argument("--since", help="first local date YYYY-MM-DD (with --until or ending today)")
    parser.add_argument("--until", help="last local date YYYY-MM-DD (with --since or last 7 days)")
    parser.add_argument("--capability", help="only actions for this capability id")
    parser.add_argument("--actor", choices=("user", "model"), help="only actions requested by user or model")
    parser.add_argument("--status", help="only actions with this audit status")
    parser.add_argument("--limit", type=int, default=50, help="maximum actions to return (1-200)")
    parser.add_argument("--approvals", action="store_true", help="show approval counts/requests/pending only")
    _add_json(parser)
    parser.set_defaults(func=_cmd_ledger)

    trust = sub.add_parser(
        "trust",
        help="read-only trust-level view: observe/confirm/owner-only capabilities and usage history",
    )
    _add_json(trust)
    trust.set_defaults(func=_cmd_trust)


def _cmd_ledger(app: SakuraApp, args: Any) -> int:
    try:
        payload: dict[str, Any] = {"limit": args.limit}
        for field in ("on", "days", "since", "until", "capability", "actor", "status"):
            value = getattr(args, field, None)
            if value is not None:
                payload[field] = value
        if args.approvals:
            payload["approvals_only"] = True
        result = app.executor.execute("ledger.actions", payload, actor="user", source="cli")
        if args.json:
            _emit_json(result.to_dict())
        else:
            print_proof(provenance_execution(result))
            if result.status == "succeeded" and result.output:
                for line in ledger_lines(result.output):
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


def _cmd_trust(app: SakuraApp, args: Any) -> int:
    try:
        result = app.executor.execute("trust.levels", {}, actor="user", source="cli")
        if args.json:
            _emit_json(result.to_dict())
        else:
            print_proof(provenance_execution(result))
            if result.status == "succeeded" and result.output:
                for line in trust_lines(result.output):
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
