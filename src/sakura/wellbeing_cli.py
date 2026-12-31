"""CLI for explicit local wellbeing check-ins and trend summaries."""

import sys
from datetime import timedelta
from typing import Any

from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .contacts import city_today
from .wellbeing import (
    DEFAULT_DAYS,
    WellbeingError,
    checkin_summary,
    format_checkin,
    trend_lines,
)


def _day(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = raw.strip().lower()
    if text == "today":
        return city_today().isoformat()
    if text == "yesterday":
        return (city_today() - timedelta(days=1)).isoformat()
    return raw.strip()


def _parse_scale(raw: Any, field: str, *, allow_none: bool) -> int | None:
    text = str(raw).strip().lower()
    if text in ("none", "null", "clear", "-", ""):
        if allow_none:
            return None
        raise WellbeingError(f"wellbeing {field} must be an integer between 1 and 5")
    try:
        value = int(text)
    except ValueError as exc:
        raise WellbeingError(f"wellbeing {field} must be an integer between 1 and 5") from exc
    if not 1 <= value <= 5:
        raise WellbeingError(f"wellbeing {field} must be an integer between 1 and 5")
    return value


def _parse_sleep(raw: Any) -> float | None:
    text = str(raw).strip().lower()
    if text in ("none", "null", "clear", "-", ""):
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise WellbeingError("wellbeing sleep_hours must be a number between 0 and 24") from exc


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "wellbeing",
        help="explicit local wellbeing check-ins (mood, energy, sleep, stress, note) and trend summaries",
    )
    ws = parser.add_subparsers(dest="wellbeing_command")

    sp = ws.add_parser("add", help="save one daily check-in (one per local date)")
    sp.add_argument("--date", default="today", help="check-in date YYYY-MM-DD, today or yesterday (default today)")
    sp.add_argument("--mood", required=True, help="mood 1-5 (required)")
    sp.add_argument("--energy", help="energy 1-5")
    sp.add_argument("--sleep", dest="sleep_hours", help="sleep hours 0-24")
    sp.add_argument("--stress", help="stress 1-5")
    sp.add_argument("--note", default="")
    _add_json(sp)

    sp = ws.add_parser("list", help="list check-ins newest first")
    sp.add_argument("--days", type=int, help="last N days ending today")
    sp.add_argument("--from", dest="from_date", help="first date YYYY-MM-DD, today or yesterday")
    sp.add_argument("--to", dest="to_date", help="last date YYYY-MM-DD, today or yesterday")
    sp.add_argument("--limit", type=int, default=100)
    _add_json(sp)

    sp = ws.add_parser("show", help="show one check-in by date or id")
    sp.add_argument("ref", help="date YYYY-MM-DD or check-in id")
    _add_json(sp)

    sp = ws.add_parser("edit", help="edit a check-in; use --energy/--sleep/--stress none to clear optional values")
    sp.add_argument("ref", help="date YYYY-MM-DD or check-in id")
    sp.add_argument("--mood")
    sp.add_argument("--energy")
    sp.add_argument("--sleep", dest="sleep_hours")
    sp.add_argument("--stress")
    sp.add_argument("--note")
    _add_json(sp)

    sp = ws.add_parser("delete", help="delete a check-in (secure vacuum)")
    sp.add_argument("ref", help="date YYYY-MM-DD or check-in id")
    _add_json(sp)

    sp = ws.add_parser("trend", help="trend summary with previous-window deltas (verified read-only capability)")
    sp.add_argument("--days", type=int, default=None, help=f"window length in days (default {DEFAULT_DAYS})")
    sp.add_argument("--on", help="report window ending on this date YYYY-MM-DD (default today)")
    _add_json(sp)

    parser.set_defaults(func=_cmd_wellbeing)


def _cmd_wellbeing(app: SakuraApp, args: Any) -> int:
    try:
        sub = getattr(args, "wellbeing_command", None)
        if sub is None:
            raise WellbeingError("usage: sakura wellbeing add|list|show|edit|delete|trend ...")
        if sub == "add":
            day = _day(args.date or "today")
            assert day is not None
            item = app.wellbeing.add(
                date=day,
                mood=_parse_scale(args.mood, "mood", allow_none=False),  # type: ignore[arg-type]
                energy=_parse_scale(args.energy, "energy", allow_none=True) if args.energy is not None else None,
                sleep_hours=_parse_sleep(args.sleep_hours) if args.sleep_hours is not None else None,
                stress=_parse_scale(args.stress, "stress", allow_none=True) if args.stress is not None else None,
                note=args.note or "",
            )
            if args.json:
                _emit_json(item)
            else:
                print(f"Saved wellbeing check-in for {item['date']}.")
                print(format_checkin(item))
            return 0
        if sub == "list":
            from_date = _day(args.from_date)
            to_date = _day(args.to_date)
            items = app.wellbeing.list(
                from_date=from_date, to_date=to_date, days=args.days, limit=args.limit
            )
            if args.json:
                _emit_json([checkin_summary(item) for item in items])
            else:
                for item in items:
                    print(format_checkin(item))
                if not items:
                    print("No wellbeing check-ins.")
            return 0
        if sub == "show":
            item = app.wellbeing.resolve(args.ref)
            if args.json:
                _emit_json(item)
            else:
                print(f"#{item['id']} {item['date']} — " + ", ".join(
                    part for part in (
                        f"mood {item['mood']}/5" if item.get("mood") is not None else "",
                        f"energy {item['energy']}/5" if item.get("energy") is not None else "",
                        f"sleep {item['sleep_hours']:g}h" if item.get("sleep_hours") is not None else "",
                        f"stress {item['stress']}/5" if item.get("stress") is not None else "",
                    ) if part
                ))
                if item.get("note"):
                    print("note: " + item["note"].replace("\n", "\n       "))
            return 0
        if sub == "edit":
            changes: dict[str, Any] = {}
            if args.mood is not None:
                changes["mood"] = _parse_scale(args.mood, "mood", allow_none=False)
            if args.energy is not None:
                changes["energy"] = _parse_scale(args.energy, "energy", allow_none=True)
            if args.sleep_hours is not None:
                changes["sleep_hours"] = _parse_sleep(args.sleep_hours)
            if args.stress is not None:
                changes["stress"] = _parse_scale(args.stress, "stress", allow_none=True)
            if args.note is not None:
                changes["note"] = args.note
            if not changes:
                raise WellbeingError("no changes given")
            item = app.wellbeing.edit(args.ref, **changes)
            if args.json:
                _emit_json(item)
            else:
                print(f"Updated wellbeing check-in for {item['date']}.")
                print(format_checkin(item))
            return 0
        if sub == "delete":
            removed = app.wellbeing.delete(args.ref)
            if args.json:
                _emit_json({"deleted": removed, "ref": args.ref})
            else:
                print(f"Deleted wellbeing check-in {args.ref}." if removed else "Wellbeing check-in not found.")
            return 0 if removed else 1
        if sub == "trend":
            payload: dict[str, Any] = {}
            if args.days is not None:
                payload["days"] = args.days
            if args.on:
                payload["on"] = args.on
            result = app.executor.execute("wellbeing.trends", payload, actor="user", source="cli")
            if args.json:
                _emit_json(result.to_dict())
            else:
                print_proof(provenance_execution(result))
                if result.status == "succeeded" and result.output:
                    for line in trend_lines(result.output):
                        print(line)
                    if result.verification:
                        state = "passed" if result.verification.get("passed") else "failed"
                        print_proof(f"verification: {state} — {result.verification.get('message')}", always=state == "failed")
                elif result.error:
                    print(f"error: {result.error}")
            return 0 if result.status in ("succeeded", "preview") else 1
        return 2
    except (WellbeingError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
