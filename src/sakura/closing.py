"""Time for a task before a day, a drafted journal page, birthdays, the month in money, what went out where."""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from .amounts import money
from .focus import gaps
from .history import one_day
from .money import _amount, _expenses, unusual
from .onpages import dearer
from .records import RecordError, when

# ---------------------------------------------------------------------------
# time for a task


def slots(ctx: Any, minutes: int, by: date, today: date, now: datetime | None = None, most: int = 3) -> list[dict[str, str]]:
    """The first free time of each day until then, within working hours. Saturday is the day off."""
    if not 5 <= minutes <= 480:
        raise RecordError("give 5 to 480 minutes")
    if by < today:
        raise RecordError(f"{by} is over")
    out = []
    for number in range(min((by - today).days, 60) + 1):
        day = today + timedelta(days=number)
        if day.weekday() == 5:
            continue
        for first, last in gaps(ctx, day, now):
            start = first + timedelta(minutes=-(first.hour * 60 + first.minute) % 15)  # on a quarter of an hour
            if last - start >= timedelta(minutes=minutes):
                out.append({"start": start.isoformat(timespec="minutes"), "end": (start + timedelta(minutes=minutes)).isoformat(timespec="minutes")})
                break
        if len(out) == most:
            break
    return out


# ---------------------------------------------------------------------------
# a page for the journal


def journal_page(ctx: Any, day: date) -> str:
    """What the day left behind, as a draft. It is written down only when the owner says so."""
    items = [{**each, "kind": each["ref"].partition(" #")[0]} for each in one_day(ctx, day)["items"]]
    items = [each for each in items if each["kind"] not in ("journal", "mail", "draft")]
    parts = (("Was at", [each for each in items if each["kind"] == "event"]), ("Finished", [each for each in items if each["done"] and each["kind"] != "event"]),
             ("Spent", [each for each in items if each["kind"] == "expense"]), ("Also", [each for each in items if not each["done"] and each["kind"] not in ("event", "expense")]))
    return "\n".join(f"{name}: {'; '.join(dict.fromkeys(each['text'] for each in found[:12]))}." for name, found in parts if found)


# ---------------------------------------------------------------------------
# birthdays


def birthdays(ctx: Any, today: date, days: int = 30) -> list[dict[str, Any]]:
    out = []
    for each in ctx.contacts.export_data() if ctx.contacts else []:
        if not each["birthday"]:
            continue
        month, day = (int(part) for part in each["birthday"].split("-"))
        for year in (today.year, today.year + 1):
            try:
                on = date(year, month, day)
            except ValueError:
                on = date(year, 2, 28)
            if on >= today:
                break
        if (on - today).days <= days:
            out.append({"id": each["id"], "name": each["name"], "day": on.isoformat(), "emails": each["emails"]})
    return sorted(out, key=lambda each: each["day"])


def birthday_letter(app: Any, name: str) -> dict[str, Any]:
    """A few words in the outbox, to be made warmer by hand."""
    contact = app.contacts.resolve(name)
    first = contact["name"].split()[0]
    return app.drafts.add(to=contact["emails"][:1], subject=f"Happy birthday, {first}", body=f"Dear {first},\n\nhappy birthday! I hope you have a lovely day, and a good year ahead.\n\n")


# ---------------------------------------------------------------------------
# the month in money


def month_review(ctx: Any, month: str | None, today: date) -> dict[str, Any]:
    """Spending by its words next to the month before, what costs more now, what is unusual, and what each subscription costs in a year."""
    try:
        first = date.fromisoformat(f"{month}-01") if month else (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    except ValueError as exc:
        raise RecordError("give the month as 2026-12") from exc
    last, before = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1), (first - timedelta(days=1)).replace(day=1)
    # A month that still runs is compared with the same days of the month before.
    until = min(last, today) if first <= today else last
    before_until = min(before + (until - first), first - timedelta(days=1)) if until < last else first - timedelta(days=1)
    sums: dict[str, dict[str, Any]] = {}
    whole: dict[str, Decimal] = {}  # all of the month before
    for each in _expenses(ctx):
        if before.isoformat() <= each["spent_on"] < first.isoformat():
            whole[each["currency"]] = whole.get(each["currency"], Decimal(0)) + _amount(each["amount"])
        side = "now" if first.isoformat() <= each["spent_on"] <= until.isoformat() else "before" if before.isoformat() <= each["spent_on"] <= before_until.isoformat() else None
        if side:
            row = sums.setdefault(each["currency"], {"now": Decimal(0), "before": Decimal(0), "notes": {}})
            row[side] += _amount(each["amount"])
            note = row["notes"].setdefault(" ".join(each["note"].lower().split()) or "no words", {"now": Decimal(0), "before": Decimal(0)})
            note[side] += _amount(each["amount"])
    out = {code: {"now": str(row["now"]), "before": str(row["before"]),
                  "changes": [{"what": name, "now": str(each["now"]), "before": str(each["before"])} for name, each in sorted(row["notes"].items(), key=lambda pair: -abs(pair[1]["now"] - pair[1]["before"])) if each["now"] != each["before"]][:5]}
           for code, row in sorted(sums.items())}
    times = {"w": 52, "m": 12, "y": 1, "d": 365}
    held = []
    for item in ctx.records.list("subscription", today=today):
        amount, every = item["fields"].get("amount"), item["every"] or "1m"
        if amount:
            held.append({"title": item["title"], "year": round(float(amount) * times[every[-1]] / int(every[:-1])), "currency": item["fields"].get("currency", ""),
                         "used": max((each["on_date"] for each in ctx.records.log_of(item["id"])), default=None)})
    return {"from": first.isoformat(), "to": until.isoformat(), "whole_month": until == last, "month_before": {"name": f"{before:%B %Y}", "spent": {code: str(value) for code, value in sorted(whole.items())}}, "sums": out, "subscriptions": sorted(held, key=lambda each: -each["year"]), "dearer": dearer(ctx.records),
            "unusual": [each for each in unusual(ctx, until, (until - first).days)["items"]]}


def month_lines(output: dict[str, Any]) -> list[str]:
    lines, before = [f"{output['from']} to {output['to']}"], output["month_before"]
    all_of_it = ", ".join(money(_amount(value), code) for code, value in before["spent"].items())
    for code, row in output["sums"].items():
        lines.append(f"Spent {money(_amount(row['now']), code)}, before {money(_amount(row['before']), code)}" + ("" if output["whole_month"] else f" in the same days of {before['name']}"))
        lines += [f"  {each['what']}: {money(_amount(each['now']), code)}, before {money(_amount(each['before']), code)}" for each in row["changes"]]
    if not output["sums"]:
        lines.append("No spending is written down for these days." + (f" All of {before['name']}: {all_of_it}." if all_of_it else f" There is none in {before['name']} either."))
    elif all_of_it and not output["whole_month"]:
        lines.append(f"All of {before['name']}: {all_of_it}")
    lines += ["Costs more than before: " + ", ".join(each["title"] for each in output["dearer"])] if output["dearer"] else []
    lines += [f"Look at #{each['id']}: {each['why']}" for each in output["unusual"][:5]]
    if output["subscriptions"]:
        lines += ["Subscriptions, by what a year costs:", *(f"  {each['title']}: {money(each['year'], each['currency'])}" for each in output["subscriptions"]), "Is there one that you would not take again today?"]
    return lines


# ---------------------------------------------------------------------------
# what went out where


def deploys(ctx: Any, today: date, days: int = 30, host: str = "") -> list[dict[str, Any]]:
    """What Sakura changed on other computers, from its own log, and what was written down by hand."""
    first, out = (today - timedelta(days=days)).isoformat(), []
    for row in ctx.records.db.conn.execute("SELECT id, capability_id, args_json, started_at, status FROM execution_records WHERE capability_id LIKE 'remote.%' AND approval_id IS NOT NULL AND finished_at IS NOT NULL "
                                          "AND status NOT IN ('approval_required', 'preview', 'denied') ORDER BY id DESC LIMIT 1000"):
        day, name = datetime.fromisoformat(row["started_at"]).astimezone(), row["capability_id"].split(".", 2)
        if len(name) == 3 and day.date().isoformat() >= first and (not host or name[1] == host):
            said = json.loads(row["args_json"] or "{}")
            out.append({"at": day.isoformat(timespec="minutes"), "host": name[1], "what": " ".join([name[2], *(str(each) for each in said.values())]), "status": row["status"], "ref": f"action {row['id']}"})
    for item in ctx.records.list("deploy", closed=True, today=today) if not host else []:
        for each in ctx.records.log_of(item["id"]):
            if each["on_date"] >= first:
                out.append({"at": each["on_date"], "host": "", "what": item["title"] + (f", {each['note']}" if each["note"] else ""), "status": "written down", "ref": f"#{item['id']}"})
    return sorted(out, key=lambda each: each["at"], reverse=True)


def deploy_lines(items: list[dict[str, Any]]) -> list[str]:
    return [f"- {each['at'].replace('T', ' ')[:16]} " + (f"{each['host']}: " if each["host"] else "") + f"{each['what']}, {each['status']}  [{each['ref']}]" for each in items] or ["Nothing went out in these days."]


def birthday_lines(items: list[dict[str, Any]], today: date) -> list[str]:
    return [f"- {each['name']}: {date.fromisoformat(each['day']):%A %-d %B}, {when((date.fromisoformat(each['day']) - today).days)}" for each in items] or ["No birthday is near, or none is kept. To keep one, say for example: Asha's birthday is on the fifth of March."]
