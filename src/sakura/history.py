"""Everything Sakura keeps, seen as one: search, a page for a person or topic, one day, a month or a year, and this day in other years.

`everything` turns each store into the same small items. What is on top of it only filters, counts and groups them, and names
where each item is from. Nothing is written and nothing is summed up by a model.
"""

import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from .amounts import money
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .db import local_day
from .plural import many
from .records import KINDS, SPORT, RecordError, clock, line, parse_day, when
from .verify import VerificationResult

MOST = 20  # items in one answer
OPEN_FIRST = {"commitment", "waiting", "owed"}


def _one(value: Any, most: int = 200) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= most else text[: most - 3] + "..."


# What is written down to be done, taken or followed later. That it was written down is not that it was done: "Gym", planned for tomorrow, stood among what was done today.
PLANNED = {"task": "task", "bill": "bill", "subscription": "subscription", "recipe": "recipe", "habit": "habit", "medicine": "medicine", "routine": "routine", "checklist": "checklist", "packing": "packing list", "measure": "measure", "symptom": "symptom",
           "benchmark": "comparison", "exam": "exam", "build": "project", "trip": "trip", "warranty": "warranty", "saving": "saving goal", "reading": "book", "part": "part"}


def everything(ctx: Any) -> list[dict[str, Any]]:
    """`day` is when it happened, `text` is what is shown, `more` can be searched too, `open` is not settled yet."""
    out: list[dict[str, Any]] = []

    def add(kind: str, number: Any, day: Any, text: str, more: Any = "", *, is_open: bool = False, done: bool = False, new: str = "") -> None:
        out.append({"kind": kind, "ref": f"{kind} #{number}", "day": local_day(day), "text": _one(text), "more": str(more or ""), "open": is_open, "done": done, "new": new})

    def store(name: str) -> Any:
        return getattr(ctx, name, None)

    if store("memory"):
        for item in ctx.memory.list(include_sensitive=False):
            add("note", item["id"], item["created_at"], item["content"], item["content"])
    if store("contacts"):
        for item in ctx.contacts.export_data():
            about = ", ".join(each for each in (item["role"], item["org"]) if each)
            add("contact", item["id"], item["last_contacted"], item["name"] + (f" ({about})" if about else ""),
                " ".join([*item["aliases"], *item["emails"], *item["tags"], item["how_met"], item["notes"]]))
    if store("commitments"):
        for item in ctx.commitments.export_data():
            done = item["status"] == "done"
            who = "you said: " if item["direction"] != "incoming" else "promised to you: "
            add("commitment", item["id"], item["done_at"] if done else item["created_at"], who + item["task"] + (f" (due {item['due_date']})" if item["due_date"] else ""),
                f"{item['text']} {item['source']}", is_open=item["status"] == "open", done=done)
    if store("waiting"):
        for item in ctx.waiting.export_data():
            add("waiting", item["id"], item["answered_at"] or item["sent_at"], f"you asked {item['person']}: {item['question']}", item["note"], is_open=item["state"] == "waiting")
    if store("mail"):
        for item in ctx.mail.export_data():
            add("mail", item["id"], item["received_at"], f"{item['from_name'] or item['from_email']}: {item['subject']}",
                " ".join([item["from_email"], *item["to"], *item["cc"], item["body"]]))
    if store("drafts"):
        for item in ctx.drafts.export_data():
            add("draft", item["id"], item["sent_at"] or item["created_at"], f"{'sent' if item['sent_at'] else 'draft'} to {', '.join(item['to']) or 'nobody yet'}: {item['subject']}", item["body"])
    if store("captures"):
        for item in ctx.captures.export_data():
            if item["state"] == "inbox":  # the others became something that is listed itself
                add("capture", item["id"], item["created_at"], item["text"])
        for item in ctx.captures.export_expenses():
            add("expense", item["id"], item["spent_on"], f"{item['amount']} {item['currency']} {item['note']}")
    if store("goals"):
        for item in ctx.goals.export_data():
            add("goal", item["id"], item["done_at"] or item["created_at"], item["title"], " ".join([item["notes"], *(str(each.get("note", "")) for each in item["updates"])]),
                is_open=item["status"] == "active", done=item["status"] == "done")
    if store("voice"):
        for item in ctx.voice.export_data():
            add("voice", item["id"], item["recorded_at"], item["title"], item["transcript"])
    if store("wellbeing"):
        for item in ctx.wellbeing.export_data():
            add("wellbeing", item["id"], item["date"], ", ".join([*([f"mood {item['mood']} of 5"] if item["mood"] is not None else []), *([f"slept {item['sleep_hours']:g} h"] if item["sleep_hours"] is not None else [])]), item["note"])
    if store("renewals"):
        for item in ctx.renewals.list():
            add("renewal", item["id"], None, f"{item['item']}, until {item['expires_on']}", f"{item['kind']} {item['notes']}")
    if store("calendar"):
        for item in ctx.calendar.read_events():
            add("event", item["uid"][:8], item["start"], item.get("summary", ""), f"{item.get('location', '')} {item.get('description', '')}")
    if store("records"):
        for item in ctx.records.list(closed=True):
            kind, fields = KINDS[item["kind"]], item["fields"]
            words = " ".join("; ".join(value) if isinstance(value, list) else str(value) for value in fields.values())
            finished = kind.closes and bool(item["last"])
            timed = kind.id == "benchmark" and SPORT.fullmatch(item["title"])
            if kind.id not in ("time", "journal") and not timed:  # their entries say it all
                said = {"owed": f"{fields.get('who')} owes you {item.get('open_amount')}" if fields.get("direction") == "to me" else f"you owe {fields.get('who')} {item.get('open_amount')}"}
                add(kind.id, item["id"], fields.get("arrived") or item["created_at"], f"{item['title']}: {said.get(kind.id) or _one(words, 160)}" if words else item["title"], words,
                    is_open=item["closed_at"] is None and (kind.id == "task" or item.get("open_amount", 0) > 0), new=item["title"] if kind.id in PLANNED else "")
            for each in ctx.records.log_of(item["id"]):
                number = f" {each['value']:g}" if each["value"] is not None else ""
                said_so = each["note"].lower().startswith(kind.done)  # "paid, Paid NPR 2340"
                text = each["note"] if kind.id == "journal" else f"{item['title']}: {each['note'][:1].lower()}{each['note'][1:]}" if said_so and each["value"] is None else f"{item['title']}: {kind.done}{number}{' min' if kind.id == 'time' else ''}" + (f", {each['note']}" if each["note"] else "")
                if timed and each["value"] is not None:
                    text = f"{item['title']} in {clock(each['value'])}" + (f", {each['note']}" if each["note"] else "")
                add(kind.id, item["id"], each["on_date"], text, each["note"], done=finished)
    return out


def _sorted(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda item: (item["day"] or "", item["ref"]), reverse=True)


def _shown(item: dict[str, Any], words: list[str] | None = None) -> dict[str, Any]:
    """An item without its long text, but with the place where the words were found in it."""
    said = {key: item[key] for key in ("ref", "day", "text", "open", "done")}
    if words and not all(word in item["text"].lower() for word in words):
        body = " ".join(item["more"].split())
        place = min((at for word in words if (at := body.lower().find(word)) >= 0), default=-1)
        if place >= 0 and body.lower() != item["text"].lower():
            start = max(0, place - 60)
            said["found"] = ("..." if start else "") + body[start: place + 100] + ("..." if place + 100 < len(body) else "")
    return said


def _words(text: str) -> list[str]:
    return [word for word in re.findall(r"[\w@.+-]+", text.lower()) if word.strip(".-+")]


def _has(item: dict[str, Any], words: list[str]) -> bool:
    text = f"{item['text']} {item['more']}".lower()
    return all(re.search(rf"(?<!\w){re.escape(word)}", text) for word in words)


def search(ctx: Any, text: str) -> dict[str, Any]:
    words = _words(text)
    if not words:
        raise RecordError("say what to look for")
    found = _sorted([item for item in everything(ctx) if _has(item, words)])
    documents = []
    if getattr(ctx, "documents", None) is not None:
        try:
            hits = ctx.documents.search(text, limit=5, use_embeddings=False).get("results", [])
        except Exception:  # an index that is not there takes nothing away from the rest
            hits = []
        documents = [{"citation": each.get("citation") or each.get("path", ""), "text": _one(each.get("snippet") or each.get("excerpt"))} for each in hits]
    return {"words": words, "count": len(found), "items": [_shown(item, words) for item in found[:MOST]], "documents": documents}


def about(ctx: Any, name: str) -> dict[str, Any]:
    """What is open with somebody or about something first, then the rest, newest first."""
    words = _words(name)
    if not words:
        raise RecordError("say about whom or what")
    contact, ways = None, [words]
    if getattr(ctx, "contacts", None) is not None:
        hits = [each for each in ctx.contacts.export_data() if any(_has({"text": known, "more": ""}, words) for known in (each["name"], *each["aliases"]))]
        if len(hits) == 1:
            contact = hits[0]
            first = contact["name"].split()[0].lower()
            if sum(first == word for each in ctx.contacts.export_data() for word in each["name"].lower().split()[:1]) == 1:
                ways.append(_words(first))  # nobody else has it, so it means this one
            ways += [_words(each) for each in (contact["name"], *contact["aliases"], *contact["emails"])]
    found = _sorted([item for item in everything(ctx) if any(way and _has(item, way) for way in ways) and item["kind"] != "contact"])
    return {"name": contact["name"] if contact else name, "contact": contact and {key: contact[key] for key in
            ("name", "emails", "phones", "org", "role", "how_met", "notes", "timezone", "language", "last_contacted", "birthday")},
            "open": [_shown(item) for item in found if item["open"]][:MOST], "count": len(found), "items": [_shown(item) for item in found if not item["open"]][:MOST]}


def one_day(ctx: Any, day: date) -> dict[str, Any]:
    from .repos import commits_on

    items = [item for item in everything(ctx) if item["day"] == day.isoformat() and item["kind"] != "contact"]
    happened = {item["ref"] for item in items if not item.get("new")}
    items = [{**item, "text": f"New {PLANNED[item['kind']]}: {item['new']}"} if item.get("new") else item for item in items if not item.get("new") or item["ref"] not in happened]
    items += [{"kind": "commit", "ref": f"commit {each['id']}", "day": day.isoformat(), "text": f"{each['repo']}: {each['subject']}", "more": "", "open": False, "done": True} for each in commits_on(ctx, day)]
    return {"day": day.isoformat(), "count": len(items), "items": [_shown(item) for item in sorted(items, key=lambda item: (bool(item.get("new")), item["ref"]))[:50]]}


def one_week(ctx: Any, monday: date, until: date) -> dict[str, Any]:
    """Day after day, from Monday on."""
    items = [item for ahead in range((until - monday).days + 1) for item in one_day(ctx, monday + timedelta(days=ahead))["items"]]
    return {"day": monday.isoformat(), "until": until.isoformat(), "count": len(items), "items": items[:100]}


def day_or_week(ctx: Any, said: str, today: date) -> dict[str, Any]:
    monday = today - timedelta(days=today.weekday())
    if said.strip().lower() in ("this week", "week"):
        return one_week(ctx, monday, today)
    if said.strip().lower() == "last week":
        return one_week(ctx, monday - timedelta(days=7), monday - timedelta(days=1))
    return one_day(ctx, parse_day(said, today))


def other_years(ctx: Any, today: date) -> dict[str, Any]:
    """The same day, three days more or less, in the years before."""
    items, wanted = everything(ctx), []
    for back in range(1, 11):
        try:
            middle = today.replace(year=today.year - back)
        except ValueError:  # 29 February
            middle = date(today.year - back, 2, 28)
        near = {(middle + timedelta(days=shift)).isoformat() for shift in range(-3, 4)}
        wanted += [{**_shown(item), "years": back} for item in items if item["day"] in near and item["kind"] not in ("contact", "time", "mail", "expense")]
    return {"today": today.isoformat(), "count": len(wanted), "items": wanted[:MOST]}


def _sums(ctx: Any, first: str, last: str) -> dict[str, Any]:
    items = [item for item in everything(ctx) if item["day"] and first <= item["day"] <= last]
    spent: dict[str, Decimal] = {}
    if getattr(ctx, "captures", None) is not None:
        for each in ctx.captures.export_expenses():
            if first <= each["spent_on"] <= last:
                try:
                    spent[each["currency"]] = spent.get(each["currency"], Decimal(0)) + Decimal(str(each["amount"]))
                except InvalidOperation:
                    continue
    moods, sleep = [], []
    if getattr(ctx, "wellbeing", None) is not None:
        for each in ctx.wellbeing.export_data():
            if first <= each["date"] <= last:
                moods += [each["mood"]] if each["mood"] is not None else []
                sleep += [each["sleep_hours"]] if each["sleep_hours"] is not None else []
    minutes, habits, kept, late = {}, {}, 0, 0
    if getattr(ctx, "records", None) is not None:
        for item in ctx.records.list(closed=True):
            entries = [each for each in ctx.records.log_of(item["id"]) if first <= each["on_date"] <= last]
            if item["kind"] == "time" and entries:
                minutes[item["title"]] = minutes.get(item["title"], 0) + sum(each["value"] or 0 for each in entries)
            if item["kind"] == "habit" and entries:
                habits[item["title"]] = len({each["on_date"] for each in entries})
    if getattr(ctx, "commitments", None) is not None:
        for item in ctx.commitments.export_data():
            if item["status"] == "done" and first <= (local_day(item["done_at"]) or "") <= last and item["due_date"]:
                kept, late = (kept + 1, late) if local_day(item["done_at"]) <= item["due_date"] else (kept, late + 1)
    return {"items": items, "numbers": {
        "finished": len({item["ref"] for item in items if item["done"]}), "spent": {name: str(value.quantize(Decimal("0.01"))) for name, value in sorted(spent.items())},
        "minutes_worked": round(sum(minutes.values())), "mood": round(sum(moods) / len(moods), 1) if moods else None,
        "sleep_hours": round(sum(sleep) / len(sleep), 1) if sleep else None, "in_time": kept, "late": late},
        "worked_on": dict(sorted(minutes.items(), key=lambda each: -each[1])[:10]), "habits": dict(sorted(habits.items(), key=lambda each: -each[1]))}


def _longest(days: set[str]) -> int:
    """The most days in a row."""
    best = run = 0
    before = None
    for day in sorted(date.fromisoformat(each) for each in days):
        run = run + 1 if before is not None and (day - before).days == 1 else 1
        best, before = max(best, run), day
    return best


def highlights(ctx: Any, first: date, last: date, whole: bool = True) -> list[str]:
    """What was special about a long time, counted from what is kept and never made up. Nothing about health: a review may be read aloud."""
    from .repos import counted

    begin, end, out = first.isoformat(), last.isoformat(), []
    month = lambda text: f"{date.fromisoformat(text + '-01'):%B}"
    if getattr(ctx, "contacts", None) is not None:
        new = [each["name"] for each in ctx.contacts.export_data() if begin <= (local_day(each["created_at"]) or "") <= end]
        if 0 < len(new) <= 12:  # more came from an address book, and were not met
            out.append(f"New among your people: {', '.join(new)}")
    if hasattr(ctx, "env") and (code := counted(ctx, first, last))["commits"]:
        where = f"in {code['repos'][0]}" if len(code["repos"]) == 1 else f"in {len(code['repos'])} repositories, most of them in {code['repos'][0]}"
        busiest = f". The busiest day: {date.fromisoformat(code['most'][0]):%-d %B}, with {code['most'][1]}" if code["most"][1] > 2 else ""
        out.append(f"Code: {many(code['commits'], 'commit')} {where}{busiest}")
    if whole and getattr(ctx, "records", None) is not None:
        streaks, journal, done = [], [], Counter()
        for item in ctx.records.list(closed=True):
            entries = [each for each in ctx.records.log_of(item["id"]) if begin <= each["on_date"] <= end]
            if KINDS[item["kind"]].area == "health":
                continue
            if item["kind"] == "habit" and (run := _longest({each["on_date"] for each in entries})) >= 3:
                streaks.append((run, item["title"]))
            if item["kind"] == "journal":
                journal += [(each["on_date"], each["id"], each["note"]) for each in entries if each["note"]]
            if item["kind"] == "build" and entries:
                last_one = max(entries, key=lambda each: (each["on_date"], each["id"]))
                out.append(f"Project {item['title']}: {len(entries)} {'entry' if len(entries) == 1 else 'entries'}" + (f". The latest: “{_one(last_one['note'], 100)}”" if last_one["note"] else ""))
            if item["kind"] == "trip" and begin <= item["fields"].get("until", "") <= end:
                out.append(f"Trip: {item['title']}, {date.fromisoformat(item['fields']['from']):%-d %B}")
            if KINDS[item["kind"]].closes and entries:
                done[entries[-1]["on_date"][:7]] += 1
        if streaks:
            run, title = max(streaks)
            out.insert(0, f"Longest streak: {title}, {run} days in a row")
        if len(done) > 1 and done.most_common(1)[0][1] >= 3:
            best, times = done.most_common(1)[0]
            out.append(f"Most finished in {month(best)}: {times} things")
        if len(journal) == 1:
            out.append(f"In the journal: “{_one(journal[0][2], 120)}” ({date.fromisoformat(journal[0][0]):%-d %B})")
        if len(journal) > 1:
            journal.sort()
            out += [f"The journal began with “{_one(journal[0][2], 120)}” ({date.fromisoformat(journal[0][0]):%-d %B})", f"and its latest line is “{_one(journal[-1][2], 120)}” ({date.fromisoformat(journal[-1][0]):%-d %B})"]
    return out


def period(ctx: Any, first: date, last: date) -> dict[str, Any]:
    """What was finished, decided and learned, with the numbers of the period before next to its own."""
    from .pictures import photos_between

    length = (last - first).days + 1
    now, before = _sums(ctx, first.isoformat(), last.isoformat()), _sums(ctx, (first - timedelta(days=length)).isoformat(), (first - timedelta(days=1)).isoformat())

    def of(*kinds: str, done: bool = False) -> list[dict[str, Any]]:
        seen, chosen = set(), []
        for item in _sorted(now["items"]):
            if item["ref"] not in seen and (item["done"] if done else item["kind"] in kinds):
                seen.add(item["ref"])
                chosen.append(_shown(item))
        return chosen[:MOST]

    return {"from": first.isoformat(), "to": last.isoformat(), "days": length, "numbers": now["numbers"], "before": before["numbers"], "nothing_before": not before["items"],
            "highlights": highlights(ctx, first, last, whole=length > 200),
            "worked_on": now["worked_on"], "habits": now["habits"], "finished": of(done=True), "decisions": of("decision"), "lessons": of("lesson"),
            "reading": of("reading"), "photos": photos_between(first, last), "places": of("stay"), "events": sum(item["kind"] == "event" for item in now["items"])}


def _meant(which: str, today: date) -> str:
    """In the first days of January "my year" is the one that has just ended."""
    return "last year" if which.strip().lower() == "year" and today.month == 1 and today.day <= 14 else which


def bounds(which: str, today: date) -> tuple[date, date]:
    """`month` and `year` are the current ones up to today; `last month`, `last year`, 2025-11 and 2025 are whole ones."""
    text = which.strip().lower()
    if text == "month":
        return today.replace(day=1), today
    if text == "year":
        return today.replace(month=1, day=1), today
    if text == "last month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    if text == "last year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if match := re.fullmatch(r"(\d{4})(?:-(0[1-9]|1[0-2]))?", text):
        year, month = int(match[1]), int(match[2] or 0)
        if 1970 <= year <= today.year:
            first = date(year, month or 1, 1)
            last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1) if month else date(year, 12, 31)
            if first <= today:
                return first, min(last, today)
    raise RecordError("say month, year, last month, last year, 2026-11 or 2025")


# ---------------------------------------------------------------------------
# in words


def item_line(item: dict[str, Any]) -> str:
    return f"- {item['day'] or 'no date'}  {item['text']}  [{item['ref']}]" + (f"\n    {item['found']}" if item.get("found") else "")


def search_lines(output: dict[str, Any]) -> list[str]:
    lines = [item_line(item) for item in output["items"]]
    if output["count"] > len(output["items"]):
        lines.append(f"and {output['count'] - len(output['items'])} older ones")
    lines += [f"- {each['text']}  [{each['citation']}]" for each in output["documents"]]
    return lines or [f"Nothing you keep here mentions {' '.join(output['words'])}."]


def about_lines(output: dict[str, Any]) -> list[str]:
    lines, contact = [], output["contact"]
    if contact:
        said = [", ".join(each for each in (contact["role"], contact["org"], *contact["emails"], *contact["phones"]) if each), contact["how_met"] and f"met: {contact['how_met']}",
                contact["last_contacted"] and f"last spoke {local_day(contact['last_contacted'])}", contact["birthday"] and f"birthday {contact['birthday']}",
                contact["timezone"], contact["language"], contact["notes"] and _one(contact["notes"])]
        lines.append(contact["name"] + ": " + "; ".join(str(each) for each in said if each) if any(said) else contact["name"])
    if output["open"]:
        lines += ["Open:", *(item_line(item) for item in output["open"])]
    today = city_today().isoformat()
    for title, some in (("Ahead:", [each for each in output["items"] if (each["day"] or "") > today][::-1]), ("Before:", [each for each in output["items"] if (each["day"] or "") <= today])):
        lines += [title, *(item_line(item) for item in some)] if some else []
    return lines or [f"Nothing you keep here mentions {output['name']}."]


def _came(item: dict[str, Any]) -> str:
    """ "Security Team: Your account is locked" is nothing that the owner did."""
    return f"Mail from {item['text']}" if item["ref"].startswith("mail") else item["text"]


def day_lines(output: dict[str, Any]) -> list[str]:
    day = date.fromisoformat(output["day"])
    if output.get("until"):
        last = date.fromisoformat(output["until"])
        if not output["items"]:
            return [f"Nothing is kept from {day:%A, %-d %B} to {last:%A, %-d %B %Y}."]
        lines, shown = [], ""
        for item in output["items"]:
            if item["day"] != shown:
                shown = item["day"]
                lines.append(f"{date.fromisoformat(shown):%A, %-d %B}:")
            lines.append(f"- {_came(item)}")
        return [*lines, *([f"and {output['count'] - len(output['items'])} more"] if output["count"] > len(output["items"]) else [])]
    if not output["items"]:
        return [f"Nothing is kept for {day:%A, %-d %B %Y}."]
    return [f"{day:%A, %-d %B %Y}:", *(f"- {_came(item)}" for item in output["items"])]


def other_lines(output: dict[str, Any]) -> list[str]:
    return [f"- {item['years']} year{'s' if item['years'] > 1 else ''} ago, {item['day']}: {item['text']}  [{item['ref']}]" for item in output["items"]] or ["Nothing is kept from around this day in other years."]


def period_lines(output: dict[str, Any]) -> list[str]:
    now, before = output["numbers"], output["before"]

    def against(name: str, unit: str = "") -> str:
        return f"{now[name]:g}{unit}" + (f" (before: {before[name]:g}{unit})" if before[name] is not None and not output.get("nothing_before") else "")

    if output.get("highlights") is not None and not any((output["finished"], output["highlights"], now["spent"], now["minutes_worked"], now["mood"], output["habits"], output.get("photos"), output["decisions"], output["lessons"], output["reading"], output["places"])):
        begin, end = date.fromisoformat(output["from"]), date.fromisoformat(output["to"])
        return [f"I have nothing from {begin.year if (begin.month, begin.day, end.month, end.day) == (1, 1, 12, 31) else f'{begin:%-d %B} to {end:%-d %B %Y}'} yet. A journal line a day is a good beginning: \"journal: …\""]
    whole_year = output["from"][4:] == "-01-01" and output["to"] == f"{output['from'][:4]}-12-31"
    lines = [f"The year {output['from'][:4]}" if whole_year else f"{output['from']} to {output['to']}", *output.get("highlights", []), *([f"Finished: {against('finished')}"] if now["finished"] or not (output.get("highlights") or whole_year) else []), *(f"- {item['text']}  [{item['ref']}]" for item in output["finished"])]
    if now["in_time"] + now["late"]:
        lines.append(f"Promises with a date: {now['in_time']} in time, {now['late']} late")
    if now["spent"]:
        lines.append("Spent: " + ", ".join(money(Decimal(value), name) + (f" (before: {money(Decimal(before['spent'][name]), name)})" if name in before["spent"] else "") for name, value in now["spent"].items()))
    if now["minutes_worked"]:
        earlier = "" if output.get("nothing_before") else f" (before: {before['minutes_worked'] / 60:.1f} h)"
        lines.append(f"Worked: {now['minutes_worked'] / 60:.1f} h{earlier}: " + ", ".join(f"{name} {minutes / 60:.1f} h" for name, minutes in list(output["worked_on"].items())[:5]))
    lines += [f"Mood: {against('mood')}"] if now["mood"] is not None else []
    lines += [f"Sleep: {against('sleep_hours', ' h')}"] if now["sleep_hours"] is not None else []
    if output["habits"]:
        lines.append("Habits: " + ", ".join(f"{name} on {days} of {output['days']} days" for name, days in output["habits"].items()))
    if output.get("photos"):
        lines.append(f"Photos: {output['photos']}")
    for name, title in (("decisions", "Decided"), ("lessons", "Learned"), ("reading", "Read"), ("places", "Been")):
        if output[name]:
            lines += [f"{title}:", *(f"- {item['text']}  [{item['ref']}]" for item in output[name])]
    return lines


# ---------------------------------------------------------------------------
# the evening


QUESTIONS = ("What happened today?", "What matters tomorrow?", "One good thing?")


def write_journal(ctx: Any, text: str, day: date | None = None) -> dict[str, Any]:
    """One journal; every entry is added and none is changed."""
    text = text.strip()
    if not text:
        raise RecordError("there is nothing to write down")
    today = city_today()
    books = ctx.records.list("journal", today=today)
    book = books[0] if books else ctx.records.add("journal", "Journal", today=today)
    ctx.records.log(book["id"], note=text, on=(day or today).isoformat(), today=today)
    return {"day": (day or today).isoformat(), "text": text}


def evening(ctx: Any, today: date) -> list[str]:
    """What the day was, and what it leaves for tomorrow."""
    done = [item for item in one_day(ctx, today)["items"] if item["done"]]
    left = [item for item in ctx.records.coming(today, 0) if item["kind"] == "task"]
    tomorrow = [item for item in ctx.records.coming(today, 1) if item["days_left"] == 1]
    lines = ["Done today:", *(f"- {item['text']}  [{item['ref']}]" for item in done)] if done else ["Nothing is marked as done today."]
    if left:
        lines += ["Not finished:", *(f"- {line(item, today)}" for item in left), "To move one: sakura todo later TASK"]
    if tomorrow:
        lines += ["Tomorrow:", *(f"- {line(item, today)}" for item in tomorrow)]
    return lines


# ---------------------------------------------------------------------------
# what Sakura can do with it


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "count", "days") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def history_capabilities() -> list[Capability]:
    def make(name: str, says: str, work: Any, answer: Any, args: dict[str, ArgSpec], examples: Any, phrases: tuple[str, ...]) -> Capability:
        def run(ctx: CapabilityContext, given: dict[str, Any]) -> dict[str, Any]:
            if ctx.records is None:
                raise CapabilityError("your local records are not available here")
            try:
                return work(ctx, given)
            except RecordError as exc:
                raise CapabilityError(str(exc)) from exc

        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            same = run(ctx, given) == output
            return VerificationResult(same, "read again, the same" if same else "something changed meanwhile")

        return Capability(id=name, description=says, args=args, risk=frozenset({"read"}), permission="read what you keep in Sakura",
                          idempotency="read-only; safe to retry", rollback="none needed (read-only)", run_fn=run, verify_fn=verify,
                          answer_fn=lambda ctx, given, output: answer(output), preview_fn=lambda given, ctx: {"mutates": False, "effect": "read what you keep in Sakura"},
                          timeout_s=20.0, on_shelf=True, examples=examples, phrases=phrases, log_fn=_quiet)

    return [
        make("history.search", "Search everything kept here at once: notes, mail, events, promises, records, documents.",
             lambda ctx, given: search(ctx, given["words"]), search_lines, {"words": ArgSpec("str", "words that all have to be in it", required=True, max_length=200)},
             (("search everything for passport", {"words": "passport"}), ("search my stuff for passport", {"words": "passport"})), ("everything", "my stuff")),
        make("history.about", "All that is kept about a person, project or topic, what is still open first.",
             lambda ctx, given: about(ctx, given["name"]), about_lines, {"name": ArgSpec("str", "a person, project or topic", required=True, max_length=200)},
             (("what do I know about Priya", {"name": "priya"}), ("what is open with Priya", {"name": "priya"})), ("open loops", "know about")),
        make("history.day", "What the user did and what happened on one day or in one week, from everything kept here and their git commits.",
             lambda ctx, given: day_or_week(ctx, given.get("day", "today"), city_today()), day_lines, {"day": ArgSpec("str", "YYYY-MM-DD, today, yesterday, this week or last week", max_length=30)},
             (("what did I do today", {}), ("what did I do yesterday", {"day": "yesterday"})), ("journal", "yesterday")),
        make("history.years", "What happened around this day in the years before.",
             lambda ctx, given: other_years(ctx, city_today()), other_lines, {}, (("on this day", {}), ("what happened on this day", {})), ("on this day", "years ago")),
        make("history.review", "A month or year in review: finished, decided, learned, spent, worked, mood, against the time before.",
             lambda ctx, given: period(ctx, *bounds(_meant(given.get("period", "month"), city_today()), city_today())), period_lines,
             {"period": ArgSpec("str", "month, year, last month, last year, 2026-11 or 2025", max_length=12)},
             (("monthly review", {}), ("review my month", {}), ("how was my month", {}), ("review last month", {"period": "last month"}), ("year in review", {"period": "year"}),
              ("review my year", {"period": "year"}), ("how was my year", {"period": "year"}), ("my year in numbers", {"period": "year"}), ("review last year", {"period": "last year"})), ("month review", "year review")),
    ]
