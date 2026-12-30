"""Looking after what is kept: one screen for now, a time that suits several people, things that went stale, papers whose
names hold a date, what is stored about the owner, and why Sakura did something. Everything here reads and proposes.
"""

import json
import os
import re
import shutil
import sqlite3
import tempfile
import time as clock
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .audit import AuditLog
from .calendar import CalendarError
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import ContactError, city_today
from .db import local_day
from .focus import State, gaps, open_tasks
from .records import RecordError, when
from .study import card_lines, card_look
from .verify import VerificationResult

PAPER = re.compile(r"passport|visa|licen[cs]e|insurance|policy|contract|lease|warranty|permit|certificate|citizenship|ticket|bluebook|pollution", re.I)
DATED = re.compile(r"(?<!\d)(20\d\d)[-_. ]?(0[1-9]|1[0-2])[-_. ]?(0[1-9]|[12]\d|3[01])(?!\d)")
ENDS = re.compile(r"\b(?:exp|expires?|expiry|until|till|valid|ends?)\b", re.I)
STALE = {"task": 60, "checklist": 60, "habit": 21, "reading": 180}  # days without a sign of life
# What the owner can call it, and the tables behind it. A table that is not named is shown by its own name.
HELD = {"notes": "memories", "conversations": "conversations", "contacts": "contacts", "mail": "mail_messages", "drafts": "drafts", "open questions": "waiting_items",
        "commitments": "commitments", "renewals": "renewals", "records": "records", "entries of records": "record_log", "expenses": "expenses", "goals": "goals",
        "check-ins": "wellbeing_checkins", "voice memos": "voice_memos", "captures": "captures", "indexed documents": "doc_documents", "reminders and jobs": "jobs",
        "notifications": "notifications", "actions (audit)": "execution_records", "approvals": "approvals", "model calls": "model_calls", "undo steps": "undo_records",
        "watched files": "watched_files"}


# ---------------------------------------------------------------------------
# now


def _others(db: Any, today: date) -> dict[str, Any] | None:
    """Computers with a problem in the last report that a job made. No computer is asked now."""
    row = db.conn.execute("SELECT finished_at, result_json FROM jobs WHERE kind = 'capability' AND payload_json LIKE '%\"remote.fleet\"%' AND result_json IS NOT NULL ORDER BY finished_at DESC LIMIT 1").fetchone()
    if row is None:
        return None
    day = datetime.fromisoformat(row["finished_at"]).astimezone().date()
    hosts = json.loads(row["result_json"]).get("hosts") or []
    return {"days": (today - day).days, "all": len(hosts), "wrong": [f"{each['name']}: {(each.get('findings') or [each['verdict']])[0]}" for each in hosts if each["verdict"] != "ok"]}


def dash(ctx: Any, now: datetime) -> dict[str, Any]:
    zone = ctx.calendar.zone(None)[0]
    today = now.astimezone(zone).date()
    events = sorted((each for each in ctx.calendar.read_events() if datetime.fromisoformat(each["end"]) > now and datetime.fromisoformat(each["start"]).astimezone(zone).date() <= today),
                    key=lambda each: each["start"])
    timer = State(ctx.records.db).get("timer")
    due = [each for each in ctx.records.list(today=today) if each["next_due"] and each["next_due"] <= today.isoformat() and each["kind"] != "task"]
    reminders = []
    for row in ctx.records.db.conn.execute("SELECT due_at, payload_json FROM jobs WHERE kind = 'reminder' AND state IN ('scheduled', 'queued') ORDER BY due_at"):
        if row["due_at"] and (at := datetime.fromisoformat(row["due_at"]).astimezone(zone)).date() <= today:
            reminders.append({"at": at.strftime("%H:%M"), "what": json.loads(row["payload_json"])["message"], "late": at < now})
    waiting = ctx.records.db.conn.execute("SELECT COUNT(*) FROM approvals WHERE status = 'pending' AND expires_at > ?", (now.isoformat(),)).fetchone()[0]
    from .feeds import is_fresh, kept
    from .threads import top

    # The copy that is kept, when that feed is on. A look at the screen asks nobody.
    sky = next((each for each in kept(ctx.records.db, "weather")["data"]["days"] if each["date"] == today.isoformat()), None) if is_fresh(ctx.records.db, "weather", now) else None
    return {"date": today.isoformat(), "weather": f"{sky['sky']}, {sky['low']:.0f} to {sky['high']:.0f} C" if sky else None, "top": [each["title"] for each in top(ctx.records.db, ctx.records, today) if each["day"] == today.isoformat()], "timer": timer["title"] if timer else None,
            "events": [{"at": datetime.fromisoformat(each["start"]).astimezone(zone).strftime("%H:%M"), "what": each.get("summary", "")} for each in events[:6]],
            "reminders": reminders[:6],
            "tasks": [{"id": each["id"], "title": each["title"], "late": bool(each["next_due"] and each["next_due"] < today.isoformat())} for each in open_tasks(ctx, today)[:3]],
            "due": [{"id": each["id"], "title": each["title"], "kind": each["kind"]} for each in due[:6]], "due_all": len(due), "approvals": waiting, "others": _others(ctx.records.db, today)}


# ---------------------------------------------------------------------------
# people


def together(ctx: Any, names: list[str], minutes: int, first: date, days: int, now: datetime) -> dict[str, Any]:
    """Times within everybody's working day, 9 to 17 where they live, that are free in the owner's calendar. Their calendars are not known."""
    people = []
    for name in names:
        contact = ctx.contacts.resolve(name)
        if not contact["timezone"]:
            raise ContactError(f"the time zone of {contact['name']} is not known. To add it: sakura contacts edit {contact['id']} --timezone Europe/Berlin")
        people.append((contact["name"], ZoneInfo(contact["timezone"])))
    if not people:
        raise ContactError("say with whom")
    length, found = timedelta(minutes=minutes), []
    for ahead in range(days):
        day = first + timedelta(days=ahead)
        for start, end in gaps(ctx, day, now):
            at = start + timedelta(minutes=-start.minute % 30, seconds=-start.second)
            while at + length <= end:
                theirs = [(at.astimezone(zone), (at + length).astimezone(zone)) for _, zone in people]
                if all(begin.weekday() < 5 and time(9) <= begin.time() and begin.date() == stop.date() and stop.time() <= time(17) for begin, stop in theirs):
                    found.append({"start": at.isoformat(timespec="minutes"), "theirs": {name: begin.strftime("%H:%M") for (name, _), (begin, _) in zip(people, theirs, strict=True)}})
                    break  # one a day, so that there is a choice of days
                at += timedelta(minutes=30)
        if len(found) == 3:
            break
    return {"minutes": minutes, "slots": found, "with": [name for name, _ in people]}


# ---------------------------------------------------------------------------
# what went stale


def stale(ctx: Any, today: date) -> list[dict[str, Any]]:
    """Open things without a sign of life. Keep, put off or drop is the owner's to say."""
    out = []
    for each in ctx.records.list(today=today):
        most = STALE.get(each["kind"])
        if most is None or (each["next_due"] or "") > today.isoformat() and each["kind"] != "habit":
            continue
        log = ctx.records.log_of(each["id"])
        last = max([date.fromisoformat(local_day(each["updated_at"])), *(date.fromisoformat(entry["on_date"]) for entry in log)])
        if (today - last).days >= most:
            out.append({"id": each["id"], "kind": each["kind"], "title": each["title"], "days": (today - last).days})
    if ctx.goals is not None:
        for goal in ctx.goals.export_data():
            days = (today - date.fromisoformat(local_day(goal["updated_at"]))).days
            if goal["status"] == "active" and days >= 60:
                out.append({"id": goal["id"], "kind": "goal", "title": goal["title"], "days": days})
    return sorted(out, key=lambda each: -each["days"])


def note_care(ctx: Any, now: datetime) -> dict[str, Any]:
    """Notes that say the same, that end soon, or whose project folder is gone."""
    notes = ctx.memory.list() if ctx.memory is not None else []
    words = {each["id"]: set(re.findall(r"\w+", (each["content"] or "").lower())) for each in notes}
    twins = []
    for at, one in enumerate(notes):
        for other in notes[at + 1:]:
            both, either = words[one["id"]] & words[other["id"]], words[one["id"]] | words[other["id"]]
            if len(both) >= 3 and len(both) / len(either) >= 0.8 and one.get("project_path") == other.get("project_path"):
                twins.append(sorted((one["id"], other["id"])))
    ends = [{"id": each["id"], "ends": local_day(each["expires_at"])} for each in notes if each.get("expires_at") and now < datetime.fromisoformat(each["expires_at"]) <= now + timedelta(days=14)]
    gone = [each["id"] for each in notes if each.get("project_path") and not Path(each["project_path"]).is_dir()]
    return {"twins": twins[:30], "ends": ends, "gone": gone, "count": len(notes)}


# ---------------------------------------------------------------------------
# papers


def _files(folder: Path, seconds: float = 8.0) -> list[Path]:
    ends, out = clock.monotonic() + seconds, []
    for base, folders, names in os.walk(folder):
        folders[:] = sorted(name for name in folders if not name.startswith(".") and name not in ("node_modules", "__pycache__"))
        out += [Path(base) / name for name in names if not name.startswith(".")]
        if clock.monotonic() > ends or len(out) > 200_000:
            break
    return out


def _folder(given: str | None, ctx: Any) -> Path:
    folder = Path(given.replace("~", str(Path.home()), 1) if given and given.startswith("~") else given or Path.home() / "Documents")
    folder = folder if folder.is_absolute() else Path(ctx.cwd) / folder
    if not folder.is_dir():
        raise RecordError(f"there is no folder {folder}")
    return folder


def dated_papers(ctx: Any, folder: Path, today: date) -> list[dict[str, Any]]:
    """Papers whose file name says when they end. Files are not opened. What is already in the renewals is left out."""
    known = {each["expires_on"] for each in ctx.renewals.export_data()} if ctx.renewals is not None else set()
    out = []
    for path in _files(folder):
        words = re.sub(r"[_-]", " ", path.stem)
        if not PAPER.search(words) or not ENDS.search(words):
            continue
        for match in DATED.finditer(path.stem):
            try:
                day = date(int(match[1]), int(match[2]), int(match[3]))
            except ValueError:
                continue
            if day >= today - timedelta(days=365) and day.isoformat() not in known:
                out.append({"file": str(path), "ends": day.isoformat(), "days": (day - today).days})
    return sorted(out, key=lambda each: each["ends"])[:50]


def old_files(folder: Path, years: int, today: date) -> dict[str, Any]:
    """Files that nobody changed for years, by their folder. A paper for the tax office may have to stay longer."""
    before, groups = clock.mktime((today - timedelta(days=round(365.25 * years))).timetuple()), {}
    for path in _files(folder):
        try:
            stat = path.lstat()
        except OSError:
            continue
        if stat.st_mtime < before and not path.is_symlink():
            group = groups.setdefault(str(path.parent), {"folder": str(path.parent), "files": 0, "bytes": 0})
            group["files"] += 1
            group["bytes"] += stat.st_size
    return {"years": years, "folders": sorted(groups.values(), key=lambda each: -each["bytes"])[:20], "files": sum(each["files"] for each in groups.values()),
            "bytes": sum(each["bytes"] for each in groups.values())}


# ---------------------------------------------------------------------------
# what is kept, and why something was done


def held(ctx: Any) -> dict[str, Any]:
    """How much of what is stored, in one database on this computer. Numbers only."""
    db = ctx.records.db
    tables = {row[0] for row in db.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    items = [{"what": name, "count": db.conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]} for name, table in HELD.items() if table in tables]
    path = Path(db.path)
    return {"file": str(path), "bytes": sum(each.stat().st_size for each in (path, path.with_name(path.name + "-wal")) if each.exists()), "items": [each for each in items if each["count"]]}


def why(ctx: Any, which: int | None) -> dict[str, Any]:
    """One action from the audit log in words: who asked, which rule let it run, whether it was checked."""
    log = AuditLog(ctx.records.db)
    record = log.get(which) if which else next((each for each in log.list(limit=30) if each["capability_id"] != "trust.why"), None)
    if record is None:
        raise RecordError(f"there is no action {which}" if which else "nothing was done yet")
    def read(name: str) -> dict[str, Any]:
        value = record.get(name) or record.get(name + "_json") or {}
        value = json.loads(value) if isinstance(value, str) else value
        return value if isinstance(value, dict) else {}
    checked = read("verification")
    return {"id": record["id"], "what": record["capability_id"], "at": record["started_at"], "actor": record["actor"], "source": record["source"], "policy": record["policy_decision"],
            "approval": record["approval_id"], "status": record["status"], "passed": checked.get("passed"), "reasons": [str(each) for each in read("details").get("reasons", [])][:6]}


# ---------------------------------------------------------------------------
# glossary and bookmarks


def spellings(records: Any, text: str) -> list[tuple[str, str]]:
    """Words of a text that the glossary writes in another way: (as it stands, as it should be)."""
    found = []
    for each in records.list("word"):
        for wrong in each["fields"].get("not", []):
            if match := re.search(rf"(?<!\w){re.escape(wrong)}(?!\w)", text, re.I):
                if match[0] != each["title"]:
                    found.append((match[0], each["title"]))
    return found


def bookmarks(home: Path) -> list[dict[str, str]]:
    """The bookmarks of Firefox, from a copy, since the browser may have the file open."""
    places = [path for base in (".mozilla/firefox", "snap/firefox/common/.mozilla/firefox", ".var/app/org.mozilla.firefox/.mozilla/firefox") for path in (home / base).glob("*/places.sqlite")]
    if not places:
        raise RecordError("no bookmarks of Firefox were found")
    out: dict[str, dict[str, str]] = {}
    for place in places:
        with tempfile.TemporaryDirectory(prefix="sakura-bookmarks-") as folder:
            for end in ("", "-wal"):
                if (source := place.with_name(place.name + end)).exists():
                    shutil.copyfile(source, Path(folder) / f"places.sqlite{end}")
            db = sqlite3.connect(Path(folder) / "places.sqlite")
            try:
                rows = db.execute("SELECT b.title, p.title, p.url, f.title FROM moz_bookmarks b JOIN moz_places p ON p.id = b.fk LEFT JOIN moz_bookmarks f ON f.id = b.parent WHERE b.type = 1 ORDER BY b.dateAdded").fetchall()
            except sqlite3.Error as exc:
                raise RecordError(f"the bookmarks could not be read: {exc}") from exc
            finally:
                db.close()
        for title, page, url, group in rows:
            if re.match(r"https?://", url or ""):
                out.setdefault(url, {"title": " ".join((title or page or url).split())[:200], "link": url, "folder": group or ""})
    return list(out.values())


def take_bookmarks(ctx: Any, found: list[dict[str, str]], folder: str) -> dict[str, int]:
    """Into the reading queue, each address once, also when it was read already."""
    known = {each["fields"].get("link") for each in ctx.records.list("reading", closed=True)}
    titles = {each["title"].lower() for each in ctx.records.list("reading")}
    chosen = [each for each in found if not folder or each["folder"].lower() == folder.lower()]
    if not chosen:
        raise RecordError(f"no bookmark is in a folder {folder!r}. There are: {', '.join(sorted({each['folder'] for each in found if each['folder']})) or 'none'}")
    added = 0
    for each in chosen:
        if each["link"] in known:
            continue
        title = each["title"]
        if title.lower() in titles:
            title = f"{title[:150]} ({re.sub(r'^https?://(?:www[.])?', '', each['link'])[:40]})"
        if title.lower() in titles:
            continue
        ctx.records.add("reading", title, fields={"link": each["link"]})
        titles.add(title.lower())
        known.add(each["link"])
        added += 1
    return {"added": added, "left_out": len(chosen) - added}


# ---------------------------------------------------------------------------
# in words


def dash_lines(output: dict[str, Any]) -> list[str]:
    lines = [f"{date.fromisoformat(output['date']):%A %-d %B}" + (f", {output['weather']}" if output.get("weather") else "") + (f". Running: {output['timer']}" if output["timer"] else "")]
    lines += [f"{each['at']}  {each['what']}" for each in output["events"]] or ["Nothing more in the calendar today."]
    lines += [f"{each['at']}  Reminder: {each['what']}" + (" (not shown yet)" if each["late"] else "") for each in output.get("reminders") or []]
    lines += [f"What matters today: {', '.join(output['top'])}"] if output.get("top") else []
    lines += ["Next:", *(f"- #{each['id']} {each['title']}" + (" (late)" if each["late"] else "") for each in output["tasks"])] if output["tasks"] else []
    if output["due"]:
        more = output["due_all"] - len(output["due"])
        lines.append("Due: " + ", ".join(each["title"] for each in output["due"]) + (f" and {more} more" if more else ""))
    if output["approvals"]:
        lines.append(f"{output['approvals']} waiting for your approval: sakura approvals list")
    if others := output.get("others"):
        age = "today" if others["days"] <= 0 else "yesterday" if others["days"] == 1 else f"{others['days']} days ago"
        lines.append(f"Other computers, looked at {age}: " + ("; ".join(others["wrong"]) or f"all {others['all']} are all right"))
    return lines


def together_lines(output: dict[str, Any]) -> list[str]:
    if not output["slots"]:
        return ["No time in these days is within everybody's working hours and free in your calendar."]
    lines = [f"{datetime.fromisoformat(each['start']):%A %-d %B %H:%M} (" + ", ".join(f"{name} {at}" for name, at in each["theirs"].items()) + ")" for each in output["slots"]]
    return [f"{output['minutes']} minutes, free for you and in working hours for {', '.join(output['with'])}:", *(f"- {each}" for each in lines), "Their calendars are not known to me."]


def stale_lines(output: dict[str, Any]) -> list[str]:
    lines = [f"- {each['kind']} #{each['id']} {each['title']}: nothing for {each['days']} days" for each in output["items"]]
    return [*lines, "Keep, put off or drop: sakura todo later NUMBER someday, sakura records close NUMBER"] if lines else ["Nothing has gone stale."]


def note_lines(output: dict[str, Any]) -> list[str]:
    lines = [f"- notes {one} and {other} say nearly the same" for one, other in output["twins"]] + [f"- note {each['id']} ends on {each['ends']}" for each in output["ends"]]
    lines += [f"- note {number} belongs to a folder that is gone" for number in output["gone"]]
    return lines or [f"Your {output['count']} notes are in order."]


def paper_lines(output: dict[str, Any]) -> list[str]:
    return [f"- {Path(each['file']).name}: {'ended' if each['days'] < 0 else 'ends'} {each['ends']}, {when(each['days'])}" for each in output["items"]] or ["No file name there says when a paper ends, or you have them all in your renewals."]


def old_lines(output: dict[str, Any]) -> list[str]:
    if not output["files"]:
        return [f"Nothing there is older than {output['years']} years."]
    lines = [f"{output['files']} files, {output['bytes'] / 1e6:.0f} MB, were not changed for {output['years']} years. Nothing was moved."]
    return [*lines, *(f"- {each['folder']}: {each['files']} files, {each['bytes'] / 1e6:.1f} MB" for each in output["folders"])]


def held_lines(output: dict[str, Any]) -> list[str]:
    return [f"All of it is in one file on this computer, {output['bytes'] / 1e6:.1f} MB: {output['file']}", *(f"- {each['count']} {each['what']}" for each in output["items"]),
            "To take it with you: sakura data export. To delete a part: sakura data delete --scope"]


def why_lines(output: dict[str, Any]) -> list[str]:
    asked = {"user": "you asked for it", "model": "the model chose it for your question"}.get(output["actor"], output["actor"])
    lines = [f"#{output['id']} {output['what']}, {datetime.fromisoformat(output['at']).astimezone():%A %-d %B %H:%M}: {asked} (by way of {output['source']})."]
    lines.append(f"Rule: {output['policy'].replace('_', ' ')}" + (f", with your approval {output['approval']}" if output["approval"] else "") + (f" ({'; '.join(output['reasons'])})" if output["reasons"] else "") + ".")
    return [*lines, f"It {output['status'].replace('_', ' ')}" + (", and the check afterwards passed." if output["passed"] else ", and the check afterwards did not pass." if output["passed"] is False else ".")]


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "years", "minutes", "id", "count") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def upkeep_capabilities() -> list[Capability]:
    def make(name: str, says: str, work: Any, answer: Any, args: dict[str, ArgSpec], examples: Any, phrases: tuple[str, ...], *, moves: bool = False) -> Capability:
        effect = "read what you keep in Sakura" if name not in ("tidy.old", "renewals.sweep") else "read names, sizes and dates of files"

        def at(ctx: CapabilityContext, given: dict[str, Any], moment: datetime) -> dict[str, Any]:
            if None in (ctx.records, ctx.contacts, ctx.calendar):
                raise CapabilityError("your local records are not available here")
            try:
                return {"as_of": moment.isoformat(), **work(ctx, given, moment)}
            except (RecordError, ContactError, CalendarError) as exc:
                raise CapabilityError(str(exc)) from exc

        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            if moves:  # the audit log and the database grow with this very answer
                return VerificationResult(len(output) > 1, "read from the local database")
            same = at(ctx, given, datetime.fromisoformat(output["as_of"])) == output
            return VerificationResult(same, "read again, the same" if same else "something changed meanwhile")

        return Capability(id=name, description=says, args=args, risk=frozenset({"read"}), permission=effect, idempotency="read-only; safe to retry", rollback="none needed (read-only)",
                          run_fn=lambda ctx, given: at(ctx, given, datetime.now(timezone.utc).replace(microsecond=0)), verify_fn=verify, answer_fn=lambda ctx, given, output: answer(output),
                          timeout_s=40.0, on_shelf=True, examples=examples, phrases=phrases, log_fn=_quiet, preview_fn=lambda given, ctx: {"mutates": False, "effect": effect})

    folder = {"folder": ArgSpec("str", "which folder, else Documents", max_length=500)}
    return [
        make("brief.dash", "One small screen: the rest of today, tasks, what is due, approvals.", lambda ctx, given, now: dash(ctx, now), dash_lines, {},
             (("show my dashboard", {}), ("dashboard", {}), ("what is next", {})), ("dashboard",)),
        make("calendar.together", "Times that suit you and people in other time zones.",
             lambda ctx, given, now: together(ctx, given["people"], given.get("minutes", 30), now.astimezone(ctx.calendar.zone(None)[0]).date(), given.get("days", 7), now), together_lines,
             {"people": ArgSpec("list[str]", "names of contacts", required=True), "minutes": ArgSpec("int", "how long", min_value=5, max_value=480),
              "days": ArgSpec("int", "how many days ahead", min_value=1, max_value=60)}, (), ("time zones", "meet with")),
        make("todo.stale", "Tasks, habits, lists and goals without a sign of life, to keep or drop.", lambda ctx, given, now: {"items": stale(ctx, city_today())}, stale_lines, {},
             (("what has gone stale", {}), ("what can I drop", {}), ("what should I stop doing", {})), ("stale",)),
        make("review.memory", "Remembered notes that are double, end soon or lost their project.", lambda ctx, given, now: note_care(ctx, now), note_lines, {},
             (("are my notes in order", {}), ("do I have duplicate notes", {})), ("duplicates",)),
        make("review.cards", "The user's cards for learning: how many are due in which deck, and the next ones with their answers. To quiz the user, ask one at a time, never show the answer first, and wait for theirs. At the end call `review.answered` once with the `card` numbers. To make a card, `records.add`: kind fact, the question as title, fields {\"answer\": ..., \"deck\": ...}; several cards go into one plan.",
             lambda ctx, given, now: card_look(ctx.records, given.get("deck") or "", city_today()), card_lines, {"deck": ArgSpec("str", "one deck, such as biology", max_length=100)},
             (("how many cards are due", {}), ("what do I have to learn today", {}), ("which decks do I have", {}), ("show my decks", {})), ("quiz me", "flashcards", "make flashcards", "cards to learn", "study for", "test me on", "exam")),
        make("renewals.sweep", "Papers in a folder whose file name says when they end.", lambda ctx, given, now: {"items": dated_papers(ctx, _folder(given.get("folder"), ctx), city_today())}, paper_lines, folder,
             (("which of my papers end soon", {}), ("which documents expire by their name", {})), ("expiry dates",)),
        make("tidy.old", "Files that nobody changed for years, by folder. Moves nothing.", lambda ctx, given, now: old_files(_folder(given.get("folder"), ctx), given.get("years", 7), city_today()), old_lines,
             {**folder, "years": ArgSpec("int", "how many years", min_value=1, max_value=50)}, (("which documents are older than 7 years", {"years": 7}), ("which old documents can go", {})), ("old files", "retention")),
        make("privacy.map", "How much Sakura keeps about the owner, by sort, and in which file.", lambda ctx, given, now: held(ctx), held_lines, {},
             (("what do you store about me", {}), ("what do you keep about me", {}), ("where is my data", {})), ("stored",), moves=True),
        make("trust.why", "Why Sakura did something: who asked, which rule, whether it was checked.", lambda ctx, given, now: why(ctx, given.get("action")), why_lines,
             {"action": ArgSpec("int", "its number in the audit log, else the last one", min_value=1, max_value=2**31)},
             (("why did you do that", {}), ("explain action 12", {"action": 12})), ("why did you",), moves=True),
    ]
