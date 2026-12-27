"""`sakura records` and `sakura log`: dated records of everyday life."""

import sys
from typing import Any

from .amounts import money
from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .records import AREAS, KINDS, RecordError, also_due, get_kind, line, show_lines, totals


def _pairs(words: list[str]) -> dict[str, Any]:
    out = {}
    for word in words:
        name, sign, value = word.partition("=")
        if not sign:
            raise RecordError(f"{word!r} is not a field. Write it as name=value")
        out[name.strip().lower()] = value
    return out


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("records", help="bills, habits, medicine, check-ups, warranties, decisions and more, with what is due next")
    commands = parser.add_subparsers(dest="records_command")

    sp = commands.add_parser("kinds", help="every kind and its fields")
    _add_json(sp)
    sp = commands.add_parser("due", help="what is late, due or coming up")
    sp.add_argument("--days", type=int, help="look this many days ahead")
    _add_json(sp)
    sp = commands.add_parser("list", help="records, of one kind or all")
    sp.add_argument("kind", nargs="?")
    sp.add_argument("--find", default="", help="words that have to be in it")
    sp.add_argument("--area", choices=AREAS)
    sp.add_argument("--closed", action="store_true", help="the closed ones too")
    _add_json(sp)
    sp = commands.add_parser("show", help="one record with its log")
    sp.add_argument("what", help="title or number")
    _add_json(sp)
    sp = commands.add_parser("add", help="add a record: sakura records add bill Internet amount=1500 currency=NPR --due 2027-01-05")
    sp.add_argument("kind")
    sp.add_argument("title")
    sp.add_argument("fields", nargs="*", metavar="name=value")
    sp.add_argument("--due", help="YYYY-MM-DD, tomorrow, +10d or 'BS 2083-09-16'")
    sp.add_argument("--every", help="how often: 1d, 2w, 6m, 1y")
    _add_json(sp)
    sp = commands.add_parser("edit", help="change a record; name= empties a field")
    sp.add_argument("what", help="title or number")
    sp.add_argument("fields", nargs="*", metavar="name=value")
    sp.add_argument("--title")
    sp.add_argument("--due", help="a new date, from which it counts again")
    sp.add_argument("--every")
    _add_json(sp)
    for name, about in (("close", "put a record away and keep it"), ("reopen", "take a closed record out again"),
                        ("delete", "delete a record and its log for good")):
        sp = commands.add_parser(name, help=about)
        sp.add_argument("id", type=int)
        _add_json(sp)
    sp = commands.add_parser("unlog", help="take back one entry of a log (its number is in `show`)")
    sp.add_argument("entry", type=int)
    _add_json(sp)
    parser.set_defaults(func=_cmd_records)

    log = sub.add_parser("log", help="log that something was done, paid, taken or measured: sakura log internet, sakura log weight 71.2")
    log.add_argument("what", help="the record's title or number")
    log.add_argument("value", nargs="?", help="a number that belongs to it")
    log.add_argument("--on", help="the day, when it was not today")
    log.add_argument("--note", default="")
    _add_json(log)
    log.set_defaults(func=_cmd_log)


def _say(args: Any, item: dict[str, Any], before: str = "") -> int:
    if args.json:
        _emit_json(item)
    else:
        print(before + line(item, city_today()))
    return 0


def _cmd_log(app: SakuraApp, args: Any) -> int:
    try:
        return _say(args, app.records.log(args.what, value=args.value, on=args.on, note=args.note))
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_records(app: SakuraApp, args: Any) -> int:
    store, today, command = app.records, city_today(), getattr(args, "records_command", None)
    try:
        if command == "kinds":
            if args.json:
                _emit_json([{"id": kind.id, "area": kind.area, "about": kind.about, "every": kind.every,
                             "fields": {field.name: field.about for field in kind.fields}} for kind in KINDS.values()])
                return 0
            for area in AREAS:
                print(area)
                for kind in (each for each in KINDS.values() if each.area == area):
                    fields = ", ".join(field.name + ("*" if field.required else "") for field in kind.fields)
                    print(f"  {kind.id:13}{kind.about}" + (f"  [{fields}]" if fields else ""))
            print("* is needed")
            return 0
        if command in (None, "due"):
            days = getattr(args, "days", None)
            if days is not None and not 0 <= days <= 3660:
                raise RecordError("days goes from 0 to 3660")
            items = store.coming(today, days)
            if getattr(args, "json", False):
                _emit_json(items)
            else:
                print("\n".join([*(line(item, today) for item in items), *also_due(app, today, days)]) or "Nothing is due.")
            return 0
        if command == "list":
            items = store.list(args.kind, closed=args.closed, words=args.find, area=args.area, today=today)
            if args.json:
                _emit_json(items)
                return 0
            print("\n".join(line(item, today) for item in items) or ("Nothing to read later. To keep a page: sakura pages save ADDRESS" if args.kind == "reading" else "There is nothing yet. To add something: sakura records add KIND TITLE"))
            if args.kind and get_kind(args.kind).id == "account" and items:
                print("together: " + ", ".join(money(value, currency) for currency, value in totals(items).items()))
            return 0
        if command == "show":
            item = store.find(args.what, today)
            log = store.log_of(item["id"])
            if args.json:
                _emit_json({**item, "log": log})
            else:
                print("\n".join(show_lines(item, log, today)))
            return 0
        if command == "add":
            return _say(args, store.add(args.kind, args.title, fields=_pairs(args.fields), due=args.due, every=args.every))
        if command == "edit":
            fields = _pairs(args.fields)
            if not (fields or args.title is not None or args.due or args.every):
                raise RecordError("say what to change")
            return _say(args, store.edit(store.find(args.what)["id"], title=args.title, fields=fields, due=args.due, every=args.every))
        if command in ("close", "reopen"):
            return _say(args, store.close(args.id, reopen=command == "reopen"))
        if command == "delete":
            return _say(args, store.delete(args.id), "Deleted ")
        return _say(args, store.unlog(args.entry))
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
