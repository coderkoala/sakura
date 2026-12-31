"""Local ICS calendar: explicit event writes with preview/undo, and availability.

The calendar is a private local `.ics` file (default `SAKURA_HOME/calendar.ics` or
`SAKURA_CALENDAR`). Events are written as timed VEVENTs in UTC with no ATTENDEE or
ORGANIZER properties, so Sakura never sends invitations. Availability finds free slots
inside working hours, expanded existing events by a buffer, and never changes anything.
"""

import hashlib
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .privacy import write_private_text
from .system import local_timezone_name
from .verify import VerificationResult

MAX_SUMMARY = 200
MAX_DESCRIPTION = 4000
MAX_LOCATION = 500
MAX_SPAN_DAYS = 366
MAX_ICS_BYTES = 5 * 1024 * 1024
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
PERIODS = ("today", "tomorrow", "this_week", "next_week")
UTC = timezone.utc


class CalendarError(ValueError):
    pass


def _zone(name: str | None = None) -> tuple[Any, str]:
    supplied = bool(name and name.strip())
    text = (name or "").strip() or local_timezone_name() or "UTC"
    try:
        return ZoneInfo(text), text
    except (ZoneInfoNotFoundError, ValueError) as exc:
        if not supplied:
            return timezone.utc, "UTC"
        raise CalendarError(f"unknown time zone: {text}") from exc


def _clean_text(value: Any, field: str, max_length: int, *, multiline: bool = False, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise CalendarError(f"calendar {field} must be a string")
    if multiline:
        value = value.replace("\r\n", "\n").replace("\r", "\n")
    elif "\n" in value or "\r" in value or "\t" in value:
        raise CalendarError(f"calendar {field} must be one line")
    if any(char in BAD_CHARS for char in value):
        raise CalendarError(f"calendar {field} contains control characters")
    if not multiline:
        value = value.strip()
    if required and not value.strip():
        raise CalendarError(f"calendar {field} must not be empty")
    if len(value) > max_length:
        raise CalendarError(f"calendar {field} exceeds {max_length} characters")
    return value


def parse_datetime(value: Any, tz: Any, field: str = "start") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise CalendarError(f"calendar {field} must be an ISO date-time, such as 2026-12-27T10:00")
    text = value.strip()
    if len(text) < 10 or "T" not in text.upper() and " " not in text:
        raise CalendarError(f"calendar {field} must include a date and time, such as 2026-12-27T10:00")
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise CalendarError(f"calendar {field} is not a valid ISO date-time: {text}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(timezone.utc)


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise CalendarError(f"{field} must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise CalendarError(f"{field} is not a real date: {value}") from exc


def _parse_clock(value: Any, field: str) -> time:
    if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}", value.strip()):
        raise CalendarError(f"{field} must be a time as HH:MM")
    try:
        return time.fromisoformat(value.strip())
    except ValueError as exc:
        raise CalendarError(f"{field} is not a valid time: {value}") from exc


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


def _ics_dt(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def _unescape(value: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            nxt = value[index + 1]
            if nxt in ("n", "N"):
                out.append("\n")
            elif nxt in ("r", "R"):
                out.append("\n")
            else:
                out.append(nxt)
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _fold(line: str) -> list[str]:
    chunks: list[str] = []
    current = ""
    count = 0
    for char in line:
        size = len(char.encode("utf-8"))
        limit = 75 if not chunks else 74
        if count + size > limit and current:
            chunks.append(current)
            current = char
            count = size
        else:
            current += char
            count += size
    chunks.append(current)
    return [chunks[0], *(" " + chunk for chunk in chunks[1:])]


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _parse_ics_dt(value: str, params: dict[str, str], default_tz: Any) -> datetime:
    text = value.strip()
    if params.get("VALUE", "").upper() == "DATE" or (len(text) == 8 and "T" not in text.upper()):
        try:
            day = datetime.strptime(text[:8], "%Y%m%d")
        except ValueError as exc:
            raise CalendarError(f"invalid ICS date: {text}") from exc
        return day.replace(tzinfo=default_tz).astimezone(timezone.utc)
    if text.endswith(("Z", "z")):
        try:
            return datetime.strptime(text[:-1], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise CalendarError(f"invalid ICS UTC date-time: {text}") from exc
    try:
        naive = datetime.strptime(text[:15], "%Y%m%dT%H%M%S")
    except ValueError as exc:
        raise CalendarError(f"invalid ICS date-time: {text}") from exc
    if params.get("TZID"):
        tz, _name = _zone(params["TZID"])
    else:
        tz = default_tz
    return naive.replace(tzinfo=tz).astimezone(timezone.utc)


def _event_line(name: str, value: str) -> list[str]:
    return _fold(f"{name}:{_escape(value)}") if value else []


def _changed(text: str, default_tz: Any, change: dict[str, dict[str, Any] | None], new: dict[str, Any] | None = None) -> str:
    """The same file with some events changed (None: taken out) and one added. All the rest stays as it is."""
    if not text.strip():
        text = "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//Sakura//Local Calendar 1.0//EN\nCALSCALE:GREGORIAN\nEND:VCALENDAR\n"
    out: list[str] = []
    for is_event, lines in _blocks(text):
        if is_event and lines[-1].strip() == "END:VEVENT":
            uid = _read_block(lines, default_tz)["uid"]
            if uid in change:
                after = change[uid]
                out += _event_lines(after, _others(lines)) if after else []
                continue
        out += lines
    if new is not None:
        ends = [index for index, line in enumerate(out) if line.strip() == "END:VCALENDAR"]
        if not ends:
            raise CalendarError("the calendar file has no end: END:VCALENDAR is missing")
        out[ends[-1]: ends[-1]] = _event_lines(new, [])
    return "\r\n".join(out).rstrip("\r\n") + "\r\n"


OWN = frozenset({"UID", "DTSTAMP", "CREATED", "LAST-MODIFIED", "DTSTART", "DTEND", "DURATION", "SUMMARY", "DESCRIPTION", "LOCATION"})
SEEN_DAYS = 400  # how far back and ahead a repeating event is written out
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def _prop(line: str) -> tuple[str, dict[str, str], str]:
    """Name, parameters and value. A colon inside quotes belongs to a parameter."""
    match = re.match(r'((?:[^":]|"[^"]*")*):(.*)', line, re.DOTALL)
    if not match:
        return "", {}, ""
    parts = re.findall(r'(?:[^";]|"[^"]*")+', match[1])
    params = {}
    for part in parts[1:]:
        key, _, val = part.partition("=")
        params[key.strip().upper()] = val.strip().strip('"')
    return parts[0].strip().upper() if parts else "", params, match[2]


def _duration(value: str) -> timedelta:
    match = re.fullmatch(r"\+?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip().upper())
    if not match or not any(match.groups()):
        raise CalendarError(f"invalid ICS duration: {value}")
    weeks, days, hours, minutes, seconds = (int(each or 0) for each in match.groups())
    return timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)


def _blocks(text: str) -> list[tuple[bool, list[str]]]:
    """The file in pieces: (is an event, its lines as they are)."""
    out: list[tuple[bool, list[str]]] = [(False, [])]
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.strip() == "BEGIN:VEVENT":
            out.append((True, []))
        out[-1][1].append(line)
        if line.strip() == "END:VEVENT" and out[-1][0]:
            out.append((False, []))
    return [each for each in out if each[1]]


def _read_block(lines: list[str], default_tz: Any) -> dict[str, Any]:
    """One event. What stands in an alarm inside it is not about the event."""
    props: dict[str, tuple[str, dict[str, str]]] = {}
    skipped: list[tuple[str, dict[str, str]]] = []
    depth = 0
    for line in _unfold("\n".join(lines))[1:-1]:
        if line.startswith("BEGIN:"):
            depth += 1
        elif line.startswith("END:"):
            depth -= 1
        elif not depth:
            name, params, value = _prop(line)
            if name == "EXDATE":
                skipped += [(each, params) for each in value.split(",")]
            elif name:
                props[name] = (value, params)
    if "DTSTART" not in props:
        raise CalendarError("calendar event is missing DTSTART")
    start = _parse_ics_dt(*props["DTSTART"], default_tz)
    value, params = props["DTSTART"]
    whole_day = params.get("VALUE", "").upper() == "DATE" or len(value.strip()) == 8
    if "DTEND" in props:
        end = _parse_ics_dt(*props["DTEND"], default_tz)
    elif "DURATION" in props:
        end = start + _duration(props["DURATION"][0])
    else:
        end = start + (timedelta(days=1) if whole_day else timedelta(hours=1))
    if end <= start:
        raise CalendarError("calendar event ends before or at its start")
    uid = _unescape(props.get("UID", ("", {}))[0]).strip()
    if not uid:
        uid = "imported-" + hashlib.sha256(
            f"{start.isoformat()}|{end.isoformat()}|{props.get('SUMMARY', ('', {}))[0]}".encode()
        ).hexdigest()[:12] + "@sakura.local"
    stamp = _parse_ics_dt(*props["DTSTAMP"], default_tz) if "DTSTAMP" in props else start
    created = _parse_ics_dt(*props["CREATED"], default_tz) if "CREATED" in props else stamp
    updated = _parse_ics_dt(*props["LAST-MODIFIED"], default_tz) if "LAST-MODIFIED" in props else created
    event = {
        "uid": uid,
        "summary": _unescape(props.get("SUMMARY", ("", {}))[0]).strip() or "(untitled)",
        "start": _iso(start),
        "end": _iso(end),
        "description": _unescape(props.get("DESCRIPTION", ("", {}))[0]),
        "location": _unescape(props.get("LOCATION", ("", {}))[0]),
        "created_at": _iso(created),
        "updated_at": _iso(updated),
    }
    if "RECURRENCE-ID" in props:
        event["instead_of"] = _iso(_parse_ics_dt(*props["RECURRENCE-ID"], default_tz))
    if "RRULE" in props:
        event["repeats"] = props["RRULE"][0].strip().upper()
        event["_zone"] = _zone(params["TZID"])[0] if params.get("TZID") else timezone.utc if value.strip().upper().endswith("Z") else default_tz
        event["_skipped"] = {_iso(_parse_ics_dt(each, how, default_tz)) for each, how in skipped}
    return event


def _month_days(year: int, month: int, byday: list[tuple[int, int]], number: int | None, day: int) -> list[date]:
    last = calendar_days(year, month)
    if byday:
        out = []
        for nth, weekday in byday:
            fitting = [each for each in range(1, last + 1) if date(year, month, each).weekday() == weekday]
            picked = fitting if nth == 0 else fitting[nth - 1: nth] if nth > 0 else fitting[nth:][:1] if -nth <= len(fitting) else []
            out += [date(year, month, each) for each in picked]
        return sorted(set(out))
    wanted = day if number is None else number if number > 0 else last + 1 + number
    return [date(year, month, wanted)] if 1 <= wanted <= last else []


def calendar_days(year: int, month: int) -> int:
    return ((date(year + month // 12, month % 12 + 1, 1)) - date(year, month, 1)).days


def rule_dates(rule: str, first: datetime, until: datetime) -> list[datetime] | None:
    """When a repeating event starts, up to `until`. None: a rule that is not understood. The clock time stays the same in the zone of `first`."""
    parts = dict(each.split("=", 1) for each in rule.split(";") if "=" in each)
    every = parts.pop("FREQ", "")
    monday_first = parts.pop("WKST", "MO") == "MO"
    try:
        step, count = int(parts.pop("INTERVAL", "1")), int(parts.pop("COUNT", "0"))
        stop = parts.pop("UNTIL", "")
        if stop:
            end = _parse_ics_dt(stop, {}, first.tzinfo) + (timedelta(days=1, seconds=-1) if len(stop) == 8 else timedelta(0))
            until = min(until, end)
        byday = []
        for each in parts.pop("BYDAY", "").split(","):
            if each:
                match = re.fullmatch(r"([+-]?\d)?([A-Z]{2})", each)
                if not match or (match[1] and every != "MONTHLY"):
                    return None
                byday.append((int(match[1] or 0), WEEKDAYS.index(match[2])))
        number = int(parts.pop("BYMONTHDAY")) if "BYMONTHDAY" in parts else None
        if "BYMONTH" in parts and (every != "YEARLY" or int(parts.pop("BYMONTH")) != first.month):
            return None
    except (ValueError, CalendarError):
        return None
    if (parts or step < 1 or every not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY") or (every == "DAILY" and (byday or number)) or (every == "WEEKLY" and number)
            or (every == "YEARLY" and (byday or number not in (None, first.day))) or (every == "WEEKLY" and byday and step > 1 and not monday_first)):
        return None
    found: list[datetime] = []
    monday = first.date() - timedelta(days=first.weekday())
    for turn in range(40_000):
        try:
            if every == "DAILY":
                days, begin = [first.date() + timedelta(days=turn * step)], first.date() + timedelta(days=turn * step)
            elif every == "WEEKLY":
                begin = monday + timedelta(weeks=turn * step)
                days = sorted(begin + timedelta(days=weekday) for _, weekday in (byday or [(0, first.weekday())]))
            else:
                months = first.month - 1 + turn * step * (12 if every == "YEARLY" else 1)
                begin = date(first.year + months // 12, months % 12 + 1, 1)
                days = _month_days(begin.year, begin.month, byday, number, first.day)
        except (OverflowError, ValueError):
            break
        if datetime.combine(begin, time.min, tzinfo=first.tzinfo) > until:
            break
        for day in days:
            at = datetime.combine(day, first.time(), tzinfo=first.tzinfo)
            if at < first:
                continue
            if at > until or (count and len(found) >= count):
                return found
            found.append(at)
    return found


def _written_out(event: dict[str, Any], moved: set[str], now: datetime) -> list[dict[str, Any]]:
    """A repeating event as single ones, around today. A rule that is not understood gives the first one only."""
    plain = {key: value for key, value in event.items() if not key.startswith("_")}
    start, end = datetime.fromisoformat(event["start"]), datetime.fromisoformat(event["end"])
    dates = rule_dates(event["repeats"], start.astimezone(event["_zone"]), now + timedelta(days=SEEN_DAYS))
    if dates is None:
        return [plain]
    out = []
    for at in dates:
        begin = _iso(at)
        if datetime.fromisoformat(begin) + (end - start) < now - timedelta(days=SEEN_DAYS) or begin in event["_skipped"] or begin in moved:
            continue
        out.append({**plain, "uid": f"{event['uid']}#{at:%Y%m%dT%H%M}", "start": begin, "end": _iso(at.astimezone(timezone.utc) + (end - start))})
    return out


def _parse_ics(text: str, default_tz: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    """All events. Those that repeat are written out."""
    base = _base_events(text, default_tz)
    moved: dict[str, set[str]] = {}
    for event in base:
        if "instead_of" in event:
            moved.setdefault(event["uid"], set()).add(event["instead_of"])
    events = []
    for event in base:
        if "repeats" in event:
            events += _written_out(event, moved.get(event["uid"], set()), now or datetime.now(timezone.utc))
        elif "instead_of" in event:
            events.append({**{key: value for key, value in event.items() if key != "instead_of"}, "uid": f"{event['uid']}#{datetime.fromisoformat(event['instead_of']):%Y%m%dT%H%MZ}"})
        else:
            events.append(event)
    events.sort(key=lambda item: (item["start"], item["uid"]))
    return events


def _base_events(text: str, default_tz: Any) -> list[dict[str, Any]]:
    """The events as the file has them, one for each entry."""
    events, seen = [], set()
    for is_event, lines in _blocks(text):
        if not is_event or lines[-1].strip() != "END:VEVENT":
            continue
        event = _read_block(lines, default_tz)
        key = (event["uid"], event.get("instead_of"))
        if key in seen:
            raise CalendarError(f"duplicate calendar event UID: {event['uid']}")
        seen.add(key)
        events.append(event)
    return events


REPEATS = {"day": "FREQ=DAILY", "weekday": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", "week": "FREQ=WEEKLY", "month": "FREQ=MONTHLY", "year": "FREQ=YEARLY"}


def repeat_rule(said: str) -> tuple[str, set[int]]:
    """The rule for "week" or for "monday, thursday", and the weekdays that it is about, if it names some."""
    text = said.strip().lower()
    if text in REPEATS:
        return REPEATS[text], set(range(5)) if text == "weekday" else set()
    if match := re.fullmatch(r"(?:every )?([1-9]\d?|two|three|four|six|other|second) (day|week|month|year)s?", text):
        count = {"two": 2, "three": 3, "four": 4, "six": 6, "other": 2, "second": 2}.get(match[1]) or int(match[1])
        return REPEATS[match[2]] + (f";INTERVAL={count}" if count > 1 else ""), set()
    days = {WEEKDAYS.index(each[:2].upper()) if re.fullmatch(r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?", each) else -1 for each in re.split(r"[,\s]+(?:and\s+)?", text) if each}
    if not days or -1 in days:
        raise CalendarError(f"it repeats every {', '.join(REPEATS)}, every 2 weeks and the like, or on weekdays such as monday,thursday")
    return "FREQ=WEEKLY;BYDAY=" + ",".join(WEEKDAYS[each] for each in sorted(days)), days


def _times(event: dict[str, Any]) -> list[str]:
    """One that repeats is written with its zone: 4:00 in Kathmandu is another weekday in UTC."""
    start, end = (datetime.fromisoformat(event[key]) for key in ("start", "end"))
    if "zone" not in event:
        return ["DTSTART:" + _ics_dt(start), "DTEND:" + _ics_dt(end)]
    zone = _zone(event["zone"])[0]
    return [*(f"{name};TZID={event['zone']}:{at.astimezone(zone):%Y%m%dT%H%M%S}" for name, at in (("DTSTART", start), ("DTEND", end))), "RRULE:" + event["repeats"]]


def _event_lines(event: dict[str, Any], kept: list[str]) -> list[str]:
    return [
        "BEGIN:VEVENT",
        *_fold("UID:" + event["uid"]),
        "DTSTAMP:" + _ics_dt(datetime.fromisoformat(event["updated_at"])),
        "CREATED:" + _ics_dt(datetime.fromisoformat(event["created_at"])),
        "LAST-MODIFIED:" + _ics_dt(datetime.fromisoformat(event["updated_at"])),
        *_times(event),
        *_event_line("SUMMARY", event["summary"]),
        *_event_line("DESCRIPTION", event["description"]),
        *_event_line("LOCATION", event["location"]),
        *kept,
        "END:VEVENT",
    ]


def _others(lines: list[str]) -> list[str]:
    """What an event has besides the fields that Sakura writes: people, alarms, categories."""
    kept: list[str] = []
    depth, keep = 0, False
    for line in lines[1:-1]:
        if not line.startswith((" ", "\t")):
            if line.startswith("BEGIN:"):
                depth += 1
            keep = depth > 0 or _prop(line)[0] not in OWN
            if line.startswith("END:"):
                depth -= 1
        if keep and line:
            kept.append(line)
    return kept


def _ceil_5(when: datetime) -> datetime:
    base = when.replace(second=0, microsecond=0)
    extra = (5 - base.minute % 5) % 5
    candidate = base + timedelta(minutes=extra)
    if candidate < when:
        candidate += timedelta(minutes=5)
    return candidate


def _merge_busy(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    merged: list[tuple[datetime, datetime]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


class CalendarStore:
    def __init__(self, path: str | Path, timezone_name: str | None = None):
        self.path = Path(path).expanduser()
        self.timezone_name = timezone_name or ""

    def _default_zone(self) -> tuple[Any, str]:
        return _zone(self.timezone_name or None)

    def zone(self, name: str | None = None) -> tuple[Any, str]:
        return _zone(name) if name else self._default_zone()

    def raw_text(self) -> str | None:
        if not self.path.exists():
            return None
        try:
            size = self.path.stat().st_size
            if size > MAX_ICS_BYTES:
                raise CalendarError(f"calendar file is too large ({size} bytes): {self.path}")
            return self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CalendarError(f"could not read calendar {self.path}: {exc}") from exc

    def as_it_is(self) -> str | None:
        """With its line ends, for undo: what is put back has to be the same byte for byte, else a second undo finds a changed file."""
        return self.path.read_bytes().decode("utf-8") if self.raw_text() is not None else None

    def calendar_hash(self) -> str:
        text = self.raw_text()
        return hashlib.sha256((text or "").encode("utf-8")).hexdigest()

    def read_events(self) -> list[dict[str, Any]]:
        text = self.raw_text()
        if not text or not text.strip():
            return []
        tz, _name = self._default_zone()
        return _parse_ics(text, tz)

    def base_events(self) -> list[dict[str, Any]]:
        """As the file has them: a repeating event once."""
        return _base_events(self.raw_text() or "", self._default_zone()[0])

    def _write(self, change: dict[str, dict[str, Any] | None], new: dict[str, Any] | None = None) -> None:
        write_private_text(self.path, _changed(self.raw_text() or "", self._default_zone()[0], change, new))

    def _own(self, ref: str) -> dict[str, Any]:
        """The entry in the file that a change is about."""
        text = str(ref or "").strip()
        event = self._resolve([each for each in self.base_events() if "instead_of" not in each], text.partition("#")[0])
        if "#" in text and "repeats" in event:
            raise CalendarError(f"this is one of an event that repeats, and I can only delete all of them, with its UID {event['uid']}")
        return {key: value for key, value in event.items() if not key.startswith("_")}

    def _resolve(self, events: list[dict[str, Any]], ref: str) -> dict[str, Any]:
        if not isinstance(ref, str) or not ref.strip():
            raise CalendarError("event UID must not be empty")
        text = ref.strip()
        exact = [event for event in events if event["uid"] == text]
        if len(exact) == 1:
            return exact[0]
        matches = [event for event in events if event["uid"].startswith(text)]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise CalendarError(f"more than one event matches UID prefix {text!r}")
        raise CalendarError(f"no calendar event with UID {text!r}")

    def _out_event(self, event: dict[str, Any], timezone_name: str | None = None) -> dict[str, Any]:
        tz, tz_name = self.zone(timezone_name)
        start = datetime.fromisoformat(event["start"]).astimezone(tz)
        end = datetime.fromisoformat(event["end"]).astimezone(tz)
        return {
            **event,
            "timezone": tz_name,
            "start_local": start.isoformat(timespec="seconds"),
            "end_local": end.isoformat(timespec="seconds"),
        }

    def list_events(self, *, from_date: str | None = None, to_date: str | None = None, timezone: str | None = None) -> list[dict[str, Any]]:
        tz, _name = self.zone(timezone)
        start_bound = None
        end_bound = None
        if from_date is not None:
            day = _parse_date(from_date, "from_date")
            start_bound = datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)
        if to_date is not None:
            day = _parse_date(to_date, "to_date")
            end_bound = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
        out = []
        for event in self.read_events():
            start = datetime.fromisoformat(event["start"])
            end = datetime.fromisoformat(event["end"])
            if start_bound is not None and end <= start_bound:
                continue
            if end_bound is not None and start >= end_bound:
                continue
            out.append(self._out_event(event, timezone))
        return out

    def get_event(self, uid: str, *, timezone: str | None = None) -> dict[str, Any]:
        events = self.read_events()
        event = next((each for each in events if each["uid"] == str(uid).strip()), None)
        if event is None:
            event = {key: value for key, value in self._resolve([each for each in self.base_events() if "instead_of" not in each], uid).items() if not key.startswith("_")}
        return self._out_event(event, timezone)

    def add_event(
        self,
        summary: str,
        start: str,
        end: str,
        *,
        description: str = "",
        location: str = "",
        timezone_name: str | None = None,
        now: datetime | None = None,
        repeats: str = "",
    ) -> dict[str, Any]:
        tz, tz_name = self.zone(timezone_name)
        rule, days = repeat_rule(repeats) if repeats else ("", set())
        clean_summary = _clean_text(summary, "summary", MAX_SUMMARY, required=True)
        clean_description = _clean_text(description, "description", MAX_DESCRIPTION, multiline=True)
        clean_location = _clean_text(location, "location", MAX_LOCATION)
        start_at = parse_datetime(start, tz, "start")
        end_at = parse_datetime(end, tz, "end")
        if end_at <= start_at:
            raise CalendarError("calendar end must be after start")
        if end_at - start_at > timedelta(days=MAX_SPAN_DAYS):
            raise CalendarError(f"calendar event may span at most {MAX_SPAN_DAYS} days")
        self.base_events()  # a file that cannot be read is not written to
        uid = uuid.uuid4().hex[:12] + "@sakura.local"
        stamp = _iso(now or datetime.now(timezone.utc))
        event = {
            "uid": uid,
            "summary": clean_summary,
            "start": _iso(start_at),
            "end": _iso(end_at),
            "description": clean_description,
            "location": clean_location,
            "created_at": stamp,
            "updated_at": stamp,
        }
        if rule:
            if days and start_at.astimezone(tz).weekday() not in days:
                raise CalendarError("the first time is not on one of its weekdays")
            event["repeats"] = rule
        self._write({}, {**event, "zone": tz_name} if rule else event)
        return self._out_event(event, tz_name)

    def skip(self, uid: str) -> dict[str, Any]:
        """Leave out one time of an event that repeats."""
        event = next((each for each in self.read_events() if each["uid"] == uid), None)
        if event is None or "repeats" not in event:
            raise CalendarError("this is not one time of an event that repeats")
        base, zone, out = uid.partition("#")[0], self._default_zone()[0], []
        for is_event, lines in _blocks(self.raw_text() or ""):
            if is_event and lines[-1].strip() == "END:VEVENT" and (read := _read_block(lines, zone))["uid"] == base and "instead_of" not in read:
                lines = [*lines[:-1], "EXDATE:" + _ics_dt(datetime.fromisoformat(event["start"])), lines[-1]]
            out += lines
        write_private_text(self.path, "\r\n".join(out))
        return event

    def from_now_on(self, uid: str, start: str, end: str) -> dict[str, Any]:
        """Move this time of an event that repeats and every later one. The earlier ones stay: the old series ends, and a new one begins. Its first time."""
        event = next((each for each in self.read_events() if each["uid"] == uid), None)
        if event is None or "repeats" not in event:
            raise CalendarError("this is not one time of an event that repeats")
        base = uid.partition("#")[0]
        entries = [each for each in self.base_events() if each["uid"] == base]
        if len(entries) != 1 or not base.endswith("@sakura.local"):
            raise CalendarError("this series comes from another program. Move all of its times there, or only the next one here")
        old, default_tz = entries[0], self._default_zone()[0]
        zone = old["_zone"]
        was, begin, finish = datetime.fromisoformat(event["start"]).astimezone(zone), parse_datetime(start, zone, "start").astimezone(zone), parse_datetime(end, zone, "end")
        parts = dict(each.split("=", 1) for each in old["repeats"].split(";"))
        days = parts.get("BYDAY", "").split(",") if parts.get("BYDAY") else []
        shift = begin.date() - was.date()
        if "COUNT" in parts or shift.days % 7 and len(days) > 1:
            raise CalendarError("I cannot move all of these to other days at once. Take the event out and make it anew, with its days")
        if days and shift.days % 7:
            parts["BYDAY"] = WEEKDAYS[begin.weekday()]
        stamp = _iso(datetime.now(timezone.utc))
        new = {**{key: old[key] for key in ("summary", "description", "location", "created_at")}, "uid": uuid.uuid4().hex[:12] + "@sakura.local", "start": _iso(begin), "end": _iso(finish),
               "updated_at": stamp, "repeats": ";".join(f"{key}={value}" for key, value in parts.items()), "zone": getattr(zone, "key", None) or self._default_zone()[1]}
        left_out = [datetime.combine(at.date() + shift, begin.time(), tzinfo=zone) for each in old["_skipped"] if (at := datetime.fromisoformat(each).astimezone(zone)) > was]
        out: list[str] = []
        for is_event, lines in _blocks(self.raw_text() or ""):
            if is_event and lines[-1].strip() == "END:VEVENT" and _read_block(lines, default_tz)["uid"] == base:
                if _iso(was) == old["start"]:
                    continue
                stop = _ics_dt(was - timedelta(seconds=1))
                lines = [re.sub(r";UNTIL=[^;]*", "", each.rstrip("\r")) + f";UNTIL={stop}" if each.startswith("RRULE:") else each for each in lines]
            out += lines
        text = _changed("\n".join(out), default_tz, {}, new)
        skips = "".join(f"EXDATE:{_ics_dt(each)}\r\n" for each in left_out)
        at = text.index("END:VEVENT", text.index("UID:" + new["uid"]))
        write_private_text(self.path, text[:at] + skips + text[at:])
        return next(each for each in self.list_events(from_date=begin.date().isoformat()) if each["uid"].startswith(new["uid"] + "#"))

    def edit_event(
        self,
        uid: str,
        *,
        summary: str | None = None,
        start: str | None = None,
        end: str | None = None,
        description: str | None = None,
        location: str | None = None,
        timezone_name: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        event = self._own(uid)
        if "repeats" in event:
            raise CalendarError("this event repeats, and I cannot change those. Change it in the program it comes from")
        tz, tz_name = self.zone(timezone_name)
        updated = dict(event)
        if summary is not None:
            updated["summary"] = _clean_text(summary, "summary", MAX_SUMMARY, required=True)
        if description is not None:
            updated["description"] = _clean_text(description, "description", MAX_DESCRIPTION, multiline=True)
        if location is not None:
            updated["location"] = _clean_text(location, "location", MAX_LOCATION)
        if start is not None:
            updated["start"] = _iso(parse_datetime(start, tz, "start"))
        if end is not None:
            updated["end"] = _iso(parse_datetime(end, tz, "end"))
        if datetime.fromisoformat(updated["end"]) <= datetime.fromisoformat(updated["start"]):
            raise CalendarError("calendar end must be after start")
        if datetime.fromisoformat(updated["end"]) - datetime.fromisoformat(updated["start"]) > timedelta(days=MAX_SPAN_DAYS):
            raise CalendarError(f"calendar event may span at most {MAX_SPAN_DAYS} days")
        updated["updated_at"] = _iso(now or datetime.now(timezone.utc))
        self._write({event["uid"]: updated})
        return self._out_event(updated, tz_name)

    def delete_event(self, uid: str) -> dict[str, Any]:
        event = self._own(uid)
        self._write({event["uid"]: None})
        return {"deleted": event["uid"], "event": event}

    def available(
        self,
        *,
        duration_minutes: int = 60,
        period: str = "this_week",
        from_date: str | None = None,
        to_date: str | None = None,
        timezone_name: str | None = None,
        work_start: str = "09:00",
        work_end: str = "17:00",
        buffer_minutes: int = 15,
        max_results: int = 5,
        include_weekends: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if isinstance(duration_minutes, bool) or not isinstance(duration_minutes, int) or not 5 <= duration_minutes <= 1440:
            raise CalendarError("duration_minutes must be between 5 and 1440")
        if isinstance(buffer_minutes, bool) or not isinstance(buffer_minutes, int) or not 0 <= buffer_minutes <= 240:
            raise CalendarError("buffer_minutes must be between 0 and 240")
        if isinstance(max_results, bool) or not isinstance(max_results, int) or not 1 <= max_results <= 20:
            raise CalendarError("max_results must be between 1 and 20")
        tz, tz_name = self.zone(timezone_name)
        start_clock = _parse_clock(work_start, "work_start")
        end_clock = _parse_clock(work_end, "work_end")
        if start_clock >= end_clock:
            raise CalendarError("work_start must be before work_end")
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        current = current.astimezone(timezone.utc).replace(microsecond=0)
        local_now = current.astimezone(tz)
        today = local_now.date()
        if from_date is not None or to_date is not None:
            if from_date is None:
                from_date = to_date
            if to_date is None:
                to_date = from_date
            start_date = _parse_date(from_date, "from_date")
            end_date = _parse_date(to_date, "to_date")
        else:
            if period not in PERIODS:
                raise CalendarError(f"period must be one of: {', '.join(PERIODS)}")
            monday = today - timedelta(days=today.weekday())
            if period == "today":
                start_date = end_date = today
            elif period == "tomorrow":
                start_date = end_date = today + timedelta(days=1)
            elif period == "this_week":
                start_date, end_date = monday, monday + timedelta(days=6)
            else:
                start_date = monday + timedelta(days=7)
                end_date = start_date + timedelta(days=6)
        if start_date > end_date:
            raise CalendarError("from_date must not be after to_date")
        if (end_date - start_date).days > MAX_SPAN_DAYS:
            raise CalendarError(f"availability window may span at most {MAX_SPAN_DAYS} days")
        events = self.read_events()
        intervals: list[tuple[datetime, datetime]] = []
        for event in events:
            intervals.append(
                (datetime.fromisoformat(event["start"]).astimezone(timezone.utc),
                 datetime.fromisoformat(event["end"]).astimezone(timezone.utc))
            )
        buffer = timedelta(minutes=buffer_minutes)
        needed = timedelta(minutes=duration_minutes)
        slots: list[dict[str, Any]] = []
        day = start_date
        while day <= end_date and len(slots) < max_results:
            if not include_weekends and day.weekday() >= 5:
                day += timedelta(days=1)
                continue
            day_start_local = datetime.combine(day, start_clock, tzinfo=tz)
            day_end_local = datetime.combine(day, end_clock, tzinfo=tz)
            if day == today:
                if local_now >= day_end_local:
                    day += timedelta(days=1)
                    continue
                if local_now > day_start_local:
                    day_start_local = _ceil_5(local_now)
            elif day < today:
                day += timedelta(days=1)
                continue
            if day_start_local >= day_end_local:
                day += timedelta(days=1)
                continue
            day_start = day_start_local.astimezone(timezone.utc)
            day_end = day_end_local.astimezone(timezone.utc)
            busy: list[tuple[datetime, datetime]] = []
            for event_start, event_end in intervals:
                if event_end <= day_start or event_start >= day_end:
                    continue
                blocked_start = max(day_start, event_start - buffer)
                blocked_end = min(day_end, event_end + buffer)
                if blocked_end > blocked_start:
                    busy.append((blocked_start, blocked_end))
            merged = _merge_busy(busy)
            cursor = day_start
            gaps: list[tuple[datetime, datetime]] = []
            for blocked_start, blocked_end in merged:
                if blocked_start > cursor:
                    gaps.append((cursor, blocked_start))
                cursor = max(cursor, blocked_end)
            if cursor < day_end:
                gaps.append((cursor, day_end))
            for gap_start, gap_end in gaps:
                if gap_end - gap_start >= needed:
                    slot_start = gap_start.astimezone(tz)
                    slot_end = (gap_start + needed).astimezone(tz)
                    slots.append(
                        {
                            "date": day.isoformat(),
                            "start": slot_start.isoformat(timespec="seconds"),
                            "end": slot_end.isoformat(timespec="seconds"),
                            "start_utc": _iso(gap_start),
                            "end_utc": _iso(gap_start + needed),
                            "duration_minutes": duration_minutes,
                            "free_until": gap_end.astimezone(tz).isoformat(timespec="seconds"),
                            "timezone": tz_name,
                        }
                    )
                    if len(slots) >= max_results:
                        break
            day += timedelta(days=1)
        return {
            "timezone": tz_name,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "duration_minutes": duration_minutes,
            "work_start": work_start.strip(),
            "work_end": work_end.strip(),
            "buffer_minutes": buffer_minutes,
            "include_weekends": include_weekends,
            "as_of": _iso(current),
            "count": len(slots),
            "slots": slots,
            "events_considered": len(events),
        }


def format_slot(slot: dict[str, Any]) -> str:
    start = datetime.fromisoformat(slot["start"])
    end = datetime.fromisoformat(slot["end"])
    tz = slot.get("timezone") or ""
    until = datetime.fromisoformat(slot["free_until"]) if slot.get("free_until") else end
    return f"{start.strftime('%a %Y-%m-%d %H:%M')}–{end.strftime('%H:%M')} ({tz})" + (f", free until {until.strftime('%H:%M')}" if until > end else "")


def _day_said(when: datetime) -> str:
    return f"{when:%A %-d %B}{'' if when.year == datetime.now().year else f' {when.year}'}, {when:%H:%M}"


def format_event(event: dict[str, Any]) -> list[str]:
    start = datetime.fromisoformat(event.get("start_local") or event["start"])
    end = datetime.fromisoformat(event.get("end_local") or event["end"])
    title = event.get("summary") or "(untitled)"
    lines = [
        f"{title} — {start.strftime('%a %Y-%m-%d %H:%M')}–{end.strftime('%H:%M')} "
        f"({event.get('timezone', 'UTC')}) [{event['uid']}]"
    ]
    if event.get("location"):
        lines.append(f"  where: {event['location']}")
    if event.get("description"):
        lines.append("  notes: " + event["description"].replace("\n", "\n         "))
    return lines


def _store(ctx: CapabilityContext) -> CalendarStore:
    store = getattr(ctx, "calendar", None)
    if store is None:
        raise CapabilityError("calendar store is not available in this context")
    return store


def _available_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "duration_minutes": args["duration_minutes"],
        "period": args["period"],
        "from_date": args.get("from_date"),
        "to_date": args.get("to_date"),
        "work_hours": f"{args['work_start']}-{args['work_end']}",
        "buffer_minutes": args["buffer_minutes"],
        "effect": "read the local calendar and find free slots inside working hours",
    }


def _available_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    store = _store(ctx)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    try:
        output = store.available(
            duration_minutes=args["duration_minutes"],
            period=args["period"],
            from_date=args.get("from_date"),
            to_date=args.get("to_date"),
            timezone_name=args.get("timezone"),
            work_start=args["work_start"],
            work_end=args["work_end"],
            buffer_minutes=args["buffer_minutes"],
            max_results=args["max_results"],
            include_weekends=bool(args["include_weekends"]),
            now=now,
        )
    except CalendarError as exc:
        raise CapabilityError(str(exc)) from exc
    output["calendar_sha256"] = store.calendar_hash()
    return output


def _available_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    store = _store(ctx)
    try:
        now = datetime.fromisoformat(output["as_of"])
        expected = store.available(
            duration_minutes=args["duration_minutes"],
            period=args["period"],
            from_date=args.get("from_date"),
            to_date=args.get("to_date"),
            timezone_name=args.get("timezone"),
            work_start=args["work_start"],
            work_end=args["work_end"],
            buffer_minutes=args["buffer_minutes"],
            max_results=args["max_results"],
            include_weekends=bool(args["include_weekends"]),
            now=now,
        )
        expected["calendar_sha256"] = store.calendar_hash()
    except Exception as exc:
        return VerificationResult(False, f"could not check availability: {exc}", {})
    if expected != output:
        return VerificationResult(False, "calendar or availability result changed during the check", {})
    return VerificationResult(True, f"{many(output.get('count', 0), 'free slot')} checked against the calendar", {"count": output.get("count", 0)})


def availability_lines(output: dict[str, Any]) -> list[str]:
    slots = output.get("slots") or []
    if not slots:
        return [
            f"No free {output.get('duration_minutes')}-minute slot found between "
            f"{output.get('start_date')} and {output.get('end_date')} "
            f"(work {output.get('work_start')}-{output.get('work_end')}, "
            f"buffer {output.get('buffer_minutes')} min, {output.get('timezone')})."
        ]
    lines = [
        f"Free {output['duration_minutes']}-minute slots "
        f"({output['work_start']}-{output['work_end']}, buffer {output['buffer_minutes']} min):"
    ]
    lines.extend(format_slot(slot) for slot in slots)
    return lines


def _available_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return availability_lines(output)


def _binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    store = getattr(ctx, "calendar", None)
    if store is None:
        return "unavailable"
    return f"{store.path}:{store.calendar_hash()}"


def _in_words(value: str, zone: Any = None, day: str = "") -> str:
    """"friday 7pm" as a date and time, so that a weekday is worked out here and not by a model. "20:00" alone is on the day of the start."""
    from .jobs import JobError, parse_when

    text = value.strip()
    if re.match(r"\d{4}-\d{2}-\d{2}", text):
        return text
    if day and re.fullmatch(r"\d{1,2}:\d{2}", text):
        return f"{day}T{text.zfill(5)}"
    try:
        return datetime.fromisoformat(parse_when(text, datetime.now(zone) if zone else None)).astimezone(zone).strftime("%Y-%m-%dT%H:%M")
    except (JobError, ValueError):
        return text  # what is wrong with it is said later


def _add_words(args: dict[str, Any]) -> dict[str, Any]:
    try:
        zone = _zone(args["timezone"])[0] if args.get("timezone") else None
    except CalendarError:
        return {"end": args["start"], **args}  # refused later, with the reason
    start = _in_words(args["start"], zone)
    if args.get("repeats"):
        try:
            days, first = repeat_rule(args["repeats"])[1], datetime.fromisoformat(start)
            while days and first.weekday() not in days:  # "every Thursday" begins on a Thursday
                first += timedelta(days=1)
            if first.strftime("%Y-%m-%d") != start[:10]:
                old, start = start, first.strftime("%Y-%m-%d") + start[10:]
                if str(args.get("end", "")).startswith(old[:10]):
                    args = {**args, "end": start[:10] + args["end"][10:]}
        except (CalendarError, ValueError):
            pass  # refused later, with the reason
    if args.get("end"):
        return {**args, "start": start, "end": _in_words(args["end"], zone, start[:10])}
    try:
        return {**args, "start": start, "end": (datetime.fromisoformat(start) + timedelta(hours=1)).isoformat(timespec="minutes")}
    except ValueError:
        return {**args, "end": start}


def _when(start: datetime, end: datetime | None = None) -> str:
    """`Friday 1 January 2027, 10:00 to 11:00`: whoever says yes should not have to decipher it. The exact times stand beside it."""
    said = f"{start:%A} {start.day} {start:%B %Y}, {start:%H:%M}"
    if end is None:
        return said
    return f"{said} to {end:%H:%M}" if end.date() == start.date() else f"{said} to {_when(end)}"


def _add_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    store = _store(ctx)
    try:
        tz, tz_name = store.zone(args.get("timezone"))
        start = parse_datetime(args["start"], tz, "start")
        end = parse_datetime(args["end"], tz, "end")
        if end <= start:
            raise CalendarError("calendar end must be after start")
        if args.get("repeats"):
            repeat_rule(args["repeats"])
        if ctx.actor == "model":  # it takes a stray yes for a second one
            same = [each for each in store.read_events() if each["summary"].casefold() == args["summary"].strip().casefold() and (datetime.fromisoformat(each["start"]), datetime.fromisoformat(each["end"])) == (start, end)]
            if same:
                raise CalendarError(f"{same[0]['summary']!r} is in the calendar already at just this time. Nothing needs to be added. To change its length, place or title: calendar.move")
    except CalendarError as exc:
        raise CapabilityError(str(exc)) from exc
    often = f" every {args['repeats']}, first" if args.get("repeats") else ""
    over = ". That day is over already" if not often and end.astimezone(tz).date() < datetime.now(tz).date() else ""
    return {
        "mutates": True,
        "effect": f"add calendar event {args['summary']!r}{often}: {_when(start.astimezone(tz), end.astimezone(tz))}{f' ({tz_name})' if args.get('timezone') else ''}{over}",
        "summary": args["summary"],
        "start": start.astimezone(tz).isoformat(timespec="minutes"),
        "end": end.astimezone(tz).isoformat(timespec="minutes"),
        "timezone": tz_name,
        "description": args.get("description", ""),
        "location": args.get("location", ""),
        "invitations": "none (no ATTENDEE/ORGANIZER, no network)",
    }


def _add_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    store = _store(ctx)
    previous = store.as_it_is()
    try:
        event = store.add_event(
            args["summary"],
            args["start"],
            args["end"],
            description=args.get("description", ""),
            location=args.get("location", ""),
            timezone_name=args.get("timezone"),
            repeats=args.get("repeats", ""),
        )
    except CalendarError as exc:
        raise CapabilityError(str(exc)) from exc
    return {
        "event": event,
        "calendar_path": str(store.path),
        "_undo": [{"kind": "file_restore", "path": str(store.path), "content": previous}],
        "_undo_summary": f"add calendar event {event['summary']!r} ({event['uid']})",
    }


def _add_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    store = _store(ctx)
    event = output.get("event") if isinstance(output, dict) else None
    if not isinstance(event, dict) or not event.get("uid"):
        return VerificationResult(False, "calendar event output missing", {})
    try:
        fresh = store.get_event(event["uid"], timezone=args.get("timezone"))
    except CalendarError as exc:
        return VerificationResult(False, str(exc), {})
    if fresh != event:
        return VerificationResult(False, "calendar event does not match what was saved", {})
    return VerificationResult(True, f"calendar event {fresh['uid']} saved in {store.path}", {"uid": fresh["uid"]})


def _edit_changes(args: dict[str, Any]) -> dict[str, Any]:
    changes = {}
    for field in ("summary", "description", "location", "start", "end"):
        if field in args and args[field] is not None:
            changes[field] = args[field]
    if args.get("timezone"):
        changes["timezone_name"] = args["timezone"]
    return changes


def _edit_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    store = _store(ctx)
    changes = _edit_changes(args)
    if not any(key in changes for key in ("summary", "description", "location", "start", "end")):
        raise CapabilityError("no changes given for the calendar event")
    try:
        before = store.get_event(args["uid"], timezone=args.get("timezone"))
    except CalendarError as exc:
        raise CapabilityError(str(exc)) from exc
    return {
        "mutates": True,
        "effect": f"change calendar event {before['summary']!r} of {_when(datetime.fromisoformat(before['start']))}",
        "before": before,
        "changes": {key: value for key, value in changes.items() if key != "timezone_name"},
        "timezone": args.get("timezone") or before.get("timezone"),
        "invitations": "none (no ATTENDEE/ORGANIZER, no network)",
    }


def _edit_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    store = _store(ctx)
    changes = _edit_changes(args)
    if not any(key in changes for key in ("summary", "description", "location", "start", "end")):
        raise CapabilityError("no changes given for the calendar event")
    previous = store.as_it_is()
    try:
        event = store.edit_event(args["uid"], **changes)
    except CalendarError as exc:
        raise CapabilityError(str(exc)) from exc
    return {
        "event": event,
        "calendar_path": str(store.path),
        "_undo": [{"kind": "file_restore", "path": str(store.path), "content": previous}],
        "_undo_summary": f"edit calendar event {event['summary']!r} ({event['uid']})",
    }


def _edit_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    store = _store(ctx)
    event = output.get("event") if isinstance(output, dict) else None
    if not isinstance(event, dict) or not event.get("uid"):
        return VerificationResult(False, "calendar event output missing", {})
    try:
        fresh = store.get_event(event["uid"], timezone=args.get("timezone"))
    except CalendarError as exc:
        return VerificationResult(False, str(exc), {})
    if fresh != event:
        return VerificationResult(False, "edited calendar event does not match the file", {})
    return VerificationResult(True, f"calendar event {fresh['uid']} updated and checked", {"uid": fresh["uid"]})


def _delete_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    store = _store(ctx)
    try:
        event = store.get_event(args["uid"], timezone=args.get("timezone"))
    except CalendarError as exc:
        raise CapabilityError(str(exc)) from exc
    return {
        "mutates": True,
        "effect": f"delete calendar event {event['summary']!r} of {_when(datetime.fromisoformat(event['start']))}",
        "event": event,
        "invitations": "none (no ATTENDEE/ORGANIZER, no network)",
    }


def _delete_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    store = _store(ctx)
    previous = store.as_it_is()
    try:
        removed = store.delete_event(args["uid"])
    except CalendarError as exc:
        raise CapabilityError(str(exc)) from exc
    return {
        "deleted": removed["deleted"],
        "event": removed["event"],
        "calendar_path": str(store.path),
        "_undo": [{"kind": "file_restore", "path": str(store.path), "content": previous}],
        "_undo_summary": f"delete calendar event {removed['event']['summary']!r} ({removed['deleted']})",
    }


def _delete_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    store = _store(ctx)
    uid = output.get("deleted") if isinstance(output, dict) else None
    if not uid:
        return VerificationResult(False, "deleted calendar UID missing", {})
    try:
        store.get_event(uid)
    except CalendarError:
        return VerificationResult(True, f"calendar event {uid} is gone", {"uid": uid})
    return VerificationResult(False, f"calendar event {uid} is still there", {})


def calendar_capabilities() -> list[Capability]:
    date_spec = ArgSpec("str", "date as YYYY-MM-DD", pattern=r"\d{4}-\d{2}-\d{2}", max_length=10)
    clock_spec = ArgSpec("str", "time as HH:MM", pattern=r"\d{2}:\d{2}", max_length=5)
    tz_spec = ArgSpec("str", "IANA time zone such as Asia/Kathmandu", max_length=64)
    common = dict(
        risk=frozenset({"modify"}),
        permission="local calendar write (approval required for a model)",
        idempotency="each approved call changes the local ICS file once; edit/delete use UID",
        rollback="undo.last restores the previous calendar file",
        on_shelf=True,
        timeout_s=15.0,
        binding_fn=_binding,
        phrases=("calendar", "calendar event", "appointment"),
    )
    return [
        Capability(
            id="calendar.available",
            description="Find free slots in the local calendar inside working hours, respecting events and a buffer. One slot for each free stretch; free_until says how long it goes on.",
            args={
                "duration_minutes": ArgSpec("int", "meeting length in minutes", default=60, min_value=5, max_value=1440),
                "period": ArgSpec("str", "date window", default="this_week", choices=PERIODS),
                "from_date": date_spec,
                "to_date": date_spec,
                "timezone": tz_spec,
                "work_start": ArgSpec("str", "working day start HH:MM", default="09:00", pattern=r"\d{2}:\d{2}", max_length=5),
                "work_end": ArgSpec("str", "working day end HH:MM", default="17:00", pattern=r"\d{2}:\d{2}", max_length=5),
                "buffer_minutes": ArgSpec("int", "minutes kept free around events", default=15, min_value=0, max_value=240),
                "max_results": ArgSpec("int", "maximum slots to return", default=5, min_value=1, max_value=20),
                "include_weekends": ArgSpec("bool", "also search Saturday and Sunday", default=False),
            },
            risk=frozenset({"read"}),
            permission="read-only local calendar availability",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_available_preview,
            run_fn=_available_run,
            verify_fn=_available_verify,
            timeout_s=15.0,
            examples=(
                ("when am I free for 90 minutes this week", {"duration_minutes": 90, "period": "this_week"}),
                ("when am I free for 90 minutes next week", {"duration_minutes": 90, "period": "next_week"}),
                ("when am I free for 90 minutes tomorrow", {"duration_minutes": 90, "period": "tomorrow"}),
                ("when am I free for 30 minutes tomorrow", {"duration_minutes": 30, "period": "tomorrow"}),
                ("find me 90 minutes next week", {"duration_minutes": 90, "period": "next_week"}),
                ("when am I free for 60 minutes", {"duration_minutes": 60, "period": "this_week"}),
                ("am I free for 45 minutes tomorrow", {"duration_minutes": 45, "period": "tomorrow"}),
            ),
            on_shelf=True,
            phrases=("calendar", "free time", "availability"),
            answer_fn=_available_answer,
        ),
        Capability(
            id="calendar.add_event",
            description="Add a local ICS calendar event (no invitations, preview and undo).",
            args={
                "summary": ArgSpec("str", "event title", required=True, max_length=MAX_SUMMARY, pattern=r".*\S.*"),
                "start": ArgSpec("str", "in the user's words, such as friday 19:00 or tomorrow 9am, or ISO", required=True, max_length=64),
                "end": ArgSpec("str", "the same way, or only the time, such as 20:00; else an hour later", max_length=64),
                "description": ArgSpec("text", "optional notes", max_length=MAX_DESCRIPTION),
                "location": ArgSpec("str", "optional place", max_length=MAX_LOCATION),
                "timezone": tz_spec,
                "repeats": ArgSpec("str", "only when it comes again and again: day, weekday, week, 2 weeks, month, year, or its weekdays such as monday,thursday", max_length=80),
            },
            normalize_fn=_add_words,
            answer_fn=lambda ctx, args, output: f"{output['event']['summary']} is in the calendar{' every ' + args['repeats'] + ', first' if args.get('repeats') else ''}: {_day_said(datetime.fromisoformat(output['event']['start_local']))} to {datetime.fromisoformat(output['event']['end_local']):%H:%M}.",
            preview_fn=_add_preview,
            run_fn=_add_run,
            verify_fn=_add_verify,
            **common,
        ),
        Capability(
            id="calendar.edit_event",
            description="Edit a local ICS calendar event by UID (preview and undo).",
            args={
                "uid": ArgSpec("str", "event UID or unique prefix", required=True, max_length=200, pattern=r".*\S.*"),
                "summary": ArgSpec("str", "new event title", max_length=MAX_SUMMARY, pattern=r".*\S.*"),
                "start": ArgSpec("str", "new start date-time", max_length=64),
                "end": ArgSpec("str", "new end date-time", max_length=64),
                "description": ArgSpec("text", "new notes (empty clears)", max_length=MAX_DESCRIPTION),
                "location": ArgSpec("str", "new place (empty clears)", max_length=MAX_LOCATION),
                "timezone": tz_spec,
            },
            preview_fn=_edit_preview,
            run_fn=_edit_run,
            verify_fn=_edit_verify,
            **common,
        ),
        Capability(
            id="calendar.delete_event",
            description="Delete a local ICS calendar event by UID (preview and undo).",
            args={"uid": ArgSpec("str", "event UID or unique prefix", required=True, max_length=200, pattern=r".*\S.*")},
            preview_fn=_delete_preview,
            run_fn=_delete_run,
            verify_fn=_delete_verify,
            **common,
        ),
    ]
