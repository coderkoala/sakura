"""What comes from the phone, and lists that are shared as plain files.

KDE Connect puts what the phone shares into a folder; the owner names one that is for Sakura alone, and thereby switches this on. A sound
becomes a voice memo, a photo a scan, a text goes line by line into the capture inbox. Only `done` and `snooze` do something at once, and both
can be taken back. An approval is never given from there: the phone cannot show exactly what would be approved.
"""

import fcntl
import os
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .desk import finish, snooze
from .devices import DeviceError, chosen, send, tell_phone
from .documents import _is_secret_like
from .feeds import _get, _set
from .filing import PICTURES
from .jobs import JobError, parse_duration_seconds
from .pictures import scan
from .records import RecordError
from .speech import AUDIO_TYPES, transcribe_audio

KEY, TAKEN, BOARDS = "phone.inbox", "taken", "Lists"
MOST_TEXT, MOST_LINES, MOST_AT_ONCE, SETTLED_S = 100_000, 200, 5, 5.0
ORDER = re.compile(r"(done|snooze|later)(?: #?(\d{1,9}))?(?: (?:for )?(\d{1,3} ?(?:m|min|minutes|h|hours?|d|days?)))?[.!]?", re.I)
BUTTONS = (("Done", "phone order done"), ("Later, in an hour", "phone order snooze 1h"), ("What is next", "phone tell"))


# ---------------------------------------------------------------------------
# the folder


def folder(db: Any) -> Path | None:
    kept = _get(db, KEY, None)
    return Path(kept["path"]) if kept else None


def open_folder(db: Any, raw: str | None) -> Path | None:
    """None: nothing is taken from anywhere."""
    if raw is None:
        _set(db, KEY, None)
        return None
    place = Path(raw).expanduser().absolute()
    home = Path.home()
    if place.is_symlink() or home not in place.parents or any(part.startswith(".") for part in place.relative_to(home).parts):
        raise DeviceError("name a folder of its own inside your home folder, such as ~/Phone")
    if place.exists() and (not place.is_dir() or any(each.is_file() for each in place.iterdir())):
        raise DeviceError(f"{place} has files already. Name an empty folder, so that nothing old is taken for something new")
    boards = place / BOARDS
    boards.mkdir(parents=True, exist_ok=True)
    (place / TAKEN).mkdir(exist_ok=True)
    # Lists made before a phone was paired move into the phone folder, so they keep showing and start to sync.
    local = _local_boards(db)
    if local.is_dir() and local.resolve() != boards.resolve():
        for each in sorted(local.glob("*.txt")):
            target = boards / each.name
            if not each.is_symlink() and not target.exists():
                shutil.move(str(each), str(target))
    _set(db, KEY, {"path": str(place)})
    return place


def _free(place: Path) -> Path:
    return next(each for number in range(1, 10_000) if not (each := place if number == 1 else place.with_name(f"{place.stem} ({number}){place.suffix}")).exists())


def _waiting(place: Path, now: float) -> list[Path]:
    """Whole files only: what still grows, is hidden or leads elsewhere stays."""
    out = []
    for each in sorted(place.iterdir()):
        if each.is_symlink() or not each.is_file() or each.name.startswith(".") or each.suffix.lower() in (".part", ".tmp", ".crdownload"):
            continue
        if now - each.stat().st_mtime >= SETTLED_S or now < each.stat().st_mtime:
            out.append(each)
    return sorted(out, key=lambda each: each.suffix.lower() in AUDIO_TYPES)  # listening takes longest


def order(app: Any, text: str) -> str | None:
    """One order after the other: whoever presses Later and then Done at once means both, in that sequence."""
    with open(app.paths.data_dir / "orders.lock", "a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _order(app, text)


def _order(app: Any, text: str) -> str | None:
    """`done`, `done 12`, `snooze 1h`, `snooze 12 1h`. Without a number the last reminder is meant. None: it is no order."""
    match = ORDER.fullmatch(" ".join(text.split()))
    if not match:
        return None
    word, number, wait = match[1].lower(), match[2], match[3] or "1h"
    if word == "done" and match[3]:
        return None
    if number:
        item = app.records.get(int(number))
        if word == "done":
            app.records.log(int(number))
            return f"Done: {item['title']}"
        app.jobs.submit_reminder(item["title"], due_at="+" + wait.replace(" ", ""), phone=True)
        return f"Again in {wait}: {item['title']}"
    last = next(iter(sorted((each for each in app.jobs.list(limit=500) if each["kind"] == "reminder" and each["state"] == "succeeded" and each.get("finished_at")), key=lambda each: each["finished_at"], reverse=True)), None)
    if last is None:
        raise JobError("no reminder has come yet")
    message = str(last["payload"]["message"])
    if word == "done":
        finish(app, last["id"])
        return f"Done: {message}"
    parse_duration_seconds(wait.replace(" ", ""))
    snooze(app, last["id"], "+" + wait.replace(" ", ""))
    return f"Again in {wait}: {message}"


def _take(app: Any, path: Path) -> str:
    kind = path.suffix.lower()
    if _is_secret_like(path):
        raise DeviceError(f"{path.name} looks like a key or a secret, and I do not read those")
    if kind in AUDIO_TYPES:
        heard = transcribe_audio(app.config, path)
        memo = app.voice.add(heard["text"], source="phone", origin=path.name)
        return f"voice memo #{memo['id']}: {memo['title']}"
    if kind in PICTURES or kind == ".pdf":
        kept = scan(app, str(path))
        return f"scan #{kept['id']}: {kept['title']}, {kept['words']} words"
    if kind in (".txt", ".md", ""):
        if path.stat().st_size > MOST_TEXT:
            raise DeviceError(f"{path.name} is too long for the inbox")
        text = path.read_text(encoding="utf-8")
        if board := board_of(app, path.stem):
            return merged(board, text)
        said, count = [], 0
        for line in [each.strip() for each in text.splitlines() if each.strip()][:MOST_LINES]:
            try:
                done = order(app, line)
            except (JobError, RecordError) as exc:  # the other lines still count
                done = f"{line}: {exc}"
            if done:
                said.append(done)
            else:
                app.captures.add(line[:1000], source="phone")
                count += 1
        return ". ".join(said + ([f"{count} in the capture inbox"] if count else [])) or "it is empty"
    raise DeviceError(f"I do not know what to do with {path.name}. It stays in the folder")


def arrivals(app: Any, now: float | None = None) -> list[dict[str, Any]]:
    """The worker calls this. What was taken moves to `taken`; what was not stays, and is not tried again before it changes."""
    place = folder(app.db)
    if place is None or not place.is_dir():
        return []
    left, out = _get(app.db, f"{KEY}.left", {}), []
    for path in _waiting(place, now if now is not None else time.time()):
        mark = f"{path.stat().st_size}.{path.stat().st_mtime_ns}"
        if left.get(path.name) == mark:
            continue
        if len(out) >= MOST_AT_ONCE:
            break
        try:
            target = _free(place / TAKEN / path.name)
            if path.suffix.lower() in PICTURES or path.suffix.lower() == ".pdf":  # the scan remembers where the file is
                target.parent.mkdir(exist_ok=True)
                path.rename(target)
                try:
                    said = _take(app, target)
                except Exception:
                    target.rename(path)
                    raise
            else:
                said = _take(app, path)
                target.parent.mkdir(exist_ok=True)
                path.rename(target)
            left.pop(path.name, None)
            out.append({"file": path.name, "ok": True, "said": said})
        except (ValueError, OSError, RuntimeError, LookupError) as exc:
            left[path.name] = mark
            out.append({"file": path.name, "ok": False, "said": str(exc)[:300]})
        if path.suffix.lower() in AUDIO_TYPES:
            break  # listening takes a while; reminders come first
    there = {each.name for each in place.iterdir()}
    _set(app.db, f"{KEY}.left", {name: mark for name, mark in left.items() if name in there} or None)
    if out:
        app.jobs.announce("From your phone", "\n".join(f"{each['file']}: {each['said']}" for each in out))
    return out


def next_line(app: Any) -> str:
    from .upkeep import dash, dash_lines

    return ". ".join(dash_lines(dash(app.executor.context(), datetime.now(timezone.utc)))[:4])


def tell_next(app: Any) -> str:
    text = next_line(app)
    if problem := tell_phone(app.db, text):
        raise DeviceError(problem)
    return text


# ---------------------------------------------------------------------------
# lists as plain files: `[ ] milk`, `[x] bread (Asha)`

ROW = re.compile(r"\s*(?:[-*] )?(?:\[([ xX✓])\] ?)?(.*\S)\s*")


def _local_boards(db: Any) -> Path:
    """Where lists live before a phone folder is named: beside Sakura's own database, on this computer only."""
    return Path(db.path).parent / BOARDS


def _boards(app: Any) -> Path:
    """The phone's folder when one is named, else a local folder, so a shopping list works before any phone is paired."""
    place = folder(app.db)
    return (place / BOARDS) if place is not None else _local_boards(app.db)


def board_of(app: Any, name: str) -> Path | None:
    """The list that is meant, also when the phone called its copy `Shopping (1)` or `Shopping-1`."""
    plain = re.sub(r"(?: ?\(\d+\)|[-_]\d+)$", "", " ".join(name.split())).lower()
    return next((each for each in sorted(_boards(app).glob("*.txt")) if not each.is_symlink() and each.stem.lower() in (plain, name.lower())), None)


GROCERIES = {"shopping", "grocery", "groceries", "shopping list", "grocery list"}


def list_meant(app: Any, name: str) -> Path | None:
    """What somebody who speaks calls a list: "the grocery list" is Shopping when there is no other for groceries. Files from a phone are matched by `board_of` alone."""
    if found := board_of(app, name):
        return found
    plain = re.sub(r"^(?:the|my) ", "", " ".join(name.lower().split()))
    names = [plain.removesuffix(" list"), *(sorted(GROCERIES) if plain in GROCERIES else [])]
    return next((found for each in names if (found := board_of(app, each))), None)


def rows_of(text: str) -> list[tuple[bool, str]]:
    out: dict[str, tuple[bool, str]] = {}
    for line in text.splitlines()[:2000]:
        if match := ROW.fullmatch(line):
            what = " ".join(match[2].split())[:300]
            old = out.get(what.lower())
            out[what.lower()] = (bool(match[1] and match[1] != " ") or bool(old and old[0]), old[1] if old else what)
    return list(out.values())


def write(path: Path, rows: list[tuple[bool, str]]) -> None:
    part = path.with_name(f".{path.name}.part")
    part.write_text("".join(f"[{'x' if done else ' '}] {what}\n" for done, what in sorted(rows, key=lambda each: each[0])), encoding="utf-8")
    os.replace(part, path)


def merged(path: Path, text: str) -> str:
    """What somebody else added or ticked comes in. A line that is missing there stays here: perhaps their copy was old."""
    mine, theirs = {what.lower(): (done, what) for done, what in rows_of(path.read_text(encoding="utf-8"))}, rows_of(text)
    new = [what for _done, what in theirs if what.lower() not in mine]
    ticked = [mine[what.lower()][1] for done, what in theirs if done and what.lower() in mine and not mine[what.lower()][0]]
    for done, what in theirs:
        old = mine.get(what.lower())
        mine[what.lower()] = (done or bool(old and old[0]), old[1] if old else what)
    write(path, list(mine.values()))
    return f"{path.stem}: " + (", ".join([*(["new " + ", ".join(new[:10])] if new else []), *(["done " + ", ".join(ticked[:10])] if ticked else [])]) or "nothing new")


def board(app: Any, name: str, *, add: list[str] | None = None, done: str | None = None, clear: bool = False, all_done: bool = False) -> dict[str, Any]:
    if not re.fullmatch(r"[^\W_][\w &'-]{0,60}", name):
        raise DeviceError("a list has a plain name, such as Shopping")
    path = list_meant(app, name)
    if path is None:
        if not add:
            known = [each.stem for each in sorted(_boards(app).glob("*.txt"))]
            raise DeviceError(f"there is no list {name}. " + (f"There is: {', '.join(known)}" if known else f"To begin one: sakura board {name} --add milk"))
        path = _boards(app) / f"{name}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    rows = rows_of(path.read_text(encoding="utf-8"))
    for each in add or []:
        what = " ".join(each.split())[:300]
        if not what:
            continue
        rows = [row for row in rows if row[1].lower() != what.lower()] + [(False, what)]  # wanted again
    if done:
        fitting = [each for each in rows if not each[0] and done.lower() in each[1].lower()]
        exact = [each for each in fitting if each[1].lower() == done.lower()]
        if len(exact or fitting) != 1:
            raise DeviceError(f"{'nothing open' if not fitting else 'more than one line'} on {path.stem} fits {done}")
        rows = [(True, row[1]) if row == (exact or fitting)[0] else row for row in rows]
    if all_done:
        rows = [(True, what) for _ticked, what in rows]
    if clear:
        rows = [row for row in rows if not row[0]]
    if add or done or clear or all_done:
        write(path, rows)
    return {"name": path.stem, "file": str(path), "open": [what for ticked, what in rows if not ticked], "done": [what for ticked, what in rows if ticked]}


def share(app: Any, name: str) -> dict[str, Any]:
    if chosen(app.db) is None:
        raise DeviceError("no phone is chosen: sakura phone use NAME")
    return send(app, board(app, name)["file"], "phone")


def buttons(program: str | None = None) -> list[dict[str, str]]:
    """What to enter under `Run commands` of the phone in KDE Connect, once."""
    sakura = program or shutil.which("sakura") or "sakura"
    return [{"name": name, "command": f"{sakura} {command}"} for name, command in BUTTONS]
