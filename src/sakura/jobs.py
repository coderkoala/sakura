"""Persistent local jobs and reminders stored in SQLite with optional systemd user units.

Jobs survive terminal closure/restarts. Capability jobs go through the typed executor and
independent verification; command jobs require a separate verify argv and are never
considered successful from exit code zero alone.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from calendar import monthrange
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .approvals import ApprovalError
from .capabilities import CapabilityContext, off_limits
from .focus import quiet_until
from .devices import SECOND_STEP, chosen, missed, tell_phone
from .db import Database, utc_now
from .executor import Executor
from .privacy import redact_secrets
from .proc import CancelToken, run_process
from .session import SessionError

TERMINAL_STATES = ("succeeded", "failed", "verification_failed", "cancelled", "denied", "approval_invalid", "approval_required")
SCHEDULED_APPROVAL_AFTER_SECONDS = 24 * 60 * 60  # an approval for a later run lasts 24 hours after its scheduled time
SCHEDULED_APPROVAL_SLACK_SECONDS = 10  # covers the truncation to whole seconds between now and due
MOST_NAGS = 5
MAX_LOG_CHARS = 100_000  # of what a command, or its check, prints
ACTIVE_STATES = ("queued", "scheduled", "running", "approval_required")
WORKER_HEARTBEAT_KEY = "jobs.worker.last_seen"


class JobError(RuntimeError):
    pass


class JobApprovalRequired(JobError):
    def __init__(self, approval_id: str, digest: str, preview: dict[str, Any] | None = None):
        super().__init__(
            f"approval required before scheduling; approve {approval_id} with digest {digest} then resubmit with --approval-id {approval_id}"
        )
        self.approval_id = approval_id
        self.digest = digest
        self.preview = preview or {}


def _now_dt(now: datetime | None = None) -> datetime:
    return now or datetime.now(timezone.utc)


def parse_duration_seconds(value: str | int | float) -> int:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = int(value)
    elif isinstance(value, str):
        text = value.strip().lower()
        match = re.fullmatch(r"(\d+)\s*(s|sec|secs|seconds|m|min|mins|minutes|h|hour|hours|d|day|days)?", text)
        if not match:
            raise JobError(f"invalid duration: {value!r} (use e.g. 60, 30s, 5m, 2h, 1d)")
        mult = {
            None: 1,
            "s": 1,
            "sec": 1,
            "secs": 1,
            "seconds": 1,
            "m": 60,
            "min": 60,
            "mins": 60,
            "minutes": 60,
            "h": 3600,
            "hour": 3600,
            "hours": 3600,
            "d": 86400,
            "day": 86400,
            "days": 86400,
        }[match.group(2)]
        seconds = int(match.group(1)) * mult
    else:
        raise JobError("invalid duration")
    if seconds <= 0:
        raise JobError("duration must be positive")
    return seconds


WAITS = "waits for the network"


def online() -> bool:
    """Whether any real network is connected. Nothing is asked and nothing is sent."""
    try:
        rows = [line.split() for name in ("route", "ipv6_route") for line in Path("/proc/net", name).read_text().splitlines()]
    except OSError:
        return True  # not known, so try
    names = {row[0] for row in rows if len(row) == 11 and row[0] != "Iface"} | {row[-1] for row in rows if len(row) == 10 and row[0] == "0" * 32 and row[1] == "00"}
    return any(not re.match(r"(?:lo$|docker|br-|virbr|veth|podman|lxc)", each) for each in names)


def needs_network(row: Any) -> bool:
    try:
        payload = json.loads(row["payload_json"])
    except (TypeError, ValueError):
        return False
    return bool(payload.get("online")) or str(payload.get("capability_id", "")).startswith(("remote.", "web.", "browser."))


_WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_PARTS = {"morning": 8, "noon": 12, "afternoon": 14, "evening": 18, "night": 20, "tonight": 20}
_CLOCK = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?")
_DAY = re.compile(r"(?:(?:on |next |this )?(?P<day>today|day after tomorrow|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day))?\s*(?:in the |this |at )?(?P<part>morning|noon|afternoon|evening|night|tonight)?"
                  r"(?:(?:^|\s+)(?:at\s+)?(?P<clock>\d{1,2}(?::\d{2})?\s*(?:am|pm)?))?")


def parse_when(value: str | None, now: datetime | None = None) -> str:
    current = _now_dt(now)
    # A moment in UTC says when it is, not where the owner is: "tomorrow 9am" is nine in the morning here.
    local = current if now is not None and current.utcoffset() else current.astimezone()
    if value is None or not str(value).strip():
        return current.astimezone(timezone.utc).isoformat(timespec="seconds")
    text = str(value).strip()
    lowered = text.lower()
    if lowered.startswith("+"):
        seconds = parse_duration_seconds(lowered[1:])
        return (current + timedelta(seconds=seconds)).astimezone(timezone.utc).isoformat(timespec="seconds")
    match = re.fullmatch(r"in\s+(.+)", lowered)
    if match:
        seconds = parse_duration_seconds(match.group(1))
        return (current + timedelta(seconds=seconds)).astimezone(timezone.utc).isoformat(timespec="seconds")
    # A day by name and a part of the day: "friday 9am", "tomorrow morning", "tonight". A day alone means nine in the morning.
    named = _DAY.fullmatch(lowered)
    if named and (named["day"] or named["part"]) and not (named["day"] == "today" and not (named["part"] or named["clock"])):
        clock = _CLOCK.fullmatch(named["clock"] or "")
        hour, minute = _PARTS.get(named["part"] or "", 9), 0
        if clock:
            hour, minute = int(clock[1]), int(clock[2] or 0)
            if (clock[3] and not 1 <= hour <= 12) or hour > 23 or minute > 59:
                raise JobError(f"invalid time of day: {value!r}")
            late = clock[3] == "pm" or (not clock[3] and hour < 12 and named["part"] in ("afternoon", "evening", "night", "tonight"))
            hour = hour % 12 + (12 if late else 0) if clock[3] or late else hour
        word = named["day"]
        ahead = {None: 0, "today": 0, "tomorrow": 1, "day after tomorrow": 2}.get(word)
        if ahead is None:  # a weekday is the next one, never today
            ahead = (_WEEK.index(word[:3]) - local.weekday() - 1) % 7 + 1
        day = local.date() + timedelta(days=ahead)
        return local.replace(year=day.year, month=day.month, day=day.day, hour=hour, minute=minute, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")
    # Local time-of-day forms: "22:00", "at 22:00", "tomorrow 9:30", "today 18:15", "10pm".
    clock = re.fullmatch(r"(?:(today|tomorrow)\s+)?(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", lowered)
    if clock and (":" in lowered or clock.group(4) or lowered.startswith(("at ", "today ", "tomorrow ", "today at ", "tomorrow at "))):
        day_word, hour_text, minute_text, ampm = clock.groups()
        hour, minute = int(hour_text), int(minute_text or 0)
        if ampm:
            if not 1 <= hour <= 12:
                raise JobError(f"invalid time of day: {value!r}")
            hour = hour % 12 + (12 if ampm == "pm" else 0)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise JobError(f"invalid time of day: {value!r}")
        days = 1 if day_word == "tomorrow" else 0
        day = local.date() + timedelta(days=days)
        candidate = local.replace(
            year=day.year, month=day.month, day=day.day,
            hour=hour, minute=minute, second=0, microsecond=0,
        )
        if day_word is None and candidate <= local:
            candidate += timedelta(days=1)
        return candidate.astimezone(timezone.utc).isoformat(timespec="seconds")
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    dated = re.fullmatch(r"(\d{4}-\d\d-\d\d)(?:,? at|,|t)? ?(\d{1,2})(?::([0-5]\d))? ?([ap])\.?m\.?", lowered)
    if dated and 1 <= int(dated[2]) <= 12:  # 2027-01-10 9am
        candidate = f"{dated[1]}T{int(dated[2]) % 12 + (12 if dated[4] == 'p' else 0):02d}:{dated[3] or '00'}"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise JobError(
            f"invalid time {value!r}; use ISO-8601, a local time such as 'at 22:00', 'tomorrow 9:30', 'friday 9am' or 'tonight', or relative forms such as '+10m'"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=local.tzinfo)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")

def _is_due(due_at: str | None, now: datetime) -> bool:
    if not due_at:
        return True
    try:
        parsed = datetime.fromisoformat(due_at)
    except ValueError:
        return True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed <= now


def _systemd_quote(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_@%+=:,./-]+", value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def next_month(moment: datetime, day: int, months: int = 1) -> datetime:
    """The same time of day on that day, one month or more later, or on its last day when it is shorter."""
    here = moment.astimezone()
    year, month = here.year + (here.month - 1 + months) // 12, (here.month - 1 + months) % 12 + 1
    clock = here.replace(tzinfo=None, year=year, month=month, day=min(day, monthrange(year, month)[1]))
    return clock.astimezone().astimezone(timezone.utc)


def in_hours(moment: datetime, between: list[str] | None) -> datetime:
    """The same moment, or the next beginning of the hours in which it may come. `between`: ["09:00", "17:00"], both included."""
    if not between:
        return moment
    here = moment.astimezone()
    if between[0] <= f"{here:%H:%M}" <= between[1]:
        return moment
    day = here.date() + timedelta(days=int(f"{here:%H:%M}" > between[1]))
    hour, minute = map(int, between[0].split(":"))
    return datetime(day.year, day.month, day.day, hour, minute).astimezone().astimezone(timezone.utc)


def next_time(due: datetime, interval: int, payload: dict[str, Any]) -> datetime:
    """When something that repeats comes again after `due`. `skip` in the payload: times that are left out."""
    while True:
        due = next_month(due, payload["month_day"], payload.get("months", 1)) if payload.get("month_day") else due + timedelta(seconds=int(interval))
        due = in_hours(due, payload.get("between"))
        if not day_off(due, payload) and due.isoformat(timespec="seconds") not in payload.get("skip", ()):
            return due


def is_over(due: datetime, payload: dict[str, Any]) -> bool:
    """Whether something that repeats has come to its end before this time (`until` in the payload)."""
    return bool(payload.get("until")) and due >= datetime.fromisoformat(payload["until"])


def is_weekend(moment: datetime) -> bool:
    return moment.astimezone().weekday() > 4


def day_off(moment: datetime, payload: dict[str, Any]) -> bool:
    """Whether something that repeats leaves out this day: `workdays` the weekend, `days` every weekday that is not in it (Monday is 0), `no_holidays` the public holidays."""
    if payload.get("no_holidays"):
        from .nepal import public_holiday

        if public_holiday(moment.astimezone().date()):
            return True
    return bool(payload.get("workdays") and is_weekend(moment) or payload.get("days") and moment.astimezone().weekday() not in payload["days"])


class JobManager:
    def __init__(
        self,
        db: Database,
        executor: Executor,
        *,
        systemd_dir: Path | None = None,
        default_timeout_s: float = 300.0,
        repo_root: Path | None = None,
        session_manager=None,
    ):
        self.db = db
        self.executor = executor
        self.systemd_dir = systemd_dir
        self.default_timeout_s = default_timeout_s
        self.repo_root = repo_root
        self.session_manager = session_manager
        self.asleep: Callable[[], bool] = lambda: False
        self.online: Callable[[], bool] = online
        self.each_minute: Callable[[], Any] | None = None  # the rules of the owner

    # ---- row helpers -----------------------------------------------------

    def _decode(self, row) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        for key in ("payload_json", "result_json", "verification_json"):
            raw = item.get(key)
            target = key.replace("_json", "")
            try:
                item[target] = json.loads(raw) if raw else None
            except (TypeError, json.JSONDecodeError):
                item[target] = None
        item["cancel_requested"] = bool(item.get("cancel_requested"))
        item["pause_requested"] = bool(item.get("pause_requested"))
        return item

    def get(self, job_id: str) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        item = self._decode(row)
        if item is None:
            raise JobError(f"job not found: {job_id}")
        return item

    def list(self, state: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if state:
            rows = self.db.conn.execute(
                "SELECT * FROM jobs WHERE state = ? ORDER BY created_at DESC, id DESC LIMIT ?",
                (state, int(limit)),
            ).fetchall()
        else:
            rows = self.db.conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC, id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [self._decode(row) for row in rows]

    def logs(self, job_id: str, tail: int | None = None) -> list[dict[str, Any]]:
        self.get(job_id)
        if tail is not None:
            rows = self.db.conn.execute(
                """SELECT id, job_id, ts, stream, line FROM (
                       SELECT * FROM job_logs WHERE job_id = ? ORDER BY id DESC LIMIT ?
                   ) ORDER BY id ASC""",
                (job_id, int(tail)),
            ).fetchall()
        else:
            rows = self.db.conn.execute(
                "SELECT id, job_id, ts, stream, line FROM job_logs WHERE job_id = ? ORDER BY id",
                (job_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def _append_log(self, job_id: str, stream: str, line: str) -> None:
        if len(line) > 4000:
            line = line[:4000] + "...[truncated]"
        self.db.conn.execute(
            "INSERT INTO job_logs(job_id, ts, stream, line) VALUES(?,?,?,?)",
            (job_id, utc_now(), stream, line),
        )

    def _commit_logs(self) -> None:
        self.db.conn.commit()

    # ---- submission ------------------------------------------------------

    @staticmethod
    def _retry_settings(max_attempts: Any, retry_base_seconds: Any) -> tuple[int, int]:
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 20:
            raise JobError("max_attempts must be a whole number from 1 to 20")
        if (
            isinstance(retry_base_seconds, bool)
            or not isinstance(retry_base_seconds, (int, float))
            or not 0 <= retry_base_seconds <= 86400
        ):
            raise JobError("retry_base_seconds must be a number from 0 to 86400")
        return max_attempts, int(retry_base_seconds)

    def _insert_job(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        due_at: str | None,
        interval_seconds: int | None,
        max_attempts: int = 1,
        retry_base_seconds: int = 60,
    ) -> dict[str, Any]:
        max_attempts, retry_base_seconds = self._retry_settings(max_attempts, retry_base_seconds)
        job_id = "job_" + uuid.uuid4().hex[:16]
        now_dt = datetime.now(timezone.utc)
        due = parse_when(due_at, now_dt)
        state = "scheduled" if not _is_due(due, now_dt) else "queued"
        now = utc_now()
        self.db.conn.execute(
            """INSERT INTO jobs(id, kind, payload_json, state, due_at, interval_seconds,
                   created_at, updated_at, attempts, cancel_requested, max_attempts,
                   retry_base_seconds, pause_requested)
               VALUES(?,?,?,?,?,?,?,?,0,0,?,?,0)""",
            (
                job_id,
                kind,
                json.dumps(payload, sort_keys=True, ensure_ascii=False),
                state,
                due,
                interval_seconds,
                now,
                now,
                max_attempts,
                retry_base_seconds,
            ),
        )
        self.db.conn.commit()
        return self.get(job_id)

    def submit_capability(
        self,
        capability_id: str,
        args: dict[str, Any],
        *,
        due_at: str | None = None,
        interval_seconds: int | None = None,
        actor: str = "user",
        source: str = "cli",
        approval_id: str | None = None,
        max_attempts: int = 1,
        retry_base_seconds: int = 60,
        notify: bool = True,
        when_online: bool = False,
        not_after: str | None = None,
    ) -> dict[str, Any]:
        """`not_after`: when the computer was off or asleep until then, it is left out. Then only a failure is told."""
        if actor != "user":
            raise JobError("only user CLI may schedule jobs; model-proposed actions need explicit approval")
        capability = self.executor.registry.get(capability_id)
        normalized = capability.prepare(args, os.getcwd())
        ctx = CapabilityContext(cwd=os.getcwd(), memory=self.executor.memory_store)
        decision = self.executor.policy.evaluate(
            capability, normalized, ctx, actor="user", source="job"
        )
        if decision.decision == "deny":
            raise JobError("; ".join(decision.reasons))
        digest = decision.digest
        actual_approval = approval_id
        now_dt = datetime.now(timezone.utc)
        due_dt = datetime.fromisoformat(parse_when(due_at, now_dt))
        wait_seconds = max(0.0, (due_dt - now_dt).total_seconds())
        later = wait_seconds > 0
        if decision.requires_approval:
            if approval_id:
                try:
                    record = self.executor.approvals.get(approval_id)
                except ApprovalError as exc:
                    raise JobError(str(exc)) from exc
                if record["status"] != "approved":
                    raise JobError(f"approval {approval_id} is not approved (status={record['status']})")
                if record["capability_id"] != capability_id or record["args_digest"] != digest:
                    raise JobError("approval does not match capability and exact arguments")
                try:
                    expires = datetime.fromisoformat(record["expires_at"])
                except (TypeError, ValueError):
                    raise JobError(f"approval {approval_id} has no valid expiry") from None
                if expires.tzinfo is None:
                    expires = expires.replace(tzinfo=timezone.utc)
                if later and expires <= due_dt:
                    raise JobError(
                        f"approval {approval_id} expires at {record['expires_at']}, before the scheduled time; "
                        "submit again for a fresh approval"
                    )
                if later and expires <= due_dt + timedelta(seconds=SCHEDULED_APPROVAL_AFTER_SECONDS):
                    raise JobError(
                        f"approval {approval_id} expires at {record['expires_at']}, less than 24 hours after the scheduled time; "
                        "submit again for a fresh approval"
                    )
                if not later and expires <= now_dt:
                    raise JobError(f"approval {approval_id} expired at {record['expires_at']}; submit again for a fresh approval")
            else:
                preview = capability.preview(normalized, ctx)
                pending = self.executor.approvals.create_request(
                    capability_id=capability_id,
                    args=normalized,
                    digest=digest,
                    actor="user",
                    source="job",
                    preview=preview,
                    ttl_seconds=(int(wait_seconds) + SCHEDULED_APPROVAL_AFTER_SECONDS + SCHEDULED_APPROVAL_SLACK_SECONDS) if later else self.executor.approval_ttl_seconds,
                )
                raise JobApprovalRequired(pending["id"], digest, preview)
        session_snapshot = None
        if self.session_manager is not None:
            try:
                record = self.session_manager.current()
            except SessionError as exc:
                raise JobError(str(exc)) from exc
            if record is not None:
                snapshot = self.session_manager.snapshot_for_current()
                allowed = record.get("allowed_capabilities")
                if allowed is not None and capability_id not in set(allowed):
                    raise JobError(
                        f"capability {capability_id!r} is not allowed by session ceiling"
                    )
                session_snapshot = snapshot
        payload = {
            "capability_id": capability_id,
            "args": normalized,
            "approval_id": actual_approval,
            "actor": "user",
            "source": "job",
            "args_digest": digest,
            "notify": bool(notify),
            **({"online": True} if when_online else {}),
            **({"not_after": not_after} if not_after else {}),
        }
        if session_snapshot is not None:
            payload["_session_snapshot"] = session_snapshot
        return self._insert_job(
            "capability", payload, due_at=due_at, interval_seconds=interval_seconds,
            max_attempts=max_attempts, retry_base_seconds=retry_base_seconds,
        )

    def submit_command(
        self,
        argv: list[str],
        verify_argv: list[str],
        *,
        cwd: str | None = None,
        due_at: str | None = None,
        interval_seconds: int | None = None,
        max_attempts: int = 1,
        retry_base_seconds: int = 60,
        notify: bool = True,
        when_online: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and "\x00" not in a for a in argv):
            raise JobError("command job requires non-empty argv list")
        if not isinstance(verify_argv, list) or not verify_argv or not all(
            isinstance(a, str) and "\x00" not in a for a in verify_argv
        ):
            raise JobError("command jobs require a separate --verify command for independent verification")
        if self.session_manager is not None:
            try:
                record = self.session_manager.current()
            except SessionError as exc:
                raise JobError(str(exc)) from exc
            if record is not None and self.session_manager.has_restrictions(record):
                raise JobError(
                    "command jobs are not allowed under a restricted session ceiling/budget"
                )
        workdir = str(Path(cwd or os.getcwd()).expanduser().resolve(strict=False))
        payload = {"argv": argv, "verify_argv": verify_argv, "cwd": workdir, "notify": bool(notify), **({"online": True} if when_online else {})}
        return self._insert_job(
            "command", payload, due_at=due_at, interval_seconds=interval_seconds,
            max_attempts=max_attempts, retry_base_seconds=retry_base_seconds,
        )

    def submit_reminder(
        self,
        message: str,
        *,
        due_at: str | None = None,
        interval_seconds: int | None = None,
        max_attempts: int = 1,
        retry_base_seconds: int = 60,
        notify: bool = True,
        nag_seconds: int | None = None,
        phone: bool = False,
        alarm: bool = False,
        workdays: bool = False,
        days: list[int] | None = None,
        month_day: int | None = None,
        months: int = 1,
        skip: list[str] | None = None,
        between: list[str] | None = None,
        until: str | None = None,
        no_holidays: bool = False,
    ) -> dict[str, Any]:
        """`until`: one that repeats no longer comes from this time on. `between`: ["09:00", "17:00"], one that comes many times a day only comes in these hours. `skip`: times of one that repeats which are left out. `month_day`: one that repeats comes once in so many `months`, on that day. `workdays`: one that comes every day leaves out Saturday and Sunday. `days`: one that comes every day comes on these weekdays only, Monday is 0. `nag_seconds`: ask again after that time, up to five times, until the owner says it is done. `alarm`: it rings, also while other messages are held."""
        if nag_seconds is not None and nag_seconds < 60:
            raise JobError("ask again after at least a minute")
        if not isinstance(message, str) or not message.strip():
            raise JobError("reminder message must be non-empty")
        if len(message) > 2000:
            raise JobError("reminder message too long")
        return self._insert_job(
            "reminder",
            {"message": message.strip(), "notify": bool(notify), **({"nag": nag_seconds, "nag_left": MOST_NAGS} if nag_seconds else {}), **({"phone": True} if phone else {}), **({"alarm": True} if alarm else {}), **({"workdays": True} if workdays else {}), **({"no_holidays": True} if no_holidays else {}), **({"days": sorted(set(days))} if days else {}), **({"month_day": month_day, "months": months} if month_day else {}), **({"between": list(between)} if between else {}), **({"until": until} if until else {}), **({"skip": later} if (later := [each for each in skip or () if each > (due_at or "")]) else {})},
            due_at=due_at,
            interval_seconds=interval_seconds,
            max_attempts=max_attempts,
            retry_base_seconds=retry_base_seconds,
        )

    # ---- cancellation / retry -------------------------------------------

    def cancel(self, job_id: str) -> dict[str, Any]:
        job = self.get(job_id)
        now = utc_now()
        if job["state"] in ("queued", "scheduled", "approval_required", "paused"):
            self.db.conn.execute(
                "UPDATE jobs SET state='cancelled', cancel_requested=1, pause_requested=0, updated_at=?, finished_at=? WHERE id=?",
                (now, now, job_id),
            )
            self.db.conn.commit()
        elif job["state"] == "running":
            self.db.conn.execute(
                "UPDATE jobs SET cancel_requested=1, updated_at=? WHERE id=?",
                (now, job_id),
            )
            self.db.conn.commit()
            pid = job.get("pid")
            if isinstance(pid, int) and pid > 0:
                try:
                    os.killpg(pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError, OSError):
                    try:
                        os.kill(pid, signal.SIGTERM)
                    except (ProcessLookupError, PermissionError, OSError):
                        pass
        elif job["state"] != "cancelled":
            raise JobError(f"job {job_id} is already {job['state']}")
        return self.get(job_id)

    def pause(self, job_id: str) -> dict[str, Any]:
        job = self.get(job_id)
        now = utc_now()
        if job["state"] == "paused":
            return job
        if job["state"] in ("queued", "scheduled"):
            self.db.conn.execute(
                "UPDATE jobs SET state='paused', pause_requested=0, updated_at=? WHERE id=?",
                (now, job_id),
            )
            self.db.conn.commit()
        elif job["state"] == "running":
            self.db.conn.execute(
                "UPDATE jobs SET pause_requested=1, updated_at=? WHERE id=?",
                (now, job_id),
            )
            self.db.conn.commit()
        else:
            raise JobError(f"job {job_id} with state {job['state']} cannot be paused")
        return self.get(job_id)

    def resume(self, job_id: str) -> dict[str, Any]:
        job = self.get(job_id)
        if job["state"] != "paused":
            raise JobError(f"job {job_id} is {job['state']}, not paused")
        now_dt = datetime.now(timezone.utc)
        due = job.get("due_at")
        state = "scheduled" if due and not _is_due(due, now_dt) else "queued"
        self.db.conn.execute(
            "UPDATE jobs SET state=?, pause_requested=0, updated_at=? WHERE id=?",
            (state, utc_now(), job_id),
        )
        self.db.conn.commit()
        return self.get(job_id)

    def notifications(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT id, job_id, ts, title, body FROM notifications ORDER BY id DESC LIMIT ?",
            (max(1, min(int(limit), 500)),),
        ).fetchall()
        return [
            {**dict(row), "line": f"{row['title']}: {row['body']}"}
            for row in rows
        ]

    def retry(self, job_id: str) -> dict[str, Any]:
        job = self.get(job_id)
        if job["state"] not in ("failed", "verification_failed", "cancelled", "denied"):
            raise JobError(f"job {job_id} with state {job['state']} cannot be retried")
        now = utc_now()
        self.db.conn.execute(
            """UPDATE jobs SET state='queued', due_at=?, cancel_requested=0, pid=NULL,
                   exit_code=NULL, result_json=NULL, error=NULL, verification_json=NULL,
                   started_at=NULL, finished_at=NULL, updated_at=? WHERE id=?""",
            (now, now, job_id),
        )
        self.db.conn.commit()
        return self.get(job_id)

    # ---- execution -------------------------------------------------------

    def _claim_next(self) -> dict[str, Any] | None:
        conn = self.db.new_connection()
        try:
            conn.execute("BEGIN IMMEDIATE")
            now_dt = datetime.now(timezone.utc)
            rows = conn.execute(
                """SELECT * FROM jobs WHERE state IN ('queued','scheduled')
                   ORDER BY due_at ASC, created_at ASC"""
            ).fetchall()
            candidate = None
            for row in rows:
                if _is_due(row["due_at"], now_dt):
                    if needs_network(row) and not self.online():
                        if row["error"] != WAITS:
                            conn.execute("UPDATE jobs SET error=? WHERE id=?", (WAITS, row["id"]))
                        continue
                    candidate = row
                    break
            if candidate is None:
                conn.commit()
                return None
            now = utc_now()
            conn.execute(
                """UPDATE jobs SET state='running', started_at=?, updated_at=?, attempts=attempts+1, error=NULL
                   WHERE id=? AND state IN ('queued','scheduled')""",
                (now, now, candidate["id"]),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (candidate["id"],)).fetchone()
            return self._decode(row)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            if conn is not self.db.conn:
                conn.close()

    def _cancel_requested(self, job_id: str) -> bool:
        conn = self.db.new_connection()
        try:
            row = conn.execute("SELECT cancel_requested FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return bool(row and row["cancel_requested"])
        finally:
            if conn is not self.db.conn:
                conn.close()

    def run_once(self) -> dict[str, Any] | None:
        job = self._claim_next()
        if job is None:
            return None
        return self._execute_job(job)

    def run_pending(self, max_jobs: int | None = None) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        while max_jobs is None or len(results) < max_jobs:
            result = self.run_once()
            if result is None:
                break
            results.append(result)
        return results

    def worker_last_seen(self) -> str | None:
        row = self.db.conn.execute(
            "SELECT value FROM session_state WHERE key = ?", (WORKER_HEARTBEAT_KEY,)
        ).fetchone()
        return str(row[0]) if row is not None else None

    def _record_worker_heartbeat(self) -> str:
        stamp = utc_now()
        self.db.conn.execute(
            "INSERT INTO session_state(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (WORKER_HEARTBEAT_KEY, stamp),
        )
        self.db.conn.commit()
        return stamp

    def worker(self, *, once: bool = True, poll_interval: float = 1.0, max_jobs: int | None = None) -> int:
        if once:
            self._record_worker_heartbeat()
            processed = len(self.run_pending(max_jobs=max_jobs))
            self._look_at_rules()
            if os.environ.get("SAKURA_SYSTEMD_RUN") == "1":
                processed += self._to_the_second()
            self._record_worker_heartbeat()
            return processed
        looked = 0.0
        try:
            while True:
                self._record_worker_heartbeat()
                if time.monotonic() - looked >= 60 or not looked:
                    looked = time.monotonic()
                    self._look_at_rules()
                did = self.run_once()
                if did is None:
                    time.sleep(max(0.05, poll_interval))
        except KeyboardInterrupt:
            return 0

    def _to_the_second(self, clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> int:
        """The timer of systemd comes once a minute. A reminder that is due within this minute is waited for, so that five minutes are not six."""
        end, did = clock() // 60 * 60 + 57, 0  # and the next minute finds the worker gone
        while (now := clock()) < end:
            row = self.db.conn.execute(
                "SELECT due_at FROM jobs WHERE (kind = 'reminder' OR payload_json LIKE '%not_after%') AND state = 'scheduled' AND due_at <= ? ORDER BY due_at LIMIT 1",
                (datetime.fromtimestamp(end, timezone.utc).isoformat(timespec="seconds"),),
            ).fetchone()
            if row is None:
                break
            if (left := datetime.fromisoformat(row["due_at"]).timestamp() - now) > 0:
                sleep(min(left, 1.0))  # in short steps: it may be cancelled meanwhile
                continue
            if not (ran := len(self.run_pending())):
                break
            did += ran
        return did

    def _look_at_rules(self) -> None:
        """After the jobs: whatever goes wrong with a rule, reminders have been given."""
        try:
            if self.each_minute is not None:
                self.each_minute()
        except Exception as exc:
            print(f"rules: {exc}", file=sys.stderr)

    def _execute_job(self, job: dict[str, Any]) -> dict[str, Any]:
        kind = job["kind"]
        payload = job["payload"] or {}
        if kind == "capability":
            return self._execute_capability_job(job, payload)
        if kind == "command":
            return self._execute_command_job(job, payload)
        if kind == "reminder":
            return self._execute_reminder_job(job, payload)
        return self._finish_job(
            job["id"], "failed", None, None, f"unknown job kind: {kind}", None
        )

    def _execute_capability_job(self, job: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        job_id = job["id"]
        if payload.get("not_after") and utc_now() > payload["not_after"]:
            if payload.get("approval_id"):
                self.executor.approvals.withdraw(payload["approval_id"], "its time was over")
            return self._finish_job(job_id, "failed", None, None, "the computer was off or asleep at that time, so it was left out", None)
        cancel_token = CancelToken(external_check=lambda: self._cancel_requested(job_id))
        ctx = CapabilityContext(
            cwd=os.getcwd(),
            cancel_token=cancel_token,
            default_timeout_s=self.default_timeout_s,
            memory=self.executor.memory_store,
            documents=self.executor.document_store,
            undo_store=self.executor.undo_store,
        )
        session_runtime = None
        if self.session_manager is not None:
            try:
                session_runtime = self.session_manager.runtime_for_job(
                    payload.get("_session_snapshot")
                )
            except SessionError as exc:
                return self._finish_job(
                    job_id, "failed", None, None, str(exc), None
                )
        result = self.executor.execute(
            payload["capability_id"],
            payload.get("args", {}),
            actor="user",
            source="job",
            ctx=ctx,
            approval_id=payload.get("approval_id"),
            session=session_runtime,
            job_id=job_id,
        )
        status = result.status if result.status == "succeeded" else result.status
        return self._finish_job(
            job_id,
            status,
            result.exit_code,
            result.output,
            result.error,
            result.verification,
        )

    def _execute_command_job(self, job: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        job_id = job["id"]
        argv = payload["argv"]
        verify_argv = payload["verify_argv"]
        cwd = payload.get("cwd") or os.getcwd()
        room = MAX_LOG_CHARS

        def log(stream: str, lines: list[str]) -> None:
            """Written while the command runs, so that `jobs logs` shows how far it is."""
            nonlocal room
            for line in redact_secrets("\n".join(lines))[0].split("\n"):
                if room > 0:
                    room -= len(line) + 1
                    self._append_log(job_id, stream, line if room > 0 else "...[the rest is not kept]")
            self._commit_logs()

        def started(pid: int) -> None:
            self.db.conn.execute("UPDATE jobs SET pid=?, updated_at=? WHERE id=?", (pid, utc_now(), job_id))
            self.db.conn.commit()

        token = CancelToken(external_check=lambda: self._cancel_requested(job_id))
        options = dict(timeout_s=self.default_timeout_s, cwd=cwd, cancel_token=token)
        run = run_process(argv, on_start=started, on_lines=log, **options)
        returncode = run.returncode
        if run.error:
            return self._finish_job(job_id, "failed", 127, None, f"failed to start command: {run.error}", None)
        if run.cancelled or self._cancel_requested(job_id):
            return self._finish_job(job_id, "cancelled", returncode, None, "cancelled", None)
        if run.timed_out:
            return self._finish_job(job_id, "failed", returncode, None, "command timed out", None)
        if returncode != 0:
            return self._finish_job(
                job_id, "failed", returncode, None, f"command exited {returncode}", None
            )
        # Independent verification in a separate process.
        room = MAX_LOG_CHARS
        verify = run_process(verify_argv, on_lines=lambda stream, lines: log(f"verify-{stream}", lines), **options)
        if verify.cancelled:
            return self._finish_job(job_id, "cancelled", returncode, None, "verification cancelled", None)
        if verify.timed_out:
            return self._finish_job(job_id, "verification_failed", returncode, None, "verification timed out", None)
        if verify.returncode == 0 and verify.error is None:
            result = {
                "argv": argv,
                "verify_argv": verify_argv,
                "returncode": returncode,
                "verify_returncode": verify.returncode,
            }
            return self._finish_job(
                job_id,
                "succeeded",
                returncode,
                result,
                None,
                {"passed": True, "message": "verification command passed", "details": {"returncode": 0}},
            )
        verification = {
            "passed": False,
            "message": f"verification command failed (exit {verify.returncode})",
            "details": {"returncode": verify.returncode, "stderr": redact_secrets(verify.stderr.strip())[0][:400]},
        }
        return self._finish_job(
            job_id, "verification_failed", returncode, None, verification["message"], verification
        )

    def _execute_reminder_job(self, job: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        job_id = job["id"]
        message = payload.get("message", "")
        self._append_log(job_id, "reminder", message)
        self._commit_logs()
        result = {"message": message, "reminded_at": utc_now()}
        rows = self.db.conn.execute(
            "SELECT line FROM job_logs WHERE job_id = ? AND stream = 'reminder'", (job_id,)
        ).fetchall()
        logged = any(row["line"] == message for row in rows)
        verification = {
            "passed": bool(message) and logged,
            "message": "reminder recorded in job log" if bool(message) and logged else "reminder log missing",
            "details": {"logged": logged},
        }
        if verification["passed"]:
            if payload.get("nag") and payload.get("nag_left", 0) > 0:
                again = datetime.now(timezone.utc) + timedelta(seconds=payload["nag"])
                self._insert_job("reminder", {**payload, "nag_left": payload["nag_left"] - 1, "nag_root": payload.get("nag_root") or job_id}, due_at=again.isoformat(timespec="seconds"),
                                 interval_seconds=None, max_attempts=1, retry_base_seconds=60)
            return self._finish_job(job_id, "succeeded", 0, result, None, verification)
        return self._finish_job(
            job_id, "verification_failed", 0, result, verification["message"], verification
        )

    def _notification_text(self, job_id: str, status: str, error: str | None) -> tuple[str, str] | None:
        row = self.db.conn.execute(
            "SELECT kind, payload_json, result_json FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            payload = {}
        if payload.get("notify") is False or payload.get("not_after") and status == "succeeded":  # the screen is locked: that is seen
            return None
        kind = row["kind"]
        if kind == "reminder":
            return "Sakura reminder", str(payload.get("message") or "reminder")
        label = payload.get("capability_id") or (payload.get("argv") or ["command"])[0]
        body = f"{label}: {status}"
        if error:
            body += f" ({error})"
        elif said := self._answer(payload, row["result_json"]):
            return f"Sakura: {label}", said
        return f"Sakura job {job_id}", body

    def _answer(self, payload: dict[str, Any], result_json: str | None) -> str:
        """What a capability that only looks has found. "It succeeded" would be no answer to a question that was asked for each week."""
        try:
            capability = self.executor.registry.get(payload["capability_id"])
            if capability.answer_fn is None or capability.risk != {"read"}:
                return ""
            result = json.loads(result_json or "null")
            said = capability.answer_fn(self.executor.context(), payload.get("args") or {}, result)
            return "\n".join(said) if isinstance(said, list) else str(said or "")
        except Exception:  # the message about the job matters more than how it reads
            return ""

    def _notify(self, job_id: str, status: str, error: str | None) -> None:
        made = self._notification_text(job_id, status, error)
        if made is None:
            return
        row = self.db.conn.execute("SELECT kind FROM jobs WHERE id = ?", (job_id,)).fetchone()
        payload = json.loads(self.db.conn.execute("SELECT payload_json FROM jobs WHERE id = ?", (job_id,)).fetchone()[0] or "{}") if row["kind"] == "reminder" else {}
        if payload.get("phone") or (payload.get("nag") and MOST_NAGS - payload.get("nag_left", 0) >= SECOND_STEP and chosen(self.db)):
            from .steady import is_muted

            if not quiet_until(self.db) and not is_muted(self.db, *made) and (problem := tell_phone(self.db, made[1])):
                self._append_log(job_id, "phone", problem)
                missed(self.db, made[1], str(payload.get("nag_root") or job_id))
        # A reminder that the owner set is not held by the hours of sleep, only by the switch and a timer.
        self.announce(*made, job_id=job_id, held=row["kind"] != "reminder" and self.asleep(), buttons=row["kind"] == "reminder", through=bool(payload.get("alarm")))

    def announce(self, title: str, body: str, *, job_id: str | None = None, held: bool = False, through: bool = False, buttons: bool = False) -> bool:
        """Keep a notification and show it, unless it is held back. Whether it was shown."""
        title, body = redact_secrets(title)[0][:160], redact_secrets(body)[0][:500]
        self.db.conn.execute(
            "INSERT INTO notifications(ts, job_id, title, body) VALUES(?,?,?,?)",
            (utc_now(), job_id, title, body),
        )
        from .steady import is_muted

        if is_muted(self.db, title, body):
            self.db.conn.commit()
            return False
        if off_limits(f"{title} {body}"):
            title, body = "Sakura", "Something private: sakura jobs notifications"
        if held or (not through and quiet_until(self.db)):  # it stays in `sakura jobs notifications`
            self.db.conn.execute("INSERT INTO session_state(key, value) VALUES('rules.held', '1') ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
            self.db.conn.commit()
            return False
        self.db.conn.commit()
        env = dict(os.environ)
        if through and buttons and job_id and self._ask_apart(job_id, env, rings=True):
            return True  # an alarm rings, also where nothing can be shown
        if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
            return True
        if buttons and not through and job_id and self._ask_apart(job_id, env):
            return True
        binary = shutil.which("notify-send", path=env.get("PATH"))
        if not binary:
            return True
        try:  # the desktop reads tags in the body, and a mail can bring some
            run_process([binary, "--app-name=Sakura", "--", title, html.escape(body, quote=False)], timeout_s=2.0, env=env)
        except Exception:
            pass
        return True

    def _ask_apart(self, job_id: str, env: dict[str, str], rings: bool = False) -> bool:
        """A pop-up with buttons waits for an answer, and what the worker started ends with the worker. So it gets a unit of its own."""
        if self.repo_root is None:
            return False
        ask = [str(self.repo_root / "bin" / "sakura"), "remind", "--ask", job_id]
        return self._apart(ask, env) or rings and self._ring_here(ask, env)

    def read_apart(self, notes: list[int]) -> bool:
        """Read notifications out, one after the other. Only their numbers are on the command line, where others can see it."""
        return bool(notes) and self.repo_root is not None and self._apart([str(self.repo_root / "bin" / "sakura"), "remind", "--read", ",".join(map(str, notes))], dict(os.environ))

    def _apart(self, ask: list[str], env: dict[str, str]) -> bool:
        runner = shutil.which("systemd-run", path=env.get("PATH"))
        if env.get("SAKURA_SYSTEMD_RUN") != "1" or not runner:
            return False
        kept = [f"--setenv={name}={env[name]}" for name in ("SAKURA_HOME", "SAKURA_DB", "SAKURA_CONFIG") if env.get(name)]
        argv = [runner, "--user", "--collect", "--quiet", "--property=RuntimeMaxSec=12h", *kept, *ask]
        try:
            return run_process(argv, timeout_s=5.0, env=env).returncode == 0
        except Exception:
            return False

    @staticmethod
    def _ring_here(ask: list[str], env: dict[str, str]) -> bool:
        """An alarm without a unit of its own. Under systemd it would end with the worker, so there the worker waits for it."""
        try:
            bell = subprocess.Popen(ask, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            return False
        if env.get("SAKURA_SYSTEMD_RUN") == "1":
            with suppress(subprocess.TimeoutExpired):
                bell.wait(330)
        return True

    def _finish_job(
        self,
        job_id: str,
        status: str,
        exit_code: int | None,
        result: dict[str, Any] | None,
        error: str | None,
        verification: dict[str, Any] | None,
    ) -> dict[str, Any]:
        now_dt = datetime.now(timezone.utc)
        now = utc_now()
        row = self.db.conn.execute(
            """SELECT interval_seconds, due_at, payload_json, cancel_requested, pause_requested, max_attempts,
                      retry_base_seconds, attempts FROM jobs WHERE id = ?""",
            (job_id,),
        ).fetchone()
        interval = row["interval_seconds"] if row else None
        cancel_requested = bool(row and row["cancel_requested"])
        pause_requested = bool(row and row["pause_requested"])
        max_attempts = int(row["max_attempts"] or 1) if row else 1
        retry_base = int(row["retry_base_seconds"] or 0) if row else 0
        attempts = int(row["attempts"] or 0) if row else 0
        if status == "cancelled" or cancel_requested:
            status = "cancelled"
        next_state = status
        next_due: datetime | None = None
        auto_retry = False
        if status == "cancelled":
            pass
        elif status in ("failed", "verification_failed") and attempts < max_attempts:
            delay = min(3600, max(0, retry_base) * (2 ** max(0, attempts - 1)))
            next_due = now_dt + timedelta(seconds=delay)
            if pause_requested:
                next_state = "paused"
            else:
                next_state = "scheduled"
                auto_retry = True
            self._append_log(
                job_id,
                "worker",
                f"attempt {attempts}/{max_attempts} failed; "
                + (f"retry in {delay}s" if auto_retry else f"paused before retry in {delay}s")
                + (f": {error}" if error else ""),
            )
        elif status == "succeeded" and interval:
            try:
                base_due = datetime.fromisoformat(row["due_at"]) if row and row["due_at"] else now_dt
            except ValueError:
                base_due = now_dt
            if base_due.tzinfo is None:
                base_due = base_due.replace(tzinfo=timezone.utc)
            next_due = base_due
            payload = json.loads(row["payload_json"])
            while next_due <= now_dt or day_off(next_due, payload):
                next_due = next_time(next_due, interval, payload)
            if is_over(next_due, payload):
                next_due = None  # that was the last time
            else:
                next_state = "paused" if pause_requested else "scheduled"
        self.db.conn.execute(
            """UPDATE jobs SET state=?, finished_at=?, updated_at=?, exit_code=?, result_json=?,
                   error=?, verification_json=?, cancel_requested=?, pause_requested=0, pid=NULL WHERE id=?""",
            (
                next_state,
                now,
                now,
                exit_code,
                json.dumps(result, ensure_ascii=False, default=str) if result is not None else None,
                error,
                json.dumps(verification, ensure_ascii=False, default=str) if verification is not None else None,
                1 if status == "cancelled" else 0,
                job_id,
            ),
        )
        if next_due is not None:
            self.db.conn.execute(
                "UPDATE jobs SET due_at=?, error=? WHERE id=?",
                (next_due.isoformat(timespec="seconds"), error if auto_retry else None, job_id),
            )
            self._append_log(
                job_id,
                "worker",
                ("rescheduled for " if next_state == "scheduled" else "paused until resumed; next due ")
                + next_due.isoformat(timespec="seconds"),
            )
        self.db.conn.commit()
        if not auto_retry:
            self._notify(job_id, status, error)
        return self.get(job_id)

    # ---- systemd user integration ---------------------------------------

    def render_systemd_units(
        self,
        *,
        executable: list[str] | None = None,
    ) -> dict[str, str]:
        if executable is None:
            repo_launcher = self.repo_root / "bin" / "sakura" if self.repo_root else None
            installed = shutil.which("sakura")
            if repo_launcher is not None and repo_launcher.exists():
                executable = [str(repo_launcher)]
            elif installed:
                executable = [installed]
            else:
                executable = [sys.executable, "-m", "sakura"]
        exec_start = " ".join(_systemd_quote(part) for part in [*executable, "jobs", "worker", "--once"])
        service = (
            "[Unit]\n"
            "Description=Sakura persistent jobs worker\n"
            "After=default.target\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            f"ExecStart={exec_start}\n"
            "Environment=SAKURA_SYSTEMD_RUN=1\n"
        )
        timer = (
            "[Unit]\n"
            "Description=Run Sakura persistent jobs and reminders every minute\n\n"
            "[Timer]\n"
            "OnCalendar=*:*:00\n"
            "Persistent=true\n"
            "AccuracySec=5s\n"
            "Unit=sakura-jobs.service\n\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        )
        return {"sakura-jobs.service": service, "sakura-jobs.timer": timer}

    def install_systemd(
        self,
        *,
        directory: Path | None = None,
        dry_run: bool = False,
        executable: list[str] | None = None,
    ) -> dict[str, Any]:
        units = self.render_systemd_units(executable=executable)
        target = Path(directory) if directory else (self.systemd_dir or Path.home() / ".config" / "systemd" / "user")
        paths = {}
        if not dry_run:
            target.mkdir(parents=True, exist_ok=True)
            for name, content in units.items():
                path = target / name
                path.write_text(content, encoding="utf-8")
                path.chmod(0o644)
                paths[name] = str(path)
        else:
            paths = {name: str(target / name) for name in units}
        return {
            "dry_run": dry_run,
            "directory": str(target),
            "files": paths,
            "units": units,
            "next_steps": [
                "systemctl --user daemon-reload",
                "systemctl --user enable --now sakura-jobs.timer",
                "systemctl --user list-timers sakura-jobs.timer",
            ],
        }
