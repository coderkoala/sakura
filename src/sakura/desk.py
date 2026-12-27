"""On the desktop: buttons under a reminder, offers for what is copied, and what the tray icon shows.

The clipboard is read when the owner asks, or by a watcher that they switched on. What a password manager marks as secret is
not looked at, what looks like a secret is dropped, and nothing that was copied is kept unless a button is pressed.
"""

import html
import re
import shutil
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .alarm import Bell
from .devices import done_with
from .feeds import _get, _set
from .focus import State, quiet_until
from .jobs import JobError
from .rounds import note_answer
from .privacy import redact_secrets

SNOOZE = {"10m": ("In 10 minutes", "+10m"), "1h": ("In an hour", "+1h"), "tomorrow": ("Tomorrow", "+24h")}
SECRET_TYPE = "x-kde-passwordManagerHint"
UNSEEN = "unseen"  # instead of a button: the desktop could not show it
MOST = 500  # a longer text is something to read, not a number or an address

Offer = tuple[str, str, list[str]]  # what it is, the button, the command of Sakura


@dataclass(frozen=True)
class PopUp:
    title: str
    body: str
    buttons: tuple[tuple[str, str], ...] = ()
    stays_ms: int = 0  # 0: until it is answered
    urgent: bool = False  # comes through do not disturb
    passing: bool = False  # the desktop does not keep it in its list


def show(pop_up: PopUp, longest_s: float = 12 * 3600) -> str:
    """The name of the button that was pressed, nothing when it was closed, or `UNSEEN`.

    It speaks to the desktop itself. `notify-send` leaves the buttons out where AppArmor keeps it from asking whether there can be any, as on
    Ubuntu; and Plasma takes a pop-up away as soon as whoever sent it is gone, so one connection sends and then listens.
    """
    try:
        from gi.repository import Gio, GLib
    except ImportError:  # the system's python3-gi; without it there are no buttons
        subprocess.run(["notify-send", "--app-name=Sakura", "--", pop_up.title, html.escape(pop_up.body, quote=False)], timeout=5, check=False)
        return UNSEEN
    name, path = "org.freedesktop.Notifications", "/org/freedesktop/Notifications"
    loop, early, state = GLib.MainLoop(), [], {"id": None, "pressed": ""}

    def heard(_bus: Any, _sender: str, _path: str, _interface: str, signal: str, values: Any) -> None:
        number, said = values.unpack()[:2]
        if state["id"] is None:
            early.append((signal, number, said))
        elif number == state["id"] and signal in ("ActionInvoked", "NotificationClosed"):
            if signal == "ActionInvoked" and not state["pressed"]:
                state["pressed"] = str(said)
            loop.quit()

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        ear = bus.signal_subscribe(name, name, None, path, None, Gio.DBusSignalFlags.NONE, heard)
        try:
            actions = [each for pair in pop_up.buttons for each in pair]
            hints = {"transient": GLib.Variant("b", True)} if pop_up.passing else {}
            if pop_up.urgent:
                hints["urgency"] = GLib.Variant("y", 2)
            given = GLib.Variant("(susssasa{sv}i)", ("Sakura", 0, "", pop_up.title, html.escape(pop_up.body, quote=False), actions, hints, pop_up.stays_ms))
            state["id"] = bus.call_sync(name, path, name, "Notify", given, None, Gio.DBusCallFlags.NONE, 10_000, None).unpack()[0]
            if any(number == state["id"] for _signal, number, _said in early):
                return next((str(said) for signal, number, said in early if number == state["id"] and signal == "ActionInvoked"), "")
            clock = GLib.timeout_add(int(longest_s * 1000), lambda: loop.quit() or True)
            loop.run()
            GLib.source_remove(clock)
        finally:
            bus.signal_unsubscribe(ear)
    except GLib.Error:
        return UNSEEN
    return str(state["pressed"])


def ask_reminder(app: Any, job_id: str, ask: Callable[[PopUp], str] = show, bell: Callable[[Any, str], Any] = Bell) -> str:
    """Show a reminder that stays until it is answered, and do what the button says."""
    job = app.jobs.get(job_id)
    if job["kind"] != "reminder":
        raise JobError(f"{job_id} is not a reminder")
    message = str(job["payload"]["message"])
    alarm = bool(job["payload"].get("alarm"))
    with bell(app, job_id) if alarm else nullcontext() as rings:
        pressed = ask(PopUp("Alarm" if alarm else "Reminder", redact_secrets(message)[0][:500], (("done", "Done"), *((name, label) for name, (label, _when) in SNOOZE.items())), urgent=alarm))
        if rings is not None and pressed == UNSEEN:
            rings.wait()  # nobody saw it, so nobody turned it off
    note_answer(app.db, message, "done" if pressed == "done" else "later" if pressed in SNOOZE else "closed")
    if pressed == "done":
        finish(app, job_id)
    elif pressed in SNOOZE:
        snooze(app, job_id, SNOOZE[pressed][1])
    return pressed


LATER = "reminders.later"  # which reminder was put off, and the one that comes in its place


def _root(job: dict[str, Any]) -> str:
    return str(job["payload"].get("nag_root") or job["id"])


def finish(app: Any, job_id: str) -> int:
    """The owner did it: what would have asked again is cancelled. A reminder that repeats each day goes on."""
    root, count = _root(app.jobs.get(job_id)), 0
    done_with(app.db, root)
    later = _get(app.db, LATER, {})
    if (again := later.pop(root, None)) is not None:  # it was put off before
        _set(app.db, LATER, later)
        if any(each["id"] == again for each in app.jobs.list("scheduled", limit=500)):
            app.jobs.cancel(again)
            count += 1
    for each in app.jobs.list("scheduled", limit=500):
        if each["kind"] == "reminder" and each["id"] != root and _root(each) == root:
            app.jobs.cancel(each["id"])
            count += 1
    return count


def snooze(app: Any, job_id: str, when: str) -> dict[str, Any]:
    job = app.jobs.get(job_id)
    finish(app, job_id)
    made = app.jobs.submit_reminder(str(job["payload"]["message"]), due_at=when, nag_seconds=job["payload"].get("nag"), phone=bool(job["payload"].get("phone")), alarm=bool(job["payload"].get("alarm")))
    _set(app.db, LATER, dict([*_get(app.db, LATER, {}).items(), (_root(job), made["id"])][-50:]))
    return made


# ---------------------------------------------------------------------------
# the clipboard

_MONEY = re.compile(r"(?:(?P<a>NPR|Rs\.?|रु|USD|EUR|INR|GBP|\$|€|£)\s*(?P<x>\d[\d,]*(?:\.\d{1,2})?)|(?P<y>\d[\d,]*(?:\.\d{1,2})?)\s*(?P<b>NPR|USD|EUR|INR|GBP|€))", re.I)
_CODES = {"rs": "NPR", "rs.": "NPR", "रु": "NPR", "$": "USD", "€": "EUR", "£": "GBP"}
_PARCEL = re.compile(r"1Z[0-9A-Z]{16}|[A-Z]{2}\d{9}[A-Z]{2}")  # UPS, and the numbers of all post offices


def offers(text: str) -> list[Offer]:
    """What a copied text is good for. It has to be the thing itself, not a page that mentions it."""
    text = text.strip()
    if not text or len(text) > MOST or redact_secrets(text)[0] != text:
        return []
    line = " ".join(text.split())
    if re.fullmatch(r"[A-Za-z0-9][\w.+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", line):
        return [("a mail address", "Write a mail", ["drafts", "add", f"--to={line}", "--body=Hi,"]), ("a mail address", "Add to contacts", ["contacts", "add", f"--email={line}", "--", line.split("@")[0]])]
    if _PARCEL.fullmatch(line.replace(" ", "")):
        number = line.replace(" ", "")
        return [("a parcel number", "Keep it", ["records", "add", "parcel", number, f"number={number}"])]
    if re.fullmatch(r"[A-Z][A-Z0-9] ?\d{2,4}", line) and not line.isdigit():
        return [("a flight number", "Keep it", ["capture", "add", f"todo: check flight {line}"])]
    if re.fullmatch(r"\+?\d[\d ()./-]{6,18}\d", line) and 8 <= sum(each.isdigit() for each in line) <= 15 and not re.fullmatch(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}.*", line) and (line[0] in "+0" or re.fullmatch(r"9[78]\d{8}", line)):
        return [("a phone number", "Add to contacts", ["contacts", "add", f"--phone={line}", "--", line])]
    if (found := _MONEY.fullmatch(line)):
        code, amount = (found["a"] or found["b"]).lower(), (found["x"] or found["y"]).replace(",", "")
        return [("an amount", "Note as an expense", ["capture", "add", f"expense: {amount} {_CODES.get(code, code.upper())}"])]
    if re.fullmatch(r"https?://[^\s]+", line):
        return [("a link", "Save to read later", ["pages", "save", line])]
    return []


def read_clipboard(run: Callable[..., Any] = subprocess.run) -> str | None:
    """What is copied now, or None for a secret, a picture or nothing."""
    try:
        types = run(["wl-paste", "--list-types"], capture_output=True, text=True, timeout=5, check=False).stdout.split()
        if SECRET_TYPE in types or not any(each.startswith("text/plain") or each in ("STRING", "UTF8_STRING", "TEXT") for each in types):
            return None
        return run(["wl-paste", "--no-newline", "--type", "text"], capture_output=True, text=True, timeout=5, check=False, errors="replace").stdout
    except (OSError, subprocess.TimeoutExpired):
        return None


def on_copy(app: Any, run: Callable[..., Any] = subprocess.run, ask: Callable[[PopUp], str] = show, act: Callable[[list[str]], Any] | None = None, now: datetime | None = None) -> str:
    """The watcher calls this after each copy. Links are left out: they are copied all day."""
    if quiet_until(app.db, now) or app.jobs.asleep():
        return ""
    made = [each for each in offers(read_clipboard(run) or "") if each[0] != "a link"]
    if not made:
        return ""
    # The text itself is not shown: a pop-up stays in the list of the desktop.
    pressed = ask(PopUp("Sakura", f"You copied {made[0][0]}.", tuple((str(index), each[1]) for index, each in enumerate(made)), 8000, True))
    if pressed.isdigit() and int(pressed) < len(made):
        (act or run_sakura)(made[int(pressed)][2])
    return pressed


def run_sakura(argv: list[str]) -> None:
    """One command of Sakura, with its answer as a pop-up."""
    done = subprocess.run([*launcher(), *argv], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False)
    show(PopUp("Sakura", (done.stdout if done.returncode == 0 else done.stderr).strip()[:300], stays_ms=6000))


# ---------------------------------------------------------------------------
# what runs all the time


def launcher() -> list[str]:
    own = Path(__file__).resolve().parents[2] / "bin" / "sakura"
    return [str(own)] if own.exists() else [sys.executable, "-m", "sakura"]


SERVICES = {"clip": ("Sakura looks at what is copied", ["wl-paste", "--type", "text", "--watch", *launcher(), "clip", "seen"]), "tray": ("Sakura in the tray", [*launcher(), "tray", "run"]),
            "listen": ("Sakura listens for her name", [*launcher(), "listen", "run"])}


def unit(name: str) -> str:
    about, argv = SERVICES[name]
    argv = [shutil.which(argv[0]) or argv[0], *argv[1:]]
    quoted = " ".join(f'"{each}"' if re.search(r"\s", each) else each for each in argv)
    return f"[Unit]\nDescription={about}\nPartOf=graphical-session.target\nAfter=graphical-session.target\n\n[Service]\nExecStart={quoted}\nRestart=on-failure\nRestartSec=10\n\n[Install]\nWantedBy=graphical-session.target\n"


def switch(app: Any, name: str, on: bool, run: Callable[..., Any] = subprocess.run) -> str | None:
    """Switch the watcher, the tray or listening on or off. What went wrong, or None."""
    path = Path(app.paths.systemd_user_dir) / f"sakura-{name}.service"

    def ask(*argv: str) -> str | None:
        done = run(["systemctl", "--user", *argv], capture_output=True, text=True, timeout=20, check=False)
        return (done.stderr.strip() or "systemctl failed") if done.returncode else None

    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(unit(name), encoding="utf-8")
        return ask("daemon-reload") or ask("enable", path.name) or ask("restart", path.name)
    if not path.exists():
        return None
    problem = ask("disable", "--now", path.name)
    path.unlink()
    return problem or ask("daemon-reload")


# ---------------------------------------------------------------------------
# the tray


def glance(app: Any, now: datetime | None = None) -> dict[str, Any]:
    """What the icon and its menu show."""
    now, lines, needs = now or datetime.now(timezone.utc), [], []
    until = quiet_until(app.db, now)
    if timer := State(app.db).get("timer"):
        lines.append(f"{timer['title'][:50]}, {int((now - datetime.fromisoformat(timer['started_at'])).total_seconds() // 60)} min")
    ahead = sorted((each for each in app.calendar.read_events() if now <= datetime.fromisoformat(each["start"]) <= now + timedelta(days=1)), key=lambda each: datetime.fromisoformat(each["start"]))
    if ahead:
        lines.append(f"{datetime.fromisoformat(ahead[0]['start']).astimezone():%H:%M} {ahead[0]['summary'][:50]}")
    reminders = sorted((each for each in app.jobs.list("scheduled", limit=500) if each["kind"] == "reminder"), key=lambda each: each["due_at"])
    if reminders:
        lines.append(f"{datetime.fromisoformat(reminders[0]['due_at']).astimezone():%a %H:%M} {reminders[0]['payload']['message'][:50]}" + (f", and {len(reminders) - 1} more" if len(reminders) > 1 else ""))
    waiting = [each for each in app.approvals.list() if each["status"] == "pending" and datetime.fromisoformat(each["expires_at"]) > now]
    if waiting:
        needs.append(f"{len(waiting)} {'thing waits' if len(waiting) == 1 else 'things wait'} for your approval")
    listens = (Path(app.paths.systemd_user_dir) / "sakura-listen.service").exists()
    if listens:
        lines.append(f"The microphone is on, for “Hey {app.config.voice_name.capitalize()}”")
    seen = app.jobs.worker_last_seen()
    if seen and now - datetime.fromisoformat(seen) > timedelta(minutes=5):
        needs.append("reminders are not being sent: sakura self-health")
    return {"state": "needs" if needs else "quiet" if until else "fine", "needs": needs, "lines": lines or ["Nothing is coming up"], "quiet_until": until.isoformat() if until else None, "listens": listens}
