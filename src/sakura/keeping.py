"""How long technical logs are kept. Nothing is deleted until the owner sets a time; then the jobs worker does it once a day.

Only the tables named here: which model was called when, the output of jobs that ended, and notices that were shown. Notes, records, conversations, what
Sakura did (the audit log) and its approvals are never touched. The words of a reminder are the owner's, so they stay too.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

from .feeds import _get, _set
from .jobs import TERMINAL_STATES

DAYS, LAST = "keeping.days", "keeping.last"
LEAST = 7
_ENDED = "SELECT id FROM jobs WHERE state IN ({})".format(",".join(f"'{state}'" for state in TERMINAL_STATES if state != "approval_required"))
LOGS = {
    "model_calls": ("calls of the model", "ts < ?"),
    "job_logs": ("lines of jobs that ended", f"ts < ? AND stream <> 'reminder' AND job_id IN ({_ENDED})"),
    "notifications": ("notices that were shown", "ts < ?"),
}


class KeepingError(ValueError):
    """A time that makes no sense."""


def days(db: Any) -> int:
    return int(_get(db, DAYS, 0) or 0)


def keep(db: Any, count: int) -> None:
    """0 switches it off."""
    if count and not LEAST <= count <= 3650:
        raise KeepingError(f"logs are kept for {LEAST} to 3650 days, or for good with off")
    _set(db, DAYS, count or None)


def _before(count: int, now: datetime) -> str:
    return (now - timedelta(days=count)).astimezone(timezone.utc).isoformat(timespec="seconds")


def old(db: Any, count: int, now: datetime) -> dict[str, int]:
    return {table: int(db.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {which}", (_before(count, now),)).fetchone()[0]) for table, (_, which) in LOGS.items()}


def prune(db: Any, count: int, now: datetime) -> dict[str, int]:
    gone = {}
    try:
        for table, (_, which) in LOGS.items():
            gone[table] = db.conn.execute(f"DELETE FROM {table} WHERE {which}", (_before(count, now),)).rowcount
        db.conn.commit()
    except Exception:
        db.conn.rollback()
        raise
    if any(gone.values()):
        db.secure_vacuum()
    _set(db, LAST, {"at": now.isoformat(timespec="seconds"), "gone": gone})
    return gone


def when_due(app: Any, now: datetime | None = None) -> dict[str, int] | None:
    """For the jobs worker: once a day, and only when the owner set a time."""
    now, count = now or datetime.now(timezone.utc), days(app.db)
    last = _get(app.db, LAST, None)
    if count < LEAST or (last and timedelta(0) <= now - datetime.fromisoformat(last["at"]) < timedelta(days=1)):
        return None
    return prune(app.db, count, now)


def says(db: Any, now: datetime) -> list[str]:
    count, last = days(db), _get(db, LAST, None)
    found = old(db, count or 90, now)
    lines = [f"Technical logs older than {count} days are deleted once a day." if count else "All logs are kept. To keep the technical ones for 90 days only: sakura logs keep 90",
             f"Older than {count or 90} days now: " + ", ".join(f"{found[table]} {about}" for table, (about, _) in LOGS.items()) + "."]
    if last:
        lines.append(f"Last time, {datetime.fromisoformat(last['at']).astimezone():%-d %B %H:%M}: {sum(last['gone'].values())} deleted.")
    return [*lines, "Never touched: notes, records, conversations, reminders, approvals and the audit log."]
