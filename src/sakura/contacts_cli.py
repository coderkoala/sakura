"""CLI for the local contacts store: add, list, search, show, edit, due, delete."""

import sys
from datetime import date, timedelta
from typing import Any

from .plural import many
from .post_cli import add_contact_commands
from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import ContactError, city_today, format_card, summary_line, summary_of

CLEAR_FIELDS = (
    "aliases", "emails", "phones", "org", "role", "how_met", "notes", "timezone",
    "language", "reply_latency_hours", "last_contacted", "birthday", "cadence_weeks",
    "tags", "vip",
)
CLEAR_ALIASES = {
    "alias": "aliases",
    "email": "emails",
    "phone": "phones",
    "tags": "tags",
    "reply-latency": "reply_latency_hours",
    "last-contacted": "last_contacted",
    "how-met": "how_met",
}


def _add_contact_fields(parser: Any, *, editing: bool = False) -> None:
    if editing:
        parser.add_argument("ref", help="contact id, name, alias, email or phone")
        parser.add_argument("--name")
    else:
        parser.add_argument("name")
    parser.add_argument("--alias", action="append", default=None, help="also known as (repeatable)")
    parser.add_argument("--email", action="append", default=None, help="email address (repeatable)")
    parser.add_argument("--phone", action="append", default=None, help="phone number (repeatable)")
    parser.add_argument("--org", help="organisation or company")
    parser.add_argument("--role", help="role or job title")
    parser.add_argument("--how-met", help="how you know each other")
    parser.add_argument("--notes", help="private notes: things to remember")
    parser.add_argument("--timezone", help="IANA time zone such as Asia/Kathmandu")
    parser.add_argument("--language", help="preferred language(s)")
    parser.add_argument("--reply-latency-hours", type=int, help="typical reply latency in hours")
    parser.add_argument("--last-contacted", help="date last spoke as YYYY-MM-DD, today or yesterday")
    parser.add_argument("--birthday", help="birthday as MM-DD")
    parser.add_argument("--cadence-weeks", type=int, help="stay-in-touch cadence in weeks (0 = off)")
    parser.add_argument("--tag", action="append", default=None, help="tag (repeatable)")
    if editing:
        vip = parser.add_mutually_exclusive_group()
        vip.add_argument("--vip", dest="vip", action="store_true", default=None)
        vip.add_argument("--no-vip", dest="vip", action="store_false", default=None)
        parser.add_argument(
            "--clear",
            action="append",
            choices=tuple(sorted({*CLEAR_FIELDS, *CLEAR_ALIASES})),
            default=None,
            help="clear a field (can repeat)",
        )
    else:
        parser.add_argument("--vip", action="store_true", default=False)


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("contacts", help="local people: contact cards, notes and reach-out cadence")
    cs = parser.add_subparsers(dest="contacts_command")

    sp = cs.add_parser("add", help="add a contact")
    _add_contact_fields(sp)
    _add_json(sp)

    sp = cs.add_parser("list", help="list all contacts")
    sp.add_argument("--limit", type=int, default=1000)
    _add_json(sp)

    sp = cs.add_parser("search", help="search contacts by name, email, organisation or note")
    sp.add_argument("--limit", type=int, default=10)
    _add_json(sp)
    sp.add_argument("query", nargs="+")

    sp = cs.add_parser("show", help="show one contact card")
    sp.add_argument("ref", help="contact id, name, alias, email or phone")
    _add_json(sp)

    sp = cs.add_parser("edit", help="edit a contact; --email/--phone/--alias/--tag replace that list")
    _add_contact_fields(sp, editing=True)
    _add_json(sp)

    sp = cs.add_parser("due", help="list contacts whose reach-out cadence is due")
    sp.add_argument("--within-days", type=int, default=0)
    _add_json(sp)

    sp = cs.add_parser("delete", help="delete a contact")
    sp.add_argument("ref", help="contact id, name, alias, email or phone")
    _add_json(sp)

    parser.set_defaults(func=_cmd_contacts)
    add_contact_commands(cs)


def _day(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = raw.strip().lower()
    if text in ("today", "now"):
        return date.today().isoformat()
    if text == "yesterday":
        return (date.today() - timedelta(days=1)).isoformat()
    return raw.strip()


def _cmd_contacts(app: SakuraApp, args) -> int:
    try:
        sub = args.contacts_command
        if sub == "add":
            contact = app.contacts.add(
                args.name,
                aliases=args.alias,
                emails=args.email,
                phones=args.phone,
                org=args.org or "",
                role=args.role or "",
                how_met=args.how_met or "",
                notes=args.notes or "",
                timezone=args.timezone or "",
                language=args.language or "",
                reply_latency_hours=args.reply_latency_hours,
                last_contacted=_day(args.last_contacted),
                birthday=args.birthday,
                cadence_weeks=args.cadence_weeks or 0,
                tags=args.tag,
                vip=bool(args.vip),
            )
            if args.json:
                _emit_json(contact)
            else:
                print(f"Added contact #{contact['id']}: {contact['name']}.")
            return 0
        if sub == "list":
            contacts = app.contacts.list(limit=args.limit)
            if args.json:
                _emit_json(contacts)
            else:
                today = city_today()
                for contact in contacts:
                    print(summary_line(summary_of(contact, today)))
                if not contacts:
                    print("No contacts. To begin: sakura contacts add \"Priya Sharma\" --email priya@example.com")
            return 0
        if sub == "search":
            query = " ".join(args.query)
            results = app.contacts.search(query, limit=args.limit)
            if args.json:
                _emit_json(results)
            else:
                today = city_today()
                for contact in results:
                    print(summary_line(summary_of(contact, today)))
                if not results:
                    print(f"No contacts match {query!r}.")
            return 0
        if sub == "show":
            contact = app.contacts.card(args.ref)
            if args.json:
                _emit_json(contact)
            else:
                print("\n".join(format_card(contact)))
            return 0
        if sub == "edit":
            changes: dict[str, Any] = {}
            for field in (
                "name", "aliases", "emails", "phones", "org", "role", "how_met", "notes",
                "timezone", "language", "reply_latency_hours", "birthday", "cadence_weeks",
                "tags", "vip",
            ):
                value = getattr(args, field, None)
                if value is not None:
                    changes[field] = value
            if args.alias is not None:
                changes["aliases"] = args.alias
            if args.email is not None:
                changes["emails"] = args.email
            if args.phone is not None:
                changes["phones"] = args.phone
            if args.tag is not None:
                changes["tags"] = args.tag
            if args.last_contacted is not None:
                changes["last_contacted"] = _day(args.last_contacted)
            for name in args.clear or []:
                field = CLEAR_ALIASES.get(name, name)
                changes[field] = None
            if not changes:
                raise ContactError("no changes given (pass fields or --clear FIELD)")
            current = app.contacts.resolve(args.ref)
            contact = app.contacts.edit(current["id"], **changes)
            if args.json:
                _emit_json(contact)
            else:
                print(f"Updated contact #{contact['id']}: {contact['name']}.")
            return 0
        if sub == "due":
            contacts = app.contacts.due(within_days=args.within_days)
            if args.json:
                _emit_json(contacts)
            else:
                for contact in contacts:
                    overdue = contact.get("reach_out_overdue_days")
                    if overdue is not None and overdue > 0:
                        when = f"due {contact['reach_out_due']} ({many(overdue, 'day')} overdue)"
                    elif overdue == 0:
                        when = f"due today ({contact['reach_out_due']})"
                    else:
                        when = f"due {contact.get('reach_out_due')}"
                    print(f"{summary_line(contact)} — {when}")
                if not contacts:
                    print("No contacts are due for a reach-out.")
            return 0
        if sub == "delete":
            current = app.contacts.resolve(args.ref)
            removed = app.contacts.delete(current["id"])
            if args.json:
                _emit_json({"deleted": removed, "id": current["id"], "name": current["name"]})
            else:
                print(f"Deleted contact #{current['id']}: {current['name']}." if removed else "Contact not found.")
            return 0 if removed else 1
        return 2
    except (ContactError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
