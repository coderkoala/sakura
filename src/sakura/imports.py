"""What other programs hand out as a file comes in: a bank statement as CSV, people as vCard, events as ICS.

Without a path the newest such file in Downloads is meant. What is there already is left alone, and `undo` takes all of it back.
"""

import csv
import hashlib
import io
import quopri
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable

from .amounts import money
from .calendar import CalendarError, _base_events, _blocks, _read_block, _unescape, _unfold
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, check_sensitive_path
from .captures import CaptureError, normalize_expense_entry
from .contacts import ContactError, city_today, normalize_contact_entry
from .doing import _quiet, _recent
from .nepal import bs_to_ad
from .privacy import write_private_text
from .verify import VerificationResult

MOST_BYTES = 5_000_000
MOST = 5000
# What Outlook calls the time zones, for the ones that are likely here.
OUTLOOK = {"Nepal Standard Time": "Asia/Kathmandu", "India Standard Time": "Asia/Kolkata", "GMT Standard Time": "Europe/London", "W. Europe Standard Time": "Europe/Berlin",
           "Romance Standard Time": "Europe/Paris", "Central European Standard Time": "Europe/Warsaw", "Eastern Standard Time": "America/New_York", "Central Standard Time": "America/Chicago",
           "Mountain Standard Time": "America/Denver", "Pacific Standard Time": "America/Los_Angeles", "AUS Eastern Standard Time": "Australia/Sydney", "Singapore Standard Time": "Asia/Singapore",
           "Tokyo Standard Time": "Asia/Tokyo", "Arabian Standard Time": "Asia/Dubai", "China Standard Time": "Asia/Shanghai"}


def _file(ctx: CapabilityContext, args: dict[str, Any], ending: str) -> Path:
    if args.get("path"):
        path = Path(args["path"])
    else:
        found = _recent(ctx, {"ending": ending})["items"]
        if not found:
            raise CapabilityError(f"there is no {ending} file from the last 30 days in Downloads. Say which file it is")
        path = Path(found[0]["path"])
    check_sensitive_path(path)
    if path.is_symlink() or not path.is_file():
        raise CapabilityError(f"there is no such file: {path}")
    if path.suffix.lower() in (".xls", ".xlsx", ".ods", ".pdf"):
        raise CapabilityError(f"{path.name} is not a {ending} file. Download it as {ending.upper()}, or save it as {ending.upper()} in the office program")
    if path.stat().st_size > MOST_BYTES:
        raise CapabilityError(f"{path.name} is larger than 5 MB")
    return path


def _text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CapabilityError(f"{path.name} is not a text file")


# a bank statement

_MORE = r"(?: (?:amount|amt))?"
COLUMNS = {
    "date": r"(?:(?:txn|tran|transaction|value|posting|posted|post|booking|completed|trans) )?date(?: time)?(?: ad)?|miti|date bs",
    "out": rf"(?:debit|debits|withdrawals?|withdraw|withdrawn|paid out|money out|dr){_MORE}|amount (?:debit|withdrawn)",
    "in": rf"(?:credit|credits|deposits?|deposited|paid in|money in|cr){_MORE}|amount (?:credit|deposited)",
    "kind": r"(?:transaction |txn )?type|(?:dr|cr|debit|credit) (?:dr|cr|debit|credit)(?: indicator)?",
    "amount": r"(?:(?:transaction|txn|local) )?amount",
    "what": r"(?:transaction |txn )?(?:description|particulars?|narration|narrative|details?|remarks?|merchant(?: name)?|payee|memo)|name",
}
DATE = re.compile(r"\s*(\d{1,4})[-/. ](\d{1,2}|[A-Za-z]{3,9})[-/. ,]+(\d{1,4})\b")
MONTHS = {name: number for number, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}


def _plain_head(cell: str) -> str:
    return " ".join(re.sub(r"[^a-z]+", " ", re.sub(r"\(.*?\)|\[.*?\]", " ", cell.lower())).split())


def _columns(row: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for name, pattern in COLUMNS.items():
        for index, cell in enumerate(row):
            if re.fullmatch(pattern, _plain_head(cell)):
                found.setdefault(name, index)
    return found if "date" in found and ("out" in found or "amount" in found) else {}


def _amount(cell: str) -> tuple[Decimal, str] | None:
    """The number, below zero when it has a minus or brackets, and `dr` or `cr` when that stands behind it."""
    text = cell.strip().lower()
    side = match[1] if (match := re.search(r"\b(dr|cr)\.?$", text)) else ""
    number = re.sub(r"[^\d.,-]", "", re.sub(r"\b(dr|cr)\.?$|\b(?:npr|rs|inr)\.?", "", text)).replace(",", "")
    minus = number.startswith("-") or number.endswith("-") or bool(re.fullmatch(r"\(.*\)", text))
    try:
        value = Decimal(number.strip("-"))
    except InvalidOperation:
        return None
    return (-value if minus else value), side


def _dates(cells: list[str]) -> tuple[list[date | None], str]:
    """The days, all read the same way, and a note when they could be read in two ways."""
    parts = [match.groups() if (match := DATE.match(cell)) else None for cell in cells]

    def read(order: str) -> list[date | None] | None:
        out: list[date | None] = []
        for each in parts:
            if each is None:
                out.append(None)
                continue
            given = dict(zip(order, each))
            month = MONTHS.get(given["m"][:3].lower()) if given["m"][:1].isalpha() else int(given["m"])
            if not given["y"].isdigit() or not given["d"].isdigit() or month is None or len(given["y"]) not in (2, 4):
                return None
            year = int(given["y"]) + (2000 if len(given["y"]) == 2 else 0)
            try:
                out.append(bs_to_ad(year, month, int(given["d"])) if 2070 <= year <= 2100 else date(year, month, int(given["d"])))
            except ValueError:
                return None
        return out

    first = next((each for each in parts if each), None)
    if first is None:
        return [None] * len(cells), ""
    if len(first[0]) == 4:
        return read("ymd") or [None] * len(cells), ""
    ways = [days for order in ("dmy", "mdy") if (days := read(order)) is not None]
    if len(ways) < 2 or ways[0] == ways[1]:
        return ways[0] if ways else [None] * len(cells), ""

    def in_order(days: list[date | None]) -> bool:
        real = [each for each in days if each]
        return real == sorted(real) or real == sorted(real, reverse=True)

    if in_order(ways[1]) and not in_order(ways[0]):
        return ways[1], ""
    return ways[0], "" if in_order(ways[0]) and not in_order(ways[1]) else "the days are read as day/month/year"


def statement(text: str, currency: str = "", leave_out: str = "") -> dict[str, Any]:
    """What was spent, from a CSV of a bank."""
    lines = text.splitlines()[: MOST + 100]
    sign = max(",;\t|", key=lambda each: sum(each in line for line in lines))
    rows = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=sign))
    head, at = next(((index, found) for index, row in enumerate(rows[:60]) if (found := _columns(row))), (-1, {}))
    if not at:
        raise CapabilityError("this does not look like a bank statement: no row has a date and an amount (or debit) as headings")
    body = [row + [""] * (len(rows[head]) - len(row)) for row in rows[head + 1:] if any(cell.strip() for cell in row)]
    if len(body) > MOST:
        raise CapabilityError(f"the file has more than {MOST} rows. Import it in parts")
    spent: list[Decimal | None] = []
    if "out" in at:
        spent = [abs(got[0]) if (got := _amount(row[at["out"]])) and got[0] else None for row in body]
    else:
        amounts = [_amount(row[at["amount"]]) for row in body]
        sides = [(got[1] if got else "") or (row[at["kind"]].strip().lower() if "kind" in at else "") for got, row in zip(amounts, body)]
        if any(re.match(r"d|c|with|out", side) for side in sides):
            spent = [abs(got[0]) if got and re.match(r"d(?:r|eb)|with|out", side) else None for got, side in zip(amounts, sides)]
        elif any(got and got[0] < 0 for got in amounts):
            spent = [-got[0] if got and got[0] < 0 else None for got in amounts]
        else:
            raise CapabilityError("the file has one column of amounts and nothing says which were spent and which came in")
    days, note = _dates([row[at["date"]] for row in body])
    code = currency.upper() or next((found[0] for found in [re.findall(r"\b(NPR|INR|USD|EUR|GBP|AUD)\b", " ".join(" ".join(row) for row in rows[: head + 1]).upper())] if found), "NPR")
    without = [each.strip().casefold() for each in leave_out.split(",") if each.strip()]
    entries, unread, left = [], 0, 0
    for row, day, amount in zip(body, days, spent):
        what = " ".join(row[at["what"]].split())[:300] if "what" in at else ""
        if amount is None or amount == 0:
            continue
        if day is None or day > city_today():
            unread += 1  # a total at the end has no date
        elif any(each in what.casefold() for each in without):
            left += 1
        else:
            entries.append({"amount": format(amount, "f"), "currency": code, "note": what or "bank", "spent_on": day.isoformat(), "source": "bank"})
    return {"entries": entries, "note": note, "unread": unread, "left_out": left}


def _expenses(ctx: CapabilityContext, args: dict[str, Any], path: Path) -> dict[str, Any]:
    found = statement(_text(path), args.get("currency", ""), args.get("leave_out", ""))
    here = Counter((str(each["spent_on"])[:10], Decimal(str(each["amount"])), each["currency"]) for each in ctx.captures.export_expenses())
    new, known = [], 0
    for each in found["entries"]:
        key = (each["spent_on"], Decimal(each["amount"]), each["currency"])
        if here[key] > 0:  # noted by hand, or from an earlier import
            here[key] -= 1
            known += 1
        else:
            new.append(normalize_expense_entry(each))
    return {**found, "new": new, "known": known}


def _expenses_effect(found: dict[str, Any], path: Path) -> dict[str, Any]:
    new = found["new"]
    days = sorted(each["spent_on"] for each in new)
    notes = [found["note"], f"{found['known']} are noted already" if found["known"] else "", f"{found['left_out']} left out" if found["left_out"] else "", f"{found['unread']} rows without a day are left out" if found["unread"] else ""]
    return {
        "effect": f"note {len(new)} expense{'s' if len(new) != 1 else ''} from {path.name}, together {money(sum(Decimal(each['amount']) for each in new), new[0]['currency'])}, from {days[0]} to {days[-1]}",
        "first": [f"{each['spent_on']}: {money(Decimal(each['amount']), each['currency'])} {each['note'][:60]}" for each in new[:5]],
        **({"note": "; ".join(each for each in notes if each)} if any(notes) else {}),
    }


def _expenses_in(ctx: CapabilityContext, found: dict[str, Any]) -> list[Any]:
    try:
        made = [ctx.captures.insert_expense_normalized(each, commit=False)["id"] for each in found["new"]]
    except BaseException:
        ctx.captures.db.conn.rollback()
        raise
    ctx.captures.db.conn.commit()
    return made


# people


def _cards(text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    # In vCard 2.1 a line in quoted-printable goes on after a `=` at its end.
    joined = re.sub(r"(?im)^([^:\r\n]*QUOTED-PRINTABLE[^:\r\n]*:.*(?:=\r?\n.*)+)$", lambda match: re.sub(r"=\r?\n", "", match[1]), text)
    card: dict[str, Any] | None = None
    for line in _unfold(joined):
        head, colon, value = line.partition(":")
        name, *marks = head.split(";")
        name = name.rpartition(".")[2].strip().upper()
        if name == "BEGIN" and value.strip().upper() == "VCARD":
            card = {"phones": [], "emails": []}
        elif name == "END" and card is not None:
            out.append(card)
            card = None
        elif card is None or not colon:
            continue
        else:
            if any("QUOTED-PRINTABLE" in mark.upper() for mark in marks):
                value = quopri.decodestring(value.encode()).decode("utf-8", "replace")
            if name == "TEL":
                card["phones"].append(value.strip().removeprefix("tel:"))
            elif name == "EMAIL":
                card["emails"].append(value.strip())
            elif name in ("FN", "N", "ORG", "TITLE", "NOTE", "BDAY"):
                card.setdefault(name, value.strip())
    return out


def _person(card: dict[str, Any]) -> dict[str, Any] | None:
    """As a contact. A number or address that cannot be right is left out, and not the person."""
    family, given = ([_unescape(each).strip() for each in re.split(r"(?<!\\);", card.get("N", ""))] + ["", ""])[:2]
    org = " ".join(_unescape(each).strip() for each in re.split(r"(?<!\\);", card.get("ORG", "")) if each.strip())
    name = " ".join((_unescape(card.get("FN", "")) or f"{given} {family}").split()) or org
    if not name:
        return None
    entry: dict[str, Any] = {"name": name[:120], "org": " ".join(org.split())[:240], "role": " ".join(_unescape(card.get("TITLE", "")).split())[:240], "notes": _unescape(card.get("NOTE", ""))[:4000], "phones": [], "emails": []}
    if match := re.match(r"(?:\d{4}|--)-?(\d{2})-?(\d{2})", card.get("BDAY", "")):
        entry["birthday"] = f"{match[1]}-{match[2]}"
    try:
        normalize_contact_entry({"name": entry["name"], "birthday": entry.get("birthday")})
    except ContactError:
        entry.pop("birthday", None)
    for kind in ("phones", "emails"):
        for each in dict.fromkeys(card[kind]):
            try:
                normalize_contact_entry({"name": "x", kind: [each]})
                entry[kind].append(each)
            except ContactError:
                continue
    try:
        return normalize_contact_entry(entry)
    except ContactError:
        return None


def _digits(phone: str) -> str:
    return re.sub(r"\D", "", phone)[-9:]


def _keys(person: dict[str, Any]) -> set[str]:
    return {person["name"].casefold(), *(each.casefold() for each in person["emails"]), *(_digits(each) for each in person["phones"] if len(_digits(each)) >= 7)}


def _people(ctx: CapabilityContext, args: dict[str, Any], path: Path) -> dict[str, Any]:
    cards = _cards(_text(path))
    if not cards:
        raise CapabilityError(f"{path.name} has no vCards in it")
    if len(cards) > MOST:
        raise CapabilityError(f"the file has more than {MOST} people")
    here = {key for each in ctx.contacts.export_data() for key in _keys(each)}
    new, known, unread = [], 0, 0
    for card in cards:
        person = _person(card)
        if person is None:
            unread += 1
        elif _keys(person) & here:
            known += 1
        else:
            here |= _keys(person)
            new.append(person)
    return {"new": new, "known": known, "unread": unread}


def _people_effect(found: dict[str, Any], path: Path) -> dict[str, Any]:
    names = ", ".join(each["name"] for each in found["new"][:5])
    notes = [f"{found['known']} are there already, by name, number or address, and stay as they are" if found["known"] else "", f"{found['unread']} without a name are left out" if found["unread"] else ""]
    return {"effect": f"add {len(found['new'])} {'person' if len(found['new']) == 1 else 'people'} from {path.name}: {names}{' and others' if len(found['new']) > 5 else ''}", **({"note": "; ".join(each for each in notes if each)} if any(notes) else {})}


def _people_in(ctx: CapabilityContext, found: dict[str, Any]) -> list[Any]:
    try:
        made = [ctx.contacts.insert_normalized(each, commit=False)["id"] for each in found["new"]]
    except BaseException:
        ctx.contacts.db.conn.rollback()
        raise
    ctx.contacts.db.conn.commit()
    return made


# events


def _events(ctx: CapabilityContext, args: dict[str, Any], path: Path) -> dict[str, Any]:
    text = _text(path)
    if "BEGIN:VCALENDAR" not in text:
        raise CapabilityError(f"{path.name} is not a calendar file")
    if re.search(r"(?im)^METHOD:CANCEL\s*$", text):
        raise CapabilityError(f"{path.name} says that something is called off. Take that event out of the calendar instead")
    for theirs, ours in OUTLOOK.items():
        text = re.sub(rf'TZID="?{re.escape(theirs)}"?(?=[:;])', f"TZID={ours}", text)
    zone = ctx.calendar.zone()[0]
    base = ctx.calendar.base_events()
    seen, same = {(each["uid"], each.get("instead_of")) for each in base}, {(each["summary"], each["start"]) for each in base}
    new, blocks, known, unread = [], [], 0, 0
    for is_event, lines in _blocks(text):
        if not is_event or lines[-1].strip() != "END:VEVENT":
            continue
        try:
            event = _read_block(lines, zone)
        except (CalendarError, ValueError):
            unread += 1
            continue
        if (event["uid"], event.get("instead_of")) in seen or (event["summary"], event["start"]) in same:
            known += 1
            continue
        seen.add((event["uid"], event.get("instead_of")))
        new.append({"uid": event["uid"], "instead_of": event.get("instead_of"), "summary": event["summary"], "start": event["start"], "repeats": "repeats" in event})
        blocks.append(lines)
    if len(new) > MOST:
        raise CapabilityError(f"the file has more than {MOST} events")
    return {"new": new, "blocks": blocks, "known": known, "unread": unread}


def _events_effect(found: dict[str, Any], path: Path) -> dict[str, Any]:
    first = [f"{datetime.fromisoformat(each['start']).astimezone():%A %-d %B %Y, %H:%M}: {each['summary'][:60]}{' (repeats)' if each['repeats'] else ''}" for each in sorted(found["new"], key=lambda each: each["start"])[:5]]
    notes = [f"{found['known']} are there already" if found["known"] else "", f"{found['unread']} cannot be read and are left out" if found["unread"] else ""]
    return {"effect": f"add {len(found['new'])} event{'s' if len(found['new']) != 1 else ''} from {path.name} to the calendar", "first": first, **({"note": "; ".join(each for each in notes if each)} if any(notes) else {})}


def _events_in(ctx: CapabilityContext, found: dict[str, Any]) -> list[Any]:
    store = ctx.calendar
    text = store.raw_text() or ""
    lines = (text if text.strip() else "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//Sakura//Local Calendar 1.0//EN\nCALSCALE:GREGORIAN\nEND:VCALENDAR").replace("\r\n", "\n").rstrip("\n").split("\n")
    ends = [index for index, line in enumerate(lines) if line.strip() == "END:VCALENDAR"]
    if not ends:
        raise CapabilityError("the calendar file has no end: END:VCALENDAR is missing")
    lines[ends[-1]: ends[-1]] = [line for block in found["blocks"] for line in block]
    whole = "\r\n".join(lines) + "\r\n"
    _base_events(whole, store.zone()[0])  # a file that cannot be read afterwards is not written
    write_private_text(store.path, whole)
    return [[each["uid"], each["instead_of"]] for each in found["new"]]


def import_capabilities() -> list[Capability]:
    def make(name: str, ending: str, says: str, look: Callable[..., dict[str, Any]], effect: Callable[..., dict[str, Any]], put: Callable[..., list[Any]], there: Callable[[CapabilityContext], set[Any]],
             thing: str, phrases: tuple[str, ...], more: dict[str, ArgSpec] | None = None) -> Capability:
        def guarded(work: Callable[[], Any]) -> Any:
            try:
                return work()
            except (CalendarError, ContactError, CaptureError, csv.Error, OSError) as exc:
                raise CapabilityError(str(exc)) from exc

        def found(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[dict[str, Any], Path]:
            path = _file(ctx, args, ending)
            got = look(ctx, args, path)
            if not got["new"]:
                raise CapabilityError(f"{path.name} has nothing new" + (f": {got['known']} {thing} are there already" if got["known"] else ""))
            return got, path

        def run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
            got, path = found(ctx, args)
            more = {}
            if ending == "ics":
                more = {"_undo": [{"kind": "file_restore", "path": str(ctx.calendar.path), "content": ctx.calendar.raw_text()}]}
            made = put(ctx, got)
            return {"file": str(path), "added": len(made), "known": got["known"], "ids": made, **more, "_undo_summary": f"import {len(made)} {thing} from {path.name}"}

        def check(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            kept = there(ctx)
            missing = sum((tuple(each) if isinstance(each, list) else each) not in kept for each in output["ids"])
            return VerificationResult(not missing, f"all {output['added']} are there" if not missing else f"{missing} are not there")

        def binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
            try:
                path = _file(ctx, args, ending)
                return f"{path}:{hashlib.sha256(path.read_bytes()).hexdigest()}"
            except (CapabilityError, OSError):
                return "none"

        return Capability(
            id=name, description=says, args={"path": ArgSpec("str", f"the file; without it the newest .{ending} in Downloads", max_length=4096), **(more or {})}, risk=frozenset({"modify"}),
            permission="read one file, and add to what you keep in Sakura", idempotency="what is there already is not added again", rollback="sakura undo",
            preview_fn=lambda args, ctx: guarded(lambda: {"mutates": True, **(lambda pair: effect(*pair))(found(ctx, args))}), run_fn=lambda ctx, args: guarded(lambda: run(ctx, args)), verify_fn=check, binding_fn=binding,
            answer_fn=lambda ctx, args, output: f"{output['added']} {thing} came in from {Path(output['file']).name}." + (f" {output['known']} were there already." if output["known"] else ""),
            log_fn=_quiet, timeout_s=60.0, on_shelf=True, model_local_only=True, phrases=phrases)

    return [
        make("money.import", "csv", "Import a bank or card statement (CSV): what was spent becomes expenses. For \"import my bank statement\".", _expenses, _expenses_effect, _expenses_in,
             lambda ctx: {each["id"] for each in ctx.captures.export_expenses()}, "expenses", ("bank statement", "import expenses", "card statement", "import my statement"),
             {"currency": ArgSpec("str", "three letters, when the file does not say", pattern=r"[A-Za-z]{3}"), "leave_out": ArgSpec("str", "leave out rows with one of these words, with commas between: transfer, loan", max_length=200)}),
        make("contacts.import", "vcf", "Import people from a contacts file (vCard, .vcf), as a phone or Google exports them.", _people, _people_effect, _people_in,
             lambda ctx: {each["id"] for each in ctx.contacts.export_data()}, "people", ("import contacts", "contacts file", "vcard", "contacts from my phone")),
        make("calendar.import", "ics", "Import events from a calendar file (.ics): an invitation, a timetable, or a calendar that Google or Outlook exported.", _events, _events_effect, _events_in,
             lambda ctx: {(each["uid"], each.get("instead_of")) for each in ctx.calendar.base_events()}, "events", ("import calendar", "calendar file", "invitation", "ics file")),
    ]
