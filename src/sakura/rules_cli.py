"""`sakura rules` and `sakura remind`."""

import contextlib
import sys
import threading
from datetime import datetime
from typing import Any

from .app import SakuraApp
from .capabilities import off_limits
from .cli_common import _add_json, _emit_json
from .desk import ask_reminder, finish
from .ears import read_out
from .feeds import _get
from .jobs import JobError, parse_duration_seconds
from .privacy import redact_secrets
from .rules import TEMPLATE, check
from .selfhealth import timer_is_off
from .talk import locked, pieces, portion, spoken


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
    sp.add_argument("--read", metavar="NUMBERS", help="read notifications out; for the worker")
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


def _at(job: dict[str, Any]) -> str:
    return f"{datetime.fromisoformat(job['due_at']).astimezone():%a %-d %b %H:%M}"


def _reminders(app: SakuraApp) -> list[dict[str, Any]]:
    return sorted((each for each in app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder"), key=lambda each: each["due_at"])


def _code(job: dict[str, Any], among: list[dict[str, Any]]) -> str:
    """The start of its id, as long as no other has the same. A place in the list would change with every one that goes."""
    own = job["id"].removeprefix("job_")
    others = [each["id"].removeprefix("job_") for each in among if each["id"] != job["id"]]
    return next((own[:length] for length in range(4, len(own)) if not any(each.startswith(own[:length]) for each in others)), own)


def _which_reminder(app: SakuraApp, said: str) -> dict[str, Any]:
    """By its id or the start of it, else by its words. Never a guess between two."""
    rows, wanted = _reminders(app), said.strip().casefold()
    if not wanted:
        raise JobError("say which reminder: its words or its code")
    by_code = [each for each in rows if each["id"] == wanted or len(wanted) >= 4 and each["id"].removeprefix("job_").startswith(wanted.removeprefix("job_"))]
    same = [each for each in rows if each["payload"]["message"].casefold() == wanted]
    found = by_code or same or [each for each in rows if wanted in each["payload"]["message"].casefold()]
    if len(found) == 1:
        return found[0]
    if found:
        raise JobError("more than one fits: " + "; ".join(f"{each['payload']['message']}, {_at(each)} [{_code(each, rows)}]" for each in found[:6]))
    if wanted.startswith("job_"):
        return app.jobs.get(wanted)  # one that is paused or about to run
    raise JobError(f"no reminder is set that fits {said!r}. All of them: sakura remind")


def _aloud(config: Any, message: str) -> None:
    """The reminder as speech, beside its pop-up. What is private is not said to the room."""
    with contextlib.suppress(Exception):  # the pop-up is there in any case
        read_out(config, "Something private is due. It is on the screen." if off_limits(message) or redact_secrets(message)[1] else f"Reminder: {message}")


def _read_notes(app: SakuraApp, numbers: str) -> None:
    """What was looked up for this hour, as speech. It is about the owner's day, so not while the screen is locked."""
    if app.config.voice_reminders != "on" or locked():
        return
    wanted = [int(each) for each in numbers.split(",") if each.isdecimal()]
    there = {each["id"]: each for each in app.jobs.notifications(500)}
    parts: list[str] = []
    for each in (there[number] for number in wanted if number in there):
        now, later = portion(pieces(spoken(each["body"])))
        about = each["title"].removeprefix("Sakura: ").replace("-", " ").strip().capitalize()  # the name of the rule: "Your tasks"
        parts += ["Something private is on the screen."] if off_limits(each["line"]) else [f"{about}:", *now, *(["The rest is on the screen."] if later else [])]
    if parts:
        with contextlib.suppress(Exception):
            read_out(app.config, " ".join(parts))


def _cmd_remind(app: SakuraApp, args: Any) -> int:
    try:
        if args.drop:
            job = _which_reminder(app, args.drop)
            app.jobs.cancel(job["id"])
            print(f"Cancelled: {job['payload']['message']}, {_at(job)}.")
            return 0
        if args.read:
            _read_notes(app, args.read)
            return 0
        if args.ask:
            job = app.jobs.get(args.ask)
            if app.config.voice_reminders == "on" and job["kind"] == "reminder":
                threading.Thread(target=_aloud, args=(app.config, str(job["payload"]["message"])), daemon=True).start()
            ask_reminder(app, args.ask)
            return 0
        if args.done:
            print("Done. It does not ask again." if finish(app, args.done) else "Done.")
            return 0
        if not args.text:
            rows = _reminders(app)
            _emit_json(rows) if args.json else print("\n".join([*(f"- {_at(each)}  {each['payload']['message']}  [{_code(each, rows)}]" for each in rows), 'To cancel one: sakura remind --drop "WORDS OR CODE"']) if rows else 'No reminder is set. To set one: sakura remind "call home" at 18:00')
            return 0
        when = " ".join(args.time)
        if not when and not args.json and sys.stdin.isatty() and sys.stdout.isatty():
            try:
                when = input("When? (in 20m, 18:00, tomorrow 9:30) ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
        if not when:
            raise JobError('say when, such as: sakura remind "call home" in 20m')
        if when[0].isdigit() and when[-1] in "smhd" and " " not in when:
            when = f"in {when}"
        job = app.jobs.submit_reminder(args.text, due_at=when, interval_seconds=parse_duration_seconds(args.every) if args.every else None,
                                       nag_seconds=parse_duration_seconds(args.nag) if args.nag else None, phone=args.phone)
    except JobError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _emit_json(job) if args.json else print(f"I'll remind you {datetime.fromisoformat(job['due_at']).astimezone():%A %-d %B at %H:%M}. To cancel: sakura remind --drop {_code(job, _reminders(app))}", flush=True)
    if not args.json and (why := timer_is_off(app)):
        print(f"But it cannot come yet: {why}", file=sys.stderr)
    return 0
