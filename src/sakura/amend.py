"""What people say when plans change: an event moves or is off, a note should go, something was not done after all.

The calendar's own tools want the UID of an event, which nobody knows. These take its name. See `doing.py` for the frame around them.
"""

import re
from contextlib import suppress
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .goals import HORIZONS
from .records import parse_day
from .verify import VerificationResult

_NOISE = {"next", "upcoming", "the", "a", "an", "my", "with", "event", "appointment", "meeting", "note", "about", "that", "is", "to", "on", "at", "from", "this", "of"}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold())) - _NOISE


def _one(rows: list[dict[str, Any]], what: str, name: Callable[[dict[str, Any]], str], thing: str) -> dict[str, Any]:
    want = _words(what) or set(re.findall(r"[^\W_]+", what.casefold()))
    found = [each for each in rows if want and want <= set(re.findall(r"[^\W_]+", name(each).casefold()))]
    if len(found) != 1:
        some = "; ".join(name(each)[:80] for each in (found or rows)[:8])
        raise CapabilityError(f"{'several' if found else 'no'} {thing} fit {what!r}" + (f": {some}" if some else ""))
    return found[0]


def _calendar(ctx: CapabilityContext) -> Any:
    if ctx.calendar is None:
        raise CapabilityError("the calendar is not available here")
    return ctx.calendar


def _events(ctx: CapabilityContext, args: dict[str, Any]) -> list[dict[str, Any]]:
    today = city_today()
    first = parse_day(args["from_day"], today) if args.get("from_day") else today
    last = parse_day(args["to_day"], today) if args.get("to_day") else first if args.get("from_day") else today + timedelta(days=7)
    if last < first:
        raise CapabilityError("the last day is before the first")
    rows = [_shown(each) for each in _calendar(ctx).list_events(from_date=first.isoformat(), to_date=last.isoformat())]
    return [{"day": _day_name(datetime.fromisoformat(each["start"]).date(), today), **each} for each in rows]


def _trips(ctx: CapabilityContext, args: dict[str, Any]) -> list[dict[str, Any]]:
    """Trips that touch these days. They are kept with the records, and a calendar without them would call the days free."""
    if ctx.records is None:
        return []
    today = city_today()
    first = parse_day(args["from_day"], today) if args.get("from_day") else today
    last = parse_day(args["to_day"], today) if args.get("to_day") else first if args.get("from_day") else today + timedelta(days=7)
    return [{"title": each["title"], "from": each["fields"]["from"], "until": each["fields"]["until"]} for each in ctx.records.list("trip")
            if not each["closed_at"] and each["fields"]["from"] <= last.isoformat() and each["fields"]["until"] >= first.isoformat()]


def _day_name(day: date, today: date) -> str:
    """So that no model has to work out which day is tomorrow."""
    return {-1: "yesterday", 0: "today", 1: "tomorrow"}.get((day - today).days, f"{day:%A}")


def _shown(event: dict[str, Any]) -> dict[str, Any]:
    return {"title": event["summary"], "start": event["start_local"], "end": event["end_local"], **({"place": event["location"]} if event.get("location") else {}), "uid": event["uid"]}


def _said(event: dict[str, Any]) -> str:
    start, end = (datetime.fromisoformat(event[key]) for key in ("start", "end"))
    return f"{start:%A %-d %B}{'' if start.year == city_today().year else f' {start.year}'}, {start:%H:%M} to {end:%H:%M}"


def _near(event: dict[str, Any]) -> str:
    """`tomorrow, `: people name a day this way, too. Nothing for a day further off."""
    name = _day_name(datetime.fromisoformat(event["start"]).date(), city_today())
    return f"{name}, " if name in ("today", "tomorrow") else ""


def _in_words(what: str) -> str:
    """"Gym on 2026-12-31" and a line of a listing, with its ID cut off, in the words that name an event here."""
    def day(match: re.Match[str]) -> str:
        with suppress(ValueError):
            return f"{date.fromisoformat(match[0]):%A %-d %B}"
        return match[0]

    return re.sub(rf"\b{city_today().year}\b", "", re.sub(r"\b\d{4}-\d\d-\d\d\b", day, re.sub(r"\[[^\]]*\]?$", "", what)))


def _event(ctx: CapabilityContext, what: str) -> dict[str, Any]:
    uid, what = what, _in_words(what)
    now = datetime.now(timezone.utc)
    coming = [_shown(each) for each in _calendar(ctx).list_events(from_date=city_today().isoformat()) if datetime.fromisoformat(each["end"]) > now]
    named = [each for each in coming if _words(what) and _words(what) <= set(re.findall(r"[^\W_]+", f"{each['title']} {_near(each)} {_said(each)}".casefold()))]
    if named and "#" in named[0]["uid"] and len({each["uid"].partition("#")[0] for each in named}) == 1:
        return named[0]  # the next time of one that repeats
    exact = [each for each in named if " ".join(each["title"].split()).casefold() == " ".join(what.split()).casefold()]
    if len(exact) == 1:
        return exact[0]  # "Dentist", when there is a "Dentist checkup" too
    return next((each for each in coming if each["uid"] == uid), None) or _one(coming, what, lambda each: f"{each['title']}, {_near(each)}{_said(each)} [{each['uid']}]", "coming events")


def _moved(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[dict[str, Any], datetime, datetime]:
    old = _event(ctx, args["what"])
    start, end = (datetime.fromisoformat(old[key]) for key in ("start", "end"))
    if not any(args.get(each) for each in ("day", "time", "minutes", "place", "title")):
        raise CapabilityError("say what is new: the day, the time, the length in minutes, the place or the title")
    if args.get("all") and (args.get("place") or args.get("title")):
        raise CapabilityError("the place and the title can only be changed for one time of an event that repeats")
    day = parse_day(args["day"], city_today()) if args.get("day") else start.date()
    clock = [int(each) for each in args["time"].split(":")] if args.get("time") else [start.hour, start.minute]
    if clock[0] > 23 or clock[1] > 59:
        raise CapabilityError("the time is given as 14:30")
    new = start.replace(year=day.year, month=day.month, day=day.day, hour=clock[0], minute=clock[1])
    if new != start and new <= datetime.now(timezone.utc):
        raise CapabilityError(f"{new:%A %-d %B, %H:%M} is over already")
    return old, new, new + (timedelta(minutes=args["minutes"]) if args.get("minutes") else end - start)


def its_reminders(ctx: CapabilityContext, event: dict[str, Any]) -> list[dict[str, Any]]:
    """The reminders that begin with the name of this event and come in the week before it: "Dentist at 15:00". One that only mentions it, "call the dentist", is a thing of its own."""
    if ctx.app is None:
        return []
    start, name = datetime.fromisoformat(event["start"]), re.escape(" ".join(event["title"].split()))
    says = re.compile(rf"(?:reminder: ?)?(?:the |my )?{name}(?:,? (?:is |starts |begins )?(?:at (?:\d+|noon|midnight|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)|in (?:\d+|an?|one|two|half an) (?:minute|hour|day)|(?:on )?(?:today|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day))\b.*|[.!:,(].*)?", re.I | re.S)
    return [each for each in ctx.app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder" and not each["interval_seconds"] and not each["payload"].get("alarm") and not each["payload"].get("month_day")
            and says.fullmatch(" ".join(str(each["payload"]["message"]).split())) and start - timedelta(days=1 if "#" in event["uid"] else 7) <= datetime.fromisoformat(each["due_at"]) <= start]


def _told_reminders(rows: list[dict[str, Any]], verb: str) -> str:
    if not rows:
        return ""
    times = " and ".join(f"{datetime.fromisoformat(each['due_at']).astimezone():%A %-d %B, %H:%M}" for each in rows)
    return f" {'Its reminder' if len(rows) == 1 else 'Its reminders'} of {times} {verb}."


def _now_says(text: str, old: datetime, new: datetime) -> str:
    """The text of a reminder with the new day and time of its event in it."""
    text = re.sub(rf"\b{old:%A}\b", f"{new:%A}", text, flags=re.I) if old.date() != new.date() else text
    if (old.hour, old.minute) != (new.hour, new.minute):
        half = f"{old:%-I}" + (rf"(?::{old:%M})?" if not old.minute else f":{old:%M}") + rf" ?{'p' if old.hour >= 12 else 'a'}\.?m\b\.?"
        text = re.sub(rf"\b(?:{half}|0?{old.hour}:{old:%M}\b(?! ?[ap]\.?m))", f"{new:%H:%M}", text, flags=re.I)
    return text


def _new_place(args: dict[str, Any]) -> dict[str, str]:
    return {name: args[key].strip() for key, name in (("place", "location"), ("title", "summary")) if args.get(key)}


def _move_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    old, start, end = _moved(ctx, args)
    more = [f"{'its place is' if key == 'place' else 'it is called'} {args[key].strip()}" for key in ("place", "title") if args.get(key)]
    if start.isoformat() == datetime.fromisoformat(old["start"]).isoformat():
        length = [f"it ends at {end:%H:%M}"] if args.get("minutes") else []
        return {"mutates": True, "effect": f"change {old['title']!r} on {_said(old)}: {', '.join([*length, *more]) or 'nothing new'}{_how_many(old, args)}. Nobody else is told"}
    return {"mutates": True, "effect": f"move {old['title']!r} from {_said(old)} to {start:%A %-d %B, %H:%M} to {end:%H:%M}{''.join(f', {each}' for each in more)}{_how_many(old, args)}.{_told_reminders(its_reminders(ctx, old), 'moves with it')} Nobody else is told"}


def _move(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    old, start, end = _moved(ctx, args)
    before, theirs, was = ctx.calendar.as_it_is(), its_reminders(ctx, old), datetime.fromisoformat(old["start"])
    if "#" in old["uid"] and args.get("all"):
        event = _shown(ctx.calendar.from_now_on(old["uid"], start.isoformat(), end.isoformat()))
    elif "#" in old["uid"]:  # only this time of one that repeats
        whole = ctx.calendar.skip(old["uid"])
        event = _shown(ctx.calendar.add_event(**{"summary": whole["summary"], "location": whole["location"], **_new_place(args)}, start=start.isoformat(), end=end.isoformat(), description=whole["description"]))
    else:
        event = _shown(ctx.calendar.edit_event(old["uid"], start=start.isoformat(), end=end.isoformat(), **_new_place(args)))
    for each in theirs if start != was else []:
        due = datetime.fromisoformat(each["due_at"]) + (start - was)
        if due > datetime.now(timezone.utc):
            keep = each["payload"]
            ctx.app.jobs.submit_reminder(_now_says(keep["message"], was, start), due_at=due.astimezone(timezone.utc).isoformat(timespec="seconds"), nag_seconds=keep.get("nag"), phone=bool(keep.get("phone")))
        ctx.app.jobs.cancel(each["id"])
    return {"event": event, **({"reminders_moved": len(theirs)} if theirs and start != was else {}), "_undo": [{"kind": "file_restore", "path": str(ctx.calendar.path), "content": before}], "_undo_summary": f"move {old['title']!r} to {_said(event)}" if event["start"] != old["start"] else f"change {old['title']!r} on {_said(event)}"}


def _was_moved(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = _shown(ctx.calendar.get_event(output["event"]["uid"])) == output["event"]
    return VerificationResult(good, "it is in the calendar at the new time" if good else "the calendar says something else")


def _how_many(old: dict[str, Any], args: dict[str, Any]) -> str:
    return "" if "#" not in old["uid"] else ", and every later time the same way" if args.get("all") else ", only this one time"


def _which_times(old: dict[str, Any], args: dict[str, Any]) -> str:
    if "#" not in old["uid"]:
        return f"on {_said(old)}"
    return "with all its times, past and coming," if args.get("all") else f"on {_said(old)}, only this one time,"


def _cancel(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    old, before = _event(ctx, args["what"]), ctx.calendar.as_it_is()
    theirs = its_reminders(ctx, old)
    if "#" in old["uid"] and not args.get("all"):
        ctx.calendar.skip(old["uid"])
    else:
        ctx.calendar.delete_event(old["uid"].partition("#")[0])
    for each in theirs:
        ctx.app.jobs.cancel(each["id"])
    return {"event": old, **({"reminders_cancelled": len(theirs)} if theirs else {}), "_undo": [{"kind": "file_restore", "path": str(ctx.calendar.path), "content": before}], "_undo_summary": f"take {old['title']!r} out of the calendar"}


def _was_cancelled(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    uid = output["event"]["uid"]
    good = all(each["uid"] != uid and not (args.get("all") and each["uid"].partition("#")[0] == uid.partition("#")[0]) for each in ctx.calendar.list_events())
    return VerificationResult(good, "it is out of the calendar" if good else "it is still in the calendar")


def _note(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.memory is None:
        raise CapabilityError("notes are not available here")
    rows = [each for each in ctx.memory.list() if each.get("sensitivity") != "sensitive"]
    number = args["what"].strip().lstrip("#")
    return next((each for each in rows if str(each["id"]) == number), None) or _one(rows, args["what"], lambda each: str(each["content"]), "notes")


def _forget(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    note = _note(ctx, args)
    ctx.memory.delete(note["id"])
    return {"id": note["id"], "content": note["content"]}


def _forgotten(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = all(each["id"] != output["id"] for each in ctx.memory.list(include_expired=True))
    return VerificationResult(good, "the note is gone" if good else "the note is still there")


def _rewrite(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    note = _note(ctx, args)
    return {"id": note["id"], "before": note["content"], "content": ctx.memory.edit(note["id"], args["text"])["content"]}


def _rewritten(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = ctx.memory.get(output["id"])["content"] == output["content"]
    return VerificationResult(good, "the note has the new text" if good else "the note says something else")


def _entry(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    if ctx.records is None:
        raise CapabilityError("records are not available here")
    item = ctx.records.find(args["what"])
    log = ctx.records.log_of(item["id"])
    if not log:
        raise CapabilityError(f"nothing is logged for {item['title']}")
    return item, max(log, key=lambda each: each["id"])


def _entry_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    item, last = _entry(ctx, args)
    more = "".join(f", {each}" for each in (last["value"], last["note"]) if each not in (None, ""))
    return {"mutates": True, "effect": f"take back the newest entry of the {item['kind']} #{item['id']} {item['title']}: {last['on_date']}{more}", "entry": last["id"]}


def _unlog(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    item, last = _entry(ctx, args)
    ctx.records.unlog(last["id"])
    return {"id": item["id"], "title": item["title"], "entry": last["id"], "on_date": last["on_date"]}


def _unlogged(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = all(each["id"] != output["entry"] for each in ctx.records.log_of(output["id"]))
    return VerificationResult(good, "the entry is gone" if good else "the entry is still there")


def _goal(args: dict[str, Any]) -> dict[str, Any]:
    until = parse_day(args["until"], city_today()).isoformat() if args.get("until") else None
    if until and date.fromisoformat(until) < city_today():
        raise CapabilityError("that day is over already")
    return {"title": " ".join(args["title"].split()), "horizon": args.get("horizon", "year"), "target_date": until}


def _add_goal(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.goals is None:
        raise CapabilityError("goals are not available here")
    made = ctx.goals.add(**_goal(args))
    return {key: made[key] for key in ("id", "title", "horizon", "target_date")}


def _goal_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    kept = ctx.goals.get(output["id"])
    good = all(kept[key] == value for key, value in output.items())
    return VerificationResult(good, "the goal is kept" if good else "what is stored differs")


def _awaited(args: dict[str, Any]) -> dict[str, Any]:
    until = parse_day(args["until"], city_today()).isoformat() if args.get("until") else None
    if until and date.fromisoformat(until) < city_today():
        raise CapabilityError("that day is over already")
    return {"person": " ".join(args["who"].split()), "question": " ".join(args["what"].split()), "sent_at": city_today().isoformat(), "expected_by": until}


def _await(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.waiting is None:
        raise CapabilityError("the list of open answers is not available here")
    wanted = _awaited(args)
    if any((each["person"].casefold(), each["question"].casefold()) == (wanted["person"].casefold(), wanted["question"].casefold()) for each in ctx.waiting.list()):
        raise CapabilityError("that is on the list already")
    made = ctx.waiting.add(**wanted)
    return {key: made[key] for key in ("id", "person", "question", "expected_by")}


def _awaiting(ctx: CapabilityContext, what: str) -> dict[str, Any]:
    return _one(ctx.waiting.list() if ctx.waiting is not None else [], what, lambda each: f"{each['person']}: {each['question']}", "open answers")


def _await_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    kept = ctx.waiting.get(output["id"])
    good = kept["state"] == "waiting" and all(kept[key] == value for key, value in output.items())
    return VerificationResult(good, "it is on the list" if good else "what is stored differs")


def _answered(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    done = ctx.waiting.answer(_awaiting(ctx, args["what"])["id"])
    return {key: done[key] for key in ("id", "person", "question")}


def _was_answered(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = ctx.waiting.get(output["id"])["state"] == "answered"
    return VerificationResult(good, "it is off the list" if good else "it is still on the list")


def amend_capabilities(make: Callable[..., Capability], look: Callable[..., Capability]) -> list[Capability]:
    def lasting(capability: Capability) -> Capability:
        return replace(capability, risk=frozenset({"modify", "irreversible"}))

    event = ArgSpec("str", "words of its title, with its day or time if there are several, or what is in [ ] behind it", required=True, max_length=300)
    return [
        look("calendar.list", "The events in the calendar with their titles and times: a day, this week, or between two days.",
             {"from_day": ArgSpec("str", "today, tomorrow, friday or 2026-12-31; else from today", max_length=30), "to_day": ArgSpec("str", "the last day; else that one day, or a week from today", max_length=30)},
             "read the calendar", lambda ctx, args: {"items": _events(ctx, args), **({"trips": trips} if (trips := _trips(ctx, args)) else {})}, lambda ctx, args, output: [f"- {_said(each)}: {each['title']}" for each in output["items"]] + [f"- {each['from']} to {each['until']}: {each['title']}, a trip" for each in output.get("trips", ())] or ["Nothing is in the calendar then."],
             (("what is in my calendar", {}), ("what is in my calendar tomorrow", {"from_day": "tomorrow"}), ("show my events", {}), ("what's on this week", {})), ("calendar", "events", "appointments", "this week", "busy", "free", "हप्ता")),
        make("calendar.move", "Change an event in the calendar: another day, time, length, place or title. What is not said stays as it is. Its own reminders move with it.",
             {"what": event, "day": ArgSpec("str", "the new day: wednesday, tomorrow or 2026-12-31", max_length=30), "time": ArgSpec("str", "the new time, 24 hours, as 14:30", pattern=r"\d{1,2}:\d{2}"),
              "minutes": ArgSpec("int", "how long it is now", min_value=5, max_value=1440), "place": ArgSpec("str", "where it is", max_length=200), "title": ArgSpec("str", "its new name", max_length=200),
              "all": ArgSpec("bool", "of an event that repeats, also every later time: \"from now on\", \"always\"")},
             _move_effect,
             _move, _was_moved, lambda ctx, args, output: f"{output['event']['title']} is now on {_said(output['event'])}{', and the same way every time after it' if args.get('all') and '#' in output['event']['uid'] else ''}{', at ' + output['event']['place'] if args.get('place') else ''}{', and its reminder moved with it' if output.get('reminders_moved') else ''}.", "?undo", ("move the appointment", "reschedule", "postpone the meeting", "move the event")),
        make("calendar.cancel", "Take an event out of the calendar, and its own reminders with it.", {"what": event, "all": ArgSpec("bool", "of an event that repeats, every time of it and not only the next one")},
             lambda args, ctx: (lambda old: {"mutates": True, "effect": f"take {old['title']!r} {_which_times(old, args)} out of the calendar.{_told_reminders(its_reminders(ctx, old), 'goes with it')} Nobody else is told"})(_event(ctx, args["what"])),
             _cancel, _was_cancelled, lambda ctx, args, output: f"{output['event']['title']} {_which_times(output['event'], args)} is out of the calendar{', and its reminder too' if output.get('reminders_cancelled') else ''}.", "?undo", ("cancel the meeting", "cancel the appointment", "delete the event")),
        make("memory.change", "Change the text of one of the owner's saved notes.", {"what": ArgSpec("str", "words of the note, or its number", required=True, max_length=300), "text": ArgSpec("str", "the whole new text", required=True, max_length=4000)},
             lambda args, ctx: (lambda note: {"mutates": True, "effect": f"change note {note['id']} from {str(note['content'])[:200]!r} to {args['text'][:200]!r}"})(_note(ctx, args)),
             _rewrite, _rewritten, lambda ctx, args, output: f"The note now says: {output['content']}", "change it back the same way", ("change the note", "edit my note", "correct the note", "update the note")),
        lasting(make("memory.forget", "Delete one of the owner's saved notes, for \"forget my ...\".", {"what": ArgSpec("str", "words of the note, or its number", required=True, max_length=300)},
                     lambda args, ctx: (lambda note: {"mutates": True, "effect": f"delete note {note['id']} for good: {str(note['content'])[:300]}"})(_note(ctx, args)),
                     _forget, _forgotten, lambda ctx, args, output: f"Note {output['id']} is deleted.", "none: it is deleted for good", ("forget", "delete the note", "delete my note", "remove from memory"))),
        lasting(make("records.unlog", "Take back what was logged last for a medicine, bill, habit or other record: \"I didn't take it after all\", \"I have not paid that\".",
                     {"what": ArgSpec("str", "the record's title or number", required=True, max_length=200)}, _entry_effect, _unlog, _unlogged,
                     lambda ctx, args, output: f"{output['title']}: the entry of {output['on_date']} is taken back.", "log it again", ("didn't", "did not", "after all", "actually no", "wrong entry", "take back"))),
        make("goals.add", "Begin a goal of the owner: \"I want to read 12 books this year\".",
             {"title": ArgSpec("str", "the goal", required=True, max_length=200), "until": ArgSpec("str", "the day it should be reached", max_length=30), "horizon": ArgSpec("str", "how far it goes, else year", choices=HORIZONS)},
             lambda args, ctx: (lambda goal: {"mutates": True, "effect": f"begin the goal {goal['title']!r}" + (f", until {date.fromisoformat(goal['target_date']):%-d %B %Y}" if goal["target_date"] else f", for the {goal['horizon']}")})(_goal(args)),
             _add_goal, _goal_kept, lambda ctx, args, output: f"Goal #{output['id']}: {output['title']}", "sakura goals delete ID", ("goal", "i want to", "resolution", "this year")),
        make("waiting.add", "Keep in mind that the owner waits for an answer: \"I am waiting for an answer from the landlord about the heating\". Nobody is written to.",
             {"who": ArgSpec("str", "who has to answer", required=True, max_length=120, pattern=r".*\S.*"), "what": ArgSpec("str", "about what, in a few words", required=True, max_length=300, pattern=r".*\S.*"), "until": ArgSpec("str", "the day the answer should come, if they said one", max_length=30)},
             lambda args, ctx: (lambda one: {"mutates": True, "effect": f"note that you wait for {one['person']}: {one['question']}" + (f", until {date.fromisoformat(one['expected_by']):%-d %B %Y}" if one["expected_by"] else "")})(_awaited(args)),
             _await, _await_kept, lambda ctx, args, output: f"Noted, you wait for {output['person']}: {output['question']}", "?undo", ("waiting for", "wait for an answer", "has not answered", "has not replied")),
        make("waiting.answered", "Take something off the list of open answers, because it came.", {"what": ArgSpec("str", "who answered, or words of what it was about", required=True, max_length=200, pattern=r".*\S.*")},
             lambda args, ctx: (lambda one: {"mutates": True, "effect": f"take off the list of open answers: {one['person']}: {one['question']}"})(_awaiting(ctx, args["what"])),
             _answered, _was_answered, lambda ctx, args, output: f"{output['person']} has answered: {output['question']}. It is off the list.", "?undo", ("answered", "replied", "got an answer", "got back to me")),
    ]
