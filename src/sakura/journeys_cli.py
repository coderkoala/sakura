"""`sakura trip`, `sakura missed`, `sakura invoices`, `sakura sick` and `sakura prompt`."""

import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .drafts import DraftError
from .focus import State
from .focus_cli import _run
from .journeys import remind_client, sick, trip_sheet, well
from .mail import MailError
from .privacy import write_private_text
from .records import RecordError


def add_parser(sub: Any) -> None:
    def make(name: str, about: str, work: Any, *arguments: tuple[str, dict[str, Any]]) -> None:
        sp = sub.add_parser(name, help=about)
        for argument, options in arguments:
            sp.add_argument(argument, **options)
        _add_json(sp)
        sp.set_defaults(func=work)

    make("trip", "all about the next trip, or a named one; `all` lists where you have been",
         lambda app, args: _cmd_sheet(app, args) if args.sheet else _run(app, args, "history.trips", {}) if args.trip == "all" else _run(app, args, "history.trip", {"trip": args.trip}), ("trip", {"nargs": "?"}), ("--sheet", {"metavar": "FILE", "help": "write a page to print or to give to somebody"}))
    make("missed", "what came in and fell due while you were away", lambda app, args: _run(app, args, "brief.missed", {"since": args.since}), ("since", {"nargs": "?", "help": "a day, else the start of the last trip"}))
    make("year", "a tax year in sums: 2082/83, 2026", lambda app, args: _run(app, args, "money.year", {"year": args.year}), ("year", {"nargs": "?"}))
    make("invoices", "unpaid invoices; --remind NUMBER writes a draft", _cmd_invoices, ("--remind", {"metavar": "NUMBER"}))
    make("sick", "ill today, or until a day: away drafts, quiet, what to move; `off` when you are well", _cmd_sick, ("until", {"nargs": "?"}), ("--move", {"action": "store_true", "help": "put tasks that fall due while you are ill on the day after"}))
    make("prompt", "a few words for the shell prompt: the timer, or an event within the hour", _cmd_prompt)


def _cmd_sheet(app: SakuraApp, args: Any) -> int:
    try:
        text = trip_sheet(app.executor.context(), args.trip, city_today())
        target = Path(args.sheet).expanduser().absolute()
        if target.exists():
            raise RecordError(f"{target} is there already")
        write_private_text(target, text)
    except (RecordError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _emit_json({"file": str(target)}) if args.json else print(f"Written to {target}. It holds no spending and no booking numbers from mail; read it before you give it away.")
    return 0


def _cmd_invoices(app: SakuraApp, args: Any) -> int:
    if not args.remind:
        return _run(app, args, "money.invoices", {})
    try:
        draft = remind_client(app, args.remind, city_today())
    except (RecordError, DraftError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _emit_json(draft) if args.json else print(f"Draft #{draft['id']} to {', '.join(draft['to']) or 'nobody yet'}. To look at it: sakura drafts show {draft['id']}")
    return 0


def put_off_while_ill(app: SakuraApp, until: str, today: Any, *, move: bool) -> list[str]:
    """Only tasks: a bill or a paper stays due however ill somebody is."""
    due = [each for each in app.records.list("task", today=today) if each["next_due"] and today.isoformat() <= each["next_due"] <= until]
    for each in due if move else []:
        app.records.edit(each["id"], due=(date.fromisoformat(until) + timedelta(days=1)).isoformat(), today=today)
    return [each["title"] for each in due]


def _cmd_sick(app: SakuraApp, args: Any) -> int:
    today = city_today()
    if args.until == "off":
        well(app, today)
        _emit_json({"until": None}) if args.json else print("Good that you are back. No away drafts any more, and pop-ups are on.")
        return 0
    try:
        done = sick(app, args.until, today)
    except (MailError, RecordError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    done["tasks"] = put_off_while_ill(app, done["until"], today, move=args.move)
    if args.json:
        _emit_json(done)
        return 0
    if done["tasks"]:
        print(f"{'Moved to the day after' if args.move else 'Due while you are ill, to move them: sakura sick --move'}: {', '.join(done['tasks'])}")
    print(f"Get well. Nothing pops up today. Until {done['until']} `sakura mail away drafts` answers people who write, as drafts.")
    if done["events"]:
        print("\n".join(["In your calendar, to move or cancel:", *(f"- {datetime.fromisoformat(each['at']):%a %-d %b %H:%M}  {each['what']}" for each in done["events"])]))
    return 0


def _cmd_prompt(app: SakuraApp, args: Any) -> int:
    """Nothing to say is an empty line, and no error may break a prompt."""
    now, said = datetime.now(timezone.utc), ""
    try:
        if timer := State(app.db).get("timer"):
            said = f"{timer['title'][:30]} {int((now - datetime.fromisoformat(timer['started_at'])).total_seconds() // 60)}m"
        else:
            soon = sorted((datetime.fromisoformat(each["start"]), each.get("summary", "")) for each in app.calendar.read_events() if now <= datetime.fromisoformat(each["start"]) <= now + timedelta(hours=1))
            said = f"{soon[0][1][:30]} in {int((soon[0][0] - now).total_seconds() // 60)}m" if soon else ""
    except (ValueError, KeyError, OSError):
        said = ""
    _emit_json({"text": said}) if args.json else print(said)
    return 0
