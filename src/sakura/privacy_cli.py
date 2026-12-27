"""CLI for the read-only privacy and encryption boundary status."""

import sys
from typing import Any

from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .privacy_status import privacy_lines


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "privacy",
        help="read-only privacy and encryption boundaries: storage modes, egress, secrets, guardrails",
    )
    _add_json(parser)
    parser.set_defaults(func=_cmd_privacy)


def _cmd_privacy(app: SakuraApp, args: Any) -> int:
    try:
        result = app.executor.execute("privacy.status", {}, actor="user", source="cli")
        if args.json:
            _emit_json(result.to_dict())
        else:
            print_proof(provenance_execution(result))
            if result.status == "succeeded" and result.output:
                for line in privacy_lines(result.output):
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
