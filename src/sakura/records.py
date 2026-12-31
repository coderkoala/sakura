"""Dated records of everyday life: one engine, many declared kinds.

"When did I last see the dentist", a bill, a habit, a medicine, a warranty, a decision to look at again in 90 days: each is a
title, a few fields, perhaps a next date, and a log. A kind says which fields there are and how its next date comes about:

- `log`:    `every` after the last entry (dentist, habit, oil change)
- `period`: the first date plus one `every` for each entry (rent: paying late settles one month, not all of them)
- `ladder`: longer and longer pauses while the answer is known (facts to remember)
- `once`:   one date. An entry settles it when the kind says so (a decision looked at again), or not (a warranty)

Nothing is stored that can be worked out, so taking an entry back takes back what followed from it. Local only: no network,
no model, nothing collected by itself.
"""

from __future__ import annotations

import calendar
import difflib
import json
import math
import re
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .amounts import money, plain
from .contacts import city_today
from .db import utc_now
from .nepal import ad_to_bs, bs_month, bs_to_ad
from .nepali import BACK, is_nepali, take_day
from .verify import VerificationResult

MAX_TITLE = 200
MAX_TEXT = 4000
MAX_LOG = 100_000
LADDER = (1, 3, 7, 16, 35, 90, 180, 365)
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))


class RecordError(ValueError):
    pass


@dataclass(frozen=True)
class Field:
    name: str
    about: str
    type: str = "text"  # text | number | date | list
    required: bool = False


@dataclass(frozen=True)
class Kind:
    id: str
    area: str
    about: str
    fields: tuple[Field, ...] = ()
    rule: str = "once"
    every: str = ""
    first_after: str = ""  # the first date when none is given, counted from today
    lead_days: int = 0  # shown as coming up this many days before
    settles: bool = True  # for `once`: whether an entry settles the date
    done: str = "done"  # what an entry says
    unit: str = ""  # what an entry's number means
    needs_date: bool = False
    closes: bool = False  # an entry finishes the record


STEPS = ("checklist", "packing", "exam")  # an entry ticks one step off

F = Field
KINDS: dict[str, Kind] = {kind.id: kind for kind in (
    # time and habits
    Kind("routine", "life", "something done every so often: dentist, haircut, calling home, a backup", rule="log", every="6m", lead_days=7),
    Kind("habit", "life", "a daily or weekly habit with a streak", rule="log", every="1d"),
    Kind("checklist", "life", "steps to tick off: a trip, a move, a release", (F("steps", "the steps", "list", True),), settles=False),
    Kind("recipe", "life", "a recipe of the user, whose title is only the name of the dish; an entry says that it was cooked. `records.recipe` works it out for a number of people",
         (F("ingredients", "each with its amount, as it was said: 200 g lentils", "list", True), F("steps", "what to do, one step each", "list"), F("serves", "for how many people, only when it was said", "number"), F("minutes", "how long it takes", "number"), F("source", "where it is from")), settles=False, done="cooked"),
    Kind("capsule", "life", "a note to yourself, shown on its date", (F("text", "the note", required=True),), needs_date=True, done="read"),
    # work
    Kind("task", "work", "something to do", (F("minutes", "how long it may take", "number"), F("context", "where or with what: computer, phone, errands, home"),
         F("project", "which project"), F("waiting", "who or what it waits for"), F("from", "not before this day", "date"), F("someday", "yes when it has no hurry"), F("only", "a network or computer: hidden until you are there")),
         lead_days=3, closes=True),
    Kind("time", "work", "time worked on something, written by `sakura focus`", (F("project", "which project"),), settles=False, done="worked", unit="minutes"),
    Kind("repo", "work", "a git repository of the user to keep an eye on: \"keep an eye on my repository ~/code/atlas\". Its title is a short name", (F("path", "its folder", required=True), F("main", "its main branch, when it is not main or master"), F("test", "the command that runs its tests, when it is not found by itself")), settles=False),
    Kind("fix", "work", "an error and what solved it", (F("error", "the error as it was printed", required=True), F("fix", "what solved it", required=True), F("project", "which project")),
         settles=False, done="seen again"),
    Kind("benchmark", "work", "a number to compare with the last run", (F("unit", "its unit"), F("better", "lower or higher"), F("project", "which project")),
         settles=False, done="measured", unit="value"),
    Kind("deploy", "work", "what went out, when and with which commit", (F("project", "which project"), F("commit", "which commit")), settles=False, done="deployed"),
    # health
    Kind("medicine", "health", "a medicine or supplement, with what is left of it",
         (F("dose", "how many each time, such as 1 tablet", "number"), F("strength", "such as 500 mg"), F("times", "when or how often, such as three times a day for a week"), F("stock", "how much there is now", "number"), F("for", "what it is for"),
          F("generic", "generic name"), F("expires", "date on the pack", "date")), rule="log", every="1d", done="taken", unit="dose"),
    Kind("symptom", "health", "pain or a symptom, with entries from 1 to 10", (F("place", "where"),), settles=False, done="noted", unit="severity"),
    Kind("vaccine", "health", "a shot and its booster", (F("batch", "batch number"), F("place", "where it was given"), F("file", "certificate file")),
         lead_days=30, done="given"),
    Kind("measure", "health", "a number to follow: weight, blood pressure, a run", (F("unit", "its unit"), F("goal", "what you aim for", "number")),
         settles=False, done="measured", unit="value"),
    Kind("emergency", "health", "one line of the emergency card: blood group, an allergy, who to call", (F("value", "what it says", required=True),), settles=False),
    # money
    Kind("bill", "money", "rent, internet, a card: when it is due and when you paid", (F("amount", "how much", "number"), F("currency", "such as NPR"), F("where", "how it is paid")),
         rule="period", every="1m", lead_days=5, needs_date=True, done="paid", unit="amount"),
    Kind("budget", "money", "the most you want to spend in a month on something", (F("amount", "how much a month", "number", True), F("currency", "such as NPR", required=True),
         F("words", "words in an expense that belong to it, if not the title")), settles=False),
    Kind("saving", "money", "what you save up for: a laptop, a trip. An entry is money put aside", (F("amount", "how much it takes in all", "number", True), F("currency", "such as NPR")),
         lead_days=30, settles=False, done="put aside", unit="amount"),
    Kind("subscription", "money", "a charge that comes back by itself", (F("amount", "how much", "number"), F("currency", "such as NPR"), F("cancel", "how to cancel it")),
         rule="period", every="1m", lead_days=7, needs_date=True, done="charged", unit="amount"),
    Kind("owed", "money", "money someone owes you, or you owe them",
         (F("who", "the person", required=True), F("direction", "`to me` when they owe the owner, who lent or paid it; `by me` when the owner borrowed it and owes them", required=True), F("amount", "how much", "number", True), F("currency", "such as NPR")),
         lead_days=3, settles=False, done="paid", unit="amount"),
    Kind("invoice", "money", "an invoice you sent, until it is paid", (F("client", "who has to pay", required=True), F("amount", "how much", "number", True), F("currency", "such as NPR")),
         lead_days=3, settles=False, needs_date=True, done="paid", unit="amount"),
    Kind("account", "money", "an account or a thing of value, with its balance over time", (F("currency", "such as NPR"),), settles=False, done="balance", unit="balance"),
    # things
    Kind("item", "things", "something you own, for the insurance or for finding it, or that you lent to somebody", (F("with", "who has it now, when it is lent out"), F("place", "where it is"), F("serial", "serial number"), F("price", "what it cost", "number"),
         F("currency", "such as NPR"), F("bought", "when", "date"), F("file", "photo or receipt")), settles=False),
    Kind("part", "things", "a stock of parts or material that is used up: resistors, screws, filament. Its number comes from `records.stock_in` and `records.stock_out`", (F("place", "which drawer or box"), F("low", "buy again when only this many are left", "number")),
         settles=False, done="counted", unit="count"),
    Kind("build", "things", "a project you make with your hands, with the parts it needs and a diary of it in its entries", (F("about", "what it will be"), F("needs", "the parts, each with its number: 2 10k resistors", "list"),), settles=False, done="worked on"),
    Kind("parcel", "things", "a delivery on its way, until it arrived", (F("number", "tracking number"), F("carrier", "who brings it"), F("shop", "where you ordered")), done="arrived"),
    Kind("detail", "things", "something forms ask for: your address, a passport number", (F("value", "what to write", required=True),), settles=False),
    Kind("backup", "things", "a backup, with where it is; an entry means one was read back", (F("path", "its folder or file", required=True), F("days", "how old it may get, else 2", "number")), rule="log", every="30d", lead_days=3, done="read back"),
    Kind("warranty", "things", "a purchase and when its warranty ends", (F("serial", "serial number"), F("shop", "where you bought it"), F("bought", "when", "date"), F("file", "receipt")),
         lead_days=30, settles=False, needs_date=True, done="claimed"),
    Kind("vehicle", "things", "service, blue book, insurance or pollution test of a vehicle", (F("vehicle", "which one"), F("km", "reading at the last service", "number")),
         rule="log", every="1y", lead_days=30, unit="km"),
    Kind("key", "things", "a digital token, key or password to change now and then, never the secret itself. The key of a door is an item", (F("project", "where it is used"),),
         rule="log", every="6m", lead_days=14, done="changed"),
    Kind("figure", "things", "a made-up figure for pictures, never a real person: it is drawn alike whenever its name is in the words for `pictures.make`",
         (F("looks", "exactly what it looks like, in English: what it is, shape, colours, marks. No place and no action", required=True),), settles=False),
    # mind
    Kind("decision", "mind", "what you decided and why, to look at again", (F("why", "the reasons", required=True), F("project", "which project")), first_after="90d", done="looked at"),
    Kind("lesson", "mind", "something learned, or a mistake and what it taught", (F("lesson", "what to do next time", required=True), F("about", "a few key words")), settles=False),
    Kind("fact", "mind", "something to remember for good", (F("answer", "the answer", required=True), F("deck", "which cards it belongs to, such as biology"), F("source", "where it is from")), rule="ladder", done="answered", unit="1 when you knew it, 0 when not"),
    Kind("exam", "mind", "an exam or test to study for, on its date. Write it down at once, also when no topics were told: they can come later. Its steps are the topics to learn, spread over the days by `review.plan`; an entry ticks one off. The brief names the topic of the day, so it needs no reminder unless the user asks for one",
         (F("steps", "the topics, when they are known", "list"), F("minutes", "how long to study each day", "number"), F("deck", "its cards")), settles=False, needs_date=True, done="learned"),
    Kind("highlight", "mind", "a passage worth seeing again", (F("text", "the passage", required=True), F("source", "where it is from")), rule="ladder", done="seen"),
    Kind("reading", "mind", "a book, paper, article or course", (F("author", "by whom"), F("link", "address or file"), F("length", "pages or parts", "number"), F("summary", "in short")), settles=False, done="read up to", unit="page"),
    Kind("journal", "mind", "your days in your own words, written by `sakura journal`", settles=False, done="written"),
    Kind("page", "mind", "a page looked at again and again, made by `sakura watch add`", (F("link", "its address", required=True), F("find", "words to look for"), F("number", "yes for the number after them"),
         F("above", "tell above this", "number"), F("below", "tell below this", "number"), F("hours", "how often", "number")), settles=False, done="changed", unit="value"),
    Kind("site", "work", "a site of yours, whose certificate `sakura sites` looks at", (F("host", "its name, such as example.org, else the title"), F("domain_until", "until when the domain is paid", "date")), lead_days=21, done="renewed"),
    Kind("scan", "mind", "the text of a photo or paper, written by `sakura scan`", (F("file", "where the picture is", required=True), F("text", "what it says")), settles=False),
    Kind("answer", "mind", "a good answer to keep, with where it came from", (F("answer", "the answer", required=True), F("source", "where it is from")), settles=False),
    Kind("template", "work", "a mail to write again and again, with {first_name}, {date} or your own names in braces", (F("text", "the mail", required=True), F("subject", "its subject")), settles=False),
    Kind("word", "mind", "how you write a name or a word", (F("not", "other spellings, to be put right", "list"), F("means", "what it means")), settles=False),
    Kind("place", "travel", "a place you go to, and how long the way takes", (F("minutes", "the way in minutes, rather too long", "number", True), F("spare", "minutes to spare, else 10", "number")), settles=False),
    # people
    Kind("gift", "people", "ideas, sizes, tastes, and what someone cannot eat or is allergic to, also without a contact card", (F("who", "the person", required=True), F("note", "idea, size or dislike", required=True)), settles=False, done="given"),
    Kind("intro", "people", "two people you introduced, to ask how it went", (F("who", "both names", required=True),), first_after="30d", done="asked"),
    # travel
    Kind("stay", "travel", "days in another country, against what a visa allows", (F("country", "which country", required=True), F("arrived", "first day", "date", True), F("left", "last day", "date"),
         F("allowed", "days allowed", "number")), settles=False),
    Kind("trip", "travel", "a trip, to put together what belongs to it", (F("from", "first day", "date", True), F("until", "last day", "date", True), F("place", "where"), F("country", "which country")), settles=False),
    Kind("packing", "travel", "a packing list to use again", (F("steps", "what to pack", "list", True),), settles=False),
)}
AREAS = tuple(dict.fromkeys(kind.area for kind in KINDS.values()))


# ---------------------------------------------------------------------------
# dates


def parse_every(value: Any) -> str:
    """`3d`, `2w`, `1m`, `1y`, or "3 days". Kept as it was said: a month is not 30 days."""
    text = re.sub(r"\s+", "", str(value or "").lower())
    text = {"daily": "1d", "weekly": "1w", "monthly": "1m", "yearly": "1y"}.get(text, text)
    match = re.fullmatch(r"(\d{1,4})(d|days?|w|weeks?|m|months?|y|years?)", text)
    if not match or int(match[1]) == 0:
        raise RecordError("say how often as a number and d, w, m or y, such as 6m")
    return f"{int(match[1])}{match[2][0]}"


def step(day: date, every: str, times: int = 1) -> date:
    """`times` periods after `day`, counted from it at once: the 31st stays the 31st after a short month."""
    number, unit = int(every[:-1]) * times, every[-1]
    try:
        if unit in "dw":
            return day + timedelta(days=number * (7 if unit == "w" else 1))
        months = day.month - 1 + number * (12 if unit == "y" else 1)
        year, month = day.year + months // 12, months % 12 + 1
        return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
    except (OverflowError, ValueError) as exc:
        raise RecordError("that date is too far away") from exc


def parse_day(value: Any, today: date) -> date:
    """2026-12-31, today, tomorrow, yesterday, +10d, in 3 weeks, -2d, 3 days ago, or a Nepali date as BS 2083-09-16 or 10 Poush."""
    text = " ".join(str(value or "").lower().split())
    if is_nepali(text) or re.search("[०-९]", text):
        text, own_digits = text.translate(BACK), bool(re.search("[०-९]", text))
        day, rest = take_day(text, today)
        if day and not rest:
            return day
        if own_digits and re.fullmatch(r"20[789]\d-\d{1,2}-\d{1,2}", text):  # written in Nepali digits, such a year is a Nepali one
            text = f"bs {text}"
    near = {"today": 0, "tomorrow": 1, "yesterday": -1}
    if text in near:
        return today + timedelta(days=near[text])
    if match := re.fullmatch(r"(?:next |this |on )?(mon|tues|wednes|thurs|fri|satur|sun)day", text):  # the next one, never today
        return today + timedelta(days=(("mon", "tues", "wednes", "thurs", "fri", "satur", "sun").index(match[1]) - today.weekday() - 1) % 7 + 1)
    if match := re.fullmatch(r"(?:\+|in )\s*(.+)", text):
        return step(today, parse_every(match[1]))
    if match := re.fullmatch(r"-\s*(\d{1,4} ?(?:d|w|m|y))|(\d{1,4} (?:day|week|month|year)s?) ago", text):
        return step(today, parse_every(match[1] or match[2]), -1)
    if match := re.fullmatch(r"(?:bs )(\d{4})-(\d{1,2})-(\d{1,2})|(\d{4})-(\d{1,2})-(\d{1,2}) bs", text):
        year, month, day = (int(each) for each in match.groups() if each)
        try:
            return bs_to_ad(year, month, day)
        except ValueError as exc:
            raise RecordError(str(exc)) from exc
    if (match := re.fullmatch(r"([0-9०-९]{1,2}) ([^\W\d_]+(?:[\u0900-\u097f]*))(?: ([0-9०-९]{4}))?", text)) and (month := bs_month(match[2])):
        year = int(match[3]) if match[3] else ad_to_bs(today)["year"]
        try:
            found = bs_to_ad(year, month, int(match[1]))
            return found if match[3] or found >= today else bs_to_ad(year + 1, month, int(match[1]))
        except ValueError as exc:
            raise RecordError(str(exc)) from exc
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return date.fromisoformat(text)
        except ValueError as exc:
            raise RecordError(f"{value} is not a real date") from exc
    raise RecordError("give a date as YYYY-MM-DD, today, tomorrow, friday, +10d, 10 Poush or BS 2083-09-16")


# ---------------------------------------------------------------------------
# what goes in


def _text(value: Any, name: str, most: int, *, required: bool = False, one_line: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise RecordError(f"{name} has to be text")
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if any(char in BAD_CHARS for char in text) or (one_line and ("\n" in text or "\t" in text)):
        raise RecordError(f"{name} has characters that do not belong in it")
    if required and not text:
        raise RecordError(f"{name} is needed")
    if len(text) > most:
        raise RecordError(f"{name} is longer than {most} characters")
    return text


def step_of(item: dict[str, Any], said: str) -> int:
    """Which step of a checklist or a packing list is meant: by its number or by its words."""
    steps, plain = item["fields"].get("steps") or [], str(said or "").strip()
    if not steps:
        raise RecordError(f"{item['title']} has no topics yet, so none can be ticked off. Add them with records.edit and fields={{\"steps\": [\"...\"]}}, or log the time as a habit such as {item['title']} study")
    if re.fullmatch(r"\d+(?:\.0)?", plain) and 1 <= int(float(plain)) <= len(steps):
        return int(float(plain))
    def words(text: str) -> set[str]:
        return set(re.findall(r"[^\W_]+", text.casefold())) - {"the", "a", "my", "is", "are", "done", "packed", "ticked", "off", "and"}
    want = words(plain)
    exact = [number for number, step in enumerate(steps, 1) if words(step) == want]
    fits = exact or [number for number, step in enumerate(steps, 1) if want and (want <= words(step) or (words(step) and words(step) <= want))]
    if len(fits) != 1:
        raise RecordError(f"say which step, one at a time: {'; '.join(f'{number} {step}' for number, step in enumerate(steps, 1))}"[:400])
    return fits[0]


def _number(value: Any, name: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise RecordError(f"{name} has to be a number")
    try:
        number = float(value.replace(",", "")) if isinstance(value, str) else float(value)
    except ValueError as exc:
        raise RecordError(f"{name} has to be a number") from exc
    if not math.isfinite(number) or abs(number) > 1e15:
        raise RecordError(f"{name} is not a usable number")
    return int(number) if number == int(number) else number


def get_kind(name: Any) -> Kind:
    text = str(name or "").strip().lower()
    for each in (text, text.removesuffix("s"), re.sub(r"ies$", "y", text)):
        if each in KINDS:
            return KINDS[each]
    raise RecordError(f"there is no kind {name!r}. There are: {', '.join(KINDS)}")


def _medicine(given: dict[str, Any], known: set[str]) -> dict[str, Any]:
    """People say "500 milligrams, three times a day for a week". The dose counts tablets, so the rest goes where it can be read."""
    out, more = {}, []
    for name, value in given.items():
        if name in known:
            out[name] = value
        elif re.search(r"schedule|frequency|times|duration|start|until|end|period|course|often", name):
            more.append(str(value) if re.search(r"[a-z]", str(value)) else f"{name.replace('_', ' ')} {value}")
        else:
            out[name] = value
    if more:
        out["times"] = ", ".join([*([str(out["times"])] if out.get("times") else []), *more])
    if isinstance(out.get("dose"), str) and not re.fullmatch(r"\s*[\d.,]+\s*", out["dose"]):
        dose = out.pop("dose")
        if match := re.fullmatch(r"\s*(\d+(?:\.\d+)?) *(?:tablets?|pills?|capsules?|drops?|doses?|spoons?)\s*", dose, re.I):
            out["dose"] = float(match[1])
        elif re.search(r"\d", dose):
            out.setdefault("strength", dose)
    return out


def clean_fields(kind: Kind, given: Any, today: date) -> dict[str, Any]:
    if not isinstance(given, dict):
        raise RecordError("fields have to be names with values")
    # A remark fits on anything: "renew the licence, before the tenth".
    given = {"note" if name in ("notes", "remark", "description", "details") and "note" not in given and name not in {field.name for field in kind.fields} else name: value for name, value in given.items()}
    known = {**{field.name: field for field in kind.fields}, **({} if any(field.name == "note" for field in kind.fields) else {"note": F("note", "a remark")})}
    if kind.id == "medicine":
        given = _medicine(given, set(known))
    if unknown := sorted(set(given) - set(known)):
        raise RecordError(f"a {kind.id} has no {', '.join(unknown)}. It has: {', '.join(known) or 'only a title'}")
    out: dict[str, Any] = {}
    for name, field in known.items():
        value = given.get(name)
        if value in (None, "", []):
            if field.required and kind.id == "invoice" and name == "client":
                raise RecordError("an invoice here is one that the owner sent, and it needs client: who has to pay. One that came to the owner is kind=bill")
            if field.required:  # all that is missing at once, so that nobody has to ask twice
                raise RecordError(f"a {kind.id} needs " + "; and ".join(f"{each.name}: {each.about}" for each in known.values() if each.required and given.get(each.name) in (None, "", [])))
            continue
        if field.type == "number":
            out[name] = _number(value, name)
        elif field.type == "date":
            out[name] = parse_day(value, today).isoformat()
        elif field.type == "list":
            items = value if isinstance(value, list) else [each for each in re.split(r"[\n;]", str(value))]
            items = [_text(each, name, 300, one_line=True) for each in items]
            out[name] = [each for each in items if each][:200]
            if not out[name] and field.required:
                raise RecordError(f"a {kind.id} needs {name}: {field.about}")
        else:
            out[name] = _text(value, name, MAX_TEXT, required=field.required)
    if kind.id == "owed":
        direction = {"me": "to me", "to me": "to me", "in": "to me", "lent": "to me", "by me": "by me", "out": "by me", "i owe": "by me", "borrowed": "by me"}.get(out["direction"].lower())
        if not direction:
            raise RecordError("direction is `to me` (they owe the owner) or `by me` (the owner owes them)")
        out["direction"] = direction
    if "currency" in out:
        out["currency"] = out["currency"].upper()
        if not re.fullmatch(r"[A-Z]{3}", out["currency"]):
            raise RecordError("a currency has three letters, such as NPR")
    return out


def _stamp(value: Any, name: str) -> str:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise RecordError(f"{name} is not a time") from exc
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


def normalize_record_entry(raw: Any) -> dict[str, Any]:
    """A record from an export, checked as strictly as one that is typed in."""
    if not isinstance(raw, dict):
        raise RecordError("a record has to be an object")
    kind = get_kind(raw.get("kind"))
    today = city_today()
    due = raw.get("due_on")
    entries = raw.get("log", [])
    if not isinstance(entries, list) or len(entries) > MAX_LOG:
        raise RecordError("a record's log has to be a list")
    log = []
    for each in entries:
        if not isinstance(each, dict):
            raise RecordError("an entry in a log has to be an object")
        log.append({
            "on_date": parse_day(each.get("on_date"), today).isoformat(),
            "value": None if each.get("value") is None else _number(each["value"], "value"),
            "note": _text(each.get("note"), "note", MAX_TEXT),
            "counted": bool(each.get("counted", True)),
            "created_at": _stamp(each.get("created_at"), "created_at"),
        })
    return {
        "kind": kind.id,
        "title": _text(raw.get("title"), "title", MAX_TITLE, required=True, one_line=True),
        "fields": clean_fields(kind, raw.get("fields", {}), today),
        "due_on": parse_day(due, today).isoformat() if due else None,
        "every": parse_every(raw["every"]) if raw.get("every") else "",
        "closed_at": _stamp(raw["closed_at"], "closed_at") if raw.get("closed_at") else None,
        "created_at": _stamp(raw.get("created_at"), "created_at"),
        "updated_at": _stamp(raw.get("updated_at"), "updated_at"),
        "log": log,
    }


# ---------------------------------------------------------------------------
# what follows from it


def next_due(record: dict[str, Any], log: list[dict[str, Any]]) -> date | None:
    """`log` is newest first."""
    kind, first = KINDS[record["kind"]], date.fromisoformat(record["due_on"]) if record["due_on"] else None
    counted = [each for each in log if each["counted"]]
    if record["closed_at"]:
        return None
    if kind.rule == "log" and record["every"]:
        if not counted:
            return first or date.fromisoformat(record["created_on"])
        return step(max(date.fromisoformat(each["on_date"]) for each in counted), record["every"])
    if kind.rule == "period" and first and record["every"]:
        return step(first, record["every"], len(counted))
    if kind.rule == "ladder":
        if not counted:
            return first or date.fromisoformat(record["created_on"]) + timedelta(days=1)
        known = 0
        for each in counted:  # how often it was known in a row, up to now
            if each["value"] is not None and each["value"] <= 0:
                break
            known += 1
        return date.fromisoformat(counted[0]["on_date"]) + timedelta(days=LADDER[min(known, len(LADDER) - 1)] if known else 1)
    if first and not (kind.settles and counted):
        return first
    return None


def _streak(record: dict[str, Any], log: list[dict[str, Any]], today: date) -> int:
    """Entries in a row, each within one `every` of the next. Today still open does not break it."""
    days = sorted({date.fromisoformat(each["on_date"]) for each in log if each["on_date"] <= today.isoformat()}, reverse=True)
    if not days or step(days[0], record["every"]) < today:
        return 0
    count = 1
    for later, earlier in zip(days, days[1:]):
        if step(earlier, record["every"]) < later:
            break
        count += 1
    return count


COUNTED_IN = {"glass": "glasses", "cup": "cups", "bottle": "bottles", "step": "steps", "kilometre": "kilometres"}
PRESSURE = re.compile(r"\d{2,3}/\d{2,3}")


def describe(record: dict[str, Any], log: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """The record with everything that can be worked out from it. `log` is newest first."""
    kind, due = KINDS[record["kind"]], next_due(record, log)
    if kind.id in ("owed", "invoice", "saving") and record["fields"]["amount"] - sum(each["value"] or 0 for each in log) < 0.005:
        due = None  # paid in full, or all of it saved
    out = {**record, "area": kind.area, "entries": len(log), "last": log[0] if log else None, "next_due": due.isoformat() if due else None,
           "days_left": (due - today).days if due else None}
    out["state"] = ("closed" if record["closed_at"] else "none" if due is None else "overdue" if due < today else "today" if due == today
                    else "soon" if (due - today).days <= kind.lead_days else "later")
    fields = record["fields"]
    numbers = [each for each in log if each["value"] is not None]
    if kind.id == "habit":
        out["streak"] = _streak(record, log, today)
        out["last_30_days"] = len({each["on_date"] for each in log if today - timedelta(days=30) < date.fromisoformat(each["on_date"]) <= today})
    if kind.id == "medicine" and "stock" in fields:
        dose = fields.get("dose", 1)
        out["left"] = round(max(0, fields["stock"] - sum(each["value"] if each["value"] is not None else dose for each in log)), 3)
        each_day = dose / max(1, (step(today, record["every"]) - today).days) if record["every"] else 0
        out["days_of_stock"] = int(out["left"] / each_day) if each_day else None
        out["refill"] = out["days_of_stock"] is not None and out["days_of_stock"] <= 7
    if kind.id == "part":
        out["count"] = round(sum(each["value"] for each in numbers), 3)
        out["short"] = out["count"] <= fields.get("low", 0)
    if kind.id == "reading" and numbers:
        out["page"] = max(each["value"] for each in numbers)
    if kind.id in ("owed", "invoice"):
        out["open_amount"] = round(fields["amount"] - sum(each["value"] or 0 for each in numbers), 2)
    if kind.id == "saving":
        out["saved"] = round(sum(each["value"] or 0 for each in numbers), 2)
        out["missing"] = round(max(0, fields["amount"] - out["saved"]), 2)
        out["each_month"] = math.ceil(out["missing"] / max(1, (due - today).days / 30.44)) if due and due > today else None
    if kind.id in ("measure", "account", "symptom", "benchmark") and numbers:
        month_ago = [each for each in numbers if date.fromisoformat(each["on_date"]) <= today - timedelta(days=30)]
        out["latest"] = numbers[0]["value"]
        out["change_30_days"] = round(numbers[0]["value"] - month_ago[0]["value"], 3) if month_ago else None
    if kind.id == "measure" and (earlier := [each for each in numbers if each["on_date"] < numbers[0]["on_date"]]):
        out["first"] = {"on_date": earlier[-1]["on_date"], "value": earlier[-1]["value"]}
        out["before"] = {"on_date": earlier[0]["on_date"], "value": earlier[0]["value"]}
    if kind.id == "measure" and numbers and numbers[0]["on_date"] == today.isoformat() and numbers[0]["note"] in COUNTED_IN:  # glasses are added up, kilos are not
        same = [each["value"] for each in numbers if each["on_date"] == today.isoformat() and each["note"] == numbers[0]["note"]]
        out["today"] = f"{sum(same):g} {numbers[0]['note'] if sum(same) == 1 else COUNTED_IN[numbers[0]['note']]}"
    if kind.id == "benchmark" and len(numbers) > 1 and numbers[1]["value"]:
        change = (numbers[0]["value"] - numbers[1]["value"]) / abs(numbers[1]["value"]) * 100
        out["change_percent"] = round(change, 1)
        out["before"] = numbers[1]["value"]
        out["worse"] = (change if fields.get("better", "lower").lower() != "higher" else -change) > 5
    if kind.id in STEPS:
        ticked = {int(each["value"]) for each in numbers}
        out["steps_left"] = [f"{number}. {text}" for number, text in enumerate(fields.get("steps") or [], 1) if number not in ticked]
    if kind.id == "stay":
        last = min(today, date.fromisoformat(fields["left"])) if fields.get("left") else today
        out["days_there"] = max(0, (last - date.fromisoformat(fields["arrived"])).days + 1)  # both the first and the last day count
        if "allowed" in fields:
            out["days_allowed_left"] = int(fields["allowed"]) - out["days_there"]
    return out


def put_off(item: dict[str, Any], today: date) -> bool:
    """A task for someday, or not before a later day."""
    fields = item["fields"]
    return item["kind"] == "task" and (str(fields.get("someday", "")).lower() in ("yes", "true", "1") or fields.get("from", "") > today.isoformat())


def when(days: int) -> str:
    if days == 0:
        return "today"
    if days in (1, -1):
        return "tomorrow" if days == 1 else "yesterday"
    return f"in {days} days" if days > 0 else f"{-days} days ago"


SPORT = re.compile(r"(?:Run|Ride|Swim|Walk) [\d.]+ (?:km|miles)")  # the title of a distance, whose number is the minutes it took


def clock(minutes: float) -> str:
    """26.5 as 26:30, and 65 as 1:05:00."""
    seconds = round(minutes * 60)
    return f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}" if seconds >= 3600 else f"{seconds // 60}:{seconds % 60:02}"


def pace(item: dict[str, Any]) -> str:
    """A run beside the one before."""
    now, before = item["latest"], item.get("before")
    if before is None or round(now * 60) == round(before * 60):
        return clock(now) + (", as fast as the last time" if before is not None else "")
    return f"{clock(now)}, {clock(abs(now - before))} {'faster' if now < before else 'slower'} than the last time ({clock(before)})"


def line(item: dict[str, Any], today: date) -> str:
    """One record in one line."""
    kind, fields, parts = KINDS[item["kind"]], item["fields"], []
    amount = money(fields["amount"], fields.get("currency", "")) if "amount" in fields else ""
    if item["kind"] == "owed":
        parts.append((f"{fields['who']} owes you " if fields["direction"] == "to me" else f"you owe {fields['who']} ") + money(item["open_amount"], fields.get("currency", "")) if item["open_amount"] > 0 else "all paid back")
    elif item["kind"] == "saving":
        here = lambda number: money(int(number) if float(number).is_integer() else number, fields.get("currency", ""))
        parts.append(f"{here(item['saved'])} of {amount} saved" + (f", {here(item['missing'])} to go" if item["missing"] else ", all of it"))
        parts += [f"{here(item['each_month'])} a month until then"] if item["each_month"] else []
    elif amount:
        parts.append(amount if item["kind"] != "invoice" else f"{fields['client']} has {money(item['open_amount'], fields.get('currency', ''))} of {amount} to pay")
    if item["kind"] == "item" and fields.get("with"):
        parts.append(f"{fields['with']} has it")
    if item["kind"] == "trip":
        first, last = (date.fromisoformat(fields[name]) for name in ("from", "until"))
        parts.append(f"{first:%A %-d %B}{'' if first.year == last.year else f' {first.year}'} to {last:%A %-d %B %Y}")
    if item["state"] == "closed":
        parts.append("closed")
    elif item["days_left"] is not None:
        left = item["days_left"]
        parts.append(f"was due {when(left)}" if left < 0 else f"due {when(left)}")
    if "streak" in item:
        parts.append(f"streak {item['streak']}")
    if "left" in item:
        parts.append(f"{item['left']:g} left" + (f", enough for {item['days_of_stock']} days" if item["days_of_stock"] is not None else ""))
    if item["kind"] == "part":
        parts.append(f"{item['count']:g} there" + (f", in {fields['place']}" if fields.get("place") else "") + (", to buy again" if item["short"] else ""))
    if "page" in item:
        parts.append(f"page {item['page']:g}" + (f" of {fields['length']:g}" if fields.get("length") else ""))
    timed = item["kind"] == "benchmark" and "latest" in item and SPORT.fullmatch(item["title"])
    if timed:
        parts.append(pace(item))
    elif item.get("today"):
        parts.append(f"{item['today']} today")
    elif item["kind"] == "measure" and item["last"] and PRESSURE.fullmatch(item["last"]["note"]):  # the upper number alone says half of it
        parts.append(item["last"]["note"])
    elif "latest" in item:
        change = item["change_30_days"]
        unit = fields.get("unit") or fields.get("currency") or ("of 10" if item["kind"] == "symptom" else "")
        parts.append(money(item["latest"], unit) + (f" ({'+' if change >= 0 else ''}{money(change, unit).removesuffix(unit).strip()} in 30 days)" if change is not None else ""))
    if "change_percent" in item and not timed:
        parts.append(f"{item['change_percent']:+g}% since the last run" + (", worse" if item["worse"] else ""))
    if "steps_left" in item:
        parts.append(f"{len(item['steps_left'])} of {len(fields['steps'])} steps left")
    if "days_there" in item:
        parts.append(f"{item['days_there']} days" + (f", {item['days_allowed_left']} allowed days left" if "days_allowed_left" in item else ""))
    if item["kind"] == "task":
        parts += [f"{fields['minutes']:g} min"] if "minutes" in fields else []
        parts += [f"@{fields['context'].removeprefix('@')}"] if "context" in fields else []
        parts += [f"waiting for {fields['waiting']}"] if "waiting" in fields else []
        parts += ["put off"] if put_off(item, today) else []
    if item["last"] and "latest" not in item and "steps_left" not in item:
        spent = f", {item['last']['value']:g} minutes" if item["kind"] == "time" and item["last"].get("value") else ""
        parts.append(f"last {kind.done} {when((date.fromisoformat(item['last']['on_date']) - today).days)}{spent}")
    for name in ("why", "lesson", "answer", "value", "note", "text"):
        if fields.get(name) and not (item["kind"] == "fact"):
            parts.append(" ".join(str(fields[name]).split())[:120])
    return f"#{item['id']} {item['title']} ({item['kind']})" + (": " + "; ".join(parts) if parts else "")


def show_lines(item: dict[str, Any], log: list[dict[str, Any]], today: date) -> list[str]:
    kind = KINDS[item["kind"]]
    lines = [line(item, today)]
    lines += [f"  {name}: {'; '.join(value) if isinstance(value, list) else value}" for name, value in item["fields"].items()]
    lines += [f"  left to do: {each}" for each in item.get("steps_left", [])]
    if item["next_due"]:
        lines.append(f"  next: {item['next_due']}" + (f", every {item['every']}" if item["every"] else ""))
    for each in log[:20]:
        number = f" {plain(each['value'])}" if each["value"] is not None else ""
        lines.append(f"  {each['on_date']} {kind.done}{number}" + (f": {each['note']}" if each["note"] else "") + f"  [entry {each['id']}]")
    if len(log) > 20:
        lines.append(f"  and {len(log) - 20} older entries")
    return lines


# ---------------------------------------------------------------------------
# the store


class RecordStore:
    def __init__(self, db: Any):
        self.db = db

    def _row(self, row: Any) -> dict[str, Any]:
        created = datetime.fromisoformat(row["created_at"]).astimezone().date().isoformat()
        return {"id": int(row["id"]), "kind": row["kind"], "title": row["title"], "fields": json.loads(row["fields_json"]), "due_on": row["due_on"],
                "every": row["every"], "closed_at": row["closed_at"], "created_at": row["created_at"], "updated_at": row["updated_at"], "created_on": created}

    def log_of(self, record_id: int) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM record_log WHERE record_id = ? ORDER BY on_date DESC, id DESC", (record_id,)).fetchall()
        return [{"id": int(row["id"]), "on_date": row["on_date"], "value": row["value"], "note": row["note"], "counted": bool(row["counted"]),
                 "created_at": row["created_at"]} for row in rows]

    def get(self, record_id: int, today: date | None = None) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM records WHERE id = ?", (int(record_id),)).fetchone()
        if row is None:
            raise RecordError(f"there is no record {record_id}")
        record = self._row(row)
        return describe(record, self.log_of(record["id"]), today or city_today())

    def add(self, kind: str, title: str, *, fields: dict[str, Any] | None = None, due: str | None = None, every: str | None = None,
            today: date | None = None) -> dict[str, Any]:
        known, day = get_kind(kind), today or city_today()
        title = _text(title, "title", MAX_TITLE, required=True, one_line=True)
        values = clean_fields(known, fields or {}, day)
        if known.id == "budget":
            every = None  # a budget is monthly by its nature; "monthly" from the user is not a separate recurrence
        if every and known.rule not in ("log", "period"):
            if not ONCE.fullmatch(every):  # "never" is what it does anyway: a loan was lost over that word
                raise RecordError(f"this does not come back by itself ({known.id}): leave out every")
            every = None
        first = parse_day(due, day) if due else step(day, known.first_after) if known.first_after else None
        if first is None and known.needs_date:
            raise RecordError(f"a {known.id} needs a date: --due YYYY-MM-DD")
        twin = self.db.conn.execute("SELECT id FROM records WHERE kind = ? AND lower(title) = lower(?) AND closed_at IS NULL", (known.id, title)).fetchone()
        if twin:
            raise RecordError(f"there is already an open {known.id} {title!r}: #{twin['id']}")
        now = utc_now()
        cursor = self.db.conn.execute(
            "INSERT INTO records(kind, title, fields_json, due_on, every, closed_at, created_at, updated_at) VALUES(?,?,?,?,?,NULL,?,?)",
            (known.id, title, json.dumps(values, ensure_ascii=False, sort_keys=True), first.isoformat() if first else None,
             "" if ONCE.fullmatch(every or "") else parse_every(every or known.every) if (every or known.every) else "", now, now))
        self.db.conn.commit()
        return self.get(int(cursor.lastrowid), day)

    def list(self, kind: str | None = None, *, closed: bool = False, words: str = "", area: str | None = None, today: date | None = None) -> list[dict[str, Any]]:
        day = today or city_today()
        found = []
        for row in self.db.conn.execute("SELECT * FROM records ORDER BY id").fetchall():
            record = self._row(row)
            if (kind and record["kind"] != get_kind(kind).id) or (area and KINDS[record["kind"]].area != area) or (record["closed_at"] and not closed):
                continue
            if words:
                text = " ".join([record["title"], record["kind"], *(str(value) for value in record["fields"].values()), *(each["note"] for each in self.log_of(record["id"]))]).lower()
                if not all(word in text for word in words.lower().split()):
                    continue
            found.append(describe(record, self.log_of(record["id"]), day))
        return found

    def find(self, what: str, today: date | None = None) -> dict[str, Any]:
        """By number, by title, or by words that fit only one open record."""
        text = " ".join(str(what or "").split()).removeprefix("#")
        if not text:
            raise RecordError("say which record")
        if text.isdigit():
            return self.get(int(text), today)
        items = self.list(today=today)
        title = [item for item in items if item["title"].lower() == text.lower()]
        words = [item for item in items if set(text.lower().split()) <= set(re.findall(r"\w+", item["title"].lower()))]
        found = title or words
        if len(found) == 1:
            return found[0]
        if not found:
            raise RecordError(f"there is no open record called {text!r}")
        raise RecordError(f"{text!r} fits several: " + ", ".join(f"#{item['id']} {item['title']} ({item['kind']})" for item in found[:6]))

    def log(self, what: str | int, *, value: Any = None, on: str | None = None, note: str = "", today: date | None = None) -> dict[str, Any]:
        day = today or city_today()
        item = self.find(str(what), day)
        if item["closed_at"]:
            raise RecordError(f"#{item['id']} is closed. To open it again: sakura records reopen {item['id']}")
        kind = KINDS[item["kind"]]
        if kind.id in STEPS:
            value = step_of(item, value if value not in (None, "") else note)
        number = None if value in (None, "") else _number(value, "the number")
        date_of = parse_day(on, day) if on else day
        if date_of > day:
            raise RecordError("an entry says what happened, so its date cannot be in the future")
        if kind.id in ("measure", "account", "owed", "invoice", "saving", "benchmark") and number is None:
            raise RecordError(f"a {kind.id} needs a number: sakura log {item['title']!r} NUMBER")
        if kind.id == "symptom" and number is not None and not 1 <= number <= 10:  # "I have a headache" is worth noting without one
            raise RecordError("severity goes from 1 to 10")
        note = _text(note, "note", MAX_TEXT)
        self.db.conn.execute("INSERT INTO record_log(record_id, on_date, value, note, counted, created_at) VALUES(?,?,?,?,1,?)",
                             (item["id"], date_of.isoformat(), number, note, utc_now()))
        if kind.closes:
            self.db.conn.execute("UPDATE records SET closed_at = ? WHERE id = ?", (utc_now(), item["id"]))
        self.db.conn.commit()
        return self.get(item["id"], day)

    def unlog(self, entry_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT record_id FROM record_log WHERE id = ?", (int(entry_id),)).fetchone()
        if row is None:
            raise RecordError(f"there is no entry {entry_id}")
        self.db.conn.execute("DELETE FROM record_log WHERE id = ?", (int(entry_id),))
        if KINDS[self.get(int(row["record_id"]))["kind"]].closes:
            self.db.conn.execute("UPDATE records SET closed_at = NULL WHERE id = ?", (int(row["record_id"]),))
        self.db.conn.commit()
        self.db.secure_vacuum()
        return self.get(int(row["record_id"]))

    def edit(self, record_id: int, *, title: str | None = None, fields: dict[str, Any] | None = None, due: str | None = None,
             every: str | None = None, today: date | None = None) -> dict[str, Any]:
        day = today or city_today()
        item = self.get(record_id, day)
        kind = KINDS[item["kind"]]
        values = clean_fields(kind, {**item["fields"], **(fields or {})}, day)
        if kind.id == "budget":
            every = None
        if every and kind.rule not in ("log", "period"):
            if not ONCE.fullmatch(every):
                raise RecordError(f"this does not come back by itself ({kind.id}): leave out every")
            every = None
        if kind.id == "medicine" and "stock" in (fields or {}):
            # What was taken before came out of the old pack. `left` is the stock less everything ever taken, so it goes on top.
            values["stock"] += round(sum(each["value"] if each["value"] is not None else values.get("dose", 1) for each in self.log_of(item["id"])), 3)
        new_due = parse_day(due, day).isoformat() if due else item["due_on"]
        self.db.conn.execute("UPDATE records SET title=?, fields_json=?, due_on=?, every=?, updated_at=? WHERE id=?",
                             (_text(title, "title", MAX_TITLE, required=True, one_line=True) if title is not None else item["title"],
                              json.dumps(values, ensure_ascii=False, sort_keys=True), new_due, ("" if ONCE.fullmatch(every) else parse_every(every)) if every else item["every"], utc_now(), item["id"]))
        # A new date starts the count again: what was logged before belongs to the old one.
        if due:
            self.db.conn.execute("UPDATE record_log SET counted = 0 WHERE record_id = ?", (item["id"],))
        self.db.conn.commit()
        return self.get(item["id"], day)

    def close(self, record_id: int, *, reopen: bool = False) -> dict[str, Any]:
        item = self.get(record_id)
        self.db.conn.execute("UPDATE records SET closed_at=?, updated_at=? WHERE id=?", (None if reopen else item["closed_at"] or utc_now(), utc_now(), item["id"]))
        self.db.conn.commit()
        return self.get(item["id"])

    def delete(self, record_id: int) -> dict[str, Any]:
        item = self.get(record_id)
        self.db.conn.execute("DELETE FROM record_log WHERE record_id = ?", (item["id"],))
        self.db.conn.execute("DELETE FROM records WHERE id = ?", (item["id"],))
        self.db.conn.commit()
        self.db.secure_vacuum()
        from .pages import forget

        forget(self)
        return item

    def coming(self, today: date, days: int | None = None) -> list[dict[str, Any]]:
        """What is late, due today, or coming up: within `days`, or within each kind's own notice."""
        items = [item for item in self.list(today=today) if item["days_left"] is not None and not put_off(item, today) and not (item["kind"] == "fact" and "deck" in item["fields"])]
        wanted = [item for item in items if (item["days_left"] <= days if days is not None else item["state"] in ("overdue", "today", "soon")) or item.get("refill")]
        return sorted(wanted, key=lambda item: (item["days_left"], item["title"].lower()))

    def export_data(self) -> list[dict[str, Any]]:
        out = []
        for row in self.db.conn.execute("SELECT * FROM records ORDER BY id").fetchall():
            record = self._row(row)
            log = [{key: each[key] for key in ("on_date", "value", "note", "counted", "created_at")} for each in reversed(self.log_of(record["id"]))]
            out.append({**{key: value for key, value in record.items() if key not in ("id", "created_on")}, "log": log})
        return out

    def insert_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> None:
        cursor = self.db.conn.execute(
            "INSERT INTO records(kind, title, fields_json, due_on, every, closed_at, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (entry["kind"], entry["title"], json.dumps(entry["fields"], ensure_ascii=False, sort_keys=True), entry["due_on"], entry["every"],
             entry["closed_at"], entry["created_at"], entry["updated_at"]))
        for each in entry["log"]:
            self.db.conn.execute("INSERT INTO record_log(record_id, on_date, value, note, counted, created_at) VALUES(?,?,?,?,?,?)",
                                 (cursor.lastrowid, each["on_date"], each["value"], each["note"], int(each["counted"]), each["created_at"]))
        if commit:
            self.db.conn.commit()


def record_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return entry["kind"], entry["title"], entry["created_at"]


def totals(items: Iterable[dict[str, Any]]) -> dict[str, float]:
    """Net worth: the last balance of every account, for each currency by itself. Nothing is converted."""
    sums: dict[str, float] = {}
    for item in items:
        if item["kind"] == "account" and "latest" in item:
            currency = item["fields"].get("currency", "NPR")
            sums[currency] = round(sums.get(currency, 0) + item["latest"], 2)
    return dict(sorted(sums.items()))


# ---------------------------------------------------------------------------
# what Sakura can do with it


def _store(ctx: CapabilityContext) -> RecordStore:
    store = getattr(ctx, "records", None)
    if store is None:
        raise CapabilityError("records are not available here")
    return store


def _guard(call: Any) -> Any:
    try:
        return call()
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc


def also_due(ctx: CapabilityContext, today: date, days: int | None) -> list[str]:
    """Promises and renewals have stores of their own, but "what is due" means them too."""
    found: list[tuple[int, str]] = []
    horizon = 7 if days is None else days
    if getattr(ctx, "commitments", None) is not None:
        for item in ctx.commitments.list(within_days=horizon, today=today):
            left = (date.fromisoformat(item["due_date"]) - today).days
            found.append((left, f"{item['task']} (commitment #{item['id']}): {'was due' if left < 0 else 'due'} {when(left)}"))
    if getattr(ctx, "contacts", None) is not None:
        for item in ctx.contacts.list(limit=100000):
            if match := re.fullmatch(r"(\d{2})-(\d{2})", item.get("birthday") or ""):
                # Born on 29 February: the 28th in other years.
                days_of = [date(year, int(match[1]), min(int(match[2]), calendar.monthrange(year, int(match[1]))[1])) for year in (today.year, today.year + 1)]
                left = (next(day for day in days_of if day >= today) - today).days
                if left <= horizon:
                    found.append((left, f"{item['name']} has a birthday {when(left)}"))
    if getattr(ctx, "renewals", None) is not None:
        for item in ctx.renewals.list(today=today):
            left = (date.fromisoformat(item["expires_on"]) - today).days
            if left <= (item["lead_days"] if days is None else days):
                found.append((left, f"{item['item']} (renewal #{item['id']}): {'expired' if left < 0 else 'expires'} {when(left)}"))
    lines = [text for _, text in sorted(found)]
    if getattr(ctx, "records", None) is not None and (cards := due_line(ctx.records, today)):
        lines.append(cards)
    return lines + (exam_lines(ctx.records, today) if getattr(ctx, "records", None) is not None else [])


def exam_lines(store: Any, today: date) -> list[str]:
    """What is to be learned today, for each exam to come."""
    from .exams import exams, for_today

    return [for_today(each) for each in exams(store, today)]


def due_line(store: Any, today: date | None = None) -> str:
    """One line for all cards of `sakura study`, instead of one for each."""
    from .study import due

    waiting = sum("deck" in each["fields"] for each in due(store, "", today))
    return f"{waiting} card{'s' if waiting != 1 else ''} to learn: sakura study" if waiting else ""


def _due_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    return {"as_of": today.isoformat(), "items": _guard(lambda: _store(ctx).coming(today, args.get("days"))),
            "others": also_due(ctx, today, args.get("days"))}


def _due_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    today = date.fromisoformat(output["as_of"])
    return [*(line(item, today) for item in output["items"]), *output["others"]] or ["Nothing is due."]


def _told(item: dict[str, Any]) -> dict[str, Any]:
    """The number of the step that was ticked last was taken for how many are done: "12 packed so far" of two."""
    if "steps_left" not in item or not item["fields"].get("steps"):
        return item
    steps, last = item["fields"]["steps"], item["last"]
    done = [text for number, text in enumerate(steps, 1) if f"{number}. {text}" not in item["steps_left"]]
    number = int(last["value"]) if last and last.get("value") else 0
    return {**{key: value for key, value in item.items() if key not in ("last", "entries")}, "steps_done": f"{len(done)} of {len(steps)}{': ' if done else ''}{', '.join(done)}",
            **({"done_last": f"{steps[number - 1]}, on {last['on_date']}"} if 0 < number <= len(steps) else {})}


def _list_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    items = _guard(lambda: _store(ctx).list(args.get("kind"), words=args.get("words") or "", today=today))
    if args.get("kind") in ("packing", "checklist"):  # the two are the same to whoever asks how far the packing is
        other = "checklist" if args["kind"] == "packing" else "packing"
        items += [each for each in _store(ctx).list(other, words=args.get("words") or "", today=today) if not items or "pack" in each["title"].lower()]
    # The rent stands in a contract more often than in a record.
    more: dict[str, Any] = {}
    if args.get("words") and not items:
        from .instant_caps import files_that_may_say

        more = files_that_may_say(ctx, args["words"])
    return {**more, "as_of": today.isoformat(), "kind": args.get("kind"), "count": len(items),
            # A moment in UTC reads like yesterday in the morning; the day it was here says it right.
            "items": [_told({key: value for key, value in each.items() if key not in ("created_at", "updated_at")}) for each in items[:50]], "net_worth": totals(items)}


def _list_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    today = date.fromisoformat(output["as_of"])
    lines = [line(item, today) for item in output["items"]]
    if output["net_worth"] and args.get("kind") == "account":
        lines.append("together: " + ", ".join(money(value, currency) for currency, value in output["net_worth"].items()))
    if output["count"] > len(output["items"]):
        lines.append(f"and {output['count'] - len(output['items'])} more")
    if args.get("kind") == "owed" and not lines:
        return ["Nobody owes you money, and you owe nobody, as far as I was told."]
    return lines or [f"There is no {args.get('kind') or 'record'} yet. To add one: sakura records add {args.get('kind') or 'KIND'} TITLE"]


def _last_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    return {"as_of": today.isoformat(), "item": _guard(lambda: _store(ctx).find(args["what"], today))}


def _last_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    item, today = output["item"], date.fromisoformat(output["as_of"])
    if not item["last"]:
        said = f"{item['title']}: nothing logged yet"
    else:
        day = date.fromisoformat(item["last"]["on_date"])
        said = f"{item['title']}: last {KINDS[item['kind']].done} on {day:%A, %-d %B %Y}, {when((day - today).days)}"
    if item["days_left"] is not None:
        said += f". Next on {date.fromisoformat(item['next_due']):%A %-d %B %Y}, {when(item['days_left'])}" if item["days_left"] >= 0 else f". It was due {when(item['days_left'])}"
    return said + "."


def _same(run: Any) -> Any:
    def verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        try:
            again = run(ctx, args)
        except CapabilityError as exc:
            return VerificationResult(False, str(exc))
        return VerificationResult(again == output, "read again, the same" if again == output else "the records changed meanwhile")
    return verify


def _looks(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read your local records"}


# What a model calls a field, and what it is called here. Each refusal is seconds of silence for somebody who speaks.
OTHER_NAMES = {
    "who": ("person", "name", "contact", "friend", "lender", "borrower", "debtor", "creditor", "recipient", "whom"), "needs": ("parts", "components", "materials", "material", "part list", "parts list", "bill of materials", "bom"), "ingredients": ("needs", "contents", "what goes in", "items", "ingredient"), "serves": ("servings", "people", "portions", "serving", "yield"), "steps": ("instructions", "method", "directions", "preparation", "topics", "topic", "chapters", "subjects", "syllabus", "items", "things", "contents", "list", "entries", "todo"),
    "file": ("receipt", "document", "photo", "certificate", "paper", "invoice"), "bought": ("purchased", "purchase_date", "bought_on", "date_bought", "date"), "shop": ("store", "seller", "vendor", "retailer"),
    "place": ("location", "where", "room", "clinic", "destination", "city", "holder", "kept_by", "with"), "amount": ("price", "cost", "sum", "total", "value", "balance", "goal"), "price": ("cost", "amount", "value"), "client": ("customer", "who", "company"),
    "carrier": ("courier", "company"), "number": ("tracking", "tracking_number", "tracking_id"), "from": ("start", "start_date", "arrival", "begin"), "until": ("end", "end_date", "departure", "to"),
    "value": ("answer", "text", "number", "content"), "answer": ("value", "text", "fact", "content"), "text": ("content", "message", "body"), "why": ("reason", "reasons", "because"),
    "author": ("by", "writer"), "for": ("reason", "purpose", "condition"), "serial": ("serial_number",), "minutes": ("duration", "time", "length"), "batch": ("batch_number", "lot"),
}
_NTH = {word: str(number) for number, word in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split(), 1)}
_ONCE_MORE = re.compile(r"(?:.*_)?(?:years?|months?|weeks?|days?|period|length|duration|nights?|repeats?|frequency|interval|recurr\w+|every|expires|ends?)")  # said by `due` and `every`
_SMALL = frozenset("travel travelling traveling every year years month months monthly week weeks weekly expected should next last a an and are as at be been before by for from has have he her his i in is it its me my of off on or our she so that the their them then they this to today up was were will with you your owner user "
                   "note noted record recorded added add new said says entry owes owe owed lent lend loan loaned borrow borrowed money rupees rs npr due until date day list".split())


def _by_name(kind: Kind, given: dict[str, Any]) -> dict[str, Any]:
    """Fields under the names they have here."""
    known, out = {field.name for field in kind.fields} | {"note"}, dict(given)
    for name in list(given):
        if name in known:
            continue
        plain = re.sub(r"[^a-z]+", "_", name.lower()).strip("_")
        fits = [mine for mine in sorted(known) if mine == plain or plain in OTHER_NAMES.get(mine, ())] or difflib.get_close_matches(plain, sorted(known), n=1, cutoff=0.8)
        if len(fits) == 1 and out.get(fits[0]) in (None, "", []):
            out[fits[0]] = out.pop(name)
    return out


def _says_more(note: str, args: dict[str, Any], fields: dict[str, Any]) -> bool:
    """Whether a remark holds a word that the record does not have in some other way."""
    days = [city_today()]
    for each in (args.get("due"), *fields.values()):
        with suppress(RecordError, ValueError, TypeError):
            if isinstance(each, str) and len(each) <= 30:
                days.append(parse_day(each, city_today()))

    def heads(text: str) -> set[str]:
        return {_NTH.get(word, word[:4] if word.isalpha() else re.sub(r"(?<=\d)(?:st|nd|rd|th)$", "", word)) for word in re.findall(r"\w+", text.lower().replace(",", "")) if word not in _SMALL}

    named = [" ".join((name, *OTHER_NAMES.get(name, ()))) for name in fields if name != "note"]
    there = " ".join([str(args.get("title")), str(args.get("kind")), KINDS[args["kind"]].done if args.get("kind") in KINDS else "", *named, *(str(each) for name, each in fields.items() if name != "note"), *(f"{day:%A} {day.day} {day:%B} {day.year} {day.isoformat()}" for day in days)])
    more = heads(note) - heads(there)
    if any(isinstance(each, (int, float)) or str(each).replace(".", "").isdigit() for each in fields.values()):  # the number is there in digits
        more -= {word[:4] for word in "one two three four five six seven eight nine ten eleven twelve fifteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand lakh".split()}
    return bool(more)


def _this_time(value: Any, until: str = "") -> Any:
    """A model that hears "in January" at the end of December takes the January that is over. More than half a year ago is the coming one."""
    try:
        day = date.fromisoformat(str(value))
        last = date.fromisoformat(until) if until else None
    except ValueError:
        return value
    today = city_today()
    if last is None and (today - day).days <= 183 or last is not None and (last - day).days < 300:
        return value
    for year in ((last.year, last.year - 1) if last else (today.year, today.year + 1)):
        with suppress(ValueError):  # 29 February
            if (new := day.replace(year=year)) >= today and (last is None or new <= last):
                return new.isoformat()
    return value


# What a model adds of its own to a note. It is read out each time the record is.
PADDING = re.compile(r"\b(?:the )?(?:owner|user) (?:wants|says|said|asked|needs|has to|mentioned)\b|\b(?:owner|user)'s (?:task|request|reminder|to-?do|plan|goal|words)\b|\b(?:noted|added|created|logged) (?:on )?(?:today|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b|\bfound locally\b|\bno (?:contact|calendar) (?:card|entry|event)\b", re.I)


def _plain_note(args: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in args.items() if name != "note" or not PADDING.search(str(value))}


def _debt(title: str, fields: dict[str, Any]) -> dict[str, Any]:
    """Who and which way round, when the title says it plainly: "Hari owes me"."""
    fields = dict(fields)
    if not fields.get("direction") and (match := re.match(r"(?P<who>[^\W\d_]+) owes me\b|(?:I )?owe (?P<who2>[^\W\d_]+)\b", title.strip(), re.I)):
        fields["direction"] = "to me" if match["who"] else "by me"
        named = match["who"] or match["who2"]
        for other in ("from", "to", "person", "name"):
            if not fields.get("who") and str(fields.get(other) or "").strip().casefold() == named.casefold():
                fields["who"] = fields.pop(other)
    return fields


ONCE = re.compile(r"\s*(?:never|(?:just |only )?once|one[- ]?(?:time|off)|no|none|0)\s*", re.I)


def _as_meant(args: dict[str, Any]) -> dict[str, Any]:
    """What a model gives for a new record, in the names and places that are right here. The question for a yes shows the result."""
    try:
        kind, fields = get_kind(args["kind"]), json.loads(args.get("fields") or "{}")
    except (RecordError, ValueError):
        return args  # refused with the reason where it is looked at
    if not isinstance(fields, dict):
        return args
    if kind.id == "key" and re.search(r"\b(?:spare|house|home|door|car|front|office|bike|room|locker|cabin|flat)\b", str(args["title"]), re.I):
        kind, args = KINDS["item"], {**args, "kind": "item"}  # one of metal, that is somewhere, and not one to change every six months
    if kind.id == "invoice" and not fields.get("client") and any(fields.get(name) for name in ("from", "sender", "supplier", "vendor", "issuer", "company", "seller")):
        kind, args = KINDS["bill"], {**args, "kind": "bill"}  # one that came to the owner, who has to pay it
    known = {field.name for field in kind.fields} | {"note"}
    if kind.id == "medicine":
        fields = _medicine(fields, known)
    for name in ("due", "due_date", "due_on", "every"):  # these have a place of their own
        if name not in known and isinstance(fields.get(name), str) and fields[name].strip():
            args = {"every" if name == "every" else "due": fields[name].strip(), **args}
            del fields[name]
    if ONCE.fullmatch(str(args.get("every") or "")):
        args = {**args, "every": "never"}
    if kind.id == "owed":
        fields = _debt(str(args["title"]), fields)
    if kind.id == "saving" and not fields.get("amount") and (target := next((fields.pop(name) for name in ("target", "goal", "total") if fields.get(name)), None)):
        fields["amount"] = target
    if kind.id == "budget" and (target := fields.get("target") or fields.get("goal") or fields.get("total")) and re.search(r"\b(?:sav(?:e|ing|ings)|fund|put aside|set aside)\b", f"{args['title']} {args.get('note') or ''}", re.I):
        kind, args = KINDS["saving"], {**args, "kind": "saving"}  # a budget is the most that may be spent in a month
        fields = {"amount": target, **({"currency": fields["currency"]} if fields.get("currency") else {})}
    fields = _by_name(kind, fields)
    if isinstance(steps := fields.get("steps"), str) and not re.search(r"[\n;]", steps):
        fields["steps"] = [each for each in re.split(r",\s*(?:and\s+)?|\s+and\s+", steps) if each.strip()]
    more = [f"{name.replace('_', ' ')}: {', '.join(map(str, value)) if isinstance(value, list) else value}" for name in list(fields) if name not in known and (value := fields.pop(name)) not in (None, "", []) and not ((args.get("due") or args.get("every")) and _ONCE_MORE.fullmatch(name.lower()))]
    args = {**args, **({"due": _this_time(args["due"])} if args.get("due") else {})}
    if kind.id == "trip" and (until := _this_time(fields.get("until"))) != fields.get("until"):
        fields.update({"until": until, "from": _this_time(fields.get("from"), until)})
    own = next((field for field in kind.fields if field.name == "note"), None)
    note = args.get("note") or fields.get("note") or ""
    if not isinstance(note, str):
        return args
    if own is None:
        parts: list[str] = []
        for each in (*re.split(r"(?<=[.;])\s+", note), *more):
            if each.strip() and not PADDING.search(each) and _says_more(each, args, {**fields, "said": " ".join(parts)}):
                parts.append(each.strip())
        note = " ".join(each if each[-1] in ".;" or number == len(parts) else f"{each};" for number, each in enumerate(parts, 1))
    fields.pop("note", None)
    if note:
        fields["note"] = note
    out = {name: value for name, value in args.items() if name not in ("fields", "note")}
    return {**out, **({"fields": json.dumps(fields, ensure_ascii=False)} if fields else {})}


def _add_values(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[Kind, dict[str, Any]]:
    kind = get_kind(args["kind"])
    try:
        fields = json.loads(args.get("fields") or "{}")
    except ValueError as exc:
        raise RecordError("fields has to be a JSON object") from exc
    if args.get("note") and isinstance(fields, dict) and not fields.get("note"):
        fields = {**fields, "note": args["note"]}
    if kind.id == "item" and isinstance(fields, dict) and not fields.get("with") and (lent := LENT.search(f"{args['title']}. {fields.get('note') or ''}")):
        fields = {**fields, "with": lent["who"]}  # who has it is asked for later, and must not hide in a remark
    if kind.id == "owed" and isinstance(fields, dict) and str(fields.get("amount") or "").strip() in ("", "0", "1", "1.0") and not fields.get("currency") and not re.search(r"\d", args["title"]):
        raise RecordError('owed is for money and needs its amount. A thing that was lent: kind=item with its name as the title and fields={"with": "the person who has it"}')
    return kind, clean_fields(kind, fields, city_today())


LENT = re.compile(r"\b(?i:lent|loaned|given|borrowed|out)(?: out)? (?i:to|by|with):? (?P<who>[^\W\d_][\w'-]*(?: [A-Z][\w'-]+)?)")


def _whose_debt(title: str, fields: dict[str, Any]) -> str:
    """Who has to pay whom, in words. A title that says the opposite is an error: "Lent to Ram" is not a debt of the owner's."""
    told = {way for way, clear in (("to me", r"\b(?:lent|loaned)\b(?! (?:to )?me\b)|\bowes? me\b"), ("by me", r"\bborrowed\b(?! from me\b)|\bi owe\b")) if re.search(clear, title, re.I)}
    if len(told) == 1 and told != {fields["direction"]}:
        raise CapabilityError(f"{title!r} says one thing and the direction another: `to me` when they owe the owner, who lent it; `by me` when the owner borrowed it")
    amount = money(fields["amount"], fields.get("currency", ""))
    return f"write down that {fields['who']} owes you {amount}" if fields["direction"] == "to me" else f"write down that you owe {fields['who']} {amount}"


MANY = re.compile(r"^\d+ (?!in\b|inch|mm|cm|gb|tb|\d)[a-z]|\b(?:quantity|qty|count|in stock|stock)\b\W{0,3}\d+|\b\d+ (?:rolls?|spools?|pieces|pcs|packs?|sheets|sticks|boards)\b", re.I)


def _add_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    kind, fields = _guard(lambda: _add_values(ctx, args))
    if kind.id == "item" and (many := MANY.search(f"{args['title']}, {fields.get('note', '')}")):  # as an item nobody counts them, and later a number is made up
        raise CapabilityError(f"{many[0].strip()!r} is a number of things that get used up: use records.stock_in, such as what=[\"2 rolls of solder\"], which counts them")
    if kind.id == "part" and ctx.actor == "model" and not fields:  # without a number it counts as missing
        raise CapabilityError(f"parts are counted: use records.stock_in with what=[\"1 {args['title']}\"], or the number that came")
    if kind.needs_date and not kind.first_after and not args.get("due"):  # nobody is asked for a yes to what cannot be done
        raise CapabilityError(f"a {kind.id} needs its date: due=YYYY-MM-DD")
    if twin := next((each for each in _store(ctx).list(kind.id) if each["title"].lower() == " ".join(args["title"].split()).lower()), None):
        raise CapabilityError(f"there is already an open {kind.id} {args['title']!r}: #{twin['id']}")
    if kind.id == "owed":
        effect, said = _whose_debt(args["title"], fields), {name: value for name, value in fields.items() if name not in ("who", "direction", "amount", "currency")}
        return {"mutates": True, "effect": effect, "title": args["title"], **said, "due": args.get("due") or "", "every": args.get("every") or kind.every}
    # "steps" of a preview are the steps of a plan, and the cards read them as that.
    own = {("what is on it" if name == "steps" else name): value for name, value in fields.items()}
    return {"mutates": True, "effect": f"add the {kind.id} {args['title']!r} to your local records{_again(args, kind)}", "title": args["title"], **own,
            "due": args.get("due") or "", "every": args.get("every") or kind.every}


def _add_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    kind, fields = _guard(lambda: _add_values(ctx, args))
    item = _guard(lambda: _store(ctx).add(kind.id, args["title"], fields=fields, due=args.get("due"), every=args.get("every")))
    if kind.id == "recipe" and not item["fields"].get("serves"):  # weeks later nobody knows, and then it cannot be worked out for six
        return {"item": item, "note": "It is saved. Say that in one short sentence, and ask for how many people it is, so that you can work it out for others later. When they tell you: records.edit with fields={\"serves\": NUMBER}"}
    return {"item": item}


def _pages(args: dict[str, Any], item: dict[str, Any] | None) -> dict[str, Any]:
    """"Twenty pages more" as the page that is reached."""
    value = str(args.get("value") or "").strip()
    if not re.fullmatch(r"\+\s*\d+", value):
        return args
    return {**args, "value": str(int((item or {}).get("page", 0)) + int(value.lstrip("+ ")))}


WAS = {"arrived": "has arrived", "read up to": "was read further", "seen again": "came again"}


def _log_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    new = _begins(ctx, args)
    if new and new.id == "reading":
        args = _pages(args, None)
        _guard(lambda: _number(args["value"], "the page") if args.get("value") else None)
        return {"mutates": True, "effect": f"begin the reading of {args['what']}" + (f", now on page {args['value']}" if args.get("value") else ""), "on": args.get("on") or "today", "note": args.get("note") or ""}
    if new:
        _guard(lambda: _number(args["value"], "the number") if args.get("value") else None)
        return {"mutates": True, "effect": f"begin the {new.id} {args['what']} and log its first entry", "on": args.get("on") or "today", "number": args.get("value") or "", "note": args.get("note") or ""}
    item = _guard(lambda: _store(ctx).find(args["what"]))
    if item["kind"] == "item" and item["fields"].get("with"):
        raise CapabilityError(f"{item['fields']['with']} has the {item['title']}. When it came back: records.edit with what='{item['title']}' and fields={{\"with\": \"\", \"note\": \"\"}}")
    if item["kind"] == "reading" and args.get("value"):
        args = _pages(args, item)
        return {"mutates": True, "effect": f"note that you are on page {args['value']} of {item['title']}", "on": args.get("on") or "today", "note": args.get("note") or ""}
    if item["kind"] in STEPS:
        number = _guard(lambda: step_of(item, args.get("value") or args.get("note") or ""))
        return {"mutates": True, "effect": f"tick {item['fields']['steps'][number - 1]!r}, step {number}, off #{item['id']} {item['title']}", "on": args.get("on") or "today", "note": args.get("note") or ""}
    if item["kind"] == "saving" and args.get("value") not in (None, ""):
        amount = _guard(lambda: _number(args["value"], "the amount"))
        return {"mutates": True, "effect": f"note {money(amount, item['fields'].get('currency', ''))} put aside for #{item['id']} {item['title']}", "on": args.get("on") or "today", "note": args.get("note") or ""}
    if item["kind"] == "trip":  # "log that the trip was done" sounded as if it were over
        return {"mutates": True, "effect": f"write a note to #{item['id']} {item['title']}", "on": args.get("on") or "today", "number": args.get("value") or "", "note": args.get("note") or ""}
    return {"mutates": True, "effect": f"log that #{item['id']} {item['title']} {WAS.get(KINDS[item['kind']].done, 'was ' + KINDS[item['kind']].done)}", "on": args.get("on") or "today",
            "number": args.get("value") or "", "note": args.get("note") or ""}


def _begins(ctx: CapabilityContext, args: dict[str, Any]) -> Kind | None:
    """The first weight has nothing to be logged to. With a kind the record is made in the same step."""
    if not args.get("kind"):
        return None
    name = args["what"].strip().lower()
    if re.fullmatch(r"(?:my )?(?:sleep|hours of sleep|sleep hours|hours slept|night'?s sleep)", name) and args["kind"] in ("measure", "habit", "symptom"):
        raise CapabilityError("sleep is noted with wellbeing.add, where questions about it are answered")
    words = set(re.findall(r"\w+", name))
    # "I took my cetirizine" is about the medicine that is there, also when the model calls it a habit.
    if any(each["title"].lower() == name or (each["kind"] == "medicine" and words and words <= set(re.findall(r"\w+", each["title"].lower()))) for each in _store(ctx).list()):
        return None
    if args["kind"] in ("measure", "benchmark") and args.get("value") in (None, ""):
        raise CapabilityError(f"a new {args['kind']} needs a short name and its number, such as what=Weight value=71")
    return get_kind(args["kind"])


def _log_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    new = _begins(ctx, args)
    if str(args.get("value") or "").startswith("+"):
        found = None if new else _guard(lambda: _store(ctx).find(args["what"]))
        if (new.id if new else found["kind"]) == "reading":
            args = _pages(args, found)
    if new:
        # One paracetamol is no treatment: without a rhythm that was said, nobody is told tomorrow to take it again. One call to the mother is none either.
        made = _guard(lambda: _store(ctx).add(new.id, args["what"], **({"every": "never"} if new.id in ("medicine", "routine") else {}), **({"fields": {"unit": "min", "better": "lower"}} if new.id == "benchmark" and SPORT.fullmatch(args["what"]) else {})))
        try:
            return {"item": _guard(lambda: _store(ctx).log(made["id"], value=args.get("value"), on=args.get("on"), note=args.get("note") or ""))}
        except CapabilityError:
            _store(ctx).delete(made["id"])
            raise
    item = _guard(lambda: _store(ctx).log(args["what"], value=args.get("value"), on=args.get("on"), note=args.get("note") or ""))
    if item["kind"] == "exam" and item["due_on"] >= city_today().isoformat():  # the days have moved, and the model still remembers the old ones
        from .exams import look

        return {"item": item, "plan": look(_store(ctx), item, city_today())["plan"]}
    return {"item": item}


def _kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        item = _store(ctx).get(output["item"]["id"], city_today())
    except (RecordError, KeyError) as exc:
        return VerificationResult(False, str(exc))
    return VerificationResult(item == output["item"], f"#{item['id']} is stored" if item == output["item"] else "what is stored differs")


def _changed_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    """One line, as somebody would say it: without the number and the kind that a list needs."""
    item = output["item"]
    return line(item, city_today()).replace(f"#{item['id']} {item['title']} ({item['kind']})", item["title"], 1)


def how_often(every: str) -> str:
    """ "1m" as "every month"."""
    found = re.fullmatch(r"(\d+)([dwmy])", every)
    if not found:
        return ""
    unit = {"d": "day", "w": "week", "m": "month", "y": "year"}[found[2]]
    return f"every {unit}" if found[1] == "1" else f"every {found[1]} {unit}s"


def _again(args: dict[str, Any], kind: Kind) -> str:
    """A bill comes again each month unless something else was said. Nobody read that from "1m"."""
    if kind.rule == "period" and args.get("every") == "never":
        return ", to be paid once"
    return f", again {how_often(args.get('every') or kind.every)}" if kind.rule == "period" and (args.get("every") or kind.every) else ""


def _quiet(value: Any) -> Any:
    """What the audit log keeps. It is never cut, so a symptom that is deleted must not live on in it."""
    if not isinstance(value, dict):
        return value
    return {key: "(not kept)" if key in ("fields", "note", "value", "number", "title", "item", "items", "others", "net_worth", "words", "what", "effect", "error", "preview") else each
            for key, each in value.items()}


def record_capabilities() -> list[Capability]:
    read = dict(risk=frozenset({"read"}), permission="read your local records", idempotency="read-only; safe to retry", rollback="none needed (read-only)",
                preview_fn=_looks, timeout_s=10.0, on_shelf=True, model_local_only=True, log_fn=_quiet)
    write = dict(risk=frozenset({"modify"}), permission="change your local records", idempotency="not safe to repeat", verify_fn=_kept,
                 answer_fn=_changed_answer, timeout_s=10.0, on_shelf=True, model_local_only=True, log_fn=_quiet)
    return [
        Capability(
            id="records.due", description="What is late, due or coming up: bills, habits, medicine, warranties, promises, renewals.",
            args={"days": ArgSpec("int", "look this many days ahead", min_value=0, max_value=3660)},
            run_fn=_due_run, verify_fn=_same(_due_run), answer_fn=_due_answer, phrases=("due", "bills", "habits", "overdue"),
            examples=(("what is due", {}), ("what is overdue", {}), ("what is due today", {"days": 0}), ("what is due this week", {"days": 7}),
                      ("which bills are due", {}), ("what is due this month", {"days": 30})), **read),
        Capability(
            id="records.list", description="List records of one kind, or those with certain words in them.",
            args={"kind": ArgSpec("str", "one kind", choices=tuple(KINDS)), "words": ArgSpec("str", "words that have to be in it", max_length=200)},
            run_fn=_list_run, verify_fn=_same(_list_run), answer_fn=_list_answer, phrases=("records", *KINDS),
            examples=(("show my habits", {"kind": "habit"}), ("list my bills", {"kind": "bill"}), ("show my subscriptions", {"kind": "subscription"}),
                      ("show my medicines", {"kind": "medicine"}), ("what is my net worth", {"kind": "account"}), ("who owes me money", {"kind": "owed"}),
                      ("show my decisions", {"kind": "decision"}), ("show my reading list", {"kind": "reading"}), ("show my warranties", {"kind": "warranty"}),
                      ("show my emergency card", {"kind": "emergency"}), ("show my checklists", {"kind": "checklist"})), **read),
        Capability(
            id="records.last", description="When something was last done, and when it is next: dentist, haircut, a bill, a backup.",
            args={"what": ArgSpec("str", "its title or number", required=True, max_length=MAX_TITLE)},
            run_fn=_last_run, verify_fn=_same(_last_run), answer_fn=_last_answer, phrases=("last time", "when did i last"),
            examples=(("when did i last log dentist", {"what": "dentist"}), ("when was my last haircut", {"what": "haircut"}),
                      ("when was the last backup", {"what": "backup"}), ("when is my next dentist", {"what": "dentist"})), **read),
        Capability(
            id="records.add", description="Add a bill, habit, medicine or other dated record. A wrong field is answered with the right ones.",
            args={"kind": ArgSpec("str", "which kind. Money that was lent is `owed`; a thing that was lent, such as a drill, is an `item` with fields {\"with\": \"Mina\"}", required=True, choices=tuple(KINDS)), "title": ArgSpec("str", "a short name", required=True, max_length=MAX_TITLE),
                  "fields": ArgSpec("text", 'its fields as JSON, such as {"amount": 1500, "currency": "NPR"}; for owed {"who": "Ram", "direction": "by me" when the owner owes, else "to me", "amount": 300}', max_length=MAX_TEXT, as_json=True),
                  "due": ArgSpec("str", "the date it is due, YYYY-MM-DD or tomorrow or +10d; for owed only a day that was said for paying back", max_length=30), "every": ArgSpec("str", "how often: 1d, 2w, 6m, 1y. A bill or subscription comes every month if this is left out: never for one that is paid once, such as a repair or an invoice", max_length=20),
                  "note": ArgSpec("text", "seldom: only what the owner said that no other field holds. Never the request again", max_length=MAX_TEXT)},
            normalize_fn=_as_meant, gathers="fields", preview_fn=_add_preview, run_fn=_add_run, rollback="sakura records delete ID", **{**write, "answer_fn": lambda ctx, args, output: "Noted: " + _changed_answer(ctx, args, output) + _again({"every": output["item"]["every"] or "never"}, KINDS[output["item"]["kind"]])}),
        Capability(
            id="records.log", description="Log that something was done, paid, taken or measured: \"I paid the internet bill\", \"I weigh 71 kg\".",
            args={"what": ArgSpec("str", "the record's title or number, such as Weight; not the whole sentence", required=True, max_length=MAX_TITLE), "value": ArgSpec("str", "a number that belongs to it, or the one step that is done of a checklist or a packing list. For a book the page that is reached, or +20 for twenty pages more", max_length=80),
                  "on": ArgSpec("str", "the day, when it was not today", max_length=30), "note": ArgSpec("text", "a remark", max_length=MAX_TEXT),
                  "kind": ArgSpec("str", "only when there is no such record yet: measure for a weight, symptom for a pain, reading for a book, medicine for a pill or vitamin, time for minutes worked on something, build for a project", choices=("measure", "medicine", "symptom", "habit", "routine", "benchmark", "reading", "time", "build"))},
            phrases=("i went", "i did", "i took", "today i", "paid", "finished", "gave me back", "went running", "habit"),
            normalize_fn=_plain_note, preview_fn=_log_preview, run_fn=_log_run, rollback="sakura records unlog ENTRY", **write),
    ]
