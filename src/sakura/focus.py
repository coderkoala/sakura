"""What to do now, whether the day has room for it, and how long things really take.

Tasks are records of the kind `task`, and worked time is a record of the kind `time` whose entries are minutes. Here is what
looks at them together with the calendar: what fits into 15 minutes, a plan for the day, too full days, estimates against
the clock, one running timer, and a switch that keeps Sakura quiet for a while. All of it is arithmetic on local data.
"""

import json
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from .calendar import CalendarError, _merge_busy
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .records import RecordError, line, put_off
from .verify import VerificationResult

WORK = (time(9), time(17))
GUESS = 30  # minutes, for a task without an estimate
SMALLEST = 10  # a gap shorter than this is no time to work
LONG_RUN = timedelta(hours=4)
LUNCH = (time(12), time(14))
MOST_HOURS = 16  # a timer that ran longer was forgotten


class FocusError(ValueError):
    pass


def parse_minutes(value: Any) -> int:
    """25, 25m, 1h, 1h30, 1h30m."""
    text = re.sub(r"\s+", "", str(value or "").lower())
    match = re.fullmatch(r"(?:(\d{1,2})h(?:ours?)?)?(?:(\d{1,4})(?:m|min|minutes?)?)?", text)
    minutes = int(match[1] or 0) * 60 + int(match[2] or 0) if match and text else 0
    if not 1 <= minutes <= 7 * 24 * 60:
        raise FocusError("give a time such as 25m, 1h or 1h30")
    return minutes


def span(minutes: float) -> str:
    hours, rest = divmod(round(minutes), 60)
    return f"{hours} h {rest} min" if hours and rest else f"{hours} h" if hours else f"{rest} min"


class State:
    """The running timer, and until when Sakura keeps quiet: small things that hold for a while and are nobody's record."""

    def __init__(self, db: Any):
        self.db = db

    def get(self, name: str) -> dict[str, Any] | None:
        row = self.db.conn.execute("SELECT value FROM session_state WHERE key = ?", (f"focus.{name}",)).fetchone()
        return json.loads(row["value"]) if row else None

    def set(self, name: str, value: dict[str, Any] | None) -> None:
        self.db.conn.execute("DELETE FROM session_state WHERE key = ?", (f"focus.{name}",))
        if value is not None:
            self.db.conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (f"focus.{name}", json.dumps(value, ensure_ascii=False)))
        self.db.conn.commit()


# ---------------------------------------------------------------------------
# quiet


def _now(now: datetime | None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


def quiet_until(db: Any, now: datetime | None = None) -> datetime | None:
    """Until when nothing pops up: the switch, or a running timer with an end. What was held stays in the list of notifications."""
    state, ends = State(db), []
    if quiet := state.get("quiet"):
        ends.append(datetime.fromisoformat(quiet["until"]))
    if (timer := state.get("timer")) and timer.get("minutes"):
        ends.append(datetime.fromisoformat(timer["started_at"]) + timedelta(minutes=timer["minutes"]))
    end = max(ends, default=None)
    return end if end and end > _now(now) else None


def held_since(db: Any, since: str) -> int:
    return int(db.conn.execute("SELECT COUNT(*) FROM notifications WHERE ts >= ?", (since,)).fetchone()[0])


def be_quiet(db: Any, minutes: int, now: datetime | None = None) -> datetime:
    start = _now(now)
    until = start + timedelta(minutes=minutes)
    State(db).set("quiet", {"since": start.isoformat(timespec="seconds"), "until": until.isoformat(timespec="seconds")})
    return until


# ---------------------------------------------------------------------------
# the timer


def start_timer(app: Any, what: str, minutes: int | None = None, now: datetime | None = None) -> dict[str, Any]:
    state, moment = State(app.db), _now(now)
    if running := state.get("timer"):
        raise FocusError(f"the timer already runs for {running['title']}. To end it: sakura focus stop")
    title, project = " ".join(what.split()), ""
    if not title:
        raise FocusError("say what you work on")
    try:
        item = app.records.find(title)
        title, project = item["title"], str(item["fields"].get("project", ""))
    except RecordError as exc:
        if title.removeprefix("#").isdigit() or "fits several" in str(exc):
            raise FocusError(str(exc)) from exc
    if len(title) > 200:
        raise FocusError("that name is too long")
    timer = {"title": title, "project": project, "started_at": moment.isoformat(timespec="seconds"), "minutes": minutes, "reminder": None}
    if minutes:
        due = (moment + timedelta(minutes=minutes)).isoformat(timespec="seconds")
        timer["reminder"] = app.jobs.submit_reminder(f"Time is up: {title}", due_at=due)["id"]
    state.set("timer", timer)
    return timer


def stop_timer(app: Any, *, note: str = "", minutes: int | None = None, drop: bool = False, now: datetime | None = None) -> dict[str, Any]:
    state, moment = State(app.db), _now(now)
    timer = state.get("timer")
    if not timer:
        raise FocusError("no timer runs. To start one: sakura focus start WHAT")
    started = datetime.fromisoformat(timer["started_at"])
    worked = minutes if minutes is not None else round((moment - started).total_seconds() / 60)
    held = held_since(app.db, timer["started_at"]) if timer.get("minutes") else 0
    if not drop:
        if worked > MOST_HOURS * 60:
            raise FocusError(f"the timer ran for {span(worked)}. Say how long you worked: sakura focus stop --worked 2h, or sakura focus stop --drop")
        if worked >= 1:
            begin, end = started.astimezone(), moment.astimezone()
            clock = f"{begin:%H:%M} to {end:%H:%M}" if minutes is None else f"from {begin:%H:%M}"
            log_time(app, timer["title"], worked, begin.date(), "; ".join(each for each in (clock, note.strip()) if each), timer["project"])
    state.set("timer", None)
    if timer.get("reminder") and app.jobs.get(timer["reminder"])["state"] in ("queued", "scheduled"):
        app.jobs.cancel(timer["reminder"])
    return {**timer, "worked": worked, "saved": not drop and worked >= 1, "held": held}


def log_time(app: Any, title: str, minutes: int, day: date, note: str = "", project: str = "") -> dict[str, Any]:
    """Time belongs to a record of its own, so a finished task keeps its time."""
    open_ones = [item for item in app.records.list("time") if item["title"].lower() == title.lower()]
    item = open_ones[0] if open_ones else app.records.add("time", title, fields={"project": project} if project else {})
    return app.records.log(item["id"], value=minutes, on=day.isoformat(), note=note, today=max(day, city_today()))


def time_spent(ctx: Any, today: date, days: int) -> dict[str, Any]:
    first = today - timedelta(days=days - 1)
    store, by_title, by_project, entries = ctx.records, {}, {}, 0
    for item in store.list("time", closed=True, today=today):
        minutes = [each["value"] for each in store.log_of(item["id"]) if first.isoformat() <= each["on_date"] <= today.isoformat() and each["value"]]
        if minutes:
            entries += len(minutes)
            by_title[item["title"]] = by_title.get(item["title"], 0) + sum(minutes)
            project = item["fields"].get("project") or "no project"
            by_project[project] = by_project.get(project, 0) + sum(minutes)
    # Estimates against the clock, over finished tasks: only there is the time complete.
    pairs = []
    for task in store.list("task", closed=True, today=today):
        if task["closed_at"] and task["last"] and "minutes" in task["fields"] and task["last"]["on_date"] >= first.isoformat():
            worked = sum(each["value"] or 0 for item in store.list("time", closed=True, today=today) if item["title"].lower() == task["title"].lower()
                         for each in store.log_of(item["id"]))
            if worked:
                pairs.append((task["title"], task["fields"]["minutes"], worked))
    guessed = sum(pair[1] for pair in pairs)
    return {
        "from": first.isoformat(), "to": today.isoformat(), "days": days, "entries": entries, "minutes": sum(by_title.values()),
        "by_title": dict(sorted(by_title.items(), key=lambda each: -each[1])), "by_project": dict(sorted(by_project.items(), key=lambda each: -each[1])),
        "estimates": [{"title": title, "estimated": estimate, "worked": worked} for title, estimate, worked in pairs],
        "takes_times": round(sum(pair[2] for pair in pairs) / guessed, 2) if len(pairs) >= 3 and guessed else None,
    }


# ---------------------------------------------------------------------------
# tasks against the day


def open_tasks(ctx: Any, today: date) -> list[dict[str, Any]]:
    """What can be done now and here, the most pressing first."""
    from .comeback import elsewhere

    tasks = [item for item in ctx.records.list("task", today=today) if not put_off(item, today) and not item["fields"].get("waiting")]
    away = elsewhere(ctx, tasks)
    tasks = [item for item in tasks if item["id"] not in away]
    return sorted(tasks, key=lambda item: (item["days_left"] if item["days_left"] is not None else 9999, item["id"]))


def _busy(ctx: Any, day: date, zone: Any) -> list[dict[str, Any]]:
    """The day's events with a time of their own, in order. An event for the whole day fills no hours."""
    begin, end = datetime.combine(day, time.min, tzinfo=zone), datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    found = []
    for event in ctx.calendar.read_events():
        start, stop = (datetime.fromisoformat(event[name]).astimezone(zone) for name in ("start", "end"))
        if start < end and stop > begin and stop - start < timedelta(hours=23):
            found.append({"summary": event.get("summary", ""), "start": max(start, begin), "end": min(stop, end)})
    return sorted(found, key=lambda each: (each["start"], each["end"]))


def gaps(ctx: Any, day: date, now: datetime | None = None) -> list[tuple[datetime, datetime]]:
    """Free time within working hours, and from now on when the day is today."""
    zone, _ = ctx.calendar.zone(None)
    start, end = (datetime.combine(day, clock, tzinfo=zone) for clock in WORK)
    moment = _now(now).astimezone(zone)
    if day == moment.date():
        start = max(start, moment.replace(second=0, microsecond=0))
    free = []
    for busy_from, busy_to in _merge_busy([(each["start"], each["end"]) for each in _busy(ctx, day, zone)]):
        if busy_from > start:
            free.append((start, min(busy_from, end)))
        start = max(start, busy_to)
    free.append((start, end))
    return [(first, last) for first, last in free if last - first >= timedelta(minutes=SMALLEST)]


def plan_day(ctx: Any, day: date, today: date, now: datetime | None = None) -> dict[str, Any]:
    """Tasks that are due by that day, then the others, put into the free time in order. Nothing is written anywhere."""
    free = [list(gap) for gap in gaps(ctx, day, now)]
    room = sum((last - first).total_seconds() / 60 for first, last in free)
    blocks, left_over, needed = [], [], 0
    for task in open_tasks(ctx, today):
        due = task["next_due"] is not None and task["next_due"] <= day.isoformat()
        minutes = task["fields"].get("minutes", GUESS)
        needed += minutes if due else 0
        place = next((gap for gap in free if gap[1] - gap[0] >= timedelta(minutes=minutes)), None)
        entry = {"id": task["id"], "title": task["title"], "minutes": minutes, "guessed": "minutes" not in task["fields"], "due": due}
        if place is None:
            left_over += [entry] if due else []
            continue
        blocks.append({**entry, "start": place[0].isoformat(timespec="minutes"), "end": (place[0] + timedelta(minutes=minutes)).isoformat(timespec="minutes")})
        place[0] += timedelta(minutes=minutes)
    return {"date": day.isoformat(), "free_minutes": round(room), "needed_minutes": round(needed), "too_much": needed > room,
            "blocks": sorted(blocks, key=lambda each: each["start"]), "no_room": left_over}


def look_ahead(ctx: Any, first: date, days: int) -> dict[str, Any]:
    """Events on top of each other, hours without a pause, and days without lunch."""
    zone, _ = ctx.calendar.zone(None)
    found = []
    for number in range(days):
        day = first + timedelta(days=number)
        events, says = _busy(ctx, day, zone), []
        for index, one in enumerate(events):
            says += [f"{one['summary']} and {other['summary']} overlap at {max(one['start'], other['start']):%H:%M}" for other in events[index + 1:] if other["start"] < one["end"]]
        runs: list[list[datetime]] = []
        for event in events:  # less than ten minutes between two is no pause
            if runs and event["start"] - runs[-1][1] < timedelta(minutes=SMALLEST):
                runs[-1][1] = max(runs[-1][1], event["end"])
            else:
                runs.append([event["start"], event["end"]])
        says += [f"no pause from {start:%H:%M} to {end:%H:%M}" for start, end in runs if end - start >= LONG_RUN]
        noon, two = (datetime.combine(day, clock, tzinfo=zone) for clock in LUNCH)
        free, at = timedelta(0), noon
        for start, end in _merge_busy([(each["start"], each["end"]) for each in events]):
            free, at = max(free, min(start, two) - at), max(at, end)
        if max(free, two - at) < timedelta(minutes=30):
            says.append("no half hour for lunch between 12:00 and 14:00")
        found.append({"date": day.isoformat(), "events": len(events), "minutes": round(sum((end - start).total_seconds() for start, end in _merge_busy(
            [(each["start"], each["end"]) for each in events])) / 60), "notes": says})
    return {"from": first.isoformat(), "days": found}


# ---------------------------------------------------------------------------
# what Sakura can do with it


def _moment(output: dict[str, Any] | None = None) -> datetime:
    return datetime.fromisoformat(output["as_of"]) if output else datetime.now(timezone.utc).replace(microsecond=0)


def _ready(ctx: CapabilityContext) -> None:
    if ctx.records is None or ctx.calendar is None:
        raise CapabilityError("tasks and calendar are not available here")


def _next(ctx: CapabilityContext, args: dict[str, Any], at: datetime) -> dict[str, Any]:
    today, minutes, place = city_today(), args.get("minutes"), (args.get("context") or "").lower().removeprefix("@")
    items = [item for item in open_tasks(ctx, today) if (minutes is None or item["fields"].get("minutes", GUESS) <= minutes)
             and (not place or item["fields"].get("context", "").lower().removeprefix("@") == place)]
    return {"as_of": at.isoformat(), "today": today.isoformat(), "count": len(items), "items": items[:10]}


def _next_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    today = date.fromisoformat(output["today"])
    return [line(item, today) for item in output["items"]] or ["No task fits. To add one: sakura records add task TITLE minutes=15 context=phone"]


def _plan(ctx: CapabilityContext, args: dict[str, Any], at: datetime) -> dict[str, Any]:
    today = city_today()
    return {"as_of": at.isoformat(), **plan_day(ctx, today + timedelta(days=1) if args.get("day") == "tomorrow" else today, today, at)}


def _plan_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    lines = [f"{output['date']}: {span(output['free_minutes'])} free between 09:00 and 17:00, {span(output['needed_minutes'])} of tasks due."]
    lines += [f"{each['start'][11:16]} to {each['end'][11:16]}  #{each['id']} {each['title']}" + (" (time guessed)" if each["guessed"] else "") for each in output["blocks"]]
    lines += [f"no room: #{each['id']} {each['title']} ({span(each['minutes'])})" for each in output["no_room"]]
    if output["too_much"]:
        lines.append("That is more than fits. Move something: sakura records edit TASK --due +1d")
    return lines


def _load(ctx: CapabilityContext, args: dict[str, Any], at: datetime) -> dict[str, Any]:
    today = city_today()
    first = today + timedelta(days=7 - today.weekday()) if args.get("week") == "next" else today
    return {"as_of": at.isoformat(), **look_ahead(ctx, first, 7)}


def _load_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    lines = []
    for day in output["days"]:
        if day["events"]:
            lines.append(f"{date.fromisoformat(day['date']):%A %-d %B}: {day['events']} event{'s' if day['events'] > 1 else ''}, {span(day['minutes'])}"
                         + "".join(f"; {note}" for note in day["notes"]))
    if not lines:
        return ["Nothing is planned on those days."]
    return lines if any(day["notes"] for day in output["days"]) else [*lines, "Nothing overlaps, and there is room for pauses."]


def _spent(ctx: CapabilityContext, args: dict[str, Any], at: datetime) -> dict[str, Any]:
    return {"as_of": at.isoformat(), **time_spent(ctx, city_today(), args.get("days", 7))}


def _spent_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    if not output["minutes"]:
        return ["No time was logged. To start: sakura focus start WHAT"]
    lines = [f"{span(output['minutes'])} in {output['days']} day{'s' if output['days'] > 1 else ''}."]
    lines += [f"- {title}: {span(minutes)}" for title, minutes in list(output["by_title"].items())[:10]]
    if len(output["by_project"]) > 1:
        lines.append("by project: " + ", ".join(f"{name} {span(minutes)}" for name, minutes in list(output["by_project"].items())[:10]))
    if output["takes_times"]:
        lines.append(f"Your tasks take {output['takes_times']:g} times as long as you guess.")
    return lines


def _quiet_log(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "days", "week", "day", "as_of", "count") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def focus_capabilities() -> list[Capability]:
    def make(name: str, about: str, work: Any, answer: Any, args: dict[str, ArgSpec], examples: Any, phrases: tuple[str, ...]) -> Capability:
        def run(ctx: CapabilityContext, given: dict[str, Any]) -> dict[str, Any]:
            _ready(ctx)
            try:
                return work(ctx, given, _moment())
            except (RecordError, CalendarError, FocusError) as exc:
                raise CapabilityError(str(exc)) from exc

        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            same = work(ctx, given, _moment(output)) == output
            return VerificationResult(same, "worked out again, the same" if same else "tasks or calendar changed meanwhile")

        return Capability(id=name, description=about, args=args, risk=frozenset({"read"}), permission="read your local tasks and calendar",
                          idempotency="read-only; safe to retry", rollback="none needed (read-only)", run_fn=run, verify_fn=verify, answer_fn=answer,
                          preview_fn=lambda given, ctx: {"mutates": False, "effect": "read your local tasks and calendar"},
                          timeout_s=10.0, on_shelf=True, examples=examples, phrases=phrases, log_fn=_quiet_log)

    return [
        make("todo.next", "Tasks that can be done now, by the time at hand and the place.", _next, _next_answer,
             {"minutes": ArgSpec("int", "the time at hand in minutes", min_value=1, max_value=1440), "context": ArgSpec("str", "computer, phone, errands or home", max_length=60)},
             (("what can I do in 15 minutes", {"minutes": 15}), ("show my tasks", {}), ("what are my tasks", {}), ("what should I work on", {})), ("tasks", "todo")),
        make("todo.plan", "Put due tasks into the free time of today or tomorrow, and say whether they fit.", _plan, _plan_answer,
             {"day": ArgSpec("str", "which day", choices=("today", "tomorrow"))},
             (("plan my day", {}), ("plan my day today", {"day": "today"}), ("plan my day tomorrow", {"day": "tomorrow"}), ("do I have too much to do", {})), ("day plan", "time blocks")),
        make("calendar.load", "Overlapping events, long runs without a pause and days without lunch, for seven days.", _load, _load_answer,
             {"week": ArgSpec("str", "from today, or next week", choices=("this", "next"))},
             (("is my week too full", {}), ("is my calendar overloaded", {}), ("is my next week too full", {"week": "next"}), ("do any events overlap", {})), ("overloaded", "double booked")),
        make("focus.spent", "How long you worked on what, and whether your estimates hold.", _spent, _spent_answer,
             {"days": ArgSpec("int", "how many days back", min_value=1, max_value=366)},
             (("what did I spend my time on", {}), ("how long did I work today", {"days": 1}), ("how long did I work this week", {"days": 7}), ("how good are my estimates", {"days": 90})),
             ("time tracking", "worked")),
    ]
