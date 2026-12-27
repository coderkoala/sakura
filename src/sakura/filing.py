"""Putting papers where they belong, attachments out of a mail, a kit for a claim, and the details that forms ask for.

These are commands of the owner. A plan is shown first; `--yes` carries it out, and `sakura undo` takes it back.
"""

import hashlib
import re
import shutil
from datetime import date
from email import policy as email_policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any

from .capabilities import is_sensitive_path
from .documents import _Skip, _extract_text, _is_secret_like
from .privacy import write_private_text
from .post import MONEY, SIGNS
from .nepali import ocr_options
from .proc import run_process
from .undo import UndoError, _move_path, move_to_trash

# Looked for in this order, first in the name and then in the text: a policy also says "invoice" somewhere.
FOLDERS: tuple[tuple[str, str], ...] = (
    ("Identity", r"passport|citizenship|national id|driving licen[cs]e|\bvisa\b|\bPAN card"),
    ("Insurance", r"insurance policy|policy (?:number|schedule)|insured|premium due|\binsurance\b"),
    ("Payslips", r"pay ?slip|salary slip|net pay"),
    ("Statements", r"(?:bank|account|card) statement|statement of account|opening balance"),
    ("Tickets", r"boarding pass|e-?ticket|itinerary|\bPNR\b|booking reference"),
    ("Medical", r"prescription|diagnosis|patient (?:name|id)|lab(?:oratory)? report|vaccination"),
    ("Contracts", r"\bagreement\b|\bcontract\b|\blease\b|terms of employment|hereinafter"),
    ("Certificates", r"certificate|\bdegree\b|transcript|diploma"),
    ("Receipts", r"\breceipt\b|payment received|paid (?:in full|with)|thank you for your (?:order|purchase|payment)"),
    ("Invoices", r"\binvoice\b|amount due|bill to|tax invoice"),
)
PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
MONTHS = {name: number for number, name in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
DAY = re.compile(r"\b(?:(?P<y>(?:19|20)\d\d)-(?P<m>\d\d)-(?P<d>\d\d)|(?P<d2>\d{1,2})(?:st|nd|rd|th)? (?P<n>[A-Z][a-z]{2})[a-z]*\.?,? (?P<y2>(?:19|20)\d\d)|(?P<n3>[A-Z][a-z]{2})[a-z]*\.? (?P<d3>\d{1,2}),? (?P<y3>(?:19|20)\d\d))\b")
MOST_FILES, MOST_BYTES = 100, 100 << 20

# What forms ask for, and whether it is shown in full.
DETAILS = {"full name": True, "date of birth": True, "place of birth": True, "nationality": True, "address": True, "permanent address": True, "phone": True, "email": True, "father's name": True, "mother's name": True,
           "citizenship number": False, "passport number": False, "PAN": False, "driving licence number": False, "bank account": False}


class FilingError(ValueError):
    pass


def text_of(path: Path) -> str:
    """What the paper says, or nothing. A picture is read by the text recognition on this computer."""
    if path.suffix.lower() in PICTURES:
        if not (tool := shutil.which("tesseract")):
            return ""
        done = run_process([tool, str(path), "-", *ocr_options()], timeout_s=60.0, max_output_chars=50_000)
        return done.stdout if done.returncode == 0 else ""
    try:
        return _extract_text(path)[0]
    except _Skip:
        return ""


def _first_day(text: str, today: date) -> date | None:
    """The first date that is not in the future: a paper names its own day before the days it speaks of."""
    for found in DAY.finditer(text):
        try:
            if found["y"]:
                day = date(int(found["y"]), int(found["m"]), int(found["d"]))
            else:
                name, number, year = (found["n"], found["d2"], found["y2"]) if found["n"] else (found["n3"], found["d3"], found["y3"])
                day = date(int(year), MONTHS[name.lower()], int(number))
        except (KeyError, ValueError):
            continue
        if day <= today:
            return day
    return None


def amount_in(text: str) -> str | None:
    """The total that a paper names, such as `1250.00 NPR`."""
    found = [(each, bool(re.search(r"(?:total|amount due|paid|grand)\D{0,20}$", text[max(0, each.start() - 40): each.start()], re.I))) for each in MONEY.finditer(text)]
    one = next((each for each, total in found if total), found[0][0] if len({each["amount"] for each, _total in found}) == 1 else None)
    if one is None:
        return None
    code = (one["sign"] or one["code"]).upper()
    return f"{one['amount'].replace(',', '')} {SIGNS.get(code, code)}"


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def suggest(path: Path, root: Path, today: date, *, folder: str | None = None) -> dict[str, Any]:
    """Where a file belongs and under which name. Nothing is changed."""
    text = text_of(path)
    plain = re.sub(r"[_\-.]+", " ", path.stem)
    kind = folder or next((name for source in (plain, text[:20_000]) for name, pattern in FOLDERS if re.search(pattern, source, re.I)), None)
    row: dict[str, Any] = {"from": str(path), "folder": kind, "to": None, "why": "", "amount": amount_in(text) if kind in ("Receipts", "Invoices") else None}
    if kind is None:
        row["why"] = "I cannot tell what it is. Say it with --as NAME"
        return row
    stem = path.stem.strip()
    if not re.match(r"(?:19|20)\d\d-\d\d", stem):
        day = _first_day(text, today) or date.fromtimestamp(path.stat().st_mtime)
        stem = f"{day.isoformat()} {stem}"
    place = root / kind
    target = place / f"{stem}{path.suffix.lower()}"
    if target == path:
        row["why"] = "it is there already"
        return row
    if place.is_dir():
        size = path.stat().st_size
        same = next((each for each in place.iterdir() if each.is_file() and not each.is_symlink() and each != path and each.stat().st_size == size and _digest(each) == _digest(path)), None)
        if same:
            row["why"] = f"the same file is already kept as {same}"
            return row
    number = 2
    while target.exists() or target.is_symlink():
        target = place / f"{stem} ({number}){path.suffix.lower()}"
        number += 1
    row["to"] = str(target)
    return row


def files_in(places: list[str]) -> list[Path]:
    out: list[Path] = []
    for each in places:
        path = Path(each).expanduser().absolute()
        if path.is_symlink() or not path.exists():
            raise FilingError(f"there is no file or folder {path}")
        out += sorted(one for one in path.iterdir() if one.is_file() and not one.is_symlink() and not _is_secret_like(one)) if path.is_dir() else [path]
    for path in out:
        if is_sensitive_path(path) or _is_secret_like(path):
            raise FilingError(f"{path.name} looks like a key or a secret, which has no place among papers")
    if len(out) > MOST_FILES:
        raise FilingError(f"that are {len(out)} files, more than {MOST_FILES} at once")
    return out


def plan(places: list[str], root: Path, today: date, folder: str | None = None) -> list[dict[str, Any]]:
    if folder is not None:
        if not re.fullmatch(r"[^/\x00-\x1f.][^/\x00-\x1f]{0,60}", folder):
            raise FilingError("--as wants the name of one folder")
        folder = next((name for name, _pattern in FOLDERS if name.lower() == folder.lower()), folder)
    rows, taken = [], set()
    for path in files_in(places):
        row = suggest(path, root, today, folder=folder)
        if row["to"] in taken:  # two files of one plan
            target = Path(row["to"])
            row["to"] = next(name for number in range(2, 1000) if (name := str(target.with_name(f"{target.stem} ({number}){target.suffix}"))) not in taken and not Path(name).exists())
        taken.add(row["to"])
        rows.append(row)
    return rows


def carry_out(app: Any, rows: list[dict[str, Any]], env: dict[str, str]) -> int:
    """Move them. If one fails, those before it go back, so there is no half-done plan."""
    done: list[dict[str, Any]] = []
    try:
        for row in rows:
            if not row["to"]:
                continue
            source, target = Path(row["from"]), Path(row["to"])
            if target.exists() or not source.is_file() or source.is_symlink():
                raise FilingError(f"{source.name} changed meanwhile")
            target.parent.mkdir(parents=True, exist_ok=True)
            _move_path(source, target)
            done.append(row)
    except (OSError, UndoError, FilingError) as exc:
        for row in reversed(done):
            _move_path(Path(row["to"]), Path(row["from"]))
        raise FilingError(f"nothing was filed: {exc}") from exc
    if done:
        app.undo.record(audit_id=None, capability_id="files.file", summary=f"file {len(done)} papers", actions=[{"kind": "move", "from": row["to"], "to": row["from"]} for row in reversed(done)])
    return len(done)


# ---------------------------------------------------------------------------
# attachments


def attachments(app: Any, mail_id: int) -> list[tuple[str, bytes]]:
    """What is attached to a mail, from the file that it was imported from."""
    message = app.mail.get(mail_id)
    source = Path(message.get("source") or "")
    if not source.is_absolute() or not source.is_file():
        raise FilingError("the file of that mail is not on this computer, and only its text is kept")
    if source.stat().st_size > MOST_BYTES:
        raise FilingError("that mail is too large")
    parsed = BytesParser(policy=email_policy.default).parsebytes(source.read_bytes())
    if (known := str(parsed.get("Message-ID", "") or "").strip()) and known.strip("<>") != message["message_id"].strip("<>"):
        raise FilingError(f"{source} holds another mail now")
    out = []
    for part in parsed.walk():
        if not part.is_multipart() and part.get_content_disposition() == "attachment":
            # The name comes from the sender: no folders, no hidden files, no control characters.
            name = re.sub(r"[\x00-\x1f\x7f/\\:]+", "_", Path(str(part.get_filename() or "attachment").replace("\\", "/")).name).strip(". ")[-120:] or "attachment"
            out.append((name, part.get_payload(decode=True) or b""))
    return out


RUNS = {".exe", ".msi", ".bat", ".cmd", ".scr", ".js", ".vbs", ".jar", ".sh", ".run", ".desktop", ".deb", ".rpm", ".appimage", ".ps1", ".lnk"}


def save_attachments(app: Any, mail_id: int, root: Path, today: date, *, folder: str | None = None, yes: bool = False) -> list[dict[str, Any]]:
    import tempfile

    rows = []
    with tempfile.TemporaryDirectory(prefix="sakura-mail-") as tmp:
        for index, (name, data) in enumerate(attachments(app, mail_id)):
            if Path(name).suffix.lower() in RUNS:
                rows.append({"from": name, "folder": None, "to": None, "why": "it is a program, and those are not saved from mails", "amount": None})
                continue
            kept = Path(tmp) / str(index) / name
            kept.parent.mkdir()
            kept.write_bytes(data)
            row = plan([str(kept)], root, today, folder)[0]
            if row["to"] and yes:
                target = Path(row["to"])
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as handle:
                    handle.write(data)
                target.chmod(0o600)
            rows.append({**row, "from": name})
    made = [row["to"] for row in rows if row["to"]]
    if yes and made:
        app.undo.record(audit_id=None, capability_id="files.file", summary=f"save {len(made)} attachments of mail #{mail_id}", actions=[{"kind": "trash", "path": each} for each in made])
    return rows


# ---------------------------------------------------------------------------
# a claim


def claim(app: Any, what: str, root: Path, today: date, *, extra: list[str] | None = None, reason: str = "", env: dict[str, str] | None = None) -> dict[str, Any]:
    """A folder with the papers, what is known, what is missing and a letter. The papers are copied, not moved."""
    item = app.records.find(what)
    if item["kind"] not in ("warranty", "item", "vehicle"):
        raise FilingError(f"{item['title']} is a {item['kind']}. A claim is for a warranty, an item or a vehicle")
    fields, missing = item["fields"], []
    papers = [Path(str(fields["file"])).expanduser()] if fields.get("file") else []
    if papers and not papers[0].is_file():
        missing.append(f"the receipt: {papers[0]} is not there")
        papers = []
    elif not papers:
        missing.append("the receipt")
    papers += files_in(extra or [])
    if not any(each.suffix.lower() in PICTURES for each in papers):
        missing.append("a photo of the damage")
    missing += [name for name, key in (("the serial number", "serial"), ("the shop", "shop")) if item["kind"] == "warranty" and not fields.get(key)]
    if not reason:
        missing.append("what happened, and when")
    title = re.sub(r"[/\x00-\x1f]+", " ", item["title"])[:80]
    place = root / "Claims" / f"{today.isoformat()} {title}"
    if place.exists():
        raise FilingError(f"{place} is already there")
    place.mkdir(parents=True, mode=0o700)
    try:
        for number, each in enumerate(papers, 1):
            shutil.copy2(each, place / f"{number} {each.name}")
        ended = item["next_due"] is not None and item["next_due"] < today.isoformat() and item["kind"] == "warranty"
        known = [f"- {key}: {value}" for key, value in fields.items() if value and key != "file"] + ([f"- warranty until: {item['next_due']}" + (", which is over" if ended else "")] if item["next_due"] else [])
        log = [f"- {each['on_date']}" + (f" {each['value']:g}" if each["value"] is not None else "") + (f" {each['note']}" if each["note"] else "") for each in app.records.log_of(item["id"])]
        serial = f" (serial number {fields['serial']})" if fields.get("serial") else ""
        bought = f", bought on {fields['bought']}" if fields.get("bought") else ""
        letter = [f"Subject: Claim for {item['title']}{serial}", "", "Hello,", "", f"I would like to make a claim for {item['title']}{serial}{bought}.", "", reason or "[what happened, and when]", "",
                  "The papers are attached. Please tell me what else you need and how long it will take.", "", "Thank you"]
        write_private_text(place / "claim.md", "\n".join([f"# {item['title']}", "", *known, "", "## What happened", "", reason or "(not written yet)", "", *log, "", "## Still missing", "",
                                                         *([f"- [ ] {each}" for each in missing] or ["Nothing."]), "", "## Letter", "", *letter, ""]))
    except OSError as exc:
        move_to_trash(place, env or {})
        raise FilingError(f"the folder could not be filled: {exc}") from exc
    return {"folder": str(place), "copied": len(papers), "missing": missing, "ended": ended}


# ---------------------------------------------------------------------------
# details for forms


def details(app: Any, show: bool = False) -> dict[str, Any]:
    """What is written down of what forms ask for. Numbers of papers are hidden unless asked for."""
    kept = {each["title"].lower(): each for each in app.records.list("detail")}
    rows = []
    for title in [*DETAILS, *(each["title"] for name, each in kept.items() if name not in {known.lower() for known in DETAILS})]:
        value = str(kept[title.lower()]["fields"]["value"]) if title.lower() in kept else None
        hidden = value is not None and not show and not DETAILS.get(title, False)
        rows.append({"name": title, "value": f"…{value[-3:]}" if hidden and value and len(value) > 5 else "(hidden)" if hidden else value})
    return {"have": [each for each in rows if each["value"] is not None], "missing": [each["name"] for each in rows if each["value"] is None]}
