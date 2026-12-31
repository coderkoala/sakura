"""Undo history for reversible local file changes, and the owner's Trash.

Mutations record private `_undo` actions in their output; the Executor stores them in
SQLite only after independent verification succeeds. `?undo` (`undo.last`) applies the
newest active record in reverse, checks the resulting paths, and marks it undone.

Deleting never unlinks a user file: it moves it to the freedesktop Trash under
`$HOME/.local/share/Trash/files` with a matching `info/<name>.trashinfo` note, from which
it can be restored. Only Sakura's own temporary files are unlinked on failure.
"""

import hashlib
import json
import os
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import editing
from .capabilities import (
    Capability,
    CapabilityContext,
    CapabilityError,
    check_sensitive_path,
    is_sensitive_path,
)
from .db import utc_now
from .privacy import create_private_folders, write_private_text
from .verify import VerificationResult

ACTION_KINDS = frozenset({"move", "trash", "restore_trash", "file_restore", "row", "branch", "passage"})
# Tables with what the owner keeps. Each has a column `id`.
KEPT = ("jobs", "memories", "contacts", "expenses", "captures", "records", "record_log", "goals", "renewals", "wellbeing_checkins", "commitments", "waiting_items", "drafts", "voice_memos")
NO_UNDO = "undo.none"  # in session_state: the newest change that cannot be taken back


class UndoError(RuntimeError):
    pass


class ChangedSince(UndoError):
    """Somebody changed it again, so putting the old state back would lose that."""


def _row(conn: Any, table: str, row_id: Any) -> dict[str, Any] | None:
    cursor = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,))
    row = cursor.fetchone()
    return dict(zip((each[0] for each in cursor.description), tuple(row))) if row is not None else None


def _print(row: dict[str, Any] | None) -> str | None:
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest() if row is not None else None


class RowWatch:
    """What a capability changes in the owner's tables, seen by triggers that only this connection has.

    For each row it keeps how it was before, and only a fingerprint of how it is now. A row that was deleted is not kept: gone is gone.
    """

    def __init__(self, conn: Any):
        self.conn = conn
        self.columns: dict[str, list[str]] = {}
        self.open: list[list[tuple[str, str, tuple[Any, ...]]]] = []  # a plan runs capabilities inside a capability: the inner one has its own
        conn.create_function("sakura_note", -1, self._note)
        for table in KEPT:
            names = self.columns[table] = [str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")]
            for what, side in (("INSERT", "NEW"), ("UPDATE", "OLD"), ("DELETE", "OLD")) if names else ():
                values = ", ".join(f'{side}."{name}"' for name in names)
                conn.execute(f"CREATE TEMP TRIGGER IF NOT EXISTS sakura_{what.lower()}_{table} AFTER {what} ON main.{table} BEGIN SELECT sakura_note('{table}', '{what}', {values}); END")

    def _note(self, table: str, what: str, *values: Any) -> None:
        if self.open:
            self.open[-1].append((table, what, values))

    def start(self) -> None:
        self.open.append([])

    def stop(self) -> tuple[list[dict[str, Any]], bool]:
        """The actions that take it back, and whether they take back all of it."""
        first: dict[tuple[str, Any], dict[str, Any] | None] = {}
        for table, what, values in self.open.pop():
            row = dict(zip(self.columns[table], values))
            first.setdefault((table, row["id"]), None if what == "INSERT" else row)
        actions = []
        for (table, row_id), before in first.items():
            now = _row(self.conn, table, row_id)
            if now is None and before is not None:
                return [], False
            if now is not None and now != before:
                actions.append({"kind": "row", "table": table, "id": row_id, "before": before, "after": _print(now)})
        return actions, True


def _put_row(conn: Any, table: str, row_id: Any, row: dict[str, Any] | None) -> None:
    if row is None:
        conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
    elif _row(conn, table, row_id) is None:
        conn.execute(f"INSERT INTO {table}({', '.join(row)}) VALUES({', '.join('?' for _ in row)})", tuple(row.values()))
    else:
        conn.execute(f"UPDATE {table} SET {', '.join(f'{name} = ?' for name in row)} WHERE id = ?", (*row.values(), row_id))
    conn.commit()


def _row_as_left(action: dict[str, Any], conn: Any) -> dict[str, Any]:
    if conn is None:
        raise UndoError("the database is not available here")
    now = _row(conn, action["table"], action["id"])
    if _print(now) != action["after"]:
        raise ChangedSince("it was changed again since then" if now else "it is gone already")
    if action["before"] is not None and set(action["before"]) != set(now or {}):
        raise UndoError("it is from an older version of Sakura")
    return now or {}


def forget_gone(conn: Any) -> None:
    """Undo steps about a row that was deleted go with it, so that nothing of it stays behind."""
    try:
        for undo_id, text in conn.execute("SELECT id, actions_json FROM undo_records WHERE actions_json LIKE '%\"kind\": \"row\"%'").fetchall():
            rows = [each for each in json.loads(text) if each.get("kind") == "row" and each.get("table") in KEPT]
            if any(_row(conn, each["table"], each["id"]) is None for each in rows):
                conn.execute("DELETE FROM undo_records WHERE id = ?", (undo_id,))
        conn.commit()
    except (sqlite3.DatabaseError, ValueError):
        pass


def _tip(action: dict[str, Any], env: dict[str, str]) -> str | None:
    from .repos import plain_git
    return (plain_git(Path(action["path"]), env, "rev-parse", "--verify", "--quiet", f"refs/heads/{action['branch']}") or "").strip() or None


def _passage_as_left(action: dict[str, Any]) -> Path:
    path = _absolute(action.get("path"), "path")
    _safe_source(path)
    if path.is_symlink() or _file_print(path) != action["after"]:
        raise ChangedSince(f"{path.name} was changed again since then")
    return path


def _move_branch(action: dict[str, Any], env: dict[str, str]) -> None:
    """Only the pointer of the branch moves, and only from where it was left. Files and index are not touched."""
    from .repos import plain_git
    if _tip(action, env) != action["from"]:
        raise ChangedSince(f"the branch {action['branch']} has moved since then")
    if plain_git(Path(action["path"]), env, "update-ref", "-m", "sakura: undone", f"refs/heads/{action['branch']}", action["to"], action["from"]) is None:
        raise UndoError(f"git did not move the branch {action['branch']}")


def _home(env: dict[str, str]) -> Path:
    return Path(env.get("HOME") or "~").expanduser()


def trash_root(env: dict[str, str]) -> Path:
    return _home(env) / ".local" / "share" / "Trash"


def _move_path(source: Path, target: Path) -> None:
    if target.exists() or target.is_symlink():
        raise UndoError(f"cannot move to {target}: it is already there")
    try:
        os.rename(source, target)
    except OSError as exc:
        try:
            shutil.move(str(source), str(target))
        except OSError as second:
            raise UndoError(f"could not move {source} to {target}: {second}") from exc


def _safe_source(path: Path) -> None:
    check_sensitive_path(path)
    if "\x00" in str(path):
        raise UndoError("path contains NUL")


def _unique_trash_name(files: Path, info: Path, name: str) -> str:
    candidate = name
    counter = 2
    while (files / candidate).exists() or (info / f"{candidate}.trashinfo").exists():
        candidate = f"{name}.{counter}"
        counter += 1
    return candidate


def move_to_trash(path: str | Path, env: dict[str, str]) -> dict[str, str]:
    """Move one file or folder to `$HOME/.local/share/Trash` with a .trashinfo note."""
    source = Path(path)
    _safe_source(source)
    if source.is_symlink():
        raise UndoError(f"refusing to trash a symlink: {source}")
    if not source.exists():
        raise UndoError(f"there is no {source}")
    if not source.name:
        raise UndoError("refusing to trash a root path")
    root = trash_root(env)
    files, info = root / "files", root / "info"
    try:
        create_private_folders(root)
        files.mkdir(parents=True, exist_ok=True)
        info.mkdir(parents=True, exist_ok=True)
        os.chmod(root, 0o700)
    except OSError as exc:
        raise UndoError(f"could not prepare the trash at {root}: {exc}") from exc
    name = _unique_trash_name(files, info, source.name)
    trash_file = files / name
    trash_info = info / f"{name}.trashinfo"
    try:
        _move_path(source, trash_file)
        body = (
            "[Trash Info]\n"
            f"Path={quote(str(source))}\n"
            f"DeletionDate={datetime.now().strftime('%Y-%m-%dT%H:%M:%S')}\n"
        )
        write_private_text(trash_info, body)
    except Exception as exc:
        if source.exists() is False and trash_file.exists() and not trash_info.exists():
            try:
                os.rename(trash_file, source)
            except OSError:
                pass
        if isinstance(exc, UndoError):
            raise
        raise UndoError(f"could not move {source} to the trash: {exc}") from exc
    return {"trash_file": str(trash_file), "trash_info": str(trash_info)}


def restore_from_trash(
    path: str | Path, trash_file: str | Path, trash_info: str | Path
) -> None:
    source = Path(path)
    stored = Path(trash_file)
    note = Path(trash_info)
    _safe_source(source)
    if not stored.exists():
        raise UndoError(f"the trashed copy is gone: {stored}")
    if not note.is_file():
        raise UndoError(f"the trash note is gone: {note}")
    if source.exists() or source.is_symlink():
        raise UndoError(f"cannot restore {source}: something is already there")
    try:
        create_private_folders(source.parent)
        _move_path(stored, source)
    except OSError as exc:
        raise UndoError(f"could not restore {source}: {exc}") from exc
    try:
        note.unlink()
    except OSError:
        pass


def _absolute(raw: Any, where: str) -> Path:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise UndoError(f"undo action has an invalid {where} path")
    path = Path(raw)
    if not path.is_absolute():
        raise UndoError(f"undo action {where} path must be absolute: {raw}")
    return path


def apply_action(action: dict[str, Any], env: dict[str, str], conn: Any = None) -> dict[str, Any]:
    if not isinstance(action, dict):
        raise UndoError("undo action must be an object")
    kind = action.get("kind")
    if kind not in ACTION_KINDS:
        raise UndoError(f"unknown undo action kind: {kind!r}")
    if kind == "row":
        previous = _row_as_left(action, conn)
        _put_row(conn, action["table"], action["id"], action["before"])
        return {"kind": "row", "table": action["table"], "id": action["id"], "sha256": _print(action["before"]), "previous": previous}
    if kind == "branch":
        _move_branch(action, env)
        return {key: action[key] for key in ("kind", "path", "branch", "from", "to")}
    if kind == "passage":
        path = _passage_as_left(action)
        try:
            editing.swap(path, action["at"], action["from"], action["to"])
        except (CapabilityError, OSError) as exc:
            raise UndoError(f"could not change {path.name} back: {exc}") from exc
        return {**{key: action[key] for key in ("kind", "path", "at", "from", "to")}, "sha256": editing.fingerprint(path)}
    if kind == "move":
        source = _absolute(action.get("from"), "from")
        target = _absolute(action.get("to"), "to")
        _safe_source(source)
        _safe_source(target)
        if not source.exists():
            raise UndoError(f"cannot undo move: {source} is not there")
        if target.exists() or target.is_symlink():
            raise UndoError(f"cannot undo move: {target} is already there")
        try:
            _move_path(source, target)
        except UndoError:
            raise
        except OSError as exc:
            raise UndoError(f"could not move {source} back to {target}: {exc}") from exc
        return {"kind": "move", "from": str(source), "to": str(target)}
    if kind == "trash":
        source = _absolute(action.get("path"), "path")
        trashed = move_to_trash(source, env)
        return {
            "kind": "trash",
            "path": str(source),
            "trash_file": trashed["trash_file"],
            "trash_info": trashed["trash_info"],
        }
    if kind == "file_restore":
        target = _absolute(action.get("path"), "path")
        _safe_source(target)
        content = action.get("content")
        if content is not None and not isinstance(content, str):
            raise UndoError("undo file_restore content must be text or null")
        previous = None
        if target.exists():
            if not target.is_file():
                raise UndoError(f"cannot restore {target}: it is not a file")
            previous = target.read_bytes().decode("utf-8")  # with its line ends: a second undo compares every byte
        if content is None:
            if target.exists():
                target.unlink()
        else:
            write_private_text(target, content)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest() if content is not None else None
        return {
            "kind": "file_restore",
            "path": str(target),
            "sha256": digest,
            "previous": previous,
        }
    source = _absolute(action.get("path"), "path")
    stored = _absolute(action.get("trash_file"), "trash_file")
    note = _absolute(action.get("trash_info"), "trash_info")
    restore_from_trash(source, stored, note)
    return {
        "kind": "restore_trash",
        "path": str(source),
        "trash_file": str(stored),
        "trash_info": str(note),
    }


def revert_action(result: dict[str, Any], env: dict[str, str], conn: Any = None) -> None:
    """Best-effort reverse of an action that just ran (used when a multi-action undo fails midway)."""
    kind = result.get("kind")
    if kind == "row":
        _put_row(conn, result["table"], result["id"], result["previous"])
    elif kind == "branch":
        _move_branch({**result, "from": result["to"], "to": result["from"]}, env)
    elif kind == "passage":
        editing.swap(Path(result["path"]), result["at"], result["to"], result["from"])
    elif kind == "move":
        apply_action({"kind": "move", "from": result["to"], "to": result["from"]}, env)
    elif kind == "trash":
        restore_from_trash(result["path"], result["trash_file"], result["trash_info"])
    elif kind == "restore_trash":
        move_to_trash(result["path"], env)
    elif kind == "file_restore":
        apply_action(
            {"kind": "file_restore", "path": result["path"], "content": result.get("previous")},
            env,
        )


def validate_actions(actions: Any) -> list[dict[str, Any]]:
    if not isinstance(actions, list) or not actions:
        raise UndoError("undo record has no actions")
    checked: list[dict[str, Any]] = []
    for action in actions:
        if not isinstance(action, dict) or action.get("kind") not in ACTION_KINDS:
            raise UndoError("undo record has an unknown action")
        kind = action["kind"]
        if kind == "row":
            before = action.get("before")
            if action.get("table") not in KEPT or not isinstance(action.get("id"), (int, str)) or not isinstance(action.get("after"), str):
                raise UndoError("undo row has no table, id or fingerprint")
            if before is not None and not (isinstance(before, dict) and all(re.fullmatch(r"[a-z][a-z0-9_]*", str(name)) for name in before)):
                raise UndoError("undo row has no plain columns")
        elif kind == "branch":
            if is_sensitive_path(_absolute(action.get("path"), "path")):
                raise UndoError("refusing sensitive undo path")
            if not re.fullmatch(r"[\w][^\s~^:?*\[\\]*", str(action.get("branch") or "")) or not all(re.fullmatch(r"[0-9a-f]{40,64}", str(action.get(key) or "")) for key in ("from", "to")):
                raise UndoError("undo branch has no plain name or commits")
        elif kind == "move":
            for key in ("from", "to"):
                path = _absolute(action.get(key), key)
                if is_sensitive_path(path):
                    raise UndoError(f"refusing sensitive undo path: {path}")
        elif kind == "trash":
            path = _absolute(action.get("path"), "path")
            if is_sensitive_path(path):
                raise UndoError(f"refusing sensitive undo path: {path}")
        elif kind == "passage":
            if is_sensitive_path(_absolute(action.get("path"), "path")):
                raise UndoError(f"refusing sensitive undo path: {action['path']}")
            if not isinstance(action.get("at"), int) or action["at"] < 0 or not all(isinstance(action.get(key), str) for key in ("from", "to", "after")):
                raise UndoError("undo passage has no place or text")
        elif kind == "file_restore":
            path = _absolute(action.get("path"), "path")
            if is_sensitive_path(path):
                raise UndoError(f"refusing sensitive undo path: {path}")
            content = action.get("content")
            if content is not None and (not isinstance(content, str) or "\x00" in content):
                raise UndoError("undo file_restore content must be text without NUL bytes, or null")
            if path.exists() and not path.is_file():
                raise UndoError(f"undo file_restore target is not a file: {path}")
        else:
            for key in ("path", "trash_file", "trash_info"):
                path = _absolute(action.get(key), key)
                if is_sensitive_path(path):
                    raise UndoError(f"refusing sensitive undo path: {path}")
        checked.append(dict(action))
    return checked


def _file_print(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


class UndoStore:
    def __init__(self, db: Any):
        self.db = db
        self._rows: RowWatch | None = None

    def watch(self) -> RowWatch | None:
        """Begins to look at what changes in the owner's tables. None when a transaction is open."""
        if self.db.conn.in_transaction:
            return None
        if self._rows is None or self._rows.conn is not self.db.conn:
            self._rows = RowWatch(self.db.conn)
        self._rows.start()
        return self._rows

    def newest_without(self) -> str:
        """The newest change, when it is one that cannot be taken back."""
        row = self.db.conn.execute("SELECT value FROM session_state WHERE key = ?", (NO_UNDO,)).fetchone()
        try:
            note = json.loads(row[0]) if row else {}
        except (TypeError, ValueError):
            return ""
        newest = self.db.conn.execute("SELECT COALESCE(MAX(id), 0) FROM undo_records").fetchone()[0]
        return str(note.get("capability") or "") if note and newest <= int(note.get("after") or 0) else ""

    def cannot(self, capability_id: str) -> None:
        newest = self.db.conn.execute("SELECT COALESCE(MAX(id), 0) FROM undo_records").fetchone()[0]
        self.db.conn.execute("INSERT OR REPLACE INTO session_state(key, value) VALUES(?, ?)", (NO_UNDO, json.dumps({"capability": capability_id, "after": newest})))
        self.db.conn.commit()

    def record(
        self,
        *,
        audit_id: int | None,
        capability_id: str,
        summary: str,
        actions: list[dict[str, Any]],
    ) -> int:
        checked = validate_actions(actions)
        last = {action["path"]: action for action in checked if action["kind"] == "file_restore"}
        for path, action in last.items():
            action.setdefault("after", _file_print(Path(path)))
        cur = self.db.conn.execute(
            """INSERT INTO undo_records(audit_id, capability_id, created_at, summary, actions_json, state)
               VALUES(?,?,?,?,?, 'active')""",
            (
                audit_id,
                capability_id,
                utc_now(),
                str(summary or capability_id)[:500],
                json.dumps(checked, sort_keys=True, ensure_ascii=False),
            ),
        )
        self.db.conn.commit()
        return int(cur.lastrowid)

    def _decode(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        try:
            item["actions"] = json.loads(item.pop("actions_json") or "[]")
        except (TypeError, json.JSONDecodeError):
            item["actions"] = []
        return item

    def get(self, undo_id: int) -> dict[str, Any]:
        row = self.db.conn.execute(
            "SELECT * FROM undo_records WHERE id = ?", (int(undo_id),)
        ).fetchone()
        if row is None:
            raise UndoError(f"there is no undo record {undo_id}")
        return self._decode(row)

    def latest_active(self) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            "SELECT * FROM undo_records WHERE state = 'active' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return self._decode(row) if row is not None else None

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM undo_records ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [self._decode(row) for row in rows]

    def mark_undone(self, undo_id: int, *, error: str | None = None) -> None:
        actions = [{**each, "before": None} if each.get("kind") == "row" else each for each in self.get(undo_id)["actions"]]  # what was is no longer needed
        self.db.conn.execute("UPDATE undo_records SET actions_json = ? WHERE id = ?", (json.dumps(actions, sort_keys=True, ensure_ascii=False), int(undo_id)))
        self.db.conn.execute(
            "UPDATE undo_records SET state = 'undone', undone_at = ?, error = ? WHERE id = ? AND state = 'active'",
            (utc_now(), error, int(undo_id)),
        )
        self.db.conn.commit()

    def mark_failed(self, undo_id: int, error: str) -> None:
        self.db.conn.execute(
            "UPDATE undo_records SET state = 'failed', undone_at = ?, error = ? WHERE id = ? AND state = 'active'",
            (utc_now(), error[:1000], int(undo_id)),
        )
        self.db.conn.commit()


# ---------------------------------------------------------------------------
# undo.last capability


def _undo_binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    store = getattr(ctx, "undo_store", None)
    record = store.latest_active() if store is not None else None
    if record is None:
        return "none"
    return f"{record['id']}:{record['capability_id']}:{record['created_at']}"


def _undo_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    store = getattr(ctx, "undo_store", None)
    if store is None:
        return {"mutates": True, "effect": "nothing to undo (undo history is not available)"}
    record = store.latest_active()
    if record is None:
        return {"mutates": True, "effect": "nothing to undo"}
    other = store.newest_without()
    return {
        "mutates": True,
        "effect": f"undo: {record['summary']} ({record['capability_id']}, {len(record['actions'])} change(s))",
        **({"note": f"the newest change was another one, {other}, and it has no undo. This takes back the one before it"} if other else {}),
        "capability_id": record["capability_id"],
        "created_at": record["created_at"],
        "actions": len(record["actions"]),
    }


def _undo_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    store = getattr(ctx, "undo_store", None)
    if store is None:
        raise CapabilityError("undo history is not available")
    record = store.latest_active()
    if record is None:
        raise CapabilityError("there is nothing to undo")
    try:
        actions = validate_actions(record.get("actions"))
    except UndoError as exc:
        raise CapabilityError(str(exc)) from exc
    # Preflight every action before changing anything, so a missing path does not leave half an undo.
    try:
        for action in reversed(actions):
            _preflight(action, store.db.conn, ctx.env)
    except ChangedSince as exc:  # it will never fit again, and must not stand in the way of the ones before it
        store.mark_failed(record["id"], str(exc))
        raise CapabilityError(f"{record['summary']} cannot be taken back: {exc}. Nothing was changed") from exc
    except UndoError as exc:
        raise CapabilityError(str(exc)) from exc
    applied: list[dict[str, Any]] = []
    try:
        for action in reversed(actions):
            applied.append(apply_action(action, ctx.env, store.db.conn))
    except Exception as exc:
        rolled_back = True
        for result in reversed(applied):
            try:
                revert_action(result, ctx.env, store.db.conn)
            except Exception:
                rolled_back = False
        if not rolled_back:
            store.mark_failed(record["id"], f"undo failed: {exc}")
        raise CapabilityError(f"undo failed: {exc}") from exc
    store.mark_undone(record["id"])
    safe_results = [
        {key: value for key, value in result.items() if key != "previous"}
        for result in applied
    ]
    return {
        "undone": record["summary"],
        "capability_id": record["capability_id"],
        "undo_id": record["id"],
        "actions": len(applied),
        "results": safe_results,
    }


def _preflight(action: dict[str, Any], conn: Any = None, env: dict[str, str] | None = None) -> None:
    kind = action["kind"]
    try:
        if kind == "row":
            _row_as_left(action, conn)
        elif kind == "branch":
            if _tip(action, env or {}) != action["from"]:
                raise ChangedSince(f"the branch {action['branch']} has moved since then")
        elif kind == "passage":
            _passage_as_left(action)
        elif kind == "move":
            source = _absolute(action.get("from"), "from")
            target = _absolute(action.get("to"), "to")
            _safe_source(source)
            _safe_source(target)
            if not source.exists():
                raise UndoError(f"cannot undo move: {source} is not there")
            if target.exists() or target.is_symlink():
                raise UndoError(f"cannot undo move: {target} is already there")
        elif kind == "trash":
            source = _absolute(action.get("path"), "path")
            _safe_source(source)
            if not source.exists() or source.is_symlink():
                raise UndoError(f"cannot move to trash: {source} is not there")
        elif kind == "file_restore":
            target = _absolute(action.get("path"), "path")
            _safe_source(target)
            if target.exists() and not target.is_file():
                raise UndoError(f"undo file_restore target is not a file: {target}")
            if "after" in action and _file_print(target) != action["after"]:
                raise ChangedSince(f"{target.name} was changed again since then")
        else:
            source = _absolute(action.get("path"), "path")
            stored = _absolute(action.get("trash_file"), "trash_file")
            note = _absolute(action.get("trash_info"), "trash_info")
            _safe_source(source)
            if not stored.exists():
                raise UndoError(f"the trashed copy is gone: {stored}")
            if not note.is_file():
                raise UndoError(f"the trash note is gone: {note}")
            if source.exists() or source.is_symlink():
                raise UndoError(f"cannot restore {source}: something is already there")
    except UndoError:
        raise


def _undo_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return [
        f"Undone: {output.get('undone')} ({output.get('capability_id')}, {output.get('actions')} change(s)).",
        "It was checked afterwards.",
    ]


def _undo_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    store = getattr(ctx, "undo_store", None)
    if store is None:
        return VerificationResult(False, "undo history is not available")
    try:
        record = store.get(int(output.get("undo_id")))
    except (UndoError, TypeError, ValueError) as exc:
        return VerificationResult(False, f"undo record missing: {exc}")
    if record.get("state") != "undone":
        return VerificationResult(False, f"undo record is {record.get('state')}, not undone")
    results = output.get("results")
    if not isinstance(results, list) or not results:
        return VerificationResult(False, "undo result has no applied actions")
    for result in results:
        if not isinstance(result, dict):
            return VerificationResult(False, "invalid undo result item")
        kind = result.get("kind")
        try:
            if kind == "row":
                if result["table"] not in KEPT or _print(_row(store.db.conn, result["table"], result["id"])) != result["sha256"]:
                    return VerificationResult(False, "it is not as it was before")
            elif kind == "branch":
                if _tip(result, ctx.env) != result["to"]:
                    return VerificationResult(False, "the branch is somewhere else")
            elif kind == "passage":
                if _file_print(Path(result["path"])) != result["sha256"]:
                    return VerificationResult(False, "the file is not as it was before")
            elif kind == "move":
                source, target = Path(result["from"]), Path(result["to"])
                if source.exists() or not target.exists() or is_sensitive_path(target):
                    return VerificationResult(False, f"move was not undone: {source} -> {target}")
            elif kind == "trash":
                path, stored, note = Path(result["path"]), Path(result["trash_file"]), Path(result["trash_info"])
                if path.exists() or not stored.exists() or not note.is_file() or is_sensitive_path(path):
                    return VerificationResult(False, f"file was not moved to the trash: {path}")
            elif kind == "restore_trash":
                path, stored = Path(result["path"]), Path(result["trash_file"])
                if not path.exists() or stored.exists() or is_sensitive_path(path):
                    return VerificationResult(False, f"trash was not restored: {path}")
            elif kind == "file_restore":
                path = Path(result["path"])
                expected = result.get("sha256")
                if is_sensitive_path(path):
                    return VerificationResult(False, f"refusing sensitive file path: {path}")
                if expected is None:
                    if path.exists():
                        return VerificationResult(False, f"file was not removed: {path}")
                else:
                    if not path.is_file():
                        return VerificationResult(False, f"file was not restored: {path}")
                    actual = hashlib.sha256(path.read_bytes()).hexdigest()
                    if actual != expected:
                        return VerificationResult(False, f"restored file does not match: {path}")
            else:
                return VerificationResult(False, f"unknown undo result kind: {kind!r}")
        except (KeyError, TypeError) as exc:
            return VerificationResult(False, f"undo result incomplete: {exc}")
    return VerificationResult(True, f"undo verified for {record.get('capability_id')} ({len(results)} change(s))")


def undo_capabilities() -> list[Capability]:
    return [
        Capability(
            id="undo.last",
            description="Undo the last change Sakura made: a reminder, expense, contact, note, list or event goes back to how it was, and files go back to where they were.",
            args={},
            risk=frozenset({"modify"}),
            permission="reverse the newest recorded undoable change on this computer",
            idempotency="each undo record is applied once; repeating undoes the next earlier change",
            rollback="none needed; undo itself restores the earlier state",
            preview_fn=_undo_preview,
            run_fn=_undo_run,
            verify_fn=_undo_verify,
            binding_fn=_undo_binding,
            timeout_s=60.0,
            alone=True,
            on_shelf=True,
            phrases=("undo", "take back the last change", "restore last files"),
            answer_fn=_undo_answer,
        )
    ]
