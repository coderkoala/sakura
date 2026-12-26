"""Sheets to print or hand over, made from local records, and ready checklists.

A sheet holds private things in plain text. It is shown, or written to a file that only the owner can read, and sent nowhere.
"""

from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

from .amounts import money
from .privacy import write_private_text
from .records import KINDS, RecordError, line

TEMPLATES: dict[str, tuple[str, ...]] = {
    "trip": ("passport valid six months past the return", "visa", "tickets", "insurance", "vaccines", "address of the first night", "money and cards", "offline maps",
             "adapter and chargers", "copies of the documents", "emergency numbers", "plants, pets and keys"),
    "packing": ("documents", "medicine", "phone and charger", "clothes for each day", "one warm layer", "rain jacket", "toiletries", "glasses", "adapter", "water bottle"),
    "trek": ("permits", "guide or route left with somebody", "weather checked", "insurance covers the altitude", "boots worn in", "warm layers", "water treatment",
             "first aid", "head lamp and batteries", "cash", "emergency numbers"),
    "visa": ("which visa and which office", "form", "passport and copies", "photos in the right size", "bank statement", "invitation or booking", "fee", "appointment", "receipt kept"),
    "paperwork": ("the official page kept: sakura pages save ADDRESS", "which office, and its hours", "the form, and the day it was issued", "originals", "copies", "photos in the right size", "the fee, and how it is paid",
                  "who has to come in person", "handed in, with the receipt number", "the day to fetch it"),
    "tax": ("income papers", "receipts sorted", "tax already paid", "bank interest", "deductions", "form filled in", "handed in", "receipt kept"),
    "moving": ("contract and deposit", "old place cancelled", "electricity, water, internet", "address changed at the bank", "address changed at work", "boxes labelled",
               "meters read and photographed", "keys handed over"),
    "release": ("tests pass", "changelog", "version", "migrations tried", "backup", "tag", "deploy", "checked after the deploy", "told the users"),
    "event": ("date and place", "guests", "invitations", "food and drink", "music or programme", "budget", "helpers", "clean up"),
    "client": ("contract", "contacts", "access", "goals written down", "first invoice date", "how we talk", "kick-off held"),
    "sitter": ("keys", "food and how much", "medicine and vet", "plants", "what may not be left open", "wifi", "who to call", "when we are back"),
}


def from_template(store: Any, name: str, title: str = "", today: date | None = None) -> dict[str, Any]:
    if name not in TEMPLATES:
        raise RecordError(f"there is no template {name!r}. There are: {', '.join(TEMPLATES)}")
    return store.add("packing" if name == "packing" else "checklist", title or name.capitalize(), fields={"steps": list(TEMPLATES[name])}, today=today)


def _part(title: str, rows: list[str]) -> list[str]:
    return ["", f"## {title}", "", *(f"- {row}" for row in rows)] if rows else []


def _entries(ctx: Any, kind: str, today: date, days: int) -> list[str]:
    first, rows = (today - timedelta(days=days)).isoformat(), []
    for item in ctx.records.list(kind, closed=True, today=today):
        for each in ctx.records.log_of(item["id"]):
            if each["on_date"] >= first:
                unit = f" {item['fields']['unit']}" if item["fields"].get("unit") else " of 10" if kind == "symptom" else ""
                place = f" ({item['fields']['place']})" if kind == "symptom" and item["fields"].get("place") else ""
                rows.append((each["on_date"], f"{each['on_date']}  {item['title']}{place}: " + (f"{each['value']:g}{unit}" if each["value"] is not None else KINDS[kind].done)
                             + (f", {each['note']}" if each["note"] else "")))
    return [text for _, text in sorted(rows)]


def _medicines(ctx: Any, today: date) -> list[str]:
    rows = []
    for item in ctx.records.list("medicine", today=today):
        fields = item["fields"]
        rows.append(item["title"] + (f" ({fields['generic']})" if fields.get("generic") else "") + (f", {fields['dose']:g} at a time" if "dose" in fields else "")
                    + f", every {item['every']}" + (f", for {fields['for']}" if fields.get("for") else ""))
    return rows


def emergency(ctx: Any, today: date, days: int = 0) -> list[str]:
    rows = [f"{item['title']}: {item['fields']['value']}" for item in ctx.records.list("emergency", today=today)]
    if not rows:
        raise RecordError("the card is empty. To fill it: sakura records add emergency 'Blood group' value=O+")
    return ["# In an emergency", "", *(f"- {row}" for row in rows), *_part("Medicine", _medicines(ctx, today)), "", f"As of {today}."]


def doctor(ctx: Any, today: date, days: int = 90) -> list[str]:
    symptoms, measured = _entries(ctx, "symptom", today, days), _entries(ctx, "measure", today, days)
    shots = [f"{each['last']['on_date']}  {each['title']}" for each in ctx.records.list("vaccine", closed=True, today=today) if each["last"]]
    if not (symptoms or measured or shots or _medicines(ctx, today)):
        raise RecordError(f"nothing about your health is kept from the last {days} days")
    return [f"# For the doctor, {today}", "", f"The last {days} days, in my own words and numbers.", *_part("Symptoms", symptoms), *_part("Medicine now", _medicines(ctx, today)),
            *_part("Measured", measured), *_part("Vaccines", shots), *_part("What I want to ask", ["", "", ""])]


def inventory(ctx: Any, today: date, days: int = 0) -> list[str]:
    rows, sums = [], {}
    for item in [*ctx.records.list("item", today=today), *ctx.records.list("warranty", today=today)]:
        fields = item["fields"]
        said = [f"serial {fields['serial']}" if fields.get("serial") else "", f"bought {fields['bought']}" if fields.get("bought") else "",
                money(fields["price"], fields.get("currency", "")) if "price" in fields else "", f"in {fields['place']}" if fields.get("place") else "",
                f"warranty until {item['due_on']}" if item["kind"] == "warranty" else "", f"file: {fields['file']}" if fields.get("file") else ""]
        rows.append(f"{item['title']}: " + "; ".join(each for each in said if each) if any(said) else item["title"])
        if "price" in fields:
            currency = fields.get("currency", "no currency")
            sums[currency] = sums.get(currency, 0) + fields["price"]
    if not rows:
        raise RecordError("nothing you own is listed. To add something: sakura records add item Laptop serial=X price=150000 currency=NPR")
    return [f"# What I own, {today}", "", *(f"- {row}" for row in rows), "", *(f"Together: {money(value, name)}" for name, value in sorted(sums.items()))]


def trip(ctx: Any, today: date, days: int = 30) -> list[str]:
    """What is known for the coming weeks: events with a place, stays, lists and papers that run out."""
    end = (today + timedelta(days=days)).isoformat()
    events = [f"{each['start_local'][:16].replace('T', ' ')}  {each['summary']}" + (f", {each['location']}" if each.get("location") else "")
              for each in ctx.calendar.list_events(from_date=today.isoformat(), to_date=end)]
    stays = [line(item, today) for item in ctx.records.list("stay", today=today)]
    lists = [f"{item['title']}: {step}" for kind in ("checklist", "packing") for item in ctx.records.list(kind, today=today) for step in item.get("steps_left", item["fields"]["steps"])]
    half_year = (today + timedelta(days=days + 183)).isoformat()
    papers = [f"{item['item']} runs out on {item['expires_on']}" + (": many countries want six months after the return" if item["kind"] == "passport" else "")
              for item in ctx.renewals.list() if item["expires_on"] <= (half_year if item["kind"] == "passport" else end)]
    cards = [f"{item['title']}: {item['fields']['value']}" for item in ctx.records.list("emergency", today=today)]
    return [f"# Trip, {today} to {end}", *_part("Plan", events), *_part("Stays", stays), *_part("Papers to look at", papers), *_part("Still to do", lists),
            *_part("Medicine to take along", _medicines(ctx, today)), *_part("In an emergency", cards)]


SHEETS: dict[str, tuple[Callable[..., list[str]], str, int]] = {
    "emergency": (emergency, "blood group, allergies, who to call, medicine", 0),
    "doctor": (doctor, "symptoms, medicine and measurements of the last 90 days, with room for questions", 90),
    "inventory": (inventory, "what you own, with serial numbers and prices, for the insurance", 0),
    "trip": (trip, "events, papers, lists and medicine for the next 30 days", 30),
}


def make_sheet(ctx: Any, name: str, today: date, days: int | None = None) -> str:
    work, _, usual = SHEETS[name]
    return "\n".join(work(ctx, today, usual if days is None else days)).rstrip() + "\n"


def save_sheet(text: str, path: str) -> Path:
    target = Path(path).expanduser()
    if target.exists():
        raise RecordError(f"{target} is already there. Choose another name")
    if not target.parent.is_dir():
        raise RecordError(f"there is no folder {target.parent}")
    write_private_text(target, text)
    return target
