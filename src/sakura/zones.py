"""The time zone of a place, by the name that people use: a country, a state or a large city, not only the one city after which a zone is called."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import TZPATH, ZoneInfo

from .feeds import TOWNS
from .system import timezone_names

_CITIES = {
    "Asia/Kolkata": "india delhi mumbai bombay bangalore bengaluru chennai madras hyderabad pune ahmedabad jaipur lucknow patna varanasi goa darjeeling siliguri gorakhpur",
    "Asia/Shanghai": "china beijing shenzhen guangzhou chengdu lhasa tibet wuhan",
    "Asia/Karachi": "islamabad lahore", "Asia/Tokyo": "osaka kyoto", "Asia/Seoul": "south_korea korea busan", "Asia/Pyongyang": "north_korea", "Asia/Ho_Chi_Minh": "vietnam hanoi saigon", "Asia/Dubai": "uae emirates abu_dhabi sharjah", "Asia/Riyadh": "mecca jeddah medina",
    "Asia/Qatar": "doha", "Asia/Yangon": "burma", "Asia/Colombo": "kandy", "Asia/Thimphu": "paro", "Asia/Bangkok": "chiang_mai phuket", "Asia/Jakarta": "java", "Asia/Makassar": "bali", "Asia/Jerusalem": "tel_aviv", "Asia/Kuala_Lumpur": "penang",
    "Europe/London": "uk united_kingdom england scotland wales great_britain britain manchester birmingham edinburgh glasgow liverpool oxford cambridge", "Europe/Berlin": "munich hamburg frankfurt cologne stuttgart", "Europe/Paris": "lyon marseille nice", "Europe/Madrid": "spain barcelona",
    "Europe/Lisbon": "portugal porto", "Europe/Rome": "milan naples venice florence", "Europe/Zurich": "geneva basel bern", "Europe/Brussels": "antwerp", "Europe/Amsterdam": "holland the_hague rotterdam", "Europe/Prague": "czech_republic", "Europe/Moscow": "saint_petersburg", "Europe/Kyiv": "kiev",
    "Europe/Warsaw": "krakow", "Europe/Istanbul": "ankara",
    "America/New_York": "boston washington washington_dc philadelphia miami atlanta florida massachusetts new_jersey pennsylvania east_coast baltimore", "America/Chicago": "texas dallas houston austin new_orleans minneapolis illinois", "America/Denver": "colorado salt_lake_city utah",
    "America/Phoenix": "arizona", "America/Los_Angeles": "california san_francisco seattle san_diego las_vegas silicon_valley west_coast", "America/Toronto": "montreal ottawa quebec", "America/Vancouver": "british_columbia", "America/Edmonton": "calgary", "America/Sao_Paulo": "rio rio_de_janeiro",
    "Pacific/Honolulu": "hawaii", "Australia/Sydney": "canberra new_south_wales", "Australia/Melbourne": "victoria", "Pacific/Auckland": "new_zealand wellington", "Africa/Johannesburg": "cape_town", "Africa/Nairobi": "mombasa", "Africa/Cairo": "alexandria",
    "Asia/Kathmandu": " ".join(["nepal", *(town.lower().replace(" ", "_") for town in TOWNS)]),
}


@lru_cache(maxsize=1)
def _countries() -> dict[str, list[str]]:
    """The zones of each country, from the table that comes with the zones of this computer. Empty where there is none."""
    for root in map(Path, TZPATH):
        try:
            names = dict(line.split("\t")[:2] for line in (root / "iso3166.tab").read_text(encoding="utf-8").splitlines() if line and not line.startswith("#"))
            found: dict[str, list[str]] = {}
            for line in (root / "zone.tab").read_text(encoding="utf-8").splitlines():
                if line and not line.startswith("#"):
                    code, _where, zone = line.split("\t")[:3]
                    found.setdefault(names.get(code, code).lower().replace(" ", "_"), []).append(zone)
            return found
        except (OSError, ValueError):
            continue
    return {}


def _same_clock(zones: list[str]) -> bool:
    now = datetime.now(timezone.utc)
    return len({tuple((now + timedelta(days=days)).astimezone(ZoneInfo(zone)).utcoffset() for days in (0, 91, 182, 273)) for zone in zones}) == 1


def of_place(said: str) -> str | None:
    """The zone, None when the place is not known. ValueError with a sentence for the owner when it has several."""
    wanted = "_".join(said.lower().replace(".", "").replace("-", " ").split()).removeprefix("the_")
    for zone, places in _CITIES.items():
        if wanted in places.split() and zone in timezone_names():
            return zone
    if wanted in ("usa", "us", "america", "united_states", "united_states_of_america", "states"):
        wanted = "united_states"
    zones = [each for each in _countries().get(wanted, []) if each in timezone_names()]
    if not zones:
        return None
    if _same_clock(zones):
        return zones[0]
    raise ValueError(f"{said.title() if said.islower() and len(said) > 3 else said.upper() if len(said) <= 3 else said} has more than one time. Name a city there.")
