"""What people ask an assistant to write down: a reminder, an expense, something for a list, the end of a subscription.

Each has had a command. As tools of the local model they are shown and approved one by one like every other change.
"""

import json
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import Any, Callable

from .amounts import money
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .captures import CaptureError
from .contacts import ContactError, city_today, normalize_contact_entry
from .devices import DeviceError
from .drafts import DraftError, normalize_draft_entry
from .jobs import JobError, parse_when
from .phonebox import board
from .records import KINDS, RecordError, clean_fields, line, parse_day
from .verify import VerificationResult

FAULTS = (RecordError, CaptureError, JobError, DeviceError, ContactError, DraftError, ValueError)


def _quiet(value: Any) -> Any:
    return {key: each if key in ("capability", "stage", "reasons", "mutates") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value


def _guard(work: Callable[..., Any]) -> Callable[..., Any]:
    def run(*args: Any) -> Any:
        try:
            return work(*args)
        except FAULTS as exc:
            raise CapabilityError(str(exc)) from exc
    return run


def _local(moment: str) -> str:
    return f"{datetime.fromisoformat(moment).astimezone():%A %-d %B, %H:%M}"


def _due(args: dict[str, Any]) -> str:
    due = parse_when(args["when"])
    if datetime.fromisoformat(due) <= datetime.now(timezone.utc):
        raise JobError(f"{_local(due)} is over already")
    return due


def _jobs(ctx: CapabilityContext) -> Any:
    if ctx.app is None:
        raise CapabilityError("reminders are not available here")
    return ctx.app.jobs


def _remind(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    job = _jobs(ctx).submit_reminder(args["message"], due_at=_due(args))
    return {"id": job["id"], "message": job["payload"]["message"], "at": job["due_at"]}


def _reminded(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    job = _jobs(ctx).get(output["id"])
    good = job["kind"] == "reminder" and job["due_at"] == output["at"] and job["payload"]["message"] == args["message"].strip()
    return VerificationResult(good, "the reminder is set" if good else "the reminder is not as it was asked for")


def _expense(args: dict[str, Any]) -> dict[str, Any]:
    try:
        amount = Decimal(args["amount"].replace(",", "").strip())
    except InvalidOperation as exc:
        raise CaptureError("the amount is a number, such as 350") from exc
    if not amount.is_finite() or not 0 < amount < 10**12:
        raise CaptureError("the amount is a number above zero")
    today = city_today()
    day = parse_day(args.get("day") or "today", today)
    if day > today:
        raise CaptureError("that day has not come yet")
    return {"capture_id": None, "amount": format(amount, "f"), "currency": (args.get("currency") or "NPR").upper(), "note": " ".join(args["what"].split()), "spent_on": day.isoformat(), "source": "ask"}


def _spend(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.captures is None:
        raise CapabilityError("expenses are not available here")
    return {"expense": ctx.captures.insert_expense_normalized({**_expense(args), "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})}


def _spent(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = ctx.captures.get_expense(output["expense"]["id"]) == output["expense"]
    return VerificationResult(good, "the expense is stored" if good else "what is stored differs")


def _on_list(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    return board(SimpleNamespace(db=ctx.records.db), args["name"], add=[args["what"]])


def _listed(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = " ".join(args["what"].split()).lower() in [each.lower() for each in board(SimpleNamespace(db=ctx.records.db), args["name"])["open"]]
    return VerificationResult(good, "it is on the list" if good else "it is not on the list")


def _list_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    try:
        name = board(SimpleNamespace(db=ctx.records.db), args["name"])["name"]
    except DeviceError as exc:
        if not str(exc).startswith("there is no list"):
            raise
        name = f"{args['name']}, a new list"
    return {"mutates": True, "effect": f"put {args['what']} on {name}"}


def _change(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    item = ctx.records.find(args["what"])
    try:
        fields = json.loads(args.get("fields") or "{}")
    except ValueError as exc:
        raise RecordError("fields has to be a JSON object") from exc
    if not isinstance(fields, dict):
        raise RecordError("fields has to be a JSON object")
    new = {"title": args.get("title"), "due": parse_day(args["due"], city_today()).isoformat() if args.get("due") else None, "fields": clean_fields(KINDS[item["kind"]], {**item["fields"], **fields}, city_today()) if fields else None}
    new = {key: value for key, value in new.items() if value}
    if not new:
        raise RecordError("say what changes: title, due or fields")
    return item, new


def _change_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    item, new = _change(ctx, args)
    said = [f"due {item['next_due'] or 'never'} -> {new['due']} ({date.fromisoformat(new['due']):%A})"] if "due" in new else []
    said += [f"title {item['title']} -> {new['title']}"] if "title" in new else []
    said += [f"{key} {item['fields'].get(key, 'nothing')} -> {value}" for key, value in new.get("fields", {}).items() if item["fields"].get(key) != value]
    return {"mutates": True, "effect": f"change the {KINDS[item['kind']].id} #{item['id']} {item['title']}: {'; '.join(said) or 'nothing new'}"}


def _changed(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    item, new = _change(ctx, args)
    return {"item": {key: value for key, value in ctx.records.edit(item["id"], **new).items() if key not in ("created_at", "updated_at")}, "new": new}


def _change_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    item, new = ctx.records.get(output["item"]["id"]), output["new"]
    good = item["title"] == new.get("title", item["title"]) and new.get("due") in (None, item["next_due"]) and all(item["fields"].get(key) == value for key, value in new.get("fields", {}).items())
    return VerificationResult(good, "the change is stored" if good else "what is stored differs")


PERSON = {"phone": "phones", "email": "emails", "birthday": "birthday", "org": "org", "role": "role", "notes": "notes", "name": "name"}


def _person(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """A new number or address goes first and the old one stays, unless the owner says it is gone."""
    if ctx.contacts is None:
        raise CapabilityError("contacts are not available here")
    card, column, value = ctx.contacts.resolve(args["who"]), PERSON[args["field"]], " ".join(args["value"].split())
    if column in ("phones", "emails"):
        value = [value, *(each for each in ([] if args.get("replace") else card[column]) if each != value)]
    elif column == "notes" and card["notes"] and not args.get("replace"):
        value = f"{card['notes']}\n{value}"
    normalize_contact_entry({**card, column: value})  # a wrong value is refused before anybody is asked
    return card, {column: value}


def _flat(value: Any) -> str:
    return (", ".join(value) if isinstance(value, list) else str(value or "")) or "nothing"


def _person_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    card, new = _person(ctx, args)
    return {"mutates": True, "effect": "; ".join(f"{card['name']} (contact #{card['id']}), {key}: {_flat(card[key])} -> {_flat(value)}" for key, value in new.items())}


def _person_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    card, new = _person(ctx, args)
    after = ctx.contacts.edit(card["id"], **new)
    return {"id": after["id"], "name": after["name"], "new": {key: after[key] for key in new}}


def _person_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    card = ctx.contacts.get(output["id"])
    good = all(card[key] == value for key, value in output["new"].items())
    return VerificationResult(good, "the contact is changed" if good else "what is stored differs")


def _letter(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if None in (ctx.drafts, ctx.contacts):
        raise CapabilityError("drafts are not available here")
    to = args["to"].strip()
    if "@" not in to:
        card = ctx.contacts.resolve(to)
        if not card["emails"]:
            raise ContactError(f"{card['name']} has no mail address in your contacts")
        to = card["emails"][0]
    entry = {"to": [to], "subject": " ".join(args["subject"].split()), "body": args["body"]}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    normalize_draft_entry({**entry, "state": "draft", "created_at": now, "updated_at": now})  # refused before anybody is asked
    return entry


def _letter_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    entry = _letter(ctx, args)
    return {"mutates": True, "effect": f"put a draft to {entry['to'][0]} into your outbox. Nothing is sent", "subject": entry["subject"], "body": entry["body"]}


def _letter_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    made = ctx.drafts.add(**_letter(ctx, args))
    return {"id": made["id"], "to": made["to"], "subject": made["subject"]}


def _letter_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    kept = ctx.drafts.get(output["id"])
    good = (kept["to"], kept["subject"], kept["state"]) == (output["to"], output["subject"], "draft")
    return VerificationResult(good, "the draft is in the outbox, not sent" if good else "what is stored differs")


def _end_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    item = ctx.records.find(args["what"])
    how = item["fields"].get("cancel")
    warn = {"note": "this only ends it in your records. The company still has to be told" + (f": {how}" if how else "")} if item["kind"] == "subscription" else {}
    return {"mutates": True, "effect": f"close the {KINDS[item['kind']].id} #{item['id']} {item['title']} in your records, so that it is no longer due", **warn}


def _end(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    item = ctx.records.close(ctx.records.find(args["what"])["id"])
    return {"id": item["id"], "title": item["title"], "kind": item["kind"], "cancel": item["fields"].get("cancel", "")}


def _ended(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = bool(ctx.records.get(output["id"])["closed_at"])
    return VerificationResult(good, "it is closed" if good else "it is still open")


def _end_said(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    said = f"{output['title']} is closed in your records."
    return said + (" The company does not know yet" + (f": {output['cancel']}" if output["cancel"] else ", so cancel it there too") + "." if output["kind"] == "subscription" else "")


def doing_capabilities() -> list[Capability]:
    def make(name: str, says: str, args: dict[str, ArgSpec], effect: Any, run: Any, verify: Any, answer: Any, undo: str, phrases: tuple[str, ...]) -> Capability:
        return Capability(id=name, description=says, args=args, risk=frozenset({"modify"}), permission="change what you keep in Sakura", idempotency="not safe to repeat", rollback=undo,
                          preview_fn=_guard(effect), run_fn=_guard(run), verify_fn=verify, answer_fn=answer, timeout_s=10.0, on_shelf=True, model_local_only=True, log_fn=_quiet, phrases=phrases)

    return [
        make("reminder.set", "Remind the owner of something at a time: a message pops up then. For \"remind me to ...\", not the calendar.",
             {"message": ArgSpec("str", "what to be reminded of, in the owner's words", required=True, max_length=500), "when": ArgSpec("str", "tomorrow 9am, at 19:00, +20m or 2026-12-31 18:00", required=True, max_length=40)},
             lambda args, ctx: {"mutates": True, "effect": f"remind you on {_local(_due(args))}: {args['message']}"}, _remind, _reminded,
             lambda ctx, args, output: f"I will remind you on {_local(output['at'])}: {output['message']}", "sakura jobs cancel ID", ("remind me", "reminder", "सम्झाऊ", "सम्झाउनु", "samjhau")),
        make("money.spent", "Write down money that was spent: \"I spent 350 rupees on a taxi\".",
             {"amount": ArgSpec("str", "the number", required=True, max_length=30), "what": ArgSpec("str", "on what", required=True, max_length=200),
              "currency": ArgSpec("str", "three letters, else NPR", pattern=r"[A-Za-z]{3}"), "day": ArgSpec("str", "when it was not today", max_length=30)},
             lambda args, ctx: {"mutates": True, "effect": (lambda each: f"note {money(Decimal(each['amount']), each['currency'])} for {each['note']}, spent on {each['spent_on']}")(_expense(args))}, _spend, _spent,
             lambda ctx, args, output: f"Noted: {money(Decimal(output['expense']['amount']), output['expense']['currency'])} for {output['expense']['note']}.", "sakura capture expenses --drop ID", ("spent", "expense", "i paid for", "bought", "खर्च")),
        make("todo.board_add", "Put something on a shared list, such as Shopping. For things to buy, not a task.",
             {"what": ArgSpec("str", "what to put there", required=True, max_length=300), "name": ArgSpec("str", "which list, such as Shopping", required=True, max_length=60)},
             _list_effect, _on_list, _listed, lambda ctx, args, output: f"{output['name']}: {', '.join(output['open'])}", "tick it: sakura board NAME --done WHAT", ("shopping list", "on my list", "to buy")),
        make("drafts.write", "Write a mail to somebody as a draft for the owner's outbox. It is not sent.",
             {"to": ArgSpec("str", "a contact's name or a mail address", required=True, max_length=300), "subject": ArgSpec("str", "the subject", required=True, max_length=200), "body": ArgSpec("text", "the whole mail", required=True, max_length=20_000)},
             _letter_effect, _letter_run, _letter_kept, lambda ctx, args, output: f"Draft #{output['id']} to {output['to'][0]} waits in the outbox: sakura drafts show {output['id']}", "sakura drafts delete ID", ("write a mail", "write an email", "reply to", "tell them")),
        make("records.edit", "Change a record: move a task or bill to another day, a new title, amount or place.",
             {"what": ArgSpec("str", "its title or number", required=True, max_length=200), "due": ArgSpec("str", "the new day: monday, tomorrow, +3d or 2026-12-31", max_length=30),
              "title": ArgSpec("str", "a new title", max_length=200), "fields": ArgSpec("text", 'only the fields that change, as JSON, such as {"amount": 1600}', max_length=4000)},
             _change_effect, _changed, _change_kept, lambda ctx, args, output: line(output["item"], city_today()), "change it back the same way", ("move", "postpone", "put off", "change", "rename")),
        make("contacts.edit", "Change a contact: a new phone number, mail address, birthday, job or note. The old number stays behind the new one.",
             {"who": ArgSpec("str", "the person's name", required=True, max_length=200), "field": ArgSpec("str", "what changes", required=True, choices=tuple(PERSON)),
              "value": ArgSpec("str", "the new value; a birthday as MM-DD", required=True, max_length=500), "replace": ArgSpec("bool", "the old number, address or note is wrong and goes")},
             _person_effect, _person_run, _person_kept, lambda ctx, args, output: f"{output['name']}: " + "; ".join(f"{key} {', '.join(value) if isinstance(value, list) else value}" for key, value in output["new"].items()),
             "sakura contacts edit ID", ("new number", "new email", "moved to", "changed")),
        make("records.close", "End a record without its being done: a cancelled subscription, a habit that is given up, something sold. What was done or paid is records.log.",
             {"what": ArgSpec("str", "its title or number", required=True, max_length=200)}, _end_effect, _end, _ended, _end_said, "sakura records reopen ID", ("cancel", "unsubscribe", "close", "no longer")),
    ]
