"""Trips, coming back, a year for the tax office, and invoices. All of it is put together from what is kept; nothing is fetched."""

import re
from difflib import SequenceMatcher
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from .amounts import money
from .calendar import CalendarError
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import ContactError, city_today
from .feeds import FeedError, convert, kept
from .mail import MailError
from .money import CENT, _amount, _expenses
from .nepal import bs_to_ad
from .post import Kept, papers
from .records import RecordError, parse_day, when
from .verify import VerificationResult


def _day_of(stamp: str) -> str:
    return datetime.fromisoformat(stamp).astimezone().date().isoformat()


def _sums(rows: list[dict[str, Any]]) -> dict[str, str]:
    sums: dict[str, Decimal] = {}
    for each in rows:
        sums[each["currency"]] = sums.get(each["currency"], Decimal(0)) + each["amount"]
    return {name: str(value.quantize(CENT)) for name, value in sorted(sums.items())}


# ---------------------------------------------------------------------------
# trips


def pick_trip(ctx: Any, name: str | None, today: date) -> dict[str, Any]:
    """The named one, else the one that is on, the next, or the last."""
    if name:
        said = set(re.findall(r"\w+", name.lower()))
        known = [each for each in ctx.records.list("trip", today=today) if said and said <= set(re.findall(r"\w+", f"{each['title']} {each['fields'].get('place', '')}".lower()))]
        if len(known) == 1:  # and not the hotel in Pokhara that somebody paid
            return known[0]
        near = [each for each in ctx.records.list("trip", today=today) for place in {each["title"], each["fields"].get("place", "")} if place and SequenceMatcher(None, name.lower(), place.lower()).ratio() >= 0.75]  # heard as "Pakhara"
        if near and len({each["id"] for each in near}) == 1:
            return near[0]
        trip = ctx.records.find(name)
        if trip["kind"] != "trip":
            raise RecordError(f"#{trip['id']} {trip['title']} is a {trip['kind']}, not a trip")
        return trip
    trips = sorted(ctx.records.list("trip", today=today), key=lambda each: each["fields"]["from"])
    if not trips:
        raise RecordError("no trip is written down. To add one: sakura records add trip Pokhara from=2027-01-10 until=2027-01-14")
    return next((each for each in trips if each["fields"]["until"] >= today.isoformat()), trips[-1])


def _around(ctx: Any, trip: dict[str, Any], names: set[str], first: str, last: str, today: date) -> dict[str, Any]:
    """What else belongs to a trip although nobody put it there: reminders that speak of it, birthdays on the way, and money between those who go."""
    speaks = lambda text: bool((names - {"with", "trip", "from", "days", "weekend"}) & set(re.findall(r"\w+", text.lower())))  # noqa: E731
    reminders = [{"what": each["payload"]["message"], "at": each["due_at"]} for each in (ctx.app.jobs.list("scheduled", limit=500) if ctx.app is not None else [])
                 if each["kind"] == "reminder" and speaks(each["payload"].get("message", "")) and _day_of(each["due_at"]) <= last]
    birthdays = []
    for each in ctx.contacts.export_data() if ctx.contacts else []:
        for year in {first[:4], last[:4]} if each.get("birthday") else ():
            if first <= (day := f"{year}-{each['birthday']}") <= last:
                birthdays.append({"who": each["name"], "day": day, "note": next((line.strip()[:80] for line in (each.get("notes") or "").split("\n") if re.search(r"\b(?:likes?|loves?|collects?|into)\b", line, re.I)), "")})
    owed = [{"who": each["fields"]["who"], "to_me": each["fields"]["direction"] == "to me", "amount": str(each["open_amount"]), "currency": each["fields"].get("currency", "NPR")} for each in ctx.records.list("owed", today=today)
            if each.get("open_amount", 0) > 0 and speaks(f"{each['title']} {each['fields'].get('note', '')}")]
    return {"reminders": sorted(reminders, key=lambda each: each["at"]), "birthdays": sorted(birthdays, key=lambda each: each["day"]), "owed": owed}


def packet(ctx: Any, name: str | None, today: date) -> dict[str, Any]:
    """Everything that is known about one trip."""
    trip = pick_trip(ctx, name, today)
    first, last = trip["fields"]["from"], trip["fields"]["until"]
    if last < first:
        raise RecordError(f"the trip {trip['title']} ends before it starts")
    zone = ctx.calendar.zone(None)[0]
    events = []
    for each in ctx.calendar.read_events():
        start = datetime.fromisoformat(each["start"]).astimezone(zone)
        if first <= start.date().isoformat() <= last:
            events.append({"at": start.isoformat(timespec="minutes"), "what": each.get("summary", ""), "where": each.get("location", "")})
    names = {word for part in (trip["title"], trip["fields"].get("place", ""), trip["fields"].get("country", "")) for word in re.findall(r"\w{4,}", part.lower())}
    mails = [each for each in papers(ctx, 400, today, 10_000) if each["kind"] == "ticket"
             and (first <= (each["date"] or "") <= last or names & set(re.findall(r"\w+", ctx.mail.get(each["mail"])["subject"].lower() + " " + ctx.mail.get(each["mail"])["body"].lower())))]
    lists = [{"id": each["id"], "title": each["title"], "left": each["steps_left"]} for each in [*ctx.records.list("packing", today=today), *ctx.records.list("checklist", today=today)]
             if names & set(re.findall(r"\w+", each["title"].lower()))]
    spent = [each for each in _expenses(ctx) if first <= each["spent_on"] <= last]
    sums, total = _sums(spent), None
    if (rates := kept(ctx.records.db, "rates")) and len(sums) > 1:
        try:
            total = round(sum(convert(rates["data"], float(value), code, "NPR")["result"] if float(value) else 0 for code, value in sums.items()), 2)
        except FeedError:
            total = None
    ends = [{"title": each["item"], "ends": each["expires_on"]} for each in ctx.renewals.export_data()
            if each["kind"] in ("passport", "visa", "insurance") and each["expires_on"] <= (date.fromisoformat(last) + timedelta(days=183 if each["kind"] == "passport" else 0)).isoformat()] if ctx.renewals else []
    return {"id": trip["id"], "title": trip["title"], "from": first, "until": last, "place": trip["fields"].get("place", ""), "country": trip["fields"].get("country", ""),
            "days_left": (date.fromisoformat(first) - today).days, "events": sorted(events, key=lambda each: each["at"]), "tickets": mails, "lists": lists, "spent": sums, "spent_npr": total,
            "rates_of": rates["data"]["date"] if total is not None and rates else None, "papers": ends, **_around(ctx, trip, names, first, last, today)}


NEPAL_NUMBERS = "Police 100, tourist police 1144, ambulance 102, fire 101"


def trip_sheet(ctx: Any, name: str | None, today: date) -> str:
    """One page for the pocket or for somebody at home. What Sakura does not know is left as a line to fill in."""
    trip = packet(ctx, name, today)
    where = ", ".join(each for each in (trip["place"], trip["country"]) if each)
    people = [each for each in ctx.contacts.export_data() if "emergency" in {tag.lower() for tag in each["tags"]}] if ctx.contacts else []
    at_home = trip["country"].lower() in ("", "nepal")
    lines = [f"# {trip['title']}", "", f"{trip['from']} to {trip['until']}" + (f", {where}" if where else ""), "", "## Days", ""]
    lines += [f"- {datetime.fromisoformat(each['at']):%a %-d %b %H:%M}  {each['what']}" + (f", {each['where']}" if each["where"] else "") for each in trip["events"]] or ["- (nothing is in the calendar)"]
    lines += ["", "## If something happens", "", *(f"- {each['name']}: {', '.join(each['phones']) or 'no number is kept'}" for each in people)]
    lines += [] if people else ["- Somebody at home: ____________  (a contact with the tag emergency goes here)"]
    lines += [f"- {NEPAL_NUMBERS if at_home else 'Emergency number there: ____________'}", *([] if at_home else ["- Embassy: ____________"]), "- Hospital near by: ____________", "- Insurance, number and phone: ____________"]
    if any(word in f"{trip['title']} {' '.join(each['title'] for each in trip['lists'])}".lower() for word in ("trek", "hike", "camp", "circuit", "pass")):
        lines += ["- Permits, with numbers: ____________", "- Guide, and the day to raise the alarm: ____________"]
    for each in trip["lists"]:
        lines += ["", f"## {each['title']}", "", *([f"- [ ] {step}" for step in each["left"]] or ["All done."])]
    return "\n".join(lines) + "\n"


def been(ctx: Any, today: date) -> list[dict[str, Any]]:
    """Trips and stays in other countries, newest first."""
    out = []
    for each in ctx.records.list("trip", closed=True, today=today):
        if each["fields"]["from"] <= today.isoformat():
            out.append({"title": each["title"], "from": each["fields"]["from"], "until": min(each["fields"]["until"], today.isoformat()), "country": each["fields"].get("country", "")})
    for each in ctx.records.list("stay", closed=True, today=today):
        out.append({"title": each["title"], "from": each["fields"]["arrived"], "until": each["fields"].get("left") or today.isoformat(), "country": each["fields"]["country"]})
    return sorted(out, key=lambda each: each["from"], reverse=True)


def missed(ctx: Any, since: str | None, today: date) -> dict[str, Any]:
    """What came and what fell due while the owner was away. Without a day: since the last trip or the time marked as away began."""
    if since:
        first = parse_day(since, today)
    else:
        away = Kept(ctx.records.db).get("away", None)
        starts = [each["from"] for each in been(ctx, today)[:1]] + ([away["from"]] if away else [])
        if not starts:
            raise RecordError("say since when, such as 2026-12-20")
        first = date.fromisoformat(max(starts))
    if first > today:
        raise RecordError("that day has not come yet")
    begin = first.isoformat()
    triage = ctx.mail.triage(limit=200, today=today)
    mails = [each for each in triage["groups"]["needs-you"] if _day_of(each["received_at"]) >= begin]
    late = [each for each in ctx.records.list(today=today) if each["next_due"] and begin <= each["next_due"] <= today.isoformat()]
    owed = [each for each in ctx.commitments.export_data() if each["status"] == "open" and each["due_date"] and begin <= each["due_date"] <= today.isoformat()]
    told = [": ".join(each for each in (row["title"], " ".join(row["body"].split())) if each) for row in ctx.records.db.conn.execute("SELECT title, body FROM notifications WHERE ts >= ? ORDER BY ts DESC", (begin,)).fetchall()]
    failed = ctx.records.db.conn.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('failed', 'verification_failed') AND updated_at >= ?", (begin,)).fetchone()[0]
    return {"since": begin, "mails": [{"id": each["id"], "from": each["from"], "subject": each["subject"]} for each in mails[:15]], "mails_all": len(mails),
            "due": [f"{each['title']} ({each['kind']}), {each['next_due']}" for each in late[:20]], "promised": [f"{each['task']}, {each['due_date']}" for each in owed[:20]],
            "told": [str(each)[:200] for each in told[:15]], "told_all": len(told), "failed_jobs": failed}


# ---------------------------------------------------------------------------
# the year and invoices


def tax_year(name: str | None, today: date) -> tuple[str, date, date]:
    """Nepal's year from 1 Shrawan to the last of Ashadh, as `2082/83`, or a plain year such as `2026`."""
    text = (name or "").strip()
    if re.fullmatch(r"20\d\d", text) and int(text) <= today.year:  # a Bikram Sambat year of today is higher than that
        return text, date(int(text), 1, 1), date(int(text), 12, 31)
    if match := re.fullmatch(r"(20\d\d)(?:/(\d\d))?", text):
        year = int(match[1])
        if match[2] and int(match[2]) != (year + 1) % 100:
            raise RecordError(f"{text} is not a year. The next after {year} is {(year + 1) % 100:02d}")
    elif text:
        raise RecordError("say a year such as 2082/83 or 2026")
    else:
        year = next(each for each in range(today.year + 57, today.year + 54, -1) if bs_to_ad(each, 4, 1) <= today)
    try:
        first, after = bs_to_ad(year, 4, 1), bs_to_ad(year + 1, 4, 1)
    except ValueError as exc:
        raise RecordError(str(exc)) from exc
    return f"{year}/{(year + 1) % 100:02d}", first, after - timedelta(days=1)


def year_sums(ctx: Any, name: str | None, today: date) -> dict[str, Any]:
    """Spending by budget, paid invoices, and which mails hold a receipt. No tax is worked out."""
    label, first, last = tax_year(name, today)
    inside = [each for each in _expenses(ctx) if first.isoformat() <= each["spent_on"] <= last.isoformat()]
    groups = [(each["title"], set(re.findall(r"\w+", str(each["fields"].get("words") or each["title"]).lower()))) for each in ctx.records.list("budget", closed=True, today=today)]
    sorted_rows: dict[str, list[dict[str, Any]]] = {}
    for each in inside:
        said = set(re.findall(r"\w+", each["note"].lower()))
        sorted_rows.setdefault(next((title for title, words in groups if words & said), "other"), []).append(each)
    income = []
    for each in ctx.records.list("invoice", closed=True, today=today):
        for entry in ctx.records.log_of(each["id"]):
            if entry["value"] and first.isoformat() <= entry["on_date"] <= last.isoformat():
                income.append({"currency": each["fields"].get("currency", "NPR"), "amount": _amount(entry["value"])})
    reach = (today - first).days
    receipts = [{key: each[key] for key in ("mail", "day", "who", "amount", "currency")} for each in (papers(ctx, reach, today, 100_000) if reach >= 0 else []) if each["kind"] in ("receipt", "bill") and each["day"] <= last.isoformat()]
    return {"year": label, "from": first.isoformat(), "to": last.isoformat(), "count": len(inside), "groups": {title: _sums(rows) for title, rows in sorted(sorted_rows.items())},
            "all": _sums(inside), "income": _sums(income), "receipts": receipts}


def invoices(ctx: Any, today: date) -> list[dict[str, Any]]:
    """What is not paid yet, the oldest first."""
    rows = [{"id": each["id"], "title": each["title"], "client": each["fields"]["client"], "open": str(_amount(each["open_amount"])), "currency": each["fields"].get("currency", "NPR"), "due": each["next_due"],
             "late": max(0, -each["days_left"])} for each in ctx.records.list("invoice", today=today) if each["open_amount"] > 0]
    return sorted(rows, key=lambda each: each["due"])


def remind_client(ctx: Any, which: str, today: date) -> dict[str, Any]:
    """A draft that asks for the money. It waits in the outbox."""
    item = ctx.records.find(which)
    row = next((each for each in invoices(ctx, today) if each["id"] == item["id"]), None)
    if row is None:
        raise RecordError(f"#{item['id']} {item['title']} is no open invoice")
    try:
        contact = ctx.contacts.resolve(row["client"])
    except ContactError:
        contact = {"name": row["client"], "emails": []}
    late = f"was due on {row['due']}" if row["late"] else f"is due on {row['due']}"
    body = f"Hi {contact['name'].split()[0]},\n\ninvoice {row['title']} over {money(_amount(row['open']), row['currency'])} {late}. Could you tell me when I can expect the payment?\n\nThank you"
    return ctx.drafts.add(to=contact["emails"][:1], subject=f"Invoice {row['title']}", body=body)


# ---------------------------------------------------------------------------
# in words


def packet_lines(output: dict[str, Any]) -> list[str]:
    where = ", ".join(each for each in (output["place"], output["country"]) if each)
    day = lambda text: f"{date.fromisoformat(text):%A %-d %B}"  # noqa: E731
    lines = [f"{output['title']}, {day(output['from'])} to {day(output['until'])} {output['until'][:4]}" + (f", {where}" if where and where.lower() not in output["title"].lower() else "") + (f", {when(output['days_left'])}" if output["days_left"] >= 0 else "")]
    lines += [f"- {each['title']} ends {each['ends']}, too early for this trip" for each in output["papers"]]
    lines += [f"{datetime.fromisoformat(each['at']):%a %-d %b %H:%M}  {each['what']}" + (f", {each['where']}" if each["where"] else "") for each in output["events"]]
    lines += [f"- ticket: {each['subject']}  [mail #{each['mail']}]" for each in output["tickets"]]
    lines += [f"- {each['title']}: " + (f"{len(each['left'])} left: {', '.join(re.sub(r'^[0-9]+[.] ', '', step) for step in each['left'][:6])}" if each["left"] else "all done") for each in output["lists"]]
    lines += [f"- {datetime.fromisoformat(each['at']).astimezone():%A %-d %B, %H:%M}, I remind you: {each['what']}" for each in output["reminders"]]
    lines += [f"- {day(each['day'])} is the birthday of {each['who']}, while you are there" + (f" ({each['note'].rstrip('.')})" if each["note"] else "") for each in output["birthdays"]]
    lines += [f"- {each['who']} owes you" + f" {money(_amount(each['amount']), each['currency'])}" if each["to_me"] else f"- you owe {each['who']} {money(_amount(each['amount']), each['currency'])}" for each in output["owed"]]
    if output["days_left"] > 0 and not output["lists"]:
        lines.append(f"- there is no packing list yet. Say: make a packing list for {output['place'] or output['title']}")
    if output["spent"]:
        lines.append("Spent: " + ", ".join(money(_amount(value), code) for code, value in output["spent"].items())
                     + (f", together about {output['spent_npr']:,.0f} NPR at the rates of {output['rates_of']}" if output["spent_npr"] is not None else ""))
    return lines


def been_lines(output: dict[str, Any]) -> list[str]:
    return [f"- {each['from']} to {each['until']}  {each['title']}" + (f" ({each['country']})" if each["country"] and each["country"] != each["title"] else "") for each in output["items"]] or ["No trip is written down."]


def missed_lines(output: dict[str, Any]) -> list[str]:
    lines = [f"Since {output['since']}:"]
    lines += [f"{output['mails_all']} mails want something from you:", *(f"- {each['from']}: {each['subject']}  [mail #{each['id']}]" for each in output["mails"])] if output["mails"] else []
    for title, name in (("Fell due", "due"), ("You promised", "promised")):
        lines += [f"{title}:", *(f"- {each}" for each in output[name])] if output[name] else []
    lines += [f"{output['told_all']} notifications, the last ones:", *(f"- {each}" for each in output["told"][:5])] if output["told"] else []
    lines += [f"{output['failed_jobs']} jobs failed: sakura jobs list"] if output["failed_jobs"] else []
    return lines if len(lines) > 1 else [f"Nothing waited for you since {output['since']}."]


def year_lines(output: dict[str, Any]) -> list[str]:
    def said(sums: dict[str, str]) -> str:
        return ", ".join(money(_amount(value), code) for code, value in sums.items()) or "nothing"
    lines = [f"{output['year']}, {output['from']} to {output['to']}: {output['count']} expenses, {said(output['all'])}. Invoices paid: {said(output['income'])}."]
    lines += [f"- {title}: {said(sums)}" for title, sums in output["groups"].items()]
    lines += [f"{len(output['receipts'])} mails with a receipt or bill:", *(f"- {each['day']} {each['who']}" + (f", {each['amount']} {each['currency'] or ''}".rstrip() if each["amount"] else "") + f"  [mail #{each['mail']}]"
                                                                           for each in output["receipts"][:20]), *([f"- and {len(output['receipts']) - 20} more"] if len(output["receipts"]) > 20 else [])] if output["receipts"] else []
    return [*lines, "These are sums of what you wrote down. No tax is worked out."]


def invoice_lines(output: dict[str, Any]) -> list[str]:
    return [f"- #{each['id']} {each['title']}, {each['client']}: {money(_amount(each['open']), each['currency'])}, " + (f"{each['late']} days late" if each["late"] else f"due {each['due']}") for each in output["items"]] \
        or ["No invoice is open. To add one: sakura records add invoice 2026-14 client=Priya amount=50000 --due +30d"]


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "year", "since") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def journey_capabilities() -> list[Capability]:
    def make(name: str, says: str, work: Any, answer: Any, args: dict[str, ArgSpec], examples: Any, phrases: tuple[str, ...]) -> Capability:
        def run(ctx: CapabilityContext, given: dict[str, Any]) -> dict[str, Any]:
            if None in (ctx.records, ctx.mail, ctx.captures, ctx.calendar, ctx.commitments):
                raise CapabilityError("your local records are not available here")
            try:
                return work(ctx, given, city_today())
            except (RecordError, MailError, CalendarError) as exc:
                raise CapabilityError(str(exc)) from exc

        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            same = run(ctx, given) == output
            return VerificationResult(same, "read again, the same" if same else "something changed meanwhile")

        return Capability(id=name, description=says, args=args, risk=frozenset({"read"}), permission="read your trips, mail index, calendar, expenses and records", idempotency="read-only; safe to retry",
                          rollback="none needed (read-only)", run_fn=run, verify_fn=verify, answer_fn=lambda ctx, given, output: answer(output), timeout_s=20.0, on_shelf=True, examples=examples, phrases=phrases,
                          log_fn=_quiet, preview_fn=lambda given, ctx: {"mutates": False, "effect": "read your trips, mail index, calendar, expenses and records"})

    return [
        make("history.trip", "One trip: dates, events, tickets, packing, papers that end too early, reminders, birthdays on the way, debts, spending.", lambda ctx, given, today: packet(ctx, given.get("trip"), today), packet_lines,
             {"trip": ArgSpec("str", "which trip, else the next one", max_length=200)}, (("show my next trip", {}), ("prepare my trip", {}), ("what did my trip cost", {})), ("trip", "itinerary", "journey", "holiday", "leave for")),
        make("history.trips", "Where the user has been: trips and stays abroad with their dates.", lambda ctx, given, today: {"items": been(ctx, today)}, been_lines, {},
             (("where have I been", {}), ("list my trips", {})), ("travelled",)),
        make("brief.missed", "What came in and fell due while the user was away.", lambda ctx, given, today: missed(ctx, given.get("since"), today), missed_lines,
             {"since": ArgSpec("str", "since which day, else the start of the last trip", max_length=30)}, (("what did I miss", {}), ("what happened while I was away", {})), ("while away",)),
        make("money.year", "A tax year in sums: spending by budget, paid invoices, receipts in mail.", lambda ctx, given, today: year_sums(ctx, given.get("year"), today), year_lines,
             {"year": ArgSpec("str", "such as 2082/83 or 2026, else the current year of Nepal", max_length=7)},
             (("sum up my tax year", {}), ("how much did I spend this fiscal year", {})), ("tax", "fiscal year")),
        make("money.invoices", "Invoices that are not paid yet, and how late they are.", lambda ctx, given, today: {"items": invoices(ctx, today)}, invoice_lines, {},
             (("which invoices are unpaid", {}), ("which invoices are late", {}), ("open invoices", {})), ("invoice", "unpaid")),
    ]


def sick(app: Any, until: str | None, today: date, now: datetime | None = None) -> dict[str, Any]:
    """Ill: away replies as drafts, nothing pops up for the rest of the day, and what the calendar still has."""
    from .focus import be_quiet
    from .post import set_away

    zone, moment = app.calendar.zone(None)[0], now or datetime.now(timezone.utc)
    away = set_away(app, until or today.isoformat(), kind="sick", today=today)
    midnight = datetime.combine(moment.astimezone(zone).date() + timedelta(days=1), datetime.min.time(), tzinfo=zone)
    be_quiet(app.db, max(1, int((midnight - moment).total_seconds() // 60)), moment)
    last = away["until"] if away else today.isoformat()
    events = [{"at": datetime.fromisoformat(each["start"]).astimezone(zone).isoformat(timespec="minutes"), "what": each.get("summary", "")} for each in app.calendar.read_events()
              if datetime.fromisoformat(each["end"]) > moment and datetime.fromisoformat(each["start"]).astimezone(zone).date().isoformat() <= last]
    return {"until": last, "events": sorted(events, key=lambda each: each["at"])}


def well(app: Any, today: date) -> None:
    from .focus import State
    from .post import set_away

    set_away(app, None, today=today)
    State(app.db).set("quiet", None)
