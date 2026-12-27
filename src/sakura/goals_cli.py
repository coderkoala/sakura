"""CLI for local goals and the deterministic weekly review."""

import sys
from typing import Any

from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .contacts import city_today
from .goals import (
    AREAS,
    HORIZONS,
    STATUSES,
    GoalError,
    decorate_goal,
    format_goal,
    goal_summary,
    goals_lines,
    review_lines,
)


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("goals", help="local goals with progress updates, target dates and status")
    gs = parser.add_subparsers(dest="goals_command")

    sp = gs.add_parser("add", help="add a local goal")
    sp.add_argument("title", help="what you want to achieve")
    sp.add_argument("--area", default="personal", help="area: " + ", ".join(AREAS))
    sp.add_argument("--horizon", default="month", help="horizon: " + ", ".join(HORIZONS))
    sp.add_argument("--target", help="optional target date YYYY-MM-DD")
    sp.add_argument("--progress", type=int, default=0, help="initial progress 0-100 (default 0)")
    sp.add_argument("--notes", default="")
    _add_json(sp)

    sp = gs.add_parser("list", help="list goals with progress, target dates and due state")
    sp.add_argument("--status", choices=(*STATUSES, "all"), default="active")
    sp.add_argument("--area")
    sp.add_argument("--horizon", choices=HORIZONS)
    sp.add_argument("--within-days", type=int)
    _add_json(sp)

    sp = gs.add_parser("show", help="show one goal with its progress-update history")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = gs.add_parser("edit", help="edit goal title/area/horizon/target/notes (progress via update)")
    sp.add_argument("id", type=int)
    sp.add_argument("--title")
    sp.add_argument("--area")
    sp.add_argument("--horizon")
    sp.add_argument("--target", help="target date YYYY-MM-DD, or empty string to clear")
    sp.add_argument("--notes")
    _add_json(sp)

    sp = gs.add_parser("update", help="log a progress/note update on a goal")
    sp.add_argument("id", type=int)
    sp.add_argument("--progress", type=int)
    sp.add_argument("--note", default="")
    _add_json(sp)

    for action, text in (
        ("done", "mark a goal done"),
        ("pause", "pause a goal"),
        ("resume", "resume a paused goal"),
        ("drop", "drop a goal"),
        ("reopen", "reopen a done/paused/dropped goal"),
        ("delete", "delete a goal and its update history"),
    ):
        sp = gs.add_parser(action, help=text)
        sp.add_argument("id", type=int)
        _add_json(sp)

    parser.set_defaults(func=_cmd_goals)

    review = sub.add_parser("review", help="deterministic local reviews from your Sakura data")
    rs = review.add_subparsers(dest="review_command")
    sp = rs.add_parser("weekly", help="weekly review of goals, commitments, waiting, renewals, captures, watchers and calendar")
    sp.add_argument("--on", help="review as of date YYYY-MM-DD (default today)")
    _add_json(sp)
    review.set_defaults(func=_cmd_review)


def _cmd_goals(app: SakuraApp, args: Any) -> int:
    try:
        sub = getattr(args, "goals_command", None) or "list"
        today = city_today()
        if sub == "add":
            goal = app.goals.add(
                args.title,
                area=args.area,
                horizon=args.horizon,
                target_date=args.target,
                progress=args.progress,
                notes=args.notes or "",
            )
            payload = goal_summary(goal, today)
            if args.json:
                _emit_json(payload)
            else:
                print(f"Saved goal #{goal['id']}.")
                print(format_goal(goal, today))
            return 0
        if sub == "list":
            items = app.goals.list(
                status=args.status,
                area=args.area,
                horizon=args.horizon,
                today=today,
                within_days=args.within_days,
            )
            summaries = [goal_summary(item, today) for item in items]
            if args.json:
                _emit_json(summaries)
            else:
                if summaries:
                    status_label = "Goals" if args.status == "all" else f"{args.status.capitalize()} goals"
                    print(f"{status_label} ({len(summaries)}):")
                for item in items:
                    print(format_goal(item, today))
                if not items:
                    print(f"No {args.status} goals. To begin: sakura goals add \"Run 5k\" --target 2027-03-01")
            return 0
        if sub == "show":
            goal = app.goals.get(args.id)
            payload = decorate_goal(goal, today)
            if args.json:
                _emit_json(payload)
            else:
                print(format_goal(goal, today))
                if goal.get("notes"):
                    print("notes: " + goal["notes"].replace("\n", "\n       "))
                updates = goal.get("updates") or []
                if updates:
                    print(f"updates ({len(updates)}):")
                    for update in updates:
                        note = f" — {update['note']}" if update.get("note") else ""
                        print(f"  {update['created_at']}  {update['progress']}%{note}")
                else:
                    print("No progress updates yet.")
            return 0
        if sub == "edit":
            changes: dict[str, Any] = {}
            for field in ("title", "area", "horizon", "notes"):
                value = getattr(args, field, None)
                if value is not None:
                    changes[field] = value
            if getattr(args, "target", None) is not None:
                changes["target_date"] = args.target
            if not changes:
                raise GoalError("no changes given")
            goal = app.goals.edit(args.id, **changes)
            payload = goal_summary(goal, today)
            if args.json:
                _emit_json(payload)
            else:
                print(f"Updated goal #{goal['id']}.")
                print(format_goal(goal, today))
            return 0
        if sub == "update":
            update = app.goals.update(args.id, progress=args.progress, note=args.note or "")
            goal = app.goals.get(args.id)
            payload = {"goal": goal_summary(goal, today), "update": update}
            if args.json:
                _emit_json(payload)
            else:
                print(f"Updated goal #{goal['id']} — {goal['progress']}%.")
                note = f" — {update['note']}" if update.get("note") else ""
                print(f"  {update['created_at']}  {update['progress']}%{note}")
            return 0
        if sub in ("done", "pause", "resume", "drop", "reopen"):
            goal = getattr(app.goals, sub)(args.id)
            payload = goal_summary(goal, today)
            if args.json:
                _emit_json(payload)
            else:
                print(f"Goal #{goal['id']} is now {goal['status']}.")
                print(format_goal(goal, today))
            return 0
        if sub == "delete":
            removed = app.goals.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print(f"Deleted goal #{args.id}." if removed else "Goal not found.")
            return 0 if removed else 1
        return 2
    except (GoalError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_review(app: SakuraApp, args: Any) -> int:
    try:
        payload: dict[str, Any] = {}
        on = getattr(args, "on", None)
        if on:
            payload["on"] = on
        result = app.executor.execute("review.weekly", payload, actor="user", source="cli")
        if args.json:
            _emit_json(result.to_dict())
        else:
            print_proof(provenance_execution(result))
            if result.status == "succeeded" and result.output:
                for line in review_lines(result.output):
                    print(line)
                if result.verification:
                    state = "passed" if result.verification.get("passed") else "failed"
                    print_proof(f"verification: {state} — {result.verification.get('message')}", always=state == "failed")
            elif result.error:
                print(f"error: {result.error}")
        return 0 if result.status in ("succeeded", "preview") else 1
    except (GoalError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
