"""CLI for renewals and document-expiry metadata: add, list, radar, show, edit, delete."""

import sys
from typing import Any

from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .contacts import city_today
from .renewals import (
    KIND_DEFAULTS,
    RenewalError,
    decorate_renewal,
    format_renewal,
    radar_lines,
)


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "renewals",
        help="renewals and document-expiry radar from explicit local metadata (never reads documents)",
    )
    rs = parser.add_subparsers(dest="renewals_command")

    sp = rs.add_parser("add", help="add a renewal/document expiry metadata record")
    sp.add_argument("item", help="what it is, e.g. Passport or Home insurance")
    sp.add_argument("--kind", default="other", help="kind: " + ", ".join(sorted(KIND_DEFAULTS)))
    sp.add_argument("--expires", required=True, help="expiry date YYYY-MM-DD")
    sp.add_argument("--lead-days", type=int, help="alert lead time in days (default by kind)")
    sp.add_argument("--reference", default="", help="policy number / reference (metadata only)")
    sp.add_argument("--file", dest="file_path", default="", help="optional document file pointer (never read)")
    sp.add_argument("--notes", default="")
    _add_json(sp)

    sp = rs.add_parser("list", help="list renewal metadata with status and lead-time calculations")
    sp.add_argument("--kind")
    sp.add_argument("--status", choices=("all", "expired", "due", "later"), default="all")
    _add_json(sp)

    sp = rs.add_parser("radar", help="show alerts inside renewal lead-time windows")
    sp.add_argument("--within-days", type=int)
    sp.add_argument("--kind")
    _add_json(sp)

    sp = rs.add_parser("show", help="show one renewal record")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = rs.add_parser("edit", help="edit a renewal record (use empty string to clear reference/file/notes)")
    sp.add_argument("id", type=int)
    sp.add_argument("--item")
    sp.add_argument("--kind")
    sp.add_argument("--expires")
    sp.add_argument("--lead-days", type=int)
    sp.add_argument("--reference")
    sp.add_argument("--file", dest="file_path")
    sp.add_argument("--notes")
    _add_json(sp)

    sp = rs.add_parser("delete", help="delete a renewal record")
    sp.add_argument("id", type=int)
    _add_json(sp)

    parser.set_defaults(func=_cmd_renewals)


def _print_renewal(item: dict[str, Any], today: Any) -> None:
    full = decorate_renewal(item, today)
    print(format_renewal(full, today))
    if full.get("notes"):
        print("notes: " + full["notes"].replace("\n", "\n       "))


def _cmd_renewals(app: SakuraApp, args) -> int:
    try:
        sub = args.renewals_command
        today = city_today()
        if sub == "add":
            item = app.renewals.add(
                args.item,
                kind=args.kind,
                expires_on=args.expires,
                lead_days=args.lead_days,
                reference=args.reference or "",
                file_path=args.file_path or "",
                notes=args.notes or "",
            )
            if args.json:
                _emit_json(decorate_renewal(item, today))
            else:
                print("Saved renewal record.")
                _print_renewal(item, today)
            return 0
        if sub == "list":
            items = app.renewals.list(kind=args.kind, status=args.status, today=today)
            if args.json:
                _emit_json([decorate_renewal(item, today) for item in items])
            else:
                for item in items:
                    _print_renewal(item, today)
                if not items:
                    print("No renewal records. To begin: sakura renewals add \"Passport\" --kind passport --expires 2030-05-25")
            return 0
        if sub == "radar":
            payload: dict[str, Any] = {}
            if args.within_days is not None:
                payload["within_days"] = args.within_days
            if args.kind:
                payload["kind"] = args.kind
            result = app.executor.execute("renewals.radar", payload, actor="user", source="cli")
            if args.json:
                _emit_json(result.to_dict())
            else:
                print_proof(provenance_execution(result))
                if result.status == "succeeded" and result.output:
                    for line in radar_lines(result.output):
                        print(line)
                    if result.verification:
                        state = "passed" if result.verification.get("passed") else "failed"
                        print_proof(f"verification: {state} — {result.verification.get('message')}", always=state == "failed")
                elif result.error:
                    print(f"error: {result.error}")
            return 0 if result.status in ("succeeded", "preview") else 1
        if sub == "show":
            item = decorate_renewal(app.renewals.get(args.id), today)
            if args.json:
                _emit_json(item)
            else:
                _print_renewal(item, today)
            return 0
        if sub == "edit":
            changes: dict[str, Any] = {}
            for field in ("item", "kind", "expires_on", "lead_days", "reference", "file_path", "notes"):
                attr = "expires" if field == "expires_on" else ("file_path" if field == "file_path" else field)
                value = getattr(args, attr, None)
                if value is not None:
                    changes[field] = value
            item = app.renewals.edit(args.id, **changes)
            if args.json:
                _emit_json(decorate_renewal(item, today))
            else:
                print(f"Updated renewal #{item['id']}.")
                _print_renewal(item, today)
            return 0
        if sub == "delete":
            removed = app.renewals.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print(f"Deleted renewal #{args.id}." if removed else "Renewal not found.")
            return 0 if removed else 1
        return 2
    except (RenewalError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
