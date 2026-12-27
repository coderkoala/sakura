"""An alarm rings: a reminder that makes a sound until somebody answers it, or for five minutes. Then it comes again after ten."""

import json
import math
import re
import shutil
import struct
import subprocess
import threading
import time
from contextlib import suppress
from typing import Any, Callable

from .ears import player

RINGING = "alarm.ringing"  # in session_state: the reminder that rings now
AGAIN = 600
LONGEST = 300.0
RATE = 24_000
LEAST = 0.6  # an alarm at a volume of nothing wakes nobody
SPEAKERS = "@DEFAULT_AUDIO_SINK@"
STOP = re.compile(r"(?:please )?(?:stop|turn off|switch off|silence|end)(?: the| my| that)? (?:alarm|ringing)(?: please)?|(?:ok(?:ay)? )?i(?:'m| am) (?:awake|up)(?: now)?")


def rings(loud: float) -> bytes:
    """One round of about two seconds: four beeps, then a pause in which somebody can be heard."""
    out = bytearray()
    for _beep in range(4):
        for at in range(RATE // 7):
            edge = min(1.0, at / 240, (RATE // 7 - at) / 240)
            wave = 0.6 * math.sin(2 * math.pi * 880 * at / RATE) + 0.4 * math.sin(2 * math.pi * 1320 * at / RATE)
            out += struct.pack("<h", int(32767 * loud * edge * wave))
        out += bytes(2 * (RATE // 14))
    return bytes(out + bytes(2 * RATE))


def _wpctl(*args: str) -> str:
    found = shutil.which("wpctl")
    if not found:
        return ""
    with suppress(OSError, subprocess.SubprocessError):
        return subprocess.run([found, *args], capture_output=True, text=True, timeout=3, check=False).stdout
    return ""


def _louder() -> Callable[[], None]:
    """Not muted and loud enough while it rings. What it gives back puts the old volume there again."""
    match = re.search(r"Volume: ([\d.]+)( \[MUTED\])?", _wpctl("get-volume", SPEAKERS))
    if not match or (float(match[1]) >= LEAST and not match[2]):
        return lambda: None
    was, muted = match[1], bool(match[2])
    _wpctl("set-volume", SPEAKERS, str(max(float(was), LEAST)))
    _wpctl("set-mute", SPEAKERS, "0")

    def back() -> None:
        _wpctl("set-volume", SPEAKERS, was)
        if muted:
            _wpctl("set-mute", SPEAKERS, "1")

    return back


def ring(go_on: Callable[[], bool], *, longest: float = LONGEST, sound: Callable[[int], list[str] | None] = player, louder: Callable[[], Callable[[], None]] = _louder) -> None:
    """Rings while `go_on`, softer at first."""
    argv = sound(RATE)
    if argv is None:
        return
    back, began, loud = louder(), time.monotonic(), 0.25
    try:
        while time.monotonic() - began < longest and go_on():
            process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                with suppress(BrokenPipeError, OSError):
                    process.communicate(rings(loud), timeout=10)
            except subprocess.TimeoutExpired:
                pass
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
            if process.returncode:
                return  # no sound here; the pop-up is there
            loud = min(1.0, loud + 0.15)
    finally:
        back()


def ringing(db: Any) -> str:
    row = db.conn.execute("SELECT value FROM session_state WHERE key = ?", (RINGING,)).fetchone()
    return str(json.loads(row[0])) if row else ""


def _mark(conn: Any, job_id: str) -> None:
    conn.execute("DELETE FROM session_state WHERE key = ?", (RINGING,))
    if job_id:
        conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (RINGING, json.dumps(job_id)))
    conn.commit()


def stop(app: Any) -> bool:
    """Said or pressed: the sound ends, and it does not come again."""
    from .desk import finish

    if not (job_id := ringing(app.db)):
        return False
    _mark(app.db.conn, "")
    with suppress(ValueError):
        finish(app, job_id)
    return True


def snooze(app: Any, minutes: int) -> bool:
    """The sound ends, and comes again after so many minutes."""
    from .desk import snooze as put_off

    if not (job_id := ringing(app.db)):
        return False
    _mark(app.db.conn, "")
    put_off(app, job_id, f"+{minutes}m")
    return True


class Bell:
    """Rings beside the pop-up, until the pop-up is answered or `stop` is said somewhere else."""

    def __init__(self, app: Any, job_id: str, work: Callable[[Callable[[], bool]], None] = ring):
        self.app, self.job_id, self.over = app, job_id, threading.Event()
        self.thread = threading.Thread(target=self._run, args=(work,), daemon=True)

    def _run(self, work: Callable[[Callable[[], bool]], None]) -> None:
        conn = self.app.db.new_connection()  # a connection belongs to its thread
        try:
            def go_on() -> bool:
                row = conn.execute("SELECT value FROM session_state WHERE key = ?", (RINGING,)).fetchone()
                return not self.over.is_set() and bool(row) and json.loads(row[0]) == self.job_id

            work(go_on)
        finally:
            if conn is not self.app.db.conn:
                conn.close()

    def __enter__(self) -> "Bell":
        _mark(self.app.db.conn, self.job_id)
        self.thread.start()
        return self

    def wait(self) -> None:
        """Until it is stopped by voice or by `sakura`, or has rung for long enough."""
        self.thread.join(LONGEST + 15)

    def __exit__(self, *_: Any) -> None:
        self.over.set()
        self.thread.join(12)
        if ringing(self.app.db) == self.job_id:
            _mark(self.app.db.conn, "")
