"""Rules of the owner: when something happens, say it, note it as a task, or look something up.

`rules.toml` is written by the owner only. The jobs worker looks at the rules once a minute. A rule can only read: what changes
or sends something needs an approval, and nobody is there to give one. What fired and what was held back, and why, is kept in a log.
"""

import copy
import fcntl
import os
import re
import shlex
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import declared, feeds
from .contacts import city_today
from .devices import tell_phone
from .declared import DeclarationError
from .feeds import FeedError, _get, _set
from .focus import State, quiet_until
from .jobs import JobError, parse_duration_seconds
from .mail import mail_summary

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
KEEP_LOG, KEEP_KEYS, FLAP = 200, 300, timedelta(minutes=30)
TRY_FEED = timedelta(minutes=30)  # after a feed did not answer
AFTER = timedelta(minutes=15)  # how long an event that ended counts as just ended

TEMPLATE = """\
# Rules for Sakura, looked at once a minute. A mistake here switches all of them off; `sakura rules` says where it is.
# `sakura rules check` shows what each would do now, and does nothing.

[sleep]                      # nothing pops up, except your own reminders and rules with through = true
from = "22:30"
until = "07:00"

[rules.morning]
when = "time"
at = "07:30"
days = ["sun", "mon", "tue", "wed", "thu", "fri"]
do = "run"                   # looks something up and shows the answer; only what reads
run = "brief.dash"

[rules.meeting]
when = "event"               # an event in the calendar begins; "ended" is the same for its end
before = 10                  # minutes
say = "{what} in {minutes} minutes. Notes: sakura records add note"

[rules.boss]
when = "mail"                # new mail
from = "boss@example.org"    # a part of the name or address
do = "todo"
say = "Answer {what}"
# vip = true instead of from: anybody you marked with sakura contacts edit NAME --vip
# With do = "notify" a rule can also have phone = true: sakura phone

[rules.pause]
when = "desk"                # minutes since the screen was last locked
over = 50
again = "50m"
say = "Stand up, drink something and look out of the window. {minutes} minutes"

[rules.coffee]
when = "time"
at = "14:30"
say = "The last coffee of the day, for a bedtime at 22:30"

[rules.forgotten]
when = "timer"               # a focus timer without an end
over = 120
again = "1h"

[rules.friday]
when = "protected"           # an event was put into hours you keep free
from = "13:00"
until = "17:00"
days = ["fri"]

[rules.disk]
when = "disk"                # also: battery, unit, network, air, rate, due, file
over = 85
again = "1d"                 # say it again while it stays like this
"""


@dataclass(frozen=True)
class Rule:
    name: str
    when: str
    set: dict[str, Any]
    do: str = "notify"
    say: str = ""
    run: str = ""
    args: dict[str, Any] | None = None
    again: int | None = None  # seconds
    through: bool = False
    phone: bool = False


@dataclass
class RuleConfig:
    path: Path
    rules: dict[str, Rule]
    sleep: tuple[str, str] | None = None
    problem: str | None = None


# what each condition can be told, and which of it is needed
CONDITIONS: dict[str, tuple[set[str], set[str]]] = {
    "time": ({"at", "days"}, {"at"}),
    "event": ({"before", "words"}, set()),
    "ended": ({"words"}, set()),
    "mail": ({"from", "words", "needs-you", "vip"}, set()),
    "due": ({"days", "kind"}, set()),
    "file": ({"folder"}, set()),
    "disk": ({"over"}, {"over"}),
    "battery": ({"over", "under"}, set()),
    "unit": (set(), set()),
    "network": ({"name"}, set()),
    "air": ({"over"}, {"over"}),
    "rate": ({"currency", "over", "under"}, {"currency"}),
    "desk": ({"over"}, {"over"}),
    "timer": ({"over"}, {"over"}),
    "protected": ({"from", "until", "days"}, {"from", "until"}),
}
HAPPENS = {"time", "event", "ended", "mail", "file"}  # once each; the others are states, which can last and come back


def load_rules(path: Path) -> RuleConfig:
    try:
        data = declared.read(path)
        if data is None:
            return RuleConfig(path, {})
        declared.only_keys(data, {"rules", "sleep"}, "the file")
        sleep = None
        if "sleep" in data:
            table = declared.table(data["sleep"], "sleep")
            declared.only_keys(table, {"from", "until"}, "sleep")
            sleep = (_clock(table.get("from"), "sleep: from"), _clock(table.get("until"), "sleep: until"))
        return RuleConfig(path, {name: _parse(name, value) for name, value in declared.table(data.get("rules", {}), "rules").items()}, sleep)
    except DeclarationError as exc:
        return RuleConfig(path, {}, problem=str(exc))


def _clock(value: Any, where: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise DeclarationError(f'{where} must be a time such as "07:30"')
    return value


def _parse(name: str, value: Any) -> Rule:
    where = f"rule {name!r}"
    if not declared.NAME.fullmatch(name):
        raise DeclarationError(f"{where}: {declared.NAME_RULE}")
    table = declared.table(value, where)
    when = table.get("when")
    if not isinstance(when, str) or when not in CONDITIONS:
        raise DeclarationError(f"{where}: when must be one of: {', '.join(CONDITIONS)}")
    known, needed = CONDITIONS[when]
    declared.only_keys(table, known | {"when", "do", "say", "run", "args", "again", "through", "phone"}, where)
    if missing := sorted(needed - set(table)):
        raise DeclarationError(f"{where} needs: {', '.join(missing)}")
    told = {key: table[key] for key in known if key in table}
    for key, each in told.items():
        if key == "at" or (when == "protected" and key in ("from", "until")):
            _clock(each, f"{where}: {key}")
        elif key == "days" and when in ("time", "protected"):
            if not isinstance(each, list) or not each or not all(day in DAYS for day in each):
                raise DeclarationError(f"{where}: days must be a list of {', '.join(DAYS)}")
        elif key in ("over", "under", "before", "days"):
            declared.seconds(each, 0, 100_000, f"{where}: {key}")
        elif key in ("needs-you", "vip"):
            if not isinstance(each, bool):
                raise DeclarationError(f"{where}: {key} must be true or false")
        elif not isinstance(each, str) or not each.strip() or declared.CONTROL.search(each):
            raise DeclarationError(f"{where}: {key} must be one line of text")
    if when in ("battery", "rate") and not {"over", "under"} & set(told):
        raise DeclarationError(f"{where} needs over or under")
    if when == "protected" and told["from"] >= told["until"]:
        raise DeclarationError(f"{where}: from must be before until")
    do = table.get("do", "run" if "run" in table else "notify")
    if do not in ("notify", "todo", "run"):
        raise DeclarationError(f"{where}: do must be notify, todo or run")
    if (do == "run") != ("run" in table):
        raise DeclarationError(f"{where}: do = \"run\" goes together with run = \"a tool\"")
    say, run = table.get("say", ""), table.get("run", "")
    if not all(isinstance(each, str) and not declared.CONTROL.search(each) for each in (say, run)) or len(say) > 300:
        raise DeclarationError(f"{where}: say and run must be one line of text")
    if not all(isinstance(table.get(key, False), bool) for key in ("through", "phone")):
        raise DeclarationError(f"{where}: through and phone must be true or false")
    try:
        again = parse_duration_seconds(table["again"]) if "again" in table else None
    except JobError as exc:
        raise DeclarationError(f"{where}: again: {exc}") from exc
    if again is not None and (when in HAPPENS or again < 300):
        raise DeclarationError(f"{where}: again is for what lasts, such as disk or due, and is at least 5m")
    return Rule(name, when, told, do, say, run, declared.table(table.get("args", {}), f"{where}: args"), again, table.get("through", False), table.get("phone", False))


def sleeps_until(config: RuleConfig, now: datetime) -> datetime | None:
    """The end of the sleep hours, when they are on."""
    if not config.sleep or config.sleep[0] == config.sleep[1]:
        return None
    local, (first, last) = now.astimezone(), config.sleep
    clock = local.strftime("%H:%M")
    if not (first <= clock < last if first < last else clock >= first or clock < last):
        return None
    end = local.replace(hour=int(last[:2]), minute=int(last[3:]), second=0, microsecond=0)
    return end if end > local else end + timedelta(days=1)


# ---------------------------------------------------------------------------
# what is the case now: (key, what, more words for `say`)

Found = tuple[str, str, dict[str, Any]]


def _said(needle: Any, *texts: Any) -> bool:
    """Whether one of the words is in the texts. Without words everything fits."""
    words, text = [each.strip() for each in str(needle or "").lower().split(",") if each.strip()], " ".join(str(each) for each in texts).lower()
    return not words or any(re.search(rf"(?<!\w){re.escape(each)}(?!\w)", text) for each in words)


def _within(value: float, told: dict[str, Any]) -> bool:
    return ("over" in told and value > told["over"]) or ("under" in told and value < told["under"])


def _time(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    local = now.astimezone()
    at = local.replace(hour=int(rule.set["at"][:2]), minute=int(rule.set["at"][3:]), second=0, microsecond=0)
    if local < at or at < since or DAYS[local.weekday()] not in rule.set.get("days", DAYS):
        return []
    return [(at.date().isoformat(), rule.name, {})]


def _event(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    before, out = timedelta(minutes=float(rule.set.get("before", 10))), []
    for each in app.calendar.read_events():
        if not _said(rule.set.get("words"), each.get("summary", "")):
            continue
        start, end = datetime.fromisoformat(each["start"]), datetime.fromisoformat(each["end"])
        if (start - before <= now < start) if rule.when == "event" else (end <= now < end + AFTER and end >= since):
            out.append((f"{each['uid']} {each['start']}", each.get("summary", ""), {"minutes": max(0, round((start - now).total_seconds() / 60))}))
    return out


def _mail(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    newest = app.db.conn.execute("SELECT COALESCE(MAX(id), 0) FROM mail_messages").fetchone()[0]
    last = state.setdefault("mail", newest)
    state["mail"] = max(last, newest)
    out = []
    close = {address.lower() for person in app.contacts.export_data() if person["vip"] for address in person["emails"]} if rule.set.get("vip") else set()
    for each in app.mail.list(limit=200) if newest > last else []:
        row = mail_summary(each, now.astimezone().date())
        if each["id"] > last and each["mailbox"] != "sent" and (not rule.set.get("from") or str(rule.set["from"]).lower() in f"{row['from_name']} {row['from_email']}".lower()) \
                and _said(rule.set.get("words"), row["subject"], each["body"]) and (not rule.set.get("needs-you") or row["category"] == "needs-you") \
                and (not rule.set.get("vip") or str(row["from_email"]).lower() in close):
            out.append((str(each["id"]), f"{row['from']}: {row['subject']}", {"id": each["id"]}))
    return out


def _due(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    today = city_today()
    last, kind = (today + timedelta(days=int(rule.set.get("days", 0)))).isoformat(), rule.set.get("kind")
    out: list[Found] = [(f"record {each['id']} {each['next_due']}", f"{each['title']} ({each['kind']}) is due {each['next_due']}", {"id": each["id"]})
                        for each in app.records.list(today=today) if each["next_due"] and each["next_due"] <= last and kind in (None, each["kind"])]
    if kind in (None, "promise"):
        out += [(f"promise {each['id']} {each['due_date']}", f"you promised: {each['task']}, {each['due_date']}", {"id": each["id"]})
                for each in app.commitments.export_data() if each["status"] == "open" and each["due_date"] and each["due_date"] <= last]
    return out


def _belongs(app: Any, event: dict[str, Any]) -> str:
    """Where a new file seems to belong. It is only said; `sakura file` moves it, and `sakura undo` brings it back."""
    from .filing import suggest

    try:
        path = Path(event["path"])
        if event["kind"] != "new" or not path.is_file() or path.is_symlink() or path.stat().st_size > 20_000_000:
            return ""
        kind = suggest(path, Path.home() / "Documents", datetime.now().astimezone().date())["folder"]
        return f". It looks like {kind}: sakura file {shlex.quote(str(path))}" if kind else ""
    except Exception:  # a file that cannot be read still came
        return ""


def _file(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    app.watchers.scan(rule.set.get("folder"))
    newest = app.db.conn.execute("SELECT COALESCE(MAX(id), 0) FROM watcher_events").fetchone()[0]
    last = state.setdefault("file", newest)
    state["file"] = max(last, newest)
    if newest <= last:
        return []
    return [(str(each["id"]), f"{each['kind']} in {each['folder']}: {each['rel_path']}{_belongs(app, each)}", {"path": each["path"], "id": each["id"]})
            for each in app.watchers.list_events(state="all", limit=200) if each["id"] > last and rule.set.get("folder") in (None, each["folder"])]


def _disk(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    used = shutil.disk_usage(Path.home())
    percent = round(100 * used.used / (used.used + used.free))
    return [("home", f"the disk with your home folder is {percent}% full", {"percent": percent})] if _within(percent, rule.set) else []


def _battery(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    for each in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        try:
            percent, status = int((each / "capacity").read_text()), (each / "status").read_text().strip()
        except (OSError, ValueError):
            continue
        # Low matters while it runs down, full while it charges.
        if ("under" in rule.set and percent < rule.set["under"] and status == "Discharging") or ("over" in rule.set and percent > rule.set["over"] and status != "Discharging"):
            return [(each.name, f"the battery is at {percent}%", {"percent": percent})]
    return []


def _unit(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    from .machine import _failed_units

    return [(each, f"the service {each.removesuffix(' (yours)')} failed", {}) for each in _failed_units(app.executor.context())]


def _network(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    """The names of the networks this computer is on. A rule with a name fires on arriving there, one without on any other network."""
    from .machine import _ask

    said = _ask(app.executor.context(), "nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active") or ""
    names = [row.rsplit(":", 1)[0].replace("\\:", ":") for row in said.splitlines() if row.endswith(("wireless", "ethernet"))]
    return [(each, f"you are on the network {each}", {}) for each in names if rule.set.get("name") in (None, each)]


def _feed(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    """Only a feed that the owner switched on. One that does not answer is left alone for a while."""
    name = "air" if rule.when == "air" else "rates"
    if not feeds.is_on(app.db, name):
        raise FeedError(f"the feed {name} is off: sakura feeds on {name}")
    if not feeds.is_fresh(app.db, name, now):
        if (tried := state.get("tried")) and now - datetime.fromisoformat(tried) < TRY_FEED:
            return []
        state["tried"] = now.isoformat()
    data = feeds.load(app.db, name, now)["data"]
    if name == "air":
        return [("air", f"the air in Kathmandu has an index of {data['index']}", {"index": data["index"]})] if _within(data["index"], rule.set) else []
    code = str(rule.set["currency"]).upper()
    if code not in data["rates"]:
        raise FeedError(f"the bank has no rate for {code}")
    middle = round(sum(data["rates"][code]) / 2, 4)
    return [(code, f"1 {code} is {middle:g} NPR", {"rate": middle})] if _within(middle, rule.set) else []


def _desk(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    """Minutes since the screen was last locked or the computer slept. The desktop does not say when the owner is away without locking it."""
    from .machine import _ask

    ctx, last = app.executor.context(), state.get("seen")
    state["seen"] = now.isoformat()
    session = (_ask(ctx, "loginctl", "show-user", str(os.getuid()), "-p", "Display", "--value") or "").strip()
    locked = not session or (_ask(ctx, "loginctl", "show-session", session, "-p", "LockedHint", "--value") or "").strip() != "no"
    if locked or not last or now - datetime.fromisoformat(last) > timedelta(minutes=5):
        state["sat"] = None if locked else now.isoformat()
        state["keys"] = {}
        return []
    begun = datetime.fromisoformat(state.get("sat") or now.isoformat())
    state["sat"] = begun.isoformat()
    minutes = round((now - begun).total_seconds() / 60)
    # A pause that is held back until later is no use.
    return [("desk", f"you have been at the computer for {minutes} minutes", {"minutes": minutes})] if minutes > rule.set["over"] and not quiet_until(app.db, now) else []


def _timer(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    """A timer without an end that was perhaps forgotten."""
    timer = State(app.db).get("timer")
    if not timer or timer.get("minutes"):
        return []
    minutes = round((now - datetime.fromisoformat(timer["started_at"])).total_seconds() / 60)
    return [(timer["started_at"], f"still on {timer['title']}? The timer has run for {minutes} minutes: sakura focus stop", {"minutes": minutes})] if minutes > rule.set["over"] else []


def _protected(app: Any, rule: Rule, now: datetime, since: datetime, state: dict[str, Any]) -> list[Found]:
    """Events of the next two weeks that lie in hours the owner wants to keep free."""
    out = []
    for each in app.calendar.read_events():
        start, end = datetime.fromisoformat(each["start"]).astimezone(), datetime.fromisoformat(each["end"]).astimezone()
        if end <= now or start > now + timedelta(days=14):
            continue
        for number in range(min((end.date() - start.date()).days, 14) + 1):
            day = start + timedelta(days=number)
            first, last = (day.replace(hour=int(clock[:2]), minute=int(clock[3:]), second=0, microsecond=0) for clock in (rule.set["from"], rule.set["until"]))
            if DAYS[day.weekday()] in rule.set.get("days", DAYS) and start < last and end > first:
                out.append((f"{each['uid']} {each['start']}", f"{each['summary']} on {day:%a %-d %b} is in the hours you keep free", {}))
                break
    return out


LOOK: dict[str, Callable[..., list[Found]]] = {"time": _time, "event": _event, "ended": _event, "mail": _mail, "due": _due, "file": _file, "disk": _disk, "battery": _battery, "unit": _unit,
                                               "network": _network, "air": _feed, "rate": _feed, "desk": _desk, "timer": _timer, "protected": _protected}


# ---------------------------------------------------------------------------
# doing it


def _fill(text: str, words: dict[str, Any]) -> str:
    return re.sub(r"\{(\w+)\}", lambda found: str(words.get(found[1], found[0])), text)


def why_not_run(app: Any, rule: Rule, args: dict[str, Any]) -> str | None:
    """A rule may only read. Asked again each time, for what a tool does can depend on its arguments."""
    from .capabilities import ArgValidationError, CapabilityError

    try:
        capability = app.registry.get(rule.run)
        ready = capability.prepare(args, str(Path.home()))
        ctx = app.executor.context()
        if set(capability.dynamic_risk(ready, ctx)) - {"read"} and rule.run not in feeds.FEED_OF:
            return f"{rule.run} does more than read, and a rule may only read"
        decision = app.executor.policy.evaluate(capability, ready, ctx, actor="user", source="job")
    except (KeyError, CapabilityError, ArgValidationError, ValueError) as exc:
        return str(exc)
    return "; ".join(decision.reasons) or f"{rule.run} needs your approval" if decision.decision == "deny" or decision.requires_approval else None


def _act(app: Any, rule: Rule, found: Found, now: datetime, asleep: bool) -> tuple[str, str]:
    """What was done, and a word on it."""
    words = {"what": found[1], "rule": rule.name, **found[2]}
    say = _fill(rule.say, words) if rule.say else found[1]
    if rule.do == "todo":
        item = app.records.add("task", say[:200])
        return "noted", f"task #{item['id']}"
    title = f"Sakura: {rule.name}"
    if rule.do == "run":
        args = {key: _fill(value, words) if isinstance(value, str) else value for key, value in (rule.args or {}).items()}
        if refused := why_not_run(app, rule, args):
            return "failed", refused
        result = app.executor.execute(rule.run, args, actor="user", source="job")
        if result.status != "succeeded":
            return "failed", result.error or result.status
        told = app.registry.get(rule.run).answer_fn(app.executor.context(), result.args, result.output)
        say = (told if isinstance(told, str) else "\n".join(told)) or say
    shown = app.jobs.announce(title, say, held=asleep and not rule.through, through=rule.through)
    if shown and rule.phone and (problem := tell_phone(app.db, say)):
        return "told", f"not on the phone: {problem}"
    return ("told", "") if shown else ("held", "asleep" if asleep else "quiet")


def look(app: Any, rule: Rule, now: datetime, state: dict[str, Any]) -> tuple[list[Found], list[tuple[Found, str]]]:
    """What to act on, and what is the case but was dealt with. Changes `state`."""
    since = datetime.fromisoformat(state.setdefault("since", now.isoformat()))
    keys: dict[str, str] = state.setdefault("keys", {})
    fresh, known = [], []
    found = LOOK[rule.when](app, rule, now, since, state)
    for each in found:
        last = datetime.fromisoformat(keys[each[0]]) if each[0] in keys else None
        if last is None or (rule.again and now - last >= timedelta(seconds=rule.again)):
            fresh.append(each)
            keys[each[0]] = now.isoformat()
        else:
            known.append((each, last.isoformat()))
    if rule.when not in HAPPENS:  # over: it may come back, but one that wavers around the limit is not told each time
        there = {each[0] for each in found}
        state["keys"] = keys = {key: at for key, at in keys.items() if key in there or now - datetime.fromisoformat(at) < FLAP}
    state["keys"] = dict(sorted(keys.items(), key=lambda pair: pair[1])[-KEEP_KEYS:])
    return fresh, known


def write_log(db: Any, now: datetime, rule: str, what: str, did: str, why: str = "") -> None:
    _set(db, "rules.log", [*_get(db, "rules.log", []), {"at": now.isoformat(timespec="seconds"), "rule": rule, "what": what[:160], "did": did, "why": why[:200]}][-KEEP_LOG:])


def tick(app: Any, now: datetime | None = None) -> int:
    """Once a minute. How many rules did something. A second worker that runs at the same time leaves it to the first."""
    with open(app.paths.db_path.with_name("rules.lock"), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0
        return _tick(app, now)


def _tick(app: Any, now: datetime | None) -> int:
    now = now or datetime.now(timezone.utc)
    config: RuleConfig = app.rules
    asleep, quiet = sleeps_until(config, now) is not None, quiet_until(app.db, now) is not None
    _after_quiet(app, now, asleep or quiet)
    kept, acted = _get(app.db, "rules.state", {}), 0
    before = copy.deepcopy(kept)
    state = {name: kept.get(name, {}) for name in config.rules}
    # The state is kept before anything is done: a rule that breaks off halfway is not repeated every minute.
    todo: list[tuple[Rule, Found]] = []
    for name, rule in config.rules.items():
        try:
            fresh, _known = look(app, rule, now, state[name])
            todo += [(rule, each) for each in fresh]
            state[name].pop("problem", None)
        except Exception as exc:  # one broken rule may not stop the others
            if state[name].get("problem") != str(exc):
                state[name]["problem"] = str(exc)
                write_log(app.db, now, name, "", "failed", str(exc))
    if not config.problem and state != before:
        _set(app.db, "rules.state", state)
    from .steady import on_trial, would

    trying, aloud = on_trial(app, now), []
    for rule, each in todo:
        if trying:
            would(app.db, now, rule.name, rule.do, each[1])
            write_log(app.db, now, rule.name, each[1], "only noted", "trial")
            continue
        try:
            did, why = _act(app, rule, each, now, asleep)
        except Exception as exc:
            did, why = "failed", str(exc)
        write_log(app.db, now, rule.name, each[1], did, why)
        acted += did != "failed"
        if did == "told" and rule.when == "time" and rule.do == "run":
            aloud.append(int(app.db.conn.execute("SELECT max(id) FROM notifications").fetchone()[0]))
    if app.config.voice_reminders == "on":
        app.jobs.read_apart(aloud)
    return acted


def _after_quiet(app: Any, now: datetime, quiet: bool) -> None:
    """When it is no longer quiet, one line says how much waits."""
    since = _get(app.db, "rules.quiet", None)
    if quiet and not since:
        _set(app.db, "rules.quiet", now.isoformat(timespec="seconds"))
    elif since and not quiet:
        _set(app.db, "rules.quiet", None)
        if held := _get(app.db, "rules.held", 0):
            _set(app.db, "rules.held", 0)
            app.jobs.announce("Sakura", f"{held} {'thing' if held == 1 else 'things'} came while it was quiet: sakura jobs notifications")


def check(app: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    """What each rule would do now. Nothing is done, and nothing is kept."""
    now, kept, out = now or datetime.now(timezone.utc), _get(app.db, "rules.state", {}), []
    for name, rule in app.rules.rules.items():
        row: dict[str, Any] = {"rule": name, "when": rule.when, "do": rule.do, "would": [], "already": [], "problem": None}
        try:
            fresh, known = look(app, rule, now, copy.deepcopy(kept.get(name, {})))
            row["would"], row["already"] = [each[1] for each in fresh], [each[0][1] for each in known]
            if rule.do == "run" and not any("{" in str(each) for each in (rule.args or {}).values()):
                row["problem"] = why_not_run(app, rule, dict(rule.args or {}))
        except Exception as exc:
            row["problem"] = str(exc)
        out.append(row)
    return out
