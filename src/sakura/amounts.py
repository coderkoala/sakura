"""Amounts the way they are written in Nepal and India: 12,34,567 and 12.3 lakh."""

import re
from decimal import Decimal, InvalidOperation
from typing import Any

LAKH, CRORE = 100_000, 10_000_000
SOUTH_ASIAN = frozenset({"NPR", "INR", "RS", "RS."})
DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")
BACK = str.maketrans("०१२३४५६७८९", "0123456789")
UNITS = {"lakh": LAKH, "lakhs": LAKH, "lac": LAKH, "crore": CRORE, "crores": CRORE, "arab": 100 * CRORE, "thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}


def money(value: Any, currency: str = "") -> str:
    """With its currency. Rupees are grouped in lakh and crore, everything else in thousands."""
    code = str(currency or "").strip()
    return f"{lakhs(value) if code.upper() in SOUTH_ASIAN else plain(value)} {code}".strip()


def plain(value: Any) -> str:
    """Every digit that counts, and no `.0`. The format `g` would write 1234567 as 1.23457e+06."""
    if isinstance(value, float):
        value = int(value) if value.is_integer() else round(value, 6)
    return f"{value:,}"


def lakhs(value: Any) -> str:
    said = plain(value)
    sign = "-" if said.startswith("-") else ""
    whole, dot, rest = said.removeprefix("-").replace(",", "").partition(".")
    head, tail = whole[:-3], whole[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"{sign}{tail}{dot}{rest}"


def read(text: str) -> Decimal:
    """`12,34,567`, `2.5 lakh`, `१२ करोड` and `3 million`."""
    said = " ".join(str(text).translate(BACK).lower().replace("लाख", " lakh").replace("करोड", " crore").replace(",", "").split())
    found = re.fullmatch(r"(?:npr|rs\.?|inr)?\s*(\d{1,15}(?:\.\d{1,6})?)\s*([a-z]+)?(?:\s*(?:npr|rupees|inr))?", said)
    if not found or (found[2] and found[2] not in UNITS):
        raise ValueError(f"{text!r} is not an amount such as 1234567 or 2.5 lakh")
    try:
        return Decimal(found[1]) * UNITS.get(found[2] or "", 1)
    except InvalidOperation as exc:
        raise ValueError(f"{text!r} is not an amount") from exc


def ways(text: str) -> dict[str, str]:
    value = read(text)
    value = value.quantize(Decimal(1)) if value == value.to_integral_value() else value.normalize()
    whole, parts = int(value), []
    for name, size in (("crore", CRORE), ("lakh", LAKH), ("thousand", 1000), ("", 1)):
        count, whole = divmod(whole, size)
        parts += [f"{count:,} {name}".strip()] if count else []
    fraction = f"{value:f}".partition(".")[2]
    grouped = lakhs(value)
    return {"lakh": grouped, "thousands": f"{value:,}", "words": (" ".join(parts) or "0") + (f" and .{fraction}" if fraction else ""), "nepali": grouped.translate(DIGITS)}


def lines(output: dict[str, str]) -> list[str]:
    return [f"{output['lakh']} ({output['words']})", f"In thousands: {output['thousands']}. In Nepali numerals: {output['nepali']}"]
