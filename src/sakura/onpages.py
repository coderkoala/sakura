"""Pages that the owner has Sakura look at again and again: a price, an index, a release, a flight.

The owner names each page and thereby switches it on. Only that address is asked, nothing is added to it, and nothing of the owner's goes with it.
A site that refuses is not asked again until the owner says so. What a page says is shown to the owner; it starts nothing.
"""

import difflib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from .amounts import plain
from .feeds import _get, _set
from .records import RecordError
from .terminal import clean
from .webpage import SiteRefused, WebError, normalize, read_page, site_of

KIND, STATE = "page", "focus.page."
MOST_TEXT, MOST_AT_ONCE, MOST_FAILS = 20_000, 2, 5
NUMBER = re.compile(r"(?<![\w.,])[-+]?\d{1,3}(?:,\d{2,3})+(?:\.\d+)?(?![\d,]*\d)|(?<![\w.,])[-+]?\d+(?:\.\d+)?(?![\w])")

Read = Callable[[str], Any]


def _patient(address: str) -> Any:
    return read_page(address, timeout_s=15.0)


def add(app: Any, title: str, address: str, *, find: str = "", number: bool = False, above: float | None = None, below: float | None = None, hours: int = 24) -> dict[str, Any]:
    link = normalize(address)
    if re.search(r"(?i)[?&](?:token|key|api_?key|secret|password|session|auth)[^=]*=", link):
        raise RecordError("that address has a key or a session in it, and I do not keep those")
    if not 1 <= hours <= 24 * 30:
        raise RecordError("--hours is 1 to 720")
    if (number or above is not None or below is not None) and not find.strip():
        raise RecordError("say with --find which words stand before the number")
    fields = {"link": link, "hours": hours, **({"find": " ".join(find.split())} if find.strip() else {}), **({"number": "yes"} if number or above is not None or below is not None else {}),
              **({"above": above} if above is not None else {}), **({"below": below} if below is not None else {})}
    return app.records.add(KIND, title, fields=fields)


def what_it_says(blocks: list[str], fields: dict[str, Any]) -> tuple[str, float | None]:
    """The part of the page that is looked at, and the number after the words if one is wanted."""
    wanted = fields.get("find", "").lower()
    if not wanted:
        return "\n".join(blocks)[:MOST_TEXT], None
    if fields.get("number"):
        text = " ".join(" ".join(blocks).split())
        at = text.lower().find(wanted)
        found = NUMBER.search(text, at + len(wanted), at + len(wanted) + 200) if at >= 0 else None
        if not found:
            raise RecordError(f"there is no number after {fields['find']!r} on the page" if at >= 0 else f"{fields['find']!r} is not on the page")
        return text[at: found.end()][:300], float(found[0].replace(",", ""))
    parts = [each for each in blocks if wanted in each.lower()]
    return "\n".join(parts)[:MOST_TEXT], None


def _difference(old: str, new: str) -> str:
    rows = [row for row in difflib.unified_diff(old.split("\n"), new.split("\n"), lineterm="", n=0) if row[:1] in "+-" and row[:3] not in ("+++", "---")]
    fresh = [row[1:].strip() for row in rows if row[0] == "+" and row[1:].strip()]
    gone = [row[1:].strip() for row in rows if row[0] == "-" and row[1:].strip()]
    return "; ".join([*(f"new: {each[:160]}" for each in fresh[:3]), *(f"gone: {each[:160]}" for each in gone[: 0 if fresh else 2])])


def look(app: Any, item: dict[str, Any], now: datetime, read: Read = _patient) -> dict[str, Any]:
    """Ask for the page once. What is worth telling, if anything."""
    key, fields = f"{STATE}{item['id']}", item["fields"]
    state = _get(app.db, key, {})
    told = ""
    try:
        page = read(fields["link"])
        if site_of(page.url) != site_of(fields["link"]):
            raise WebError(f"{site_of(fields['link'])} leads to another site, {site_of(page.url)}")
        text, value = what_it_says(page.blocks, fields)
    except (WebError, RecordError) as exc:
        fails = state.get("fails", 0) + 1
        state |= {"at": now.isoformat(timespec="seconds"), "fails": fails, "problem": clean(str(exc))[:300]}
        if isinstance(exc, SiteRefused) or fails >= MOST_FAILS:
            state["stopped"] = True
            told = f"I stopped looking: {state['problem']}. To try again: sakura watch again {item['id']}"
        _set(app.db, key, state)
        return {"id": item["id"], "title": item["title"], "problem": state["problem"], "told": told, "value": None}
    first = "text" not in state
    text = clean(text)
    if value is not None:
        low, high = fields.get("below"), fields.get("above")
        beyond = "above" if high is not None and value > high else "below" if low is not None and value < low else ""
        old = state.get("value")
        if beyond and beyond != state.get("beyond", ""):
            told = f"{plain(value)}, {beyond} {plain(high if beyond == 'above' else low)}"
        elif low is None and high is None and not first and value != old:
            told = f"{plain(value)}, before {plain(old)}" + (f" ({(value - old) / abs(old):+.1%})" if old else "")
        state["beyond"] = beyond
        if value != old:
            app.records.log(item["id"], value=value)
    elif not first and text != state["text"]:
        told = _difference(state["text"], text) or "the page changed"
        app.records.log(item["id"], note=told[:1000])
    state = {**{each: state[each] for each in ("beyond",) if each in state}, "at": now.isoformat(timespec="seconds"), "text": text, "value": value, "fails": 0}
    _set(app.db, key, state)
    return {"id": item["id"], "title": item["title"], "problem": "", "told": told, "value": value, "text": text[:300], "first": first}


def pages(app: Any) -> list[dict[str, Any]]:
    out = []
    for item in app.records.list(KIND):
        state = _get(app.db, f"{STATE}{item['id']}", {})
        out.append({"id": item["id"], "title": item["title"], "link": item["fields"]["link"], "hours": int(item["fields"].get("hours", 24)), "at": state.get("at"), "value": state.get("value"),
                    "text": state.get("text", "")[:200], "problem": state.get("problem", ""), "stopped": bool(state.get("stopped")), "item": item})
    return out


def look_when_due(app: Any, now: datetime | None = None, read: Read = _patient) -> int:
    """The worker calls this after the jobs. A few at a time, so that a slow site does not hold up the next minute."""
    now, count = now or datetime.now(timezone.utc), 0
    known = {f"{STATE}{each['id']}" for each in app.records.list(KIND, closed=True)}
    for row in app.db.conn.execute("SELECT key FROM session_state WHERE key LIKE ?", (f"{STATE}%",)).fetchall():
        if row["key"] not in known:
            _set(app.db, row["key"], None)
    due = [each for each in pages(app) if not each["stopped"] and (each["at"] is None or now - datetime.fromisoformat(each["at"]) >= timedelta(hours=each["hours"]))]
    for each in sorted(due, key=lambda one: one["at"] or "")[:MOST_AT_ONCE]:
        found = look(app, each["item"], now, read)
        count += 1
        if found["told"]:
            app.jobs.announce(each["title"], found["told"])
    return count


def again(app: Any, item: dict[str, Any]) -> None:
    state = _get(app.db, f"{STATE}{item['id']}", {})
    _set(app.db, f"{STATE}{item['id']}", {each: state[each] for each in ("text", "value", "beyond") if each in state} or None)


# ---------------------------------------------------------------------------
# entries from a file


def take_csv(app: Any, record: dict[str, Any], path: Any, today: date, *, day: str = "", value: str = "", note: str = "", yes: bool = False) -> dict[str, Any]:
    """Entries of a weight, an exercise or any other record from a CSV file. A day with the same value is not taken twice."""
    import csv

    from .records import parse_day

    if path.stat().st_size > 20 << 20:
        raise RecordError("that file is larger than 20 MB")
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    names = list(rows[0]) if rows else []
    if not names or len(rows) > 50_000:
        raise RecordError("the file needs a first line with names, and 1 to 50000 rows")

    def column(asked: str, words: str) -> str:
        found = [each for each in names if each and (each.strip().lower() == asked.lower() if asked else re.search(words, each, re.I))]
        if asked and not found:
            raise RecordError(f"there is no column {asked}. There are: {', '.join(names)}")
        return found[0] if found else ""

    day_in, value_in, note_in = column(day, r"^(?:date|day|time|start)"), column(value, r"weight|value|amount|minutes|duration|distance|count|kg"), column(note, r"^(?:note|comment)")
    if not day_in or not value_in:
        raise RecordError(f"say with --day and --value which columns to take. There are: {', '.join(names)}")
    known = {(each["on_date"], each["value"]) for each in app.records.log_of(record["id"])}
    taken, bad = [], 0
    for row in rows:
        try:
            when = parse_day(str(row[day_in]).strip()[:10].replace("/", "-"), today)
            number = float(str(row[value_in]).replace(",", ""))
        except (RecordError, ValueError):
            bad += 1
            continue
        if when <= today and (when.isoformat(), number) not in known:
            known.add((when.isoformat(), number))
            taken.append((when.isoformat(), number, str(row.get(note_in) or "")[:500] if note_in else ""))
    for when, number, words in taken if yes else []:
        app.records.log(record["id"], value=number, on=when, note=words, today=today)
    return {"title": record["title"], "columns": {"day": day_in, "value": value_in, "note": note_in}, "new": len(taken), "unreadable": bad, "known": len(rows) - bad - len(taken), "saved": yes, "first": taken[:3]}


def dearer(records: Any) -> list[dict[str, Any]]:
    """Subscriptions whose last charge was higher than the one before."""
    out = []
    for item in records.list("subscription"):
        paid = [each["value"] for each in sorted(records.log_of(item["id"]), key=lambda each: (each["on_date"], each["id"])) if each["value"]]
        if len(paid) >= 2 and paid[-1] > paid[-2]:
            out.append({"id": item["id"], "title": item["title"], "before": paid[-2], "now": paid[-1], "more": round((paid[-1] / paid[-2] - 1) * 100, 1)})
    return out
