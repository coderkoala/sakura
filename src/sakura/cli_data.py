"""CLI memory, conversation, and data commands."""

import json
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

from .plural import many
from .app import SakuraApp
from .data import DataError
from .encryption import EncryptionError
from .jobs import JobError, parse_duration_seconds, parse_when
from .memory import MemoryError
from .privacy import write_private_json
from .render import (
    provenance_memory,
)
from .render import print_proof  # noqa: I001
from .cli_common import _emit_json


def _parse_expiry_args(args) -> dict[str, Any]:
    if getattr(args, "clear_expiry", False):
        return {"expires_at": None}
    expires_in = getattr(args, "expires_in", None)
    expires_at = getattr(args, "expires_at", None)
    if expires_in:
        return {"expires_at": parse_when("+" + str(expires_in))}
    if expires_at:
        return {"expires_at": parse_when(str(expires_at))}
    return {}


def _cmd_memory(app: SakuraApp, args) -> int:
    try:
        sub = args.memory_command
        if sub == "add":
            content = " ".join(args.content)
            expiry = _parse_expiry_args(args)
            item = app.memory.add(
                args.scope,
                content,
                project_path=args.project,
                source=getattr(args, "source", None) or "cli",
                sensitivity="sensitive" if getattr(args, "sensitive", False) else "normal",
                expires_at=expiry.get("expires_at"),
            )
            if args.json:
                _emit_json(item)
            else:
                print(f"Stored memory {item['id']} ({item['scope']}).")
            return 0
        if sub == "list":
            items = app.memory.list(
                scope=args.scope,
                project_path=args.project,
                include_expired=getattr(args, "include_expired", False),
            )
            if args.json:
                _emit_json(items)
            else:
                if items:
                    print_proof(provenance_memory())
                for item in items:
                    location = f" project={item['project_path']}" if item.get("project_path") else ""
                    flags = []
                    if item.get("sensitivity") == "sensitive":
                        flags.append("sensitive")
                    if item.get("expired"):
                        flags.append("expired")
                    marker = f" ({','.join(flags)})" if flags else ""
                    print(
                        f"{item['id']:4} [{item['scope']}]{location}{marker}: {item['content']}"
                    )
                if not items:
                    print("No memories. To begin: sakura memory add --scope user \"The spare key is with Asha\"")
            return 0
        if sub == "search":
            query = " ".join(args.query)
            items = app.memory.search(
                query,
                scope=args.scope,
                project_path=args.project,
                limit=args.limit,
                include_expired=getattr(args, "include_expired", False),
                include_sensitive=True,
                reveal_sensitive=False,
            )
            if args.json:
                _emit_json(items)
            else:
                if items:
                    print_proof(provenance_memory())
                for item in items:
                    snippet = item.get("snippet") or item["content"]
                    print(f"{item['id']:4} [{item['scope']}]: {snippet}")
                if not items:
                    print("No matching memories.")
            return 0
        if sub == "show":
            item = app.memory.get(
                args.id, reveal_sensitive=getattr(args, "reveal", False)
            )
            if args.json:
                _emit_json(item)
            else:
                print_proof(provenance_memory(item.get("source")))
                print(json.dumps(item, indent=2, ensure_ascii=False))
            return 0
        if sub == "edit":
            expiry = _parse_expiry_args(args)
            item = app.memory.edit(
                args.id,
                " ".join(args.content),
                sensitivity=getattr(args, "sensitivity", None),
                **expiry,
            )
            if args.json:
                _emit_json(item)
            else:
                print(f"Updated memory {item['id']}.")
            return 0
        if sub == "delete":
            removed = app.memory.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print("Deleted." if removed else "Memory not found.")
            return 0 if removed else 1
        if sub == "export":
            include_sensitive = getattr(args, "include_sensitive", False)
            if args.out:
                path = app.memory.export_to(
                    args.out, include_sensitive=include_sensitive
                )
                if args.json:
                    _emit_json({"exported_to": str(path)})
                else:
                    print(f"Exported memories to {path}")
            else:
                _emit_json(app.memory.export_data(include_sensitive=include_sensitive))
            return 0
        if sub == "import":
            count = app.memory.import_from(args.file)
            if args.json:
                _emit_json({"imported": count})
            else:
                print(f"Imported {many(count, 'memory item')}.")
            return 0
        return 2
    except (MemoryError, JobError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_conversations(app: SakuraApp, args) -> int:
    try:
        sub = args.conversations_command
        if sub == "list":
            items = app.conversations.list_conversations()
            if args.json:
                _emit_json(items)
            else:
                for item in items:
                    print(f"{item['conversation_id']} messages={item['messages']} last={item['last_at']}")
                if not items:
                    print("No conversations.")
            return 0
        if sub == "show":
            messages = app.conversations.get_messages(args.id)
            if args.json:
                _emit_json(messages)
            else:
                for message in messages:
                    print(f"[{message['created_at']}] {message['role']}: {message['content']}")
            return 0
        if sub == "delete":
            count = app.conversations.delete(args.id)
            if args.json:
                _emit_json({"deleted": count, "conversation_id": args.id})
            else:
                print(f"Deleted {many(count, 'message')}.")
            return 0 if count else 1
        if sub == "export":
            if args.out:
                path = app.conversations.export_to(args.out, args.id)
                if args.json:
                    _emit_json({"exported_to": str(path)})
                else:
                    print(f"Exported conversations to {path}")
            else:
                _emit_json(app.conversations.export_data(args.id))
            return 0
        if sub == "prune":
            if getattr(args, "apply", False) and getattr(args, "dry_run", False):
                print("error: --apply and --dry-run are mutually exclusive", file=sys.stderr)
                return 2
            seconds = parse_duration_seconds(args.older_than)
            cutoff = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(
                timespec="seconds"
            )
            apply = bool(args.apply and not getattr(args, "dry_run", False))
            result = app.conversations.prune_before(cutoff, apply=apply)
            if args.json:
                _emit_json(result)
            else:
                verb = "Deleted" if apply else "Would delete"
                print(
                    f"{verb} {many(result['messages'], 'message')} across "
                    f"{many(result['conversations'], 'conversation')} older than {result['cutoff']}."
                )
                if not apply:
                    print("Dry-run preview; pass --apply to delete.")
            return 0
        return 2
    except (JobError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_data(app: SakuraApp, args) -> int:
    try:
        sub = args.data_command
        apply = bool(getattr(args, "apply", False))
        dry_run = bool(getattr(args, "dry_run", False))
        if apply and dry_run:
            print("error: --apply and --dry-run are mutually exclusive", file=sys.stderr)
            return 2
        if sub == "export":
            recipients = getattr(args, "recipient", None) or []
            encrypt = bool(getattr(args, "encrypt", False))
            if args.out:
                if encrypt and not recipients:
                    raise DataError("--encrypt requires at least one --recipient age1...")
                if recipients and not encrypt:
                    raise DataError("--recipient requires --encrypt")
                bundle = app.data.export_data(
                    include_sensitive=getattr(args, "include_sensitive", False)
                )
                if encrypt:
                    path = app.data.export_to(
                        args.out,
                        include_sensitive=getattr(args, "include_sensitive", False),
                        recipients=recipients,
                    )
                else:
                    path = write_private_json(args.out, bundle)
                payload = {
                    "exported_to": str(path),
                    "schema_version": bundle["schema_version"],
                    "memories": len(bundle["memories"]),
                    "conversations": len(bundle["conversations"]),
                    "contacts": len(bundle["contacts"]),
                    "drafts": len(bundle["drafts"]),
                    "waiting": len(bundle["waiting"]),
                    "commitments": len(bundle["commitments"]),
                    "renewals": len(bundle["renewals"]),
                    "mail": len(bundle["mail"]),
                    "captures": len(bundle["captures"]),
                    "expenses": len(bundle["expenses"]),
                    "watched_folders": len(bundle["watched_folders"]),
                    "watched_files": len(bundle["watched_files"]),
                    "watcher_events": len(bundle["watcher_events"]),
                    "goals": len(bundle["goals"]),
                    "wellbeing": len(bundle["wellbeing"]),
                    "voice_memos": len(bundle["voice_memos"]),
                    "omitted_sensitive_memories": bundle["omitted_sensitive_memories"],
                    "omitted_expired_memories": bundle["omitted_expired_memories"],
                }
                if encrypt:
                    payload["encrypted"] = True
                    payload["recipients"] = len(recipients)
                if args.json:
                    _emit_json(payload)
                else:
                    print(
                        f"Exported encrypted data bundle to {path} (age; {many(len(recipients), 'recipient')})"
                        if encrypt else f"Exported data bundle to {path}"
                    )
            else:
                if encrypt:
                    raise DataError("--encrypt requires --out FILE")
                if recipients:
                    raise DataError("--recipient requires --encrypt")
                _emit_json(
                    app.data.export_data(
                        include_sensitive=getattr(args, "include_sensitive", False)
                    )
                )
            return 0
        if sub == "restore":
            result = app.data.restore_from(
                args.file,
                apply=apply and not dry_run,
                replace=bool(args.replace),
                confirm_replace=bool(args.confirm_replace),
                identity=getattr(args, "identity", None),
            )
            if args.json:
                _emit_json(result)
            else:
                state = "Applied" if result["applied"] else "Dry-run preview"
                print(f"{state} restore ({result['mode']}) from {result['file']}.")
                if result.get("encrypted"):
                    print("  encrypted: age")
                print(
                    f"  memories: add {result['memories']['to_add']}, "
                    f"skip existing {result['memories']['skipped_existing']}"
                )
                print(
                    f"  conversations: add {result['conversations']['to_add']}, "
                    f"skip existing {result['conversations']['skipped_existing']} "
                    f"({many(result['conversations']['messages_to_add'], 'message')})"
                )
                print(
                    f"  contacts: add {result['contacts']['to_add']}, "
                    f"skip existing {result['contacts']['skipped_existing']}"
                )
                print(
                    f"  drafts: add {result['drafts']['to_add']}, "
                    f"skip existing {result['drafts']['skipped_existing']}"
                )
                print(
                    f"  waiting: add {result['waiting']['to_add']}, "
                    f"skip existing {result['waiting']['skipped_existing']}"
                )
                print(
                    f"  commitments: add {result['commitments']['to_add']}, "
                    f"skip existing {result['commitments']['skipped_existing']}"
                )
                print(
                    f"  renewals: add {result['renewals']['to_add']}, "
                    f"skip existing {result['renewals']['skipped_existing']}"
                )
                print(
                    f"  mail: add {result['mail']['to_add']}, "
                    f"skip existing {result['mail']['skipped_existing']}"
                )
                print(
                    f"  captures: add {result['captures']['to_add']}, "
                    f"skip existing {result['captures']['skipped_existing']}"
                )
                print(
                    f"  expenses: add {result['expenses']['to_add']}, "
                    f"skip existing {result['expenses']['skipped_existing']}"
                )
                for key, label in (
                    ("watched_folders", "watched folders"),
                    ("watched_files", "watched files"),
                    ("watcher_events", "watcher events"),
                    ("goals", "goals"),
                    ("wellbeing", "wellbeing check-ins"),
                    ("voice_memos", "voice memos"),
                ):
                    print(
                        f"  {label}: add {result[key]['to_add']}, "
                        f"skip existing {result[key]['skipped_existing']}"
                    )
                for warning in result.get("warnings", []):
                    print(f"warning: [{warning['code']}] {warning['message']}")
                if not result["applied"]:
                    print(
                        "No changes made; pass --apply to restore "
                        "(replace also requires --confirm-replace)."
                    )
            return 0
        if sub == "delete":
            result = app.data.delete(args.scope, apply=apply and not dry_run)
            if args.json:
                _emit_json(result)
            else:
                state = "Deleted" if result["applied"] else "Dry-run preview"
                print(
                    f"{state}: scope={result['scope']} memories={result['memories']} "
                    f"conversations={result['conversations']} messages={result['messages']} "
                    f"contacts={result['contacts']} drafts={result['drafts']} "
                    f"waiting={result['waiting']} commitments={result['commitments']} "
                    f"renewals={result['renewals']} mail={result['mail']} "
                    f"captures={result['captures']} expenses={result['expenses']} "
                    f"watchers={result['watchers']} watched_files={result['watched_files']} "
                    f"watcher_events={result['watcher_events']} goals={result['goals']} "
                    f"wellbeing={result['wellbeing']} voice_memos={result['voice_memos']}"
                )
                if not result["applied"]:
                    print("No changes made; pass --apply to delete.")
            return 0
        if sub == "prune":
            result = app.data.prune(apply=apply and not dry_run)
            if args.json:
                _emit_json(result)
            else:
                state = "Applied" if result["applied"] else "Dry-run preview"
                print(f"{state} prune.")
                print(f"  expired memories: {result['memories']['count']}")
                conversations = result["conversations"]
                if conversations.get("enabled"):
                    print(
                        f"  conversations older than {conversations['cutoff']}: "
                        f"{many(conversations['messages'], 'message')} across "
                        f"{many(conversations['conversations'], 'conversation')}"
                    )
                else:
                    print(
                        "  conversation retention: disabled (conversation_retention_days=0); "
                        "use `sakura conversations prune --older-than ...` explicitly."
                    )
                if not result["applied"]:
                    print("No changes made; pass --apply to prune.")
            return 0
        if sub == "verify":
            report = (
                app.data.verify_file(
                    args.file, identity=getattr(args, "identity", None)
                )
                if getattr(args, "file", None)
                else app.data.verify_live()
            )
            if args.json:
                _emit_json(report)
            else:
                print(f"ok: {report['ok']}")
                if report.get("file"):
                    print(f"file: {report['file']}")
                    if report.get("encrypted"):
                        print("encrypted: age")
                    perms = report["checks"]["permissions"]
                    print(
                        f"permissions: mode={perms.get('mode')} "
                        f"expected={perms.get('expected', '0600')} ok={perms['ok']}"
                    )
                    if report.get("summary"):
                        summary = report["summary"]
                        print(
                            f"memories: {summary['memories']} (sensitive={summary['sensitive_memories']})  "
                            f"conversations: {summary['conversations']}  messages: {summary['messages']}  "
                            f"contacts: {summary['contacts']}  drafts: {summary['drafts']}  "
                            f"waiting: {summary['waiting']}  commitments: {summary['commitments']}  "
                            f"renewals: {summary['renewals']}  mail: {summary['mail']}  "
                            f"captures: {summary['captures']}  expenses: {summary['expenses']}  "
                            f"watchers: {summary['watched_folders']}  "
                            f"watched_files: {summary['watched_files']}  "
                            f"watcher_events: {summary['watcher_events']}  "
                            f"goals: {summary['goals']}  wellbeing: {summary['wellbeing']}  "
                            f"voice_memos: {summary['voice_memos']}"
                        )
                else:
                    print(
                        f"database: integrity={report['checks']['database']['integrity']} "
                        f"secure_delete={report['checks']['database']['secure_delete']}  "
                        f"fts_ok={report['checks']['fts']['ok']}"
                    )
                    summary = report["summary"]
                    print(
                        f"memories: total={summary['memories_total']} active={summary['memories_active']} "
                        f"expired={summary['memories_expired']} sensitive={summary['memories_sensitive']}  "
                        f"conversations: {summary['conversations']}  messages: {summary['messages']}  "
                        f"contacts={summary['contacts']}  drafts={summary['drafts']}  "
                        f"waiting={summary['waiting']}  commitments={summary['commitments']}  "
                        f"renewals={summary['renewals']}  mail={summary['mail']}  "
                        f"captures={summary['captures']}  expenses={summary['expenses']}  "
                        f"watchers={summary['watchers']}  watched_files={summary['watched_files']}  "
                        f"watcher_events={summary['watcher_events']}  goals={summary['goals']}  "
                        f"wellbeing={summary['wellbeing']}  voice_memos={summary['voice_memos']}"
                    )
                for error in report.get("errors", []):
                    print(f"  error [{error['code']}]: {error['message']}")
                for warning in report.get("warnings", []):
                    print(f"  warning [{warning['code']}]: {warning['message']}")
            return 0 if report["ok"] else 1
        return 2
    except (DataError, MemoryError, JobError, EncryptionError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
