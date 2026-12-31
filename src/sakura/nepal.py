"""Nepal layer: Bikram Sambat dates, local festivals/holidays and lead-up reminders.

BS↔AD conversion uses an anchored month-length table for BS 2000–2090. BS 2083 is
the current official calendar; BS 2084+ rows are the widely used projections and
are marked provisional in output. Festival dates are curated local data: BS 2083
from the Ministry of Home Affairs public holiday list, and BS 2084 from published
expected dates (the official 2084 holiday list is not published yet). No network
access is used.
"""

import calendar as _calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .verify import VerificationResult

BS_MIN_YEAR = 2000
BS_MAX_YEAR = 2090
OFFICIAL_BS_MAX_YEAR = 2083  # rows after this are provisional projections
DEFAULT_WINDOW_DAYS = 90
MAX_WINDOW_DAYS = 1000
CALENDAR_BS_YEARS = (2083, 2084)

BS_MONTHS_EN = (
    "Baisakh", "Jestha", "Asar", "Shrawan", "Bhadra", "Ashwin",
    "Kartik", "Mangsir", "Poush", "Magh", "Falgun", "Chaitra",
)
BS_MONTHS_NE = (
    "बैशाख", "जेठ", "असार", "साउन", "भदौ", "असोज",
    "कात्तिक", "मंसिर", "पुष", "माघ", "फागुन", "चैत",
)
AD_MONTHS_EN = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
BS_WEEKDAYS_EN = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
BS_WEEKDAYS_NE = ("आइतबार", "सोमबार", "मंगलबार", "बुधबार", "बिहिबार", "शुक्रबार", "शनिबार")
DEVANAGARI_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")
FESTIVAL_KINDS = ("festival", "holiday", "observance")

# BS_MONTH_DAYS: month lengths (Baisakh .. Chaitra) per BS year, filled below.
BS_MONTH_DAYS: dict[int, tuple[int, ...]] = {
    2000: (30, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2001: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2002: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2003: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2004: (30, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2005: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2006: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2007: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2008: (31, 31, 31, 32, 31, 31, 29, 30, 30, 29, 29, 31),
    2009: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2010: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2011: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2012: (31, 31, 31, 32, 31, 31, 29, 30, 30, 29, 30, 30),
    2013: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2014: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2015: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2016: (31, 31, 31, 32, 31, 31, 29, 30, 30, 29, 30, 30),
    2017: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2018: (31, 32, 31, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2019: (31, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2020: (31, 31, 31, 32, 31, 31, 30, 29, 30, 29, 30, 30),
    2021: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2022: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 30),
    2023: (31, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2024: (31, 31, 31, 32, 31, 31, 30, 29, 30, 29, 30, 30),
    2025: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2026: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2027: (30, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2028: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2029: (31, 31, 32, 31, 32, 30, 30, 29, 30, 29, 30, 30),
    2030: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2031: (30, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2032: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2033: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2034: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2035: (30, 32, 31, 32, 31, 31, 29, 30, 30, 29, 29, 31),
    2036: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2037: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2038: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2039: (31, 31, 31, 32, 31, 31, 29, 30, 30, 29, 30, 30),
    2040: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2041: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2042: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2043: (31, 31, 31, 32, 31, 31, 29, 30, 30, 29, 30, 30),
    2044: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2045: (31, 32, 31, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2046: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2047: (31, 31, 31, 32, 31, 31, 30, 29, 30, 29, 30, 30),
    2048: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2049: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 30),
    2050: (31, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2051: (31, 31, 31, 32, 31, 31, 30, 29, 30, 29, 30, 30),
    2052: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2053: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 30),
    2054: (31, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2055: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2056: (31, 31, 32, 31, 32, 30, 30, 29, 30, 29, 30, 30),
    2057: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2058: (30, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2059: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2060: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2061: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2062: (30, 32, 31, 32, 31, 31, 29, 30, 29, 30, 29, 31),
    2063: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2064: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2065: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2066: (31, 31, 31, 32, 31, 31, 29, 30, 30, 29, 29, 31),
    2067: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2068: (31, 31, 32, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2069: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2070: (31, 31, 31, 32, 31, 31, 29, 30, 30, 29, 30, 30),
    2071: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2072: (31, 32, 31, 32, 31, 30, 30, 29, 30, 29, 30, 30),
    2073: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 31),
    2074: (31, 31, 31, 32, 31, 31, 30, 29, 30, 29, 30, 30),
    2075: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2076: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 30),
    2077: (31, 32, 31, 32, 31, 30, 30, 30, 29, 30, 29, 31),
    2078: (31, 31, 31, 32, 31, 31, 30, 29, 30, 29, 30, 30),
    2079: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2080: (31, 32, 31, 32, 31, 30, 30, 30, 29, 29, 30, 30),
    2081: (31, 31, 32, 32, 31, 30, 30, 30, 29, 30, 30, 30),
    2082: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2083: (31, 31, 32, 31, 31, 31, 30, 29, 30, 29, 30, 30),
    2084: (31, 31, 32, 31, 31, 30, 30, 30, 29, 30, 30, 30),
    2085: (31, 32, 31, 32, 30, 31, 30, 30, 29, 30, 30, 30),
    2086: (30, 32, 31, 32, 31, 30, 30, 30, 29, 30, 30, 30),
    2087: (31, 31, 32, 31, 31, 31, 30, 30, 29, 30, 30, 29),
    2088: (30, 31, 32, 32, 30, 31, 30, 30, 29, 30, 30, 30),
    2089: (30, 32, 31, 32, 31, 30, 30, 30, 29, 30, 30, 31),
    2090: (30, 32, 31, 32, 31, 30, 30, 30, 29, 30, 30, 30),
}

CALENDAR_SOURCES = {
    2083: "Ministry of Home Affairs public holiday list 2083 BS (Pradhan Law summary, cross-checked with NepalDoc/NCHL)",
    2084: "AajaPatro expected dates for 2084 BS (official holiday list not yet published; provisional)",
}


class NepalError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Bikram Sambat conversion and formatting


def _assert_bs_year(bs_year: int) -> None:
    if isinstance(bs_year, bool) or not isinstance(bs_year, int) or not BS_MIN_YEAR <= bs_year <= BS_MAX_YEAR:
        raise NepalError(f"BS year {bs_year!r} is outside the supported range {BS_MIN_YEAR}..{BS_MAX_YEAR}")


def bs_new_year(bs_year: int) -> date:
    """Gregorian date of Baisakh 1 for a BS year (MAX_YEAR + 1 allowed as end anchor)."""
    if (
        isinstance(bs_year, bool)
        or not isinstance(bs_year, int)
        or not BS_MIN_YEAR <= bs_year <= BS_MAX_YEAR + 1
    ):
        raise NepalError(f"BS year {bs_year!r} is outside the supported range {BS_MIN_YEAR}..{BS_MAX_YEAR}")
    if bs_year >= 2057:
        ad_year = bs_year - 57
        return date(ad_year, 4, 13 if _calendar.isleap(ad_year) else 14)
    days = sum(sum(BS_MONTH_DAYS[year]) for year in range(bs_year, 2057))
    return bs_new_year(2057) - timedelta(days=days)


_MONTH_NAMES = {**{name.lower(): number for number, name in enumerate(BS_MONTHS_EN, 1)}, **{name: number for number, name in enumerate(BS_MONTHS_NE, 1)},
                "baishakh": 1, "jeth": 2, "jestha": 2, "asar": 3, "ashadh": 3, "asadh": 3, "saun": 4, "shrawan": 4, "sawan": 4, "bhadau": 5, "bhadra": 5, "asoj": 6, "ashoj": 6, "ashwin": 6, "kattik": 7,
                "mangshir": 8, "marga": 8, "push": 9, "paush": 9, "pus": 9, "phagun": 11, "phalgun": 11, "fagun": 11, "chait": 12, "chaitra": 12,
                "वैशाख": 1, "जेष्ठ": 2, "ज्येष्ठ": 2, "असार": 3, "आषाढ": 3, "श्रावण": 4, "भाद्र": 5, "आश्विन": 6, "कार्तिक": 7, "मङ्सिर": 8, "मार्ग": 8, "पुस": 9, "पौष": 9, "फाल्गुन": 11, "फाल्गुण": 11,
                "चैत्र": 12}


def bs_month(name: str) -> int | None:
    """The number of a Nepali month, in the spellings that are common."""
    return _MONTH_NAMES.get(name.lower())


def bs_month_length(bs_year: int, month: int) -> int:
    _assert_bs_year(bs_year)
    if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
        raise NepalError(f"BS month must be between 1 and 12, got {month!r}")
    return BS_MONTH_DAYS[bs_year][month - 1]


def parse_ad(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise NepalError(f"AD date must be YYYY-MM-DD, got {value!r}")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise NepalError(f"AD date is not a real date: {value!r}") from exc


def parse_bs(value: Any) -> tuple[int, int, int]:
    if not isinstance(value, str):
        raise NepalError("BS date must be a string like 2083-09-11")
    match = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", value.strip())
    if not match:
        raise NepalError(f"BS date must be YYYY-MM-DD, got {value!r}")
    year, month, day = (int(part) for part in match.groups())
    _assert_bs_year(year)
    if not 1 <= month <= 12:
        raise NepalError(f"BS month must be between 1 and 12, got {month}")
    length = BS_MONTH_DAYS[year][month - 1]
    if not 1 <= day <= length:
        raise NepalError(
            f"BS date {year:04d}-{month:02d}-{day:02d} is invalid: "
            f"{BS_MONTHS_EN[month - 1]} {year} has {many(length, 'day')}"
        )
    return year, month, day


def ad_to_bs(value: date | datetime | str) -> dict[str, int]:
    ad_date = parse_ad(value)
    min_date = bs_new_year(BS_MIN_YEAR)
    max_date = bs_new_year(BS_MAX_YEAR + 1) - timedelta(days=1)
    if ad_date < min_date or ad_date > max_date:
        raise NepalError(
            f"date {ad_date.isoformat()} is outside the supported Bikram Sambat range "
            f"(BS {BS_MIN_YEAR}-{BS_MAX_YEAR})"
        )
    bs_year = ad_date.year + 57
    if ad_date < bs_new_year(bs_year):
        bs_year -= 1
    offset = (ad_date - bs_new_year(bs_year)).days
    month = 1
    for length in BS_MONTH_DAYS[bs_year]:
        if offset < length:
            break
        offset -= length
        month += 1
    if month > 12:
        raise NepalError(f"BS month table incomplete for year {bs_year}")
    return {"year": bs_year, "month": month, "day": offset + 1}


def bs_to_ad(year: int, month: int, day: int) -> date:
    _assert_bs_year(year)
    if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
        raise NepalError(f"BS month must be between 1 and 12, got {month!r}")
    length = BS_MONTH_DAYS[year][month - 1]
    if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= length:
        raise NepalError(
            f"BS day {day!r} is out of range for {BS_MONTHS_EN[month - 1]} {year} (1..{length})"
        )
    offset = sum(BS_MONTH_DAYS[year][: month - 1]) + day - 1
    return bs_new_year(year) + timedelta(days=offset)


def to_devanagari(text: str) -> str:
    return str(text).translate(DEVANAGARI_DIGITS)


def weekday_name(ad_date: date, locale: str = "en") -> str:
    index = (ad_date.weekday() + 1) % 7  # Sunday = 0
    if locale == "ne":
        return BS_WEEKDAYS_NE[index]
    return BS_WEEKDAYS_EN[index]


def format_ad_long(ad_date: date) -> str:
    return f"{ad_date.day} {AD_MONTHS_EN[ad_date.month - 1]} {ad_date.year}"


def format_bs(value: date | datetime | str, locale: str = "en") -> str:
    parts = ad_to_bs(value)
    if locale == "ne":
        month = BS_MONTHS_NE[parts["month"] - 1]
        return f"{to_devanagari(str(parts['day']))} {month} {to_devanagari(str(parts['year']))}"
    month = BS_MONTHS_EN[parts["month"] - 1]
    return f"{parts['day']} {month} {parts['year']}"


def bs_iso(year: int, month: int, day: int) -> str:
    return f"{year:04d}-{month:02d}-{day:02d}"


def date_payload(ad_date: date | datetime | str, *, input_kind: str = "ad") -> dict[str, Any]:
    ad = parse_ad(ad_date)
    parts = ad_to_bs(ad)
    month_en = BS_MONTHS_EN[parts["month"] - 1]
    month_ne = BS_MONTHS_NE[parts["month"] - 1]
    return {
        "input": input_kind,
        "ad": ad.isoformat(),
        "ad_long": format_ad_long(ad),
        "weekday": weekday_name(ad),
        "weekday_np": weekday_name(ad, "ne"),
        "bs": bs_iso(parts["year"], parts["month"], parts["day"]),
        "bs_year": parts["year"],
        "bs_month": parts["month"],
        "bs_day": parts["day"],
        "bs_month_name": month_en,
        "bs_month_name_np": month_ne,
        "bs_formatted": f"{parts['day']} {month_en} {parts['year']}",
        "bs_nepali": f"{to_devanagari(str(parts['day']))} {month_ne} {to_devanagari(str(parts['year']))}",
        "bs_provisional": parts["year"] > OFFICIAL_BS_MAX_YEAR,
    }


# ---------------------------------------------------------------------------
# Local festival and holiday calendar


@dataclass(frozen=True)
class Festival:
    id: str
    name: str
    name_np: str
    date: date
    kind: str
    scope: str
    lead_days: int
    provisional: bool
    group: str
    aliases: tuple[str, ...]


# (date AD, id, name, name_np, kind, scope, lead_days, provisional, group, aliases)
_RAW_EVENTS: tuple[tuple[Any, ...], ...] = (
    # --- BS 2083: official Ministry of Home Affairs public holiday list (2026–27) ---
    ("2026-04-14", "nepali_new_year", "Nepali New Year", "नेपाली नयाँ वर्ष", "holiday", "all", 7, False, "", ("new year", "nepali new year", "mesh sankranti")),
    ("2026-05-01", "buddha_jayanti", "Buddha Jayanti / Ubhauli Parwa / Labour Day", "बुद्ध जयन्ती / उभौली पर्व / मजदुर दिवस", "festival", "all", 7, False, "", ("buddha jayanti", "ubhauli", "ubhauli parwa", "labour day", "labor day")),
    ("2026-05-29", "republic_day", "Republic Day", "गणतन्त्र दिवस", "holiday", "all", 3, False, "", ("republic day", "ganatantra diwas")),
    ("2026-08-28", "janai_purnima", "Janai Purnima / Raksha Bandhan", "जनै पूर्णिमा / रक्षाबन्धन", "festival", "all", 3, False, "", ("janai purnima", "raksha bandhan", "rakshabandhan", "rakhi")),
    ("2026-08-29", "gai_jatra", "Gai Jatra", "गाईजात्रा", "festival", "Kathmandu Valley", 3, False, "", ("gai jatra", "gaijatra")),
    ("2026-09-04", "krishna_janmashtami", "Krishna Janmashtami", "श्रीकृष्ण जन्माष्टमी", "festival", "all", 3, False, "", ("krishna janmashtami", "janmashtami")),
    ("2026-09-14", "teej", "Haritalika Teej", "हरितालिका तीज", "festival", "women", 3, False, "", ("teej", "haritalika teej")),
    ("2026-09-19", "constitution_day", "Constitution Day", "संविधान दिवस", "holiday", "all", 3, False, "", ("constitution day", "samvidhan diwas")),
    ("2026-09-25", "indra_jatra", "Indra Jatra", "इन्द्रजात्रा", "festival", "Kathmandu Valley", 3, False, "", ("indra jatra", "indrajatra")),
    ("2026-10-04", "jitiya_parwa", "Jitiya Parwa", "जितिया पर्व", "festival", "women", 3, False, "", ("jitiya", "jitiya parwa")),
    ("2026-10-11", "ghatasthapana", "Ghatasthapana", "घटस्थापना (दशैं आरम्भ)", "festival", "all", 7, False, "dashain", ("ghatasthapana", "ghatasthapana start")),
    ("2026-10-17", "fulpati", "Fulpati / Maha Saptami", "फूलपाती / महा सप्तमी", "festival", "all", 3, False, "dashain", ("fulpati", "maha saptami")),
    ("2026-10-18", "maha_ashtami", "Maha Ashtami", "महा अष्टमी", "festival", "all", 3, False, "dashain", ("maha ashtami", "ashtami")),
    ("2026-10-19", "maha_navami", "Maha Navami", "महा नवमी", "festival", "all", 3, False, "dashain", ("maha navami", "navami")),
    ("2026-10-21", "dashain", "Vijaya Dashami (Dashain)", "विजया दशमी (दशैं)", "festival", "all", 14, False, "dashain", ("dashain", "bada dashain", "vijaya dashami", "bijaya dashami", "dashain tika", "tika")),
    ("2026-10-23", "kojagrat_purnima", "Kojagrat Purnima", "कोजाग्रत पूर्णिमा", "festival", "all", 3, False, "dashain", ("kojagrat purnima", "kojagrat")),
    ("2026-11-08", "tihar", "Laxmi Puja (Tihar)", "लक्ष्मी पूजा (तिहार)", "festival", "all", 14, False, "tihar", ("tihar", "laxmi puja", "lakshmi puja", "deepawali", "diwali")),
    ("2026-11-09", "govardhan_puja", "Govardhan Puja / Mha Puja", "गोवर्धन पूजा / म्ह पूजा", "festival", "all", 3, False, "tihar", ("govardhan puja", "mha puja")),
    ("2026-11-11", "bhai_tika", "Bhai Tika", "भाइटीका", "festival", "all", 7, False, "tihar", ("bhai tika", "bhaitika")),
    ("2026-11-15", "chhath", "Chhath Parwa", "छठ पर्व", "festival", "all", 7, False, "", ("chhath", "chhath parwa", "chhath puja")),
    ("2026-12-24", "yomari_punhi", "Yomari Punhi / Dhanya Purnima / Udhauli Parwa", "योमरी पुन्हि / धान्य पूर्णिमा / उधौली पर्व", "festival", "all", 3, False, "", ("yomari punhi", "dhanya purnima", "udhauli", "udhauli parwa")),
    ("2026-12-25", "christmas", "Christmas Day", "क्रिसमस", "holiday", "all", 3, False, "", ("christmas", "christmas day")),
    ("2026-12-30", "tamu_lhosar", "Tamu Lhosar", "तमु ल्होसार", "festival", "all", 3, False, "", ("tamu lhosar", "losar", "lhosar")),
    ("2027-01-11", "prithvi_jayanti", "Prithvi Jayanti / National Unity Day", "पृथ्वी जयन्ती / राष्ट्रिय एकता दिवस", "holiday", "all", 3, False, "", ("prithvi jayanti", "national unity day")),
    ("2027-01-15", "maghe_sankranti", "Maghe Sankranti / Maghi", "माघे सङ्क्रान्ति / माघी", "festival", "all", 7, False, "", ("maghe sankranti", "maghi", "makar sankranti")),
    ("2027-01-30", "martyrs_day", "Martyrs' Day", "सहिद दिवस", "holiday", "all", 3, False, "", ("martyrs day", "martyrs' day", "shahid diwas")),
    ("2027-02-07", "sonam_lhosar", "Sonam Lhosar", "सोनाम ल्होसार", "festival", "all", 3, False, "", ("sonam lhosar", "losar", "lhosar")),
    ("2027-02-11", "basant_panchami", "Basant Panchami / Saraswati Puja", "बसन्त पञ्चमी / सरस्वती पूजा", "festival", "students", 3, False, "", ("basant panchami", "saraswati puja")),
    ("2027-02-19", "democracy_day", "National Democracy Day", "राष्ट्रिय प्रजातन्त्र दिवस", "holiday", "all", 3, False, "", ("democracy day", "national democracy day", "praja tantra diwas")),
    ("2027-03-06", "maha_shivaratri", "Maha Shivaratri", "महाशिवरात्रि", "festival", "all", 7, False, "", ("maha shivaratri", "mahashivaratri", "shivaratri", "shiva ratri")),
    ("2027-03-08", "womens_day", "International Women's Day", "अन्तर्राष्ट्रिय महिला दिवस", "holiday", "women", 3, False, "", ("womens day", "women's day", "international womens day")),
    ("2027-03-09", "gyalpo_lhosar", "Gyalpo Lhosar", "ग्याल्पो ल्होसार", "festival", "all", 3, False, "", ("gyalpo lhosar", "losar", "lhosar")),
    ("2027-03-21", "holi", "Fagu Purnima / Holi (Hills)", "फागु पूर्णिमा / होली (पहाड)", "festival", "all", 7, False, "", ("holi", "fagu purnima", "holi hills")),
    ("2027-03-22", "terai_holi", "Terai Holi", "तराई होली", "festival", "Terai", 3, False, "", ("terai holi", "holi terai")),
    ("2027-04-06", "ghode_jatra", "Ghode Jatra", "घोडे जात्रा", "festival", "Kathmandu Valley", 3, False, "", ("ghode jatra",)),
    # --- BS 2084: expected dates (provisional; official list not published yet) ---
    ("2027-04-14", "nepali_new_year", "Nepali New Year", "नेपाली नयाँ वर्ष", "holiday", "all", 7, False, "", ("new year", "nepali new year", "mesh sankranti")),
    ("2027-04-15", "ram_navami", "Ram Navami", "राम नवमी", "festival", "all", 3, True, "", ("ram navami",)),
    ("2027-05-20", "buddha_jayanti", "Buddha Jayanti / Ubhauli Parwa", "बुद्ध जयन्ती / उभौली पर्व", "festival", "all", 7, True, "", ("buddha jayanti", "ubhauli", "ubhauli parwa")),
    ("2027-08-06", "naag_panchami", "Naag Panchami", "नाग पञ्चमी", "festival", "all", 3, True, "", ("naag panchami", "nag panchami")),
    ("2027-08-17", "janai_purnima", "Janai Purnima / Raksha Bandhan", "जनै पूर्णिमा / रक्षाबन्धन", "festival", "all", 3, True, "", ("janai purnima", "raksha bandhan", "rakshabandhan", "rakhi")),
    ("2027-08-18", "gai_jatra", "Gai Jatra", "गाईजात्रा", "festival", "Kathmandu Valley", 3, True, "", ("gai jatra", "gaijatra")),
    ("2027-08-24", "krishna_janmashtami", "Krishna Janmashtami", "श्रीकृष्ण जन्माष्टमी", "festival", "all", 3, True, "", ("krishna janmashtami", "janmashtami")),
    ("2027-08-31", "kushe_aunsi", "Kushe Aunsi (Bubako Mukh Herne Din)", "कुशे औंसी", "festival", "all", 3, True, "", ("kushe aunsi", "bubako mukh herne din")),
    ("2027-09-02", "dar_khane_din", "Dar Khane Din", "दर खाने दिन", "festival", "all", 3, True, "dashain", ("dar khane din",)),
    ("2027-09-03", "teej", "Haritalika Teej", "हरितालिका तीज", "festival", "women", 3, True, "", ("teej", "haritalika teej")),
    ("2027-09-04", "ganesh_chaturthi", "Ganesh Chaturthi", "गणेश चतुर्थी", "festival", "all", 3, True, "", ("ganesh chaturthi",)),
    ("2027-09-30", "ghatasthapana", "Ghatasthapana", "घटस्थापना (दशैं आरम्भ)", "festival", "all", 7, True, "dashain", ("ghatasthapana", "ghatasthapana start")),
    ("2027-10-06", "fulpati", "Fulpati / Maha Saptami", "फूलपाती / महा सप्तमी", "festival", "all", 3, True, "dashain", ("fulpati", "maha saptami")),
    ("2027-10-09", "maha_navami", "Maha Navami", "महा नवमी", "festival", "all", 3, True, "dashain", ("maha navami", "navami")),
    ("2027-10-10", "dashain", "Vijaya Dashami (Dashain)", "विजया दशमी (दशैं)", "festival", "all", 14, True, "dashain", ("dashain", "bada dashain", "vijaya dashami", "bijaya dashami", "dashain tika", "tika")),
    ("2027-10-14", "kojagrat_purnima", "Kojagrat Purnima", "कोजाग्रत पूर्णिमा", "festival", "all", 3, True, "dashain", ("kojagrat purnima", "kojagrat")),
    ("2027-10-27", "dhanteras", "Kag Tihar / Dhanteras", "काग तिहार / धनतेरस", "festival", "all", 3, True, "tihar", ("dhanteras", "kag tihar")),
    ("2027-10-28", "kukur_tihar", "Kukur Tihar / Naraka Chaturdashi", "कुकुर तिहार / नरक चतुर्दशी", "festival", "all", 3, True, "tihar", ("kukur tihar", "naraka chaturdashi")),
    ("2027-10-29", "tihar", "Laxmi Puja (Tihar)", "लक्ष्मी पूजा (तिहार)", "festival", "all", 14, True, "tihar", ("tihar", "laxmi puja", "lakshmi puja", "deepawali", "diwali")),
    ("2027-10-30", "govardhan_puja", "Govardhan Puja / Mha Puja", "गोवर्धन पूजा / म्ह पूजा", "festival", "all", 3, True, "tihar", ("govardhan puja", "mha puja")),
    ("2027-10-31", "bhai_tika", "Bhai Tika", "भाइटीका", "festival", "all", 7, True, "tihar", ("bhai tika", "bhaitika")),
    ("2027-11-04", "chhath", "Chhath Parwa", "छठ पर्व", "festival", "all", 7, True, "", ("chhath", "chhath parwa", "chhath puja")),
    ("2027-11-27", "bala_chaturdashi", "Bala Chaturdashi", "बाला चतुर्दशी", "festival", "all", 3, True, "", ("bala chaturdashi",)),
    ("2027-12-13", "yomari_punhi", "Yomari Punhi / Dhanya Purnima / Udhauli Parva", "योमरी पुन्हि / धान्य पूर्णिमा / उधौली पर्व", "festival", "all", 3, True, "", ("yomari punhi", "dhanya purnima", "udhauli", "udhauli parva")),
    ("2028-01-15", "maghe_sankranti", "Maghe Sankranti / Maghi", "माघे सङ्क्रान्ति / माघी", "festival", "all", 7, True, "", ("maghe sankranti", "maghi", "makar sankranti")),
    ("2028-02-23", "maha_shivaratri", "Maha Shivaratri", "महाशिवरात्रि", "festival", "all", 7, True, "", ("maha shivaratri", "mahashivaratri", "shivaratri", "shiva ratri")),
    ("2028-03-10", "holi", "Fagu Purnima / Holi (Hills)", "फागु पूर्णिमा / होली (पहाड)", "festival", "all", 7, True, "", ("holi", "fagu purnima", "holi hills")),
)

FESTIVALS: tuple[Festival, ...] = tuple(
    sorted(
        (
            Festival(
                id=row[1], name=row[2], name_np=row[3], date=date.fromisoformat(row[0]),
                kind=row[4], scope=row[5], lead_days=int(row[6]), provisional=bool(row[7]),
                group=row[8], aliases=tuple(row[9]),
            )
            for row in _RAW_EVENTS
        ),
        key=lambda item: (item.date, item.id),
    )
)


def calendar_coverage() -> dict[str, Any]:
    return {
        "bs_years": list(CALENDAR_BS_YEARS),
        "from": min(item.date for item in FESTIVALS).isoformat(),
        "to": max(item.date for item in FESTIVALS).isoformat(),
        "official_through_bs": OFFICIAL_BS_MAX_YEAR,
        "provisional_bs_years": [year for year in CALENDAR_BS_YEARS if year > OFFICIAL_BS_MAX_YEAR],
        "sources": {str(year): text for year, text in CALENDAR_SOURCES.items()},
    }


def _norm(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


BS_LISTED_UNTIL = max(each.date for each in FESTIVALS)


def _exact_match(festival: Festival, query: str) -> bool:
    keys = {_norm(festival.id.replace("_", " ")), _norm(festival.name)}
    keys.update(_norm(alias) for alias in festival.aliases)
    return query in keys


def _text_match(festival: Festival, query: str) -> bool:
    text = _norm(
        " ".join(
            [festival.id.replace("_", " "), festival.name, festival.name_np, festival.group, *festival.aliases]
        )
    )
    words = [word for word in query.split() if word]
    return bool(words) and all(word in text for word in words)


def _validate_window(within_days: Any) -> int | None:
    if within_days is None:
        return None
    if isinstance(within_days, bool) or not isinstance(within_days, int) or not 0 <= within_days <= MAX_WINDOW_DAYS:
        raise NepalError(f"within_days must be between 0 and {MAX_WINDOW_DAYS}")
    return within_days


def upcoming_events(
    today: date,
    *,
    query: str | None = None,
    within_days: int | None = None,
    kind: str | None = None,
) -> list[Festival]:
    today = parse_ad(today)
    within_days = _validate_window(within_days)
    if kind is not None and kind not in FESTIVAL_KINDS:
        raise NepalError("kind must be one of: " + ", ".join(FESTIVAL_KINDS))
    q = _norm(query) if query is not None else ""
    if query is not None and not q:
        raise NepalError("query must not be empty")
    pool = [
        item for item in FESTIVALS
        if item.date >= today and (kind is None or item.kind == kind)
    ]
    if q:
        exact = [item for item in pool if _exact_match(item, q)]
        matched = exact if exact else [item for item in pool if _text_match(item, q)]
    else:
        matched = pool
    horizon = within_days if (within_days is not None or q) else DEFAULT_WINDOW_DAYS
    if horizon is not None:
        end = today + timedelta(days=horizon)
        matched = [item for item in matched if item.date <= end]
    return sorted(matched, key=lambda item: (item.date, item.id))


def today_events(today: date, *, kind: str | None = None) -> list[Festival]:
    today = parse_ad(today)
    if kind is not None and kind not in FESTIVAL_KINDS:
        raise NepalError("kind must be one of: " + ", ".join(FESTIVAL_KINDS))
    return sorted(
        [item for item in FESTIVALS if item.date == today and (kind is None or item.kind == kind)],
        key=lambda item: item.id,
    )


def public_holiday(day: date) -> str:
    """The name of a day that is off for everybody by the official list, or empty. An expected date is not enough, and neither is a day for some: an alarm that keeps quiet by mistake is worse than one that rings."""
    return next((each.name for each in FESTIVALS if each.date == day and each.scope == "all" and not each.provisional), "")


def next_public_holiday(after: date, comes: Any = lambda day: True) -> Festival | None:
    return next((each for each in FESTIVALS if each.date >= after and public_holiday(each.date) == each.name and comes(each.date)), None)


LONG_WEEKENDS = re.compile(r"\W*(?:(?:when|what|which|where) (?:are|is|do i have|will i have)|show(?: me)?|list|how many|are there(?: any)?|do i have(?: any)?|give me|which|what)? ?(?:the |my |our |all )*(?:next )?(?:long|bridge) (?:weekends?|days)(?: (?:are there|do i have|are coming|come|left))?"
                           r"(?: (?:in |of )?(?P<when>this year|next year|the new year|20\d\d))?(?P<one>,? (?:if|when|with|and) (?:i |we )?(?:only |just |have |get |am |are |is |off |free )*(?:on )?(?:the )?saturdays?(?: (?:only|off|free|is|are))*)?\W*", re.I)


def _is_off(each: Festival) -> bool:
    """Of the dates that are only expected, those that were days off in the last official list. The others are celebrated, and people work."""
    return not each.provisional or any(other.id == each.id and not other.provisional for other in FESTIVALS)


def long_weekends(text: str, today: date) -> str | None:
    """ "When are my long weekends in 2027?": the free days in a row, and where one day of leave joins two of them."""
    match = LONG_WEEKENDS.fullmatch(text.replace("’", "'"))
    if match is None:
        return None
    named = (match["when"] or "").lower()
    late = today.month == 12 and not named  # in December nobody asks about the last days of it
    year = int(named) if named.isdigit() else today.year + (late or named in ("next year", "the new year"))
    listed = {each.date: each for each in FESTIVALS if each.scope == "all" and _is_off(each)}
    big = [each for each in listed.values() if each.date.year == year and each.id in ("fulpati", "dashain")]
    if len(big) == 2:  # from Fulpati to the tika nobody works, also on a day between them that the list leaves out
        first_of_it = min(each.date for each in big)
        for ahead in range((max(each.date for each in big) - first_of_it).days):
            listed.setdefault(first_of_it + timedelta(days=ahead), next(each for each in big if each.id == "dashain"))
    if not any(each.year == year for each in listed) or year > max(BS_LISTED_UNTIL.year - 1, today.year):
        return f"The holidays of {year} are not in my calendar yet."
    rest = {5} if match["one"] else {5, 6}
    days = [date(year, 1, 1) + timedelta(days=each) for each in range(366) if (date(year, 1, 1) + timedelta(days=each)).year == year]
    free = {each for each in days if each.weekday() in rest or each in listed}

    def run(day: date, some: set[date]) -> tuple[date, date]:
        first = last = day
        while first - timedelta(days=1) in some:
            first -= timedelta(days=1)
        while last + timedelta(days=1) in some:
            last += timedelta(days=1)
        return first, last

    def named_days(first: date, last: date) -> str:
        some = [listed[each] for each in days if first <= each <= last and each in listed]
        return ", ".join(dict.fromkeys(re.sub(r" [(/].*", "", each.name) + ("*" if each.provisional else "") for each in some))

    def span(first: date, last: date) -> str:
        return f"{first:%a %-d %b} to {last:%a %-d %b}, {(last - first).days + 1} days"

    least = 2 if match["one"] else 3
    runs = sorted({run(each, free) for each in free & set(listed) if each >= today})
    found = [(first, f"- {span(first, last)}: {named_days(first, last)}") for first, last in runs if (last - first).days + 1 >= least]
    bridges = []
    for day in days:
        if day not in free and day > today and (first_last := run(day, free | {day}))[0] < day < first_last[1] and (first_last[1] - first_last[0]).days >= 3 and named_days(*first_last):
            bridges.append(f"- {day:%a %-d %b}: {span(*first_last)}, with {named_days(*first_last)}")
    lines = [f"Long weekends in {year}, with {'Saturday' if match['one'] else 'Saturday and Sunday'} off:", *(line for _first, line in found)] if found else [f"No long weekend by itself in {year}."]
    lines += ["One day of leave makes more of these:", *bridges[:10]] if bridges else []
    lines += ["* expected, the official list is not out yet"] if "*" in "".join(lines) else []
    return "\n".join([*lines, *([] if match["one"] else ["Is only Saturday off for you? Ask: long weekends with only Saturdays off"])])


_FREE = re.compile(r"\b(?:holiday|traffic|open|closed?|office|bank|shops?|school|leave|drive|get to|bus|take off|day off|busy|crowd\w*|be (?:in|at))\b", re.I)


def free_day_meant(text: str, today: date) -> str:
    """She called 1 January a public holiday in Nepal and planned the traffic by it."""
    if not _FREE.search(text) or not (found := re.search(rf"\b(today|tonight|tomorrow|{'|'.join(BS_WEEKDAYS_EN)})\b", text, re.I)):
        return ""
    said = found[1].lower()
    ahead = 0 if said in ("today", "tonight") else 1 if said == "tomorrow" else ((BS_WEEKDAYS_EN.index(said.capitalize()) - 1) % 7 - today.weekday() - 1) % 7 + 1
    day = today + timedelta(days=ahead)
    if day > BS_LISTED_UNTIL:
        return ""
    listed = [each for each in FESTIVALS if each.date == day and _is_off(each)]
    what = "; ".join(f"{each.name} ({'for ' + each.scope if each.scope != 'all' else 'for everybody'}{', expected' if each.provisional else ''})" for each in listed)
    return f"Sakura: from the calendar of Nepal, {day:%A %-d %B %Y}: " + (f"a holiday, {what}." if listed else "no public holiday" + (", and the weekly day off." if day.weekday() == 5 else ", so call it none.")) + " Use this only when it matters for the answer. The hours of a bank, an office or a shop are not in it: name none as certain and make up no rule, but say that they should ring or look."


def find_next_event(query: str, today: date) -> Festival:
    if not isinstance(query, str) or not query.strip():
        raise NepalError("festival name must not be empty")
    events = upcoming_events(today, query=query)
    if not events:
        raise NepalError(
            f"no upcoming festival or holiday matches {query.strip()!r}; "
            "try dashain, tihar, holi, chhath or maghe sankranti"
        )
    return events[0]


def event_summary(festival: Festival, today: date) -> dict[str, Any]:
    today = parse_ad(today)
    info = date_payload(festival.date)
    days_until = (festival.date - today).days
    alert_on = festival.date - timedelta(days=festival.lead_days)
    return {
        "id": festival.id,
        "name": festival.name,
        "name_np": festival.name_np,
        "date": festival.date.isoformat(),
        "weekday": info["weekday"],
        "weekday_np": info["weekday_np"],
        "bs": info["bs"],
        "bs_formatted": info["bs_formatted"],
        "bs_nepali": info["bs_nepali"],
        "bs_provisional": info["bs_provisional"],
        "kind": festival.kind,
        "scope": festival.scope,
        "group": festival.group or None,
        "aliases": list(festival.aliases),
        "provisional": festival.provisional,
        "lead_days": festival.lead_days,
        "alert_on": alert_on.isoformat(),
        "days_until": days_until,
        "in_lead_window": 0 <= days_until <= festival.lead_days,
        "is_today": days_until == 0,
    }


def build_calendar_payload(
    today: date,
    *,
    query: str | None = None,
    within_days: int | None = None,
    kind: str | None = None,
    today_only: bool = False,
) -> dict[str, Any]:
    today = parse_ad(today)
    within_days = _validate_window(within_days)
    q = _norm(query) if query is not None else ""
    if query is not None and not q:
        raise NepalError("query must not be empty")
    if kind is not None and kind not in FESTIVAL_KINDS:
        raise NepalError("kind must be one of: " + ", ".join(FESTIVAL_KINDS))
    horizon = None if q else (within_days if within_days is not None else DEFAULT_WINDOW_DAYS)
    if today_only:
        events: list[Festival] = []
    else:
        events = upcoming_events(today, query=query, within_days=within_days, kind=kind)
    today_items = today_events(today, kind=kind)
    if q:
        today_items = [
            item for item in today_items if _exact_match(item, q) or _text_match(item, q)
        ]
    info = date_payload(today)
    return {
        "as_of": today.isoformat(),
        "as_of_bs": info["bs"],
        "as_of_bs_formatted": info["bs_formatted"],
        "as_of_bs_nepali": info["bs_nepali"],
        "query": q or None,
        "kind": kind,
        "within_days": horizon,
        "today_only": bool(today_only),
        "today": [event_summary(item, today) for item in today_items],
        "count": len(events),
        "events": [event_summary(item, today) for item in events],
        "coverage": calendar_coverage(),
    }


def calendar_lines(output: dict[str, Any]) -> list[str]:
    info = date_payload(output["as_of"])
    lines = [
        f"Today: {output['as_of']} ({info['weekday']}) = {output['as_of_bs']} BS = {output['as_of_bs_formatted']}",
    ]
    if output.get("today"):
        names = ", ".join(item["name"] for item in output["today"])
        lines.append(f"Today in the Nepal calendar: {names}")
    else:
        lines.append("Today: no listed Nepal festival or public holiday.")
    if output.get("today_only"):
        return lines
    if output.get("query"):
        lines.append(f'Upcoming matching "{output["query"]}" (calendar BS 2083–2084):')
    else:
        lines.append(f"Upcoming in the next {many(output['within_days'], 'day')} (calendar BS 2083–2084):")
    events = output.get("events") or []
    if not events:
        lines.append("  (none)")
    for event in events:
        flags = []
        if event["provisional"]:
            flags.append("provisional date")
        if event["in_lead_window"]:
            flags.append("lead-up window")
        if event["is_today"]:
            flags.append("today")
        days = int(event["days_until"])
        when = "today" if days == 0 else ("tomorrow" if days == 1 else f"in {days} days")
        flag = f" — {', '.join(flags)}" if flags else ""
        lines.append(
            f"  {event['date']} {event['weekday'][:3]}  {event['name']} "
            f"[{event['kind']}, {event['scope']}] — {event['bs_formatted']} BS — {when}{flag}"
        )
    return lines


# ---------------------------------------------------------------------------
# Lead-up reminder planning


def plan_festival_reminder(
    query: str,
    *,
    days_before: int | None = None,
    time_text: str = "09:00",
    today: date | None = None,
    now: datetime | None = None,
    tz: Any = None,
) -> dict[str, Any]:
    local_tz = tz or datetime.now().astimezone().tzinfo
    if now is None:
        now_local = datetime.now(local_tz)
    elif now.tzinfo is None:
        now_local = now.replace(tzinfo=local_tz)
    else:
        now_local = now.astimezone(local_tz)
    day = parse_ad(today) if today is not None else now_local.date()
    event = find_next_event(query, day)
    if days_before is None:
        lead = event.lead_days
    else:
        if isinstance(days_before, bool) or not isinstance(days_before, int) or not 0 <= days_before <= 365:
            raise NepalError("days_before must be between 0 and 365")
        lead = days_before
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", str(time_text).strip())
    if not match:
        raise NepalError("time must be HH:MM in 24-hour format")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise NepalError("time must be between 00:00 and 23:59")
    reminder_date = event.date - timedelta(days=lead)
    local_due = datetime.combine(reminder_date, time(hour, minute), tzinfo=local_tz)
    if local_due <= now_local:
        raise NepalError(
            f"the {lead}-day lead reminder for {event.name} would be "
            f"{local_due.isoformat(timespec='minutes')}, which is already past; "
            "choose a smaller --days-before or a later festival"
        )
    info = date_payload(event.date)
    when = "today" if lead == 0 else f"in {many(lead, 'day')}"
    provisional = " — provisional date" if event.provisional else ""
    message = (
        f"{event.name} is {when} — {info['weekday']}, {format_ad_long(event.date)} "
        f"({info['bs_formatted']} BS{provisional})."
    )
    return {
        "event": event_summary(event, day),
        "days_before": lead,
        "time": f"{hour:02d}:{minute:02d}",
        "reminder_date": reminder_date.isoformat(),
        "due_local": local_due.isoformat(timespec="seconds"),
        "due_at": local_due.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "message": message,
    }


# ---------------------------------------------------------------------------
# Capabilities


def _date_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if args.get("bs_date"):
        effect = f"convert BS date {args['bs_date']} to Gregorian and Bikram Sambat forms"
    elif args.get("date"):
        effect = f"convert Gregorian date {args['date']} to a Bikram Sambat date"
    else:
        effect = "read today's Gregorian date and convert it to Bikram Sambat"
    return {"mutates": False, "effect": effect}


def _date_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if args.get("date") and args.get("bs_date"):
        raise CapabilityError("give either date or bs_date, not both")
    try:
        if args.get("bs_date"):
            year, month, day = parse_bs(args["bs_date"])
            ad = bs_to_ad(year, month, day)
            return date_payload(ad, input_kind="bs")
        if args.get("date"):
            return date_payload(parse_ad(args["date"]), input_kind="ad")
        return date_payload(city_today(), input_kind="today")
    except NepalError as exc:
        raise CapabilityError(str(exc)) from exc


def _date_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        ad = parse_ad(output["ad"])
        fresh = date_payload(ad, input_kind=output.get("input", "ad"))
    except (KeyError, TypeError, NepalError) as exc:
        return VerificationResult(False, f"date conversion output invalid: {exc}", {})
    if args.get("date"):
        try:
            expected = parse_ad(args["date"]).isoformat()
        except NepalError as exc:
            return VerificationResult(False, str(exc), {})
        if fresh["ad"] != expected:
            return VerificationResult(False, "converted AD date does not match the requested date", {})
    if args.get("bs_date"):
        try:
            year, month, day = parse_bs(args["bs_date"])
        except NepalError as exc:
            return VerificationResult(False, str(exc), {})
        if fresh["bs"] != bs_iso(year, month, day):
            return VerificationResult(False, "converted BS date does not match the requested date", {})
    if fresh != output:
        return VerificationResult(False, "date conversion changed during verification", {})
    return VerificationResult(
        True,
        f"AD {fresh['ad']} = BS {fresh['bs']} ({fresh['bs_formatted']}) checked",
        {"ad": fresh["ad"], "bs": fresh["bs"], "provisional": fresh["bs_provisional"]},
    )


def _date_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    provisional = " (provisional BS calendar)" if output.get("bs_provisional") else ""
    if output.get("input") == "bs":
        return (
            f"{output['bs']} BS ({output['bs_formatted']}) is {output['weekday']}, "
            f"{output['ad_long']}."
        )
    if output.get("input") == "today":
        return (
            f"Today is {output['weekday']}, {output['ad_long']} — "
            f"{output['bs']} BS = {output['bs_formatted']} ({output['bs_nepali']}){provisional}."
        )
    return (
        f"{output['ad']} ({output['weekday']}) is {output['bs']} BS = "
        f"{output['bs_formatted']} ({output['bs_nepali']}){provisional}."
    )


def _calendar_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if args.get("today_only"):
        effect = "read the local Nepal festival/holiday calendar for today"
    elif args.get("query"):
        effect = f"read the local Nepal festival/holiday calendar for {args['query']!r}"
    else:
        effect = "read the local Nepal festival/holiday calendar with lead-up windows"
    return {"mutates": False, "effect": effect}


def _calendar_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        return build_calendar_payload(
            city_today(),
            query=args.get("query"),
            within_days=args.get("within_days"),
            today_only=bool(args.get("today_only", False)),
        )
    except NepalError as exc:
        raise CapabilityError(str(exc)) from exc


def _calendar_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = parse_ad(output["as_of"])
        fresh = build_calendar_payload(
            today,
            query=args.get("query"),
            within_days=args.get("within_days"),
            today_only=bool(args.get("today_only", False)),
        )
    except (KeyError, TypeError, NepalError) as exc:
        return VerificationResult(False, f"calendar output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "Nepal calendar records changed during verification", {})
    return VerificationResult(
        True,
        f"{len(fresh['events'])} upcoming festivals and holidays and {len(fresh['today'])} today checked",
        {"count": len(fresh["events"]), "today": len(fresh["today"])},
    )


def _calendar_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    info = date_payload(output["as_of"])
    today_items = output.get("today") or []
    if output.get("today_only"):
        if today_items:
            names = " and ".join(item["name"] for item in today_items)
            return [
                f"Yes — today ({info['weekday']}, {info['ad_long']} · {info['bs_formatted']} BS) is {names}."
            ]
        return [
            f"No — today ({info['weekday']}, {info['ad_long']} · {info['bs_formatted']} BS) is not a listed "
            "Nepal public holiday or major festival."
        ]
    events = output.get("events") or []
    query = output.get("query")
    if query:
        if not events:
            return [
                f"No upcoming Nepal festival or holiday matches {query!r} in the local calendar "
                "(covers BS 2083–2084)."
            ]
        if len(events) == 1:
            event = events[0]
            days = int(event["days_until"])
            when = "today" if days == 0 else f"in {many(days, 'day')}"
            note = " The date is provisional." if event.get("provisional") else ""
            return [
                f"{event['name']} is on {event['weekday']}, "
                f"{format_ad_long(parse_ad(event['date']))} — {event['bs_formatted']} BS ({when}).{note}"
            ]
        lines = [f"Upcoming festivals matching {query!r}:"]
        for event in events[:5]:
            days = int(event["days_until"])
            when = "today" if days == 0 else f"in {many(days, 'day')}"
            note = " (provisional)" if event.get("provisional") else ""
            lines.append(
                f"- {event['name']} — {event['weekday']}, {format_ad_long(parse_ad(event['date']))} "
                f"({event['bs_formatted']} BS, {when}){note}"
            )
        if len(events) > 5:
            lines.append(f"... and {len(events) - 5} more.")
        return lines
    if not events:
        return [
            f"No listed Nepal festivals or holidays in the next {many(output['within_days'], 'day')} "
            "(calendar covers BS 2083–2084)."
        ]
    lines = []
    if today_items:
        names = ", ".join(item["name"] for item in today_items)
        lines.append(f"Today ({info['weekday']}, {info['bs_formatted']} BS): {names}.")
    lines.append(f"Upcoming Nepal festivals and holidays (next {many(output['within_days'], 'day')}):")
    for event in events[:8]:
        days = int(event["days_until"])
        when = "today" if days == 0 else f"in {many(days, 'day')}"
        flags = []
        if event.get("provisional"):
            flags.append("provisional")
        if event.get("in_lead_window"):
            flags.append("lead-up")
        flag = f" [{', '.join(flags)}]" if flags else ""
        lines.append(
            f"- {event['date']} ({event['weekday'][:3]}) {event['name']} — "
            f"{event['bs_formatted']} BS, {when}{flag}"
        )
    if len(events) > 8:
        lines.append(f"... and {len(events) - 8} more.")
    return lines


def nepal_capabilities() -> list[Capability]:
    date_spec = ArgSpec("str", "Gregorian (AD) date as YYYY-MM-DD", pattern=r"\d{4}-\d{2}-\d{2}", max_length=10)
    bs_spec = ArgSpec("str", "Bikram Sambat date as YYYY-MM-DD", pattern=r"\d{4}-\d{2}-\d{2}", max_length=10)
    return [
        Capability(
            id="nepal.date",
            description="Convert between Gregorian (AD) and Bikram Sambat (BS) dates and format both scripts.",
            args={"date": date_spec, "bs_date": bs_spec},
            risk=frozenset({"read"}),
            permission="read the local clock and the built-in BS calendar table",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_date_preview,
            run_fn=_date_run,
            verify_fn=_date_verify,
            timeout_s=5.0,
            on_shelf=True,
            examples=(
                ("what is today's nepali date", {}),
                ("what is the nepali date", {}),
                ("what is the nepali date today", {}),
                ("what is today in bikram sambat", {}),
                ("what is the bikram sambat date", {}),
                ("what is the bs date today", {}),
                ("what is today's bs date", {}),
                ("what is the date in bikram sambat", {}),
                ("what is today's bikram sambat date", {}),
                ("what is the nepali date for 2026-12-26", {"date": "2026-12-26"}),
                ("what is 2026-12-26 in nepali date", {"date": "2026-12-26"}),
                ("what is 2026-12-26 in bikram sambat", {"date": "2026-12-26"}),
                ("what is 2083-09-11 in english date", {"bs_date": "2083-09-11"}),
                ("what is 2083-09-11 in ad date", {"bs_date": "2083-09-11"}),
            ),
            phrases=("nepali date", "bikram sambat", "bs date"),
            answer_fn=_date_answer,
        ),
        Capability(
            id="nepal.calendar",
            description="Show upcoming Nepal festivals with lead-up windows from a local calendar.",
            args={
                "within_days": ArgSpec(
                    "int", "look ahead this many days (default 90; 0 means today only)",
                    min_value=0, max_value=MAX_WINDOW_DAYS,
                ),
                "query": ArgSpec(
                    "str", "festival name or keyword such as dashain, tihar or holi",
                    max_length=60, pattern=r".*\S.*",
                ),
                "today_only": ArgSpec("bool", "only check whether today is a listed festival"),
            },
            risk=frozenset({"read"}),
            permission="read the built-in local Nepal festival/holiday calendar",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_calendar_preview,
            run_fn=_calendar_run,
            verify_fn=_calendar_verify,
            timeout_s=5.0,
            on_shelf=True,
            examples=(
                ("what festivals are coming up", {}),
                ("what nepali festivals are coming up", {}),
                ("upcoming festivals in nepal", {}),
                ("upcoming holidays in nepal", {}),
                ("nepal festivals", {}),
                ("nepal holidays", {}),
                ("next festival in nepal", {}),
                ("is today a holiday in nepal", {"today_only": True}),
                ("is today a public holiday in nepal", {"today_only": True}),
                ("is today a festival in nepal", {"today_only": True}),
                ("what festival is today in nepal", {"today_only": True}),
                ("when is dashain", {"query": "dashain"}),
                ("when is tihar", {"query": "tihar"}),
                ("when is holi", {"query": "holi"}),
                ("when is chhath", {"query": "chhath"}),
                ("when is maha shivaratri", {"query": "maha shivaratri"}),
                ("when is buddha jayanti", {"query": "buddha jayanti"}),
                ("when is maghe sankranti", {"query": "maghe sankranti"}),
                ("when is gai jatra", {"query": "gai jatra"}),
                ("when is krishna janmashtami", {"query": "krishna janmashtami"}),
                ("when is new year in nepal", {"query": "nepali new year"}),
            ),
            phrases=("nepal festivals", "nepali calendar", "nepal calendar", "festival calendar"),
            answer_fn=_calendar_answer,
        ),
    ]
