"""Reminders that live on Discord: she pings you where you asked for it. They are apart from the reminders of your computer."""

import re
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from brain import read_json, write_json

KEPT = 7 * 86400  # seconds that a reminder can still be put off after it rang
WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
PARTS = {"morning": 9, "noon": 12, "afternoon": 15, "evening": 19, "tonight": 20, "night": 21, "midnight": 24}
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
SMALL = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
         "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45}
NAG_AFTER = timedelta(minutes=10)
MOST, SHORTEST_EVERY = 100, 300  # reminders; seconds between two of a kind
_DAY = "|".join((*WEEK, *(each[:3] for each in WEEK), "tues", "thurs"))
_LONG = r"(?P<n{0}>\d+(?:\.\d+)?|[a-z]+(?:-five)?) ?(?P<u{0}>seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|w)"
_FOR = re.compile(rf"{_LONG.format(1)}(?:,? (?:and )?{_LONG.format(2)}| and a (?P<half>half))?")
_CLOCK = re.compile(r"(?:at )?(?:(?P<half>half past|quarter past|quarter to) )?(?P<hour>\d{1,2}|[a-z]+)(?:[:.](?P<minute>[0-5]\d))? ?(?P<ap>am|pm|a\.m\.?|p\.m\.?)?(?: ?o'?clock)?")
_ASKS = re.compile(r"(?:please )?(?:(?:can|could|will) you )?(?:please )?remind (?P<who>me|us|(?:<@!?\d+>(?:,? (?:and )?)?)+)\s*(?P<rest>.*)", re.I | re.S)


def number(word: str) -> float | None:
    return float(word) if re.fullmatch(r"\d+(?:\.\d+)?", word) else SMALL.get(word)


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
    if text in PARTS:
        return PARTS[text] % 24, 0, True
    if not (match := _CLOCK.fullmatch(text)):
        return None
    hour = number(match["hour"])
    if hour is None or hour > 23 or not (match["minute"] or match["ap"] or match["half"] or text.startswith("at ") or text.endswith("clock")):
        return None
    hour, minute = int(hour), int(match["minute"] or 0)
    if match["half"]:
        minute = {"half past": 30, "quarter past": 15, "quarter to": -15}[match["half"]]
    if match["ap"]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if match["ap"][0] == "p" else 0)
    if minute < 0:
        hour, minute = (hour - 1) % 24, 45
    return hour, minute, bool(match["ap"]) or hour > 12 or hour == 0 or match["hour"].startswith("0")


def moment(text: str, now: datetime) -> datetime | None:
    """When "in 10 minutes", "tomorrow at 9", "friday evening", "at 9" or "5 january at 10" is. `now` is local time."""
    text = re.sub(r"^(?:on|this|next) (?=[a-z\d])", "", " ".join(text.lower().replace(",", " ").split()))
    if (seconds := length(re.sub(r"^(?:in|after) |^\+", "", text))) is not None and re.match(r"in |after |\+|\d", text):
        return now + timedelta(seconds=seconds) if 0 < seconds < 400 * 86400 else None
    day, rest = None, text
    if match := re.match(r"(today|tomorrow|the day after tomorrow|day after tomorrow)\b ?", text):
        day, rest = now.date() + timedelta(days={"today": 0, "tomorrow": 1}.get(match[1], 2)), text[match.end():]
    elif match := re.match(rf"({_DAY})\b ?", text):
        ahead = (next(at for at, each in enumerate(WEEK) if each.startswith(match[1][:3])) - now.weekday() - 1) % 7 + 1
        day, rest = now.date() + timedelta(days=ahead), text[match.end():]
    elif match := re.match(r"(?:the )?(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]{3,9})\b ?|([a-z]{3,9}) (\d{1,2})(?:st|nd|rd|th)?\b(?!:) ?", text):
        name, date = match[2] or match[3], int(match[1] or match[4])
        month = next((at for at, each in enumerate(MONTHS, 1) if each == name or each[:3] == name or name == "sept" and at == 9), None)
        if month is None:
            return None
        try:
            day = now.date().replace(month=month, day=date)
            day = day if day >= now.date() else day.replace(year=now.year + 1)
        except ValueError:
            return None
        rest = text[match.end():]
    elif match := re.match(r"(\d{4})-(\d\d)-(\d\d)\b[ t]?", text):
        try:
            day, rest = datetime(int(match[1]), int(match[2]), int(match[3])).date(), text[match.end():]
        except ValueError:
            return None
    part = re.fullmatch(r"(?:(?:in the|this) )?(?:(morning|afternoon|evening|night|tonight) ?)?(.*?)(?: ?(?:in the )?(morning|afternoon|evening|tonight|at night))?", rest)
    named = ((part[1] or part[3] or "") if part else "").replace("at night", "night")
    at = clock_in(part[2]) if part and part[2] else (PARTS[named], 0, True) if named else (9, 0, True) if day else None
    if at is None:
        return None
    hour, minute, sure = at
    if named and part and part[2] and not sure:
        hour, sure = hour % 12 + (12 if named != "morning" else 0), True
    if named in ("tonight", "night") and not (part and part[2]) and day is None and now.hour >= 19:
        return now + timedelta(hours=1)
    if day is not None:
        hour += 12 if not sure and 1 <= hour <= 6 else 0  # "friday at 5" is not before dawn
        made = datetime.combine(day, now.time().replace(hour=hour % 24, minute=minute, second=0, microsecond=0)) + timedelta(days=hour // 24)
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
    month = next((at for at, each in enumerate(MONTHS, 1) if name in (each, each[:3]) or name == "sept" and at == 9), 0)
    try:
        datetime(2024, month, day)  # a leap year
    except ValueError:
        return None
    return month, day


def rhythm(text: str) -> dict[str, Any] | None:
    """ "every day at 8", "every monday and thursday at 9", "every 2 hours"."""
    text = " ".join(text.lower().replace(",", " ").split())
    if text in ("hourly", "every hour"):
        return {"seconds": 3600}
    if (match := re.fullmatch(r"every (.+)", text)) and (seconds := length(match[1])) is not None:
        return {"seconds": int(seconds)} if seconds >= SHORTEST_EVERY and match[1] not in ("day",) else None
    match = re.fullmatch(rf"(?:(daily)|every (day|morning|evening|night|weekday|weekend|(?:(?:{_DAY})s?(?: and | )?)+)) ?(.*)", text)
    if not match:
        return None
    which = match[1] or match[2]
    at = clock_in(match[3]) if match[3] else (PARTS.get(which, 9), 0, True)
    if at is None:
        return None
    hour = at[0] + 12 if which in ("evening", "night") and not at[2] and at[0] < 12 else at[0]
    if which == "weekday":
        days = [0, 1, 2, 3, 4]
    elif which == "weekend":
        days = [5, 6]
    elif which in ("day", "daily", "morning", "evening", "night"):
        days = list(range(7))
    else:
        days = sorted({at for at, each in enumerate(WEEK) for word in re.findall(rf"(?:{_DAY})", which) if each.startswith(word[:3])})
    return {"days": days, "hour": hour % 24, "minute": at[1]}


def after(every: dict[str, Any], now: datetime) -> datetime:
    if "seconds" in every:
        return now + timedelta(seconds=every["seconds"])
    if "yearly" in every:
        month, day = every["yearly"]
        for year in (now.year, now.year + 1):
            leap = (month, day) != (2, 29) or year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
            made = now.replace(year=year, month=month, day=day if leap else 28, hour=9, minute=0, second=0, microsecond=0)
            if made > now:
                return made
    made = now.replace(hour=every["hour"], minute=every["minute"], second=0, microsecond=0)
    while made <= now or made.weekday() not in every["days"]:
        made += timedelta(days=1)
    return made


def told(every: dict[str, Any]) -> str:
    if "seconds" in every:
        hours, minutes = divmod(every["seconds"] // 60, 60)
        return "every " + " ".join(f"{count} {name}{'s' if count > 1 else ''}" for count, name in ((hours, "hour"), (minutes, "minute")) if count)
    if "yearly" in every:
        return "every year"
    days = every["days"]
    which = {7: "day", 5: "weekday" if days == [0, 1, 2, 3, 4] else ""}.get(len(days)) or " and ".join(WEEK[each].title() for each in days)
    return f"every {which} at {every['hour']:02}:{every['minute']:02}"


def when(text: str, now: datetime) -> tuple[datetime, dict[str, Any] | None] | None:
    if every := rhythm(text):
        return after(every, now), every
    return (found, None) if (found := moment(text, now)) else None


def wish(text: str) -> tuple[list[int], str] | None:
    """Whom to remind ([] is the one who asks), and the rest of "remind me ..."."""
    if not (match := _ASKS.fullmatch(text.strip())) or re.search(r"\bon (?:my|the) (?:computer|laptop|desktop|pc)\b", text, re.I):
        return None  # those of the computer are Sakura's own
    return [int(each) for each in re.findall(r"\d+", match["who"])], match["rest"].strip(" .!,")


def understood(rest: str, now: datetime) -> tuple[datetime, dict[str, Any] | None, str] | None:
    """The moment and the words of "in 10 minutes to stretch" or "to call Mina tomorrow at 9". None when no time is found at one of the two ends."""
    words = rest.split()
    for size in range(min(len(words), 9), 0, -1):
        for start, left in ((words[:size], words[size:]), (words[-size:], words[:-size])):
            if (found := when(" ".join(start), now)) and (left or size == len(words)):
                what = re.sub(r"^(?:to|about|that|of)\b\s*", "", " ".join(left), flags=re.I).strip(" ,.")
                return *found, what
    return None


class Reminders:
    """What is set, and what rang lately and can still be put off."""

    def __init__(self, path: Path):
        self.path = path
        kept = read_json(path)
        self.set: dict[str, dict[str, Any]] = kept.get("set") or {}
        self.rang: dict[str, dict[str, Any]] = kept.get("rang") or {}

    def keep(self) -> None:
        self.rang = {which: one for which, one in list(self.rang.items())[-50:] if one["at"] > time.time() - KEPT}
        write_json(self.path, {"set": self.set, "rang": self.rang})

    def add(self, at: float, words: str, channel: int, people: list[int], every: dict[str, Any] | None = None) -> dict[str, Any]:
        if len(self.set) >= MOST:
            raise ValueError(f"I keep {MOST} reminders at most. Take some away first: /reminders")
        made = {"id": secrets.token_hex(4), "at": at, "words": words[:500] or "You wanted to be reminded", "channel": channel, "people": people, "every": every}
        self.set[made["id"]] = made
        self.keep()
        return made

    def due(self, now: float) -> list[dict[str, Any]]:
        return sorted((each for each in self.set.values() if each["at"] <= now), key=lambda each: each["at"])

    def done(self, one: dict[str, Any], now: datetime, nag: bool = False) -> None:
        """It rang: a repeated one gets its next time."""
        self.rang.pop(one["id"], None)
        self.rang[one["id"]] = {**one, "nag": (now + NAG_AFTER).timestamp() if nag else 0}
        if one["every"]:
            self.set[one["id"]]["at"] = after(one["every"], now).timestamp()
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

    def seen(self, which: str = "") -> bool:
        """The owner reacted: to one, or to the last one that still waits."""
        found = [each for each in self.rang.values() if each.get("nag") and which in ("", each["id"])]
        if found:
            found[-1]["nag"] = 0
            self.keep()
        return bool(found)

    def later(self, which: str, at: float) -> dict[str, Any] | None:
        """Once more, for one that rang."""
        old = self.rang.get(which)
        return self.add(at, old["words"], old["channel"], old["people"]) if old else None

    def drop(self, which: str) -> dict[str, Any] | None:
        gone = self.set.pop(which, None)
        if gone:
            self.keep()
        return gone

    def coming(self) -> list[dict[str, Any]]:
        return sorted(self.set.values(), key=lambda each: each["at"])
