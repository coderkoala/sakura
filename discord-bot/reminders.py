"""Reminders that live on Discord: she pings you where you asked for it. They are apart from the reminders of your computer."""

import calendar
import logging
import re
import secrets
import time
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from brain import SettingsError, fits, read_json, write_json

log = logging.getLogger("bot")

KEPT = 7 * 86400  # seconds that a reminder can still be put off after it rang
WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
PARTS = {"morning": 9, "noon": 12, "afternoon": 15, "evening": 19, "tonight": 20, "night": 21, "midnight": 24}
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
SMALL = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
         "twenty": 20, "twenty-five": 25, "thirty": 30, "forty": 40, "forty-five": 45}
NAG_AFTER = timedelta(minutes=10)
STAYS_OPEN = 12 * 3600  # seconds that "done" can still mean it
MOST, SHORTEST_EVERY = 100, 300  # reminders; seconds between two of a kind
_DAY = "|".join((*WEEK, *(each[:3] for each in WEEK), "tues", "thurs"))
_LONG = r"(?P<n{0}>\d+(?:\.\d+)?|[a-z]+(?:-five)?) ?(?P<u{0}>seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|w)"
_FOR = re.compile(rf"{_LONG.format(1)}(?:,? (?:and )?{_LONG.format(2)}| and a (?P<half>half))?")
_MINUTES = r"half|(?:a )?quarter|(?:five|ten|twenty|twenty[- ]five|\d{1,2})(?: minutes?)?"
_CLOCK = re.compile(rf"(?:at )?(?:(?P<away>{_MINUTES}) (?P<side>past|to) )?(?P<hour>\d{{1,2}}|[a-z]+)(?:[:.](?P<minute>[0-5]\d))? ?(?P<ap>am|pm|a\.m\.?|p\.m\.?)?(?: ?o'?clock)?")
_ASKS = re.compile(r"(?:please )?(?:(?:can|could|will) you )?(?:please )?remind (?P<who>me|us|(?:<@!?\d+>(?:,? (?:and )?)?)+)\s*(?P<rest>.*)", re.I | re.S)


_TIMER = re.compile(r"(?:please )?(?:(?:can|could|will) you )?(?:please )?(?:(?:set|start|make) )?(?:me )?(?:(?:a |an |the )?(?:timer|alarm) (?:for |of )?(?P<when>.+?)|(?:a |an )?(?P<long>\d+[- ]?(?:seconds?|minutes?|min|hours?|h)) timer)(?: (?:for|to) (?P<what>(?!\d).+?))?(?: please)?[.!]*", re.I)
SNOOZE = re.compile(r"(?:please )?(?:(?:snooze|postpone|delay)(?: (?:it|that|this|(?:the |my )(?P<what>(?!next\b).+?)(?: one| reminder)?))?|(?:put|push) (?:(?:it|that|this|(?:the |my )(?P<other>.+?)(?: one| reminder)?) (?:off|back)|off (?:it|that|this))|not now|later)(?:,? (?:(?:by|for|until|till|to) )?(?P<by>(?:an? |half |\d|tomorrow|tonight|at |in |on |next |(?:one|two|three|four|five|ten|fifteen|twenty|thirty) ).*?|tomorrow|tonight))?(?: please)?[.!]*", re.I)
_SO = r"(?:(?:no|oh|ah|wait|sorry|actually|never ?mind|please|and|but|ok|okay|hm+)\b[,.!: ]*)*(?:(?:can|could|will) you )?(?:please )?"
MOVE = re.compile(rf"{_SO}(?:(?:move|change|shift|push|bring|set|make|put) (?:(?:it|that|this)|(?:the |my )?(?P<what>[^,.]{{1,80}}?) (?:reminder|ping|alarm|one))(?: (?:forward|back|up|off))?(?: (?:to|until|till|for))? (?P<by>.{{1,60}}?)(?: instead| please)*|remind me (?P<again>.{{1,60}}?) instead)[.!]*", re.I)
CANCEL = re.compile(rf"{_SO}(?:cancel|delete|remove|drop|stop|take away|forget) (?:the |my )?(?P<what>.{{1,200}}?) reminders?(?: please)?[.!]*", re.I)
OFF = re.compile(rf"{_SO}(?:cancel|delete|remove|drop|scrap|take away) (?:it|that|this)(?: one| reminder| again)?(?: please)?[.!]*", re.I)
_ONLY_A_DAY = re.compile(rf"(?:(?:on|this|next) )?(?:today|tomorrow|(?:the )?day after tomorrow|next week|{_DAY})", re.I)
_SMALL_WORDS = frozenset("the my a an to of for about one reminder that this it at every day daily and".split())
MY_DAY = re.compile(r"(?=.{0,60}\b(?P<day>today|tomorrow)\b)(?:(?:and|so|ok|hey)\b\W*)*(?:what(?:'?s| is| do| have| are| does)?|do i have|have i got|is there|anything|how does|my)\b.{0,60}\b(?:on|do|have|got|planned|plans?|due|day|calendar|anything|look|today|tomorrow)\b.{0,30}", re.I)
_LASTS = r"(?P<{0}>for .{{1,30}}?|(?:until|till) .{{1,30}}?|\d.{{0,20}}? ?(?:minutes?|mins?|hours?|h))"
_ALONE = r"(?:no disturbances?|(?:please )?(?:do not|don'?t) (?:let (?:anybody|anyone|them|others) )?disturb(?: me)?|(?:nobody|no one) (?:may|should|can) (?:disturb|bother|interrupt) me|guard (?:the|my) door|keep (?:them|everybody|everyone) (?:out|away|quiet))"
FOCUS = re.compile(  # what `/focus` does, in words. That the owner works is no order, only with "nobody may disturb me" or the like
    rf"(?:please |now |ok(?:ay)? )*(?:(?:(?:i(?:'m| am| have to| need to| must| want to|'ll| will)|let me|time to|help me(?: to)?) (?:now )?)?focus(?:ing)?(?: time| mode)?(?: now)?|guard (?:the|my) door|(?:nobody|no one) (?:may|should|can) (?:disturb|bother|interrupt) me|(?:do not|don'?t) let (?:anybody|anyone|them) (?:disturb|bother|interrupt) me)"
    rf"(?: on (?P<on>(?!for\b).{{1,80}}?))?(?:,? {_LASTS.format('first')})?(?:,? (?:and |so )?{_ALONE})?(?: please)?[.!]*"
    rf"|i(?:'m| am| have to| need to| must| want to|'ll| will) (?:now )?(?:be )?(?:work(?:ing)?|study(?:ing)?|concentrat(?:e|ing)|learn(?:ing)?|writ(?:e|ing)|read(?:ing)?)(?: now)?(?: on (?P<that>(?!for\b).{{1,80}}?))?(?:,? {_LASTS.format('second')})?[,.;]? (?:and |so )?{_ALONE}(?: please)?[.!]*", re.I)
OPENS = re.compile(r"(?:please |ok(?:ay)?,? )*(?:(?:stop|end|cancel|finish)(?: the| my)? (?:focus(?:ing)?|guard(?:ing)?(?: (?:the|my) door)?)(?: time| mode)?|open (?:the|my) door(?: again)?|(?:i(?:'m| am) )?(?:done|finished) (?:with )?(?:work(?:ing)?|focus(?:ing)?|stud(?:y|ying)|learning)|no more focus)(?: please| now)?[.!]*", re.I)
FOCUS_MOST = 240  # minutes, as with the command
NO_YES = "I heard no yes, so I leave it."
STILL_MEANT = 600  # seconds in which "move it to seven" means the reminder that was just spoken of
A_FRIEND_HAS = 5  # reminders that can wait for one person who did not set them
SAYS_NO = "{who} wants no pings that others set, so I leave them in peace. Write to them yourself. 🌸"
TAG_THEM = re.compile(r"(?:please )?(?:(?:can|could|will) you )?(?:please )?remind (?!me\b|us\b|my\b|the\b|a\b|everybody\b|everyone\b|all\b|him\b|her\b|them\b)(?P<who>[\w.-]{2,32}) (?P<rest>.+)", re.I | re.S)


def named_so(what: str, some: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Those whose words hold all the words of "the plumber one"."""
    asked = {word.rstrip("s") for word in re.findall(r"\w+", what.lower())} - _SMALL_WORDS
    return [each for each in some if asked and asked <= {word.rstrip("s") for word in re.findall(r"\w+", each["words"].lower())}]


def number(word: str) -> float | None:
    return float(word) if re.fullmatch(r"\d+(?:\.\d+)?", word) else SMALL.get(word)


def month_of(name: str) -> int | None:
    return next((at for at, each in enumerate(MONTHS, 1) if name in (each, each[:3]) or name == "sept" and at == 9), None)


def length(text: str) -> float | None:
    """The seconds of "2 hours and 10 minutes", "10m" or "an hour and a half"."""
    if text in ("half an hour", "half hour"):
        return 1800
    if not (match := _FOR.fullmatch(text)):
        return None
    total = 0.0
    for count, unit in ((match["n1"], match["u1"]), (match["n2"], match["u2"])):
        if count is None:
            continue
        if (value := number(count)) is None:
            return None
        total += value * UNITS[unit[0]]
    return total + (UNITS[match["u1"][0]] / 2 if match["half"] else 0)


def clock_in(text: str) -> tuple[int, int, bool] | None:
    """Hour, minute, and whether it is said which half of the day is meant."""
    if text.removeprefix("at ") in PARTS:
        return PARTS[text.removeprefix("at ")] % 24, 0, True
    if not (match := _CLOCK.fullmatch(text)):
        return None
    hour = number(match["hour"])
    if hour is None or hour > 23 or not (match["minute"] or match["ap"] or match["away"] or text.startswith("at ") or text.endswith("clock")):
        return None
    hour, minute = int(hour), int(match["minute"] or 0)
    if match["away"]:
        away = match["away"].removeprefix("a ").split(" min")[0].replace(" ", "-")
        minute = int({"half": 30, "quarter": 15}.get(away) or number(away) or 0) * (1 if match["side"] == "past" else -1)
        if abs(minute) > 30 or not text.startswith("at ") and away not in ("half", "quarter"):
            return None
    if match["ap"]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if match["ap"][0] == "p" else 0)
    if minute < 0:
        hour, minute = (hour - 1) % 24, 60 + minute
    return hour, minute, bool(match["ap"]) or hour > 12 or hour == 0 or match["hour"].startswith("0")


def daytime(text: str) -> tuple[int, int, bool, str] | None:
    """ "at 8 in the evening", "evening at 8", "at noon": hour, minute, whether the half of the day is sure, and the part that was named."""
    part = re.fullmatch(r"(?:(?:in the|this) )?(?:(morning|afternoon|evening|night|tonight) ?)?(.*?)(?: ?(?:in the )?(morning|afternoon|evening|tonight|at night))?", text)
    named = ((part[1] or part[3] or "") if part else "").replace("at night", "night")
    if part is None or not part[2]:
        return (PARTS[named], 0, True, named) if named else None
    if (at := clock_in(part[2])) is None:
        return None
    hour, minute, sure = at
    if named and not sure:
        hour, sure = hour % 12 + (12 if named != "morning" else 0), True
        hour = hour % 24 if named not in ("night", "tonight") or hour % 12 > 4 else hour % 12  # "two at night"
    return hour, minute, sure, named


FEASTS = (("new year['’]?s? eve", "31 december"), ("new year['’]?s day", "1 january"), ("christmas eve", "24 december"), ("christmas(?: day)?", "25 december"), ("valentine['’]?s(?: day)?", "14 february"), ("halloween", "31 october"))


def moment(text: str, now: datetime) -> datetime | None:
    """When "in 10 minutes", "tomorrow at 9", "friday evening", "at 9" or "5 january at 10" is. `now` is local time."""
    text = " ".join(text.lower().replace(",", " ").split())
    dated = False
    if text.startswith("this evening") and now.hour >= 19:
        text = text.replace("this evening", "tonight", 1)
    for feast, date in FEASTS:
        text = re.sub(rf"^(?:on |at )?{feast}\b", date, text)
    if re.fullmatch(r"(?:on |the |at )*new year(?:['’]?s)?|(?:the )?turn of the year", text):
        return datetime(now.year + 1, 1, 1)
    if (match := re.fullmatch(r"(.+?) (before|after) (.+)", text)) and (seconds := length(match[1])) and (base := moment(match[3], now)):
        made = base + timedelta(seconds=seconds if match[2] == "after" else -seconds)
        return made if made > now else None
    text = re.sub(r"^(?:on|this|next) (?!in |at |week\b)(?=[a-z\d])", "", text)
    for few, meant in ((r"\ba couple(?: of)? (?=[a-z])", "2 "), (r"\ba few (?=min)", "5 "), (r"\ba few (?=[a-z])", "3 ")):
        text = re.sub(few, meant, text)
    if (seconds := length(re.sub(r"^(?:in|after) |^\+", "", text))) is not None and re.match(r"in |after |\+|\d", text):
        return now + timedelta(seconds=seconds) if 0 < seconds < 400 * 86400 else None
    if (turned := re.fullmatch(rf"(.+?) (today|tomorrow|(?:the )?day after tomorrow|(?:on |next |this )?(?:{_DAY}))", text)) and daytime(turned[1]):  # "at half past nine tomorrow"
        text = f"{re.sub('^(?:on|next|this) ', '', turned[2])} {turned[1]}"
    day, rest = None, text
    if match := re.match(r"(today|tomorrow|the day after tomorrow|day after tomorrow)\b ?", text):
        day, rest = now.date() + timedelta(days={"today": 0, "tomorrow": 1}.get(match[1], 2)), text[match.end():]
    elif (match := re.match(r"in (.+? (?:days?|weeks?)) (?=(?:at|in the) )", text)) and (seconds := length(match[1])):
        day, rest = (now + timedelta(seconds=seconds)).date(), text[match.end():]
    elif match := re.match(r"next week\b ?", text):
        day, rest = now.date() + timedelta(days=7), text[match.end():]
    elif match := re.match(r"(?:the )(\d{1,2})(?:st|nd|rd|th)\b(?! (?:of )?[a-z]{3,9}\b(?<!the)) ?", text):
        day, rest = monthly(int(match[1]), now), text[match.end():]
        if day == now.date() and (at := daytime(rest) if rest else (9, 0)) and at[:2] <= (now.hour, now.minute):  # that is over
            day = monthly(int(match[1]), now, 1)
    elif match := re.match(r"(?:at the |the )?weekend\b ?", text):
        day, rest = now.date() + timedelta(days=(5 - now.weekday() - 1) % 7 + 1), text[match.end():]
    elif match := re.match(rf"({_DAY})\b ?", text):
        ahead = (next(at for at, each in enumerate(WEEK) if each.startswith(match[1][:3])) - now.weekday() - 1) % 7 + 1
        day, rest = now.date() + timedelta(days=ahead), text[match.end():]
    elif match := re.match(r"(?:the )?(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]{3,9})\b ?|([a-z]{3,9}) (\d{1,2})(?:st|nd|rd|th)?\b(?!:) ?", text):
        name, date = match[2] or match[3], int(match[1] or match[4])
        month = month_of(name)
        if month is None:
            return None
        try:
            day = now.date().replace(month=month, day=date)
            day, dated = day if day >= now.date() else day.replace(year=now.year + 1), True
        except ValueError:
            return None
        rest = text[match.end():]
    elif match := re.match(r"(\d{4})-(\d\d)-(\d\d)\b[ t]?", text):
        try:
            day, rest = datetime(int(match[1]), int(match[2]), int(match[3])).date(), text[match.end():]
        except ValueError:
            return None
    at = daytime(rest) if rest else (9, 0, True, "") if day else None
    if at is None:
        return None
    hour, minute, sure, named = at
    if text in ("tonight", "night") and now.hour >= 19:
        return now + timedelta(hours=1)
    if day is not None:
        hour += 12 if not sure and 1 <= hour <= 6 else 0  # "friday at 5" is not before dawn
        made = datetime.combine(day, now.time().replace(hour=hour % 24, minute=minute, second=0, microsecond=0)) + timedelta(days=hour // 24)
        if made <= now and dated and (made.month, made.day) != (2, 29):  # "1 january at 00:00", said on the first of January
            made = made.replace(year=made.year + 1)
        if made <= now and day == now.date() and not sure and hour < 12:  # "today at 9", in the afternoon
            made += timedelta(hours=12)
        return made if made > now else None
    made = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    while made <= now:  # "at 9" in the evening is nine in the evening
        made += timedelta(hours=24 if sure else 12)
    return made


def birthday(text: str) -> tuple[int, int] | None:
    """Month and day of "5 march", "march 5th 1999" or "29 february"."""
    match = re.fullmatch(r"(?:the )?(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]{3,9})(?: \d{4})?|([a-z]{3,9}) (\d{1,2})(?:st|nd|rd|th)?(?: \d{4})?", " ".join(text.lower().replace(",", " ").split()))
    if not match:
        return None
    name, day = match[2] or match[3], int(match[1] or match[4])
    month = month_of(name) or 0
    try:
        datetime(2024, month, day)  # a leap year
    except ValueError:
        return None
    return month, day


def past_midnight(text: str, at: datetime, now: datetime) -> str:
    """What to add when somebody who is still up says "tomorrow" after midnight."""
    if now.hour >= 4 or not re.search(r"\btomorrow\b", text, re.I) or at.date() <= now.date():
        return ""
    return f"\n-# It is after midnight, so tomorrow is {at:%A}. If you mean after your sleep, say \"today at 9\"."


def monthly(day: int, now: datetime, months: int = 0) -> Any:
    """The next such day of a month, today included. In a short month it is the last one."""
    if not 1 <= day <= 31:
        return None
    month = now.month - 1 + months
    year, month = now.year + month // 12, month % 12 + 1
    found = now.date().replace(year=year, month=month, day=min(day, calendar.monthrange(year, month)[1]))
    return found if found >= now.date() else monthly(day, now, months + 1)


_OFTEN = re.compile(rf"every (?:(other|second|2nd|third|3rd|\d+|[a-z]+) )??(days?|mornings?|afternoons?|evenings?|nights?|weekdays?|weekends?|weeks?|months?|years?|(?:(?:{_DAY})s?(?: and | )?)+)(?: (.*))?")


def rhythm(text: str, now: datetime) -> dict[str, Any] | None:
    """ "every day at 8", "every monday and thursday at 9", "every other tuesday", "every month on the 1st", "every 2 hours"."""
    text = " ".join(text.lower().replace(",", " ").split())
    for said, meant in ((r"^hourly$", "every hour"), (r"^daily\b", "every day"), (r"^weekly\b", "every week"), (r"^monthly\b", "every month"), (r"^(?:each|once an?) ", "every "), (r"^on (weekdays|weekends)\b", r"every \1"),
                        (rf"^(?:on )?((?:{_DAY})s)\b(?<=days)", r"every \1"), (r"^on the (\d+\w\w) (?:of |day of )?(?:every|each) month\b", r"every month on the \1"), (r"^every (\d+(?:st|nd|rd|th)) (?:day )?of the month\b", r"every month on the \1")):
        text = re.sub(said, meant, text)
    if text == "every hour":
        return {"seconds": 3600}
    if (match := re.fullmatch(r"every (.+)", text)) and (seconds := length(match[1])) is not None and seconds % 86400:
        return {"seconds": int(seconds)} if seconds >= SHORTEST_EVERY else None
    if not (match := _OFTEN.fullmatch(text)):
        return None
    step = {None: 1, "other": 2, "second": 2, "2nd": 2, "third": 3, "3rd": 3}.get(match[1]) or number(match[1])
    which, rest = match[2].rstrip("s"), match[3] or ""
    if not step or step != int(step) or not 1 <= step <= 60:
        return None
    every: dict[str, Any] = {}
    if which == "month":
        day = re.match(r"(?:on )?the (\d{1,2})(?:st|nd|rd|th)?\b ?", rest)
        every, rest = {"monthly": int(day[1]) if day else now.day}, rest[day.end():] if day else rest
        if step > 1 or not 1 <= every["monthly"] <= 31:
            return None
    elif which == "year":
        date = re.match(r"on ((?:the )?\d{1,2}(?:st|nd|rd|th)?(?: of)? [a-z]+|[a-z]+ \d{1,2}(?:st|nd|rd|th)?)\b ?", rest)
        if step > 1 or not date or not (found := birthday(date[1])):
            return None
        every, rest = {"yearly": list(found)}, rest[date.end():]
    elif which == "week":
        day = re.match(rf"(?:on )?((?:(?:{_DAY})s?(?: and | |$))+)", rest)
        every, rest = ({"days": in_week(day[1])}, rest[day.end():]) if day else ({"apart": int(step) * 7}, rest)
    elif which in ("weekday", "weekend"):
        if step > 1:
            return None
        every = {"days": [0, 1, 2, 3, 4] if which == "weekday" else [5, 6]}
    elif which in ("day", "morning", "afternoon", "evening", "night"):
        every = {"apart": int(step)} if step > 1 else {"days": list(range(7))}
        rest = f"{which} {rest}".strip() if which != "day" else rest
    else:
        every = {"days": in_week(match[2])}
    spaced = "apart" in every and not rest  # "every two weeks": from now on
    at = daytime(rest) if rest else (now.hour, now.minute, True, "") if spaced else (9, 0, True, "")
    if at is None:
        return None
    hour = at[0] + (12 if not at[2] and 1 <= at[0] <= 5 else 0)
    every |= {"hour": hour % 24, "minute": at[1]}
    if "apart" in every:
        first = now + timedelta(days=every["apart"]) if spaced else after({"days": list(range(7)), "hour": every["hour"], "minute": every["minute"]}, now)
        every["from"] = first.date().isoformat()
    elif step > 1:
        first = after(every, now)
        every |= {"weeks": int(step), "from": (first - timedelta(days=first.weekday())).date().isoformat()}
    return every


def in_week(text: str) -> list[int]:
    return sorted({at for at, each in enumerate(WEEK) for word in re.findall(rf"(?:{_DAY})", text) if each.startswith(word[:3])})


def after(every: dict[str, Any], now: datetime, last: float = 0) -> datetime:
    """The next time. `last` is when it was due, so that "every 2 hours" does not slip."""
    if "seconds" in every:
        late = max(0.0, now.timestamp() - last) if last else 0.0
        return now + timedelta(seconds=every["seconds"] - late % every["seconds"])
    hour, minute = every.get("hour", 9), every.get("minute", 0)
    made = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if "yearly" in every:
        month, day = every["yearly"]
        years = (made.replace(year=year, month=month, day=day if (month, day) != (2, 29) or calendar.isleap(year) else 28) for year in (now.year, now.year + 1))
        return next(each for each in years if each > now)
    if "monthly" in every:
        found = datetime.combine(monthly(every["monthly"], now), made.time())
        return found if found > now else datetime.combine(monthly(every["monthly"], now, 1), made.time())
    begins = datetime.fromisoformat(every["from"]).date() if "from" in every else made.date()
    while made <= now or made.date() < begins or ((made.date() - begins).days % every["apart"] if "apart" in every else made.weekday() not in every["days"] or (made.date() - begins).days // 7 % every.get("weeks", 1)):
        made += timedelta(days=1)
    return made


def nth(number: int) -> str:
    return f"{number}{'th' if number in (11, 12, 13) else {1: 'st', 2: 'nd', 3: 'rd'}.get(number % 10, 'th')}"


def told(every: dict[str, Any]) -> str:
    if "seconds" in every:
        hours, minutes = divmod(every["seconds"] // 60, 60)
        return "every hour" if every["seconds"] == 3600 else "every " + " ".join(f"{count} {name}{'s' if count > 1 else ''}" for count, name in ((hours, "hour"), (minutes, "minute")) if count)
    at = f" at {every.get('hour', 9):02}:{every.get('minute', 0):02}"
    if "yearly" in every:
        return "every year" + (f" on {every['yearly'][1]} {MONTHS[every['yearly'][0] - 1].title()}{at}" if "hour" in every else "")
    if "monthly" in every:
        return f"on the {nth(every['monthly'])} of every month{at}"
    if "apart" in every:
        count, unit = (every["apart"] // 7, WEEK[datetime.fromisoformat(every["from"]).weekday()].title()) if every["apart"] % 7 == 0 else (every["apart"], "day")
        return f"every {unit if count == 1 else f'other {unit}' if count == 2 else f'{count} days' if unit == 'day' else f'{count} weeks on {unit}'}{at}"
    days, names = every["days"], [WEEK[each].title() for each in every["days"]]
    which = "day" if len(days) == 7 else "weekday" if days == [0, 1, 2, 3, 4] else " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))
    weeks = every.get("weeks", 1)
    return f"every {'other ' if weeks == 2 else ''}{which}{at}{f', every {weeks} weeks' if weeks > 2 else ''}"


def when(text: str, now: datetime) -> tuple[datetime, dict[str, Any] | None] | None:
    if every := rhythm(text, now):
        return after(every, now), every
    return (found, None) if (found := moment(text, now)) else None


def wish(text: str) -> tuple[list[int], str] | None:
    """Whom to remind ([] is the one who asks), and the rest of "remind me ..."."""
    if re.search(r"\bon (?:my|the) (?:computer|laptop|desktop|pc)\b", text, re.I):
        return None  # those of the computer are Sakura's own
    if (timer := _TIMER.fullmatch(text.strip())) and (length(long := (timer["when"] or timer["long"]).lower().replace("-", " ").removeprefix("in ")) is not None or clock_in(long.removeprefix("at ")) or clock_in(f"at {long.removeprefix('at ')}")):
        return [], f"{'in' if length(long) is not None else 'at'} {long.removeprefix('at ')} to Time is up{': ' + timer['what'] if timer['what'] else ''}"
    if not (match := _ASKS.fullmatch(text.strip())):
        return None
    return [int(each) for each in re.findall(r"\d+", match["who"])], match["rest"].strip(" .!,")


def moved(by: str, old: datetime, now: datetime) -> datetime | None:
    """When "seven", "half past six", "friday" or "an hour later" is, for something that was meant for `old`: what is not said stays as it was."""
    by = " ".join(by.lower().split())
    if (shift := re.fullmatch(r"(?:by )?(.+?)( later| earlier)?", by)) and (shift[2] or by.startswith("by ")) and (seconds := length(shift[1])):
        found = old + timedelta(seconds=-seconds if shift[2] == " earlier" else seconds)
        return found if found > now else None
    if _ONLY_A_DAY.fullmatch(by):
        return moment(f"{by} at {old:%H:%M}", now)
    if at := clock_in(by if by.startswith("at ") else f"at {by}"):
        hour, minute, sure = at
        near = [old.replace(hour=each, minute=minute, second=0, microsecond=0) for each in ((hour,) if sure else (hour % 12, hour % 12 + 12))]
        if left := [each for each in near if each > now]:
            return min(left, key=lambda each: abs(each - old))
        by = by if by.startswith("at ") else f"at {by}"
    return moment(by, now)


def from_a_friend(text: str, now: datetime) -> str:
    """Whether somebody who is not the owner wants a reminder: for "me", or for the name of somebody else. "Remind me what a noun is" is a question."""
    if len(text) > 300:
        return ""
    if _TIMER.fullmatch(text.strip()) and wish(text):
        return "me"
    found = re.match(r"\W*(?:please )?(?:(?:can|could|will|would) (?:you|u) )?(?:please )?remind (me|us|<@!?\d+>|[\w.-]{2,32})(?=[\s,])[, ]*(.+)", text, re.I | re.S)
    if not found or re.match(r"(?:what|who|whom|how|why|which|whether|if)\b", found[2], re.I):
        return ""
    return found[1].lower().replace("us", "me") if re.match(r"(?:to|that)\b", found[2], re.I) or understood(found[2].strip(" .!?,"), now) else ""


def understood(rest: str, now: datetime) -> tuple[datetime, dict[str, Any] | None, str] | None:
    """The moment and the words of "in 10 minutes to stretch" or "to call Mina tomorrow at 9". None when no time is found at one of the two ends."""
    words = rest.split()
    if split := re.fullmatch(rf"(at \S+(?: ?[ap]m)?) (.+?) (tomorrow|daily|every (?:other )?(?:day|weekday|{_DAY})|on (?:{_DAY}))", rest, re.I):  # "at 9 to call Mina tomorrow"
        if found := when(f"{split[3]} {split[1]}", now):
            return *found, plain(split[2])
    for size in range(min(len(words), 13), 0, -1):
        for start, left in ((words[:size], words[size:]), (words[-size:], words[:-size])):
            if (found := when(" ".join(start), now)) and (left or size == len(words)):
                return *found, plain(" ".join(left))
    return None


def plain(what: str) -> str:
    return re.sub(r"^(?:to|about|that|of)\b\s*", "", what, flags=re.I).strip(" ,.")


def sound(which: str, one: dict[str, Any]) -> bool:
    return one["id"] == which and one["at"] >= 0 and isinstance(one["words"], str) and one["channel"] >= 0 and all(who > 0 for who in one["people"]) and (one["every"] is None or bool(told(one["every"])))


class Reminders:
    """What is set, and what rang lately and can still be put off."""

    def __init__(self, path: Path):
        self.path = path
        self.damaged = ""  # where the old file is, until the owner has heard of it
        try:
            kept = read_json(path)
        except SettingsError:
            kept = {"set": None}
        there = kept.get("set", {})
        # One that cannot be read must not keep the others from ringing, and she must not stay away because of it.
        self.set: dict[str, dict[str, Any]] = {which: one for which, one in there.items() if fits(sound, which, one)} if isinstance(there, dict) else {}
        if not isinstance(there, dict) or len(self.set) < len(there):
            aside = path.with_name(f"{path.name}.broken")
            with suppress(OSError):
                aside.write_bytes(path.read_bytes())
                aside.chmod(0o600)
            self.damaged = aside.name
            log.warning("%s was damaged. %d reminders could be read, the old file is %s", path.name, len(self.set), aside.name)
        self.out: list[int] = [each for each in out if isinstance(each, int)] if isinstance(out := kept.get("out"), list) else []  # who wants no pings that somebody else sets
        rang, said, gone = kept.get("rang"), kept.get("said"), kept.get("gone")  # what is over is no reason to stop
        self.rang: dict[str, dict[str, Any]] = {which: one for which, one in rang.items() if fits(sound, which, one)} if isinstance(rang, dict) else {}
        self.said: list[str] = [each for each in said if isinstance(each, str)] if isinstance(said, list) else []  # her last lines, so that she does not repeat herself
        near = kept.get("near")
        self.near: list[list[Any]] = [each for each in near if fits(lambda _, one: len(one) == 3 and isinstance(one[0] + one[2], str) and one[1] > 0, "", each)] if isinstance(near, list) else []  # reminders of the calendar within the hour
        self.gone: list[dict[str, Any]] = [each for each in gone if fits(lambda _, one: one["name"] and one["words"] and one["put"] and one["days"] and one["at"], "", each)] if isinstance(gone, list) else []  # what had a name, and is done

    def about_the_damage(self) -> str:
        many = len(self.set)
        return f"⚠️ My list of reminders was damaged. {'I could read none of them' if not many else 'One is left' if many == 1 else f'{many} are left'}, and what I could not read will not ring. Please look at `/reminders` and set again what is missing. The old file is `{self.damaged}`."

    def keep(self) -> None:
        self.rang = {which: one for which, one in list(self.rang.items())[-50:] if one["at"] > time.time() - KEPT}
        write_json(self.path, {"set": self.set, "rang": self.rang, "said": self.said, "gone": self.gone[-20:], "out": self.out, "near": self.near})

    def add(self, at: float, words: str, channel: int, people: list[int], every: dict[str, Any] | None = None, **more: Any) -> dict[str, Any]:
        if len(self.set) >= MOST:
            raise ValueError(f"I keep {MOST} reminders at most. Take some away first: /reminders")
        made = {"id": secrets.token_hex(4), "at": at, "words": words[:500] or "You wanted to be reminded", "channel": channel, "people": people, "every": every, **more}
        self.set[made["id"]] = made
        self.keep()
        return made

    def nearly(self, near: list[list[Any]]) -> None:
        """What the calendar has within the hour: after a restart in between it is still said."""
        if near != self.near:
            self.near = near
            self.keep()

    def due(self, now: float) -> list[dict[str, Any]]:
        return sorted((each for each in self.set.values() if each["at"] <= now), key=lambda each: each["at"])

    def done(self, one: dict[str, Any], now: datetime, nag: bool = False) -> None:
        """It rang: a repeated one gets its next time."""
        self.rang.pop(one["id"], None)
        self.rang[one["id"]] = {**one, "nag": (now + NAG_AFTER).timestamp() if nag else 0, "open": now.timestamp() if nag else 0}
        if one["every"]:
            self.set[one["id"]]["at"] = after(one["every"], now, one["at"]).timestamp()
        else:
            self.set.pop(one["id"], None)
        self.keep()

    def ignored(self, now: float) -> list[dict[str, Any]]:
        """What rang a while ago and nobody pressed a button. Each comes up once."""
        found = [each for each in self.rang.values() if 0 < each.get("nag", 0) <= now]
        for each in found:
            each["nag"] = 0
        if found:
            self.keep()
        return found

    def waiting(self, now: float) -> list[dict[str, Any]]:
        """What rang in the last hours, and the owner has not said that it is done."""
        return sorted((each for each in self.rang.values() if now - each.get("open", 0) < STAYS_OPEN), key=lambda each: each["open"])

    def seen(self, which: str = "", now: float = 0) -> dict[str, Any] | None:
        """The owner reacted: to one, or to the last one that still waits."""
        one = self.rang.get(which) if which else next(iter(self.waiting(now or time.time())[::-1]), None)
        if one:
            one |= {"nag": 0, "open": 0}
            self.keep()
        return one

    def leave(self, who: int, which: str = "") -> list[dict[str, Any]]:
        """Takes one person out of a reminder and of what was put off from it, or out of all of them. What pings nobody any more goes, and is given back."""
        gone, touched, root = [], False, self.rang.get(which, {}).get("root", which)
        for kept in (self.set, self.rang):
            for each in [one for one in kept.values() if who in one["people"] and (not which or root in (one["id"], one.get("root")))]:
                touched, left = True, [other for other in each["people"] if other != who]
                if left:
                    each["people"] = left
                else:
                    kept.pop(each["id"])
                    gone += [each] if kept is self.set else []
        if touched:
            self.keep()
        return gone

    def want(self, who: int, pings: bool) -> None:
        """Whether somebody may be pinged by what others set."""
        self.out = [each for each in self.out if each != who] + ([] if pings else [who])
        self.keep()

    def later(self, which: str, at: float, who: int = 0) -> dict[str, Any] | None:
        """Once more, for one that rang. It remembers how often that was."""
        if (old := self.rang.get(which)) is None:
            return None
        root = old.get("root", which)
        if who and len(old["people"]) > 1:  # one of several: it comes again for them alone, once, however often they press
            for each in [one for one in self.set.values() if one.get("root") == root and one["people"] == [who]]:
                self.set.pop(each["id"])
            return self.add(at, old["words"], old["channel"], [who], put=old.get("put", 0) + 1, since=old.get("since", old["at"]), name="", root=root)
        return self.add(at, old["words"], old["channel"], old["people"], put=old.get("put", 0) + 1, since=old.get("since", old["at"]), name=old.get("name", ""), root=root)

    def named(self, one: dict[str, Any], name: str) -> None:
        one["name"] = name
        self.keep()

    def let_go(self, one: dict[str, Any], now: float) -> dict[str, Any] | None:
        """It is done. When it had a name, that is remembered."""
        if not one.get("name"):
            return None
        gone = {"name": one["name"], "words": one["words"], "put": one["put"], "days": max(1, round((now - one["since"]) / 86400)), "at": now}
        one["name"] = ""
        self.gone.append(gone)
        self.keep()
        return gone

    def move(self, which: str, at: float) -> None:
        """Another moment for this once. One that repeats goes on afterwards as always."""
        self.set[which]["at"] = at
        self.keep()

    def drop(self, which: str) -> dict[str, Any] | None:
        gone = self.set.pop(which, None)
        if gone:
            self.keep()
        return gone

    def coming(self) -> list[dict[str, Any]]:
        return sorted(self.set.values(), key=lambda each: each["at"])
