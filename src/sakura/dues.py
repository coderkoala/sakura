"""One dated list of everything that has a deadline, how something was done last time, and mail that the owner forwards to himself."""

import re
from datetime import date, datetime, timedelta
from typing import Any

from .db import local_day
from .feeds import _get, _set
from .history import _one, everything
from .privacy import redact_secrets
from .threads import _telling

MONTHS = {name: number for number, name in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DAY = re.compile(rf"\b(\d{{4}})-(\d{{2}})-(\d{{2}})\b|\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH}\b\.?,?(?:\s+(\d{{4}}))?|\b{_MONTH}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b,?(?:\s+(\d{{4}}))?", re.I)
_UNTIL = re.compile(r"\b(deadline|due|submit(?:ted)?|no later than|last (?:day|date)|expires?|closes?|before|until|by)\b", re.I)
MAIL_DAYS, MOST_READ = 120, 60


# ---------------------------------------------------------------------------
# every deadline


def dates_in(text: str, written: date) -> list[tuple[date, str]]:
    """Days that a text gives as a deadline. A day without a year is the next one after the text was written."""
    found = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text[:20_000]):
        for each in _DAY.finditer(sentence):
            if not _UNTIL.search(sentence[max(0, each.start() - 40) : each.start()]):
                continue
            year, month, day, day_1, month_1, year_1, month_2, day_2, year_2 = each.groups()
            if (month_1 or month_2) in ("may", "march"):  # the verbs
                continue
            try:
                if year:
                    when = date(int(year), int(month), int(day))
                else:
                    number, name, given = int(day_1 or day_2), MONTHS[(month_1 or month_2)[:3].lower()], year_1 or year_2
                    when = date(int(given) if given else written.year, name, number)
                    if not given and when < written:
                        when = when.replace(year=written.year + 1)
            except ValueError:
                continue
            found.append((when, _one(sentence, 140)))
    return found


def deadlines(ctx: Any, today: date, days: int = 30) -> list[dict[str, Any]]:
    """What is late, and what is due in these days. `sure` is false where the day was only read in a text."""
    last, out = today + timedelta(days=days), []

    def add(day: Any, text: str, kind: str, ref: str, *, sure: bool = True) -> None:
        when = date.fromisoformat(str(day)[:10]) if day else None
        if when and when <= last and (sure or when >= today):
            out.append({"day": when.isoformat(), "text": _one(text, 160), "kind": kind, "ref": ref, "sure": sure, "late": when < today})

    for item in ctx.records.list(today=today):
        add(item["next_due"], item["title"], item["kind"], f"#{item['id']}")
    for item in ctx.commitments.export_data() if ctx.commitments else []:
        if item["status"] == "open":
            add(item["due_date"], item["task"] if item["direction"] != "incoming" else f"promised to you: {item['task']}", "promise", f"commitment #{item['id']}")
    for item in ctx.goals.export_data() if ctx.goals else []:
        if item["status"] == "active":
            add(item["target_date"], item["title"], "goal", f"goal #{item['id']}")
    for item in ctx.renewals.list() if ctx.renewals else []:
        add(item["expires_on"], f"{item['item']} ends", "renewal", f"renewal #{item['id']}")
    from .closing import birthdays

    for item in birthdays(ctx, today, days):
        add(item["day"], f"birthday of {item['name']}", "birthday", f"contact #{item['id']}")
    for item in ctx.waiting.export_data() if ctx.waiting else []:
        if item["state"] == "waiting":
            add(item["expected_by"], f"an answer from {item['person']}: {item['question']}", "answer", f"waiting #{item['id']}")
    for item in ctx.calendar.read_events() if ctx.calendar else []:
        if re.search(r"\b(deadline|due|submit|last (?:day|date))\b", item.get("summary", ""), re.I):
            add(date_here(ctx, item["start"]), item["summary"], "event", f"event {item['uid'][:8]}")
    # What is only written somewhere: a mail, a note, a page of a document.
    for item in ctx.mail.export_data() if ctx.mail else []:
        written = date.fromisoformat(local_day(item["received_at"]))
        if item["mailbox"] not in ("spam", "sent") and (today - written).days <= MAIL_DAYS:
            for when, said in dates_in(f"{item['subject']}\n{item['body']}", written):
                add(when.isoformat(), said, "mail", f"mail #{item['id']}, {item['from_name'] or item['from_email']}", sure=False)
    for item in ctx.memory.list(include_sensitive=False) if ctx.memory else []:
        for when, said in dates_in(item["content"], date.fromisoformat(local_day(item["created_at"]))):
            add(when.isoformat(), said, "note", f"note #{item['id']}", sure=False)
    pages = ctx.records.db.conn.execute(
        "SELECT c.content, c.start_line, d.path, d.indexed_at, d.mtime_ns FROM doc_chunks c JOIN doc_documents d ON d.id = c.document_id "
        "WHERE c.content LIKE '%deadline%' OR c.content LIKE '%due%' OR c.content LIKE '%no later than%' OR c.content LIKE '%expires%' ORDER BY d.id, c.chunk_index LIMIT 2000").fetchall()
    for row in pages:
        for when, said in dates_in(row["content"], date.fromtimestamp(row["mtime_ns"] / 1e9) if row["mtime_ns"] else date.fromisoformat(local_day(row["indexed_at"]))):
            add(when.isoformat(), said, "document", f"{row['path']}:{row['start_line']}", sure=False)
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for each in out:
        best.setdefault((each["day"], each["text"].casefold()), each)
    kept = sorted(best.values(), key=lambda each: (each["day"], not each["sure"], each["text"]))
    read = [each for each in kept if not each["sure"]][:MOST_READ]
    return [each for each in kept if each["sure"] or each in read]


def date_here(ctx: Any, start: str) -> str:
    return datetime.fromisoformat(start).astimezone(ctx.calendar.zone(None)[0]).date().isoformat()


def deadline_lines(items: list[dict[str, Any]], today: date) -> list[str]:
    if not items:
        return ["Nothing has a deadline in these days."]
    lines = []
    for each in items:
        day = date.fromisoformat(each["day"])
        left = (day - today).days
        when = "today" if left == 0 else "tomorrow" if left == 1 else f"{-left} days late" if left < 0 else f"in {left} days"
        lines.append(f"{day:%a %-d %b} ({when})  {each['text']}  [{each['kind']}, {each['ref']}]" + ("" if each["sure"] else "  read in the text"))
    return lines


# ---------------------------------------------------------------------------
# how was this done last time


def last_time(ctx: Any, about: str, today: date) -> dict[str, Any]:
    """Old notes, finished tasks, the owner's documents and what Sakura itself ran. No shell history: Sakura does not read it."""
    wanted = _telling(about)
    if not wanted:
        return {"about": about, "notes": [], "documents": [], "ran": []}

    def fits(text: str) -> int:
        return len(wanted & _telling(text))

    least = min(2, len(wanted))
    notes = [(fits(f"{each['text']} {each['more']}"), each) for each in everything(ctx) if each["kind"] in ("note", "fix", "answer", "lesson", "decision", "journal", "task", "checklist", "time", "voice")]
    # One shared word is enough when nothing shares more: the note may say "deploy" where the question says "put online".
    enough = least if any(score >= least for score, _ in notes) else 1
    notes = sorted(((score, each) for score, each in notes if score >= enough), key=lambda pair: (pair[0], pair[1]["day"] or ""), reverse=True)
    ran = []
    for row in ctx.records.db.conn.execute("SELECT id, kind, payload_json, finished_at, state FROM jobs WHERE kind != 'reminder' AND finished_at IS NOT NULL ORDER BY finished_at DESC LIMIT 500"):
        said = redact_secrets(row["payload_json"])[0]
        if fits(re.sub(r"[^\w\s-]", " ", said)) >= least:
            ran.append({"job": row["id"], "day": local_day(row["finished_at"]), "state": row["state"], "what": _one(said, 200)})
    documents = []
    if ctx.documents:
        found = ctx.documents.search(about, limit=5, use_embeddings=False)
        for each in found["results"] if isinstance(found, dict) else found:
            documents.append({"path": each["path"], "line": each["start_line"], "text": _one(each.get("snippet") or each.get("content") or "", 240)})
    return {"about": about, "notes": [{"ref": each["ref"], "day": each["day"], "text": each["text"], "more": _one(each["more"], 300)} for _, each in notes[:6]], "documents": documents, "ran": ran[:5]}


def last_time_lines(output: dict[str, Any]) -> list[str]:
    lines = [f"- {each['day'] or ''} {each['text']}" + (f"\n    {each['more']}" if each["more"] and each["more"] not in each["text"] else "") + f"  [{each['ref']}]" for each in output["notes"]]
    lines += [f"- {each['day']} ran as a job, {each['state']}: {each['what']}  [{each['job']}]" for each in output["ran"]]
    lines += [f"- {each['path']}:{each['line']}  {each['text']}" for each in output["documents"]]
    return lines or [f"Nothing is written down about {output['about']!r}. To keep it for the next time: sakura records add lesson NAME lesson='...'"]


# ---------------------------------------------------------------------------
# mail that the owner sends to himself

WORDS = ("todo", "task", "note", "expense", "spent", "remind", "reminder", "event")
SEEN = "mail.forwarded"


def forwarded(app: Any) -> int:
    """`todo: buy milk` in the subject of a mail from the owner's own address lands in the inbox. A sender can be forged, so nothing is done before the owner says so."""
    mine = {each.lower() for each in _get(app.db, "mail.me", [])}
    newest = app.db.conn.execute("SELECT COALESCE(MAX(id), 0) FROM mail_messages").fetchone()[0]
    seen = _get(app.db, SEEN, None)
    if seen is None or newest < seen["id"]:  # mail that was there before is not looked at
        _set(app.db, SEEN, {"id": newest})
        return 0
    if newest == seen["id"] or not mine:
        return 0
    count, last = 0, seen["id"]
    for row in app.db.conn.execute("SELECT id, from_email, mailbox, subject, body FROM mail_messages WHERE id > ? ORDER BY id LIMIT 200", (last,)).fetchall():
        subject = " ".join(re.sub(r"^\s*(?:(?:fwd?|re)\s*:\s*)+", "", row["subject"] or "", flags=re.I).split())
        word = subject.partition(":")[0].strip().lower()
        if row["from_email"].lower() in mine and row["mailbox"] != "spam" and ":" in subject and word in WORDS:
            text = subject if subject.partition(":")[2].strip() else f"{subject} {_one(row['body'], 300)}"
            app.captures.add(text[:1000], source=f"mail:{row['id']}")
            count += 1
        last = row["id"]
    _set(app.db, SEEN, {"id": last})
    if count:
        app.jobs.announce("Sakura", f"{count} {'thing' if count == 1 else 'things'} came by mail from you: sakura capture inbox")
    return count
