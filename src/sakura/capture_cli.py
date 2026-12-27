"""CLI for the unified capture inbox: quick capture, triage/accept/route, expenses, hotkey."""

import json
import sys
from typing import Any

from .app import SakuraApp
from .captures import (
    CaptureError,
    DESTINATIONS,
    capture_summary,
)
from .cli_common import _add_json, _emit_json


def _text_arg(args: Any) -> str:
    return " ".join(getattr(args, "text", []) or [])


def _print_item(item: dict[str, Any]) -> None:
    print(f"capture #{item['id']} [{item['state']}] source={item['source']}")
    print("text: " + item["text"].replace("\n", "\n      "))
    print(f"suggests: {item['suggested_destination']} {json.dumps(item.get('suggested_fields') or {}, ensure_ascii=False, sort_keys=True)}")
    if item.get("destination"):
        print(f"destination: {item['destination']} target={item.get('target_ref')}")
        print(f"fields: {json.dumps(item.get('fields') or {}, ensure_ascii=False, sort_keys=True)}")
    if item.get("triaged_at"):
        print(f"triaged: {item['triaged_at']}")


def _route_overrides(args: Any) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    mapping = {
        "task": "task",
        "due": "due_date",
        "text": "text",
        "at": "at",
        "summary": "summary",
        "start": "start",
        "end": "end",
        "tz": "timezone",
        "description": "description",
        "location": "location",
        "amount": "amount",
        "currency": "currency",
        "spent_on": "spent_on",
        "note": "note",
    }
    for attr, field in mapping.items():
        value = getattr(args, attr, None)
        if value is not None:
            overrides[field] = value
    return overrides


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("capture", help="unified capture inbox: quick-capture then triage into todo/reminder/note/event/expense")
    cs = parser.add_subparsers(dest="capture_command")

    sp = cs.add_parser("add", help="quick-capture a text item in the inbox (saves nothing else)")
    sp.add_argument("--source", default="cli")
    _add_json(sp)
    sp.add_argument("text", nargs="+")

    sp = cs.add_parser("inbox", help="list untriaged captures with their suggestions")
    sp.add_argument("--limit", type=int, default=20)
    _add_json(sp)

    sp = cs.add_parser("list", help="list captures by state")
    sp.add_argument("--state", choices=("inbox", "triaged", "dropped", "all"), default="inbox")
    sp.add_argument("--limit", type=int, default=100)
    _add_json(sp)

    sp = cs.add_parser("show", help="show one capture")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = cs.add_parser("accept", help="triage a capture using its suggested destination and fields")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = cs.add_parser("route", help="triage a capture into a chosen destination with optional overrides")
    sp.add_argument("id", type=int)
    sp.add_argument("destination", choices=DESTINATIONS)
    sp.add_argument("--task", help="todo task")
    sp.add_argument("--due", help="todo due date / reminder? (YYYY-MM-DD, today, tomorrow)")
    sp.add_argument("--text", help="reminder message or note text")
    sp.add_argument("--at", help="reminder time (ISO, tomorrow 09:00, +2h, ...)")
    sp.add_argument("--summary", help="event title")
    sp.add_argument("--start", help="event start ISO date-time")
    sp.add_argument("--end", help="event end ISO date-time (default start+1h)")
    sp.add_argument("--tz", help="event time zone")
    sp.add_argument("--description", help="event description")
    sp.add_argument("--location", help="event location")
    sp.add_argument("--amount", help="expense amount")
    sp.add_argument("--currency", help="expense currency (default NPR)")
    sp.add_argument("--spent-on", dest="spent_on", help="expense date YYYY-MM-DD/today/yesterday")
    sp.add_argument("--note", help="expense note")
    _add_json(sp)

    sp = cs.add_parser("drop", help="drop a capture without triaging")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = cs.add_parser("delete", help="delete a capture record")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = cs.add_parser("expenses", help="list captured expense records; --drop ID deletes one that is wrong")
    sp.add_argument("--drop", type=int, metavar="ID")
    sp.add_argument("--limit", type=int, default=100)
    _add_json(sp)

    sp = cs.add_parser("hotkey", help="open the quick-capture window (PyQt6 or kdialog) and save the typed text")
    sp.add_argument("--toolkit", choices=("auto", "qt", "kdialog"), default="auto")
    sp.add_argument("--instructions", action="store_true")
    _add_json(sp)

    parser.set_defaults(func=_cmd_capture)


def _cmd_capture(app: SakuraApp, args) -> int:
    try:
        sub = args.capture_command
        if sub == "hotkey":
            from . import hotkey

            if args.instructions:
                for line in hotkey.capture_instructions():
                    print(line)
                return 0
            if not (hotkey.os.environ.get("DISPLAY") or hotkey.os.environ.get("WAYLAND_DISPLAY")):
                print("error: the capture window needs a display", file=sys.stderr)
                return 1
            return hotkey.run_capture(app, args.toolkit)
        if sub == "add":
            item = app.captures.add(_text_arg(args), source=args.source or "cli")
            if args.json:
                _emit_json(item)
            else:
                print(f"Captured #{item['id']} -> {capture_summary(item)}")
            return 0
        if sub == "inbox":
            items = app.captures.list(state="inbox", limit=args.limit)
            if args.json:
                _emit_json(items)
            else:
                for item in items:
                    print(capture_summary(item))
                if not items:
                    print("Your capture inbox is empty. To begin: sakura capture \"todo: call Priya by Friday\"")
            return 0
        if sub == "list":
            items = app.captures.list(state=args.state, limit=args.limit)
            if args.json:
                _emit_json(items)
            else:
                for item in items:
                    if item["state"] == "triaged":
                        print(f"#{item['id']} [triaged:{item['destination']}] target={item.get('target_ref')} — {' '.join(item['text'].split())}")
                    elif item["state"] == "inbox":
                        print(capture_summary(item))
                    else:
                        print(f"#{item['id']} [dropped] — {' '.join(item['text'].split())}")
                if not items:
                    print("No captures.")
            return 0
        if sub == "show":
            item = app.captures.get(args.id)
            if args.json:
                _emit_json(item)
            else:
                _print_item(item)
            return 0
        if sub == "accept":
            result = app.captures.route(
                args.id,
                memory=app.memory, jobs=app.jobs, calendar=app.calendar, commitments=app.commitments,
            )
            if args.json:
                _emit_json(result)
            else:
                print(f"Triaged capture #{args.id} -> {result['destination']} (target {result['target_ref']}).")
                print(json.dumps(result["result"], indent=2, ensure_ascii=False, default=str))
            return 0
        if sub == "route":
            overrides = _route_overrides(args)
            result = app.captures.route(
                args.id, args.destination, overrides,
                memory=app.memory, jobs=app.jobs, calendar=app.calendar, commitments=app.commitments,
            )
            if args.json:
                _emit_json(result)
            else:
                print(f"Triaged capture #{args.id} -> {result['destination']} (target {result['target_ref']}).")
                print(json.dumps(result["result"], indent=2, ensure_ascii=False, default=str))
            return 0
        if sub == "drop":
            item = app.captures.drop(args.id)
            if args.json:
                _emit_json(item)
            else:
                print(f"Dropped capture #{item['id']}.")
            return 0
        if sub == "delete":
            removed = app.captures.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print(f"Deleted capture #{args.id}." if removed else "Capture not found.")
            return 0 if removed else 1
        if sub == "expenses" and args.drop is not None:
            gone = app.captures.drop_expense(args.drop)
            _emit_json(gone) if args.json else print(f"Deleted: {gone['amount']} {gone['currency']} {gone['note']}, {gone['spent_on']}")
            return 0
        if sub == "expenses":
            items = app.captures.expenses(limit=args.limit)
            if args.json:
                _emit_json(items)
            else:
                for item in items:
                    print(f"#{item['id']} {item['spent_on']} {item['currency']} {item['amount']} — {item['note']}")
                if not items:
                    print("No captured expenses.")
            return 0
        return 2
    except (CaptureError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
