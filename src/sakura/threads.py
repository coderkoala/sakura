"""The days ahead, what to write down after a meeting, a check of the calendar file, and old notes that fit what you do now."""

import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .calendar import CalendarError, _blocks, _read_block, _unfold, rule_dates
from .contacts import city_today
from .db import local_day
from .focus import State, look_ahead, open_tasks
from .history import _shown, _sorted, _words, everything
from .history import search as search_all
from .jobs import next_time
from .nepal import today_events
from .records import RecordError

COMMON = frozenset("about after again also and are but can did does for from had has have her him his how into its just like more not now off one our out over some than that the their them then there they this "
                   "was way were what when where which who why will with you your und der die das".split())
LEARNED = ("lesson", "highlight", "decision", "answer")


# ---------------------------------------------------------------------------
# the calendar


def lint(store: Any, now: datetime) -> list[dict[str, str]]:
    """What is wrong or old in the calendar file. Each event is read alone, so one bad event does not hide the others."""
    text, zone = store.raw_text() or "", store.zone(None)[0]
    out: list[dict[str, str]] = []
    seen: Counter[tuple[str, str]] = Counter()
    ids: Counter[tuple[str, Any]] = Counter()
    for is_event, lines in _blocks(text):
        if not is_event:
            continue
        title = next((line.partition(":")[2] for line in _unfold("\n".join(lines)) if re.match(r"SUMMARY[;:]", line)), "(untitled)")
        try:
            if lines[-1].strip() != "END:VEVENT":
                raise CalendarError("the event has no end")
            event = _read_block(lines, zone)
        except CalendarError as exc:
            out.append({"event": title, "wrong": f"cannot be read, and hides the whole calendar: {exc}", "uid": ""})
            continue
        start, title = datetime.fromisoformat(event["start"]), event["summary"]
        ids[(event["uid"], event.get("instead_of"))] += 1
        if ids[(event["uid"], event.get("instead_of"))] == 2:
            out.append({"event": title, "wrong": "has the same UID as another one, which hides the whole calendar", "uid": event["uid"]})
        if "instead_of" not in event:
            seen[(title.lower(), event["start"])] += 1
            if seen[(title.lower(), event["start"])] == 2:
                out.append({"event": title, "wrong": f"is there twice at {start.astimezone(zone):%Y-%m-%d %H:%M}", "uid": event["uid"]})
        if "repeats" in event:
            dates = rule_dates(event["repeats"], start.astimezone(event["_zone"]), now + timedelta(days=400))
            if dates is None:
                out.append({"event": title, "wrong": f"repeats in a way I do not understand, so only the first one shows: {event['repeats']}", "uid": event["uid"]})
            elif dates and dates[-1] < now - timedelta(days=30):
                out.append({"event": title, "wrong": f"ended on {dates[-1]:%Y-%m-%d} and can go", "uid": event["uid"]})
            elif now - start > timedelta(days=730) and not re.search(r"UNTIL|COUNT|YEARLY", event["repeats"]):
                out.append({"event": title, "wrong": f"repeats since {start:%Y-%m-%d} without an end. Is it still real?", "uid": event["uid"]})
    return out


def ahead(ctx: Any, first: date, days: int) -> list[dict[str, Any]]:
    """Each day with its events, what is due, holidays, and what is too tight."""
    zone, out = ctx.calendar.zone(None)[0], []
    events, notes = ctx.calendar.read_events(), {each["date"]: each["notes"] for each in look_ahead(ctx, first, days)["days"]}
    from .dues import deadlines  # it compares words with this module

    due = [each for each in deadlines(ctx, first, days) if each["sure"] and each["kind"] not in ("event", "trip")]
    away = [(each["fields"]["from"], each["fields"]["until"], each["title"]) for each in ctx.records.list("trip") if not each["closed_at"]] if ctx.records else []
    waiting = _reminders(ctx, zone, first, days)
    for number in range(days):
        day = first + timedelta(days=number)
        begin = datetime(day.year, day.month, day.day, tzinfo=zone)
        end = datetime.combine(day + timedelta(days=1), begin.time(), tzinfo=zone)
        here = [title for start, until, title in away if start <= day.isoformat() <= until]
        for each in events:
            start, stop = (datetime.fromisoformat(each[name]).astimezone(zone) for name in ("start", "end"))
            if start < end and stop > begin:
                here.append((f"{start:%H:%M} " if start >= begin and stop - start < timedelta(hours=23) else "") + each["summary"])
        out.append({"day": day.isoformat(), "weekday": f"{day:%A}", "events": here, "reminders": waiting.get(day, []), "late": [each["text"] for each in due if each["late"]] if day == city_today() else [], "due": [each["text"] for each in due if each["day"] == day.isoformat()],
                    "holidays": [each.name for each in today_events(day)], "tight": notes[day.isoformat()]})
    return out


def _reminders(ctx: Any, zone: Any, first: date, days: int) -> dict[date, list[str]]:
    """The reminders of each day, also those that repeat. One that comes many times a day is named once, with its first time."""
    jobs, out, last = getattr(ctx.app, "jobs", None), {}, first + timedelta(days=days)
    for job in jobs.list("scheduled", limit=500) if jobs else []:
        if job["kind"] != "reminder":
            continue
        due, seen = datetime.fromisoformat(job["due_at"]), None
        for _ in range(3000):
            day = due.astimezone(zone).date()
            if day >= last:
                break
            if day >= first and day != seen:
                out.setdefault(day, []).append(f"{due.astimezone(zone):%H:%M} {job['payload']['message']}{_through_the_day(job)}")
                seen = day
            if not job["interval_seconds"]:
                break
            due = next_time(due, job["interval_seconds"], job["payload"])
    return {day: sorted(each) for day, each in out.items()}


def _through_the_day(job: dict[str, Any]) -> str:
    if not job["interval_seconds"] or job["interval_seconds"] >= 86400:
        return ""
    from .doing import name_of  # that module uses this one

    return f", every {name_of(job['interval_seconds'], None)}"


def ahead_lines(days: list[dict[str, Any]]) -> list[str]:
    lines = []
    often = Counter(what for each in days for what in each.get("reminders", ()))
    daily = [what for what, times in often.items() if times > 2 and times >= len(days) - 1]  # said once, and not for each day
    free = None  # the first of some free days in a row: they are named together
    for each in days:
        head = f"{date.fromisoformat(each['day']):%A %-d %B}" + (f" ({', '.join(each['holidays'])})" if each["holidays"] else "")
        timed = sorted([*each["events"], *(f"{what[:5]} reminder: {what[6:]}" for what in each.get("reminders", ()) if what not in daily)], key=lambda what: what[:5] if re.match(r"\d\d:\d\d ", what) else "")
        rest = [*(f"  {what}" for what in timed), *([f"  late: {', '.join(each['late'])}"] if each.get("late") else []), *([f"  due: {', '.join(each['due'])}"] if each["due"] else []), *(f"  careful: {what}" for what in each["tight"])]
        if not rest and not each["holidays"] and free is not None:
            lines[-1] = f"{free} to {head}: free"
            continue
        free = head if not rest and not each["holidays"] else None
        lines += [head + (":" if rest else ": free"), *rest]
    return lines + ([f"Every day: {'; '.join(what[6:] if ', every ' in what else what for what in daily)}"] if daily else [])


# ---------------------------------------------------------------------------
# after a meeting


def last_meeting(ctx: Any, now: datetime, name: str = "") -> dict[str, Any]:
    """The meeting that ended last, within a week, or the last one with that name."""
    past = [each for each in ctx.calendar.read_events() if datetime.fromisoformat(each["start"]) <= now and now - datetime.fromisoformat(each["start"]) < timedelta(days=7) and name.lower() in each["summary"].lower()
            and datetime.fromisoformat(each["end"]) - datetime.fromisoformat(each["start"]) < timedelta(hours=23)]
    if not past:
        raise RecordError(f"there was no meeting {f'with {name} in its name ' if name else ''}in the last seven days")
    return max(past, key=lambda each: each["start"])


def write_down(ctx: Any, event: dict[str, Any], *, note: str = "", decided: list[str], todo: list[str], today: date) -> list[str]:
    """Notes, decisions and tasks of a meeting, each where it belongs and each with the name of the meeting."""
    day = datetime.fromisoformat(event["start"]).astimezone(ctx.calendar.zone(None)[0]).date()
    where, made = f"{event['summary']}, {day}", []
    if not (note.strip() or any(each.strip() for each in [*decided, *todo])):
        raise RecordError("say what to write down: --note, --decided or --todo")
    if note.strip():
        made.append(f"note #{ctx.memory.add('user', f'{where}: {note.strip()}')['id']}")
    for each in filter(str.strip, decided):
        made.append(f"decision #{ctx.records.add('decision', each.strip(), fields={'why': f'decided in {where}'}, today=today)['id']}")
    for each in filter(str.strip, todo):
        made.append(f"task #{ctx.records.add('task', each.strip(), fields={'project': event['summary'][:80]}, today=today)['id']}")
    return made


# ---------------------------------------------------------------------------
# old notes


def _telling(text: str) -> set[str]:
    return {word[:-1] if len(word) > 4 and word.endswith("s") else word for word in _words(text) if len(word) > 2 and word not in COMMON and not word.isdigit()}


def again(ctx: Any, about: str, today: date) -> list[dict[str, Any]]:
    """Lessons, decisions, passages, answers and notes that fit the words, or the tasks of today when there are none."""
    wanted = _telling(about) if about.strip() else set().union(*(_telling(f"{each['title']} {each['fields'].get('project', '')}") for each in open_tasks(ctx, today)[:5]))
    items = [each for each in everything(ctx) if each["kind"] in (*LEARNED, "note")]
    words = [_telling(f"{each['text']} {each['more']}") for each in items]
    known = Counter(word for each in words for word in each)
    scored = []
    for item, mine in zip(items, words, strict=True):
        score = sum(1 / known[word] for word in mine & wanted) * (1.5 if item["kind"] in LEARNED else 1)
        if score > 0:
            scored.append((score, len(mine & wanted), item))
    best = {}
    for score, shared, item in sorted(scored, key=lambda each: (-each[1], -each[0])):
        best.setdefault(item["ref"], {**_shown(item, None), "fits": shared})
    return list(best.values())[:5]


def links(ctx: Any) -> list[dict[str, Any]]:
    """People, projects, goals and places, each with the notes and other things that name them."""
    names: dict[str, str] = {}
    for each in ctx.contacts.export_data() if ctx.contacts is not None else []:
        names[each["name"]] = "person"
    for each in ctx.records.list(closed=True):
        if each["fields"].get("project"):
            names.setdefault(str(each["fields"]["project"]), "project")
        if each["kind"] in ("place", "trip"):
            names.setdefault(each["title"], each["kind"])
    items, out = everything(ctx), []
    for name, kind in names.items():
        found = {each["ref"]: each for each in _sorted([each for each in items if each["kind"] != "contact" and re.search(rf"(?<!\w){re.escape(name.lower())}(?!\w)", f"{each['text']} {each['more']}".lower())])}
        own = [ref for ref, each in found.items() if each["text"].lower().startswith(name.lower() + ":") and each["kind"] == kind]
        refs = [ref for ref in found if ref not in own]
        if refs:
            out.append({"name": name, "kind": kind, "count": len(refs), "refs": refs[:8]})
    return sorted(out, key=lambda each: (-each["count"], each["name"].lower()))


def everywhere(ctx: Any, conversations: Any, text: str) -> dict[str, Any]:
    """All stores and documents, with saved pages and past conversations. For the owner's eyes: a page can say anything, so the model does not get this."""
    from .pages import find

    found, words = search_all(ctx, text), _words(text)
    talks = []
    for each in conversations.list_conversations(500):
        for message in conversations.get_messages(each["conversation_id"]):
            body = " ".join(str(message["content"]).split())
            if message["role"] in ("user", "assistant") and all(word in body.lower() for word in words):
                at = max(0, min(body.lower().find(word) for word in words) - 60)
                talks.append({"id": each["conversation_id"], "day": local_day(message["created_at"]), "who": "you" if message["role"] == "user" else "Sakura", "text": body[at: at + 200]})
    return {**found, "pages": find(ctx.records, text), "conversations": sorted(talks, key=lambda each: each["day"], reverse=True)[:10]}


# ---------------------------------------------------------------------------
# three things for tomorrow

TOP = "focus.top"


def set_top(app: Any, tasks: list[dict[str, Any]], day: date) -> None:
    if not 1 <= len(tasks) <= 3:
        raise RecordError("choose one to three tasks")
    State(app.db).set(TOP, {"day": day.isoformat(), "tasks": [each["id"] for each in tasks]})


def top(db: Any, records: Any, today: date) -> list[dict[str, Any]]:
    """What was chosen for today or tomorrow, without what is done."""
    kept = State(db).get(TOP)
    if not kept or kept["day"] < today.isoformat():
        return []
    still = {each["id"]: each for each in records.list("task", today=today)}
    return [{"id": number, "title": still[number]["title"], "day": kept["day"]} for number in kept["tasks"] if number in still]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
