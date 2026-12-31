"""What people ask an assistant to write down: a reminder, an expense, something for a list, the end of a subscription.

Each has had a command. As tools of the local model they are shown and approved one by one like every other change.
"""

import os
import re
import time
import json
from datetime import date, datetime, timedelta, timezone
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from .amend import amend_capabilities
from .amounts import money
from .calendar import CalendarError
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path
from .captures import CaptureError
from .contacts import ContactError, ContactNotFound, city_today, normalize_contact_entry
from .db import local_day
from .devices import DeviceError
from .drafts import DraftError, normalize_draft_entry
from .goals import GoalError
from .instant_caps import SKIP_DIRS
from .jobs import JobError, day_off, in_hours, is_over, next_month, next_time, parse_when
from .memory import MemoryError as NoteError
from .alarm import AGAIN
from .away import planned_acts
from .mail import address_of
from .opening import _start
from .phonebox import _boards, board, list_meant
from .said import KIN_WORDS
from .records import _changed_answer, KINDS, RecordError, _by_name, clean_fields, parse_day
from .verify import VerificationResult

FAULTS = (RecordError, CaptureError, JobError, DeviceError, ContactError, DraftError, CalendarError, GoalError, NoteError, ValueError)


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "mutates") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def _guard(work: Callable[..., Any]) -> Callable[..., Any]:
    def run(*args: Any) -> Any:
        try:
            return work(*args)
        except FAULTS as exc:
            raise CapabilityError(str(exc)) from exc
    return run


def _local(moment: str) -> str:
    at = datetime.fromisoformat(moment).astimezone()
    return f"{at:%A %-d %B}{'' if at.year == city_today().year else f' {at.year}'}, {at:%H:%M}"


def _last_day(each: dict[str, Any]) -> str:
    if not each.get("until"):
        return ""
    last = (datetime.fromisoformat(each["until"]) - timedelta(seconds=1)).astimezone()
    if local_day(each["at"]) == last.date().isoformat():
        return f", until {last:%H:%M}"
    return f", until {last:%A %-d %B}"


EVERY = {"hour": 3600, "day": 86400, "weekday": 86400, "week": 7 * 86400, "month": 30 * 86400, "year": 365 * 86400}
MONTHS = {"month": 1, "year": 12}  # a weekday is Monday to Friday, and a month is counted by the calendar
WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_A_DAY = r"(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*"
_COUNTED = re.compile(r"(?:every )?(?P<n>[1-9]\d{0,2}|two|three|four|six|eight|twelve|other|second) (?P<unit>minute|hour|day|week|month)s?")
HOW_OFTEN = rf"(?:{'|'.join(EVERY)}|{_COUNTED.pattern.replace('?P<n>', '?:').replace('?P<unit>', '?:')}|{_A_DAY}(?:(?:, ?|,? and ){_A_DAY})*)"
_ONLY_ON = rf"(?: on (?:weekdays?|{_A_DAY}(?:(?:, ?|,? and ){_A_DAY})*))?"
HOW_OFTEN = rf"(?:{HOW_OFTEN[3:-1]}|(?:hour|{_COUNTED.pattern.split(' (?P<unit>')[0].replace('?P<n>', '?:')} (?:minute|hour)s?){_ONLY_ON})"
OFTENEST = 300  # seconds. Something that rings more often than that is a mistake


def _apart(every: str) -> tuple[str, str]:
    """("2 hours", "weekday") for "2 hours on weekdays"; what comes on days alone has nothing behind."""
    base, _, only = every.partition(" on ")
    return base, "weekday" if only.startswith("weekday") else only


def counted(every: str) -> tuple[int, str] | None:
    """(2, "hour") for "2 hours" and "other hour"."""
    if not (match := _COUNTED.fullmatch(_apart(every)[0])):
        return None
    named = {"two": 2, "three": 3, "four": 4, "six": 6, "eight": 8, "twelve": 12, "other": 2, "second": 2}
    return named.get(match["n"]) or int(match["n"]), match["unit"]


def months_of(every: str) -> int | None:
    """After how many months it comes again, for what is counted by the calendar."""
    if (found := counted(every)) and found[1] == "month":
        return found[0]
    return MONTHS.get(every)


def days_of(every: str) -> list[int]:
    """[0, 3] for "mon,thu". Nothing for "week" and the others that are no days."""
    base, only = _apart(every)
    if only:
        return [] if only == "weekday" else days_of(only)
    return [] if every in EVERY or counted(every) else sorted({next(at for at, day in enumerate(WEEK) if day.lower().startswith(each[:3])) for each in re.findall(_A_DAY, every)})


def named_days(days: list[int]) -> str:
    if len(days) > 5 or days == [0, 1, 2, 3, 4]:  # said aloud, six names are too many
        return "weekday" if len(days) == 5 else "day" + "".join(f" except {name}" for at, name in enumerate(WEEK) if at not in days)
    names = [WEEK[at] for at in days]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def often(every: str) -> str:
    """"weekday", or "Monday and Thursday" for "mon,thu"."""
    base, only = _apart(every)
    if only:
        return f"{often(base)} on {'weekdays' if only == 'weekday' else named_days(days_of(only))}"
    if found := counted(every):
        return found[1] if found[0] == 1 else f"{found[0]} {found[1]}s"
    return named_days(days) if (days := days_of(every)) else every


def _rhythm(every: str, no_holidays: bool = False) -> dict[str, Any]:
    """The same for `day_off`."""
    if no_holidays and not every:
        raise JobError("only something that repeats can leave out the holidays: say every as well")
    if no_holidays and months_of(every):
        raise JobError("the holidays can only be left out of what comes every few hours, every day, on some days or every week")
    if no_holidays and datetime.now().astimezone().utcoffset() != timedelta(hours=5, minutes=45):
        raise JobError("only the public holidays of Nepal are known here, and this computer is in another time zone. Set it without no_holidays and tell the owner")
    return {"workdays": "weekday" in (every, _apart(every)[1]), "days": days_of(every), "no_holidays": bool(no_holidays)}


def left_out(args: dict[str, Any]) -> str:
    """Which public holiday is the next without it, after its first time, so that nobody waits for an alarm."""
    if not args.get("no_holidays"):
        return ""
    from .nepal import next_public_holiday

    rhythm = {**_rhythm(args["every"]), "no_holidays": False}
    first, apart = datetime.fromisoformat(_due(args)).astimezone().date(), 1 if rhythm["workdays"] or rhythm["days"] else max(1, (_seconds(args["every"]) or 0) // 86400)
    off = next_public_holiday(first, lambda day: (day - first).days % apart == 0 and not day_off(datetime(day.year, day.month, day.day, 12).astimezone(), rhythm))
    return f"It leaves out the public holidays, next {off.name} on {off.date:%A %-d %B}" if off else "No public holiday is known here from now on, so it comes on every one of these days"


def _seconds(every: str) -> int | None:
    if found := counted(every):
        seconds = found[0] * {"minute": 60, **EVERY}[found[1]]
        if seconds < OFTENEST:
            raise JobError("more often than every 5 minutes is too often")
        return seconds
    base, only = _apart(every)
    return EVERY.get(base) if only else 86400 if days_of(every) else EVERY.get(every)


def name_of(interval: int | None, months: int | None) -> str:
    """How often one that is set comes, in words."""
    if months:
        return {1: "month", 12: "year"}.get(months, f"{months} months")
    for name, seconds in (("week", 604800), ("day", 86400), ("hour", 3600), ("minute", 60)):
        if interval and interval % seconds == 0:
            return name if interval == seconds else f"{interval // seconds} {name}s"
    return ""


def _due(args: dict[str, Any]) -> str:
    when = args["when"]
    if args.get("every"):  # "daily 8am", with every=day beside it
        when = re.sub(r"^\s*(?:daily|every ?day|each day)(?: at)?,? +(?=\d)", "at ", when, flags=re.I)
    due = parse_when(when)
    if (every := _seconds(args.get("every", ""))) and datetime.fromisoformat(due) <= datetime.now(timezone.utc):  # eight is over today, so it begins tomorrow
        first = datetime.fromisoformat(due)
        due = (next_month(first, first.astimezone().day, months) if (months := months_of(args["every"])) else first + timedelta(seconds=every)).isoformat(timespec="seconds")
    between, moved = _hours(args), False
    due = in_hours(datetime.fromisoformat(due), between).isoformat(timespec="seconds") if between else due
    rhythm = _rhythm(args.get("every", ""), args.get("no_holidays", False))
    on = timedelta(days=1) if rhythm["workdays"] or rhythm["days"] else timedelta(seconds=max(86400, every or 0))  # "every week" stays on its weekday
    while day_off(datetime.fromisoformat(due), rhythm):
        due, moved = (datetime.fromisoformat(due) + on).isoformat(timespec="seconds"), True
    if between and moved:  # another day begins with its first hour
        begin = datetime.fromisoformat(due).astimezone().replace(hour=0, minute=0)
        due = in_hours(begin.astimezone(timezone.utc), between).isoformat(timespec="seconds")
    if datetime.fromisoformat(due) <= datetime.now(timezone.utc):
        raise JobError(f"{_local(due)} is over already")
    return due


def _hours(args: dict[str, Any]) -> list[str] | None:
    """["09:00", "17:00"] for "9:00-17:00", for what comes many times a day."""
    if not args.get("between"):
        return None
    if not (seconds := _seconds(args.get("every", ""))) or seconds >= 86400 // 2 + 1:
        raise JobError("hours of the day are for a reminder that comes every hour or every few hours")
    first, last = (f"{int(each.split(':')[0]):02d}:{each.split(':')[1]}" for each in args["between"].split("-"))
    if first >= last or last > "23:59":
        raise JobError("the first hour has to be before the last, on the same day")
    return [first, last]


HOW_LONG = re.compile(r"(\d{1,3}) (time|day|week|month)s?", re.I)


def _time_as_end(text: str, first: datetime) -> datetime | None:
    """18:00, 6pm or 2026-12-30T18:00 as the end of what comes every hour. A time alone is on the day on which it begins."""
    if re.match(r"\d{4}-\d\d-\d\d[t ]\d\d:\d\d", text):
        try:
            return datetime.fromisoformat(text.upper()).astimezone(timezone.utc)
        except ValueError:
            return None
    clock = re.fullmatch(r"(?:today )?(?:at )?(\d{1,2})(?::([0-5]\d))? ?([ap]m)?(?: today)?", text)
    if not clock or not (clock[2] or clock[3]) or int(clock[1]) > (12 if clock[3] else 23):
        return None
    hour = int(clock[1]) % 12 + (12 if clock[3] == "pm" else 0) if clock[3] else int(clock[1])
    return first.astimezone().replace(hour=hour, minute=int(clock[2] or 0), second=0, microsecond=0).astimezone(timezone.utc)


def last_time_of(args: dict[str, Any]) -> tuple[str, str] | None:
    """When one that repeats is over, and its last time, for "5 days", "10 times" or a day. Five days of a medicine every eight hours are fifteen times."""
    if not args.get("until"):
        return None
    if not (interval := _seconds(args.get("every", ""))):
        raise JobError("an end is only for a reminder that repeats: say every as well")
    first, months = datetime.fromisoformat(_due(args)), months_of(args["every"])
    payload = {**_rhythm(args["every"], args.get("no_holidays", False)), "between": _hours(args), **({"month_day": first.astimezone().day, "months": months} if months else {})}
    if (limit := _time_as_end(args["until"].strip().lower(), first)) is not None:
        if interval >= 86400:
            raise JobError("a time of day as the end is for what comes every few hours or minutes. For days say a day: until=friday")
        if limit < first:
            raise JobError(f"it would be over before it comes first, on {_local(first.isoformat())}")
        return _ends(first, interval, payload, limit + timedelta(seconds=1), 0)
    said = HOW_LONG.fullmatch(args["until"].strip())
    count, unit = (int(said[1]), said[2].lower()) if said else (0, "")
    if said and not count:
        raise JobError("it has to come once at least")
    if unit == "time":
        limit = None
    elif unit == "month":
        limit = next_month(first, first.astimezone().day, count)
    elif unit:
        limit = first + timedelta(days=count * (7 if unit == "week" else 1))
    else:
        day = parse_day(args["until"], city_today()) + timedelta(days=1)
        limit = datetime(day.year, day.month, day.day).astimezone().astimezone(timezone.utc)
        if limit <= first:
            raise JobError(f"it would be over before it comes first, on {_local(first.isoformat())}")
    return _ends(first, interval, payload, limit, count)


def _ends(first: datetime, interval: int, payload: dict[str, Any], limit: datetime | None, count: int) -> tuple[str, str]:
    last, came = first, 1
    while came < 5000 and (coming := next_time(last, interval, payload)) and (came < count if limit is None else coming < limit):
        last, came = coming, came + 1
    if interval >= 86400:  # the whole day, so that another time of day changes nothing
        day = last.astimezone().date() + timedelta(days=1)
        over = datetime(day.year, day.month, day.day).astimezone().astimezone(timezone.utc)
    else:
        over = last + timedelta(seconds=1)
    return over.isoformat(timespec="seconds"), last.isoformat(timespec="seconds")


def _last_time(args: dict[str, Any]) -> str:
    return f", for the last time on {_local(end[1])}" if (end := last_time_of(args)) else ""


def _day_of(due: str) -> int:
    return datetime.fromisoformat(due).astimezone().day


def _jobs(ctx: CapabilityContext) -> Any:
    if ctx.app is None:
        raise CapabilityError("reminders are not available here")
    return ctx.app.jobs


def _like_it(ctx: CapabilityContext, args: dict[str, Any]) -> list[dict[str, Any]]:
    """Reminders of the same day about the same: "make it noon" should leave one of them, not two."""
    def words(text: str) -> set[str]:
        return {word for word in re.findall(r"[^\W\d_]{4,}", text.casefold())} - {"remind", "reminder", "about", "hour", "minutes"}

    wanted, day = words(args["message"]), local_day(_due(args))
    return [each for each in _coming(ctx) if local_day(each["at"]) == day and wanted and 2 * len(wanted & words(each["message"])) >= len(wanted)]


def _often(args: dict[str, Any]) -> str:
    between = f" between {' and '.join(hours)}" if (hours := _hours(args)) else ""
    return f"every {often(args['every'])}{' except on public holidays' if args.get('no_holidays') else ''}{between}, first " if args.get("every") else ""


def _remind_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    old = _like_it(ctx, args) if ctx.app is not None else []
    return {"mutates": True, "effect": f"{'ring' if args.get('alarm') else 'remind you'} {_often(args)}on {_local(_due(args))}{_last_time(args)}: {args['message']}{'. ' + left_out(args) if args.get('no_holidays') else ''}", **({"already set": "; ".join(f"{each['message']}, {_local(each['at'])}" for each in old[:3])} if old else {})}


def _remind(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    old = _like_it(ctx, args)
    job = _jobs(ctx).submit_reminder(args["message"], due_at=_due(args), interval_seconds=_seconds(args.get("every", "")), nag_seconds=AGAIN if args.get("alarm") else None, alarm=bool(args.get("alarm")), **_rhythm(args.get("every", ""), args.get("no_holidays", False)), month_day=_day_of(_due(args)) if months_of(args.get("every", "")) else None, months=months_of(args.get("every", "")) or 1, between=_hours(args), until=end[0] if (end := last_time_of(args)) else None)
    also = {"also_set": [f"{each['message']}, {_local(each['at'])}, {each['id']}" for each in old[:3]], "note": "If the new one replaces an earlier one, cancel that one now with reminder.cancel and its number."} if old else {}
    if why := _asleep(ctx):
        also["it_will_not_come_yet"] = f"{why}. Tell the owner"
    return {"id": job["id"], "message": job["payload"]["message"], "at": job["due_at"], **({"every": often(args["every"])} if args.get("every") else {}), **({"last": end[1]} if end else {}), **also}


def _asleep(ctx: CapabilityContext) -> str | None:
    """Why no reminder would come, or None."""
    from .selfhealth import timer_is_off

    return timer_is_off(ctx.app) if ctx.app is not None else None


def _reminded(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    job = _jobs(ctx).get(output["id"])
    good = job["kind"] == "reminder" and job["due_at"] == output["at"] and job["payload"]["message"] == args["message"].strip() and job["interval_seconds"] == _seconds(args.get("every", "")) and job["payload"].get("days", []) == days_of(args.get("every", "")) and bool(job["payload"].get("workdays")) == _rhythm(args.get("every", ""), args.get("no_holidays", False))["workdays"] and bool(job["payload"].get("no_holidays")) == bool(args.get("no_holidays")) and bool(job["payload"].get("month_day")) == (months_of(args.get("every", "")) is not None) and job["payload"].get("between") == _hours(args) and bool(job["payload"].get("until")) == bool(args.get("until"))
    return VerificationResult(good, "the reminder is set" if good else "the reminder is not as it was asked for")


def _coming(ctx: CapabilityContext) -> list[dict[str, Any]]:
    rows = [{"id": each["id"], "message": str(each["payload"]["message"]), "at": each["due_at"], **({"alarm": True} if each["payload"].get("alarm") else {}), **({"no_holidays": True} if each["payload"].get("no_holidays") else {}), **({"every": name} if (name := often(name_of(each["interval_seconds"], None) + _only_on(each["payload"])) + (f" between {' and '.join(each['payload']['between'])}" if each["payload"].get("between") else "") if (each["interval_seconds"] or 86400) < 86400 else "weekday" if each["payload"].get("workdays") else named_days(each["payload"]["days"]) if each["payload"].get("days") else name_of(each["interval_seconds"], each["payload"].get("months", 1) if each["payload"].get("month_day") else None) + (f" between {' and '.join(each['payload']['between'])}" if each["payload"].get("between") else "")) else {}), **({"until": each["payload"]["until"]} if each["payload"].get("until") else {})} for each in _jobs(ctx).list("scheduled", limit=500) if each["kind"] == "reminder"]
    return sorted(rows, key=lambda each: each["at"])


def _fitting(ctx: CapabilityContext, what: str) -> list[dict[str, Any]]:
    rows, words = _coming(ctx), _telling_words(what)
    def named(more: Callable[[dict[str, Any]], str]) -> list[dict[str, Any]]:
        return [each for each in rows if words and words <= set(re.findall(r"[^\W_]+", f"{each['message']} {more(each)}".casefold()))]

    near = {city_today(): "today", city_today() + timedelta(days=1): "tomorrow"}
    alarms = [each for each in rows if each.get("alarm")] if words & {"alarm", "wake"} and len(what.split()) <= 8 else []  # "wake me at seven every weekday", when there is only one
    return [each for each in rows if each["id"] == what.strip()] or named(lambda each: "") or named(lambda each: f"{near.get(datetime.fromisoformat(each['at']).astimezone().date(), '')} {_local(each['at'])}") or (alarms if len(alarms) == 1 else [])


def _telling_words(what: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", what.casefold())) - {"the", "a", "my", "to", "reminder", "reminders", "remind", "me", "about", "one", "all", "on", "at", "from", "for", "of", "this", "s"}


def _which(ctx: CapabilityContext, what: str) -> dict[str, Any]:
    """The one reminder that is meant: by its number or by words that it holds."""
    rows, words = _coming(ctx), _telling_words(what)
    fitting = _fitting(ctx, what)
    if len(fitting) != 1:
        said = "; ".join(f"{each['message']} ({_local(each['at'])}, {each['id']})" for each in (fitting or rows)[:8])
        if not fitting and ctx.records is not None and (known := [each for each in ctx.records.list() if words and words <= set(re.findall(r"[^\W_]+", each["title"].casefold()))]):
            raise JobError(f"no reminder fits {what!r}, but the {known[0]['kind']} #{known[0]['id']} {known[0]['title']} does: use records.edit or records.close for it")
        raise JobError((f"several reminders fit {what!r}" if fitting else f"no reminder fits {what!r}") + (f": {said}" if said else ". None is set"))
    return fitting[0]


def _again_at(ctx: CapabilityContext, job: dict[str, Any], due: str, *, repeats: bool = True, skip: list[str] | None = None) -> dict[str, Any]:
    """The same reminder, first at another time. Its day of the month stays, unless it was moved to another one."""
    payload = job["payload"]
    day = (payload["month_day"] if due in (job["due_at"], _after(job)) else _day_of(due)) if repeats and payload.get("month_day") else None
    return _jobs(ctx).submit_reminder(payload["message"], due_at=due, interval_seconds=job["interval_seconds"] if repeats else None, nag_seconds=payload.get("nag"), phone=bool(payload.get("phone")), alarm=bool(payload.get("alarm")),
                                      workdays=repeats and bool(payload.get("workdays")), no_holidays=repeats and bool(payload.get("no_holidays")), days=payload.get("days") if repeats else None, month_day=day, months=payload.get("months", 1) if repeats else 1, skip=(skip if skip is not None else payload.get("skip")) if repeats else None, between=payload.get("between") if repeats else None, until=payload.get("until") if repeats else None)


def _after(job: dict[str, Any]) -> str:
    """When one that repeats comes after its coming time."""
    return next_time(datetime.fromisoformat(job["due_at"]), job["interval_seconds"], job["payload"]).isoformat(timespec="seconds")


def _one_time(ctx: CapabilityContext, args: dict[str, Any], old: dict[str, Any]) -> str:
    """The one time of a repeating reminder that is meant, or empty when all of it is."""
    if not args.get("only") or not old.get("every"):
        return ""
    if args["only"].strip().casefold() in ("next", "the next", "next one", "the next one"):
        return old["at"]
    day, job, due = parse_day(args["only"], city_today()), _jobs(ctx).get(old["id"]), datetime.fromisoformat(old["at"])
    for _ in range(500):
        if (here := due.astimezone().date()) >= day:
            break
        due = next_time(due, job["interval_seconds"], job["payload"])
    if here != day:
        raise JobError(f"{old['message']!r} does not come on {day:%A %-d %B}. It comes next on {_local(old['at'])}")
    return due.isoformat(timespec="seconds")


def _without(ctx: CapabilityContext, job: dict[str, Any], moment: str) -> dict[str, Any]:
    """The same reminder without that one time."""
    if moment == job["due_at"]:
        if is_over(datetime.fromisoformat(_after(job)), job["payload"]):
            raise JobError("that is its last time. Cancel the reminder instead")
        return _again_at(ctx, job, _after(job))
    return _again_at(ctx, job, job["due_at"], skip=[*job["payload"].get("skip", ()), moment])


def _which_time(ctx: CapabilityContext, args: dict[str, Any], old: dict[str, Any]) -> str:
    """For the question before it: whether one time is meant or every one."""
    if not old.get("every"):
        return f"of {_local(old['at'])}"
    one = _one_time(ctx, args, old)
    return f"of {_local(one)}, only this one time," if one else f"with all its times, every {old['every']}, next {_local(old['at'])}"


BARE_TIME = re.compile(r"\s*(?:at )?\d{1,2}(?:[:.]\d\d)? ?(?:[ap]\.?m\.?)?\s*", re.I)


def _moved_to(ctx: CapabilityContext, args: dict[str, Any], old: dict[str, Any]) -> str:
    """A time alone keeps the day: "Thursday's at nine" is on Thursday, also when nine today is still to come."""
    if not args.get("when"):
        raise JobError("say when it should come, or on which days with every")
    if not BARE_TIME.fullmatch(args["when"]):
        return _due({"when": args["when"]})
    clock = datetime.fromisoformat(parse_when(args["when"])).astimezone()
    here = datetime.fromisoformat(_one_time(ctx, args, old) or old["at"]).astimezone()
    due = here.replace(tzinfo=None, hour=clock.hour, minute=clock.minute, second=0).astimezone().astimezone(timezone.utc)
    if due <= datetime.now(timezone.utc):
        raise JobError(f"{_local(due.isoformat())} is over already")
    return due.isoformat(timespec="seconds")


def _only_on(payload: dict[str, Any]) -> str:
    return " on weekday" if payload.get("workdays") else f" on {','.join(WEEK[each][:3].lower() for each in payload['days'])}" if payload.get("days") else ""


def _whole_rhythm(ctx: CapabilityContext, args: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
    """Of how often and in which hours, what was not said stays as it was."""
    if not args.get("every") and not args.get("between"):
        return args
    job = _jobs(ctx).get(old["id"])
    if not args.get("every"):
        if not job["interval_seconds"] or job["interval_seconds"] >= 86400:
            raise JobError(f"{old['message']!r} does not come every hour or every few hours, so it has no hours of the day")
        args = {**args, "every": name_of(job["interval_seconds"], None) + _only_on(job["payload"])}
    elif (args["every"] == "weekday" or days_of(args["every"]) and not _apart(args["every"])[1]) and not args.get("when") and (job["interval_seconds"] or 86400) < 86400:
        args = {**args, "every": f"{name_of(job['interval_seconds'], None)} on {args['every']}"}  # "only on Monday": still every two hours
    elif (_seconds(args["every"]) or 86400) < 86400 and not _apart(args["every"])[1]:
        args = {**args, "every": args["every"] + _only_on(job["payload"])}
    if not args.get("between") and (hours := job["payload"].get("between")) and (_seconds(args["every"]) or 86400) < 86400:
        args = {**args, "between": "-".join(hours)}
    return args


def _other_rhythm(ctx: CapabilityContext, args: dict[str, Any], old: dict[str, Any]) -> str:
    """When it comes first with other days: at its old time of day, or at the one that is given."""
    if args.get("only"):
        raise JobError("either other days from now on, or only one time of it")
    if args.get("when") and not BARE_TIME.fullmatch(args["when"]):
        return _due(args)
    clock = datetime.fromisoformat(parse_when(args["when"]) if args.get("when") else old["at"]).astimezone()
    if _seconds(args["every"]) != 86400:  # weeks and months are counted from its coming time
        return _due({"every": args["every"], "no_holidays": args.get("no_holidays"), "between": args.get("between"), "when": datetime.fromisoformat(old["at"]).astimezone().replace(hour=clock.hour, minute=clock.minute).isoformat()})
    return _due({"every": args["every"], "no_holidays": args.get("no_holidays"), "when": datetime.now().astimezone().replace(tzinfo=None, hour=clock.hour, minute=clock.minute, second=0, microsecond=0).astimezone().isoformat()})


def _put_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    old = _which(ctx, args["what"])
    args = {**_whole_rhythm(ctx, args, old), "no_holidays": bool(old.get("no_holidays"))}
    if args.get("every"):
        between = f" between {' and '.join(hours)}" if (hours := _hours(args)) else ""
        return {"mutates": True, "effect": f"change {old['message']!r}, which comes {'every ' + old['every'] if old.get('every') else 'once'}, to every {often(args['every'])}{' except on public holidays' if old.get('no_holidays') else ''}{between}, next on {_local(_other_rhythm(ctx, args, old))}"}
    return {"mutates": True, "effect": f"move the reminder {old['message']!r} {_which_time(ctx, args, old)} to {_local(_moved_to(ctx, args, old))}{', still not on public holidays' if old.get('no_holidays') and not args.get('only') else ''}"}


def _put(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    old = _which(ctx, args["what"])
    args = {**_whole_rhythm(ctx, args, old), "no_holidays": bool(old.get("no_holidays"))}
    if args.get("every"):
        due, payload = _other_rhythm(ctx, args, old), _jobs(ctx).get(old["id"])["payload"]
        made = _jobs(ctx).submit_reminder(payload["message"], due_at=due, interval_seconds=_seconds(args["every"]), nag_seconds=payload.get("nag"), phone=bool(payload.get("phone")), alarm=bool(payload.get("alarm")), **_rhythm(args["every"], payload.get("no_holidays", False)),
                                          month_day=_day_of(due) if months_of(args["every"]) else None, months=months_of(args["every"]) or 1, between=_hours(args), until=payload.get("until"))
        _jobs(ctx).cancel(old["id"])
        return {"id": made["id"], "old": old["id"], "message": old["message"], "at": made["due_at"], "every": often(args["every"]) + (f" between {' and '.join(hours)}" if (hours := _hours(args)) else "")}
    due = _moved_to(ctx, args, old)
    job, once = _jobs(ctx).get(old["id"]), _one_time(ctx, args, old)
    clock = datetime.fromisoformat(due).astimezone()
    skip = [datetime.fromisoformat(each).astimezone().replace(hour=clock.hour, minute=clock.minute).astimezone(timezone.utc).isoformat(timespec="seconds") for each in job["payload"].get("skip", ())]  # the same days at the new time
    made = _again_at(ctx, job, due, repeats=not once, skip=skip)
    if once and once == job["due_at"] and is_over(datetime.fromisoformat(_after(job)), job["payload"]):
        rest = {}  # its last time: nothing comes after it
    else:
        rest = {"every": old["every"], "then": _without(ctx, job, once)["due_at"]} if once else {"every": old["every"]} if old.get("every") else {}
    _jobs(ctx).cancel(old["id"])
    return {"id": made["id"], "old": old["id"], "message": old["message"], "at": made["due_at"], **rest}


def _put_said(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    then = f" After that it goes on every {output['every']}, from {_local(output['then'])}." if output.get("then") else ""
    return f"{'The alarm rings' if _jobs(ctx).get(output['id'])['payload'].get('alarm') else 'I will remind you'} {'every ' + output['every'] + ', next ' if output.get('every') and not then else ''}on {_local(output['at'])}: {output['message']}{'.' if then else ''}{then}{'. It still leaves out the public holidays' if _jobs(ctx).get(output['id'])['payload'].get('no_holidays') and not then else ''}"


def _was_put(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = _jobs(ctx).get(output["old"])["state"] == "cancelled" and any(each["id"] == output["id"] and each["at"] == output["at"] for each in _coming(ctx))
    return VerificationResult(good, "it comes once, at the new time" if good else "the reminders are not as they were asked for")


MOST_AT_ONCE = 5  # so that a question for a yes can name every one of them


def _all_of_them(ctx: CapabilityContext, args: dict[str, Any]) -> list[dict[str, Any]]:
    """With `all`: every reminder that the words fit, when there are several."""
    if not args.get("all"):
        return []
    if args.get("only"):
        raise JobError("either every one that fits, or only one day of one of them")
    found = _fitting(ctx, args["what"])
    if len(found) > MOST_AT_ONCE:
        raise JobError(f"{len(found)} reminders fit {args['what']!r}, and at most {MOST_AT_ONCE} are cancelled at once")
    return found if len(found) > 1 else []


def _drop_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if several := _all_of_them(ctx, args):
        return {"mutates": True, "effect": f"cancel {len(several)} reminders: " + "; ".join(f"{each['message']!r} {_which_time(ctx, {}, each)}" for each in several)}
    old = _which(ctx, args["what"])
    return {"mutates": True, "effect": f"cancel the reminder {old['message']!r} {_which_time(ctx, args, old)}".rstrip(",")}


def _drop(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if several := _all_of_them(ctx, args):
        for each in several:
            _jobs(ctx).cancel(each["id"])
        return {"id": several[0]["id"], "message": several[0]["message"], "cancelled": several}
    old = _which(ctx, args["what"])
    if not (one := _one_time(ctx, args, old)):
        _jobs(ctx).cancel(old["id"])
        same = [f"{each['message']}, {'every ' + each['every'] + ', next ' if each.get('every') else ''}{_local(each['at'])}, {each['id']}" for each in _coming(ctx) if each["message"].casefold() == old["message"].casefold()]
        return {**old, **({"still_set": same[:3]} if same else {})}
    job = _jobs(ctx).get(old["id"])
    made = _without(ctx, job, one)
    _jobs(ctx).cancel(old["id"])
    return {**old, "skipped": one, "next": made["due_at"], "next_id": made["id"]}


def _dropped(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = all(_jobs(ctx).get(each["id"])["state"] == "cancelled" for each in output.get("cancelled", [output])) and ("next" not in output or any(each["id"] == output["next_id"] and each["at"] == output["next"] for each in _coming(ctx)))
    return VerificationResult(good, "it will not come" if good else "it is still set")


PLACES = ("Downloads", "Desktop", "Documents", "Pictures")


EVERYWHERE = "all"


def _recent(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if args.get("folder") == EVERYWHERE:
        items = [each for place in PLACES for each in _recent(ctx, {**args, "folder": place})["items"]]
        return {"folder": "your folders", "items": sorted(items, key=lambda each: each["at"], reverse=True)[:10]}
    root = Path.home() / args.get("folder", "Downloads")
    ending, words = "." + args.get("ending", "").lower().lstrip("."), args.get("words", "").casefold().split()
    since, found, seen = time.time() - 86400 * args.get("days", 30), [], 0
    for current, folders, names in os.walk(root, followlinks=False):
        deep = len(Path(current).relative_to(root).parts)
        folders[:] = [each for each in folders if deep < 2 and not each.startswith(".") and each not in SKIP_DIRS and not is_sensitive_path(Path(current) / each)]
        for name in names:
            path, seen = Path(current) / name, seen + 1
            if seen > 20_000:
                break
            if name.startswith(".") or path.is_symlink() or (ending != "." and path.suffix.lower() != ending) or any(each not in name.casefold() for each in words) or is_sensitive_path(path):
                continue
            try:
                moment = path.stat().st_mtime
            except OSError:
                continue
            if moment >= since:
                found.append((moment, path))
    found.sort(key=lambda each: -each[0])
    return {"folder": str(root), "items": [{"name": path.name, "path": str(path), "at": datetime.fromtimestamp(moment, timezone.utc).isoformat(timespec="seconds")} for moment, path in found[:10]]}


def _expense(args: dict[str, Any]) -> dict[str, Any]:
    try:
        amount = Decimal(args["amount"].replace(",", "").strip())
    except InvalidOperation as exc:
        raise CaptureError("the amount is a number, such as 350") from exc
    if not amount.is_finite() or not 0 < amount < 10**12:
        raise CaptureError("the amount is a number above zero")
    today = city_today()
    day = parse_day(args.get("day") or "today", today)
    if day > today:
        raise CaptureError("that day has not come yet")
    return {"capture_id": None, "amount": format(amount, "f"), "currency": (args.get("currency") or "NPR").upper(), "note": " ".join(args["what"].split()), "spent_on": day.isoformat(), "source": "ask"}


def _spend(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.captures is None:
        raise CapabilityError("expenses are not available here")
    return {"expense": ctx.captures.insert_expense_normalized({**_expense(args), "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})}


def _spent(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = ctx.captures.get_expense(output["expense"]["id"]) == output["expense"]
    return VerificationResult(good, "the expense is stored" if good else "what is stored differs")


def _that_expense(ctx: CapabilityContext, what: str) -> dict[str, Any]:
    """By its number or its words, the newest first. Two on the same day about the same are not guessed between."""
    if ctx.captures is None:
        raise CapabilityError("expenses are not available here")
    rows = sorted(ctx.captures.export_expenses(), key=lambda each: (each["spent_on"], each["id"]), reverse=True)
    said = re.sub(r"(?<=\d),(?=\d)", "", what.casefold())
    wanted = set(re.findall(r"\d+\.\d+|[^\W_]+", said)) - {"the", "a", "an", "my", "expense", "last", "for", "on", "one", "of", "from", "rupee", "rupees", "rs", "npr"}
    fitting = [each for each in rows if str(each["id"]) == what.strip().lstrip("#")] or [each for each in rows if wanted <= _about(each)]
    if not fitting:
        raise CaptureError(f"no expense fits {what!r}. The newest are: " + "; ".join(_cost(each) for each in rows[:5]) if rows else "no expense is noted")
    same_day = [each for each in fitting if each["spent_on"] == fitting[0]["spent_on"]]
    if wanted and len({(_cost(each).casefold(), each.get("category")) for each in same_day}) > 1:  # noted twice, it does not matter which one goes
        raise CaptureError(f"several expenses fit {what!r}, give the number: " + "; ".join(f"{each['id']}: {_cost(each)}" for each in fitting[:5]))
    return fitting[0]


def _about(each: dict[str, Any]) -> set[str]:
    """What an expense can be called by: its words, its amount and its day."""
    amount = Decimal(each["amount"])
    day = {city_today().isoformat(): {"today", "today's"}, (city_today() - timedelta(days=1)).isoformat(): {"yesterday"}}.get(each["spent_on"], set())
    return set(re.findall(r"[^\W_]+", each["note"].casefold())) | {f"{amount:f}", f"{amount.normalize():f}"} | day


def _cost(each: dict[str, Any]) -> str:
    return f"{money(Decimal(each['amount']), each['currency'])} for {each['note']} on {each['spent_on']}"


def _correction(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    old = _that_expense(ctx, args["what"])
    new = _expense({"amount": args.get("amount") or old["amount"], "what": args.get("note") or old["note"], "currency": args.get("currency") or old["currency"], "day": args.get("day") or old["spent_on"]})
    changes = {key: new[key] for key in ("amount", "note", "currency", "spent_on") if new[key] != old[key]}
    if not changes:
        raise CaptureError(f"it says that already: {_cost(old)}")
    return old, changes


def _correct_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    old, changes = _correction(ctx, args)
    return {"mutates": True, "effect": f"correct the expense of {_cost(old)} to {_cost({**old, **changes})}"}


def _correct(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    old, changes = _correction(ctx, args)
    return {"expense": ctx.captures.edit_expense(old["id"], **changes)}


def _forget_expense(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    return {"expense": ctx.captures.drop_expense(_that_expense(ctx, args["what"])["id"])}


def _forgotten(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = all(each["id"] != output["expense"]["id"] for each in ctx.captures.export_expenses())
    return VerificationResult(good, "it is no longer noted" if good else "it is still there")


def _with_undo(ctx: CapabilityContext, name: str, effect: str, **change: Any) -> dict[str, Any]:
    here = SimpleNamespace(db=ctx.records.db)
    path = list_meant(here, name)
    before = path.read_text(encoding="utf-8") if path else None
    output = board(here, name, **change)
    return {**output, "_undo": [{"kind": "file_restore", "path": output["file"], "content": before}], "_undo_summary": effect}


def _things(args: dict[str, Any]) -> str:
    *first, last = [args["what"], *(args.get("more") or [])]
    return f"{', '.join(first)} and {last}" if first else last


def _on_list(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    return _with_undo(ctx, args["name"], f"put {_things(args)} on {args['name']}", add=[args["what"], *(args.get("more") or [])])


def _listed(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    there = {each.lower() for each in board(SimpleNamespace(db=ctx.records.db), args["name"])["open"]}
    good = {" ".join(each.split()).lower() for each in (args["what"], *(args.get("more") or [])) if each.strip()} <= there
    return VerificationResult(good, "it is on the list" if good else "it is not on the list")


def _sole_list(ctx: CapabilityContext, name: str) -> str:
    """The list meant: the one named, or the only one there when none is named."""
    if name and name.strip():
        return name
    here = [each.stem for each in sorted(_boards(SimpleNamespace(db=ctx.records.db)).glob("*.txt")) if not each.is_symlink()]
    if len(here) == 1:
        return here[0]
    raise CapabilityError(f"which list? There is: {', '.join(here)}" if here else "there is no list yet")


def _all_of_it(ctx: CapabilityContext, name: str, what: str) -> bool:
    """Whether the whole list is meant, and no item that is called so."""
    return what.strip().lower() in ("everything", "all") and what.strip().lower() not in [each.lower() for each in board(SimpleNamespace(db=ctx.records.db), name)["open"]]


def _off_list(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    name = _sole_list(ctx, args.get("name", ""))
    if _all_of_it(ctx, name, args["what"]):
        return _with_undo(ctx, name, f"tick everything off {name}", all_done=True)
    return _with_undo(ctx, name, f"tick {args['what']} off {name}", done=args["what"])


def _off_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    name = _sole_list(ctx, args.get("name", ""))
    if _all_of_it(ctx, name, args["what"]):
        return {"mutates": True, "effect": f"tick everything off {name}: {', '.join(board(SimpleNamespace(db=ctx.records.db), name)['open']) or 'nothing is open'}"}
    there = [each for each in board(SimpleNamespace(db=ctx.records.db), name)["open"] if args["what"].strip().lower() in each.lower()]
    if not there:
        raise CapabilityError(f"{args['what']} is not on {name}")
    return {"mutates": True, "effect": f"tick {args['what']!r} off {name}"}


def _off_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    now = board(SimpleNamespace(db=ctx.records.db), output["name"])
    good = " ".join(args["what"].split()).lower() in [each.lower() for each in now["done"]] or args["what"].strip().lower() in ("everything", "all") and not now["open"]
    return VerificationResult(good, "it is ticked off" if good else "it is not ticked off")


def _list_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if ctx.actor == "model" and re.fullmatch(r"(?:my |the )?(?:(?:to[ -]?do|task)s?(?: list)?)", args["name"].strip(), re.I) and list_meant(SimpleNamespace(db=ctx.records.db), args["name"]) is None:
        raise CapabilityError("a task is no thing on a list: use records.add with kind=task and the task as its title, one call for each")
    try:
        name = board(SimpleNamespace(db=ctx.records.db), args["name"])["name"]
    except DeviceError as exc:
        if not str(exc).startswith("there is no list"):
            raise
        name = f"{args['name']}, a new list"
    return {"mutates": True, "effect": f"put {_things(args)} on {name}"}


def _change(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    item = ctx.records.find(args["what"])
    try:
        fields = json.loads(args.get("fields") or "{}")
    except ValueError as exc:
        raise RecordError("fields has to be a JSON object") from exc
    if not isinstance(fields, dict):
        raise RecordError("fields has to be a JSON object")
    fields = _by_name(KINDS[item["kind"]], fields)
    new = {"title": args.get("title"), "due": parse_day(args["due"], city_today()).isoformat() if args.get("due") else None, "fields": clean_fields(KINDS[item["kind"]], {**item["fields"], **fields}, city_today()) if fields else None}
    new = {key: value for key, value in new.items() if value}
    if item["kind"] == "item" and item["fields"].get("with") and ("with" in fields and not fields["with"] or "with" not in fields and re.search(r"\b(?:returned|came back|is back|gave (?:it )?back|status: back)\b", str(fields.get("note") or ""), re.I)):
        new["fields"] = {**(new.get("fields") or {}), "with": "", "note": "" if re.search(r"\b(?:lent|loaned|returned|back)\b", str(fields.get("note") or item["fields"].get("note") or ""), re.I) else item["fields"].get("note", "")}  # it is back, and the remark about it is over
    if not new:
        raise RecordError("say what changes: title, due or fields")
    return item, new


def _told(key: str, value: Any) -> str:
    """A value as somebody would say it."""
    if key == "birthday" and (match := re.fullmatch(r"(?:(\d{4})-)?(\d\d)-(\d\d)", str(value or ""))):
        return f"{date(2024, int(match[2]), int(match[3])):%-d %B}" + (f" {match[1]}" if match[1] else "")
    return (", ".join(str(each) for each in value) if isinstance(value, list) else str(value or "")) or "nothing"


def _told_change(key: str, old: Any, new: Any) -> str:
    """"put sunscreen on it" for a list, "the amount from 1500 to 1800" for the rest."""
    if isinstance(new, list) and old:
        more, less = [each for each in new if each not in old], [each for each in old if each not in new]
        if (more or less) and [each for each in new if each in old] == [each for each in old if each in new]:
            where = "it" if key == "steps" else f"its {key}"
            return " and ".join([*([f"put {_told(key, more)} on {where}"] if more else []), *([f"take {_told(key, less)} off {where}"] if less else [])])
    if key in ("steps", "needs") and not old:
        return f"what {'is on it' if key == 'steps' else 'it needs'}: {_told(key, new)}"
    key = {"phones": "phone number", "emails": "mail address", "org": "company", "notes": "note"}.get(key, key)
    return f"the {key} from {_told(key, old)} to {_told(key, new)}" if old else f"the {key} is {_told(key, new)}"


def _change_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    item, new = _change(ctx, args)
    said = [f"due {item['next_due'] or 'never'} -> {new['due']} ({date.fromisoformat(new['due']):%A})"] if "due" in new else []
    said += [f"title {item['title']} -> {new['title']}"] if "title" in new else []
    changed = {key: value for key, value in new.get("fields", {}).items() if (item["fields"].get(key) or "") != value}
    if item["fields"].get("with") and changed.get("with") == "":
        return {"mutates": True, "effect": f"note that {item['fields']['with']} gave back: {item['title']}"}
    said += [_told_change(key, item["fields"].get(key), value) for key, value in changed.items()]
    return {"mutates": True, "effect": f"change the {KINDS[item['kind']].id} #{item['id']} {item['title']}: {'; '.join(said) or 'nothing new'}"}


def _changed(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    item, new = _change(ctx, args)
    return {"item": {key: value for key, value in ctx.records.edit(item["id"], **new).items() if key not in ("created_at", "updated_at")}, "new": new}


def _change_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    item, new = ctx.records.get(output["item"]["id"]), output["new"]
    good = item["title"] == new.get("title", item["title"]) and new.get("due") in (None, item["next_due"]) and all((item["fields"].get(key) or "") == (value or "") for key, value in new.get("fields", {}).items())
    return VerificationResult(good, "the change is stored" if good else "what is stored differs")


PERSON = {"phone": "phones", "email": "emails", "birthday": "birthday", "org": "org", "role": "role", "notes": "notes", "name": "name", "last_spoke": "last_contacted"}


def _spoke_on(value: str) -> str:
    try:
        day = parse_day(value, city_today())
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc
    if day > city_today():
        raise CapabilityError("nobody was spoken to on a day that is still to come")
    return day.isoformat()


KIN = re.compile(KIN_WORDS, re.I)


def who_is(said: str) -> str:
    """ "my mother" is Mother, on a card of her own until she gets a name."""
    who = re.sub(r"^(?:my|our) ", "", " ".join(said.split()), flags=re.I)
    return who[:1].upper() + who[1:] if KIN.fullmatch(who) else who


def _person(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """A new number or address goes first and the old one stays, unless the owner says it is gone. An unknown name begins a new contact."""
    if ctx.contacts is None:
        raise CapabilityError("contacts are not available here")
    args = {**args, "who": who_is(args["who"])}
    try:
        card = ctx.contacts.resolve(args["who"])
    except ContactNotFound:
        if args["field"] == "name":
            raise CapabilityError("there is no such contact to rename") from None
        if args["field"] == "last_spoke" and not KIN.fullmatch(args["who"]):
            raise CapabilityError("there is no such contact. To note a call to somebody who is none: records.log with kind=routine, what='Call NAME'") from None
        card = None
    column, value = PERSON[args["field"]], " ".join(args["value"].split())
    if column in ("phones", "emails"):
        value = [value, *(each for each in ([] if args.get("replace") or card is None else card[column]) if each != value)]
    elif column == "last_contacted":
        value = _spoke_on(value)
        if card is not None and (card[column] or "") > value and not args.get("replace"):
            raise CapabilityError(f"the last conversation that is noted is a later one: {card[column]}")
    elif column == "notes" and card is not None and card["notes"] and not args.get("replace"):
        plain = lambda text: f" {' '.join(re.findall('[^ .,;:!?()]+', str(text).lower()))} "  # noqa: E731
        kept = [each for each in card["notes"].split("\n") if each.strip() and plain(each) not in plain(value)]  # a model writes the old note once more in front of the new one
        value = "\n".join([*kept, value])
    base = card or {"name": " ".join(args["who"].split()), "emails": [], "phones": [], "notes": "", "org": "", "role": "", "birthday": None, "aliases": []}
    normalize_contact_entry({**base, column: value})  # a wrong value is refused before anybody is asked
    return card, {column: value}


def _person_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    card, new = _person(ctx, args)
    who = who_is(args["who"])
    if card is None:
        return {"mutates": True, "effect": "; ".join(f"add {who} as a new contact, {key}: {_told(key, value)}" for key, value in new.items())}
    if "last_contacted" in new:
        return {"mutates": True, "effect": f"note that you last spoke with {card['name']} on {date.fromisoformat(new['last_contacted']):%A %-d %B}"}
    return {"mutates": True, "effect": "; ".join(f"for {card['name']}: {_told_change(key, card[key], value)}" for key, value in new.items())}


def _person_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    card, new = _person(ctx, args)
    if card is None:
        after = ctx.contacts.add(who_is(args["who"]), **new)
        return {"id": after["id"], "name": after["name"], "new": {key: after[key] for key in new}, "made": True}
    after = ctx.contacts.edit(card["id"], **new)
    return {"id": after["id"], "name": after["name"], "new": {key: after[key] for key in new}}


def _whose_card(ctx: CapabilityContext, who: str) -> dict[str, Any]:
    if ctx.contacts is None:
        raise CapabilityError("contacts are not available here")
    try:
        card = ctx.contacts.resolve(who)
    except ContactNotFound as exc:
        raise CapabilityError(f"no contact fits {who!r}") from exc
    known = set(re.findall(r"\w+", " ".join([card["name"], *card["aliases"], *card["emails"]]).casefold()))
    if who.strip().lstrip("#") != str(card["id"]) and not set(re.findall(r"\w+", who.casefold())) <= known:
        raise CapabilityError(f"no contact fits {who!r}. The nearest is {card['name']}: ask the owner whether that one is meant")  # good enough to look up, not to delete
    return card


def _person_goes(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    card = _whose_card(ctx, args["who"])
    more = [*card["phones"], *card["emails"], *([f"birthday {card['birthday']}"] if card.get("birthday") else []), *(["notes"] if card.get("notes") else [])]
    return {"mutates": True, "effect": f"delete for good the contact {card['name']}{', with ' + ', '.join(str(each) for each in more) if more else ''}"}


def _person_gone(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    card = _whose_card(ctx, args["who"])
    ctx.contacts.delete(card["id"], vacuum=False)  # not kept for `undo` either: gone is gone, see `undo.RowWatch`
    return {"id": card["id"], "name": card["name"]}


def _person_is_gone(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = all(each["id"] != output["id"] for each in ctx.contacts.list(limit=100000))
    return VerificationResult(good, "the contact is gone" if good else "the contact is still there")


def _spoke_said(output: dict[str, Any]) -> str:
    return f"Noted: you last spoke with {output['name']} on {date.fromisoformat(output['new']['last_contacted']):%A %-d %B}."


def _person_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    card = ctx.contacts.get(output["id"])
    good = all(card[key] == value for key, value in output["new"].items())
    return VerificationResult(good, "the contact is changed" if good else "what is stored differs")


def _letter(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if None in (ctx.drafts, ctx.contacts):
        raise CapabilityError("drafts are not available here")
    to = args["to"].strip()
    if "@" not in to:
        try:
            card = ctx.contacts.resolve(to)
        except ContactNotFound as exc:
            if re.search(r"[,;]", to):
                raise CapabilityError("one draft is for one person. Call this once for each of them, with their own name in the text") from exc
            if "Did you mean" in str(exc):
                raise
            card = {"emails": []}  # the words are worth keeping; the address is filled in where it is sent
        to = card["emails"][0] if card["emails"] else address_of(ctx.mail, to) if ctx.mail is not None else ""
    entry = {"to": [to] if to else [], "subject": " ".join(args["subject"].split()), "body": args["body"]}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    normalize_draft_entry({**entry, "state": "draft", "created_at": now, "updated_at": now})  # refused before anybody is asked
    return entry


def _unsigned(args: dict[str, Any]) -> dict[str, Any]:
    """ "[Your name]" at the end of a mail is a hole that nobody notices before it is sent."""
    if args.get("body"):
        args = {**args, "body": re.sub(r",?\s*(?:\[(?:(?:your|my|the)[ _])?(?:(?:full|first|owner'?s?|sender'?s?|user'?s?)[ _])?(?:name|owner|sender|signature|user)\]|\{(?:owner|name|your_name)\}|<(?:your )?name>)\.?\s*$", "", args["body"], flags=re.I) or args["body"]}
    return args


def _letter_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    entry = _letter(ctx, args)
    name = args["to"].strip()
    who = f"{name}, without an address," if not entry["to"] else entry["to"][0] if "@" in name else f"{name} ({entry['to'][0]})"
    return {"mutates": True, "effect": f"put a draft to {who} into your outbox. Nothing is sent", "subject": entry["subject"], "body": entry["body"]}


def _letter_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    made = ctx.drafts.add(**_letter(ctx, args))
    return {"id": made["id"], "to": made["to"], "subject": made["subject"]}


def _said_of_change(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    item = output["item"]
    if item["kind"] == "item" and re.search(r'"with"\s*:\s*""', str(args.get("fields") or "")):
        return f"{item['title']} is back with you."
    said = _changed_answer(ctx, args, output)
    try:
        fields = json.loads(args.get("fields") or "{}")
    except (TypeError, ValueError):
        fields = {}
    # "It is for two" was answered with the time it cooks. What the usual line does not show is said by its name.
    unsaid = [f"{name.replace('_', ' ')}: {value:g}" if isinstance(value, float) else f"{name.replace('_', ' ')}: {value}" for name, value in fields.items() if isinstance(value, (str, int, float)) and str(value).strip() and str(value) not in said] if isinstance(fields, dict) else []
    if unsaid and not args.get("due") and not args.get("title") and len(unsaid) == len(fields) <= 3 and not re.search(r"\d,\d{3}", said):
        return f"Changed: {item['title']}, {', '.join(unsaid)}"
    return f"Changed: {said}"


def _letter_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    kept = ctx.drafts.get(output["id"])
    good = (kept["to"], kept["subject"], kept["state"]) == (output["to"], output["subject"], "draft")
    return VerificationResult(good, "the draft is in the outbox, not sent" if good else "what is stored differs")


def _redraft(args: dict[str, Any], ctx: CapabilityContext) -> tuple[dict[str, Any], dict[str, Any]]:
    """The draft and what becomes of it."""
    draft = _the_draft(ctx, args)
    if draft["state"] == "sent":
        raise CapabilityError(f"draft #{draft['id']} is sent already")
    new = {name: args[name] for name in ("subject", "body") if args.get(name) and args[name] != draft[name]}
    if args.get("to"):
        new["to"] = _letter(ctx, {"to": args["to"], "subject": draft["subject"], "body": draft["body"]})["to"]
        if not new["to"]:
            raise CapabilityError(f"no mail address is known for {args['to'].strip()}")
    if not new:
        raise CapabilityError("nothing of the draft would change. Give the whole new body, or the new subject")
    return draft, new


def _redraft_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    draft, new = _redraft(args, ctx)
    return {"mutates": True, "effect": f"change draft {draft['id']} to {', '.join(draft['to']) or 'nobody yet'}, {draft['subject']!r}, in your outbox. Nothing is sent", **new}


def _redraft_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    draft, new = _redraft(args, ctx)
    kept = ctx.drafts.edit(draft["id"], **new)
    return {"id": kept["id"], "to": kept["to"], "subject": kept["subject"], "sha256": kept["body_sha256"]}


def _the_draft(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.drafts is None:
        raise CapabilityError("drafts are not available here")
    if args.get("id"):
        return ctx.drafts.get(args["id"])
    waiting = [each for each in ctx.drafts.list() if each["state"] != "sent"]
    if not waiting:
        raise CapabilityError("no draft is waiting")
    return max(waiting, key=lambda each: each["id"])


def _mailto(draft: dict[str, Any]) -> str:
    more = {"cc": ",".join(draft["cc"]), "bcc": ",".join(draft["bcc"]), "subject": draft["subject"], "body": draft["body"].replace("\r\n", "\n").replace("\n", "\r\n")}
    address = f"mailto:{quote(','.join(draft['to']), safe='@,')}?" + "&".join(f"{name}={quote(value, safe='@,')}" for name, value in more.items() if value)
    if len(address) > 30_000:
        raise CapabilityError("this mail is too long to hand over. Copy it: sakura drafts show")
    return address


def _hand_over_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    draft = _the_draft(ctx, args)
    _mailto(draft)
    report = ctx.drafts.check(draft["id"], contacts=ctx.contacts)
    notes = [each["message"] for each in (*report["blockers"], *report["warnings"])] + ([f"attach yourself: {', '.join(Path(str(each)).name for each in draft['attachments'])}"] if draft["attachments"] else [])
    return {"mutates": True, "effect": f"open draft #{draft['id']} to {', '.join(draft['to']) or 'an address that you fill in'}, {draft['subject']!r}, in the mail program. You press Send there", **({"note": "; ".join(notes)} if notes else {})}


def _hand_over(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    draft = _the_draft(ctx, args)
    _start(ctx, ["open", _mailto(draft)], "the mail program")
    return {"id": draft["id"], "to": draft["to"], "sha256": draft["body_sha256"], "returncode": 0}


def _drop_draft(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    draft = _the_draft(ctx, args)
    ctx.drafts.delete(draft["id"])
    return {"id": draft["id"], "to": draft["to"]}


def _end_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    item = ctx.records.find(args["what"])
    how = item["fields"].get("cancel")
    warn = {"note": "this only ends it in your records. The company still has to be told" + (f": {how}" if how else "")} if item["kind"] == "subscription" else {}
    return {"mutates": True, "effect": f"close the {KINDS[item['kind']].id} #{item['id']} {item['title']} in your records, so that it is no longer due", **warn}


def _end(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    item = ctx.records.close(ctx.records.find(args["what"])["id"])
    return {"id": item["id"], "title": item["title"], "kind": item["kind"], "cancel": item["fields"].get("cancel", "")}


def _ended(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = bool(ctx.records.get(output["id"])["closed_at"])
    return VerificationResult(good, "it is closed" if good else "it is still open")


def _end_said(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    said = f"{output['title']} is closed in your records."
    return said + (" The company does not know yet" + (f": {output['cancel']}" if output["cancel"] else ", so cancel it there too") + "." if output["kind"] == "subscription" else "")


def doing_capabilities() -> list[Capability]:
    def make(name: str, says: str, args: dict[str, ArgSpec], effect: Any, run: Any, verify: Any, answer: Any, undo: str, phrases: tuple[str, ...]) -> Capability:
        return Capability(id=name, description=says, args=args, risk=frozenset({"modify"}), permission="change what you keep in Sakura", idempotency="not safe to repeat", rollback=undo,
                          preview_fn=_guard(effect), run_fn=_guard(run), verify_fn=verify, answer_fn=answer, timeout_s=10.0, on_shelf=True, model_local_only=True, log_fn=_quiet, phrases=phrases)

    def look(name: str, says: str, args: dict[str, ArgSpec], effect: str, run: Any, answer: Any, examples: Any, phrases: tuple[str, ...]) -> Capability:
        return Capability(id=name, description=says, args=args, risk=frozenset({"read"}), permission=effect, idempotency="read-only; safe to retry", rollback="none needed (read-only)",
                          preview_fn=lambda given, ctx: {"mutates": False, "effect": effect}, run_fn=_guard(run), answer_fn=answer, timeout_s=10.0, on_shelf=True, model_local_only=True, log_fn=_quiet,
                          verify_fn=lambda ctx, given, output: VerificationResult(isinstance(output.get("items"), list), "read"), examples=examples, phrases=phrases)

    return [
        *amend_capabilities(make, look),
        look("reminder.list", "Which reminders and alarms are set, what is planned with time.later, and when each comes.", {}, "read your reminders", lambda ctx, args: {"items": sorted([*_coming(ctx)[:50], *planned_acts(ctx)], key=lambda each: each["at"])},
             lambda ctx, args, output: [f"- {_local(each['at'])}: {each['message']}{', every ' + each['every'] if each.get('every') else ''}{' except on public holidays' if each.get('no_holidays') else ''}{_last_day(each)}" for each in output["items"]] or ["No reminder is set."],
             (("what reminders do I have", {}), ("show my reminders", {}), ("which reminders are set", {}), ("list my reminders", {}), ("what have you planned", {})), ("reminders", "reminder", "what is planned", "planned")),
        look("files.recent", "The newest files in the owner's Downloads, Desktop, Documents or Pictures folder: \"the pdf I downloaded yesterday\". Names and times only.",
             {"folder": ArgSpec("str", "which one, or all, else Downloads", choices=(*PLACES, EVERYWHERE)), "ending": ArgSpec("str", "only this kind, such as pdf", pattern=r"\.?[A-Za-z0-9]{1,8}"),
              "words": ArgSpec("str", "only names with these words", max_length=100), "days": ArgSpec("int", "not older than this, else 30", min_value=1, max_value=3660)},
             "read names of files", _recent, lambda ctx, args, output: [f"- {each['name']}, {_local(each['at'])}, in {Path(each['path']).parent.name}" for each in output["items"]] or [f"Nothing like that is in {output['folder']}."],
             (("what did I download last", {}), ("show my latest downloads", {}), ("what did I download today", {"days": 1})), ("downloaded", "download", "newest file", "latest file", "recent files", "screenshot")),
        make("reminder.set", "Remind the owner of something at a time: a message pops up then. Also every day, week, month or year, such as a medicine at eight. For \"remind me to ...\", not the calendar.",
             {"message": ArgSpec("str", "what to be reminded of, in the owner's words and in the language of this request. A date in it as a date: \"tomorrow\" would be wrong on the day it comes", required=True, max_length=500), "when": ArgSpec("str", "tomorrow 9am, at 19:00, +20m or 2026-12-31 18:00", required=True, max_length=40),
              "every": ArgSpec("str", "only when it repeats: hour, 2 hours, hour on weekdays, day, 3 days, weekday (Monday to Friday), week, 2 weeks, month (when is its next date), year, or days: mon,thu", pattern=HOW_OFTEN, max_length=80),
              "between": ArgSpec("str", "only for hours or minutes: the hours of the day in which it comes, 09:00-17:00", pattern=r"\d{1,2}:\d{2}-\d{1,2}:\d{2}"),
              "until": ArgSpec("str", "only with every, when it shall end (\"for five days\", \"until Friday\"): 5 days, 2 weeks, 10 times, friday or 2027-01-05; 18:00 for every hour until six today", max_length=30),
              "alarm": ArgSpec("bool", "it rings until it is stopped: for \"wake me up\" and \"set an alarm\""),
              "no_holidays": ArgSpec("bool", "only with every: it does not come on public holidays")},
             _remind_effect, _remind, _reminded,
             lambda ctx, args, output: f"{'The alarm rings' if args.get('alarm') else 'I will remind you'} {_often(args)}on {_local(output['at'])}{', for the last time on ' + _local(output['last']) if output.get('last') else ''}: {output['message']}{'. ' + left_out(args) if args.get('no_holidays') else ''}{'. Leave the computer on and awake' if args.get('alarm') else ''}{'. But it cannot come yet: ' + output['it_will_not_come_yet'].removesuffix('. Tell the owner') if output.get('it_will_not_come_yet') else ''}", "sakura jobs cancel ID", ("remind me", "reminder", "alarm", "wake me", "सम्झाऊ", "सम्झाउनु", "samjhau")),
        make("reminder.move", "Move a reminder that is set to another time or other days: \"not on Friday\" is every mon,tue,wed,thu.",
             {"only": ArgSpec("str", "of one that repeats only the time on this day, and the others stay: tomorrow, friday, a date, or next for the coming one", max_length=30),
              "what": ArgSpec("str", "words of the reminder, or its number", required=True, max_length=300), "when": ArgSpec("str", "9am for the same day, or tomorrow 9am, +20m, 2026-12-31 18:00", max_length=40),
              "every": ArgSpec("str", "all days it comes on from now on, or 2 hours", pattern=HOW_OFTEN, max_length=80),
              "between": ArgSpec("str", "for hours: the hours of the day in which it comes, 09:00-16:00", pattern=r"\d{1,2}:\d{2}-\d{1,2}:\d{2}")},
             _put_effect,
             _put, _was_put, _put_said, "move it back the same way", ("move the reminder", "remind me later", "change the reminder", "make it", "instead")),
        make("reminder.cancel", "Cancel a reminder that is set, or skip one time of it.",
             {"all": ArgSpec("bool", "every reminder that the words fit, when several do"), "only": ArgSpec("str", "of one that repeats only the time on this day, and the others stay: tomorrow, friday, a date, or next for the coming one", max_length=30),
              "what": ArgSpec("str", "words of the reminder, or its number", required=True, max_length=300)},
             _drop_effect,
             _drop, _dropped, lambda ctx, args, output: f"Cancelled {len(output['cancelled'])} reminders: " + "; ".join(dict.fromkeys(each["message"] for each in output["cancelled"])) if output.get("cancelled") else f"Skipped once, on {_local(output['skipped'])}: {output['message']}. It comes next on {_local(output['next'])}" if output.get("next") else f"Cancelled: {output['message']}{', every ' + output['every'] if output.get('every') else ''}{'. Another one is still set: ' + '; '.join(each.rpartition(', ')[0] for each in output['still_set']) if output.get('still_set') else ''}", "set it again", ("skip", "cancel the reminder", "delete the reminder", "don't remind me", "drop", "stop reminding")),
        make("money.spent", "Write down money that was spent: \"I spent 350 rupees on a taxi\". To correct one that is noted, money.correct.",
             {"amount": ArgSpec("str", "the number", required=True, max_length=30), "what": ArgSpec("str", "on what", required=True, max_length=200),
              "currency": ArgSpec("str", "three letters, else NPR", pattern=r"[A-Za-z]{3}"), "day": ArgSpec("str", "when it was not today", max_length=30)},
             lambda args, ctx: {"mutates": True, "effect": (lambda each: f"note {money(Decimal(each['amount']), each['currency'])} for {each['note']}, spent on {each['spent_on']}")(_expense(args))}, _spend, _spent,
             lambda ctx, args, output: f"Noted: {money(Decimal(output['expense']['amount']), output['expense']['currency'])} for {output['expense']['note']}.", "sakura capture expenses --drop ID", ("spent", "expense", "i paid for", "bought", "खर्च")),
        make("money.correct", "Correct an expense that is noted already: \"sorry, that was 400\". Never note it a second time with money.spent.",
             {"what": ArgSpec("str", "words of the expense, such as taxi, or its number", required=True, max_length=200), "amount": ArgSpec("str", "the right amount", max_length=30), "note": ArgSpec("str", "what it was for", max_length=200),
              "currency": ArgSpec("str", "three letters", pattern=r"[A-Za-z]{3}"), "day": ArgSpec("str", "the right day", max_length=30)},
             _correct_effect, _correct, _spent, lambda ctx, args, output: f"It says now: {_cost(output['expense'])}.", "sakura undo", ("that was", "wrong amount", "correct the expense", "not that much", "i meant")),
        make("money.forget", "Take out an expense that was noted by mistake.",
             {"what": ArgSpec("str", "words of the expense, or its number", required=True, max_length=200)},
             lambda args, ctx: {"mutates": True, "effect": f"take out the expense of {_cost(_that_expense(ctx, args['what']))}"}, _forget_expense, _forgotten,
             lambda ctx, args, output: f"Taken out: {_cost(output['expense'])}.", "none: note it again", ("delete the expense", "remove the expense")),
        make("todo.board_add", "Put things on a shared list, such as Shopping. For things to buy, not a task. All that a dish or a trip needs in one call.",
             {"what": ArgSpec("str", "the first thing", required=True, max_length=300), "more": ArgSpec("list[str]", "all the other things for this list", max_items=40), "name": ArgSpec("str", "which list, such as Shopping", required=True, max_length=60)},
             _list_effect, _on_list, _listed, lambda ctx, args, output: f"{output['name']}: {', '.join(output['open'])}", "tick it: sakura board NAME --done WHAT", ("shopping list", "on my list", "to buy")),
        make("todo.board_done", "Tick something off a shared list, such as Shopping, once it is bought or taken care of, or take it off because it is not wanted.",
             {"what": ArgSpec("str", "the item to tick off, or everything", required=True, max_length=300), "name": ArgSpec("str", "which list; the only one if left out", max_length=60)},
             _off_effect, _off_list, _off_kept, lambda ctx, args, output: f"{output['name']}: ticked off {', '.join(output['done'])}" + (f"; still open {', '.join(output['open'])}" if output["open"] else "; the list is clear"),
             "add it again: sakura board NAME --add WHAT", ("tick off the list", "take off the list", "remove from the list", "cross off the list", "bought the", "got the", "already have the")),
        replace(make("drafts.write", "Write a mail to somebody as a draft for the owner's outbox. It is not sent. A landlord or a boss needs no name and no address: to=\"Landlord\". The text has only what the owner told.",
             {"to": ArgSpec("str", "a contact's name or a mail address; a name without a known address is fine", required=True, max_length=300), "subject": ArgSpec("str", "the subject", required=True, max_length=200), "body": ArgSpec("text", "the whole mail", required=True, max_length=20_000)},
             _letter_effect, _letter_run, _letter_kept, lambda ctx, args, output: f"Draft #{output['id']} to {output['to'][0] if output['to'] else args['to'].strip()} waits in the outbox{'' if output['to'] else '. No address is known, so you fill it in there'}. To send it, say: open the draft. To read it: sakura drafts show {output['id']}", "sakura drafts delete ID", ("write a mail", "write an email", "reply to", "tell them")), normalize_fn=_unsigned, binding_fn=_guard(lambda args, ctx: "\n".join(_letter(ctx, args)["to"]))),
        replace(make("drafts.change", "Change the text, subject or address of a draft that waits: \"make it more friendly\", \"add that I am sorry\". Never write a second one for that.",
             {"id": ArgSpec("int", "which draft; the newest if left out", min_value=1), "body": ArgSpec("text", "the whole new mail", max_length=20_000), "subject": ArgSpec("str", "a new subject", max_length=200),
              "to": ArgSpec("str", "somebody else: a contact's name or a mail address", max_length=300)},
             _redraft_effect, _redraft_run, lambda ctx, args, output: VerificationResult(ctx.drafts.get(output["id"])["body_sha256"] == output["sha256"], "the outbox holds the new text"),
             lambda ctx, args, output: "The draft is changed. To send it, say: open the draft.", "?undo", ("change the draft", "change the mail", "make it shorter", "make it more friendly", "rewrite the mail")), normalize_fn=_unsigned),
        make("drafts.open", "Open a draft in the owner's mail program, where the owner reads it and presses Send. Sakura itself sends no mail.",
             {"id": ArgSpec("int", "which draft; the newest if left out", min_value=1)}, _hand_over_effect, _hand_over,
             lambda ctx, args, output: VerificationResult(output["returncode"] == 0 and ctx.drafts.get(output["id"])["body_sha256"] == output["sha256"], "the mail program took it"),
             lambda ctx, args, output: "The mail is open in your mail program. Read it, and press Send there.", "close the window without sending", ("send the mail", "send it", "send the draft", "open the draft")),
        replace(make("drafts.delete", "Delete a draft that waits in the outbox, for good.", {"id": ArgSpec("int", "its number, as drafts.queue shows it", required=True, min_value=1)},
             lambda args, ctx: (lambda draft: {"mutates": True, "effect": f"delete for good draft #{draft['id']} to {', '.join(draft['to'])}, {draft['subject']!r}"})(_the_draft(ctx, args)), _drop_draft,
             lambda ctx, args, output: VerificationResult(all(each["id"] != output["id"] for each in ctx.drafts.list()), "looked in the outbox"),
             lambda ctx, args, output: f"The draft to {', '.join(output['to'])} is deleted.", "none: it is deleted for good", ("delete the draft", "throw away the draft", "discard the mail")), risk=frozenset({"modify", "irreversible"})),
        make("records.edit", "Change a record: move a task or bill to another day, a new title, amount or place.",
             {"what": ArgSpec("str", "its title or number", required=True, max_length=200), "due": ArgSpec("str", "the new day: monday, tomorrow, +3d or 2026-12-31", max_length=30),
              "title": ArgSpec("str", "a new title", max_length=200), "fields": ArgSpec("text", 'only the fields that change, as JSON, such as {"amount": 1600}', max_length=4000, as_json=True)},
             _change_effect, _changed, _change_kept, _said_of_change, "change it back the same way", ("move", "postpone", "put off", "change", "rename")),
        make("contacts.edit", "Set a phone number, mail address, birthday, job or note for a person, or that the user spoke with them. A relative needs no name: who=\"Mother\". A name that is new begins a contact; otherwise the old number stays behind the new one.",
             {"who": ArgSpec("str", "the person's name", required=True, max_length=200), "field": ArgSpec("str", "what changes", required=True, choices=tuple(PERSON)),
              "value": ArgSpec("str", "the new value; a birthday as MM-DD; for last_spoke the day, such as today or yesterday", required=True, max_length=500), "replace": ArgSpec("bool", "the old number, address or note is wrong and goes")},
             _person_effect, _person_run, _person_kept, lambda ctx, args, output: _spoke_said(output) if "last_contacted" in output["new"] else (f"New contact {output['name']}: " if output.get("made") else f"{output['name']}: ") + "; ".join(f"{key} {_told(key, value)}" for key, value in output["new"].items()),
             "sakura contacts delete ID", ("new number", "new email", "moved to", "changed", "number is", "add a contact")),
        replace(make("contacts.remove", "Delete a person from the owner's contacts for good, with number, mail address and notes.",
             {"who": ArgSpec("str", "the person's name", required=True, max_length=200)}, _person_goes, _person_gone, _person_is_gone, lambda ctx, args, output: f"{output['name']} is no longer in your contacts.",
             "none: it is deleted for good", ("delete the contact", "remove from my contacts", "remove from contacts", "delete contact")), risk=frozenset({"modify", "irreversible"})),
        make("records.close", "End a record without its being done: a task that is deleted or dropped, a cancelled subscription, a habit that is given up, something sold. What was done or paid is records.log.",
             {"what": ArgSpec("str", "its title or number", required=True, max_length=200)}, _end_effect, _end, _ended, _end_said, "sakura records reopen ID", ("cancel", "unsubscribe", "close", "no longer")),
    ]
