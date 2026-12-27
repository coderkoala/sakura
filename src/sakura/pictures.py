"""Pictures and media on this computer: whiteboards and forms as text, receipts as expenses, and what lies in a folder of photos or videos."""

import hashlib
import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .capabilities import is_sensitive_path
from .captures import normalize_expense_entry
from .documents import _is_secret_like
from .filing import PICTURES, FilingError, _digest, _first_day, amount_in, text_of
from .machine import readings

PHOTOS = PICTURES | {".heic", ".heif", ".gif", ".raw", ".dng", ".cr2", ".nef", ".arw"}
VIDEOS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".wmv"}
SUBTITLES = {".srt", ".ass", ".vtt", ".sub"}
HALF = {".part", ".crdownload", ".!qb", ".aria2", ".tmp"}
MOST_FILES = 200_000
KEPT_TEXT = 3500


def _readable(raw: str) -> tuple[Path, str]:
    path = Path(raw).expanduser().absolute()
    if not path.is_file() or path.is_symlink():
        raise FilingError(f"there is no file {path}")
    if is_sensitive_path(path.resolve()) or _is_secret_like(path):
        raise FilingError(f"{path.name} looks like a key or a secret, and I do not read those")
    text = "\n".join(line.strip() for line in text_of(path).splitlines() if line.strip())
    if len(re.findall(r"\w", text)) < 8:
        raise FilingError(f"I can read hardly any text in {path.name}. A sharper or straighter picture may help")
    return path, text


# ---------------------------------------------------------------------------
# the scan shelf


def scan(app: Any, raw: str, title: str = "") -> dict[str, Any]:
    """Keep the text of a picture or paper, to be found by all searches. The file stays where it is."""
    path, text = _readable(raw)
    old = next((each for each in app.records.list("scan") if each["fields"].get("file") == str(path)), None)
    if old:
        return {**app.records.edit(old["id"], fields={**old["fields"], "text": text[:KEPT_TEXT]}), "words": len(text.split()), "again": True}
    name = " ".join((title or re.sub(r"[_\-.]+", " ", path.stem)).split())[:150]
    taken = {each["title"].lower() for each in app.records.list("scan")}
    title = next(each for number in range(1, 10_000) if (each := name if number == 1 else f"{name} ({number})").lower() not in taken)
    return {**app.records.add("scan", title, fields={"file": str(path), "text": text[:KEPT_TEXT]}), "words": len(text.split()), "again": False}


# ---------------------------------------------------------------------------
# receipts

PAYERS = (("eSewa", r"\be-?sewa\b"), ("Khalti", r"\bkhalti\b"), ("IME Pay", r"\bime ?pay\b"), ("Fonepay", r"\bfone ?pay\b"), ("ConnectIPS", r"\bconnect ?ips\b"))
NUMBER = r"(\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"
TOTALS = (r"grand total", r"total (?:amount|paid|due)", r"net (?:amount|total)", r"amount paid|paid amount", r"(?<!sub)(?<!sub )(?<!sub-)\btotal\b", r"\bamount\b")


def read_receipt(text: str, today: date) -> dict[str, Any]:
    """Amount, currency, day, by whom, and the number of the payment, as far as they can be told."""
    amount, currency = None, "NPR"
    for words in TOTALS:
        found = re.findall(rf"(?:{words})[^\d\n]{{0,25}}\n?[^\d\n]{{0,8}}{NUMBER}", text, re.I)
        if found:
            amount = found[-1].replace(",", "")
            break
    named = amount_in(text)
    if named:
        value, _, code = named.partition(" ")
        amount, currency = amount or value, code if re.fullmatch(r"[A-Z]{3}", code) else currency
    paid = next((name for name, pattern in PAYERS if re.search(pattern, text, re.I)), None)
    to = re.search(r"(?:paid to|merchant(?: name)?|to|receiver(?: name)?|remarks|purpose)\s*[:\-]\s*([^\n]{2,80})", text, re.I)
    lines = [line for line in text.splitlines() if len(re.findall(r"[^\W\d_]", line)) >= 3 and not re.search(r"receipt|invoice|successful|statement", line, re.I)]
    who = " ".join((to[1] if to else next((line for line in lines if not paid or not re.search(dict(PAYERS)[paid], line, re.I)), "")).split())[:80]
    number = re.search(r"(?:transaction|reference|ref|txn|receipt|invoice|bill)\s*(?:id|code|no|number|#)?\.?\s*[:#\-]?\s*((?=[A-Z0-9\-]*\d)[A-Z0-9][A-Z0-9\-]{4,30})", text, re.I)
    day = _first_day(text, today)
    if day is None and (short := re.search(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d\d)\b", text)) and int(short[1]) > 12:
        try:  # 25/12/2026 can only be read one way; 5/12/2026 cannot, and is left open
            day = date(int(short[3]), int(short[2]), int(short[1]))
        except ValueError:
            day = None
    return {"amount": amount, "currency": currency, "day": day.isoformat() if day and day <= today else None, "who": who, "through": paid, "number": number[1] if number else None}


def receipt(app: Any, raw: str, today: date, *, amount: str | None = None, currency: str | None = None, day: str | None = None, who: str | None = None, yes: bool = False) -> dict[str, Any]:
    """What a receipt says. With `yes` it becomes an expense, once."""
    path, text = _readable(raw)
    seen = read_receipt(text, today)
    seen.update({key: value for key, value in (("amount", amount), ("currency", currency), ("day", day), ("who", who)) if value})
    mark = f"receipt {_digest(path)[:16]}"
    known = app.captures.export_expenses()
    old = next((each for each in known if each["source"].startswith(mark) or (seen["number"] and each["source"].endswith(f" no {seen['number']}"))), None)
    out = {**seen, "file": str(path), "known": old["id"] if old else None, "saved": None}
    if yes and not old:
        if not seen["amount"]:
            raise FilingError("I cannot tell the amount. Say it with --amount")
        if not seen["day"]:
            raise FilingError("I cannot tell the day. Say it with --day 2026-12-25")
        note = " ".join(each for each in (seen["who"], f"({seen['through']})" if seen["through"] else "") if each) or path.stem
        entry = normalize_expense_entry({"amount": seen["amount"].replace(",", ""), "currency": seen["currency"], "note": note[:200], "spent_on": seen["day"], "source": mark + (f" no {seen['number']}" if seen["number"] else "")})
        out["saved"] = app.captures.insert_expense_normalized(entry)["id"]
    return out


# ---------------------------------------------------------------------------
# folders with photos and videos


def _walk(folder: Path) -> list[tuple[Path, os.stat_result]]:
    out: list[tuple[Path, os.stat_result]] = []
    for place, folders, names in os.walk(folder):
        folders[:] = [each for each in folders if not each.startswith(".")]
        for name in names:
            path = Path(place) / name
            try:
                info = path.lstat()
            except OSError:
                continue
            if not name.startswith(".") and path.is_file() and not path.is_symlink():
                out.append((path, info))
        if len(out) > MOST_FILES:
            raise FilingError(f"{folder} has more than {MOST_FILES} files. Choose a smaller folder")
    return out


def _start(path: Path) -> bytes:
    with path.open("rb") as handle:
        return hashlib.sha256(handle.read(65536)).digest()


def twins(files: list[tuple[Path, os.stat_result]]) -> list[list[str]]:
    """Files with the same content. Only those of one size are read, and whole only when they begin alike."""
    out = []
    by_size: dict[int, list[Path]] = defaultdict(list)
    for path, info in files:
        if info.st_size:
            by_size[info.st_size].append(path)
    for same in by_size.values():
        for key in (_start, _digest):
            groups: dict[Any, list[Path]] = defaultdict(list)
            for path in same if len(same) > 1 else []:
                try:
                    groups[key(path)].append(path)
                except OSError:
                    continue
            same = [path for group in groups.values() if len(group) > 1 for path in group]
        out += [sorted(str(path) for path in group) for group in groups.values() if len(group) > 1]
    return sorted(out)


def photos_between(first: date, last: date) -> int | None:
    """How many photos of the pictures folder are from these days, by the date of the file. None is opened."""
    folder = Path.home() / "Pictures"
    if not folder.is_dir():
        return None
    try:
        return sum(first <= datetime.fromtimestamp(info.st_mtime).date() <= last for path, info in _walk(folder) if path.suffix.lower() in PHOTOS and "Screenshots" not in path.parts)
    except FilingError:
        return None


def media(folder: Path, now: datetime) -> dict[str, Any]:
    """Photos by month, copies, videos without subtitles, downloads that never ended, and what is big and old. Changes nothing."""
    if not folder.is_dir():
        raise FilingError(f"there is no folder {folder}")
    files = _walk(folder)
    photos = [each for each in files if each[0].suffix.lower() in PHOTOS]
    videos = [each for each in files if each[0].suffix.lower() in VIDEOS]
    # A subtitle belongs to a video when its name begins alike: film.en.srt goes with film.mkv.
    subtitles = [each[0] for each in files if each[0].suffix.lower() in SUBTITLES]
    bare = [str(path) for path, info in videos if info.st_size > 200 << 20 and not any(other.name.startswith(path.stem) and path.parent in (other.parent, other.parent.parent) for other in subtitles)]
    months = Counter(datetime.fromtimestamp(info.st_mtime).strftime("%Y-%m") for _, info in photos)
    alike = twins([*photos, *videos])
    old = [(path, info) for path, info in files if info.st_size > 500 << 20 and now.timestamp() - info.st_mtime > 180 * 86400]
    return {"folder": str(folder), "photos": len(photos), "videos": len(videos), "bytes": sum(info.st_size for _, info in [*photos, *videos]), "months": dict(sorted(months.items(), reverse=True)[:6]),
            "copies": alike[:50], "copies_all": len(alike), "copies_bytes": sum(Path(group[0]).stat().st_size * (len(group) - 1) for group in alike),
            "no_subtitles": bare, "unfinished": [str(path) for path, info in files if path.suffix.lower() in HALF and now.timestamp() - info.st_mtime > 86400],
            "big_and_old": [{"file": str(path), "bytes": info.st_size} for path, info in sorted(old, key=lambda each: -each[1].st_size)[:20]]}


# ---------------------------------------------------------------------------
# how warm this computer gets


def heat(db: Any, now: datetime, days: int = 30) -> dict[str, Any]:
    """The hottest reading of each day, and this week against the one before."""
    by_day: dict[str, float] = {}
    for each in readings(db):
        at = datetime.fromisoformat(each["at"])
        if each.get("hot") is not None and now - at <= timedelta(days=days):
            key = at.astimezone().date().isoformat()
            by_day[key] = max(by_day.get(key, each["hot"]), each["hot"])
    limit = (now - timedelta(days=7)).astimezone().date().isoformat()
    before = (now - timedelta(days=14)).astimezone().date().isoformat()
    new, old = [value for key, value in by_day.items() if key > limit], [value for key, value in by_day.items() if before < key <= limit]
    change = round(sum(new) / len(new) - sum(old) / len(old), 1) if len(new) >= 3 and len(old) >= 3 else None
    return {"days": dict(sorted(by_day.items())), "change": change}
