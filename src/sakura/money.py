"""Budgets, what the next weeks cost, and charges that look odd. Expenses and records are only read, and currencies are never mixed."""

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from statistics import median
from typing import Any

from .amounts import money
from .contacts import city_today
from .records import RecordError, step, when
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .verify import VerificationResult

CENT = Decimal("0.01")
MOST_DATES = 400


def _amount(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return Decimal(0)


def _expenses(ctx: Any) -> list[dict[str, Any]]:
    return [{**each, "amount": _amount(each["amount"])} for each in ctx.captures.export_expenses()]


# Everyday categories, so a "food" budget counts a "groceries" or "momo" expense without the owner listing every word.
# Heuristic and Nepal-aware; a budget's own `words` always take precedence and can add or override.
CATEGORIES = (
    frozenset({"food", "groceries", "grocery", "vegetables", "vegetable", "fruit", "meat", "rice", "dairy", "milk", "snacks", "snack", "kirana",
               "restaurant", "restaurants", "cafe", "coffee", "momo", "lunch", "dinner", "breakfast", "takeout", "khaja", "tiffin", "eatingout"}),
    frozenset({"transport", "transportation", "travel", "taxi", "bus", "micro", "tempo", "uber", "pathao", "indrive", "fuel", "petrol", "diesel", "fare", "ride"}),
    frozenset({"rent", "room", "flat", "house", "lodging"}),
    frozenset({"utilities", "electricity", "bijuli", "water", "internet", "wifi", "data", "recharge", "gas", "cylinder"}),
    frozenset({"health", "medicine", "medicines", "pharmacy", "doctor", "hospital", "clinic", "dawai"}),
    frozenset({"entertainment", "movie", "movies", "cinema", "netflix", "subscription", "game", "games", "concert"}),
    frozenset({"clothes", "clothing", "shoes", "apparel", "kapada"}),
    frozenset({"education", "school", "college", "tuition", "course", "books", "book", "fees", "fee"}),
)


def _budget_words(given: set[str]) -> set[str]:
    """A budget's own words, plus the rest of any everyday category they fall into."""
    out = set(given)
    for group in CATEGORIES:
        if given & group:
            out |= group
    return out


def budgets(ctx: Any, today: date) -> dict[str, Any]:
    """An expense counts for every budget of its currency that shares a word with it, categories included."""
    first, last = today.replace(day=1), step(today.replace(day=1), "1m") - timedelta(days=1)
    spent = [each for each in _expenses(ctx) if first.isoformat() <= each["spent_on"] <= today.isoformat()]
    rows = []
    for item in ctx.records.list("budget", today=today):
        words = _budget_words(set(re.findall(r"\w+", str(item["fields"].get("words") or item["title"]).lower())))
        mine = [each for each in spent if each["currency"] == item["fields"]["currency"] and words & set(re.findall(r"\w+", each["note"].lower()))]
        limit, total = _amount(item["fields"]["amount"]), sum((each["amount"] for each in mine), Decimal(0))
        rows.append({"id": item["id"], "title": item["title"], "currency": item["fields"]["currency"], "limit": str(limit), "spent": str(total.quantize(CENT)),
                     "percent": int(total * 100 / limit) if limit > 0 else None, "count": len(mine)})
    return {"month": f"{first:%Y-%m}", "days_left": (last - today).days, "budgets": rows}


def outlook(ctx: Any, today: date, days: int) -> dict[str, Any]:
    """Every bill, subscription and debt with a date, up to `days` ahead. What is late counts as due now."""
    end, entries, unknown = today + timedelta(days=days), [], []
    for kind in ("bill", "subscription"):
        for item in ctx.records.list(kind, today=today):
            due = date.fromisoformat(item["next_due"]) if item["next_due"] else None
            if due is None or due > end:
                continue
            if "amount" not in item["fields"]:
                unknown.append(item["title"])
                continue
            start, number = due, 0
            while due <= end and number < MOST_DATES:
                entries.append({"day": due.isoformat(), "title": item["title"], "amount": str(-_amount(item["fields"]["amount"])), "currency": item["fields"].get("currency", "NPR")})
                number += 1
                if not item["every"]:  # paid once
                    break
                due = step(start, item["every"], number)
    for item in ctx.records.list("owed", today=today):
        if item["next_due"] and item["next_due"] <= end.isoformat() and item["open_amount"] > 0:
            sign = 1 if item["fields"]["direction"] == "to me" else -1
            entries.append({"day": item["next_due"], "title": f"{item['title']} ({item['fields']['who']})", "amount": str(sign * _amount(item["open_amount"])),
                            "currency": item["fields"].get("currency", "NPR")})
    for item in ctx.records.list("invoice", today=today):
        if item["next_due"] and item["next_due"] <= end.isoformat() and item["open_amount"] > 0:
            entries.append({"day": item["next_due"], "title": f"invoice {item['title']} ({item['fields']['client']})", "amount": str(_amount(item["open_amount"])), "currency": item["fields"].get("currency", "NPR")})
    entries.sort(key=lambda each: (each["day"], each["title"]))
    sums: dict[str, dict[str, Decimal]] = {}
    for each in entries:
        row = sums.setdefault(each["currency"], {"out": Decimal(0), "in": Decimal(0)})
        row["in" if _amount(each["amount"]) > 0 else "out"] += abs(_amount(each["amount"]))
    return {"from": today.isoformat(), "to": end.isoformat(), "entries": entries, "no_amount": sorted(unknown),
            "sums": {name: {key: str(value.quantize(CENT)) for key, value in row.items()} for name, row in sorted(sums.items())}}


def afford(ctx: Any, today: date, given: dict[str, Any]) -> dict[str, Any]:
    """What a purchase leaves after everything that is due in the next 30 days. What others owe is not counted on."""
    price, currency = _amount(given["amount"]), given.get("currency") or "NPR"
    coming = [each for each in outlook(ctx, today, 30)["entries"] if each["currency"] == currency and _amount(each["amount"]) < 0]
    due = -sum((_amount(each["amount"]) for each in coming), Decimal(0))
    accounts = [each for each in ctx.records.list("account", today=today) if each["fields"].get("currency", "NPR") == currency and each["last"] and each["last"]["value"] is not None]
    have = _amount(given["have"]) if given.get("have") else sum((_amount(each["last"]["value"]) for each in accounts), Decimal(0)) if accounts else None
    since = (today - timedelta(days=30)).isoformat()
    spent = sum((each["amount"] for each in _expenses(ctx) if each["currency"] == currency and since < each["spent_on"] <= today.isoformat()), Decimal(0))
    left = None if have is None else have - due - price
    return {"price": str(price), "currency": currency, "due": str(due), "for": [each["title"] for each in coming], "have": None if have is None else str(have), "left": None if left is None else str(left), "spent": str(spent),
            "answer": "unknown" if left is None else "no" if left < 0 else "tight" if left < spent else "yes"}


def _sum(value: Any, currency: str) -> str:
    amount = abs(_amount(value))
    return money(int(amount) if amount == int(amount) else amount.quantize(CENT), currency)


def afford_lines(output: dict[str, Any]) -> list[str]:
    said = lambda key: _sum(output[key], output["currency"])  # noqa: E731
    due = f"{said('due')} is due in the next 30 days ({', '.join(output['for'][:5])})" if _amount(output["due"]) else "Nothing with an amount is noted as due in the next 30 days"
    lived = f" In the last 30 days you noted {said('spent')} of spending." if _amount(output["spent"]) else ""
    if output["answer"] == "unknown":
        both = _sum(_amount(output["price"]) + _amount(output["due"]), output["currency"])
        return [f"{due}, so with this purchase you need {both}, before food and everything else.{lived} Tell me how much you have, and I work it out."]
    if output["answer"] == "no":
        return [f"No. {due}, and with this purchase {said('left')} would be missing."]
    return [f"{'Yes' if output['answer'] == 'yes' else 'Only just'}. {due}, and after this purchase {said('left')} is left.{lived}"]


def unusual(ctx: Any, today: date, days: int) -> dict[str, Any]:
    """The same charge twice within a day, or one of more than three times what is usual for the same words."""
    first, everything = (today - timedelta(days=days)).isoformat(), sorted(_expenses(ctx), key=lambda each: (each["spent_on"], each["id"]))
    found, groups = [], {}
    for each in everything:
        groups.setdefault((each["currency"], " ".join(each["note"].lower().split())), []).append(each)
    for (currency, note), rows in groups.items():
        for before, after in zip(rows, rows[1:]):
            if note and first <= after["spent_on"] <= today.isoformat() and before["amount"] == after["amount"] and \
                    (date.fromisoformat(after["spent_on"]) - date.fromisoformat(before["spent_on"])).days <= 1:
                found.append({"id": after["id"], "day": after["spent_on"], "why": f"{after['amount']} {currency} for {note} twice, also #{before['id']} on {before['spent_on']}"})
        for index, each in enumerate(rows):
            others = [other["amount"] for at, other in enumerate(rows) if at != index]
            if note and len(others) >= 3 and first <= each["spent_on"] <= today.isoformat() and each["amount"] > 3 * median(others) > 0:
                found.append({"id": each["id"], "day": each["spent_on"], "why": f"{each['amount']} {currency} for {note}, usually {median(others)}"})
    return {"from": first, "to": today.isoformat(), "count": len(found), "items": sorted(found, key=lambda each: (each["day"], each["id"]))[:30]}


def budget_lines(output: dict[str, Any]) -> list[str]:
    lines = []
    for each in output["budgets"]:
        left = _amount(each["limit"]) - _amount(each["spent"])
        mark = f"over by {money(-left, each['currency'])}" if left < 0 else f"{money(left, each['currency'])} left"
        lines.append(f"{each['title']}: {money(_amount(each['spent']), each['currency'])} of {money(_amount(each['limit']), each['currency'])} ({each['percent']}%), {mark}")
    if not lines:
        return ["There is no budget yet. To set one: sakura records add budget Food amount=15000 currency=NPR words='food groceries momo'"]
    return [*lines, f"{output['days_left']} days are left in {output['month']}."]


def outlook_lines(output: dict[str, Any]) -> list[str]:
    today = date.fromisoformat(output["from"])
    lines = [f"{each['day']} ({when((date.fromisoformat(each['day']) - today).days)})  {'' if _amount(each['amount']) < 0 else '+'}{money(_amount(each['amount']), each['currency'])}  {each['title']}" for each in output["entries"]]
    lines += [f"{name}: {money(_amount(row['out']), name).removesuffix(name).strip()} to pay, {money(_amount(row['in']), name).removesuffix(name).strip()} to come" for name, row in output["sums"].items()]
    lines += [f"no amount is known for: {', '.join(output['no_amount'])}"] if output["no_amount"] else []
    return lines or [f"No bill, subscription or debt has a date until {output['to']}."]


def unusual_lines(output: dict[str, Any]) -> list[str]:
    return [f"{each['day']}  {each['why']}  [expense #{each['id']}]" for each in output["items"]] or ["No charge looks odd."]


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "days", "count") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def money_capabilities() -> list[Capability]:
    def make(name: str, says: str, work: Any, answer: Any, args: dict[str, ArgSpec], examples: Any, phrases: tuple[str, ...]) -> Capability:
        def run(ctx: CapabilityContext, given: dict[str, Any]) -> dict[str, Any]:
            if ctx.records is None or ctx.captures is None:
                raise CapabilityError("records and expenses are not available here")
            try:
                return work(ctx, given)
            except RecordError as exc:
                raise CapabilityError(str(exc)) from exc

        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            same = run(ctx, given) == output
            return VerificationResult(same, "worked out again, the same" if same else "something changed meanwhile")

        return Capability(id=name, description=says, args=args, risk=frozenset({"read"}), permission="read your local expenses and records",
                          idempotency="read-only; safe to retry", rollback="none needed (read-only)", run_fn=run, verify_fn=verify,
                          answer_fn=lambda ctx, given, output: answer(output), preview_fn=lambda given, ctx: {"mutates": False, "effect": "read your local expenses and records"},
                          timeout_s=10.0, on_shelf=True, examples=examples, phrases=phrases, log_fn=_quiet)

    return [
        make("money.budget", "This month's budgets against what was spent.", lambda ctx, given: budgets(ctx, city_today()), budget_lines, {},
             (("how is my budget", {}), ("show my budgets", {}), ("am I over budget", {})), ("budget", "overspent")),
        make("money.outlook", "Bills, subscriptions and debts of the next weeks, with sums.", lambda ctx, given: outlook(ctx, city_today(), given.get("days", 30)), outlook_lines,
             {"days": ArgSpec("int", "how many days ahead", min_value=1, max_value=366)},
             (("what do I have to pay this month", {"days": 30}), ("show my cashflow", {}), ("what bills are coming", {})), ("cashflow", "upcoming payments")),
        make("money.afford", "Whether a purchase fits: its price against what the user has and all that is due in the next 30 days. Do not work that out yourself.", lambda ctx, given: afford(ctx, city_today(), given), afford_lines,
             {"amount": ArgSpec("str", "the price, only the number", required=True, pattern=r"\d{1,12}(?:\.\d{1,2})?"), "currency": ArgSpec("str", "such as NPR or EUR, else NPR", pattern=r"[A-Z]{3}"),
              "have": ArgSpec("str", "how much money the user has, only when they said it", pattern=r"\d{1,12}(?:\.\d{1,2})?")}, (), ("can I afford", "afford", "enough money for", "can I buy", "is it in my budget")),
        make("money.unusual", "Charges that came twice or are much larger than usual.", lambda ctx, given: unusual(ctx, city_today(), given.get("days", 60)), unusual_lines,
             {"days": ArgSpec("int", "how many days back", min_value=1, max_value=3660)},
             (("any unusual spending", {}), ("was I charged twice", {}), ("do any charges look odd", {})), ("duplicate charge", "unusual spending")),
    ]
