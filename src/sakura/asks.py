"""What can be asked in plain words about the days ahead, backups, tax dates, goals and the other things that also have commands of their own.

All of it only reads what is kept on this computer. None of these looks at a site or another computer.
"""

from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any

from .amounts import lines as amount_lines
from .amounts import plain, ways
from .calendar import CalendarError
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .checkups import processor_temperature
from .closing import birthday_lines, birthdays, deploy_lines, deploys, month_lines, month_review, slots
from .contacts import city_today
from .devices import DeviceError, backup_lines, backups
from .dues import deadline_lines, deadlines, last_time, last_time_lines
from .goals import GoalError
from .onpages import dearer, pages
from .pictures import heat
from .phonebox import board
from .records import RecordError, parse_day
from .rounds import TAX_NOTE, tax_dates, tuning
from .steady import evidence
from .threads import again, ahead, ahead_lines, lint, top
from .verify import VerificationResult


def _day(value: str) -> str:
    return f"{date.fromisoformat(value):%A %-d %B}"


def _goal_lines(output: dict[str, Any]) -> list[str]:
    lines = []
    for each in output["items"]:
        lines.append(f"{each['goal']}, {each['progress']}%: " + (f"{each['minutes']} minutes worked, " if each["minutes"] else "") + (f"{len(each['items'])} things since {_day(each['from'])}" if each["items"] else f"nothing written down since {_day(each['from'])}"))
        lines += [f"- {item['day']} {item['text']}" for item in each["items"][:6]]
    return lines or ["You have no active goal. To set one: sakura goals add"]


def _taxes(today: date) -> list[dict[str, Any]]:
    """The next three monthly dates, and every yearly one of the coming year: a date that is missing here gets guessed."""
    rows = tax_dates(today, 366)
    monthly = [each for each in rows if each["what"].startswith("VAT")][:3]
    return [each for each in rows if each in monthly or not each["what"].startswith("VAT")]


def _tax_lines(output: dict[str, Any]) -> list[str]:
    return [*(f"{_day(each['day'])} ({each['bs']}): {each['what']}" for each in output["items"]), TAX_NOTE]


def _heat_lines(output: dict[str, Any]) -> list[str]:
    days = list(output["days"].items())
    now = [f"The processor is at {output['processor_now']:g} °C now."] if output.get("processor_now") is not None else []
    if not days:
        return now or ["There are no readings yet. The jobs worker takes one every six hours."]
    lines = [f"Hottest in the last {len(days)} days: {max(value for _, value in days):g} C. Last, on {_day(days[-1][0])}: {days[-1][1]:g} C."]
    return now + lines + ([f"This week is {abs(output['change']):g} degrees {'warmer' if output['change'] > 0 else 'cooler'} than the last."] if output["change"] else [])


def _page_lines(output: dict[str, Any]) -> list[str]:
    return [f"{each['title']}: " + (f"stopped, {each['problem']}" if each["stopped"] else each["problem"] or (f"{plain(each['value'])}" if each["value"] is not None else " ".join(each["text"].split())[:160] or "not looked at yet"))
            + (f" (looked on {_day(each['at'][:10])})" if each["at"] else "") for each in output["items"]] or ["No page is watched. To watch one: sakura watch add NAME ADDRESS"]


def _ways(text: str) -> dict[str, str]:
    try:
        return ways(text)
    except ValueError as exc:
        raise CapabilityError(str(exc)) from exc


def _board(ctx: Any, name: str) -> dict[str, Any]:
    try:
        return board(SimpleNamespace(db=ctx.records.db), name)
    except DeviceError as exc:
        raise CapabilityError(str(exc)) from exc


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "days", "count") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def ask_capabilities() -> list[Capability]:
    def make(name: str, says: str, work: Any, answer: Any, examples: Any, phrases: tuple[str, ...], args: dict[str, ArgSpec] | None = None) -> Capability:
        def at(ctx: CapabilityContext, given: dict[str, Any], moment: datetime) -> dict[str, Any]:
            if None in (ctx.records, ctx.calendar):
                raise CapabilityError("your local records are not available here")
            try:
                return {"as_of": moment.isoformat(), **work(ctx, given, moment)}
            except (RecordError, CalendarError, GoalError) as exc:
                raise CapabilityError(str(exc)) from exc

        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            same = at(ctx, given, datetime.fromisoformat(output["as_of"])) == output
            return VerificationResult(same, "read again, the same" if same else "something changed meanwhile")

        effect = "read what you keep in Sakura"
        return Capability(id=name, description=says, args=args or {}, risk=frozenset({"read"}), permission=effect, idempotency="read-only; safe to retry", rollback="none needed (read-only)",
                          run_fn=lambda ctx, given: at(ctx, given, datetime.now(timezone.utc).replace(microsecond=0)), verify_fn=verify, answer_fn=lambda ctx, given, output: answer(output), timeout_s=30.0,
                          on_shelf=True, examples=examples, phrases=phrases, log_fn=_quiet, preview_fn=lambda given, ctx: {"mutates": False, "effect": effect})

    def goals(ctx: Any, given: dict[str, Any], now: datetime) -> dict[str, Any]:
        if ctx.goals is None:
            raise CapabilityError("goals are not available here")
        return {"items": [evidence(ctx, each, city_today(), given.get("days", 7)) for each in ctx.goals.export_data() if each["status"] == "active"]}

    def watched(ctx: Any, given: dict[str, Any], now: datetime) -> dict[str, Any]:
        return {"items": [{key: value for key, value in each.items() if key not in ("item", "hours")} for each in pages(SimpleNamespace(records=ctx.records, db=ctx.records.db))]}

    days = {"days": ArgSpec("int", "how many days", min_value=1, max_value=31)}
    return [
        make("brief.ahead", "The coming days one by one: appointments, reminders, bills and tasks that are due, holidays, days that are too full. The place to look for anything coming up.", lambda ctx, given, now: {"items": ahead(ctx, parse_day(given["from_day"], city_today()) if given.get("from_day") else city_today(), given.get("days", 7))}, lambda output: ahead_lines(output["items"]),
             (("what is coming up", {}), ("what is coming up this week", {}), ("what does my week look like", {}), ("how does my week look", {}), ("show me the week ahead", {}), ("what does next week look like", {"days": 14}), ("what are the next 3 days like", {"days": 3})), ("week ahead", "coming days", "next days", "next few days", "days ahead", "worry about"), {**days, "from_day": ArgSpec("str", "the first day, else today: tomorrow, friday or 2026-12-31", max_length=30)}),
        make("system.backups", "How old each named backup is, and when one was last read back.", lambda ctx, given, now: {"items": [{key: each[key] for key in ("title", "path", "there", "days", "old", "proven")} for each in backups(ctx, now)]},
             lambda output: backup_lines(output["items"]), (("are my backups ok", {}), ("how old are my backups", {}), ("is my backup recent", {})), ("backups",)),
        make("system.heat", "How warm the processor is now, and how warm this computer got day by day.", lambda ctx, given, now: {**heat(ctx.records.db, now), "processor_now": processor_temperature()}, _heat_lines,
             (("how warm is my processor", {}), ("how hot is the processor now", {}), ("what is the processor temperature", {}), ("how warm did this computer get", {}), ("how hot did this computer get this week", {}), ("does this computer run hotter than before", {})), ("overheating", "cpu temperature")),
        make("nepal.tax", "The next usual dates for VAT, TDS, tax instalments and the income tax return in Nepal.", lambda ctx, given, now: {"items": _taxes(city_today())}, _tax_lines,
             (("when is my next tax date", {}), ("when is vat due", {}), ("when is tds due", {}), ("when do I have to pay tax", {}), ("when is the income tax return due", {})), ("tax dates", "vat", "tds")),
        make("goals.evidence", "What was done lately for each goal, from finished tasks and time worked.", goals, _goal_lines,
             (("what did I do for my goals this week", {}), ("am I working on my goals", {}), ("what have I done for my goals", {})), ("for my goals",), {"days": ArgSpec("int", "how many days back", min_value=1, max_value=366)}),
        make("history.again", "What the owner learned, decided or noted before on a subject.", lambda ctx, given, now: {"items": again(ctx, given["about"], city_today())}, lambda output: [f"- {each['day'] or ''} {each['text']}  [{each['ref']}]" for each in output["items"]] or ["Nothing old fits."],
             (("what did I learn about migrations", {"about": "migrations"}), ("have I learned something about migrations", {"about": "migrations"}), ("did I have this problem before with docker", {"about": "docker"})), ("lessons", "learned", "noted", "again"),
             {"about": ArgSpec("str", "the subject in a few words", required=True, max_length=200)}),
        make("todo.top", "The one to three tasks chosen for today or tomorrow.", lambda ctx, given, now: {"items": top(ctx.records.db, ctx.records, city_today())},
             lambda output: [f"- {each['title']} ({_day(each['day'])})" for each in output["items"]] or ["Nothing is chosen. To choose: sakura top TASK [TASK] [TASK]"],
             (("what are my top tasks", {}), ("what are my top tasks today", {}), ("what matters today", {}), ("what matters tomorrow", {})), ("top tasks",)),
        make("review.reminders", "Which reminders get done, put off or closed, and which to drop.", lambda ctx, given, now: {"items": tuning(ctx.records.db)},
             lambda output: [f"- {each['text']}: {each['times']} times, done {each['done']}, put off {each['later']}, closed {each['closed']}" + (f". {each['idea'].capitalize()}" if each["idea"] else "") for each in output["items"]] or ["There is too little to say yet: a reminder has to come three times."],
             (("which reminders do I ignore", {}), ("which reminders help me", {})), ("ignored reminders",)),
        make("money.dearer", "Subscriptions that cost more than the time before.", lambda ctx, given, now: {"items": dearer(ctx.records)},
             lambda output: [f"- {each['title']}: {plain(each['now'])}, before {plain(each['before'])} (+{each['more']:g}%)" for each in output["items"]] or ["No subscription cost more than the time before."],
             (("did any subscription get more expensive", {}), ("which subscriptions got more expensive", {}), ("which subscriptions got dearer", {})), ("more expensive",)),
        make("history.watched", "What the pages that the owner has watched said last. Looks at no site.", watched, _page_lines,
             (("what do my watched pages say", {}), ("did a watched page change", {}), ("which pages do you watch", {})), ("watched pages",)),
        make("brief.deadlines", "Every deadline in one dated list: records, promises, goals, renewals, answers, and days read in mail, notes and documents.",
             lambda ctx, given, now: {"today": city_today().isoformat(), "items": deadlines(ctx, city_today(), given.get("days", 30))},
             lambda output: deadline_lines(output["items"], date.fromisoformat(output["today"])),
             (("what are my deadlines", {}), ("show all my deadlines", {}), ("which deadlines are coming up", {}), ("what are my deadlines in the next 60 days", {"days": 60})), ("deadlines", "deadline"),
             {"days": ArgSpec("int", "how many days ahead", min_value=1, max_value=366)}),
        make("history.how", "Look here first for how the owner did or set up something before: the steps from lessons, notes, finished tasks, documents and jobs.", lambda ctx, given, now: last_time(ctx, given["what"], city_today()), last_time_lines,
             (("how did I deploy the website last time", {"what": "deploy the website"}), ("how did I renew my passport last time", {"what": "renew my passport"})), ("last time", "how did I", "steps", "did", "set up", "again"),
             {"what": ArgSpec("str", "what was done, in a few words", required=True, max_length=200)}),
        make("nepal.amount", "An amount in lakh and crore, in thousands, in words and in Nepali numerals.", lambda ctx, given, now: _ways(given["amount"]), amount_lines,
             (("how much is 1234567 in lakh", {"amount": "1234567"}), ("write 1234567 in lakh and crore", {"amount": "1234567"}), ("how many lakh is 45 million", {"amount": "45 million"})), ("lakh", "crore"),
             {"amount": ArgSpec("str", "such as 1234567 or 2.5 lakh", required=True, max_length=40)}),
        make("calendar.slot", "The first free times for a task before a day, within working hours. Writes nothing.",
             lambda ctx, given, now: {"items": slots(ctx, given["minutes"], parse_day(given.get("by") or "+7d", city_today()), city_today(), now)},
             lambda output: [f"- {datetime.fromisoformat(each['start']):%A %-d %B, %H:%M} to {datetime.fromisoformat(each['end']):%H:%M}" for each in output["items"]] or ["There is no free time that long before then."],
             (("find 45 minutes before friday", {"minutes": 45, "by": "friday"}), ("find 90 minutes before tomorrow", {"minutes": 90, "by": "tomorrow"})), ("find time", "time for"),
             {"minutes": ArgSpec("int", "how long", required=True, min_value=5, max_value=480), "by": ArgSpec("str", "the last day: friday, tomorrow, +10d or 2026-12-31", max_length=40)}),
        make("contacts.birthdays", "Whose birthday is near.", lambda ctx, given, now: {"today": city_today().isoformat(), "items": birthdays(ctx, city_today(), given.get("days", 30)) or ([] if given.get("days") else birthdays(ctx, city_today(), 366)[:1])},  # "next" is also in March
             lambda output: birthday_lines(output["items"], date.fromisoformat(output["today"])), (("whose birthday is next", {}), ("which birthdays are coming up", {}), ("who has a birthday soon", {})), ("birthday", "birthdays"),
             {"days": ArgSpec("int", "how many days ahead", min_value=1, max_value=366)}),
        make("money.month", "A month in money: spending next to the month before, what costs more, subscriptions by the year.", lambda ctx, given, now: month_review(ctx, f"{city_today():%Y-%m}" if given.get("month") == "this" else given.get("month"), city_today()), month_lines,
             (("how was last month in money", {}), ("how much did I spend this month", {"month": "this"}), ("review my money for last month", {}), ("which subscriptions should I reconsider", {})), ("money review", "monthly money"), {"month": ArgSpec("str", "this, or as 2026-12, else the last one", max_length=7)}),
        make("repos.deploys", "What was changed on other computers and when.", lambda ctx, given, now: {"items": deploys(ctx, city_today(), given.get("days", 30))}, lambda output: deploy_lines(output["items"]),
             (("what was deployed lately", {}), ("what did I deploy this month", {}), ("what changed on production", {})), ("deployed", "deploys"), {"days": ArgSpec("int", "how many days back", min_value=1, max_value=3660)}),
        make("todo.board", "What is on a shared list, such as Shopping.", lambda ctx, given, now: _board(ctx, given["name"]),
             lambda output: [f"{output['name']}:", *(f"- {each}" for each in output["open"])] if output["open"] else [f"Nothing is open on {output['name']}."],
             (("what is on the shopping list", {"name": "shopping"}), ("what is on the packing list", {"name": "packing"})), ("shared list", "shopping list"), {"name": ArgSpec("str", "which list", required=True, max_length=60)}),
        make("calendar.check", "What is wrong or old in the calendar file: doubles, events that cannot be read, series that ended.", lambda ctx, given, now: {"items": lint(ctx.calendar, now)},
             lambda output: [f"- {each['event']}: {each['wrong']}" for each in output["items"]] or ["The calendar is in order."],
             (("is my calendar in order", {}), ("are there duplicates in my calendar", {}), ("what is wrong in my calendar", {})), ("calendar duplicates",)),
    ]
