"""Focus in rounds, what a change would do to a day, which reminders help, and tax dates of Nepal."""

import json
from datetime import date, datetime, time, timedelta
from typing import Any

from .focus import FocusError, State, _busy, _now, gaps, log_time, open_tasks, plan_day
from .nepal import BS_MONTHS_EN, ad_to_bs, bs_month_length, bs_to_ad

# ---------------------------------------------------------------------------
# rounds


def start_rounds(app: Any, what: str, *, rounds: int = 4, work: int = 25, rest: int = 5, check: bool = False, now: datetime | None = None) -> dict[str, Any]:
    """Work and pauses in turn, each announced. With `check` the pause also asks how it goes."""
    state, moment = State(app.db), _now(now)
    if state.get("timer") or state.get("rounds"):
        raise FocusError("something runs already. To end it: sakura focus stop, or sakura rounds stop")
    title = " ".join(what.split())
    if not title or len(title) > 200:
        raise FocusError("say in a few words what you work on")
    if not 1 <= rounds <= 12 or not 5 <= work <= 120 or not 1 <= rest <= 60:
        raise FocusError("rounds are 1 to 12, work 5 to 120 minutes and pauses 1 to 60")
    at, jobs = moment, []
    for number in range(1, rounds + 1):
        at += timedelta(minutes=work)
        last = number == rounds
        said = f"{title}: all {rounds} rounds are done. sakura rounds stop" if last else f"{title}: round {number} of {rounds} is done, pause for {rest} minutes" + (". What did you get done, and what is next?" if check else "")
        jobs.append(app.jobs.submit_reminder(said, due_at=at.isoformat(timespec="seconds"))["id"])
        if not last:
            at += timedelta(minutes=rest)
            jobs.append(app.jobs.submit_reminder(f"{title}: round {number + 1} begins", due_at=at.isoformat(timespec="seconds"))["id"])
    plan = {"title": title, "started_at": moment.isoformat(timespec="seconds"), "rounds": rounds, "work": work, "rest": rest, "jobs": jobs}
    state.set("rounds", plan)
    return {**plan, "ends": at.isoformat(timespec="minutes")}


def worked_in(plan: dict[str, Any], now: datetime) -> tuple[int, int]:
    """Minutes worked, without the pauses, and rounds that were finished."""
    gone = max(0.0, (now - datetime.fromisoformat(plan["started_at"])).total_seconds() / 60)
    whole, rest = divmod(gone, plan["work"] + plan["rest"])
    if whole >= plan["rounds"]:
        return plan["rounds"] * plan["work"], plan["rounds"]
    done = int(whole) + (rest >= plan["work"])
    return round(whole * plan["work"] + min(rest, plan["work"])), min(done, plan["rounds"])


def stop_rounds(app: Any, note: str = "", now: datetime | None = None) -> dict[str, Any]:
    state, moment = State(app.db), _now(now)
    plan = state.get("rounds")
    if not plan:
        raise FocusError("no rounds run. To start: sakura rounds start WHAT")
    minutes, done = worked_in(plan, moment)
    for each in plan["jobs"]:
        if app.jobs.get(each)["state"] in ("queued", "scheduled"):
            app.jobs.cancel(each)
    if minutes >= 1:
        said = f"{done} of {plan['rounds']} rounds"
        log_time(app, plan["title"], minutes, datetime.fromisoformat(plan["started_at"]).astimezone().date(), "; ".join(each for each in (said, note.strip()) if each))
    state.set("rounds", None)
    return {"title": plan["title"], "minutes": minutes, "done": done, "rounds": plan["rounds"]}


# ---------------------------------------------------------------------------
# what if


class _With:
    """The same stores with other events. Nothing is written."""

    def __init__(self, ctx: Any, events: list[dict[str, Any]]):
        self._ctx, self._events = ctx, events
        self.calendar = self

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ctx, name)

    def read_events(self) -> list[dict[str, Any]]:
        return self._events

    def zone(self, name: str | None) -> Any:
        return self._ctx.calendar.zone(name)


def what_if(ctx: Any, day: date, today: date, *, start: time | None = None, minutes: int = 60, off: bool = False, now: datetime | None = None) -> dict[str, Any]:
    """A day as it is and as it would be, with one more event or taken off."""
    zone, events = ctx.calendar.zone(None)[0], ctx.calendar.read_events()
    busy = _busy(ctx, day, zone)
    due = [each for each in open_tasks(ctx, today) if each["next_due"] == day.isoformat()]
    if off:
        weekday = [day + timedelta(days=number) for number in range(1, 8)]
        after = next((each for each in weekday if gaps(ctx, each, now)), None)
        return {"day": day.isoformat(), "off": True, "hit": [f"{each['start']:%H:%M} {each['summary']}" for each in busy], "due": [each["title"] for each in due],
                "next_free": after.isoformat() if after else None}
    begin = datetime.combine(day, start or time(10), tzinfo=zone)
    end = begin + timedelta(minutes=minutes)
    more = {"uid": "what-if", "summary": "the new one", "start": begin.isoformat(), "end": end.isoformat()}
    other = _With(ctx, [*events, more])
    plans = [plan_day(each, day, today, now) for each in (ctx, other)]
    dropped = {each["title"] for each in plans[0]["blocks"]} - {each["title"] for each in plans[1]["blocks"]}
    longest = [max(((last - first).total_seconds() / 60 for first, last in gaps(each, day, now)), default=0) for each in (ctx, other)]
    return {"day": day.isoformat(), "off": False, "from": begin.isoformat(timespec="minutes"), "until": end.isoformat(timespec="minutes"),
            "hit": [f"{each['start']:%H:%M} {each['summary']}" for each in busy if each["start"] < end and each["end"] > begin], "free": [each["free_minutes"] for each in plans],
            "longest": [round(each) for each in longest], "no_room": sorted(dropped), "too_much": plans[1]["too_much"] and not plans[0]["too_much"]}


def what_if_lines(output: dict[str, Any]) -> list[str]:
    day = f"{date.fromisoformat(output['day']):%A %-d %B}"
    if output["off"]:
        lines = [f"{day} off:"]
        lines += [f"- to move or cancel: {each}" for each in output["hit"]] + [f"- due that day: {each}" for each in output["due"]]
        return [*lines, f"The next day with free time is {date.fromisoformat(output['next_free']):%A}."] if len(lines) > 1 and output["next_free"] else lines if len(lines) > 1 else [f"{day} off: nothing is in the way."]
    lines = [f"{day}, {output['from'][11:16]} to {output['until'][11:16]}:"]
    lines += [f"- on top of {each}" for each in output["hit"]]
    lines.append(f"- free time goes from {output['free'][0]} to {output['free'][1]} minutes, the longest stretch from {output['longest'][0]} to {output['longest'][1]}")
    lines += [f"- no room any more for: {', '.join(output['no_room'])}"] if output["no_room"] else []
    return lines + (["- what is due that day no longer fits"] if output["too_much"] else [])


# ---------------------------------------------------------------------------
# which reminders help

ANSWERS, MOST_ANSWERS = "focus.answers", 200


def note_answer(db: Any, text: str, answer: str) -> None:
    """How a reminder was answered: done, put off, or closed without a button."""
    row = db.conn.execute("SELECT value FROM session_state WHERE key = ?", (ANSWERS,)).fetchone()
    kept = json.loads(row["value"]) if row else {}
    key = " ".join(text.lower().split())[:120]
    counts = kept.pop(key, {"done": 0, "later": 0, "closed": 0})
    counts[answer] += 1
    kept[key] = counts  # the one that was used last is last
    db.conn.execute("DELETE FROM session_state WHERE key = ?", (ANSWERS,))
    db.conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (ANSWERS, json.dumps(dict(list(kept.items())[-MOST_ANSWERS:]), ensure_ascii=False)))
    db.conn.commit()


def tuning(db: Any) -> list[dict[str, Any]]:
    """Reminders that came at least three times, those that help least first, with a proposal."""
    row, out = db.conn.execute("SELECT value FROM session_state WHERE key = ?", (ANSWERS,)).fetchone(), []
    for text, counts in (json.loads(row["value"]) if row else {}).items():
        times = sum(counts.values())
        if times < 3:
            continue
        share = counts["done"] / times
        idea = "drop it?" if counts["closed"] / times >= 0.6 else "another time of day?" if counts["later"] / times >= 0.5 else ""
        out.append({"text": text, "times": times, **counts, "share": round(share, 2), "idea": idea})
    return sorted(out, key=lambda each: each["share"])


# ---------------------------------------------------------------------------
# tax

TAX_NOTE = "Usual dates, as published by tax advisers; I found no official notice for this year. Check ird.gov.np, above all when a day is a holiday. Some small businesses file VAT every four months."


def tax_dates(today: date, days: int = 120) -> list[dict[str, Any]]:
    """VAT and tax withheld on the 25th of the next Nepali month, the three instalments, and the yearly return."""
    out, now = [], ad_to_bs(today)
    for step in range(-1, days // 28 + 2):
        month = now["month"] - 1 + step
        year, month = now["year"] + month // 12, month % 12 + 1
        before = BS_MONTHS_EN[(month - 2) % 12]
        rows = [(25, f"VAT return and tax withheld (TDS) for {before}")]
        last = bs_month_length(year, month)
        rows += {9: [(last, "first instalment of income tax, 40% of the year")], 12: [(last, "second instalment, 70% of the year in all")], 3: [(last, "third instalment, 100% of the year in all")],
                 6: [(last, f"income tax return for {year - 1}/{year % 100:02d}")]}.get(month, [])
        for day, what in rows:
            when = bs_to_ad(year, month, day)
            if 0 <= (when - today).days <= days:
                out.append({"day": when.isoformat(), "bs": f"{day} {BS_MONTHS_EN[month - 1]} {year}", "what": what, "days_left": (when - today).days})
    return sorted(out, key=lambda each: each["day"])
