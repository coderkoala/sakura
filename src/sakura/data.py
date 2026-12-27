"""Private data lifecycle: memory/conversation bundle export, restore, prune, delete, verify.

Bundles are versioned JSON with a canonical SHA-256 integrity digest. Sensitive memories
are excluded unless explicitly requested. Restore defaults to a read-only preview; merge
skips existing memories/conversations, while replace requires `--confirm-replace`.
Explicit deletes/prunes use SQLite secure_delete + VACUUM.
"""

import hashlib
import hmac
import json
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .audit import AuditLog
from .captures import (
    CaptureError,
    CaptureStore,
    normalize_capture_entry,
    normalize_expense_entry,
)
from .commitments import (
    CommitmentError,
    CommitmentStore,
    normalize_commitment_entry,
)
from .contacts import ContactError, ContactStore, normalize_contact_entry
from .conversations import ConversationError, ConversationStore
from .db import Database, utc_now
from .drafts import DraftError, DraftStore, normalize_draft_entry
from .mail import MailError, MailStore, normalize_mail_entry
from .memory import MemoryError, MemoryStore
from .renewals import RenewalError, RenewalStore, normalize_renewal_entry
from .waiting import WaitingError, WaitingStore, normalize_waiting_entry
from .watchers import (
    WatcherError,
    WatcherStore,
    normalize_watcher_entry,
    normalize_watcher_event_entry,
    normalize_watched_file_entry,
)
from .goals import GoalError, GoalStore, normalize_goal_entry
from .wellbeing import WellbeingError, WellbeingStore, normalize_checkin_entry
from .records import RecordError, RecordStore, normalize_record_entry, record_key
from .voice import VoiceError, VoiceStore, normalize_voice_entry
from .encryption import EncryptionError, decrypt_text, encrypt_text, is_age_file
from .pages import forget
from .privacy import (
    file_mode,
    is_owner_only,
    mode_string,
    write_private_json,
)

DATA_EXPORT_SCHEMA = "sakura.data-export/v12"
DATA_EXPORT_SCHEMAS = (
    "sakura.data-export/v1",
    "sakura.data-export/v2",
    "sakura.data-export/v3",
    "sakura.data-export/v4",
    "sakura.data-export/v5",
    "sakura.data-export/v6",
    "sakura.data-export/v7",
    "sakura.data-export/v8",
    "sakura.data-export/v9",
    "sakura.data-export/v10",
    "sakura.data-export/v11",
    "sakura.data-export/v12",
)


class DataError(ValueError):
    def __init__(self, message: str, *, code: str = "data_error"):
        super().__init__(message)
        self.code = code


def _bundle_digest(bundle: dict[str, Any]) -> str:
    body = {key: value for key, value in bundle.items() if key != "integrity"}
    canonical = json.dumps(
        body, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _memory_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("scope"),
        entry.get("project_path"),
        entry.get("content"),
        entry.get("sensitivity", "normal"),
        entry.get("expires_at"),
    )


def _contact_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(
        tuple(entry.get(key) or []) if key in ("aliases", "emails", "phones", "tags") else entry.get(key)
        for key in (
            "name", "aliases", "emails", "phones", "org", "role", "how_met", "notes",
            "timezone", "language", "reply_latency_hours", "last_contacted", "birthday",
            "cadence_weeks", "tags", "vip",
        )
    )


def _draft_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        tuple(entry.get("to") or []),
        tuple(entry.get("cc") or []),
        tuple(entry.get("bcc") or []),
        entry.get("subject"),
        entry.get("body"),
        tuple(entry.get("attachments") or []),
        entry.get("in_reply_to"),
        bool(entry.get("reply_all")),
    )


def _waiting_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("person"),
        entry.get("question"),
        entry.get("sent_at"),
        entry.get("expected_by"),
        entry.get("channel"),
        entry.get("note"),
        entry.get("state"),
        entry.get("answered_at"),
    )


def _commitment_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("task"),
        entry.get("due_date"),
        entry.get("due_text"),
        entry.get("text"),
        entry.get("direction"),
        entry.get("source"),
        entry.get("status"),
    )


def _renewal_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("item"),
        entry.get("kind"),
        entry.get("expires_on"),
        entry.get("lead_days"),
        entry.get("reference"),
        entry.get("file_path"),
        entry.get("notes"),
    )


def _mail_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("message_id"),
        entry.get("thread_id"),
        entry.get("mailbox"),
        entry.get("from_name"),
        entry.get("from_email"),
        tuple(entry.get("to") or []),
        tuple(entry.get("cc") or []),
        entry.get("subject"),
        entry.get("body"),
        entry.get("received_at"),
        entry.get("in_reply_to"),
        bool(entry.get("unread")),
        entry.get("manual_category"),
        entry.get("source"),
    )


def _capture_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("text"),
        entry.get("source"),
        entry.get("state"),
        entry.get("suggested_destination"),
        json.dumps(entry.get("suggested_fields") or {}, sort_keys=True, ensure_ascii=False),
        entry.get("destination"),
        json.dumps(entry.get("fields") or {}, sort_keys=True, ensure_ascii=False),
        entry.get("target_ref"),
        entry.get("triaged_at"),
    )


def _expense_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("capture_id"),
        entry.get("amount"),
        entry.get("currency"),
        entry.get("note"),
        entry.get("spent_on"),
        entry.get("source"),
    )


def _watcher_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (entry.get("name"),)


def _watched_file_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (entry.get("folder"), entry.get("rel_path"))


def _watcher_event_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("folder"),
        entry.get("kind"),
        entry.get("rel_path"),
        entry.get("path"),
        entry.get("size"),
        entry.get("mtime_ns"),
        entry.get("detected_at"),
        entry.get("state"),
        entry.get("note"),
    )


def _goal_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("title"),
        entry.get("area"),
        entry.get("horizon"),
        entry.get("target_date"),
        entry.get("created_at"),
    )


def _wellbeing_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (entry.get("date"),)


def _voice_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("source"),
        entry.get("recorded_at"),
        entry.get("transcript"),
    )


class DataManager:
    def __init__(
        self,
        db: Database,
        paths,
        memory: MemoryStore,
        conversations: ConversationStore,
        audit: AuditLog,
        *,
        contacts: ContactStore | None = None,
        drafts: DraftStore | None = None,
        waiting: WaitingStore | None = None,
        commitments: CommitmentStore | None = None,
        renewals: RenewalStore | None = None,
        mail: MailStore | None = None,
        captures: CaptureStore | None = None,
        watchers: WatcherStore | None = None,
        goals: GoalStore | None = None,
        wellbeing: WellbeingStore | None = None,
        records: RecordStore | None = None,
        voice: VoiceStore | None = None,
        conversation_retention_days: int = 0,
    ):
        self.db = db
        self.paths = paths
        self.memory = memory
        self.conversations = conversations
        self.audit = audit
        self.contacts = contacts
        self.drafts = drafts
        self.waiting = waiting
        self.commitments = commitments
        self.renewals = renewals
        self.mail = mail
        self.captures = captures
        self.watchers = watchers
        self.goals = goals
        self.wellbeing = wellbeing
        self.records = records
        self.voice = voice
        self.conversation_retention_days = int(conversation_retention_days)

    # ------------------------------------------------------------------
    # export / bundle validation

    def export_data(self, *, include_sensitive: bool = False) -> dict[str, Any]:
        memories = self.memory.export_data(include_sensitive=include_sensitive)
        conversations = self.conversations.export_data()
        contacts = self.contacts.export_data() if self.contacts is not None else []
        drafts = self.drafts.export_data() if self.drafts is not None else []
        waiting = self.waiting.export_data() if self.waiting is not None else []
        commitments = self.commitments.export_data() if self.commitments is not None else []
        renewals = self.renewals.export_data() if self.renewals is not None else []
        mail = self.mail.export_data() if self.mail is not None else []
        captures = self.captures.export_data() if self.captures is not None else []
        expenses = self.captures.export_expenses() if self.captures is not None else []
        watched_folders = self.watchers.export_folders() if self.watchers is not None else []
        watched_files = self.watchers.export_files() if self.watchers is not None else []
        watcher_events = self.watchers.export_events() if self.watchers is not None else []
        goals = self.goals.export_data() if self.goals is not None else []
        wellbeing = self.wellbeing.export_data() if self.wellbeing is not None else []
        records = self.records.export_data() if self.records is not None else []
        voice_memos = self.voice.export_data() if self.voice is not None else []
        bundle: dict[str, Any] = {
            "schema_version": DATA_EXPORT_SCHEMA,
            "exported_at": utc_now(),
            "include_sensitive": bool(include_sensitive),
            "omitted_sensitive_memories": memories["omitted_sensitive"],
            "omitted_expired_memories": memories["omitted_expired"],
            "memories": memories["memories"],
            "conversations": conversations["conversations"],
            "contacts": contacts,
            "drafts": drafts,
            "waiting": waiting,
            "commitments": commitments,
            "renewals": renewals,
            "mail": mail,
            "captures": captures,
            "expenses": expenses,
            "watched_folders": watched_folders,
            "watched_files": watched_files,
            "watcher_events": watcher_events,
            "goals": goals,
            "wellbeing": wellbeing,
            "records": records,
            "voice_memos": voice_memos,
        }
        bundle["integrity"] = {
            "algorithm": "sha256",
            "digest": _bundle_digest(bundle),
        }
        return bundle

    def export_to(
        self,
        path: str | Path,
        *,
        include_sensitive: bool = False,
        recipients: list[str] | tuple[str, ...] | None = None,
    ) -> Path:
        bundle = self.export_data(include_sensitive=include_sensitive)
        if recipients is not None:
            text = json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"
            return encrypt_text(text, path, recipients)
        return write_private_json(path, bundle)

    def _validate_bundle(self, payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise DataError("data export must be a JSON object", code="backup_schema")
        schema_version = payload.get("schema_version")
        if schema_version not in DATA_EXPORT_SCHEMAS:
            raise DataError(
                f"unsupported data export schema: {schema_version!r}",
                code="backup_schema",
            )
        integrity = payload.get("integrity")
        if (
            not isinstance(integrity, dict)
            or integrity.get("algorithm") != "sha256"
            or not isinstance(integrity.get("digest"), str)
        ):
            raise DataError("data export is missing its SHA-256 integrity digest", code="backup_integrity")
        expected = _bundle_digest(payload)
        if not hmac.compare_digest(expected, integrity["digest"].lower()):
            raise DataError("data export checksum mismatch (file was modified or corrupt)", code="backup_checksum")
        memories_raw = payload.get("memories")
        conversations_raw = payload.get("conversations")
        if not isinstance(memories_raw, list) or not isinstance(conversations_raw, list):
            raise DataError("data export requires memories and conversations lists", code="backup_invalid_entry")
        try:
            memories = [
                self.memory.normalize_entry(
                    raw, default_source="export", require_timestamps=True
                )
                for raw in memories_raw
            ]
        except MemoryError as exc:
            raise DataError(f"invalid memory entry: {exc}", code="backup_invalid_entry") from exc
        conversations: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        try:
            for raw in conversations_raw:
                normalized = self.conversations.normalize_conversation_entry(raw)
                if normalized["conversation_id"] in seen_ids:
                    raise DataError(
                        f"duplicate conversation_id in bundle: {normalized['conversation_id']}",
                        code="backup_invalid_entry",
                    )
                seen_ids.add(normalized["conversation_id"])
                conversations.append(normalized)
        except ConversationError as exc:
            raise DataError(f"invalid conversation entry: {exc}", code="backup_invalid_entry") from exc
        contacts_raw = payload.get("contacts", [])
        if not isinstance(contacts_raw, list):
            raise DataError("data export contacts must be a list", code="backup_invalid_entry")
        try:
            contacts = [
                normalize_contact_entry(raw, require_timestamps=True)
                for raw in contacts_raw
            ]
        except ContactError as exc:
            raise DataError(f"invalid contact entry: {exc}", code="backup_invalid_entry") from exc
        drafts_raw = payload.get("drafts", [])
        if not isinstance(drafts_raw, list):
            raise DataError("data export drafts must be a list", code="backup_invalid_entry")
        try:
            drafts = [
                normalize_draft_entry(raw, require_timestamps=True)
                for raw in drafts_raw
            ]
        except DraftError as exc:
            raise DataError(f"invalid draft entry: {exc}", code="backup_invalid_entry") from exc
        waiting_raw = payload.get("waiting", [])
        if not isinstance(waiting_raw, list):
            raise DataError("data export waiting must be a list", code="backup_invalid_entry")
        try:
            waiting = [normalize_waiting_entry(raw, require_timestamps=True) for raw in waiting_raw]
        except WaitingError as exc:
            raise DataError(f"invalid waiting entry: {exc}", code="backup_invalid_entry") from exc
        commitments_raw = payload.get("commitments", [])
        if not isinstance(commitments_raw, list):
            raise DataError("data export commitments must be a list", code="backup_invalid_entry")
        try:
            commitments = [
                normalize_commitment_entry(raw, require_timestamps=True)
                for raw in commitments_raw
            ]
        except CommitmentError as exc:
            raise DataError(f"invalid commitment entry: {exc}", code="backup_invalid_entry") from exc
        renewals_raw = payload.get("renewals", [])
        if not isinstance(renewals_raw, list):
            raise DataError("data export renewals must be a list", code="backup_invalid_entry")
        try:
            renewals = [
                normalize_renewal_entry(raw, require_timestamps=True)
                for raw in renewals_raw
            ]
        except RenewalError as exc:
            raise DataError(f"invalid renewal entry: {exc}", code="backup_invalid_entry") from exc
        mail_raw = payload.get("mail", [])
        if not isinstance(mail_raw, list):
            raise DataError("data export mail must be a list", code="backup_invalid_entry")
        try:
            mail_items = [
                normalize_mail_entry(raw, require_timestamps=True) for raw in mail_raw
            ]
        except MailError as exc:
            raise DataError(f"invalid mail entry: {exc}", code="backup_invalid_entry") from exc
        captures_raw = payload.get("captures", [])
        if not isinstance(captures_raw, list):
            raise DataError("data export captures must be a list", code="backup_invalid_entry")
        try:
            captures = [
                normalize_capture_entry(raw, require_timestamps=True) for raw in captures_raw
            ]
        except CaptureError as exc:
            raise DataError(f"invalid capture entry: {exc}", code="backup_invalid_entry") from exc
        expenses_raw = payload.get("expenses", [])
        if not isinstance(expenses_raw, list):
            raise DataError("data export expenses must be a list", code="backup_invalid_entry")
        try:
            expenses = [
                normalize_expense_entry(raw, require_timestamps=True) for raw in expenses_raw
            ]
        except CaptureError as exc:
            raise DataError(f"invalid expense entry: {exc}", code="backup_invalid_entry") from exc
        watched_folders_raw = payload.get("watched_folders", [])
        if not isinstance(watched_folders_raw, list):
            raise DataError("data export watched_folders must be a list", code="backup_invalid_entry")
        try:
            watched_folders = [
                normalize_watcher_entry(raw, require_timestamps=True) for raw in watched_folders_raw
            ]
        except WatcherError as exc:
            raise DataError(f"invalid watched folder entry: {exc}", code="backup_invalid_entry") from exc
        watched_files_raw = payload.get("watched_files", [])
        if not isinstance(watched_files_raw, list):
            raise DataError("data export watched_files must be a list", code="backup_invalid_entry")
        try:
            watched_files = [
                normalize_watched_file_entry(raw, require_timestamps=True) for raw in watched_files_raw
            ]
        except WatcherError as exc:
            raise DataError(f"invalid watched file entry: {exc}", code="backup_invalid_entry") from exc
        watcher_events_raw = payload.get("watcher_events", [])
        if not isinstance(watcher_events_raw, list):
            raise DataError("data export watcher_events must be a list", code="backup_invalid_entry")
        try:
            watcher_events = [
                normalize_watcher_event_entry(raw, require_timestamps=True)
                for raw in watcher_events_raw
            ]
        except WatcherError as exc:
            raise DataError(f"invalid watcher event entry: {exc}", code="backup_invalid_entry") from exc
        folder_names = {entry["name"] for entry in watched_folders}
        if len(folder_names) != len(watched_folders):
            raise DataError("duplicate watched folder name in bundle", code="backup_invalid_entry")
        for entry in watched_files:
            if entry["folder"] not in folder_names:
                raise DataError(
                    f"watched file references an unknown folder: {entry['folder']!r}",
                    code="backup_invalid_entry",
                )
        for entry in watcher_events:
            if entry["folder"] not in folder_names:
                raise DataError(
                    f"watcher event references an unknown folder: {entry['folder']!r}",
                    code="backup_invalid_entry",
                )
        goals_raw = payload.get("goals", [])
        if not isinstance(goals_raw, list):
            raise DataError("data export goals must be a list", code="backup_invalid_entry")
        try:
            goals = [normalize_goal_entry(raw, require_timestamps=True) for raw in goals_raw]
        except GoalError as exc:
            raise DataError(f"invalid goal entry: {exc}", code="backup_invalid_entry") from exc
        wellbeing_raw = payload.get("wellbeing", [])
        if not isinstance(wellbeing_raw, list):
            raise DataError("data export wellbeing must be a list", code="backup_invalid_entry")
        try:
            wellbeing = [
                normalize_checkin_entry(raw, require_timestamps=True) for raw in wellbeing_raw
            ]
        except WellbeingError as exc:
            raise DataError(f"invalid wellbeing entry: {exc}", code="backup_invalid_entry") from exc
        if len({entry["date"] for entry in wellbeing}) != len(wellbeing):
            raise DataError("duplicate wellbeing check-in date in bundle", code="backup_invalid_entry")
        records_raw = payload.get("records", [])
        if not isinstance(records_raw, list):
            raise DataError("data export records must be a list", code="backup_invalid_entry")
        try:
            records = [normalize_record_entry(raw) for raw in records_raw]
        except RecordError as exc:
            raise DataError(f"invalid record: {exc}", code="backup_invalid_entry") from exc
        if len({record_key(entry) for entry in records}) != len(records):
            raise DataError("duplicate record in bundle", code="backup_invalid_entry")
        voice_raw = payload.get("voice_memos", [])
        if not isinstance(voice_raw, list):
            raise DataError("data export voice_memos must be a list", code="backup_invalid_entry")
        try:
            voice_memos = [
                normalize_voice_entry(raw, require_timestamps=True) for raw in voice_raw
            ]
        except VoiceError as exc:
            raise DataError(f"invalid voice memo entry: {exc}", code="backup_invalid_entry") from exc
        if len({_voice_key(entry) for entry in voice_memos}) != len(voice_memos):
            raise DataError("duplicate voice memo in bundle", code="backup_invalid_entry")
        return {
            "schema_version": schema_version,
            "exported_at": payload.get("exported_at"),
            "include_sensitive": bool(payload.get("include_sensitive", False)),
            "omitted_sensitive_memories": int(payload.get("omitted_sensitive_memories") or 0),
            "omitted_expired_memories": int(payload.get("omitted_expired_memories") or 0),
            "memories": memories,
            "conversations": conversations,
            "contacts": contacts,
            "drafts": drafts,
            "waiting": waiting,
            "commitments": commitments,
            "renewals": renewals,
            "mail": mail_items,
            "captures": captures,
            "expenses": expenses,
            "watched_folders": watched_folders,
            "watched_files": watched_files,
            "watcher_events": watcher_events,
            "goals": goals,
            "wellbeing": wellbeing,
            "records": records,
            "voice_memos": voice_memos,
        }

    def _load_bundle_file(self, path: str | Path) -> dict[str, Any]:
        p = Path(path).expanduser()
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except OSError as exc:
            raise DataError(f"could not read data export {p}: {exc}", code="backup_unreadable") from exc
        except json.JSONDecodeError as exc:
            raise DataError(f"data export {p} is not valid JSON", code="backup_invalid_json") from exc
        return self._validate_bundle(payload)

    # ------------------------------------------------------------------
    # restore

    def restore_from(
        self,
        path: str | Path,
        *,
        apply: bool = False,
        replace: bool = False,
        confirm_replace: bool = False,
        identity: str | Path | None = None,
    ) -> dict[str, Any]:
        p = Path(path).expanduser()
        warnings: list[dict[str, str]] = []
        try:
            mode = file_mode(p)
            if not is_owner_only(mode):
                warnings.append(
                    {
                        "code": "backup_permissions",
                        "message": f"backup file has mode {mode_string(mode)}; expected owner-only 0600",
                    }
                )
        except OSError:
            pass
        encrypted = is_age_file(p)
        if encrypted:
            if identity is None:
                raise DataError(
                    f"data export {p} is age-encrypted; pass --identity PATH to restore",
                    code="backup_encrypted",
                )
            try:
                raw_text = decrypt_text(p, identity)
            except EncryptionError as exc:
                raise DataError(f"could not decrypt data export: {exc}", code="backup_decrypt") from exc
            try:
                payload = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                raise DataError("data export is not valid JSON", code="backup_invalid_json") from exc
            validated = self._validate_bundle(payload)
        else:
            validated = self._load_bundle_file(p)
        if apply and replace and not confirm_replace:
            raise DataError(
                "replace restore requires --confirm-replace in addition to --replace --apply",
                code="replace_confirmation_required",
            )
        memories = validated["memories"]
        conversations = validated["conversations"]
        contacts = validated["contacts"]
        drafts = validated["drafts"]
        waiting_items = validated["waiting"]
        commitments = validated["commitments"]
        renewals = validated["renewals"]
        mail_items = validated["mail"]
        captures = validated["captures"]
        expenses = validated["expenses"]
        watched_folders = validated["watched_folders"]
        watched_files = validated["watched_files"]
        watcher_events = validated["watcher_events"]
        goals = validated["goals"]
        wellbeing = validated["wellbeing"]
        records = validated["records"]
        voice_memos = validated["voice_memos"]

        existing_memory_keys = {
            _memory_key(item)
            for item in self.memory.list(
                include_expired=True, include_sensitive=True, reveal_sensitive=True
            )
        }
        existing_conversation_ids = {
            item["conversation_id"]
            for item in self.conversations.list_conversations(limit=100000)
        }
        existing_contact_keys = (
            {_contact_key(entry) for entry in self.contacts.export_data()}
            if self.contacts is not None
            else set()
        )
        existing_draft_keys = (
            {_draft_key(entry) for entry in self.drafts.export_data()}
            if self.drafts is not None
            else set()
        )
        existing_waiting_keys = (
            {_waiting_key(entry) for entry in self.waiting.export_data()}
            if self.waiting is not None
            else set()
        )
        existing_commitment_keys = (
            {_commitment_key(entry) for entry in self.commitments.export_data()}
            if self.commitments is not None
            else set()
        )
        existing_renewal_keys = (
            {_renewal_key(entry) for entry in self.renewals.export_data()}
            if self.renewals is not None
            else set()
        )
        existing_mail_keys = (
            {_mail_key(entry) for entry in self.mail.export_data()}
            if self.mail is not None
            else set()
        )
        existing_capture_keys = (
            {_capture_key(entry) for entry in self.captures.export_data()}
            if self.captures is not None
            else set()
        )
        existing_expense_keys = (
            {_expense_key(entry) for entry in self.captures.export_expenses()}
            if self.captures is not None
            else set()
        )
        existing_watcher_keys = (
            {_watcher_key(entry) for entry in self.watchers.export_folders()}
            if self.watchers is not None
            else set()
        )
        existing_watched_file_keys = (
            {_watched_file_key(entry) for entry in self.watchers.export_files()}
            if self.watchers is not None
            else set()
        )
        existing_watcher_event_keys = (
            {_watcher_event_key(entry) for entry in self.watchers.export_events()}
            if self.watchers is not None
            else set()
        )
        existing_goal_keys = (
            {_goal_key(entry) for entry in self.goals.export_data()}
            if self.goals is not None
            else set()
        )
        existing_record_keys = {record_key(entry) for entry in self.records.export_data()} if self.records is not None else set()
        existing_wellbeing_keys = (
            {_wellbeing_key(entry) for entry in self.wellbeing.export_data()}
            if self.wellbeing is not None
            else set()
        )
        existing_voice_keys = (
            {_voice_key(entry) for entry in self.voice.export_data()}
            if self.voice is not None
            else set()
        )
        if replace:
            memories_to_add = list(memories)
            conversations_to_add = list(conversations)
            contacts_to_add = list(contacts)
            drafts_to_add = list(drafts)
            waiting_to_add = list(waiting_items)
            commitments_to_add = list(commitments)
            renewals_to_add = list(renewals)
            mail_to_add = list(mail_items)
            captures_to_add = list(captures)
            expenses_to_add = list(expenses)
            watched_folders_to_add = list(watched_folders)
            watched_files_to_add = list(watched_files)
            watcher_events_to_add = list(watcher_events)
            goals_to_add = list(goals)
            wellbeing_to_add = list(wellbeing)
            records_to_add = list(records)
            voice_to_add = list(voice_memos)
        else:
            memories_to_add = [
                entry for entry in memories if _memory_key(entry) not in existing_memory_keys
            ]
            conversations_to_add = [
                entry
                for entry in conversations
                if entry["conversation_id"] not in existing_conversation_ids
            ]
            contacts_to_add = [
                entry for entry in contacts if _contact_key(entry) not in existing_contact_keys
            ]
            drafts_to_add = [
                entry for entry in drafts if _draft_key(entry) not in existing_draft_keys
            ]
            waiting_to_add = [
                entry for entry in waiting_items if _waiting_key(entry) not in existing_waiting_keys
            ]
            commitments_to_add = [
                entry for entry in commitments if _commitment_key(entry) not in existing_commitment_keys
            ]
            renewals_to_add = [
                entry for entry in renewals if _renewal_key(entry) not in existing_renewal_keys
            ]
            mail_to_add = [
                entry for entry in mail_items
                if _mail_key(entry) not in existing_mail_keys
                and (self.mail is None or self.mail.find_by_message_id(entry["message_id"]) is None)
            ]
            captures_to_add = [
                entry for entry in captures if _capture_key(entry) not in existing_capture_keys
            ]
            expenses_to_add = [
                entry for entry in expenses if _expense_key(entry) not in existing_expense_keys
            ]
            watched_folders_to_add = [
                entry for entry in watched_folders if _watcher_key(entry) not in existing_watcher_keys
            ]
            added_folder_names = existing_watcher_keys | {_watcher_key(entry) for entry in watched_folders_to_add}
            watched_files_to_add = [
                entry for entry in watched_files
                if _watched_file_key(entry) not in existing_watched_file_keys
                and (entry["folder"],) in added_folder_names
            ]
            watcher_events_to_add = [
                entry for entry in watcher_events
                if _watcher_event_key(entry) not in existing_watcher_event_keys
                and (entry["folder"],) in added_folder_names
            ]
            goals_to_add = [
                entry for entry in goals if _goal_key(entry) not in existing_goal_keys
            ]
            records_to_add = [entry for entry in records if record_key(entry) not in existing_record_keys]
            wellbeing_to_add = [
                entry for entry in wellbeing if _wellbeing_key(entry) not in existing_wellbeing_keys
            ]
            voice_to_add = [
                entry for entry in voice_memos if _voice_key(entry) not in existing_voice_keys
            ]
        messages_to_add = sum(len(conv["messages"]) for conv in conversations_to_add)
        result: dict[str, Any] = {
            "file": str(p),
            "schema_version": validated["schema_version"],
            "mode": "replace" if replace else "merge",
            "encrypted": encrypted,
            "applied": False,
            "include_sensitive": validated["include_sensitive"],
            "omitted_sensitive_memories": validated["omitted_sensitive_memories"],
            "omitted_expired_memories": validated["omitted_expired_memories"],
            "memories": {
                "in_bundle": len(memories),
                "to_add": len(memories_to_add),
                "skipped_existing": len(memories) - len(memories_to_add),
            },
            "conversations": {
                "in_bundle": len(conversations),
                "to_add": len(conversations_to_add),
                "skipped_existing": len(conversations) - len(conversations_to_add),
                "messages_to_add": messages_to_add,
            },
            "contacts": {
                "in_bundle": len(contacts),
                "to_add": len(contacts_to_add),
                "skipped_existing": len(contacts) - len(contacts_to_add),
            },
            "drafts": {
                "in_bundle": len(drafts),
                "to_add": len(drafts_to_add),
                "skipped_existing": len(drafts) - len(drafts_to_add),
            },
            "waiting": {
                "in_bundle": len(waiting_items),
                "to_add": len(waiting_to_add),
                "skipped_existing": len(waiting_items) - len(waiting_to_add),
            },
            "commitments": {
                "in_bundle": len(commitments),
                "to_add": len(commitments_to_add),
                "skipped_existing": len(commitments) - len(commitments_to_add),
            },
            "renewals": {
                "in_bundle": len(renewals),
                "to_add": len(renewals_to_add),
                "skipped_existing": len(renewals) - len(renewals_to_add),
            },
            "mail": {
                "in_bundle": len(mail_items),
                "to_add": len(mail_to_add),
                "skipped_existing": len(mail_items) - len(mail_to_add),
            },
            "captures": {
                "in_bundle": len(captures),
                "to_add": len(captures_to_add),
                "skipped_existing": len(captures) - len(captures_to_add),
            },
            "expenses": {
                "in_bundle": len(expenses),
                "to_add": len(expenses_to_add),
                "skipped_existing": len(expenses) - len(expenses_to_add),
            },
            "watched_folders": {
                "in_bundle": len(watched_folders),
                "to_add": len(watched_folders_to_add),
                "skipped_existing": len(watched_folders) - len(watched_folders_to_add),
            },
            "watched_files": {
                "in_bundle": len(watched_files),
                "to_add": len(watched_files_to_add),
                "skipped_existing": len(watched_files) - len(watched_files_to_add),
            },
            "watcher_events": {
                "in_bundle": len(watcher_events),
                "to_add": len(watcher_events_to_add),
                "skipped_existing": len(watcher_events) - len(watcher_events_to_add),
            },
            "goals": {
                "in_bundle": len(goals),
                "to_add": len(goals_to_add),
                "skipped_existing": len(goals) - len(goals_to_add),
            },
            "records": {
                "in_bundle": len(records),
                "to_add": len(records_to_add),
                "skipped_existing": len(records) - len(records_to_add),
            },
            "wellbeing": {
                "in_bundle": len(wellbeing),
                "to_add": len(wellbeing_to_add),
                "skipped_existing": len(wellbeing) - len(wellbeing_to_add),
            },
            "voice_memos": {
                "in_bundle": len(voice_memos),
                "to_add": len(voice_to_add),
                "skipped_existing": len(voice_memos) - len(voice_to_add),
            },
            "warnings": warnings,
        }
        if not apply:
            return result
        if contacts_to_add and self.contacts is None:
            raise DataError("contact store is not available", code="backup_invalid_entry")
        if drafts_to_add and self.drafts is None:
            raise DataError("draft store is not available", code="backup_invalid_entry")
        if waiting_to_add and self.waiting is None:
            raise DataError("waiting store is not available", code="backup_invalid_entry")
        if commitments_to_add and self.commitments is None:
            raise DataError("commitment store is not available", code="backup_invalid_entry")
        if renewals_to_add and self.renewals is None:
            raise DataError("renewal store is not available", code="backup_invalid_entry")
        if mail_to_add and self.mail is None:
            raise DataError("mail store is not available", code="backup_invalid_entry")
        if (captures_to_add or expenses_to_add) and self.captures is None:
            raise DataError("capture store is not available", code="backup_invalid_entry")
        if (watched_folders_to_add or watched_files_to_add or watcher_events_to_add) and self.watchers is None:
            raise DataError("watcher store is not available", code="backup_invalid_entry")
        if goals_to_add and self.goals is None:
            raise DataError("goal store is not available", code="backup_invalid_entry")
        if records_to_add and self.records is None:
            raise DataError("record store is not available", code="backup_invalid_entry")
        if wellbeing_to_add and self.wellbeing is None:
            raise DataError("wellbeing store is not available", code="backup_invalid_entry")
        if voice_to_add and self.voice is None:
            raise DataError("voice store is not available", code="backup_invalid_entry")

        try:
            if replace:
                self.db.conn.execute("DELETE FROM conversations")
                self.db.conn.execute("DELETE FROM memories")
                self.db.conn.execute("DELETE FROM contacts")
                self.db.conn.execute("DELETE FROM drafts")
                self.db.conn.execute("DELETE FROM waiting_items")
                self.db.conn.execute("DELETE FROM commitments")
                self.db.conn.execute("DELETE FROM renewals")
                self.db.conn.execute("DELETE FROM mail_messages")
                self.db.conn.execute("DELETE FROM captures")
                self.db.conn.execute("DELETE FROM expenses")
                self.db.conn.execute("DELETE FROM watcher_events")
                self.db.conn.execute("DELETE FROM watched_files")
                self.db.conn.execute("DELETE FROM watched_folders")
                self.db.conn.execute("DELETE FROM goals")
                self.db.conn.execute("DELETE FROM wellbeing_checkins")
                self.db.conn.execute("DELETE FROM record_log")
                self.db.conn.execute("DELETE FROM records")
                self.db.conn.execute("DELETE FROM voice_memos")
            for entry in memories_to_add:
                self.db.conn.execute(
                    """INSERT INTO memories(
                           scope, project_path, content, created_at, updated_at,
                           source, sensitivity, expires_at
                       ) VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        entry["scope"],
                        entry["project_path"],
                        entry["content"],
                        entry["created_at"],
                        entry["updated_at"],
                        entry["source"],
                        entry["sensitivity"],
                        entry["expires_at"],
                    ),
                )
            for conversation in conversations_to_add:
                for message in conversation["messages"]:
                    self.db.conn.execute(
                        """INSERT INTO conversations(
                               conversation_id, role, content, created_at, metadata_json
                           ) VALUES(?,?,?,?,?)""",
                        (
                            conversation["conversation_id"],
                            message["role"],
                            message["content"],
                            message["created_at"],
                            message["metadata_json"],
                        ),
                    )
            for entry in contacts_to_add:
                assert self.contacts is not None
                self.contacts.insert_normalized(entry, commit=False)
            for entry in drafts_to_add:
                assert self.drafts is not None
                self.drafts.insert_normalized(entry, commit=False)
            for entry in waiting_to_add:
                assert self.waiting is not None
                self.waiting.insert_normalized(entry, commit=False)
            for entry in commitments_to_add:
                assert self.commitments is not None
                self.commitments.insert_normalized(entry, commit=False)
            for entry in renewals_to_add:
                assert self.renewals is not None
                self.renewals.insert_normalized(entry, commit=False)
            for entry in mail_to_add:
                assert self.mail is not None
                self.mail.insert_normalized(entry, commit=False)
            for entry in captures_to_add:
                assert self.captures is not None
                self.captures.insert_normalized(entry, commit=False)
            for entry in expenses_to_add:
                assert self.captures is not None
                self.captures.insert_expense_normalized(entry, commit=False)
            for entry in watched_folders_to_add:
                assert self.watchers is not None
                self.watchers.insert_normalized(entry, commit=False)
            for entry in watched_files_to_add:
                assert self.watchers is not None
                self.watchers.insert_file_normalized(entry, commit=False)
            for entry in watcher_events_to_add:
                assert self.watchers is not None
                self.watchers.insert_event_normalized(entry, commit=False)
            for entry in goals_to_add:
                assert self.goals is not None
                self.goals.insert_normalized(entry, commit=False)
            for entry in wellbeing_to_add:
                assert self.wellbeing is not None
                self.wellbeing.insert_normalized(entry, commit=False)
            for entry in records_to_add:
                assert self.records is not None
                self.records.insert_normalized(entry, commit=False)
            for entry in voice_to_add:
                assert self.voice is not None
                self.voice.insert_normalized(entry, commit=False)
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        if replace:
            forget(self)
            self.db.secure_vacuum()
        result["applied"] = True
        result["added"] = {
            "memories": len(memories_to_add),
            "conversations": len(conversations_to_add),
            "messages": messages_to_add,
            "contacts": len(contacts_to_add),
            "drafts": len(drafts_to_add),
            "waiting": len(waiting_to_add),
            "commitments": len(commitments_to_add),
            "renewals": len(renewals_to_add),
            "mail": len(mail_to_add),
            "captures": len(captures_to_add),
            "expenses": len(expenses_to_add),
            "watched_folders": len(watched_folders_to_add),
            "watched_files": len(watched_files_to_add),
            "watcher_events": len(watcher_events_to_add),
            "goals": len(goals_to_add),
            "wellbeing": len(wellbeing_to_add),
            "records": len(records_to_add),
            "voice_memos": len(voice_to_add),
        }
        return result

    # ------------------------------------------------------------------
    # prune / delete

    def prune(self, *, apply: bool = False) -> dict[str, Any]:
        current = datetime.now(timezone.utc)
        memories = self.memory.prune_expired(apply=False, now=current)
        days = self.conversation_retention_days
        if days > 0:
            cutoff = (current - timedelta(days=days)).isoformat(timespec="seconds")
            conversations = self.conversations.prune_before(cutoff, apply=False)
            conversations["enabled"] = True
        else:
            conversations = {
                "enabled": False,
                "cutoff": None,
                "messages": 0,
                "conversations": 0,
                "conversation_ids": [],
                "applied": False,
            }
        if apply:
            if memories["count"]:
                self.memory.prune_expired(apply=True, vacuum=False, now=current)
            if conversations["enabled"] and conversations["messages"]:
                self.conversations.prune_before(conversations["cutoff"], apply=True, vacuum=False)
            if memories["count"] or (
                conversations["enabled"] and conversations["messages"]
            ):
                self.db.secure_vacuum()
            memories["applied"] = True
            conversations["applied"] = bool(conversations["enabled"])
        return {
            "applied": bool(apply),
            "memories": memories,
            "conversations": conversations,
        }

    def delete(self, scope: str, *, apply: bool = False) -> dict[str, Any]:
        if scope not in ("memories", "conversations", "contacts", "drafts", "waiting", "commitments", "renewals", "mail", "captures", "expenses", "watchers", "goals", "wellbeing", "records", "voice", "all"):
            raise DataError("scope must be memories, conversations, contacts, drafts, waiting, commitments, renewals, mail, captures, expenses, watchers, goals, wellbeing, records, voice or all")
        memories_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        )
        conv_row = self.db.conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT conversation_id) FROM conversations"
        ).fetchone()
        messages_count = int(conv_row[0] or 0)
        conversations_count = int(conv_row[1] or 0)
        contacts_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0]
        )
        drafts_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
        )
        waiting_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM waiting_items").fetchone()[0]
        )
        commitments_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM commitments").fetchone()[0]
        )
        renewals_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0]
        )
        mail_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM mail_messages").fetchone()[0]
        )
        captures_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM captures").fetchone()[0]
        )
        expenses_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
        )
        watchers_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM watched_folders").fetchone()[0]
        )
        watched_files_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM watched_files").fetchone()[0]
        )
        watcher_events_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM watcher_events").fetchone()[0]
        )
        goals_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM goals").fetchone()[0]
        )
        records_count = int(self.db.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])
        wellbeing_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM wellbeing_checkins").fetchone()[0]
        )
        voice_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM voice_memos").fetchone()[0]
        )
        result = {
            "scope": scope,
            "applied": False,
            "memories": memories_count if scope in ("memories", "all") else 0,
            "conversations": conversations_count
            if scope in ("conversations", "all")
            else 0,
            "messages": messages_count if scope in ("conversations", "all") else 0,
            "contacts": contacts_count if scope in ("contacts", "all") else 0,
            "drafts": drafts_count if scope in ("drafts", "all") else 0,
            "waiting": waiting_count if scope in ("waiting", "all") else 0,
            "commitments": commitments_count if scope in ("commitments", "all") else 0,
            "renewals": renewals_count if scope in ("renewals", "all") else 0,
            "mail": mail_count if scope in ("mail", "all") else 0,
            "captures": captures_count if scope in ("captures", "all") else 0,
            "expenses": expenses_count if scope in ("expenses", "all") else 0,
            "watchers": watchers_count if scope in ("watchers", "all") else 0,
            "watched_files": watched_files_count if scope in ("watchers", "all") else 0,
            "watcher_events": watcher_events_count if scope in ("watchers", "all") else 0,
            "goals": goals_count if scope in ("goals", "all") else 0,
            "wellbeing": wellbeing_count if scope in ("wellbeing", "all") else 0,
            "records": records_count if scope in ("records", "all") else 0,
            "voice_memos": voice_count if scope in ("voice", "all") else 0,
        }
        if apply:
            try:
                if scope in ("memories", "all"):
                    self.db.conn.execute("DELETE FROM memories")
                if scope in ("conversations", "all"):
                    self.db.conn.execute("DELETE FROM conversations")
                if scope in ("contacts", "all"):
                    self.db.conn.execute("DELETE FROM contacts")
                if scope in ("drafts", "all"):
                    self.db.conn.execute("DELETE FROM drafts")
                if scope in ("waiting", "all"):
                    self.db.conn.execute("DELETE FROM waiting_items")
                if scope in ("commitments", "all"):
                    self.db.conn.execute("DELETE FROM commitments")
                if scope in ("renewals", "all"):
                    self.db.conn.execute("DELETE FROM renewals")
                if scope in ("mail", "all"):
                    self.db.conn.execute("DELETE FROM mail_messages")
                    self.db.conn.execute("DELETE FROM session_state WHERE key LIKE 'mail.%'")
                if scope in ("captures", "all"):
                    self.db.conn.execute("DELETE FROM captures")
                if scope in ("expenses", "all"):
                    self.db.conn.execute("DELETE FROM expenses")
                if scope in ("watchers", "all"):
                    self.db.conn.execute("DELETE FROM watcher_events")
                    self.db.conn.execute("DELETE FROM watched_files")
                    self.db.conn.execute("DELETE FROM watched_folders")
                if scope in ("goals", "all"):
                    self.db.conn.execute("DELETE FROM goals")
                if scope in ("records", "all"):
                    self.db.conn.execute("DELETE FROM record_log")
                    self.db.conn.execute("DELETE FROM session_state WHERE key LIKE 'focus.%'")
                    self.db.conn.execute("DELETE FROM records")
                if scope in ("mail", "commitments", "watchers", "records", "all"):  # what rules said quotes all of these
                    self.db.conn.execute("DELETE FROM session_state WHERE key = 'rules.log' OR (key LIKE 'rules.%' AND ? = 'all')", (scope,))
                    self.db.conn.execute("DELETE FROM notifications WHERE job_id IS NULL")
                if scope in ("wellbeing", "all"):
                    self.db.conn.execute("DELETE FROM wellbeing_checkins")
                if scope in ("voice", "all"):
                    self.db.conn.execute("DELETE FROM voice_memos")
                self.db.conn.commit()
            except Exception:
                self.db.conn.rollback()
                raise
            if any(
                result[key]
                for key in ("memories", "messages", "contacts", "drafts", "waiting", "commitments", "renewals", "mail", "captures", "expenses", "watchers", "goals", "wellbeing", "records", "voice_memos")
            ):
                self.db.secure_vacuum()
            forget(self)
            if scope == "all":
                from .faces import forget as forget_faces

                forget_faces(self.paths.db_path.with_name("faces.db"), None)
            result["applied"] = True
        return result

    # ------------------------------------------------------------------
    # verification

    def verify_live(self) -> dict[str, Any]:
        errors: list[dict[str, str]] = []
        warnings: list[dict[str, str]] = []
        path_items: dict[str, dict[str, Any]] = {}
        candidates = [
            ("config_dir", self.paths.config_dir, True),
            ("data_dir", self.paths.data_dir, True),
            ("config_file", self.paths.config_file, False),
            ("database", self.paths.db_path, False),
            ("database_wal", Path(str(self.paths.db_path) + "-wal"), False),
            ("database_shm", Path(str(self.paths.db_path) + "-shm"), False),
            ("calendar", self.paths.calendar_path, False),
        ]
        seen: set[str] = set()
        for label, raw_path, is_dir in candidates:
            path = Path(raw_path)
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            item: dict[str, Any] = {
                "path": key,
                "kind": "directory" if is_dir else "file",
                "exists": path.exists(),
                "mode": None,
                "ok": True,
            }
            if path.exists():
                try:
                    mode = stat.S_IMODE(path.stat().st_mode)
                    owner_only = is_owner_only(mode)
                    item["mode"] = mode_string(mode)
                    item["ok"] = owner_only
                    if label in ("config_dir", "data_dir"):
                        item["expected"] = "0700"
                    else:
                        item["expected"] = "0600"
                    if not owner_only:
                        errors.append(
                            {
                                "code": "storage_permissions",
                                "message": f"{label} {path} has mode {mode_string(mode)}; expected owner-only {item['expected']}",
                            }
                        )
                except OSError as exc:
                    item["ok"] = False
                    errors.append(
                        {
                            "code": "storage_unreadable",
                            "message": f"{label} {path}: {exc}",
                        }
                    )
            path_items[label] = item

        integrity_row = self.db.conn.execute("PRAGMA integrity_check").fetchone()
        integrity_value = integrity_row[0] if integrity_row else "unknown"
        integrity_ok = str(integrity_value).lower() == "ok"
        if not integrity_ok:
            errors.append(
                {
                    "code": "database_integrity",
                    "message": f"SQLite integrity_check reported {integrity_value!r}",
                }
            )
        secure_row = self.db.conn.execute("PRAGMA secure_delete").fetchone()
        secure_delete_on = bool(secure_row and int(secure_row[0]) == 1)
        if not secure_delete_on:
            errors.append(
                {
                    "code": "secure_delete_disabled",
                    "message": "SQLite secure_delete pragma is not enabled on this connection",
                }
            )
        memories_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        )
        memories_fts = int(
            self.db.conn.execute("SELECT COUNT(*) FROM memories_fts").fetchone()[0]
        )
        conversations_messages = int(
            self.db.conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        )
        conversations_fts = int(
            self.db.conn.execute("SELECT COUNT(*) FROM conversations_fts").fetchone()[0]
        )
        contacts_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0]
        )
        contacts_fts = int(
            self.db.conn.execute("SELECT COUNT(*) FROM contacts_fts").fetchone()[0]
        )
        drafts_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
        )
        waiting_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM waiting_items").fetchone()[0]
        )
        commitments_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM commitments").fetchone()[0]
        )
        renewals_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0]
        )
        mail_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM mail_messages").fetchone()[0]
        )
        mail_fts = int(
            self.db.conn.execute("SELECT COUNT(*) FROM mail_fts").fetchone()[0]
        )
        captures_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM captures").fetchone()[0]
        )
        expenses_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
        )
        watchers_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM watched_folders").fetchone()[0]
        )
        watched_files_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM watched_files").fetchone()[0]
        )
        watcher_events_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM watcher_events").fetchone()[0]
        )
        goals_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM goals").fetchone()[0]
        )
        records_count = int(self.db.conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])
        wellbeing_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM wellbeing_checkins").fetchone()[0]
        )
        voice_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM voice_memos").fetchone()[0]
        )
        for label, table in (
            ("waiting", "waiting_items"), ("commitments", "commitments"),
            ("renewals", "renewals"), ("mail", "mail_messages"),
            ("captures", "captures"), ("expenses", "expenses"),
        ):
            try:
                for row in self.db.conn.execute(f"SELECT * FROM {table}"):
                    raw = dict(row)
                    if label == "waiting":
                        normalize_waiting_entry(raw, require_timestamps=True)
                    elif label == "commitments":
                        normalize_commitment_entry(raw, require_timestamps=True)
                    elif label == "renewals":
                        normalize_renewal_entry(raw, require_timestamps=True)
                    elif label == "mail":
                        raw["unread"] = bool(raw.get("unread"))
                        normalize_mail_entry(raw, require_timestamps=True)
                    elif label == "captures":
                        raw["suggested_fields"] = json.loads(raw.get("suggested_fields_json") or "{}")
                        raw["fields"] = json.loads(raw.get("fields_json") or "{}")
                        normalize_capture_entry(raw, require_timestamps=True)
                    else:
                        normalize_expense_entry(raw, require_timestamps=True)
            except Exception as exc:
                errors.append(
                    {
                        "code": f"{label}_invalid",
                        "message": f"invalid {label} row: {exc}",
                    }
                )
        watcher_store = self.watchers or WatcherStore(self.db)
        try:
            for entry in watcher_store.export_folders():
                normalize_watcher_entry(entry, require_timestamps=True)
            for entry in watcher_store.export_files():
                normalize_watched_file_entry(entry, require_timestamps=True)
            for entry in watcher_store.export_events():
                normalize_watcher_event_entry(entry, require_timestamps=True)
        except Exception as exc:
            errors.append(
                {
                    "code": "watchers_invalid",
                    "message": f"invalid watcher row: {exc}",
                }
            )
        try:
            goal_store = self.goals or GoalStore(self.db)
            for entry in goal_store.export_data():
                normalize_goal_entry(entry, require_timestamps=True)
        except Exception as exc:
            errors.append(
                {
                    "code": "goals_invalid",
                    "message": f"invalid goal row: {exc}",
                }
            )
        try:
            for entry in (self.records or RecordStore(self.db)).export_data():
                try:
                    normalize_record_entry(entry)
                except RecordError as exc:
                    errors.append({"code": "record_invalid", "message": f"invalid record: {exc}"})
            wellbeing_store = self.wellbeing or WellbeingStore(self.db)
            for entry in wellbeing_store.export_data():
                normalize_checkin_entry(entry, require_timestamps=True)
        except Exception as exc:
            errors.append(
                {
                    "code": "wellbeing_invalid",
                    "message": f"invalid wellbeing row: {exc}",
                }
            )
        try:
            voice_store = self.voice or VoiceStore(self.db)
            for entry in voice_store.export_data():
                normalize_voice_entry(entry, require_timestamps=True)
        except Exception as exc:
            errors.append(
                {
                    "code": "voice_invalid",
                    "message": f"invalid voice memo row: {exc}",
                }
            )
        draft_bad = []
        for row in self.db.conn.execute("SELECT id, body, body_sha256, state, approved_sha256 FROM drafts"):
            digest = hashlib.sha256(str(row["body"]).encode("utf-8")).hexdigest()
            if digest != row["body_sha256"]:
                draft_bad.append(int(row["id"]))
            elif row["state"] in ("approved", "sent") and row["approved_sha256"] != digest:
                draft_bad.append(int(row["id"]))
        if draft_bad:
            errors.append(
                {
                    "code": "draft_checksum",
                    "message": "draft body hash/state mismatch for id(s): "
                    + ", ".join(str(item) for item in sorted(draft_bad)),
                }
            )
        fts_ok = (
            memories_count == memories_fts
            and conversations_messages == conversations_fts
            and contacts_count == contacts_fts
            and mail_count == mail_fts
        )
        if not fts_ok:
            errors.append(
                {
                    "code": "fts_inconsistent",
                    "message": "FTS row counts do not match their source tables",
                }
            )
        audit_chain = self.audit.verify_chain()
        if not audit_chain.get("ok"):
            errors.append(
                {
                    "code": "audit_chain",
                    "message": "audit hash chain verification failed",
                }
            )
        active_memories = self.memory.count()
        sensitive_memories = int(
            self.db.conn.execute(
                "SELECT COUNT(*) FROM memories WHERE sensitivity = 'sensitive'"
            ).fetchone()[0]
        )
        report = {
            "ok": not errors,
            "checks": {
                "paths": {"ok": all(item["ok"] for item in path_items.values()), "items": path_items},
                "database": {
                    "ok": integrity_ok and secure_delete_on and not draft_bad,
                    "integrity": str(integrity_value),
                    "secure_delete": secure_delete_on,
                },
                "fts": {
                    "ok": fts_ok,
                    "memories": {"table": memories_count, "fts": memories_fts},
                    "conversations": {
                        "table": conversations_messages,
                        "fts": conversations_fts,
                    },
                    "contacts": {"table": contacts_count, "fts": contacts_fts},
                    "mail": {"table": mail_count, "fts": mail_fts},
                },
                "audit_chain": audit_chain,
            },
            "errors": errors,
            "warnings": warnings,
            "summary": {
                "memories_total": memories_count,
                "memories_active": active_memories,
                "memories_expired": memories_count - active_memories,
                "memories_sensitive": sensitive_memories,
                "messages": conversations_messages,
                "conversations": int(
                    self.db.conn.execute(
                        "SELECT COUNT(DISTINCT conversation_id) FROM conversations"
                    ).fetchone()[0]
                ),
                "contacts": contacts_count,
                "drafts": drafts_count,
                "waiting": waiting_count,
                "commitments": commitments_count,
                "renewals": renewals_count,
                "mail": mail_count,
                "captures": captures_count,
                "expenses": expenses_count,
                "watchers": watchers_count,
                "watched_files": watched_files_count,
                "watcher_events": watcher_events_count,
                "goals": goals_count,
                "wellbeing": wellbeing_count,
                "records": records_count,
                "voice_memos": voice_count,
            },
        }
        return report

    def verify_file(self, path: str | Path, *, identity: str | Path | None = None) -> dict[str, Any]:
        p = Path(path).expanduser()
        errors: list[dict[str, str]] = []
        warnings: list[dict[str, str]] = []
        checks: dict[str, Any] = {
            "permissions": {"ok": False, "mode": None, "expected": "0600"},
            "schema": {"ok": False},
            "integrity": {"ok": False, "algorithm": "sha256"},
            "entries": {"ok": False},
        }
        summary: dict[str, Any] = {}
        payload: Any = None
        encrypted = is_age_file(p)
        try:
            mode = file_mode(p)
            checks["permissions"]["mode"] = mode_string(mode)
            checks["permissions"]["ok"] = is_owner_only(mode)
            if not is_owner_only(mode):
                errors.append(
                    {
                        "code": "backup_permissions",
                        "message": f"backup {p} has mode {mode_string(mode)}; expected owner-only 0600",
                    }
                )
        except OSError as exc:
            errors.append(
                {"code": "backup_unreadable", "message": f"could not stat backup {p}: {exc}"}
            )
            return {
                "ok": False,
                "file": str(p),
                "encrypted": encrypted,
                "checks": checks,
                "errors": errors,
                "warnings": warnings,
                "summary": summary,
            }
        if encrypted:
            if identity is None:
                errors.append(
                    {
                        "code": "backup_encrypted",
                        "message": f"backup {p} is age-encrypted; pass --identity PATH to verify",
                    }
                )
                return {
                    "ok": False,
                    "file": str(p),
                    "encrypted": True,
                    "checks": checks,
                    "errors": errors,
                    "warnings": warnings,
                    "summary": summary,
                }
            try:
                raw_text = decrypt_text(p, identity)
            except EncryptionError as exc:
                errors.append({"code": "backup_decrypt", "message": str(exc)})
                return {
                    "ok": False,
                    "file": str(p),
                    "encrypted": True,
                    "checks": checks,
                    "errors": errors,
                    "warnings": warnings,
                    "summary": summary,
                }
        else:
            try:
                raw_text = p.read_text(encoding="utf-8")
            except OSError as exc:
                errors.append(
                    {"code": "backup_unreadable", "message": f"could not read backup {p}: {exc}"}
                )
                return {
                    "ok": False,
                    "file": str(p),
                    "encrypted": False,
                    "checks": checks,
                    "errors": errors,
                    "warnings": warnings,
                    "summary": summary,
                }
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            errors.append(
                {"code": "backup_invalid_json", "message": f"backup {p} is not valid JSON: {exc}"}
            )
            return {
                "ok": False,
                "file": str(p),
                "encrypted": encrypted,
                "checks": checks,
                "errors": errors,
                "warnings": warnings,
                "summary": summary,
            }
        if isinstance(payload, dict) and payload.get("schema_version") in DATA_EXPORT_SCHEMAS:
            checks["schema"]["ok"] = True
        try:
            validated = self._validate_bundle(payload)
        except DataError as exc:
            if exc.code == "backup_checksum":
                checks["schema"]["ok"] = True
            if exc.code == "backup_invalid_entry":
                checks["schema"]["ok"] = True
                checks["integrity"]["ok"] = True
            errors.append({"code": exc.code, "message": str(exc)})
        else:
            checks["schema"]["ok"] = True
            checks["integrity"]["ok"] = True
            checks["entries"]["ok"] = True
            summary = {
                "memories": len(validated["memories"]),
                "sensitive_memories": sum(
                    1
                    for item in validated["memories"]
                    if item.get("sensitivity") == "sensitive"
                ),
                "conversations": len(validated["conversations"]),
                "messages": sum(
                    len(conv["messages"]) for conv in validated["conversations"]
                ),
                "contacts": len(validated["contacts"]),
                "drafts": len(validated["drafts"]),
                "waiting": len(validated["waiting"]),
                "commitments": len(validated["commitments"]),
                "renewals": len(validated["renewals"]),
                "mail": len(validated["mail"]),
                "captures": len(validated["captures"]),
                "expenses": len(validated["expenses"]),
                "watched_folders": len(validated["watched_folders"]),
                "watched_files": len(validated["watched_files"]),
                "watcher_events": len(validated["watcher_events"]),
                "goals": len(validated["goals"]),
                "wellbeing": len(validated["wellbeing"]),
                "records": len(validated["records"]),
                "voice_memos": len(validated["voice_memos"]),
                "include_sensitive": validated["include_sensitive"],
                "omitted_sensitive_memories": validated["omitted_sensitive_memories"],
                "omitted_expired_memories": validated["omitted_expired_memories"],
            }
        return {
            "ok": not errors,
            "file": str(p),
            "encrypted": encrypted,
            "checks": checks,
            "errors": errors,
            "warnings": warnings,
            "summary": summary,
        }
