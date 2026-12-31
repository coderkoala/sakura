"""CLI for the local mail index and triage queue (explicit .eml/manual inputs only)."""

import sys
from pathlib import Path
from typing import Any

from .plural import many
from .post_cli import add_mail_commands
from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .contacts import city_today
from .mail import (
    CATEGORIES,
    MAILBOXES,
    MailError,
    classify_message,
    mail_summary,
    triage_lines,
)


def _body_args(parser: Any) -> None:
    parser.add_argument("--body", help="message body text")
    parser.add_argument("--body-file", help="read body text from FILE ('-' = stdin)")


def _unread_group(parser: Any) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--read", dest="unread", action="store_false", default=None)
    group.add_argument("--unread", dest="unread", action="store_true", default=None)


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("mail", help="local mail index and triage queue from explicit .eml/manual inputs")
    ms = parser.add_subparsers(dest="mail_command")

    sp = ms.add_parser("import", help="import one .eml file or a directory of .eml files")
    sp.add_argument("paths", nargs="+")
    sp.add_argument("--mailbox", choices=MAILBOXES, default="inbox")
    _unread_group(sp)
    _add_json(sp)

    sp = ms.add_parser("add", help="add one message manually to the local index")
    sp.add_argument("--from-email", required=True)
    sp.add_argument("--from-name", default="")
    sp.add_argument("--to", action="append", default=None)
    sp.add_argument("--cc", action="append", default=None)
    sp.add_argument("--subject", default="")
    _body_args(sp)
    sp.add_argument("--received", help="received date-time or YYYY-MM-DD (default now)")
    sp.add_argument("--message-id")
    sp.add_argument("--in-reply-to", default="")
    sp.add_argument("--mailbox", choices=MAILBOXES, default="inbox")
    _unread_group(sp)
    _add_json(sp)

    sp = ms.add_parser("list", help="list indexed messages")
    sp.add_argument("--mailbox", choices=MAILBOXES)
    group = sp.add_mutually_exclusive_group()
    group.add_argument("--read", dest="unread", action="store_false", default=None)
    group.add_argument("--unread", dest="unread", action="store_true", default=None)
    sp.add_argument("--limit", type=int, default=50)
    _add_json(sp)

    sp = ms.add_parser("triage", help="review unread mail grouped into needs-you/waiting/FYI/junk")
    sp.add_argument("--limit", type=int, default=20)
    _add_json(sp)

    sp = ms.add_parser("show", help="show one message")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = ms.add_parser("thread", help="show a thread by message id, thread id or message number")
    sp.add_argument("ref")
    _add_json(sp)

    sp = ms.add_parser("search", help="search subject, senders, recipients and bodies")
    sp.add_argument("--limit", type=int, default=20)
    _add_json(sp)
    sp.add_argument("query", nargs="+")

    sp = ms.add_parser("read", help="mark a message read")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = ms.add_parser("unread", help="mark a message unread")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = ms.add_parser("label", help="set/clear a manual triage category")
    sp.add_argument("id", type=int)
    sp.add_argument("category", choices=(*CATEGORIES, "auto"))
    _add_json(sp)

    sp = ms.add_parser("delete", help="delete one message from the index")
    sp.add_argument("id", type=int)
    _add_json(sp)

    parser.set_defaults(func=_cmd_mail)
    add_mail_commands(ms)


def _read_body(args: Any) -> str:
    if getattr(args, "body", None) is not None and getattr(args, "body_file", None) is not None:
        raise MailError("--body and --body-file are mutually exclusive")
    if getattr(args, "body", None) is not None:
        return args.body
    if getattr(args, "body_file", None) is not None:
        if args.body_file == "-":
            return sys.stdin.read()
        try:
            return Path(args.body_file).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            raise MailError(f"could not read body file {args.body_file}: {exc}") from exc
    if not sys.stdin.isatty():
        return sys.stdin.read()
    return ""


def _summary_line(item: dict[str, Any]) -> str:
    unread = "UNREAD" if item.get("unread") else "read"
    return (
        f"#{item['id']} [{item['category'].upper()}] {item['from']} — "
        f"{item['subject'] or '(no subject)'} — {item['age_days']}d — {item['reason']} ({unread})"
    )


def _print_summary(item: dict[str, Any]) -> None:
    print(_summary_line(item))


def _print_message(app: SakuraApp, message: dict[str, Any]) -> None:
    today = city_today()
    summary = mail_summary(message, today)
    category, reason = classify_message(message)
    print(f"message #{message['id']} ({'unread' if message['unread'] else 'read'}) mailbox={message['mailbox']}")
    print(f"from: {message['from_name']} <{message['from_email']}>" if message["from_name"] else f"from: {message['from_email']}")
    print("to: " + (", ".join(message["to"]) or "(none)"))
    if message["cc"]:
        print("cc: " + ", ".join(message["cc"]))
    print(f"subject: {message['subject'] or '(none)'}")
    print(f"received: {message['received_at']}")
    print(f"message-id: {message['message_id']}")
    print(f"thread-id: {message['thread_id']}")
    print(f"triage: {category.upper()} — {reason}")
    if message.get("manual_category"):
        print(f"manual category: {message['manual_category']}")
    print("--- body ---")
    print(message["body"] or "(empty)")


def _cmd_mail(app: SakuraApp, args) -> int:
    try:
        sub = args.mail_command
        today = city_today()
        if sub == "import":
            if args.mailbox not in MAILBOXES:
                raise MailError(f"mail mailbox must be one of: {', '.join(MAILBOXES)}")
            totals = {"files": 0, "imported": [], "imported_count": 0, "skipped_duplicates": 0}
            for raw in args.paths:
                result = app.mail.import_eml(
                    Path(raw).expanduser(), mailbox=args.mailbox, unread=args.unread
                )
                totals["files"] += result["files"]
                totals["imported"].extend(result["imported"])
                totals["imported_count"] += result["imported_count"]
                totals["skipped_duplicates"] += result["skipped_duplicates"]
            if args.json:
                _emit_json(totals)
            else:
                print(
                    f"Imported {many(totals['imported_count'], 'message')} from {many(totals['files'], 'file')}; "
                    f"skipped {many(totals['skipped_duplicates'], 'duplicate')}."
                )
            return 0
        if sub == "add":
            message = app.mail.add(
                from_email=args.from_email,
                from_name=args.from_name or "",
                to=args.to,
                cc=args.cc,
                subject=args.subject or "",
                body=_read_body(args),
                received_at=args.received,
                message_id=args.message_id,
                in_reply_to=args.in_reply_to or "",
                mailbox=args.mailbox,
                unread=args.unread,
            )
            if args.json:
                _emit_json(message)
            else:
                print(f"Indexed message #{message['id']} in {message['mailbox']}.")
            return 0
        if sub == "list":
            messages = app.mail.list(mailbox=args.mailbox, unread=args.unread, limit=args.limit)
            if args.json:
                _emit_json([mail_summary(item, today) for item in messages])
            else:
                for item in messages:
                    _print_summary(mail_summary(item, today))
                if not messages:
                    print("No messages. To begin: sakura mail import FOLDER_WITH_EML_FILES")
            return 0
        if sub == "triage":
            result = app.executor.execute(
                "mail.triage", {"limit": args.limit}, actor="user", source="cli"
            )
            if args.json:
                _emit_json(result.to_dict())
            else:
                print_proof(provenance_execution(result))
                if result.status == "succeeded" and result.output:
                    for line in triage_lines(result.output):
                        print(line)
                    if result.verification:
                        state = "passed" if result.verification.get("passed") else "failed"
                        print_proof(f"verification: {state} — {result.verification.get('message')}", always=state == "failed")
                elif result.error:
                    print(f"error: {result.error}")
            return 0 if result.status in ("succeeded", "preview") else 1
        if sub == "show":
            _print_message(app, app.mail.get(args.id)) if not args.json else _emit_json(
                {**app.mail.get(args.id), "summary": mail_summary(app.mail.get(args.id), today)}
            )
            return 0
        if sub == "thread":
            thread = app.mail.thread(args.ref, today=today)
            if args.json:
                _emit_json(thread)
            else:
                print(f"thread {thread['thread_id']} — {many(thread['count'], 'message')} — {', '.join(thread['participants']) or 'unknown'}")
                for item in thread["messages"]:
                    print(f"#{item['id']} [{item['category'].upper()}] {item['from']} — {item['subject'] or '(no subject)'} — {item['received_at']}")
                    if item.get("excerpt"):
                        print("   " + item["excerpt"])
            return 0
        if sub == "search":
            query = " ".join(args.query)
            messages = app.mail.search(query, limit=args.limit)
            if args.json:
                _emit_json([mail_summary(item, today) for item in messages])
            else:
                for item in messages:
                    _print_summary(mail_summary(item, today))
                if not messages:
                    print(f"No mail matches {query!r}.")
            return 0
        if sub == "read":
            message = app.mail.mark_read(args.id, unread=False)
            if args.json:
                _emit_json(message)
            else:
                print(f"Marked message #{message['id']} read.")
            return 0
        if sub == "unread":
            message = app.mail.mark_read(args.id, unread=True)
            if args.json:
                _emit_json(message)
            else:
                print(f"Marked message #{message['id']} unread.")
            return 0
        if sub == "label":
            message = app.mail.set_label(args.id, args.category)
            if args.json:
                _emit_json(message)
            else:
                category, reason = classify_message(message)
                print(f"Message #{message['id']} triage: {category.upper()} — {reason}.")
            return 0
        if sub == "delete":
            removed = app.mail.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print(f"Deleted message #{args.id}." if removed else "Message not found.")
            return 0 if removed else 1
        return 2
    except (MailError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
