"""CLI for the local draft outbox: add, list, show, check, edit, approve, mark-sent, delete."""

import sys
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .drafts import DraftError, summary_line
from .contacts import summary_line as contact_summary_line


def _add_body_args(parser: Any) -> None:
    parser.add_argument("--body", help="exact draft body text")
    parser.add_argument("--body-file", help="read the exact body from FILE ('-' = stdin)")


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("drafts", help="local draft outbox with exact-body-hash approval and send checks")
    ds = parser.add_subparsers(dest="drafts_command")

    sp = ds.add_parser("add", help="save a draft in the outbox (waits for approval)")
    sp.add_argument("--to", action="append", default=None, help="To email address (repeatable)")
    sp.add_argument("--cc", action="append", default=None, help="Cc email address (repeatable)")
    sp.add_argument("--bcc", action="append", default=None, help="Bcc email address (repeatable)")
    sp.add_argument("--subject", default="")
    _add_body_args(sp)
    sp.add_argument("--attachment", action="append", default=None, help="attachment name (repeatable)")
    sp.add_argument("--in-reply-to", default="", help="message id this replies to")
    sp.add_argument("--reply-all", action="store_true", help="confirm this draft intentionally copies cc/bcc recipients")
    _add_json(sp)

    sp = ds.add_parser("list", help="review the outbox queue")
    sp.add_argument("--state", choices=("waiting", "draft", "approved", "sent", "all"), default="waiting")
    sp.add_argument("--limit", type=int, default=100)
    _add_json(sp)

    sp = ds.add_parser("show", help="show one draft, its body and its send-check")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = ds.add_parser("check", help="run the pre-send guard on one draft")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = ds.add_parser("edit", help="edit a draft; any edit resets approval to draft")
    sp.add_argument("id", type=int)
    sp.add_argument("--to", action="append", default=None)
    sp.add_argument("--cc", action="append", default=None)
    sp.add_argument("--bcc", action="append", default=None)
    sp.add_argument("--subject")
    _add_body_args(sp)
    sp.add_argument("--attachment", action="append", default=None)
    sp.add_argument("--in-reply-to")
    reply_all = sp.add_mutually_exclusive_group()
    reply_all.add_argument("--reply-all", dest="reply_all", action="store_true", default=None)
    reply_all.add_argument("--no-reply-all", dest="reply_all", action="store_false", default=None)
    sp.add_argument(
        "--clear",
        action="append",
        choices=("to", "cc", "bcc", "subject", "attachments", "in_reply_to"),
        default=None,
    )
    _add_json(sp)

    sp = ds.add_parser("approve", help="approve a draft by its exact body SHA-256")
    sp.add_argument("id", type=int)
    sp.add_argument("--sha256", required=True, help="exact body SHA-256 printed by show/list")
    sp.add_argument("--acknowledge-warnings", action="store_true")
    _add_json(sp)

    sp = ds.add_parser("mark-sent", help="mark an approved draft as handed off (no mail transport is connected)")
    sp.add_argument("id", type=int)
    sp.add_argument("--sha256", required=True)
    _add_json(sp)

    sp = ds.add_parser("delete", help="delete a draft from the outbox")
    sp.add_argument("id", type=int)
    _add_json(sp)

    parser.set_defaults(func=_cmd_drafts)


def read_body(args: Any) -> str:
    if getattr(args, "body", None) is not None and getattr(args, "body_file", None) is not None:
        raise DraftError("--body and --body-file are mutually exclusive")
    if getattr(args, "body", None) is not None:
        return args.body
    if getattr(args, "body_file", None) is not None:
        if args.body_file == "-":
            return sys.stdin.read()
        try:
            return Path(args.body_file).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            raise DraftError(f"could not read body file {args.body_file}: {exc}") from exc
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise DraftError("provide --body TEXT or --body-file FILE (or pipe the body on stdin)")


def _print_check(report: dict[str, Any]) -> None:
    state = "passed" if report["passed"] else "needs attention"
    print(f"send-check: {state} (as of {report['as_of']})")
    for blocker in report["blockers"]:
        print(f"  BLOCKER [{blocker['code']}]: {blocker['message']}")
    for warning in report["warnings"]:
        print(f"  warning [{warning['code']}]: {warning['message']}")
    for card in report.get("recipient_cards") or []:
        print(f"  recipient: {contact_summary_line(card)}")


def _cmd_drafts(app: SakuraApp, args) -> int:
    try:
        sub = args.drafts_command
        if sub == "add":
            draft = app.drafts.add(
                to=args.to,
                cc=args.cc,
                bcc=args.bcc,
                subject=args.subject or "",
                body=read_body(args),
                attachments=args.attachment,
                in_reply_to=args.in_reply_to or "",
                reply_all=bool(args.reply_all),
            )
            report = app.drafts.check(draft["id"], contacts=app.contacts)
            if args.json:
                _emit_json({"draft": draft, "check": report})
            else:
                print(f"Saved draft #{draft['id']} [{draft['state']}].")
                print(f"body SHA-256: {draft['body_sha256']}")
                _print_check(report)
            return 0
        if sub == "list":
            drafts = app.drafts.list(state=args.state, limit=args.limit)
            if args.json:
                _emit_json(drafts)
            else:
                for draft in drafts:
                    print(summary_line(draft))
                if not drafts:
                    print("No drafts in the outbox. To begin: sakura drafts add --to priya@example.com --subject \"Hello\" --body \"...\"")
            return 0
        if sub == "show":
            draft = app.drafts.get(args.id)
            report = app.drafts.check(draft["id"], contacts=app.contacts)
            if args.json:
                _emit_json({"draft": draft, "check": report})
            else:
                print(f"draft #{draft['id']} [{draft['state']}]")
                print(f"to: {', '.join(draft['to']) or '(none)'}")
                if draft["cc"]:
                    print(f"cc: {', '.join(draft['cc'])}")
                if draft["bcc"]:
                    print(f"bcc: {', '.join(draft['bcc'])}")
                print(f"subject: {draft['subject'] or '(none)'}")
                if draft["attachments"]:
                    print(f"attachments: {', '.join(draft['attachments'])}")
                if draft["in_reply_to"]:
                    print(f"in-reply-to: {draft['in_reply_to']}")
                print(f"reply-all confirmed: {draft['reply_all']}")
                print(f"body SHA-256: {draft['body_sha256']}")
                if draft.get("approved_at"):
                    print(f"approved: {draft['approved_at']} ({draft['approved_sha256']})")
                if draft.get("sent_at"):
                    print(f"marked sent: {draft['sent_at']}")
                print("--- body ---")
                print(draft["body"])
                print("--- check ---")
                _print_check(report)
            return 0
        if sub == "check":
            report = app.drafts.check(args.id, contacts=app.contacts)
            if args.json:
                _emit_json(report)
            else:
                _print_check(report)
            return 0 if report["passed"] else 1
        if sub == "edit":
            changes: dict[str, Any] = {}
            if args.to is not None:
                changes["to"] = args.to
            if args.cc is not None:
                changes["cc"] = args.cc
            if args.bcc is not None:
                changes["bcc"] = args.bcc
            if args.subject is not None:
                changes["subject"] = args.subject
            if args.attachment is not None:
                changes["attachments"] = args.attachment
            if args.in_reply_to is not None:
                changes["in_reply_to"] = args.in_reply_to
            if args.reply_all is not None:
                changes["reply_all"] = args.reply_all
            if args.body is not None or args.body_file is not None:
                changes["body"] = read_body(args)
            for field in args.clear or []:
                changes[field] = "" if field in ("subject", "in_reply_to") else []
            draft = app.drafts.edit(args.id, **changes)
            if args.json:
                _emit_json(draft)
            else:
                print(f"Updated draft #{draft['id']} [{draft['state']}]; approval was reset.")
                print(f"body SHA-256: {draft['body_sha256']}")
            return 0
        if sub == "approve":
            draft = app.drafts.approve(
                args.id,
                args.sha256,
                acknowledge_warnings=bool(args.acknowledge_warnings),
                contacts=app.contacts,
            )
            if args.json:
                _emit_json(draft)
            else:
                print(f"Approved draft #{draft['id']} by exact body SHA-256 {draft['body_sha256']}.")
                print("Nothing was sent; mark-sent records the local hand-off after you send it.")
            return 0
        if sub == "mark-sent":
            draft = app.drafts.mark_sent(args.id, args.sha256)
            if args.json:
                _emit_json(draft)
            else:
                print(f"Marked draft #{draft['id']} as sent at {draft['sent_at']}.")
                print("Local hand-off only: no mail transport is connected.")
            return 0
        if sub == "delete":
            removed = app.drafts.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print(f"Deleted draft #{args.id}." if removed else "Draft not found.")
            return 0 if removed else 1
        return 2
    except (DraftError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
