"""Three examples that fit this computer and folder, and the short first-run tour."""

import os
from pathlib import Path

from .db import utc_now

MEDIA_SUFFIXES = frozenset({
    ".mp3", ".wav", ".flac", ".ogg", ".opus", ".aac", ".m4a", ".mp4", ".mkv", ".webm", ".mov",
})


def _in_git_folder(folder: Path) -> bool:
    try:
        current = folder.resolve()
    except OSError:
        return False
    for parent in (current, *current.parents):
        try:
            if (parent / ".git").exists():
                return True
        except OSError:
            continue
    return False


def _has_media(folder: Path) -> bool:
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return False
    for entry in entries[:1000]:
        try:
            if entry.is_file() and not entry.name.startswith(".") and Path(entry.name).suffix.lower() in MEDIA_SUFFIXES:
                return True
        except OSError:
            continue
    return False


def examples_for(cwd: str | Path | None = None) -> list[str]:
    """Exactly three distinct `?` examples that fit the current folder and this computer."""
    folder = Path(cwd or os.getcwd())
    if _in_git_folder(folder):
        first = "?git status"
    elif _has_media(folder):
        first = "? convert this file"
    else:
        first = "?files find large PDFs"
    return [first, "? how much disk space is free", "?status"]


def _tour_seen(app) -> bool:
    row = app.db.conn.execute(
        "SELECT value FROM session_state WHERE key = ?", ("ui.tour_seen",)
    ).fetchone()
    return row is not None


def should_show_tour(app) -> bool:
    """A new user has an empty home and has not seen the tour yet."""
    if _tour_seen(app):
        return False
    if app.memory.count() or app.conversations.list_conversations(limit=1) or app.audit.list(limit=1):
        return False
    return True


def mark_tour_seen(app) -> None:
    app.db.conn.execute(
        "INSERT OR REPLACE INTO session_state(key, value) VALUES(?, ?)",
        ("ui.tour_seen", utc_now()),
    )
    app.db.conn.commit()


def tour_lines() -> list[str]:
    return [
        "New here? A short tour:",
        "  ? <question>  ask in your own words. Simple questions answer at once; others use the local model.",
        "  ?why          explain the last error. ?recap lists what Sakura did today. ?status is one line.",
        "  ?sakura       open this gateway. sakura ask always asks the model. Ctrl-D leaves.",
    ]
