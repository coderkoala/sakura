"""Things that make Sakura fit its owner over time: what to be silent about, a trial of the rules, proof for goals, and old papers to the trash."""

import os
import time as clock
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .capabilities import is_sensitive_path
from .db import local_day
from .documents import _is_secret_like
from .feeds import _get, _set
from .history import _shown, _sorted, everything
from .records import RecordError
from .threads import _telling
from .undo import UndoError, move_to_trash

MUTED, TRIAL, TRIED = "rules.muted", "rules.trial", "rules.tried"
MOST_FILES, MOST_TRIED = 500, 300


# ---------------------------------------------------------------------------
# not again


def mute(db: Any, words: str, days: int | None = None, now: datetime | None = None) -> dict[str, Any]:
    text = " ".join(words.lower().split())
    if len(text) < 4 or len(text) > 120:
        raise RecordError("say 4 to 120 letters of what you do not want to see")
    until = ((now or datetime.now(timezone.utc)) + timedelta(days=days)).isoformat(timespec="seconds") if days else None
    _set(db, MUTED, [*(each for each in _get(db, MUTED, []) if each["words"] != text), {"words": text, "until": until}][-100:])
    return {"words": text, "until": until}


def unmute(db: Any, words: str) -> None:
    kept, text = _get(db, MUTED, []), " ".join(words.lower().split())
    left = [each for each in kept if each["words"] != text]
    if len(left) == len(kept):
        raise RecordError(f"nothing is muted as {text!r}")
    _set(db, MUTED, left)


def muted(db: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    moment = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    return [each for each in _get(db, MUTED, []) if each["until"] is None or each["until"] > moment]


def is_muted(db: Any, *texts: str) -> bool:
    said = " ".join(" ".join(texts).lower().split())
    return any(each["words"] in said for each in muted(db))


# ---------------------------------------------------------------------------
# a trial of the rules


def trial(db: Any, days: int | None, now: datetime | None = None) -> dict[str, Any] | None:
    """For some days rules only say what they would do. They go on like that until the owner ends it."""
    if days is None:
        _set(db, TRIAL, None)
        return None
    if not 1 <= days <= 60:
        raise RecordError("a trial takes 1 to 60 days")
    begin = now or datetime.now(timezone.utc)
    new = {"since": begin.isoformat(timespec="seconds"), "until": (begin + timedelta(days=days)).isoformat(timespec="seconds"), "told": False}
    _set(db, TRIAL, new)
    _set(db, TRIED, None)
    return new


def on_trial(app: Any, now: datetime) -> bool:
    kept = _get(app.db, TRIAL, None)
    if kept and not kept["told"] and now.isoformat(timespec="seconds") >= kept["until"]:
        _set(app.db, TRIAL, {**kept, "told": True})
        app.jobs.announce("Sakura", "The trial of your rules is over. What they would have done: sakura trial. To let them act: sakura trial off")
    return kept is not None


def would(db: Any, now: datetime, rule: str, do: str, what: str) -> None:
    rows = _get(db, TRIED, [])
    _set(db, TRIED, [*rows, {"id": max((each["id"] for each in rows), default=0) + 1, "at": now.isoformat(timespec="seconds"), "rule": rule, "do": do, "what": what[:160], "good": None}][-MOST_TRIED:])


def rate(db: Any, numbers: list[int], good: bool) -> int:
    rows = _get(db, TRIED, [])
    if missing := sorted(set(numbers) - {each["id"] for each in rows}):
        raise RecordError(f"there is no number {missing[0]} in the trial")
    _set(db, TRIED, [{**each, "good": good} if each["id"] in numbers else each for each in rows])
    return len(set(numbers))


def verdicts(db: Any) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for each in _get(db, TRIED, []):
        row = out.setdefault(each["rule"], {"rule": each["rule"], "times": 0, "good": 0, "bad": 0})
        row["times"] += 1
        row["good"] += each["good"] is True
        row["bad"] += each["good"] is False
    for row in out.values():
        row["idea"] = "take it out, or change it" if row["bad"] > row["good"] else "keep it" if row["good"] else "not rated yet"
    return sorted(out.values(), key=lambda each: (-each["bad"], each["rule"]))


# ---------------------------------------------------------------------------
# what was done for a goal


def evidence(ctx: Any, goal: dict[str, Any], today: date, days: int = 7) -> dict[str, Any]:
    """What was finished, worked on or written in these days that shares telling words with the goal."""
    wanted, first = _telling(f"{goal['title']} {goal['notes']}"), (today - timedelta(days=days - 1)).isoformat()
    title = _telling(goal["title"])
    found = []
    for each in _sorted(everything(ctx)):
        if each["kind"] == "goal" or not each["day"] or not first <= each["day"] <= today.isoformat() or not (each["done"] or each["kind"] in ("time", "journal", "note", "commit", "measure", "habit", "reading")):
            continue
        words = _telling(f"{each['text']} {each['more']}")
        if words & title or len(words & wanted) >= 2:
            found.append(_shown(each))
    minutes = 0
    for item in ctx.records.list("time", closed=True, today=today):
        if _telling(f"{item['title']} {item['fields'].get('project', '')}") & title:
            minutes += sum(each["value"] or 0 for each in ctx.records.log_of(item["id"]) if each["on_date"] >= first)
    notes = [each for each in goal["updates"] if (local_day(each["created_at"]) or "") >= first]
    return {"goal": goal["title"], "id": goal["id"], "progress": goal["progress"], "from": first, "items": found[:15], "minutes": round(minutes), "updates": len(notes)}


# ---------------------------------------------------------------------------
# old papers


def retire(app: Any, folder: Path, years: int, today: date, env: dict[str, str], *, yes: bool = False) -> dict[str, Any]:
    """Files that nobody changed for years, to the trash. `sakura undo` brings them back while they are there."""
    root = folder.expanduser().absolute()
    if not root.is_dir() or root.is_symlink():
        raise RecordError(f"there is no folder {root}")
    if root in (Path("/"), Path.home()) or root in Path.home().parents:
        raise RecordError("choose a folder of papers, not the whole home folder")
    if years < 1:
        raise RecordError("--years is at least 1")
    if is_sensitive_path(root):
        raise RecordError(f"{root} holds keys or settings, and I leave those alone")
    before = clock.mktime((today - timedelta(days=round(365.25 * years))).timetuple())
    found = []
    for place, folders, names in os.walk(root):
        # A folder with a repository or a program in it is one thing, and its parts are old for a reason.
        folders[:] = [] if ".git" in folders or ".git" in names else [each for each in folders if not each.startswith(".") and not (Path(place) / each).is_symlink()]
        if ".git" in names or (Path(place) / ".git").exists():
            continue
        for name in names:
            path = Path(place) / name
            if name.startswith(".") or path.is_symlink() or not path.is_file() or _is_secret_like(path) or is_sensitive_path(path):
                continue
            info = path.stat()
            if info.st_mtime < before:
                found.append((path, info))
    found.sort(key=lambda each: str(each[0]))
    if yes and len(found) > MOST_FILES:
        raise RecordError(f"that are {len(found)} files, more than {MOST_FILES} at once. Take a smaller folder")
    out = {"folder": str(root), "years": years, "files": [str(path) for path, _ in found], "bytes": sum(info.st_size for _, info in found), "moved": 0}
    if not yes or not found:
        return out
    actions: list[dict[str, Any]] = []
    problem = ""
    for path, info in found:
        try:
            if path.stat().st_mtime_ns != info.st_mtime_ns:
                continue  # somebody uses it after all
            actions.append({"kind": "restore_trash", "path": str(path), **move_to_trash(path, env)})
        except (UndoError, OSError) as exc:
            problem = str(exc)
            break
    if actions:
        app.undo.record(audit_id=None, capability_id="files.retire", summary=f"{len(actions)} old files to the trash", actions=list(reversed(actions)))
    return {**out, "moved": len(actions), "problem": problem}
