"""More from the local mail index: a thread in brief, promises, papers that came by mail, newsletters, signatures, failed deliveries,
threads that rest until a day, reply templates, notes mailed to oneself, and drafts while away.

It works on messages that were imported. Nothing is fetched and nothing is sent: a reply becomes a draft that waits in the outbox.
"""

import json
import re
import string
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .calendar import CalendarError
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .commitments import extract_commitments, find_deadline
from .contacts import city_today
from .mail import MailError, newest, newest_lines, one_mail, one_mail_lines, unread_lines
from .records import RecordError, parse_day
from .verify import VerificationResult

DECIDED = re.compile(r"\b(?:we (?:have )?(?:decided|agreed)|it is decided|let'?s go with|we(?:'| wi)ll go with|approved|confirmed|final answer)\b", re.I)
MONEY = re.compile(r"(?:(?P<sign>[$€£])\s?|(?P<code>NPR|USD|EUR|GBP|INR|Rs\.?)\s?)(?P<amount>\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)(?![\d,])", re.I)
SIGNS = {"$": "USD", "€": "EUR", "£": "GBP", "RS": "NPR", "RS.": "NPR"}
PAPERS = (("ticket", re.compile(r"\b(?:boarding pass|e-?ticket|itinerary|booking (?:reference|confirmation)|your flight|PNR)\b", re.I)),
          ("invitation", re.compile(r"\b(?:invit(?:e|es|ed|ation)|RSVP|save the date)\b", re.I)),
          ("bill", re.compile(r"\b(?:invoice|amount due|payment due|bill for|due date)\b", re.I)),
          ("receipt", re.compile(r"\b(?:receipt|payment received|order confirmation|thank you for your (?:order|purchase|payment)|paid)\b", re.I)))
BOUNCED = re.compile(r"\b(?:undeliver(?:able|ed)|delivery (?:status notification|has failed|failed|failure)|returned to sender|could not be delivered|address not found)\b", re.I)
FULL = re.compile(r"\b(?:mailbox|storage|quota|inbox)\b[^.\n]{0,60}\b(?:full|almost full|exceeded|limit)\b", re.I)
ROBOT = re.compile(r"^(?:mailer-daemon|postmaster|bounces?|no-?reply|do-?not-?reply|notifications?|newsletters?|alerts?|info|news|support)(?:[+._-].*)?$", re.I)
AUTOMATIC = re.compile(r"^\s*(?:auto(?:matic)?[- ]?(?:reply|response)?\s*:|out of (?:the )?office)", re.I)
AWAY = {"away": "Hi {name},\n\nI am away until {until} and will answer after that.", "sick": "Hi {name},\n\nI am ill and will answer when I am back, around {until}.",
        "travel": "Hi {name},\n\nI am travelling until {until} and read mail only now and then.", "busy": "Hi {name},\n\nI am working on a deadline until {until} and will answer after that."}
QUOTED = re.compile(r"^\s*>|^\s*On .{5,120} wrote:\s*$", re.I)


class Kept:
    """A few named values of this module, in `session_state`."""

    def __init__(self, db: Any):
        self.db = db

    def get(self, name: str, empty: Any) -> Any:
        row = self.db.conn.execute("SELECT value FROM session_state WHERE key = ?", (f"mail.{name}",)).fetchone()
        return json.loads(row["value"]) if row else empty

    def set(self, name: str, value: Any) -> None:
        self.db.conn.execute("DELETE FROM session_state WHERE key = ?", (f"mail.{name}",))
        if value:
            self.db.conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (f"mail.{name}", json.dumps(value, ensure_ascii=False)))
        self.db.conn.commit()


def own_text(body: str) -> str:
    """A message without what it quotes."""
    lines = []
    for line in body.splitlines():
        if re.match(r"^\s*On .{5,120} wrote:\s*$", line):
            break
        if not QUOTED.match(line):
            lines.append(line)
    return "\n".join(lines).strip()


def _day(message: dict[str, Any]) -> date:
    return datetime.fromisoformat(message["received_at"]).astimezone().date()


def _who(message: dict[str, Any]) -> str:
    return message["from_name"] or message["from_email"]


def _sentences(text: str) -> list[str]:
    return [" ".join(each.split()) for each in re.split(r"(?<=[.!?])\s+|\n+", text) if each.strip()]


def _full_thread(mail: Any, ref: str) -> list[dict[str, Any]]:
    return [mail.get(each["id"]) for each in mail.thread(ref)["messages"]]


def me(ctx: Any) -> set[str]:
    db = getattr(ctx, "db", None) or ctx.mail.db
    return set(Kept(db).get("me", []))


def thread_brief(ctx: Any, ref: str) -> dict[str, Any]:
    """Decisions, questions nobody answered in the thread, dates and the last word. Every line is a sentence from a mail."""
    messages, mine = _full_thread(ctx.mail, ref), me(ctx)
    decided, asked, dates = [], [], []
    for at, message in enumerate(messages):
        # A question is open while nobody else has written after it.
        later = any(each["from_email"] != message["from_email"] for each in messages[at + 1:])
        for sentence in _sentences(own_text(message["body"])):
            said = {"id": message["id"], "who": "you" if message["from_email"] in mine else _who(message), "day": _day(message).isoformat(), "text": sentence[:240]}
            if DECIDED.search(sentence) and "?" not in sentence:
                decided.append(said)
            if sentence.endswith("?") and not later:
                asked.append(said)
            if (found := find_deadline(sentence, _day(message))) is not None:
                dates.append({**said, "date": found[0].isoformat()})
    last = messages[-1]
    return {"subject": messages[0]["subject"], "count": len(messages), "people": list(dict.fromkeys(_who(each) for each in messages)), "decided": decided[:10], "asked": asked[:10],
            "dates": sorted(dates, key=lambda each: each["date"])[:10], "last": {"id": last["id"], "who": _who(last), "day": _day(last).isoformat(), "text": " ".join(own_text(last["body"]).split())[:400]}}


def promises(ctx: Any, days: int, today: date) -> list[dict[str, Any]]:
    """Promises in mail that are not in the list of commitments yet."""
    mine, known, found = me(ctx), {(each["task"].casefold(), each["due_date"]) for each in ctx.commitments.export_data()}, []
    for message in ctx.mail.export_data():
        if message["mailbox"] == "spam" or (today - _day(message)).days > days:
            continue
        sent = message["mailbox"] == "sent" or message["from_email"] in mine
        for each in extract_commitments(own_text(message["body"]), base=_day(message), direction="sent" if sent else "incoming", source=f"mail:{message['id']}"):
            if (each["task"].casefold(), each["due_date"]) not in known:
                found.append({**each, "mail": message["id"], "who": _who(message)})
    return found[:50]


def papers(ctx: Any, days: int, today: date, most: int = 50) -> list[dict[str, Any]]:
    """Receipts, bills, tickets and invitations, with the amount and the date they name."""
    out = []
    for message in ctx.mail.export_data():
        if message["mailbox"] != "inbox" or not 0 <= (today - _day(message)).days <= days:
            continue
        text = f"{message['subject']}\n{own_text(message['body'])}"
        kind = next((name for name, pattern in PAPERS if pattern.search(text)), None)
        if kind is None:
            continue
        # The total is what counts, wherever it stands; without one, the only amount there is.
        amounts = [(match, bool(re.search(r"(?:total|amount due|paid|grand)\D{0,20}$", text[max(0, match.start() - 40): match.start()], re.I))) for match in MONEY.finditer(text)]
        chosen = next((match for match, total in amounts if total), amounts[0][0] if len({match["amount"] for match, _ in amounts}) == 1 else None)
        code = (chosen["sign"] or chosen["code"]).upper() if chosen else ""
        due = find_deadline(text, _day(message))
        out.append({"mail": message["id"], "kind": kind, "who": _who(message), "subject": message["subject"], "day": _day(message).isoformat(),
                    "amount": chosen["amount"].replace(",", "") if chosen else None, "currency": SIGNS.get(code, code) or None, "date": due[0].isoformat() if due else None})
    return sorted(out, key=lambda each: each["day"], reverse=True)[:most]


def newsletters(ctx: Any) -> list[dict[str, Any]]:
    """Unread automatic mail by sender, the most first."""
    groups: dict[str, list[dict[str, Any]]] = {}
    counts: dict[str, int] = {}
    for message in ctx.mail.export_data():
        counts[message["from_email"]] = counts.get(message["from_email"], 0) + 1
        if message["unread"] and message["mailbox"] == "inbox" and (ROBOT.match(message["from_email"].split("@")[0]) or re.search(r"\bunsubscribe\b", message["body"], re.I)):
            groups.setdefault(message["from_email"], []).append(message)
    rows = [{"from": sender, "unread": len(items), "all": counts[sender], "never_read": len(items) == counts[sender], "last": max(items, key=lambda each: each["received_at"])["subject"],
             "ids": [each["id"] for each in items]} for sender, items in groups.items()]
    return sorted(rows, key=lambda each: (-each["unread"], each["from"]))


def trouble(ctx: Any, days: int, today: date) -> list[dict[str, Any]]:
    out = []
    for message in ctx.mail.export_data():
        if 0 <= (today - _day(message)).days <= days and message["mailbox"] != "sent":
            text = f"{message['subject']}\n{message['body'][:4000]}"
            robot = bool(ROBOT.match(message["from_email"].split("@")[0]))
            if robot and BOUNCED.search(text):
                people = [each for each in dict.fromkeys(re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", message["body"])) if not ROBOT.match(each.split("@")[0]) and each not in me(ctx)]
                out.append({"mail": message["id"], "day": _day(message).isoformat(), "what": "not delivered" + (f" to {people[0]}" if people else ""), "subject": message["subject"]})
            elif FULL.search(text) and robot:
                out.append({"mail": message["id"], "day": _day(message).isoformat(), "what": "the mailbox is nearly full, as this mail says", "subject": message["subject"]})
    return out


def signatures(ctx: Any) -> list[dict[str, Any]]:
    """What signatures say about known contacts and the contact card does not. Only proposals."""
    people = {email.lower(): contact for contact in ctx.contacts.export_data() for email in contact["emails"]}
    latest: dict[int, dict[str, Any]] = {}
    for message in sorted(ctx.mail.export_data(), key=lambda each: each["received_at"]):
        contact = people.get(message["from_email"].lower())
        if contact is None:
            continue
        lines = [line.strip() for line in own_text(message["body"]).splitlines()]
        cut = next((at for at in range(len(lines) - 1, -1, -1) if lines[at] in ("--", "-- ", "—") or lines[at].lower() == contact["name"].lower()), None)
        if cut is None or len(lines) - cut > 10:
            continue
        new: dict[str, Any] = {}
        for line in lines[cut + 1:]:
            if (phone := re.search(r"\+?\d[\d ()./-]{6,18}\d", line)) and (number := re.sub(r"[^\d+]", "", phone[0])) not in {re.sub(r"[^\d+]", "", each) for each in contact["phones"]}:
                new.setdefault("phones", phone[0].strip())
            elif match := re.fullmatch(r"([A-Z][\w /&-]{2,60})(?:,| at | \| )\s*([A-Z][\w .&-]{1,60})", line):
                new |= {key: value.strip() for key, value in (("role", match[1]), ("org", match[2])) if not contact[key]}
        if new:
            latest[contact["id"]] = {"contact": contact["id"], "name": contact["name"], "mail": message["id"], "new": new}
    return list(latest.values())


def take_signature(ctx: Any, contact_id: int) -> dict[str, Any]:
    found = next((each for each in signatures(ctx) if each["contact"] == contact_id), None)
    if found is None:
        raise MailError(f"no signature says anything new about contact {contact_id}")
    new = dict(found["new"])
    if "phones" in new:
        new["phones"] = [*ctx.contacts.get(contact_id)["phones"], new["phones"]]
    return ctx.contacts.edit(contact_id, **new)


# ---------------------------------------------------------------------------
# threads that rest


def resting(mail: Any, today: date) -> set[str]:
    """Threads to leave out: until their day, or until something new comes in."""
    kept, out = Kept(mail.db).get("rest", {}), set()
    for thread, each in kept.items():
        if each["until"] > today.isoformat():
            row = mail.db.conn.execute("SELECT 1 FROM mail_messages WHERE thread_id = ? AND id > ? AND mailbox != 'sent'", (thread, each["after"])).fetchone()
            if row is None:
                out.add(thread)
    return out


def rest(ctx: Any, ref: str, until: str | None, today: date) -> dict[str, Any]:
    messages = _full_thread(ctx.mail, ref)
    kept = Kept(ctx.mail.db)
    all_of_them = {thread: each for thread, each in kept.get("rest", {}).items() if each["until"] > today.isoformat()}
    thread = messages[0]["thread_id"]
    if until is None:
        all_of_them.pop(thread, None)
    else:
        day = parse_day(until, today)
        if day <= today:
            raise MailError("choose a day after today")
        all_of_them[thread] = {"until": day.isoformat(), "after": max(each["id"] for each in messages)}
    kept.set("rest", all_of_them)
    return {"thread": thread, "subject": messages[0]["subject"], "until": all_of_them.get(thread, {}).get("until")}


# ---------------------------------------------------------------------------
# writing


def fill(text: str, values: dict[str, str]) -> str:
    """`{name}` is replaced. What is missing is named, and nothing is made up."""
    try:
        names = {name for _, name, spec, conversion in string.Formatter().parse(text) if name is not None and not spec and not conversion}
        odd = any(name is not None and (spec or conversion or not re.fullmatch(r"\w+", name)) for _, name, spec, conversion in string.Formatter().parse(text))
    except ValueError as exc:
        raise MailError(f"the template has a loose brace: {exc}") from exc
    if odd:
        raise MailError("a template has only names in braces, such as {first_name}")
    if missing := sorted(name for name in names if not str(values.get(name, "")).strip()):
        raise MailError(f"the template needs: {', '.join(missing)}")
    return re.sub(r"\{(\w+)\}", lambda match: str(values[match[1]]), text)


def _reply(message: dict[str, Any], body: str) -> dict[str, Any]:
    subject = message["subject"] if message["subject"].lower().startswith("re:") else f"Re: {message['subject']}"
    return {"to": [message["from_email"]], "subject": subject[:490], "body": body, "in_reply_to": message["message_id"]}


def from_template(ctx: Any, title: str, values: dict[str, str], *, to: str = "", reply_to: int | None = None) -> dict[str, Any]:
    item = ctx.records.find(title)
    if item["kind"] != "template":
        raise MailError(f"#{item['id']} {item['title']} is a {item['kind']}, not a template")
    message = ctx.mail.get(reply_to) if reply_to else None
    address, name = to, ""
    if message:
        address, name = message["from_email"], message["from_name"]
    elif to and "@" not in to:
        contact = ctx.contacts.resolve(to)
        if not contact["emails"]:
            raise MailError(f"{contact['name']} has no mail address")
        address, name = contact["emails"][0], contact["name"]
    known = {"date": city_today().isoformat(), **({"name": name, "first_name": name.split()[0]} if name.split() else {}), **values}
    body, subject = fill(item["fields"]["text"], known), fill(item["fields"].get("subject", ""), known)
    if message:
        return ctx.drafts.add(**_reply(message, body))
    return ctx.drafts.add(to=[address] if address else [], subject=subject, body=body)


def away(ctx: Any, today: date) -> dict[str, Any] | None:
    kept = Kept(ctx.mail.db).get("away", None)
    return kept if kept and kept["from"] <= today.isoformat() <= kept["until"] else None


def set_away(ctx: Any, until: str | None, *, kind: str = "away", text: str = "", first: str | None = None, today: date) -> dict[str, Any] | None:
    kept = Kept(ctx.mail.db)
    if until is None:
        kept.set("away", None)
        return None
    start, end = parse_day(first, today) if first else today, parse_day(until, today)
    if end < start or (end - start).days > 366:
        raise MailError("the last day has to come after the first, within a year")
    if kind not in AWAY:
        raise MailError(f"kinds are: {', '.join(AWAY)}")
    body = text.strip() or AWAY[kind]
    fill(body, {"name": "x", "until": "x"})
    kept.set("away", {"from": start.isoformat(), "until": end.isoformat(), "text": body, "answered": []})
    return kept.get("away", None)


def away_drafts(ctx: Any, today: date) -> dict[str, Any]:
    """One draft for each person who wrote while the owner is away. Lists, robots, VIPs and running threads get none."""
    kept = away(ctx, today)
    if kept is None:
        raise MailError("you are not marked as away. To start: sakura mail away until 2027-01-05")
    mine, vip = me(ctx), {email.lower() for contact in ctx.contacts.export_data() if contact["vip"] for email in contact["emails"]}
    messages, made, left_out = ctx.mail.export_data(), [], []
    sent_threads = {each["thread_id"] for each in messages if each["mailbox"] == "sent" or each["from_email"] in mine}
    for message in messages:
        address, day = message["from_email"].lower(), _day(message).isoformat()
        if message["mailbox"] != "inbox" or not message["unread"] or not kept["from"] <= day <= kept["until"] or address in mine:
            continue
        why = ("no address" if "@" not in address else "a robot" if ROBOT.match(address.split("@")[0]) or AUTOMATIC.match(message["subject"]) else "a mailing list" if re.search(r"\bunsubscribe\b", message["body"], re.I)
               else "a VIP, answer yourself" if address in vip else "a thread you are part of" if message["thread_id"] in sent_threads else "")
        if why:
            left_out.append({"mail": message["id"], "from": address, "why": why})
        elif address not in kept["answered"]:
            name = (message["from_name"].split() or [address.split("@")[0]])[0]
            made.append(ctx.drafts.add(**_reply(message, fill(kept["text"], {"name": name, "until": kept["until"]})))["id"])
            kept["answered"].append(address)
    Kept(ctx.mail.db).set("away", kept)
    return {"drafts": made, "left_out": left_out}


PREFIX = re.compile(r"^\s*(?:(?:re|fwd?):\s*)*(todo|remind|reminder|note|event|expense|later)\s*:", re.I)


def notes_to_self(ctx: Any) -> list[dict[str, Any]]:
    """Mail from the owner's own address whose subject starts with `todo:` and the like goes to the capture inbox, once."""
    mine, kept, made = me(ctx), Kept(ctx.mail.db), []
    if not mine:
        raise MailError("say which address is yours first: sakura mail me you@example.org")
    done = set(kept.get("taken", []))
    for message in ctx.mail.export_data():
        if message["from_email"] in mine and message["message_id"] not in done and (match := PREFIX.match(message["subject"])):
            text = re.sub(r"^later:", "note:", message["subject"][match.start(1):], flags=re.I)
            made.append(ctx.captures.add(text, source=f"mail:{message['id']}"))
            done.add(message["message_id"])
    kept.set("taken", sorted(done))
    return made


# ---------------------------------------------------------------------------
# people and time


def next_meeting(ctx: Any, now: datetime) -> dict[str, Any]:
    """The next event and what is known about the contacts whose names or addresses are in it."""
    from .history import about

    ahead = sorted((each for each in ctx.calendar.read_events() if datetime.fromisoformat(each["end"]) > now), key=lambda each: each["start"])
    if not ahead:
        trip = next_trip(ctx, now)
        raise CalendarError("nothing is planned in the calendar" + (f". The next trip is {trip['title']}{' (' + trip['place'] + ')' if trip['place'] else ''}, from {trip['from']}" if trip else ""))
    event = ahead[0]
    text = " ".join(str(event.get(name) or "") for name in ("summary", "description", "location")).lower()
    people = [contact for contact in ctx.contacts.export_data()
              if any(email.lower() in text for email in contact["emails"]) or any(re.search(rf"(?<!\w){re.escape(name.lower())}(?!\w)", text) for name in (contact["name"], contact["name"].split()[0], *contact["aliases"]))]
    link = re.search(r"https://\S+", " ".join(str(event.get(name) or "") for name in ("location", "description")))
    start = datetime.fromisoformat(event["start"]).astimezone(ctx.calendar.zone(None)[0])
    return {"summary": event.get("summary", ""), "start": start.isoformat(timespec="minutes"), "location": event.get("location", ""), "link": link[0] if link else "",
            "people": [{**about(ctx, contact["name"]), "items": about(ctx, contact["name"])["items"][:5]} for contact in people[:6]]}


def next_trip(ctx: Any, now: datetime) -> dict[str, str] | None:
    """The trip that is on or comes next. It has days and no hour."""
    trips = sorted((each for each in ctx.records.list("trip") if each["fields"]["until"] >= now.astimezone().date().isoformat()), key=lambda each: each["fields"]["from"]) if ctx.records else []
    return {"title": trips[0]["title"], "place": trips[0]["fields"].get("place", ""), "from": trips[0]["fields"]["from"], "until": trips[0]["fields"]["until"]} if trips else None


def leave_by(ctx: Any, now: datetime) -> list[dict[str, Any]]:
    """When to go to events of the next two days at places whose way is known (`sakura records add place Office minutes=25`)."""
    places, out, zone = ctx.records.list("place"), [], ctx.calendar.zone(None)[0]
    for event in ctx.calendar.read_events():
        start = datetime.fromisoformat(event["start"])
        place = next((each for each in places if event.get("location") and each["title"].lower() in event["location"].lower()), None)
        if place and now < start <= now + timedelta(days=2):
            minutes = place["fields"]["minutes"] + place["fields"].get("spare", 10)
            leave = start - timedelta(minutes=minutes)
            out.append({"summary": event.get("summary", ""), "place": place["title"], "start": start.astimezone(zone).isoformat(timespec="minutes"),
                        "leave": leave.astimezone(zone).isoformat(timespec="minutes"), "minutes": minutes, "late": leave <= now})
    return sorted(out, key=lambda each: each["leave"])


def same_people(ctx: Any) -> list[dict[str, Any]]:
    """Contacts that may be one person, and cards without a way to reach somebody."""
    contacts, pairs = ctx.contacts.export_data(), []
    for at, one in enumerate(contacts):
        for other in contacts[at + 1:]:
            shared = {each.lower() for each in one["emails"]} & {each.lower() for each in other["emails"]}
            digits = {re.sub(r"\D", "", each)[-9:] for each in one["phones"]} & {re.sub(r"\D", "", each)[-9:] for each in other["phones"]}
            names = {each.lower() for each in (one["name"], *one["aliases"])} & {each.lower() for each in (other["name"], *other["aliases"])}
            if why := "the same address" if shared else "the same phone" if digits else "the same name" if names else "":
                pairs.append({"ids": [one["id"], other["id"]], "names": [one["name"], other["name"]], "why": why})
    return pairs


def merge_contacts(ctx: Any, keep: int, other: int) -> dict[str, Any]:
    """Everything the second card has and the first has not. The owner names both."""
    if keep == other:
        raise MailError("name two different contacts")
    one, two = ctx.contacts.get(keep), ctx.contacts.get(other)
    changes: dict[str, Any] = {name: list(dict.fromkeys([*one[name], *two[name]])) for name in ("emails", "phones", "tags")}
    changes["aliases"] = [each for each in dict.fromkeys([*one["aliases"], two["name"], *two["aliases"]]) if each.lower() != one["name"].lower()]
    changes |= {name: two[name] for name in ("org", "role", "how_met", "timezone", "language", "birthday", "reply_latency_hours", "cadence_weeks") if not one[name] and two[name]}
    changes["last_contacted"] = max(one["last_contacted"] or "", two["last_contacted"] or "") or None
    changes["notes"] = "\n".join(each for each in dict.fromkeys((one["notes"], two["notes"])) if each)
    changes["vip"] = one["vip"] or two["vip"]
    merged = ctx.contacts.edit(keep, **changes)
    ctx.contacts.delete(other)
    return merged


# ---------------------------------------------------------------------------
# in words


def _said(each: dict[str, Any]) -> str:
    return f"- {each['day']} {each['who']}: {each['text']}  [mail #{each['id']}]"


def brief_lines(output: dict[str, Any]) -> list[str]:
    lines = [f"{output['subject']}: {output['count']} mails, {', '.join(output['people'])}"]
    for title, name in (("Decided", "decided"), ("Not answered yet", "asked")):
        lines += [f"{title}:", *(_said(each) for each in output[name])] if output[name] else []
    lines += ["Dates:", *(f"- {each['date']}: {each['text']}  [mail #{each['id']}]" for each in output["dates"])] if output["dates"] else []
    return [*lines, "Last:", _said(output["last"])]


def paper_lines(output: dict[str, Any]) -> list[str]:
    lines = []
    for each in output["items"]:
        said = [each["kind"], f"{each['amount']} {each['currency'] or ''}".strip() if each["amount"] else "", f"for {each['date']}" if each["date"] else ""]
        lines.append(f"- {each['day']} {each['who']}: {each['subject']} ({', '.join(part for part in said if part)})  [mail #{each['mail']}]")
    return lines or ["No receipt, bill, ticket or invitation came by mail in that time."]


def meeting_lines(output: dict[str, Any]) -> list[str]:
    from .history import about_lines

    start = datetime.fromisoformat(output["start"])
    lines = [f"{output['summary']}, {start:%A %-d %B %H:%M}" + (f", {output['location']}" if output["location"] else "")]
    lines += [output["link"]] if output["link"] and output["link"] not in lines[0] else []
    for person in output["people"]:
        lines += ["", *about_lines(person)]
    return lines


def leave_lines(output: dict[str, Any]) -> list[str]:
    trip = [f"The next trip is {output['trip']['title']}, from {output['trip']['from']}."] if output.get("trip") else []
    return [f"{each['summary']} at {each['place']}, {each['start'][11:16]}: " + ("leave now" if each["late"] else f"leave by {datetime.fromisoformat(each['leave']):%A %H:%M}") + f" ({each['minutes']} min)"
            for each in output["items"]] or ["No event of the next two days is at a place whose way I know. To name one: sakura records add place Office minutes=25", *trip]


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "days", "as_of") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def post_capabilities() -> list[Capability]:
    def make(name: str, says: str, work: Any, answer: Any, args: dict[str, ArgSpec], examples: Any, phrases: tuple[str, ...]) -> Capability:
        def at(ctx: CapabilityContext, given: dict[str, Any], moment: datetime) -> dict[str, Any]:
            if None in (ctx.mail, ctx.records, ctx.contacts, ctx.calendar, ctx.commitments):
                raise CapabilityError("mail, contacts and calendar are not available here")
            try:
                return {"as_of": moment.isoformat(), **work(ctx, given, moment)}
            except (MailError, RecordError, CalendarError) as exc:
                raise CapabilityError(str(exc)) from exc

        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            same = at(ctx, given, datetime.fromisoformat(output["as_of"])) == output
            return VerificationResult(same, "read again, the same" if same else "something changed meanwhile")

        return Capability(id=name, description=says, args=args, risk=frozenset({"read"}), permission="read your local mail index, contacts and calendar",
                          idempotency="read-only; safe to retry", rollback="none needed (read-only)", run_fn=lambda ctx, given: at(ctx, given, datetime.now(timezone.utc).replace(microsecond=0)),
                          verify_fn=verify, answer_fn=lambda ctx, given, output: answer(output), timeout_s=20.0, on_shelf=True, examples=examples, phrases=phrases, log_fn=_quiet,
                          preview_fn=lambda given, ctx: {"mutates": False, "effect": "read your local mail index, contacts and calendar"})

    days = {"days": ArgSpec("int", "how many days back", min_value=1, max_value=3660)}
    return [
        make("mail.brief", "A mail thread in brief: decided, not answered, dates, last word.", lambda ctx, given, now: thread_brief(ctx, given["thread"]), brief_lines,
             {"thread": ArgSpec("str", "number of a mail in it", required=True, max_length=500)}, (("sum up mail thread 12", {"thread": "12"}),), ("mail thread",)),
        make("mail.newest", "The newest message in the inbox, with its text.", lambda ctx, given, now: newest(ctx.mail), newest_lines, {},
             (("read me the latest email", {}), ("read my latest email", {}), ("read me the newest email", {}), ("read my last email", {}), ("read me my last email", {}), ("read the last mail", {}), ("what is my latest email", {}), ("what does the latest email say", {})), ("latest email", "newest mail", "last mail")),
        make("mail.read", "One message of the inbox with its whole text, by who wrote it or what it is about. Finds read ones too.", lambda ctx, given, now: one_mail(ctx.mail, given.get("who") or "", given.get("about") or ""), one_mail_lines,
             {"who": ArgSpec("str", "who wrote it: a name or an address", max_length=200), "about": ArgSpec("str", "a word or two that are in it", max_length=200)}, (), ("mail from", "what does the mail say", "did they write")),
        make("mail.unread", "How many messages are unread, and who the newest is from.", lambda ctx, given, now: newest(ctx.mail), unread_lines, {},
             (("do I have new mail", {}), ("do I have any new mail", {}), ("do I have unread mail", {}), ("do I have any unread mail", {}), ("any new mail", {}), ("is there any new mail", {}), ("how many unread emails do I have", {}), ("do I have any emails", {}), ("check my email", {}), ("check my mail", {})), ("new mail", "unread mail")),
        make("mail.papers", "Receipts, bills, tickets and invitations that came by mail.", lambda ctx, given, now: {"items": papers(ctx, given.get("days", 30), city_today())}, paper_lines, days,
             (("which receipts came by mail", {}), ("which bills came by mail", {}), ("which tickets came by mail", {})), ("receipts", "invoices")),
        make("mail.promises", "Promises in mail that are not in the list of commitments yet.", lambda ctx, given, now: {"items": promises(ctx, given.get("days", 30), city_today())},
             lambda output: [f"- {'you' if each['direction'] == 'sent' else each['who']}: {each['task']}" + (f", by {each['due_date']}" if each["due_date"] else "") + f"  [mail #{each['mail']}]" for each in output["items"]]
             or ["No mail has a promise that is not in your list."], days, (("what was promised by mail", {}), ("what did I promise by mail", {})), ("promised by mail",)),
        make("mail.trouble", "Mail that was not delivered, and warnings about a full mailbox.", lambda ctx, given, now: {"items": trouble(ctx, given.get("days", 30), city_today())},
             lambda output: [f"- {each['day']} {each['what']}: {each['subject']}  [mail #{each['mail']}]" for each in output["items"]] or ["No failed delivery is in the mail you imported."],
             days, (("did any mail bounce", {}), ("was all my mail delivered", {})), ("bounced", "undelivered")),
        make("calendar.next", "The next event, with what is known about the people in it.", lambda ctx, given, now: next_meeting(ctx, now), meeting_lines, {},
             (("prepare my next meeting", {}), ("what is my next meeting", {}), ("when is my next meeting", {}), ("when is my next appointment", {}), ("what is my next appointment", {}), ("what is my next event", {}), ("who am I meeting next", {})),
             ("meeting", "prepare", "next appointment")),
        make("calendar.leave", "When to leave for the next events, by the known way to their place.", lambda ctx, given, now: {"items": leave_by(ctx, now), "trip": next_trip(ctx, now)}, leave_lines, {},
             (("when do I have to leave", {}), ("when should I leave", {})), ("leave", "travel time")),
    ]
