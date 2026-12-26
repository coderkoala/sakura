"""The further commands of `sakura mail` and `sakura contacts`."""

import sys
from typing import Any

from .app import SakuraApp
from .calendar import CalendarError
from .commitments import CommitmentError
from .contacts import ContactError, city_today
from .drafts import DraftError
from .focus_cli import _run
from .leave import leave, said, way_out
from .mail import MailError
from .post import (AWAY, Kept, away, away_drafts, from_template, me, merge_contacts, newsletters, notes_to_self, promises, rest, same_people, set_away, signatures,
                   take_signature)
from .records import RecordError
from .cli_common import _add_json, _emit_json
from .webpage import WebError


def _guarded(work: Any) -> Any:
    def run(app: SakuraApp, args: Any) -> int:
        try:
            output, lines = work(app, args)
        except (MailError, RecordError, ContactError, DraftError, CalendarError, CommitmentError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            _emit_json(output)
        else:
            print("\n".join(lines))
        return 0
    return run


def add_mail_commands(commands: Any) -> None:
    def make(name: str, about: str, work: Any, *arguments: tuple[tuple[str, ...], dict[str, Any]]) -> None:
        sp = commands.add_parser(name, help=about)
        for names, options in arguments:
            sp.add_argument(*names, **options)
        _add_json(sp)
        sp.set_defaults(func=work)

    days = (("--days",), {"type": int})
    make("brief", "a thread in brief: decided, not answered, dates, last word", lambda app, args: _run(app, args, "mail.brief", {"thread": args.thread}), (("thread",), {}))
    make("papers", "receipts, bills, tickets and invitations", lambda app, args: _run(app, args, "mail.papers", {"days": args.days}), days)
    make("trouble", "failed deliveries and a full mailbox", lambda app, args: _run(app, args, "mail.trouble", {"days": args.days}), days)
    make("promises", "promises that are not in your list; --take NUMBER adds one", _promises, days, (("--take",), {"type": int, "metavar": "NUMBER"}))
    make("newsletters", "unread automatic mail by sender; --read SENDER marks it as read here", _guarded(_newsletters), (("--read",), {"metavar": "SENDER"}), (("--leave",), {"metavar": "SENDER", "help": "take you off that list, after you said yes"}), (("--yes",), {"action": "store_true"}))
    make("signatures", "what signatures say about your contacts; --take CONTACT writes it down", _guarded(_signatures), (("--take",), {"type": int, "metavar": "CONTACT"}))
    make("rest", "leave a thread out of the queue until a day or an answer", _guarded(_rest), (("thread",), {}), (("until",), {"nargs": "?", "help": "a date, tomorrow, +3d, or off"}))
    make("me", "your own addresses", _guarded(_me), (("address",), {"nargs": "*"}))
    make("notes", "mail to yourself with todo:, remind:, note: goes to the capture inbox", _guarded(_notes))
    make("template", "a draft from a template: sakura mail template Quote --to Priya invoice_no=12", _guarded(_template), (("title",), {}), (("values",), {"nargs": "*", "metavar": "name=value"}),
         (("--to",), {"default": "", "help": "a contact or an address"}), (("--reply",), {"type": int, "metavar": "MAIL"}))
    make("away", "sakura mail away until 2027-01-05, sakura mail away drafts, sakura mail away off", _guarded(_away), (("what",), {"nargs": "?", "choices": ("until", "drafts", "off")}),
         (("day",), {"nargs": "?"}), (("--from",), {"dest": "first"}), (("--kind",), {"choices": tuple(AWAY), "default": "away"}), (("--text",), {"default": ""}))


def add_contact_commands(commands: Any) -> None:
    sp = commands.add_parser("same", help="contacts that may be one person")
    _add_json(sp)
    sp.set_defaults(func=_guarded(_same))
    sp = commands.add_parser("merge", help="put the second contact into the first and delete it")
    sp.add_argument("keep", type=int)
    sp.add_argument("other", type=int)
    sp.add_argument("--yes", action="store_true")
    _add_json(sp)
    sp.set_defaults(func=_guarded(_merge))


def _promises(app: SakuraApp, args: Any) -> int:
    if args.take is None:
        return _run(app, args, "mail.promises", {"days": args.days})

    def take(app: SakuraApp, args: Any) -> Any:
        items = promises(app, args.days or 30, city_today())
        if not 1 <= args.take <= len(items):
            raise MailError(f"choose a number from 1 to {len(items)}, in the order they are shown" if items else "there is no promise to take")
        each = items[args.take - 1]
        made = app.commitments.add(each["task"], due_date=each["due_date"], due_text=each["due_text"], text=each["text"], direction=each["direction"], source=each["source"])
        return made, [f"#{made['id']} {made['task']}" + (f", by {made['due_date']}" if made["due_date"] else "")]
    return _guarded(take)(app, args)


def _newsletters(app: SakuraApp, args: Any) -> Any:
    if args.leave:
        way = way_out(app, args.leave)
        if way["how"] != "page" and not args.yes:
            print(f"{said(way)} Go on? [y/N] ", end="", file=sys.stderr, flush=True)
            if sys.stdin.readline().strip().lower() not in ("y", "yes"):
                raise MailError("nothing was sent")
        try:
            done = leave(app, way)
        except WebError as exc:
            raise MailError(str(exc)) from exc
        return {"from": way["from"], "how": way["how"], "said": done}, [done]
    rows = newsletters(app)
    if args.read:
        row = next((each for each in rows if each["from"].lower() == args.read.lower()), None)
        if row is None:
            raise MailError(f"there is no unread automatic mail from {args.read}")
        for number in row["ids"]:
            app.mail.mark_read(number)
        return row, [f"{row['unread']} from {row['from']} marked as read, in this index only."]
    return rows, [f"- {each['from']}: {each['unread']} unread" + (", none ever read" if each["never_read"] else "") + f". Last: {each['last']}" for each in rows] or ["No automatic mail is unread."]


def _signatures(app: SakuraApp, args: Any) -> Any:
    if args.take is not None:
        contact = take_signature(app, args.take)
        return contact, [f"{contact['name']} is up to date."]
    rows = signatures(app)
    return rows, [f"- contact #{each['contact']} {each['name']}: " + ", ".join(f"{key} {value}" for key, value in each["new"].items()) + f"  [mail #{each['mail']}]" for each in rows] or ["Signatures say nothing new."]


def _rest(app: SakuraApp, args: Any) -> Any:
    done = rest(app, args.thread, None if args.until == "off" else args.until or "tomorrow", city_today())
    return done, [f"{done['subject']}: " + (f"out of the queue until {done['until']} or an answer" if done["until"] else "back in the queue")]


def _me(app: SakuraApp, args: Any) -> Any:
    if args.address:
        if bad := [each for each in args.address if each.count("@") != 1]:
            raise MailError(f"{bad[0]} is not a mail address")
        Kept(app.db).set("me", sorted({each.lower() for each in args.address}))
    mine = sorted(me(app))
    return mine, mine or ["No address is known as yours yet."]


def _notes(app: SakuraApp, args: Any) -> Any:
    made = notes_to_self(app)
    return made, [f"- {each['text']}" for each in made] or ["No new note to yourself."]


def _template(app: SakuraApp, args: Any) -> Any:
    values = {}
    for each in args.values:
        name, sign, value = each.partition("=")
        if not sign:
            raise MailError(f"{each!r} is not name=value")
        values[name] = value
    draft = from_template(app, args.title, values, to=args.to, reply_to=args.reply)
    return draft, [f"Draft #{draft['id']} to {', '.join(draft['to']) or 'nobody yet'}. To look at it: sakura drafts show {draft['id']}"]


def _away(app: SakuraApp, args: Any) -> Any:
    today = city_today()
    if args.what == "until":
        if not args.day:
            raise MailError("say until when: sakura mail away until 2027-01-05")
        set_away(app, args.day, kind=args.kind, text=args.text, first=args.first, today=today)
    elif args.what == "off":
        set_away(app, None, today=today)
    elif args.what == "drafts":
        done = away_drafts(app, today)
        return done, [f"{len(done['drafts'])} drafts wait for you: sakura drafts list", *(f"- none for {each['from']}: {each['why']}" for each in done["left_out"])]
    kept = Kept(app.db).get("away", None)
    state = "now" if away(app, today) else "not now"
    return kept, [f"Away from {kept['from']} to {kept['until']} ({state}). Drafts are made by: sakura mail away drafts"] if kept else ["You are not marked as away."]


def _same(app: SakuraApp, args: Any) -> Any:
    rows = same_people(app)
    return rows, [f"- #{each['ids'][0]} {each['names'][0]} and #{each['ids'][1]} {each['names'][1]}: {each['why']}. To put them together: sakura contacts merge {each['ids'][0]} {each['ids'][1]}" for each in rows] or ["No two contacts look like one person."]


def _merge(app: SakuraApp, args: Any) -> Any:
    keep, other = app.contacts.get(args.keep), app.contacts.get(args.other)
    if not args.yes:
        if not sys.stdin.isatty():
            raise MailError(f"this deletes #{other['id']} {other['name']} after its details went to #{keep['id']} {keep['name']}. Add --yes to do it")
        if input(f"Put #{other['id']} {other['name']} into #{keep['id']} {keep['name']} and delete the second card? [y/N] ").strip().lower() not in ("y", "yes"):
            raise MailError("nothing was changed")
    merged = merge_contacts(app, args.keep, args.other)
    return merged, [f"#{merged['id']} {merged['name']} has it all now."]
