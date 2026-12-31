"""CLI for explicit local folder watchers: add/list/show/edit/pause/scan/inbox/ack."""

import sys
from typing import Any

from .plural import many
from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .watchers import (
    WatcherError,
    event_line,
    folder_summary_line,
    inbox_lines,
)


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "watchers",
        help="explicit local folder watchers: metadata-only scans and a new/changed/missing file inbox",
    )
    ws = parser.add_subparsers(dest="watchers_command")

    sp = ws.add_parser("add", help="watch an explicit local folder (metadata only; no file contents read)")
    sp.add_argument("name", help="short unique watcher name, e.g. Downloads")
    sp.add_argument("path", help="existing folder to watch (sensitive folders and home/root are refused)")
    sp.add_argument("--pattern", action="append", default=None, help="glob to match file name or rel_path (repeatable; default *)")
    sp.add_argument("--recursive", action="store_true", help="include subfolders (hidden folders and symlinks always skipped)")
    sp.add_argument("--notes", default="")
    _add_json(sp)

    sp = ws.add_parser("list", help="list explicitly watched folders with pending and file counts")
    _add_json(sp)

    sp = ws.add_parser("show", help="show one watched folder and its pending events")
    sp.add_argument("ref", help="watcher name or id")
    _add_json(sp)

    sp = ws.add_parser("edit", help="edit path, patterns, recursion or notes (changing path resets the baseline snapshot)")
    sp.add_argument("ref", help="watcher name or id")
    sp.add_argument("--path")
    sp.add_argument("--pattern", action="append", default=None, help="replace patterns with these globs (repeatable)")
    group = sp.add_mutually_exclusive_group()
    group.add_argument("--recursive", dest="recursive", action="store_true", default=None)
    group.add_argument("--no-recursive", dest="recursive", action="store_false")
    sp.add_argument("--notes")
    _add_json(sp)

    for action, text in (("pause", "pause scanning this watcher"), ("resume", "resume scanning this watcher"), ("delete", "delete a watcher and its snapshot/events")):
        sp = ws.add_parser(action, help=text)
        sp.add_argument("ref", help="watcher name or id")
        _add_json(sp)

    sp = ws.add_parser("scan", help="scan declared folders (metadata only) and record new/changed/missing events")
    sp.add_argument("ref", nargs="?", default=None, help="watcher name or id (default: all enabled watchers)")
    _add_json(sp)

    sp = ws.add_parser("inbox", help="show pending watched-folder events (read-only, verified capability)")
    sp.add_argument("--folder", help="watcher name or id")
    sp.add_argument("--limit", type=int, default=50)
    _add_json(sp)

    for action in ("ack", "dismiss"):
        sp = ws.add_parser(action, help=f"mark watcher event(s) as {action}nowledged" if action == "ack" else "dismiss watcher event(s)")
        sp.add_argument("ids", nargs="+", type=int)
        _add_json(sp)

    parser.set_defaults(func=_cmd_watchers)


def _cmd_watchers(app: SakuraApp, args: Any) -> int:
    try:
        sub = getattr(args, "watchers_command", None) or "list"
        if sub == "add":
            folder = app.watchers.add(
                args.name,
                args.path,
                patterns=args.pattern,
                recursive=bool(args.recursive),
                notes=args.notes or "",
            )
            if args.json:
                _emit_json(folder)
            else:
                print(f"Added watched folder #{folder['id']} {folder['name']} — {folder['path']}")
                print(folder_summary_line(folder))
                print(f'Run: sakura watchers scan "{folder["name"]}"  (first scan records existing files as a baseline)')
            return 0
        if sub == "list":
            folders = app.watchers.list()
            if args.json:
                _emit_json(folders)
            else:
                for folder in folders:
                    print(folder_summary_line(folder))
                if not folders:
                    print("No watched folders. Add one with: sakura watchers add NAME PATH")
            return 0
        if sub == "show":
            folder = app.watchers.get(args.ref)
            pending = app.watchers.list_events(folder=folder["name"], state="new", limit=100)
            if args.json:
                _emit_json({"folder": folder, "pending_events": pending})
            else:
                print(folder_summary_line(folder))
                if folder.get("notes"):
                    print("notes: " + folder["notes"].replace("\n", "\n       "))
                if pending:
                    print(f"Pending events ({len(pending)}):")
                    for event in pending:
                        print("  " + event_line(event))
                else:
                    print("No pending events.")
            return 0
        if sub == "edit":
            changes: dict[str, Any] = {}
            if args.path is not None:
                changes["path"] = args.path
            if args.pattern is not None:
                changes["patterns"] = args.pattern
            if args.recursive is not None:
                changes["recursive"] = bool(args.recursive)
            if args.notes is not None:
                changes["notes"] = args.notes
            if not changes:
                raise WatcherError("no changes given (pass --path, --pattern, --recursive/--no-recursive or --notes)")
            folder = app.watchers.edit(args.ref, **changes)
            if args.json:
                _emit_json(folder)
            else:
                print(f"Updated watched folder #{folder['id']} {folder['name']}.")
                print(folder_summary_line(folder))
            return 0
        if sub in ("pause", "resume"):
            folder = app.watchers.pause(args.ref) if sub == "pause" else app.watchers.resume(args.ref)
            if args.json:
                _emit_json(folder)
            else:
                verb = "Paused" if sub == "pause" else "Resumed"
                print(f"{verb} watched folder {folder['name']}.")
                print(folder_summary_line(folder))
            return 0
        if sub == "delete":
            folder = app.watchers.get(args.ref)
            removed = app.watchers.delete(args.ref)
            if args.json:
                _emit_json({"deleted": removed, "name": folder["name"], "id": folder["id"]})
            else:
                print(f"Deleted watched folder {folder['name']}." if removed else "Watched folder not found.")
            return 0 if removed else 1
        if sub == "scan":
            result = app.watchers.scan(args.ref)
            if args.json:
                _emit_json(result)
            else:
                counts = result["counts"]
                print(
                    f"Scanned {many(len(result['folders']), 'folder')} at {result['scanned_at']}: "
                    f"new {counts['new']}, changed {counts['changed']}, missing {counts['missing']}, "
                    f"baseline {counts['baseline_files']}, unchanged {counts['unchanged']}, skipped {counts['skipped']}"
                )
                for folder in result["folders"]:
                    c = folder["counts"]
                    if folder["baseline"]:
                        print(f"  {folder['folder']} — {folder['path']}: baseline {many(c['baseline_files'], 'file')}, skipped {c['skipped']}")
                    else:
                        print(
                            f"  {folder['folder']} — {folder['path']}: new {c['new']}, changed {c['changed']}, "
                            f"missing {c['missing']}, unchanged {c['unchanged']}, skipped {c['skipped']}"
                        )
                    for event in folder["events"]:
                        print("    " + event_line(event))
                for error in result["errors"]:
                    print(f"error: {error['folder']}: {error['error']}", file=sys.stderr)
            return 1 if result["errors"] else 0
        if sub == "inbox":
            payload: dict[str, Any] = {"limit": args.limit}
            if args.folder:
                payload["folder"] = args.folder
            result = app.executor.execute("watchers.inbox", payload, actor="user", source="cli")
            if args.json:
                _emit_json(result.to_dict())
            else:
                print_proof(provenance_execution(result))
                if result.status == "succeeded" and result.output:
                    for line in inbox_lines(result.output):
                        print(line)
                    if result.verification:
                        state = "passed" if result.verification.get("passed") else "failed"
                        print_proof(f"verification: {state} — {result.verification.get('message')}", always=state == "failed")
                elif result.error:
                    print(f"error: {result.error}")
            return 0 if result.status in ("succeeded", "preview") else 1
        if sub in ("ack", "dismiss"):
            updated = app.watchers.ack(args.ids) if sub == "ack" else app.watchers.dismiss(args.ids)
            state = "acknowledged" if sub == "ack" else "dismissed"
            if args.json:
                _emit_json({"state": state, "updated": updated})
            else:
                print(f"{'Acknowledged' if sub == 'ack' else 'Dismissed'} {many(len(updated), 'watcher event')}.")
            return 0
        return 2
    except (WatcherError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
