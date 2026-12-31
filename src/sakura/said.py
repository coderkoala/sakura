"""What somebody says in plain words, read without a model: a reminder, an expense, things for a list. And days that do not fit.

Everything here gives None when it is not sure. The model takes it from there.
"""

import re
from contextlib import suppress
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable

from .later import Pattern
from .capabilities import is_sensitive_path, resolve_path
from .amounts import SOUTH_ASIAN, lakhs, plain
from .jobs import JobError, next_month, parse_when

ONES = {word: number for number, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {word: number * 10 for number, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)}
SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100_000, "lakhs": 100_000}
WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_TO_DO = (r"(?:please )?(?:add|put|remind|set|open|play|pause|turn|send|write|text|schedule|cancel|move|delete|make|create|book|note|save|remember|find|read|draw|take|call|mail|close|start|stop|wake|lock|copy|translate|convert|show|tell|work out|calculate|look|check|"
          r"what|what's|when|where|who|how|is|are|do|does|did|can|will)\b")
_NEXT_THING = Pattern(rf"(?:[,;.!?] ?(?:and |then |also )*|\b(?:and|then|also) (?:then |also )?)(?={_TO_DO})", re.I)


def figure(amount: Any, currency: str = "NPR") -> str:
    """An amount without its currency, to the paisa. Rupees are grouped in lakh, as everywhere."""
    exact = round(float(amount), 2)
    return lakhs(exact) if currency.upper() in SOUTH_ASIAN else plain(exact)


def things(text: str) -> list[str]:
    """The parts of a request that each ask for something: ["remind me to pack", "tell me the weather there"]. One that begins otherwise, "I'm leaving on Friday", is none."""
    parts = [each.strip(" ,;.!?") for each in _NEXT_THING.split(text)]
    return [each for each in parts if re.match(_TO_DO, each, re.I)]


MORE_TO_DO = Pattern(r"\b(?:and|then|also) (?:please )?(?:add|put|remind|set|open|play|turn|send|write|text|schedule|cancel|move|delete|tell|show|spent|paid|i)\b|\bthen\b", re.I)
REMIND = Pattern(r"(?:please )?(?:(?:can|could) you )?remind me (?P<rest>.+)", re.I)
SPENT = Pattern(r"(?:please )?(?:(?:note|write down) (?:that )?)?i(?:'ve| have)?(?: just)? (?:spent|paid) (?P<n>.+?)(?: (?:rupees|rs|npr|nepali rupees))? (?:on|for) (?P<what>.+)", re.I)
LIST = Pattern(r"(?:please )?(?:(?:can|could) you )?(?:add|put) (?P<what>.+?) (?:to|on|onto|in) (?:my |the |our )?(?P<name>[\w' -]+?) list(?: please)?", re.I)
OTHER_DAY = Pattern(r"\b(?:yesterday|today|tomorrow|last|ago|on|this|" + "|".join(WEEK) + r")\b", re.I)


def number(text: str) -> int | None:
    """450, 1,200, "four hundred and fifty" and "two thousand three hundred"."""
    said = text.lower().strip()
    if match := re.fullmatch(r"([1-9]00) and ([1-9]\d?)", said):  # "400 and 60", as it is heard
        return int(match[1]) + int(match[2])
    if re.fullmatch(r"\d{1,3}(?:,\d{2,3})+|\d{1,9}", said):
        return int(said.replace(",", ""))
    total = part = 0
    before = ""  # the kind of the word before: "twenty thirty" is not a number
    for word in re.sub(r"-", " ", said).split():
        if word == "and" and before == "scale":
            continue
        if word in ("a", "an") and not before:
            part, before = 1, "one"
        elif word in ONES and before in ("", "scale") or word in ONES and before == "ten" and 0 < ONES[word] < 10:
            part, before = part + ONES[word], "one"
        elif word in TENS and before in ("", "scale"):
            part, before = part + TENS[word], "ten"
        elif word in SCALES and before in ("one", "ten") or word in SCALES and word != "hundred" and before == "scale" and part:
            if word == "hundred":
                part *= 100
            else:
                total, part = total + part * SCALES[word], 0
            before = "scale"
        else:
            return None
    return total + part if before else None


def _when(text: str) -> str | None:
    """`+20m` or `friday 7:30 pm` from "in twenty minutes" and "on Friday at seven thirty p.m."."""
    said = " ".join(re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", text.lower()).replace(",", " ").split())
    if match := re.fullmatch(r"in (?:(half an)|(.+?)) (minute|hour)s?", said):
        count = 0.5 if match[1] else number(match[2])
        minutes = int(count * (60 if match[3] == "hour" else 1)) if count else 0
        return f"+{minutes}m" if 1 <= minutes <= 7 * 24 * 60 else None
    if match := re.fullmatch(r"(.*?\bat )?((?:[a-z]+)(?:[ -][a-z]+){0,2}?) ([ap]m|in the (?:morning|afternoon|evening))", said):  # a clock in words
        parts = match[2].replace("-", " ").split()
        hour, minute = ONES.get(parts[0]), number(" ".join(parts[1:])) if parts[1:] else 0
        if hour and hour <= 12 and minute is not None and minute < 60:
            said = f"{match[1] or 'at '}{hour}:{minute:02d} {match[3]}"
    if match := re.fullmatch(r"(.*?)\b(\d{1,2}(?::\d{2})?) in the (morning|afternoon|evening)", said):
        said = f"{match[1]}{match[2]} {'am' if match[3] == 'morning' else 'pm'}"
    clock = re.search(r"\b\d{1,2}(:\d{2})?( [ap]m|[ap]m)?$", said)
    if clock and not clock[2]:
        return None  # "at seven": in the morning or in the evening?
    if not clock and not re.search(r"\b(?:tomorrow|tonight|noon|morning|afternoon|evening|(?:mon|tues|wednes|thurs|fri|satur|sun)day)$", said):
        return None
    try:
        parse_when(said)
    except (JobError, ValueError):
        return None
    return said


ORDINALS = {word: at for at, word in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth".split(), start=1)}
OFTEN = Pattern(r"\b(?:every|each|daily|weekly|monthly|yearly|weekdays|weekends?|(?:on|by|until|till|from|after|before) the (?:\d+(?:st|nd|rd|th)|" + "|".join(ORDINALS) + r"|last))\b", re.I)


def _monthly(text: str) -> tuple[str, str] | None:
    """"on the first of every month at 9 am"."""
    text = re.sub(r"^(?P<often>(?:every|each) month),? (?P<day>(?:on )?the (?:\d+(?:st|nd|rd|th)|[a-z]+))(?= at |$)", lambda each: f"{each['day']} of {each['often']}", text.lower().strip())
    text = text if " at " in text else f"{text} at 9 am"  # she says the time, and it can be moved
    match = re.fullmatch(r"(?:on )?the (\d+(?=st|nd|rd|th)|[a-z]+)(?:(?<=\d)(?:st|nd|rd|th))?(?: day)? of (?:every|each) month at (.+)", text)
    if match is None:
        return None
    day = int(match[1]) if match[1].isdigit() else ORDINALS.get(match[1], 0)
    clock = _when(f"at {match[2]}")
    if not clock or not 1 <= day <= 31:
        return None
    now, at = datetime.now().astimezone(), datetime.fromisoformat(parse_when(clock)).astimezone()
    before = (now.replace(day=1) - timedelta(days=1)).replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    first = next_month(before, day)
    return (first if first > now else next_month(first, day)).astimezone().isoformat(timespec="minutes"), "month"


_DAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
ON_DAYS = Pattern(rf"(?:every (?P<all>day|weekday|workday)(?: (?:except|but not)(?: on)?) (?P<no>{_DAY}s?(?:(?:, | and |, and | or ){_DAY}s?)*)|every (?P<yes>{_DAY}(?:(?:, | and |, and ){_DAY})+)) at (?P<clock>.+)")


def _on_days(text: str) -> tuple[str, str] | None:
    """"every Monday and Thursday at 7 am" and "every weekday except Friday at 7 am"."""
    if not (match := ON_DAYS.fullmatch(" ".join(re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", text.lower()).split()))) or not (first := _when(f"at {match['clock']}")):
        return None
    named = {each[:3] for each in re.findall(_DAY, match["yes"] or match["no"])}
    whole = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    days = [each for each in whole if each in named] if match["yes"] else [each for each in (whole if match["all"] == "day" else whole[:5]) if each not in named]
    return (first, ",".join(days)) if days else None


def _again(text: str) -> tuple[str, str] | None:
    """The first time and how often, from "every morning at eight" and "every Friday at 5 pm"."""
    text = " ".join(text.split())
    if (match := re.fullmatch(rf"(every (?:[\w-]+ )?(?:minute|hour)s?),? (?:(?:on|from) )?(weekdays|work ?days|monday (?:to|till|until|through) friday|{_DAY}s?(?:(?:, | and |, and ){_DAY}s?)*)", text, re.I)) and (every := _again(match[1])):
        days = re.findall(_DAY, match[2].lower())
        return every[0], every[1] + " on " + ("weekday" if not days or re.search(r"\b(?:to|till|until|through)\b", match[2]) else ",".join(each[:3] for each in days))
    if match := re.fullmatch(r"every ([\w-]+) (minute|hour)s?", text.lower().strip()):  # begins that much later: "every two hours"
        count = int(match[1]) if match[1].isdigit() else 2 if match[1] in ("other", "second") else number(match[1])
        minutes = (count or 0) * (60 if match[2] == "hour" else 1)
        return (f"+{minutes}m", f"{count} {match[2]}s") if 5 <= minutes <= 1440 and count and count > 1 else None
    if text.lower().strip() == "every hour":
        return "+60m", "hour"
    match = re.fullmatch(r"every (?:single )?(day|weekday|workday|morning|evening|night|(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?: at (.+))?", " ".join(re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", text.lower()).split()))
    if match is None:
        return _on_days(text) or _monthly(text)
    part, clock = match[1], match[2] or ""
    if part in ("morning", "evening", "night"):
        clock = clock or {"morning": "8", "evening": "6", "night": "8"}[part]
        clock = clock if re.search(r"[ap]m$", clock) else f"{clock} {'am' if part == 'morning' else 'pm'}"
        part = "day"
    if not clock:
        return None
    first = _when(f"at {clock}" if part in ("day", "weekday", "workday") else f"{part} at {clock}")
    return (first, {"day": "day", "weekday": "weekday", "workday": "weekday"}.get(part, "week")) if first else None


_SHOWS = r"(?:tell|show|read|give)(?: me)?(?: out)?(?: about)?"
_EACH_DAY = (Pattern(rf"(?P<often>every .+?),? (?:please )?{_SHOWS} (?P<what>.+)", re.I), Pattern(rf"(?:please )?{_SHOWS} (?P<what>.+?),? (?P<often>every .+)", re.I))
_NO_LONGER = Pattern(r"(?:please )?(?:stop|don't|do not|no longer) (?:telling|showing|reading|giving|tell|show|read|give)(?: me)? (?P<what>.+?) (?:every .+|each .+|by yourself|any ?more)", re.I)


def each_day(text: str) -> dict[str, Any] | None:
    """What is to be looked up and shown again and again: "every morning at eight tell me the weather and my appointments"."""
    plain = re.sub(r"(?:,? please)?[.!]*$", "", text.strip(), flags=re.I)
    if not re.search(r"\b(?:evening|night|afternoon|[ap]\.?m)\b", plain, re.I):  # a working day begins in the morning. "Every day at nine" may be either
        plain = re.sub(r"\b(every (?:weekday|work ?day|working day)) at (6|7|8|9|10|six|seven|eight|nine|ten)(:\d\d| thirty)?(?=,? (?:please )?(?:tell|show|read|give)\b|$)", r"\1 at \2\3 am", plain, flags=re.I)
    for says in _EACH_DAY:
        if (match := says.fullmatch(plain)) and (found := _again(match["often"])) and (clock := re.search(r"(\d{1,2})(?::(\d{2}))? ([ap])m$", found[0])):
            first, often = found
            days = first.split()[0] if often == "week" else often if often in ("day", "weekday") or re.fullmatch(r"\w{3}(?:,\w{3})*", often) else ""
            wants = [re.sub(r"^(?:and|about) ", "", each.strip(), flags=re.I) for each in re.split(r",\s*|\s+and\s+", match["what"]) if each.strip()]
            return {"wants": wants, "at": f"{int(clock[1]) % 12 + (12 if clock[3] == 'p' else 0):02d}:{clock[2] or '00'}", "days": days.replace(",", " ")} if days and 1 <= len(wants) <= 6 else None
    return None


_ALSO_ON = Pattern(rf"(?P<first>(?:every .+?|{_SHOWS} .+?)),? (?:and|but) on (?P<day>(?:mon|tues|wednes|thurs|fri|satur|sun)day)s? also (?:{_SHOWS} )?(?P<what>.+)", re.I)


def each_day_and_also(text: str) -> list[dict[str, Any]] | None:
    """The two reports of "every weekday at eight tell me what I have today, and on Fridays also what I spent this week"."""
    match = _ALSO_ON.fullmatch(re.sub(r"(?:,? please)?[.!]*$", "", text.strip(), flags=re.I))
    if not match or not (first := each_day(match["first"])):
        return None
    hour, minute = map(int, first["at"].split(":"))
    also = each_day(f"every {match['day'].lower()} at {hour % 12 or 12}:{minute:02d} {'pm' if hour >= 12 else 'am'} tell me {match['what']}")
    return [first, also] if also else None


def no_longer(text: str) -> str | None:
    """What is not to be shown every day any more."""
    match = _NO_LONGER.fullmatch(re.sub(r"(?:,? please)?[.!]*$", "", text.strip().replace("’", "'"), flags=re.I))
    return match["what"] if match else None


NOTE = Pattern(r"(?:please |can you |could you )?(?:(?:take|make|save|write down|write) (?:me )?a (?:quick )?note(?: that| saying(?: that)?|[:,])|note(?: down)?(?: that|:)) ?(?P<what>\S.{4,})", re.I | re.S)
# These have a better place than a note: money, debts and what should ring.
_NO_NOTE = Pattern(r"\b(?:spent|paid|owes?|owed|lent|borrowed|remind)\b", re.I)


# "Remember that the spare key is with Hari." What has a day, a time or a number in it may belong into the calendar, a list or the contacts: that is for the model.
KEEP = Pattern(r"(?:please |can you |could you )?(?:remember|keep in mind|don't forget)(?: that|:) ?(?P<what>\S.{4,300})", re.I)
_ELSEWHERE = Pattern(r"\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|today|tonight|tomorrow|yesterday|every|weekly|daily|monthly|o'?clock|[ap]m|noon|january|february|march|april|june|july|august|september|october|november|december|"
                        r"birthday|phone|bill|due|meeting|appointment|have to|need to|must|should|password|pin|code|it|this|these|those|he|she|they|him|them)\b|\d:\d\d|\d{7,}", re.I)


def note(text: str) -> str | None:
    """What is to be noted in "take a note that the plumber comes on Fridays". A model makes a weekly reminder of that."""
    match = NOTE.fullmatch(text.strip())
    if match is None and (match := KEEP.fullmatch(text.strip())) and _ELSEWHERE.search(match["what"]):
        return None
    if match is None or _NO_NOTE.search(match["what"]) or text.rstrip().endswith("?"):
        return None
    what = re.sub(r"(?:,? please)?[.!]*$", "", match["what"].strip(), flags=re.I)
    return what[:1].upper() + what[1:] + "."


_HOUR = r"(?:\d{1,2}(?::\d{2})?|(?:half|quarter) past [a-z]+|(?:" + "|".join(sorted((word for word, value in ONES.items() if 1 <= value <= 12), key=len, reverse=True)) + r")(?:[ -](?:oh[ -])?(?:" + "|".join(sorted((*ONES, *TENS), key=len, reverse=True)) + r")(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?)?)"
AT_ON = Pattern(rf"(?P<what>.+) (?:at|by|around) (?P<clock>{_HOUR})(?: o'?clock)?(?: (?P<half>[ap]m))?,? (?P<day>today|tomorrow|(?:(?:on|this|next) )?{_DAY})(?: (?P<part>morning|afternoon|evening|night))?", re.I)
MAKE_IT = Pattern(rf"(?:(?:no|wait|sorry|actually|oh) )*(?:make|change|set|move) (?:it|that)(?: to| for| at)? (?P<clock>{_HOUR})(?: o'?clock)?(?: (?P<half>[ap]m))?(?: instead)?(?: please)?", re.I)


_ONE_TO_TWELVE = "|".join(sorted((word for word, value in ONES.items() if 1 <= value <= 12), key=len, reverse=True)) + r"|1[0-2]|[1-9]"
_COUNT = r"an?|\d{1,2}|" + "|".join(sorted((word for word, value in ONES.items() if value), key=len, reverse=True))
PAST = Pattern(rf"\b(?P<at>at|for|by|before|until|till|around|make it|to|up) (?:a )?(?:(?P<part>half|quarter|five|ten|twenty(?:[ -]five)?) (?P<way>past|to)) (?P<hour>{_ONE_TO_TWELVE})\b", re.I)
HALVES = Pattern(rf"\b(?P<lead>in|for|another|add|of) (?:(?P<n>{_COUNT}) hours? and (?:(?P<half>a half)|(?P<m>[\w-]+(?: [a-z]+)?) minutes?)|(?P<n2>{_COUNT}) and a half hours?)\b", re.I)
RUN_UP = Pattern(r"(?<=alarm for )(1[0-2]|[1-9])([0-5]\d)(?= tomorrow| in the | ?[ap]\.?m|[.!]?$)", re.I)


_THE_NTH = Pattern(r"\bon the (?P<d>(?:\d{1,2}(?:st|nd|rd|th)|(?:(?:twenty|thirty)[ -])?(?:" + "|".join(ORDINALS) + r")|sixteenth|seventeenth|eighteenth|nineteenth|twentieth|thirtieth))(?=(?: (?:at|to|from|in the (?:morning|afternoon|evening))\b|,? please\b|[.?!,]|$))", re.I)


def nth_day(text: str, today: date) -> str:
    """"On the first" as "on 1 January", the coming one. A model took it for tomorrow. "On the first floor" and "on the first of every month" stay."""
    if re.search(r"\b(?:every|each|last|monthly|month|floor|page|line)\b", text, re.I):
        return text

    def coming(match: re.Match[str]) -> str:
        count = _ordinal(match["d"])
        for ahead in range(12):  # the 31st is not in every month
            month = today.month - 1 + ahead
            with suppress(ValueError):
                if (day := date(today.year + month // 12, month % 12 + 1, count)) >= today:
                    return f"on {day.day} {_MONTHS_SAID[day.month - 1].capitalize()}"
        return match[0]

    return _THE_NTH.sub(coming, text)


def _on_date(when: str, today: date) -> str | None:
    """"On 1 January at nine am" in a form that the jobs read. Without a time it comes at nine."""
    match = re.fullmatch(rf"on (?:{_DAY},? )?(?:the )?(?:(?P<d>{_ORDINAL})(?: of)? (?P<m>{_MONTH})|(?P<m2>{_MONTH}) (?:the )?(?P<d2>{_ORDINAL}))(?: (?P<at>(?:at|in the) .+))?", when.strip(), re.I)
    if not match or not (count := _ordinal(match["d"] or match["d2"])):
        return None
    month = _MONTHS_SAID.index((match["m"] or match["m2"]).lower()) + 1
    try:
        day = date(today.year, month, count)
        day = day if day >= today else date(today.year + 1, month, count)
    except ValueError:
        return None
    if not match["at"]:
        return f"{day} 09:00" if day > today else None
    said = _when(f"tomorrow {match['at']}")
    if not said or not re.search(r"\d|noon", said):
        return None
    at = datetime.fromisoformat(parse_when(said)).astimezone()
    return f"{day} {at:%H:%M}" if datetime(day.year, day.month, day.day, at.hour, at.minute) > datetime.now() else None


def in_figures(text: str) -> str:
    """"Half past seven" as 7:30 and "an hour and a half" as 90 minutes, for all that reads a time here."""
    def past(match: re.Match[str]) -> str:
        part = match["part"].lower().replace("-", " ")
        if match["way"].lower() == "to" and (part == "half" or part not in ("quarter",) and match["at"].lower() in ("for", "to", "up")):
            return match[0]  # "for ten to twelve people"
        hour, minutes = int(match["hour"]) if match["hour"].isdigit() else ONES[match["hour"].lower()], {"half": 30, "quarter": 15}.get(part) or number(part) or 0
        hour, minutes = (hour, minutes) if match["way"].lower() == "past" else ((hour - 2) % 12 + 1, 60 - minutes)
        return f"{match['at']} {hour}:{minutes:02d}"

    def together(match: re.Match[str]) -> str:
        said = (match["n"] or match["n2"]).lower()
        hours, more = 1 if said in ("a", "an") else int(said) if said.isdigit() else ONES[said], 30
        if match["m"]:
            more = int(match["m"]) if match["m"].isdigit() else number(match["m"].lower().replace("-", " ")) or 0
        return f"{match['lead']} {hours * 60 + more} minutes" if 0 < more < 60 else match[0]

    text = re.sub(r"\b(the \d{1,2})(?= of (?:every|each) month\b)", r"\1th", text, flags=re.I)  # the first, heard as "the 1"
    return RUN_UP.sub(r"\1:\2", HALVES.sub(together, PAST.sub(past, text)))


def clock(text: str) -> tuple[int, int] | None:
    """Hour and minute from "three", "six thirty", "half past six" and "3:30"."""
    said = text.lower().replace("-", " ").strip()
    if match := re.fullmatch(r"(\d{1,2})(?::(\d{2}))?", said):
        hour, minute = int(match[1]), int(match[2] or 0)
    elif match := re.fullmatch(r"(half|quarter) past ([a-z]+)", said):
        hour, minute = ONES.get(match[2], 0), 30 if match[1] == "half" else 15
    else:
        first, _, rest = said.partition(" ")
        hour, minute = ONES.get(first, 0), number(rest.removeprefix("oh ")) if rest else 0
    return (hour, minute) if minute is not None and 1 <= hour <= 12 and minute < 60 else None


def _by_day(text: str) -> str | None:
    """"to call the bank at three tomorrow" with the day first and the half of the day, "" when nobody can know it, and None when it is said in another way."""
    if not (match := AT_ON.fullmatch(text)):
        return None
    if not (at := clock(match["clock"])):
        return ""
    hour, minute = at
    half = (match["half"] or {"morning": "am", "afternoon": "pm", "evening": "pm", "night": "pm"}.get((match["part"] or "").lower()) or ("pm" if hour in (12, 1, 2, 3, 4, 5) else "am" if hour in (9, 10, 11) else "")).lower()
    return f"{match['what']} {match['day']} at {hour}:{minute:02d} {half}" if half else ""  # at seven: in the morning or in the evening?


def another_time(text: str, args: dict[str, Any]) -> dict[str, Any] | None:
    """"Make it seven", right after an alarm or a reminder with a clock: the same with that time."""
    plain = re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", re.sub(r"[.!]*$", "", text.strip().replace(",", "")), flags=re.I)
    match, was = MAKE_IT.fullmatch(plain), re.fullmatch(r"(?P<day>.*?\b)?at (?P<hour>\d{1,2})(?::\d{2})? ?(?P<half>[ap]m)", str(args.get("when")), re.I)
    if not match or not was or not (at := clock(match["clock"])):
        return None
    hour, minute = at
    half = (match["half"] or was["half"]).lower()
    if not match["half"] and half == "am" and hour in (12, 1, 2, 3, 4, 5):
        if args.get("alarm"):
            return None
        half = "pm"  # from eleven to one is no way into the night
    when = _when(f"{was['day'] or ''}at {hour}:{minute:02d} {half}")
    return {**args, "when": when} if when else None


def _in_two_days(text: str) -> str:
    """"The day after tomorrow" by its name."""
    text = re.sub(r"\b(?:on )?(?:the )?day after tomorrow\b", f"on {WEEK[(datetime.now().weekday() + 2) % 7]}", text, flags=re.I)
    return re.sub(rf"\b(?<!every )(?:on )?next ({'|'.join(WEEK)})\b(?! week)", _next_named, text, flags=re.I)


def _next_named(match: re.Match[str]) -> str:
    """ "Next Tuesday" is plain on a Tuesday and after it. On a Monday it may be tomorrow or in eight days, and then the model asks."""
    today, wanted = datetime.now(), [each.lower() for each in WEEK].index(match[1].lower())
    if wanted > today.weekday():
        return match[0]
    day = today + timedelta(days=(wanted - today.weekday()) % 7 or 7)
    return f"on {_MONTHS_SAID[day.month - 1].capitalize()} {day.day}"


_HOURS = Pattern(rf",? (?:between|from) (?P<a>{_HOUR})(?: (?P<ha>[ap]m))? (?:and|to|until|till) (?P<b>{_HOUR})(?: (?P<hb>[ap]m))?\b", re.I)


def _day_hours(match: re.Match[str]) -> str | None:
    """"09:00-17:00" for "between nine and five": it begins in the morning unless something else was said."""
    first, last = clock(match["a"]), clock(match["b"])
    if not first or not last:
        return None
    begin = first[0] % 12 + (12 if (match["ha"] or "").lower() == "pm" or not match["ha"] and first[0] in (12, 1, 2, 3, 4) else 0)
    end = last[0] % 12 + (12 if (match["hb"] or "").lower() == "pm" or not match["hb"] and last[0] % 12 <= begin else 0)
    end = end + 12 if not match["hb"] and end < 12 and end <= begin else end
    return f"{begin:02d}:{first[1]:02d}-{end:02d}:{last[1]:02d}" if (begin, first[1]) < (end, last[1]) and end < 24 else None


def _names_a_day(what: str) -> bool:
    """Whether a title ends with a day: "call Ram next week", with "at 5 pm" behind it, was set for today."""
    return bool(re.search(rf"\b(?:{_DAY}(?: week| next| after next)?|today|tomorrow|tonight|(?:next|this|coming|following) (?:week|month|year|weekend)|(?:tomorrow|today) week"
                          rf"|in (?:an? |the )?(?:[\w-]+ ){{0,3}}(?:days?|weeks?|months?|years?|fortnight)|(?:[\w-]+) (?:days?|weeks?|months?|years?) (?:from (?:now|today|tomorrow)|later|after)"
                          rf"|(?:the )?{_ORDINAL}(?: (?:of )?(?:{_MONTH}))?|(?:{_MONTH}) (?:the )?{_ORDINAL}|(?:in|next|this) (?:{_MONTH})|(?:christmas|new year|birthday)(?:'?s)?(?: (?:day|eve))?)$", what.strip(" ,."), re.I)
                or re.search(r"\bon (?:the )?[A-Z][\w']+(?: [A-Z]?[\w']+){0,2}$", what.strip(" ,.")))


_REPEAT_END = Pattern(r",? (?:for (?:the next |another )?(?P<count>[\w-]+) (?P<unit>times|days?|weeks?|months?)|(?P<times>[\w-]+) times|(?:until|till) (?:next )?(?P<day>(?:mon|tues|wednes|thurs|fri|satur|sun)day))(?=$|,? to )", re.I)


_ABOUT = Pattern(r"^(?P<lead>(?:please )?(?:(?:can|could) you )?remind me )(?P<when>(?:(?!to\b)[^ ]+ ){0,6}?)(?:about|(?<=remind me )of) (?!(?:it|that|this|them|those|these|him|her|how|what|when|why|who|where)\b)", re.I)
_AGAIN_LATER = Pattern(r"(?:please )?(?:(?:remind|tell) me (?:again |about (?:it|that) (?:again )?|of (?:it|that) (?:again )?)|snooze (?:(?:it|that|the reminder) )?)(?P<when>(?:in|for|at|tomorrow|tonight) ?.*)", re.I)
_REMINDER_WHEN = Pattern(r"(?:when|what time|what day) (?:is|are) (?:the |my )(?P<what>.+?) reminder(?: set)?(?: for)?|when (?:do|will|are) you (?:going to )?remind(?:ing)? me (?:about|of|to) (?P<what2>.+)", re.I)
_REMIND_NO_MORE = Pattern(r"(?:please )?(?:stop reminding me|(?:don't|do not) remind me(?: any ?more)?|no longer remind me) (?:to|about|of) (?P<what>.+?)(?: any ?more| again)?", re.I)


def again_later(text: str) -> str | None:
    """When, in "remind me again in an hour" and "snooze that for ten minutes"."""
    if not (match := _AGAIN_LATER.fullmatch(re.sub(r"(?:,? please)?[.!]*$", "", text.strip(), flags=re.I))):
        return None
    return re.sub(r"^for ", "in ", match["when"].lower())


_BEGINS = (r"(?:turn|switch|set|play|pause|stop|start|open|close|lock|mute|unmute|read|tell|show|remind|add|put|make|call off|cancel|write|give|check|dim|lower|raise|take|wake|send|note|log|skip|move|empty|clear|translate|look up|search|find"
           r"|do not disturb|what(?:'s| is| do| did| does)|how(?:'s| is| do| did| does| much| many| long)|(?:is|are) there|do i have|am i)")
OWN_PHRASE = Pattern(rf"(?:please )?(?:from now on,? )?(?:when(?:ever)?|every time|each time|if) i say,? [\"'“]?(?P<phrase>(?!(?:something|anything|it|that|this|so)\b)[^,.\"“”]+?)[\"'”]?(?:(?:[,:.]| then| i(?: want|'d like| would like) you to| you(?: should| shall)?| please)+ (?P<does>.+)| (?P<does2>{_BEGINS}\b.+))", re.I)
FORGET_PHRASE = Pattern(r"(?:please )?(?:forget|drop|delete|remove) (?:the|my) phrase,? [\"'“]?(?P<phrase>.+?)[\"'”]?", re.I)
WHICH_PHRASES = Pattern(r"(?:what|which) (?:own )?phrases (?:do i have|have i (?:set|made)|do you know|are there)|(?:list|show(?: me)?|read(?: me)?) my phrases", re.I)


def own_phrase(text: str) -> tuple[str, str] | None:
    """ "When I say good night, turn on do not disturb": what is said, and what it stands for."""
    match = OWN_PHRASE.fullmatch(text.strip().rstrip(".!").replace("’", "'"))
    if not match or re.match(r"(?:it|its|it's|they|he|she|that|this|these|those|i|i'm|you|we|there|nobody|everybody|people|who|the|a|an|my|his|her)\b", match["does"] or match["does2"], re.I):
        return None  # "if I say so, it is true"
    return match["phrase"].strip(), (match["does"] or match["does2"]).strip()


NO_HOLIDAYS = Pattern(r",? (?:but )?(?:not|never|except|apart from|without|other than)(?: (?:on|for|the))*(?: public| national)? holidays\b", re.I)


def reminder_when(text: str) -> str | None:
    """Which reminder, in "when is the gas bill reminder"."""
    match = _REMINDER_WHEN.fullmatch(re.sub(r"[?.!]*$", "", re.sub(r"^(when|what time)'s\b", r"\1 is", text.strip().replace("’", "'"), flags=re.I)))
    return (match["what"] or match["what2"]) if match else None


def remind_no_more(text: str) -> str | None:
    match = _REMIND_NO_MORE.fullmatch(re.sub(r"(?:,? please)?[.!]*$", "", text.strip().replace("’", "'"), flags=re.I))
    return match["what"] if match and not re.fullmatch(r"(?:it|that|this|anything|everything|them)", match["what"], re.I) else None


_TIME_FIRST = Pattern(r"(?:please )?(?P<when>every .+?),? (?:please )?remind me to (?P<what>(?:(?!\b(?:at|every|on) ).)+)", re.I)


def reminder(text: str) -> dict[str, Any] | None:
    """The same for "remind me about the gas bill on Friday", which has no verb."""
    if first := _TIME_FIRST.fullmatch(text.strip()):  # "every weekday at half past five remind me to stop working"
        text = f"remind me to {first['what'].rstrip(' ,.!')} {first['when'].strip(' ,')}"
    if (match := _ABOUT.match(text.strip())) is None:
        return _with_an_end(text)
    found = _with_an_end(f"{match['lead']}{match['when']}to zzz {text.strip()[match.end():]}")
    what = re.sub(r"^zzz (?:the |my )?", "", found["message"], flags=re.I) if found else ""
    return {**found, "message": what[:1].upper() + what[1:]} if found and what else None


_VERBS = frozenset("call ring phone text message write email mail send ask tell visit meet see pay buy get pick fetch bring take drop return give go leave start stop finish check clean wash cook eat drink feed water walk run stretch exercise study read watch book order renew submit print charge turn close open lock put move prepare pack do make have wake sleep rest pray meditate join attend empty change replace fix update back".split())
_AT_TIME = r"at (?:\d{1,2}(?::[0-5]\d)?|noon|midnight|[a-z]+(?:[ -](?:thirty|fifteen|forty[ -]five))?)(?: ?[ap]\.?m\.?)?(?: o'?clock)?"
_TWO_TIMES = Pattern(rf"(?P<lead>(?:please )?(?:(?:can|could) you )?remind me )(?P<day>(?:today|tonight|tomorrow|on \w+day) )?to (?P<rest>.+ {_AT_TIME}(?:(?:,|,? (?:and then|and|then)) (?:to )?.+ {_AT_TIME})+)(?P<day2> (?:today|tonight|tomorrow|on \w+day))?", re.I)


def reminders(text: str, now: datetime) -> list[dict[str, Any]] | None:
    """Each of "remind me to call Hari at five and Asha at six". [] when there are several and one of them is not plain: then it is no single reminder either. None when it is about one."""
    match = _TWO_TIMES.fullmatch(re.sub(r"(?:,? please)?[.!?]*$", "", text.strip(), flags=re.I))
    if not match:
        return None
    parts = re.split(rf"(?<=[\w.])(?:,? (?:and then|and|then)|,) (?:to )?(?=(?:(?! {_AT_TIME}\b).)+ {_AT_TIME}(?:,|,? (?:and|then)\b|$))", match["rest"], flags=re.I)
    if len(parts) < 2 or any(len(re.findall(rf"\b{_AT_TIME}(?=$|,| and\b| then\b)", each, re.I)) != 1 for each in parts):
        return []
    out, verb, day = [], parts[0].split()[0], (match["day"] or match["day2"] or "").strip()
    for each in parts:
        first = each.split()[0]
        if first.lower() not in _VERBS:
            if each is parts[0] or verb.lower() not in _VERBS:
                return []
            each = f"{verb} {each}"
        what, _at, when = each.rpartition(" at ")
        one = f"remind me {day + ' ' if day else ''}at {when} to {what}"
        if not (found := reminder(one) or reminder(next_hour(one, now))) or re.search(rf"\b{_AT_TIME}$", found["message"], re.I):
            return []
        out.append(found)
    return out


_UNTIL_TIME = Pattern(rf",? (?:until|till) (?P<clock>{_HOUR}|noon)(?: o'?clock)?(?: (?P<half>[ap]m))?(?: (?:today|tonight|(?:this|in the) (?P<part>morning|afternoon|evening)))?(?=$|,? to )", re.I)


def _until_time(end: re.Match[str], now: datetime) -> str | None:
    """The next six o'clock for "every hour until six". None when both are over today."""
    at = (12, 0) if end["clock"].lower() == "noon" else clock(end["clock"])
    if at is None:
        return None
    hour, minute = at
    half = (end["half"] or {"morning": "am", "afternoon": "pm", "evening": "pm"}.get((end["part"] or "").lower(), "")).lower()
    if half and hour <= 12:
        hour = hour % 12 + (12 if half == "pm" else 0)
    elif 1 <= hour <= 12 and end["clock"].lower() != "noon" and not end["clock"].startswith("0"):
        hour = next((each for each in (hour % 12, hour % 12 + 12) if (each, minute) > (now.hour, now.minute)), -1)
    return f"{hour:02d}:{minute:02d}" if (hour, minute) > (now.hour, now.minute) else None


def _with_an_end(text: str) -> dict[str, Any] | None:
    """One reminder, also one that repeats and has an end: "every day at eight for two weeks"."""
    plain = re.sub(r"(?:,? please)?[.!?]*$", "", text.strip(), flags=re.I)
    if not re.search(r"\bevery\b", plain, re.I) or not re.search(r"\b(?:for|until|till|times)\b", plain, re.I):
        return _reminder(text)
    if re.search(r"\bevery (?:[\w-]+ )?(?:hour|minute)s?\b", plain, re.I) and (stops := _UNTIL_TIME.search(plain)):
        until, found = _until_time(stops, datetime.now()), _reminder(plain[: stops.start()] + plain[stops.end() :])
        return {**found, "until": until} if until and found and found.get("every") and not found.get("between") else None
    ends = list(_REPEAT_END.finditer(plain))
    if not ends:
        return None if re.search(r"\b(?:until|till)\b|\bfor \w+ (?:day|week|month|year)s?\b", plain, re.I) else _reminder(text)
    end = ends[-1]
    if end["day"]:
        until = end["day"].lower()
    else:
        said = (end["count"] or end["times"]).lower()
        count = int(said) if said.isdigit() else 1 if said in ("a", "an", "one") else number(said)
        if not count:
            return None
        until = f"{count} {'times' if end['times'] else end['unit'].lower()}"
    found = _reminder(plain[: end.start()] + plain[end.end() :])
    return {**found, "until": until} if found and found.get("every") else None


def _reminder(text: str) -> dict[str, Any] | None:
    """"Remind me in twenty minutes to call Ram" and "Remind me to call Ram tomorrow at 5 pm"."""
    said = re.sub(r"(?: please)?[.!?]*$", "", _in_two_days(text).strip(), flags=re.I)
    said = re.sub(r"\b([ap])\.m\b", r"\1m", said, flags=re.I)
    said = nth_day(said, date.today())
    if MORE_TO_DO.search(said) or not (match := REMIND.fullmatch(said)):
        return None
    rest = match["rest"]
    on = rf"on (?:{_DAY},? )?(?:the )?(?:{_ORDINAL}(?: of)? (?:{_MONTH})|(?:{_MONTH}) (?:the )?{_ORDINAL})\b"
    if dated := re.fullmatch(rf"to (?P<a>.+?),? (?P<w>{on}.*)|(?P<w2>{on}.*?),? to (?P<b>.+)", rest, re.I):
        if at := _on_date(dated["w"] or dated["w2"], date.today()):
            what = (dated["a"] or dated["b"]).strip(" ,.")
            return {"message": what[:1].upper() + what[1:], "when": at}
        return None  # the model gets the right day with it. "Call Ram on January 5th" was once set for today
    if rest.lower().startswith("to ") and (turned := _by_day(rest)) is not None:
        if not turned:
            return None  # else it would come at nine, with the right time in its title
        rest = turned
    tries = [(rest[3:each.start()], rest[each.start():].strip()) for each in re.finditer(r"\s", rest)] if rest.lower().startswith("to ") else \
        [(rest[each.end():], rest[:each.start()]) for each in re.finditer(r",? to ", rest)]
    hours = None
    if (window := _HOURS.search(rest)) and (hours := _day_hours(window)) is None:
        return None
    if hours:
        rest = " ".join((rest[:window.start()] + rest[window.end():]).split())
        again = re.fullmatch(r"(?:to (?P<a>.+?) (?P<b>every .+)|(?P<c>every .+?),? to (?P<d>.+))", rest, re.I)
        if not again or not (each := _again(again["b"] or again["c"])) or not each[0].startswith("+"):
            return None
        what = (again["a"] or again["d"]).strip(" ,.")
        return {"message": what[:1].upper() + what[1:], "when": each[0], "every": each[1], "between": hours}
    for what, when in tries:
        if OFTEN.search(what):  # "pay rent on the first of every month" is not a title
            continue
        if what.strip() and (again := _again(when)):
            what = what.strip(" ,.")
            return {"message": what[:1].upper() + what[1:], "when": again[0], "every": again[1]}
        if what.strip() and re.match(r"(?:in|at|on|every|tomorrow|tonight|this|next|today)\b", when, re.I) and (moment := _when(when)):
            if rest.lower().startswith("to ") and _names_a_day(what):
                return None
            what = what.strip(" ,.")
            return {"message": what[:1].upper() + what[1:], "when": moment}
    return None


_HAPPENS = r"(?:when|whenever|as soon as|once|before|if)"
_UNSEEN = Pattern(rf"(?P<how>{_HAPPENS}) (?P<it>.+?),? to (?P<what>.+)|to (?P<what2>.+?) (?P<how2>{_HAPPENS}) (?P<it2>(?:i|we)(?:'m| am| are| get| leave| arrive| come| go| reach|'re)\b.*)", re.I)
_YOURS = {"i": "you", "i'm": "you are", "my": "your", "me": "you", "am": "are", "we": "you", "we're": "you are", "our": "your", "myself": "yourself"}


def unseen(text: str) -> tuple[str, str] | None:
    """What to be reminded of, and the moment for it that nobody here can see coming: "when I leave the house"."""
    match = REMIND.fullmatch(re.sub(r"(?:,? please)?[.!?]*$", "", text.strip().replace("’", "'"), flags=re.I))
    if not match or not (found := _UNSEEN.fullmatch(match["rest"])):
        return None
    how, moment = (found["how"] or found["how2"]).lower(), found["it"] or found["it2"]
    if how in ("once", "before") and not re.match(r"(?:i|we|he|she|they|it)\b", moment, re.I) or re.match(r"(?:the |my |our )?(?:next )?(?:meeting|appointment|event|call|class|lunch|dinner)\b", moment, re.I):
        return None  # "once a week", "before the meeting": the calendar knows these
    said = " ".join(_YOURS.get(each.lower(), each) for each in moment.split())
    return found["what"] or found["what2"], f"{'when' if how in ('whenever', 'as soon as', 'once', 'before') else how} {said}"


_BARE_HOUR = Pattern(r"\bat (?P<h>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?P<m>:[0-5]\d| thirty| fifteen| forty[ -]five)?(?: o'?clock)?(?=,? to |(?: please)?[.!]*$)", re.I)


def next_hour(text: str, now: datetime) -> str:
    """ "Remind me at six", said at ten in the morning, is six in the evening: the next six o'clock of a waking day. Unchanged when it is not plain."""
    if (dated := re.search(rf"\b(?:tomorrow|(?:on )?{_DAY})(?P<at> at (?P<h>\d{{1,2}}|one|two|three|four|five|eight|nine|ten|eleven|twelve))(?: o'?clock)?(?=,? to |(?: please)?[.!]*$)", text, re.I)) and \
            not re.search(r"\b(?:every|each|daily|tonight|today|morning|noon|afternoon|evening|night|[ap]\.?m)\b", text, re.I):
        hour = int(dated["h"]) if dated["h"].isdigit() else number(dated["h"]) or 0
        if hour in (8, 9, 10, 11, 12, 1, 2, 3, 4, 5):  # six and seven are both a morning and an evening
            return f"{text[:dated.start('at')]} at {hour} {'am' if 8 <= hour <= 11 else 'pm'}{text[dated.end():]}"
    found = list(_BARE_HOUR.finditer(text))
    if len(found) != 1 or re.search(rf"\b(?:{_DAY}|{_MONTH}|every|each|daily|tomorrow|tonight|today|morning|noon|afternoon|evening|night|week|month|weekend|[ap]\.?m)\b", text, re.I):
        return text
    match = found[0]
    hour = int(match["h"]) if match["h"].isdigit() else number(match["h"]) or 0
    part = (match["m"] or "").strip().lower().replace("-", " ")
    minute = {"": 0, "thirty": 30, "fifteen": 15, "forty five": 45}.get(part, int(part[1:]) if part.startswith(":") else 0)
    if not 1 <= hour <= 12:
        return text
    for each in (hour % 12, hour % 12 + 12):
        if 7 <= each <= 22 and (each, minute) > (now.hour, now.minute + 1):
            return f"{text[:match.start()]}at {hour}:{minute:02d} {'pm' if each >= 12 else 'am'}{text[match.end():]}"
    return text


WAKE = Pattern(r"(?:please )?(?:wake me(?: up)?|(?:set|make) (?:an|the|my) alarm(?: clock)?) (?P<when>.+?)(?: please)?", re.I)


_BARE_ALARM = Pattern(rf"(?:please )?(?:set|make) (?:an|the|my) alarm(?: clock)? (?:for|at) (?P<clock>{_HOUR})(?: o'?clock)?", re.I)


def bare_alarm(text: str, now: datetime) -> list[tuple[str, datetime]]:
    """Both moments that "set an alarm for half past six" can mean, the nearer one first, and how each is called. Nobody can tell which: one wakes, the other does not."""
    match = _BARE_ALARM.fullmatch(re.sub(r"[.!]*$", "", text.strip()))
    if not match or not (at := clock(match["clock"])) or not 1 <= at[0] <= 11 or match["clock"].startswith("0"):
        return []
    out = []
    for hour in (at[0], at[0] + 12):
        moment = now.replace(hour=hour, minute=at[1], second=0, microsecond=0)
        moment += timedelta(days=1) if moment <= now else timedelta()
        part = "night" if hour < 4 or hour >= 21 else "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
        day = "tomorrow" if moment.date() != now.date() else "this"
        out.append(("tonight" if part == "night" and hour >= 21 and day == "this" else f"{day} {part}" if part != "night" else f"{day} night".replace("this", "to").replace("to night", "tonight"), moment))
    return sorted(out, key=lambda each: each[1])


def which_of(heard: str, both: list[tuple[str, datetime]]) -> datetime | None:
    """The answer to "this evening, or tomorrow morning?"."""
    plain = heard.lower()
    if re.search(r"\b(?:no|none|neither|cancel|both|not)\b", plain):
        return None
    for index, word in enumerate(("first", "second")):
        if re.search(rf"\b{word}\b", plain):
            return both[index][1]
    fits = [moment for name, moment in both if name.split()[-1] in plain or name in plain or re.search(r"\b(?:am|a\.m)\b" if moment.hour < 12 else r"\b(?:pm|p\.m)\b", plain)]
    if not fits and len({name.split()[0] for name, _moment in both}) == 2:
        fits = [moment for name, moment in both if name.split()[0] == "tomorrow" and "tomorrow" in plain or name.split()[0] != "tomorrow" and re.search(r"\b(?:today|tonight|now)\b", plain)]
    return fits[0] if len(fits) == 1 else None


def alarm(text: str) -> dict[str, Any] | None:
    """"Wake me up at six" and "Set an alarm for six thirty tomorrow morning"."""
    said = re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", re.sub(r"[.!]*$", "", text.strip()), flags=re.I)
    if MORE_TO_DO.search(said) or not (match := WAKE.fullmatch(said)):
        return None
    when = re.sub(r"^for (?=tomorrow|every)", "", match["when"].lower())
    when = re.sub(r"^(for |at )?(.+?)(?<![ap]m) in the (morning|evening) (?=every |on )", lambda each: f"{each[1] or 'at '}{each[2]} {'am' if each[3] == 'morning' else 'pm'} ", when)
    when = re.sub(r"^for (?!\w+ (?:minute|hour))", "at ", when)
    when = re.sub(r"^(?:for|in) (?=.*(?:minute|hour)s?$)", "in ", when)
    if turned := re.fullmatch(r"at (.+?) (tomorrow|every)(?: (morning|day))?", when):  # "at six thirty tomorrow morning"
        clock = turned[1] + ("" if re.search(r"[ap]m$", turned[1]) or turned[3] != "morning" else " am")
        when = f"tomorrow at {clock}" if turned[2] == "tomorrow" else f"every {turned[3] or 'day'} at {clock}"
    if turned := re.fullmatch(rf"(?:at )?(.+?) (?:on (weekdays|weekends|(?:{_DAY})s)|(every (?:weekday|(?:{_DAY}))))", when):  # "at 6:45 on weekdays"
        half = re.search(r"[ap]m$", turned[1])
        if not half and re.match(r"(?:12|[1-3]|one|two|three|twelve)\b", turned[1]):
            return None  # at night or after noon
        clock = turned[1] + ("" if half else " am")
        when = f"{turned[3] or 'every ' + turned[2].removesuffix('s')} at {clock}"
    if again := _again(when):
        return {"message": "Wake up" if "wake" in said.lower() else "Alarm", "when": again[0], "every": again[1], "alarm": True}
    wakes = said.lower().removeprefix("please ").startswith("wake")
    first = _when(when) or (_when(f"{when} am") if wakes or "tomorrow" in when and not re.search(r"\b(?:noon|midnight|afternoon|evening|night|[ap]m)\b", when) else None)  # people wake up in the morning
    if first and not wakes and not _when(when) and re.search(r"\b(?:12|[1-3]):", first):
        return None  # an alarm for two is no more likely at night
    return {"message": "Wake up" if "wake" in said.lower() else "Alarm", "when": first, "alarm": True} if first else None


# An appointment, entered at once when its title, day and time are all plain.
_KINDS = r"meeting|appointment|dentist|doctor|lunch|dinner|breakfast|brunch|coffee|drinks|haircut|interview|flight|party|class|lesson|exam|call(?= with)|movie|concert|wedding|workshop|conference|training|physio\w*|yoga|gym"
_WHAT = rf"(?:(?:team|staff|family|business|project|doctor(?:'?s)?|dentist(?:'?s)?|school|parents?|birthday|driving|dance|english|job|video|phone) )?(?:{_KINDS})(?: (?:appointment|meeting|class|lesson|call|visit))?"
_IN_CALENDAR = Pattern(r",? (?:in|into|on|to) (?:my|the|our) calendar\b", re.I)
_PUTS = Pattern(r"(?:please )?(?:put|add|enter|schedule|plan|note)(?: in)? (?P<rest>.+)", re.I)
_BARE = Pattern(rf"(?:(?:i have|i've got|there is|there's) )?(?:an? |my )?{_WHAT}\b.*", re.I)
# Without a verb in front only what is called like an appointment is one, with whom or where to behind it: "lunch was good" and "cancel lunch" are none.
_TITLE = Pattern(rf"{_WHAT}(?: (?:with|for|about|to|and) \S.*)?", re.I)
_NO_TITLE = Pattern(r"\b(?:is|was|were|are|will|be|been|has|have|had|no|not|never|cancel\w*|delete\w*|remove\w*|move[ds]?|postpone\w*|reschedule\w*|change\w*|reminder|alarm|timer|note|list|it|that|this|them|done|over|if|when|or)\b|\bto$", re.I)
_MONTH = "|".join(_MONTHS_SAID := "january february march april may june july august september october november december".split())
_ORDINAL = r"(?:\d{1,2}(?:st|nd|rd|th)?|(?:(?:twenty|thirty)[ -])?(?:" + "|".join(ORDINALS) + r"|sixteenth|seventeenth|eighteenth|nineteenth)|twentieth|thirtieth)"
_ENDS = {
    "date": Pattern(rf",? (?:on )?(?:(?P<w>{_DAY}),? )?(?:the )?(?:(?P<d>{_ORDINAL})(?: of)? (?P<m>{_MONTH})|(?P<m2>{_MONTH}) (?:the )?(?P<d2>{_ORDINAL}))$", re.I),
    "day": Pattern(rf",? (?:(?P<near>today|tomorrow)|(?:on |this |coming )?(?P<name>{_DAY}))(?: (?P<part>morning|afternoon|evening))?$", re.I),
    "span": Pattern(rf",? (?:from|between) (?P<a>{_HOUR})(?: (?P<ha>[ap]m))? (?:to|till|until|and) (?P<b>{_HOUR})(?: (?P<hb>[ap]m))?$", re.I),
    "clock": Pattern(rf",? at (?P<a>(?:1[3-9]|2[0-3]):[0-5]\d|noon|{_HOUR})(?: o'?clock)?(?: (?P<ha>[ap]m)| in the (?P<part>morning|afternoon|evening))?$", re.I),
    "long": Pattern(r",? for (?P<n>an?|half an|[\w-]+(?: [a-z]+)?) (?P<u>hour|minute)s?$", re.I),
}


def _pm(hour: int, title: str) -> bool | None:
    """Whether an hour without am or pm is in the second half of the day. None when nobody can know it."""
    if hour == 12:
        return True
    if re.search(r"\b(?:dinner|drinks|party|movie|concert)\b", title, re.I):
        return True if hour >= 4 else None
    if re.search(r"\bbreakfast\b", title, re.I):
        return False if hour >= 5 else None
    if re.search(r"\b(?:yoga|gym|flight|run|training|class)\b", title, re.I):
        return None
    return True if hour <= 5 else False if hour >= 8 else None


_OTHER_WORDS = tuple((Pattern(rf"(?:please )?(?:{asked})[.!?]*", re.I), plain) for asked, plain in (
    (r"(?:don'?t|do not) let me forget (?P<x>to .+?)", "Remind me {x}"),
    (r"remind me in the evening (?P<x>to .+?)", "Remind me this evening {x}"),
    (r"it(?:'?s| is) (?P<who>[^\W\d_][\w -]{0,40}?)'s birthday (?P<x>on .+?)", "{who}'s birthday is {x}"),
    (r"how much (?:is|are) (?P<x>\d+(?:[,.]\d+)* (?:times|plus|minus|divided by|multiplied by) \d+(?:[,.]\d+)*)", "What is {x}?"),
    (r"how far (?:is|are) (?P<x>[\d.]+ (?:miles?|kilomet(?:er|re)s?|km|yards?|feet|met(?:er|re)s?)) in (?P<y>[a-z]+)", "Convert {x} to {y}"),
    (r"(?:what|how much|how many \w+) (?:is|are) (?P<x>[\d.]+) (?:degrees? )?(?P<u>[a-z]+) (?:in|to) (?P<y>[a-z]+)", "Convert {x} {u} to {y}"),
    (r"i (?:just )?(?:bought|got) (?P<what>[a-z][a-z' -]{1,40}?) for (?P<n>\d+(?:[,.]\d+)*)(?P<cur> rupees)?", "I spent {n}{cur} on {what}"),
    (r"(?:my |the )?(?P<what>lunch|dinner|breakfast|groceries|petrol|the taxi|taxi|the bus|bus) (?:was|were|cost(?: me)?|came to) (?P<n>\d+(?:[,.]\d+)*)(?P<cur> rupees)?", "I spent {n}{cur} on {what}"),
    (r"what(?:'?s| is) (?:still )?left to do today", "What do I need to do today?"),
    (r"is (?:anything|something|any program) using (?:a lot of|too much|all my|much) memory|what(?:'?s| is) using (?:all )?(?:my |the )?memory", "Which programs use the most memory?"),
    (r"how (?:warm|hot) is (?:the|my|this) (?:computer|laptop|machine|processor|cpu)|what(?:'?s| is) the temperature of (?:the|my|this) (?:computer|laptop|machine|processor|cpu)", "How hot is the computer?"),
    (r"focus for (?P<x>\d+) minutes?", "Start a focus timer for {x} minutes"),
    (r"(?:don'?t|do not) disturb me(?P<x> for .+?)?", "Turn on do not disturb{x}"),
    (r"let (?:the |my )?notifications (?:through|in|come)(?: again)?", "Turn off do not disturb"),
    (r"(?:is there |do i have |have i got )?any (?:new|unread) (?:mail|e-?mails?)|read(?: me)? my (?:new|unread) (?:mail|e-?mails?)", "Do I have unread mail?"),
    (r"how (?:am i doing|are things) with my habits|how are my habits(?: going| doing)?", "Show my habits"),
))


def in_other_words(text: str) -> str:
    """A sentence that means the same as one that is understood without the model. Only where nothing is lost."""
    said = text.strip().replace("’", "'")
    for asked, plain in _OTHER_WORDS:
        if match := asked.fullmatch(said):
            return plain.format(**{name: (value or "").lower() if name == "what" else value or "" for name, value in match.groupdict().items()})
    return text


OWN_NOTE = Pattern(r"(?:please )?(?:(?:take|make|save|write) (?:a|this) note(?: that|:|,)|(?:write down|remember) that|(?:a )?note to (?:self|myself)(?::|,)?|save this(?::|,)) (?P<what>.{4,400})", re.I)


def own_note(text: str) -> str | None:
    """ "Take a note: the room code is 4412", word for word. What has a day or an hour in it may be meant as a reminder."""
    match = OWN_NOTE.fullmatch(text.strip())
    if not match or re.search(rf"\b(?:{_DAY}|{_MONTH}|today|tomorrow|tonight|yesterday|morning|evening|afternoon|noon|o'?clock|[ap]\.?m|week|month|remind|at \d+|and (?:then|remind|tell|set|add|send))\b", match["what"], re.I):
        return None
    return match["what"].strip()[:1].upper() + match["what"].strip()[1:]


_WEEKDAY_OF = Pattern(rf"(?:what|which) (?:day|weekday|day of the week) (?:is|was|will) (?:the )?(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<m>{_MONTH}),? (?P<y>\d{{4}})(?: be)?", re.I)
_DATE_OF = Pattern(rf"what(?:'?s| is) the date (?:on |of )?(?P<next>next |this )?(?P<day>{_DAY})|what date is (?P<next2>next |this )?(?P<day2>{_DAY})", re.I)


def which_day(text: str, today: date) -> str | None:
    """The weekday of a date with its year, or the date of a weekday to come."""
    plain = text.strip().rstrip("?.! ").replace("’", "'")
    if match := _WEEKDAY_OF.fullmatch(plain):
        month = _MONTHS_SAID.index(match["m"].lower()) + 1 if match["m"].lower() in _MONTHS_SAID else 0
        with suppress(ValueError):
            day = date(int(match["y"]), month, int(match["d"]))
            return f"{day:%-d %B %Y} {'was' if day < today else 'is'} a {day:%A}."
        return None
    if (match := re.fullmatch(r"how old (?:am i|is someone|is somebody) (?:if (?:i was|i am|they were) )?born in (?P<y>(?:19|20)\d\d)", plain, re.I)) and int(match["y"]) <= today.year:
        turns = today.year - int(match["y"])
        return f"{turns} by the end of {today.year}, and {turns - 1} until the birthday." if turns else "Not a year yet."
    if match := re.fullmatch(r"(?:add|what is|what's) (?P<p>\d+(?:\.\d+)?) (?:percent|%) (?:of )?(?:vat|tax|tip|gst|service)? ?(?:to|on top of|on) (?:rs\.? )?(?P<n>\d+(?:[,.]\d+)*)(?: rupees)?", plain, re.I):
        amount, more = float(match["n"].replace(",", "")), float(match["p"])
        return f"{figure(round(amount * more / 100, 2))} more, so {figure(round(amount * (1 + more / 100), 2))} in all."
    if match := _DATE_OF.fullmatch(plain):
        name = (match["day"] or match["day2"]).lower()
        index = next((at for at, each in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun")) if name.startswith(each)), None)
        if index is None:
            return None
        day = today + timedelta(days=(index - today.weekday() - 1) % 7 + 1)
        after = day + timedelta(days=7)
        return f"The coming {day:%A} is {day:%-d %B %Y}" + (f", the one after it {after:%-d %B}." if (match["next"] or match["next2"] or "").strip().lower() == "next" else ".")
    return None


def event(text: str, now: datetime) -> dict[str, str] | None:
    """"Put lunch with Asha in my calendar on Friday at one" and "Dentist on 21 January at 10:30"."""
    said = re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", re.sub(r"(?:,? please)?[.!]*$", "", _in_two_days(text).strip(), flags=re.I), flags=re.I)
    said = nth_day(re.sub(r"(?<=\d)(?=[ap]m\b)", " ", said, flags=re.I), now.date())
    said = re.sub(rf"^(?:please )?book (?=(?:an? |the |my )?(?:dentist|doctor|haircut|meeting|appointment|interview|physio)\b)(.+?) (?:for|on) (?=(?:today|tomorrow|(?:this |next )?(?:{_DAY}))\b)", r"put \1 ", said, flags=re.I)
    said = re.sub(r"^put (?:the|my) (?=dentist|doctor|haircut)", "put ", said, flags=re.I)
    plain = _IN_CALENDAR.sub("", said)
    puts = _PUTS.fullmatch(plain)
    if MORE_TO_DO.search(said) or re.search(r"\b(?:every|each|daily|weekly|monthly|yearly|weekdays|weekends?)\b", said, re.I) or text.rstrip().endswith("?"):
        return None
    if puts and (plain != said or _BARE.fullmatch(puts["rest"])):
        rest = puts["rest"]
    elif not puts and _BARE.fullmatch(plain):
        rest = re.sub(r"^(?:i have|i've got|there is|there's) ", "", plain, flags=re.I)
    else:
        return None
    found: dict[str, re.Match[str]] = {}
    while hit := next(((name, match) for name, each in _ENDS.items() if name not in found and (match := each.search(rest))), None):
        found[hit[0]], rest = hit[1], rest[:hit[1].start()]
    title = re.sub(r"^(?:an?|the|my|our) ", "", re.sub(r" for$", "", rest.strip(" ,"), flags=re.I), flags=re.I)  # "a call with Mina for tomorrow"
    if not title or _NO_TITLE.search(title) or not puts and not _TITLE.fullmatch(title) or len(title.split()) > 8 or ("date" in found) + ("day" in found) != 1 or ("span" in found) + ("clock" in found) != 1 or "span" in found and "long" in found:
        return None
    if re.search(rf"\b(?:at|from|today|tomorrow|tonight|next|last|instead|not|{_DAY}|{_MONTH})\b|\d:\d", title, re.I):
        return None  # a place, another day, or something that was not understood
    if match := found.get("date"):
        month = _MONTHS_SAID.index((match["m"] or match["m2"]).lower()) + 1
        if not (number_ := _ordinal(match["d"] or match["d2"])):
            return None
        try:
            day = date(now.year, month, number_)
            day = day if day >= now.date() else date(now.year + 1, month, number_)
        except ValueError:
            return None
        if match["w"] and match["w"].capitalize() != WEEK[day.weekday()]:
            return None  # one of the two is wrong
    else:
        match = found["day"]
        near = (match["near"] or "").lower()
        day = now.date() + timedelta(days={"today": 0, "tomorrow": 1}[near] if near else ([each.lower() for each in WEEK].index(match["name"].lower()) - now.weekday() - 1) % 7 + 1)
    part = (found["day"]["part"] if "day" in found else None) or (found["clock"]["part"] if "clock" in found else None)
    first = found.get("clock") or found["span"]
    if first["a"].lower() == "noon":
        begin = (12, 0)
    elif re.fullmatch(r"(?:1[3-9]|2[0-3]):\d\d", first["a"]):
        begin = (int(first["a"][:2]), int(first["a"][3:]))
    else:
        if not (at := clock(first["a"])):
            return None
        half = (first["ha"] or "").lower() or {"morning": "am", "afternoon": "pm", "evening": "pm"}.get((part or "").lower(), "")
        late = half == "pm" if half else _pm(at[0], title)
        if late is None:
            return None
        begin = (at[0] % 12 + (12 if late else 0), at[1])
    start = datetime(day.year, day.month, day.day, *begin)
    end = start + timedelta(hours=1)
    if "span" in found:
        if not (at := clock(found["span"]["b"])):
            return None
        end = start.replace(hour=at[0] % 12 + (12 if (found["span"]["hb"] or "").lower() == "pm" else 0), minute=at[1])
        if end <= start and not found["span"]["hb"]:
            end += timedelta(hours=12)
        if end <= start or end.date() != start.date():
            return None
    elif match := found.get("long"):
        count = 0.5 if match["n"].lower() == "half an" else 1 if match["n"].lower() in ("a", "an") else int(match["n"]) if match["n"].isdigit() else number(match["n"].lower())
        if not count or not 5 <= (minutes := int(count * (60 if match["u"].lower() == "hour" else 1))) <= 720:
            return None
        end = start + timedelta(minutes=minutes)
    if start <= now.replace(tzinfo=None):
        return None
    return {"summary": title[:1].upper() + title[1:], "start": start.isoformat(timespec="minutes"), "end": end.isoformat(timespec="minutes")}


_MOVES = Pattern(r"(?:please )?(?:(?:move|push|shift|reschedule|postpone) (?P<what>.+?)|(?:change|put) (?P<what2>(?:the|my|our) .+?)) (?:to|until|till|for|on) (?P<when>.+)", re.I)
_CANCELS = Pattern(r"(?:please )?(?:(?:cancel|call off) (?P<what>.+)|(?:delete|remove|drop) (?P<what2>(?:the|my|our) .*\b(?:reminder|meeting|appointment|event)\b.*))", re.I)
_NOT_ONE = Pattern(r"\b(?:every|each|all|next|last|other|timers?|alarms?|list|lists|note|file|folder|contact|memo|everything|both|it|that|this|them|and|or|if|from)\b", re.I)


def cancels(text: str) -> str | None:
    """What is to be cancelled, in "cancel my dentist appointment on Friday"."""
    match = _CANCELS.fullmatch(re.sub(r"(?:,? please)?[.!]*$", "", _in_two_days(text).strip(), flags=re.I))
    what = (match["what"] or match["what2"]) if match else ""
    return what if what and not _NOT_ONE.search(what) and len(what.split()) <= 9 else None


_SEVERAL = Pattern(rf"(?:please )?(?:(?:put|add|enter|schedule|plan)(?: in)?|i(?:'ve got| have got| have|'ve)) (?P<rest>.+)", re.I)
_THAT_DAY = Pattern(rf",? (?P<day>(?:on )?(?:today|tomorrow|(?:this |coming )?{_DAY}))$", re.I)


def events(text: str, now: datetime) -> list[dict[str, str]] | None:
    """Two or more appointments of one day: "put the report at nine, the gym at twelve and groceries at five in my calendar tomorrow". None unless every one of them is plain."""
    plain = re.sub(r"(?:,? please)?[.!]*$", "", text.strip(), flags=re.I)
    if text.rstrip().endswith("?") or not (match := _SEVERAL.fullmatch(plain)):
        return None
    puts, rest = not plain.lower().startswith(("i ", "i'")), match["rest"]
    in_calendar = _IN_CALENDAR.search(rest) is not None
    rest = _IN_CALENDAR.sub("", rest)
    if not (day := _THAT_DAY.search(rest)) or puts and not in_calendar:
        return None
    each = [part.strip() for part in re.split(r",(?: and)? | and (?=[^,]*? at )", rest[:day.start()]) if part.strip()]
    if not 2 <= len(each) <= 8 or not all(re.fullmatch(r".+ (?:at|from) .+", part, re.I) for part in each):
        return None
    made = [event(f"put {part} in my calendar {day['day']}", now) for part in each]
    return made if all(made) else None  # type: ignore[return-value]


def moves(text: str, now: datetime) -> tuple[str, date | None, tuple[int, int, str] | None] | None:
    """What, the new day, and the new hour, minute and "am", "pm" or nothing, in "move lunch with Asha to Friday at one"."""
    said = re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", re.sub(r"(?:,? please)?[.!]*$", "", _in_two_days(text).strip(), flags=re.I), flags=re.I)
    said = re.sub(r"(?<=\d)(?=[ap]m\b)", " ", said, flags=re.I)
    said = nth_day(re.sub(rf"\bto (?=the {_ORDINAL}(?: at .+)?$)", "on ", said, flags=re.I), now.date())
    match = _MOVES.fullmatch(said)
    what = (match["what"] or match["what2"]) if match else ""
    if not what or _NOT_ONE.search(what) or len(what.split()) > 9:
        return None
    rest, found = f" {re.sub(r'^(?:on|at) ', '', match['when'], flags=re.I)}", {}
    if re.match(rf" (?:{_HOUR}|noon|(?:1[3-9]|2[0-3]):[0-5]\d)\b(?!(?: of)? (?:{_MONTH}))", rest, re.I):
        rest = f" at{rest}"
    while hit := next(((name, each) for name in ("date", "day", "clock") if name not in found and (each := _ENDS[name].search(rest))), None):
        found[hit[0]], rest = hit[1], rest[:hit[1].start()]
    if rest.strip() or not found or "date" in found and "day" in found:
        return None
    day = None
    if each := found.get("date"):
        month, count = _MONTHS_SAID.index((each["m"] or each["m2"]).lower()) + 1, _ordinal(each["d"] or each["d2"])
        try:
            day = date(now.year, month, count)
            day = day if day >= now.date() else date(now.year + 1, month, count)
        except ValueError:
            return None
        if each["w"] and each["w"].capitalize() != WEEK[day.weekday()]:
            return None
    elif each := found.get("day"):
        near = (each["near"] or "").lower()
        ahead = {"today": 0, "tomorrow": 1}[near] if near else ([one.lower() for one in WEEK].index(each["name"].lower()) - now.weekday()) % 7
        if not near and not ahead:
            return None  # Friday, said on a Friday
        day = now.date() + timedelta(days=ahead)
        if each["part"] and "clock" not in found:
            return None
    if not (each := found.get("clock")):
        return what, day, None
    part = ((found["day"]["part"] if "day" in found else None) or each["part"] or "").lower()
    half = (each["ha"] or "").lower() or {"morning": "am", "afternoon": "pm", "evening": "pm"}.get(part, "")
    if each["a"].lower() == "noon":
        return what, day, (12, 0, "pm")
    if re.fullmatch(r"(?:1[3-9]|2[0-3]):\d\d", each["a"]):
        return what, day, (int(each["a"][:2]) - 12, int(each["a"][3:]), "pm")
    return (what, day, (*at, half)) if (at := clock(each["a"])) else None


THE_ALARM = Pattern(r"(?:my|the) alarm(?: (?:for|on|of) (?P<day>.+))?", re.I)
_ALARM_OFF = Pattern(r"(?:please )?(?:(?:turn|switch) off|cancel|delete|remove|stop) (?P<what>(?:my|the) alarm(?: (?:for|on) (?:today|tomorrow|" + _DAY + r"))?)|(?:please )?(?:turn|switch) (?P<what2>(?:my|the) alarm) off", re.I)
_ALARM_TO = Pattern(r"(?:please )?(?:move|change|set|push|put|shift) (?:my|the) alarm (?P<when>(?:to|for|on) .+)", re.I)


def alarm_off(text: str) -> str | None:
    match = _ALARM_OFF.fullmatch(re.sub(r"(?:,? please)?[.!]*$", "", text.strip(), flags=re.I))
    return match and (match["what"] or match["what2"])


def alarm_to(text: str, now: datetime) -> tuple[date | None, tuple[int, int, str] | None] | None:
    match = _ALARM_TO.fullmatch(text.strip())
    found = moves(f"Move the thing {match['when']}", now) if match else None
    return found[1:] if found and found[0] == "the thing" else None


_LENGTH = r"(?P<n>half an|an?|[\w-]+(?: [a-z]+)?) (?P<u>hour|minute)s?"
_LONGER = Pattern(rf"(?:please )?(?:make (?P<what>(?:the|my|our) .+?|it|that) {_LENGTH} (?P<way>longer|shorter)|extend (?P<what2>(?:the|my|our) .+?|it|that) by {_LENGTH.replace('?P<n>', '?P<n2>').replace('?P<u>', '?P<u2>')})", re.I)
_BLOCKS = Pattern(rf"(?:please )?(?:book|block|reserve)(?: me| out| off)? (?P<long>{_LENGTH}) (?:for|of) (?P<rest>.+)", re.I)


def _minutes(count: str, unit: str) -> int | None:
    count = count.lower()
    many = 0.5 if count == "half an" else 1 if count in ("a", "an") else int(count) if count.isdigit() else number(count)
    minutes = int(many * (60 if unit.lower() == "hour" else 1)) if many else 0
    return minutes if 5 <= minutes <= 720 else None


def longer(text: str) -> tuple[str, int] | None:
    """What, and by how many minutes, in "make the gym half an hour longer"."""
    match = _LONGER.fullmatch(re.sub(r"(?:,? please)?[.!]*$", "", text.strip(), flags=re.I))
    if not match or not (minutes := _minutes(match["n"] or match["n2"], match["u"] or match["u2"])):
        return None
    what = match["what"] or match["what2"]
    if what.lower() not in ("it", "that") and _NOT_ONE.search(what):
        return None
    return what, -minutes if (match["way"] or "").lower() == "shorter" else minutes


_FIGURE = rf"half an|an?|\d{{1,3}}|(?:{'|'.join([*TENS, *ONES])})(?:[ -](?:{'|'.join(ONES)}))?"
_PUSHED = Pattern(rf"(?:please )?(?P<do>move|push|shift|postpone|delay|bring|put|make) (?P<what>.+?)(?: (?P<back>back|forward|earlier))?(?: by)? (?P<n>{_FIGURE}) (?P<u>hour|minute)s?(?: (?P<way>later|earlier|back|forward))?", re.I)


def pushed(text: str) -> tuple[str, int] | None:
    """What, and by how many minutes: "move my meeting with Ram an hour later". "Forward" may be either, so it is none."""
    match = _PUSHED.fullmatch(re.sub(r"(?:,? please)?[.!]*$", "", text.strip(), flags=re.I))
    if not match or not (minutes := _minutes(match["n"], match["u"])):
        return None
    way, what = (match["way"] or match["back"] or ("later" if match["do"].lower() in ("postpone", "delay") else "")).lower(), match["what"]
    if way not in ("later", "back", "earlier") or what.lower() not in ("it", "that") and (_NOT_ONE.search(what) or len(what.split()) > 9):
        return None
    return what, -minutes if way == "earlier" else minutes


def blocks(text: str, now: datetime) -> dict[str, str] | None:
    """"Book an hour for the gym tomorrow at six pm"."""
    match = _BLOCKS.fullmatch(re.sub(r"(?:,? please)?[.!]*$", "", text.strip(), flags=re.I))
    return event(f"Put {match['rest']} for {match['long']} in my calendar", now) if match else None


_MEANS_IT = Pattern(r"\b(?:yes|yeah|yep|ok|okay|sure|it|that|this|them|those|again|anyway|after all|go ahead|please do|instead)\b", re.I)
_SMALL = set("a an the and or but is are was were be on in at to of for from with my your our me you i we do does did can will would what when where who which how there not no by as about have has".split())


def refused_already(text: str, args: dict[str, Any], refused: list[dict[str, Any]]) -> str:
    """The model asks once more for what was declined a moment ago, although the user speaks about something else by now."""
    if not any(each == args or args and all(each.get(key) == value for key, value in args.items()) for each in refused) or _MEANS_IT.search(text):
        return ""
    if (set(re.findall(r"[^\W_]+", text.lower())) - _SMALL) & set(re.findall(r"[^\W_]+", " ".join(map(str, args.values())).lower())):
        return ""
    return "the user declined exactly this a moment ago and does not ask for it now. Leave it. Answer only the newest message"


_CORRECTS = Pattern(r"(?:oh |sorry |wait )*(?:no|actually|i meant?|make (?:it|that)|rather|not that|sorry|wait)(?:,? (?:no|sorry|wait|actually|i meant?|i said|make (?:it|that)|rather))*,? (?P<rest>(?:(?:at|on|to|for|the) )?\S.*)", re.I)


def corrects(text: str, now: datetime) -> tuple[date | None, tuple[int, int, str] | None] | None:
    """The other day or time in "no, at four", said right after something was entered or moved."""
    match = _CORRECTS.fullmatch(re.sub(r"[,.!]+(?=\s|$)", "", text).strip())
    found = moves(f"Move the thing to {re.sub(r'^(?:to|for) ', '', match['rest'], flags=re.I)}", now) if match else None
    return found[1:] if found and found[0] == "the thing" else None


_EVERY = Pattern(rf",? (?:every|each) (?P<days>{_DAY}(?:(?:, | and |, and ){_DAY})*)\b", re.I)


def repeating(text: str, now: datetime) -> dict[str, str] | None:
    """"Yoga every Monday at seven in the morning": the first time, and the days on which it comes again."""
    if not (match := _EVERY.search(text)):
        return None
    days = [each for each in WEEK if each.lower() in re.findall(_DAY, match["days"].lower())]
    found = []
    for each in days:
        near = "today" if each == WEEK[now.weekday()] else ""
        for day in (near, f"on {each}"):
            if day and (one := event(f"{text[:match.start()]} {day}{text[match.end():]}", now)):
                found.append(one)
                break
    if len(found) != len(days):
        return None
    return {**min(found, key=lambda one: one["start"]), "repeats": ",".join(each.lower() for each in days)}


def _ordinal(text: str) -> int:
    said = text.lower().replace("-", " ")
    if match := re.match(r"\d+", said):
        return int(match[0])
    if said in (more := {"sixteenth": 16, "seventeenth": 17, "eighteenth": 18, "nineteenth": 19, "twentieth": 20, "thirtieth": 30}):
        return more[said]
    ten, _, one = said.rpartition(" ")
    return {"twenty": 20, "thirty": 30}.get(ten, 0) + ORDINALS.get(one, 0)


LATER = Pattern(r"(?:please |can you |could you )?(?:(?P<lock>(?:b?lock|knock) (?:the |my )?(?:screen|computer))|(?P<pause>(?:pause|stop) (?:the |my )?(?:music|video|player|song))|(?P<mute>mute (?:the |my )?(?:sound|computer|volume))|(?P<sleep>put (?:the |my |this )?(?:computer|laptop) to sleep|(?:go to )?sleep)) (?P<when>(?:in|at|tonight|tomorrow)\b.+?)(?: please)?", re.I)


def later(text: str) -> dict[str, Any] | None:
    """"Lock the screen in five minutes" and "Stop the music at 11 pm"."""
    said = re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", re.sub(r"[.!]*$", "", text.strip()), flags=re.I)
    if MORE_TO_DO.search(said) or not (match := LATER.fullmatch(said)) or not (when := _when(match["when"])):
        return None
    return {"what": next(each for each in ("lock", "pause", "mute", "sleep") if match[each]), "when": when}


def expense(text: str) -> dict[str, Any] | None:
    """"I spent four hundred and fifty rupees on lunch". Another currency or another day is for the model."""
    said = re.sub(r"(?: today)?[.!]*$", "", text.strip(), flags=re.I).replace("’", "'")
    if before := re.fullmatch(r"(?P<rest>.+?) yesterday|yesterday,? (?P<rest2>i .+)", said, re.I):
        found = expense(before["rest"] or before["rest2"])
        return {**found, "day": "yesterday"} if found and "day" not in found else None
    if MORE_TO_DO.search(said.partition(" ")[2]) or not (match := SPENT.fullmatch(said)) or OTHER_DAY.search(match["what"]):
        return None
    for more in re.split(r"\band\b|,\s", match["what"])[1:]:  # "and 800 for internet" is an expense of its own
        if (another := re.match(r" *(?:another )?(?:rs\.?|npr)? ?(.+?)(?: rupees)? (?:for|on)\b", more, re.I)) and number(another[1]):
            return None
    amount = number(re.sub(r"^(?:rs\.?|npr) ?", "", match["n"], flags=re.I))
    return {"amount": str(amount), "what": match["what"].strip()} if amount else None


LENT = Pattern(r"(?:please )?(?:(?:note|write down) (?:that )?)?i(?:'ve| have)?(?: just)? (?:lent (?P<who>[^\W\d_]+) (?P<n>.+?)|borrowed (?P<n2>.+?) from (?P<who2>[^\W\d_]+))(?P<day> today| yesterday)?", re.I)
LENT_ME = Pattern(r"(?:please )?(?:(?:note|write down) (?:that )?)?(?P<who>[^\W\d_]+) (?:has |just )*(?:lent|loaned) me (?P<n>.+?)(?P<day> today| yesterday)?", re.I)
_BACK_BY = Pattern(rf"(?:,? and|,|\.|;)? (?:(?:(?:i|he|she|they)(?:'ll|'ve)? )?(?:(?:have|has|need|needs|must|should|will|want|wants|got|promised)(?: to)? )?(?:give|gives|pay|pays|return|returns)(?: (?:it|that|them|him|her|me))*(?: back)?|due|to be paid back|back)(?: by| on| until)? (?P<day>tomorrow|(?:next |this )?{_DAY})", re.I)


OWED = Pattern(r"(?:please )?(?:(?:note|write down) (?:that )?)?(?:i (?:still )?owe (?P<who2>[^\W\d_]+) (?P<n2>.+?)|(?P<who>[^\W\d_]+) (?:still )?owes me (?P<n>.+?))(?: (?:for|from) (?P<what>[^\d]+))?", re.I)


def debts(text: str) -> list[dict[str, Any]]:
    """ "Hari owes me 500 and Mina owes me 200", when each of them is plain. Else nothing."""
    parts = re.split(r",? and (?:also )?|, ", text.strip().rstrip(".!"))
    out = [lent(each) for each in parts]
    return [each for each in out if each] if len(out) > 1 and all(out) else []


def lent(text: str) -> dict[str, Any] | None:
    """"I lent Bikash 500 rupees yesterday", "I borrowed 2000 from Asha", "Mina lent me 500 and I have to give it back next Tuesday"."""
    plain = text.strip().rstrip(".!").replace("’", "'")
    back = next((each for each in _BACK_BY.finditer(plain) if each.end() == len(plain)), None)
    if back:
        found = lent(plain[: back.start()])
        return {**found, "due": re.sub(r"^this ", "", back["day"].lower())} if found and "due" not in found else None
    if (mine := LENT_ME.fullmatch(plain)) and mine["who"].lower() not in (*NOBODY, "he", "she", "him", "her", "them", "my", "the"):
        plain = f"I borrowed {mine['n']} from {mine['who']}{mine['day'] or ''}"
    if owed := OWED.fullmatch(plain):
        who = owed["who"] or owed["who2"]
        amount = number(re.sub(r"^(?:rs\.?|npr) ?| (?:nepali )?(?:rupees|rs|npr)$", "", owed["n"] or owed["n2"], flags=re.I))
        if not amount or who.lower() in (*NOBODY, "he", "she", "him", "her", "them", "my", "the"):
            return None
        who = who[:1].upper() + who[1:]
        return {"kind": "owed", "title": who, "fields": {"who": who, "direction": "to me" if owed["who"] else "by me", "amount": amount, "currency": "NPR"}, **({"note": owed["what"].strip()} if owed["what"] else {})}
    if not (match := LENT.fullmatch(plain)):
        return None
    who, amount = match["who"] or match["who2"], number(re.sub(r"^(?:rs\.?|npr) ?| (?:nepali )?(?:rupees|rs|npr)$", "", match["n"] or match["n2"], flags=re.I))
    if not amount or who.lower() in ("him", "her", "them", "you", "it", "a", "an", "the", "my", "our", "someone", "somebody", "out"):
        return None
    note = {"note": f"since {(date.today() - timedelta(days=1)).isoformat()}"} if (match["day"] or "").strip().lower() == "yesterday" else {}
    return {"kind": "owed", "title": who[:1].upper() + who[1:], "fields": {"who": who[:1].upper() + who[1:], "direction": "to me" if match["who"] else "by me", "amount": amount, "currency": "NPR"}, **note}


PAID_BACK = Pattern(r"(?:(?P<who>[^\W\d_]+) (?:has |have |just )*(?:gave|paid|given) me back (?P<n>.+)|(?P<who2>[^\W\d_]+) (?:has |have |just )*(?:gave|paid|returned|given) me (?P<n2>.+) back|i(?:'ve| have)? (?:just )?(?:gave|paid|given) (?P<who3>[^\W\d_]+) back (?P<n3>.+))", re.I)


ALL_BACK = Pattern(r"(?P<who>[^\W\d_]+) (?:has |have |just )*(?:paid|gave|given) me back(?: (?:everything|all of it|the money|in full|it all))?|i(?:'ve| have)? (?:just )?(?:paid|gave|given) (?P<who2>[^\W\d_]+) back(?: (?:everything|all of it|the money|in full|it all))?|i(?:'ve| have)? (?:just )?(?:gave|given|returned) (?P<who3>[^\W\d_]+) (?:his|her|their|the) money back", re.I)
NOBODY = ("you", "i", "it", "nobody", "who", "somebody", "someone", "and", "they", "bank", "never", "not", "hasn't")


def paid_back(text: str) -> tuple[str, str, int] | None:
    """"He gave me back 200", "I paid Ram back 500 rupees": who (empty for he or she), the direction of the debt, and how much."""
    plain = re.sub(r" today$", "", text.strip().rstrip(".!").replace("’", "'"), flags=re.I)
    if match := ALL_BACK.fullmatch(plain):  # nothing for the amount: all that is open
        who = match["who"] or match["who2"] or match["who3"]
        return None if who.lower() in NOBODY else ("" if who.lower() in ("he", "she", "him", "her") else who, "by me" if not match["who"] else "to me", 0)
    if not (match := PAID_BACK.fullmatch(plain)):
        return None
    who, amount = match["who"] or match["who2"] or match["who3"], number(re.sub(r"^(?:the |rs\.?|npr) ?| (?:nepali )?(?:rupees|rs|npr)$", "", match["n"] or match["n2"] or match["n3"], flags=re.I))
    if not amount or who.lower() in NOBODY:
        return None
    return "" if who.lower() in ("he", "she", "him", "her") else who, "by me" if match["who3"] else "to me", amount


SPELL = Pattern(r"(?:please |can you |could you )*(?:how (?:do|would) (?:you|i) spell|how is|spell)(?: out)?(?: the word)? (?P<word>[^\W\d_]{2,30})(?P<end> spelled| spelt)?(?: please)?", re.I)


def spelling(text: str) -> str:
    """A model sees pieces of words and not their letters, and gets this wrong."""
    match = SPELL.fullmatch(text.strip().rstrip("?.!"))
    if not match or not match["word"].isascii() or text.lower().lstrip().startswith("how is") != bool(match["end"]):
        return ""
    return f"{match['word'].capitalize()}: {', '.join(match['word'].upper())}."


FOREIGN = {"dollar": "USD", "us dollar": "USD", "euro": "EUR", "pound": "GBP", "indian rupee": "INR", "$": "USD", "€": "EUR", "£": "GBP"}
ABROAD = Pattern(r"(?:what(?:'s| is| are)|how much (?:is|are)|convert) (?:(?P<sign>[$€£]) ?)?(?P<n>[\w,. ]+?)(?: (?P<name>us dollar|dollar|euro|pound|indian rupee)s?)?(?: (?:in|to|into) (?:nepali |nepalese )?(?:rupees|npr|nrs))?", re.I)


def foreign_money(text: str) -> str:
    """"What's two hundred dollars in rupees?" the way the tool for rates has it. Anything else stays as it is."""
    match = ABROAD.fullmatch(text.strip().rstrip("?.!").replace("’", "'"))
    code = FOREIGN.get((match["sign"] or match["name"] or "").lower()) if match else None
    plain = match["n"].replace(",", "") if match else ""
    amount = plain if re.fullmatch(r"\d+(?:\.\d+)?", plain) else number(match["n"]) if match else None
    return f"how much is {amount} {code} in NPR" if code and amount else text


def expenses(text: str) -> list[dict[str, Any]]:
    """Two or more in one sentence, each with its own amount: "I paid 1200 for electricity and 800 for internet". Empty when any part is not plain."""
    said = re.sub(r"(?: today)?[.!]*$", "", text.strip(), flags=re.I)
    parts = re.split(r"(?:,\s+(?:and\s+)?|\s+and\s+)(?=(?:rs\.?|npr)?\s*\d[\d,.]*(?:\s+rupees)?\s+(?:for|on)\s)", said, flags=re.I)
    found = [expense(each if index == 0 else f"I spent {each}") for index, each in enumerate(parts)]
    if any(each and "day" in each for each in found):
        return []  # "300 for lunch yesterday and 20 for tea": whose day is it
    return [each for each in found if each] if len(found) > 1 and all(found) else []


OFF = Pattern(r"(?:please )?(?:take|cross|tick|scratch|remove) (?:the |my )?(?P<what>[\w' -]+?)(?: (?:off|from)(?: (?:my |the |our )?(?!the list)(?P<name>[\w' -]+?) list| the list| (?:it|there|that))?(?: again)?)(?: please)?|(?:please )?(?:take|cross|tick) off (?:the |my )?(?P<what2>[\w' -]+?)(?: again)?(?: please)?|(?:please )?(?:remove|delete) (?:the |my )?(?P<what3>[\w' -]+?)(?: again)?(?: please)?", re.I)


GOT = Pattern(r"(?:i(?:'ve| have)? )?(?:just )?(?:got|bought) (?P<what>.+?)(?: (?:now|already|today))?", re.I)


def got(text: str) -> list[str]:
    """What was bought: "Got the bread", "I bought milk and eggs". Only what stands on a list is ticked off."""
    match = GOT.fullmatch(re.sub(r"[.!]*$", "", text.strip().replace("’", "'")))
    return [re.sub(r"^(?:the|some|a|an) ", "", each.strip(), flags=re.I) for each in re.split(r",\s*(?:and )?|\s+and\s+", match["what"]) if each.strip()] if match else []


def off_a_list(text: str) -> tuple[str, str] | None:
    """The list, empty when it was not named, and what comes off it: "Take the onions off again"."""
    if not (match := OFF.fullmatch(re.sub(r"[.!]*$", "", text.strip()))):
        return None
    name = (match["name"] or "").strip()
    return "" if name.lower() in ("the", "my", "our") else name, (match["what"] or match["what2"] or match["what3"]).strip()


CLEARED = Pattern(r"(?:please )?(?:(?:clear|empty|wipe)(?: out)? (?:the|my|our)(?P<name>(?: [\w-]+){0,3}?) list|(?:tick|take|cross) (?:everything|all of it) off (?:the|my|our)(?P<name2>(?: [\w-]+){0,3}?) list)(?: please)?", re.I)
BEGUN = Pattern(r"(?:please )?(?:(?:can|could) you )?(?:start|make|create|begin|write)(?: me)? (?:a|my|the)(?: new)? (?P<name>[\w-]+(?: [\w-]+)?) list with[: ]+(?P<what>.+)", re.I)


_OUT_OF = Pattern(r"(?:(?:we|i)(?:'re| are|'m| am)(?: all| almost| nearly)? out of|(?:we|i)(?:'ve| have)? (?:just |almost |nearly )?(?:ran|run) out of|(?:we|i) need (?:some )?more|we(?: still)? need(?: some)?|(?:we|i)(?: still)? (?:need|have) to (?:buy|get)(?: some| an?)?|(?:please )?(?:get|buy)(?: me| us)? some) (?P<what>[a-z]+(?: [a-z]+){0,2})(?: again)?", re.I)
_GOODS = Pattern(r"i need (?:some )?(?P<what>(?:(?:aa|aaa|new|fresh|light|toilet|paper|dish|laundry|trash|garbage|olive|cooking|tooth) ?)?(?:batter(?:y|ies)|bulbs?|paper|towels?|soap|shampoo|tooth(?:paste|brush(?:es)?)|detergent|bags|milk|bread|eggs|butter|cheese|rice|flour|sugar|salt|tea|coffee|oil|onions|potatoes|tomatoes|vegetables|fruits?|apples|bananas|lentils|tissues|groceries))", re.I)
_NOT_BOUGHT = Pattern(r"\b(?:the|my|our|your|this|that|time|luck|town|here|there|ideas?|office|money|cash|control|options|danger|sync|order|reach|sight|breath|patience|work|bed|space|memory|disk|battery|power|energy|sleep|help|people|information|details|practice|date|focus|petrol|fuel|gas|medicine|pills?|insulin|than|to|for|on|in|at|a|an|it|them|you|him|her|us|and|or|by|with|from|of|rest|air|fresh air|break|change|changes|plan|talk|rain|answers?|music|tickets?|up|out|ready|home|married|started|going|today|tomorrow|tonight|now|soon|\w+ing|house|car|flat|visa|passport)\b", re.I)
_IN_A_SHOP = Pattern(r"(?:^| )(?:milk|bread|eggs?|butter|ghee|cheese|paneer|yog(?:h)?urt|curd|cream|rice|flour|atta|sugar|salt|pepper|spices?|turmeric|cumin|masala|tea|coffee|juice|water|soda|beer|wine|oil|vinegar|honey|jam|sauce|ketchup|noodles|pasta|cereal|oats|biscuits?|cookies?|crisps|chips|snacks|chocolates?|"
                       r"lentils|dal|beans|nuts|onions?|garlic|ginger|potato(?:es)?|tomato(?:es)?|carrots?|cabbage|cauliflower|spinach|cucumbers?|chill?ies|lemons?|limes?|apples?|bananas?|oranges?|mango(?:es)?|grapes?|fruits?|vegetables|veggies|salad|meat|chicken|fish|mutton|buff|pork|sausages?|momos?|"
                       r"soap|shampoo|conditioner|toothpaste|tooth ?brush(?:es)?|razors?|deodorant|tissues?|toilet (?:paper|rolls?)|paper towels?|napkins?|diapers?|nappies|detergent|dish ?soap|washing powder|bleach|sponges?|(?:trash|garbage|bin|rubbish) bags|foil|candles?|matches|light ?bulbs?|batter(?:y|ies)|"
                       r"tape|glue|pens?|pencils?|notebooks?|envelopes?|stamps?|printer (?:ink|paper)|ink|(?:cat|dog|pet) food|groceries)$", re.I)
_EMPTY_LIST = Pattern(r"(?:please )?(?:(?:can|could) you )?(?:start|make|create|begin)(?: me)? (?:a|another)(?: new)? (?:list (?:called|named|for) (?:my |the |our )?(?P<name>[\w-]+(?: [\w-]+)?)|(?P<name2>[\w-]+(?: [\w-]+)?) list)(?: please)?", re.I)
_IS_DONE = Pattern(r"(?:please )?(?:mark|tick|check) (?:off )?(?P<what>.+?) (?:as )?(?:done|finished|complete|completed|off)|(?:okay |ok |so )?i(?:'m| am) (?:done|finished) with (?P<what2>(?:the|my|our) .+)|(?:okay |ok |so )?i(?:'ve| have)? (?:just |already |finally )*(?:finished|completed|did|done) (?P<what3>.+ (?:thing|task))|(?P<what4>(?:the|my|our) .+) is (?:done|finished)(?: now)?", re.I)


def ran_out(text: str) -> str | None:
    """What has to be bought: "We're out of coffee"."""
    plain = re.sub(r"[.!]*$", "", text.strip().replace("’", "'"))
    if match := _GOODS.fullmatch(plain):
        return match["what"].lower()
    match = _OUT_OF.fullmatch(plain)
    if not match or _NOT_BOUGHT.search(match["what"]) or not re.search(r"\bbuy\b", plain, re.I) and not _IN_A_SHOP.search(match["what"]):
        return None  # "we need love", "we ran out of road"
    return match["what"].lower()


def an_empty_list(text: str) -> str | None:
    """The name in "make a new list called holiday"."""
    match = _EMPTY_LIST.fullmatch(re.sub(r"[.!?]*$", "", text.strip()))
    name = (match["name"] or match["name2"]) if match else ""
    return None if not name or re.search(r"\b(?:to[ -]?do|tasks?|reminders?|play|price|contacts?|guest|new|of|with|short|long|quick|me|all|every\w*)\b", name, re.I) else name


def is_done(text: str) -> str | None:
    """The task in "mark renew my passport as done" and "I finished the passport thing"."""
    match = _IS_DONE.fullmatch(re.sub(r"[.!]*$", "", text.strip().replace("’", "'")))
    if not match or re.search(r"\b(?:not|never|half|almost|nearly|and|but|if|when|everything|all|it|that|this|what)\b", text, re.I):
        return None
    return re.sub(r" (?:thing|task)$", "", next(filter(None, match.groups())), flags=re.I)


def cleared(text: str) -> str | None:
    """The list that is to be empty, "" when it was not named: "Clear the shopping list"."""
    match = CLEARED.fullmatch(re.sub(r"[.!]*$", "", text.strip()))
    return (match["name"] or match["name2"] or "").strip() if match else None


def a_new_list(text: str) -> tuple[str, list[str]] | None:
    """The same for "Start a shopping list with milk, bread and eggs"."""
    match = BEGUN.fullmatch(re.sub(r"[.!?]*$", "", text.strip()))
    if not match or re.search(r"\b(?:to-?do|task|reminder|play|price|contact|guest|new)\b", match["name"], re.I):
        return None
    return for_a_list(f"add {match['what']} to my {match['name']} list")


def in_a_sentence(text: str) -> list[str]:
    """The things of "Two eggs, one cup milk and a pinch of salt." or "You need flour, sugar, eggs and milk.": the first sentence that is a list."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+|\s+[—–]\s+", text):
        body = re.sub(r"^.*?(?:\b(?:needs?|use|takes?|gather|ingredients(?: are)?)\b:?|:)\s+", "", sentence.strip(), count=1, flags=re.I).rstrip(".!")
        parts = [each.strip() for each in re.split(r",\s*(?:and\s+)?", re.sub(r"\s+(?:if|for|to taste)\b[^,]*$", "", body)) if each.strip()]
        if len(parts) >= 3 and (last := re.fullmatch(r"(.+?)\s+and\s+(?!a (?:half|quarter)\b)(.+)", parts[-1])):
            parts[-1:] = [last[1], last[2]]
        if len(parts) >= 4 and all(len(each.split()) <= 7 and not re.match(r"(?:then|until|stir|mix|whisk|add|fry|bake|cook|heat|pour|serve|boil|rinse|i|you|it|that|so|but|or|if|when|which)\b", each, re.I) for each in parts):
            return parts
    return []


def for_a_list(text: str) -> tuple[str, list[str]] | None:
    """The list and what goes on it: "Add milk, eggs and bread to my shopping list"."""
    said = re.sub(r"[.!]*$", "", text.strip())
    if MORE_TO_DO.search(said) or not (match := LIST.fullmatch(said)):
        return None
    things = [each.strip(" .") for each in re.split(r",\s*(?:and )?|\s+and\s+", match["what"])]
    things = [re.sub(r"^(?:some|a|an) ", "", each, flags=re.I) for each in things if each]
    if any(re.match(r"(?:what|that|this|those|these|it|them|everything|all|(?:the )?(?:ingredients|items|things)|the rest|the others?|whatever|anything|something|more)\b", each, re.I) for each in things):
        return None  # that points at something, and the model knows at what
    return (match["name"].strip(), things) if things and len(things) <= 12 and all(len(each.split()) <= 8 for each in things) else None


TO_DO = Pattern(r"(?:please )?(?:(?:can|could) you )?(?:add|put) (?P<what>.+?) (?:to|on|onto) (?:my |the )?(?:to[ -]?do|task)s?(?: list)?(?: please)?", re.I)
AMOUNT = r"(?P<n>\d{1,3}(?:[.,]\d{1,2})?|[a-z]+(?:[ -][a-z]+){0,4}?)(?P<half> and a half)?"
SLEPT = Pattern(rf"i(?:'ve| have)? (?:only |just )?slept (?:for )?(?:only |about |around )?{AMOUNT} hours?(?: last night| tonight| today)?")
WEIGH = Pattern(rf"(?:i(?: now)? weigh|my weight is)(?: now)? (?:about |exactly )?{AMOUNT} ?(?:kg|kgs|kilos?|kilograms?)(?: now| today| this morning)?")
WEIGHED = Pattern(r"(?:what (?:was|is) my (?:last )?weight(?: last time| now)?|(?:how much|what) (?:do|did) i weigh(?: last time| now| last)?)")
TOOK = Pattern(r"i(?:'ve| have)? (?:just |already )*(?:took|taken) (?:my |the )?(?P<what>[a-z][\w -]*?)(?: (?:already|now|just now|today|this morning|tonight|this evening))?")


_COMMANDS = Pattern(r"\s*,? (?:and|then|and then|and also)(?: please)? (?=(?:add|put|remind|set|start|turn|switch|mute|unmute|play|pause|stop|open|lock|take|make|wake|i spent|skip)\b)", re.I)
_ENDS_WITH_TIME = Pattern(r"\b(?:(?:at|by|until) [\w:]+(?: thirty| fifteen| [ap]\.?m| o'?clock)?|in (?:\w+ ){1,3}(?:minute|hour|day|week)s?|on \w+day|today|tonight|(?:tomorrow|\w+day)(?: morning| evening| afternoon| night)?)$", re.I)
_GOES_ON = Pattern(r"(?:please )?(?:remind|tell|note|write|remember|wake|i need|i have|i must|i want|say|send|call|dictate|type)\b", re.I)


def two_things(text: str) -> list[tuple[str, str]]:
    """The ways to take a sentence for two requests: "Add milk to my shopping list and remind me to buy it at six". Whoever asks has to know both."""
    said, out = text.strip().rstrip(".!"), []
    for each in _COMMANDS.finditer(said):
        first, second = said[: each.start()].strip(), said[each.end():].strip()
        if _GOES_ON.match(first) or reminder(first) or event(first, datetime.now()):  # "remind me at six to lock the door and turn off the radio" is one thing
            if not _ENDS_WITH_TIME.search(first):
                continue
        if re.search(r"\b(?:it|them|that|those)\b", second, re.I):
            listed = for_a_list(first)
            if not listed:
                continue
            second = re.sub(r"\b(?:it|them|that|those)\b", " and ".join(listed[1]), second, count=1, flags=re.I)
        out.append((first, second))
    return out


def _plain(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").split()).rstrip(".! ")


def to_do(text: str) -> str | None:
    """What goes on the list of tasks: "Add call the plumber to my to do list". It stays one task, also with an "and" in it."""
    match = TO_DO.fullmatch(re.sub(r"[.!]*$", "", text.strip()))
    if match is None or MORE_TO_DO.search(text) or len(match["what"].split()) > 12:
        return None
    if re.match(r"(?:what|that|this|those|these|it|them|everything|all|the rest|the others?|whatever|anything|something|more)\b", match["what"], re.I):
        return None  # that points at something, and the model knows at what
    return match["what"].strip(" ,\"'")


def _amount(match: re.Match[str]) -> float | None:
    count = float(match["n"].replace(",", ".")) if match["n"][0].isdigit() else number(match["n"])
    return None if count is None else count + (0.5 if match["half"] else 0)


def slept(text: str) -> float | None:
    """The hours of "I slept seven and a half hours" and "I slept badly, only five hours"."""
    plain = re.sub(r"^((?:i|i've|i have) (?:only |just )?slept) (?:very |really |quite |so |pretty )?(?:badly|poorly|well|great|terribly|fine|okay|good|little|bad)(?: last night)?,? (?:and |but )?(?=(?:only |just |for |about |around )*[\w-]+(?: [\w-]+){0,4} hours?\b)", r"\1 ", _plain(text))
    match = SLEPT.fullmatch(re.sub(r"\b(only|just) \1\b", r"\1", plain))
    hours = _amount(match) if match else None
    return hours if hours and hours <= 24 else None


def weigh(text: str) -> float | None:
    """The kilos of "I weigh seventy two kilos"."""
    match = WEIGH.fullmatch(_plain(text))
    kilos = _amount(match) if match else None
    return kilos if kilos and 2 <= kilos <= 400 else None


def one_to_five(text: str) -> int | None:
    """The answer to "from one to five"."""
    match = re.fullmatch(r"(?:(?:i feel|i'm|i am|it's|a|an|and|for|about|maybe|like|say|well|today|oh|um) )*(?P<n>[1-5]|one|two|three|four|five)(?: out of (?:five|5)| of (?:five|5)| today| please| i think| i guess)*", re.sub(r"[,.!]", "", _plain(text)))
    heard = {"for": 4, "to": 2, "too": 2}.get(_plain(text))  # how a short "four" or "two" is written down; she says the number back
    return number(match["n"]) if match else heard


def took(text: str) -> str | None:
    """What was taken: "I took my vitamins". Whether it is a medicine is for the records to say."""
    match = TOOK.fullmatch(_plain(text))
    return match["what"] if match else None


# days

DAY_KEYS = {"start", "day", "when", "due", "date", "from_day", "from_date"}


def wrong_day(text: str, args: dict[str, Any], today: date) -> str:
    """The words for the model when somebody said Friday and the call has a date that is a Thursday. Empty when it fits or cannot be known."""
    named = {each.capitalize() for each in re.findall(r"\b(" + "|".join(WEEK) + r")\b", text, re.I)}
    if len(named) != 1 or re.search(r"\b(?:before|after|except|until|till|since|every|not|from|week|weeks|than)\b|day's\b", text, re.I):
        return ""
    [name] = named
    given = [str(value) for key, value in args.items() if key in DAY_KEYS]
    for step in args["steps"] if isinstance(args.get("steps"), list) else []:
        given += [each[1] for each in re.finditer(r"\b(?:" + "|".join(sorted(DAY_KEYS)) + r")=['\"]?(\d{4}-\d{2}-\d{2})", str(step))]
    for value in given:
        try:
            day = date.fromisoformat(value[:10])
        except ValueError:
            continue
        if WEEK[day.weekday()] != name:
            ahead = today + timedelta(days=(WEEK.index(name) - today.weekday()) % 7)
            return (f"{day} is a {WEEK[day.weekday()]}, but the user said {name}. The coming {name} is {ahead}, the one before it {ahead - timedelta(days=7)}. "
                    "Nothing was done. Call it again with the right date, and give the user that date.")
    return ""


_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_IN_WORDS = Pattern(rf"\b(?:(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<m1>{'|'.join(_MONTHS)})|(?P<m2>{'|'.join(_MONTHS)}) (?P<d2>\d{{1,2}})(?:st|nd|rd|th)?)\b", re.I)


IT_WAS = Pattern(r"\b(?:last|past|ago|yesterday|since|was|were|did|had|spent|paid|bought|met|went|took|got|gave|saw|visited|finished|sent|called|wrote|made|happened|born|birthday|anniversary|happen)\b", re.I)


def _dates_named(text: str) -> list[tuple[int, int]]:
    """Month and day of every "21 January" and "the twenty first of January" that has no year."""
    spelt = re.sub(r"\b(?:(twenty|thirty)[ -])?(" + "|".join(ORDINALS) + r")(?= (?:of )?(?:" + "|".join(_MONTHS) + r")\b)", lambda each: str(({"twenty": 20, "thirty": 30}.get((each[1] or "").lower(), 0)) + ORDINALS[each[2].lower()]), text, flags=re.I)
    return [(_MONTHS.index((match["m1"] or match["m2"]).lower()) + 1, int(match["d1"] or match["d2"])) for match in _IN_WORDS.finditer(spelt) if not re.match(r",? ?(?:20\d\d|twenty)\b", spelt[match.end():], re.I)]


def _date_ahead(text: str, today: date) -> str:
    """The hint for a date without a year that is over in this one: in December a model puts "21 January" into the January before."""
    if IT_WAS.search(text):
        return ""
    ahead = []
    for month, day in dict.fromkeys(_dates_named(text)):
        with suppress(ValueError):
            if date(today.year, month, day) < today:
                ahead.append(date(today.year + 1, month, day))
    said = " and ".join(f"{each.day} {_MONTHS[each.month - 1].capitalize()} here is {WEEK[each.weekday()]} {each}" for each in ahead)
    return f"Sakura: {said}, the coming one. Use this date in every step and say it." if said else ""


def year_that_is_over(text: str, args: dict[str, Any], today: date) -> str:
    """The words for the model when it plans "21 January" for the January that is over."""
    if IT_WAS.search(text) or re.search(r"\b20\d\d\b", text) or not _date_ahead(text, today):
        return ""
    named = set(_dates_named(text))
    for each in _dates_in(args):
        day = date.fromisoformat(each)
        if day < today and (day.month, day.day) in named:
            return f"{each} is over. {_date_ahead(text, today).removeprefix('Sakura: ')} Nothing was done. Call it again with that date."
    return ""


def _named_day(day: int, month: str, today: date) -> str:
    at = _MONTHS_SAID.index(month.lower()) + 1
    found = date(today.year + ((at, day) < (today.month, today.day)), at, day)
    return f"{WEEK[found.weekday()]} {found}"


TO_A_ROLE = re.compile(r"^\W*(?:(?:please|can you|could you|help me|i (?:want|need) you to|sakura) )*(?:write|draft|compose)\b(?: me)?(?: \w+){0,4}? (?:letter|message|note|e-?mail|mail|text) to (?:my |our |the |a )?(?P<who>landlord|landlady|neighbou?rs?|boss|manager|teacher|professor|supervisor|doctor|dentist|bank|school|university|company|office|support|colleagues?|team|plumber|electrician|carpenter|painter|mechanic|garage|insurance|librarian|library|embassy|hotel|shop|seller|tax office|gym)\b", re.I)

WRITE_TO_ROLE = re.compile(TO_A_ROLE.pattern.replace(r"\b(?: me)?(?: \w+){0,4}? (?:letter|message|note|e-?mail|mail|text) to ", " to "), re.I)  # "write to the plumber that the tap drips"


CHANGE_IT = re.compile(r"\W*(?:(?:please|now|and|ok(?:ay)?|hm+|no),? )*(?:(?:can|could) you )?(?:(?:make|write|keep) (?:it|that|this|the (?:mail|letter|draft|text)) (?:a (?:bit|little) |much |even )?(?:short|long|friend|funn|polite|formal|warm|nice|simple|clear|less|more|casual|serious|strict)\w*\b.*|(?:a (?:bit|little) |much )?(?:shorter|longer|friendlier|funnier|more (?:polite|formal|friendly|casual)|less (?:formal|stiff|polite))\b.{0,60}|(?:add|say|mention|write) (?:also |in it )?that .+|(?:shorten|rewrite|rephrase) (?:it|that|this|the (?:mail|letter|draft))\b.*)", re.I | re.S)


def redraft_meant(text: str, tools: list[str], draft: dict[str, Any] | None) -> str:
    """ "Make it shorter", right after a mail: that draft is changed. A second one lay beside it in the outbox."""
    if draft is None or not tools or tools[-1] not in ("drafts.write", "drafts.change") or draft["state"] == "sent" or not CHANGE_IT.fullmatch(text):
        return ""
    from .context import fence_untrusted

    return f"Sakura: this is about draft #{draft['id']}, which waits. Change it with drafts.change, id={draft['id']} and the whole new body. Do not write a second one. It says now:\n" + fence_untrusted("draft", f"{draft['subject']}\n\n{draft['body'][:4000]}")


def letter_meant(text: str) -> str:
    """Somebody who wants a letter to the landlord wants it now, and is not asked first who the landlord is."""
    found = TO_A_ROLE.match(text) or WRITE_TO_ROLE.match(text)
    return f"Sakura: call drafts.write now with to={found['who'].capitalize()!r}. Do not look for a contact, and do not ask for a name or an address: the owner fills it in. Write only what the owner told, without made-up details, and show the whole text in the answer." if found else ""


BEGINS = re.compile(r"\W*(?:(?:today|yesterday) )?(?:i|we)(?:'ve| have|'m| am| are|'re)? (?:just )?(?:start(?:ed|ing)|beg[au]n|beginning|building|making) (?:(?:a|an|my|on|with|to build) )*(?:new )*(?:hobby )?(?:project|build)\b(?!.*\?)"
                    r"|\W*(?:i'm|i am|we're|we are) (?:now |currently )?building (?:a|an|my|our) (?!.*\b(?:docker|image|app|website|site|api|package|release|team|case|career|habit|routine|list|house|kernel|binary)\b)[^?]+$"
                    r"|\W*(?:please )?(?:(?:start|begin|create|add|open|make) )?(?:a |my )?(?:new )?(?:hobby )?project(?: (?:called|named|for)\b|:) ?[^?]+$", re.I)
_PART = (r"(?:resistors?|capacitors?|leds?|diodes?|transistors?|screws?|bolts?|washers?|dowels?|boards?|esp32s?|arduinos?|raspberry pis?|sensors?|servos?|motors?|relays?|switches|switch|connectors?|headers?|jumper wires?|magnets?|bearings?|breadboards?|potentiometers?"
         r"|(?:rolls?|spools?) of (?:solder|filament|pla|petg|abs|wire))")
_SO_MANY = r"(?:\d{1,5}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|a dozen|a hundred)"
STOCK = re.compile(rf"\W*i(?:'ve| have)?(?: just| also| still)*(?: got| bought| ordered)? (?P<what>(?!an? ){_SO_MANY} (?:[\w.,Ωµ/-]+ ){{0,4}}?{_PART})(?: left)?(?P<where> (?:in|on) (?:the|my) [\w ]{{2,40}})?\W*", re.I)
USED_UP = re.compile(rf"\W*i(?:'ve| have)?(?: just)? (?:used(?: up)?|soldered in|took) (?P<what>{_SO_MANY}(?: of (?:the|my))? (?:[\w.,Ωµ/-]+ ){{0,4}}?{_PART})(?P<for> for (?:the|my) [\w ]{{2,40}})?\W*", re.I)
STILL_NEEDS = re.compile(r"(?!.*\?)\W*(?:for )?(?:the |my |our )?(?P<what>[\w' -]{2,60}?),? (?:(?:still|also) needs?|needs?|(?:i|we) (?:still|also) need) (?!to\b)(?P<parts>\S.*)", re.I)


THE_LOG = Pattern(r"(?i)\b(?:what does|what do|what's in|what is in|show(?: me)?|read(?: me)?|check|look (?:at|in|into)|any errors? in|summari[sz]e) (?:the|my) (?:app(?:'s|s)? |last |latest )?logs?\b(?! of| for| from)"
                  r"|\bwhy (?:can(?:'t|not)?|does|did|is|won't|doesn't|didn't) (?:the|my) (?:app|program|server|backend|script|service)\b")


def log_meant(text: str, here: Path) -> str:
    """The newest log of the project the user stands in. "The log" is that one, and nobody wants to be asked which."""
    if (named := re.search(r"(?<![\w/.~-])((?:~?/|\./)?[\w./-]{1,150}\.log)\b(?!/)", text)) and (path := here / Path(named[1]).expanduser()).is_file() and not re.search(r"\b(?:delete|remove|move|rename|copy|write|create|open)\b", text, re.I):
        return (f"Sakura: begin with ONE log.check, target={str(path)!r}: it goes through the file and gives the trouble, how often it came, and the lines before the first and after the last error. The cause often stands in the lines before. "
                "Answer from that, and do not read the file part by part, unless what they ask is not in it.")
    if not THE_LOG.search(text):
        return ""
    top = next((each for each in (here, *here.parents) if (each / ".git").exists()), None)
    if top is None:
        return ""
    logs = []
    for pattern in ("*.log", "log/*.log", "logs/*.log", "tmp/*.log", "var/log/*.log"):
        for each in top.glob(pattern):
            try:
                if re.fullmatch(r"[\w./-]{1,200}", str(each)):  # a name with words in it could be meant for the model
                    logs.append((each.stat().st_mtime, each))
            except OSError:
                continue
    return f"Sakura: the user stands in the project {top.name}, and its newest log is {max(logs)[1]}. Unless another one is named, look there with log.check, then answer. When an address or a port is refused, look at what listens there too." if logs else ""


BACK_AGAIN = re.compile(r"\b(?:get|have|bring|put|want|give me|need) (?:it|that|this|them|those|the \w+(?: \w+)?) back\b|\bi did(?: still)? (?:want|need) (?:it|that|this|them|those|the)\b|\b(?:that|this|it) was (?:a mistake|wrong|not what i (?:wanted|meant))\b", re.I)


def back_meant(text: str, last: dict[str, Any] | None, now: datetime) -> str:
    """ "Can I get it back?" just after a change. Her own undo does that exactly, and a model reaches for the shell."""
    if not last or not BACK_AGAIN.search(text) or (now - datetime.fromisoformat(last["created_at"])).total_seconds() > 3600:
        return ""
    return f"Sakura: the last change was this one: {last['summary']}. When the user wants that one back, call undo.last now: it puts everything back exactly as it was. No shell, and no question first, because it asks by itself."


def protected_meant(text: str, here: Path) -> str:
    """A file with keys that was named. The search leaves it out, and then a model says that it does not exist."""
    named = [each for each in dict.fromkeys(re.findall(r"(?<!\S)[\w./~-]*\.[\w.-]*\w", text)) if is_sensitive_path(each) and resolve_path(each, str(here)).is_file()]
    return f"Sakura: {', '.join(named)} is there, but it is protected, because it may hold keys or passwords: you cannot read it or search in it. Say so in one sentence, and that the user can open it in their own editor. Look for nothing." if named else ""


_NAMED = r"(?P<name>[A-Z][a-z]{2,20})"
SOMEBODY = (re.compile(rf"(?:^|[.!?,] ){_NAMED} (?:is coming|is visiting|helped|lent|gave|said|told|asked|wants?|likes?|loves?|hates?|invited|called|wrote|sent|needs?|and I|has (?:a |his |her )?(?:birthday|invited|asked|moved)|turns|got|gets|passed|failed|lost|won|bought|broke|made|brought|works|lives|collects?|(?:doesn't|does not|can't|cannot) (?:eat|drink|like|come)|is (?:allergic|vegetarian|vegan|coming|staying|ill|sick|sad|angry|happy|late|here|leaving|moving|getting))\b"),
            re.compile(rf"\b(?:with|from|call|thank|invite|visit|meet|tell|ask|gift for|present for|give|gave|lent|owe|owes|cook for|write to|about) {_NAMED}\b"),
            re.compile(rf"\b(?:bak(?:e|ing)|cook(?:ing)?|cake|dinner|lunch|party|surprise|card|something|buy(?:ing)?|mak(?:e|ing)|knit(?:ting)?|build(?:ing)?|print(?:ing)?)\b[^.?!\n]{{0,30}} for {_NAMED}\b(?! (?:Pi|Linux|Windows)\b)"))
_NO_NAME = frozenset("Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June July August September October November December English Nepali German French Spanish The This That What Who How Can Could Please Sakura Google Mum Mom Dad Nobody Somebody Everybody Everyone Someone It They We You He She".split())


def pronoun_unsaid(text: str, before: str = "") -> str:
    """Somebody is named, and nobody has said "he" or "she". A model guesses it from the name, whatever its general rules say."""
    told = re.compile(r"\b(?:he|she|him|her|hers|his)\b", re.I)
    if told.search(text):
        return ""

    def known(name: str) -> bool:  # "my sister Mina", or a sentence before with both the name and "she"
        kin = rf"\b(?:mother|father|mum|mom|dad|sister|brother|wife|husband|son|daughter|aunt|uncle|girlfriend|boyfriend|mrs?\.?|ms\.?),? {name}\b|\b{name},? (?:is )?my (?:mother|father|mum|mom|dad|sister|brother|wife|husband|son|daughter|aunt|uncle|girlfriend|boyfriend)\b"
        return bool(re.search(kin, f"{before} {text}", re.I)) or any(re.search(rf"\b{name}\b", each, re.I) and told.search(each) for each in re.split(r"[\n!?]|\. ", before))

    names = [each for each in dict.fromkeys(found["name"] for each in SOMEBODY for found in each.finditer(text) if found["name"] not in _NO_NAME) if not known(each)]
    if not names:
        return ""
    return f"Sakura: the user has not said whether {' or '.join(names)} is a he or a she, and a name does not tell. When you speak of them, write \"they\", \"them\" and \"their\", or the name. Do not mention this."


AN_EXAM = re.compile(r"\W*(?:(?:i have|i've got|there is|there's|we have) (?:a|an|my|our) (?:[\w-]+ ){0,3}?(?:exam|test|midterm|quiz|finals?)\b|(?:my|our|the) (?:[\w-]+ ){0,3}?(?:exam|test|midterm|finals?) is\b)[^?]*", re.I)
NO_EXAM = re.compile(r"\b(?:blood|covid|driving|unit|eye|hearing|pregnancy|test (?:is )?fail\w*|failing|green|red|result)\b", re.I)
TO_HAND_IN = re.compile(r"\W*(?:(?:i|we) (?:have to|need to|must|should|'ve got to) (?:hand in|submit|turn in|deliver|finish|send in) (?P<what>[^?]+?)|(?P<what2>(?:my|our|the) [^?]{2,60}?) is due) (?:on|by|before|until) [^?]+", re.I)


TESTS_RUN = re.compile(r"\W*(?:(?:please|now|ok|okay|and|can you|could you) )*(?:re-?run|run|repeat|try) (?:(?:the|all|my|our|its|those|these|unit)\s)*tests?\b[^.?!]{0,40}[.?!]*|\W*(?:do|are) (?:(?:the|all|my|our) )*tests (?:pass|green|ok|okay)(?: now| again)?\W*", re.I)


def tests_meant(text: str) -> str:
    """ "Run the tests again" after a change. The shell would need a yes, and her own tool does not."""
    return ("Sakura: call repos.test for this, with the project that this conversation is about, or else the one the user is in. It takes what is not committed yet, too, and needs no approval. "
            "Not the shell, unless repos.test says that it cannot run them.") if TESTS_RUN.fullmatch(text) else ""


ALLERGIC = re.compile(r"\b(?:allerg(?:ic|y|ies)|c(?:o)?eliac|intoleran(?:t|ce)|anaphyla\w+)\b", re.I)
A_MEAL = re.compile(r"\b(?:desserts?|cook\w*|eat\w*|dish(?:es)?|recipes?|snacks?|bak(?:e|ed|ing)|food|dinner|lunch|breakfast|cakes?|cookies|biscuits|sweets?|chocolates?|serve|menu|meals?|treats?|order|ice ?creams?|sorbet|kulfi|kheer|momos?|bread|cheese|sauces?|soups?|curry|drinks?)\b|^\W*(?:(?:and|so|ok|okay|then),? )*(?:what|how) about\b|\b(?:is|are|would|will) \w+(?: \w+){0,3} (?:safe|okay|ok|fine)\b", re.I)
HIDDEN_IN = {  # where it is found without being looked for. None of these is ever "usually free of it"
    r"\b(?:pea|wal|hazel|cashew ?)?nuts?\b|\b(?:almonds?|cashews?|pistachios?)\b": "nuts are often in kheer, barfi, gulab jamun (pistachio on top), halwa, kulfi, laddu, korma, brownies, pesto, granola, chocolate and ice cream",
    r"\b(?:milk|dairy|lactose)\b": "milk is often in ghee, butter, bread, biscuits, chocolate, sausages and ready sauces",
    r"\beggs?\b": "egg is often in cakes, biscuits, mayonnaise, fresh noodles, batter and glazed bread",
    r"\b(?:gluten|wheat|c(?:o)?eliac)\b": "wheat is often in soy sauce, ready hing (asafoetida), soups, sausages, semolina sweets and beer",
    r"\b(?:shellfish|shrimps?|prawns?|fish)\b": "fish or shellfish is often in curry pastes, oyster and Worcestershire sauce, kimchi and fried food from shared oil",
    r"\bsesame\b": "sesame is often in tahini, hummus, til laddu, bread, chutneys and momo sauce",
}


UNIT_FILE = re.compile(r"\b(?:write|make|create|give|show|need|want|set up)\b.*\b(?:systemd|crontab|cron ?job|cron (?:line|entry)|udev rule|logrotate)\b|\b(?:systemd|crontab|cron|logrotate)\b.*\b(?:look like|example)\b", re.I | re.S)
HOW_DISK = re.compile(r"\bhow (?:do|can|could|would) (?:i|you|one) (?:find|see|check|tell|know|figure)\b.*\b(?:disk|drive|partition|storage|space)\b", re.I)


def text_to_paste(text: str) -> str:
    """Files of the system are written by the user. She tried it first, was refused, and took 70 seconds for ten lines."""
    if UNIT_FILE.search(text):
        return ("Sakura: such files lie outside of what you can write, so call no tool for them and read nothing first. Write each file with its path in a code block, ready to paste, then the commands that switch it on and one that shows that it works. "
                "Only what was asked for: no random delay, no other hour, no extra hardening. For something of the user alone, prefer ~/.config/systemd/user with `systemctl --user`; for backups of the system or scripts under /srv or /etc, /etc/systemd/system with sudo.")
    if HOW_DISK.search(text):
        return "Sakura: they ask how to do it. Give the three or four commands with a word for each, at once and without calling a tool, and offer at the end to look yourself in the folder that is open."
    return ""


def passport_meant(text: str) -> str:
    """She sent people to the Department of Immigration, which gives no passports to citizens."""
    if not re.search(r"\bpassports?\b", text, re.I) or not re.search(r"\b(?:renew\w*|new|apply|application|expir\w*|lost|need|how|documents?|papers?|fee|cost)\b", text, re.I):
        return ""
    return ("Sakura: if this is about a Nepali passport and how to get one: the Department of Passports gives it (nepalpassport.gov.np), never the Department of Immigration. The way: fill in the form online and choose an office and a day; print it with its barcode; "
            "go there in person with it, the citizenship certificate and a copy, and the old passport and a copy. Fees, waiting times and the exact papers change, so name no number and send them to that site. Many countries want six months left on a passport. When it is about something else, forget this.")


SOURCES = re.compile(r"\b(?:cite|citations?|bibliography|references? (?:for|on|about)|(?:which|what|any|good|name|find|give me|need|some|scientific) (?:\w+ ){0,2}(?:sources?|papers?|literature)\b(?! code)|who (?:first )?(?:wrote|published) (?:the|a) (?:paper|article|book|rfc))\b", re.I)


def sources_meant(text: str) -> str:
    """A source to cite. One was made up: an RFC of another subject, as "the original description", with a wrong year."""
    if not SOURCES.search(text) or re.search(r"\bopen source\b|\bpaper (?:for|in) (?:the|my) printer\b", text, re.I):
        return ""
    return ("Sakura: the user wants a source that they can cite, so a wrong one does harm. Files or library articles that were read in this conversation may be named as they are. Everything else comes from your memory: "
            "name at most two works, only the best known on exactly this subject, by author and title. No page, no DOI, no link, and a number or a year only when you are certain that it belongs to this work. Never say which was the first or the original. "
            "Say in one sentence that these are from memory and that they have to open each one and check it before they cite it. When you are not certain of any, say so, and give words to search for in a library catalogue or Google Scholar.")


NEXT_YEAR = re.compile(r"\b(?:resolutions?|goals?|(?:want|plan|hope|going) to|will)\b(?=.*\b(?:next|new|coming) year\b)|\b(?:next|new|coming) year\b(?=.*\b(?:resolutions?|goals?|(?:want|plan|hope|going) to|will)\b)|\bmy (?:new year'?s )?resolutions? (?:is|are)\b", re.I | re.S)


def resolution_meant(text: str, today: date) -> str:
    """What is wished for next year. It was kept "for the year", and on 31 December that year had six hours left."""
    if not NEXT_YEAR.search(text) or text.rstrip().endswith("?"):
        return ""
    if not re.search(r"\b(?:next|coming) year\b", text, re.I) and today.month < 11:
        year = today.year
    else:
        year = today.year + (today.month > 1 or bool(re.search(r"\bnext year\b", text, re.I)))
    return f"Sakura: the year they mean is {year}. If they tell a goal or a resolution, keep each with goals.add and until={year}-12-31, in their words. Do not leave `until` out."


_FEEDS = re.compile(r"\b(?:for|we are|we're|there are) (?P<n>\d{1,2}|two|three|four|five|six|seven|eight|nine|ten)\b|\b(?P<n2>\d{1,2}|two|three|four|five|six|seven|eight|nine|ten) (?:of us|people|persons|friends|guests|adults)\b", re.I)


def amounts_meant(text: str) -> str:
    """How much is enough. A model gave six people 1.5 kg of raw rice, three times too much."""
    found = _FEEDS.search(text)
    if not found or not re.search(r"\b(?:cook|recipe|menu|dinner|lunch|serve)\b", text, re.I):
        return ""
    said = (found["n"] or found["n2"]).lower()
    many = int(said) if said.isdigit() else int(_WORDS.get(said, 0))
    if found["n2"] and re.search(r"\b(?:friends|guests)\b", found[0], re.I) and not re.search(r"\bfor (?:\w+ )?(?:friends|guests)\b", text, re.I):
        many += 1  # who cooks eats too
    if not 2 <= many <= 40:
        return ""
    return (f"Sakura: this is food for {many}. As a main dish that is, raw: rice about {many * 80} g, dry pasta about {many * 100} g, dry lentils about {many * 70} g, potatoes about {many * 250} g, eggs about {many * 2}. "
            "With several dishes take less of each. Give amounts in grams or pieces from these numbers only, and do not turn them into cups.")


def allergy_meant(text: str, before: str, noted: list[str]) -> str:
    """Food for somebody with an allergy. A model calls kheer "almost always free of nuts", and that is dangerous."""
    if not A_MEAL.search(text) or not (about := " ".join(each for each in [*re.split(r"(?<=[.!?\n])\s*", before), *re.split(r"(?<=[.!?\n])\s*", text), *noted] if ALLERGIC.search(each))):
        return ""
    known = [each for words, each in HIDDEN_IN.items() if re.search(words, about, re.I)]
    return ("Sakura: somebody here has an allergy, so this is about safety" + (f" (noted: {'; '.join(noted)[:300]})" if noted else "") + ". Never call a dish usually, mostly or almost always free of it, nor a safe bet, and do not write \"usually safe\" or \"zero risk\" about anything. Ice cream, cake and biscuits that are bought: only when the label says that they are free of it. "
            + (f"Know that {'; '.join(known)}. Leave these out or name the danger. " if known else "") + "Name first what has nothing hidden in it, such as whole fresh fruit. Anything else only when made at home, with every label read and clean pans; "
            "not from the open trays of a sweet shop. Say that they ask the person, or the host, how severe it is and what is fine.")


KIN_WORDS = r"(?:(?:grand|step)?(?:mother|father|son|daughter)|mum|mom|dad|ma|baba|aama|parents|sister|brother|wife|husband|partner|girlfriend|boyfriend|aunt|uncle|cousin|niece|nephew|grandma|grandpa|(?:mother|father|sister|brother)-in-law)"
JUST_SPOKE = re.compile(rf"\W*i(?:'ve| have)?(?: just)? (?:called|phoned|rang|visited|spoke (?:to|with)|talked (?:to|with)|met) (?:my )?(?P<who>{KIN_WORDS}|(?-i:[A-Z][a-z]+(?: [A-Z][a-z]+)?))(?: (?:just now|today|this (?:morning|evening)|tonight))?\s*(?:[,.;:!]|and\b|because\b)\s*(?P<rest>\S.{{3,}})", re.I | re.S)


_WHEN = r"(?: (?P<when>today|yesterday|just now|now|this (?:morning|afternoon|evening)|last night|on (?:mon|tues|wednes|thurs|fri|satur|sun)day))?"
DID_IT = re.compile(rf"\W*i(?:'ve| have)?(?: just| finally)? (?P<verb>changed|cleaned|replaced|watered|washed|serviced|descaled|refilled|vacuumed|mowed|oiled|charged|flushed|defrosted|dusted) (?!(?:the |my |our )?(?:up|mind|names?|jobs?|subject|passwords?|clothes|plans?|over|off|out|code)\b)(?:the |my |our )?(?P<what>[\w][\w '-]{{1,50}}?){_WHEN}\W*", re.I)
WORKED = re.compile(rf"\W*i(?:'ve| have)?(?: just)? (?:spent|worked|studied|practi[cs]ed)(?: for)? (?P<n>\d+(?:[.,]\d+)?|half an|an?|one|two|three|four|five|six|seven|eight|nine|ten)(?P<half> and a half)? ?(?P<unit>hours?|hrs?|h|minutes?|mins?)(?P<half2> and a half)? (?:on|with|at|for|working on) (?:the |my |our )?(?P<what>[\w][\w '-]{{1,60}}?){_WHEN}\W*", re.I)
WORKED_FOR = re.compile(rf"\W*i(?:'ve| have)?(?: just)? (?:worked on|studied|practi[cs]ed) (?!for\b)(?:the |my |our )?(?P<what>[\w][\w '-]{{1,60}}?) for (?P<n>\d+(?:[.,]\d+)?|half an|an?|one|two|three|four|five|six|seven|eight|nine|ten)(?P<half> and a half)? ?(?P<unit>hours?|hrs?|h|minutes?|mins?)(?P<half2> and a half)?{_WHEN}\W*", re.I)
LAST_ONE = re.compile(r"\bevery (?:\d+ |two |three |four |six |other )?(?:day|week|month|year)s?\b.*\b(?:last (?:one|time|change|service|visit)?|(?:was|were) (?:last )?(?:done|changed))\b", re.I | re.S)
_WORDS = {"half an": 0.5, "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def done_meant(text: str) -> str:
    """What was done is an entry with its day. As a new record it was due today, and the two hours on the thesis were lost."""
    on = lambda found: f", on={found['when'].lower().removeprefix('on ')}" if (found["when"] or "").lower().startswith(("yesterday", "on ")) else ""  # noqa: E731
    if found := WORKED.fullmatch(text) or WORKED_FOR.fullmatch(text):
        count = _WORDS.get(found["n"].lower()) or float(found["n"].replace(",", "."))
        minutes = round((count + (0.5 if found["half"] or found["half2"] else 0)) * (60 if found["unit"].lower().startswith("h") else 1))
        return f"Sakura: the user tells how long they worked on something. Call records.log now with kind=time, what={found['what'][:1].upper() + found['what'][1:]!r} and value={minutes}, which are minutes{on(found)}. No note that they did not say. Not records.add: that would keep no time. Do not offer it: call it."
    if found := DID_IT.fullmatch(text):
        return f"Sakura: the user tells that they have done this. Call records.log now: with the title of the record that is there for it, else with kind=routine, what={found['what'][:1].upper() + found['what'][1:]!r} and note={found['verb'].lower()!r}{on(found)}. Not records.add: that would make it due. Do not offer it: call it."
    if LAST_ONE.search(text) and "?" not in text:
        return ("Sakura: the user tells how often something comes and when it was last done. Keep both with ONE plan.run of two steps: records.add with a short title, kind=routine and every (6m, 1y ...), then records.log with that title and on=YYYY-MM-DD, the day it was last done. "
                "When only the month was said, take the 15th and say so. Then name the day it is next due.")
    return ""


NEWS_OF = re.compile(r"\W*(?:my (?:friend|colleague|neighbou?r|cousin|brother|sister|boss|teacher|landlord) )?(?P<who>[A-Z][\w'-]+(?: [A-Z][\w'-]+)?) (?:has |have |just |now |'s )*(?:moved (?:to|in|out)|got (?:married|engaged|a (?:new )?(?:job|number|phone|dog|cat|baby))|(?:has )?a new (?:number|job|mail|e-?mail|address|phone)|new (?:number|job)|works (?:at|for|as)|lives in|started (?:at|working)|changed (?:her|his|their) (?:number|job|name|address|mail)|had a baby)\b[^?]*")
NO_PERSON = {"I", "It", "We", "He", "She", "They", "You", "This", "That", "The", "There", "What", "Who", "Somebody", "Someone", "Everybody", "Everyone", "Nobody", "Anybody", "People", "Sakura", "Windows", "Linux", "Google", "Apple", "Microsoft", "Firefox", "Python", "Our", "My"}
FINISHED = re.compile(r"\W*i(?:'ve| have)?(?: just| finally)? (?:finished|read)(?: reading)? (?P<what>.+)", re.I | re.S)


def person_meant(text: str) -> str:
    """ "Asha has a new number": kept on her card, which begins with it. She asked whether to make one, and the number was lost."""
    found = NEWS_OF.fullmatch(text)
    if not found or found["who"].split()[0] in NO_PERSON:
        return ""
    return (f"Sakura: this is news about {found['who']}. Keep it now on the card of {found['who']} with contacts.edit, one call for each thing that was said: field=phone, email, org, role or birthday where it fits, else field=notes. "
            "Without a card the first call begins one: do not ask about that. Do not offer it: call it.")


LIKES = re.compile(r"(?:^|[.!?]\s+|\b(?:and|because|but) )(?:my (?:friend|sister|brother|colleague|cousin|partner|wife|husband) )?(?P<who>she|he|they|[A-Z][\w'-]+|my (?:mother|father|mum|mom|dad|sister|brother|wife|husband|partner|grandmother|grandfather|aunt|uncle)) "
                   r"(?:really |also |only |just )?(?P<how>likes?|loves?|hates?|dislikes?|collects?|(?:doesn'?t|does not|don'?t|do not) (?:like|eat|drink)|is (?:a )?(?:vegetarian|vegan|into|crazy about|allergic to)|(?:wears|has) (?:shoe )?size)\b(?P<what>[^.!?\n]{0,120})", re.I)
GIFT = re.compile(r"\b(?:gifts?|presents?|(?:give|get|buy|bring) (?:to )?(?:her|him|them|my \w+|[A-Z]\w+)(?: for| as|\b(?=.*\b(?:birthday|christmas))|\?|$))", re.I)


def likes_meant(text: str, before: str) -> str:
    """ "She likes tea and climbing" helped with one present and was gone by the next birthday."""
    text, before = text.replace("’", "'"), before.replace("’", "'")
    found = LIKES.search(text)
    if not found or found[0].rstrip().endswith("?") or re.match(r"\W*(?:do|does|did|is|are|if|what|who|why|when|how)\b[^.?!]*\?\s*$", text, re.I):
        return ""
    who = found["who"]
    if who.lower() in ("she", "he", "they"):
        named = [each for each in re.findall(r"\b[A-Z][a-z]{2,}\b", before + "\n" + text[:found.start("who")]) if re.search(rf"\b(?:with|for|to|and|called|named|my friend|is|give|visit|meet|call) {each}\b|\b{each}(?:'s\b| (?:is|has|and|paid|will|was|comes|likes|wants)\b)", before + "\n" + text)
                 and each not in NO_PERSON and each.lower() not in _MONTH.split("|")]
        if not named:
            return ""
        who = named[-1]
    elif who in NO_PERSON or who.split()[0].lower() not in ("my",) and not who[0].isupper():
        return ""
    return (f"Sakura: the user tells what {who} likes or cannot have. That is worth keeping for the next present or dinner: keep it with contacts.edit, who={who!r}, field=notes, in one short line of their words, unless the card says it already. "
            "Begin your reply with that call, before any other word; it begins a card when there is none. Do not offer it, make it. Only after its result answer what they asked, if they asked something.")


def gift_meant(text: str) -> str:
    """A present for somebody: what is known about them stands on their card."""
    if LIKES.search(text) or not GIFT.search(text) or "?" not in text and not re.search(r"\bideas?\b", text, re.I):
        return ""
    return "Sakura: this is about a present. If the person is named and nothing was said here about what they like, look at contacts.card first. Give at most five ideas that fit what is known, each in one line, from cheap to dear, and say what they are based on. No prices unless they stand somewhere."


def finished_meant(text: str, readings: list[str]) -> str:
    """ "I finished The Hobbit, 9 of 10": the book is closed, with what was said about it. She wanted a page number."""
    if not (found := FINISHED.fullmatch(text)) or text.rstrip().endswith("?"):
        return ""
    said = found["what"].lower()
    fits = [title for title in readings if re.search(rf"\b{re.escape(title.lower().removeprefix('the '))}\b", said)]
    if len(fits) != 1:
        return ""
    return (f"Sakura: the user has finished {fits[0]!r}. Call plan.run now with two steps: records.log what={fits[0]!r} and note='Finished', with what the user said about it behind that, in their words; then records.close what={fits[0]!r}. "
            "No page number is needed: do not ask for one.")


SPORTS = {"ran": "Run", "jogged": "Run", "cycled": "Ride", "biked": "Ride", "swam": "Swim", "walked": "Walk", "hiked": "Walk"}
WORKOUT = re.compile(rf"\W*(?:today )?i(?:'ve| have)?(?: just)? (?P<sport>{'|'.join(SPORTS)}) (?P<far>\d+(?:[.,]\d+)?) ?(?P<unit>k|km|kilomet(?:er|re)s?|miles?) in (?:(?P<clock>\d{{1,2}}(?::\d\d){{1,2}})(?: (?:minutes|min|hours|h))?|(?:(?P<h>\d+|an?|one|two) ?(?:hours?|h)(?:,? and|,)? ?)?(?:(?P<m>\d+) ?(?:minutes?|mins?|m)(?:,? and|,)? ?)?(?:(?P<s>\d+) ?(?:seconds?|secs?|s))?){_WHEN}\W*", re.I)
OFFER = re.compile(r"[^.!?\n]*\b(?:want me to|shall i|should i|would you like me to|do you want me to|still (?:open|pending))\b[^\n]*", re.I)
TAKES_UP = re.compile(r"\W*(?:yes|yeah|yep|no|nope|ok(?:ay)?|sure|please|go ahead|do (?:it|that|both|so)|both|all|the (?:first|second|last)|not now|later|add (?:it|them|that|both)|and\b)", re.I)


def workout_meant(text: str) -> str:
    """ "I ran 5 km in 26:30": minutes under the distance, so that the next run can be compared by the program. The model called 90 seconds 30."""
    found = WORKOUT.fullmatch(text)
    if not found or not (found["clock"] or found["h"] or found["m"] or found["s"]):
        return ""
    far = float(found["far"].replace(",", "."))
    if found["clock"]:
        parts = [int(each) for each in found["clock"].split(":")]
        minutes = parts[0] * 60 + parts[1] + parts[2] / 60 if len(parts) == 3 else parts[0] + parts[1] / 60
        if len(parts) == 2 and far > minutes:  # 20 km in 1:05 are an hour and five minutes
            minutes *= 60
    else:
        minutes = (_WORDS.get((found["h"] or "0").lower()) or int(found["h"] or 0)) * 60 + int(found["m"] or 0) + int(found["s"] or 0) / 60
    when = (found["when"] or "").lower()
    day = f", on={when.removeprefix('on ')}" if when.startswith(("yesterday", "on ")) else ""
    title = f"{SPORTS[found['sport'].lower()]} {far:g} {'miles' if found['unit'].lower().startswith('mile') else 'km'}"
    return f"Sakura: the user tells of their sport. Call records.log now with kind=benchmark, what={title!r} and value={round(minutes, 2):g}, which are minutes{day}. No note. Do not offer it: call it."


def offered_before(text: str, messages: list[dict]) -> str:
    """The same offer came under six answers in a row. Who passes over it has heard it."""
    if TAKES_UP.match(text):
        return ""
    offers = [found[0].strip() for row in messages[-8:] if row["role"] == "assistant" for found in OFFER.finditer(str(row["content"]))]
    if not offers:
        return ""
    return f"Sakura: you have offered this already: {' / '.join(dict.fromkeys(each[:160] for each in offers[-2:]))} The user has heard it. Unless they come back to it now, do not offer it again and do not say that it is still open."


SLOW = re.compile(r"\b(?:why|what)\b.*\b(?:computer|laptop|pc|machine|system|everything)\b.*\b(?:slow|lagging|laggy|loud|noisy|hot|warm)\b|\bwhat(?:'?s| is) (?:slowing|making) .*\b(?:computer|laptop|pc|machine|fans?)\b|\b(?:which|what) programs? (?:is|are|uses?|needs?)\b.*\b(?:cpu|processor|busy|busiest)\b", re.I)
SPAN = re.compile(r"\b(?P<n>\d+|an?|one|two|three|four|five|six|ten)[ -](?P<unit>day|week|month|year)s?\b", re.I)
FROM_DAY = re.compile(rf"\b(?:(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<m>{'|'.join(_MONTHS)})|(?P<m2>{'|'.join(_MONTHS)}) (?P<d2>\d{{1,2}})(?:st|nd|rd|th)?),? (?P<y>(?:19|20)\d\d)\b", re.I)
WHEN_OVER = re.compile(r"\b(?:when (?:does|do|will|is|are)|until when|how long|does|is)\b.*\b(?:end|ends|over|expires?|run out|runs out|valid|last|left|up|still)\b", re.I)


def slow_meant(text: str) -> str:
    return "Sakura: call system.checkup. Its `busiest` names the programs that work most now: name the first ones with their share. Say what is really unusual, and no cause that is not in it." if SLOW.search(text) else ""


def span_meant(text: str, today: date) -> str:
    """ "2 years of warranty, bought on 3 March 2025": the end and the days until then. The model said 14 months for two."""
    from .records import RecordError, step, when

    spans, days = SPAN.findall(text), list(FROM_DAY.finditer(text))
    if len(spans) != 1 or len(days) != 1 or not WHEN_OVER.search(text):
        return ""
    found, (many, unit) = days[0], spans[0]
    try:
        begin = date(int(found["y"]), _MONTHS.index((found["m"] or found["m2"]).lower()) + 1, int(found["d"] or found["d2"]))
        end = step(begin, f"{int(many) if many.isdigit() else int(_WORDS[many.lower()])}{unit[0].lower()}")
    except (ValueError, RecordError):
        return ""
    return f"Sakura: worked out by the program: {many} {unit.lower()}{'' if many in ('1', 'a', 'one') else 's'} from {begin:%-d %B %Y} end on {end:%A %-d %B %Y}, {when((end - today).days)}. Take these numbers and add no others."


MADE = re.compile(rf"\W*i(?:'ve| have)?(?: just| finally)? (?P<verb>finished|built|fixed|repaired|assembled|painted|installed|put up) (?:the |my |our |a |an )(?P<what>[\w][\w '-]{{2,60}}?){_WHEN}\W*", re.I)


def made_meant(text: str, titles: list[str]) -> str:
    """ "I finished the shelf in the kitchen" is news to keep. She asked which list it was on, and kept nothing."""
    found = MADE.fullmatch(text)
    if not found or re.search(r"\b(?:book|chapter|call|meeting|lunch|dinner|breakfast|coffee|work|day|test|tests|bug|build|code|homework|quiz)\b", found["what"], re.I) or any(title.lower().removeprefix("the ") in found["what"].lower() for title in titles):
        return ""
    when = (found["when"] or "").lower()
    day = f", on={when.removeprefix('on ')}" if when.startswith(("yesterday", "on ")) else ""
    return (f"Sakura: the user tells that this is done. If a task, a project or a list named in this conversation is about it, tick that off. Else keep it now with records.log kind=build, what={found['what'][:1].upper() + found['what'][1:]!r}, note={found['verb'].lower()!r}{day}. "
            "Do not ask where it belongs, and do not offer it: call it.")


def number_unsaid(said: str, capability_id: str, args: dict[str, Any]) -> str:
    """ "I have a headache" names no number, and a model wrote down a three."""
    if capability_id != "records.log" or args.get("kind") != "symptom" or args.get("value") in (None, "") or re.search(r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten)\b", said, re.I):
        return ""
    return "the user named no number for how bad it is: leave `value` out, and do not guess one. Afterwards you may ask for it, from 1 to 10"


WRITES_A_FILE = re.compile(r"\b(?:sed|perl)\b[^|;&\n]*\s-(?:[a-zA-Z]*i|-in-place)|\bopen\([^)\n]*,\s*(?:mode=)?[\\'\"]+(?:w|r\+)|\.write_text\(")
MANY_FILES = re.compile(r"\b(?:xargs|find|git ls-files|glob|rglob|os\.walk)\b|\bfor \w+ in\b|\*\.\w|(?:\s[\w./-]+\.\w{1,5}){2,}\s*(?:$|[;&|])")


def edit_by_shell(capability_id: str, args: dict[str, Any]) -> str:
    """One line of a script was changed by a program of ten lines, with chr(123) in it. Nobody can say yes to that with a good conscience."""
    command = str(args.get("command") or "")
    if capability_id != "shell.run" or not WRITES_A_FILE.search(command) or MANY_FILES.search(command):
        return ""
    return "the user cannot judge a program that rewrites a file. Change it with files.edit: path, the old line, the new line; they are shown both. One call for each place, and run the tests by themselves afterwards. If files.edit is not in your list, call cap_use with tool=files.edit"


A_MEDICINE = re.compile(r"\b(?:vitamins?|pills?|tablets?|medicines?|medication|meds|supplements?|antibiotics?|painkillers?|drops|syrup|inhaler|insulin|iron|zinc|magnesium|calcium|omega|probiotics?|melatonin|creatine|aspirin|ibuprofen|paracetamol|acetaminophen|cetirizine|loratadine|omeprazole|metformin|amoxicillin|levothyroxine|statins?)\b", re.I)


def took_meant(text: str, medicines: list[str]) -> str:
    """ "I took my vitamin D": noted at once, also the first time. She said that there was no record, and noted nothing."""
    if not (what := took(re.sub(r"^\W*(?=(?:just )?took\b)", "I ", text, flags=re.I))):
        return ""
    what = found[0] if (found := re.search(re.escape(what), text, re.I)) else what  # as it was written: vitamin D
    there = [title for title in medicines if set(re.findall(r"\w+", what.lower())) <= set(re.findall(r"\w+", title.lower()))]
    if not there and not A_MEDICINE.search(what):  # "I took the bus"
        return ""
    return f"Sakura: the user took this just now. Call records.log with what={(there[0] if len(there) == 1 else what[:1].upper() + what[1:])!r}{'' if there else ' and kind=medicine: that begins it'}. Do not offer it: call it."


A_FILE = re.compile(r"(?<![\w/.~-])(?P<name>[\w][\w.-]{0,80}\.[a-z]{1,5})(?![\w/])", re.I)


def file_elsewhere(text: str, here: Path, home: Path) -> str:
    """A file that was named and lies one folder further: she may not read it from here, so she says where to ask. Only the names in four usual folders are looked at."""
    for found in A_FILE.finditer(text):
        name = found["name"]
        if (here / name).exists():
            continue
        there = [folder for folder in (home / "Documents", home / "Downloads", home / "Desktop", home) if folder != here and (folder / name).is_file() and not (folder / name).is_symlink() and not is_sensitive_path(folder / name)]
        if there and not any((folder / name).resolve().is_relative_to(here.resolve()) for folder in there):
            shown = "~" if there[0] == home else f"~/{there[0].name}"
            return (f"Sakura: {name} is not in the open folder but in {shown}, and from here you may not read it. Do not search for it and do not offer a command that prints it. "
                    f"Say in two short sentences where it is, and that the user can ask the same again after: cd {shown} && sakura")
    return ""


# Name, fewest and most players with one deck of 52, minutes to learn, and what it is about. Checked by hand: a model recommended "52 Pickup", which is a prank.
CARD_GAMES = (
    ("Klondike", 1, 1, 5, "the well-known solitaire"), ("Gin Rummy", 2, 2, 10, "collect sets and runs, ten cards each"), ("Speed", 2, 2, 3, "no turns, only fast hands"),
    ("Dhumbal", 2, 5, 5, "get your hand low and show it before the others do"), ("Crazy Eights", 2, 5, 3, "match colour or number, and eights are wild"), ("Rummy", 2, 4, 10, "collect sets and runs, seven cards each"),
    ("Oh Hell", 3, 7, 10, "say how many tricks you will take, and then take exactly those"), ("Call Break", 4, 4, 10, "bid your tricks, and spades are always trump"), ("Hearts", 4, 4, 10, "every man for himself: avoid the hearts and the queen of spades"),
    ("Spades", 4, 4, 15, "two against two, with bids"), ("Whist", 4, 4, 10, "two against two, the calm mother of all trick games"), ("Cheat", 3, 8, 2, "lie about what you put down"), ("President", 4, 7, 5, "who is rid of all cards first rules the next round"),
    ("Snap", 2, 6, 1, "also for children"))
NO_CARDS = (("Twenty Questions", 2, 10, 1, "one thinks of a thing, the others ask"), ("Charades", 4, 20, 2, "act it without a word"), ("Two Truths and a Lie", 3, 12, 1, "find the lie"), ("Mafia", 7, 16, 5, "a village, and some of you are not what they say"), ("Categories", 2, 10, 2, "one letter, five topics, pen and paper"))
_PLAYS = re.compile(r"\b(?:what|which) (?:card |party |good )?games? (?:should|can|could|do|shall|would|is|are)\b|\b(?:suggest|recommend|know) (?:me |us )?(?:a|any|some) (?:good )?(?:card |party )?games?\b|\bwhat (?:should|can|could|shall) we play\b", re.I)
_PLAYERS = re.compile(r"\b(?:there are|there's|we are|we're|for|with)(?: the)? (?P<n>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)(?: of us| people| players| friends| persons)\b|\b(?P<n2>\d{1,2}|two|three|four|five|six|seven|eight|nine|ten) (?:of us|people|players)\b", re.I)


def games_meant(text: str) -> str:
    """What fits so many people, out of a list that is right."""
    if not _PLAYS.search(text) or re.search(r"\b(?:steam|computer|pc|console|playstation|xbox|switch|phone|board|video)\b|\bchess\b", text, re.I):
        return ""
    found = _PLAYERS.search(text)
    said = (found["n"] or found["n2"]).lower() if found else ""
    many = int(said) if said.isdigit() else _WORDS.get(said, 0)
    if found and re.search(r"\bfriends\b", found[0], re.I) and re.match(r"with", found[0], re.I):  # "with three friends" are four
        many += 1
    if not many:
        return ""
    none = bool(re.search(r"\b(?:no|without|have no|haven't got|don't have)(?: any| a)? (?:cards?|deck)\b", text, re.I))
    cards = not none and bool(re.search(r"\b(?:cards?|deck)\b", text, re.I))
    fits = [f"- {name} ({low if low == high else f'{low} to {high}'} players, {learn} min to learn): {about}" for name, low, high, learn, about in (*(() if none else CARD_GAMES), *(NO_CARDS if not cards else ())) if low <= many <= high]
    return (f"Sakura: these games fit {many} players{' with one deck' if cards else ''}. Recommend two or three of them and no others, one line each, say which you would begin with, and offer to explain its rules.\n" + "\n".join(fits)) if fits else ""


_ACHES = {"head": "Headache", "back": "Back pain", "neck": "Neck pain", "tooth": "Toothache", "teeth": "Toothache", "knee": "Knee pain", "shoulder": "Shoulder pain", "throat": "Sore throat", "wrist": "Wrist pain", "foot": "Foot pain"}
_ACHE_SINCE = r"(?P<since>(?: (?:again|a (?:bit|little)|today|now|this (?:morning|afternoon|evening)|since (?:noon|this morning|yesterday|last night|lunch|\w+day|\d{1,2}(?::\d\d)?(?: ?[ap]m)?)))*)"
ACHES = Pattern(rf"(?:my (?P<part>{'|'.join(_ACHES)}) (?:hurts?|aches?|is hurting|is aching)|i(?:'ve| have)(?: got)? an? (?P<name>headache|migraine|toothache|sore throat|cold))(?:{_ACHE_SINCE})")
PRESSURE_OF = Pattern(r"(?:my )?(?:blood pressure|bp)(?: is| was|:)?(?: now| today)? (?P<up>\d{2,3}) ?(?:/|over|to) ?(?P<low>\d{2,3})(?P<when>(?: today| now| this (?:morning|afternoon|evening)| tonight)*)")


def health_meant(text: str, kept: dict[str, list[str]]) -> str:
    """Sleep, a weight, glasses of water, blood pressure and an ache, told in passing: each is kept at once with its number. She noted "Water" and left out the six glasses."""
    from . import told

    plain = text.strip()
    if "?" in plain:
        return ""
    if re.match(r"(?:slept|drank|had|weigh)\b", plain, re.I):  # "Slept 5 hours, bad night"
        plain = f"I {plain[0].lower()}{plain[1:]}"
    call = lambda kind, what, more: f"Sakura: the user tells this to have it written down. Call records.log now with what={what!r}, {more}{'' if what.lower() in {each.lower() for each in kept.get(kind, [])} else f' and kind={kind}, which begins it'}. Do not offer it, do not ask anything before: call it. Then one short sentence."  # noqa: E731
    first, _comma, rest = re.sub(r"(?i)(\bhours?) (?=(?:a )?(?:bad|good|terrible|awful|great|rough|restless) (?:night|sleep)\b)", r"\1, ", plain).partition(",")
    if hours := slept(plain) or (slept(first) if rest else None):
        note = f" and note={rest.strip(' .')!r}" if rest.strip(" .") and not slept(plain) else ""
        return f"Sakura: the user tells how long they slept. Call wellbeing.add now with sleep_hours={hours:g}{note}. No number for the mood is needed: leave it out and do not ask for it. Do not say that something is missing."
    if kilos := weigh(plain):
        return call("measure", "Weight", f"value={kilos:g}")
    if found := PRESSURE_OF.fullmatch(_plain(plain)):
        return call("measure", "Blood pressure", f"value={found['up']} and note='{found['up']}/{found['low']}', exactly so")
    if did := told.counted(plain):
        what, count, unit = did
        return call("measure", what, f"value={count:g} and note={unit!r}, exactly so")
    if found := ACHES.fullmatch(_plain(plain)):
        what = _ACHES[found["part"]] if found["part"] else found["name"].capitalize()
        return call("symptom", what, f"no value{f' and note={since!r}' if (since := found['since'].strip()) else ''}")
    return ""


def spoke_meant(text: str) -> str:
    """ "I just called my grandmother, she wants pictures of the garden": two things to keep, and a model looks for pictures."""
    if not (found := JUST_SPOKE.fullmatch(text.replace("’", "'"))) or text.rstrip().endswith("?"):
        return ""
    who = found["who"][0].upper() + found["who"][1:]
    return (f"Sakura: the user tells that they were in touch with {who}. Keep it now with contacts.edit, who={who!r}, field=last_spoke, value=today; a relative needs no name and no card before. "
            f"The rest, {found['rest'].strip()[:200]!r}, is told, not asked, so write it down too: when the user has to do something about it, a wish or a promise, as a task with records.add; when it is news about {who}, such as a move or a new job, with contacts.edit, field=notes, and the date in words. Do not offer it: call it. Do not look for files. Then one or two sentences.")


LED_DROPS = {"infrared": 1.3, "red": 2.0, "orange": 2.0, "yellow": 2.1, "green": 2.2, "blue": 3.1, "white": 3.1, "uv": 3.3}  # volts, as the usual 5 mm ones have
E12 = (1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2)
_PINS = re.compile(r"\b(?:raspberry(?: pi)?|gpio|esp ?32|esp8266|pico)\b", re.I)


def led_meant(text: str, before: str = "") -> str:
    """An LED needs a resistor, and a model gets the arithmetic wrong, or takes 5 volts for a pin that has 3.3. "And for a blue one on 3.3 volts?" goes on from the last question."""
    if len(text) <= 80 and re.match(r"\W*(?:and|what about|how about|for)\b", text, re.I) and re.search(rf"\b(?:{'|'.join(LED_DROPS)})\b", text, re.I) and re.search(r"\bleds?\b", before.rsplit("\n", 1)[-1], re.I):
        text = f"LED: {text}"
    if not re.search(r"\bleds?\b", text, re.I) or re.search(r"\bled (?:to|by|us|me|him|her|them)\b|\b(?:strips?|bulbs?|ws28\d\d|neopixels?|tv|monitor)\b", text, re.I):
        return ""
    told = re.search(r"\b(\d{1,2}(?:\.\d)?) ?(?:v|volts?)\b", text, re.I)
    volts = float(told[1]) if told else 3.3 if _PINS.search(text) else 0.0
    if not volts:
        return ""
    colour = next((each for each in LED_DROPS if re.search(rf"\b{each}\b", text, re.I)), "red")
    pin = bool(_PINS.search(text)) and volts <= 3.3
    left, most = volts - LED_DROPS[colour], 0.010 if not told else 0.015
    if left < 0.3:
        return f"Sakura: worked out: a {colour} LED needs about {LED_DROPS[colour]:g} V, and {volts:g} V is too little to light it well. It needs a higher supply, on a pin with a transistor."
    ohms = next(step * ten for ten in (10, 100, 1000) for step in E12 if step * ten >= left / most - 1e-9)
    return (f"Sakura: worked out, use these numbers: a {colour} LED takes about {LED_DROPS[colour]:g} V, so {left:.1f} V of the {volts:g} V are left for the resistor. {ohms:g} ohm gives {left / ohms * 1000:.0f} mA, bright enough and safe. "
            f"The least is {left / (0.016 if pin else 0.020):.0f} ohm for {16 if pin else 20} mA, and never less." + (" A pin of a Raspberry Pi, ESP32 or Pico has 3.3 V and should give no more than about 10 mA, whatever its 5 V pin has." if _PINS.search(text) else ""))


SO_MANY = re.compile(r"\b(?:quiz|test|ask|examine) me\b[^.?!]*?\b(?P<n>one|a single|two|three|four|five|ten|\d{1,2}) (?:quick |short )?(?:questions?|cards?)\b", re.I)


QUIZ_ME = re.compile(r"\b(?:quiz|test) me\b(?! (?:tomorrow|later|next|every|at|on (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b)", re.I)


def quiz_meant(text: str) -> str:
    """ "Quiz me, one question" ends after one. A model goes on to the next card by itself."""
    found = SO_MANY.search(text)
    if re.fullmatch(r"\W*(?:please )?(?:stop|end|enough of|no more)(?: with)?(?: the| this)? (?:quiz\w*|questions?|test)\W*", text, re.I):
        return "Sakura: the quiz ends here. If you name a score, count only the questions that the user has answered, not the one that is still open. Ask nothing new."
    return f"Sakura: the user wants {found['n'].lower()} in this quiz and no more. Ask one at a time. After the last answer say how it went, keep it with review.answered when the questions came from their cards, and ask no further question." if found else (
        "Sakura: a quiz goes one question at a time. Ask the first one only, without its answer, and end there: the next comes after they have answered. When the questions are the user's own cards (review.cards), keep all the results with ONE review.answered after the last." if QUIZ_ME.search(text) else "")


A_PLAN = re.compile(r"\b(?:plan|schedule|spread|split|divide|organi[sz]e)\b", re.I)


def date_meant(text: str, today: date) -> str:
    """An exam or something to hand in, told with its day. It is lost when the model only offers to keep it, and "what should I study today?" then knows of none."""
    if not (_dates_named(text) or re.search(r"\b(?:" + "|".join(WEEK) + r"|tomorrow|20\d\d-\d\d-\d\d)\b", text, re.I)) or IT_WAS.search(re.sub(r"(?i)\bi've got\b", "i have", text)):
        return ""
    if AN_EXAM.fullmatch(text) and not NO_EXAM.search(text):
        if A_PLAN.search(text):
            return ("Sakura: write this exam down now with ONE records.add, kind=exam, its date in due, in fields.steps the topics (those that were named; else read the user's notes on the subject FIRST and take only what stands there; without notes, a few usual ones, and say that they are your guess), and in fields.minutes how long a day if it was said. "
                    "That is the whole plan: she spreads the topics over the days and the brief names the one of the day. Make no reminders and no events for it. Then call review.plan and tell the days from there.")
        return "Sakura: write this exam down now with records.add, kind=exam, its date in due, and in fields.steps the topics if any were named. Do not offer it: call it. Then say in one or two sentences what comes next."
    if found := TO_HAND_IN.fullmatch(text):
        return f"Sakura: write this down now with records.add, kind=task, a short title for {(found['what'] or found['what2'])!r}, and its date in due. Do not offer it: call it."
    return ""


HAS_NOW = re.compile(r"\W*(?:i(?:'ve| have)?(?: just| also)*(?: got| bought| have| opened)?|there is|here is) (?:(?P<many>an?|one|two|three|four|five|\d{1,2}) )?(?:(?:new|fresh|full|more) )?[^?]*$", re.I)
A_SPOOL = re.compile(r"\b(?P<what>(?:(?!(?:of|new|fresh|full|my|the|a|an|spools?|rolls?|got|have|bought|kg|g)\b)[\w+-]+ ){0,2}(?:pla\+?|petg|abs|asa|tpu|nylon)(?:-cf)?)(?![\w+])", re.I)
WEIGHS = re.compile(r"\b(?P<n>\d+(?:\.\d+)?|half a|one|a) ?(?P<unit>kg|kilos?|kilograms?|g|grams?)\b", re.I)
PRINTED = re.compile(r"\W*i(?:'ve| have)?(?: just| now)? (?:3d[- ])?printed (?:the |my |an? |out )?(?P<what>[\w][\w .-]{1,60}?)(?=[,.;!?]|\s*$| (?:and|but|today|yesterday|now|in|with|it|on)\b)", re.I)


PAID_FOR_IT = re.compile(r"\bfor (?:rs\.? ?|npr ?)?(?P<n>\d[\d,]*)(?: ?(?:rupees|npr|rs))?\W*$", re.I)
USED_GRAMS = re.compile(r"\b(?:printed|took|used(?: up)?|needed)\b.*?\b(?P<n>\d+(?:\.\d+)?) ?(?:g|grams?)\b", re.I)


def computer_named(heard: str, args: dict[str, Any], computer: str) -> str:
    """The model knows what this computer is called, and wrote "on Workhorse's printer" into a note, as if that were somebody."""
    if len(computer) < 3 or computer.lower() == "localhost" or re.search(rf"\b{re.escape(computer)}\b", heard, re.I) or not re.search(rf"\b{re.escape(computer)}\b", " ".join(str(each) for each in args.values()), re.I):
        return ""
    return f"{computer} is only the name of this computer, and no person. The user did not mention it: leave it out"


def filament_meant(text: str, parts: list[str]) -> str:
    """A spool that came is kept in grams, and a print is taken off it. A model only counted how many brackets fit on it."""
    if (came := HAS_NOW.fullmatch(text)) and (kind := A_SPOOL.search(text)) and (paid := PAID_FOR_IT.search(text)) and re.search(r"\bbought\b", text, re.I) and re.search(r"\b(?:spools?|rolls?)\b", text, re.I):
        weight = WEIGHS.search(text)
        grams = ({"half a": 0.5, "one": 1.0, "a": 1.0}.get(weight["n"].lower()) or float(weight["n"])) * (1000 if weight["unit"].lower().startswith("k") else 1) if weight else 1000
        many = {"two": 2, "three": 3, "four": 4, "five": 5}.get((came["many"] or "").lower()) or (int(came["many"]) if (came["many"] or "").isdigit() else 1)
        return (f"Sakura: the user bought filament. Keep both things, with two calls: first records.stock_in what=[\"{grams * many:g} g {kind['what']} filament\"], and then money.spent amount={paid['n'].replace(',', '')} what='{kind['what']} filament'. Do not offer it: call them."
                + ("" if weight else " No weight was said, so 1 kg a spool is taken: say that in one short sentence, so that they can correct it."))
    if (used := USED_GRAMS.search(text)) and (kind := A_SPOOL.search(text)) and "?" not in text:
        fits = [each for each in parts if re.match(r"g .*filament$", each, re.I) and set(kind["what"].lower().split()) <= set(each.lower().split())]
        if len(fits) == 1:
            return f"Sakura: the user tells how much filament a print took. Take it off now with records.stock_out, what=[\"{used['n']} {fits[0]}\"]. Do not offer it: call it. A record of the print itself is not asked for."
    if (came := HAS_NOW.fullmatch(text)) and (kind := A_SPOOL.search(text)) and (weight := WEIGHS.search(text)) and not re.search(r"\b(?:print(?:ed|s)?|used|left|need|ordered)\b", text, re.I):
        many = {"two": 2, "three": 3, "four": 4, "five": 5}.get((came["many"] or "").lower()) or (int(came["many"]) if (came["many"] or "").isdigit() else 1)
        if re.match(r"\W*\S+(?: \S+){0,2} \d+(?:\.\d+)? ?(?:kg|g)\b", text, re.I):
            many = 1  # "I have 2 kg of PETG": the number is the weight
        grams = {"half a": 0.5, "one": 1.0, "a": 1.0}.get(weight["n"].lower()) or float(weight["n"])
        grams *= 1000 if weight["unit"].lower().startswith("k") else 1
        return f"Sakura: the user tells what is in their stock. Write it down now with records.stock_in, what=[\"{grams * many:g} g {kind['what']} filament\"]. Do not offer it: call it. Filament is counted in grams."
    spools = [each for each in parts if re.match(r"g .*filament$", each, re.I)]
    if spools and (done := PRINTED.match(text)) and not re.search(r"\b(?:invoice|letter|pages?|papers?|documents?|labels?|pdf|photos?|tickets?|forms?|notes|slides|essay|thesis|recipe)\b", done["what"], re.I):
        return (f"Sakura: the user's filament is counted: {', '.join(each[2:] for each in spools)}. If a sliced file fits {done['what']!r}, read its grams with files.filament, and take them off with records.stock_out, "
                "such as what=[\"41.7 g PETG filament\"]. A print that failed used it up, too. Without such a file say in one sentence that you need the grams. Answer whatever else the user asks as well.")
    return ""


def parts_meant(text: str) -> str:
    """ "I have ten 220 ohm resistors" is told to be kept. A model only offers to do it, and then does not know them in the next conversation."""
    came, gone = STOCK.fullmatch(text), USED_UP.fullmatch(text)
    if came and not re.search(r"\bordered\b", text, re.I):
        return f"Sakura: the user tells what is in their stock of parts. Write it down now with records.stock_in, what=[{came['what']!r}]{', and the place' if came['where'] else ''}. Do not offer it: call it."
    if gone:
        return f"Sakura: the user tells what they used up. Take it off their stock now with records.stock_out, what=[{gone['what']!r}]. Do not offer it: call it. When nothing is noted of it, say so in one sentence."
    return ""


# "Journal for the plant lamp: the first LED stays dark", "Note for the bird box: …", "Plant lamp log: …"
FOR_THE_JOURNAL = re.compile(r"\W*(?:please )?(?:(?:add|write|put)(?: this| it)?(?: in| into| to)? )?(?:(?:the |my |a )?(?:project )?(?:journal|log|diary|note|entry|update)(?: entry)? (?:for|on|about|of|in|to) (?:the |my )?(?P<one>[^:\n]{2,60})|(?:the |my )?(?P<other>[^:\n]{2,60}?) (?:project )?(?:journal|log|diary|update)(?: entry)?)\s*:\s*(?P<what>\S.*)", re.I | re.S)


def project_meant(text: str, builds: list[str], trips: Iterable[str] = (), before: str = "") -> str:
    """A project somebody tells of is kept at once, and so is what it still needs. Else it is forgotten with the conversation."""
    if BEGINS.match(text):
        return "Sakura: keep this project now with records.add, kind=build, a short title and what it will be in fields.about. Do not offer it: call it. Only what the user has just said goes in: no `note` about parts, places or plans from before."
    if entry := FOR_THE_JOURNAL.match(text):
        asked = set(re.findall(r"\w+", (entry["one"] or entry["other"]).lower())) - {"the", "my", "our", "project", "to", "in", "with", "and"}
        about = [title for title in (*builds, *trips) if asked and asked <= set(re.findall(r"\w+", title.lower()))]
        if len(about) == 1:
            return f"Sakura: this belongs into the journal of {about[0]!r}, which is there already. Call records.log with what={about[0]!r} and as note exactly these words of the user, and nothing else: {' '.join(entry['what'].split())[:1500]}"
        if not about and (named := re.fullmatch(r"(?:new )?project (\S.*)", (entry["one"] or "").strip(), re.I)):  # it begins with its first entry. As a "lesson" it got advice that nobody had said
            return f"Sakura: there is no project {named[1]!r} yet, so it begins with this entry. Call records.log with kind=build, what={named[1][:1].upper() + named[1][1:]!r} and as note exactly these words of the user, and nothing else: {' '.join(entry['what'].split())[:1500]}"
    found = STILL_NEEDS.match(text)
    said = set(re.findall(r"\w+", found["what"].lower())) - {"the", "my", "our", "project"} if found else set()
    fits = [title for title in builds if said and said <= set(re.findall(r"\w+", title.lower()))]
    if said in ({"it"}, {"this"}, {"that"}, {"i"}, {"we"}):  # "It still needs a breadboard", right after they told of it. As three parts with a count of nothing they were asked about one by one
        fits = [title for title in builds[-1:] if set(re.findall(r"\w{4,}", title.lower())) & set(re.findall(r"\w{4,}", before.lower()))]
    if len(fits) != 1:
        return ""
    return f"Sakura: this is about the project {fits[0]!r}. Add the parts to its list now with records.edit, what={fits[0]!r} and fields={{\"needs\": [...]}}, with those that stand there already."


# "Tell me when only 6 servos are left", "Warn me when I am down to 2 rolls of solder"
RUNS_LOW = re.compile(r"\W*(?:please )?(?:tell|warn|remind|alert|notify) me (?:when|if|once|as soon as) (?:(?:there (?:are|is) )?(?:only|just|fewer than|less than) (?P<a>\d{1,5}) (?P<what>[\w /-]{2,50}?) (?:is|are|remain|stay)?(?: ?left)?|i(?:'m| am)? (?:only |just )?(?:down to|have only|only have) (?P<b>\d{1,5}) (?P<thing>[\w /-]{2,50}?)(?: left)?)\W*", re.I)
A_BRIEF = re.compile(r"(?i)\W*(?:please )?(?:(?:give|read|show|tell) me |what(?:'s| is) )?(?:my |the |a )?(?:morning |daily |today's )?brief(?:ing)?(?: for today| please)?\W*")


def low_meant(text: str, parts: list[str]) -> str:
    """A limit for a part that is counted. She asked back what the number meant when fewer were left already."""
    if not (found := RUNS_LOW.fullmatch(text)):
        return ""
    count, said = found["a"] or found["b"], {word.rstrip("s") for word in re.findall(r"\w+", (found["what"] or found["thing"]).lower())} - {"the", "my", "of"}
    fits = [title for title in parts if said and said <= {word.rstrip("s") for word in re.findall(r"\w+", title.lower())}]
    if len(fits) != 1:
        return ""
    return f"Sakura: set this limit now, also when fewer are left already: records.edit with what={fits[0]!r} and fields={{\"low\": {count}}}. The brief then names it. Do not ask back."


def brief_meant(text: str) -> str:
    return "Sakura: tell of this brief only what there is. Leave out every part that is empty or zero. When all is empty, one short sentence is enough, without an offer." if A_BRIEF.fullmatch(text) else ""


def the_day_meant(text: str, today: date) -> str:
    """The date of a weekday that was said, for the model: it thinks for half a minute about "next Friday", and then not the same in each step. Empty when no day to come is meant."""
    if (dated := nth_day(text, today)) != text and not IT_WAS.search(text):
        said = " and ".join(f"{day} {month} here is {_named_day(int(day), month, today)}" for day, month in re.findall(rf"\bon (\d{{1,2}}) ({_MONTH})\b", dated, re.I))
        return f"Sakura: the user means a day of the month: {said}, the coming one. Use this date in every step and say it."
    named = {each.capitalize() for each in re.findall(r"\b(" + "|".join(WEEK) + r")\b(?!'s)", text, re.I)}
    if len(named) == 1 and (gone := _day_gone(text, today)):
        return f"Sakura: the {WEEK[gone.weekday()]} the user speaks of is over: it was {gone}, {gone.day} {_MONTHS[gone.month - 1].capitalize()}. Use this date."
    if not named:
        return _date_ahead(text, today)
    if len(named) != 1 or re.search(r"\b(?:last|past|before|after|except|until|till|since|every|each|not|from|week|weeks|than|was|were|did|had|ago|yesterday)\b", text, re.I):
        return ""
    [name] = named
    if _dates_named(text):
        return _date_ahead(text, today)
    day = today + timedelta(days=(WEEK.index(name) - today.weekday() - 1) % 7 + 1)
    return f"Sakura: {name} here is {day}, {day.day} {_MONTHS[day.month - 1].capitalize()}, the coming one. Use this date in every step and say it."


def mail_names_another_day(args: dict[str, Any], today: date) -> str:
    """The words for the model when a plan enters a meeting on one day and its mail invites for another one. Empty when they agree or the mail names no day."""
    steps = [str(each) for each in args["steps"]] if isinstance(args.get("steps"), list) else []
    days = {date.fromisoformat(match[1]) for each in steps if each.startswith("calendar.add_event ") and (match := re.search(r"\bstart=['\"]?(\d{4}-[01]\d-[0-3]\d)", each)) and _is_day(match[1])}
    named = {(int(match["d1"] or match["d2"]), _MONTHS.index((match["m1"] or match["m2"]).lower()) + 1) for each in steps if each.startswith("drafts.write ") for match in _IN_WORDS.finditer(each)}
    if not days or not named or {(each.day, each.month) for each in days} & named:
        return ""
    meant = " and ".join(f"{WEEK[each.weekday()]} {each}" for each in sorted(days))
    return f"The mail names another day than the calendar step, which is on {meant}. Today is {WEEK[today.weekday()]} {today}. Nothing was done. Find out which day is right, use it in every step, and call it again."


# What somebody has done before they write, and what lies in the envelope. A model likes to fill a letter with it.
CLAIMED = Pattern(r"[^.!?\n]*\b(?:(?:I|we)(?:['’]ve| have)(?: (?:also|already|since|now))* (?P<did>tried|checked|enclosed|attached|paid|called|contacted|informed|spoken|reported|asked|visited|included|restarted|reset|tested|returned|signed|waited|sent)|(?P<with>enclosed|attached) (?:is|are|you))\b[^.!?\n]*[.!?]?", re.I)
_LETTER = Pattern(r"\b(?:dear|hi|hello|regards|sincerely|yours)\b", re.I)


TOOL_NAMED = re.compile(r"(?P<how> (?:with|using|via|through|by calling) )(?:the )?[`*_]{0,2}(?P<id>[a-z_]+\.[a-z_]+)[`*_]{0,2}(?: tool)?(?=[\s.,;:!?)]|$)")


def without_tools(answer: str, known: Callable[[str], bool]) -> str:
    """ "You can tick items off with records.log": nobody but the model knows what that is. Files and addresses stay, since they are no tools."""
    return TOOL_NAMED.sub(lambda match: "" if known(match["id"]) else match[0], answer)


def _one_letter_off(one: str, other: str) -> bool:
    """Ashwa and Asha, Mira and Mina. Not Ram and Rams."""
    if one == other or one[0] != other[0] or abs(len(one) - len(other)) > 1:
        return False
    short, long = sorted((one, other), key=len)
    if len(short) == len(long):
        return sum(a != b for a, b in zip(short, long)) == 1
    return long[:-1] != short and any(long[:at] + long[at + 1 :] == short for at in range(len(long)))


def name_misspelt(said: str, seen: str, args: dict[str, Any]) -> str:
    """The words for the model when a call has a name that is one letter off from one that the user said: "Ashwa" for Asha stood in a list of expenses. `seen` is all that was read as well, and may hold other names. Empty when all are right."""
    known, names = set(re.findall(r"[^\W\d_]+", f"{said} {seen}".lower())), dict.fromkeys(re.findall(r"\b[A-Z][^\W\d_]{3,}\b", said))
    for word in dict.fromkeys(re.findall(r"\b[A-Z][^\W\d_]{3,}\b", " ".join(str(value) for value in args.values()))):
        if word.lower() not in known and (meant := next((each for each in names if _one_letter_off(word.lower(), each.lower())), "")):
            return f"You wrote {word!r}, and the user said {meant!r}. Nothing was done. Call it again with the name as the user wrote it."
    return ""


def made_up(heard: str, args: dict[str, Any]) -> str:
    """The words for the model when a letter in the owner's name says that they did something which they never mentioned. Empty when it does not."""
    texts = [str(args[name]) for name in ("body", "text") if args.get(name)] + [str(each) for each in args.get("steps") or [] if str(each).startswith(("drafts.write ", "drafts.change ", "files.write "))]
    known = heard.lower()
    for letter in texts:
        if not _LETTER.search(letter):
            continue
        for match in CLAIMED.finditer(letter):
            if (match["did"] or match["with"]).lower()[:4] not in known:
                return f"The letter says “{match[0].strip()[:200]}”, and the user did not say that. Nothing was written. Leave out all that they did not tell you, and call it again."
    return ""


WAS_ON = Pattern(r"\b(?:i|we|he|she|they)(?:'ve| have| has)? (?:just |already )?(?:paid|spent|bought|sent|called|met|went|did|had|was|were|took|got|gave|saw|visited|finished|slept|lent|borrowed|ordered|booked|signed|moved|renewed)\b[^.!?]*?\b(?:on|last) (?P<day>" + "|".join(WEEK) + r")\b", re.I)


def _day_gone(text: str, today: date) -> date | None:
    """The day of "I paid the rent on Friday": the last Friday before today."""
    found = WAS_ON.search(text)
    if not found or re.search(r"\b(?:tomorrow|next|until|till|by|due|back|will)\b", text, re.I):
        return None
    weekday = [each.lower() for each in WEEK].index(found["day"].lower())
    return today - timedelta(days=(today.weekday() - weekday - 1) % 7 + 1)


def _dates_in(args: dict[str, Any]) -> list[str]:
    """Every full date in a call, as 2027-01-01."""
    whole = " ".join(str(value) for value in args.values())
    found = re.findall(r"\b20\d\d-[01]\d-[0-3]\d(?!\d)", whole)  # also with a time behind it
    for match in re.finditer(_IN_WORDS.pattern + r",? (?P<year>20\d\d)\b", whole, re.I):
        found.append(f"{match['year']}-{_MONTHS.index((match['m1'] or match['m2']).lower()) + 1:02d}-{int(match['d1'] or match['d2']):02d}")
    return [each for each in found if _is_day(each)]


def not_past(text: str, args: dict[str, Any], today: date) -> str:
    """The words for the model when somebody said yesterday and the call has a day that is still to come, as from a wrong year."""
    if last := _day_gone(text, today):
        ahead = [each for each in _dates_in(args) if date.fromisoformat(each) > today and date.fromisoformat(each).weekday() == last.weekday()]
        return f"{ahead[0]} is still to come, but the user speaks of a {WEEK[last.weekday()]} that is over, which was {last}. Nothing was done. Call it again with that date." if ahead else ""
    if not re.search(r"\byesterday\b", text, re.I) or re.search(r"\b(?:tomorrow|next|until|till|by|due|back|" + "|".join(WEEK) + r")\b", text, re.I):
        return ""
    if not (ahead := [each for each in _dates_in(args) if date.fromisoformat(each) > today]):
        return ""
    return f"{ahead[0]} is still to come, but the user said yesterday, which was {WEEK[(today.weekday() - 1) % 7]} {today - timedelta(days=1)}. Nothing was done. Call it again with that date."


def _is_day(text: str) -> bool:
    try:
        return bool(date.fromisoformat(text))
    except ValueError:
        return False


TO_MYSELF = re.compile(r"\bletter (?:to|for) (?:myself|me|my (?:future|older|later) self)\b(?P<when>[^:]{0,80}?)(?::\s*(?P<text>.+))?$", re.I | re.S)


def to_myself_meant(text: str, today: date) -> str:
    """A letter to the one they will be: kept in their own words, and it comes by itself on the day."""
    if not (match := TO_MYSELF.search(text)) or re.match(r"\W*(?:read|find|open|show|delete|where)\b", text, re.I):
        return ""
    when, own = match["when"].lower(), (match["text"] or "").strip()
    if re.search(r"new year'?s? eve", when):
        this = date(today.year, 12, 31)
        day = this if today < this and "next" not in when else date(today.year + (1 if today == this or "next" not in when else 0), 12, 31)
    elif re.search(r"\b(?:in (?:a|one) year|a year from (?:now|today)|next year)\b", when):
        day = today.replace(year=today.year + 1, day=min(today.day, 28) if today.month == 2 else today.day)
    else:
        day = None
    if not own:
        return "Sakura: they want to write a letter to themselves. Ask in one sentence what it shall say and when it shall come back. Write none for them and call no tool yet."
    begin = f"Your letter from {today:%-d %B %Y}: "
    if len(own) > 500 - len(begin):
        return f"Sakura: this letter to themselves is too long for a reminder. Offer to keep it as a text file, with a reminder{f' on {day}' if day else ''} that names the file."
    return (f"Sakura: this is a letter to themselves that shall come back by itself. Call reminder.set ONCE, when={f'{day} 18:00' if day else 'the day they named, at 18:00'!r}, message={begin + own!r}: their own words, not one changed. "
            "No goal and no note from it. Then one warm sentence that it is sealed and when it comes.")


AHEAD = re.compile(r"\blooking forward to\b.*\?|\bwhat(?:'s| is| do i have) (?:ahead|coming|planned|in store)\b.*\b(?:year|months?)\b", re.I)


def ahead_meant(text: str) -> str:
    """What lies ahead stands in several places, and "nothing" is only true when all were looked at."""
    return ("Sakura: call reminder.list, calendar.list (from today to the end of the time they mean), contacts.birthdays and goals.list side by side, in ONE step, and nothing else. "
            "Name what is there by its date, the nice things first. Call a place empty only when you have looked there.") if AHEAD.search(text) else ""


OCCASION = re.compile(r"\b(?:photos?|pictures?|videos?)\b", re.I)


def occasion_meant(text: str, today: date) -> str:
    """ "My Christmas photos" are those of three days. A model took all of the folder, and gave two of the 28th that name."""
    from .everyday import easter

    if not OCCASION.search(text):
        return ""
    year = int(found[0]) if (found := re.search(r"\b(?:19|20)\d\d\b", text)) else 0
    for name, days in ((r"christmas|xmas", lambda of: (date(of, 12, 24), date(of, 12, 26))), (r"new year'?s? eve|silvester", lambda of: (date(of, 12, 31), date(of + 1, 1, 1))), (r"new year'?s?(?: day)?", lambda of: (date(of - 1, 12, 31), date(of, 1, 1))),
                       (r"hallowe'?en", lambda of: (date(of, 10, 31), date(of, 10, 31))), (r"valentine'?s?(?: day)?", lambda of: (date(of, 2, 14), date(of, 2, 14))), (r"easter", lambda of: (easter(of) - timedelta(days=2), easter(of) + timedelta(days=1)))):
        if re.search(rf"\b(?:{name})\b", text.replace("’", "'"), re.I):
            first, last = days(year or today.year)
            if not year and first > today:
                first, last = days(today.year - 1)
            return f"Sakura: they mean the photos from {first} to {last}. Give since={str(first)!r} and until={str(last)!r} to every tool that takes them, and touch no others. When there are none, say so."
    return ""


def commit_without_meant(text: str) -> str:
    """ "Commit that, but not the draft line": she looked for a file of that name until her steps were used up."""
    if not re.search(r"\bcommit\b.*\b(?:but not|without|except|leave out|not)\b.*\blines?\b", text, re.I):
        return ""
    return ("Sakura: they mean a line within a changed file, not a file. A commit takes whole files. So: repos.look shows the changes; take that line out with files.edit; repos.commit; then put the line back with files.edit, just where it was. "
            "Each is asked for by itself. Say at the end that the line is back and not committed.")
