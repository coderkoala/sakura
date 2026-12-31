"""CLI for reply-debt tracking (`waiting`) and commitment extraction (`commitments`)."""

import sys
from datetime import date, timedelta
from typing import Any

from .plural import many
from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .commitments import (
    CommitmentError,
    commitment_summary,
    decorate_commitment,
    extract_commitments,
)
from .contacts import ContactError, city_today, summary_line as contact_summary_line
from .waiting import WaitingError, build_nudge_draft, decorate_waiting, waiting_summary


def _parse_day(raw: str | None, field: str) -> str | None:
    if raw is None:
        return None
    text = raw.strip().lower()
    if text in ("today", "now"):
        return date.today().isoformat()
    if text == "yesterday":
        return (date.today() - timedelta(days=1)).isoformat()
    if text == "tomorrow":
        return (date.today() + timedelta(days=1)).isoformat()
    if len(raw.strip()) != 10 or raw.strip()[4:5] != "-" or raw.strip()[7:8] != "-":
        raise ValueError(f"{field} must be a date as YYYY-MM-DD, today or yesterday")
    try:
        date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{field} is not a real date: {raw}") from exc
    return raw.strip()


def add_parser(sub: Any) -> None:
    waiting = sub.add_parser("waiting", help="reply-debt tracker: questions you sent that are still unanswered")
    ws = waiting.add_subparsers(dest="waiting_command")

    sp = ws.add_parser("add", help="remember a question/request you sent and are waiting on")
    sp.add_argument("--person", required=True, help="who you asked")
    sp.add_argument("--question", required=True, help="what you asked")
    sp.add_argument("--sent", required=True, help="date sent as YYYY-MM-DD, today or yesterday")
    sp.add_argument("--expected-by", help="optional expected reply date YYYY-MM-DD")
    sp.add_argument("--channel", default="", help="email, message, call, ...")
    sp.add_argument("--note", default="")
    _add_json(sp)

    sp = ws.add_parser("list", help="list waiting items")
    sp.add_argument("--state", choices=("waiting", "answered", "closed", "all"), default="waiting")
    sp.add_argument("--person")
    sp.add_argument("--older-than-days", type=int, default=0)
    _add_json(sp)

    sp = ws.add_parser("show", help="show one waiting item")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = ws.add_parser("answer", help="mark a waiting item as answered")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = ws.add_parser("close", help="close a waiting item without an answer")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = ws.add_parser("delete", help="delete a waiting item")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = ws.add_parser("nudge", help="create a nudge draft in the draft outbox for one waiting item")
    sp.add_argument("id", type=int)
    sp.add_argument("--to", help="override recipient email (default: first email of matching contact)")
    _add_json(sp)

    waiting.set_defaults(func=_cmd_waiting)

    commitments = sub.add_parser("commitments", help="extract and track commitments/deadlines from explicit text")
    cs = commitments.add_subparsers(dest="commitments_command")

    sp = cs.add_parser("extract", help="suggest commitments/deadlines from text (saves nothing)")
    sp.add_argument("--source", default="")
    sp.add_argument("--direction", choices=("auto", "sent", "incoming", "unknown"), default="auto")
    sp.add_argument("--as-of", help="base date YYYY-MM-DD for relative deadlines (default today)")
    _add_json(sp)
    sp.add_argument("text", nargs="+")

    sp = cs.add_parser("accept", help="save one suggested commitment (explicit yes)")
    sp.add_argument("--index", type=int, default=1, help="which suggestion to save (1-based)")
    sp.add_argument("--source", default="")
    sp.add_argument("--direction", choices=("auto", "sent", "incoming", "unknown"), default="auto")
    sp.add_argument("--as-of", help="base date YYYY-MM-DD for relative deadlines (default today)")
    _add_json(sp)
    sp.add_argument("text", nargs="+")

    sp = cs.add_parser("add", help="add a commitment directly")
    sp.add_argument("--task", required=True)
    sp.add_argument("--due", help="deadline as YYYY-MM-DD, today, tomorrow or yesterday")
    sp.add_argument("--text", default="", help="original text/source snippet")
    sp.add_argument("--source", default="cli")
    sp.add_argument("--direction", choices=("sent", "incoming", "unknown"), default="unknown")
    _add_json(sp)

    sp = cs.add_parser("list", help="list commitments")
    sp.add_argument("--status", choices=("open", "done", "dropped", "all"), default="open")
    sp.add_argument("--within-days", type=int)
    _add_json(sp)

    sp = cs.add_parser("show", help="show one commitment")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = cs.add_parser("done", help="mark a commitment done")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = cs.add_parser("drop", help="drop a commitment")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = cs.add_parser("delete", help="delete a commitment")
    sp.add_argument("id", type=int)
    _add_json(sp)

    commitments.set_defaults(func=_cmd_commitments)


def _waiting_line(item: dict[str, Any]) -> str:
    question = " ".join(str(item["question"]).split())
    parts = [f"#{item['id']} {item['person']}", f"{many(item['age_days'], 'day')} waiting", question, f"sent {item['sent_at']}"]
    if item.get("overdue_days") is not None:
        parts.append(f"expected {item['expected_by']} ({many(item['overdue_days'], 'day')} overdue)")
    elif item.get("expected_by"):
        parts.append(f"expected {item['expected_by']}")
    if item.get("channel"):
        parts.append(item["channel"])
    return " — ".join(parts)


def _commitment_line(item: dict[str, Any]) -> str:
    if item["due_state"] == "overdue":
        due = f"due {item['due_date']} ({many(item['overdue_days'], 'day')} overdue)"
    elif item["due_state"] == "today":
        due = f"due today ({item['due_date']})"
    elif item["due_state"] == "upcoming":
        due = f"due {item['due_date']} (in {many(item['days_until_due'], 'day')})"
    else:
        due = "no deadline"
    return f"#{item['id']} [{item['status']}] {item['task']} — {due}"


def _cmd_waiting(app: SakuraApp, args) -> int:
    try:
        sub = args.waiting_command
        if sub == "add":
            sent = _parse_day(args.sent, "--sent")
            expected = _parse_day(args.expected_by, "--expected-by")
            item = app.waiting.add(
                args.person,
                args.question,
                sent_at=sent,
                expected_by=expected,
                channel=args.channel or "",
                note=args.note or "",
            )
            decorated = decorate_waiting(item, city_today())
            if args.json:
                _emit_json(decorated)
            else:
                print(f"Saved waiting item #{item['id']}: {item['person']} — {item['question']}")
            return 0
        if sub == "list":
            today = city_today()
            items = app.waiting.list(
                state=args.state, person=args.person, older_than_days=args.older_than_days, today=today
            )
            if args.json:
                _emit_json([waiting_summary(item, today) for item in items])
            else:
                for item in items:
                    print(_waiting_line(waiting_summary(item, today)))
                if not items:
                    print("Nothing is waiting. To begin: sakura waiting add --person Priya --question \"Did you send the quote?\"")
            return 0
        if sub == "show":
            item = decorate_waiting(app.waiting.get(args.id), city_today())
            if args.json:
                _emit_json(item)
            else:
                print(_waiting_line(waiting_summary(item, city_today())))
                if item.get("note"):
                    print(f"note: {item['note']}")
                if item.get("answered_at"):
                    print(f"answered: {item['answered_at']}")
            return 0
        if sub == "answer":
            item = app.waiting.answer(args.id)
            if args.json:
                _emit_json(item)
            else:
                print(f"Marked waiting item #{item['id']} answered on {item['answered_at']}.")
            return 0
        if sub == "close":
            item = app.waiting.close(args.id)
            if args.json:
                _emit_json(item)
            else:
                print(f"Closed waiting item #{item['id']}.")
            return 0
        if sub == "delete":
            removed = app.waiting.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print(f"Deleted waiting item #{args.id}." if removed else "Waiting item not found.")
            return 0 if removed else 1
        if sub == "nudge":
            item = app.waiting.get(args.id)
            if item["state"] != "waiting":
                raise WaitingError(f"waiting item #{item['id']} is {item['state']}, not waiting")
            today = city_today()
            email = args.to
            contact_name = None
            try:
                contact = app.contacts.resolve(item["person"])
                contact_name = contact["name"]
                if not email and contact["emails"]:
                    email = contact["emails"][0]
            except ContactError:
                contact = None
            if not email:
                raise WaitingError(
                    f"no email for {item['person']}: add an email to that contact or pass --to EMAIL"
                )
            payload = build_nudge_draft(item, contact_name)
            draft = app.drafts.add(
                to=[email], subject=payload["subject"], body=payload["body"]
            )
            report = app.drafts.check(draft["id"], contacts=app.contacts)
            output = {
                "waiting": waiting_summary(item, today),
                "draft": draft,
                "check": report,
            }
            if args.json:
                _emit_json(output)
            else:
                print(f"Created nudge draft #{draft['id']} [{draft['state']}] to {email}.")
                print(f"subject: {draft['subject']}")
                print(f"body SHA-256: {draft['body_sha256']}")
                state = "passed" if report["passed"] else "needs attention"
                print(f"send-check: {state}")
                for entry in [*report["blockers"], *report["warnings"]]:
                    print(f"  {entry['severity']} [{entry['code']}]: {entry['message']}")
                for card in report.get("recipient_cards") or []:
                    print(f"  recipient: {contact_summary_line(card)}")
            return 0
        return 2
    except (WaitingError, ContactError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _extract_text(args: Any) -> str:
    text = " ".join(args.text)
    if not text.strip():
        raise CommitmentError("provide text to extract commitments from")
    return text


def _base_date(raw: str | None) -> date:
    if raw is None:
        return city_today()
    if len(raw.strip()) != 10:
        raise CommitmentError("--as-of must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise CommitmentError("--as-of must be a date as YYYY-MM-DD") from exc


def _print_suggestions(suggestions: list[dict[str, Any]]) -> None:
    if not suggestions:
        print("No commitments found.")
        return
    for index, item in enumerate(suggestions, 1):
        due = f"due {item['due_date']}" if item["due_date"] else "no deadline"
        if item["due_date"] and item["due_text"]:
            due += f" ({item['due_text']})"
        print(f"{index}. {item['task']} — {due} [{item['direction']}]")
        if item.get("text"):
            print(f"   from: {item['text']}")


def _cmd_commitments(app: SakuraApp, args) -> int:
    try:
        sub = args.commitments_command
        if sub == "extract":
            base = _base_date(args.as_of)
            suggestions = extract_commitments(
                _extract_text(args), base=base, direction=args.direction, source=args.source
            )
            if args.json:
                _emit_json({"as_of": base.isoformat(), "count": len(suggestions), "suggestions": suggestions})
            else:
                _print_suggestions(suggestions)
            return 0
        if sub == "accept":
            base = _base_date(args.as_of)
            suggestions = extract_commitments(
                _extract_text(args), base=base, direction=args.direction, source=args.source
            )
            if not suggestions:
                raise CommitmentError("no commitments found in that text")
            if args.index < 1 or args.index > len(suggestions):
                raise CommitmentError(
                    f"no suggestion number {args.index} (found {len(suggestions)})"
                )
            chosen = suggestions[args.index - 1]
            item = app.commitments.accept(
                chosen,
                source=args.source or chosen.get("source", ""),
                direction=None if args.direction == "auto" else args.direction,
            )
            if args.json:
                _emit_json(decorate_commitment(item, city_today()))
            else:
                print(f"Saved commitment #{item['id']}: {item['task']}" + (f" (due {item['due_date']})" if item["due_date"] else ""))
            return 0
        if sub == "add":
            due = _parse_day(args.due, "--due")
            item = app.commitments.add(
                args.task, due_date=due, due_text="", text=args.text or "",
                direction=args.direction, source=args.source or "cli",
            )
            if args.json:
                _emit_json(decorate_commitment(item, city_today()))
            else:
                print(f"Saved commitment #{item['id']}: {item['task']}" + (f" (due {item['due_date']})" if item["due_date"] else ""))
            return 0
        if sub == "list":
            today = city_today()
            items = app.commitments.list(
                status=args.status, within_days=args.within_days, today=today
            )
            summaries = [commitment_summary(item, today) for item in items]
            if args.json:
                _emit_json(summaries)
            else:
                for item in summaries:
                    print(_commitment_line(item))
                if not summaries:
                    print("No commitments. To begin: sakura commitments add --task \"Send the quote\" --due 2027-01-08")
            return 0
        if sub == "show":
            item = decorate_commitment(app.commitments.get(args.id), city_today())
            if args.json:
                _emit_json(item)
            else:
                print(_commitment_line(commitment_summary(item, city_today())))
                if item.get("text"):
                    print(f"from: {item['text']}")
                if item.get("source"):
                    print(f"source: {item['source']}")
                if item.get("done_at"):
                    print(f"done at: {item['done_at']}")
            return 0
        if sub == "done":
            item = app.commitments.done(args.id)
            if args.json:
                _emit_json(item)
            else:
                print(f"Marked commitment #{item['id']} done.")
            return 0
        if sub == "drop":
            item = app.commitments.drop(args.id)
            if args.json:
                _emit_json(item)
            else:
                print(f"Dropped commitment #{item['id']}.")
            return 0
        if sub == "delete":
            removed = app.commitments.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print(f"Deleted commitment #{args.id}." if removed else "Commitment not found.")
            return 0 if removed else 1
        return 2
    except (CommitmentError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
