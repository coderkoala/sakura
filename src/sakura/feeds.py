"""Feeds: weather and air in Kathmandu, weather in the towns of Nepal, exchange rates, headlines, and how long this Ubuntu is supported.

Each is off until the owner switches it on. A feed has one address, written here. What was asked never changes the address, so nothing
about the owner can go out with it. What came is kept, and a newer copy is fetched only when the kept one is too old.
"""

import html
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable
from xml.etree import ElementTree

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .instant_caps import CURRENCY
from .verify import VerificationResult
from .words import WEATHER, visible
from .webpage import WebError, fetch, site_of

ON = "feeds.on"
SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "fog", 48: "fog", 51: "light drizzle", 53: "drizzle", 55: "drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 80: "showers", 81: "showers", 82: "heavy showers", 95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail"}
# The US air quality index up to which this holds, and what to do.
AIR = ((50, "good", ""), (100, "moderate", ""), (150, "unhealthy for sensitive people", "a mask helps if your lungs are sensitive"), (200, "unhealthy", "wear a mask outside and do sports indoors"),
       (300, "very unhealthy", "stay in if you can, and wear a mask outside"), (float("inf"), "hazardous", "stay in and keep the windows shut"))


def _weather(data: Any) -> dict[str, Any]:
    day = data["daily"]
    rows = zip(day["time"], day["temperature_2m_min"], day["temperature_2m_max"], day["precipitation_sum"], day["weather_code"], strict=True)
    return {"days": [{"date": date.fromisoformat(when).isoformat(), "low": float(low), "high": float(high), "rain_mm": float(rain or 0), "sky": SKY.get(int(code), "unsettled")}
                     for when, low, high, rain, code in rows]}



# All of them are asked for each time, so that the request does not say where the owner is going.
TOWNS = {"Kathmandu": (27.70, 85.32), "Pokhara": (28.21, 83.99), "Chitwan": (27.68, 84.43), "Lumbini": (27.48, 83.28), "Butwal": (27.70, 83.45), "Nepalgunj": (28.05, 81.62), "Dhangadhi": (28.69, 80.59),
         "Biratnagar": (26.45, 87.27), "Dharan": (26.81, 87.28), "Janakpur": (26.73, 85.92), "Ilam": (26.91, 87.93), "Birgunj": (27.01, 84.88), "Gorkha": (28.00, 84.63), "Bandipur": (27.94, 84.41),
         "Nagarkot": (27.72, 85.52), "Dhulikhel": (27.62, 85.55), "Lukla": (27.69, 86.73), "Namche": (27.80, 86.71), "Jomsom": (28.78, 83.72), "Manang": (28.67, 84.02), "Jumla": (29.27, 82.18), "Syabrubesi": (28.16, 85.34)}


def _towns(data: Any) -> dict[str, Any]:
    return {"towns": {name: _weather(each)["days"] for name, each in zip(TOWNS, data, strict=True)}}


def _air(data: Any) -> dict[str, Any]:
    now = data["current"]
    return {"pm2_5": float(now["pm2_5"]), "index": int(now["us_aqi"]), "measured": datetime.fromisoformat(now["time"]).isoformat(timespec="minutes")}


def _rates(data: Any) -> dict[str, Any]:
    newest = max(data["data"]["payload"], key=lambda each: each["date"])
    rates = {row["currency"]["iso3"]: [float(row["buy"]) / int(row["currency"]["unit"]), float(row["sell"]) / int(row["currency"]["unit"])] for row in newest["rates"]}
    if not rates or not all(re.fullmatch(r"[A-Z]{3}", code) and 0 < buy <= sell for code, (buy, sell) in rates.items()):
        raise ValueError("no rates")
    return {"date": date.fromisoformat(newest["date"]).isoformat(), "rates": rates}


def _support(data: Any) -> dict[str, Any]:
    return {"cycles": {str(each["cycle"]): date.fromisoformat(each["eol"]).isoformat() for each in data if isinstance(each.get("eol"), str)}}


def _headlines(text: str) -> dict[str, Any]:
    """The newest of an RSS feed. Its words are somebody else's: plain text, cut short, and never followed."""
    if re.search(r"<!(?:DOCTYPE|ENTITY)", text, re.I):
        raise ValueError("not a plain feed")
    try:
        entries = list(ElementTree.fromstring(text.encode()).iter("item"))
    except ElementTree.ParseError as exc:
        raise ValueError("not a feed") from exc
    rows = []
    for each in entries[:30]:
        title, about = (" ".join(html.unescape(re.sub(r"<[^>]*>", " ", visible(each.findtext(name) or ""))).split()) for name in ("title", "description"))
        try:
            at = parsedate_to_datetime(each.findtext("pubDate") or "").astimezone(timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            continue
        if title:
            rows.append({"title": title[:200], "about": about[:300], "at": at})
    if not rows:
        raise ValueError("no news")
    return {"news": sorted(rows, key=lambda each: each["at"], reverse=True)[:10]}


@dataclass(frozen=True)
class Feed:
    about: str
    address: Callable[[date], str]
    read: Callable[[Any], dict[str, Any]]
    hours: int  # how long a copy is good
    plain: bool = False  # its text goes to `read`, and not JSON


_PLACE = "latitude=27.70&longitude=85.32&timezone=Asia%2FKathmandu"
FEEDS = {
    "weather": Feed("weather in Kathmandu for five days", lambda day: f"https://api.open-meteo.com/v1/forecast?{_PLACE}&daily=temperature_2m_min,temperature_2m_max,precipitation_sum,weather_code&forecast_days=5", _weather, 3),
    "towns": Feed("weather in 22 towns of Nepal for seven days", lambda day: "https://api.open-meteo.com/v1/forecast?latitude=" + ",".join(f"{north}" for north, _ in TOWNS.values()) + "&longitude=" + ",".join(f"{east}" for _, east in TOWNS.values())
                  + "&timezone=Asia%2FKathmandu&daily=temperature_2m_min,temperature_2m_max,precipitation_sum,weather_code&forecast_days=7", _towns, 3),
    "air": Feed("air in Kathmandu, fine dust", lambda day: f"https://air-quality-api.open-meteo.com/v1/air-quality?{_PLACE}&current=pm2_5,us_aqi", _air, 1),
    # The bank wants the days it should look at. Some days have no rates.
    "rates": Feed("exchange rates of Nepal Rastra Bank", lambda day: f"https://www.nrb.org.np/api/forex/v1/rates?page=1&per_page=10&from={day - timedelta(days=7)}&to={day}", _rates, 12),
    "support": Feed("until when each Ubuntu gets updates", lambda day: "https://endoflife.date/api/ubuntu.json", _support, 24 * 14),
    "news": Feed("headlines from Nepal, by Onlinekhabar", lambda day: "https://english.onlinekhabar.com/feed", _headlines, 1, plain=True),
    "world": Feed("headlines from the world, by the BBC", lambda day: "https://feeds.bbci.co.uk/news/world/rss.xml", _headlines, 1, plain=True),
}
FEED_OF = {"nepal.weather": "weather", "nepal.towns": "towns", "nepal.air": "air", "money.rates": "rates", "system.support": "support", "nepal.news": "news", "nepal.world_news": "world"}


class FeedError(ValueError):
    pass


def _get(db: Any, key: str, empty: Any) -> Any:
    row = db.conn.execute("SELECT value FROM session_state WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else empty


def _set(db: Any, key: str, value: Any) -> None:
    db.conn.execute("DELETE FROM session_state WHERE key = ?", (key,))
    if value:
        db.conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (key, json.dumps(value, ensure_ascii=False)))
    db.conn.commit()


_ASKS = {
    "weather": r"\bpani (?:parchha?|parcha|parla|aaucha)\b|\bmausam\b|पानी पर्|मौसम|\b(?:" + WEATHER + r"|forecast|(?:need|take|bring|carry|pack) (?:an|my|the) umbrella|will it (?:rain|snow)|going to (?:rain|snow)(?! \w+ (?:next|this|on|in)\b)|how (?:hot|cold|warm) (?:is|will)(?! (?:my|the|your|our|this|that)\b))\b|मौसम|पानी पर्छ",
    "air": r"\b(?:air quality|aqi|smog|air pollution)\b", "rates": r"\b(?:exchange rates?|(?:dollar|euro|usd|eur|inr) (?:rate|price))\b",
}


def _asks_nothing(question: str) -> bool:
    return bool(re.match(r"(?:please |can you |could you )*(?:remind|add|put|buy|note|write|save|tell \w+ that)\b", question.strip(), re.I)) and not re.search(r"\b(?:" + WEATHER + r"|forecast)\b", question, re.I)


def feed_for(question: str) -> str | None:
    """The feed that answers it. A place that no feed knows gets none."""
    if _asks_nothing(question):
        return None  # "remind me to take the umbrella" asks nothing
    found = next((name for name, words in _ASKS.items() if re.search(words, question, re.I)), None)
    if found == "weather" and any(re.search(rf"\b{town}\b", question, re.I) for town in TOWNS if town != "Kathmandu"):
        return "towns"
    place = re.search(r"\b(?:in|at|for|to) ([A-Z]\w+)", question)
    away = place and place[1].lower() not in ("kathmandu", "ktm", "nepal", "lalitpur", "patan", "bhaktapur", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    return None if away and found in ("weather", "air") else found


def weather_elsewhere(question: str) -> bool:
    """The weather of a place that no feed has: `nepal.abroad` asks the owner first."""
    return feed_for(question) is None and not _asks_nothing(question) and bool(re.search(_ASKS["weather"], question, re.I))


def is_on(db: Any, name: str) -> bool:
    return name in _get(db, ON, [])


def switch(db: Any, name: str, on: bool) -> None:
    """Switching off also forgets what came."""
    if name not in FEEDS:
        raise FeedError(f"there is no feed {name!r}. There are: {', '.join(FEEDS)}")
    _set(db, ON, sorted({*_get(db, ON, []), name} if on else {*_get(db, ON, [])} - {name}))
    if not on:
        _set(db, f"feeds.data.{name}", None)


def kept(db: Any, name: str) -> dict[str, Any] | None:
    return _get(db, f"feeds.data.{name}", None)


def is_fresh(db: Any, name: str, now: datetime) -> bool:
    copy = kept(db, name)
    return copy is not None and timedelta(0) <= now - datetime.fromisoformat(copy["at"]) < timedelta(hours=FEEDS[name].hours)


def load(db: Any, name: str, now: datetime, get: Callable[[str], Any] | None = None) -> dict[str, Any]:
    """The kept copy, or a new one when that is too old. When the site does not answer, an old copy is better than none, and says its age."""
    if not is_on(db, name):
        raise FeedError(f"The feed for {FEEDS[name].about} is off. It asks {site_of(FEEDS[name].address(now.date()))} and sends nothing about you. To switch it on: sakura feeds on {name}")
    if is_fresh(db, name, now):
        return {**kept(db, name), "problem": ""}
    address = FEEDS[name].address(city_today())
    try:
        page = (get or fetch)(address)
        if site_of(page.url) != site_of(address):
            raise WebError(f"{site_of(address)} leads to another site")
        data = FEEDS[name].read(page.text if FEEDS[name].plain else json.loads(page.text))
    except (WebError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        problem = str(exc) if isinstance(exc, WebError) else f"{site_of(address)} sent something in another form"
        if copy := kept(db, name):
            return {**copy, "problem": problem}
        raise FeedError(problem) from exc
    copy = {"at": now.isoformat(timespec="seconds"), "from": site_of(address), "data": data}
    _set(db, f"feeds.data.{name}", copy)
    return {**copy, "problem": ""}


# ---------------------------------------------------------------------------
# answers


def convert(data: dict[str, Any], amount: float, source: str, target: str) -> dict[str, Any]:
    """With the middle of buying and selling. A bank or a card takes more."""
    rates = {code: (buy + sell) / 2 for code, (buy, sell) in data["rates"].items()} | {"NPR": 1.0}
    if missing := [code for code in (source, target) if code not in rates]:
        raise FeedError(f"there is no rate for {', '.join(missing)}. There are: {', '.join(sorted(rates))}")
    out = {"amount": amount, "source": source, "target": target, "result": round(amount * rates[source] / rates[target], 2),
           "middle_rate": f"1 {source} = {rates[source] / rates[target]:.6g} {target}"}
    if "NPR" in (source, target) and source != target:  # a bank buys foreign money low and sells it high
        foreign = source if target == "NPR" else target
        buy, sell = data["rates"][foreign]
        out["at_the_bank"] = round(amount * buy, 2) if target == "NPR" else round(amount / sell, 2)
        out["bank_rate"] = f"1 {foreign} = {buy if target == 'NPR' else sell:g} NPR"
    return out


def release() -> str:
    """The number of this Ubuntu, or nothing."""
    try:
        facts = dict(line.split("=", 1) for line in Path("/etc/os-release").read_text().splitlines() if "=" in line)
    except OSError:
        return ""
    return facts.get("VERSION_ID", "").strip('"') if facts.get("ID", "").strip('"') == "ubuntu" else ""


def _tail(output: dict[str, Any]) -> str:
    got = datetime.fromisoformat(output["at"]).astimezone()
    return f"From {output['from']}, {got:%-d %B %H:%M}." + (f" This may be old: {output['problem']}." if output["problem"] else "")


def _days(rows: list[dict[str, Any]], today: date) -> list[str]:
    lines = []
    for each in rows:
        day = date.fromisoformat(each["date"])
        if day >= today:
            name = {0: "Today", 1: "Tomorrow"}.get((day - today).days, f"{day:%A}")
            lines.append(f"{name}: {each['low']:.0f} to {each['high']:.0f}°C, {each['sky']}" + (f", {each['rain_mm']:g} mm of rain" if each["rain_mm"] >= 0.5 else ""))
    return lines or ["The kept forecast has ended."]


def town_lines(output: dict[str, Any]) -> list[str]:
    wet = sum(each["rain_mm"] for each in output["days"][:3])
    return [*_days(output["days"], city_today()), *([f"{wet:g} mm of rain in three days: hill roads may be blocked. Ask before you go."] if wet >= 80 else []), f"{output['town']}. {_tail(output)}"]


def weather_lines(output: dict[str, Any]) -> list[str]:
    return [*_days(output["data"]["days"], city_today()), f"Kathmandu. {_tail(output)}"]


def air_lines(output: dict[str, Any]) -> list[str]:
    dust, index = output["data"]["pm2_5"], output["data"]["index"]
    _, name, advice = next(step for step in AIR if index <= step[0])
    return [f"The air in Kathmandu is {name}: index {index}, {dust:g} µg/m³ of fine dust (PM2.5)." + (f" {advice[0].upper()}{advice[1:]}." if advice else ""),
            f"A model's value for the area, for {output['data']['measured'][11:16]}, not a reading at your door. {_tail(output)}"]


def rate_lines(output: dict[str, Any]) -> list[str]:
    data, said = output["data"], output.get("converted")
    lines = [f"{said['amount']:,.2f} {said['source']} = {said['result']:,.2f} {said['target']} at the middle rate" + (f". The bank gives you {said['at_the_bank']:,.2f} {said['target']}" if "at_the_bank" in said else "") + ". A card takes more."] if said else \
        [f"1 {code} = {data['rates'][code][0]:g} to {data['rates'][code][1]:g} NPR" for code in ("USD", "EUR", "GBP", "AUD", "INR", "CNY", "JPY") if code in data["rates"]]
    return [*lines, f"Rates of {data['date']}. {_tail(output)}"]


def support_lines(output: dict[str, Any]) -> list[str]:
    ends = output["data"]["cycles"].get(output["release"])
    if not output["release"] or not ends:
        return ["I cannot say: " + ("this is not Ubuntu." if not output["release"] else f"Ubuntu {output['release']} is not in the list."), _tail(output)]
    days = (date.fromisoformat(ends) - city_today()).days
    return [f"Ubuntu {output['release']} " + (f"gets updates until {ends}, {days} days from now." if days >= 0 else f"has had no updates since {ends}. Upgrade it."), _tail(output)]


def news_lines(output: dict[str, Any]) -> list[str]:
    return [*(f"- {each['title']}" for each in output["data"]["news"]), _tail(output)]


def _switch_effect(given: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    feed = FEEDS[given["name"]]
    if ctx.records is None:
        raise CapabilityError("feeds are not available here")
    if is_on(ctx.records.db, given["name"]) == given["on"]:
        raise CapabilityError(f"the feed for {feed.about} is {'on' if given['on'] else 'off'} already")
    site = site_of(feed.address(city_today()))
    return {"mutates": True, "effect": f"switch on the feed for {feed.about}. Sakura then asks {site} when you want to know, and sends nothing about you" if given["on"] else f"switch off the feed for {feed.about}, and forget what came"}


def _switch_run(ctx: CapabilityContext, given: dict[str, Any]) -> dict[str, Any]:
    switch(ctx.records.db, given["name"], given["on"])
    return {"name": given["name"], "on": given["on"]}


def feed_capabilities() -> list[Capability]:
    def make(name: str, says: str, answer: Any, args: dict[str, ArgSpec], examples: Any, phrases: tuple[str, ...], more: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]) -> Capability:
        feed = FEED_OF[name]

        def risk(given: dict[str, Any], ctx: CapabilityContext) -> frozenset[str]:
            """Only a fetch goes out. A feed that is off answers that it is off."""
            asks = ctx.records is not None and is_on(ctx.records.db, feed) and not is_fresh(ctx.records.db, feed, datetime.now(timezone.utc))
            return frozenset({"external"}) if asks else frozenset()

        def run(ctx: CapabilityContext, given: dict[str, Any]) -> dict[str, Any]:
            if ctx.records is None:
                raise CapabilityError("feeds are not available here")
            try:
                output = load(ctx.records.db, feed, datetime.now(timezone.utc))
                return {**output, **more(output["data"], given)}
            except FeedError as exc:
                raise CapabilityError(str(exc)) from exc

        def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
            copy = kept(ctx.records.db, feed) or {}
            same = copy.get("data") == output["data"] and copy.get("at") == output["at"] and all(output[key] == value for key, value in more(output["data"], given).items())
            return VerificationResult(same, "this is what came and was kept" if same else "the kept copy is another one")

        return Capability(id=name, description=says, args=args, risk=frozenset({"read"}), dynamic_risk_fn=risk, permission=f"ask one fixed address for the {FEEDS[feed].about}, once you switched that on",
                          idempotency="safe to retry", rollback="none needed", run_fn=run, verify_fn=verify, answer_fn=lambda ctx, given, output: answer(output), timeout_s=25.0, on_shelf=True,
                          examples=examples, phrases=phrases,
                          preview_fn=lambda given, ctx: {"mutates": False, "effect": f"read the {FEEDS[feed].about}", "address": FEEDS[feed].address(city_today())})

    money = {"amount": ArgSpec("str", "how much, a number", pattern=r"\d[\d,]*(?:\.\d+)?", max_length=30), "source": ArgSpec("str", "from which currency, three letters", pattern=f"(?i:{CURRENCY})"),
             "target": ArgSpec("str", "into which currency, else NPR", pattern=f"(?i:{CURRENCY})")}

    def converted(data: dict[str, Any], given: dict[str, Any]) -> dict[str, Any]:
        if not given.get("source"):
            return {}
        try:
            amount = float(given.get("amount", "1").replace(",", ""))
        except ValueError as exc:
            raise FeedError("the amount is not a number") from exc
        if not 0 < amount < 1e15:
            raise FeedError("the amount has to be above zero")
        return {"converted": convert(data, amount, given["source"].upper(), given.get("target", "NPR").upper())}

    return [
        Capability(id="nepal.feed", description="Switch a feed on or off: weather, air, rates or news. Only when the owner asks for that, or says yes to it.",
                   args={"name": ArgSpec("str", "news is about Nepal, world is news of the world", required=True, choices=tuple(FEEDS)), "on": ArgSpec("bool", "on or off", required=True)}, risk=frozenset({"modify"}),
                   permission="let Sakura ask one fixed address", idempotency="look first whether it is still needed", rollback="switch it back the same way", preview_fn=_switch_effect, run_fn=_switch_run,
                   verify_fn=lambda ctx, given, output: VerificationResult(is_on(ctx.records.db, given["name"]) == given["on"], "looked at the setting"),
                   answer_fn=lambda ctx, given, output: f"The feed for {FEEDS[given['name']].about} is {'on. Ask again now' if given['on'] else 'off'}.", timeout_s=10.0, on_shelf=True,
                   phrases=("turn on the weather", "turn on the news", "switch on the feed", "turn off the news")),
        make("nepal.news", "The newest headlines from Nepal.", news_lines, {},
             (("what is the news", {}), ("read me the news", {}), ("what is in the news", {}), ("news from nepal", {}), ("show the headlines", {})), ("news", "headlines", "happening in Nepal"), lambda data, given: {}),
        make("nepal.world_news", "The newest headlines from the world.", news_lines, {},
             (("world news", {}), ("what is happening in the world", {}), ("read me the world news", {}), ("international news", {})), ("world news", "international"), lambda data, given: {}),
        make("nepal.weather", "The weather in Kathmandu for the coming days.", weather_lines, {},
             (("how is the weather", {}), ("what is the weather", {}), ("will it rain tomorrow", {}), ("do I need an umbrella", {})), ("weather", "forecast", "rain", "go outside"), lambda data, given: {}),
        make("nepal.towns", "The weather in a town of Nepal other than Kathmandu, for seven days, such as before a trip.", town_lines,
             {"town": ArgSpec("str", "which town", required=True, choices=tuple(TOWNS))}, (("how is the weather in Pokhara", {"town": "Pokhara"}), ("will it rain in Chitwan", {"town": "Chitwan"})),
             ("weather", "forecast", "trip", "travel"), lambda data, given: {"town": given["town"], "days": data["towns"][given["town"]]}),
        make("nepal.air", "The air outside in Kathmandu: fine dust, whether a mask helps, and whether sports outside are fine.", air_lines, {},
             (("how is the air", {}), ("do I need a mask today", {}), ("what is the air quality", {})), ("air quality", "pollution", "smog", "jogging", "running", "cycling", "go outside"), lambda data, given: {}),
        make("money.rates", "Exchange rates of Nepal Rastra Bank, and amounts in another currency.", rate_lines, money,
             (("what is the dollar rate", {}), ("exchange rates", {}), ("convert 100 USD to NPR", {"amount": "100", "source": "usd", "target": "npr"}),
              ("how much is 100 USD in NPR", {"amount": "100", "source": "usd", "target": "npr"}), ("100 USD in NPR", {"amount": "100", "source": "usd", "target": "npr"})), ("exchange rate", "dollar", "dollars", "euros", "in rupees", "currency"), converted),
        make("system.support", "Until when this Ubuntu gets updates.", support_lines, {},
             (("how long is this ubuntu supported", {}), ("when does my ubuntu reach end of life", {})), ("end of life",), lambda data, given: {"release": release()}),
    ]
