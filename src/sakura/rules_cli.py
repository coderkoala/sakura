"""`sakura rules` and `sakura remind`."""

import sys
from datetime import datetime
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .desk import ask_reminder, finish
from .feeds import _get
from .jobs import JobError, parse_duration_seconds
from .rules import TEMPLATE, check


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("rules", help="when something happens, tell me, note a task or look something up")
    sp.add_argument("what", nargs="?", choices=("list", "check", "log", "template"), default="list", help="check: what each would do now, without doing it; log: what fired or was held, and why")
    _add_json(sp)
    sp.set_defaults(func=_cmd_rules)
    sp = sub.add_parser("remind", help='remind me: sakura remind "call home" at 18:00, in 20m, tomorrow 9:30; without words, what is coming')
    sp.add_argument("text", nargs="?")
    sp.add_argument("time", nargs="*", help="in 20m, at 18:00, tomorrow 9:30, 2027-01-10T08:00")
    sp.add_argument("--every", help="repeat, such as 1d or 2h")
    sp.add_argument("--nag", metavar="TIME", help="ask again after this time, up to five times, until you press Done or say --done")
    sp.add_argument("--phone", action="store_true", help="on the phone too: sakura phone")
    sp.add_argument("--done", metavar="ID", help="it is done, stop asking again")
    sp.add_argument("--ask", metavar="ID", help="show one with its buttons; for the worker")
    sp.add_argument("--drop", metavar="ID", help="cancel one")
    _add_json(sp)
    sp.set_defaults(func=_cmd_remind)


def _cmd_rules(app: SakuraApp, args: Any) -> int:
    config = app.rules
    if args.what == "template":
        print(TEMPLATE, end="")
        return 0
    if config.problem:
        print(f"error: {config.path} is ignored: {config.problem}", file=sys.stderr)
        return 1
    if args.what == "log":
        rows = _get(app.db, "rules.log", [])
        said = [f"{datetime.fromisoformat(each['at']).astimezone():%a %-d %b %H:%M}  {each['rule']}: {each['did']}" + (f" ({each['why']})" if each["why"] else "") + (f"  {each['what']}" if each["what"] else "") for each in rows[-40:]]
        said = said or ["No rule has fired yet."]
    elif not config.rules:
        rows, said = [], [f"There are no rules yet. To start: sakura rules template > {config.path}"]
    elif args.what == "check":
        rows = check(app)
        said = [f"- {each['rule']}: " + (f"does not work: {each['problem']}" if each["problem"] else f"would {each['do']} now: {'; '.join(each['would'])}" if each["would"]
                                       else f"already done: {'; '.join(each['already'])}" if each["already"] else "nothing now") for each in rows]
    else:
        rows = [{"rule": rule.name, "when": rule.when, "set": rule.set, "do": rule.do, "run": rule.run} for rule in config.rules.values()]
        said = [f"- {each['rule']}: when {each['when']}" + "".join(f", {key} {', '.join(value) if isinstance(value, list) else value}" for key, value in sorted(each["set"].items())) + f" -> {each['do']} {each['run']}".rstrip() for each in rows]
        if config.sleep:
            said.append(f"Nothing pops up from {config.sleep[0]} to {config.sleep[1]}, except your reminders.")
    _emit_json(rows) if args.json else print("\n".join(said))
    return 0


def _cmd_remind(app: SakuraApp, args: Any) -> int:
    try:
        if args.drop:
            app.jobs.cancel(args.drop)
            print(f"Cancelled {args.drop}.")
            return 0
        if args.ask:
            ask_reminder(app, args.ask)
            return 0
        if args.done:
            print("Done. It does not ask again." if finish(app, args.done) else "Done.")
            return 0
        if not args.text:
            rows = sorted((each for each in app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder"), key=lambda each: each["due_at"])
            _emit_json(rows) if args.json else print("\n".join(f"- {datetime.fromisoformat(each['due_at']).astimezone():%a %-d %b %H:%M}  {each['payload']['message']}  [{each['id']}]" for each in rows) or "No reminder is set.")
            return 0
        when = " ".join(args.time)
        if not when:
            raise JobError('say when, such as: sakura remind "call home" in 20m')
        if when[0].isdigit() and when[-1] in "smhd" and " " not in when:
            when = f"in {when}"
        job = app.jobs.submit_reminder(args.text, due_at=when, interval_seconds=parse_duration_seconds(args.every) if args.every else None,
                                       nag_seconds=parse_duration_seconds(args.nag) if args.nag else None, phone=args.phone)
    except JobError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _emit_json(job) if args.json else print(f"I'll remind you {datetime.fromisoformat(job['due_at']).astimezone():%A %-d %B at %H:%M}. To cancel: sakura remind --drop {job['id']}")
    return 0
