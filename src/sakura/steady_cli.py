"""`sakura mute`, `sakura trial`, `sakura evidence`, `sakura buddy` and `sakura retire`."""

import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .amounts import lines as amount_lines
from .amounts import ways
from .app import SakuraApp
from .calendar import CalendarError
from .checkups import _human_bytes
from .cli_common import _add_json, _emit_json
from .closing import birthday_letter, birthday_lines, birthdays, deploy_lines, deploys, month_lines, month_review, slots
from .contacts import ContactError, city_today
from .drafts import DraftError
from .dues import deadline_lines, deadlines, last_time, last_time_lines
from .feeds import _get
from .goals import GoalError
from .jobs import JobError, parse_duration_seconds
from .limits import change, limits_path, load, seal, sealed, unseal
from .records import RecordError, parse_day
from .steady import TRIAL, TRIED, evidence, mute, muted, rate, retire, trial, unmute, verdicts


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("mute", help="never show messages with these words again: sakura mute 'disk is' [--days 30]; without words: what is muted")
    sp.add_argument("words", nargs="*")
    sp.add_argument("--days", type=int, help="only for so long")
    sp.add_argument("--off", action="store_true", help="show them again")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_mute))
    sp = sub.add_parser("trial", help="let your rules only say what they would do for some days, and rate it")
    sp.add_argument("what", nargs="?", choices=("show", "on", "off", "good", "bad"), default="show")
    sp.add_argument("numbers", nargs="*", type=int, help="with on: for how many days, else 7; with good and bad: which")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_trial))
    sp = sub.add_parser("evidence", help="what you did for your goals lately, from what is written down anyway")
    sp.add_argument("goal", nargs="?", type=int)
    sp.add_argument("--days", type=int, default=7)
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_evidence))
    sp = sub.add_parser("buddy", help="be asked about one goal again and again: sakura buddy 3 --every 7d")
    sp.add_argument("goal", type=int)
    sp.add_argument("--every", default="7d")
    sp.add_argument("--off", action="store_true")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_buddy))
    sp = sub.add_parser("deadlines", help="everything with a deadline in one dated list, also days read in mail, notes and documents")
    sp.add_argument("--days", type=int, default=30)
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_deadlines))
    sp = sub.add_parser("lasttime", help="how you did something the last time: sakura lasttime deploy the website")
    sp.add_argument("what", nargs="+")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_lasttime))
    sp = sub.add_parser("lakh", help="an amount in lakh and crore, in words and in Nepali numerals: sakura lakh 1234567")
    sp.add_argument("amount", nargs="+")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_lakh))
    sp = sub.add_parser("never", help="what Sakura may never open, index, send or show: a path or words; without: the list")
    sp.add_argument("what", nargs="*")
    sp.add_argument("--off", action="store_true", help="take it off the list")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_never))
    sp = sub.add_parser("seal", help="keep a note only encrypted: sakura seal TITLE, then type it; without a title: the list")
    sp.add_argument("title", nargs="*")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_seal))
    sp = sub.add_parser("unseal", help="read a sealed note; age asks for the passphrase of your key")
    sp.add_argument("number")
    sp.add_argument("--identity", default="", help="another age key file")
    sp.set_defaults(func=_cmd_unseal)
    sp = sub.add_parser("slot", help="free time for a task before a day: sakura slot 45 tax form --by friday; --take 1 puts it into the calendar")
    sp.add_argument("minutes", type=int)
    sp.add_argument("what", nargs="+")
    sp.add_argument("--by", default="+7d")
    sp.add_argument("--take", type=int, metavar="NUMBER")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_slot))
    sp = sub.add_parser("birthdays", help="whose birthday is near; --letter NAME puts a draft into the outbox")
    sp.add_argument("--days", type=int, default=30)
    sp.add_argument("--letter", metavar="NAME")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_birthdays))
    sp = sub.add_parser("month", help="a month in money next to the one before: sakura month 2026-11, else the last one")
    sp.add_argument("month", nargs="?")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_month))
    sp = sub.add_parser("deploys", help="what was changed on other computers, and when")
    sp.add_argument("host", nargs="?", default="")
    sp.add_argument("--days", type=int, default=30)
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_deploys))
    sp = sub.add_parser("retire", help="files that nobody changed for years, to the trash; shows them first, and undo brings them back")
    sp.add_argument("folder")
    sp.add_argument("--years", type=int, default=7)
    sp.add_argument("--yes", action="store_true")
    _add_json(sp)
    sp.set_defaults(func=_safely(_cmd_retire))


def _safely(work: Any) -> Any:
    def run(app: SakuraApp, args: Any) -> int:
        try:
            output, lines = work(app, args)
        except (RecordError, GoalError, JobError, ContactError, CalendarError, DraftError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        _emit_json(output) if args.json else print("\n".join(lines))
        return 0

    return run


def _cmd_mute(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    words = " ".join(args.words)
    if words and args.off:
        unmute(app.db, words)
        return {"words": words}, [f"Messages with {words!r} are shown again."]
    if words:
        made = mute(app.db, words, args.days)
        return made, [f"Messages with {made['words']!r} are not shown" + (f" until {made['until'][:10]}" if made["until"] else "") + ". They stay in sakura jobs notifications."]
    rows = muted(app.db)
    return rows, [f"- {each['words']}" + (f", until {each['until'][:10]}" if each["until"] else "") for each in rows] or ["Nothing is muted."]


def _cmd_trial(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    if args.what == "on":
        made = trial(app.db, args.numbers[0] if args.numbers else 7)
        return made, [f"Until {made['until'][:10]} your rules only note what they would do, and after that until you say: sakura trial off"]
    if args.what == "off":
        trial(app.db, None)
        return None, ["Your rules act again."]
    if args.what in ("good", "bad"):
        if not args.numbers:
            raise RecordError("say which numbers")
        count = rate(app.db, args.numbers, args.what == "good")
        return {"rated": count}, [f"{count} rated as {args.what}."]
    rows, sums, now = _get(app.db, TRIED, []), verdicts(app.db), _get(app.db, TRIAL, None)
    lines = [f"#{each['id']} {datetime.fromisoformat(each['at']).astimezone():%a %H:%M}  {each['rule']} would {each['do']}: {each['what']}" + {None: "", True: "  (good)", False: "  (bad)"}[each["good"]] for each in rows[-30:]]
    lines += [f"{each['rule']}: {each['times']} times, {each['good']} good, {each['bad']} bad. {each['idea'].capitalize()}" for each in sums]
    return {"trial": now, "rows": rows, "rules": sums}, lines or ["The trial runs, and no rule has fired yet." if now else "No trial runs. To start one: sakura trial on 7"]


def _cmd_evidence(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    today, ctx = city_today(), app.executor.context()
    goals = [app.goals.get(args.goal)] if args.goal else [each for each in app.goals.export_data() if each["status"] == "active"]
    found = [evidence(ctx, each, today, max(1, min(args.days, 366))) for each in goals]
    lines = []
    for each in found:
        lines.append(f"#{each['id']} {each['goal']}, {each['progress']}%: " + (f"{each['minutes']} minutes worked, " if each["minutes"] else "") + (f"{len(each['items'])} things since {each['from']}" if each["items"] else f"nothing since {each['from']}"))
        lines += [f"  - {item['day']} {item['text']}" for item in each["items"][:8]]
        lines += [f"  To write down how it stands: sakura goals update {each['id']} --progress N --note '...'"] if not each["updates"] else []
    return found, lines or ["There is no goal. To set one: sakura goals add"]


def _cmd_buddy(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    goal = app.goals.get(args.goal)
    end = f"sakura evidence {goal['id']}"
    old = [each for each in app.jobs.list("scheduled") if each["kind"] == "reminder" and str(each["payload"].get("message", "")).endswith(end)]
    for each in old:
        app.jobs.cancel(each["id"])
    if args.off:
        return {"ended": len(old)}, [f"I do not ask about {goal['title']} any more." if old else "I was not asking about it."]
    seconds = parse_duration_seconds(args.every)
    if seconds < 86400:
        raise RecordError("once a day is the most")
    first = datetime.now(timezone.utc) + timedelta(seconds=seconds)
    job = app.jobs.submit_reminder(f"{goal['title']}: what did you do for it, and what is the next small step? {end}", due_at=first.isoformat(timespec="seconds"), interval_seconds=seconds)
    return {"job": job["id"], "first": first.isoformat()}, [f"I ask about {goal['title']} every {args.every}, first on {first.astimezone():%A %-d %B at %H:%M}. To end it: sakura buddy {goal['id']} --off"]


def _cmd_deadlines(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    found = deadlines(app.executor.context(), city_today(), max(1, min(args.days, 366)))
    return found, deadline_lines(found, city_today())


def _cmd_lasttime(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    found = last_time(app.executor.context(), " ".join(args.what), city_today())
    return found, last_time_lines(found)


def _cmd_lakh(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    try:
        found = ways(" ".join(args.amount))
    except ValueError as exc:
        raise RecordError(str(exc)) from exc
    return found, amount_lines(found)


def _cmd_never(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    if not args.what:
        paths, words = load(limits_path(app))
        return {"paths": paths, "words": words}, [f"- {each}" for each in (*paths, *words)] or ["Nothing is on your list. Keys, passwords and Sakura's own settings are always closed."]
    gone = change(app, " ".join(args.what), drop=args.off)
    return {"left_the_index": gone}, ["Taken off the list." if args.off else "Sakura no longer opens, indexes, sends or shows it." + (f" {gone} documents left the index." if gone else "")]


def _cmd_seal(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    if not args.title:
        rows = sealed(app)
        return rows, [f"{each['number']}  {each['at'][:10]}  {each['title']}" for each in rows] or ["Nothing is sealed."]
    if sys.stdin.isatty():
        print("Type the note. Ctrl+D on an empty line ends it.", file=sys.stderr)
    path = seal(app, " ".join(args.title), sys.stdin.read())
    return {"file": str(path)}, [f"Sealed. The title can be read by anybody with your files, the text only with your key. To read it: sakura unseal {len(sealed(app))}"]


def _cmd_unseal(app: SakuraApp, args: Any) -> int:
    try:
        return unseal(app, args.number, args.identity)
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_slot(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    today, what = city_today(), " ".join(args.what)
    by = parse_day(args.by, today)
    found = slots(app.executor.context(), args.minutes, by, today)
    if not found:
        raise RecordError(f"there is no free {args.minutes} minutes in working hours until {by:%A %-d %B}")
    if args.take:
        if not 1 <= args.take <= len(found):
            raise RecordError(f"choose 1 to {len(found)}")
        chosen = found[args.take - 1]
        app.calendar.add_event(what, chosen["start"], chosen["end"])
        return chosen, [f"{what} is in your calendar, {datetime.fromisoformat(chosen['start']):%A %-d %B, %H:%M}."]
    return found, [*(f"{number}. {datetime.fromisoformat(each['start']):%A %-d %B, %H:%M} to {datetime.fromisoformat(each['end']):%H:%M}" for number, each in enumerate(found, 1)), "To put one into the calendar: --take NUMBER"]


def _cmd_birthdays(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    if args.letter:
        draft = birthday_letter(app, args.letter)
        return draft, [f"Draft #{draft['id']} waits in the outbox. Make it yours: sakura drafts show {draft['id']}"]
    found = birthdays(app.executor.context(), city_today(), max(1, min(args.days, 366)))
    return found, birthday_lines(found, city_today())


def _cmd_month(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    found = month_review(app.executor.context(), args.month, city_today())
    return found, month_lines(found)


def _cmd_deploys(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    found = deploys(app.executor.context(), city_today(), max(1, min(args.days, 3660)), args.host)
    return found, deploy_lines(found)


def _cmd_retire(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    found = retire(app, Path(args.folder), args.years, city_today(), dict(os.environ), yes=args.yes)
    count = len(found["files"])
    if not count:
        return found, [f"Nothing in {found['folder']} is older than {args.years} years."]
    if args.yes:
        return found, [f"{found['moved']} files are in the trash. To bring them back: sakura undo", *([f"Then it stopped: {found['problem']}"] if found["problem"] else [])]
    return found, [*(f"- {each}" for each in found["files"][:30]), *([f"and {count - 30} more"] if count > 30 else []), f"{count} files, {_human_bytes(found['bytes'])}, not changed since {date.fromordinal(city_today().toordinal() - round(365.25 * args.years))}. To move them to the trash: --yes",
                   *(["Papers for the tax office may have to be kept longer than that."] if args.years < 7 else [])]
