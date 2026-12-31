"""Questions with one exact answer, from what is kept here or by counting. No model, and nothing is changed. None whenever a question is not plain."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, available_timezones
from decimal import Decimal
from fractions import Fraction
from math import acos, cos, degrees, isqrt, radians, sin, tan
from typing import Any

from .later import Pattern
from .feeds import TOWNS
from .said import figure, number, things

_N = r"(?:\d[\d,]*(?:\.\d+)?|[a-z]+(?:[ -][a-z]+){0,5}?)"
_LEAD = r"(?:(?:what is|how much is|calculate|work out|tell me) )?(?:the )?"
_OPS = {"plus": "+", "+": "+", "and": "+", "minus": "-", "-": "-", "times": "*", "multiplied by": "*", "x": "*", "*": "*", "divided by": "/", "over": "/", "/": "/"}
_OP = r"(?:plus|minus|times|multiplied by|divided by|[+*/x-])"
_CHAIN = Pattern(rf"{_LEAD}(?P<sum>{_N}(?: {_OP} {_N}){{2,8}})")
_PART = Pattern(rf"{_LEAD}(?P<part>half|(?:a |one )?(?:third|quarter)|three quarters|two thirds|double|twice) (?:of )?(?P<n>{_N})")
_PARTS = {"half": Fraction(1, 2), "third": Fraction(1, 3), "quarter": Fraction(1, 4), "three quarters": Fraction(3, 4), "two thirds": Fraction(2, 3), "double": Fraction(2), "twice": Fraction(2)}
_ROOT = Pattern(rf"{_LEAD}square root of (?P<n>{_N})")
_SQUARE = Pattern(rf"{_LEAD}(?P<n>{_N}) squared")
_SPLIT = Pattern(rf"(?:(?:split|divide|share) (?P<n>{_N})|what is (?P<n2>{_N}) split)(?: rupees)? (?:between|among|by|into|for|with) (?:the )?(?P<k>{_N})(?: (?:of us|people|persons|friends|parts|ways))?")
_TIP = Pattern(rf"(?:{_LEAD}tip (?:on|for) (?P<n>{_N})(?: rupees)? (?:at|with) (?P<p>{_N}) per ?cent|{_LEAD}(?:an? )?(?P<p2>{_N}) per ?cent tip (?:on|for) (?P<n2>{_N})(?: rupees)?)")
_TALL = Pattern(rf"(?:(?:what|how much|how many centimet(?:er|re)s) is |convert )?(?P<f>{_N}) (?:feet|foot)(?: and)? (?P<i>{_N})(?: inch(?:es)?)?(?: (?:in|to|into) (?P<to>centimet(?:er|re)s?|cm|met(?:er|re)s?))?")
_BETWEEN = Pattern(r"how many days (?:are there |is it |are )?(?:between|from) (?P<a>.+?) (?:and|to|until|till) (?P<b>.+)")
_WEEKDAY = Pattern(r"(?:what|which) (?:day|weekday|day of the week) (?:is|was|will be|does) (?P<day>.+?)(?: fall on| on| be)?")
_WEEK = Pattern(r"(?:what|which) (?:week(?: number)?(?: of the year)?) (?:is it|is this|are we in)|what is the week number")
_SPENT = Pattern(r"how much (?:money )?(?:did i spend|have i spent)(?: on (?P<what>[a-z][a-z' -]*?))?(?: (?P<when>today|yesterday|this week|last week|this month|last month|this year))?")
_ALL_OWED = Pattern(r"how much (?:money )?(?:(?P<mine>do i owe)|(?:am i owed|is owed to me|do (?:people|others|they) owe me))(?: (?:in total|altogether|in all|overall|now))*")
_ON_LIST = Pattern(r"(?:is|are) (?:there )?(?:the |any |some )?(?P<what>[a-z][a-z' -]*?) (?:already )?on (?:the|my|our) (?P<name>[a-z][\w' -]*? )?list(?: already)?|do i (?:already )?have (?P<what2>[a-z][a-z' -]*?) on (?:the|my|our) (?P<name2>[a-z][\w' -]*? )?list")
_FROM_SHOP = Pattern(r"(?:do (?:we|i) need (?:anything|something)|what do (?:we|i) need|is there anything (?:we|i) need)(?: (?:to (?:buy|get)))? (?:from|at) (?:the )?(?:store|shops?|supermarket|market|grocery store|grocer'?s?)")
_WHEN_IS = Pattern(r"(?:what time|when) (?:is|are) (?:my |the |our )(?P<what>[a-z][a-z' -]*?)(?: (?P<day>(?:on |this |next )?(?:today|tomorrow|[a-z]+day)))?|(?:who|whom) (?:am i|are we) (?:having |meeting for |going to )?(?P<what2>[a-z][a-z' -]*?) with(?: (?P<day2>(?:on |this |next )?(?:today|tomorrow|[a-z]+day)))?")


_SUN = Pattern(r"(?:what time|when) (?:is|will be|was) (?:the )?(?:sun ?)(?P<way>rise|set)(?P<rest>.*)|(?:what time|when) (?:does|will) the sun (?P<way2>rise|set|come up|go down)(?P<rest2>.*)")
_SUN_WHERE = Pattern(r"(?: (?P<day>today|tomorrow))?(?: in (?P<town>[a-z]+))?(?: (?P<day2>today|tomorrow))?")


def _plain(text: str) -> str:
    said = " ".join(re.sub(r"[?!]|[.,](?!\d)", " ", text.lower().replace("’", "'")).split())
    said = re.sub(r"\b(what|when|who|where)'s\b", r"\1 is", said)
    return re.sub(r"^(?:and|so|please|okay|ok|hey|(?:can|could) you(?: please)?(?: tell me)?) | please$", "", said)


def _count(said: str | None) -> Fraction | None:
    if not said:
        return None
    if re.fullmatch(r"\d[\d,]*(?:\.\d+)?", said):
        return Fraction(said.replace(",", ""))
    whole = number(said.replace("-", " "))
    return None if whole is None else Fraction(whole)


_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_FULL_DATE = Pattern(rf"\b(?:(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<m>{'|'.join(_MONTHS)}),? (?P<y>\d{{4}})|(?P<m2>{'|'.join(_MONTHS)}) (?P<d2>\d{{1,2}})(?:st|nd|rd|th)?,? (?P<y2>\d{{4}}))\b", re.I)
_AGO = Pattern(r"(?:and )?how (?:long|many years) ago (?:is|was) (?P<what>.+)")


def how_long_ago(text: str, answer: str, today: date) -> str | None:
    """"How long ago is that?", after an answer with one date in it. "Just over a month short of 74 years" was five months."""
    if not (match := _AGO.fullmatch(_plain(text))):
        return None
    source = answer if match["what"] in ("that", "this", "it") else text
    days = set()
    for each in _FULL_DATE.finditer(source):
        try:
            days.add(date(int(each["y"] or each["y2"]), _MONTHS.index((each["m"] or each["m2"]).lower()) + 1, int(each["d"] or each["d2"])))
        except ValueError:
            return None
    if len(days) != 1 or (day := days.pop()) > today:
        return None
    months = (today.year - day.year) * 12 + today.month - day.month - (today.day < day.day)
    years, months = divmod(months, 12)
    if not years and not months:
        gone = (today - day).days
        return "That is today." if not gone else f"{gone} day{'' if gone == 1 else 's'} ago."
    parts = [f"{count} {unit}{'' if count == 1 else 's'}" for count, unit in ((years, "year"), (months, "month")) if count]
    return f"{' and '.join(parts)} ago."


_WORDS = r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|and)(?:[ -]|\b))+(?<!and )"
_AMOUNT = rf"(?:\d[\d,]*(?:\.\d+)?|{_WORDS}|nothing)"
_PAID = Pattern(rf"\b(?P<who>(?:my )?[a-z]+?)(?: (?:who|has|have|had|already))* paid (?:the )?(?P<n>{_AMOUNT})")
_DAY_OR_MONTH = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|january|february|march|april|june|july|august|september|october|november|december|today|yesterday|tomorrow|dinner|lunch|taxi"
_NO_NAME = {"who", "he", "she", "they", "we", "it", "that", "nobody", "everybody", "everyone", "each", "you", "one", "and", "is", "was", "be", "been", "already"}


def settled(text: str) -> str | None:
    """Who pays whom after "split 1950 between Hari who paid 1200, Mina who paid 450 and me who paid 300". A model gave the direction the wrong way round."""
    plain = _plain(text)
    if not re.search(r"\b(?:split|share|divide|settle|who owes|owes? who|pays? who)", plain) or "percent" in plain or "%" in plain:
        return None
    if any(not re.match(r"(?:please )?(?:split|share|divide|settle|tell|show|calculate|work out|who|how|what|can)\b", each, re.I) for each in things(text)):
        return None  # and something else is to be done
    paid: dict[str, Fraction] = {}
    rest = plain
    for match in _PAID.finditer(plain):
        who = "you" if match["who"] in ("i", "me") else match["who"]
        amount = Fraction(0) if match["n"] == "nothing" else _count(match["n"].strip())
        if amount is None or who in paid or who in _NO_NAME - {"you"}:
            return None
        paid[who] = amount
        rest = rest.replace(match[0], " ", 1)
    if len(paid) < 2 and not (paid and re.search(r"\b(?:between|among)\b", rest)):
        return None
    if group := re.search(r"\b(?:between|among|with) (.+?)(?: and tell\b| and who\b| who owes\b| how much\b|$)", rest):  # who paid nothing is only named
        named = [each for each in re.split(r"\s+(?:and )?|,", re.sub(r"\brupees\b|\bthe\b|\bof us\b|\bequally\b|\bevenly\b", " ", group[1])) if each]
        for each in named:
            each = "you" if each in ("me", "i", "myself") else each
            if each in ("us", "them", "people", "friends") or re.search(r"\d", each) or number(each) is not None:
                return None  # more people than are named: the model asks
            if each not in _NO_NAME - {"you"} and each not in ("my",):
                paid.setdefault(each, Fraction(0))
    total = sum(paid.values(), Fraction(0))
    said_total = re.search(rf"\b(?:split|share|divide)(?: the| a)?(?: bill of)? ({_AMOUNT})", rest)
    if said_total and _count(said_total[1].strip()) != total or not total or len(paid) > 12:
        return None
    left = rest.replace(said_total[0], " ", 1) if said_total else rest
    if re.search(r"\d", left) or any(re.search(rf"\b(?:{_DAY_OR_MONTH})\b", who) for who in paid):
        return None  # a number that was not understood, or a day
    if (ways := re.search(r"\b(two|three|four|five|six|seven|eight|nine|ten)\b", left)) and number(ways[1]) != len(paid):
        return None
    share = total / len(paid)
    name = lambda who: who if who == "you" else f"your {who[3:]}" if who.startswith("my ") else who.title()  # noqa: E731
    money_of = lambda value: _figure(value) if value.denominator == 1 else f"about {round(value):,}"  # noqa: E731
    gets = sorted(((amount - share, who) for who, amount in paid.items() if amount > share), reverse=True)
    gives = sorted(((share - amount, who) for who, amount in paid.items() if amount < share), reverse=True)
    if not gives:
        return f"Nobody owes anything: everyone paid {money_of(share)} rupees."
    out = []
    while gives and gets:
        (less, giver), (more, getter) = gives[0], gets[0]
        moved = min(less, more)
        out.append(f"{name(giver)} {'pay' if giver == 'you' else 'pays'} {name(getter)} {money_of(moved)}")
        gives = [(less - moved, giver), *gives[1:]] if less > moved else gives[1:]
        gets = [(more - moved, getter), *gets[1:]] if more > moved else gets[1:]
    told = out[0] if len(out) == 1 else f"{', '.join(out[:-1])} and {out[-1]}"
    return f"Each share is {money_of(share)} rupees. {told[:1].upper()}{told[1:]}."


def _figure(value: Fraction) -> str:
    if value.denominator == 1:
        return f"{value.numerator:,}"
    shown = f"{float(value):,.2f}".rstrip("0").rstrip(".")
    return shown if Fraction(shown.replace(",", "")) == value else f"about {shown}"


def _day(said: str, today: date) -> date | None:
    from .told import day_told

    said = re.sub(r"^(?:on|this) ", "", said.strip())
    return {"yesterday": today - timedelta(days=1), "today": today}.get(said) or day_told(said, today)


def _chain(said: str) -> str | None:
    """Several signs in a row, with times and divided before plus and minus."""
    parts = re.split(rf" ({_OP}) ", said)
    counts, signs = [_count(each) for each in parts[::2]], [_OPS[each] for each in parts[1::2]]
    if any(each is None for each in counts):
        return None
    terms: list[Fraction] = [counts[0]]  # type: ignore[list-item]
    for sign, value in zip(signs, counts[1:], strict=True):
        if sign == "/" and not value:
            return "Nothing can be divided by zero."
        if sign in "*/":
            terms[-1] = terms[-1] * value if sign == "*" else terms[-1] / value  # type: ignore[operator]
        else:
            terms.append(value if sign == "+" else -value)  # type: ignore[arg-type,operator]
    return f"That is {_figure(sum(terms, Fraction(0)))}."


def reckoned(text: str, today: date) -> str | None:
    """What is only counted: "half of 750", "split 3400 between four people", "what day is March 15"."""
    said = _plain(text)
    if match := _PART.fullmatch(said):
        value = _count(match["n"])
        return None if value is None else f"{match['part'][:1].upper()}{match['part'][1:]}{'' if match['part'] in ('double', 'twice') else ' of'} {_figure(value)} is {_figure(value * _PARTS[re.sub(r'^(?:a|one) ', '', match['part'])])}."
    if match := _ROOT.fullmatch(said):
        value = _count(match["n"])
        if value is None:
            return None
        exact = isqrt(value.numerator) if value.denominator == 1 else 0
        return f"The square root of {_figure(value)} is {f'{exact:,}' if exact * exact == value else f'about {float(value) ** 0.5:,.3f}'}."
    if (match := _SQUARE.fullmatch(said)) and (value := _count(match["n"])) is not None:
        return f"{_figure(value)} squared is {_figure(value * value)}."
    if match := _SPLIT.fullmatch(said):
        value, ways = _count(match["n"] or match["n2"]), _count(match["k"])
        return None if value is None or not ways or ways.denominator != 1 or ways < 2 else f"{_figure(value)} between {_figure(ways)} is {_figure(value / ways)} each."
    if match := _TIP.fullmatch(said):
        value, share = _count(match["n"] or match["n2"]), _count(match["p"] or match["p2"])
        return None if value is None or share is None else f"The tip is {_figure(value * share / 100)}, and {_figure(value * (100 + share) / 100)} together."
    if match := _TALL.fullmatch(said):
        feet, inches = _count(match["f"]), _count(match["i"])
        if feet is None or inches is None or inches >= 12:
            return None
        centimetres = float(feet * 12 + inches) * 2.54
        return f"{_figure(feet)} feet {_figure(inches)} is {f'{centimetres / 100:.2f} metres' if (match['to'] or 'c').startswith('m') else f'{centimetres:.0f} centimetres'}."
    if (match := _CHAIN.fullmatch(said)) and (total := _chain(match["sum"])):
        return total
    if match := _BETWEEN.fullmatch(said):
        first, last = _day(match["a"], today), _day(match["b"], today)
        if first is None or last is None:
            return None
        if last < first:
            try:
                last = last.replace(year=last.year + 1)
            except ValueError:
                return None
        days = (last - first).days
        return f"{days} day{'' if days == 1 else 's'}, from {first:%A} {first.day} {first:%B %Y} to {last:%A} {last.day} {last:%B %Y}." if days >= 0 else None
    if match := _WEEKDAY.fullmatch(said):
        if re.fullmatch(r"(?:it|today|tomorrow|yesterday|this|that)(?: .*)?|.*day", match["day"]) or (day := _day(match["day"], today)) is None:
            return None
        return f"{day.day} {day:%B %Y} is a {day:%A}."
    if _WEEK.fullmatch(said):
        monday = today - timedelta(days=today.weekday())
        return f"It is week {today.isocalendar().week}, from Monday {monday.day} {monday:%B}."
    return None


def sun(day: date, north: float, east: float, hours: float) -> tuple[time, time]:
    """Sunrise and sunset by the equations of NOAA, to about a minute, for a place where the sun rises and sets every day. `hours`: the clock there, ahead of UTC."""
    turn = 2 * 3.141592653589793 / (366 if day.year % 4 == 0 and (day.year % 100 or day.year % 400 == 0) else 365) * (day.timetuple().tm_yday - 1)
    clock_off = 229.18 * (0.000075 + 0.001868 * cos(turn) - 0.032077 * sin(turn) - 0.014615 * cos(2 * turn) - 0.040849 * sin(2 * turn))
    tilt = 0.006918 - 0.399912 * cos(turn) + 0.070257 * sin(turn) - 0.006758 * cos(2 * turn) + 0.000907 * sin(2 * turn) - 0.002697 * cos(3 * turn) + 0.00148 * sin(3 * turn)
    half = degrees(acos(cos(radians(90.833)) / (cos(radians(north)) * cos(tilt)) - tan(radians(north)) * tan(tilt)))
    up, down = (round(720 - 4 * (east + way * half) - clock_off + hours * 60) for way in (1, -1))
    return time(up // 60, up % 60), time(down // 60, down % 60)


_PERCENT = Pattern(rf"{_LEAD}(?P<p>{_N}) ?(?:%|per ?cent) of (?P<n>{_N})")
_MEASURE = Pattern(rf"(?:(?:what|how much) is |convert )?(?P<n>-?{_N}) ?(?:degrees )?(?P<a>[a-z]+) (?:in|to|into) (?:degrees )?(?P<b>[a-z]+)|how many (?P<b2>[a-z]+) (?:is|are) (?P<n2>{_N}) (?P<a2>[a-z]+)")


def measured(text: str) -> str | None:
    """ "15% of 80" and "10 km in miles", for those who may use none of the tools."""
    from .instant_caps import _convert_units

    said = _plain(text)
    if match := _PERCENT.fullmatch(said):
        share, value = _count(match["p"]), _count(match["n"])
        return None if share is None or value is None else f"{_figure(share)}% of {_figure(value)} is {_figure(value * share / 100)}."
    if match := _MEASURE.fullmatch(said):
        told, a, b = match["n"] or match["n2"], match["a"] or match["a2"], match["b"] or match["b2"]
        value = _count(told.removeprefix("-"))
        made = None if value is None else _convert_units(Decimal(value.numerator) / value.denominator * (-1 if told.startswith("-") else 1), a, b)
        return None if made is None else f"{told} {a} is {_figure(Fraction(made))} {b}."
    return None


def sunset(text: str, today: date) -> str | None:
    """ "What time is sunset", for the town of the weather or one that is named. Mountains around it are not counted."""
    match = _SUN.fullmatch(_plain(text))
    where = _SUN_WHERE.fullmatch(match["rest"] if match["way"] else match["rest2"]) if match else None
    town = (where["town"] or "kathmandu").capitalize() if where else ""
    if not match or not where or town not in TOWNS or where["day"] and where["day2"]:
        return None
    tomorrow = "tomorrow" in (where["day"], where["day2"])
    up, down = sun(today + timedelta(days=tomorrow), *TOWNS[town], 5.75)
    rises = (match["way"] or match["way2"]) in ("rise", "come up")
    return f"The sun {'rises' if rises else 'sets'} at about {up if rises else down:%-H:%M} in {town}{' tomorrow' if tomorrow else ' today'}."


_MIDNIGHT = re.compile(r"how (?:long|much time|many (?:hours|minutes))(?: is it| is there| do (?:i|we) have| is left| are left)?(?: left)? (?:until|till|til|to|before) (?:midnight|the new year|(?:the )?year ends)", re.I)
_MIDNIGHT_THERE = re.compile(r"(?:when|what time) (?:is it|is|will it be|does) (?:midnight|(?:the )?new year(?:'s)?)(?: (?:start|begin))? in (?P<city>[a-z][a-z .'-]{1,30}?)(?: for (?:me|us)| (?:in )?(?:my|our) time| here)?", re.I)


def midnight(text: str, now: datetime) -> str | None:
    """How long until midnight, and when it is midnight somewhere else, on the clock here. `now` has its zone."""
    plain = " ".join(text.split()).strip(" ?!.")
    if match := _MIDNIGHT.fullmatch(plain):
        end = datetime.combine(now.date() + timedelta(days=1), time(), now.tzinfo)
        if "year" in match[0].lower() and (now.month, now.day) != (12, 31):
            return None
        hours, minutes = divmod(int((end.timestamp() - now.timestamp()) // 60), 60)
        said = " and ".join(f"{many} {name}{'' if many == 1 else 's'}" for many, name in ((hours, "hour"), (minutes, "minute")) if many) or "Less than a minute"
        return f"{said} until midnight. It is {now:%H:%M}."
    if match := _MIDNIGHT_THERE.fullmatch(plain):
        city = re.sub(r"[ .'-]+", "_", match["city"].strip().lower())
        found = [name for name in sorted(available_timezones()) if name.count("/") and name.rsplit("/", 1)[1].lower() == city and not name.startswith(("Etc/", "posix/", "right/"))]
        if not found or "year" in match[0].lower() and (now.month, now.day) not in ((12, 31), (1, 1)):
            return None
        there = now.astimezone(ZoneInfo(found[0]))
        turn = datetime.combine(there.date() + timedelta(days=1), time(), there.tzinfo)
        if "year" in match[0].lower() and (turn.month, turn.day) != (1, 1):
            return None
        here = turn.astimezone(now.tzinfo)
        return f"The next midnight in {match['city'].strip().title()} is at {here:%H:%M} your time on {here:%A} {here.day} {here:%B}."
    return None


def window(when: str, today: date) -> tuple[date, date]:
    monday, first = today - timedelta(days=today.weekday()), today.replace(day=1)
    before = first - timedelta(days=1)
    return {"today": (today, today), "yesterday": (today - timedelta(days=1),) * 2, "this week": (monday, today), "last week": (monday - timedelta(days=7), monday - timedelta(days=1)),
            "this month": (first, today), "last month": (before.replace(day=1), before), "this year": (today.replace(month=1, day=1), today)}[when]


def spent(text: str, rows: Iterable[dict[str, Any]], today: date) -> str | None:
    """ "How much did I spend yesterday" and "how much did I spend on lunch this month". None for a thing that is under no expense: a model may know what counts as food."""
    match = _SPENT.fullmatch(_plain(text))
    if not match or not match["what"] and match["when"] in (None, "today", "this week", "this month"):  # those have their answer already
        return None
    when = match["when"] or "this month"
    first, last = window(when, today)
    asked = set((match["what"] or "").split()) - {"the", "my", "a", "an", "our"}
    sums: dict[str, float] = {}
    for each in rows:
        if first.isoformat() <= str(each["spent_on"]) <= last.isoformat() and asked <= set(re.findall(r"[\w'-]+", f"{each['note'] or ''} {each.get('category') or ''}".lower())):
            sums[each["currency"]] = sums.get(each["currency"], 0) + float(each["amount"])
    if not sums:
        return None if asked else f"No spending is written down for {when}."
    money = " and ".join(f"{figure(sums[each], each)} {'rupees' if each == 'NPR' else each}" for each in sorted(sums, key=lambda name: name != "NPR"))
    return f"{money[:1].upper()}{money[1:]}{' for ' + match['what'] if match['what'] else ''} {when}."


def owed(text: str, rows: Iterable[dict[str, Any]]) -> str | None:
    """ "How much do I owe": all of it, and to whom. One currency only, else a model has to tell it."""
    if not (match := _ALL_OWED.fullmatch(_plain(text))):
        return None
    mine = match["mine"] is not None
    sums: dict[str, float] = {}
    for each in rows:
        fields = each["fields"]
        if fields.get("direction") == ("by me" if mine else "to me") and (each.get("open_amount") or 0) > 0:
            if fields.get("currency", "NPR") != "NPR":
                return None
            name = str(fields.get("who") or each["title"])
            sums[name] = sums.get(name, 0) + float(each["open_amount"])
    if not sums:
        return "No debt of yours is written down." if mine else "Nobody owes you anything, as far as it is written down."
    people = [f"{name} {figure(amount)}" for name, amount in sorted(sums.items(), key=lambda one: -one[1])]
    if len(people) == 1:
        [(name, amount)] = sums.items()
        return f"You owe {name} {figure(amount)} rupees." if mine else f"{name} owes you {figure(amount)} rupees."
    return f"{figure(sum(sums.values()))} rupees in all: {', '.join(people)}."


def on_a_list(text: str) -> tuple[str, str] | None:
    """What is looked for, and on which list. Nothing to look for means: all of the shopping list."""
    said = _plain(text)
    if _FROM_SHOP.fullmatch(said):
        return "", "shopping"
    if not (match := _ON_LIST.fullmatch(said)):
        return None
    what = match["what"] or match["what2"]
    return None if re.fullmatch(r"(?:(?:anything|something|what|it|that|this|there|nothing|everything|he|she|they)|(?:my|your|his|her|their|our) .+)", what) else (what, (match["name"] or match["name2"] or "").strip())


def when_is(text: str, coming: Iterable[dict[str, Any]], now: datetime) -> str | None:
    """ "What time is my lunch on Friday" and "who am I having lunch with": the appointment that has these words. None when none does."""
    if not (match := _WHEN_IS.fullmatch(_plain(text))):
        return None
    who, named = match["what"] is None, match["day"] or match["day2"]
    asked = set((match["what"] or match["what2"]).split()) - {"next", "the", "my", "a", "an", "appointment", "meeting"} or {"meeting"}
    day = _day(named, now.date()) if named else None
    if named and day is None:
        return None
    fits = [each for each in coming if asked <= set(re.findall(r"[\w'-]+", each["title"].lower())) and (day is None or each["at"].date() == day) and (not who or " with " in each["title"])]
    if not fits or not named and len({each["title"] for each in fits}) > 1:
        return None
    return " ".join(f"{each['title']}: {each['at']:%A} {each['at'].day} {each['at']:%B}, {each['at']:%-H:%M}{' to ' + format(each['end'], '%-H:%M') if each.get('end') else ''}." for each in (fits[:3] if named else fits[:1]))
