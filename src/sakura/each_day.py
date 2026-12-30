"""Something that is looked up and shown every day at a time: "every morning at eight tell me the weather and my appointments".

It is a rule in the owner's own file, as `sakura every` writes it. A rule may only read, and it runs without a model."""

import re
from typing import Any

from . import feeds
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .privacy import write_private_text
from .hints import _days, _toml, every, keep_rules
from .records import RecordError
from .rules import load_rules
from .verify import VerificationResult

# What people call it, what it is called back, and the tool that looks it up.
KNOWN: tuple[tuple[str, str, str, dict[str, Any]], ...] = (
    (r"(?:the )?(?:weather|forecast|weather forecast)", "the weather", "nepal.weather", {}),
    (r"(?:my |the |today's |our )*(?:appointments?|calendar|agenda|meetings?|schedule|plans?|events?|day)(?: (?:for|of) (?:the day|today))?|what(?:'s| is) on(?: today| my calendar(?: today)?)?|what (?:i have|do i have|i've got)(?: on| planned)?(?: today)?", "your day", "brief.ahead", {"days": 1}),
    (r"(?:my |the |open )*(?:tasks?|to[ -]?dos?|to[ -]?do list|task list)", "your tasks", "todo.next", {}),
    (r"(?:my |the )*(?:bills?|due bills?|deadlines?)|what(?:'s| is) due(?: today| this week)?", "what is due", "records.due", {"days": 7}),
    (r"(?:the )?(?:latest )?(?:news|headlines)", "the news", "nepal.news", {}),
    (r"(?:my |the |any )*(?:new |unread )?(?:e-?mails?|mails?|messages)", "your unread mail", "mail.unread", {}),
    (r"(?:what|how much)(?: money)? i(?:'ve| have)? spent(?: (?:this|in the last) week)?|my (?:spending|expenses)(?: (?:of|for|this) (?:the )?week)?", "what you spent", "spending.summary", {"days": 7}),
    (r"(?:what|how much)(?: money)? i(?:'ve| have)? spent(?: (?:this|in the last) month)|my (?:spending|expenses)(?: (?:of|for|this) (?:the )?month)", "what you spent in thirty days", "spending.summary", {"days": 30}),
    (r"(?:the )?(?:dollar|exchange|currency) rates?", "the exchange rates", "money.rates", {}),
)
FEEDS_SAID = {"the weather": "weather", "the news": "news"}
LISTED = re.compile(r"(?:my |the |our )?(?P<name>[\w' -]{2,30}?) list")


def known(want: str) -> tuple[str, str, dict[str, Any]] | None:
    plain = " ".join(want.lower().replace("’", "'").split()).strip(" .,!?")
    for says, name, tool, args in KNOWN:
        if re.fullmatch(says, plain):
            return name, tool, dict(args)
    if match := LISTED.fullmatch(plain):
        return f"your {match['name']} list", "todo.board", {"name": match["name"]}
    return None


def _wanted(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[dict[str, Any], list[str], str]:
    found = []
    for each in args["wants"]:
        if (one := known(each)) is None or not ctx.app.registry.has(one[1]):
            raise CapabilityError(f"{each!r} cannot be looked up by itself. These can: the weather, my day, my tasks, what is due, the news, unread mail, exchange rates, a list by its name. To be reminded of something, use reminder.set with every")
        found.append(one)
    try:
        made = every(ctx.app, args["days"], args["at"], found)
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc
    names = [each[0] for each in found]
    off = [each[0] for each in found if (feed := feeds.FEED_OF.get(each[1])) and not feeds.is_on(ctx.app.db, feed)]
    note = f" But the feed for {' and '.join(off)} is off, so nothing comes of that yet. To switch it on, say: turn on the {FEEDS_SAID.get(off[0], 'rates')} feed." if off else ""
    return made, names, note


def _told(names: list[str]) -> str:
    return f"{', '.join(names[:-1])} and {names[-1]}" if names[1:] else names[0]


def _when(days: list[str], at: str) -> str:
    full = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}
    return f"every {'day' if len(days) == 7 else 'weekday' if days == ['mon', 'tue', 'wed', 'thu', 'fri'] else _told([full[each] for each in days])} at {at}"


def _effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    made, names, note = _wanted(ctx, args)
    return {"mutates": True, "effect": f"show you {_when(made['days'], made['at'])}: {_told(names)}.{note}"}


def _before(ctx: CapabilityContext) -> tuple[str, str | None]:
    path = ctx.app.paths.rules_path.resolve()
    return str(path), path.read_text(encoding="utf-8") if path.exists() else None


def _keep(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    made, names, note = _wanted(ctx, args)
    path, before = _before(ctx)
    try:
        keep_rules(ctx.app, made["text"])
    except RecordError as exc:
        raise CapabilityError(str(exc)) from exc
    ctx.app.rules = load_rules(ctx.app.paths.rules_path)
    return {"rules": [each["name"] for each in made["rules"]], "names": names, "when": _when(made["days"], made["at"]), "note": note.strip(),
            "_undo": [{"kind": "file_restore", "path": path, "content": before}], "_undo_summary": f"show {_told(names)} {_when(made['days'], made['at'])}"}


def _mine(ctx: CapabilityContext) -> dict[str, tuple[str, str]]:
    """The rules that look something up at a time, by their name: what they show, and when."""
    out = {}
    for name, rule in load_rules(ctx.app.paths.rules_path).rules.items():
        if rule.when == "time" and rule.do == "run":
            called = next((each[1] for each in KNOWN if each[2] == rule.run), f"your {rule.args.get('name')} list" if rule.run == "todo.board" and rule.args else rule.run)
            out[name] = called, _when(_days(" ".join(rule.set.get("days") or ["day"])), str(rule.set.get("at")))
    return out


def _which(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, tuple[str, str]]:
    there = _mine(ctx)
    if not there:
        raise CapabilityError("nothing is shown by itself every day")
    what = " ".join(str(args.get("what") or "").lower().split())
    if what in ("", "everything", "all", "all of it"):
        return there
    one = known(what)
    fits = {name: each for name, each in there.items() if one and each[0] == one[0] or name == what}
    if not fits:
        raise CapabilityError(f"that is not shown by itself. This is: {'; '.join(f'{called} {when}' for called, when in there.values())}")
    return fits


def _drop(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    fits = _which(ctx, args)
    path, before = _before(ctx)
    text = before or ""
    for name in fits:
        head = f"[rules.{_toml(name)}]"
        block = re.search(rf"(?m)^(?:{re.escape(head)}|{re.escape(f'[rules.{name}]')})[ \t]*\n(?:(?!\[).*\n?)*", text)
        if block is None:
            raise CapabilityError(f"the rule {name} is written in another way, so I leave your file alone: {path}")
        text = text[: block.start()] + text[block.end():]
    write_private_text(ctx.app.paths.rules_path.resolve(), text)
    ctx.app.rules = load_rules(ctx.app.paths.rules_path)
    if ctx.app.rules.problem:
        write_private_text(ctx.app.paths.rules_path.resolve(), before or "")
        problem, ctx.app.rules = ctx.app.rules.problem, load_rules(ctx.app.paths.rules_path)
        raise CapabilityError(f"the rules would not be right: {problem}")
    names = _told([called for called, _when_ in fits.values()])
    return {"dropped": sorted(fits), "names": names, "_undo": [{"kind": "file_restore", "path": path, "content": before}], "_undo_summary": f"stop showing {names} by itself"}


def _set_up(ctx: Any, args: dict[str, Any], output: dict[str, Any]) -> str:
    heard = "" if ctx is None or ctx.app.config.voice_reminders == "on" else 'It comes on the screen. To hear it too, say: read my reminders out loud.'
    return " ".join(filter(None, (f"I show you {output['when']}: {_told(output['names'])}.", output["note"], heard)))


def _list(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    by_time: dict[str, list[str]] = {}
    for called, when in _mine(ctx).values():
        by_time.setdefault(when, []).append(called)
    return {"items": [{"when": when, "names": names} for when, names in by_time.items()], "aloud": ctx.app.config.voice_reminders == "on"}


def each_day_capabilities() -> list[Capability]:
    shared: dict[str, Any] = {"risk": frozenset({"modify"}), "permission": "change your rules", "idempotency": "not safe to repeat", "timeout_s": 15.0, "on_shelf": True, "rollback": "?undo"}
    return [
        Capability(
            id="time.each_day", description="What is looked up and shown by itself every day, as time.every has set it up, and when.", args={}, risk=frozenset({"read"}), permission="read your rules", idempotency="safe to repeat", rollback="nothing to undo",
            timeout_s=10.0, on_shelf=True, preview_fn=lambda args, ctx: {"mutates": False, "effect": "read what is shown every day"}, run_fn=_list, verify_fn=lambda ctx, args, output: VerificationResult(isinstance(output.get("items"), list), "read"),
            answer_fn=lambda ctx, args, output: [f"{each['when'][0].upper()}{each['when'][1:]}: {_told(each['names'])}." for each in output["items"]] or ["Nothing is shown by itself. To have it, say: every morning at eight tell me my tasks."],
            examples=tuple((f"what do you {does} me {often}", {}) for does in ("show", "tell") for often in ("every morning", "every day", "every evening", "every week")), phrases=("shown every day", "show me every")),
        Capability(
            id="time.every", description="Look something up and show it by itself every day or on some days: \"every morning at eight tell me the weather and my appointments\". Not for a sentence to be reminded of.",
            args={"wants": ArgSpec("list[str]", "what to look up: weather, my day, tasks, what is due, news, mail, exchange rates, or shopping list", required=True, max_items=6),
                  "at": ArgSpec("str", "the time as 08:00", required=True, pattern=r"(?:[01]\d|2[0-3]):[0-5]\d"), "days": ArgSpec("str", "day, weekday, weekend, or names such as mon thu", required=True, max_length=80)},
            preview_fn=_effect, run_fn=_keep, verify_fn=lambda ctx, args, output: VerificationResult(set(output["rules"]) <= set(load_rules(ctx.app.paths.rules_path).rules), "the rules are in the file"),
            answer_fn=_set_up, phrases=("every morning", "every evening", "every day at", "each morning", "daily at"), **shared),
        Capability(
            id="time.not_every", description="Stop something that is shown by itself every day, which time.every has set up.", args={"what": ArgSpec("str", "which, such as weather; else all of it", max_length=100)},
            preview_fn=lambda args, ctx: {"mutates": True, "effect": f"stop showing by itself: {'; '.join(f'{called} {when}' for called, when in _which(ctx, args).values())}"}, run_fn=_drop,
            verify_fn=lambda ctx, args, output: VerificationResult(not set(output["dropped"]) & set(load_rules(ctx.app.paths.rules_path).rules), "the rules are gone from the file"),
            answer_fn=lambda ctx, args, output: f"I no longer show {output['names']} by itself.", phrases=("every morning", "stop telling me", "no longer every day", "stop showing me"), **shared),
    ]
