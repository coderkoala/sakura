"""Explicit local folder watchers: declared folders, metadata-only scans and an event inbox.

Nothing is watched automatically. The owner adds explicit folders and runs a scan (or
schedules one as a local job). Scans read directory metadata only (name, size, mtime),
never file contents, skip hidden entries, symlinks and sensitive paths, and report new,
changed or missing files as local events in an inbox until acknowledged or dismissed.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path
from .db import utc_now
from .verify import VerificationResult

MAX_NAME = 80
MAX_PATH = 1000
MAX_PATTERN = 100
MAX_PATTERNS = 20
MAX_NOTES = 2000
MAX_FILES_PER_SCAN = 5000
MAX_DEPTH = 8
EVENT_KINDS = ("new", "changed", "missing")
EVENT_STATES = ("new", "acknowledged", "dismissed")
IGNORED_DIR_NAMES = frozenset(
    {".git", ".hg", ".svn", "node_modules", "__pycache__", ".cache", ".venv", "venv",
     ".mypy_cache", ".pytest_cache", ".ruff_cache"}
)
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))


class WatcherError(ValueError):
    pass


def _clean_line(value: Any, field: str, max_length: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise WatcherError(f"watcher {field} must be a string")
    if any(char in BAD_CHARS for char in value) or "\n" in value or "\r" in value or "\t" in value:
        raise WatcherError(f"watcher {field} must be one line without control characters")
    text = value.strip()
    if required and not text:
        raise WatcherError(f"watcher {field} must not be empty")
    if len(text) > max_length:
        raise WatcherError(f"watcher {field} exceeds {max_length} characters")
    return text


def _clean_notes(value: Any) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise WatcherError("watcher notes must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    if any(char in BAD_CHARS for char in text):
        raise WatcherError("watcher notes contains control characters")
    text = text.strip()
    if len(text) > MAX_NOTES:
        raise WatcherError(f"watcher notes exceeds {MAX_NOTES} characters")
    return text


def _timestamp(value: Any, field: str, default: str | None) -> str | None:
    if value is None or value == "":
        if default is None:
            return None
        return default
    if not isinstance(value, str) or not value.strip():
        raise WatcherError(f"watcher {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise WatcherError(f"watcher {field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _stamp(now: str | datetime | None) -> str:
    if now is None:
        return utc_now()
    if isinstance(now, datetime):
        current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        return current.astimezone(timezone.utc).isoformat(timespec="seconds")
    if isinstance(now, str):
        value = _timestamp(now, "now", None)
        assert value is not None
        return value
    raise WatcherError("watcher time must be an ISO timestamp or datetime")


def _bool(value: Any, field: str, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise WatcherError(f"watcher {field} must be true or false")


def normalize_patterns(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return ("*",)
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        raise WatcherError("watcher patterns must be a list of glob strings")
    patterns: list[str] = []
    for item in raw:
        text = _clean_line(item, "pattern", MAX_PATTERN, required=True)
        patterns.append(text)
    if len(patterns) > MAX_PATTERNS:
        raise WatcherError(f"watcher allows at most {MAX_PATTERNS} patterns")
    return tuple(dict.fromkeys(patterns)) or ("*",)


def _clean_path(value: Any) -> str:
    text = _clean_line(value, "path", MAX_PATH, required=True)
    path = Path(text)
    if not path.is_absolute():
        raise WatcherError("watcher path must be absolute")
    if text == path.anchor:
        raise WatcherError("refusing to watch the filesystem root")
    if is_sensitive_path(path):
        raise WatcherError("refusing to watch a sensitive folder")
    return text


def _resolve_watch_path(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WatcherError("watcher path must be a non-empty folder path")
    raw = value.strip()
    if any(char in BAD_CHARS for char in raw) or "\n" in raw or "\r" in raw:
        raise WatcherError("watcher path must be one line without control characters")
    expanded = Path(raw).expanduser()
    try:
        resolved = expanded.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise WatcherError(f"watched folder does not exist: {raw}") from exc
    if not resolved.is_dir():
        raise WatcherError(f"watched path is not a folder: {resolved}")
    if is_sensitive_path(resolved):
        raise WatcherError("refusing to watch a sensitive folder")
    home = Path.home().resolve()
    if resolved == Path(resolved.anchor) or resolved == home:
        raise WatcherError("refusing to watch the filesystem root or the whole home folder; choose a narrower folder")
    if resolved.parts[:2] in (("/", "proc"), ("/", "sys"), ("/", "dev"), ("/", "run")):
        raise WatcherError("refusing to watch a system folder")
    return str(resolved)


def _clean_rel_path(value: Any) -> str:
    text = _clean_line(value, "rel_path", MAX_PATH, required=True)
    if "\\" in text:
        raise WatcherError("watcher rel_path must use '/' separators")
    if text.startswith("/") or any(part in ("", ".", "..") for part in text.split("/")):
        raise WatcherError("watcher rel_path must be a safe relative path")
    if is_sensitive_path(Path(text)):
        raise WatcherError("refusing a sensitive watched file path")
    return text


def _clean_event_path(value: Any) -> str:
    text = _clean_line(value, "path", MAX_PATH, required=True)
    if not Path(text).is_absolute():
        raise WatcherError("watcher event path must be absolute")
    if is_sensitive_path(Path(text)):
        raise WatcherError("refusing a sensitive watched file path")
    return text


def _optional_int(value: Any, field: str, *, min_value: int | None = 0) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise WatcherError(f"watcher {field} must be an integer")
    if min_value is not None and value < min_value:
        raise WatcherError(f"watcher {field} must be >= {min_value}")
    return value


def normalize_watcher_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise WatcherError("invalid watched folder entry")
    now = utc_now()
    counts = raw.get("last_scan_counts") or {}
    if not isinstance(counts, dict):
        raise WatcherError("watcher last_scan_counts must be an object")
    clean_counts: dict[str, int] = {}
    for key, value in counts.items():
        if not isinstance(key, str) or isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise WatcherError("watcher last_scan_counts values must be non-negative integers")
        clean_counts[key] = value
    return {
        "name": _clean_line(raw.get("name"), "name", MAX_NAME, required=True),
        "path": _clean_path(raw.get("path")),
        "patterns": list(normalize_patterns(raw.get("patterns", ["*"]))),
        "recursive": _bool(raw.get("recursive"), "recursive", False),
        "enabled": _bool(raw.get("enabled"), "enabled", True),
        "notes": _clean_notes(raw.get("notes", "")),
        "last_scan_at": _timestamp(raw.get("last_scan_at"), "last_scan_at", None),
        "last_scan_counts": clean_counts,
        "created_at": _timestamp(
            raw.get("created_at"), "created_at", None if require_timestamps else now
        ),
        "updated_at": _timestamp(
            raw.get("updated_at"), "updated_at", None if require_timestamps else now
        ),
    }


def normalize_watched_file_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise WatcherError("invalid watched file entry")
    now = utc_now()
    size = _optional_int(raw.get("size"), "size")
    mtime_ns = _optional_int(raw.get("mtime_ns"), "mtime_ns", min_value=None)
    if size is None or mtime_ns is None:
        raise WatcherError("watched file size and mtime_ns are required")
    return {
        "folder": _clean_line(raw.get("folder", raw.get("folder_name")), "folder_name", MAX_NAME, required=True),
        "rel_path": _clean_rel_path(raw.get("rel_path")),
        "size": size,
        "mtime_ns": mtime_ns,
        "seen_at": _timestamp(raw.get("seen_at"), "seen_at", None if require_timestamps else now),
    }


def normalize_watcher_event_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise WatcherError("invalid watcher event entry")
    now = utc_now()
    kind = raw.get("kind")
    if kind not in EVENT_KINDS:
        raise WatcherError("watcher event kind must be new, changed or missing")
    state = raw.get("state")
    if state not in EVENT_STATES:
        raise WatcherError("watcher event state must be new, acknowledged or dismissed")
    return {
        "folder": _clean_line(raw.get("folder", raw.get("folder_name")), "folder_name", MAX_NAME, required=True),
        "kind": kind,
        "rel_path": _clean_rel_path(raw.get("rel_path")),
        "path": _clean_event_path(raw.get("path")),
        "size": _optional_int(raw.get("size"), "size"),
        "mtime_ns": _optional_int(raw.get("mtime_ns"), "mtime_ns", min_value=None),
        "detected_at": _timestamp(
            raw.get("detected_at"), "detected_at", None if require_timestamps else now
        ),
        "state": state,
        "note": _clean_notes(raw.get("note", "")),
    }


def _row_folder(row: Any) -> dict[str, Any]:
    try:
        patterns = json.loads(row["patterns_json"] or '["*"]')
    except (TypeError, json.JSONDecodeError):
        patterns = ["*"]
    try:
        counts = json.loads(row["last_scan_counts_json"] or "{}")
    except (TypeError, json.JSONDecodeError):
        counts = {}
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "path": row["path"],
        "patterns": patterns if isinstance(patterns, list) else ["*"],
        "recursive": bool(row["recursive"]),
        "enabled": bool(row["enabled"]),
        "notes": row["notes"],
        "last_scan_at": row["last_scan_at"],
        "last_scan_counts": counts if isinstance(counts, dict) else {},
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_file(row: Any) -> dict[str, Any]:
    return {
        "folder": row["folder_name"],
        "rel_path": row["rel_path"],
        "size": int(row["size"]),
        "mtime_ns": int(row["mtime_ns"]),
        "seen_at": row["seen_at"],
    }


def _row_event(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "folder": row["folder_name"],
        "kind": row["kind"],
        "rel_path": row["rel_path"],
        "path": row["path"],
        "size": int(row["size"]) if row["size"] is not None else None,
        "mtime_ns": int(row["mtime_ns"]) if row["mtime_ns"] is not None else None,
        "detected_at": row["detected_at"],
        "state": row["state"],
        "note": row["note"],
    }


def _match_patterns(name: str, rel_path: str, patterns: list[str] | tuple[str, ...]) -> bool:
    for pattern in patterns:
        target = rel_path if "/" in pattern else name
        if fnmatch.fnmatchcase(target, pattern):
            return True
    return False


class WatcherStore:
    def __init__(self, db: Any):
        self.db = db

    # ---- insert / export helpers ------------------------------------------

    def _insert_folder(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "name", "path", "patterns_json", "recursive", "enabled", "notes",
            "last_scan_at", "last_scan_counts_json", "created_at", "updated_at",
        )
        values = (
            entry["name"], entry["path"], json.dumps(entry["patterns"], ensure_ascii=False),
            1 if entry["recursive"] else 0, 1 if entry["enabled"] else 0, entry["notes"],
            entry["last_scan_at"], json.dumps(entry["last_scan_counts"], ensure_ascii=False),
            entry["created_at"], entry["updated_at"],
        )
        cur = self.db.conn.execute(
            f"INSERT INTO watched_folders({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
            values,
        )
        if commit:
            self.db.conn.commit()
            return self.get(int(cur.lastrowid))
        return {**entry, "id": int(cur.lastrowid)}

    def insert_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        return self._insert_folder(entry, commit=commit)

    def insert_file_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = ("folder_name", "rel_path", "size", "mtime_ns", "seen_at")
        values = (entry["folder"], entry["rel_path"], entry["size"], entry["mtime_ns"], entry["seen_at"])
        self.db.conn.execute(
            f"INSERT OR REPLACE INTO watched_files({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
            values,
        )
        if commit:
            self.db.conn.commit()
        return dict(entry)

    def insert_event_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "folder_name", "kind", "rel_path", "path", "size", "mtime_ns",
            "detected_at", "state", "note",
        )
        values = (
            entry["folder"], entry["kind"], entry["rel_path"], entry["path"], entry["size"],
            entry["mtime_ns"], entry["detected_at"], entry["state"], entry["note"],
        )
        cur = self.db.conn.execute(
            f"INSERT INTO watcher_events({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
            values,
        )
        if commit:
            self.db.conn.commit()
            return self.get_event(int(cur.lastrowid))
        return {**entry, "id": int(cur.lastrowid)}

    # ---- folder CRUD -------------------------------------------------------

    def add(
        self,
        name: str,
        path: str,
        *,
        patterns: list[str] | tuple[str, ...] | str | None = None,
        recursive: bool = False,
        notes: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        resolved = _resolve_watch_path(path)
        stamp = _stamp(now)
        entry = normalize_watcher_entry(
            {
                "name": name,
                "path": resolved,
                "patterns": list(normalize_patterns(patterns)),
                "recursive": recursive,
                "enabled": True,
                "notes": notes,
                "last_scan_at": None,
                "last_scan_counts": {},
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        existing = self.db.conn.execute(
            "SELECT id FROM watched_folders WHERE name = ?", (entry["name"],)
        ).fetchone()
        if existing is not None:
            raise WatcherError(f"watched folder {entry['name']!r} already exists")
        try:
            created = self._insert_folder(entry)
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise WatcherError(f"watched folder {entry['name']!r} already exists") from exc
            raise
        return self._with_counts(created)

    def _resolve_folder(self, ref: Any) -> dict[str, Any]:
        if isinstance(ref, bool):
            raise WatcherError("invalid watched folder reference")
        if isinstance(ref, int) or (isinstance(ref, str) and ref.strip().isdigit()):
            row = self.db.conn.execute(
                "SELECT * FROM watched_folders WHERE id = ?", (int(ref),)
            ).fetchone()
            if row is not None:
                return _row_folder(row)
        name = str(ref).strip()
        row = self.db.conn.execute(
            "SELECT * FROM watched_folders WHERE name = ?", (name,)
        ).fetchone()
        if row is None:
            raise WatcherError(f"no watched folder named or numbered {ref!r}")
        return _row_folder(row)

    def _with_counts(self, folder: dict[str, Any]) -> dict[str, Any]:
        out = dict(folder)
        out["pending"] = int(
            self.db.conn.execute(
                "SELECT COUNT(*) FROM watcher_events WHERE folder_name = ? AND state = 'new'",
                (folder["name"],),
            ).fetchone()[0]
        )
        out["file_count"] = int(
            self.db.conn.execute(
                "SELECT COUNT(*) FROM watched_files WHERE folder_name = ?",
                (folder["name"],),
            ).fetchone()[0]
        )
        return out

    def get(self, ref: Any) -> dict[str, Any]:
        return self._with_counts(self._resolve_folder(ref))

    def list(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM watched_folders ORDER BY name COLLATE NOCASE, id"
        ).fetchall()
        return [self._with_counts(_row_folder(row)) for row in rows]

    def edit(self, ref: Any, **changes: Any) -> dict[str, Any]:
        allowed = {"path", "patterns", "recursive", "notes"}
        unknown = set(changes) - allowed
        if unknown:
            raise WatcherError(f"unknown watcher field(s): {', '.join(sorted(unknown))}")
        if not changes:
            raise WatcherError("no changes given")
        existing = self._resolve_folder(ref)
        merged = {
            "name": existing["name"],
            "path": existing["path"],
            "patterns": existing["patterns"],
            "recursive": existing["recursive"],
            "enabled": existing["enabled"],
            "notes": existing["notes"],
            "last_scan_at": existing["last_scan_at"],
            "last_scan_counts": existing["last_scan_counts"],
            "created_at": existing["created_at"],
            "updated_at": _stamp(None),
        }
        path_changed = False
        if "path" in changes and changes["path"] is not None:
            resolved = _resolve_watch_path(changes["path"])
            path_changed = resolved != existing["path"]
            merged["path"] = resolved
        if "patterns" in changes and changes["patterns"] is not None:
            merged["patterns"] = list(normalize_patterns(changes["patterns"]))
        if "recursive" in changes and changes["recursive"] is not None:
            merged["recursive"] = _bool(changes["recursive"], "recursive")
        if "notes" in changes and changes["notes"] is not None:
            merged["notes"] = _clean_notes(changes["notes"])
        entry = normalize_watcher_entry(merged)
        self.db.conn.execute(
            """UPDATE watched_folders SET path = ?, patterns_json = ?, recursive = ?,
                   notes = ?, updated_at = ? WHERE id = ?""",
            (
                entry["path"], json.dumps(entry["patterns"], ensure_ascii=False),
                1 if entry["recursive"] else 0, entry["notes"], entry["updated_at"],
                existing["id"],
            ),
        )
        if path_changed:
            self.db.conn.execute(
                "DELETE FROM watched_files WHERE folder_name = ?", (existing["name"],)
            )
            self.db.conn.execute(
                """UPDATE watched_folders SET last_scan_at = NULL, last_scan_counts_json = '{}'
                   WHERE id = ?""",
                (existing["id"],),
            )
        self.db.conn.commit()
        return self.get(existing["id"])

    def set_enabled(self, ref: Any, enabled: bool) -> dict[str, Any]:
        existing = self._resolve_folder(ref)
        stamp = _stamp(None)
        self.db.conn.execute(
            "UPDATE watched_folders SET enabled = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, stamp, existing["id"]),
        )
        self.db.conn.commit()
        return self.get(existing["id"])

    def pause(self, ref: Any) -> dict[str, Any]:
        return self.set_enabled(ref, False)

    def resume(self, ref: Any) -> dict[str, Any]:
        return self.set_enabled(ref, True)

    def delete(self, ref: Any, *, vacuum: bool = True) -> bool:
        try:
            existing = self._resolve_folder(ref)
        except WatcherError:
            return False
        cur = self.db.conn.execute(
            "DELETE FROM watched_folders WHERE id = ?", (existing["id"],)
        )
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    # ---- scanning ----------------------------------------------------------

    def _walk_folder(self, folder: dict[str, Any]) -> tuple[dict[str, tuple[int, int, str]], int]:
        root = Path(folder["path"])
        if not root.exists():
            raise WatcherError(f"watched folder no longer exists: {root}")
        if not root.is_dir():
            raise WatcherError(f"watched path is not a folder: {root}")
        patterns = folder["patterns"]
        recursive = bool(folder["recursive"])
        matched: dict[str, tuple[int, int, str]] = {}
        skipped = 0

        def walk(directory: Path, prefix: str, depth: int) -> None:
            nonlocal skipped
            if depth > MAX_DEPTH:
                raise WatcherError(f"watched folder nesting is deeper than {MAX_DEPTH}")
            try:
                entries = list(os.scandir(directory))
            except OSError as exc:
                if not prefix:
                    raise WatcherError(f"cannot scan watched folder {directory}: {exc}") from exc
                skipped += 1
                return
            for entry in sorted(entries, key=lambda item: item.name):
                name = entry.name
                if name.startswith("."):
                    continue
                full = Path(entry.path)
                try:
                    if entry.is_symlink():
                        skipped += 1
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if recursive:
                            if name in IGNORED_DIR_NAMES:
                                continue
                            walk(full, f"{prefix}{name}/", depth + 1)
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        skipped += 1
                        continue
                    if is_sensitive_path(full):
                        continue
                    rel_path = f"{prefix}{name}"
                    if not _match_patterns(name, rel_path, patterns):
                        continue
                    stat = entry.stat(follow_symlinks=False)
                    matched[rel_path] = (int(stat.st_size), int(stat.st_mtime_ns), str(full))
                    if len(matched) > MAX_FILES_PER_SCAN:
                        raise WatcherError(
                            f"watched folder has more than {MAX_FILES_PER_SCAN} matching files; "
                            "use a narrower folder or pattern"
                        )
                except OSError:
                    skipped += 1
                    continue

        walk(root, "", 0)
        return matched, skipped

    def _record_event(
        self,
        folder_name: str,
        kind: str,
        rel_path: str,
        path: str,
        size: int | None,
        mtime_ns: int | None,
        stamp: str,
    ) -> dict[str, Any]:
        existing = self.db.conn.execute(
            """SELECT id, kind FROM watcher_events
               WHERE folder_name = ? AND rel_path = ? AND state = 'new'
                 AND kind IN ('new', 'changed') ORDER BY id LIMIT 1""",
            (folder_name, rel_path),
        ).fetchone() if kind in ("new", "changed") else self.db.conn.execute(
            """SELECT id, kind FROM watcher_events
               WHERE folder_name = ? AND rel_path = ? AND kind = 'missing' AND state = 'new'
               ORDER BY id LIMIT 1""",
            (folder_name, rel_path),
        ).fetchone()
        if existing is not None:
            self.db.conn.execute(
                """UPDATE watcher_events SET kind = ?, path = ?, size = ?, mtime_ns = ?,
                       detected_at = ? WHERE id = ?""",
                (existing["kind"] if existing["kind"] == "new" else kind, path, size, mtime_ns, stamp, int(existing["id"])),
            )
            return self.get_event(int(existing["id"]))
        cur = self.db.conn.execute(
            """INSERT INTO watcher_events(
                   folder_name, kind, rel_path, path, size, mtime_ns, detected_at, state, note
               ) VALUES(?,?,?,?,?,?,?,'new','')""",
            (folder_name, kind, rel_path, path, size, mtime_ns, stamp),
        )
        return self.get_event(int(cur.lastrowid))

    def _scan_folder(self, folder: dict[str, Any], stamp: str) -> dict[str, Any]:
        matched, skipped = self._walk_folder(folder)
        previous = {
            row["rel_path"]: (int(row["size"]), int(row["mtime_ns"]))
            for row in self.db.conn.execute(
                "SELECT rel_path, size, mtime_ns FROM watched_files WHERE folder_name = ?",
                (folder["name"],),
            ).fetchall()
        }
        baseline = folder["last_scan_at"] is None
        events: list[dict[str, Any]] = []
        counts = {
            "baseline_files": 0, "new": 0, "changed": 0, "missing": 0,
            "unchanged": 0, "skipped": skipped,
        }
        try:
            if baseline:
                for rel_path, (size, mtime_ns, full_path) in sorted(matched.items()):
                    self.db.conn.execute(
                        """INSERT OR REPLACE INTO watched_files(folder_name, rel_path, size, mtime_ns, seen_at)
                           VALUES(?,?,?,?,?)""",
                        (folder["name"], rel_path, size, mtime_ns, stamp),
                    )
                counts["baseline_files"] = len(matched)
            else:
                for rel_path, (size, mtime_ns, full_path) in sorted(matched.items()):
                    if rel_path not in previous:
                        event = self._record_event(
                            folder["name"], "new", rel_path, full_path, size, mtime_ns, stamp
                        )
                        events.append(event)
                        counts["new"] += 1
                        self.db.conn.execute(
                            """INSERT OR REPLACE INTO watched_files(folder_name, rel_path, size, mtime_ns, seen_at)
                               VALUES(?,?,?,?,?)""",
                            (folder["name"], rel_path, size, mtime_ns, stamp),
                        )
                    elif previous[rel_path] != (size, mtime_ns):
                        event = self._record_event(
                            folder["name"], "changed", rel_path, full_path, size, mtime_ns, stamp
                        )
                        events.append(event)
                        counts["changed"] += 1
                        self.db.conn.execute(
                            """INSERT OR REPLACE INTO watched_files(folder_name, rel_path, size, mtime_ns, seen_at)
                               VALUES(?,?,?,?,?)""",
                            (folder["name"], rel_path, size, mtime_ns, stamp),
                        )
                    else:
                        counts["unchanged"] += 1
                for rel_path in sorted(set(previous) - set(matched)):
                    full_path = str(Path(folder["path"]) / rel_path)
                    event = self._record_event(
                        folder["name"], "missing", rel_path, full_path, None, None, stamp
                    )
                    events.append(event)
                    counts["missing"] += 1
                    self.db.conn.execute(
                        "DELETE FROM watched_files WHERE folder_name = ? AND rel_path = ?",
                        (folder["name"], rel_path),
                    )
            self.db.conn.execute(
                """UPDATE watched_folders SET last_scan_at = ?, last_scan_counts_json = ?
                   WHERE id = ?""",
                (stamp, json.dumps(counts, ensure_ascii=False), folder["id"]),
            )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        return {
            "folder": folder["name"],
            "path": folder["path"],
            "baseline": baseline,
            "counts": counts,
            "events": events,
        }

    def scan(self, ref: Any = None, *, now: str | datetime | None = None) -> dict[str, Any]:
        stamp = _stamp(now)
        if ref is not None:
            folder = self._resolve_folder(ref)
            if not folder["enabled"]:
                raise WatcherError(f"watched folder {folder['name']!r} is paused; resume it first")
            folders = [folder]
        else:
            folders = [
                folder for folder in self.list() if folder["enabled"]
            ]
        results: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        totals = {
            "baseline_files": 0, "new": 0, "changed": 0, "missing": 0,
            "unchanged": 0, "skipped": 0,
        }
        for folder in folders:
            try:
                result = self._scan_folder(folder, stamp)
            except WatcherError as exc:
                if ref is not None:
                    raise
                errors.append({"folder": folder["name"], "error": str(exc)})
                continue
            results.append(result)
            for key in totals:
                totals[key] += int(result["counts"].get(key, 0))
        return {
            "scanned_at": stamp,
            "folders": results,
            "errors": errors,
            "counts": totals,
        }

    # ---- events ------------------------------------------------------------

    def get_event(self, event_id: int) -> dict[str, Any]:
        row = self.db.conn.execute(
            "SELECT * FROM watcher_events WHERE id = ?", (int(event_id),)
        ).fetchone()
        if row is None:
            raise WatcherError(f"no watcher event with id {event_id}")
        return _row_event(row)

    def list_events(
        self,
        *,
        folder: Any = None,
        state: str = "new",
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise WatcherError("limit must be between 1 and 500")
        folder_name: str | None = None
        if folder is not None:
            folder_name = self._resolve_folder(folder)["name"]
        if state not in (*EVENT_STATES, "all"):
            raise WatcherError("watcher event state must be new, acknowledged, dismissed or all")
        clauses: list[str] = []
        params: list[Any] = []
        if folder_name is not None:
            clauses.append("folder_name = ?")
            params.append(folder_name)
        if state != "all":
            clauses.append("state = ?")
            params.append(state)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.conn.execute(
            f"SELECT * FROM watcher_events {where} ORDER BY detected_at DESC, id DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        return [_row_event(row) for row in rows]

    def set_event_state(self, event_ids: list[int] | tuple[int, ...], state: str) -> list[dict[str, Any]]:
        if state not in ("acknowledged", "dismissed"):
            raise WatcherError("event state must be acknowledged or dismissed")
        if not event_ids:
            raise WatcherError("give at least one watcher event id")
        ids: list[int] = []
        for raw in event_ids:
            if isinstance(raw, bool):
                raise WatcherError(f"invalid watcher event id: {raw!r}")
            try:
                ids.append(int(raw))
            except (TypeError, ValueError) as exc:
                raise WatcherError(f"invalid watcher event id: {raw!r}") from exc
        updated: list[dict[str, Any]] = []
        for event_id in dict.fromkeys(ids):
            existing = self.get_event(event_id)
            self.db.conn.execute(
                "UPDATE watcher_events SET state = ? WHERE id = ?", (state, event_id)
            )
            updated.append({**existing, "state": state})
        self.db.conn.commit()
        return updated

    def ack(self, event_ids: list[int] | tuple[int, ...]) -> list[dict[str, Any]]:
        return self.set_event_state(event_ids, "acknowledged")

    def dismiss(self, event_ids: list[int] | tuple[int, ...]) -> list[dict[str, Any]]:
        return self.set_event_state(event_ids, "dismissed")

    # ---- export ------------------------------------------------------------

    def export_folders(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM watched_folders ORDER BY id").fetchall()
        return [_row_folder(row) for row in rows]

    def export_files(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM watched_files ORDER BY folder_name, rel_path"
        ).fetchall()
        return [_row_file(row) for row in rows]

    def export_events(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM watcher_events ORDER BY id").fetchall()
        return [_row_event(row) for row in rows]


def _folder_summary(folder: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(folder["id"]) if folder.get("id") is not None else None,
        "name": folder["name"],
        "path": folder["path"],
        "patterns": list(folder.get("patterns") or ["*"]),
        "recursive": bool(folder.get("recursive")),
        "enabled": bool(folder.get("enabled", True)),
        "notes": folder.get("notes") or "",
        "last_scan_at": folder.get("last_scan_at"),
        "last_scan_counts": folder.get("last_scan_counts") or {},
        "pending": int(folder.get("pending", 0)),
        "file_count": int(folder.get("file_count", 0)),
    }


def _event_summary(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(event["id"]),
        "folder": event["folder"],
        "kind": event["kind"],
        "rel_path": event["rel_path"],
        "path": event["path"],
        "size": event["size"],
        "mtime_ns": event["mtime_ns"],
        "detected_at": event["detected_at"],
        "state": event["state"],
    }


def build_inbox_payload(
    store: WatcherStore,
    *,
    folder: str | None = None,
    limit: int = 50,
    folders_only: bool = False,
) -> dict[str, Any]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise WatcherError("limit must be between 1 and 200")
    selected = store.get(folder) if folder is not None else None
    folders = [selected] if selected is not None else store.list()
    events = (
        []
        if folders_only
        else store.list_events(
            folder=selected["name"] if selected is not None else None, state="new", limit=limit
        )
    )
    return {
        "folder": selected["name"] if selected is not None else None,
        "folders_only": bool(folders_only),
        "folder_count": len(folders),
        "folders": [_folder_summary(item) for item in folders],
        "count": len(events),
        "events": [_event_summary(event) for event in events],
    }


def folder_summary_line(folder: dict[str, Any]) -> str:
    state = "enabled" if folder.get("enabled", True) else "paused"
    patterns = ", ".join(folder.get("patterns") or ["*"])
    recursive = "recursive" if folder.get("recursive") else "top-level"
    scan = folder.get("last_scan_at") or "never"
    prefix = f"#{folder['id']} " if folder.get("id") is not None else ""
    return (
        f"{prefix}{folder['name']} [{state}] — {folder['path']} — "
        f"patterns: {patterns} ({recursive}), files: {folder.get('file_count', 0)}, "
        f"pending: {folder.get('pending', 0)}, last scan: {scan}"
    )


def event_line(event: dict[str, Any]) -> str:
    size = f"{event['size']} bytes" if event.get("size") is not None else "missing"
    return (
        f"#{event['id']} {event['kind'].upper()} {event['rel_path']} — "
        f"{event['folder']} ({size}) — {event['detected_at']}"
    )


def inbox_lines(payload: dict[str, Any]) -> list[str]:
    folders = payload.get("folders") or []
    events = payload.get("events") or []
    lines: list[str] = []
    if not folders:
        lines.append("No folders are being watched. Add one with: sakura watchers add NAME PATH")
        return lines
    lines.append("Watched folders:")
    for folder in folders:
        lines.append("  " + folder_summary_line(folder))
    if payload.get("folders_only"):
        return lines
    if not events:
        lines.append("No new files in watched folders.")
        return lines
    lines.append(f"New in watched folders ({len(events)}):")
    for event in events:
        lines.append("  " + event_line(event))
    return lines


# ---------------------------------------------------------------------------
# Capability


def _store(ctx: CapabilityContext) -> WatcherStore:
    store = getattr(ctx, "watchers", None)
    if store is None:
        raise CapabilityError("watcher store is not available in this context")
    return store


def _inbox_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if args.get("folders_only"):
        effect = "read the configured local watched folders and their pending counts"
    elif args.get("folder"):
        effect = f"read pending new/changed/missing file events for watched folder {args['folder']!r}"
    else:
        effect = "read the configured watched folders and pending new/changed/missing file events"
    return {"mutates": False, "effect": effect}


def _inbox_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        return build_inbox_payload(
            _store(ctx),
            folder=args.get("folder"),
            limit=int(args.get("limit", 50)),
            folders_only=bool(args.get("folders_only", False)),
        )
    except WatcherError as exc:
        raise CapabilityError(str(exc)) from exc


def _inbox_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        fresh = build_inbox_payload(
            _store(ctx),
            folder=args.get("folder"),
            limit=int(args.get("limit", 50)),
            folders_only=bool(args.get("folders_only", False)),
        )
    except WatcherError as exc:
        return VerificationResult(False, f"watcher inbox invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "watcher inbox changed during verification", {})
    return VerificationResult(
        True,
        f"{many(fresh['count'], 'pending watched file event')} across {many(fresh['folder_count'], 'folder')} checked",
        {"count": fresh["count"], "folders": fresh["folder_count"]},
    )


def _inbox_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    folders = output.get("folders") or []
    events = output.get("events") or []
    if not folders:
        return ["No folders are being watched yet. Add one with: sakura watchers add NAME PATH"]
    if output.get("folders_only"):
        lines = ["Watched folders:"]
        for folder in folders:
            state = "" if folder.get("enabled", True) else ", paused"
            patterns = ", ".join(folder.get("patterns") or ["*"])
            lines.append(
                f"- {folder['name']} — {folder['path']} (patterns {patterns}, "
                f"{'recursive' if folder.get('recursive') else 'top-level'}, "
                f"pending {folder.get('pending', 0)}{state})"
            )
        return lines
    if not events:
        return [f"No new files in watched folders ({many(len(folders), 'folder')} watched)."]
    lines = [f"New in watched folders ({len(events)}):"]
    for event in events[:10]:
        size = f"{event['size']} bytes" if event.get("size") is not None else "missing"
        lines.append(
            f"- {event['kind'].upper()} {event['rel_path']} — {event['folder']} ({size})"
        )
    if len(events) > 10:
        lines.append(f"... and {len(events) - 10} more.")
    return lines


def watcher_capabilities() -> list[Capability]:
    return [
        Capability(
            id="watchers.inbox",
            description="Show pending new, changed or missing files in explicitly watched local folders.",
            args={
                "folder": ArgSpec("str", "watched folder name or id", max_length=MAX_NAME, pattern=r".*\S.*"),
                "limit": ArgSpec(
                    "int", "maximum pending events to list", default=50, min_value=1, max_value=200
                ),
                "folders_only": ArgSpec("bool", "only list watched folders with counts"),
            },
            risk=frozenset({"read"}),
            permission="read the local watched-folder list and pending file metadata events",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_inbox_preview,
            run_fn=_inbox_run,
            verify_fn=_inbox_verify,
            timeout_s=10.0,
            on_shelf=True,
            examples=(
                ("what new files are in my watched folders", {}),
                ("what arrived in my watched folders", {}),
                ("what files changed in my watched folders", {}),
                ("any new files in my watched folders", {}),
                ("check my watched folders", {}),
                ("watcher inbox", {}),
                ("watched folder inbox", {}),
                ("what are my watched folders", {"folders_only": True}),
                ("list my watched folders", {"folders_only": True}),
                ("what folders am I watching", {"folders_only": True}),
            ),
            phrases=("watched folders", "folder watcher", "watcher inbox", "watched files"),
            answer_fn=_inbox_answer,
        )
    ]
