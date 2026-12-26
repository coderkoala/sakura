"""`sakura every`, `sakura sites` and `sakura nudges`."""

import sys
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .hints import every, keep_rules, nudges, sites
from .records import RecordError


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("every", help="a routine from words: sakura every friday 17:00 'what is due' 'call home' --yes")
    sp.add_argument("days", help="day, weekday, workday (Sunday to Friday), weekend, or names: 'monday and friday'")
    sp.add_argument("at", help="such as 17:00")
    sp.add_argument("wants", nargs="+", help="questions that Sakura can answer, or something to be reminded of")
    sp.add_argument("--yes", action="store_true", help="put them into rules.toml")
    _add_json(sp)
    sp.set_defaults(func=_cmd_every)
    sp = sub.add_parser("sites", help="when the certificates and domains of your sites end; asks each site that you named")
    _add_json(sp)
    sp.set_defaults(func=_cmd_sites)
    sp = sub.add_parser("nudges", help="reminders before a trip: papers, packing, check-in, when to leave; --yes sets them")
    sp.add_argument("trip", nargs="?")
    sp.add_argument("--hours", type=float, default=3.0, help="how long before a flight, bus or train to leave, else 3")
    sp.add_argument("--yes", action="store_true")
    _add_json(sp)
    sp.set_defaults(func=_cmd_nudges)


def _cmd_every(app: SakuraApp, args: Any) -> int:
    try:
        made = every(app, args.days, args.at, args.wants)
        kept = keep_rules(app, made["text"]) if args.yes else None
    except (RecordError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json({**made, "kept": kept})
        return 0
    print(f"{', '.join(made['days'])} at {made['at']}:")
    print("\n".join(f"- {each['want']}: " + (f"shows the answer of {each['run']}" if each["run"] else "a reminder; I cannot look that up by myself") for each in made["rules"]))
    print(f"They are in {kept}. To try them: sakura rules check" if kept else f"\n{made['text']}\nTo put this into your rules: --yes")
    return 0


def _cmd_sites(app: SakuraApp, args: Any) -> int:
    rows = sites(app, city_today())
    if args.json:
        _emit_json(rows)
    else:
        print("\n".join(f"- {each['host']}: " + (each["problem"] or f"the certificate ends on {each['ends']}, in {each['days']} days") + (f"; the domain is paid until {each['domain']}" if each["domain"] else "") for each in rows)
              or "No site is named. To name one: sakura records add site example.org domain_until=2027-05-01")
    return int(any(each["problem"] or each["days"] < 14 for each in rows))


def _cmd_nudges(app: SakuraApp, args: Any) -> int:
    try:
        if not 0 < args.hours <= 48:
            raise RecordError("--hours is up to 48")
        found = nudges(app, args.trip, city_today(), hours=args.hours, yes=args.yes)
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json(found)
        return 0
    words = {"past": " (over)", "known": " (set already)", "new": ""}
    print("\n".join([f"{found['trip']}:", *(f"- {each['at'][:16].replace('T', ' ')}  {each['text']}{words[each['state']]}" for each in found["reminders"])]))
    new = sum(each["state"] == "new" for each in found["reminders"])
    print(f"{new} reminders are set." if args.yes else f"To set the {new} new ones: --yes")
    return 0
