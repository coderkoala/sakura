"""The phone, other computers, backups, and whether all is up after a start.

The phone is reached with KDE Connect, over the owner's own network and encrypted between the two; no service in between. Other
computers are those in `remote.toml`. Sending is a command of the owner, or a reminder and a rule that the owner told to use the phone.
"""

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .capabilities import CapabilityContext, CapabilityError, is_sensitive_path
from .documents import _is_secret_like
from .privacy import redact_secrets
from .proc import run_process

KEY = "phone"
MISSED, MOST_MISSED = "phone.missed", 20
SECOND_STEP = 2  # from which time of asking again a reminder also goes to the phone

Run = Callable[..., Any]


class DeviceError(ValueError):
    pass


# ---------------------------------------------------------------------------
# the phone


def _connect(run: Run, *argv: str, timeout_s: float = 10.0) -> str:
    if not shutil.which("kdeconnect-cli"):
        raise DeviceError("this needs KDE Connect: sudo apt install kdeconnect, and its app on the phone")
    done = run(["kdeconnect-cli", *argv], timeout_s=timeout_s, env={**os.environ, "LC_ALL": "C.UTF-8", "LANGUAGE": "en"})  # its words are read
    if done.returncode != 0:
        raise DeviceError((done.stderr or done.error or done.stdout or "KDE Connect did not answer").strip().splitlines()[0][:200])
    return done.stdout


def phones(run: Run = run_process) -> list[dict[str, Any]]:
    """The devices KDE Connect knows or sees, whether each is paired, and whether it can be reached now."""
    rows = (re.fullmatch(r"- (.*): ([0-9A-Za-z_-]{16,64})(?: \((.*)\))?", each.strip()) for each in _connect(run, "--list-devices").splitlines())
    return [{"id": row[2], "name": row[1].strip(), "paired": "paired" in (row[3] or ""), "here": "reachable" in (row[3] or "")} for row in rows if row]


def chosen(db: Any) -> dict[str, str] | None:
    row = db.conn.execute("SELECT value FROM session_state WHERE key = ?", (KEY,)).fetchone()
    return json.loads(row["value"]) if row else None


def choose(db: Any, name: str | None, run: Run = run_process) -> dict[str, Any] | None:
    """Which phone alerts may go to. None: to no phone."""
    found = None
    if name is not None:
        fitting = [each for each in phones(run) if name.lower() in (each["name"].lower(), each["id"].lower())]
        if len(fitting) == 1 and not fitting[0]["paired"]:
            raise DeviceError(f"{fitting[0]['name']} is not paired yet. Ask it with `kdeconnect-cli --pair -d {fitting[0]['id']}` and accept on the phone, then do this again")
        if len(fitting) != 1:
            raise DeviceError(f"no paired device is called {name}. Pair it in the KDE Connect app first, with both in the same network")
        found = {"id": fitting[0]["id"], "name": fitting[0]["name"]}
    db.conn.execute("DELETE FROM session_state WHERE key = ?", (KEY,))
    if found:
        db.conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (KEY, json.dumps(found, ensure_ascii=False)))
    db.conn.commit()
    return found


def tell_phone(db: Any, text: str, run: Run = run_process) -> str | None:
    """Show a line on the phone. What went wrong, or None."""
    phone = chosen(db)
    if phone is None:
        return "no phone is chosen: sakura phone use NAME"
    try:
        _connect(run, "--device", phone["id"], f"--ping-msg={redact_secrets(' '.join(text.split()))[0][:300]}")
    except DeviceError as exc:
        return str(exc)
    return None


def _kept(db: Any, rows: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    """What the phone has missed; with `rows`, that is kept from now on."""
    if rows is not None:
        db.conn.execute("DELETE FROM session_state WHERE key = ?", (MISSED,))
        if rows:
            db.conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (MISSED, json.dumps(rows[-MOST_MISSED:], ensure_ascii=False)))
        db.conn.commit()
        return rows
    row = db.conn.execute("SELECT value FROM session_state WHERE key = ?", (MISSED,)).fetchone()
    return json.loads(row["value"]) if row else []


def missed(db: Any, text: str, root: str, now: datetime | None = None) -> None:
    """The phone was out of reach. The same reminder is kept once, however often it asked."""
    if chosen(db) is not None:
        _kept(db, [*(each for each in _kept(db) if each["root"] != root), {"root": root, "text": redact_secrets(" ".join(text.split()))[0][:280], "at": (now or datetime.now(timezone.utc)).isoformat()}])


def done_with(db: Any, root: str) -> None:
    if rows := _kept(db):
        _kept(db, [each for each in rows if each["root"] != root])


def tell_missed(db: Any, now: datetime | None = None, run: Run = run_process) -> int:
    """Tell the phone what it missed, once it is back. What is older than half a day is dropped."""
    from .focus import quiet_until

    rows, phone, now = _kept(db), chosen(db), now or datetime.now(timezone.utc)
    if not rows:
        return 0
    fresh = [each for each in rows if phone and now - datetime.fromisoformat(each["at"]) < timedelta(hours=12)]
    if fresh and (quiet_until(db) or not any(each["here"] and each["paired"] and each["id"] == phone["id"] for each in phones(run))):
        _kept(db, fresh)
        return 0
    left = [each for each in fresh if tell_phone(db, f"{each['text']} (from {datetime.fromisoformat(each['at']).astimezone():%H:%M})", run)]
    _kept(db, left)
    return len(fresh) - len(left)


# ---------------------------------------------------------------------------
# sending a file


def send(app: Any, what: str, to: str, *, yes: bool = False, run: Run = run_process) -> dict[str, Any]:
    """A file or an address to the phone, or a file to a computer of `remote.toml`. Nothing there is overwritten."""
    from .remote import SSH_OPTIONS, run_remote

    link = re.fullmatch(r"https?://\S+", what)
    path = None if link else Path(what).expanduser().absolute()
    if path is not None:
        if not path.is_file():
            raise DeviceError(f"there is no file {path}")
        if is_sensitive_path(path.resolve()) or _is_secret_like(path):
            raise DeviceError(f"{path.name} looks like a key or a secret, and those are not sent")
    phone = chosen(app.db)
    if phone and to.lower() in ("phone", phone["name"].lower()):
        _connect(run, "--device", phone["id"], f"--share={what if link else path}", timeout_s=60.0)
        return {"to": phone["name"], "what": what if link else path.name, "checked": False}
    host = app.remote.hosts.get(to)
    if host is None:
        known = [*app.remote.hosts, *(["phone"] if phone else [])]
        raise DeviceError(f"I do not know {to}. " + (f"There is: {', '.join(known)}" if known else "Computers are named in remote.toml, a phone with sakura phone use NAME"))
    if path is None:
        raise DeviceError("only files go to another computer")
    if not re.fullmatch(r"[\w][\w .,()+@-]{0,200}", path.name):
        raise DeviceError("that file name has signs that ssh may misread. Rename it first")
    if host.environment == "production" and not yes:
        raise DeviceError(f"{to} is a production computer. To send all the same: --yes")
    ctx: CapabilityContext = app.executor.context()
    there = run_remote(host, ["test", "!", "-e", path.name], ctx, 20.0)
    if there.problem:
        raise DeviceError(there.problem)
    if there.code != 0:
        raise DeviceError(f"{to} has a {path.name} in its home folder already")
    done = run(["scp", "-q", *(f"-o{name}={value}" for name, value in SSH_OPTIONS.items()), "--", str(path), f"{host.ssh}:{path.name}"], timeout_s=1800.0, env=ctx.env)
    if done.returncode != 0:
        raise DeviceError(f"it was not sent: {(done.stderr or done.error or '').strip()[:200]}")
    with path.open("rb") as handle:
        wanted = hashlib.file_digest(handle, "sha256").hexdigest()
    said = run_remote(host, ["sha256sum", "--", path.name], ctx, 120.0)
    if said.code != 0 or not said.output.strip().startswith(wanted):
        raise DeviceError(f"it was sent, but what is on {to} is not the same file")
    return {"to": to, "what": path.name, "checked": True}


# ---------------------------------------------------------------------------
# backups


def newest(place: Path) -> tuple[datetime, Path] | None:
    """The newest backup in a folder. A restic repository keeps one small file for each backup, which can be seen without its password."""
    if place.is_file():
        return datetime.fromtimestamp(place.stat().st_mtime, timezone.utc), place
    restic = (place / "config").is_file() and (place / "snapshots").is_dir()
    best: tuple[float, Path] | None = None
    base = place / "snapshots" if restic else place
    for folder, folders, names in os.walk(base):
        folders[:] = [each for each in folders if not each.startswith(".")][:200]
        if len(Path(folder).relative_to(base).parts) >= 4:
            folders[:] = []
        for name in names:
            path = Path(folder) / name
            try:
                stamp = path.lstat().st_mtime
            except OSError:
                continue
            if not path.is_symlink() and (best is None or stamp > best[0]):
                best = (stamp, path)
    return (datetime.fromtimestamp(best[0], timezone.utc), best[1]) if best else None


def backups(app: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    """How old each named backup is, and when one was last read back."""
    now, out = now or datetime.now(timezone.utc), []
    for item in app.records.list("backup"):
        fields = item["fields"]
        place = Path(str(fields["path"])).expanduser()
        found = newest(place) if place.exists() else None
        days = (now - found[0]).total_seconds() / 86400 if found else None
        out.append({"id": item["id"], "title": item["title"], "path": str(place), "there": place.exists(), "days": round(days, 1) if days is not None else None, "old": days is None or days > float(fields.get("days") or 2),
                    "proven": max((each["on_date"] for each in app.records.log_of(item["id"])), default=None), "newest": str(found[1]) if found else None, "restic": (place / "snapshots").is_dir() and (place / "config").is_file()})
    return out


def prove(app: Any, name: str) -> dict[str, Any]:
    """Open the newest backup and read it through. When that works it is written down."""
    from .checkups import _inspect_backup

    item = app.records.find(name)
    row = next((each for each in backups(app) if each["id"] == item["id"]), None)
    if row is None:
        raise DeviceError(f"{item['title']} is no backup")
    if row["restic"]:
        raise DeviceError(f"restic wants its password, which I do not have. Run: restic -r {row['path']} check --read-data-subset=5%, and when it is fine: sakura log {item['id']} --note \"restic check\"")
    if not row["newest"]:
        raise DeviceError(f"there is nothing in {row['path']}")
    try:
        found = _inspect_backup(Path(row["newest"]))
    except CapabilityError as exc:
        raise DeviceError(str(exc)) from exc
    if found["readable"]:
        app.records.log(item["id"], note=f"read {Path(row['newest']).name}")
    return {"title": item["title"], "file": row["newest"], "readable": bool(found["readable"]), "why": found["reason"]}


def backup_lines(rows: list[dict[str, Any]]) -> list[str]:
    return [f"{'OLD ' if each['old'] else 'ok  '}{each['title']}: " + (f"{each['path']} is not there" if not each["there"] else "nothing in it" if each["days"] is None else f"{each['days']:g} days old")
            + (f", read back on {each['proven']}" if each["proven"] else ", never read back") for each in rows] or ['No backup is named. To name one: sakura records add backup Laptop path=/mnt/disk/backup days=2']


# ---------------------------------------------------------------------------
# after a start


def started(app: Any, health: dict[str, Any] | None = None) -> dict[str, Any]:
    """One answer to "is everything up": reminders, the model, mounts, services of the owner."""
    from .machine import _failed_units, _missing_mounts
    from .selfhealth import collect_pa_health

    checks, wrong = (health or collect_pa_health(app, model_timeout_s=4.0))["checks"], []
    wrong += [text for name, text in (("jobs_timer", "reminders do not run"), ("model_server", "the model does not answer"), ("embedding_server", "search by meaning does not answer")) if checks[name]["status"] != "green"]
    wrong += [f"{place} is not mounted" for place in _missing_mounts()]
    wrong += [f"{unit.removesuffix(' (yours)')} failed" for unit in _failed_units(app.executor.context()) if not re.match(r"(?:drkonqi|apport)-coredump", unit)]
    late = [each["title"] for each in backups(app) if each["old"]]
    wrong += [f"the backup {each} is old" for each in late]
    up = Path("/proc/uptime").read_text().split()[0]
    return {"fine": not wrong, "wrong": wrong, "up": str(timedelta(seconds=int(float(up))))}
