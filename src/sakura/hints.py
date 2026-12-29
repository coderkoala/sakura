"""A routine from a sentence, the end of certificates and domains, and reminders for a trip."""

import re
import tomllib
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Callable

from .capabilities import CapabilityError
from .instant import find_match
from .journeys import pick_trip
from .machine import certificate
from .privacy import write_private_text
from .records import RecordError
from .rules import Rule, load_rules, why_not_run

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
GROUPS = {"day": DAYS, "weekday": DAYS[:5], "workday": ("sun", *DAYS[:5]), "weekend": DAYS[5:]}  # in Nepal the week of work begins on Sunday
RIDE = re.compile(r"(?i)\b(flight|fly|plane|airport|bus|train|boarding)\b")


# ---------------------------------------------------------------------------
# every friday at five


def _days(text: str) -> list[str]:
    found: list[str] = []
    names = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    for word in re.findall(r"[a-z]+", text.lower()):
        word = word.removesuffix("s") if word not in DAYS else word
        if word in GROUPS:
            found += GROUPS[word]
        elif len(word) >= 3 and any(name.startswith(word) for name in names):
            found.append(word[:3])
        elif word not in ("and", "every", "on"):
            raise RecordError(f"I do not know the day {word!r}. Say day, weekday, weekend, or names such as friday")
    if not found:
        raise RecordError("say on which days")
    return [each for each in DAYS if each in found]


def _toml(value: Any) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(map(_toml, value)) + "]"
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    if not text.isprintable():
        raise RecordError("that has characters that do not belong into a rule")
    return f'"{text}"'


def every(app: Any, days: str, at: str, wants: list[Any]) -> dict[str, Any]:
    """Rules for things that Sakura can look up. What is no question it can answer becomes a plain reminder. A want can also be (name, tool, args)."""
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", at):
        raise RecordError("say the time as 17:00")
    names, chosen, rows, blocks = set(app.rules.rules), _days(days), [], []
    for each_want in wants:
        known = each_want if isinstance(each_want, tuple) else None
        want = known[0] if known else " ".join(each_want.split())
        if not want:
            continue
        match = SimpleNamespace(capability=app.registry.get(known[1]), args=known[2]) if known else find_match(want, app.registry.list(), require_ready=True)
        stem = re.sub(r"[^a-z0-9]+", "-", want.lower()).strip("-")
        stem = stem if re.match(r"[a-z]", stem) else f"routine-{stem}"
        stem = stem[:20].strip("-")
        name = next(each for number in range(1, 1000) if (each := stem if number == 1 else f"{stem}-{number}") not in names)
        names.add(name)
        lines = [f"[rules.{_toml(name)}]", 'when = "time"', f'at = "{at}"', f"days = {_toml(chosen)}"]
        reads = None
        if match:
            rule = Rule(name, "time", {"at": at}, do="run", run=match.capability.id, args=dict(match.args))
            reads = match.capability.id if why_not_run(app, rule, dict(match.args)) is None else None
        if reads:
            lines += ['do = "run"', f'run = "{reads}"']
            if match.args:
                lines.append("args = { " + ", ".join(f"{key} = {_toml(value)}" for key, value in match.args.items()) + " }")
        else:
            lines.append(f"say = {_toml(want.replace('{', '(').replace('}', ')'))}")
        rows.append({"name": name, "want": want, "run": reads})
        blocks.append("\n".join(lines))
    if not rows:
        raise RecordError("say what to do then")
    text = "\n\n".join(blocks) + "\n"
    tomllib.loads(text)
    return {"days": chosen, "at": at, "rules": rows, "text": text}


def keep_rules(app: Any, text: str) -> str:
    """Put the rules at the end of the owner's file. If the file would not be read any more, it stays as it was."""
    path = app.paths.rules_path.resolve()  # it can be a link into the dotfiles
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    if app.rules.problem:
        raise RecordError(f"the rules have a mistake already, so I leave the file alone: {app.rules.problem}")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_private_text(path, (before.rstrip() + "\n\n" if before.strip() else "") + text)
    if problem := load_rules(path).problem:
        write_private_text(path, before) if before else path.unlink()
        raise RecordError(f"the rules would not be right: {problem}")
    return str(path)


# ---------------------------------------------------------------------------
# certificates and domains


def sites(app: Any, today: date, ask: Callable[[str], dict[str, Any]] = certificate) -> list[dict[str, Any]]:
    """Ask each site that the owner has named for its certificate. Its end becomes the date of the record, so that it shows up in what is due."""
    out = []
    for item in app.records.list("site", today=today):
        host = str(item["fields"].get("host") or item["title"]).strip().lower()
        row: dict[str, Any] = {"id": item["id"], "host": host, "ends": None, "days": None, "problem": "", "domain": item["fields"].get("domain_until")}
        try:
            found = ask(host)
            row |= {"ends": found["ends"], "days": found["days"]}
        except CapabilityError as exc:
            row["problem"] = str(exc)
        ends = min(each for each in (row["ends"], row["domain"], "9999") if each)
        if ends != "9999" and ends != item["due_on"]:
            app.records.edit(item["id"], due=ends, today=today)
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# before a trip


def nudges(app: Any, name: str | None, today: date, *, hours: float = 3.0, now: datetime | None = None, yes: bool = False) -> dict[str, Any]:
    """Reminders for the papers, the packing, the check-in and when to leave. A second time only what is missing is added."""
    ctx, moment = app.executor.context(), now or datetime.now(timezone.utc)
    trip = pick_trip(ctx, name, today)
    zone = ctx.calendar.zone(None)[0]
    first, last = date.fromisoformat(trip["fields"]["from"]), date.fromisoformat(trip["fields"]["until"])
    evening = lambda day: datetime(day.year, day.month, day.day, 18, tzinfo=zone)  # noqa: E731
    rows = [(evening(first - timedelta(days=14)), f"{trip['title']} in two weeks: are passport, visa and insurance in order? sakura trip"), (evening(first - timedelta(days=1)), f"{trip['title']} tomorrow: pack, and charge everything")]
    for each in ctx.calendar.read_events():
        start = datetime.fromisoformat(each["start"]).astimezone(zone)
        if first <= start.date() <= last and RIDE.search(f"{each['summary']} {each['location']}"):
            if re.search(r"(?i)\b(flight|fly|plane)\b", each["summary"]):
                rows.append((start - timedelta(hours=24), f"Check in for {each['summary']}, {start:%A %H:%M}"))
            rows.append((start - timedelta(hours=hours), f"Leave for {each['summary']}, it goes at {start:%H:%M}"))
    known = {str(job["payload"].get("message") or "") for job in app.jobs.list(limit=100_000) if job["kind"] == "reminder"}
    out = []
    for when, text in sorted(rows):
        state = "past" if when <= moment else "known" if text in known else "new"
        if state == "new" and yes:
            app.jobs.submit_reminder(text, due_at=when.isoformat(timespec="seconds"))
        out.append({"at": when.isoformat(timespec="minutes"), "text": text, "state": state})
    return {"trip": trip["title"], "reminders": out, "saved": yes}
