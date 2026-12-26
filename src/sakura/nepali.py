"""Nepali in what the owner types, says and scans: days, hours and amounts of a capture, text recognition, speech.

Text and speech recognition come once with `scripts/install-nepali.sh` and run on this computer.
"""

import os
import re
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .nepal import NepalError, ad_to_bs, bs_month, bs_to_ad
from .proc import run_process

BACK = str.maketrans("०१२३४५६७८९", "0123456789")
LETTERS = re.compile(r"[\u0900-\u097f]")
_NEAR = {"हिजो": -1, "hijo": -1, "आज": 0, "aaja": 0, "भोलि": 1, "bholi": 1, "पर्सि": 2, "parsi": 2}
_WEEK = {"सोमबार": 0, "मङ्गलबार": 1, "मंगलबार": 1, "बुधबार": 2, "बिहीबार": 3, "बिहिबार": 3, "शुक्रबार": 4, "शनिबार": 5, "आइतबार": 6}
_PARTS = {"बिहान": "am", "bihana": "am", "दिउँसो": "pm", "दिउसो": "pm", "diuso": "pm", "साँझ": "pm", "sanjha": "pm", "बेलुका": "pm", "beluka": "pm", "राति": "night", "rati": "night"}
_PREFIXES = {"सम्झाऊ": "remind", "सम्झाउनु": "remind", "samjhau": "remind", "काम": "todo", "गर्नु": "todo", "kaam": "todo", "खर्च": "expense", "kharcha": "expense", "भेट": "event", "कार्यक्रम": "event",
             "टिपोट": "note", "note": "note", "todo": "todo", "remind": "remind", "reminder": "remind", "event": "event", "expense": "expense"}
_EDGE, _END = r"(?<![\w\u0900-\u097f])", r"(?![\w\u0900-\u097f])"
_TILL = r"(?:सम्म|samma)?"
_DAY = re.compile(_EDGE + "(" + "|".join((*_NEAR, *_WEEK)) + ")" + _TILL + _END)
_MONTH_FIRST = re.compile(_EDGE + r"([\u0900-\u097f]+|[a-z]+) (\d{1,2}) ?(?:गते|gate)" + _TILL + _END, re.I)
_DAY_FIRST = re.compile(_EDGE + r"(\d{1,2}) ?(?:गते|gate)? ?([\u0900-\u097f]+?)" + _TILL + _END)
_CLOCK = re.compile(_EDGE + "(?:(" + "|".join(_PARTS) + r") )?(\d{1,2})(?::(\d{2}))? ?(?:बजे|baje)(?:तिर)?" + _END)


def is_nepali(text: str) -> bool:
    return bool(LETTERS.search(text))


def _bs(month: int, day: int, today: date) -> date | None:
    """The next such day of the Nepali calendar."""
    year = ad_to_bs(today)["year"]
    try:
        found = bs_to_ad(year, month, day)
        return found if found >= today else bs_to_ad(year + 1, month, day)
    except (NepalError, ValueError):
        return None


def take_day(text: str, today: date) -> tuple[date | None, str]:
    """The day that is named, and the text without it. Digits are 0 to 9 already."""
    if match := _DAY.search(text):
        word = match[1]
        day = today + timedelta(days=_NEAR[word] if word in _NEAR else (_WEEK[word] - today.weekday() - 1) % 7 + 1)
        return day, _without(text, match)
    for pattern, month_at, day_at in ((_MONTH_FIRST, 1, 2), (_DAY_FIRST, 2, 1)):
        for match in pattern.finditer(text):
            if (month := bs_month(match[month_at])) and (day := _bs(month, int(match[day_at]), today)):
                return day, _without(text, match)
    return None, text


def _without(text: str, match: re.Match[str]) -> str:
    return " ".join((text[: match.start()] + " " + text[match.end():]).split())


def take_clock(text: str) -> tuple[tuple[int, int] | None, str]:
    match = _CLOCK.search(text)
    if not match:
        return None, text
    hour, minute, part = int(match[2]), int(match[3] or 0), _PARTS.get(match[1] or "")
    if hour > 23 or minute > 59:
        return None, text
    if hour <= 12:
        if part == "am" or (part == "night" and (hour <= 4 or hour == 12)):
            hour %= 12
        elif part or 1 <= hour <= 5:  # three o'clock without more is in the afternoon
            hour = hour % 12 + 12
    return (hour, minute), _without(text, match)


def in_english(text: str, today: date) -> str:
    """A line for the capture inbox with its day, hour and amount as the inbox reads them. A line without Nepali comes back as it is."""
    flat = " ".join(text.split())
    head = re.match(r"([^\s:]{2,12}) ?: ?(.+)", flat)
    kind = _PREFIXES.get(head[1].lower() if head[1].isascii() else head[1]) if head else None
    said = head[2] if head and kind else flat
    if kind is None and (match := re.fullmatch(r"(.+?) (?:सम्झाऊ|सम्झाउनु|सम्झाइदेऊ|samjhau)[।.!]?", flat)):
        kind, said = "remind", match[1]
    plain = said.translate(BACK)
    if kind is None and re.match(r"(?:रु\.?|रू\.?) ?\d", plain):
        kind = "expense"
    if kind in (None, "note"):
        return f"note: {said}" if kind and not text.lower().lstrip().startswith("note") else text
    day, rest = take_day(plain, today)
    clock, rest = take_clock(rest)
    if not (day or clock or is_nepali(flat) or (head and head[1].lower() in ("kharcha", "samjhau", "kaam"))) and not flat.endswith("samjhau"):
        return text
    if kind == "expense":
        amount = re.search(r"(?:(?:रु|रू)\.? ?)?(\d+(?:,\d{2,3})*(?:\.\d{1,2})?)(?: ?(?:रुपैयाँ|रुपैया|रु|रू|rupaiya))?(?![\w,])", rest)
        if amount and (amount[0] != amount[1] or is_nepali(rest)):
            other = re.search(r"\b(?:NPR|INR|USD|EUR|GBP|Rs)\b|[$€£]", rest, re.I)
            if not other:
                rest = f"{amount[1].replace(',', '')} NPR {_without(rest, amount)}".strip()
        return f"expense: {rest}" + (f" on {day}" if day else "")
    # The words of the owner stay as they are; only what was understood is taken out.
    if not (day or clock) or (day and day < today):
        return f"{kind}: {said}"
    if kind == "todo":
        return f"todo: {rest}" + (f" by {day}" if day else "")
    if clock is None and kind == "remind":
        clock = (9, 0)
    if clock is None:
        return f"{kind}: {rest} @ {day}"
    day = day or today
    return f"{kind}: {rest} @ {day} {clock[0]:02d}:{clock[1]:02d}"


# ---------------------------------------------------------------------------
# recognition on this computer


def data_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "sakura"


def ocr_options() -> list[str]:
    """For tesseract: also read Nepali, when that is installed."""
    folder = data_dir() / "tessdata"
    ready = all((folder / f"{name}.traineddata").is_file() for name in ("eng", "nep"))
    return ["--tessdata-dir", str(folder), "-l", "eng+nep"] if ready else []


GENERAL, FOR_NEPALI = "ggml-large-v3-q5_0.bin", "nepali-asr-v3-q4_k.bin"


def hearing() -> tuple[Path, Path] | None:
    """The program and the model for all languages, when they are installed."""
    folder = data_dir() / "whisper"
    program, model = folder / "whisper-cli", folder / GENERAL
    return (program, model) if model.is_file() and os.access(program, os.X_OK) and shutil.which("ffmpeg") else None


def hear(path: Path, language: str = "") -> str:
    """What is said in a sound file. The copy that the program needs is deleted afterwards."""
    found = hearing()
    if found is None:
        raise ValueError("speech recognition is not installed: scripts/install-nepali.sh")
    if language and not re.fullmatch(r"[a-z]{2,3}", language):
        raise ValueError("the language is given as two letters: ne, en")
    program, model = found
    with tempfile.TemporaryDirectory(prefix="sakura-hear-") as folder:
        wave = Path(folder) / "sound.wav"
        made = run_process(["ffmpeg", "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file", "-i", str(path.absolute()), "-vn", "-ac", "1", "-ar", "16000", "-t", "1800", str(wave)], timeout_s=120.0)
        if made.returncode != 0 or not wave.is_file():
            raise ValueError("that file has no sound that I can read")
        threads = str(max(1, (os.cpu_count() or 2) // 2))
        # The general model gets most Nepali words wrong. It is good enough to tell which language it hears.
        own = model.with_name(FOR_NEPALI)
        if not language and own.is_file():
            guess = run_process([str(program), "-m", str(model), "-f", str(wave), "-l", "auto", "-dl", "-t", threads], timeout_s=300.0)
            found_language = re.search(r"auto-detected language: ([a-z]{2,3})", guess.stdout + guess.stderr)
            language = found_language[1] if found_language else ""
        if language == "ne" and own.is_file():
            model = own
        done = run_process([str(program), "-m", str(model), "-f", str(wave), "-l", language or "auto", "-nt", "-np", "-t", threads], timeout_s=3600.0, max_output_chars=400_000)
    if done.returncode != 0:
        raise ValueError(f"speech recognition stopped: {(done.stderr or done.error or '').strip()[-200:]}")
    text = " ".join(re.sub(r"\[[A-Z_ ]+\]", " ", done.stdout).split())
    if not text:
        raise ValueError("I hear no words in it")
    return text


def speak(text: str, run: Any = run_process) -> str:
    """Read a text aloud with the voice of this computer. Which language it was read in."""
    if not shutil.which("spd-say"):
        raise ValueError("this needs speech-dispatcher: sudo apt install speech-dispatcher espeak-ng")
    language = "ne" if is_nepali(text) else "en"
    done = run(["spd-say", "--wait", "-l", language, "--", " ".join(text.split())[:3000]], timeout_s=600.0, env=dict(os.environ))
    if done.returncode != 0:
        raise ValueError((done.stderr or done.error or "nothing was said").strip()[:200])
    return language
