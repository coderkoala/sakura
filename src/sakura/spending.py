"""Read-only deterministic local expense/spending summaries.

Groups captured local expenses by currency (no conversion or guessing), compares the
window with the preceding equal-length window, shows today's total, the largest expense
and recent entries. Pure local read-only aggregation over the existing expenses table.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from .plural import many
from .amounts import money
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .verify import VerificationResult

DEFAULT_DAYS = 30
MAX_DAYS = 366
RECENT_LIMIT = 10
QUANT = Decimal("0.01")
CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")


class SpendingError(ValueError):
    pass


def _parse_date(value: Any, field: str = "date") -> date:
    if not isinstance(value, str):
        raise SpendingError(f"{field} must be a date as YYYY-MM-DD")
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-" or not text.replace("-", "").isdigit():
        raise SpendingError(f"{field} must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise SpendingError(f"{field} is not a real date: {value!r}") from exc


def _currency(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not CURRENCY_RE.fullmatch(value.strip()):
        raise SpendingError("currency must be a 3-letter code")
    return value.strip().upper()


def _amount(row: dict[str, Any]) -> Decimal:
    try:
        value = Decimal(str(row.get("amount", "")))
    except (InvalidOperation, ValueError) as exc:
        raise SpendingError(f"expense #{row.get('id')} has an invalid amount") from exc
    if value <= 0:
        raise SpendingError(f"expense #{row.get('id')} has a non-positive amount")
    return value


def _money(value: Decimal) -> str:
    return format(value.quantize(QUANT, rounding=ROUND_HALF_UP), "f")


def _entry(row: dict[str, Any]) -> dict[str, Any]:
    note = str(row.get("note") or "")
    return {
        "id": int(row["id"]),
        "amount": _money(_amount(row)),
        "currency": str(row.get("currency") or "").upper(),
        "note": note if len(note) <= 200 else note[:197] + "...",
        "spent_on": row.get("spent_on", ""),
        "source": row.get("source", ""),
        "created_at": row.get("created_at", ""),
    }


def _expense_rows(stores: Any) -> list[dict[str, Any]]:
    store = getattr(stores, "captures", None)
    if store is None:
        return []
    exporter = getattr(store, "export_expenses", None)
    if callable(exporter):
        return list(exporter())
    return list(store.expenses(limit=1000))


def _waiting(stores: Any) -> int:
    """Expenses that were captured and not accepted yet. They are in no total."""
    store = getattr(stores, "captures", None)
    return sum(each["suggested_destination"] == "expense" for each in store.list(limit=1000)) if hasattr(store, "list") else 0


def build_spending_summary(
    stores: Any,
    *,
    end_date: date,
    days: int = DEFAULT_DAYS,
    currency: str | None = None,
) -> dict[str, Any]:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise SpendingError(f"days must be between 1 and {MAX_DAYS}")
    end_date = _parse_date(end_date.isoformat(), "on")
    currency_filter = _currency(currency)
    start = end_date - timedelta(days=days - 1)
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)

    current: list[dict[str, Any]] = []
    previous: list[dict[str, Any]] = []
    for row in _expense_rows(stores):
        row_currency = str(row.get("currency") or "").upper()
        if currency_filter is not None and row_currency != currency_filter:
            continue
        try:
            spent_on = _parse_date(row.get("spent_on"), "spent_on")
        except SpendingError:
            continue
        if start <= spent_on <= end_date:
            current.append(row)
        elif prev_start <= spent_on <= prev_end:
            previous.append(row)

    by_currency: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for row in previous:
        code = str(row.get("currency") or "").upper()
        by_currency.setdefault(code, {"current": [], "previous": []})["previous"].append(row)
    for row in current:
        code = str(row.get("currency") or "").upper()
        by_currency.setdefault(code, {"current": [], "previous": []})["current"].append(row)

    currencies: list[dict[str, Any]] = []
    for code in sorted(by_currency):
        group = by_currency[code]
        rows_now = group["current"]
        rows_prev = group["previous"]
        total_now = sum((_amount(row) for row in rows_now), Decimal("0"))
        total_prev = sum((_amount(row) for row in rows_prev), Decimal("0"))
        delta = total_now - total_prev
        direction = "up" if delta > 0 else "down" if delta < 0 else "same"
        today_rows = [row for row in rows_now if row.get("spent_on") == end_date.isoformat()]
        today_total = sum((_amount(row) for row in today_rows), Decimal("0"))
        largest = max(rows_now, key=lambda row: (_amount(row), str(row.get("spent_on")), int(row["id"]))) if rows_now else None
        average = (total_now / Decimal(len(rows_now))) if rows_now else None
        currencies.append(
            {
                "currency": code,
                "total": _money(total_now),
                "count": len(rows_now),
                "average": _money(average) if average is not None else None,
                "today": {"total": _money(today_total), "count": len(today_rows)},
                "previous": {
                    "from_date": prev_start.isoformat(),
                    "to_date": prev_end.isoformat(),
                    "total": _money(total_prev),
                    "count": len(rows_prev),
                },
                "delta": _money(delta),
                "direction": direction,
                "largest": _entry(largest) if largest is not None else None,
            }
        )

    recent_rows = sorted(
        current, key=lambda row: (str(row.get("spent_on") or ""), int(row["id"])), reverse=True
    )
    return {
        "as_of": end_date.isoformat(),
        "from_date": start.isoformat(),
        "to_date": end_date.isoformat(),
        "days": days,
        "currency": currency_filter,
        "previous_window": {"from_date": prev_start.isoformat(), "to_date": prev_end.isoformat()},
        "count": len(current),
        "currencies": currencies,
        "recent": [_entry(row) for row in recent_rows[:RECENT_LIMIT]],
        "not_counted_yet_in_capture_inbox": _waiting(stores),
    }


def _said(row: dict[str, Any], amount: str) -> str:
    return money(Decimal(amount), row["currency"]).removesuffix(row["currency"]).strip()


def _waiting_line(output: dict[str, Any]) -> list[str]:
    count = output.get("not_counted_yet_in_capture_inbox") or 0
    return [f"Not counted: {many(count, 'expense')} that wait for you in sakura capture inbox"] if count else []


def spending_lines(output: dict[str, Any]) -> list[str]:
    days = int(output["days"])
    to_date = output["to_date"]
    code = output.get("currency")
    heading = f"Spending — last {many(days, 'day')} ending {to_date}"
    if code:
        heading += f" ({code})"
    lines = [heading]
    currencies = output.get("currencies") or []
    if not currencies:
        if code:
            lines.append(f"No expenses recorded for {code} in the {many(days, 'day')} ending {to_date}.")
        else:
            lines.append(f"No expenses recorded in the {many(days, 'day')} ending {to_date}.")
        lines.append('Add one with: sakura capture "expense: 450 NPR lunch"')
        return lines + _waiting_line(output)
    for item in currencies:
        line = (
            f"{item['currency']}: {_said(item, item['total'])} across {many(item['count'], 'expense')}"
        )
        if item.get("average") is not None:
            line += f" (average {_said(item, item['average'])})"
        line += f"; today {_said(item, item['today']['total'])}"
        line += f"; previous {many(days, 'day')}: {_said(item, item['previous']['total'])}"
        if item["direction"] == "same":
            line += " (same)"
        elif item["direction"] == "up":
            line += f" (up {_said(item, item['delta'])})"
        else:
            line += f" (down {_said(item, item['delta'].lstrip('-'))})"
        lines.append(line)
        largest = item.get("largest")
        if largest:
            lines.append(
                f"- largest: {largest['currency']} {_said(largest, largest['amount'])} on "
                f"{largest['spent_on']} — {largest['note']}"
            )
    recent = output.get("recent") or []
    if recent:
        lines.append("Recent:")
        for entry in recent:
            lines.append(
                f"- {entry['spent_on']} {entry['currency']} {_said(entry, entry['amount'])} "
                f"{entry['note']} [#{entry['id']}]"
            )
    return lines + _waiting_line(output)


def _preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read local expenses and summarize spending by currency"}


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        day = _parse_date(args["on"], "on") if args.get("on") else city_today()
        return build_spending_summary(
            ctx,
            end_date=day,
            days=int(args.get("days", DEFAULT_DAYS)),
            currency=args.get("currency"),
        )
    except (SpendingError, ValueError) as exc:
        raise CapabilityError(str(exc)) from exc


def _verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        end = date.fromisoformat(output["as_of"])
        days = int(output["days"])
        currency = output.get("currency")
        fresh = build_spending_summary(ctx, end_date=end, days=days, currency=currency)
    except (KeyError, TypeError, ValueError, SpendingError) as exc:
        return VerificationResult(False, f"spending summary output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "expenses changed during verification", {})
    return VerificationResult(
        True,
        f"spending summary for {output['as_of']} checked "
        f"({many(fresh['count'], 'expense')}, {len(fresh['currencies'])} currency(ies))",
        {
            "as_of": output["as_of"],
            "days": days,
            "count": fresh["count"],
            "currencies": len(fresh["currencies"]),
        },
    )


def _answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return spending_lines(output)


def spending_capabilities() -> list[Capability]:
    return [
        Capability(
            id="spending.summary",
            description=(
                "Summarize local expenses by currency for a local-date window with previous-period "
                "comparison, today's total, largest expense and recent entries."
            ),
            args={
                "days": ArgSpec(
                    "int", f"look back this many local days ending on the report date (default {DEFAULT_DAYS})",
                    default=DEFAULT_DAYS, min_value=1, max_value=MAX_DAYS,
                ),
                "on": ArgSpec(
                    "str", "report window ending on this local date YYYY-MM-DD (default today)",
                    pattern=r"\d{4}-\d{2}-\d{2}", max_length=10,
                ),
                "currency": ArgSpec(
                    "str", "only this 3-letter currency code (for example NPR or USD)",
                    max_length=3, pattern=r"[A-Za-z]{3}",
                ),
            },
            risk=frozenset({"read"}),
            permission="read local captured expense records",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_preview,
            run_fn=_run,
            verify_fn=_verify,
            timeout_s=10.0,
            on_shelf=True,
            examples=(
                ("spending summary", {}),
                ("show my spending summary", {}),
                ("how much did I spend", {}),
                ("how much did I spend today", {"days": 1}),
                ("how much did I spend this week", {"days": 7}),
                ("how much did I spend in the last 30 days", {"days": 30}),
                ("what did I spend on recently", {}),
                ("my expenses summary", {}),
                ("spending trend", {}),
            ),
            phrases=(
                "spending", "spending summary", "expenses summary",
                "how much did I spend", "spending trend",
            ),
            answer_fn=_answer,
        )
    ]
