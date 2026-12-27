"""The weather of a place outside Nepal. Its name tells the weather service where the owner may be going, so each request is approved, every time.

Two addresses, both of open-meteo.com: one finds the place, one has its forecast. Nothing is kept.
"""

import json
import re
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlencode

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .feeds import TOWNS, _days, _tail, _weather
from .verify import VerificationResult
from .webpage import WebError, fetch, site_of

FIND, FORECAST = "https://geocoding-api.open-meteo.com/v1/search?", "https://api.open-meteo.com/v1/forecast?"
NAME = r"[^\W\d_][\w .,'’-]{1,59}"


def _ask(address: str, get: Callable[[str], Any]) -> Any:
    try:
        page = get(address)
        if site_of(page.url) != site_of(address):
            raise CapabilityError(f"{site_of(address)} leads to another site")
        return json.loads(page.text)
    except WebError as exc:
        raise CapabilityError(str(exc)) from exc
    except ValueError as exc:
        raise CapabilityError(f"{site_of(address)} sent something in another form") from exc


def look(city: str, get: Callable[[str], Any] | None = None) -> dict[str, Any]:
    """`Paris`, or `Paris, Texas` when the first of that name is not the one."""
    get = get or fetch
    name, _, region = (part.strip() for part in city.partition(","))
    try:
        found = _ask(FIND + urlencode({"name": name, "count": 10, "language": "en", "format": "json"}), get).get("results") or []
        wanted = [each for each in found if not region or region.casefold() in " ".join(str(each.get(key, "")) for key in ("country", "country_code", "admin1")).casefold()]
        if not wanted:
            raise CapabilityError(f"the weather service knows no place called {city}")
        place = wanted[0]
        where = ", ".join(dict.fromkeys(str(place[key]) for key in ("name", "admin1", "country") if place.get(key)))
        days = _weather(_ask(FORECAST + urlencode({"latitude": f"{float(place['latitude']):.2f}", "longitude": f"{float(place['longitude']):.2f}", "timezone": "auto", "forecast_days": 7,
                                                   "daily": "temperature_2m_min,temperature_2m_max,precipitation_sum,weather_code"}), get))["days"]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise CapabilityError("the weather service sent something in another form") from exc
    return {"place": where, "days": days, "from": "open-meteo.com", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "problem": "",
            "others": [", ".join(filter(None, (each.get("name"), each.get("admin1"), each.get("country")))) for each in wanted[1:4]] if not region else []}


def lines(output: dict[str, Any]) -> list[str]:
    return [*_days(output["days"], city_today()), f"{output['place']}. {_tail(output)}", *(["Others of that name: " + "; ".join(output["others"])] if output["others"] else [])]


def _preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if args["city"].strip().title() in TOWNS:
        raise CapabilityError(f"{args['city']} is in Nepal: nepal.towns has its weather and tells nobody which town")
    return {"mutates": False, "on": "the web", "effect": f"ask open-meteo.com for the weather in {args['city']}", "leaves this computer": f"the name {args['city']}, to {site_of(FIND)} and {site_of(FORECAST)}"}


def _verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    ok = bool(output["days"]) and re.split(r"\W+", args["city"])[0] != ""
    return VerificationResult(ok, f"a forecast for {output['place']} came" if ok else "no forecast came")


def abroad_capabilities() -> list[Capability]:
    return [Capability(
        id="nepal.abroad", description="The weather for seven days in a city outside Nepal. The owner approves each city, because its name goes to a weather service.",
        args={"city": ArgSpec("str", "the city, with the country or state after a comma if there are several", required=True, pattern=NAME, max_length=60)},
        risk=frozenset({"external"}), always_approval=True, permission="send the name of this city to open-meteo.com, this once", idempotency="safe to retry", rollback="none: the name cannot be taken back",
        preview_fn=_preview, run_fn=lambda ctx, args: look(args["city"]), verify_fn=_verify, answer_fn=lambda ctx, args, output: lines(output), timeout_s=40.0, on_shelf=True,
        phrases=("weather in Paris", "forecast abroad", "will it rain in London", "weather for my trip"),
    )]
